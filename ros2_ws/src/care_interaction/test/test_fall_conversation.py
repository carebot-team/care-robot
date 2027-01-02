"""낙상 노드와 대화 노드를 함께 띄워 안부 → 대답 → 안내와 "모비야" 호출을 시험한다. 마이크·스피커·Gemma는 가짜.

빌드한 뒤 install/local_setup.bash를 source하고 실행한다 (care_interfaces 메시지 필요).
"""

import threading
import time
import types

import pytest

rclpy = pytest.importorskip("rclpy")
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from rclpy.parameter import Parameter  # noqa: E402
from rclpy.qos import DurabilityPolicy, QoSProfile  # noqa: E402

from care_emotion import fall_response  # noqa: E402
from care_emotion.fall_response import FallResponse  # noqa: E402
from care_interaction import conversation as talk, wake_gate  # noqa: E402
from care_interfaces.msg import Expression, FallEvent, RobotAction, Touch  # noqa: E402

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
class WhisperEngine:
    sure = None
    def __init__(self, model, log_transcript=True):
        pass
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
    fall.set_parameters([Parameter("check_reply", value=True), Parameter("reply_timeout_s", value=0.6),
                         Parameter("retry_timeout_s", value=0.6)])
    results = []
    listener = rclpy.create_node("fall_test")
    listener.create_subscription(RobotAction, "/emotion/action", lambda a: results.append(a.type), 10)
    falls = listener.create_publisher(FallEvent, "/perception/fall", 10)
    executor = SingleThreadedExecutor()
    for node in (talker, fall, listener):
        executor.add_node(node)
    spin = threading.Thread(target=executor.spin, daemon=True)
    spin.start()

    spinner = executor

    class Robot:
        rt, node, response = talker.rt, talker, fall
        actions = results
        executor = spinner

        def show_face(self):
            """얼굴이 보여야 인사하므로, 인사 시험에서는 얼굴이 보인다고 한다"""
            talker.wait_to_know = lambda: (talker.observation(), True)

        def detect_fall(self, *script, position=float("nan"), confidence=1.0):
            self.rt.script.extend(script)
            until(lambda: falls.get_subscription_count() and talker.count_publishers("/emotion/action"))
            time.sleep(0.3)
            event = FallEvent(level=FallEvent.CONFIRMED, person_id="user_001", confidence=confidence)
            event.position.x = position   # 위치를 모르면 주행 없이 바로 안부를 묻는다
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


def test_second_fall_right_after_okay_is_checked_again(robot):
    robot.detect_fall((0.1, "괜찮아"))
    until(lambda: len(robot.rt.said) >= 2)
    robot.detect_fall()
    until(lambda: len(robot.rt.said) >= 3)
    robot.rt.script.append((0.1, "도와줘"))
    until(lambda: len(robot.rt.said) >= 4)
    assert robot.rt.said == [ASK, talk.FALL_OK_TEXT, ASK, talk.FALL_HELP_TEXT]


def test_same_person_is_not_asked_again_right_after_help(robot):
    robot.detect_fall((0.1, "도와줘"))
    until(lambda: len(robot.rt.said) >= 2)
    robot.detect_fall()
    time.sleep(0.5)
    assert robot.rt.said == [ASK, talk.FALL_HELP_TEXT]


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
    hear(robot, "오늘 뉴스입니다", "모비가 안녕")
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
    robot.show_face()
    robot.node.on_action(RobotAction(type=RobotAction.GREET))
    until(lambda: robot.rt.said)
    hear(robot, "안녕")
    assert robot.rt.said[-1] == "대답:안녕"


def test_fall_reply_needs_no_call_even_after_quiet(robot, monkeypatch):
    monkeypatch.setattr(wake_gate, "TALK_S", 0.0)
    robot.detect_fall((0.2, "괜찮아"))
    until(lambda: talk.FALL_OK_TEXT in robot.rt.said)


