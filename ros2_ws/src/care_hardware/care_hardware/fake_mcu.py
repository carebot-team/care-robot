"""가짜 ESP32 화면 / Nucleo 바디. 실제 보드 없이 시리얼 브리지를 시험한다 (Linux 전용).

가상 시리얼 포트 쌍(pty)을 만들고, 브리지가 열 쪽을 --link 경로에 심볼릭 링크로 걸어 둔다.
MCU 쪽 규칙(docs/serial_protocol.md)대로 HELLO_REPLY, STATUS(1초), ACK를 보내고,
HEARTBEAT가 2초 동안 안 오면 끊김 상태로 바뀐다 (ESP32: sleepy 표정).

표준 입력으로 한 줄씩 명령을 받는다 (--script로 "명령@초,명령@초"도 된다):
  body: stroke, tap, hold, lift, putdown, tilt
  face: htap, hstroke, hhold
  공통: garbage (깨진 바이트 보내기), reboot (재부팅 흉내), drop-ack N (다음 ACK N개 안 보냄),
        mute N (N초 동안 아무것도 안 보내고 안 받기), quit

    ros2 run care_hardware fake_mcu --device body --link /tmp/mobi_test/body
"""

import argparse
import os
import queue
import select
import signal
import sys
import termios
import threading
import time
import tty

from care_hardware import serial_protocol as sp

FW_VERSION = 0x0001
HEARTBEAT_LOST_S = 2.0


