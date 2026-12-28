"""낙상 노드와 대화 노드를 함께 띄워 안부 → 대답 → 안내와 "모비야" 호출을 시험한다. 마이크·스피커·Gemma는 가짜.

빌드한 뒤 install/local_setup.bash를 source하고 실행한다 (care_interfaces 메시지 필요).
"""

import threading
import time

import pytest

rclpy = pytest.importorskip("rclpy")
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from rclpy.parameter import Parameter  # noqa: E402

from care_emotion.fall_response import FallResponse  # noqa: E402
from care_interaction import conversation as talk, wake_gate  # noqa: E402
from care_interfaces.msg import FallEvent, RobotAction  # noqa: E402

RUNTIME = '''
import types
LISTEN_MODE = TTS_MODE = REPLY_MODE = "fake"
MEMORY_DB, LOG_FILE = "memory.db", "chat_log.csv"
USE_MEMORY = OBS_LOG = USE_TREND = DASHBOARD_ENABLED = False
HISTORY_TURNS, SAME_OPENER_GAP, PROACTIVE_COOLDOWN, QUIET_AFTER_TALK = 5, 0, 0, 0
FALL_HELP_REPLY = "119에 전화해 주세요."
memory_store = types.SimpleNamespace(DB_FILE="")
said, script, emergencies, early = [], [], [], []   # early: 로봇이 말하기 전부터 script를 들려줌
accept = lambda text, urgent=False: text
opener_key = trend_summary = lambda *a, **k: None
current_user_id = lambda st: None
def emergency_answer(text):
    emergencies.append(text)
    return "바로 알림 보내 드릴게요."
def make_line(kind, st, user_text, image, history, opener=None):
    return f"대답:{user_text}"
class Speaker:
    def __init__(self, mode): pass
    def say(self, line): said.append(line)
class Listener:
    unavailable = None
    def __init__(self, mode): pass
    def close(self): pass
    def listen(self):
        import time
        delay, text = script.pop(0) if script and (said or early) else (0.05, "")
        time.sleep(delay)
        return accept(text, "살려" in text) if text else ""
'''
WHISPER = '''
WhisperEngine = lambda model, log_transcript=True: None
def install_whisper(rt, engine, accept=None):
    rt.accept = accept
'''
ASK = "괜찮으세요? 다치거나 아픈 곳이 있나요?"


class Status:
    def __init__(self):
        self.shown = []

    def update_fall_status(self, status):
        self.shown.append(status)

    def conversation_enabled(self):   # 대시보드에서 대화를 멈춘 상태
        return False

    def update_mic(self, status):
        pass

    update_dialogue = lambda self, **values: None


class Dashboard:
    def __init__(self):
        self.state = Status()

    def update_people(self, *args):
        pass

    def stop(self):
        pass


@pytest.fixture
def robot(tmp_path, monkeypatch):
    (tmp_path / "robot_runtime.py").write_text(RUNTIME, encoding="utf-8")
    (tmp_path / "voice_vision_chat_whisper.py").write_text(WHISPER, encoding="utf-8")
    for name in ("robot_runtime", "voice_vision_chat_whisper"):
        monkeypatch.delitem(talk.sys.modules, name, raising=False)
    monkeypatch.setattr(talk.sys, "path", list(talk.sys.path))
    monkeypatch.setattr(talk, "FALL_RESULT_WAIT_S", 0.5)
    rclpy.init(args=["--ros-args", "-p", f"runtime_dir:={tmp_path}", "-p", "proactive:=false"])
    talker, fall = talk.Conversation(), FallResponse()
    fall.set_parameters([Parameter("check_reply", value=True), Parameter("reply_timeout_s", value=0.6)])
    results = []
    listener = rclpy.create_node("fall_test")
    listener.create_subscription(RobotAction, "/emotion/action", lambda a: results.append(a.type), 10)
    falls = listener.create_publisher(FallEvent, "/perception/fall", 10)
    executor = SingleThreadedExecutor()
    for node in (talker, fall, listener):
        executor.add_node(node)
    spin = threading.Thread(target=executor.spin, daemon=True)
    spin.start()

    class Robot:
        rt, node, response = talker.rt, talker, fall
        actions = results

        def detect_fall(self, *script):
            self.rt.script.extend(script)
            until(lambda: falls.get_subscription_count() and talker.count_publishers("/emotion/action"))
            time.sleep(0.3)
            event = FallEvent(level=FallEvent.CONFIRMED, person_id="user_001")
            event.position.x = float("nan")   # 위치를 모르면 주행 없이 바로 안부를 묻는다
            falls.publish(event)

    yield Robot()
    talker.close()
    talker.loop.join(5)
    executor.shutdown()
    spin.join(5)
    for node in (talker, fall, listener):
        node.destroy_node()
    rclpy.try_shutdown()


