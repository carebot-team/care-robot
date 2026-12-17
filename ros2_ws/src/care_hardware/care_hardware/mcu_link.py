"""MCU 한 개와의 시리얼 연결 관리. docs/serial_protocol.md 1장, 5장.

ROS에 의존하지 않는다. 브리지 노드가 주기적으로 tick()을 부르면 이 클래스가
포트 열기(DTR·RTS 끄고), HELLO, 하트비트, ACK 대기·재전송, STATUS 감시, 끊김 뒤 다시 열기를 한다.

ACK가 필요한 명령(표정, IMU 스트리밍)은 "보낼 명령"이 아니라 "MCU가 가져야 할 상태"로 다룬다.
set_state()로 원하는 값을 정해 두면, 연결될 때·MCU가 재부팅될 때마다 마지막 값을 다시 보낸다.
같은 명령이 ACK를 기다리는 동안 새 값이 오면 마지막 값만 보낸다.
"""

import time

from care_hardware import serial_protocol as sp

HEARTBEAT_PERIOD_S = 0.5
ACK_TIMEOUT_S = 0.1
MAX_RETRIES = 2
STATUS_TIMEOUT_S = 3.0
REOPEN_PERIOD_S = 1.0
HELLO_CYCLE_S = 1.0  # HELLO 3번(처음 + 재전송 2번)에 답이 없으면 이 간격으로 다시 시도
HELLO_LATE_REPLY_S = 0.5  # 마지막 HELLO 뒤 이 안에 온 HELLO_REPLY는 재전송한 HELLO의 늦은 답으로 본다


def open_serial(url, baud):
    """DTR·RTS를 끈 채로 포트를 연다 (ESP32 자동 리셋 방지, 1장)."""
    import serial  # pyserial

    port = serial.serial_for_url(url, do_not_open=True, baudrate=baud, timeout=0,
                                 write_timeout=0.2)
    port.dtr = False
    port.rts = False
    port.open()
    return port


class _Logger:
    def info(self, msg):
        print(msg)

    warning = error = debug = info


