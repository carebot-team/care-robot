"""Request and verify a Nav2 goal that stops short of the person."""

from dataclasses import dataclass
import math
import time

from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PointStamped
from nav2_msgs.action import NavigateToPose
import rclpy
from rclpy.action import ActionClient
from rclpy.clock import Clock, ClockType
from rclpy.node import Node
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from std_msgs.msg import Float32
from tf2_geometry_msgs import do_transform_point
from tf2_ros import Buffer, TransformException, TransformListener

from care_interfaces.msg import NavigationResult, RobotAction


@dataclass
class Approach:
    action_id: int
    position: PointStamped
    accepted_at: float
    accepted_ros_ns: int
    standoff: float
    target: object = None
    send_future: object = None
    handle: object = None
    result_future: object = None
    cancel_future: object = None
    cancel_reason: str = ""
    cancel_started_at: float = 0.0
    reported: bool = False


def pick_standoff(default, asked, age):
    """정책 노드가 방금(1초 안) 보낸 거리면 그 거리, 아니면 기본 거리. 0.7~1.5m를 벗어나지 않는다."""
    if asked is None or age > 1.0 or not math.isfinite(asked):
        return default
    return min(max(asked, 0.7), 1.5)


def goal_xy(robot_x, robot_y, person_x, person_y, standoff):
    dx, dy = person_x - robot_x, person_y - robot_y
    distance = math.hypot(dx, dy)
    yaw = math.atan2(dy, dx)
    return (
        distance,
        person_x - standoff * math.cos(yaw),
        person_y - standoff * math.sin(yaw),
        yaw,
    )


