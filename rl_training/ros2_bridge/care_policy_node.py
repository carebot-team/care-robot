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
import math
import time
import uuid
from collections import Counter, deque
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

from rl_training.common.affective_model import PersonCue, ProbabilisticAffectiveEngine
from rl_training.common.organic_emotions import OrganicEmotionEngine
from rl_training.common.safety_shield import SafetyShield
from rl_training.common.schema import (
    DEPTH_GRID_SIZE,
    ESP32_FACES,
    GEMMA_SCHEMA_VERSION,
    NUM_INTENTS,
    QWEN_SCENE_ACTIONS,
    TOTAL_ACTION_DIM,
    CameraPerceptionPacket,
    EmotionInternalState,
    Esp32FacePacket,
    MicInteractionPacket,
    RobotCommand,
    RpiBasePacket,
    Stm32BodyPacket,
    analyze_command_utterance,
    camera_optical_to_polar,
    classify_social_feedback,
    classify_utterance_sentiment,
    decode_raw_action,
    is_name_call,
    parse_gemma_scene_context,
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
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import JointState, LaserScan
    from std_msgs.msg import Float32, String

    try:
        from nav2_msgs.msg import SpeedLimit

        HAS_NAV2_SPEED_LIMIT = True
    except ImportError:
        SpeedLimit = None  # type: ignore[assignment]
        HAS_NAV2_SPEED_LIMIT = False

    HAS_ROS2 = True
except ImportError:  # pragma: no cover - Windows host without rclpy
    HAS_ROS2 = False
    HAS_NAV2_SPEED_LIMIT = False
    Odometry = None  # type: ignore[assignment]
    SpeedLimit = None  # type: ignore[assignment]
    Node = object  # type: ignore[misc, assignment]


# care_hardware/servo_motion.py joints. Yaw + is left on both sides, but + tilt looks DOWN there and UP in the policy
NECK_PAN_JOINT = "neck_pan_joint"
NECK_TILT_JOINT = "neck_tilt_joint"
# servo_node puts this in /joint_states header.frame_id when it has no motors: the camera did not really turn
MOCK_SERVO_FRAME = "mock_servo"
# person_approach.py never stops closer than this
MIN_APPROACH_DIST_M = 0.7

# Official Expression.msg / care_hardware/servo_motion.py gesture vocabulary (6 gestures)
ROS_EXPRESSION_GESTURES = frozenset({"none", "nod", "shake", "wave", "flap", "droop"})
_ROS_GESTURE_FALLBACK = {
    "flinch": "droop",
    "cover_eyes": "droop",
    "tremble": "droop",
}


def normalize_ros_expression_face(face: str) -> str:
    """Ensure /robot/expression face is always in the 17 official ESP32 expressions."""
    return face if face in ESP32_FACES else "neutral"


def normalize_ros_expression_gesture(gesture: str) -> str:
    """Map RL-extended gestures to the 6 official Expression.msg / servo_node gestures."""
    if gesture in ROS_EXPRESSION_GESTURES:
        return gesture
    return _ROS_GESTURE_FALLBACK.get(gesture, "none")


def parse_noise_event_payload(raw_json: str) -> tuple[float, float] | None:
    """Parse /audio/noise_event JSON safely; returns (level, bearing_rad) or None if invalid."""
    try:
        payload = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict) or "level" not in payload:
        return None
    try:
        level = float(payload["level"])
    except (TypeError, ValueError):
        return None
    if not math.isfinite(level):
        return None
    raw_bearing = payload.get("bearing_rad", 0.0)
    if raw_bearing is None:
        bearing_rad = 0.0
    else:
        try:
            bearing_rad = float(raw_bearing)
        except (TypeError, ValueError):
            bearing_rad = 0.0
        if not math.isfinite(bearing_rad):
            bearing_rad = 0.0
    return level, bearing_rad


def parse_audio_doa_payload(raw_json: str) -> tuple[float, float] | None:
    """Parse /audio/doa JSON safely; returns (bearing_rad, noise_level) or None if invalid."""
    try:
        payload = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict) or "bearing_rad" not in payload:
        return None
    try:
        bearing_rad = float(payload["bearing_rad"])
    except (TypeError, ValueError):
        return None
    if not math.isfinite(bearing_rad):
        return None
    raw_level = payload.get("level", 0.42)
    if raw_level is None:
        noise_level = 0.42
    else:
        try:
            noise_level = float(raw_level)
        except (TypeError, ValueError):
            noise_level = 0.42
        if not math.isfinite(noise_level):
            noise_level = 0.42
    return bearing_rad, noise_level


def can_publish_approach(
    cam: CameraPerceptionPacket, now_sec: float, max_age_sec: float = 2.0
) -> bool:
    """Check whether camera person pose is fresh and finite for care_navigation/person_approach."""
    if not cam.person_detected or not cam.frame_id or cam.position_xyz is None:
        return False
    if len(cam.position_xyz) != 3:
        return False
    try:
        coords = tuple(float(v) for v in cam.position_xyz)
    except (TypeError, ValueError):
        return False
    if not all(math.isfinite(v) for v in coords):
        return False
    age = now_sec - cam.stamp
    return -0.25 <= age <= max_age_sec


class SteadyFace:
    """Pick the face to show from the 10 Hz stream of chosen faces, so it does not flip back and forth.

    A face stays for at least HOLD_SEC. A resting face then gives way at once, so reactions are not late;
    any other face gives way to the most frequent one of the last WINDOW_SEC.
    """

    WINDOW_SEC = 1.0
    SHARE = 0.6  # a new face needs this share of the window
    HOLD_SEC = 2.0
    STUCK_SEC = 3.0  # with no clear winner, drop a face that was not chosen for this long
    RESTING = frozenset({"neutral", "sleepy", "confused"})
    URGENT = frozenset({"surprised"})  # shown at once

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._recent: deque[tuple[float, str]] = deque()
        self._face: str | None = None
        self._since = 0.0
        self._last_chosen = 0.0
        self._released = False

    def release(self) -> None:
        """Let the next different face through at once (a touch must be answered without waiting for the hold)."""
        self._released = True

    def update(self, face: str, now_sec: float) -> str:
        if self._recent and now_sec < self._recent[-1][0]:
            self.reset()  # the clock went back
        self._recent.append((now_sec, face))
        while now_sec - self._recent[0][0] > self.WINDOW_SEC:
            self._recent.popleft()
        released, self._released = self._released, False
        if self._face is None or (face != self._face and (released or face in self.URGENT)):
            return self._show(face, now_sec)
        if face == self._face:
            self._last_chosen = now_sec
        if now_sec - self._since >= self.HOLD_SEC:
            if self._face in self.RESTING:
                return self._show(face, now_sec) if face != self._face else face
            top, count = Counter(f for _, f in self._recent).most_common(1)[0]
            clear = count >= self.SHARE * len(self._recent)
            if top != self._face and (clear or now_sec - self._last_chosen >= self.STUCK_SEC):
                return self._show(top, now_sec)
        return self._face

    def _show(self, face: str, now_sec: float) -> str:
        self._face, self._since, self._last_chosen = face, now_sec, now_sec
        return face


class UsualValence:
    """The expression model reads some calm faces as negative (measured: about -0.35 for a neutral face).

    Learn each person's usual value while Gemma calls the face neutral, and return the valence relative to it.
    -1, 0 (now the usual face) and +1 keep their meaning, as in the simulator the policy was trained in.
    """

    MIN_SAMPLES = 15  # 3 s at 5 Hz
    RATE = 0.02  # about 10 s at 5 Hz
    LIMIT = 0.6

    def __init__(self) -> None:
        self._usual: dict[str, tuple[float, int]] = {}

    def update(self, person_id: str, valence: float, neutral: bool) -> float:
        if not math.isfinite(valence) or valence == 0.0:
            return 0.0  # Person.msg: exactly 0 means "not measured" (the face is not visible)
        mean, count = self._usual.get(person_id, (0.0, 0))
        if neutral:
            count += 1
            mean += (valence - mean) * max(self.RATE, 1.0 / count)
            self._usual[person_id] = (mean, count)
        if count < self.MIN_SAMPLES:
            return valence
        usual = float(np.clip(mean, -self.LIMIT, self.LIMIT))
        room = 1.0 + usual if valence < usual else 1.0 - usual
        return float(np.clip((valence - usual) / room, -1.0, 1.0))


