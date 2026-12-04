"""Coordinate one fall response at a time using the shared topics.

check_reply=True(실물): "괜찮으세요?" 다음 /interaction/heard를 보고 판단한다.
  답변 판정 및 재질문을 관리하고 그 결과를 대화 노드에 보낸다.
check_reply=False(Gazebo): 말하기가 끝나면 바로 되돌림 (대답은 fall_check_in의 모의 응답이 처리)
"""

import math
import time
import uuid

import rclpy
from rclpy.clock import Clock, ClockType
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile

from care_interfaces.msg import (
    Expression, FallEvent, InteractionState, NavigationResult, Person, RobotAction, Utterance,
)
from care_emotion.reply_rules import classify


class FallResponse(Node):
    def __init__(self):
        super().__init__("fall_response")
        self.declare_parameter("check_reply", False)
        self.declare_parameter("reply_timeout_s", 12.0)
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
        self.phase_deadline = None
        self.retried = False
        self.create_subscription(Utterance, "/interaction/heard", self.on_heard, 10)
        self.create_timer(0.5, self.check_timeout, clock=Clock(clock_type=ClockType.STEADY_TIME))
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
        self.publish_expression("worried", Expression.GAZE_FOLLOW)

        point = event.position
        if not all(math.isfinite(value) for value in (point.x, point.y, point.z)):
            self.request_check_on()
            return

        self.set_phase("approaching", 60.0)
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
        self.request_check_on()

    def set_phase(self, phase, timeout):
        self.phase = phase
        self.phase_deadline = time.monotonic() + timeout

    def request_check_on(self):
        self.set_phase("check_requested", 20.0)
        self.publish_action(RobotAction.CHECK_ON)
        self.get_logger().info("안부 묻기 요청")

    def publish_action(self, action_type):
        action = RobotAction()
        action.header.stamp = self.get_clock().now().to_msg()
        action.type = action_type
        action.action_id = self.action_id
        action.target_person_id = self.person_id
        self.actions.publish(action)

    def on_interaction(self, status):
        check_reply = self.get_parameter("check_reply").value
        if check_reply and status.action_id != self.action_id:
            return
        if (
            self.phase == "check_requested"
            and status.state == InteractionState.SPEAKING
            and status.person_id == self.person_id
        ):
            self.set_phase("speaking", 20.0)
        elif self.phase == "speaking" and status.state != InteractionState.SPEAKING:
            if not check_reply:
                self.finish()
                return
            if status.state != InteractionState.LISTENING:
                return
            timeout = float(self.get_parameter("reply_timeout_s").value)
            self.set_phase("awaiting_reply", timeout)
            self.get_logger().info(f"대답 기다림 · 최대 {timeout:.0f}초")

    def on_heard(self, utterance):
        if self.phase != "awaiting_reply" or utterance.action_id != self.action_id:
            return
        if time.monotonic() >= self.phase_deadline:
            self.check_timeout()
            return
        verdict = classify(utterance.text)
        if verdict == "ok":
            self.get_logger().info(f"[대답] 괜찮음 · 가족 알림 없음 · \"{utterance.text}\"")
            self.publish_action(RobotAction.FALL_OK)
            self.finish()
        elif verdict in ("help", "urgent"):
            self.get_logger().warning(f"[모의] 가족 알림 발생 · 도움 요청 · \"{utterance.text}\"")
            self.publish_action(RobotAction.FALL_URGENT if verdict == "urgent" else RobotAction.FALL_HELP)
            self.finish(keep_alert=True)
        else:
            self.get_logger().info(f"[대답] 판단 못 함, 계속 기다림 · \"{utterance.text}\"")

    def check_timeout(self):
        if self.phase_deadline is None or time.monotonic() < self.phase_deadline:
            return
        if self.phase == "awaiting_reply" and not self.retried:
            self.retried = True
            self.request_check_on()
            return
        if self.phase == "approaching":
            action = RobotAction()
            action.header.stamp = self.get_clock().now().to_msg()
            action.type = RobotAction.STOP
            action.action_id = self.action_id
            self.actions.publish(action)
        if self.get_parameter("check_reply").value:
            self.publish_action(RobotAction.FALL_NO_RESPONSE)
        reason = "응답 없음 · 사람 확인 필요" if self.phase == "awaiting_reply" else f"{self.phase} 시간 초과"
        self.get_logger().warning(f"[모의] 가족 알림 발생 · {reason}")
        self.finish(keep_alert=True)

    def finish(self, keep_alert=False):
        self.blocked_person = self.person_id
        self.blocked_until = self.get_clock().now().nanoseconds + 15_000_000_000
        self.phase = "idle"
        self.phase_deadline = None
        self.retried = False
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
