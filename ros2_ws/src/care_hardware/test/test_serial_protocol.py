"""명령표(docs/serial_protocol.md) 예시 프레임과 파서 규칙 시험."""

import struct

import pytest

from care_hardware import serial_protocol as sp


def h(text):
    return bytes.fromhex(text)


def test_crc8_check_value():
    assert sp.crc8(b"123456789") == 0xF4


@pytest.mark.parametrize("seq,cmd,payload,expected", [
    (0x10, sp.HEARTBEAT, b"", "AA 55 00 10 01 50"),
    (1, sp.SET_EXPRESSION, sp.pack(sp.SET_EXPRESSION, sp.EXPRESSION_IDS["happy"]),
     "AA 55 01 01 10 01 2D"),
    (2, sp.SET_BATTERY_LOW, sp.pack(sp.SET_BATTERY_LOW, sp.BATTERY_BASE),
     "AA 55 01 02 12 01 BA"),
    (7, sp.BODY_TOUCH, sp.pack(sp.BODY_TOUCH, 0b101, 1000),
     "AA 55 06 07 A0 05 00 E8 03 00 00 A7"),
])
def test_spec_examples_encode_and_decode(seq, cmd, payload, expected):
    assert sp.encode(seq, cmd, payload) == h(expected)
    frames = sp.FrameParser().feed(h(expected))
    assert frames == [sp.Frame(seq, cmd, payload)]


def test_expression_table_matches_spec():
    assert sp.EXPRESSIONS[0] == "neutral"
    assert sp.EXPRESSION_IDS["happy"] == 1
    assert sp.EXPRESSION_IDS["sleepy"] == 6
    assert sp.EXPRESSION_IDS["cool"] == 16
    assert len(sp.EXPRESSIONS) == 17


def test_payload_sizes_match_spec():
    assert sp.expected_len(sp.STATUS) == 11
    assert sp.expected_len(sp.HELLO_REPLY) == 5
    assert sp.expected_len(sp.HEAD_TOUCH) == 9
    assert sp.expected_len(sp.BODY_TOUCH) == 6
    assert sp.expected_len(sp.BODY_EVENT) == 7
    assert sp.expected_len(sp.IMU_SAMPLE) == 16
    assert sp.expected_len(sp.ACK) == 2
    assert all(n <= sp.MAX_PAYLOAD for n in map(sp.expected_len, sp.PAYLOAD_FORMATS))


def test_signed_fields_roundtrip():
    frame = sp.FrameParser().feed(sp.encode(3, sp.BODY_EVENT,
                                            sp.pack(sp.BODY_EVENT, 3, -425, 7)))[0]
    assert frame.fields() == (3, -425, 7)


def test_byte_by_byte_and_many_frames_in_one_chunk():
    stream = b"".join(sp.encode(i, sp.HEARTBEAT) for i in range(5))
    parser = sp.FrameParser()
    got = []
    for b in stream:
        got += parser.feed(bytes([b]))
    assert [f.seq for f in got] == list(range(5))
    assert [f.seq for f in sp.FrameParser().feed(stream)] == list(range(5))


def test_boot_text_is_skipped():
    parser = sp.FrameParser()
    frames = parser.feed(b"ets Jun  8 2016 rst:0x1\r\n" + h("AA 55 00 10 01 50"))
    assert frames == [sp.Frame(0x10, sp.HEARTBEAT)]
    assert parser.bad_frames == 0


def test_bad_crc_dropped_and_resync_after_the_aa():
    good = sp.encode(9, sp.HEARTBEAT)
    bad = bytearray(sp.encode(8, sp.STATUS, sp.pack(sp.STATUS, 2, 1, 0, 0, 0)))
    bad[-1] ^= 0xFF
    parser = sp.FrameParser()
    assert parser.feed(bytes(bad) + good) == [sp.Frame(9, sp.HEARTBEAT)]
    assert parser.bad_frames == 1


def test_real_frame_hidden_inside_broken_one_is_found():
    # 깨진 프레임의 LEN이 커서 진짜 프레임을 삼킬 뻔한 경우: 0xAA 다음부터 다시 찾는다
    good = sp.encode(5, sp.HEARTBEAT)
    stream = h("AA 55 05 00 A0") + good + h("00 00 00 00 00 00")
    parser = sp.FrameParser()
    assert sp.Frame(5, sp.HEARTBEAT) in parser.feed(stream)
    assert parser.bad_frames >= 1


def test_len_over_32_is_bad():
    parser = sp.FrameParser()
    assert parser.feed(h("AA 55 21 00 01") + sp.encode(1, sp.HEARTBEAT)) == [
        sp.Frame(1, sp.HEARTBEAT)]
    assert parser.bad_frames == 1


def test_inter_byte_gap_over_50ms_drops_partial_frame():
    parser = sp.FrameParser()
    frame = sp.encode(2, sp.SET_EXPRESSION, b"\x01")
    assert parser.feed(frame[:4], now=0.0) == []
    # 60ms 뒤 나머지가 오면 앞부분은 버린다
    assert parser.feed(frame[4:], now=0.06) == []
    assert parser.bad_frames == 1
    assert parser.feed(sp.encode(3, sp.HEARTBEAT), now=0.07) == [sp.Frame(3, sp.HEARTBEAT)]
    # 빈 feed를 여러 번 불러도 한 번만 센다
    parser2 = sp.FrameParser()
    parser2.feed(frame[:3], now=0.0)
    for t in (0.1, 0.2, 0.3):
        parser2.feed(b"", now=t)
    assert parser2.bad_frames == 1


def test_wrong_length_payload_raises_on_fields():
    frame = sp.Frame(0, sp.BODY_TOUCH, b"\x01")
    with pytest.raises(struct.error):
        frame.fields()


def test_encode_rejects_long_payload():
    with pytest.raises(ValueError):
        sp.encode(0, sp.HEARTBEAT, bytes(33))
