"""ROS 2 Jazzy Policy Node bridging D435/STM32/ESP32/RPi/Mic to ONNX/TRT + SafetyShield.

Can be imported on Windows without rclpy installed to test `PolicyRuntimeAdapter`,
and executed directly on Ubuntu 24.04 / Jetson Orin Nano with ROS 2 Jazzy.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

from rl_training.common.safety_shield import SafetyShield
from rl_training.common.schema import (
    TOTAL_ACTION_DIM,
    CameraPerceptionPacket,
    EmotionInternalState,
    Esp32FacePacket,
    MicInteractionPacket,
    RobotCommand,
    RpiBasePacket,
    Stm32BodyPacket,
    decode_raw_action,
)
from rl_training.common.state_aggregator import StateAggregator

try:  # Guard ROS 2 imports so Windows development/testing works without rclpy
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    HAS_ROS2 = True
except ImportError:  # pragma: no cover - exercised on Windows host
    HAS_ROS2 = False
    Node = object  # type: ignore[misc, assignment]


class PolicyRuntimeAdapter:
    """Framework-agnostic 10 Hz inference + Shadow Mode + RLPD transition logger."""

    def __init__(
        self,
        onnx_path: Path,
        shadow_mode: bool = True,
        log_dir: Path | None = None,
        providers: list[str] | None = None,
    ) -> None:
        self.aggregator = StateAggregator()
        self.shield = SafetyShield()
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
        self._prev_depth: np.ndarray | None = None
        self._prev_raw_action: np.ndarray | None = None
        self._transitions: dict[str, list[np.ndarray | float]] = {
            "obs": [],
            "action": [],
            "reward_proxy": [],
            "next_obs": [],
        }

    def step(self, now_sec: float) -> RobotCommand:
        """Run one 10 Hz whiteboard snapshot -> ONNX inference -> SafetyShield cycle."""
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
        """Simple anonymized reward proxy logged for offline RLPD fine-tuning."""
        r = 0.0
        if cmd.emergency_fall_alert:
            r += 0.5
        if cmd.override_reason == "RPI_LIDAR_MIN_DIST":
            r -= 1.0
        if self.aggregator.esp32.head_touch or self.aggregator.stm32.body_touch:
            r += 0.5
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


class CarePolicyNode(Node):  # pragma: no cover - requires ROS 2 Jazzy runtime
    """ROS 2 Jazzy node connecting Orin topics with PolicyRuntimeAdapter."""

    def __init__(self) -> None:
        if not HAS_ROS2:
            raise RuntimeError("rclpy is not available. Run inside ROS 2 Jazzy (Ubuntu/Orin/WSL2).")
        super().__init__("care_rl_policy")

        self.declare_parameter("onnx_path", "models/storm_policy.onnx")
        self.declare_parameter("shadow_mode", True)
        self.declare_parameter("rlpd_log_dir", "logs/rlpd")
        self.declare_parameter("tick_hz", 10.0)

        onnx_path = Path(str(self.get_parameter("onnx_path").value))
        shadow_mode = bool(self.get_parameter("shadow_mode").value)
        log_dir = Path(str(self.get_parameter("rlpd_log_dir").value))
        tick_hz = float(self.get_parameter("tick_hz").value)

        self.adapter = PolicyRuntimeAdapter(onnx_path=onnx_path, shadow_mode=shadow_mode, log_dir=log_dir)

        qos_sensor = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.VOLATILE,
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
        )
        qos_event = QoSProfile(
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE,
            history=HistoryPolicy.KEEP_LAST,
            depth=10,
        )
        qos_state = QoSProfile(
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
            history=HistoryPolicy.KEEP_LAST,
            depth=5,
        )

        # Subscriptions (JSON bridge placeholders until care_interfaces msgs are finalized)
        self.create_subscription(String, "/perception/person_json", self._on_camera, qos_sensor)
        self.create_subscription(String, "/perception/fall_json", self._on_fall, qos_state)
        self.create_subscription(String, "/hardware/stm32_json", self._on_stm32, qos_event)
        self.create_subscription(String, "/hardware/esp32_json", self._on_esp32, qos_event)
        self.create_subscription(String, "/navigation/rpi_json", self._on_rpi, qos_sensor)
        self.create_subscription(String, "/interaction/mic_json", self._on_mic, qos_event)

        self.pub_action = self.create_publisher(String, "/emotion/action_json", qos_state)
        self.pub_shadow = self.create_publisher(String, "/rl/shadow_decision", qos_event)

        self.create_timer(1.0 / tick_hz, self._on_tick)
        self.get_logger().info(f"CarePolicyNode started (shadow_mode={shadow_mode}, onnx={onnx_path})")

    def _now_sec(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    def _on_camera(self, msg: Any) -> None:
        data = json.loads(msg.data)
        self.adapter.aggregator.update_camera(CameraPerceptionPacket(stamp=self._now_sec(), **data))

    def _on_fall(self, msg: Any) -> None:
        data = json.loads(msg.data)
        cam = self.adapter.aggregator.camera
        cam.stamp = self._now_sec()
        cam.fall_prob = float(data.get("fall_prob", cam.fall_prob))
        cam.torso_angle_deg = float(data.get("torso_angle_deg", cam.torso_angle_deg))
        cam.fall_hold_sec = float(data.get("fall_hold_sec", cam.fall_hold_sec))

    def _on_stm32(self, msg: Any) -> None:
        data = json.loads(msg.data)
        self.adapter.aggregator.update_stm32(Stm32BodyPacket(stamp=self._now_sec(), **data))

    def _on_esp32(self, msg: Any) -> None:
        data = json.loads(msg.data)
        self.adapter.aggregator.update_esp32(Esp32FacePacket(stamp=self._now_sec(), **data))

    def _on_rpi(self, msg: Any) -> None:
        data = json.loads(msg.data)
        self.adapter.aggregator.update_rpi(RpiBasePacket(stamp=self._now_sec(), **data))

    def _on_mic(self, msg: Any) -> None:
        data = json.loads(msg.data)
        self.adapter.aggregator.update_mic(MicInteractionPacket(stamp=self._now_sec(), **data))

    def _on_tick(self) -> None:
        cmd = self.adapter.step(self._now_sec())
        payload = String()
        payload.data = json.dumps(
            {
                "intent": cmd.intent.name,
                "stop_wheels": cmd.stop_wheels,
                "target_dist_m": cmd.target_dist_m,
                "neck_yaw_rad": cmd.neck_yaw_rad,
                "neck_pitch_rad": cmd.neck_pitch_rad,
                "esp32_expression": cmd.esp32_expression,
                "trigger_kanana_proactive": cmd.trigger_kanana_proactive,
                "emergency_fall_alert": cmd.emergency_fall_alert,
                "override_reason": cmd.override_reason,
            }
        )
        self.pub_shadow.publish(payload)
        if not self.adapter.shadow_mode:
            self.pub_action.publish(payload)


def main() -> None:  # pragma: no cover
    if not HAS_ROS2:
        raise RuntimeError("rclpy not found. Run in ROS 2 Jazzy environment.")
    rclpy.init()
    node = CarePolicyNode()
    try:
        rclpy.spin(node)
    finally:
        node.adapter.flush_transitions()
        node.destroy_node()
        rclpy.shutdown()