class FakeMcu:
    def __init__(self, device, link_path, fw_version=FW_VERSION, proto_major=sp.PROTO_MAJOR):
        self.device = device
        self.name = sp.DEVICE_NAMES[device]
        self.link_path = link_path
        self.fw_version = fw_version
        self.proto_major = proto_major
        self.master, slave = os.openpty()
        tty.setraw(slave)
        attrs = termios.tcgetattr(slave)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        self.slave_name = os.ttyname(slave)
        self._slave = slave  # 열어 둬야 브리지가 닫았다 열어도 master가 EIO로 죽지 않는다
        os.makedirs(os.path.dirname(link_path) or ".", exist_ok=True)
        tmp = link_path + ".tmp"
        if os.path.lexists(tmp):
            os.unlink(tmp)
        os.symlink(self.slave_name, tmp)
        os.replace(tmp, link_path)

        self.parser = sp.FrameParser()
        self.tx_seq = 0
        self.boot_at = time.monotonic()
        self.last_heartbeat_at = None
        self.heartbeat_lost = False
        self.expression = 0
        self.imu_rate = 0
        self.drop_acks = 0
        self.mute_until = 0.0
        self.rx_bad_reported = 0
        self.commands = queue.Queue()
        self.scheduled = []  # (실행 시각, 명령)
        self.running = True

    # ---- 출력 ----

    def log(self, msg):
        print(f"[fake {self.name}] {msg}", flush=True)

    def uptime_ms(self):
        return int((time.monotonic() - self.boot_at) * 1000) & 0xFFFFFFFF

    def send(self, cmd, payload=b""):
        if time.monotonic() < self.mute_until:
            return
        frame = sp.encode(self.tx_seq, cmd, payload)
        self.tx_seq = (self.tx_seq + 1) & 0xFF
        os.write(self.master, frame)

    def send_hello_reply(self):
        self.send(sp.HELLO_REPLY, sp.pack(sp.HELLO_REPLY, self.device, self.proto_major,
                                          sp.PROTO_MINOR, self.fw_version))

    def send_status(self):
        flags = 1 << 5 if self.heartbeat_lost else 0
        self.send(sp.STATUS, sp.pack(sp.STATUS, self.device, self.uptime_ms(), flags,
                                     self.parser.bad_frames & 0xFFFF, 0))

    def ack(self, seq, result):
        if self.drop_acks > 0:
            self.drop_acks -= 1
            self.log(f"ACK 일부러 안 보냄 (seq={seq})")
            return
        self.send(sp.ACK, sp.pack(sp.ACK, seq, result))

    # ---- 받은 프레임 ----

    def handle(self, frame):
        cmd = frame.cmd
        if cmd == sp.HEARTBEAT:
            self.last_heartbeat_at = time.monotonic()
            if self.heartbeat_lost:
                self.heartbeat_lost = False
                if self.device == sp.DEVICE_FACE:
                    self.log(f"하트비트 돌아옴 → 표정 {sp.EXPRESSIONS[self.expression]} 복구")
                else:
                    self.log("하트비트 돌아옴")
            return
        if cmd == sp.HELLO:
            self.log("HELLO 받음 → HELLO_REPLY")
            self.send_hello_reply()
            return
        mine = {sp.DEVICE_FACE: (sp.SET_EXPRESSION, sp.SET_EYE_GAZE, sp.SET_BATTERY_LOW),
                sp.DEVICE_BODY: (sp.SET_IMU_STREAM,)}[self.device]
        if cmd not in mine:
            self.log(f"모르는 명령 {frame} → ACK result=1")
            self.ack(frame.seq, sp.RESULT_UNKNOWN_CMD)
            return
        if len(frame.payload) != sp.expected_len(cmd):
            if cmd in sp.NEEDS_ACK:  # ACK 없는 명령(SET_EYE_GAZE)은 조용히 버린다
                self.ack(frame.seq, sp.RESULT_BAD_LEN)
            return
        if cmd == sp.SET_EXPRESSION:
            (expr,) = frame.fields()
            if expr >= len(sp.EXPRESSIONS):
                self.log(f"모르는 표정 번호 {expr} → ACK result=2")
                self.ack(frame.seq, sp.RESULT_RANGE)
                return
            self.expression = expr
            self.log(f"표정 {sp.EXPRESSIONS[expr]} (seq={frame.seq})")
            self.ack(frame.seq, sp.RESULT_OK)
        elif cmd == sp.SET_EYE_GAZE:
            x, y, mode = frame.fields()
            self.log(f"눈 방향 x={x} y={y} mode={mode}")
        elif cmd == sp.SET_BATTERY_LOW:
            (low,) = frame.fields()
            if low & ~(sp.BATTERY_BASE | sp.BATTERY_SERVO):
                self.ack(frame.seq, sp.RESULT_RANGE)
                return
            self.log(f"부족한 배터리 비트 {low} (seq={frame.seq})")
            self.ack(frame.seq, sp.RESULT_OK)
        elif cmd == sp.SET_IMU_STREAM:
            (rate,) = frame.fields()
            if rate > 50:
                self.ack(frame.seq, sp.RESULT_RANGE)
                return
            self.imu_rate = rate
            self.log(f"IMU 스트리밍 {rate}Hz (seq={frame.seq})")
            self.ack(frame.seq, sp.RESULT_OK)

    # ---- 흉내 낼 동작 ----

    def body_touch(self, electrodes):
        self.send(sp.BODY_TOUCH, sp.pack(sp.BODY_TOUCH, electrodes, self.uptime_ms()))

    def head_touch(self, event, x, y):
        self.send(sp.HEAD_TOUCH, sp.pack(sp.HEAD_TOUCH, event, x, y, self.uptime_ms()))

    def run_command(self, line):
        parts = line.split()
        if not parts:
            return
        name, args = parts[0], parts[1:]
        self.log(f"> {line}")
        body = self.device == sp.DEVICE_BODY
        face = self.device == sp.DEVICE_FACE
        if name == "stroke" and body:
            # 전극 0 → 1 → 2 → 3 순서로 손이 지나감 (200ms 간격, 닿아 있는 동안 반복 규칙에 맞음)
            for e in (0b0001, 0b0011, 0b0110, 0b1100, 0b1000):
                self.body_touch(e)
                self.sleep(0.15)
            self.body_touch(0)
        elif name == "tap" and body:
            self.body_touch(0b0100)
            self.sleep(0.12)
            self.body_touch(0)
        elif name == "hold" and body:
            for _ in range(9):  # 1.8초 동안 200ms마다 다시 보냄
                self.body_touch(0b0010)
                self.sleep(0.2)
            self.body_touch(0)
        elif name in ("lift", "putdown", "tilt") and body:
            kind, value = {"lift": (sp.BODY_KIND_LIFTED, 1350),
                           "putdown": (sp.BODY_KIND_PUT_DOWN, 0),
                           "tilt": (sp.BODY_KIND_TILTED, 420)}[name]
            self.send(sp.BODY_EVENT, sp.pack(sp.BODY_EVENT, kind, value, self.uptime_ms()))
        elif name == "htap" and face:
            self.head_touch(sp.TOUCH_DOWN, 400, 240)
            self.sleep(0.1)
            self.head_touch(sp.TOUCH_UP, 401, 240)
        elif name == "hstroke" and face:
            self.head_touch(sp.TOUCH_DOWN, 250, 200)
            for x in range(280, 560, 30):
                self.sleep(0.06)
                self.head_touch(sp.TOUCH_MOVE, x, 205)
            self.head_touch(sp.TOUCH_UP, 560, 205)
        elif name == "hhold" and face:
            self.head_touch(sp.TOUCH_DOWN, 400, 240)
            for _ in range(25):
                self.sleep(0.07)
                self.head_touch(sp.TOUCH_MOVE, 400, 240)
            self.head_touch(sp.TOUCH_UP, 400, 240)
        elif name == "garbage":
            # 부팅 ROM 글자 + 가짜 시작 바이트 + CRC가 틀린 프레임
            os.write(self.master, b"ets Jun  8 2016 rst:0x1\r\n\xAA\xAA\x55\x02\x00\x81\x00\x00\x99")
        elif name == "reboot":
            self.boot_at = time.monotonic()
            self.expression = 0
            self.imu_rate = 0
            self.tx_seq = 0
            self.send_hello_reply()
        elif name == "drop-ack":
            self.drop_acks = int(args[0]) if args else 1
        elif name == "mute":
            self.mute_until = time.monotonic() + (float(args[0]) if args else 4.0)
        elif name == "quit":
            self.running = False
        else:
            self.log(f"이 장치에서 모르는 명령: {name}")

    def sleep(self, seconds):
        """동작을 흉내 내는 동안에도 받은 프레임은 처리한다."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.poll(min(0.01, end - time.monotonic()))

    # ---- 반복 ----

    def poll(self, timeout):
        ready, _, _ = select.select([self.master], [], [], max(timeout, 0))
        if not ready:
            self.parser.feed(b"", time.monotonic())
            return
        try:
            data = os.read(self.master, 4096)
        except OSError:
            return
        if time.monotonic() < self.mute_until:
            return
        for frame in self.parser.feed(data, time.monotonic()):
            self.handle(frame)

    def run(self, script=None):
        self.log(f"가상 포트 {self.slave_name} → {self.link_path}")
        threading.Thread(target=self._read_stdin, daemon=True).start()
        start = time.monotonic()
        for item in (script or "").split(","):
            if "@" in item:
                cmd, at = item.rsplit("@", 1)
                self.scheduled.append((start + float(at), cmd.strip()))
        self.send_hello_reply()  # 부팅 직후 한 번
        next_status = time.monotonic() + 1.0
        while self.running:
            self.poll(0.02)
            now = time.monotonic()
            if now >= next_status:
                next_status = now + 1.0
                self.send_status()
            if (self.last_heartbeat_at is not None and not self.heartbeat_lost
                    and now - self.last_heartbeat_at > HEARTBEAT_LOST_S):
                self.heartbeat_lost = True
                if self.device == sp.DEVICE_FACE:
                    self.log("하트비트 끊김 → 표정 sleepy")
                else:
                    self.log("하트비트 끊김 → error_flags 비트 5")
            for item in [s for s in self.scheduled if s[0] <= now]:
                self.scheduled.remove(item)
                self.run_command(item[1])
            while not self.commands.empty():
                self.run_command(self.commands.get())
        os.close(self.master)
        os.close(self._slave)

    def _read_stdin(self):
        for line in sys.stdin:
            self.commands.put(line.strip())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--device", choices=["face", "body"], required=True)
    ap.add_argument("--link", required=True, help="브리지가 열 경로 (심볼릭 링크로 만든다)")
    ap.add_argument("--script", default="", help='예: "stroke@3,lift@6"')
    ap.add_argument("--proto-major", type=int, default=sp.PROTO_MAJOR,
                    help="버전 불일치 시험용")
    args = ap.parse_args(argv)
    device = sp.DEVICE_FACE if args.device == "face" else sp.DEVICE_BODY
    mcu = FakeMcu(device, args.link, proto_major=args.proto_major)
    # SIGTERM에도 링크를 지운다. 남은 링크가 나중에 같은 번호로 다시 만들어진 pty를 가리킬 수 있다
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        mcu.run(args.script)
    except KeyboardInterrupt:
        pass
    finally:
        if os.path.islink(args.link) and os.readlink(args.link) == mcu.slave_name:
            os.unlink(args.link)


if __name__ == "__main__":
    main()
