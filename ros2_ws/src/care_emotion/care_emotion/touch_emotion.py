"""규칙 기반 감정 노드: 터치·몸 사건에 표정으로 반응한다.

/hardware/touch, /hardware/body → touch_rules.RulePolicy → /robot/expression

쓰러짐 대응(fall_response)이 표정을 쥐고 있는 동안에는 끼어들지 않는다.
/perception/fall 확정을 받으면 반응을 멈추고, 다른 노드가 neutral을 보내거나
fall_pause_s가 지나면 다시 반응한다.
"""

import time

import rclpy
from rclpy.clock import Clock, ClockType
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile

from care_interfaces.msg import BodyEvent, Expression, FallEvent, Touch
from care_emotion.touch_rules import RulePolicy


class TouchEmotion(Node):
    def __init__(self):
        super().__init__("touch_emotion")
        self.declare_parameter("fall_pause_s", 120.0)
        self.policy = RulePolicy()
        self.paused_until = None
        state_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.expressions = self.create_publisher(Expression, "/robot/expression", state_qos)
        self.create_subscription(Expression, "/robot/expression", self.on_expression, state_qos)
        self.create_subscription(Touch, "/hardware/touch", self.on_touch, 10)
        self.create_subscription(BodyEvent, "/hardware/body", self.on_body, 10)
        self.create_subscription(FallEvent, "/perception/fall", self.on_fall, 10)
        self.create_timer(0.2, self.on_timer, clock=Clock(clock_type=ClockType.STEADY_TIME))

    @property
    def paused(self):
        if self.paused_until is not None and time.monotonic() >= self.paused_until:
            self.paused_until = None
            self.get_logger().info("쓰러짐 대응 시간 지남 · 터치 반응 다시 시작")
        return self.paused_until is not None

    def on_fall(self, event):
        if event.level != FallEvent.CONFIRMED:
            return
        self.paused_until = time.monotonic() + self.get_parameter("fall_pause_s").value
        self.get_logger().info("쓰러짐 확정 · 쓰러짐 대응이 끝날 때까지 터치 반응 멈춤")

    def on_expression(self, msg):
        # 멈춘 동안에는 우리가 보내지 않으므로, 여기 오는 neutral은 쓰러짐 대응이 끝났다는 뜻이다
        if self.paused_until is not None and msg.face == "neutral":
            self.paused_until = None
            self.policy = RulePolicy()
            self.get_logger().info("쓰러짐 대응 끝 · 터치 반응 다시 시작")

    def on_touch(self, msg):
        self.react_to(("touch", msg.part, msg.gesture), f"{msg.part} {msg.gesture}")

    def on_body(self, msg):
        self.react_to(("body", msg.kind), msg.kind)

    def react_to(self, event, label):
        if self.paused:
            self.get_logger().info(f"{label} · 쓰러짐 대응 중이라 무시")
            return
        reaction = self.policy.react(event, time.monotonic())
        if reaction is not None:
            self.publish(reaction, label)

    def on_timer(self):
        if self.paused:
            return
        reaction = self.policy.idle(time.monotonic())
        if reaction is not None:
            self.publish(reaction, "조용함")

    def publish(self, reaction, reason):
        msg = Expression()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.face = reaction.face
        msg.gesture = reaction.gesture
        msg.gaze = Expression.GAZE_HOLD
        self.expressions.publish(msg)
        self.get_logger().info(f"{reason} → {reaction.face} / {reaction.gesture}")


def main():
    rclpy.init()
    node = TouchEmotion()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