def test_speech_around_pause_is_not_answered_after_resume(robot):
    ear, board = robot.node.ear, Dashboard()
    ear.ahead = None                         # WhisperListener처럼 받아쓰는 동안 미리 들은 말
    ear.discard = lambda: setattr(ear, "ahead", None)

    def listen():
        time.sleep(0.05)
        text, ear.ahead = ear.ahead, None
        return robot.rt.accept(text) if text else ""

    ear.listen = listen
    robot.node.dashboard = board             # 대화 일시정지
    time.sleep(0.3)
    ear.ahead = "모비야, 멈출 때 한 말"
    time.sleep(0.5)
    board.state.conversation_enabled = lambda: True
    time.sleep(0.3)
    assert robot.rt.said == []
    ear.ahead = "모비야, 다시 켠 뒤 한 말"
    until(lambda: robot.rt.said == ["대답:다시 켠 뒤 한 말"])


# ---------- 다른 노드(정책 노드 등)와 말·표정이 겹칠 때 ----------
GREET = RobotAction(type=RobotAction.GREET)
OPENER = "대답:"   # 가짜 make_line의 먼저 말 걸기


@pytest.fixture
def other(robot):
    """/robot/expression과 /emotion/action을 함께 쓰는 다른 노드."""
    qos = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL)   # 바로 덮인 표정도 보게
    node = rclpy.create_node("other")
    faces = []
    node.create_subscription(Expression, "/robot/expression", lambda m: faces.append((m.face, m.gaze)), qos)
    face_pub = node.create_publisher(Expression, "/robot/expression", qos)
    action_pub = node.create_publisher(RobotAction, "/emotion/action", 10)
    robot.executor.add_node(node)
    until(lambda: faces and action_pub.get_subscription_count() >= 2)

    class Other:
        shown = faces
        act = action_pub.publish

        def show(self, face, gaze="hold"):
            face_pub.publish(Expression(face=face, gesture="none", gaze=gaze))
            until(lambda: (face, gaze) in faces)
            time.sleep(0.3)

    yield Other()
    robot.executor.remove_node(node)
    node.destroy_node()


def test_greet_is_not_repeated_right_after_opener(robot):
    robot.rt.PROACTIVE_COOLDOWN = 30
    robot.node.set_parameters([Parameter("proactive", value=True)])
    robot.node.people.pending = ("smile", None)   # 대화 노드가 스스로 먼저 말 걸기
    until(lambda: robot.rt.said)
    robot.node.on_action(GREET)
    time.sleep(0.4)
    assert robot.rt.said == [OPENER]


def test_opener_is_not_repeated_right_after_greet(robot):
    robot.show_face()
    robot.rt.SAME_OPENER_GAP = 300
    robot.node.set_parameters([Parameter("proactive", value=True)])
    robot.node.on_action(GREET)
    until(lambda: robot.rt.said)
    robot.node.people.pending = ("appear", None)
    time.sleep(0.4)
    assert robot.rt.said == [OPENER]


def test_greet_does_not_cut_into_talk(robot):
    robot.rt.QUIET_AFTER_TALK = 15
    hear(robot, "모비야, 몇 시야?")
    robot.node.on_action(GREET)
    time.sleep(0.4)
    assert robot.rt.said == ["대답:몇 시야?"]


def test_old_greet_is_dropped(robot, monkeypatch):
    monkeypatch.setattr(talk, "GREET_MAX_AGE_S", 0.3)
    robot.rt.script.append((0.8, ""))   # 듣는 중에 인사 요청이 와서 늦어짐
    robot.rt.early.append(True)
    until(lambda: not robot.rt.script)
    robot.node.on_action(GREET)
    time.sleep(1.2)
    assert robot.rt.said == []


