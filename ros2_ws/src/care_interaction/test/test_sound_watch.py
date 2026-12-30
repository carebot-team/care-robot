"""짧고 큰 소리 구분과 말한 방향 계산. 마이크 없이 만든 소리로 시험한다. 실제 "쿵" 소리의 세기는 Orin에서 확인해야 한다."""

import math
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
from care_interaction.sound_watch import BangDetector, SoundWatch, robot_bearing  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
RATE = 16000
MOUNT = {"MOBI_DOA_FRONT": "0", "MOBI_DOA_RIGHT": "90"}
rng = np.random.default_rng(0)


def noise(seconds, rms):
    return rng.normal(0, rms, round(seconds * RATE))


def thud(peak=20000, fade=0.06):
    """바닥에 부딪히는 소리처럼 낮고 금방 사라지는 소리."""
    t = np.arange(round(0.5 * RATE)) / RATE
    return peak * np.exp(-t / fade) * (np.sin(2 * math.pi * 80 * t) + rng.normal(0, 0.3, t.size))


def talk(seconds, rms):
    """음절마다 커졌다 작아지는 말소리."""
    t = np.arange(round(seconds * RATE)) / RATE
    return noise(seconds, rms) * (0.25 + np.abs(np.sin(2 * math.pi * 2 * t)))


def bangs(*parts, chunk=1600):
    detector = BangDetector(8000.0)
    sound = np.clip(np.concatenate(parts), -32768, 32767).astype(np.int16)
    found = [detector.feed(sound[i:i + chunk]) for i in range(0, len(sound), chunk)]
    return [rms for rms in found if rms >= 8000]


@pytest.mark.parametrize("floor", [100, 500])   # Orin에서 잰 조용할 때의 세기
def test_thud_is_reported_once(floor):
    assert len(bangs(noise(1, floor), thud(), noise(1, floor))) == 1


@pytest.mark.parametrize("sound", [
    [noise(3, 500)],                                   # 조용함
    [noise(1, 300), talk(3, 3000), noise(1, 300)],     # 말소리
    [noise(1, 300), talk(3, 12000), noise(1, 300)],    # 아주 큰 말소리
    [noise(1, 300), noise(3, 12000), noise(1, 300)],   # 청소기처럼 이어지는 소리
    [noise(1, 300), thud(6000), noise(1, 300)],        # 작은 쿵
    [talk(2, 6000), thud(), talk(2, 6000)],            # 말하는 중의 쿵은 놓치더라도 잘못 알리지 않음
])
def test_other_sounds_are_not_bangs(sound):
    assert bangs(*sound) == []


def test_repeated_bangs_are_reported_once_in_five_seconds():
    assert len(bangs(noise(1, 100), thud(), noise(1, 100), thud(), noise(1, 100))) == 1
    assert len(bangs(noise(1, 100), thud(), noise(6, 100), thud(), noise(1, 100))) == 2


@pytest.mark.parametrize("degrees, left", [(0, 0), (90, -90), (270, 90), (180, 180), (315, 45)])
def test_bearing_is_positive_to_the_left(degrees, left):
    assert abs(math.degrees(robot_bearing(degrees, MOUNT))) == pytest.approx(abs(left))
    if left not in (0, 180):
        assert math.degrees(robot_bearing(degrees, MOUNT)) == pytest.approx(left)
        flipped = {"MOBI_DOA_FRONT": "0", "MOBI_DOA_RIGHT": "270"}   # 마이크를 뒤집어 단 경우
        assert math.degrees(robot_bearing(degrees, flipped)) == pytest.approx(-left)


@pytest.mark.parametrize("env", [{}, {"MOBI_DOA_FRONT": "0"}, {"MOBI_DOA_FRONT": "0", "MOBI_DOA_RIGHT": "10"}])
def test_no_bearing_without_calibration(env):
    assert robot_bearing(90, env) is None


class Reader:
    """USB 대신 정해 둔 각도를 읽는다. 계산은 실제 direction.py를 쓴다."""

    def __init__(self, module, angles):
        self.real = module.Direction(SimpleNamespace(respeaker=False))
        self.real.device, self.script = object(), list(angles)
        self.device, self.closed = self.real.device, False

    def sample(self):
        if self.script and (angle := self.script.pop(0)) is not None:
            self.real.angles.append(angle)

    def result(self):
        return self.real.result()

    def close(self):
        self.closed = True


