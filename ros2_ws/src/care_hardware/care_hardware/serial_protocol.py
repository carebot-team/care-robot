"""MCU 시리얼 프레임 코덱. 규칙은 docs/serial_protocol.md (v0.1)를 따른다.

ROS에 의존하지 않는다. 브리지 노드, 가짜 MCU, 단위 테스트가 함께 쓴다.

프레임: AA 55 | LEN | SEQ | CMD | PAYLOAD(LEN) | CRC8(LEN..PAYLOAD)
"""

import struct
from dataclasses import dataclass

SYNC = b"\xAA\x55"
MAX_PAYLOAD = 32
INTER_BYTE_TIMEOUT_S = 0.05  # 5.1장 3번: 프레임 안 바이트 사이 50ms

PROTO_MAJOR = 0
PROTO_MINOR = 1

# 3.1 공통
HEARTBEAT = 0x01
HELLO = 0x02
ACK = 0x80
STATUS = 0x81
HELLO_REPLY = 0x82
# 3.2 ESP32 화면
SET_EXPRESSION = 0x10
SET_EYE_GAZE = 0x11
SET_BATTERY_LOW = 0x12
HEAD_TOUCH = 0x90
# 3.3 Nucleo 바디
SET_IMU_STREAM = 0x20
BODY_TOUCH = 0xA0
BODY_EVENT = 0xA1
IMU_SAMPLE = 0xA2

DEVICE_FACE = 1
DEVICE_BODY = 2
DEVICE_NAMES = {DEVICE_FACE: "face", DEVICE_BODY: "body"}

# 3.4 ACK 결과
RESULT_OK = 0
RESULT_UNKNOWN_CMD = 1
RESULT_RANGE = 2
RESULT_BAD_LEN = 3
RESULT_BUSY = 4

# HEAD_TOUCH event
TOUCH_DOWN = 0
TOUCH_MOVE = 1
TOUCH_UP = 2

# SET_BATTERY_LOW 비트
BATTERY_BASE = 1 << 0   # 바퀴 (와플 파이)
BATTERY_SERVO = 1 << 1  # 서보와 USB 허브

# BODY_EVENT kind <-> BodyEvent.msg kind
BODY_KIND_LIFTED = 1
BODY_KIND_PUT_DOWN = 2
BODY_KIND_TILTED = 3
BODY_KIND_NAMES = {
    BODY_KIND_LIFTED: "lifted",
    BODY_KIND_PUT_DOWN: "put_down",
    BODY_KIND_TILTED: "tilted",
}

# 3.2.1 표정 번호. 끝에만 붙이고 기존 번호는 바꾸지 않는다.
EXPRESSIONS = (
    "neutral", "happy", "worried", "sad", "surprised", "angry", "sleepy", "wink",
    "love", "playful", "silly", "smirk", "cry", "working_hard", "excited",
    "confused", "cool",
)
EXPRESSION_IDS = {name: i for i, name in enumerate(EXPRESSIONS)}

# ACK가 필요한 명령 (5.2장). HELLO는 HELLO_REPLY로 답한다.
NEEDS_ACK = frozenset({SET_EXPRESSION, SET_BATTERY_LOW, SET_IMU_STREAM})

# 명령별 PAYLOAD 형식 (리틀 엔디언). 길이 검사와 풀기에 쓴다.
PAYLOAD_FORMATS = {
    HEARTBEAT: "<",
    HELLO: "<",
    ACK: "<BB",               # seq, result
    STATUS: "<BIHHH",         # device, uptime_ms, error_flags, rx_bad_frames, tx_dropped
    HELLO_REPLY: "<BBBH",     # device, proto_major, proto_minor, fw_version
    SET_EXPRESSION: "<B",     # expr
    SET_EYE_GAZE: "<bbB",     # x, y, mode
    SET_BATTERY_LOW: "<B",    # 부족한 배터리 비트
    HEAD_TOUCH: "<BHHI",      # event, x, y, t_ms
    SET_IMU_STREAM: "<B",     # rate_hz
    BODY_TOUCH: "<HI",        # electrodes, t_ms
    BODY_EVENT: "<BhI",       # kind, value, t_ms
    IMU_SAMPLE: "<hhhhhhI",   # ax ay az gx gy gz, t_ms
}