def test_no_opener_while_approaching_fallen_person(robot):
    robot.node.set_parameters([Parameter("proactive", value=True)])
    robot.detect_fall(position=1.0)   # 위치를 알아 접근부터 함
    until(lambda: RobotAction.APPROACH in robot.actions)
    robot.node.people.pending = ("smile", None)
    robot.node.on_action(GREET)
    time.sleep(0.4)
    assert robot.rt.said == []


def test_no_opener_after_help_until_alert_ends(robot, monkeypatch):
    robot.show_face()
    monkeypatch.setattr(talk, "FALL_ALERT_S", 1.0)
    monkeypatch.setattr(fall_response, "ALERT_HOLD_S", 0.9)
    robot.detect_fall((0.1, "도와줘"))
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    robot.node.on_action(GREET)
    time.sleep(0.4)
    assert robot.rt.said == [ASK, talk.FALL_HELP_TEXT]
    time.sleep(0.8)
    robot.node.on_action(GREET)
    until(lambda: robot.rt.said[-1] == OPENER)


def test_worry_is_asked_soon_after_a_fall(robot, monkeypatch):
    """넘어지신 뒤 30초 안이라도 얼굴을 가리면 묻고, 인사나 다른 이유로는 말을 걸지 않는다."""
    monkeypatch.setitem(talk.WORRY_WAIT_S, "cover_face", 0.5)
    robot.node.set_parameters([Parameter("proactive", value=True)])
    robot.response.set_parameters([Parameter("reply_timeout_s", value=5.0)])
    robot.detect_fall((1.5, "도와줘"))
    until(lambda: ASK in robot.rt.said)
    robot.node.people.pending = ("cover_face", None)      # 대답을 기다리는 동안에는 끼어들지 않는다
    time.sleep(0.5)
    assert robot.rt.said == [ASK]
    until(lambda: len(robot.rt.said) == 3)                # 대답하신 뒤에도 계속 가리고 계시면 묻는다
    assert robot.rt.said[:2] == [ASK, talk.FALL_HELP_TEXT]
    robot.node.people.pending = ("happy", None)
    time.sleep(0.7)
    assert len(robot.rt.said) == 3
    seen = {"present": True, "emotion": "neutral", "action": "none"}
    robot.node.observation = lambda: seen                 # 이미 손을 떼셨으면 묻지 않는다
    time.sleep(0.7)
    robot.node.people.pending = ("cover_face", None)
    time.sleep(0.4)
    assert len(robot.rt.said) == 3


def test_worry_is_asked_soon_but_small_talk_waits(robot, monkeypatch):
    """평소에도 얼굴을 가리면 30초를 기다리지 않는다."""
    monkeypatch.setitem(talk.WORRY_WAIT_S, "cover_face", 0.8)
    robot.rt.QUIET_AFTER_TALK = robot.rt.PROACTIVE_COOLDOWN = 30
    robot.node.set_parameters([Parameter("proactive", value=True)])
    hear(robot, "모비야, 몇 시야?")
    robot.node.people.pending = ("happy", None)
    time.sleep(0.3)
    robot.node.people.pending = ("cover_face", None)      # 아직 이르면 잊지 않고 기다렸다가 묻는다
    time.sleep(0.2)
    assert robot.rt.said == ["대답:몇 시야?"]
    until(lambda: len(robot.rt.said) == 2, timeout=3)
    robot.rt.SAME_OPENER_GAP = 300
    robot.node.people.pending = ("cover_face", None)      # 금방 또 묻지는 않는다
    time.sleep(1.5)
    assert len(robot.rt.said) == 2


def test_no_call_is_needed_after_a_fall(robot, monkeypatch):
    monkeypatch.setattr(wake_gate, "TALK_S", 0.0)          # 평소라면 부르지 않은 말은 넘어간다
    robot.detect_fall((0.1, "도와줘"))
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    assert robot.rt.FELL_LATELY()
    monkeypatch.setattr(wake_gate, "TALK_S", 5.0)
    robot.node.gate.open_until = float("-inf")
    time.sleep(0.3)
    hear(robot, "가까운 사람이 없어")
    assert robot.rt.said[-1] == "대답:가까운 사람이 없어"


