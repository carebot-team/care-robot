"""Render the worried expression as the existing Gazebo LED."""

import subprocess

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile

from care_interfaces.msg import Expression


class GazeboLed(Node):
    def __init__(self):
        super().__init__("gazebo_led")
        self.desired = False
        self.applied = False
        self.attempts = 0
        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Expression, "/robot/expression", self.on_expression, qos)
        self.create_timer(0.5, self.apply)

    def on_expression(self, expression):
        enabled = expression.face == "worried"
        if enabled != self.desired:
            self.desired = enabled
            self.attempts = 0

    def apply(self):
        if self.desired == self.applied or self.attempts >= 4:
            return
        color = "r: 1 g: 0.80 b: 0.03 a: 1" if self.desired else "r: 0.13 g: 0.13 b: 0.13 a: 1"
        emission = color if self.desired else "r: 0 g: 0 b: 0 a: 1"
        request = (
            'name: "mobi_demo_led_visual" parent_name: "base_link" '
            f'material {{ambient {{{color}}} diffuse {{{color}}} emissive {{{emission}}}}}'
        )
        try:
            response = subprocess.run(
                ["gz", "service", "-s", "/world/default/visual_config",
                 "--reqtype", "gz.msgs.Visual", "--reptype", "gz.msgs.Boolean",
                 "--timeout", "900", "--req", request],
                capture_output=True, text=True, timeout=2,
            )
            if response.returncode == 0 and "data: true" in response.stdout:
                self.applied = self.desired
                self.get_logger().info("노란 LED 점등" if self.applied else "LED 소등")
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.attempts += 1
        if self.attempts == 4:
            self.get_logger().warning("Gazebo LED 변경 요청에 응답이 없습니다.")


def main():
    rclpy.init()
    node = GazeboLed()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