def until(condition, timeout=8.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "시간 안에 끝나지 않음"
        time.sleep(0.02)


@pytest.mark.parametrize("text, result, line", [
    ("괜찮아", RobotAction.FALL_OK, talk.FALL_OK_TEXT),
    ("도와줘", RobotAction.FALL_HELP, talk.FALL_HELP_TEXT),
    ("못 일어나겠어", RobotAction.FALL_URGENT, "119에 전화해 주세요."),
])
def test_reply_gets_one_guidance(robot, text, result, line):
    robot.detect_fall((0.1, text))
    until(lambda: len(robot.rt.said) >= 2)
    time.sleep(0.3)
    assert robot.rt.said == [ASK, line]
    assert robot.actions == [RobotAction.CHECK_ON, result]
    assert robot.rt.emergencies == ([] if text == "괜찮아" else [text])


def test_no_reply_asks_once_more_then_shows_status(robot):
    robot.node.dashboard = Dashboard()   # 대화 일시정지 중에도 안부를 묻고 듣는다
    robot.detect_fall()
    until(lambda: talk.FALL_NO_RESPONSE_STATUS in robot.node.dashboard.state.shown)
    assert robot.rt.said == [ASK, ASK]
    assert robot.actions == [RobotAction.CHECK_ON, RobotAction.CHECK_ON, RobotAction.FALL_NO_RESPONSE]


def test_late_help_is_not_lost_or_asked_again(robot):
    robot.detect_fall((1.5, "도와줘"))   # 0.6초 제한을 넘겨 다시 묻기를 요청한 뒤에 받아쓰기가 끝남
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    time.sleep(0.3)
    assert robot.rt.said == [ASK, talk.FALL_HELP_TEXT]


def test_unclear_reply_keeps_waiting(robot):
    robot.detect_fall((0.05, "뭐라고?"), (0.05, "괜찮아"))
    until(lambda: talk.FALL_OK_TEXT in robot.rt.said)
    assert "대답:뭐라고?" not in robot.rt.said


def test_reply_after_no_response_is_answered(robot):
    check = RobotAction(type=RobotAction.CHECK_ON, action_id=7, target_person_id="user_001")
    robot.response.on_heard = lambda utterance: None
    robot.node.on_action(check)
    until(lambda: robot.rt.said)
    robot.rt.script.append((0.3, "도와줘"))
    time.sleep(0.2)
    robot.node.on_action(RobotAction(type=RobotAction.FALL_NO_RESPONSE, action_id=7))
    until(lambda: "대답:도와줘" in robot.rt.said)


def test_talk_resumes_when_result_never_comes(robot, monkeypatch):
    monkeypatch.setattr(talk, "FALL_CHECK_MAX_S", 0.5)
    robot.node.on_action(RobotAction(type=RobotAction.CHECK_ON, action_id=7, target_person_id="user_001"))
    until(lambda: robot.rt.said)
    time.sleep(0.8)
    robot.rt.script.append((0.05, "안녕"))
    until(lambda: "대답:안녕" in robot.rt.said)


def hear(robot, *words):
    robot.rt.script.extend((0.05, word) for word in words)
    robot.rt.early.append(True)
    until(lambda: not robot.rt.script)
    time.sleep(0.3)


def test_not_okay_reply_never_gets_okay_answer(robot):
    robot.detect_fall((0.2, "괜찮지가 않아"))
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    assert talk.FALL_OK_TEXT not in robot.rt.said


def test_ignores_speech_until_called(robot):
    heard = []
    robot.node.publish_heard = lambda text, action_id=0: heard.append(text)
    hear(robot, "오늘 뉴스입니다", "모비아 안녕")
    assert robot.rt.said == [] and heard == []
    assert robot.node.state_value[0] == "idle"
    hear(robot, "모비야, 몇 시야?", "고마워")
    assert robot.rt.said == ["대답:몇 시야?", "대답:고마워"]
    assert heard == ["몇 시야?", "고마워"]
    assert robot.node.state_value[0] == "listening"


def test_call_alone_gets_cue_and_waits_again_after_quiet(robot, monkeypatch):
    monkeypatch.setattr(wake_gate, "TALK_S", 0.4)
    hear(robot, "모비야.", "안녕")
    assert robot.rt.said == [talk.WAKE_TEXT, "대답:안녕"]
    time.sleep(0.6)
    hear(robot, "혼잣말")
    assert len(robot.rt.said) == 2


def test_emergency_is_heard_without_call(robot):
    hear(robot, "살려줘")
    assert robot.rt.said == ["대답:살려줘"]


def test_greeting_can_be_answered_without_call(robot):
    robot.node.on_action(RobotAction(type=RobotAction.GREET))
    until(lambda: robot.rt.said)
    hear(robot, "안녕")
    assert robot.rt.said[-1] == "대답:안녕"


def test_fall_reply_needs_no_call_even_after_quiet(robot, monkeypatch):
    monkeypatch.setattr(wake_gate, "TALK_S", 0.0)
    robot.detect_fall((0.2, "괜찮아"))
    until(lambda: talk.FALL_OK_TEXT in robot.rt.said)