def test_new_person_is_greeted_right_after_someone_known(robot, monkeypatch):
    """아는 분께 인사한 지 얼마 안 됐어도, 가신 뒤 새로 온 분께는 인사한다."""
    monkeypatch.setattr(talk, "STRANGER_KNOW_S", 0.6)
    robot.node.started_at = float("-inf")
    robot.rt.SAME_OPENER_GAP = 300
    who = ["ga_bin"]
    monkeypatch.setattr(robot.rt, "current_user_id", lambda st: who[0] if st else None)
    seen = {"present": True, "emotion": "neutral", "action": "none", "face": {"visible": True}}
    robot.node.observation = lambda: seen
    robot.show_face()
    robot.node.set_parameters([Parameter("proactive", value=True)])

    def come(name):
        who[0] = name
        robot.node.people.came_at = time.time()
        robot.node.people.pending = ("appear", seen)

    come("ga_bin")
    until(lambda: len(robot.rt.said) == 1)
    come(None)
    time.sleep(0.3)
    assert len(robot.rt.said) == 1                         # 아직 누구인지 모른다
    until(lambda: len(robot.rt.said) == 2)
    come(None)                                             # 모르는 분이 들락날락해도 되풀이하지 않는다
    time.sleep(1.2)
    assert len(robot.rt.said) == 2
    come("ga_bin")                                         # 잠깐 자리를 비웠던 아는 분
    time.sleep(0.5)
    assert len(robot.rt.said) == 2


def test_new_face_is_asked_who_they_are(robot, monkeypatch):
    """1/2 처음 보는 얼굴이 분명하면 일찍 여쭙고, 자리를 비우지 않고 사람이 바뀌어도 여쭌다."""
    monkeypatch.setattr(talk, "STRANGER_SURE_S", 0.4)
    monkeypatch.setattr(talk, "SWAP_QUIET_S", 0.5)
    robot.rt.SAME_OPENER_GAP = robot.rt.PROACTIVE_COOLDOWN = robot.rt.QUIET_AFTER_TALK = 300
    who, sure = ["ga_bin"], [False]
    monkeypatch.setattr(robot.rt, "current_user_id", lambda st: who[0] if st else None)
    robot.node.observation = lambda: {"present": True, "emotion": "neutral", "action": "none", "face": {"visible": True, "stranger": sure[0]}}
    robot.node.set_parameters([Parameter("proactive", value=True)])
    robot.node.people.came_at = time.time()
    hear(robot, "모비야, 몇 시야?")
    who[0] = None                                          # 아는 분이 고개를 돌려 잠깐 모르는 얼굴이 됐다
    time.sleep(1.0)
    assert len(robot.rt.said) == 1
    sure[0] = True                                         # 정말 다른 분으로 바뀌었다
    until(lambda: len(robot.rt.said) == 2, timeout=3)
    time.sleep(1.0)
    assert len(robot.rt.said) == 2                         # 한 번만 여쭌다


def test_only_the_front_and_the_caller_are_heard(robot):
    """1/2 "정면 소리만 인식하게". 옆에서 부르셨으면 그쪽 말도 이어 듣는다."""
    def say(text, degrees):
        robot.node.ear.heard_tap = types.SimpleNamespace(bearing=None if degrees is None else talk.math.radians(degrees))
        robot.node.gate.touch()
        robot.node.gate.begin()
        return robot.node.accept_voice(text)

    assert say("배고파", 0) and say("배고파", -40) and say("배고파", None)
    assert not say("배고파", 80) and not say("배고파", -170)
    assert say("도와줘", 80)                                # 도움 요청은 어디서든
    assert say("모비야, 나 왔어", 90) and say("배고파", 80) and say("배고파", 0)
    assert not say("배고파", -90)
    assert say("모비야, 나 왔어", 0) and not say("배고파", 80)
    robot.node.after_fall = time.monotonic()                # 넘어지신 뒤에는 어느 쪽이든
    assert say("아무도 없어", 120)