CMD_NAMES = {
    HEARTBEAT: "HEARTBEAT", HELLO: "HELLO", ACK: "ACK", STATUS: "STATUS",
    HELLO_REPLY: "HELLO_REPLY", SET_EXPRESSION: "SET_EXPRESSION",
    SET_EYE_GAZE: "SET_EYE_GAZE", SET_BATTERY_LOW: "SET_BATTERY_LOW", HEAD_TOUCH: "HEAD_TOUCH",
    SET_IMU_STREAM: "SET_IMU_STREAM", BODY_TOUCH: "BODY_TOUCH",
    BODY_EVENT: "BODY_EVENT", IMU_SAMPLE: "IMU_SAMPLE",
}


def crc8(data: bytes) -> int:
    """CRC-8/SMBUS: 다항식 0x07, 초기값 0x00, 반전 없음."""
    crc = 0
    for x in data:
        crc ^= x
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


@dataclass(frozen=True)
class Frame:
    seq: int
    cmd: int
    payload: bytes = b""

    def fields(self):
        """명령 형식대로 PAYLOAD를 푼 튜플. 모르는 명령이면 ValueError, 길이가 틀리면 struct.error."""
        fmt = PAYLOAD_FORMATS.get(self.cmd)
        if fmt is None:
            raise ValueError(f"unknown cmd 0x{self.cmd:02X}")
        return struct.unpack(fmt, self.payload)

    def __str__(self):
        name = CMD_NAMES.get(self.cmd, f"0x{self.cmd:02X}")
        return f"{name}(seq={self.seq}, payload={self.payload.hex(' ')})"


def encode(seq: int, cmd: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload {len(payload)} > {MAX_PAYLOAD}")
    body = bytes((len(payload), seq & 0xFF, cmd & 0xFF)) + payload
    return SYNC + body + bytes((crc8(body),))


def pack(cmd: int, *values) -> bytes:
    """명령 형식대로 값을 PAYLOAD로 묶는다."""
    return struct.pack(PAYLOAD_FORMATS[cmd], *values)


def expected_len(cmd: int):
    fmt = PAYLOAD_FORMATS.get(cmd)
    return None if fmt is None else struct.calcsize(fmt)


class FrameParser:
    """받은 바이트를 넣으면 완성된 프레임을 돌려준다 (5.1장).

    깨진 프레임(LEN > 32, CRC 틀림, 바이트 사이 50ms 넘게 빔)은 버리고 bad_frames를 올린 뒤,
    방금 쓴 0xAA 다음 바이트부터 다시 시작 바이트를 찾는다.
    """

    def __init__(self, inter_byte_timeout=INTER_BYTE_TIMEOUT_S):
        self.timeout = inter_byte_timeout
        self.buf = bytearray()
        self.last_byte_at = None
        self.bad_frames = 0
        self.skipped_bytes = 0  # 프레임 밖에서 버린 바이트 (부팅 ROM 글자 등)

    def feed(self, data: bytes, now: float = 0.0):
        if (self.buf and self.last_byte_at is not None
                and now - self.last_byte_at > self.timeout):
            # 끊긴 프레임: 버리고 0xAA 다음부터 다시 찾는다
            # 남은 바이트는 새로 기다린다 (같은 끊김을 두 번 세지 않게)
            self.bad_frames += 1
            del self.buf[0]
            self.last_byte_at = now
        if data:
            self.last_byte_at = now
            self.buf += data
        frames = []
        while True:
            frame = self._take_one()
            if frame is None:
                break
            frames.append(frame)
        return frames

    def _take_one(self):
        buf = self.buf
        while True:
            start = buf.find(0xAA)
            if start < 0:
                self.skipped_bytes += len(buf)
                buf.clear()
                return None
            if start:
                self.skipped_bytes += start
                del buf[:start]
            if len(buf) < 2:
                return None
            if buf[1] != 0x55:
                self.skipped_bytes += 1
                del buf[0]
                continue
            if len(buf) < 3:
                return None
            length = buf[2]
            if length > MAX_PAYLOAD:
                self.bad_frames += 1
                del buf[0]
                continue
            total = 6 + length
            if len(buf) < total:
                return None
            body = bytes(buf[2:5 + length])
            if crc8(body) != buf[5 + length]:
                self.bad_frames += 1
                del buf[0]
                continue
            del buf[:total]
            return Frame(seq=body[1], cmd=body[2], payload=body[3:])
