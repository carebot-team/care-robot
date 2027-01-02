"""실제 보드 없이 시리얼 브리지를 한 바퀴 시험한다 (Linux 전용).

가짜 ESP32·Nucleo(가상 시리얼 포트)와 serial_bridge 노드를 띄우고, 이 스크립트가 감정 노드 대신
"쓰다듬기 → love, 들어 올림 → surprised"로 답하면서 아래를 확인한다.

  가짜 쓰다듬기 → /hardware/touch → (대신 답하는 감정) → /robot/expression → 가짜 ESP32 표정
  톡·손 대기·머리 쓰다듬기, 들어 올림, ACK 유실 뒤 재전송, 깨진 바이트, MCU 재부팅,
  MCU 케이블 뽑힘·다시 꽂힘, 바퀴 배터리 부족 → 가짜 ESP32, 브리지 멈춤(하트비트 끊김 → sleepy → 복구)

다른 ROS 노드와 섞이지 않게 ROS_DOMAIN_ID를 따로 쓰고 localhost 안에서만 통신한다.

    ros2 run care_hardware serial_loop_check
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROS_ENV = {"ROS_DOMAIN_ID": "77", "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST",
           "PYTHONUNBUFFERED": "1",
           "RCUTILS_LOGGING_BUFFERED_STREAM": "0", "RCUTILS_COLORIZED_OUTPUT": "0"}


class Proc:
    """자식 프로세스 하나. 출력 줄을 모아 두고 기다릴 수 있게 한다."""

    def __init__(self, name, cmd, verbose):
        self.name = name
        self.lines = []
        self.cond = threading.Condition()
        self.verbose = verbose
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, bufsize=1,
                                  env={**os.environ, **ROS_ENV}, start_new_session=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            line = line.rstrip()
            if self.verbose:
                print(f"    | {self.name}: {line}", flush=True)
            with self.cond:
                self.lines.append(line)
                self.cond.notify_all()

    def mark(self):
        with self.cond:
            return len(self.lines)

    def wait(self, text, since=0, timeout=5.0, count=1):
        end = time.monotonic() + timeout
        with self.cond:
            while True:
                hits = [l for l in self.lines[since:] if text in l]
                if len(hits) >= count:
                    return True
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(left)

    def count(self, text, since=0):
        with self.cond:
            return sum(text in l for l in self.lines[since:])

    def send(self, command):
        self.p.stdin.write(command + "\n")
        self.p.stdin.flush()

    def stop(self):
        """프로세스 묶음 전체를 끈다 (ros2 run은 SIGTERM을 자식 노드에 넘기지 않는다)."""
        for sig, wait in ((signal.SIGINT, 5), (signal.SIGTERM, 3), (signal.SIGKILL, 2)):
            try:
                os.killpg(self.p.pid, sig)
            except ProcessLookupError:
                return
            try:
                self.p.wait(wait)
                os.killpg(self.p.pid, 0)  # 묶음에 남은 자식이 있나
            except subprocess.TimeoutExpired:
                continue
            except ProcessLookupError:
                return


def main(argv=None):
    ap = argparse.ArgumentParser(description="시리얼 브리지 한 바퀴 시험")
    ap.add_argument("-v", "--verbose", action="store_true", help="자식 프로세스 출력도 보기")
    args = ap.parse_args(argv)

    os.environ.update(ROS_ENV)
    import rclpy
    from rclpy.qos import DurabilityPolicy, QoSProfile
    from care_interfaces.msg import BodyEvent, Expression, Touch
    from sensor_msgs.msg import BatteryState

    tmp = tempfile.mkdtemp(prefix="mobi_serial_")
    face_link, body_link = os.path.join(tmp, "face"), os.path.join(tmp, "body")
    py = sys.executable

    def fake(device, link):
        return Proc(f"fake_{device}", [py, "-m", "care_hardware.fake_mcu",
                                       "--device", device, "--link", link], args.verbose)

    def bridge():
        return Proc("bridge", ["ros2", "run", "care_hardware", "serial_bridge", "--ros-args",
                               "-p", f"face_port:={face_link}", "-p", f"body_port:={body_link}",
                               "-p", "battery_hold_s:=1.0"],
                    args.verbose)

    rclpy.init()
    node = rclpy.create_node("serial_loop_check")
    touches, bodies = [], []
    state_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    expr_pub = node.create_publisher(Expression, "/robot/expression", state_qos)

    def publish_face(face):
        msg = Expression()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.face, msg.gesture, msg.gaze = face, "none", Expression.GAZE_HOLD
        expr_pub.publish(msg)

    battery_pub = node.create_publisher(BatteryState, "/battery_state", 10)

    def publish_battery(voltage, seconds):
        for _ in range(int(seconds * 10)):
            battery_pub.publish(BatteryState(voltage=voltage))
            time.sleep(0.1)

    def on_touch(msg):
        touches.append((msg.part, msg.gesture, round(msg.duration, 2)))
        if msg.gesture == "stroke":
            publish_face("love")  # 감정 노드 대신: 쓰다듬으면 하트

    def on_body(msg):
        bodies.append(msg.kind)
        if msg.kind == BodyEvent.LIFTED:
            publish_face("surprised")

    node.create_subscription(Touch, "/hardware/touch", on_touch, 10)
    node.create_subscription(BodyEvent, "/hardware/body", on_body, 10)
    spinning = True

    def spin():
        while spinning and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.05)

    spin_thread = threading.Thread(target=spin, daemon=True)
    spin_thread.start()

    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok)))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""),
              flush=True)

    def wait_until(pred, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pred():
                return True
            time.sleep(0.02)
        return False

    face, body = fake("face", face_link), fake("body", body_link)
    time.sleep(0.5)
    br = bridge()
    procs = [face, body, br]
    try:
        check("1. 브리지가 두 가짜 MCU에 HELLO, 연결됨",
              face.wait("HELLO 받음", timeout=15) and body.wait("HELLO 받음", timeout=5)
              and br.wait("[face] 연결됨", timeout=5) and br.wait("[body] 연결됨", timeout=5))
        check("   IMU 스트리밍 설정(0Hz) 전달·ACK", body.wait("IMU 스트리밍 0Hz", timeout=3))
        time.sleep(0.5)

        m = face.mark()
        publish_face("neutral")
        check("2. /robot/expression neutral → 가짜 ESP32", face.wait("표정 neutral", m, 3))

        m = face.mark()
        touches.clear()
        body.send("stroke")
        ok_touch = wait_until(lambda: ("body", "stroke") in [t[:2] for t in touches])
        ok_face = face.wait("표정 love", m, 5)
        check("3. 가짜 몸통 쓰다듬기 → /hardware/touch stroke → love → 가짜 ESP32",
              ok_touch and ok_face, f"touch={touches}")

        touches.clear()
        body.send("tap")
        check("4. 몸통 톡 → tap", wait_until(lambda: ("body", "tap") in [t[:2] for t in touches]),
              f"{touches}")
        touches.clear()
        body.send("hold")
        check("5. 몸통 손 대기 → hold 한 번",
              wait_until(lambda: ("body", "hold") in [t[:2] for t in touches], 4)
              and (time.sleep(1.0) or len(touches) == 1), f"{touches}")
        touches.clear()
        face.send("hstroke")
        check("6. 머리 쓰다듬기 → head stroke",
              wait_until(lambda: ("head", "stroke") in [t[:2] for t in touches]), f"{touches}")
        touches.clear()
        face.send("htap")
        check("   머리 톡 → head tap",
              wait_until(lambda: ("head", "tap") in [t[:2] for t in touches]), f"{touches}")

        m = face.mark()
        bodies.clear()
        body.send("lift")
        check("7. 들어 올림 → /hardware/body lifted → surprised → 가짜 ESP32",
              wait_until(lambda: "lifted" in bodies) and face.wait("표정 surprised", m, 5),
              f"{bodies}")

        m = face.mark()
        face.send("drop-ack 1")
        time.sleep(0.2)
        publish_face("sad")
        ok = face.wait("표정 sad", m, 3, count=2) and face.wait("ACK 일부러 안 보냄", m, 1)
        time.sleep(0.5)
        check("8. ACK 유실 → 같은 SEQ로 다시 보냄", ok,
              f"sad 받은 횟수={face.count('표정 sad', m)}")

        m = face.mark()
        face.send("garbage")
        time.sleep(0.3)
        touches.clear()
        face.send("htap")
        check("9. 깨진 바이트(부팅 글자·CRC 오류) 뒤에도 정상 동작",
              wait_until(lambda: ("head", "tap") in [t[:2] for t in touches]))

        m = face.mark()
        face.send("reboot")
        check("10. MCU 재부팅(예고 없는 HELLO_REPLY) → 마지막 표정 sad 다시 보냄",
              face.wait("표정 sad", m, 3) and br.wait("재부팅", 0, 1))

        m = br.mark()
        face.send("quit")
        face.p.wait(5)
        lost = br.wait("[face] 연결 끊김", m, 5)
        face = fake("face", face_link)
        procs.append(face)
        check("11. ESP32 케이블 뽑힘 → 감지 → 다시 꽂으면 재연결·표정 sad 복구",
              lost and face.wait("HELLO 받음", 0, 5) and face.wait("표정 sad", 0, 5))

        m = br.mark()
        body.send("mute 4.5")
        lost = br.wait("[body] 연결 끊김", m, 6)
        check("12. Nucleo 응답 멈춤 → STATUS 3초 끊김 감지 → 다시 연결",
              lost and br.wait("[body] 연결됨", m, 6))

        m = face.mark()
        publish_battery(10.8, 2)
        low = face.wait("부족한 배터리 비트 1", m, 3)
        publish_battery(12.0, 2)
        check("13. 바퀴 배터리 전압 낮음 → 가짜 ESP32에 부족, 회복 → 꺼짐",
              low and face.wait("부족한 배터리 비트 0", m, 3))

        m = face.mark()
        br.stop()
        sleepy = face.wait("표정 sleepy", m, 4)
        br = bridge()
        procs.append(br)
        back = face.wait("하트비트 돌아옴", m, 15) and face.wait("표정 sad", m, 5)
        check("14. 브리지 멈춤 → 2초 뒤 ESP32 sleepy → 브리지 다시 켜면 복구", sleepy and back)
    finally:
        spinning = False
        for p in procs:
            for cmd in ("quit",):
                try:
                    if p.name.startswith("fake"):
                        p.send(cmd)
                except (BrokenPipeError, OSError, ValueError):
                    pass
            p.stop()
        spin_thread.join(1)
        node.destroy_node()
        rclpy.try_shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(ok for _, ok in results)
    print(f"\n{passed}/{len(results)} 통과")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
