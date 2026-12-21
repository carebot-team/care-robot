"""McuLink를 가짜 포트와 가짜 시계로 시험한다 (ACK·재전송, 재연결, 재부팅, 버전)."""

from care_hardware import serial_protocol as sp
from care_hardware.mcu_link import McuLink


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Port:
    def __init__(self):
        self.rx = bytearray()
        self.written = []
        self.parser = sp.FrameParser()
        self.closed = False
        self.fail_read = False

    @property
    def in_waiting(self):
        return len(self.rx)

    def read(self, n):
        if self.fail_read:
            raise OSError("EIO")
        data = bytes(self.rx[:n])
        del self.rx[:n]
        return data

    def write(self, data):
        self.written += self.parser.feed(data)

    def close(self):
        self.closed = True

    def push(self, seq, cmd, *values):
        self.rx += sp.encode(seq, cmd, sp.pack(cmd, *values))

    def sent(self, cmd):
        return [f for f in self.written if f.cmd == cmd]


class Quiet:
    def __init__(self):
        self.lines = []

    def info(self, m):
        self.lines.append(m)

    warning = error = debug = info


def make(opener_ports, events=None):
    clock = Clock()
    ports = list(opener_ports)

    def opener(url, baud):
        if not ports:
            raise OSError("no such port")
        return ports.pop(0)

    link = McuLink("face", "fake", sp.DEVICE_FACE, clock=clock, logger=Quiet(),
                   opener=opener, on_event=lambda f, now: events.append(f) if events is not None else None)
    return link, clock


def step(link, clock, dt=0.01, n=1):
    for _ in range(n):
        clock.t += dt
        link.tick()


def connect(link, clock, port, seq=0):
    link.tick()  # 열고 HELLO
    port.push(seq, sp.HELLO_REPLY, sp.DEVICE_FACE, sp.PROTO_MAJOR, sp.PROTO_MINOR, 0x0102)
    step(link, clock)
    assert link.ready


def test_open_sends_hello_and_heartbeat_and_retries_hello():
    port = Port()
    link, clock = make([port])
    link.tick()
    assert len(port.sent(sp.HELLO)) == 1
    assert len(port.sent(sp.HEARTBEAT)) == 1
    step(link, clock, 0.11)
    step(link, clock, 0.11)
    hellos = port.sent(sp.HELLO)
    assert len(hellos) == 3 and len({f.seq for f in hellos}) == 1  # 같은 SEQ로 2번 더


def test_expression_ack_retransmit_same_seq_then_give_up():
    port = Port()
    link, clock = make([port])
    connect(link, clock, port)
    link.set_state(sp.SET_EXPRESSION, b"\x01")
    step(link, clock)
    step(link, clock, 0.11, 3)
    sent = port.sent(sp.SET_EXPRESSION)
    assert len(sent) == 3 and len({f.seq for f in sent}) == 1
    assert link.stats["acks_failed"] == 1 and link.pending is None


def test_ack_clears_pending_and_old_ack_ignored():
    port = Port()
    link, clock = make([port])
    connect(link, clock, port)
    link.set_state(sp.SET_EXPRESSION, b"\x01")
    step(link, clock)
    seq = port.sent(sp.SET_EXPRESSION)[-1].seq
    port.push(5, sp.ACK, (seq - 1) & 0xFF, 0)   # 예전 ACK
    step(link, clock)
    assert link.pending is not None
    port.push(6, sp.ACK, seq, 0)
    step(link, clock)
    assert link.pending is None and link.stats["acks_ok"] == 1
    # 같은 값을 다시 정해도 또 보내지 않는다
    link.set_state(sp.SET_EXPRESSION, b"\x01")
    step(link, clock, 0.2)
    assert len(port.sent(sp.SET_EXPRESSION)) == 1


def test_latest_expression_wins_while_waiting():
    port = Port()
    link, clock = make([port])
    connect(link, clock, port)
    link.set_state(sp.SET_EXPRESSION, b"\x01")
    step(link, clock)
    link.set_state(sp.SET_EXPRESSION, b"\x02")
    link.set_state(sp.SET_EXPRESSION, b"\x03")
    port.push(1, sp.ACK, port.sent(sp.SET_EXPRESSION)[-1].seq, 0)
    step(link, clock)
    step(link, clock)
    assert [f.payload for f in port.sent(sp.SET_EXPRESSION)] == [b"\x01", b"\x03"]


def test_reboot_detected_by_uptime_resends_state():
    port = Port()
    link, clock = make([port])
    connect(link, clock, port)
    link.set_state(sp.SET_EXPRESSION, b"\x08")
    step(link, clock)
    port.push(1, sp.ACK, port.sent(sp.SET_EXPRESSION)[-1].seq, 0)
    port.push(2, sp.STATUS, 1, 50000, 0, 0, 0)
    step(link, clock)
    port.push(0, sp.STATUS, 1, 300, 0, 0, 0)  # uptime 줄어듦
    step(link, clock)
    step(link, clock)
    assert [f.payload for f in port.sent(sp.SET_EXPRESSION)] == [b"\x08", b"\x08"]