class ExpressionReply:
    """A short answer to an expression that just appeared: startle along with a surprised face, puzzled at contempt.

    It answers once when the expression appears, and only while the robot has nothing stronger to show.
    """

    REPLIES = {"surprised": ("surprised", 2.5), "contempt": ("confused", 4.0)}
    AGAIN_SEC = 10.0
    QUIET_FACES = frozenset({"neutral", "sleepy", "confused", "happy"})

    def __init__(self) -> None:
        self._seen = ""
        self._reply = ""
        self._until = 0.0
        self._last: dict[str, float] = {}

    def update(self, expression: str, face: str, now_sec: float) -> str:
        if expression != self._seen:
            self._seen = expression
            due = expression in self.REPLIES and now_sec - self._last.get(expression, -1e9) >= self.AGAIN_SEC
            if due:
                self._reply, seconds = self.REPLIES[expression]
                self._until, self._last[expression] = now_sec + seconds, now_sec
        return self._reply if now_sec < self._until and face in self.QUIET_FACES else face


class CryLimit:
    """Cry for a few seconds, then stay sad: a robot that keeps crying is a burden, not a comfort."""

    CRY_SEC = 4.0
    REST_SEC = 20.0

    def __init__(self) -> None:
        self._since: float | None = None

    def update(self, face: str, now_sec: float) -> str:
        if self._since is not None and not 0.0 <= now_sec - self._since < self.CRY_SEC + self.REST_SEC:
            self._since = None
        if face != "cry":
            return face
        if self._since is None:
            self._since = now_sec
        return "cry" if now_sec - self._since < self.CRY_SEC else "sad"


SOOTHING_WORDS = (
    "미안해", "미안하다", "미안합니다", "미안하구나", "미안허", "죄송해", "죄송합니다", "용서해", "내가 잘못", "제가 잘못",
    "화해", "화 풀", "화풀", "삐지지", "삐치지", "사랑해", "고마워", "고맙", "예뻐", "예쁘", "착하", "잘했", "최고",
)


def is_soothing(text: str) -> bool:
    """An apology or kind words said to a sulking robot. Calling its name is not enough."""
    text = text or ""
    return any(word in text for word in SOOTHING_WORDS) and not any(no in text for no in ("안 미안", "안미안"))


