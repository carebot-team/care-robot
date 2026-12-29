"""Feed synchronized D435 frames to the existing TensorRT estimator."""

import math
from pathlib import Path
import site
import sys
import time
from types import SimpleNamespace

import message_filters
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image

from care_interfaces.msg import FallEvent, Person, RobotAction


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
        self.last_fall_evidence = float("-inf")
        self.last_level = None
        self.camera_info = None
        self.last_warning = float("-inf")
        self.publisher = self.create_publisher(FallEvent, "/perception/fall", 10)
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
            self.last_fall_evidence = float("-inf")
            self.last_level = None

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
        self.handle_status(color.header, status)

    def handle_status(self, header, status):
        now = time.monotonic()
        if status["people"] != 1:
            self.last_fall_evidence = float("-inf")
            if status["state"] != "FALL SUSPECT":
                self.last_level = None
            return

        if status["rapid_motion"] and (status["depth_confirmed"] or not status["depth_valid"]):
            self.last_fall_evidence = now
        if status["state"] != "FALL SUSPECT":
            self.last_level = None
            return
        if self.last_level == FallEvent.CONFIRMED:
            return
        position = (status["depth_x_m"], status["depth_y_m"], status["depth_m"])
        if not all(value is not None and math.isfinite(value) for value in position) or position[2] <= 0:
            position = (math.nan, math.nan, math.nan)
        duration = self.processor.tracker.fall_hold_seconds + 0.6
        confirmed = now - self.last_fall_evidence <= duration
        if self.last_level is None:
            self.publish_event(header, position, FallEvent.SUSPECT)
        if confirmed:
            self.publish_event(header, position, FallEvent.CONFIRMED)

    def publish_event(self, header, position, level):
        event = FallEvent()
        event.header = header
        event.person_id = self.get_parameter("person_id").value
        event.level = level
        event.position.x, event.position.y, event.position.z = position
        # The tracker provides rule evidence, with no calibrated probability.
        event.confidence = 1.0 if level == FallEvent.CONFIRMED else 0.5
        self.publisher.publish(event)
        self.last_level = level
        self.get_logger().info(f"D435 낙상 이벤트 · {level} · 깊이 {position[2]:.2f}m")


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
            node.processor.close()
            node.destroy_node()
        rclpy.try_shutdown()
