"""Orin ↔ MCU 시리얼 브리지 노드. docs/serial_protocol.md 6장.

- ESP32 화면: /robot/expression의 face → SET_EXPRESSION, HEAD_TOUCH → /hardware/touch (part=head)
- ESP32 화면: 터틀봇 /battery_state 전압이 낮으면 → SET_BATTERY_LOW
- Nucleo 바디: BODY_TOUCH → /hardware/touch (part=body), BODY_EVENT → /hardware/body

포트 열기, HELLO, 하트비트, ACK·재전송, 끊김 뒤 다시 열기는 mcu_link.McuLink가 한다.
"""

import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from sensor_msgs.msg import BatteryState

from care_interfaces.msg import BodyEvent, Expression, Touch
from care_hardware import serial_protocol as sp
from care_hardware.battery_monitor import BatteryMonitor
from care_hardware.mcu_link import McuLink
from care_hardware.touch_gesture import TouchClassifier


class RosLogger:
    def __init__(self, logger):
        self._log = logger

    def info(self, msg):
        self._log.info(msg)

    def warning(self, msg):
        self._log.warning(msg)

    def error(self, msg):
        self._log.error(msg)

    def debug(self, msg):
        self._log.debug(msg)


class SerialBridge(Node):
    def __init__(self):
        super().__init__("serial_bridge")
        p = self.declare_parameter
        p("face_port", "/dev/mobi_face")
        p("body_port", "/dev/mobi_body")
        p("baud", 115200)
        p("enable_face", True)
        p("enable_body", True)
        p("tick_hz", 200.0)
        p("imu_stream_hz", 0)
        p("tap_max_s", 1.2)
        p("hold_s", 1.2)
        p("body_release_timeout_s", 0.5)
        p("head_release_timeout_s", 0.3)
        p("stroke_min_electrodes", 3)
        p("stroke_min_px", 120.0)
        p("battery_topic", "/battery_state")
        p("battery_low_v", 11.0)
        p("battery_ok_v", 11.3)
        p("battery_hold_s", 10.0)
        g = self.get_parameter

        log = RosLogger(self.get_logger())
        baud = g("baud").value
        self.links = []
        self.face = self.body = None
        if g("enable_face").value:
            self.face = McuLink("face", g("face_port").value, sp.DEVICE_FACE, baud,
                                logger=log, on_event=self.on_face_event)
            self.links.append(self.face)
        if g("enable_body").value:
            self.body = McuLink("body", g("body_port").value, sp.DEVICE_BODY, baud,
                                logger=log, on_event=self.on_body_event)
            imu_hz = g("imu_stream_hz").value
            if not 0 <= imu_hz <= 50:
                self.get_logger().error(f"imu_stream_hz={imu_hz}는 0~50 밖이라 0(끔)으로 씁니다")
                imu_hz = 0
            self.body.set_state(sp.SET_IMU_STREAM, sp.pack(sp.SET_IMU_STREAM, imu_hz))
            self.links.append(self.body)

        common = dict(tap_max_s=g("tap_max_s").value, hold_s=g("hold_s").value)
        self.head_touch = TouchClassifier(
            "head", release_timeout_s=g("head_release_timeout_s").value,
            stroke_min_px=g("stroke_min_px").value, **common)
        self.body_touch = TouchClassifier(
            "body", release_timeout_s=g("body_release_timeout_s").value,
            stroke_min_electrodes=g("stroke_min_electrodes").value, **common)
        # 판정용 시각은 단조 시계, 메시지 stamp는 ROS 시계. 둘의 차이를 기억해 바꾼다.
        self.touch_pub = self.create_publisher(Touch, "/hardware/touch", 10)
        self.body_pub = self.create_publisher(BodyEvent, "/hardware/body", 10)
        state_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Expression, "/robot/expression", self.on_expression, state_qos)
        self.base_battery = BatteryMonitor(
            g("battery_low_v").value, g("battery_ok_v").value, g("battery_hold_s").value)
        self.base_battery_low = False
        if self.face is not None:
            self.create_subscription(
                BatteryState, g("battery_topic").value, self.on_base_battery, 10)
        self.create_timer(1.0 / g("tick_hz").value, self.tick)
        self.get_logger().info(
            "시리얼 브리지 시작: " + ", ".join(f"{l.name}={l.url}" for l in self.links))

    # ---- ROS → MCU ----

    def on_expression(self, msg):
        if self.face is None:
            return
        expr = sp.EXPRESSION_IDS.get(msg.face)
        if expr is None:
            self.get_logger().warning(f"표정 번호표에 없는 face '{msg.face}', 무시")
            return
        self.face.set_state(sp.SET_EXPRESSION, sp.pack(sp.SET_EXPRESSION, expr))

    def on_base_battery(self, msg):
        self.base_battery.update(msg.voltage, time.monotonic())

    def check_battery(self, now):
        low = self.base_battery.is_low(now)
        if low == self.base_battery_low:
            return
        self.base_battery_low = low
        if low:
            self.get_logger().warning(f"바퀴 배터리 부족: {self.base_battery.voltage:.1f}V")
        else:
            self.get_logger().info("바퀴 배터리 부족 알림 끔")
        self.face.set_state(sp.SET_BATTERY_LOW,
                            sp.pack(sp.SET_BATTERY_LOW, sp.BATTERY_BASE if low else 0))

    # ---- MCU → ROS ----

    def on_face_event(self, frame, now):
        if frame.cmd == sp.HEAD_TOUCH:
            event, x, y, _t_ms = frame.fields()
            self.publish_gesture(self.head_touch.head_frame(event, x, y, now))

    def on_body_event(self, frame, now):
        if frame.cmd == sp.BODY_TOUCH:
            electrodes, _t_ms = frame.fields()
            self.publish_gesture(self.body_touch.body_frame(electrodes, now))
        elif frame.cmd == sp.BODY_EVENT:
            kind, value, _t_ms = frame.fields()
            name = sp.BODY_KIND_NAMES.get(kind)
            if name is None:
                self.get_logger().warning(f"모르는 BODY_EVENT kind={kind}")
                return
            msg = BodyEvent()
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.kind = name
            self.body_pub.publish(msg)
            self.get_logger().info(f"몸 사건: {name} (value={value})")
        # IMU_SAMPLE은 /hardware/imu_raw 합의 전이라 내보내지 않는다

    def publish_gesture(self, gesture):
        if gesture is None:
            return
        msg = Touch()
        # 단조 시계로 잰 시작 시각을 ROS 시각으로 옮긴다
        ago = time.monotonic() - gesture.start
        stamp_ns = self.get_clock().now().nanoseconds - int(ago * 1e9)
        msg.header.stamp = Time(nanoseconds=max(stamp_ns, 0)).to_msg()
        msg.part = gesture.part
        msg.gesture = gesture.gesture
        msg.duration = float(gesture.duration)
        self.touch_pub.publish(msg)
        self.get_logger().info(
            f"터치: {gesture.part} {gesture.gesture} ({gesture.duration:.2f}초)")

    def tick(self):
        for link in self.links:
            link.tick()
        now = time.monotonic()
        self.check_battery(now)
        self.publish_gesture(self.head_touch.tick(now))
        self.publish_gesture(self.body_touch.tick(now))


def main():
    rclpy.init()
    node = SerialBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        for link in node.links:
            link.close()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
