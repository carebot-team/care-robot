"""도움을 부르는 말이나 큰 소리가 난 쪽으로 제자리에서 돈다. 다가가지는 않는다.

- 구독: /audio/doa (kind가 "help"인 것만), /audio/noise_event (방향이 있는 것만), /emotion/action, /navigation/result
- 회전: Nav2 behavior_server의 Spin 액션. 주변 장애물 확인은 Nav2가 한다
- enable_motion이 false면 돌지 않고 기록만 남긴다
- 낙상 대응으로 이동하거나 안부를 묻는 중에는 돌지 않고, 도는 중에 시작되면 멈춘다
"""

import json
import math
import time

from action_msgs.msg import GoalStatus
from nav2_msgs.action import Spin
import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from std_msgs.msg import String

from care_interfaces.msg import NavigationResult, RobotAction

MIN_TURN = math.radians(25)   # 이보다 작으면 이미 카메라에 보이는 방향
TURN_LIMIT_S = 15.0           # Nav2에 주는 회전 제한 시간
COOLDOWN_S = 15.0             # 한 번 돈 뒤 다시 돌기까지의 시간
BUSY_S = 60.0                 # 낙상 대응이 끝났다는 소식이 없을 때 기다리는 최대 시간
FALL_RESULTS = (RobotAction.FALL_OK, RobotAction.FALL_HELP, RobotAction.FALL_URGENT, RobotAction.FALL_NO_RESPONSE)


class SoundTurn(Node):
    def __init__(self):
        super().__init__("sound_turn")
        self.declare_parameter("enable_motion", False)
        self.spin = ActionClient(self, Spin, "spin")
        self.turning = False
        self.goal_handle = None
        self.stop_requested = False
        self.next_turn = self.busy_until = 0.0
        self.create_subscription(String, "/audio/doa", lambda m: self.on_sound(m, "도움 요청", "help"), 10)
        self.create_subscription(String, "/audio/noise_event", lambda m: self.on_sound(m, "큰 소리"), 10)
        self.create_subscription(RobotAction, "/emotion/action", self.on_action, 10)
        self.create_subscription(NavigationResult, "/navigation/result", self.on_navigation, 10)

    def on_sound(self, message, what, kind=None):
        try:
            event = json.loads(message.data)
            if kind and event.get("kind") != kind:
                return
            bearing = float(event["bearing_rad"])
        except (ValueError, TypeError, KeyError, AttributeError):
            return   # 방향을 모르는 소리
        now = time.monotonic()
        if not math.isfinite(bearing) or self.turning or now < self.next_turn or now < self.busy_until:
            return
        bearing = math.remainder(bearing, 2 * math.pi)
        side = f"{'왼쪽' if bearing > 0 else '오른쪽'} {abs(math.degrees(bearing)):.0f}도"
        if abs(bearing) < MIN_TURN:
            return
        if not self.get_parameter("enable_motion").value:
            self.get_logger().info(f"{what} · {side} · 주행이 꺼져 있어 돌지 않음")
            return
        if not self.spin.server_is_ready():
            self.get_logger().warning(f"{what} · {side} · Nav2가 준비되지 않아 돌지 못함")
            return
        self.get_logger().info(f"{what} · {side}로 돌기")
        goal = Spin.Goal()
        goal.target_yaw = bearing
        goal.time_allowance.sec = int(TURN_LIMIT_S)
        self.turning, self.stop_requested, self.goal_handle = True, False, None
        self.spin.send_goal_async(goal).add_done_callback(self.on_accepted)

    def on_accepted(self, future):
        try:
            handle = future.result()
        except Exception as error:
            self.finish(f"회전 요청 오류 · {error}")
            return
        if not handle.accepted:
            self.finish("Nav2가 회전을 거부함")
            return
        self.goal_handle = handle
        handle.get_result_async().add_done_callback(self.on_result)
        if self.stop_requested:
            handle.cancel_goal_async()

    def on_result(self, future):
        try:
            done = future.result().status == GoalStatus.STATUS_SUCCEEDED
        except Exception:
            done = False
        self.finish("소리 난 쪽으로 돌았음" if done else "회전을 끝내지 못함")

    def finish(self, text):
        self.turning, self.goal_handle = False, None
        self.next_turn = time.monotonic() + COOLDOWN_S
        self.get_logger().info(text)

    def stop(self):
        if self.turning and not self.stop_requested:
            self.stop_requested = True
            if self.goal_handle is not None:
                self.goal_handle.cancel_goal_async()

    def on_action(self, action):
        if action.type in (RobotAction.APPROACH, RobotAction.CHECK_ON):
            self.busy_until = time.monotonic() + BUSY_S
            self.stop()
        elif action.type in FALL_RESULTS:
            self.busy_until = 0.0
        elif action.type == RobotAction.STOP:
            self.stop()

    def on_navigation(self, result):
        self.busy_until = time.monotonic() + 2.0   # 낙상이면 곧바로 안부 묻기가 이어진다


def main():
    rclpy.init()
    node = SoundTurn()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