class PersonApproach(Node):
    def __init__(self):
        super().__init__("person_approach")
        self.declare_parameter("enable_motion", False)
        self.declare_parameter("map_frame", "map")
        self.declare_parameter("base_frame", "base_footprint")
        self.declare_parameter("standoff_m", 0.9)
        self.declare_parameter("arrival_tolerance_m", 0.2)
        self.declare_parameter("ready_timeout_s", 8.0)
        self.declare_parameter("goal_timeout_s", 45.0)
        self.map_frame = self.get_parameter("map_frame").value
        self.base_frame = self.get_parameter("base_frame").value
        self.standoff = self.get_parameter("standoff_m").value
        self.tolerance = self.get_parameter("arrival_tolerance_m").value
        if self.standoff < 0.7 or not 0.0 < self.tolerance <= 0.25:
            raise ValueError("정지 거리와 도착 허용 오차를 확인해 주세요.")

        self.active = None
        self.last_action_id = 0
        self.asked = (None, 0.0)    # (정책 노드가 바라는 거리 m, 받은 시각)
        self.transforms = Buffer(node=self)
        self.tf_listener = TransformListener(self.transforms, self)
        self.nav = ActionClient(self, NavigateToPose, "navigate_to_pose")
        self.results = self.create_publisher(NavigationResult, "/navigation/result", 10)
        self.create_subscription(RobotAction, "/emotion/action", self.on_action, 10)
        self.create_subscription(Float32, "/emotion/approach_distance", self.on_distance, 1)
        self.create_timer(0.15, self.tick, clock=Clock(clock_type=ClockType.STEADY_TIME))

    def report(self, action_id, status, detail):
        message = NavigationResult()
        message.header.stamp = self.get_clock().now().to_msg()
        message.header.frame_id = self.map_frame
        message.action_id = action_id
        message.result = status
        message.message = detail
        self.results.publish(message)
        self.get_logger().info(f"주행 결과 · {status} · {detail}")

    def finish(self, session, status, detail):
        if not session.reported:
            self.report(session.action_id, status, detail)
        self.active = None

    def on_distance(self, message):
        self.asked = (message.data, time.monotonic())

    def on_action(self, action):
        if action.type == RobotAction.STOP and self.active is not None:
            if action.action_id in (0, self.active.action_id):
                self.request_cancel(self.active, "정지 요청")
            return
        if (
            action.type != RobotAction.APPROACH
            or not action.action_id
            or action.action_id == self.last_action_id
        ):
            return

        self.last_action_id = action.action_id
        if self.active is not None:
            self.report(action.action_id, NavigationResult.FAILED, "이전 접근을 정리 중입니다.")
            return
        if not self.get_parameter("enable_motion").value:
            self.report(action.action_id, NavigationResult.CANCELED, "주행 비활성 상태입니다.")
            return

        position = PointStamped()
        position.header = action.target_point.header
        position.point = action.target_point.point
        stamp = position.header.stamp
        now_ros_ns = self.get_clock().now().nanoseconds
        age = (now_ros_ns - Time.from_msg(stamp).nanoseconds) / 1e9
        point = position.point
        if (
            not position.header.frame_id
            or not -0.25 <= age <= 2.0
            or not all(math.isfinite(value) for value in (point.x, point.y, point.z))
        ):
            self.report(action.action_id, NavigationResult.FAILED, "유효한 최신 사람 위치가 없습니다.")
            return

        asked, asked_at = self.asked
        standoff = pick_standoff(self.standoff, asked, time.monotonic() - asked_at)
        self.active = Approach(action.action_id, position, time.monotonic(), now_ros_ns, standoff)

    def robot_position(self):
        transform = self.transforms.lookup_transform(self.map_frame, self.base_frame, Time())
        if transform.header.stamp.sec or transform.header.stamp.nanosec:
            age = (self.get_clock().now().nanoseconds
                   - Time.from_msg(transform.header.stamp).nanoseconds) / 1e9
            if not -0.25 <= age <= 1.0:
                raise TransformException("로봇 위치가 최신 상태가 아닙니다.")
        return transform.transform.translation

    def map_position(self, point):
        if point.header.frame_id == self.map_frame:
            return point.point
        transform = self.transforms.lookup_transform(
            self.map_frame, point.header.frame_id, Time.from_msg(point.header.stamp)
        )
        return do_transform_point(point, transform).point

    def request_cancel(self, session, reason):
        if session.cancel_reason:
            return
        session.cancel_reason = reason
        session.cancel_started_at = time.monotonic()
        if session.send_future is None:
            self.finish(session, NavigationResult.CANCELED, reason)

    def start_goal(self, session):
        if not self.nav.server_is_ready():
            return
        try:
            target = self.map_position(session.position)
            robot = self.robot_position()
        except TransformException:
            return

        distance, x, y, yaw = goal_xy(robot.x, robot.y, target.x, target.y, session.standoff)
        if distance <= session.standoff + self.tolerance:
            self.finish(session, NavigationResult.SUCCEEDED, "사람 앞의 정지 거리 안에 있습니다.")
            return

        goal = NavigateToPose.Goal()
        goal.pose.header.frame_id = self.map_frame
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x = x
        goal.pose.pose.position.y = y
        goal.pose.pose.orientation.z = math.sin(yaw / 2)
        goal.pose.pose.orientation.w = math.cos(yaw / 2)
        session.target = target
        session.send_future = self.nav.send_goal_async(goal)
        self.get_logger().info(f"Nav2 목적지 · ({x:.2f}, {y:.2f}) · 사람과 {session.standoff:.2f}m 간격")

    def check_result(self, session):
        reply = session.result_future.result()
        if session.cancel_reason:
            self.finish(session, NavigationResult.CANCELED, session.cancel_reason)
            return
        if reply.status == GoalStatus.STATUS_CANCELED:
            self.finish(session, NavigationResult.CANCELED, "Nav2가 이동을 취소했습니다.")
            return
        if reply.status != GoalStatus.STATUS_SUCCEEDED or reply.result.error_code != 0:
            detail = reply.result.error_msg or "Nav2가 목적지 도착을 확인하지 못했습니다."
            self.finish(session, NavigationResult.FAILED, detail)
            return

        try:
            robot = self.robot_position()
        except TransformException:
            self.finish(session, NavigationResult.FAILED, "도착 위치를 확인할 TF가 없습니다.")
            return
        distance = math.hypot(robot.x - session.target.x, robot.y - session.target.y)
        if abs(distance - session.standoff) <= self.tolerance:
            self.finish(session, NavigationResult.SUCCEEDED, f"사람 앞 {distance:.2f}m에 도착했습니다.")
        else:
            self.finish(session, NavigationResult.FAILED, f"사람까지 {distance:.2f}m, 정지 거리 범위 밖입니다.")

    def tick(self):
        session = self.active
        if session is None:
            return
        elapsed = time.monotonic() - session.accepted_at
        if session.send_future is None:
            if elapsed > self.get_parameter("ready_timeout_s").value:
                self.finish(session, NavigationResult.FAILED, "Nav2 또는 지도·카메라 TF 준비 시간 초과")
            else:
                self.start_goal(session)
            return

        # Gazebo can run slower than the PC clock while rendering the scene.
        if self.get_parameter("use_sim_time").value:
            elapsed = (self.get_clock().now().nanoseconds - session.accepted_ros_ns) / 1e9
        if elapsed > self.get_parameter("goal_timeout_s").value:
            self.request_cancel(session, "접근 시간 초과")

        try:
            if session.handle is None and session.send_future.done():
                session.handle = session.send_future.result()
                if not session.handle.accepted:
                    self.finish(session, NavigationResult.FAILED, "Nav2가 목적지를 거부했습니다.")
                    return
                session.result_future = session.handle.get_result_async()
            if session.result_future is not None and session.result_future.done():
                self.check_result(session)
                return
            if session.cancel_reason and session.handle is not None and session.cancel_future is None:
                session.cancel_future = session.handle.cancel_goal_async()
        except Exception as error:
            if session.handle is not None and session.handle.accepted:
                self.request_cancel(session, f"Nav2 응답 오류: {error}")
            else:
                self.finish(session, NavigationResult.FAILED, f"Nav2 응답 오류: {error}")
                return

        if session.cancel_reason and not session.reported:
            if time.monotonic() - session.cancel_started_at > 2.0:
                self.report(session.action_id, NavigationResult.FAILED, session.cancel_reason)
                session.reported = True
                self.get_logger().warning("Nav2 취소 완료를 기다리는 동안 새 목표를 받지 않습니다.")


def main():
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = PersonApproach()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        if node.active is not None:
            node.request_cancel(node.active, "노드 종료")
            deadline = time.monotonic() + 2.0
            while node.active is not None and time.monotonic() < deadline:
                rclpy.spin_once(node, timeout_sec=0.1)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
