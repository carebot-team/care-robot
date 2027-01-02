#!/usr/bin/env python3
"""YOLO Pose TensorRT와 초기 낙상 상태 판정을 공유하는 런타임 모듈."""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from person_mot import PersonMot, clothes_colors, drop_duplicates
from pose_tensorrt_test import (
    DEFAULT_ENGINE,
    TensorRTPose,
    decode_pose,
    draw_pose,
    letterbox,
)


@dataclass(frozen=True)
class FallMetrics:
    box_ratio: float
    torso_angle: float | None
    center_y: float
    wide: bool
    tilted: bool
    low: bool
    fall_like: bool
    depth_x_m: float | None = None
    depth_y_m: float | None = None
    depth_m: float | None = None


@dataclass(frozen=True)
class MotionSample:
    at: float
    center_y: float
    box_ratio: float
    torso_angle: float | None
    depth_y_m: float | None


class MotionFallTracker:
    """자세 결과와 최근 이동 속도를 함께 사용해 눕기와 낙상을 구분한다."""

    def __init__(
        self,
        motion_window: float = 1.2,
        center_drop_threshold: float = 0.10,
        drop_speed_threshold: float = 0.12,
        angle_change_threshold: float = 20.0,
        ratio_change_threshold: float = 0.25,
        depth_drop_threshold: float = 0.15,
        depth_speed_threshold: float = 0.20,
        rapid_memory: float = 2.0,
        fall_hold_seconds: float = 0.6,
        fall_alert_seconds: float = 15.0,
        lying_hold_seconds: float = 1.0,
        clear_hold_seconds: float = 1.0,
        missing_reset_seconds: float = 2.0,
    ) -> None:
        self.motion_window = motion_window
        self.center_drop_threshold = center_drop_threshold
        self.drop_speed_threshold = drop_speed_threshold
        self.angle_change_threshold = angle_change_threshold
        self.ratio_change_threshold = ratio_change_threshold
        self.depth_drop_threshold = depth_drop_threshold
        self.depth_speed_threshold = depth_speed_threshold
        self.rapid_memory = rapid_memory
        self.fall_hold_seconds = fall_hold_seconds
        self.fall_alert_seconds = fall_alert_seconds
        self.lying_hold_seconds = lying_hold_seconds
        self.clear_hold_seconds = clear_hold_seconds
        self.missing_reset_seconds = missing_reset_seconds
        self.history: deque[MotionSample] = deque()
        self.state = "NORMAL"
        self.posture_since: float | None = None
        self.clear_since: float | None = None
        self.missing_since: float | None = None
        self.rapid_until = 0.0
        self.fall_alert_started: float | None = None
        self.fall_alert_until = 0.0

    def reset_subject(self) -> None:
        self.history.clear()
        self.state = "NORMAL"
        self.posture_since = None
        self.clear_since = None
        self.missing_since = None
        self.rapid_until = 0.0
        self.fall_alert_started = None
        self.fall_alert_until = 0.0

    def fall_alert_active(self, now: float) -> bool:
        return now < self.fall_alert_until

    def _fall_alert_elapsed(self, now: float) -> float:
        if self.fall_alert_started is None:
            return 0.0
        return max(0.0, now - self.fall_alert_started)

    def dismiss_fall_alert(self) -> None:
        """사용자가 안전하다고 답하면 현재 경고와 빠른 움직임 기록을 지운다."""
        self.fall_alert_started = None
        self.fall_alert_until = 0.0
        self.rapid_until = 0.0
        self.state = "NORMAL"
        self.clear_since = None

    def extend_fall_alert(self, seconds: float) -> None:
        """도움 요청이나 무응답이면 경고가 충분히 오래 유지되게 연장한다."""
        now = time.monotonic()
        if self.fall_alert_started is None:
            self.fall_alert_started = now
        self.fall_alert_until = max(self.fall_alert_until, now + seconds)
        self.state = "FALL SUSPECT"

    def _motion(self, metrics: FallMetrics, now: float) -> dict[str, float | bool]:
        current = MotionSample(
            at=now,
            center_y=metrics.center_y,
            box_ratio=metrics.box_ratio,
            torso_angle=metrics.torso_angle,
            depth_y_m=metrics.depth_y_m,
        )
        self.history.append(current)
        keep_after = now - max(2.5, self.motion_window + self.rapid_memory)
        while self.history and self.history[0].at < keep_after:
            self.history.popleft()

        window_start = now - self.motion_window
        baseline = self.history[0]
        for sample in self.history:
            if sample.at >= window_start:
                baseline = sample
                break

        elapsed = max(now - baseline.at, 1e-6)
        center_drop = max(0.0, current.center_y - baseline.center_y)
        drop_speed = center_drop / elapsed
        ratio_change = max(0.0, current.box_ratio - baseline.box_ratio)
        angle_change = 0.0
        if current.torso_angle is not None and baseline.torso_angle is not None:
            angle_change = max(0.0, current.torso_angle - baseline.torso_angle)

        depth_valid = (
            current.depth_y_m is not None
            and baseline.depth_y_m is not None
        )
        depth_drop = 0.0
        depth_speed = 0.0
        if depth_valid:
            depth_drop = max(
                0.0,
                float(current.depth_y_m) - float(baseline.depth_y_m),
            )
            depth_speed = depth_drop / elapsed
        depth_confirmed = depth_valid and (
            depth_drop >= self.depth_drop_threshold
            or depth_speed >= self.depth_speed_threshold
        )

        downward = (
            center_drop >= self.center_drop_threshold
            or drop_speed >= self.drop_speed_threshold
        )
        posture_changed = (
            angle_change >= self.angle_change_threshold
            or ratio_change >= self.ratio_change_threshold
        )
        rapid_motion_2d = downward and posture_changed
        # Depth가 정상일 때는 실제 3D 하강까지 확인한다. 깊이값이 순간적으로
        # 비어 있으면 안전을 위해 기존 2D 판정을 보조 경로로 유지한다.
        rapid_motion = rapid_motion_2d and (
            depth_confirmed or not depth_valid
        )
        if rapid_motion:
            self.rapid_until = max(self.rapid_until, now + self.rapid_memory)

        return {
            "center_drop": center_drop,
            "drop_speed": drop_speed,
            "angle_change": angle_change,
            "ratio_change": ratio_change,
            "depth_drop": depth_drop,
            "depth_speed": depth_speed,
            "depth_valid": depth_valid,
            "depth_confirmed": depth_confirmed,
            "rapid_motion": rapid_motion,
            "recent_rapid": now <= self.rapid_until,
        }

    def update(
        self,
        metrics: FallMetrics | None,
        now: float,
    ) -> tuple[str, float, dict[str, float | bool]]:
        self.last_result = self._update(metrics, now)
        return self.last_result

    def _update(
        self,
        metrics: FallMetrics | None,
        now: float,
    ) -> tuple[str, float, dict[str, float | bool]]:
        empty_motion: dict[str, float | bool] = {
            "center_drop": 0.0,
            "drop_speed": 0.0,
            "angle_change": 0.0,
            "ratio_change": 0.0,
            "depth_drop": 0.0,
            "depth_speed": 0.0,
            "depth_valid": False,
            "depth_confirmed": False,
            "rapid_motion": False,
            "recent_rapid": now <= self.rapid_until,
        }

        if metrics is None:
            if self.fall_alert_active(now):
                self.state = "FALL SUSPECT"
                return self.state, self._fall_alert_elapsed(now), empty_motion
            if self.missing_since is None:
                self.missing_since = now
            missing_seconds = now - self.missing_since
            if missing_seconds >= self.missing_reset_seconds:
                self.state = "NO PERSON"
                self.posture_since = None
                self.clear_since = None
                self.history.clear()
                self.rapid_until = 0.0
            return self.state, missing_seconds, empty_motion

        self.missing_since = None
        motion = self._motion(metrics, now)

        if self.fall_alert_active(now):
            self.state = "FALL SUSPECT"
            return self.state, self._fall_alert_elapsed(now), motion

        if metrics.fall_like:
            self.clear_since = None
            if self.posture_since is None:
                self.posture_since = now
            held_seconds = now - self.posture_since
            if bool(motion["recent_rapid"]):
                if held_seconds >= self.fall_hold_seconds:
                    self.state = "FALL SUSPECT"
                    self.fall_alert_started = now
                    self.fall_alert_until = now + self.fall_alert_seconds
                else:
                    self.state = "CHECKING"
            else:
                self.state = (
                    "LYING"
                    if held_seconds >= self.lying_hold_seconds
                    else "CHECKING"
                )
            return self.state, held_seconds, motion

        self.posture_since = None
        if self.state in ("CHECKING", "LYING", "FALL SUSPECT"):
            if self.clear_since is None:
                self.clear_since = now
            clear_seconds = now - self.clear_since
            if clear_seconds >= self.clear_hold_seconds:
                self.state = "NORMAL"
                self.clear_since = None
            return self.state, clear_seconds, motion

        self.state = "NORMAL"
        self.clear_since = None
        return self.state, 0.0, motion