def test_small_talk_waits_longer_while_still_lying(robot, monkeypatch):
    monkeypatch.setattr(talk, "FALL_ALERT_S", 0.2)
    robot.node.after_fall = time.monotonic() - 1.0
    assert not robot.node.quiet_after_fall()
    robot.node.worried_face = True
    assert robot.node.quiet_after_fall()
    robot.node.after_fall = time.monotonic() - talk.FALL_LYING_S - 1
    assert not robot.node.quiet_after_fall()


@pytest.mark.parametrize("while_speaking", [False, True])   # 대답하기 전에 / 대답하는 중에
def test_fall_reply_is_judged_even_if_another_check_on_comes(robot, other, while_speaking):
    robot.response.set_parameters([Parameter("reply_timeout_s", value=5.0)])
    robot.detect_fall()
    until(lambda: ASK in robot.rt.said)
    if while_speaking:
        robot.rt.script.append((0.5, "도와줘"))
        until(lambda: not robot.rt.script)
    other.act(RobotAction(type=RobotAction.CHECK_ON, action_id=7, target_person_id="unknown"))
    if not while_speaking:
        until(lambda: robot.rt.said == [ASK, ASK])
        robot.rt.script.append((0.05, "도와줘"))
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    assert robot.actions.count(RobotAction.FALL_HELP) == 1


def test_fall_face_comes_back_when_another_node_changes_it(robot, other):
    worried = ("worried", "follow")
    robot.response.set_parameters([Parameter("reply_timeout_s", value=5.0)])
    robot.detect_fall()
    until(lambda: worried in other.shown)
    other.show("happy")
    assert other.shown[-1] == worried
    robot.rt.script.append((0.05, "괜찮아"))
    until(lambda: talk.FALL_OK_TEXT in robot.rt.said)
    other.show("happy")
    assert other.shown[-1] == ("happy", "hold")   # 끝난 뒤에는 다른 노드 표정을 그대로 둠


def test_help_face_is_kept_then_released(robot, other, monkeypatch):
    monkeypatch.setattr(fall_response, "ALERT_HOLD_S", 1.5)
    robot.detect_fall((0.1, "도와줘"))
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    other.show("neutral")
    assert other.shown[-1] == ("worried", "follow")
    until(lambda: other.shown[-1] == ("neutral", "hold"))   # 시간이 지나면 놓았다고 알림
    count = len(other.shown)
    time.sleep(1.0)
    assert len(other.shown) == count              # 서로 되풀이해 보내지 않음
    other.show("sleepy")
    assert other.shown[-1] == ("sleepy", "hold")


def test_stroking_the_head_releases_the_help_face(robot, other, monkeypatch):
    logs = []
    logger = types.SimpleNamespace(info=logs.append, warning=logs.append)
    monkeypatch.setattr(robot.response, "get_logger", lambda: logger)
    robot.detect_fall((0.1, "도와줘"))
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    for part, gesture in ((Touch.HEAD, Touch.TAP), (Touch.BODY, Touch.STROKE)):
        robot.response.on_touch(Touch(part=part, gesture=gesture))
        assert robot.response.alert is not None
    robot.response.on_touch(Touch(part=Touch.HEAD, gesture=Touch.STROKE))
    until(lambda: other.shown[-1] == ("neutral", "hold"))
    other.show("happy")
    assert other.shown[-1] == ("happy", "hold")
    assert not any("괜찮다고 다시 알림" in line for line in logs)      # 가족에게는 말로 확인했을 때만 알린다


