"""Non-blocking Fixed-Tick Whiteboard state aggregator (40D care_interfaces v1 aligned)."""

from __future__ import annotations

import math

import numpy as np

from rl_training.common.schema import (
    ALL_QWEN_ACTIONS,
    DEPTH_GRID_SIZE,
    STATE_DIM,
    CameraPerceptionPacket,
    EmotionInternalState,
    Esp32FacePacket,
    MicInteractionPacket,
    RpiBasePacket,
    Stm32BodyPacket,
)


class StateAggregator:
    """Collects asynchronous multi-rate updates and builds fixed 10 Hz 40D tensors.

    Directly ingests Qwen Person.action, HSEmotion valence, YOLO fall level,
    STM32/ESP32 Touch.gesture & BodyEvent, and Whisper/Kanana InteractionState &
    Utterance without blocking on any sensor stream.
    """

    UTTERANCE_DECAY_SEC = 15.0

    def __init__(self) -> None:
        self.camera = CameraPerceptionPacket()
        self.stm32 = Stm32BodyPacket()
        self.esp32 = Esp32FacePacket()
        self.rpi = RpiBasePacket()
        self.mic = MicInteractionPacket()
        self.emotion = EmotionInternalState()
        self._has_camera = False

    def reset(self, now_sec: float = 0.0) -> None:
        """Reset all whiteboard slots to safe defaults."""
        self.camera = CameraPerceptionPacket(stamp=now_sec)
        self.stm32 = Stm32BodyPacket(stamp=now_sec)
        self.esp32 = Esp32FacePacket(stamp=now_sec)
        self.rpi = RpiBasePacket(stamp=now_sec)
        self.mic = MicInteractionPacket(stamp=now_sec)
        self.emotion = EmotionInternalState(stamp=now_sec)
        self._has_camera = False

    def update_camera(self, pkt: CameraPerceptionPacket) -> None:
        grid = np.asarray(pkt.depth_grid, dtype=np.float32)
        if grid.shape == (DEPTH_GRID_SIZE, DEPTH_GRID_SIZE):
            grid = grid[None, :, :]
        elif grid.shape != (1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE):
            raise ValueError(
                f"Expected depth_grid shape (1, {DEPTH_GRID_SIZE}, {DEPTH_GRID_SIZE}), got {grid.shape}"
            )
        pkt.depth_grid = np.clip(grid, 0.0, 1.0)
        self.camera = pkt
        self._has_camera = True

    def update_stm32(self, pkt: Stm32BodyPacket) -> None:
        if pkt.body_event_kind == "lifted":
            pkt.is_lifted = True
        elif pkt.body_event_kind == "put_down":
            pkt.is_lifted = False
        elif pkt.body_event_kind == "tilted" and abs(pkt.tilt_deg) < 35.0:
            pkt.tilt_deg = 40.0
        self.stm32 = pkt

    def update_esp32(self, pkt: Esp32FacePacket) -> None:
        self.esp32 = pkt

    def update_rpi(self, pkt: RpiBasePacket) -> None:
        self.rpi = pkt

    def update_mic(self, pkt: MicInteractionPacket) -> None:
        if pkt.interaction_state == "speaking":
            pkt.is_speaking = True
        elif pkt.interaction_state in ("listening", "thinking"):
            pkt.is_listening = True
        self.mic = pkt

    def update_emotion(self, pkt: EmotionInternalState) -> None:
        self.emotion = pkt

    def build_observation(self, now_sec: float) -> tuple[np.ndarray, np.ndarray]:
        """Snapshot the whiteboard at `now_sec` into (state_vec[40], depth_grid[1,64,64])."""
        cam_age = max(0.0, now_sec - self.camera.stamp) if self._has_camera else 10.0
        cam_age_norm = float(np.clip(cam_age / 10.0, 0.0, 1.0))

        # Expire transient touch flags automatically after 1.0 second
        head_active = self.esp32.head_touch and (now_sec - self.esp32.stamp) <= 1.0
        body_active = self.stm32.body_touch and (now_sec - self.stm32.stamp) <= 1.0
        head_touch = 1.0 if head_active else 0.0
        body_touch = 1.0 if body_active else 0.0

        active_gesture = "none"
        if body_active and self.stm32.touch_gesture != "none":
            active_gesture = self.stm32.touch_gesture
        elif head_active and self.esp32.touch_gesture != "none":
            active_gesture = self.esp32.touch_gesture
        is_stroke = 1.0 if active_gesture == "stroke" else 0.0
        is_tap_or_hold = 1.0 if active_gesture in ("tap", "hold") else 0.0

        # Qwen Person.action + /perception/scene_context 9-dim one-hot
        qwen_act = self.camera.qwen_action if self.camera.person_detected else "none"
        qwen_onehot = [1.0 if qwen_act == name else 0.0 for name in ALL_QWEN_ACTIONS]
        if sum(qwen_onehot) == 0.0:
            qwen_onehot[5] = 1.0  # fallback to "other"

        # /interaction/heard utterance sentiment with decay window
        utt_fresh = (now_sec - self.mic.utterance_stamp) <= self.UTTERANCE_DECAY_SEC
        utt_pos = 1.0 if (utt_fresh and self.mic.utterance_sentiment > 0.2) else 0.0
        utt_neg = 1.0 if (utt_fresh and self.mic.utterance_sentiment < -0.2) else 0.0

        fall_confirmed = 1.0 if self.camera.fall_level == "confirmed" else 0.0
        is_speaking = 1.0 if (self.mic.is_speaking or self.mic.interaction_state == "speaking") else 0.0
        is_busy_listen = (
            1.0
            if (self.mic.is_listening or self.mic.interaction_state in ("listening", "thinking"))
            else 0.0
        )

        obs = np.array(
            [
                # [0..5] User perception (/perception/people)
                1.0 if self.camera.person_detected else 0.0,
                float(np.clip(self.camera.rel_dist_m / 5.0, 0.0, 1.0)),
                float(math.sin(self.camera.bearing_rad)),
                float(math.cos(self.camera.bearing_rad)),
                float(np.clip(self.camera.face_match_conf, 0.0, 1.0)),
                cam_age_norm,
                # [6..11] Emotion & fall (/perception/people + /perception/fall)
                float(np.clip(self.camera.valence, -1.0, 1.0)),
                float(np.clip(self.camera.arousal, 0.0, 1.0)),
                float(np.clip(self.camera.fall_prob, 0.0, 1.0)),
                float(np.clip(self.camera.torso_angle_deg / 90.0, 0.0, 1.0)),
                float(np.clip(self.camera.fall_hold_sec / 15.0, 0.0, 1.0)),
                fall_confirmed,
                # [12..19] Robot proprioception & LiDAR
                float(np.clip(self.rpi.lin_vel_mps / 0.30, -1.0, 1.0)),
                float(np.clip(self.rpi.ang_vel_rps / 1.82, -1.0, 1.0)),
                float(np.clip(self.rpi.min_lidar_dist_m / 5.0, 0.0, 1.0)),
                float(np.clip(self.rpi.lidar_left_m / 5.0, 0.0, 1.0)),
                float(np.clip(self.rpi.lidar_front_m / 5.0, 0.0, 1.0)),
                float(np.clip(self.rpi.lidar_right_m / 5.0, 0.0, 1.0)),
                float(np.clip(self.emotion.neck_yaw_rad / 1.22, -1.0, 1.0)),
                float(np.clip(self.emotion.neck_pitch_rad / 0.61, -1.0, 1.0)),
                # [20..25] Touch & interaction lock
                head_touch,
                body_touch,
                is_speaking,
                is_busy_listen,
                float(np.clip(self.mic.since_last_chat_min / 60.0, 0.0, 1.0)),
                float(np.clip(self.rpi.nav_state / 3.0, 0.0, 1.0)),
                # [26..29] Mobi internal emotion & intimacy
                float(np.clip(self.emotion.joy, 0.0, 1.0)),
                float(np.clip(self.emotion.gloom, 0.0, 1.0)),
                float(np.clip(self.emotion.worry, 0.0, 1.0)),
                float(np.clip(self.emotion.intimacy, 0.0, 1.0)),
                # [30..35] Qwen Person.action one-hot (smile, cover_face, hug, clap, none, other)
                *qwen_onehot,
                # [36..37] Touch.gesture features
                is_stroke,
                is_tap_or_hold,
                # [38..39] /interaction/heard utterance context
                utt_pos,
                utt_neg,
            ],
            dtype=np.float32,
        )
        assert obs.shape == (STATE_DIM,)
        return obs, self.camera.depth_grid.copy()
