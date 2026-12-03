"""Hierarchical Safety Shield, care_interfaces v1 translator, and 17-face expression mapper."""

from __future__ import annotations

import math

import numpy as np

from rl_training.common.schema import (
    ESP32_FACES,
    HighLevelIntent,
    PolicyAction,
    RobotCommand,
)
from rl_training.common.state_aggregator import StateAggregator


class SafetyShield:
    """Enforces physical safety, care_interfaces v1 translation, and rich 17-face expression.

    Priority order:
      0. STM32 MPU-6050 lift/tilt (>= 35 deg or BodyEvent lifted/tilted) -> stop wheels, torque off
      1. Camera YOLO fall:
         - If `delegate_confirmed_fall=True` and `fall_level=="confirmed"`, yield cleanly to
           team's existing `care_emotion/fall_response.py` so /emotion/action never collides.
         - Otherwise override directly to CHECK_FALL_AROUND + emergency alert.
      2. RPi LiDAR min distance < 0.50m -> stop wheels, block forward approach
      3. Mic/Kanana busy (speaking/listening/thinking) or cooldown < 2.0 min -> block greet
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

    def __init__(self, delegate_confirmed_fall: bool = False) -> None:
        self.delegate_confirmed_fall = delegate_confirmed_fall

    def filter(self, action: PolicyAction, agg: StateAggregator) -> RobotCommand:
        """Validate `action` against live sensor state and map to care_interfaces v1."""
        cam = agg.camera
        stm32 = agg.stm32
        esp32 = agg.esp32
        rpi = agg.rpi
        mic = agg.mic
        emo = agg.emotion

        intent = action.intent
        stop_wheels = intent in (HighLevelIntent.WAIT, HighLevelIntent.INITIATE_GREETING)
        servo_torque_enable = True
        emergency_fall_alert = False
        yielded_to_fall_response = False
        overrides: list[str] = []

        # Base neck target from current position + policy delta, clamped & slew-limited
        desired_yaw = emo.neck_yaw_rad + float(
            np.clip(action.neck_yaw_delta_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
        )
        desired_pitch = emo.neck_pitch_rad + float(
            np.clip(action.neck_pitch_delta_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
        )

        if cam.person_detected:
            yaw_err = float(
                np.clip(cam.bearing_rad - emo.neck_yaw_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
            )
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

        # Derive internal EmotionState (mood, intensity) & rich 17-face ESP32 expression
        mood, intensity, face, gesture, gaze = self._map_rich_expression(action, agg)

        # Emotion-modulated locomotion style (hesitant/cautious when scared or in novel room)
        caution = float(np.clip(emo.caution, 0.0, 1.0))
        is_stranger = cam.person_detected and (cam.person_id == "unknown" or cam.face_match_conf < 0.45)
        speed_scale = float(np.clip(action.motion_speed_scale, 0.25, 1.0))
        motion_style = "calm"
        hesitation_pause = False

        if caution >= 0.60:
            motion_style = "hesitant"
            speed_scale = min(speed_scale, float(np.clip(0.55 - 0.30 * caution, 0.25, 0.45)))
            target_dist_m = max(target_dist_m, 1.75)
            # Periodic hesitant micro-pause (0.5s every 1.5s) while glancing around warily
            hesitation_pause = (int(round(emo.stamp * 10.0)) % 15) >= 10
            if hesitation_pause:
                stop_wheels = True
            scan_target = 0.55 * math.sin(emo.stamp * 2.4)
            scan_step = float(
                np.clip(scan_target - emo.neck_yaw_rad, -self.NECK_MAX_SLEW_RAD, self.NECK_MAX_SLEW_RAD)
            )
            desired_yaw = 0.35 * desired_yaw + 0.65 * (emo.neck_yaw_rad + scan_step)
        elif caution >= 0.35:
            motion_style = "cautious"
            speed_scale = min(speed_scale, 0.62)
            target_dist_m = max(target_dist_m, 1.45)
        elif mood == "excited" or (speed_scale >= 0.80 and caution < 0.25):
            motion_style = "eager"
            speed_scale = max(speed_scale, 0.85)

        # Priority 0: STM32 MPU-6050 lift or excessive tilt
        is_body_hazard = (
            stm32.is_lifted
            or stm32.body_event_kind in ("lifted", "tilted")
            or abs(stm32.tilt_deg) >= self.MAX_TILT_DEG
        )
        if is_body_hazard:
            stop_wheels = True
            hesitation_pause = False
            servo_torque_enable = False
            trigger_kanana = False
            intent = HighLevelIntent.WAIT
            mood, intensity = "worried", 0.95
            face, gesture, gaze = "surprised", "none", "hold"
            motion_style, speed_scale = "calm", 0.25
            overrides.append("STM32_LIFT_OR_TILT")

        # Priority 1: Camera YOLO Fall detection
        elif (
            cam.fall_level in ("suspect", "confirmed")
            or cam.fall_prob >= self.FALL_PROB_THRESH
            or cam.fall_hold_sec >= self.FALL_HOLD_THRESH_SEC
        ):
            hesitation_pause = False
            motion_style = "urgent"
            speed_scale = max(float(np.clip(action.motion_speed_scale, 0.25, 1.0)), 0.90)
            if self.delegate_confirmed_fall and cam.fall_level == "confirmed":
                # Yield cleanly to team's fall_response.py so /emotion/action never collides
                yielded_to_fall_response = True
                stop_wheels = True
                trigger_kanana = False
                intent = HighLevelIntent.CHECK_FALL_AROUND
                mood, intensity = "worried", 1.0
                face, gesture, gaze = "worried", "none", "follow"
                overrides.append("YIELD_TO_FALL_RESPONSE")
            else:
                intent = HighLevelIntent.CHECK_FALL_AROUND
                emergency_fall_alert = True
                stop_wheels = rpi.min_lidar_dist_m < self.MIN_LIDAR_STOP_M
                trigger_kanana = False
                mood, intensity = "worried", 0.95
                face, gesture = "worried", "none"
                gaze = "follow" if cam.person_detected else "search"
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

        # Priority 3: Mic / Kanana speaking, listening, thinking lock, cooldown, sleepy, or wary stranger
        mic_busy = (
            mic.is_speaking
            or mic.is_listening
            or mic.interaction_state in ("speaking", "listening", "thinking")
        )
        if trigger_kanana and cam.person_detected and cam.qwen_action == "sleepy":
            trigger_kanana = False
            intent = HighLevelIntent.WAIT
            overrides.append("ELDER_SLEEPY_QUIET")
        elif trigger_kanana and is_stranger and caution >= 0.65 and cam.qwen_action not in ("wave", "smile"):
            trigger_kanana = False
            intent = HighLevelIntent.KEEP_DISTANCE_OBSERVE
            overrides.append("STRANGER_CAUTIOUS_HOLD")
        elif trigger_kanana and (mic_busy or mic.since_last_chat_min < self.CHAT_COOLDOWN_MIN):
            trigger_kanana = False
            if intent == HighLevelIntent.INITIATE_GREETING:
                intent = HighLevelIntent.KEEP_DISTANCE_OBSERVE
            overrides.append("MIC_SPEECH_LOCK_OR_COOLDOWN")

        # Priority 4: Final neck servo physical limits
        neck_yaw_rad = float(np.clip(desired_yaw, -self.NECK_YAW_LIMIT, self.NECK_YAW_LIMIT))
        neck_pitch_rad = float(np.clip(desired_pitch, self.NECK_PITCH_MIN, self.NECK_PITCH_MAX))

        # Translate verified intent into care_interfaces v1 RobotAction.type & greet_reason
        robot_action_type = self._map_robot_action_type(intent, stop_wheels, cam.person_detected, yielded_to_fall_response)
        greet_reason = self._infer_greet_reason(agg, stm32.body_touch or esp32.head_touch)

        assert face in ESP32_FACES, f"Unsupported ESP32 face: {face}"
        return RobotCommand(
            intent=intent,
            stop_wheels=stop_wheels,
            target_dist_m=target_dist_m,
            target_bearing_rad=target_bearing_rad,
            neck_yaw_rad=neck_yaw_rad,
            neck_pitch_rad=neck_pitch_rad,
            servo_torque_enable=servo_torque_enable,
            expressiveness_gain=float(np.clip(action.expressiveness_gain, 0.0, 1.0)),
            esp32_expression=face,
            trigger_kanana_proactive=trigger_kanana,
            emergency_fall_alert=emergency_fall_alert,
            override_reason="+".join(overrides),
            robot_action_type=robot_action_type,
            greet_reason=greet_reason,
            target_person_id=cam.person_id if cam.person_detected else "unknown",
            robot_gesture=gesture,
            robot_gaze=gaze,
            emotion_mood=mood,
            emotion_intensity=intensity,
            yielded_to_fall_response=yielded_to_fall_response,
            speed_scale=speed_scale,
            motion_style=motion_style,
            hesitation_pause=hesitation_pause,
        )

    def _map_rich_expression(
        self, action: PolicyAction, agg: StateAggregator
    ) -> tuple[str, float, str, str, str]:
        """Map STORM outputs + Qwen/Touch/Mic context to ESP32 17 faces, 6 gestures, 3 gazes."""
        cam = agg.camera
        stm = agg.stm32
        esp = agg.esp32
        mic = agg.mic
        emo = agg.emotion
        exp_gain = float(np.clip(action.expressiveness_gain, 0.0, 1.0))

        touched = stm.body_touch or esp.head_touch
        is_stroke = stm.touch_gesture == "stroke" or esp.touch_gesture == "stroke"

        # 1) Determine EmotionState.mood (6 official values matching ROBOT_MOOD_KO)
        if cam.person_detected and cam.qwen_action == "sleepy":
            mood, intensity = "neutral", 0.25
        elif emo.caution >= 0.60 or emo.worry >= 0.60 or cam.face_emotion == "angry":
            mood = "worried"
            intensity = float(np.clip(max(emo.caution, emo.worry, abs(cam.valence)), 0.50, 1.0))
        elif cam.qwen_action in ("cover_face", "head_down") or cam.face_emotion == "sad":
            mood = "sad"
            intensity = float(np.clip(max(abs(cam.valence), emo.worry, 0.55), 0.4, 1.0))
        elif emo.gloom >= 0.55 or mic.utterance_sentiment < -0.5:
            mood = "sulky"
            intensity = float(np.clip(max(emo.gloom, 0.5), 0.3, 1.0))
        elif cam.qwen_action in ("clap", "hug", "wave") or (emo.joy >= 0.78 and exp_gain >= 0.7):
            mood = "excited"
            intensity = float(np.clip(max(emo.joy, exp_gain, 0.75), 0.5, 1.0))
        elif emo.joy >= 0.55 or touched or cam.qwen_action == "smile":
            mood = "happy"
            intensity = float(np.clip(max(emo.joy, exp_gain), 0.4, 1.0))
        else:
            mood = "neutral"
            intensity = 0.35

        # 2) Rich 17-expression selection (firmware/esp32_face/face/face_ui.h)
        if cam.person_detected and cam.qwen_action == "sleepy":
            face, gesture = "sleepy", "none"
        elif emo.caution >= 0.60:
            face = "worried" if emo.caution >= 0.72 else "confused"
            gesture = "droop"
        elif mood == "worried":
            face, gesture = "worried", "nod"
        elif mood == "sad":
            face, gesture = ("cry" if intensity > 0.85 else "sad"), "droop"
        elif mood == "sulky":
            face = "sad" if intensity >= 0.65 else "confused"
            gesture = "droop"
        elif mood == "excited":
            if (touched or is_stroke) and emo.intimacy >= 0.55:
                face, gesture = "love", "flap"
            else:
                face, gesture = "excited", ("wave" if cam.qwen_action == "wave" else "flap")
        elif mood == "happy":
            if (touched or is_stroke) and emo.intimacy >= 0.55:
                face, gesture = "love", "flap"
            elif touched and exp_gain >= 0.5:
                face, gesture = "wink", "wave"
            elif action.intent == HighLevelIntent.INITIATE_GREETING:
                face, gesture = ("playful" if emo.intimacy >= 0.7 else "happy"), "wave"
            else:
                face, gesture = "happy", ("nod" if exp_gain >= 0.5 else "none")
        else:
            if emo.caution >= 0.35 or not cam.person_detected:
                face, gesture = "confused", "none"
            elif mic.interaction_state == "thinking":
                face, gesture = "working_hard", "none"
            elif action.intent == HighLevelIntent.WAIT and mic.since_last_chat_min >= 20.0:
                face, gesture = "sleepy", "none"
            else:
                face, gesture = "neutral", "none"

        # 3) Gaze mode (follow, search, hold)
        if action.intent == HighLevelIntent.CHECK_FALL_AROUND or emo.caution >= 0.55 or not cam.person_detected:
            gaze = "search"
        elif cam.person_detected and action.intent != HighLevelIntent.WAIT:
            gaze = "follow"
        else:
            gaze = "hold"

        return mood, intensity, face, gesture, gaze

    @staticmethod
    def _map_robot_action_type(
        intent: HighLevelIntent,
        stop_wheels: bool,
        person_detected: bool,
        yielded: bool,
    ) -> str:
        if yielded:
            return ""
        if intent == HighLevelIntent.INITIATE_GREETING:
            return "greet"
        if intent == HighLevelIntent.CHECK_FALL_AROUND:
            return "check_on" if stop_wheels else "approach"
        if intent == HighLevelIntent.APPROACH_FRONT:
            return "stop" if stop_wheels else "approach"
        if intent == HighLevelIntent.KEEP_DISTANCE_OBSERVE:
            return "patrol" if (not person_detected and not stop_wheels) else "stop"
        return "stop"

    @staticmethod
    def _infer_greet_reason(agg: StateAggregator, touched: bool) -> str:
        if touched:
            return "touched"
        if agg.camera.qwen_action == "cover_face" or agg.camera.valence <= -0.3:
            return "comfort"
        if agg.mic.since_last_chat_min >= 15.0:
            return "silence"
        return "appear"
