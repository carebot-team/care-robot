"""소리 난 쪽으로 도는 노드. Nav2 대신 같은 Spin 액션 서버를 띄워 시험한다. 실제 로봇은 움직이지 않는다."""

import json
import math
import threading
import time

import pytest

rclpy = pytest.importorskip("rclpy")
pytest.importorskip("nav2_msgs.action")
from nav2_msgs.action import Spin  # noqa: E402
from rclpy.action import ActionServer, CancelResponse  # noqa: E402
from rclpy.callback_groups import ReentrantCallbackGroup  # noqa: E402
from rclpy.executors import MultiThreadedExecutor  # noqa: E402
from rclpy.parameter import Parameter  # noqa: E402
from std_msgs.msg import String  # noqa: E402

from care_interfaces.msg import NavigationResult, RobotAction  # noqa: E402
from care_navigation import sound_turn  # noqa: E402


@pytest.fixture
def robot():
    rclpy.init()
    node, nav = sound_turn.SoundTurn(), rclpy.create_node("fake_nav2")
    node.set_parameters([Parameter("enable_motion", value=True)])
    goals, canceled, release = [], [], threading.Event()

    def execute(handle):
        goals.append(math.degrees(handle.request.target_yaw))
        while not release.is_set():
            if handle.is_cancel_requested:
                canceled.append(True)
                handle.canceled()
                return Spin.Result()
            time.sleep(0.01)
        handle.succeed()
        return Spin.Result()

    server = ActionServer(nav, Spin, "spin", execute, callback_group=ReentrantCallbackGroup(),
                          cancel_callback=lambda _: CancelResponse.ACCEPT)
    executor = MultiThreadedExecutor(4)
    executor.add_node(node)
    executor.add_node(nav)
    spin = threading.Thread(target=executor.spin, daemon=True)
    spin.start()
    assert node.spin.wait_for_server(5.0)

    class Robot:
        def __init__(self):
            self.node, self.goals, self.canceled, self.release = node, goals, canceled, release

        def call(self, degrees, kind="help"):
            node.on_sound(String(data=json.dumps({"bearing_rad": math.radians(degrees), "kind": kind})), "도움 요청", "help")

        def bang(self, **event):
            node.on_sound(String(data=json.dumps(event)), "큰 소리")

        def act(self, kind):
            node.on_action(RobotAction(type=kind, action_id=1))

    yield Robot()
    release.set()
    time.sleep(0.1)
    executor.shutdown()
    spin.join(5)
    server.destroy()
    node.destroy_node()
    nav.destroy_node()
    rclpy.try_shutdown()


def until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "시간 안에 끝나지 않음"
        time.sleep(0.01)


def test_turns_once_toward_the_call(robot):
    robot.call(160)
    until(lambda: robot.goals)
    robot.call(-90)                 # 도는 중에 또 들린 말
    robot.release.set()
    until(lambda: not robot.node.turning)
    robot.call(-90)                 # 방금 돌았음
    time.sleep(0.2)
    assert robot.goals == [pytest.approx(160)]


def test_ignores_talk_front_and_unknown_direction(robot):
    robot.call(120, kind="voice")
    robot.call(15)
    robot.bang(level=0.9)
    robot.bang(level=0.9, bearing_rad=None)
    robot.node.on_sound(String(data="[1]"), "큰 소리")
    time.sleep(0.2)
    assert robot.goals == [] and not robot.node.turning


def test_bang_with_direction_turns(robot):
    robot.bang(level=0.9, bearing_rad=math.radians(-170))
    until(lambda: robot.goals)
    assert robot.goals == [pytest.approx(-170)]


def test_does_not_move_unless_enabled(robot):
    robot.node.set_parameters([Parameter("enable_motion", value=False)])
    robot.call(160)
    time.sleep(0.2)
    assert robot.goals == []


@pytest.mark.parametrize("kind", [RobotAction.APPROACH, RobotAction.CHECK_ON, RobotAction.STOP])
def test_fall_response_or_stop_cancels_turn(robot, kind):
    robot.call(160)
    until(lambda: robot.goals)
    robot.act(kind)
    until(lambda: robot.canceled and not robot.node.turning)


def test_stays_still_during_fall_response(robot):
    robot.act(RobotAction.APPROACH)
    robot.call(160)
    robot.node.on_navigation(NavigationResult())
    robot.act(RobotAction.CHECK_ON)
    robot.call(160)
    time.sleep(0.2)
    assert robot.goals == []
    robot.act(RobotAction.FALL_OK)
    robot.call(160)
    until(lambda: robot.goals)
