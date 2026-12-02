"""Coordinate one fall response at a time using the shared topics."""

import uuid

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile

from care_interfaces.msg import Expression, FallEvent, InteractionState, NavigationResult, Person, RobotAction


class FallResponse(Node):
    def __init__(self):
        super().__init__("fall_response")
        self.actions = self.create_publisher(RobotAction, "/emotion/action", 10)
        state_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.expressions = self.create_publisher(Expression, "/robot/expression", state_qos)
        self.create_subscription(FallEvent, "/perception/fall", self.on_fall, 10)
        self.create_subscription(NavigationResult, "/navigation/result", self.on_result, 10)
        self.create_subscription(
            InteractionState, "/interaction/state", self.on_interaction, state_qos
        )
        self.phase = "idle"
        self.action_id = 0
        self.person_id = ""
        self.blocked_person = ""
        self.blocked_until = 0
        self.publish_expression("neutral", Expression.GAZE_HOLD)

    def publish_expression(self, face, gaze):
        expression = Expression()
        expression.header.stamp = self.get_clock().now().to_msg()
        expression.face = face
        expression.gesture = "none"
        expression.gaze = gaze
        expression.target_person_id = self.person_id if self.person_id != Person.UNKNOWN_ID else ""
        self.expressions.publish(expression)

    def on_fall(self, event):
        if event.level != FallEvent.CONFIRMED or not event.person_id or self.phase != "idle":
            return

        now = self.get_clock().now()
        if (
            event.person_id == self.blocked_person
            and now.nanoseconds < self.blocked_until
        ):
            return

        self.action_id = (uuid.uuid4().int & 0xFFFFFFFF) or 1
        self.person_id = event.person_id
        self.phase = "approaching"
        self.publish_expression("worried", Expression.GAZE_FOLLOW)

        action = RobotAction()
        action.header = event.header
        action.type = RobotAction.APPROACH
        action.action_id = self.action_id
        action.target_person_id = self.person_id
        action.target_point.header = event.header
        action.target_point.point = event.position
        self.actions.publish(action)
        self.get_logger().info(f"접근 요청 · {self.person_id}")

    def on_result(self, result):
        if self.phase != "approaching" or result.action_id != self.action_id:
            return
        if result.result != NavigationResult.SUCCEEDED:
            self.get_logger().warning(f"접근 중단 · {result.message}")
            self.finish(keep_alert=True)
            return

        action = RobotAction()
        action.header.stamp = self.get_clock().now().to_msg()
        action.type = RobotAction.CHECK_ON
        action.action_id = self.action_id
        action.target_person_id = self.person_id
        self.phase = "check_requested"
        self.actions.publish(action)
        self.get_logger().info("도착 확인 · 안부 묻기 요청")

    def on_interaction(self, status):
        if (
            self.phase == "check_requested"
            and status.state == InteractionState.SPEAKING
            and status.person_id == self.person_id
        ):
            self.phase = "speaking"
        elif self.phase == "speaking" and status.state == InteractionState.IDLE:
            self.finish()

    def finish(self, keep_alert=False):
        self.blocked_person = self.person_id
        self.blocked_until = self.get_clock().now().nanoseconds + 15_000_000_000
        self.phase = "idle"
        self.action_id = 0
        self.person_id = ""
        if not keep_alert:
            self.publish_expression("neutral", Expression.GAZE_HOLD)


def main():
    rclpy.init()
    node = FallResponse()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
