"""Tip the Gazebo person and inject the simulated fall event."""

import math
import subprocess
import time

from lifecycle_msgs.msg import State
from lifecycle_msgs.srv import GetState
import rclpy
from rclpy.clock import Clock, ClockType
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image

from care_interfaces.msg import FallEvent


class GazeboFall(Node):
    def __init__(self):
        super().__init__("gazebo_fall")
        self.declare_parameter("person_x", 1.24)
        self.declare_parameter("person_y", -1.45)
        self.declare_parameter("observation_seconds", 2.0)
        self.x = self.get_parameter("person_x").value
        self.y = self.get_parameter("person_y").value
        self.publisher = self.create_publisher(FallEvent, "/perception/fall", 10)
        self.create_subscription(Image, "/camera/image_raw", self.on_image, qos_profile_sensor_data)
        self.nav_state = self.create_client(GetState, "/bt_navigator/get_state")
        self.state_request = None
        self.started = time.monotonic()
        self.last_image = float("-inf")
        self.observing_since = None
        self.step = 0
        self.failures = 0
        self.timer = self.create_timer(0.2, self.update, clock=Clock(clock_type=ClockType.STEADY_TIME))

    def on_image(self, image):
        if image.width and image.height and image.data:
            self.last_image = time.monotonic()

    def navigator_active(self):
        if not self.nav_state.service_is_ready():
            return False
        if self.state_request is None:
            self.state_request = self.nav_state.call_async(GetState.Request())
            return False
        if not self.state_request.done():
            return False
        result = self.state_request.result()
        self.state_request = None
        return result is not None and result.current_state.id == State.PRIMARY_STATE_ACTIVE

    def update(self):
        now = time.monotonic()
        if self.step == 0:
            if now - self.started > 90:
                self.get_logger().error("Gazebo 카메라 또는 Nav2가 준비되지 않았습니다.")
                self.timer.cancel()
                return
            if now - self.last_image > 0.8 or not self.publisher.get_subscription_count():
                self.observing_since = None
                return
            if self.observing_since is None:
                if not self.navigator_active():
                    return
                self.observing_since = now
                self.get_logger().info("카메라 영상 준비 · 2초 동안 사람 모형 관찰")
                return
            if now - self.observing_since < self.get_parameter("observation_seconds").value:
                return

        roll = (self.step + 1) * math.pi / 12
        z = 0.17 * math.sin(roll)
        request = (
            f'name: "mobi_demo_person" position {{x: {self.x} y: {self.y} z: {z:.6f}}} '
            f'orientation {{x: {math.sin(roll / 2):.8f} w: {math.cos(roll / 2):.8f}}}'
        )
        try:
            response = subprocess.run(
                ["gz", "service", "-s", "/world/default/set_pose",
                 "--reqtype", "gz.msgs.Pose", "--reptype", "gz.msgs.Boolean",
                 "--timeout", "900", "--req", request],
                capture_output=True, text=True, timeout=2,
            )
            tipped = response.returncode == 0 and "data: true" in response.stdout
        except (OSError, subprocess.TimeoutExpired):
            tipped = False

        if not tipped:
            self.failures += 1
            if self.failures >= 3:
                self.get_logger().error("Gazebo 모형 자세 변경에 실패했습니다.")
                self.timer.cancel()
            return
        self.failures = 0
        self.step += 1
        if self.step == 3:
            self.publish_event(FallEvent.SUSPECT)
        if self.step == 6:
            self.publish_event(FallEvent.CONFIRMED)
            self.timer.cancel()

    def publish_event(self, level):
        event = FallEvent()
        event.header.stamp = self.get_clock().now().to_msg()
        event.header.frame_id = "map"
        event.person_id = "gazebo_person"
        event.level = level
        event.position.x, event.position.y = self.x, self.y
        event.confidence = 1.0
        self.publisher.publish(event)
        self.get_logger().info(f"Gazebo 모의 낙상 · {level}")


def main():
    rclpy.init()
    node = GazeboFall()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