class McuLink:
    def __init__(self, name, url, expect_device, baud=115200, clock=time.monotonic,
                 logger=None, opener=open_serial, on_event=None, on_ready=None):
        self.name = name
        self.url = url
        self.baud = baud
        self.expect_device = expect_device
        self.clock = clock
        self.log = logger or _Logger()
        self.opener = opener
        self.on_event = on_event or (lambda frame, now: None)
        self.on_ready = on_ready or (lambda info: None)

        self.port = None
        self.parser = sp.FrameParser()
        self.tx_seq = 0
        self.next_open_at = 0.0
        self.open_fail_logged = False

        self.ready = False          # 맞는 장치에서 맞는 버전의 HELLO_REPLY를 받음
        self.incompatible = False   # 장치나 proto_major가 다름: 명령을 보내지 않는다
        self.device_info = None
        self.hello = None           # {"seq", "sent_at", "tries"}: HELLO_REPLY 기다리는 중
        self.next_hello_at = 0.0
        self.last_hello_at = None   # 마지막으로 HELLO를 보낸 시각
        self.next_heartbeat_at = 0.0
        self.last_status_at = None
        self.last_uptime = None
        self.last_error_flags = 0

        self.states = {}            # cmd -> payload (MCU가 가져야 할 마지막 값)
        self.dirty = []             # 다시 보내야 할 cmd, 순서대로
        self.acked = {}             # cmd -> MCU가 ACK한 마지막 payload
        self.pending = None         # {"cmd", "seq", "payload", "frame", "sent_at", "tries"}

        self.rx_last_seq = None
        self.rx_missed = 0
        self.stats = {"frames_rx": 0, "acks_ok": 0, "acks_failed": 0, "retries": 0,
                      "reconnects": 0, "unknown_rx": 0}

    # ---- 바깥에서 부르는 것 ----

    @property
    def connected(self):
        return self.port is not None

    def set_state(self, cmd, payload):
        """ACK가 필요한 상태 명령의 원하는 값을 정한다."""
        if self.states.get(cmd) == payload and (
                cmd in self.dirty or self.acked.get(cmd) == payload
                or (self.pending and self.pending["cmd"] == cmd)):
            return  # 이미 보냈거나 보낼 예정
        self.states[cmd] = payload
        if cmd not in self.dirty:
            self.dirty.append(cmd)

    def send_now(self, cmd, payload=b""):
        """ACK 없는 명령 (예: SET_EYE_GAZE). 연결이 안 됐으면 버린다."""
        if self.ready:
            self._write(cmd, payload)

    def close(self):
        if self.port is not None:
            try:
                self.port.close()
            except Exception:  # noqa: BLE001 - 닫다가 난 오류는 무시
                pass
        self.port = None
        self.ready = False
        self.hello = None
        self.pending = None
        self.parser = sp.FrameParser()
        self.rx_last_seq = None

    def tick(self):
        now = self.clock()
        if self.port is None:
            if now >= self.next_open_at:
                self._try_open(now)
            if self.port is None:
                return
        try:
            # timeout=0이라 막히지 않는다. read(0)은 OS read를 부르지 않아 끊김을 못 알아채므로 최소 1
            data = self.port.read(self.port.in_waiting or 1)
        except Exception as exc:  # noqa: BLE001 - pyserial, OSError 모두
            self._lost(now, f"포트 읽기 오류: {exc}")
            return
        for frame in self.parser.feed(data, now):
            self._handle(frame, now)
        if self.port is None:
            return
        self._tick_hello(now)
        self._tick_heartbeat(now)
        self._tick_reliable(now)
        if (self.ready and self.last_status_at is not None
                and now - self.last_status_at > STATUS_TIMEOUT_S):
            self._lost(now, f"STATUS가 {STATUS_TIMEOUT_S:.0f}초 동안 안 옴")

    # ---- 내부 ----

    def _try_open(self, now):
        try:
            self.port = self.opener(self.url, self.baud)
        except Exception as exc:  # noqa: BLE001
            self.port = None
            self.next_open_at = now + REOPEN_PERIOD_S
            if not self.open_fail_logged:
                self.log.warning(f"[{self.name}] {self.url} 열기 실패, 1초마다 다시 시도: {exc}")
                self.open_fail_logged = True
            return
        self.open_fail_logged = False
        self.log.info(f"[{self.name}] {self.url} 열림, HELLO 보냄")
        self.parser = sp.FrameParser()
        self.ready = False
        self.incompatible = False
        self.last_status_at = now  # HELLO_REPLY 전에도 3초 안에 STATUS가 와야 한다
        self.next_heartbeat_at = now
        self._start_hello(now)

    def _lost(self, now, reason):
        self.log.warning(f"[{self.name}] 연결 끊김 ({reason}). 1초마다 다시 엽니다")
        self.close()
        self.stats["reconnects"] += 1
        self.next_open_at = now + REOPEN_PERIOD_S

    def _write(self, cmd, payload=b"", seq=None):
        if seq is None:
            seq = self.tx_seq
            self.tx_seq = (self.tx_seq + 1) & 0xFF
        frame = sp.encode(seq, cmd, payload)
        try:
            self.port.write(frame)
        except Exception as exc:  # noqa: BLE001
            self._lost(self.clock(), f"포트 쓰기 오류: {exc}")
            return None
        return seq, frame

    def _start_hello(self, now):
        sent = self._write(sp.HELLO)
        if sent:
            self.hello = {"seq": sent[0], "frame": sent[1], "sent_at": now, "tries": 0}
            self.last_hello_at = now

    def _tick_hello(self, now):
        if self.hello is None:
            if not self.ready and not self.incompatible and now >= self.next_hello_at:
                self._start_hello(now)
            return
        if now - self.hello["sent_at"] < ACK_TIMEOUT_S:
            return
        if self.hello["tries"] < MAX_RETRIES:
            self.hello["tries"] += 1
            self.hello["sent_at"] = now
            self.last_hello_at = now
            self.stats["retries"] += 1
            self._raw_write(self.hello["frame"])
        else:
            self.log.warning(f"[{self.name}] HELLO에 답이 없음. {HELLO_CYCLE_S:.0f}초 뒤 다시 보냄")
            self.hello = None
            self.next_hello_at = now + HELLO_CYCLE_S

    def _raw_write(self, frame):
        try:
            self.port.write(frame)
        except Exception as exc:  # noqa: BLE001
            self._lost(self.clock(), f"포트 쓰기 오류: {exc}")

    def _tick_heartbeat(self, now):
        if now >= self.next_heartbeat_at and not self.incompatible:
            self.next_heartbeat_at = now + HEARTBEAT_PERIOD_S
            self._write(sp.HEARTBEAT)

    def _tick_reliable(self, now):
        if self.port is None or not self.ready:
            return
        p = self.pending
        if p is not None:
            if now - p["sent_at"] < ACK_TIMEOUT_S:
                return
            if p["tries"] < MAX_RETRIES:
                p["tries"] += 1
                p["sent_at"] = now
                self.stats["retries"] += 1
                self.log.debug(f"[{self.name}] {sp.CMD_NAMES[p['cmd']]} 다시 보냄 "
                               f"(seq={p['seq']}, {p['tries']}번째)")
                self._raw_write(p["frame"])
                return
            self.stats["acks_failed"] += 1
            self.log.warning(f"[{self.name}] {sp.CMD_NAMES[p['cmd']]} ACK 없음, 포기 "
                             f"(seq={p['seq']})")
            self.pending = None
        if self.dirty:
            cmd = self.dirty.pop(0)
            payload = self.states[cmd]
            sent = self._write(cmd, payload)
            if sent:
                self.pending = {"cmd": cmd, "seq": sent[0], "payload": payload,
                                "frame": sent[1], "sent_at": now, "tries": 0}

    def _resend_all_states(self):
        self.acked.clear()
        for cmd in self.states:
            if cmd not in self.dirty:
                self.dirty.append(cmd)
        self.pending = None

    def _handle(self, frame, now):
        self.stats["frames_rx"] += 1
        if frame.cmd == sp.HELLO_REPLY:
            self.rx_last_seq = None  # 재부팅하면 MCU의 SEQ가 0부터 다시 센다. 건너뜀으로 세지 않는다
        if self.rx_last_seq is not None:
            gap = (frame.seq - self.rx_last_seq - 1) & 0xFF
            if gap:
                self.rx_missed += gap
                self.log.debug(f"[{self.name}] 수신 SEQ {gap}개 건너뜀 (누적 {self.rx_missed})")
        self.rx_last_seq = frame.seq

        if frame.cmd & 0x80 == 0 or frame.cmd not in sp.PAYLOAD_FORMATS:
            self.stats["unknown_rx"] += 1
            self.log.warning(f"[{self.name}] 모르는 명령 무시: {frame}")
            return
        try:
            fields = frame.fields()
        except Exception:  # noqa: BLE001 - 길이 불일치
            self.stats["unknown_rx"] += 1
            self.log.warning(f"[{self.name}] LEN이 명령과 안 맞음, 무시: {frame}")
            return

        if frame.cmd == sp.HELLO_REPLY:
            self._on_hello_reply(fields, now)
        elif frame.cmd == sp.ACK:
            self._on_ack(*fields)
        elif frame.cmd == sp.STATUS:
            self._on_status(fields, now)
        elif self.ready:
            self.on_event(frame, now)

    def _on_hello_reply(self, fields, now):
        device, major, minor, fw = fields
        was_ready = self.ready
        if (was_ready and self.last_hello_at is not None
                and now - self.last_hello_at < HELLO_LATE_REPLY_S):
            return  # 재전송한 HELLO에 대한 늦은 답
        self.hello = None
        self.device_info = {"device": device, "proto": (major, minor),
                            "fw": (fw >> 8, fw & 0xFF)}
        if device != self.expect_device:
            self.log.error(f"[{self.name}] 다른 장치가 답함 (device={device}, "
                           f"기대 {self.expect_device}). 명령을 보내지 않습니다")
            self.incompatible, self.ready = True, False
            return
        if major != sp.PROTO_MAJOR:
            self.log.error(f"[{self.name}] 프로토콜 버전 다름 (MCU {major}.{minor}, "
                           f"Orin {sp.PROTO_MAJOR}.{sp.PROTO_MINOR}). 명령을 보내지 않습니다")
            self.incompatible, self.ready = True, False
            return
        if minor != sp.PROTO_MINOR:
            self.log.warning(f"[{self.name}] 프로토콜 minor 버전 다름 (MCU {major}.{minor}, "
                             f"Orin {sp.PROTO_MAJOR}.{sp.PROTO_MINOR}). 그대로 씁니다")
        self.incompatible = False
        self.ready = True
        self.last_status_at = now
        self.last_uptime = None
        if was_ready:
            self.log.warning(f"[{self.name}] 예고 없는 HELLO_REPLY: MCU 재부팅으로 보고 상태를 다시 보냄")
        else:
            self.log.info(f"[{self.name}] 연결됨: proto {major}.{minor}, "
                          f"fw {fw >> 8}.{fw & 0xFF}")
        self._resend_all_states()
        self.on_ready(self.device_info)

    def _on_ack(self, seq, result):
        p = self.pending
        if p is None or seq != p["seq"]:
            return  # 늦게 온 예전 ACK
        self.pending = None
        if result == sp.RESULT_OK:
            self.stats["acks_ok"] += 1
            self.acked[p["cmd"]] = p["payload"]
        else:
            self.stats["acks_failed"] += 1
            self.log.warning(f"[{self.name}] {sp.CMD_NAMES[p['cmd']]} 거절됨 "
                             f"(seq={seq}, result={result})")

    def _on_status(self, fields, now):
        device, uptime, flags, rx_bad, tx_dropped = fields
        self.last_status_at = now
        if self.ready and self.last_uptime is not None and uptime < self.last_uptime:
            self.log.warning(f"[{self.name}] uptime이 줄어듦: MCU 재부팅으로 보고 상태를 다시 보냄")
            self._resend_all_states()
        self.last_uptime = uptime
        if flags != self.last_error_flags:
            self.log.warning(f"[{self.name}] error_flags 0x{flags:04X} "
                             f"(rx_bad={rx_bad}, tx_dropped={tx_dropped})")
            self.last_error_flags = flags
