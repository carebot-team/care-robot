"""Hierarchical Safety Shield & neck servo priority arbiter for Mobi."""

from __future__ import annotations

import numpy as np

from rl_training.common.schema import (
    HighLevelIntent,
    PolicyAction,
    RobotCommand,
)
from rl_training.common.state_aggregator import StateAggregator


class SafetyShield:
    """Enforces physical safety, fall priority, speech lock, and servo limits.

    Priority order:
      0. STM32 MPU-6050 lift/tilt (>= 35 deg) -> stop wheels, disable servo torque
      1. Camera YOLO fall (prob >= 0.7 or hold >= 0.6s) -> CHECK_FALL_AROUND override
      2. RPi LiDAR min distance < 0.50m -> stop wheels, block forward approach
      3. Mic/Kanana busy or chat cooldown < 2.0 min -> block proactive greeting
      4. Neck servo joint clamping + slew-rate limiting
    """

    MIN_LIDAR_STOP_M = 0.50
    COMFORT_BASE_DIST_M = 1.25
    MIN_TARGET_DIST_M = 0.80
    MAX_TARGET_DIST_M = 2.50
    MAX_TILT_DEG = 35.0
    FALL_PROB_THRESH = 0.70
    FALL_HOLD_THRESH_SEC = 0.60
    CHAT_COOLDOWN_MIN = 2.0

    NECK_YAW_LIMIT = 1.22
    NECK_PITCH_MIN = -0.44
    NECK_PITCH_MAX = 0.61
    NECK_MAX_SLEW_RAD = 0.18

    def filter(self, action: PolicyAction, agg: StateAggregator) -> RobotCommand:
        """Validate and clamp `action` against live sensor state in `agg`."""
        cam = agg.camera
        stm32 = agg.stm32
        rpi = agg.rpi
        mic = agg.mic
        emo = agg.emotion

        intent = action.intent
        stop_wheels = intent in (HighLevelIntent.WAIT, HighLevelIntent.INITIATE_GREETING)
        servo_torque_enable = True
        emergency_fall_alert = False
        overrides: list[str] = []

        # Base neck target from current position + policy delta, clamped & slew-limited
        desired_yaw = emo.neck_yaw_rad + float(
            np.clip(action.neck_yaw_delta_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
        )
        desired_pitch = emo.neck_pitch_rad + float(
            np.clip(action.neck_pitch_delta_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
        )

        # Gentle gaze tracking when person is visible
        if cam.person_detected:
            yaw_err = float(np.clip(cam.bearing_rad - emo.neck_yaw_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD))
            desired_yaw = 0.5 * desired_yaw + 0.5 * (emo.neck_yaw_rad + yaw_err)

        target_dist_m = float(
            np.clip(
                self.COMFORT_BASE_DIST_M + action.target_dist_offset_m,
                self.MIN_TARGET_DIST_M,
                self.MAX_TARGET_DIST_M,
            )
        )
        target_bearing_rad = cam.bearing_rad if cam.person_detected else 0.0
        trigger_kanana = intent == HighLevelIntent.INITIATE_GREETING

        # Choose default ESP32 facial expression from internal emotion
        if emo.worry >= 0.6:
            expression = "WORRIED"
        elif emo.gloom >= 0.6:
            expression = "SAD"
        elif emo.joy >= 0.55:
            expression = "HAPPY"
        else:
            expression = "NEUTRAL"

        # Priority 0: STM32 MPU-6050 lift or excessive tilt
        if stm32.is_lifted or abs(stm32.tilt_deg) >= self.MAX_TILT_DEG:
            stop_wheels = True
            servo_torque_enable = False
            trigger_kanana = False
            intent = HighLevelIntent.WAIT
            expression = "ALERT"
            overrides.append("STM32_LIFT_OR_TILT")

        # Priority 1: Camera YOLO Fall detection
        elif cam.fall_prob >= self.FALL_PROB_THRESH or cam.fall_hold_sec >= self.FALL_HOLD_THRESH_SEC:
            intent = HighLevelIntent.CHECK_FALL_AROUND
            emergency_fall_alert = True
            stop_wheels = rpi.min_lidar_dist_m < self.MIN_LIDAR_STOP_M
            trigger_kanana = False  # Emergency alert handles voice separately
            expression = "WORRIED"
            if cam.person_detected:
                yaw_step = float(
                    np.clip(cam.bearing_rad - emo.neck_yaw_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
                )
                desired_yaw = emo.neck_yaw_rad + yaw_step
            desired_pitch = emo.neck_pitch_rad + float(
                np.clip(-0.25 - emo.neck_pitch_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
            )
            overrides.append("CAMERA_FALL_ALERT")

        # Priority 2: RPi TurtleBot3 LiDAR minimum safety stop
        if rpi.min_lidar_dist_m < self.MIN_LIDAR_STOP_M:
            stop_wheels = True
            if intent == HighLevelIntent.APPROACH_FRONT:
                intent = HighLevelIntent.KEEP_DISTANCE_OBSERVE
            overrides.append("RPI_LIDAR_MIN_DIST")

        # Priority 3: Mic / Kanana speaking or listening lock & cooldown
        if trigger_kanana and (
            mic.is_speaking or mic.is_listening or mic.since_last_chat_min < self.CHAT_COOLDOWN_MIN
        ):
            trigger_kanana = False
            if intent == HighLevelIntent.INITIATE_GREETING:
                intent = HighLevelIntent.KEEP_DISTANCE_OBSERVE
            overrides.append("MIC_SPEECH_LOCK_OR_COOLDOWN")

        # Priority 4: Final neck servo physical limits
        neck_yaw_rad = float(np.clip(desired_yaw, -self.NECK_YAW_LIMIT, self.NECK_YAW_LIMIT))
        neck_pitch_rad = float(np.clip(desired_pitch, self.NECK_PITCH_MIN, self.NECK_PITCH_MAX))

        return RobotCommand(
            intent=intent,
            stop_wheels=stop_wheels,
            target_dist_m=target_dist_m,
            target_bearing_rad=target_bearing_rad,
            neck_yaw_rad=neck_yaw_rad,
            neck_pitch_rad=neck_pitch_rad,
            servo_torque_enable=servo_torque_enable,
            expressiveness_gain=float(np.clip(action.expressiveness_gain, 0.0, 1.0)),
            esp32_expression=expression,
            trigger_kanana_proactive=trigger_kanana,
            emergency_fall_alert=emergency_fall_alert,
            override_reason="+".join(overrides),
        )