def test_unexpected_hello_reply_resends_state():
    port = Port()
    link, clock = make([port])
    connect(link, clock, port)
    link.set_state(sp.SET_EXPRESSION, b"\x02")
    step(link, clock)
    port.push(1, sp.ACK, port.sent(sp.SET_EXPRESSION)[-1].seq, 0)
    step(link, clock, 0.6)  # 마지막 HELLO에서 충분히 지난 뒤
    port.push(0, sp.HELLO_REPLY, sp.DEVICE_FACE, sp.PROTO_MAJOR, sp.PROTO_MINOR, 1)
    step(link, clock)
    step(link, clock)
    assert len(port.sent(sp.SET_EXPRESSION)) == 2


def test_status_timeout_and_read_error_reopen_and_resend():
    p1, p2 = Port(), Port()
    link, clock = make([p1, p2])
    connect(link, clock, p1)
    link.set_state(sp.SET_EXPRESSION, b"\x01")
    step(link, clock)
    p1.push(1, sp.ACK, p1.sent(sp.SET_EXPRESSION)[-1].seq, 0)
    step(link, clock)
    step(link, clock, 0.5, 7)  # STATUS 없이 3초 넘음
    assert p1.closed and not link.connected
    step(link, clock, 0.5, 3)  # 1초 뒤 다시 열기
    assert link.connected
    p2.push(0, sp.HELLO_REPLY, sp.DEVICE_FACE, sp.PROTO_MAJOR, sp.PROTO_MINOR, 1)
    step(link, clock)
    step(link, clock)
    assert [f.payload for f in p2.sent(sp.SET_EXPRESSION)] == [b"\x01"]
    p2.fail_read = True
    step(link, clock)
    assert not link.connected and link.stats["reconnects"] == 2


def test_open_failure_retries_every_second():
    link, clock = make([])
    link.tick()
    assert not link.connected and link.next_open_at == 1.0


def test_proto_major_mismatch_blocks_commands():
    port = Port()
    link, clock = make([port])
    link.tick()
    port.push(0, sp.HELLO_REPLY, sp.DEVICE_FACE, sp.PROTO_MAJOR + 1, 0, 1)
    step(link, clock)
    link.set_state(sp.SET_EXPRESSION, b"\x01")
    before = len(port.sent(sp.HEARTBEAT))
    step(link, clock, 0.5, 4)
    assert not link.ready and link.incompatible
    assert port.sent(sp.SET_EXPRESSION) == []
    assert len(port.sent(sp.HEARTBEAT)) == before


def test_wrong_device_is_incompatible():
    port = Port()
    link, clock = make([port])
    link.tick()
    port.push(0, sp.HELLO_REPLY, sp.DEVICE_BODY, sp.PROTO_MAJOR, sp.PROTO_MINOR, 1)
    step(link, clock)
    assert link.incompatible and not link.ready


def test_events_forwarded_only_when_ready_and_seq_gaps_counted():
    port = Port()
    events = []
    link, clock = make([port], events)
    link.tick()
    port.push(0, sp.HEAD_TOUCH, 0, 1, 2, 3)  # HELLO_REPLY 전: 버림
    step(link, clock)
    assert events == []
    port.push(1, sp.HELLO_REPLY, sp.DEVICE_FACE, sp.PROTO_MAJOR, sp.PROTO_MINOR, 1)
    port.push(5, sp.HEAD_TOUCH, 0, 1, 2, 3)
    step(link, clock)
    assert len(events) == 1 and link.rx_missed == 3


def test_late_reply_to_retransmitted_hello_is_not_a_reboot():
    port = Port()
    link, clock = make([port])
    link.tick()
    step(link, clock, 0.11)  # HELLO 재전송 1번
    link.set_state(sp.SET_EXPRESSION, b"\x01")
    for i in range(2):  # 두 HELLO에 대한 답이 모두 옴
        port.push(i, sp.HELLO_REPLY, sp.DEVICE_FACE, sp.PROTO_MAJOR, sp.PROTO_MINOR, 1)
    step(link, clock)
    step(link, clock)
    assert link.ready and len(port.sent(sp.SET_EXPRESSION)) == 1


def test_reboot_seq_reset_not_counted_as_missed():
    port = Port()
    link, clock = make([port])
    connect(link, clock, port, seq=0)
    for s in range(1, 100):
        port.push(s, sp.STATUS, 1, 1000 + s, 0, 0, 0)
    step(link, clock)
    step(link, clock, 0.6)
    port.push(0, sp.HELLO_REPLY, sp.DEVICE_FACE, sp.PROTO_MAJOR, sp.PROTO_MINOR, 1)
    port.push(1, sp.STATUS, 1, 10, 0, 0, 0)
    step(link, clock)
    assert link.rx_missed == 0
