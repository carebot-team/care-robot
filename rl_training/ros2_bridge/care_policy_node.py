"""ROS 2 Jazzy Policy Node speaking native care_interfaces v1 (Qwen/Kanana/Nav2/MCU).

Follows docs/architecture.md section 4 (토픽 약속 v1):
  - Subscriptions:
      /perception/people   (PersonArray, default QoS)
      /perception/fall     (FallEvent, default QoS — VOLATILE to match realsense_fall.py)
      /hardware/touch      (Touch, default QoS)
      /hardware/body       (BodyEvent, default QoS)
      /navigation/result   (NavigationResult, default QoS)
      /interaction/state   (InteractionState, transient_local)
      /interaction/heard   (Utterance, default QoS)
  - Publications (only when shadow_mode=False and not yielded to fall_response.py):
      /emotion/state       (EmotionState, on change + 1 Hz, default QoS)
      /robot/expression    (Expression, on change, transient_local)
      /emotion/action      (RobotAction, on action change, default QoS)

Can be imported on Windows without rclpy / care_interfaces installed to test
`PolicyRuntimeAdapter` cleanly.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

from rl_training.common.safety_shield import SafetyShield
from rl_training.common.schema import (
    QWEN_SCENE_ACTIONS,
    TOTAL_ACTION_DIM,
    CameraPerceptionPacket,
    EmotionInternalState,
    Esp32FacePacket,
    MicInteractionPacket,
    RobotCommand,
    RpiBasePacket,
    Stm32BodyPacket,
    camera_optical_to_polar,
    classify_utterance_sentiment,
    decode_raw_action,
)
from rl_training.common.state_aggregator import StateAggregator

try:  # Guard ROS 2 & care_interfaces imports so Windows unit tests run cleanly
    import rclpy
    from care_interfaces.msg import (
        BodyEvent,
        EmotionState,
        Expression,
        FallEvent,
        InteractionState,
        NavigationResult,
        Person,
        PersonArray,
        RobotAction,
        Touch,
        Utterance,
    )
    from geometry_msgs.msg import PointStamped
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from std_msgs.msg import String

    HAS_ROS2 = True
except ImportError:  # pragma: no cover - Windows host without rclpy
    HAS_ROS2 = False
    Node = object  # type: ignore[misc, assignment]


class PolicyRuntimeAdapter:
    """Framework-agnostic 10 Hz inference + Shadow Mode + RLPD transition logger."""

    def __init__(
        self,
        onnx_path: Path,
        shadow_mode: bool = True,
        delegate_confirmed_fall: bool = True,
        log_dir: Path | None = None,
        providers: list[str] | None = None,
    ) -> None:
        self.aggregator = StateAggregator()
        self.shield = SafetyShield(delegate_confirmed_fall=delegate_confirmed_fall)
        self.shadow_mode = shadow_mode
        self.log_dir = log_dir

        avail = ort.get_available_providers()
        chosen = providers or (
            ["CUDAExecutionProvider", "CPUExecutionProvider"]
            if "CUDAExecutionProvider" in avail
            else ["CPUExecutionProvider"]
        )
        self.session = ort.InferenceSession(onnx_path.as_posix(), providers=chosen)
        self.input_names = {inp.name: inp.shape for inp in self.session.get_inputs()}
        hist_shape = self.input_names["token_history"]
        self.context_len = int(hist_shape[1])
        self.d_model = int(hist_shape[2])
        self.use_depth_cnn = "depth_grid" in self.input_names

        self.prev_action = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
        self.token_history = np.zeros((1, self.context_len, self.d_model), dtype=np.float32)

        self._prev_obs: np.ndarray | None = None
        self._prev_raw_action: np.ndarray | None = None
        self._last_chat_time_sec: float = -3600.0
        self._scene_context: tuple[float, str, str] | None = None  # (stamp, person_id, action)
        self._transitions: dict[str, list[np.ndarray | float]] = {
            "obs": [],
            "action": [],
            "reward_proxy": [],
            "next_obs": [],
        }

    def ingest_person_array(
        self,
        now_sec: float,
        frame_id: str,
        people: list[dict[str, Any]],
    ) -> None:
        """Convert care_interfaces/PersonArray fields into CameraPerceptionPacket."""
        prev = self.aggregator.camera
        if not people:
            self.aggregator.update_camera(
                CameraPerceptionPacket(
                    stamp=now_sec,
                    person_detected=False,
                    person_id="unknown",
                    frame_id=frame_id or prev.frame_id,
                    fall_prob=prev.fall_prob,
                    fall_level=prev.fall_level,
                    fall_hold_sec=prev.fall_hold_sec,
                    depth_grid=prev.depth_grid,
                )
            )
            return

        # Select closest person (or highest confidence if depth unavailable)
        def _rank(p: dict[str, Any]) -> tuple[float, float]:
            dist, _ = camera_optical_to_polar(p.get("x", 0.0), p.get("y", 0.0), p.get("z", 5.0))
            return (dist, -float(p.get("id_confidence", 0.0)))

        primary = min(people, key=_rank)
        px, py, pz = float(primary.get("x", 0.0)), float(primary.get("y", 0.0)), float(primary.get("z", 5.0))
        dist_m, bearing_rad = camera_optical_to_polar(px, py, pz)
        pid = str(primary.get("person_id", "unknown"))
        emo_name = str(primary.get("face_emotion", "unknown"))
        act_name = str(primary.get("action", "none"))
        # Merge recent /perception/scene_context action (wave/sleepy/head_down) if person matches
        if self._scene_context is not None:
            sc_stamp, sc_pid, sc_act = self._scene_context
            if (now_sec - sc_stamp) <= 10.0 and sc_pid == pid and sc_act in QWEN_SCENE_ACTIONS:
                act_name = sc_act
        valence = float(primary.get("valence", 0.0))
        # Estimate arousal proxy from discrete emotion & action until Person.msg adds arousal
        arousal = (
            0.08
            if act_name == "sleepy"
            else (
                0.78
                if emo_name in ("surprised", "angry") or act_name in ("clap", "wave", "cover_face")
                else (0.55 if emo_name == "happy" or act_name in ("smile", "hug") else 0.25)
            )
        )
        self.aggregator.update_camera(
            CameraPerceptionPacket(
                stamp=now_sec,
                person_detected=True,
                person_id=pid,
                rel_dist_m=dist_m,
                bearing_rad=bearing_rad,
                position_xyz=(px, py, pz),
                frame_id=frame_id or prev.frame_id,
                face_match_conf=float(primary.get("id_confidence", 0.0)),
                face_emotion=emo_name,
                qwen_action=act_name,
                valence=valence,
                arousal=arousal,
                fall_prob=prev.fall_prob,
                fall_level=prev.fall_level,
                fall_hold_sec=prev.fall_hold_sec,
                depth_grid=prev.depth_grid,
            )
        )

    def ingest_scene_context(self, now_sec: float, payload: dict[str, Any]) -> None:
        """Ingest /perception/scene_context JSON ({person_id, action, event}) from people_tracker."""
        pid = payload.get("person_id")
        act = payload.get("action")
        if not isinstance(pid, str) or act not in QWEN_SCENE_ACTIONS:
            return
        self._scene_context = (now_sec, pid, act)
        cam = self.aggregator.camera
        if cam.person_detected and cam.person_id == pid:
            cam.qwen_action = act
            if act == "sleepy":
                cam.arousal = 0.08
            elif act == "wave":
                cam.arousal = 0.78

    def ingest_fall_event(
        self, now_sec: float, level: str, confidence: float, person_id: str, xyz: tuple[float, float, float]
    ) -> None:
        cam = self.aggregator.camera
        cam.stamp = now_sec
        cam.fall_level = level
        cam.fall_prob = max(float(confidence), 0.9 if level == "confirmed" else 0.75)
        cam.fall_hold_sec = 2.0 if level == "confirmed" else 0.4
        if person_id:
            cam.person_id = person_id
        cam.position_xyz = xyz

    def ingest_touch(self, now_sec: float, part: str, gesture: str) -> None:
        if part == "head":
            self.aggregator.update_esp32(Esp32FacePacket(stamp=now_sec, head_touch=True, touch_gesture=gesture))
        else:
            prev = self.aggregator.stm32
            self.aggregator.update_stm32(
                Stm32BodyPacket(
                    stamp=now_sec,
                    body_touch=True,
                    touch_gesture=gesture,
                    body_event_kind=prev.body_event_kind,
                    tilt_deg=prev.tilt_deg,
                    is_lifted=prev.is_lifted,
                )
            )
        # Gently boost internal joy & intimacy on affectionate touch
        emo = self.aggregator.emotion
        emo.joy = min(1.0, emo.joy + (0.15 if gesture == "stroke" else 0.08))
        emo.intimacy = min(1.0, emo.intimacy + (0.04 if gesture == "stroke" else 0.02))
        emo.gloom = max(0.0, emo.gloom - 0.10)

    def ingest_body_event(self, now_sec: float, kind: str) -> None:
        prev = self.aggregator.stm32
        is_lifted = True if kind == "lifted" else (False if kind == "put_down" else prev.is_lifted)
        tilt_deg = 45.0 if kind == "tilted" else (0.0 if kind == "put_down" else prev.tilt_deg)
        self.aggregator.update_stm32(
            Stm32BodyPacket(
                stamp=now_sec,
                body_touch=prev.body_touch,
                touch_gesture=prev.touch_gesture,
                body_event_kind=kind,
                tilt_deg=tilt_deg,
                is_lifted=is_lifted,
            )
        )

    def ingest_interaction_state(self, now_sec: float, state: str) -> None:
        if state == "speaking":
            self._last_chat_time_sec = now_sec
        since_min = max(0.0, (now_sec - self._last_chat_time_sec) / 60.0)
        prev = self.aggregator.mic
        self.aggregator.update_mic(
            MicInteractionPacket(
                stamp=now_sec,
                interaction_state=state,
                is_speaking=(state == "speaking"),
                is_listening=(state in ("listening", "thinking")),
                since_last_chat_min=since_min,
                last_utterance_text=prev.last_utterance_text,
                utterance_sentiment=prev.utterance_sentiment,
                utterance_stamp=prev.utterance_stamp,
            )
        )

    def ingest_utterance(self, now_sec: float, text: str) -> None:
        self._last_chat_time_sec = now_sec
        sentiment = classify_utterance_sentiment(text)
        prev = self.aggregator.mic
        self.aggregator.update_mic(
            MicInteractionPacket(
                stamp=now_sec,
                interaction_state=prev.interaction_state,
                is_speaking=prev.is_speaking,
                is_listening=prev.is_listening,
                since_last_chat_min=0.0,
                last_utterance_text=text,
                utterance_sentiment=sentiment,
                utterance_stamp=now_sec,
            )
        )
        emo = self.aggregator.emotion
        if sentiment > 0:
            emo.joy = min(1.0, emo.joy + 0.12)
            emo.gloom = max(0.0, emo.gloom - 0.08)
        elif sentiment < 0:
            emo.gloom = min(1.0, emo.gloom + 0.15)
            emo.joy = max(0.0, emo.joy - 0.10)

    def ingest_navigation_result(self, now_sec: float, result: str) -> None:
        code = {"succeeded": 2, "failed": 3, "canceled": 3}.get(result, 0)
        prev = self.aggregator.rpi
        prev.stamp = now_sec
        prev.nav_state = code

    def step(self, now_sec: float) -> RobotCommand:
        """Run one 10 Hz whiteboard snapshot -> ONNX inference -> SafetyShield cycle."""
        # Keep since_last_chat_min fresh continuously
        self.aggregator.mic.since_last_chat_min = max(0.0, (now_sec - self._last_chat_time_sec) / 60.0)
        state_vec, depth_grid = self.aggregator.build_observation(now_sec)

        feed: dict[str, np.ndarray] = {
            "state": state_vec[None, :],
            "prev_action": self.prev_action[None, :],
            "token_history": self.token_history,
        }
        if self.use_depth_cnn:
            feed["depth_grid"] = depth_grid[None, :, :, :]

        raw_action_batch, next_hist = self.session.run(None, feed)
        raw_action = np.asarray(raw_action_batch[0], dtype=np.float32)
        self.token_history = np.asarray(next_hist, dtype=np.float32)
        self.prev_action = raw_action

        policy_action = decode_raw_action(raw_action)
        cmd = self.shield.filter(policy_action, self.aggregator)

        if self._prev_obs is not None and self._prev_raw_action is not None:
            self._transitions["obs"].append(self._prev_obs)
            self._transitions["action"].append(self._prev_raw_action)
            self._transitions["reward_proxy"].append(self._estimate_reward_proxy(cmd))
            self._transitions["next_obs"].append(state_vec)

        self._prev_obs = state_vec
        self._prev_raw_action = raw_action
        return cmd

    def _estimate_reward_proxy(self, cmd: RobotCommand) -> float:
        """Anonymized numeric reward proxy for offline RLPD fine-tuning (no raw media)."""
        r = 0.0
        if cmd.emergency_fall_alert:
            r += 0.5
        if "RPI_LIDAR_MIN_DIST" in cmd.override_reason:
            r -= 1.0
        if self.aggregator.esp32.head_touch or self.aggregator.stm32.body_touch:
            r += 0.5
        if self.aggregator.mic.utterance_sentiment > 0.2:
            r += 0.4
        elif self.aggregator.mic.utterance_sentiment < -0.2:
            r -= 0.4
        return r

    def flush_transitions(self, filename: str | None = None) -> Path | None:
        """Flush anonymized numeric transitions to an .npz file (no images/audio)."""
        if not self.log_dir or not self._transitions["obs"]:
            return None
        self.log_dir.mkdir(parents=True, exist_ok=True)
        fname = filename or f"rlpd_transitions_{int(time.time())}.npz"
        out_path = self.log_dir / fname
        np.savez_compressed(
            out_path,
            obs=np.asarray(self._transitions["obs"], dtype=np.float32),
            action=np.asarray(self._transitions["action"], dtype=np.float32),
            reward_proxy=np.asarray(self._transitions["reward_proxy"], dtype=np.float32),
            next_obs=np.asarray(self._transitions["next_obs"], dtype=np.float32),
        )
        for key in self._transitions:
            self._transitions[key].clear()
        return out_path


class CarePolicyNode(Node):  # pragma: no cover - requires ROS 2 Jazzy + care_interfaces
    """ROS 2 Jazzy care_emotion policy node speaking native care_interfaces v1."""

    def __init__(self) -> None:
        if not HAS_ROS2:
            raise RuntimeError(
                "rclpy 또는 care_interfaces를 찾을 수 없습니다. ROS 2 Jazzy에서 ros2_ws를 빌드/source한 뒤 실행하세요."
            )
        super().__init__("care_rl_policy")

        self.declare_parameter("onnx_path", "models/storm_policy.onnx")
        self.declare_parameter("shadow_mode", True)
        self.declare_parameter("delegate_confirmed_fall", True)
        self.declare_parameter("rlpd_log_dir", "logs/rlpd")
        self.declare_parameter("tick_hz", 10.0)

        onnx_path = Path(str(self.get_parameter("onnx_path").value))
        shadow_mode = bool(self.get_parameter("shadow_mode").value)
        delegate_fall = bool(self.get_parameter("delegate_confirmed_fall").value)
        log_dir = Path(str(self.get_parameter("rlpd_log_dir").value))
        tick_hz = float(self.get_parameter("tick_hz").value)

        self.adapter = PolicyRuntimeAdapter(
            onnx_path=onnx_path,
            shadow_mode=shadow_mode,
            delegate_confirmed_fall=delegate_fall,
            log_dir=log_dir,
        )

        # Exact QoS per docs/architecture.md 4.2 (default depth=10; transient_local ONLY for expression & interaction/state)
        state_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)

        self.create_subscription(PersonArray, "/perception/people", self._on_people, 10)
        self.create_subscription(String, "/perception/scene_context", self._on_scene_context, 1)
        self.create_subscription(FallEvent, "/perception/fall", self._on_fall, 10)
        self.create_subscription(Touch, "/hardware/touch", self._on_touch, 10)
        self.create_subscription(BodyEvent, "/hardware/body", self._on_body, 10)
        self.create_subscription(NavigationResult, "/navigation/result", self._on_nav_result, 10)
        self.create_subscription(InteractionState, "/interaction/state", self._on_interaction, state_qos)
        self.create_subscription(Utterance, "/interaction/heard", self._on_heard, 10)

        self.pub_emotion = self.create_publisher(EmotionState, "/emotion/state", 10)
        self.pub_expression = self.create_publisher(Expression, "/robot/expression", state_qos)
        self.pub_action = self.create_publisher(RobotAction, "/emotion/action", 10)
        self.pub_shadow = self.create_publisher(String, "/rl/shadow_decision", 10)

        self._last_expr_key: tuple[str, str, str, str] | None = None
        self._last_action_type: str = ""
        self._last_emotion_pub_sec: float = -10.0
        self._last_emotion_key: tuple[str, str] | None = None

        self.create_timer(1.0 / tick_hz, self._on_tick)
        self.get_logger().info(
            f"CarePolicyNode started (care_interfaces v1 | shadow_mode={shadow_mode} | "
            f"delegate_confirmed_fall={delegate_fall} | onnx={onnx_path})"
        )

    def _now_sec(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    def _on_people(self, msg: Any) -> None:
        people = [
            {
                "person_id": p.person_id or Person.UNKNOWN_ID,
                "id_confidence": float(p.id_confidence),
                "x": float(p.position.x),
                "y": float(p.position.y),
                "z": float(p.position.z),
                "face_emotion": p.face_emotion or "unknown",
                "valence": float(p.valence),
                "action": p.action or "none",
            }
            for p in msg.people
        ]
        self.adapter.ingest_person_array(self._now_sec(), msg.header.frame_id, people)

    def _on_scene_context(self, msg: Any) -> None:
        try:
            payload = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        if isinstance(payload, dict):
            self.adapter.ingest_scene_context(self._now_sec(), payload)

    def _on_fall(self, msg: Any) -> None:
        self.adapter.ingest_fall_event(
            self._now_sec(),
            level=msg.level,
            confidence=float(msg.confidence),
            person_id=msg.person_id or Person.UNKNOWN_ID,
            xyz=(float(msg.position.x), float(msg.position.y), float(msg.position.z)),
        )

    def _on_touch(self, msg: Any) -> None:
        self.adapter.ingest_touch(self._now_sec(), part=msg.part, gesture=msg.gesture)

    def _on_body(self, msg: Any) -> None:
        self.adapter.ingest_body_event(self._now_sec(), kind=msg.kind)

    def _on_interaction(self, msg: Any) -> None:
        self.adapter.ingest_interaction_state(self._now_sec(), state=msg.state)

    def _on_heard(self, msg: Any) -> None:
        self.adapter.ingest_utterance(self._now_sec(), text=msg.text)

    def _on_nav_result(self, msg: Any) -> None:
        self.adapter.ingest_navigation_result(self._now_sec(), result=msg.result)

    def _on_tick(self) -> None:
        now_sec = self._now_sec()
        stamp = self.get_clock().now().to_msg()
        cmd = self.adapter.step(now_sec)

        shadow = String()
        shadow.data = json.dumps(
            {
                "intent": cmd.intent.name,
                "robot_action_type": cmd.robot_action_type,
                "greet_reason": cmd.greet_reason,
                "emotion_mood": cmd.emotion_mood,
                "emotion_intensity": round(cmd.emotion_intensity, 3),
                "face": cmd.esp32_expression,
                "gesture": cmd.robot_gesture,
                "gaze": cmd.robot_gaze,
                "yielded_to_fall_response": cmd.yielded_to_fall_response,
                "override_reason": cmd.override_reason,
            },
            ensure_ascii=False,
        )
        self.pub_shadow.publish(shadow)

        if self.adapter.shadow_mode or cmd.yielded_to_fall_response:
            return

        # 1) /emotion/state: publish on change or at 1 Hz (architecture.md 4.2)
        emo_key = (cmd.emotion_mood, cmd.target_person_id)
        if emo_key != self._last_emotion_key or (now_sec - self._last_emotion_pub_sec) >= 1.0:
            emo_msg = EmotionState()
            emo_msg.header.stamp = stamp
            emo_msg.mood = cmd.emotion_mood
            emo_msg.intensity = float(cmd.emotion_intensity)
            emo_msg.person_id = cmd.target_person_id
            emo_msg.intimacy = float(self.adapter.aggregator.emotion.intimacy)
            self.pub_emotion.publish(emo_msg)
            self._last_emotion_key = emo_key
            self._last_emotion_pub_sec = now_sec

        # 2) /robot/expression: publish on change (transient_local)
        expr_target = "" if cmd.target_person_id == "unknown" else cmd.target_person_id
        expr_key = (cmd.esp32_expression, cmd.robot_gesture, cmd.robot_gaze, expr_target)
        if expr_key != self._last_expr_key:
            expr_msg = Expression()
            expr_msg.header.stamp = stamp
            expr_msg.face = cmd.esp32_expression
            expr_msg.gesture = cmd.robot_gesture
            expr_msg.gaze = cmd.robot_gaze
            expr_msg.target_person_id = expr_target
            self.pub_expression.publish(expr_msg)
            self._last_expr_key = expr_key

        # 3) /emotion/action: publish when action type changes (avoid spamming Nav2 / Kanana)
        if cmd.robot_action_type and cmd.robot_action_type != self._last_action_type:
            act_msg = RobotAction()
            act_msg.header.stamp = stamp
            act_msg.action_id = (uuid.uuid4().int & 0xFFFFFFFF) or 1
            act_msg.type = cmd.robot_action_type
            act_msg.target_person_id = cmd.target_person_id
            cam = self.adapter.aggregator.camera
            if cmd.robot_action_type == RobotAction.APPROACH and cam.position_xyz is not None:
                pt = PointStamped()
                pt.header.stamp = stamp
                pt.header.frame_id = cam.frame_id
                pt.point.x, pt.point.y, pt.point.z = cam.position_xyz
                act_msg.target_point = pt
            self.pub_action.publish(act_msg)
            self._last_action_type = cmd.robot_action_type


def main() -> None:  # pragma: no cover
    if not HAS_ROS2:
        raise RuntimeError("rclpy / care_interfaces not found. Run in ROS 2 Jazzy workspace.")
    rclpy.init()
    node = CarePolicyNode()
    try:
        rclpy.spin(node)
    finally:
        node.adapter.flush_transitions()
        node.destroy_node()
        rclpy.shutdown()