def make_watch(*readings):
    events, logs, readers = [], [], []
    watch = SoundWatch(ROOT / "AI/gemma/voice", lambda *e: events.append(e), 8000.0, logs.append, MOUNT)
    script = list(readings)

    def open_direction():
        readers.append(Reader(watch.load("direction"), script.pop(0)))
        return readers[-1]

    watch.open_direction = open_direction
    return watch, events, logs, readers


def play(tap, sound, silence=900):
    sound = np.clip(sound, -32768, 32767).astype(np.int16)
    for i in range(0, len(sound), 1600):
        x = sound[i:i + 1600]
        tap.chunk(x, math.sqrt(np.mean(x.astype(float) ** 2)) >= silence)


def test_each_recording_keeps_its_own_direction():
    watch, _, _, readers = make_watch([270, 268, 272], [90, 92])
    first, second = watch.tap(), None
    play(first, talk(1, 3000))
    first.end()
    second = watch.tap()          # 첫 녹음을 받아쓰는 동안 시작한 다음 녹음
    play(second, talk(1, 3000))
    second.end()
    assert math.degrees(first.bearing) == pytest.approx(90, abs=2)
    assert math.degrees(second.bearing) == pytest.approx(-91, abs=2)
    assert all(reader.closed for reader in readers)


def test_bang_level_and_unknown_direction():
    watch, events, logs, _ = make_watch([None] * 9)     # ReSpeaker가 말소리로 보지 않아 방향이 없음
    play(watch.tap(), np.concatenate([noise(1, 100), thud(), noise(1, 100)]))
    assert len(events) == 1 and 0.65 <= events[0][0] <= 1.0 and events[0][1] is None
    assert "방향 모름" in logs[-1]


def test_missing_microphone_only_warns_once():
    logs = []
    watch = SoundWatch(ROOT / "AI/gemma/voice", lambda *e: None, 8000.0, logs.append, {})
    watch.load("devices").capture_device = lambda: (_ for _ in ()).throw(RuntimeError("없음"))
    for _ in range(2):
        tap = watch.tap()
        play(tap, talk(1, 3000))
        tap.end()
        assert tap.bearing is None
    assert len(logs) == 1
    sys.modules.pop("mobi_voice_devices")


def test_recorder_passes_every_chunk():
    """robot_runtime은 카메라 모듈 등이 필요해 녹음 함수만 꺼내 확인한다."""
    source = (ROOT / "AI/orin/robot_runtime.py").read_text(encoding="utf-8")
    body = re.search(r"    def _record_utterance\(self\):.*?(?=\n    def )", source, re.S).group(0)
    space = {"deque": __import__("collections").deque, "LISTEN_SEC": 0.5, "END_SILENCE_SEC": 0.3, "MAX_SPEECH_SEC": 5}
    exec("class Listener:\n    CHUNK_SEC = 0.1\n    new_tap = tap = None\n" + body, space)
    sound = np.concatenate([noise(0.2, 100), noise(0.4, 5000), noise(1, 100)]).astype("<i2")
    stereo = np.repeat(sound[:, None], 2, axis=1)
    stereo[:, 0] = 0
    seen = []
    for tap in (None, lambda: SimpleNamespace(chunk=lambda x, loud: seen.append((x.copy(), loud)))):
        listener = space["Listener"]()
        listener.new_tap, listener.channels, listener.channel, listener.silence = tap, 2, 1, 900
        listener.rec = SimpleNamespace(stdout=__import__("io").BytesIO(stereo.tobytes()))
        assert listener._record_utterance() is not None
    heard = np.concatenate([x for x, _ in seen])
    np.testing.assert_array_equal(heard, sound[:heard.size])
    assert [loud for _, loud in seen] == [False] * 2 + [True] * 4 + [False] * 3


def test_similar_sounds_are_reported_once_in_a_while():
    events, now = [], [100.0]
    watch = SoundWatch(ROOT / "AI/gemma/voice", lambda level, bearing: events.append(now[0]), 15000.0,
                       lambda text: None, {}, clock=lambda: now[0])
    for at, rms in ((100.0, 20000), (110.0, 21000), (120.0, 28000), (125.0, 20000), (151.0, 20000)):
        now[0] = at
        watch.bang(rms, None)
    for at in (160.0, 170.0):
        now[0] = at
        watch.bang(27000, None)
    assert events == [100.0, 120.0, 151.0, 160.0, 170.0]       # 비슷한 소리는 넘어가고, 훨씬 큰 소리, 30초 뒤 소리, 아주 큰 소리는 알린다