def _box_area(detection: dict[str, np.ndarray | float]) -> float:
    box = np.asarray(detection["box"], dtype=np.float32)
    return max(0.0, float(box[2] - box[0])) * max(
        0.0,
        float(box[3] - box[1]),
    )


def _box_iou(first: np.ndarray, second: np.ndarray) -> float:
    top_left = np.maximum(first[:2], second[:2])
    bottom_right = np.minimum(first[2:], second[2:])
    size = np.maximum(0.0, bottom_right - top_left)
    intersection = float(size[0] * size[1])
    first_area = max(0.0, float(first[2] - first[0])) * max(
        0.0, float(first[3] - first[1])
    )
    second_area = max(0.0, float(second[2] - second[0])) * max(
        0.0, float(second[3] - second[1])
    )
    return intersection / max(first_area + second_area - intersection, 1e-6)


def _average_visible_point(
    keypoints: np.ndarray,
    indices: tuple[int, ...],
    threshold: float,
) -> np.ndarray | None:
    selected = keypoints[list(indices)]
    visible = selected[selected[:, 2] >= threshold]
    if not len(visible):
        return None
    return np.mean(visible[:, :2], axis=0)


def calculate_metrics(
    detection: dict[str, np.ndarray | float],
    image_height: int,
    keypoint_threshold: float,
    wide_ratio_threshold: float,
    torso_angle_threshold: float,
    low_center_threshold: float,
    tilted_min_ratio: float,
    depth_image: np.ndarray | None = None,
    depth_scale: float | None = None,
    depth_intrinsics: object | None = None,
) -> FallMetrics:
    box = np.asarray(detection["box"], dtype=np.float32)
    keypoints = np.asarray(detection["keypoints"], dtype=np.float32)

    width = max(1.0, float(box[2] - box[0]))
    height = max(1.0, float(box[3] - box[1]))
    box_ratio = width / height
    center_y = float((box[1] + box[3]) * 0.5 / max(image_height, 1))

    shoulder_center = _average_visible_point(
        keypoints,
        (5, 6),
        keypoint_threshold,
    )
    hip_center = _average_visible_point(
        keypoints,
        (11, 12),
        keypoint_threshold,
    )

    depth_point: tuple[float, float, float] | None = None
    if (
        hip_center is not None
        and depth_image is not None
        and depth_scale is not None
        and depth_intrinsics is not None
    ):
        pixel_x = int(round(float(hip_center[0])))
        pixel_y = int(round(float(hip_center[1])))
        if (
            0 <= pixel_x < depth_image.shape[1]
            and 0 <= pixel_y < depth_image.shape[0]
        ):
            radius = 4
            left = max(0, pixel_x - radius)
            right = min(depth_image.shape[1], pixel_x + radius + 1)
            top = max(0, pixel_y - radius)
            bottom = min(depth_image.shape[0], pixel_y + radius + 1)
            patch = depth_image[top:bottom, left:right]
            valid_depth = patch[patch > 0]
            if valid_depth.size:
                depth_m = float(np.median(valid_depth)) * float(depth_scale)
                if 0.2 <= depth_m <= 6.0:
                    fx = float(getattr(depth_intrinsics, "fx"))
                    fy = float(getattr(depth_intrinsics, "fy"))
                    ppx = float(getattr(depth_intrinsics, "ppx"))
                    ppy = float(getattr(depth_intrinsics, "ppy"))
                    if fx > 0.0 and fy > 0.0:
                        depth_point = (
                            (pixel_x - ppx) * depth_m / fx,
                            (pixel_y - ppy) * depth_m / fy,
                            depth_m,
                        )

    torso_angle: float | None = None
    if shoulder_center is not None and hip_center is not None:
        delta = shoulder_center - hip_center
        if float(np.linalg.norm(delta)) >= 3.0:
            torso_angle = math.degrees(
                math.atan2(abs(float(delta[0])), abs(float(delta[1])))
            )

    wide = box_ratio >= wide_ratio_threshold
    tilted = (
        torso_angle is not None
        and torso_angle >= torso_angle_threshold
    )
    low = center_y >= low_center_threshold

    # 앉거나 허리를 숙인 경우에는 보통 사람 박스가 계속 세로로 길다.
    # 기울기 하나만으로 낙상 처리하지 않고 박스 비율·화면 높이를 조합한다.
    fall_like = (
        (wide and (tilted or low))
        or (tilted and low and box_ratio >= tilted_min_ratio)
    )

    return FallMetrics(
        box_ratio=box_ratio,
        torso_angle=torso_angle,
        center_y=center_y,
        wide=wide,
        tilted=tilted,
        low=low,
        fall_like=fall_like,
        depth_x_m=depth_point[0] if depth_point else None,
        depth_y_m=depth_point[1] if depth_point else None,
        depth_m=depth_point[2] if depth_point else None,
    )


