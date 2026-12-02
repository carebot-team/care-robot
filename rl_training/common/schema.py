"""Typed hardware/ROS 2 packet schemas and observation/action vector constants."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np

STATE_DIM = 30
DEPTH_GRID_SIZE = 64
NUM_INTENTS = 5
CONT_ACTION_DIM = 4
TOTAL_ACTION_DIM = NUM_INTENTS + CONT_ACTION_DIM  # 9


class HighLevelIntent(IntEnum):
    """Discrete high-level care behaviors output by STORM / PPO."""

    WAIT = 0
    APPROACH_FRONT = 1
    KEEP_DISTANCE_OBSERVE = 2
    INITIATE_GREETING = 3
    CHECK_FALL_AROUND = 4


@dataclass
class CameraPerceptionPacket:
    """D435 + YOLO11n-pose + YuNet/SFace + HSEmotion summary."""

    stamp: float = 0.0
    person_detected: bool = False
    rel_dist_m: float = 5.0
    bearing_rad: float = 0.0
    face_match_conf: float = 0.0
    valence: float = 0.0
    arousal: float = 0.0
    fall_prob: float = 0.0
    torso_angle_deg: float = 0.0
    fall_hold_sec: float = 0.0
    depth_grid: np.ndarray = field(
        default_factory=lambda: np.ones((1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE), dtype=np.float32)
    )


@dataclass
class Stm32BodyPacket:
    """Nucleo-F411RE (MPR121 body touch + MPU-6050 tilt/lift)."""

    stamp: float = 0.0
    body_touch: bool = False
    tilt_deg: float = 0.0
    is_lifted: bool = False


@dataclass
class Esp32FacePacket:
    """ESP32-S3 capacitive head touch."""

    stamp: float = 0.0
    head_touch: bool = False


@dataclass
class RpiBasePacket:
    """TurtleBot3 Waffle Pi Raspberry Pi (/odom + LiDAR /scan + Nav2 status)."""

    stamp: float = 0.0
    lin_vel_mps: float = 0.0
    ang_vel_rps: float = 0.0
    min_lidar_dist_m: float = 5.0
    lidar_left_m: float = 5.0
    lidar_front_m: float = 5.0
    lidar_right_m: float = 5.0
    nav_state: int = 0  # 0=idle, 1=moving, 2=succeeded, 3=failed


@dataclass
class MicInteractionPacket:
    """USB Mic + Whisper/Moonshine + Kanana + Typecast interaction lock state."""

    stamp: float = 0.0
    is_speaking: bool = False
    is_listening: bool = False
    since_last_chat_min: float = 60.0


@dataclass
class EmotionInternalState:
    """Internal emotion & intimacy state maintained by care_emotion."""

    stamp: float = 0.0
    joy: float = 0.5
    gloom: float = 0.1
    worry: float = 0.1
    intimacy: float = 0.5
    neck_yaw_rad: float = 0.0
    neck_pitch_rad: float = 0.0


@dataclass
class PolicyAction:
    """Decoded hybrid policy output before SafetyShield filtering."""

    intent: HighLevelIntent = HighLevelIntent.WAIT
    target_dist_offset_m: float = 0.0
    neck_yaw_delta_rad: float = 0.0
    neck_pitch_delta_rad: float = 0.0
    expressiveness_gain: float = 0.5


@dataclass
class RobotCommand:
    """Verified command ready to dispatch to Nav2, care_hardware (MCU/Servos), and Kanana."""

    intent: HighLevelIntent
    stop_wheels: bool
    target_dist_m: float
    target_bearing_rad: float
    neck_yaw_rad: float
    neck_pitch_rad: float
    servo_torque_enable: bool
    expressiveness_gain: float
    esp32_expression: str
    trigger_kanana_proactive: bool
    emergency_fall_alert: bool
    override_reason: str = ""


def decode_raw_action(vec: np.ndarray) -> PolicyAction:
    """Convert a 9-dim normalized policy vector [-1, 1]^9 into a structured PolicyAction."""
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    if arr.shape[0] != TOTAL_ACTION_DIM:
        raise ValueError(f"Expected action vector of length {TOTAL_ACTION_DIM}, got {arr.shape[0]}")

    intent_idx = int(np.argmax(arr[:NUM_INTENTS]))
    cont = np.clip(arr[NUM_INTENTS:], -1.0, 1.0)
    return PolicyAction(
        intent=HighLevelIntent(intent_idx),
        target_dist_offset_m=float(cont[0] * 0.5),
        neck_yaw_delta_rad=float(cont[1] * 0.20),
        neck_pitch_delta_rad=float(cont[2] * 0.15),
        expressiveness_gain=float((cont[3] + 1.0) * 0.5),
    )
