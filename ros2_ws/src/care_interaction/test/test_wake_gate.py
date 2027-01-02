"""호출어 확인 규칙과 Whisper 실행본 연결 시험. ROS, 마이크, 모델 없이 실행한다."""

import importlib.util
from pathlib import Path
import sys
import threading
import time
import types

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(ROOT / "AI/orin")]
from care_interaction.wake_gate import CALL, TALK_S, WakeGate  # noqa: E402


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def gate():
    clock = Clock()
    gate = WakeGate(clock=clock)

    def hear(text, urgent=False, **begin):
        gate.begin(**begin)
        return gate.accept(text, urgent)

    gate.hear, gate.time = hear, clock
    return gate


def test_same_call_rule_as_voice_mode():
    source = (ROOT / "AI/gemma/voice/wake.py").read_text(encoding="utf-8")
    names = {}
    exec(source, names)
    assert names["CALL_PATTERN"] == CALL.pattern


@pytest.mark.parametrize("text", ["오늘 뭐 할까?", "어제 모비야 불렀어", "모비야구", "모비는 귀여워", "비야", "모피어스", "영화 무비 보자", "그만"])
def test_not_called(gate, text):
    assert gate.hear(text) == "" and not gate.called
    assert gate.hear("다음 말") == ""


@pytest.mark.parametrize("text", ["모비야", "모비야.", "모 비 야！", "모비아", "모비여", "무비야?", "보비야", "모삐야", "모비", "야, 모비야", "모비야 모비야!"])
def test_call_only(gate, text):
    assert gate.hear(text) == "" and gate.called
    assert gate.hear("몇 시야?") == "몇 시야?" and not gate.called


def test_talk_continues_until_quiet(gate):
    assert gate.hear("모비야, 몇 시야?") == "몇 시야?"
    gate.time.now += TALK_S - 1
    assert gate.hear("고마워") == "고마워"
    gate.time.now += TALK_S + 1
    assert gate.hear("혼잣말") == ""


def test_speech_started_in_time_is_kept(gate):
    gate.touch()
    gate.time.now += TALK_S - 1
    gate.begin()
    gate.time.now += 8   # 말하고 받아쓰는 동안 시간이 지남
    assert gate.accept("그래서 말이야") == "그래서 말이야"


def test_help_and_emergency_need_no_call(gate):
    assert gate.hear("좀 도와주세요") == "좀 도와주세요"
    gate.time.now += TALK_S + 1
    assert gate.hear("쓰러졌어", urgent=True) == "쓰러졌어"


def test_fall_reply_is_never_dropped(gate):
    assert gate.hear("괜찮아", fall_reply=True) == "괜찮아"
    assert gate.hear("모비야 도와줘", fall_reply=True) == "도와줘"
    assert gate.hear("모비야", fall_reply=True) == "모비야"


def test_disabled_accepts_everything():
    gate = WakeGate(enabled=False)
    gate.begin()
    assert gate.open and gate.accept("아무 말") == "아무 말"


def test_whisper_checks_call_before_commands(gate, capsys, monkeypatch):
    """부르지 않은 말은 명령으로 처리하거나 내용을 출력하지 않는다. 호출어를 뗀 말로 명령을 처리한다."""
    # 다른 시험이 같은 이름의 가짜 모듈을 남길 수 있어 파일에서 직접 불러온다
    spec = importlib.util.spec_from_file_location("real_whisper", ROOT / "AI/orin/voice_vision_chat_whisper.py")
    whisper = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "real_whisper", whisper)
    spec.loader.exec_module(whisper)

    class Recorder:
        def __init__(self, mode):
            self.unavailable = None

        _start_recorder = _stop_recorder = lambda self: None
        _record_utterance = lambda self: b"audio"

    class Engine(whisper.WhisperEngine):
        def __init__(self):
            self.remote_url, self.log_transcript = "http://fake", "time"

        def transcribe_remotely(self, audio, hint):
            return self.text

    rt = types.SimpleNamespace(Listener=Recorder, REPLY_MODE="slm", LISTEN_SEC=0,
                               make_line=lambda kind, st, text, *a, **k: f"모델:{text}")
    engine = Engine()
    whisper.install_whisper(rt, engine, accept=gate.accept)
    ear = rt.Listener("mic")

    def turn(text):
        engine.text = text
        gate.begin()
        said = ear.listen()
        return said and rt.make_line("reply", None, said, b"", [])

    assert turn("TV 꺼 줘") == ""
    assert "TV" not in capsys.readouterr().out
    assert turn("모비야, TV 꺼 줘") == whisper.UNCONNECTED["tv"]
    assert turn("고마워") == "모델:고마워"


def test_listens_while_whisper_is_working(monkeypatch):
    """받아쓰기를 기다리는 동안 한 말도 다음 듣기에서 쓰고, 로봇이 말하기 전에는 버린다."""
    spec = importlib.util.spec_from_file_location("real_whisper", ROOT / "AI/orin/voice_vision_chat_whisper.py")
    whisper = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "real_whisper", whisper)
    spec.loader.exec_module(whisper)
    started, killed = [], threading.Event()

    class Recorder:
        def __init__(self, mode):
            self.unavailable = None

        def _start_recorder(self):
            self.rec = types.SimpleNamespace(terminate=killed.set)

        def _stop_recorder(self):
            self.rec = None

        def _record_utterance(self):
            started.append(len(started) + 1)
            if len(started) == 3:          # 버려질 때까지 끝나지 않는 녹음
                assert killed.wait(5)
                raise RuntimeError("녹음 중단")
            return started[-1]

        def close(self):
            pass

    class Engine:
        def transcribe(self, audio, hint=None):
            time.sleep(0.1)
            assert len(started) > audio    # 받아쓰는 동안 다음 녹음이 이미 시작됨
            return {1: "", 2: "모비야"}[audio]

    rt = types.SimpleNamespace(Listener=Recorder, LISTEN_SEC=0, make_line=None)
    whisper.install_whisper(rt, Engine())
    ear = rt.Listener("mic")
    assert ear.listen() == ""
    assert ear.listen() == "모비야"        # 첫 받아쓰기 중에 녹음한 말
    assert killed.is_set() and ear.ahead is None


def test_only_words_that_rely_on_the_open_talk_follow():
    gate = WakeGate()
    gate.begin()
    assert not gate.only_follows("오늘 날씨 좋네요")          # 대화 중이 아니라 어차피 받지 않는다
    gate.touch()
    gate.begin()
    assert gate.only_follows("오늘 날씨 좋네요")
    assert not any(gate.only_follows(text) for text in ("모비야 이리 와", "도와줘"))
    assert not gate.only_follows("숨을 못 쉬겠어", urgent=True)
    gate.begin(fall_reply=True)
    assert not gate.only_follows("괜찮아")