def _state_color(state: str) -> tuple[int, int, int]:
    return {
        "NORMAL": (83, 214, 126),
        "CHECKING": (69, 173, 255),
        "LYING": (255, 190, 80),
        "FALL SUSPECT": (70, 70, 255),
        "NO PERSON": (170, 170, 170),
    }.get(state, (255, 255, 255))


def _draw_status(
    image: np.ndarray,
    status: dict[str, object],
    primary: dict[str, np.ndarray | float] | None,
) -> None:
    state = str(status["state"])
    color = _state_color(state)
    right = max(200, min(image.shape[1] - 8, 632))
    cv2.rectangle(image, (8, 8), (right, 164), (15, 23, 42), -1)
    cv2.putText(
        image,
        f"State: {state}  Time: {float(status['state_seconds']):.1f}s",
        (16, 36),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72,
        color,
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        image,
        (
            f"People: {int(status['people'])}  "
            f"Proc: {float(status['fps']):.1f} FPS  "
            f"TRT: {float(status['inference_ms']):.1f} ms"
        ),
        (16, 65),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.56,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )

    if status["box_ratio"] is not None:
        angle = status["torso_angle"]
        angle_text = f"{float(angle):.1f}" if angle is not None else "N/A"
        flags = (
            f"W:{int(bool(status['wide']))} "
            f"T:{int(bool(status['tilted']))} "
            f"L:{int(bool(status['low']))}"
        )
        cv2.putText(
            image,
            (
                f"Ratio: {float(status['box_ratio']):.2f}  "
                f"Torso: {angle_text} deg  "
                f"Center: {float(status['center_y']):.2f}  {flags}"
            ),
            (16, 94),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (220, 230, 240),
            1,
            cv2.LINE_AA,
        )

        depth_text = (
            f"{float(status['depth_m']):.2f}m"
            if status["depth_m"] is not None
            else "N/A"
        )
        cv2.putText(
            image,
            (
                f"Depth: {depth_text}  "
                f"3D Drop: {float(status['depth_drop']):.2f}m  "
                f"3D Speed: {float(status['depth_speed']):.2f}m/s  "
                f"DOK:{int(bool(status['depth_confirmed']))}"
            ),
            (16, 148),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (220, 230, 240),
            1,
            cv2.LINE_AA,
        )

        cv2.putText(
            image,
            (
                f"Drop: {float(status['center_drop']):.2f}  "
                f"Speed: {float(status['drop_speed']):.2f}/s  "
                f"AngleD: {float(status['angle_change']):.1f}  "
                f"RatioD: {float(status['ratio_change']):.2f}  "
                f"Rapid:{int(bool(status['recent_rapid']))}"
            ),
            (16, 120),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (220, 230, 240),
            1,
            cv2.LINE_AA,
        )

    if primary is not None:
        x1, y1, x2, y2 = np.rint(
            np.asarray(primary["box"])
        ).astype(int)
        cv2.rectangle(image, (x1, y1), (x2, y2), color, 4)

    if state == "FALL SUSPECT":
        banner_top = max(173, image.shape[0] - 72)
        cv2.rectangle(
            image,
            (8, banner_top),
            (image.shape[1] - 8, image.shape[0] - 8),
            (30, 30, 220),
            -1,
        )
        cv2.putText(
            image,
            "FALL SUSPECT! CHECK PERSON",
            (20, image.shape[0] - 28),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.82,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )


