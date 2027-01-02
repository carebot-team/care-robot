"""Coordinate one fall response at a time using the shared topics.

check_reply=True(실물): "괜찮으세요?" 다음 /interaction/heard를 보고 판단한다.
  괜찮아요 → 표정·LED 되돌림 / 도와주세요·무응답 → 걱정 표정 유지 + [모의] 가족 알림 (실제 발송 없음)
  신뢰도가 ALERT_CONFIDENCE보다 낮은 낙상(누운 이유를 모르거나 떨어진 거리를 못 잼)은 대답이 없을 때 자세를 본다.
    아직 누워 있으면 한 번 더 묻고, 그래도 누운 채 대답이 없으면 알린다. 일어났거나 안 보이면 알리지 않는다.
    누운 이유만 모르는 경우(ASK_ONLY_CONFIDENCE 이하)는 자는 사람일 수 있어 한 번만 묻는다.
  이때 머리를 만지면 괜찮은 것으로 보고 바로 끝낸다.
  확실한 낙상은 대답이 없으면 한 번 더 묻는다. 결과는 FALL_*로 대화 노드에 보내 안내를 말하게 한다.
check_reply=False(Gazebo): 말하기가 끝나면 바로 되돌림 (대답은 fall_check_in의 모의 응답이 처리)

가족 알림은 첫 번째에 대답이 없을 때 먼저 보내고 다시 묻는다. 그 뒤 괜찮다고 하시면 괜찮다는 알림을 이어서 보낸다.
  지금은 notify_family가 로그만 남긴다. 실제 전송을 넣을 때는 이 함수만 바꾼다 (오래 걸리면 다른 스레드에서).

낙상 대응 중과 도움 필요·무응답 뒤 ALERT_HOLD_S 동안(계속 누워 있으면 LYING_HOLD_S까지) 다른 노드가 표정을 바꾸면 걱정 표정을 다시 보낸다.
"""

import json
import math
from collections import deque
import time
import uuid

import rclpy
from rclpy.clock import Clock, ClockType
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

from care_interfaces.msg import (
    Expression, FallEvent, InteractionState, NavigationResult, Person, RobotAction, Touch, Utterance,
)
from care_emotion.reply_rules import classify

ALERT_CONFIDENCE = 0.75  # 이보다 낮으면 무응답일 때 아직 누워 있는지 보고 알림을 정함
ASK_ONLY_CONFIDENCE = 0.5   # 누운 이유를 모름(자는 사람일 수 있음). 이 이하는 계속 누워 있어도 안부만 묻는다
LYING_DEG = 60.0         # 상체가 이만큼 기울면 누운 자세 (pose_fall_runtime의 torso_angle과 같음)
LYING_WINDOW_S = 3.0     # 최근 이 시간 동안의 자세로 판단
LYING_MIN_SAMPLES = 5    # 자세는 1초에 5번 온다
ALERT_HOLD_S = 30.0    # 도움 필요·무응답 뒤 걱정 표정을 지키는 시간. 일어난 분께 2분은 너무 길었다 (1/2)
LYING_HOLD_S = 120.0   # 계속 누워 계시면 걱정 표정을 지키는 최대 시간. 이 안에 "괜찮아"라고 하시면 가족에게 다시 알린다


