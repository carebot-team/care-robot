"""Feed synchronized D435 frames to the existing TensorRT estimator."""

import json
import math
from pathlib import Path
import site
import sys
import time
from types import SimpleNamespace

import message_filters
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from care_interfaces.msg import FallEvent, InteractionState, Person, RobotAction
from care_perception.fall_watch import CONFIRMED, FallWatch, fall_position, fallen_angle
from care_perception.lying_check import LyingCheck, ask_gemma


def read_image(np, message, dtype, channels=1):
    row_bytes = message.width * channels * dtype.itemsize
    if message.step < row_bytes or len(message.data) < message.step * message.height:
        raise ValueError("잘못된 이미지 행 크기입니다.")
    shape = (message.height, message.width)
    strides = (message.step, dtype.itemsize)
    if channels > 1:
        shape = (*shape, channels)
        strides = (message.step, channels * dtype.itemsize, dtype.itemsize)
    return np.ndarray(shape, dtype=dtype, buffer=message.data, strides=strides)
FALLEN_S = 120.0              # 낙상을 알린 뒤 이만큼은 그 사람의 자세를 보낸다 (다가가기 60초 + 묻고 기다리기)


class RealSenseFall(Node):
    def __init__(self):
        super().__init__("realsense_fall")
        self.declare_parameter("runtime_dir", str(Path.home() / "brain"))
        self.declare_parameter("python_site_packages", "")
        self.declare_parameter("engine", str(Path.home() / "models/yolo11n-pose-320-mixed-fp16.engine"))
        self.declare_parameter("color_topic", "/camera/camera/color/image_raw")
        self.declare_parameter("depth_topic", "/camera/camera/aligned_depth_to_color/image_raw")
        self.declare_parameter("info_topic", "/camera/camera/color/camera_info")
        self.declare_parameter("person_id", Person.UNKNOWN_ID)
        # 천천히 쓰러진 사람 확인: off, log(판단만 기록), on(안부까지). lying_check.py 참고
        self.declare_parameter("lying_check", "log")
        self.declare_parameter("camera_height_m", 0.0)    # 바닥에서 카메라까지 (0이면 모름)
        self.declare_parameter("camera_tilt_deg", 0.0)    # 카메라가 아래를 보면 +
        self.declare_parameter("lying_photo_dir", "")     # 판단에 쓴 사진을 저장할 폴더 (비우면 저장 안 함)
        self.declare_parameter("vlm_url", "http://127.0.0.1:18081/v1/chat/completions")
        runtime = Path(self.get_parameter("runtime_dir").value).expanduser()
        site_packages = self.get_parameter("python_site_packages").value
        if site_packages:
            site.addsitedir(str(Path(site_packages).expanduser()))
        if not (runtime / "pose_fall_runtime.py").is_file():
            raise FileNotFoundError(f"기존 낙상 코드를 찾을 수 없습니다: {runtime}")
        sys.path.insert(0, str(runtime))
        import numpy as np
        from pose_fall_runtime import FallPoseProcessor

        self.np = np
        self.processor = FallPoseProcessor(Path(self.get_parameter("engine").value).expanduser())
        self.watches = {}             # 사람마다 낙상을 언제 알릴지
        self.fallen = None            # 마지막으로 낙상을 알린 (사람 key, 시각)
        self.camera_info = None
        self.last_warning = float("-inf")
        self.lying = None
        mode = self.get_parameter("lying_check").value
        if mode not in ("off", "log", "on"):
            raise ValueError(f"lying_check는 off, log, on 중 하나여야 합니다: {mode}")
        if mode != "off":
            import cv2
            self.cv2 = cv2
            height = float(self.get_parameter("camera_height_m").value)
            photos = self.get_parameter("lying_photo_dir").value
            url = self.get_parameter("vlm_url").value
            self.lying = LyingCheck(
                mode, lambda jpeg, request: ask_gemma(url, jpeg, request), self.report_lying, self.get_logger().info,
                height, float(self.get_parameter("camera_tilt_deg").value), Path(photos).expanduser() if photos else None)
            if mode == "on" and height <= 0:
                self.get_logger().warning("camera_height_m을 몰라 누운 사람에게 안부를 묻지 않고 기록만 합니다.")
            self.create_subscription(
                InteractionState, "/interaction/state",
                lambda m: self.lying.talking(m.state == InteractionState.THINKING, time.monotonic()),
                QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.publisher = self.create_publisher(FallEvent, "/perception/fall", 10)
        self.posture = self.create_publisher(String, "/perception/posture", 1)
        self.tracks = self.create_publisher(String, "/perception/tracks", 1)
        self.next_posture_at = 0.0
        self.create_subscription(RobotAction, "/emotion/action", self.on_action, 10)
        self.create_subscription(
            CameraInfo, self.get_parameter("info_topic").value, self.on_info, qos_profile_sensor_data
        )
        self.color = message_filters.Subscriber(
            self, Image, self.get_parameter("color_topic").value, qos_profile=qos_profile_sensor_data
        )
        self.depth = message_filters.Subscriber(
            self, Image, self.get_parameter("depth_topic").value, qos_profile=qos_profile_sensor_data
        )
        self.sync = message_filters.ApproximateTimeSynchronizer(
            [self.color, self.depth], queue_size=3, slop=0.035
        )
        self.sync.registerCallback(self.on_frames)
        self.get_logger().info("D435 RGB·정렬된 Depth·카메라 보정 정보 대기 중")

    def on_action(self, action):
        """괜찮다고 하면 15초 경고 유지를 풀어, 그사이 다시 쓰러져도 새 낙상으로 알린다."""
        if action.type == RobotAction.FALL_OK:
            self.processor.dismiss_fall_alert()
            self.fallen = None
            for watch in self.watches.values():
                watch.reset()

    def on_info(self, info):
        self.camera_info = info

    def on_frames(self, color, depth):
        info = self.camera_info
        if (
            info is None
            or not color.header.frame_id
            or info.header.frame_id != color.header.frame_id
            or (color.width, color.height) != (info.width, info.height)
            or (depth.width, depth.height) != (color.width, color.height)
            or not all(math.isfinite(info.k[i]) for i in (0, 2, 4, 5))
            or min(info.k[0], info.k[4]) <= 0
        ):
            return

        try:
            if color.encoding not in ("rgb8", "bgr8"):
                raise ValueError(f"지원하지 않는 컬러 인코딩: {color.encoding}")
            pixels = read_image(self.np, color, self.np.dtype("u1"), 3)
            image = pixels if color.encoding == "bgr8" else pixels[:, :, ::-1]
            spec = {"16UC1": ("u2", 0.001), "32FC1": ("f4", 1.0)}.get(depth.encoding)
            if spec is None:
                raise ValueError(f"지원하지 않는 Depth 인코딩: {depth.encoding}")
            dtype_name, scale = spec
            dtype = self.np.dtype((">" if depth.is_bigendian else "<") + dtype_name)
            depth_image = read_image(self.np, depth, dtype)
            intrinsics = SimpleNamespace(fx=info.k[0], fy=info.k[4], ppx=info.k[2], ppy=info.k[5])
            _, status = self.processor.process_bgr(
                self.np.ascontiguousarray(image), depth_image=depth_image,
                depth_scale=scale, depth_intrinsics=intrinsics,
            )
        except (ValueError, RuntimeError) as error:
            now = time.monotonic()
            if now - self.last_warning >= 5:
                self.get_logger().warning(f"D435 프레임 처리 오류 · {error}")
                self.last_warning = now
            return
        self.handle_persons(color.header, status)
        self.publish_tracks(color.header, status)
        self.publish_posture(status)
        if self.lying is not None:
            self.check_lying(color.header, status, image)

    def publish_posture(self, status):
        """상체 기울기(0도 똑바로, 90도 누움)를 5Hz로 보낸다. 여러 명이면 낙상을 알린 사람 것만 보낸다.

        안부를 묻고 대답이 없을 때 fall_response가 아직 누워 있는지 보는 값이라, 대응이 끝날 때까지 끊기면 안 된다.
        """
        now = time.monotonic()
        if self.fallen is not None and now - self.fallen[1] > FALLEN_S:
            self.fallen = None
        several = status["people"] > 1 or len(status["persons"]) > 1
        angle = fallen_angle(status["persons"], self.fallen and self.fallen[0]) if several else status["torso_angle"]
        if now < self.next_posture_at or angle is None:
            return
        self.next_posture_at = now + 0.2
        self.posture.publish(String(data=json.dumps({"torso_angle_deg": round(angle, 1)})))

    def check_lying(self, header, status, image):
        now = time.monotonic()
        if any(watch.last_level == CONFIRMED for watch in self.watches.values()):
            self.lying.handled(now)
        self.lying_header = header
        self.lying.step(now, status["people"], status["lying"],
                        lambda: self.cv2.imencode(".jpg", image)[1].tobytes(),
                        (status["depth_x_m"], status["depth_y_m"], status["depth_m"]))

    def report_lying(self, position, confidence):
        self.publish_event(self.lying_header, position, FallEvent.CONFIRMED, confidence)

    def handle_persons(self, header, status):
        """사람마다 따로 낙상을 본다. 한 사람이 서 있어도 다른 사람의 낙상을 알린다."""
        now = time.monotonic()
        for person in status["persons"]:
            watch = self.watches.get(person["key"])
            if watch is None:
                watch = self.watches[person["key"]] = FallWatch(self.processor.tracker.fall_hold_seconds, self.get_logger().info)
            events, dismiss = watch.step(person, now)
            if dismiss:
                self.processor.dismiss_fall_alert(person["key"])
            for level, confidence in events:
                self.publish_event(header, fall_position(person), level, confidence)
                if level == CONFIRMED:
                    self.fallen = (person["key"], now)
        keys = {person["key"] for person in status["persons"]}
        self.watches = {key: watch for key, watch in self.watches.items() if key in keys}

    def publish_tracks(self, header, status):
        """사람마다 붙인 번호. people_tracker가 같은 프레임의 얼굴과 묶는다."""
        def place(person):
            position = fall_position(person)
            return [round(v, 2) for v in position] if math.isfinite(position[2]) else None

        people = [{
            "id": p["id"], "position": place(p), "box": [round(v, 1) for v in p["box"]],
            "head": p["head"] and [round(v, 1) for v in p["head"]],
            "score": round(p["score"], 2), "age": round(p["age"], 1), "mixed_ago": round(p["mixed_ago"], 2),
            "colors": [color and [round(v) for v in color] for color in p["colors"]],
        } for p in status["persons"] if p["visible"]]
        stamp = header.stamp.sec + header.stamp.nanosec * 1e-9
        self.tracks.publish(String(data=json.dumps({"stamp": stamp, "people": people})))

    def publish_event(self, header, position, level, confidence=1.0):
        event = FallEvent()
        event.header = header
        event.person_id = self.get_parameter("person_id").value
        event.level = level
        event.position.x, event.position.y, event.position.z = position
        # The tracker provides rule evidence, with no calibrated probability.
        event.confidence = confidence
        self.publisher.publish(event)
        self.get_logger().info(f"D435 낙상 이벤트 · {level} · 깊이 {position[2]:.2f}m · 신뢰도 {event.confidence:.2f}")


def main():
    rclpy.init()
    node = None
    try:
        node = RealSenseFall()
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            if node.lying is not None:
                node.lying.close()
            node.processor.close()
            node.destroy_node()
        rclpy.try_shutdown()