class FallPoseProcessor:
    """BGR/JPEG 한 프레임을 Pose 분석하고 낙상 상태와 표시 영상을 만든다."""

    def __init__(
        self,
        engine_path: Path = DEFAULT_ENGINE,
        *,
        confidence: float = 0.25,
        iou: float = 0.45,
        keypoint_confidence: float = 0.25,
        warmup: int = 5,
        jpeg_quality: int = 80,
        wide_ratio: float = 1.15,
        torso_angle: float = 60.0,
        low_center: float = 0.62,
        tilted_min_ratio: float = 0.85,
        motion_window: float = 1.2,
        center_drop: float = 0.10,
        drop_speed: float = 0.12,
        angle_change: float = 20.0,
        ratio_change: float = 0.25,
        depth_drop: float = 0.15,
        depth_speed: float = 0.20,
        rapid_memory: float = 2.0,
        fall_hold: float = 0.6,
        fall_alert: float = 15.0,
        lying_hold: float = 1.0,
        clear_hold: float = 1.0,
        missing_reset: float = 2.0,
    ) -> None:
        if Path(engine_path).suffix == ".onnx":
            from pose_onnx import OnnxPose
            self.pose = OnnxPose(Path(engine_path))
        else:
            self.pose = TensorRTPose(Path(engine_path))
        self.confidence = confidence
        self.iou = iou
        self.keypoint_confidence = keypoint_confidence
        self.warmup = warmup
        self.jpeg_quality = jpeg_quality
        self.wide_ratio = wide_ratio
        self.torso_angle = torso_angle
        self.low_center = low_center
        self.tilted_min_ratio = tilted_min_ratio
        self.tracker_options = dict(
            motion_window=motion_window,
            center_drop_threshold=center_drop,
            drop_speed_threshold=drop_speed,
            angle_change_threshold=angle_change,
            ratio_change_threshold=ratio_change,
            depth_drop_threshold=depth_drop,
            depth_speed_threshold=depth_speed,
            rapid_memory=rapid_memory,
            fall_hold_seconds=fall_hold,
            fall_alert_seconds=fall_alert,
            lying_hold_seconds=lying_hold,
            clear_hold_seconds=clear_hold,
            missing_reset_seconds=missing_reset,
        )
        self.warmed_up = False
        self.durations: deque[float] = deque(maxlen=30)
        self.mot = PersonMot()
        self.trackers: dict[int | None, MotionFallTracker] = {}    # 사람(Track.key)마다 낙상 기록 하나
        self.primary_key: int | None = None
        self.closed = False

    @property
    def tracker(self) -> MotionFallTracker:
        """화면 가운데 표시하는 대표 한 사람의 낙상 기록."""
        return self._tracker_of(self.primary_key)

    def _tracker_of(self, key: int | None) -> MotionFallTracker:
        if key not in self.trackers:
            self.trackers[key] = MotionFallTracker(**self.tracker_options)
        return self.trackers[key]

    def _pick_primary(self, seen: dict[int, int], detections: list[dict[str, np.ndarray | float]]) -> int | None:
        """대표로 표시할 사람. 보던 사람이 보이면 그대로, 아니면 가장 크게 보이는 사람. 아무도 없으면 보던 사람."""
        if self.primary_key not in seen and seen:
            self.primary_key = max(seen, key=lambda key: _box_area(detections[seen[key]]))
        return seen.get(self.primary_key)

    def process_bgr(
        self,
        image: np.ndarray,
        *,
        depth_image: np.ndarray | None = None,
        depth_scale: float | None = None,
        depth_intrinsics: object | None = None,
    ) -> tuple[np.ndarray, dict[str, object]]:
        if self.closed:
            raise RuntimeError("FallPoseProcessor가 이미 종료됨")
        if image is None or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("BGR 컬러 프레임이 필요함")

        started = time.perf_counter()
        input_tensor, scale, pad_x, pad_y = letterbox(image)

        if not self.warmed_up:
            for _ in range(self.warmup):
                self.pose.infer(input_tensor)
            self.warmed_up = True

        inference_started = time.perf_counter()
        raw_output = self.pose.infer(input_tensor)
        inference_ms = (time.perf_counter() - inference_started) * 1000.0

        detections = decode_pose(
            raw_output,
            image.shape[:2],
            scale,
            pad_x,
            pad_y,
            self.confidence,
            self.iou,
        )
        detections = drop_duplicates(detections, self.keypoint_confidence)
        result = draw_pose(image, detections, self.keypoint_confidence)

        def metrics_of(detection: dict[str, np.ndarray | float]) -> FallMetrics:
            return calculate_metrics(
                detection,
                image.shape[0],
                self.keypoint_confidence,
                self.wide_ratio,
                self.torso_angle,
                self.low_center,
                self.tilted_min_ratio,
                depth_image,
                depth_scale,
                depth_intrinsics,
            )

        now = time.monotonic()
        poses = [metrics_of(detection) for detection in detections]
        found = [
            {
                "box": tuple(float(v) for v in detection["box"]),
                "score": float(detection.get("score", 1.0)),
                "position": (pose.depth_x_m, pose.depth_y_m, pose.depth_m),
                "colors": clothes_colors(image, detection["keypoints"], self.keypoint_confidence),
            }
            for detection, pose in zip(detections, poses)
        ]
        tracks = self.mot.update(now, found, image.shape[1])
        seen = {track.key: index for index, track in enumerate(tracks) if track is not None}
        # 누운 사람은 번호를 붙이지 못했어도 모두 본다
        lying = [
            {"box": item["box"], "position": item["position"]}
            for item, pose in zip(found, poses)
            if pose.fall_like and pose.tilted
        ]

        primary_index = self._pick_primary(seen, detections)
        primary = detections[primary_index] if primary_index is not None else None
        metrics = poses[primary_index] if primary_index is not None else None
        persons = []
        for track in self.mot.tracks:
            if not track.confirmed:
                continue
            index = seen.get(track.key)
            tracker = self._tracker_of(track.key)
            person_state, _, motion = tracker.update(poses[index] if index is not None else None, now)
            track.hold = tracker.fall_alert_active(now)
            persons.append(self._person_status(track, person_state, motion, index, found, poses, detections, now))
        alive = {track.key for track in self.mot.tracks}
        if self.primary_key in alive:
            state, state_seconds, motion = self.tracker.last_result
        else:                                # 아직 아무도 없었거나 보던 사람이 나감
            state, state_seconds, motion = self.tracker.update(None, now)
        self.trackers = {key: value for key, value in self.trackers.items() if key in alive or key == self.primary_key}

        self.durations.append(time.perf_counter() - started)
        fps = len(self.durations) / max(sum(self.durations), 1e-6)
        status: dict[str, object] = {
            "available": True,
            "state": state,
            "state_seconds": float(state_seconds),
            "people": len(detections),
            "lying": lying,
            "persons": persons,
            "fps": float(fps),
            "inference_ms": float(inference_ms),
            "box_ratio": float(metrics.box_ratio) if metrics else None,
            "torso_angle": (
                float(metrics.torso_angle)
                if metrics and metrics.torso_angle is not None
                else None
            ),
            "center_y": float(metrics.center_y) if metrics else None,
            "wide": bool(metrics.wide) if metrics else False,
            "tilted": bool(metrics.tilted) if metrics else False,
            "low": bool(metrics.low) if metrics else False,
            "fall_like": bool(metrics.fall_like) if metrics else False,
            "depth_x_m": float(metrics.depth_x_m) if metrics and metrics.depth_x_m is not None else None,
            "depth_y_m": float(metrics.depth_y_m) if metrics and metrics.depth_y_m is not None else None,
            "depth_m": float(metrics.depth_m) if metrics and metrics.depth_m is not None else None,
            "center_drop": float(motion["center_drop"]),
            "drop_speed": float(motion["drop_speed"]),
            "angle_change": float(motion["angle_change"]),
            "ratio_change": float(motion["ratio_change"]),
            "depth_drop": float(motion["depth_drop"]),
            "depth_speed": float(motion["depth_speed"]),
            "depth_valid": bool(motion["depth_valid"]),
            "depth_confirmed": bool(motion["depth_confirmed"]),
            "rapid_motion": bool(motion["rapid_motion"]),
            "recent_rapid": bool(motion["recent_rapid"]),
        }
        _draw_status(result, status, primary)
        return result, status

    def process_jpeg(self, jpeg: bytes) -> tuple[bytes, dict[str, object]]:
        encoded = np.frombuffer(jpeg, dtype=np.uint8)
        image = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("카메라 JPEG 디코딩 실패")

        result, status = self.process_bgr(image)
        ok, output = cv2.imencode(
            ".jpg",
            result,
            [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality],
        )
        if not ok:
            raise RuntimeError("Pose 결과 JPEG 인코딩 실패")
        return output.tobytes(), status

    def _person_status(self, track, state, motion, index, found, poses, detections, now) -> dict[str, object]:
        """사람 한 명의 자세와 낙상 상태. visible이 False면 지금은 안 보인다."""
        pose = poses[index] if index is not None else None
        head = None
        if index is not None:
            keypoints = np.asarray(detections[index]["keypoints"])[:5]
            face = keypoints[keypoints[:, 2] >= self.keypoint_confidence]
            if len(face):
                head = tuple(float(v) for v in face[:, :2].mean(axis=0))
        return {
            "key": track.key,
            "id": track.number,
            "visible": pose is not None,
            "box": track.box,
            "score": float(track.score),
            "age": now - track.first,
            "head": head,
            "mixed_ago": min(now - track.mixed_at, 999.0),
            "colors": track.colors,
            "crowded": now - track.crowded_at <= self.tracker_options["motion_window"],
            "state": state,
            "fall_like": bool(pose.fall_like) if pose else False,
            "torso_angle": float(pose.torso_angle) if pose and pose.torso_angle is not None else None,
            "depth_x_m": pose.depth_x_m if pose else None,
            "depth_y_m": pose.depth_y_m if pose else None,
            "depth_m": pose.depth_m if pose else None,
            "rapid_motion": bool(motion["rapid_motion"]),
            "depth_valid": bool(motion["depth_valid"]),
            "depth_confirmed": bool(motion["depth_confirmed"]),
        }

    def dismiss_fall_alert(self, key: int | None = None) -> None:
        """key를 주면 그 사람만, 아니면 모두."""
        for tracker in [self._tracker_of(key)] if key is not None else list(self.trackers.values()):
            tracker.dismiss_fall_alert()

    def extend_fall_alert(self, seconds: float) -> None:
        self.tracker.extend_fall_alert(seconds)

    def close(self) -> None:
        if not self.closed:
            self.pose.close()
            self.closed = True