def test_help_face_stays_while_still_lying(robot, other, monkeypatch):
    """일어난 분께는 짧게, 계속 누워 계시면 더 오래 걱정 표정을 짓는다."""
    monkeypatch.setattr(fall_response, "ALERT_HOLD_S", 0.5)
    lying = [True]
    monkeypatch.setattr(robot.response, "still_lying", lambda: lying[0])
    robot.detect_fall((0.1, "도와줘"))
    until(lambda: talk.FALL_HELP_TEXT in robot.rt.said)
    time.sleep(1.5)
    other.show("happy")
    assert other.shown[-1] == ("worried", "follow")
    lying[0] = False
    until(lambda: other.shown[-1] == ("neutral", "hold"))


def test_direction_is_sent_only_for_words_meant_for_the_robot(robot):
    sent = []
    robot.node.doa_pub.publish = lambda m: sent.append(talk.json.loads(m.data))
    robot.node.ear.heard_tap = types.SimpleNamespace(bearing=2.5)
    robot.rt.EMERGENCY = ()
    hear(robot, "오늘 뉴스입니다")
    assert sent == []
    hear(robot, "모비야, 몇 시야?", "나 좀 도와줘")
    assert sent == [{"bearing_rad": 2.5, "kind": "voice"}, {"bearing_rad": 2.5, "kind": "help"}]


@pytest.mark.parametrize("confidence, alerted", [(1.0, True), (0.5, False), (0.0, True)])
def test_no_answer_alerts_only_for_a_sure_fall(robot, monkeypatch, confidence, alerted):
    """확실하지 않은 낙상(0.5)은 한 번만 묻고, 대답이 없으면 기록만 남긴다."""
    logs = []
    logger = types.SimpleNamespace(info=logs.append, warning=logs.append)
    monkeypatch.setattr(robot.response, "get_logger", lambda: logger)
    robot.detect_fall(confidence=confidence)
    until(lambda: RobotAction.FALL_NO_RESPONSE in robot.actions)
    until(lambda: robot.response.phase == "idle")
    assert robot.actions.count(RobotAction.CHECK_ON) == (2 if alerted else 1)
    assert any("[모의] 가족 알림 발생" in line for line in logs) == alerted
    assert any("[기록] 가족 알림 없음" in line for line in logs) != alerted
    assert (robot.response.alert is not None) == alerted


@pytest.mark.parametrize("confidence, ended", [(0.5, True), (1.0, False)])
def test_touching_the_head_ends_only_an_unsure_fall(robot, confidence, ended):
    robot.detect_fall(confidence=confidence)
    until(lambda: robot.response.phase != "idle")
    robot.response.on_touch(Touch(part=Touch.BODY, gesture=Touch.TAP))
    assert robot.response.phase != "idle"
    robot.response.on_touch(Touch(part=Touch.HEAD, gesture=Touch.TAP))      # 톡 치는 것은 세지 않는다
    assert robot.response.phase != "idle"
    robot.response.on_touch(Touch(part=Touch.HEAD, gesture=Touch.STROKE))
    assert (robot.response.phase == "idle") == ended
    if ended:
        until(lambda: RobotAction.FALL_OK in robot.actions)
        assert robot.response.alert is None


@pytest.mark.parametrize("confidence, taken", [(0.5, False), (1.0, True)])
def test_only_a_sure_fall_is_taken_right_after_a_touch(robot, confidence, taken):
    robot.detect_fall(confidence=0.5)
    until(lambda: robot.response.phase != "idle")
    robot.response.on_touch(Touch(part=Touch.HEAD, gesture=Touch.STROKE))
    robot.response.on_fall(FallEvent(level=FallEvent.CONFIRMED, person_id="user_001", confidence=confidence))
    assert (robot.response.phase != "idle") == taken


def test_help_is_alerted_even_when_unsure(robot, monkeypatch):
    logs = []
    logger = types.SimpleNamespace(info=logs.append, warning=logs.append)
    monkeypatch.setattr(robot.response, "get_logger", lambda: logger)
    robot.detect_fall((0.1, "도와줘"), confidence=0.5)
    until(lambda: any("[모의] 가족 알림 발생" in line for line in logs))
