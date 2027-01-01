"""목·팔 서보 노드. /robot/expression의 몸짓·시선을 받아 서보 6개를 움직이고 /joint_states로 알린다.

use_mock:=true (지금 기본값)면 모터 없이 각도만 계산해 로그와 /joint_states로 내보낸다.
실제 서보(STS3215, Waveshare 버스 서보 어댑터)는 부품 도착 후 RealServos에 채운다. 토픽은 그대로다.

    ros2 run care_hardware servo_node --ros-args -p use_mock:=true
"""

import math
import time

import rclpy
from rclpy.clock import Clock, ClockType
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import JointState

from care_interfaces.msg import Expression, PersonArray

from care_hardware.servo_motion import JOINTS, NECK, Motion, look_error, pick_person


class MockServos:
    """모터 대신 각도를 받기만 한다."""

    def write(self, positions):
        pass

    def close(self):
        pass


class RealServos:
    """STS3215 6개. 부품 도착 후 구현 (포트, 서보 ID, 0° 위치 보정)."""

    def __init__(self, port):
        raise NotImplementedError(
            f"실제 서보 드라이버는 아직 없습니다 (port={port}). 지금은 use_mock:=true로 실행하세요.")


class ServoNode(Node):
    def __init__(self):
        super().__init__("servo_node")
        self.declare_parameter("use_mock", True)
        self.declare_parameter("port", "/dev/ttyUSB0")
        self.declare_parameter("rate_hz", 30.0)
        self.declare_parameter("max_speed_deg", 120.0)
        self.declare_parameter("log_every_s", 1.0)

        use_mock = self.get_parameter("use_mock").value
        rate = self.get_parameter("rate_hz").value
        if not rate > 0:
            raise ValueError(f"rate_hz는 0보다 커야 합니다 (받은 값 {rate})")
        self.servos = MockServos() if use_mock else RealServos(self.get_parameter("port").value)
        self.motion = Motion(self.get_parameter("max_speed_deg").value)
        self.target_person = ""
        self.log_every = self.get_parameter("log_every_s").value
        self.last_log = 0.0
        self.was_moving = False

        # care_emotion이 transient_local로 보내므로 늦게 켜져도 마지막 명령을 받는다
        expression_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Expression, "/robot/expression", self.on_expression, expression_qos)
        self.create_subscription(PersonArray, "/perception/people", self.on_people, 10)
        self.create_subscription(JointState, "/robot/neck_target", self.on_neck_target, 1)
        self.joint_pub = self.create_publisher(JointState, "/joint_states", 10)

        self.last_tick = time.monotonic()
        # dt를 time.monotonic()으로 재므로 타이머도 벽시계(STEADY)로 맞춘다 (use_sim_time에서도 30Hz 유지)
        self.create_timer(1.0 / rate, self.tick, clock=Clock(clock_type=ClockType.STEADY_TIME))
        self.get_logger().info(
            f"서보 노드 시작 ({'가짜' if use_mock else '실제'} 서보, {rate:.0f}Hz): {', '.join(JOINTS)}")

    def on_expression(self, msg):
        now = time.monotonic()
        gaze = msg.gaze or Expression.GAZE_HOLD
        if self.motion.set_gaze(gaze, now):
            self.target_person = msg.target_person_id   # 시선을 받아들였을 때만 대상도 바꾼다
        else:
            self.get_logger().warning(f"모르는 시선 '{msg.gaze}'는 무시합니다 (follow, search, hold)")
            gaze = f"(무시, {self.motion.gaze_mode} 유지)"
        gesture = msg.gesture or "none"
        if not self.motion.set_gesture(gesture, now):
            self.get_logger().warning(f"모르는 몸짓 '{msg.gesture}'는 무시합니다 (none, nod, shake, wave, flap, droop)")
            gesture = "(무시)"
        if self.motion.gaze_mode == Expression.GAZE_FOLLOW:
            who = f"대상 {self.target_person}" if self.target_person else "가장 가까운 사람"
            gaze = f"{gaze} ({who})"
        self.get_logger().info(f"표현 받음: 몸짓 {gesture}, 시선 {gaze}")

    def on_people(self, msg):
        people = [(p.person_id, (p.position.x, p.position.y, p.position.z)) for p in msg.people]
        position = pick_person(people, self.target_person, msg.header.frame_id)
        if position is not None:
            self.motion.see(look_error(position, msg.header.frame_id))

    def on_neck_target(self, msg):
        """정책 노드(월드모델)가 정한 목 각도. 이름은 JOINTS와 같고 단위는 rad."""
        joints = dict(zip(msg.name, msg.position))
        if all(name in joints for name in NECK):
            self.motion.aim(*(math.degrees(joints[name]) for name in NECK), time.monotonic())

    def tick(self):
        now = time.monotonic()
        dt, self.last_tick = now - self.last_tick, now
        positions, velocity = self.motion.step(now, dt)
        self.servos.write(positions)

        state = JointState()
        state.header.stamp = self.get_clock().now().to_msg()
        state.name = list(JOINTS)
        state.position = [math.radians(positions[n]) for n in JOINTS]
        state.velocity = [math.radians(velocity[n]) for n in JOINTS]
        self.joint_pub.publish(state)

        moving = any(abs(v) > 0.5 for v in velocity.values())
        if (moving and now - self.last_log >= self.log_every) or (self.was_moving and not moving):
            self.last_log = now
            angles = ", ".join(f"{n.replace('_joint', '')} {positions[n]:+.0f}" for n in JOINTS)
            self.get_logger().info(f"{'움직임' if moving else '멈춤'} (도): {angles}")
        self.was_moving = moving

    def destroy_node(self):
        self.servos.close()
        super().destroy_node()


def main():
    rclpy.init()
    try:
        node = ServoNode()
    except (NotImplementedError, ValueError) as error:
        rclpy.logging.get_logger("servo_node").error(str(error))
        rclpy.try_shutdown()
        raise SystemExit(1)  # launch·스크립트가 실패를 알 수 있게 0이 아닌 코드로 끝낸다
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