class FallResponse(Node):
    def __init__(self):
        super().__init__("fall_response")
        self.declare_parameter("check_reply", False)
        self.declare_parameter("reply_timeout_s", 10.0)
        self.declare_parameter("retry_timeout_s", 5.0)    # 다시 물은 뒤에는 이미 들으셨으므로 짧게 기다린다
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
        self.blocked_sure = True         # 방금 끝낸 낙상이 확실한 낙상이었는지
        self.phase_deadline = None
        self.retried = False
        self.fell = True                 # 빠르게 내려가는 것은 본 낙상인지 (누운 이유를 모르는 것과 구분)
        self.sure = True                 # 무응답이면 가족에게 알릴 낙상인지
        self.alert = None                # 지켜야 할 표정 (face, gesture, gaze, target_person_id)
        self.alert_until = 0.0
        self.ok_until = 0.0
        self.notified = False            # 이번 낙상으로 가족 알림을 보냈고 아직 괜찮다고 알리지 않았는지
        self.create_subscription(Expression, "/robot/expression", self.on_expression, state_qos)
        self.create_subscription(Utterance, "/interaction/heard", self.on_heard, 10)
        self.create_subscription(Touch, "/hardware/touch", self.on_touch, 10)
        self.postures = deque()          # (시각, 누운 자세인지)
        self.create_subscription(String, "/perception/posture", self.on_posture, 1)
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
        return face, expression.gesture, gaze, expression.target_person_id

    def on_expression(self, msg):
        """낙상 대응 중에 다른 노드가 표정을 바꾸면 걱정 표정으로 되돌린다. 우리가 보낸 것은 같은 값이라 걸러진다."""
        if self.alert is None or (msg.face, msg.gesture, msg.gaze, msg.target_person_id) == self.alert:
            return
        if self.phase == "idle" and not self.holding_alert():
            self.alert = None
            return
        self.get_logger().info(f"낙상 대응 중 · 다른 노드의 표정({msg.face}) 대신 걱정 표정 유지")
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.face, msg.gesture, msg.gaze, msg.target_person_id = self.alert
        self.expressions.publish(msg)

    def on_fall(self, event):
        if event.level != FallEvent.CONFIRMED or not event.person_id or self.phase != "idle":
            return

        now = self.get_clock().now()
        sure = not 0 < event.confidence < ALERT_CONFIDENCE   # 신뢰도를 안 보낸 낙상(0)은 알림 쪽으로
        if (
            event.person_id == self.blocked_person
            and now.nanoseconds < self.blocked_until
            and (self.blocked_sure or not sure)   # 확실하지 않은 낙상을 끝낸 직후라도 확실한 낙상은 바로 받는다
        ):
            return

        self.action_id = (uuid.uuid4().int & 0xFFFFFFFF) or 1
        self.person_id = event.person_id
        self.notified = False
        self.sure = sure
        self.fell = sure or event.confidence > ASK_ONLY_CONFIDENCE
        self.alert = self.publish_expression("worried", Expression.GAZE_FOLLOW)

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

    def publish_action(self, action_type):
        action = RobotAction()
        action.header.stamp = self.get_clock().now().to_msg()
        action.type = action_type
        action.action_id = self.action_id
        action.target_person_id = self.person_id
        self.actions.publish(action)

    def request_check_on(self):
        self.set_phase("check_requested", 20.0)
        self.publish_action(RobotAction.CHECK_ON)
        self.get_logger().info("안부 묻기 요청")

    def on_interaction(self, status):
        check_reply = self.get_parameter("check_reply").value
        if check_reply and status.action_id != self.action_id:
            return   # 낙상 안부가 아닌 일반 대화의 말하기·듣기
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
            # 대화 노드는 말한 뒤 바로 듣기(listening)로 넘어간다 → 대답을 기다린다
            timeout = float(self.get_parameter("retry_timeout_s" if self.retried else "reply_timeout_s").value)
            self.set_phase("awaiting_reply", timeout)
            self.get_logger().info(f"대답 기다림 · 최대 {timeout:.0f}초")

    def notify_family(self, message):
        """가족에게 보낼 알림 한 건 (모의)"""
        self.get_logger().warning(f"[모의] 가족 알림 발생 · {message}")
        self.notified = True

    def notify_ok(self, reason):
        """알림을 보낸 뒤 괜찮은 것이 확인되면 이어서 알린다"""
        if self.notified:
            self.get_logger().warning(f"[모의] 가족에게 괜찮다고 다시 알림 · {reason}")
            self.notified = False

    def on_heard(self, utterance):
        if self.phase == "idle":
            # 대응이 끝난 뒤라도 걱정 표정을 지키는 동안 괜찮다고 하시면 풀고 다시 알린다
            if self.notified and time.monotonic() < self.ok_until and classify(utterance.text) == "ok":
                self.notify_ok(f"\"{utterance.text}\"")
                self.alert_until = self.ok_until = 0.0      # check_timeout이 곧 걱정 표정을 놓는다
                self.publish_action(RobotAction.FALL_OK)
            return
        # 녹음과 받아쓰기가 끝나기 전에 시간이 지나 다시 묻는 중이어도, 같은 낙상의 대답이면 쓴다
        if (not self.action_id or utterance.action_id != self.action_id
                or self.phase not in ("check_requested", "speaking", "awaiting_reply")):
            return
        verdict = classify(utterance.text)
        if verdict == "ok":
            self.get_logger().info(f"[대답] 괜찮음 · \"{utterance.text}\"")
            self.notify_ok(f"\"{utterance.text}\"")
            self.publish_action(RobotAction.FALL_OK)
            self.finish()
            self.blocked_until = 0   # 일어나다 곧 다시 쓰러질 수 있어, 괜찮다고 한 뒤의 새 낙상은 바로 받는다
        elif verdict in ("help", "urgent"):
            self.notify_family(f"도움 요청 · \"{utterance.text}\"")
            self.publish_action(RobotAction.FALL_URGENT if verdict == "urgent" else RobotAction.FALL_HELP)
            self.finish(keep_alert=True)
        else:
            self.get_logger().info(f"[대답] 판단 못 함, 계속 기다림 · \"{utterance.text}\"")

    def on_posture(self, message):
        try:
            angle = float(json.loads(message.data)["torso_angle_deg"])
        except (ValueError, KeyError, TypeError):
            return
        now = time.monotonic()
        self.postures.append((now, angle >= LYING_DEG))
        while self.postures and now - self.postures[0][0] > LYING_WINDOW_S:
            self.postures.popleft()

    def still_lying(self):
        """최근 자세가 대부분 누운 자세일 때만 True. 안 보이거나 자세를 모르면 False"""
        now = time.monotonic()
        recent = [lying for at, lying in self.postures if now - at <= LYING_WINDOW_S]
        return len(recent) >= LYING_MIN_SAMPLES and sum(recent) >= 0.7 * len(recent)

    def holding_alert(self):
        """대응이 끝난 뒤 걱정 표정을 아직 지킬지. 계속 누워 계시면 LYING_HOLD_S까지 지킨다"""
        now = time.monotonic()
        return now < self.alert_until or (now < self.ok_until and self.still_lying())

    def on_touch(self, touch):
        """머리를 쓰다듬으면 걱정을 푼다. 톡 치는 것은 세지 않는다.
        확실하지 않은 낙상은 안부 묻기도 끝낸다. 거리로 확인한 낙상은 대답으로만 끝낸다."""
        if touch.part != Touch.HEAD or touch.gesture != Touch.STROKE:
            return
        if self.phase == "idle":
            if self.alert is not None:        # 다른 사람이 쓰다듬었을 수도 있어 가족에게 괜찮다고 알리지는 않는다
                self.get_logger().info("[터치] 머리를 쓰다듬음 · 걱정 표정을 풂")
                self.alert, self.alert_until = None, 0.0
                self.publish_expression("neutral", Expression.GAZE_HOLD)
            return
        if self.sure:
            return
        self.get_logger().info("[터치] 괜찮음 · 확실하지 않은 낙상이라 안부 묻기를 끝냄")
        self.notify_ok("머리를 쓰다듬음")
        if self.phase == "approaching":
            self.publish_action(RobotAction.STOP)
        self.publish_action(RobotAction.FALL_OK)
        self.finish()

    def check_timeout(self):
        if self.phase == "idle" and self.alert is not None and not self.holding_alert():
            # 다른 노드는 표정이 바뀔 때만 보내므로, 걱정 표정을 놓았다고 알려야 자기 표정을 다시 보낸다
            self.alert = None
            self.publish_expression("neutral", Expression.GAZE_HOLD)
            return
        if self.phase_deadline is None or time.monotonic() < self.phase_deadline:
            return
        need_help = self.sure or (self.fell and self.still_lying())
        if self.phase == "awaiting_reply" and need_help and not self.retried:
            self.retried = True
            self.get_logger().info("대답 없음 · 한 번 더 묻기" + ("" if self.sure else " (아직 누워 있음)"))
            self.notify_family("낙상 뒤 첫 번째 물음에 대답 없음")
            self.request_check_on()
            return
        if self.phase == "approaching":
            self.publish_action(RobotAction.STOP)
        if self.get_parameter("check_reply").value:
            self.publish_action(RobotAction.FALL_NO_RESPONSE)
        reason = "대상자 무응답" if self.phase == "awaiting_reply" else f"{self.phase} 시간 초과"
        if need_help and not self.notified:
            self.notify_family(reason)
        elif self.notified:
            self.get_logger().warning(f"[모의] 가족 알림 유지 · {reason}" + ("" if need_help else " · 일어난 것으로 보임"))
        else:
            self.get_logger().info(f"[기록] 가족 알림 없음 · 일어났거나 누운 자세가 보이지 않음 · {reason}")
        self.finish(keep_alert=need_help)

    def finish(self, keep_alert=False):
        self.blocked_person = self.person_id
        self.blocked_sure = self.sure
        self.blocked_until = self.get_clock().now().nanoseconds + 15_000_000_000
        self.phase = "idle"
        self.phase_deadline = None
        self.retried = False
        self.action_id = 0
        self.person_id = ""
        if keep_alert:
            self.alert_until = time.monotonic() + ALERT_HOLD_S
            self.ok_until = time.monotonic() + LYING_HOLD_S
        else:
            self.alert = None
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