class PolicyRuntimeAdapter:
    """Framework-agnostic 10 Hz inference + Shadow Mode + RLPD transition logger."""

    FALL_SUSPECT_DECAY_SEC = 10.0
    STROKE_KEEP_SEC = 3.0
    TOUCH_NOISE_SEC = 1.5  # patting the head is loud for the microphone next to it
    CROWDING_ONCE_SEC = 5.0  # one rush toward the robot spans several camera frames; count it once
    FALL_TAKEN_SEC = 2.0  # fall_response.py shows its worried face at once when it takes a fall
    # Last-resort limit. fall_response.py can take 112 s (approach 60 + check-on 20 + speaking 20 + reply 12),
    # so keep this >= that; matches touch_emotion.py fall_pause_s.
    FALL_CONFIRMED_DECAY_SEC = 120.0
    SITTING_TORSO_DEG = 20.0
    # /perception/scene_context repeats wave/sleepy/head_down at 5 Hz while the latest Gemma answer still says so.
    # Keep it a little longer, so one different answer (about 3-6 s each) does not drop it.
    SCENE_ACTION_HOLD_SEC = 5.0
    # Someone recognized who looks away arrives as "unknown" without a face. Keep who it was while nobody left the view.
    FACELESS_KEEP_SEC = 120.0
    FACELESS_GAP_SEC = 2.0
    # Face recognition also misses someone for a few seconds with the face in view (seen in the Orin log: 3-8 s)
    MISSED_FACE_KEEP_SEC = 10.0
    SAME_PLACE_M = 0.5
    NECK_STATE_SEC = 0.5  # /joint_states comes at 30 Hz
    REACTION_HOLD_SEC = 6.0  # how long a touch, words or a tilt shows on the face (touch_rules.py: 3-8 s)

    def __init__(
        self,
        onnx_path: Path,
        shadow_mode: bool = True,
        delegate_confirmed_fall: bool = True,
        log_dir: Path | None = None,
        providers: list[str] | None = None,
        num_threads: int = 2,
        tdmpc2_blend: float | None = None,
    ) -> None:
        self.aggregator = StateAggregator()
        self.shield = SafetyShield(delegate_confirmed_fall=delegate_confirmed_fall)
        self.affective = ProbabilisticAffectiveEngine()
        self.organic_emotions = OrganicEmotionEngine()
        self._latest_people_cues: list[PersonCue] = []
        self._latest_people_ids: list[str] = []
        self._last_aff_sec: float | None = None
        self._last_person_dist: dict[str, tuple[float, float]] = {}  # pid -> (dist_m, stamp)
        self._tentative_identity: tuple[str, float, float, float] | None = None  # (pid, x, y, stamp)
        self._last_mismatch_stamp: float = -100.0
        self._last_mismatch_from: str = ""
        self._latest_doa_bearing: tuple[float, float] | None = None  # (bearing_rad, stamp)
        self._fall_event_stamp: float = -1000.0
        self._fall_face_sec: float = -1000.0  # when fall_response.py last showed its worried face
        self._body_touch_sec: float = -1000.0
        self._tilt_sec: float = -1000.0
        self._organic_sec: float = -1000.0
        self._steady_face = SteadyFace()
        self._cry_limit = CryLimit()
        self._expression_reply = ExpressionReply()
        self._contempt_sec = -1000.0
        self._usual_valence = UsualValence()
        self._last_known: tuple[str, float, float] | None = None  # (person_id, recognized at, still in view at)
        self._last_place: tuple[float, float] | None = None  # (x, z) with the head turned forward
        self.shadow_mode = shadow_mode
        self.log_dir = log_dir

        avail = ort.get_available_providers()
        chosen = providers or (
            # Take only the GPU memory it needs: on the Orin the GPU shares memory with everything else
            [("CUDAExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"}), "CPUExecutionProvider"]
            if "CUDAExecutionProvider" in avail
            else ["CPUExecutionProvider"]
        )
        # By default ONNX Runtime takes every core and busy-waits between ticks (357 % CPU on the Orin Nano),
        # which starves the camera, face and conversation nodes.
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, int(num_threads))
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(onnx_path.as_posix(), sess_options=options, providers=chosen)
        self.input_names = {inp.name: inp.shape for inp in self.session.get_inputs()}
        state_shape = self.input_names.get("state")
        self.expected_state_dim = (
            int(state_shape[1]) if (state_shape and len(state_shape) >= 2 and isinstance(state_shape[1], int)) else None
        )
        hist_shape = self.input_names["token_history"]
        self.context_len = int(hist_shape[1])
        self.d_model = int(hist_shape[2])
        self.use_depth_cnn = "depth_grid" in self.input_names
        self.has_prior_input = "prev_prior_logits" in self.input_names
        if self.has_prior_input:
            p_shape = self.input_names["prev_prior_logits"]
            self.prev_prior_logits = np.zeros((1, int(p_shape[1]), int(p_shape[2])), dtype=np.float32)
        else:
            self.prev_prior_logits = np.zeros((1, 16, 16), dtype=np.float32)

        # Only files exported with --with-tdmpc2 have these inputs; a STORM-only file runs as before
        self.has_tdmpc2 = "mppi_noise" in self.input_names
        self.tdmpc2_blend = 0.0
        self.tdmpc2_change = np.zeros(TOTAL_ACTION_DIM - NUM_INTENTS, dtype=np.float32)  # what it changed last tick
        if self.has_tdmpc2:
            trained_blend = float(self.session.get_modelmeta().custom_metadata_map.get("mppi_blend", 0.0))
            self.tdmpc2_blend = float(np.clip(trained_blend if tdmpc2_blend is None else tdmpc2_blend, 0.0, 1.0))
            self._mppi_rng = np.random.default_rng()

        self.prev_action = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
        self.token_history = np.zeros((1, self.context_len, self.d_model), dtype=np.float32)
        self._tick_count: int = 0
        self._last_odom_sec: float | None = None

        self._prev_obs: np.ndarray | None = None
        self._prev_raw_action: np.ndarray | None = None
        self._last_chat_time_sec: float = -3600.0
        self._last_crowding_sec: float = -1000.0
        self._stroke_sec: float = -1000.0
        self._touch_sec: float = -1000.0
        self._hurt: dict[str, tuple[float, float]] = {}  # person_id -> (intimacy, trust) before the first insult
        self._scene_context: tuple[float, str, str] | None = None  # (stamp, person_id, action)
        self._torso: tuple[float, float] | None = None  # (stamp, torso angle in deg from the pose model)
        self._neck_sec: float = -1000.0  # when /joint_states last had the neck
        self._posture: tuple[float, str] | None = None  # (stamp, "standing"/"sitting"/"lying" from Gemma)
        self._transitions: dict[str, list[np.ndarray | float]] = {
            "obs": [],
            "action": [],
            "reward_proxy": [],
            "next_obs": [],
        }

    def _expire_stale_fall(self, now_sec: float) -> None:
        """Auto-expire one-shot /perception/fall events so policy publishing resumes after fall handling."""
        cam = self.aggregator.camera
        if cam.fall_level not in ("suspect", "confirmed"):
            return
        if self._fall_event_stamp < -500.0:
            return
        ttl = self.FALL_CONFIRMED_DECAY_SEC if cam.fall_level == "confirmed" else self.FALL_SUSPECT_DECAY_SEC
        elapsed = now_sec - self._fall_event_stamp
        # fall_response.py ignores a new fall of someone it has just finished with. Waiting for it would freeze the face.
        ignored = cam.fall_level == "confirmed" and elapsed > self.FALL_TAKEN_SEC and not self._fall_face_seen()
        if ignored or elapsed < -0.05 or elapsed > ttl:
            cam.fall_level = ""
            cam.fall_prob = 0.0
            cam.fall_hold_sec = 0.0
            self._fall_event_stamp = -1000.0

    def see_fall_face(self, now_sec: float) -> None:
        self._fall_face_sec = now_sec

    def _fall_face_seen(self) -> bool:
        """fall_response.py took this fall. Its face and the fall event may arrive in either order."""
        return self._fall_face_sec >= self._fall_event_stamp - 0.5

    def end_fall(self, now_sec: float) -> None:
        """fall_response.py went back to neutral: the fall is over, so do not wait for the time limit."""
        cam = self.aggregator.camera
        # Our own neutral, sent just before the fall, may arrive late: wait for the worried face or for a second
        if cam.fall_level == "confirmed" and (self._fall_face_seen() or now_sec - self._fall_event_stamp >= 1.0):
            cam.fall_level = ""
            cam.fall_prob = 0.0
            cam.fall_hold_sec = 0.0
            self._fall_event_stamp = -1000.0

    def _settle_reactions(self, now_sec: float, dt: float) -> None:
        """Let one-shot reactions fade, so the face returns to normal after a touch or an utterance."""
        agg = self.aggregator
        if agg.esp32.head_touch and now_sec - agg.esp32.stamp > self.REACTION_HOLD_SEC:
            agg.esp32.head_touch = False
            agg.esp32.touch_gesture = "none"
        if agg.stm32.body_touch and now_sec - self._body_touch_sec > self.REACTION_HOLD_SEC:
            agg.stm32.body_touch = False
            agg.stm32.touch_gesture = "none"
        if now_sec - agg.mic.utterance_stamp > agg.UTTERANCE_DECAY_SEC:
            agg.mic.utterance_sentiment = 0.0
        if agg.last_organic_emotion is not None and now_sec - self._organic_sec > self.REACTION_HOLD_SEC:
            # Nothing steps this engine here, so its values would never decay by themselves
            self.organic_emotions.reset()
            agg.last_organic_emotion = None
        rest = EmotionInternalState()
        keep = math.exp(-dt / self.REACTION_HOLD_SEC)
        agg.emotion.joy = rest.joy + (agg.emotion.joy - rest.joy) * keep
        agg.emotion.gloom = rest.gloom + (agg.emotion.gloom - rest.gloom) * keep

    def _keep_identity(self, now_sec: float, people: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A lone "unknown" right after a recognized person is that person, not a stranger to be wary of."""
        if len(people) != 1:
            if people:
                self._last_known = None  # cannot tell who is who once their faces are gone
            return people
        person = people[0]
        pid, conf = str(person.get("person_id", "unknown")), float(person.get("id_confidence", 0.0))
        x, z, yaw = float(person.get("x", 0.0)), float(person.get("z", 5.0)), self._neck_yaw(now_sec)
        # Seen from the body, so turning the head does not look like the person moved
        place = (x * math.cos(yaw) - z * math.sin(yaw), x * math.sin(yaw) + z * math.cos(yaw))
        faceless = not all(map(math.isfinite, place))  # people_tracker sends NaN without a face
        moved = 0.0 if faceless or self._last_place is None else math.dist(place, self._last_place)
        if not faceless:
            self._last_place = place
        if pid != "unknown" and conf >= 0.45:
            self._last_known = (pid, now_sec, now_sec)
        elif pid == "unknown" and self._last_known is not None:
            known, face_at, view_at = self._last_known
            keep = self.FACELESS_KEEP_SEC if faceless else self.MISSED_FACE_KEEP_SEC
            if not faceless and (moved > self.SAME_PLACE_M or now_sec - face_at > keep):
                self._last_known = None  # a face that stays unrecognized or appears elsewhere: really someone else
            elif 0.0 <= now_sec - view_at <= self.FACELESS_GAP_SEC and now_sec - face_at <= keep:
                self._last_known = (known, face_at, now_sec)
                return [dict(person, person_id=known, id_confidence=0.5, face_visible=False)]
        return people

    def ingest_person_array(
        self,
        now_sec: float,
        frame_id: str,
        people: list[dict[str, Any]],
    ) -> None:
        """Convert care_interfaces/PersonArray fields into CameraPerceptionPacket."""
        self._expire_stale_fall(now_sec)
        people = self._keep_identity(now_sec, people)
        prev = self.aggregator.camera
        if not people:
            self._latest_people_cues = []
            self._latest_people_ids = []
            self.aggregator.update_camera(
                CameraPerceptionPacket(
                    stamp=now_sec,
                    person_detected=False,
                    num_people=0,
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
        # The camera turns with the head. The policy was trained on the direction seen from the body.
        bearing_rad += self._neck_yaw(now_sec)
        pid = str(primary.get("person_id", "unknown"))
        conf = float(primary.get("id_confidence", 0.0))
        face_visible = bool(primary.get("face_visible", conf >= 0.45 or pid == "unknown"))
        raw_app = primary.get("appearance_sig") or primary.get("appearance_emb")
        app_sig = tuple(float(v) for v in raw_app) if raw_app is not None else None
        identity_source = "face_verified" if (face_visible and (pid != "unknown" or conf >= 0.45)) else "unverified"
        identity_mismatch = False
        mismatched_from = ""

        # Appearance Re-ID continuation + lookalike mismatch correction (works seamlessly if perception provides appearance_emb)
        if not face_visible and app_sig is not None:
            matched_pid, sim = self.aggregator.match_person_by_appearance(app_sig)
            if matched_pid != "unknown":
                pid = matched_pid
                conf = float(np.clip(0.55 + 0.23 * sim, 0.55, 0.78))
                identity_source = "appearance_inferred"
                self._tentative_identity = (matched_pid, px, pz, now_sec)
        elif face_visible:
            if (
                self._tentative_identity is not None
                and 0.0 <= (now_sec - self._tentative_identity[3]) <= 4.0
                and self._tentative_identity[0] != "unknown"
                and pid != self._tentative_identity[0]
            ):
                identity_mismatch = True
                mismatched_from = self._tentative_identity[0]
                self._last_mismatch_stamp = now_sec
                self._last_mismatch_from = mismatched_from
                self._tentative_identity = None
                self.aggregator.update_wm_surprise(0.95, alpha=0.65)
                self.aggregator.emotion.caution = float(
                    np.clip(self.aggregator.emotion.caution + (0.42 if pid == "unknown" else 0.22), 0.0, 1.0)
                )
            elif pid != "unknown" and conf >= 0.45:
                self._tentative_identity = None
                if app_sig is not None:
                    self.aggregator.register_person_appearance(pid, app_sig)
        if not identity_mismatch and 0.0 <= (now_sec - self._last_mismatch_stamp) <= 2.5:
            identity_mismatch = True
            mismatched_from = self._last_mismatch_from
        emo_name = str(primary.get("face_emotion", "unknown"))
        act_name = str(primary.get("action", "none"))
        # Merge recent /perception/scene_context action (wave/sleepy/head_down) if person matches
        if self._scene_context is not None:
            sc_stamp, sc_pid, sc_act = self._scene_context
            if sc_pid == pid and act_name != "other" and now_sec > sc_stamp:
                # people_tracker sends "other" while wave/sleepy/head_down lasts; any other value means it is over
                self._scene_context = None
            elif (now_sec - sc_stamp) <= self.SCENE_ACTION_HOLD_SEC and sc_pid == pid and sc_act in QWEN_SCENE_ACTIONS:
                act_name = sc_act
        valence = self._usual_valence.update(
            pid, float(primary.get("valence", 0.0)), neutral=emo_name == "neutral" and face_visible and act_name == "none"
        )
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
        # Build continuous PersonCue field for ALL detected people (familiar + stranger composition)
        cues: list[PersonCue] = []
        for p_item in people:
            p_dist, _ = camera_optical_to_polar(
                float(p_item.get("x", 0.0)), float(p_item.get("y", 0.0)), float(p_item.get("z", 5.0))
            )
            p_id = str(p_item.get("person_id", "unknown"))
            p_conf = float(p_item.get("id_confidence", 0.0))
            p_int, p_f = self.aggregator.get_person_memory(p_id, face_match_conf=p_conf)
            p_stranger = p_id == "unknown" or p_conf < 0.45
            cues.append(PersonCue(intimacy=p_int, familiarity=p_f, distance_m=p_dist, is_stranger=p_stranger))
        self._latest_people_cues = cues
        self._latest_people_ids = [str(p_item.get("person_id", "unknown")) for p_item in people]

        # Update per-person intimacy & familiarity dynamically (acquaintance time & rude intrusive approach check!)
        intimacy, p_fam = self.aggregator.get_person_memory(pid, face_match_conf=conf)
        prev_rec = self._last_person_dist.get(pid)
        if pid == "unknown" and len(people) > 1:
            # Two strangers share the name "unknown": switching between them would look like one rushing in
            self._last_person_dist.pop(pid, None)
            prev_rec = None
        if prev_rec is not None:
            dt_p = max(0.02, now_sec - prev_rec[1])
            closing_mps = (prev_rec[0] - dist_m) / dt_p
            # A registered person who leans in is not rude. Counting that made the robot wary of its own family.
            registered = pid != "unknown" and conf >= 0.45 and not pid.startswith("guest_")
            crowding = dt_p <= 1.5 and closing_mps >= 0.55 and dist_m <= 0.72 and not registered
            if crowding and now_sec - self._last_crowding_sec >= self.CROWDING_ONCE_SEC:
                self._last_crowding_sec = now_sec
                intimacy, p_fam, imp = self.aggregator.record_social_interaction(
                    pid, "rude_approach", intensity=1.0, dt=dt_p
                )
                self.aggregator.emotion.caution = float(np.clip(self.aggregator.emotion.caution + imp, 0.0, 1.0))
            elif pid != "unknown" and conf >= 0.45 and dist_m <= 2.6 and dt_p <= 1.5:
                intimacy, p_fam, _ = self.aggregator.record_social_interaction(
                    pid, "calm_presence", intensity=1.0, dt=dt_p
                )
        elif pid != "unknown" and conf >= 0.45:
            intimacy, p_fam, _ = self.aggregator.record_social_interaction(
                pid, "calm_presence", intensity=1.0, dt=0.1
            )
        if pid != "unknown" or len(people) == 1:
            self._last_person_dist[pid] = (dist_m, now_sec)
        self.aggregator.emotion.intimacy = intimacy
        self.aggregator.emotion.person_familiarity = p_fam

        self.aggregator.update_camera(
            CameraPerceptionPacket(
                stamp=now_sec,
                person_detected=True,
                num_people=len(people),
                person_id=pid,
                rel_dist_m=dist_m,
                bearing_rad=bearing_rad,
                position_xyz=(px, py, pz),
                frame_id=frame_id or prev.frame_id,
                face_match_conf=conf,
                face_emotion=emo_name,
                qwen_action=act_name,
                valence=valence,
                arousal=arousal,
                fall_prob=prev.fall_prob,
                fall_level=prev.fall_level,
                fall_hold_sec=prev.fall_hold_sec,
                torso_angle_deg=self._torso_angle(now_sec),
                appearance_sig=app_sig,
                identity_source=identity_source,
                identity_mismatch=identity_mismatch,
                mismatched_from_pid=mismatched_from,
                depth_grid=prev.depth_grid,
            )
        )

    def ingest_neck(self, now_sec: float, names: list[str], positions: list[float]) -> None:
        """Ingest the real neck angles from `/joint_states` (the wheels use the same topic, so look up by name)."""
        joints = dict(zip(names, positions))
        pan, tilt = joints.get(NECK_PAN_JOINT), joints.get(NECK_TILT_JOINT)
        if pan is None or tilt is None or not (np.isfinite(pan) and np.isfinite(tilt)):
            return
        self._neck_sec = now_sec
        self.aggregator.emotion.neck_yaw_rad = float(pan)
        self.aggregator.emotion.neck_pitch_rad = -float(tilt)

    def neck_known(self, now_sec: float) -> bool:
        """True while the servo node reports the neck angle. Without it the head is taken as facing forward."""
        return now_sec - self._neck_sec <= self.NECK_STATE_SEC

    def _neck_yaw(self, now_sec: float) -> float:
        return self.aggregator.emotion.neck_yaw_rad if self.neck_known(now_sec) else 0.0

    def ingest_posture(self, now_sec: float, torso_angle_deg: float) -> None:
        """Ingest `/perception/posture` (5 Hz torso tilt: 0 = upright, 90 = lying) for obs[9]."""
        if not np.isfinite(torso_angle_deg):
            return
        self._torso = (now_sec, float(np.clip(torso_angle_deg, 0.0, 90.0)))
        if self.aggregator.camera.person_detected:
            self.aggregator.camera.torso_angle_deg = self._torso_angle(now_sec)

    def _torso_angle(self, now_sec: float) -> float:
        """Measured torso tilt (at most 1 s old). A person sitting toward the camera also measures ~0 deg,
        so a recent Gemma "sitting" raises it to SITTING_TORSO_DEG, far below the fall range (~80 deg)."""
        angle = self._torso[1] if self._torso is not None and now_sec - self._torso[0] <= 1.0 else 0.0
        if self._posture is not None and self._posture[1] == "sitting" and now_sec - self._posture[0] <= 12.0:
            angle = max(angle, self.SITTING_TORSO_DEG)
        return angle

    def ingest_scene_context(self, now_sec: float, payload: dict[str, Any]) -> None:
        """Ingest `/perception/scene_context` (or `/perception/gemma_context`) JSON.

        100% backward-compatible with legacy `{person_id, action, event}` AND supports full
        `gemma_scene_v2` payloads (room_type, fall_assessment, owner_visitor_rapport,
        scene_social_tone, visual_hazard_score, per-person outfit_tags & daily_memory_note).
        """
        if not isinstance(payload, dict) or not payload:
            return
        if payload.get("expression") == "contempt":
            self._contempt_sec = now_sec
        # Gemma can take seconds to answer, so its values count from when the picture was taken, not from when they arrived
        age = payload.get("age_sec", 0.0)
        age = float(age) if isinstance(age, (int, float)) and math.isfinite(age) else 0.0
        seen_sec = now_sec - max(0.0, age)
        pkt = parse_gemma_scene_context(payload, now_sec=seen_sec)
        last = self.aggregator.gemma
        if "schema_version" not in payload and last.schema_version == GEMMA_SCHEMA_VERSION and last.stamp >= 0.0:
            # The legacy message repeats at 5 Hz without obs[53..59]; it must not erase the last gemma_scene_v2 values.
            vlm_res = {"filtered_non_real": False}
        else:
            vlm_res = self.aggregator.update_gemma_vlm(pkt, now_sec=seen_sec)
        if "posture" in payload:
            self._posture = (seen_sec, str(payload["posture"]))

        pid = pkt.person_id
        act = pkt.action
        cam = self.aggregator.camera

        # Filter TV screen / poster / mirror reflection false positives flagged by Gemma VLM
        if vlm_res["filtered_non_real"] and not pkt.is_real_person and cam.face_match_conf < 0.45:
            cam.person_detected = False
            cam.num_people = 0
            cam.person_id = "unknown"
            return

        if act in QWEN_SCENE_ACTIONS and pid != "unknown":
            self._scene_context = (now_sec, pid, act)
        if cam.person_detected and (cam.person_id == pid or pid == "unknown"):
            if act in QWEN_SCENE_ACTIONS or (act != "none" and cam.qwen_action in ("none", "other")):
                cam.qwen_action = act
            if act == "sleepy":
                cam.arousal = 0.08
            elif act == "wave":
                cam.arousal = 0.78
            # If Gemma matched today's memorized outfit while face is occluded/back-turned, reinforce Re-ID!
            matched_pid = str(vlm_res.get("matched_person_id", "unknown"))
            app_match = float(vlm_res.get("vlm_appearance_match", 0.0))
            if cam.person_id == "unknown" and matched_pid != "unknown" and app_match >= 0.84:
                cam.person_id = matched_pid
                cam.identity_source = "appearance_inferred"
                cam.face_match_conf = max(cam.face_match_conf, float(np.clip(app_match * 0.78, 0.50, 0.78)))
                intimacy, p_fam = self.aggregator.get_person_memory(matched_pid, face_match_conf=cam.face_match_conf)
                self.aggregator.emotion.intimacy = intimacy
                self.aggregator.emotion.person_familiarity = p_fam

        # Apply Gemma visual rapport/tension impulse smoothly to caution
        if pkt.owner_visitor_rapport >= 0.50:
            self.aggregator.emotion.caution = float(np.clip(self.aggregator.emotion.caution - 0.08, 0.0, 1.0))
        elif pkt.owner_visitor_rapport <= -0.50 or pkt.scene_social_tone <= -0.60:
            self.aggregator.emotion.caution = float(np.clip(self.aggregator.emotion.caution + 0.12, 0.0, 1.0))

    def ingest_fall_event(
        self, now_sec: float, level: str, confidence: float, person_id: str, xyz: tuple[float, float, float]
    ) -> None:
        self._expire_stale_fall(now_sec)
        cam = self.aggregator.camera
        if level in ("", "none"):
            cam.fall_level = ""
            cam.fall_prob = 0.0
            cam.fall_hold_sec = 0.0
            self._fall_event_stamp = -1000.0
            return
        if level == "suspect" and cam.fall_level == "confirmed":
            return  # a weaker event must not end the yield to fall_response.py
        if level in ("suspect", "confirmed"):
            cam.person_detected = True
            if level == cam.fall_level == "confirmed" and self._fall_face_seen():
                self._fall_face_sec = now_sec  # the same fall again while it is being handled
            self._fall_event_stamp = now_sec
        cam.fall_level = level
        conf_val = float(confidence) if math.isfinite(float(confidence)) else 0.0
        cam.fall_prob = max(conf_val, 0.9 if level == "confirmed" else 0.75)
        cam.fall_hold_sec = 2.0 if level == "confirmed" else 0.4
        if person_id:
            cam.person_id = person_id
        if len(xyz) == 3 and all(math.isfinite(float(v)) for v in xyz):
            cam.position_xyz = (float(xyz[0]), float(xyz[1]), float(xyz[2]))
            cam.stamp = now_sec  # only a new position is fresh for can_publish_approach()

    def _make_up(self, pid: str) -> bool:
        """A touch, an apology or kind words end the sulk after an insult. Time alone does not."""
        if pid not in self._hurt:
            return False
        intimacy, trust = self._hurt.pop(pid)
        entry = self.aggregator.person_memory[pid]
        entry["intimacy"] = max(entry["intimacy"], intimacy)
        entry["trust"] = max(entry.get("trust", 0.0), trust)
        entry["negative_events"] = 0.0
        emo, rest = self.aggregator.emotion, EmotionInternalState()
        emo.intimacy = entry["intimacy"]
        emo.gloom = min(emo.gloom, rest.gloom)
        emo.caution = min(emo.caution, 0.10)
        self.affective.reset(init_caution=emo.caution, init_confidence=self.affective.last_snapshot.activity_confidence)
        self.organic_emotions.reset()
        self.aggregator.last_organic_emotion = None
        self.aggregator.mic.utterance_sentiment = max(0.0, self.aggregator.mic.utterance_sentiment)
        return True

    def ingest_touch(self, now_sec: float, part: str, gesture: str) -> None:
        self._steady_face.release()
        self._make_up(self.aggregator.camera.person_id)
        self._touch_sec = now_sec
        self.aggregator.mic.sudden_loud_sound = False  # a touch matters more than a sound a moment ago
        self.aggregator.mic.ambient_noise_level = 0.0
        if gesture == "stroke":
            self._stroke_sec = now_sec
        elif gesture == "tap" and now_sec - self._stroke_sec <= self.STROKE_KEEP_SEC:
            gesture = "stroke"  # short strokes read as taps in between; hearts and smiles must not alternate
        if part == "head":
            self.aggregator.update_esp32(Esp32FacePacket(stamp=now_sec, head_touch=True, touch_gesture=gesture))
        else:
            self._body_touch_sec = now_sec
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
        # Boost internal joy & per-person intimacy on affectionate petting/touch; soothe caution
        emo = self.aggregator.emotion
        emo.joy = min(1.0, emo.joy + (0.15 if gesture == "stroke" else 0.08))
        pid = self.aggregator.camera.person_id
        pet_intensity = 1.0 if gesture == "stroke" else 0.45
        if pid != "unknown":
            intimacy, p_fam, imp = self.aggregator.record_social_interaction(
                pid, "petting", intensity=pet_intensity, dt=0.2
            )
            emo.intimacy = intimacy
            emo.person_familiarity = p_fam
            emo.caution = float(np.clip(emo.caution + imp, 0.0, 1.0))
        else:
            emo.intimacy = min(1.0, emo.intimacy + 0.03 * pet_intensity)
            emo.caution = max(0.0, emo.caution - 0.12)
        emo.gloom = max(0.0, emo.gloom - 0.10)

    def ingest_body_event(self, now_sec: float, kind: str) -> None:
        prev = self.aggregator.stm32
        if kind == "tilted":
            self._tilt_sec = now_sec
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
        self.aggregator.expire_loud_sound(now_sec)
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
                # Only an active bang outlives a state change; a name call is covered by build_observation()
                ambient_noise_level=prev.ambient_noise_level if prev.sudden_loud_sound else 0.0,
                sudden_loud_sound=prev.sudden_loud_sound,
                sound_bearing_rad=prev.sound_bearing_rad,
                loud_sound_stamp=prev.loud_sound_stamp,
                name_call_active=prev.name_call_active,
                name_call_bearing_rad=prev.name_call_bearing_rad,
                name_call_stamp=prev.name_call_stamp,
                caller_hint_id=prev.caller_hint_id,
            )
        )

    def ingest_audio_doa(self, now_sec: float, bearing_rad: float, noise_level: float = 0.42) -> None:
        """Record latest ReSpeaker XVF3800 Direction-of-Arrival angle for wake-word / name-call localization."""
        self._latest_doa_bearing = (float(bearing_rad), float(now_sec))
        if self.aggregator.is_name_call_active(now_sec):
            self.aggregator.mic.name_call_bearing_rad = float(bearing_rad)
            self.aggregator.mic.ambient_noise_level = float(
                np.clip(max(self.aggregator.mic.ambient_noise_level, noise_level), 0.0, 0.60)
            )

    def ingest_utterance(
        self, now_sec: float, text: str, bearing_rad: float | None = None, caller_hint_id: str = "unknown"
    ) -> None:
        self._last_chat_time_sec = now_sec
        sentiment, social_kind = classify_social_feedback(text)
        if social_kind != "verbal_abuse" and is_soothing(text) and self._make_up(self.aggregator.camera.person_id):
            sentiment, social_kind = 1.0, "warm_talk"  # "미안해" alone would count as small talk
        self.aggregator.expire_loud_sound(now_sec)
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
                ambient_noise_level=prev.ambient_noise_level,
                sudden_loud_sound=prev.sudden_loud_sound,
                sound_bearing_rad=prev.sound_bearing_rad,
                loud_sound_stamp=prev.loud_sound_stamp,
                name_call_active=prev.name_call_active,
                name_call_bearing_rad=prev.name_call_bearing_rad,
                name_call_stamp=prev.name_call_stamp,
                caller_hint_id=prev.caller_hint_id,
            )
        )
        if is_name_call(text):
            call_b = bearing_rad
            if call_b is None and self._latest_doa_bearing is not None and (now_sec - self._latest_doa_bearing[1]) <= 2.5:
                call_b = self._latest_doa_bearing[0]
            if call_b is None:
                call_b = self.aggregator.camera.bearing_rad if self.aggregator.camera.person_detected else 0.0
            self.aggregator.record_name_call(
                now_sec=now_sec,
                bearing_rad=float(call_b),
                text=text,
                caller_hint_id=caller_hint_id,
            )
        emo = self.aggregator.emotion
        cmd_info = analyze_command_utterance(text)
        pid = self.aggregator.camera.person_id
        # Ambiguous-speaker attribution on verbal abuse: if multiple people & no unambiguous DOA, pick lower intimacy!
        if social_kind == "verbal_abuse" and len(self._latest_people_ids) >= 2 and bearing_rad is None:
            pid = self.aggregator.attribute_ambiguous_abuse_target(self._latest_people_ids, doa_matched_pid=None)
        sp_intimacy = 0.15 if pid == "unknown" else self.aggregator.get_person_memory(pid, face_match_conf=1.0)[0]

        if social_kind == "verbal_abuse" and pid != "unknown" and pid not in self._hurt:
            self._hurt[pid] = (sp_intimacy, float(self.aggregator.person_memory[pid].get("trust", sp_intimacy)))
        if social_kind != "none":
            intimacy, p_fam, imp = self.aggregator.record_social_interaction(pid, social_kind, intensity=1.0, dt=0.2)
            if pid == self.aggregator.camera.person_id and pid != "unknown":
                emo.intimacy = intimacy
                emo.person_familiarity = p_fam
            emo.caution = float(np.clip(emo.caution + imp, 0.0, 1.0))
        reacted = True
        if social_kind == "verbal_abuse":
            self.organic_emotions.record_verbal_abuse(
                speaker_intimacy=sp_intimacy,
                env_familiarity=emo.env_familiarity,
                crowd_size=max(1, len(self._latest_people_ids)),
            )
            # Without step(), happiness would stay the strongest emotion and an insult would show a happy face
            happy = self.organic_emotions.IDX_HAPPINESS
            self.organic_emotions.emo[happy] = min(float(self.organic_emotions.emo[happy]), 0.20)
            self.organic_emotions.last_snapshot = self.organic_emotions._make_snapshot()  # record_*() leaves it old
        elif social_kind == "warm_talk":
            self.organic_emotions.reset()  # praise right after an insult must not keep the hurt face
            self.organic_emotions.record_praise_or_pet(1.0)
        elif cmd_info["is_command"] or cmd_info["unclear"] or cmd_info["is_unsafe_request"] or cmd_info["condition_count"] >= 3:
            self.organic_emotions.evaluate_command_stance(
                now_sec=now_sec,
                speaker_intimacy=sp_intimacy,
                condition_count=int(cmd_info["condition_count"]),
                is_unsafe=bool(cmd_info["is_unsafe_request"]),
                unclear=bool(cmd_info["unclear"]),
                stochastic=True,
            )
        else:
            reacted = False
        if reacted:
            self.aggregator.last_organic_emotion = self.organic_emotions.last_snapshot
            self._organic_sec = now_sec
        if sentiment > 0.2:
            emo.joy = min(1.0, emo.joy + 0.12)
            emo.gloom = max(0.0, emo.gloom - 0.08)
        elif sentiment < -0.2:
            emo.gloom = min(1.0, emo.gloom + (0.22 if social_kind == "verbal_abuse" else 0.14))
            emo.joy = max(0.0, emo.joy - (0.18 if social_kind == "verbal_abuse" else 0.10))

    def ingest_navigation_result(self, now_sec: float, result: str) -> None:
        code = {"succeeded": 2, "failed": 3, "canceled": 3}.get(result, 0)
        prev = self.aggregator.rpi
        prev.stamp = now_sec
        prev.nav_state = code

    def ingest_odom_pose(self, now_sec: float, x: float, y: float, lin_vel: float = 0.0, ang_vel: float = 0.0) -> None:
        """Track robot pose to measure spatial room familiarity (familiar home vs novel place)."""
        dt = 0.1 if self._last_odom_sec is None else float(np.clip(now_sec - self._last_odom_sec, 0.0, 1.0))
        self._last_odom_sec = now_sec
        self.aggregator.record_spatial_pose(x, y, dt=dt)
        rpi = self.aggregator.rpi
        rpi.stamp = now_sec
        rpi.lin_vel_mps = lin_vel
        rpi.ang_vel_rps = ang_vel

    def ingest_laser_scan(
        self,
        now_sec: float,
        ranges: Any,
        angle_min: float,
        angle_increment: float,
        range_min: float = 0.12,
        range_max: float = 5.0,
    ) -> None:
        """Ingest TurtleBot3/Gazebo /scan (LaserScan) regardless of [0, 2pi] or [-pi, pi] convention.
        Updates 3-sector LiDAR safety distances AND 1x64x64 egocentric local depth_grid."""
        arr = np.asarray(ranges, dtype=np.float32)
        if arr.size == 0:
            return
        angles = angle_min + np.arange(arr.size, dtype=np.float32) * angle_increment
        angles = np.arctan2(np.sin(angles), np.cos(angles))
        valid = np.isfinite(arr) & (arr >= range_min) & (arr <= range_max)
        if not np.any(valid):
            return
        r_v = arr[valid]
        a_v = angles[valid]

        def _sector_min(lo: float, hi: float) -> float:
            mask = (a_v >= lo) & (a_v <= hi)
            return float(np.min(r_v[mask])) if np.any(mask) else 5.0

        rpi = self.aggregator.rpi
        rpi.stamp = now_sec
        rpi.lidar_front_m = _sector_min(-0.52, 0.52)
        rpi.lidar_left_m = _sector_min(0.52, 2.35)
        rpi.lidar_right_m = _sector_min(-2.35, -0.52)
        rpi.min_lidar_dist_m = float(np.min(r_v))

        # Project LiDAR rays onto 1x64x64 egocentric local depth grid for Depth CNN policies
        grid = np.ones((1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE), dtype=np.float32)
        xs = r_v * np.cos(a_v)
        ys = r_v * np.sin(a_v)
        mask = (xs >= 0.0) & (xs <= 4.0) & (ys >= -2.0) & (ys <= 2.0)
        if np.any(mask):
            ix = np.clip((xs[mask] / 4.0 * (DEPTH_GRID_SIZE - 1)).astype(np.int32), 0, DEPTH_GRID_SIZE - 1)
            iy = np.clip(((2.0 - ys[mask]) / 4.0 * (DEPTH_GRID_SIZE - 1)).astype(np.int32), 0, DEPTH_GRID_SIZE - 1)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    grid[0, np.clip(ix + dx, 0, DEPTH_GRID_SIZE - 1), np.clip(iy + dy, 0, DEPTH_GRID_SIZE - 1)] = 0.0
        self.aggregator.camera.depth_grid = grid

    def ingest_audio_level(self, now_sec: float, level: float, bearing_rad: float = 0.0) -> None:
        """Ingest microphone ambient RMS / sudden loud sound spike (bang/clap/shout)."""
        if 0.0 <= now_sec - self._touch_sec <= self.TOUCH_NOISE_SEC:
            return
        self.aggregator.record_loud_sound(now_sec, level=level, bearing_rad=bearing_rad)

    def _update_caution_dynamics(self, now_sec: float) -> None:
        """Continuous probabilistic affective & confidence engine (replaces fixed rule-based +/- weights)."""
        cam = self.aggregator.camera
        mic = self.aggregator.mic
        emo = self.aggregator.emotion
        emo.stamp = now_sec

        dt = 0.1 if self._last_aff_sec is None else float(np.clip(now_sec - self._last_aff_sec, 0.02, 0.5))
        self._last_aff_sec = now_sec
        self._settle_reactions(now_sec, dt)

        # Sync affective latent state if caller explicitly reset/overrode emo.caution externally
        if abs(emo.caution - self.affective.last_snapshot.caution) > 0.25:
            self.affective.reset(init_caution=emo.caution, init_confidence=self.affective.last_snapshot.activity_confidence)

        loud_active = self.aggregator.is_loud_sound_active(now_sec)
        loud_age = max(0.0, now_sec - mic.loud_sound_stamp) if loud_active else 99.0
        loud_energy = float(mic.ambient_noise_level * math.exp(-loud_age / 1.8)) if loud_active else 0.0

        cues = self._latest_people_cues if cam.person_detected else []
        snap = self.affective.step(
            env_familiarity=emo.env_familiarity,
            wm_surprise=emo.wm_surprise,
            people=cues,
            loud_sound_energy=loud_energy,
            lidar_clearance_m=self.aggregator.rpi.min_lidar_dist_m,
            dt=dt,
            stochastic=True,
        )
        self.aggregator.last_affective = snap
        emo.caution = snap.caution

    def step(self, now_sec: float) -> RobotCommand:
        """Run one 10 Hz whiteboard snapshot -> ONNX inference -> SafetyShield cycle."""
        self._tick_count += 1
        self._expire_stale_fall(now_sec)
        if not self.neck_known(now_sec):
            self.aggregator.emotion.neck_yaw_rad = self.aggregator.emotion.neck_pitch_rad = 0.0
        self.aggregator.expire_loud_sound(now_sec)
        # Keep since_last_chat_min & caution dynamics fresh continuously
        self.aggregator.mic.since_last_chat_min = max(0.0, (now_sec - self._last_chat_time_sec) / 60.0)
        self._update_caution_dynamics(now_sec)
        state_vec, depth_grid = self.aggregator.build_observation(now_sec)
        onnx_state = (
            state_vec[: self.expected_state_dim]
            if (self.expected_state_dim is not None and state_vec.shape[0] > self.expected_state_dim)
            else state_vec
        )

        feed: dict[str, np.ndarray] = {
            "state": onnx_state[None, :],
            "prev_action": self.prev_action[None, :],
            "token_history": self.token_history,
        }
        if self.has_prior_input:
            feed["prev_prior_logits"] = self.prev_prior_logits
        if self.use_depth_cnn:
            feed["depth_grid"] = depth_grid[None, :, :, :]
        if self.has_tdmpc2:
            feed["mppi_noise"] = self._mppi_rng.standard_normal(self.input_names["mppi_noise"], dtype=np.float32)
            feed["mppi_blend"] = np.array([self.tdmpc2_blend], dtype=np.float32)

        outputs = self.session.run(None, feed)
        raw_action = np.asarray(outputs[0][0], dtype=np.float32)
        self.token_history = np.asarray(outputs[1], dtype=np.float32)
        if self.has_tdmpc2:
            self.tdmpc2_change = (raw_action - np.asarray(outputs[4][0], dtype=np.float32))[NUM_INTENTS:]
        if len(outputs) >= 4:
            self.prev_prior_logits = np.asarray(outputs[2], dtype=np.float32)
            raw_surprise = float(np.asarray(outputs[3]).reshape(-1)[0])
            if self._tick_count >= 2:
                self.aggregator.update_wm_surprise(raw_surprise)
        self.prev_action = raw_action

        policy_action = decode_raw_action(raw_action)
        cmd = self.shield.filter(policy_action, self.aggregator)
        stm32 = self.aggregator.stm32
        if stm32.body_event_kind == "tilted" and not stm32.is_lifted and now_sec - self._tilt_sec > self.REACTION_HOLD_SEC:
            # Only the face settles: wheels and servo torque stay off until put_down
            cmd.esp32_expression, cmd.emotion_mood, cmd.emotion_intensity = "neutral", "neutral", 0.35
        if cmd.yielded_to_fall_response:
            self._steady_face.reset()  # fall_response.py owns the face now
        else:
            cam = self.aggregator.camera
            expression = cam.face_emotion if cam.person_detected else ""
            if cam.person_detected and 0.0 <= now_sec - self._contempt_sec <= 1.0:
                expression = "contempt"
            face = self._expression_reply.update(expression, cmd.esp32_expression, now_sec)
            face = self._cry_limit.update(face, now_sec)
            cmd.esp32_expression = self._steady_face.update(face, now_sec)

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
        self.declare_parameter("onnx_threads", 2)
        # TD-MPC2's share of the continuous values: 0.0 off .. 1.0 full, negative = the value saved in the file
        self.declare_parameter("tdmpc2_blend", -1.0)
        self.declare_parameter("send_neck", True)  # False: the servo node keeps deciding where to look on its own
        self.declare_parameter("scan_topic", "/scan")

        onnx_path = Path(str(self.get_parameter("onnx_path").value))
        shadow_mode = bool(self.get_parameter("shadow_mode").value)
        delegate_fall = bool(self.get_parameter("delegate_confirmed_fall").value)
        log_dir = Path(str(self.get_parameter("rlpd_log_dir").value))
        tick_hz = float(self.get_parameter("tick_hz").value)
        scan_topic = str(self.get_parameter("scan_topic").value)
        tdmpc2_blend = float(self.get_parameter("tdmpc2_blend").value)

        self.adapter = PolicyRuntimeAdapter(
            onnx_path=onnx_path,
            shadow_mode=shadow_mode,
            delegate_confirmed_fall=delegate_fall,
            log_dir=log_dir,
            num_threads=int(self.get_parameter("onnx_threads").value),
            tdmpc2_blend=None if tdmpc2_blend < 0.0 else tdmpc2_blend,
        )

        # Exact QoS per docs/architecture.md 4.2 (default depth=10; transient_local ONLY for expression & interaction/state)
        state_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        sensor_qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.VOLATILE,
            history=HistoryPolicy.KEEP_LAST,
            depth=5,
        )

        self.create_subscription(PersonArray, "/perception/people", self._on_people, 10)
        self.create_subscription(String, "/perception/scene_context", self._on_scene_context, 1)
        self.create_subscription(String, "/perception/gemma_context", self._on_scene_context, 1)
        self.create_subscription(String, "/perception/posture", self._on_posture, 1)
        self.create_subscription(FallEvent, "/perception/fall", self._on_fall, 10)
        self.create_subscription(Touch, "/hardware/touch", self._on_touch, 10)
        self.create_subscription(BodyEvent, "/hardware/body", self._on_body, 10)
        self.create_subscription(NavigationResult, "/navigation/result", self._on_nav_result, 10)
        self.create_subscription(Odometry, "/odom", self._on_odom, 10)
        self.create_subscription(LaserScan, scan_topic, self._on_scan, sensor_qos)
        self.create_subscription(InteractionState, "/interaction/state", self._on_interaction, state_qos)
        self.create_subscription(Utterance, "/interaction/heard", self._on_heard, 10)
        self.create_subscription(String, "/audio/noise_event", self._on_noise_event, 10)
        self.create_subscription(String, "/audio/doa", self._on_audio_doa, 10)

        self.pub_emotion = self.create_publisher(EmotionState, "/emotion/state", 10)
        self.pub_expression = self.create_publisher(Expression, "/robot/expression", state_qos)
        self.create_subscription(Expression, "/robot/expression", self._on_expression, 10)
        self.pub_action = self.create_publisher(RobotAction, "/emotion/action", 10)
        # Neck angles (rad, servo directions) and how far from the person to stop. Sent every tick, so a receiver
        # that stops hearing them for a moment goes back to its own behaviour.
        self.pub_neck = self.create_publisher(JointState, "/robot/neck_target", 1)
        self.pub_distance = self.create_publisher(Float32, "/emotion/approach_distance", 1)
        self.create_subscription(JointState, "/joint_states", self._on_joints, 10)
        self._send_neck = bool(self.get_parameter("send_neck").value)
        self.pub_shadow = self.create_publisher(String, "/rl/shadow_decision", 10)
        self.pub_speed_limit = (
            self.create_publisher(SpeedLimit, "/speed_limit", 10) if HAS_NAV2_SPEED_LIMIT else None
        )

        self._last_expr_key: tuple[str, str, str, str] | None = None
        self._last_action_type: str = ""
        self._last_speed_pct: int = -1
        self._last_emotion_pub_sec: float = -10.0
        self._last_emotion_key: tuple[str, str] | None = None

        self.create_timer(1.0 / tick_hz, self._on_tick)
        self.get_logger().info(
            f"CarePolicyNode started (care_interfaces v1 | shadow_mode={shadow_mode} | "
            f"delegate_confirmed_fall={delegate_fall} | onnx={onnx_path} | "
            f"device={self.adapter.session.get_providers()[0]} | "
            f"tdmpc2={f'{self.adapter.tdmpc2_blend:.2f}' if self.adapter.has_tdmpc2 else 'none'})"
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
                **(
                    {"face_visible": bool(getattr(p, "face_visible"))}
                    if hasattr(p, "face_visible")
                    else {}
                ),
                **(
                    {"appearance_emb": list(getattr(p, "appearance_emb"))}
                    if hasattr(p, "appearance_emb") and len(getattr(p, "appearance_emb")) > 0
                    else {}
                ),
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

    def _on_joints(self, msg: Any) -> None:
        if msg.header.frame_id == MOCK_SERVO_FRAME:
            return
        self.adapter.ingest_neck(self._now_sec(), list(msg.name), list(msg.position))

    def _publish_neck_and_distance(self, cmd: RobotCommand, now_sec: float, stamp: Any) -> None:
        """Continuous values (refined by TD-MPC2, limited by SafetyShield) for the servo and navigation nodes."""
        self.pub_distance.publish(Float32(data=float(max(cmd.target_dist_m, MIN_APPROACH_DIST_M))))
        # The target is a small step from the real angle, so it means nothing while that angle is unknown
        if self._send_neck and cmd.servo_torque_enable and self.adapter.neck_known(now_sec):
            neck = JointState()
            neck.header.stamp = stamp
            neck.name = [NECK_PAN_JOINT, NECK_TILT_JOINT]
            neck.position = [float(cmd.neck_yaw_rad), -float(cmd.neck_pitch_rad)]
            self.pub_neck.publish(neck)

    def _on_posture(self, msg: Any) -> None:
        try:
            angle = float(json.loads(msg.data)["torso_angle_deg"])
        except (ValueError, KeyError, TypeError):
            return
        self.adapter.ingest_posture(self._now_sec(), angle)

    def _on_fall(self, msg: Any) -> None:
        self.adapter.ingest_fall_event(
            self._now_sec(),
            level=msg.level,
            confidence=float(msg.confidence),
            person_id=msg.person_id or Person.UNKNOWN_ID,
            xyz=(float(msg.position.x), float(msg.position.y), float(msg.position.z)),
        )

    def _on_expression(self, msg: Any) -> None:
        """fall_response.py sends neutral when it lets go of the face. Ours is sent only on change, so send it again."""
        if msg.face == "worried" and msg.gesture == "none":  # ours always comes with a gesture
            self.adapter.see_fall_face(self._now_sec())
        if msg.face != "neutral":
            return
        self.adapter.end_fall(self._now_sec())
        if self._last_expr_key is not None and self._last_expr_key[0] != "neutral":
            self._last_expr_key = None

    def _on_touch(self, msg: Any) -> None:
        self.adapter.ingest_touch(self._now_sec(), part=msg.part, gesture=msg.gesture)

    def _on_body(self, msg: Any) -> None:
        self.adapter.ingest_body_event(self._now_sec(), kind=msg.kind)

    def _on_interaction(self, msg: Any) -> None:
        self.adapter.ingest_interaction_state(self._now_sec(), state=msg.state)

    def _on_heard(self, msg: Any) -> None:
        caller_id = getattr(msg, "person_id", "") or Person.UNKNOWN_ID
        self.adapter.ingest_utterance(self._now_sec(), text=msg.text, caller_hint_id=caller_id)

    def _on_noise_event(self, msg: Any) -> None:
        parsed = parse_noise_event_payload(msg.data)
        if parsed is None:
            return
        level, bearing_rad = parsed
        self.adapter.ingest_audio_level(
            self._now_sec(),
            level=level,
            bearing_rad=bearing_rad,
        )

    def _on_audio_doa(self, msg: Any) -> None:
        parsed = parse_audio_doa_payload(msg.data)
        if parsed is None:
            return
        bearing_rad, noise_level = parsed
        self.adapter.ingest_audio_doa(
            self._now_sec(),
            bearing_rad=bearing_rad,
            noise_level=noise_level,
        )

    def _on_nav_result(self, msg: Any) -> None:
        self.adapter.ingest_navigation_result(self._now_sec(), result=msg.result)

    def _on_odom(self, msg: Any) -> None:
        pos = msg.pose.pose.position
        tw = msg.twist.twist
        self.adapter.ingest_odom_pose(
            self._now_sec(),
            x=float(pos.x),
            y=float(pos.y),
            lin_vel=float(tw.linear.x),
            ang_vel=float(tw.angular.z),
        )

    def _on_scan(self, msg: Any) -> None:
        self.adapter.ingest_laser_scan(
            self._now_sec(),
            ranges=msg.ranges,
            angle_min=float(msg.angle_min),
            angle_increment=float(msg.angle_increment),
            range_min=float(msg.range_min),
            range_max=float(msg.range_max),
        )

    def _on_tick(self) -> None:
        now_sec = self._now_sec()
        stamp = self.get_clock().now().to_msg()
        cmd = self.adapter.step(now_sec)
        emo = self.adapter.aggregator.emotion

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
                "motion_style": cmd.motion_style,
                "speed_scale": round(cmd.speed_scale, 2),
                "approach_distance_m": round(cmd.target_dist_m, 2),
                "neck_deg": [round(math.degrees(cmd.neck_yaw_rad), 1), round(math.degrees(cmd.neck_pitch_rad), 1)],
                # dist, neck yaw, neck pitch, expressiveness, speed: final minus STORM's own values
                "tdmpc2_change": [round(float(v), 3) for v in self.adapter.tdmpc2_change],
                "activity_confidence": round(cmd.activity_confidence, 2),
                "hesitation_pause": cmd.hesitation_pause,
                "tremble_intensity": round(cmd.tremble_intensity, 2),
                "startle_reaction": cmd.startle_reaction,
                "caution": round(emo.caution, 3),
                "env_familiarity": round(emo.env_familiarity, 3),
                "wm_surprise": round(emo.wm_surprise, 3),
                "yielded_to_fall_response": cmd.yielded_to_fall_response,
                "override_reason": cmd.override_reason,
            },
            ensure_ascii=False,
        )
        self.pub_shadow.publish(shadow)

        if cmd.yielded_to_fall_response:
            # fall_response.py changes the face and action meanwhile, so publish both again after the yield
            self._last_expr_key = None
            self._last_action_type = ""
            return
        if self.adapter.shadow_mode:
            return

        self._publish_neck_and_distance(cmd, now_sec, stamp)

        # 0) Optional Nav2 /speed_limit modulation (percentage of max speed for cautious/eager style)
        if self.pub_speed_limit is not None:
            pct = int(round(np.clip(cmd.speed_scale * 100.0, 20.0, 100.0)))
            if abs(pct - self._last_speed_pct) >= 10:
                sl = SpeedLimit()
                sl.header.stamp = stamp
                sl.percentage = True
                sl.speed_limit = float(pct)
                self.pub_speed_limit.publish(sl)
                self._last_speed_pct = pct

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
        expr_face = normalize_ros_expression_face(cmd.esp32_expression)
        expr_gesture = normalize_ros_expression_gesture(cmd.robot_gesture)
        expr_target = "" if cmd.target_person_id == "unknown" else cmd.target_person_id
        expr_key = (expr_face, expr_gesture, cmd.robot_gaze, expr_target)
        if expr_key != self._last_expr_key:
            expr_msg = Expression()
            expr_msg.header.stamp = stamp
            expr_msg.face = expr_face
            expr_msg.gesture = expr_gesture
            expr_msg.gaze = cmd.robot_gaze
            expr_msg.target_person_id = expr_target
            self.pub_expression.publish(expr_msg)
            if self._last_expr_key is None or self._last_expr_key[0] != expr_face:
                cam = self.adapter.aggregator.camera
                who = f"{cam.person_id} / {cam.face_emotion} / {cam.qwen_action}" if cam.person_detected else "없음"
                self.get_logger().info(
                    f"표정 {expr_face} · 기분 {cmd.emotion_mood} · 사람 {who} · 표정 점수 {cam.valence:.2f} · "
                    f"경계심 {emo.caution:.2f} · 행동 {cmd.intent.name}"
                )
            self._last_expr_key = expr_key

        # 3) /emotion/action: publish when action type changes (avoid spamming Nav2 / Kanana)
        if cmd.robot_action_type and cmd.robot_action_type != self._last_action_type:
            cam = self.adapter.aggregator.camera
            if cmd.robot_action_type == RobotAction.APPROACH and not can_publish_approach(cam, now_sec):
                return
            act_msg = RobotAction()
            act_msg.header.stamp = stamp
            act_msg.action_id = (uuid.uuid4().int & 0xFFFFFFFF) or 1
            act_msg.type = cmd.robot_action_type
            act_msg.target_person_id = cmd.target_person_id
            if cmd.robot_action_type == RobotAction.APPROACH and cam.position_xyz is not None:
                pt = PointStamped()
                pt.header.stamp = stamp
                pt.header.frame_id = cam.frame_id
                pt.point.x, pt.point.y, pt.point.z = (
                    float(cam.position_xyz[0]),
                    float(cam.position_xyz[1]),
                    float(cam.position_xyz[2]),
                )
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


if __name__ == "__main__":  # pragma: no cover
    main()
