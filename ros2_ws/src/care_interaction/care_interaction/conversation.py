"""대화 노드: 기존 AI 대화 앱(robot_runtime.py + Whisper 실행본)을 ROS 2에 연결한다.

- 듣기: voice_vision_chat_whisper.py의 Whisper 듣기 (MIC_DEVICE 등 설정은 robot_runtime.py 그대로)
- 대사: robot_runtime.make_line (PC Gemma, 기억·약·응급·날씨·시간 대답 포함)
- 말하기: robot_runtime.Speaker (Orin 안의 Supertonic 3 Sarah)
- 호출: "모비야"라고 부르거나 로봇이 먼저 말한 뒤에만 대답 (wake_gate.py, wake_word:=false로 끔)
- 관찰: 카메라를 직접 열지 않고 /perception/people을 구독 (장면 판단은 people_tracker만 Gemma에 요청)
- 소리: 같은 녹음에서 큰 소리와 말한 방향을 함께 본다 (sound_watch.py, sound_watch:=false로 끔)
- 대시보드: 기존 dashboard_server.py를 이 노드 안에서 켬 (얼굴 등록은 /perception/register_face 액션)

토픽
- 구독: /perception/people (PersonArray), /emotion/action (RobotAction: check_on, greet)
- 발행: /interaction/state (InteractionState, 바뀔 때만, transient_local), /interaction/heard (Utterance),
  /audio/noise_event·/audio/doa (String, JSON. 큰 소리와 말한 방향)

기존 robot_runtime.py와 voice_vision_chat_whisper.py는 고치지 않고 불러서 쓴다.
"""

import csv
from datetime import datetime
import importlib
import json
import math
from pathlib import Path
import queue
import site
import sys
import threading
import time

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import String

from care_interfaces.msg import EmotionState, Expression, FallEvent, InteractionState, Person, PersonArray, RobotAction, Utterance
from care_interfaces.action import RegisterFace
from care_interaction.dashboard_link import DashboardLink
from care_interaction.people_state import PeopleState, person_dict
from care_interaction.sound_watch import SoundWatch
from care_interaction.talk_memory import TalkMemory
from care_interaction.wake_gate import CALL, WakeGate
from care_perception.people_utils import SCENE_ACTIONS, SCENE_EVENT_MAX_CHARS


EMOTION_MAX_AGE_S = 3.0
FALL_RESULTS = (RobotAction.FALL_OK, RobotAction.FALL_HELP, RobotAction.FALL_URGENT, RobotAction.FALL_NO_RESPONSE)
GREET_AGAIN_S = 3600.0   # 아는 분은 마지막으로 본 지 이만큼 지나야 다시 인사 (화장실에 다녀오신 정도로는 하지 않게)
STRANGER_KNOW_S = 8.0    # 오신 지 이만큼 지나도 모르는 얼굴이면 처음 온 분으로 본다 (아는 얼굴을 확정하는 데 5~7초 걸린다)
STRANGER_SURE_S = 5.0    # 처음 보는 얼굴이 분명하면 이만큼만 지나도 누구신지 여쭌다
SWAP_QUIET_S = 3.0       # 앞사람과 이야기하던 중에 바뀌었으면 말이 끝나고 이만큼 조용할 때
STARTING_KNOW_S = 30.0   # 막 켰을 때는 아는 얼굴을 확정하는 데 더 걸린다 (1/2 27초). 켜고 1분 동안은 이만큼 기다린다
GREET_KNOW_S = 3.0       # 인사하기 전에 누구인지 알아볼 때까지 기다리는 시간 (켜자마자 아는 분께 처음 뵌 것처럼 인사하지 않게)
FALL_OK_TEXT = "다행이에요. 불편한 곳이 생기면 바로 말씀해 주세요."
# 혼자 사시는 분이 많아 가까운 분부터 찾으라고 하지 않는다 (1/2 "가까운 사람이 없어")
FALL_HELP_TEXT = "억지로 일어나지 마세요. 많이 아프시면 119에 전화하시고, 곁에 누가 계시면 도와 달라고 하세요."
FALL_NO_RESPONSE_STATUS = "응답 없음 · 사람 확인 필요"
WAKE_TEXT = "네, 말씀하세요."
SAME_WAY_RAD = math.radians(45)   # 정면이나 부른 쪽에서 이만큼 안에서 난 말만 대화로 듣는다
FALL_RESULT_WAIT_S = 1.0    # 낙상 대답을 보낸 뒤 care_emotion의 판정을 기다리는 시간
FALL_CHECK_MAX_S = 60.0     # 안부를 물은 뒤 이 시간 동안 판정이 없으면(감정 노드 멈춤 등) 일반 대화로 돌아감
FALL_ALERT_S = 30.0         # 도움 필요·무응답 뒤 인사나 심심풀이 말을 먼저 걸지 않는 시간 (걱정 표정을 지키는 시간과 같음)
FELL_TALK_S = 180.0         # 이때까지는 "아무도 없어" 같은 말을 넘어지신 일로 알아듣는다
FALL_LYING_S = 120.0        # 계속 누워 계셔서 care_emotion이 걱정 표정을 지키면 이때까지
# 걱정되는 모습이면 마지막 말 뒤 이만큼만 기다렸다가 묻는다. 넘어지신 뒤에도 묻는다 (1/2 30초는 너무 늦었다)
WORRY_WAIT_S = {"cover_face": 5.0, "sad": 10.0}
GREET_MAX_AGE_S = 10.0      # 듣거나 말하느라 이보다 늦어진 인사 요청은 버림


class Conversation(Node):
    def __init__(self):
        super().__init__("conversation")
        self.declare_parameter("runtime_dir", str(Path.home() / "brain"))   # robot_runtime.py가 있는 폴더
        self.declare_parameter("python_site_packages", "")
        self.declare_parameter("whisper_model", "small")
        self.declare_parameter("check_on_text", "괜찮으세요? 다치거나 아픈 곳이 있나요?")
        self.declare_parameter("people_max_age_s", 2.0)   # /perception/people이 이보다 오래 끊기면 관찰 없음으로 대화
        self.declare_parameter("proactive", True)         # 먼저 말 걸기
        self.declare_parameter("wake_word", True)         # "모비야"라고 불러야 대답 (False면 들리는 말에 모두 대답)
        self.declare_parameter("sound_watch", True)       # 큰 소리와 말한 방향을 /audio/*로 보냄
        # 대화 중에는 정면과 "모비야"라고 부른 쪽에서 난 말만 듣는다. 마이크가 돌아가면 방향을 다시 보정한다
        # (1/2 마이크가 90도 돌아가 "모비야" 뒤에 하신 말이 연달아 넘어감. 그래서 부른 쪽도 함께 듣는다)
        self.declare_parameter("voice_direction", True)
        self.declare_parameter("bang_rms", 15000.0)       # 이보다 큰 짧은 소리를 "쿵"으로 봄 (Orin에서 재서 정함)
        self.declare_parameter("dashboard", True)         # 기존 웹 대시보드 (포트는 robot_runtime.DASHBOARD_PORT)
        self.declare_parameter("face_dir", "")            # 얼굴 특징값 폴더 = people_tracker의 runtime_dir (비우면 runtime_dir)
        self.declare_parameter("color_topic", "/camera/camera/color/image_raw")   # 대시보드 영상
        self.declare_parameter("vlm_url", "")             # 대시보드 상태 확인용 = people_tracker의 vlm_url (비우면 robot_runtime.VLM_URL)

        runtime = Path(self.get_parameter("runtime_dir").value).expanduser()
        site_packages = self.get_parameter("python_site_packages").value
        if site_packages:
            site.addsitedir(str(Path(site_packages).expanduser()))
        for name in ("robot_runtime.py", "voice_vision_chat_whisper.py"):
            if not (runtime / name).is_file():
                raise FileNotFoundError(f"기존 대화 코드를 찾을 수 없습니다: {runtime / name}")
        sys.path.insert(0, str(runtime))
        self.rt = importlib.import_module("robot_runtime")
        whisper = importlib.import_module("voice_vision_chat_whisper")
        model = self.get_parameter("whisper_model").value
        self.get_logger().info(f"Whisper {model} 모델 로딩 중...")
        self.gate = WakeGate(self.get_parameter("wake_word").value)
        # 부르지 않은 말은 내용을 로그에 남기지 않는다
        engine = whisper.WhisperEngine(model, log_transcript="time" if self.gate.enabled else True)
        self.remember_asked = getattr(whisper, "remember_asked", lambda line: None)
        engine.keep_unsure = lambda: self.gate.fall_reply or self.quiet_after_fall()      # 넘어지신 분의 작은 소리는 버리지 않는다
        whisper.install_whisper(self.rt, engine, accept=self.accept_voice)
        self.stt_engine = engine

        rt = self.rt
        rt.memory_store.DB_FILE = str(runtime / rt.MEMORY_DB)
        if rt.USE_MEMORY or rt.OBS_LOG:
            rt.memory_store.cleanup()
        self.log_path = runtime / rt.LOG_FILE
        self.people = PeopleState(rt.opener_key, rt.trend_summary, Person.UNKNOWN_ID)
        self.actions = queue.Queue()
        self.greet_at = 0.0           # 마지막 GREET를 받은 시각
        self.started_at = time.monotonic()
        self.called_from = None          # 마지막으로 "모비야"라고 부른 방향 (라디안, 모르면 None)
        self.fall_until = 0.0         # 낙상 때문에 이때까지 먼저 말 걸지 않음
        self.after_fall = float("-inf")   # 도움 필요·무응답으로 낙상 대응이 끝난 시각
        rt.FELL_LATELY = lambda: time.monotonic() - self.after_fall < FELL_TALK_S
        self.worried_face = False         # care_emotion이 낙상 걱정 표정을 지키는 중인지
        rt.FALL_WORRY = lambda: time.monotonic() < self.fall_until or self.quiet_after_fall()      # "왜 걱정하고 있어?"에 넘어지신 일을 말하게
        self.check_ids = set()        # 대답을 기다리는 안부(CHECK_ON)의 action_id
        self.state_value = None
        self.person_id = Person.UNKNOWN_ID
        self.robot_emotion = None
        self.scene_context = None
        self.stop_event = threading.Event()

        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.state_pub = self.create_publisher(InteractionState, "/interaction/state", qos)
        self.heard_pub = self.create_publisher(Utterance, "/interaction/heard", 10)
        self.create_subscription(PersonArray, "/perception/people", self.on_people, 10)
        self.create_subscription(RobotAction, "/emotion/action", self.on_action, 10)
        self.create_subscription(FallEvent, "/perception/fall", self.on_fall, 10)
        self.create_subscription(EmotionState, "/emotion/state", self.on_emotion, 1)
        self.create_subscription(Expression, "/robot/expression", self.on_expression, 10)
        self.create_subscription(String, "/perception/scene_context", self.on_scene_context, 1)

        self.noise_pub = self.create_publisher(String, "/audio/noise_event", 10)
        self.doa_pub = self.create_publisher(String, "/audio/doa", 10)
        self.ear = rt.Listener(rt.LISTEN_MODE)
        if self.get_parameter("sound_watch").value:
            self.ear.new_tap = SoundWatch(runtime.resolve().parent / "gemma/voice", self.on_bang,
                                          float(self.get_parameter("bang_rms").value), self.get_logger().info).tap
        self.mouth = rt.Speaker(rt.TTS_MODE)
        self.dashboard = None
        if self.get_parameter("dashboard").value and rt.DASHBOARD_ENABLED:
            self.register_client = ActionClient(self, RegisterFace, "/perception/register_face")
            face_dir = self.get_parameter("face_dir").value or str(runtime)
            try:
                self.dashboard = DashboardLink(self, rt, runtime, Path(face_dir).expanduser(), self.mouth,
                                               self.request_registration, self.get_parameter("vlm_url").value)
                self.create_subscription(Image, self.get_parameter("color_topic").value,
                                         self.dashboard.update_frame, qos_profile_sensor_data)
                self.get_logger().info(f"대시보드: http://127.0.0.1:{rt.DASHBOARD_PORT} (LAN: http://<Orin-IP>:{rt.DASHBOARD_PORT})")
            except Exception as error:   # 대시보드가 안 떠도 대화는 계속
                self.get_logger().warning(f"대시보드 비활성 · {type(error).__name__}: {error}")
                self.dashboard = None
        self.publish_state(InteractionState.IDLE)
        self.loop_error = None
        self.loop = threading.Thread(target=self.run_worker, daemon=True)
        self.loop.start()
        self.get_logger().info(f"대화 준비 완료 · 듣기={rt.LISTEN_MODE}, 말하기={rt.TTS_MODE}, 대사={rt.REPLY_MODE}, "
                               f"호출어={'모비야' if self.gate.enabled else '없음'}")

    # ---------- ROS 입력 ----------
    def on_people(self, message):
        now = time.time()
        people = [person_dict(p) for p in message.people]
        logged = self.people.update(now, people)
        if self.dashboard:
            self.dashboard.update_people(people, self.people.baseline)
        rt = self.rt
        if logged and rt.OBS_LOG and logged[0] == 1:   # 기존 코드처럼 1명일 때만 관찰 기록
            try:
                rt.memory_store.add_observation(now, *logged)
            except Exception as error:
                self.get_logger().warning(f"관찰 기록 오류 · {error}")

    def on_fall(self, event):
        if event.level == FallEvent.CONFIRMED:   # 다가가는 동안(안부를 묻기 전)에도 먼저 말 걸지 않게
            self.fall_until = max(self.fall_until, time.monotonic() + FALL_CHECK_MAX_S)

    def on_expression(self, message):
        self.worried_face = message.face == "worried" and message.gaze == Expression.GAZE_FOLLOW

    def quiet_after_fall(self):
        """넘어지신 뒤라 인사나 심심풀이 말을 걸지 않을 때인지"""
        passed = time.monotonic() - self.after_fall
        return passed < FALL_ALERT_S or (passed < FALL_LYING_S and self.worried_face)

    def on_action(self, action):
        if action.type == RobotAction.GREET:
            self.greet_at = time.monotonic()
        elif action.type == RobotAction.CHECK_ON:
            self.check_ids.add(action.action_id)
        if action.type in (RobotAction.CHECK_ON, RobotAction.GREET) or action.type in FALL_RESULTS:
            self.actions.put(action)

    def next_action(self, wait_s=0.0):
        """다음 감정 노드 요청. wait_s 안에 낙상 결과가 오면, 같은 낙상을 다시 묻는 요청보다 먼저 돌려준다."""
        deadline = time.monotonic() + wait_s
        check_on = None
        while True:
            try:
                action = self.actions.get(timeout=max(deadline - time.monotonic(), 0.001))
            except queue.Empty:
                return check_on
            if action.type == RobotAction.CHECK_ON:
                check_on = action
            elif check_on is None or (action.type in FALL_RESULTS and action.action_id in self.check_ids):
                return action

    def on_emotion(self, message):
        self.robot_emotion = (time.monotonic(), message)

    def on_scene_context(self, message):
        try:
            scene = json.loads(message.data)
        except json.JSONDecodeError:
            self.scene_context = None
            return
        if not isinstance(scene, dict) or not isinstance(scene.get("person_id"), str):
            self.scene_context = None
            return
        action = scene.get("action")
        event = scene.get("event")
        self.scene_context = (
            time.monotonic(), scene["person_id"],
            action if action in SCENE_ACTIONS else None,
            " ".join(event.split())[:SCENE_EVENT_MAX_CHARS] if isinstance(event, str) else "",
        )

    def request_registration(self, user_id, name, samples, on_feedback):
        """대시보드 → people_tracker 얼굴 등록 액션. 액션 서버가 없으면 None, 있으면 목표 전송 future."""
        if not self.register_client.wait_for_server(timeout_sec=1.0):
            return None
        goal = RegisterFace.Goal()
        goal.user_id, goal.name, goal.samples = user_id, name, samples
        return self.register_client.send_goal_async(
            goal, feedback_callback=lambda message: on_feedback(message.feedback))

    # ---------- ROS 출력 ----------
    def publish_state(self, state, person_id=None, action_id=0):
        if person_id is not None:
            self.person_id = person_id or Person.UNKNOWN_ID
        state_key = (state, action_id)
        if state_key == self.state_value:
            return
        message = InteractionState()
        message.header.stamp = self.get_clock().now().to_msg()
        message.state = state
        message.person_id = self.person_id
        message.action_id = action_id
        self.state_pub.publish(message)
        self.state_value = state_key

    def publish_heard(self, text, action_id=0):
        message = Utterance()
        message.header.stamp = self.get_clock().now().to_msg()
        message.person_id = self.person_id
        message.text = text
        message.action_id = action_id
        self.heard_pub.publish(message)

    def on_bang(self, level, bearing):
        """짧고 큰 소리. 방향을 모르면 bearing_rad를 넣지 않는다."""
        event = {"level": round(level, 2)}
        if bearing is not None:
            event["bearing_rad"] = round(bearing, 3)
        self.noise_pub.publish(String(data=json.dumps(event)))

    def accept_voice(self, text, urgent=False):
        """받아쓴 말에서 대답할 말만 돌려준다. 대화 중에 정면이 아닌 쪽에서 난 말(TV, 옆 사람)은 넘어간다."""
        if CALL.match(text):                   # 옆에서 부르셨으면 그쪽에서 이어 하시는 말도 듣는다
            self.called_from = getattr(getattr(self.ear, "heard_tap", None), "bearing", None)
        if self.gate.only_follows(text, urgent) and self.from_elsewhere():
            return ""
        return self.gate.accept(text, urgent)

    def from_elsewhere(self):
        """모비의 정면도, 방금 "모비야"라고 부른 쪽도 아닌 데서 난 말인지. 방향을 모르면 False (듣는다)"""
        tap = getattr(self.ear, "heard_tap", None)
        if tap is None or tap.bearing is None or not self.get_parameter("voice_direction").value:
            return False
        if self.quiet_after_fall():            # 넘어지신 분은 어느 쪽에 계시든 듣는다
            return False
        places = [0.0] if self.called_from is None else [0.0, self.called_from]
        off = min(abs(math.remainder(tap.bearing - place, math.tau)) for place in places)
        if off <= SAME_WAY_RAD:
            return False
        self.get_logger().info(f"정면이 아닌 쪽에서 난 말이라 넘어감 · 왼쪽 {math.degrees(tap.bearing):+.0f}도")
        return True

    def publish_direction(self):
        """방금 들은 말의 방향(왼쪽이 +). 부르지 않은 말은 내용처럼 방향도 보내지 않는다."""
        tap = getattr(self.ear, "heard_tap", None)
        if tap is None or tap.bearing is None:
            return
        kind = "help" if self.gate.help and not self.gate.fall_reply else "voice"
        self.doa_pub.publish(String(data=json.dumps({"bearing_rad": round(tap.bearing, 3), "kind": kind})))

    # ---------- 대화 ----------
    def observation(self):
        """대화 코드용 관찰 상태. 토픽이 끊겼으면 None (기존 코드에서 '아직 확실하지 않음'과 같음)."""
        if not self.people.fresh(time.time(), float(self.get_parameter("people_max_age_s").value)):
            return None
        return self.people.snapshot()

    def wait_to_know(self):
        """(관찰 상태, 인사해도 되는지). 누구든 얼굴이 보여야 인사한다.

        아는 분이면 알아본 즉시, 모르는 분이면 얼굴이 잘 보이는 채로 GREET_KNOW_S가 지나야 인사한다.

        뒤돌았거나 고개를 숙인 아는 분께 "처음 뵙겠습니다"라고 하지 않게, 얼굴이 안 보이면 인사하지 않는다.
        """
        until, seen, looks = time.monotonic() + GREET_KNOW_S, 0, 0
        while True:
            st = self.observation()
            visible = bool(st and st["present"] and st["face"]["visible"])
            looks, seen = looks + 1, seen + visible
            if (st is None or not st["present"] or (visible and (self.rt.current_user_id(st) or st["face"].get("stranger")))
                    or time.monotonic() >= until
                    or not self.actions.empty() or self.stop_event.is_set()):
                long_enough = time.monotonic() >= until and seen >= 0.7 * looks
                return st, visible and (bool(self.rt.current_user_id(st)) or long_enough or st["face"].get("stranger", False))
            if looks == 1 and not visible:
                return st, False              # 기다리는 동안 말을 놓치지 않게, 얼굴이 보일 때만 기다린다
            time.sleep(0.1)

    def with_robot_emotion(self, st, person_id):
        emotion = self.robot_emotion
        if st is None or not person_id or person_id == Person.UNKNOWN_ID or emotion is None:
            return st
        received_at, message = emotion
        if message.person_id != person_id or time.monotonic() - received_at > EMOTION_MAX_AGE_S:
            return st
        # 관찰 상태를 복사해 이번 대화에만 로봇 감정을 붙인다.
        return dict(st, robot_emotion=(message.mood, message.intensity, message.intimacy))

    def with_scene_context(self, st, person_id):
        scene = self.scene_context
        if st is None or not st.get("present") or scene is None:
            return st
        received_at, subject, action, event = scene
        max_age = float(self.get_parameter("people_max_age_s").value)
        if subject != (person_id or Person.UNKNOWN_ID) or time.monotonic() - received_at > max_age:
            return st
        return dict(st, action=action or st["action"], event=event, qwen_scene=bool(event))

    def say(self, kind, st, user_text, history, opener=None, line=None, person_id=None, action_id=0):
        rt = self.rt
        if person_id is None:
            person_id = rt.current_user_id(st)
        self.publish_state(InteractionState.THINKING, person_id, action_id)
        t0, begun = time.time(), []

        def speaking():
            self.publish_state(InteractionState.SPEAKING, action_id=action_id)
            getattr(self.ear, "discard", lambda: None)()   # 미리 듣던 녹음에 로봇 목소리가 섞이지 않게 함

        def begin(first):
            """대답이 다 되기 전에 첫 문장부터 말한다"""
            begun.append(first)
            speaking()
            self.mouth.begin(first)

        if line is None:
            # 이미지 대신 b"": REPLY_MODE="slm"(Gemma 대화)은 사진을 쓰지 않는다. None이면 고정 문장으로 바뀐다
            prompt_state = self.with_scene_context(st, person_id)
            prompt_state = self.with_robot_emotion(prompt_state, person_id)
            rt.speak_first = begin if kind == "reply" else None
            try:
                line = rt.make_line(kind, prompt_state, user_text, b"", history, opener=opener)
            finally:
                rt.speak_first = None
        if not begun:
            speaking()
        self.mouth.say(line)
        self.remember_asked(line)
        self.gate.touch()
        if self.dashboard:
            self.dashboard.state.update_dialogue(ai_text=line)
        return line, time.time() - t0

    def show_fall_status(self, status):
        if self.dashboard:
            self.dashboard.state.update_fall_status(status)

    def fall_line(self, result, user_text):
        """낙상 안부 결과에 맞는 안내.

        응급 표현은 기존 코드로 emergency_alerts.csv에 남기되, 그 대답("알림 보내 드릴게요")은 쓰지 않는다.
        실제로 알림을 보내는 기능이 없어서, 도움을 기다리기만 하면 위험하다.
        """
        if result == RobotAction.FALL_OK:
            return FALL_OK_TEXT
        self.rt.emergency_answer(user_text)
        return self.rt.FALL_HELP_REPLY if result == RobotAction.FALL_URGENT else FALL_HELP_TEXT

    def run_worker(self):
        try:
            self.run()
        except Exception as error:
            self.loop_error = error

    def run(self):
        rt = self.rt
        memory = TalkMemory()
        last_seen, last_greeted = {}, {}        # 아는 분마다 마지막으로 본 시각, 인사한 시각
        last_opener = last_talk = last_trend_opener = 0.0
        last_by_key = {}
        fall_check, fall_check_at = None, 0.0   # 대답을 기다리는 낙상 안부 (CHECK_ON)
        fall_reply = ""                         # 방금 들은, 아직 판정을 못 받은 낙상 대답
        new_log = not self.log_path.exists()
        log = open(self.log_path, "a", newline="", encoding="utf-8-sig")
        writer = csv.writer(log)
        if new_log:
            writer.writerow(["시각", "종류", "사람", "감정", "행동", "상황", "사용자", "AI", "판단(초)", "대사(초)"])

        def write(kind, st, user, line, t_line):
            writer.writerow([datetime.now().isoformat(timespec="seconds"), kind,
                             st["present"] if st else "", st["emotion"] if st else "",
                             st["action"] if st else "", "", user, line, 0, round(t_line, 1)])
            log.flush()

        def session(st):
            return memory.session(rt.current_user_id(st), *self.people.company())

        def opener_ok(reason):
            """먼저 말 걸어도 되는지. 스스로 말 걸 때와 GREET 요청이 같은 간격 규칙을 쓴다."""
            now = time.time()
            return ((reason == "appear" or now - last_by_key.get(reason, 0.0) >= rt.SAME_OPENER_GAP)
                    and now - last_opener > rt.PROACTIVE_COOLDOWN and now - last_talk > rt.QUIET_AFTER_TALK)

        def came_back_soon(st, times):
            user_id = rt.current_user_id(st)
            return user_id is not None and time.time() - times.get(user_id, float("-inf")) < GREET_AGAIN_S

        def greeted(st):
            if rt.current_user_id(st):
                last_greeted[rt.current_user_id(st)] = time.time()
            else:
                last_by_key["stranger"] = time.time()

        def is_stranger(st):
            return bool(st and rt.current_user_id(st) is None and (st.get("face") or {}).get("stranger"))

        def met_stranger_lately(st):
            """모르는 분께 방금 인사했는지. 아는 분께 한 인사와 따로 센다 (1/2 가빈에게 인사한 뒤 5분 동안 새로 온 분께 인사하지 않았다)"""
            return rt.current_user_id(st) is None and time.time() - last_by_key.get("stranger", 0.0) < rt.SAME_OPENER_GAP

        def answer(user_text):
            st = self.observation()
            key, history = session(st)
            line, t_line = self.say("reply", st, user_text, history)
            history += [{"role": "user", "content": f"[어르신의 말] {user_text}"},
                        {"role": "assistant", "content": line}]
            memory.keep(key, history)
            write("대답", st, user_text, line, t_line)

        try:
            while not self.stop_event.is_set():
                # 0) 감정 노드 요청: 낙상 안부(check_on)와 그 결과는 무엇보다 먼저
                heard, fall_reply = fall_reply, ""
                action = self.next_action(FALL_RESULT_WAIT_S if heard else 0.0)
                if fall_check and action is None and time.monotonic() - fall_check_at > FALL_CHECK_MAX_S:
                    self.get_logger().warning("낙상 안부 결과가 오지 않아 일반 대화로 돌아감")
                    self.show_fall_status(FALL_NO_RESPONSE_STATUS)
                    fall_check = None
                    self.check_ids.clear()
                if action is not None and action.type in FALL_RESULTS:
                    if fall_check is not None and action.action_id not in self.check_ids:
                        continue   # 이전 낙상의 결과
                    fall_check = None
                    self.check_ids.clear()
                    self.fall_until = 0.0
                    self.after_fall = float("-inf") if action.type == RobotAction.FALL_OK else time.monotonic()
                    if action.type == RobotAction.FALL_OK and not action.action_id:
                        # 대응이 끝난 뒤 "괜찮아"라고 하신 것. 평소 대화가 대답하므로 표시만 푼다
                        self.show_fall_status("")
                        continue
                    if action.type == RobotAction.FALL_NO_RESPONSE:
                        self.show_fall_status(FALL_NO_RESPONSE_STATUS)
                        if heard:   # 무응답 처리 직후에 받아쓴 말도 버리지 않고 대답
                            answer(heard)
                            last_talk = time.time()
                        continue
                    self.show_fall_status("" if action.type == RobotAction.FALL_OK else "도움 필요")
                    st = self.observation()
                    line, t_line = self.say("fall_result", st, "", [], line=self.fall_line(action.type, heard),
                                            person_id=action.target_person_id)
                    write("낙상응답", st, heard, line, t_line)
                    key, history = session(st)
                    if heard:
                        history.append({"role": "user", "content": heard})
                    history.append({"role": "assistant", "content": line})
                    memory.keep(key, history)
                    last_talk = time.time()
                    continue
                checking = fall_check is not None or time.monotonic() < self.fall_until      # 안부를 묻고 결과를 기다리는 중
                fall_quiet = checking or self.quiet_after_fall()
                if action is not None and action.type == RobotAction.GREET and (
                        fall_quiet or time.monotonic() - self.greet_at > GREET_MAX_AGE_S or not opener_ok("appear")):
                    self.get_logger().info("인사 요청 건너뜀 · 낙상 대응 중이거나 방금 말했거나 늦은 요청")
                    action = None
                if action is not None:
                    st, greet = self.wait_to_know() if action.type == RobotAction.GREET else (self.observation(), True)
                    if not greet:
                        self.get_logger().info("인사 요청 건너뜀 · 얼굴이 보이지 않음")
                        continue
                    if action.type == RobotAction.GREET and (came_back_soon(st, last_greeted) or met_stranger_lately(st)):
                        self.get_logger().info("인사 요청 건너뜀 · 얼마 전에 인사한 분")
                        continue
                    key, history = session(st)
                    if action.type == RobotAction.CHECK_ON:
                        self.show_fall_status("")
                        line, t_line = self.say("check_on", st, "", history,
                                                line=self.get_parameter("check_on_text").value,
                                                person_id=action.target_person_id, action_id=action.action_id)
                        fall_check, fall_check_at = action, time.monotonic()
                        self.check_ids.add(action.action_id)
                        checking = fall_quiet = True
                        self.get_logger().info(f"낙상 안부 · {line}")
                    else:
                        line, t_line = self.say("opener", st, "", history, opener="appear")
                        greeted(st)
                    history.append({"role": "assistant", "content": line})
                    memory.keep(key, history)
                    write("낙상안부" if action.type == RobotAction.CHECK_ON else "인사", st, "", line, t_line)
                    last_opener = last_talk = time.time()

                # 1) 먼저 말 걸기 (기존 main()과 같은 규칙)
                pending = self.people.take_pending() if self.get_parameter("proactive").value else None
                if checking and pending and pending[0] in WORRY_WAIT_S:
                    with self.people.lock:     # 안부를 묻는 동안에는 끼어들지 않고, 끝난 뒤에도 그러고 계시면 묻는다
                        self.people.pending = self.people.pending or pending
                if fall_quiet and (checking or not pending or pending[0] not in WORRY_WAIT_S):
                    pending = None   # 낙상 대응 중에는 먼저 말 걸지 않음. 넘어지신 뒤 얼굴을 가리거나 슬퍼 보이면 묻는다
                st_now = self.observation()
                if pending and pending[0] in ("sad", "angry") and rt.vlm_dark_doubtful(st_now):
                    pending = None
                now = time.time()
                if (self.get_parameter("proactive").value and rt.USE_TREND and not pending and not fall_quiet
                        and now - last_trend_opener > rt.TREND_OPENER_GAP
                        and now - last_opener > rt.PROACTIVE_COOLDOWN and now - last_talk > rt.QUIET_AFTER_TALK):
                    if st_now and st_now.get("trend") and st_now["trend"][0] == "down":
                        pending, last_trend_opener = ("trend_down", st_now), now
                    elif rt.face_mood(st_now) and rt.face_mood(st_now)[0] == "down":
                        pending, last_trend_opener = ("trend_down", st_now), now
                if pending and pending[0] == "appear" and st_now and st_now["present"]:
                    if last_talk > self.people.came_at:
                        pending = None         # 오셔서 벌써 이야기를 나눴다
                    elif not opener_ok("appear") or (
                            not rt.current_user_id(st_now) and now - self.people.came_at < (
                                STRANGER_SURE_S if is_stranger(st_now)
                                else STARTING_KNOW_S if time.monotonic() - self.started_at < 60 else STRANGER_KNOW_S)):
                        with self.people.lock:
                            self.people.pending = self.people.pending or pending   # 아직 이르면 잊지 않고 조금 뒤에 인사한다
                        pending = None
                if pending and pending[0] == "appear" and opener_ok("appear"):
                    st_now, greet = self.wait_to_know()
                    if st_now is None or not st_now["present"]:
                        pending = None         # 그사이 지나간 사람
                    elif not self.actions.empty():
                        with self.people.lock:
                            self.people.pending = self.people.pending or pending   # 급한 요청부터 하고 인사한다
                        continue
                    elif not greet:
                        with self.people.lock:
                            self.people.pending = self.people.pending or pending   # 얼굴이 보이면 그때 인사한다
                        pending = None
                    elif came_back_soon(st_now, last_seen):
                        self.get_logger().info("인사하지 않음 · 잠깐 자리를 비웠던 분")
                        pending = None
                    elif met_stranger_lately(st_now):
                        self.get_logger().info("인사하지 않음 · 얼마 전에 모르는 분께 인사함")
                        pending = None
                    else:
                        pending = ("appear", st_now)
                # 자리를 비우지 않고 아는 분에서 처음 보는 분으로 바뀌었다 (1/2 "얘가 안 물어보네?"). 이야기 중이면 말이 끊긴 틈에 여쭌다
                swapped = (not pending and not fall_quiet and not checking and self.get_parameter("proactive").value and is_stranger(st_now)
                           and st_now["present"] and not met_stranger_lately(st_now)
                           and now - self.people.came_at >= STRANGER_SURE_S and now - max(last_talk, last_opener) > SWAP_QUIET_S)
                if swapped:
                    pending = ("appear", st_now)
                worry = bool(pending) and pending[0] in WORRY_WAIT_S
                if worry and st_now and pending[0] not in (st_now["action"], st_now["emotion"]):
                    pending, worry = None, False   # 말하거나 듣는 동안 가렸다가 이미 손을 떼셨다
                worry_now = (worry and now - max(last_talk, last_opener) > WORRY_WAIT_S[pending[0]]
                             and now - last_by_key.get(pending[0], 0.0) >= rt.SAME_OPENER_GAP)
                if pending and (worry_now or swapped or not worry and opener_ok(pending[0])):
                    reason, st = pending
                    if reason == "appear":
                        greeted(st)
                    last_by_key[reason] = now
                    if st and st_now and st_now.get("face"):
                        st = dict(st, face=st_now["face"])
                    key, history = session(st)
                    line, t_line = self.say("opener", st, "", history, opener=reason)
                    history.append({"role": "assistant", "content": line})
                    memory.keep(key, history)
                    write("먼저말걸기", st, "", line, t_line)
                    last_opener = time.time()
                elif worry:
                    with self.people.lock:     # 방금 말해서 못 물었어도, 아직 그러고 계시면 때가 됐을 때 묻는다
                        self.people.pending = self.people.pending or pending

                # 아직 얼굴이 안 보여 인사를 미룬 분은 "방금 본 분"으로 치지 않는다
                waiting = self.people.pending is not None and self.people.pending[0] == "appear"
                if st_now and st_now["present"] and rt.current_user_id(st_now) and not waiting:
                    last_seen[rt.current_user_id(st_now)] = time.time()

                # 2) 듣기 (대시보드에서 대화를 멈췄으면 쉬기 — 기존과 같음. 낙상 대답은 멈춤 중에도 듣는다)
                if not fall_check and self.dashboard and not self.dashboard.state.conversation_enabled():
                    self.dashboard.state.update_mic("대화 일시정지")
                    getattr(self.ear, "discard", lambda: None)()   # 멈추기 전후에 한 말이 다시 켤 때 처리되지 않게 함
                    self.publish_state(InteractionState.IDLE)
                    time.sleep(0.2)
                    continue
                action_id = fall_check.action_id if fall_check else 0
                listen_to = fall_check.target_person_id if fall_check else rt.current_user_id(self.observation())
                if self.quiet_after_fall():
                    self.gate.touch()      # 넘어지신 뒤에는 "모비야"라고 부르지 않아도 듣는다
                self.gate.begin(fall_reply=bool(fall_check))
                self.publish_state(InteractionState.LISTENING if self.gate.open else InteractionState.IDLE,
                                   listen_to, action_id)
                if self.dashboard:
                    self.dashboard.state.update_mic(getattr(self.ear, "unavailable", None)
                                                    or ("듣는 중" if self.gate.open else "'모비야' 기다리는 중"))
                try:
                    user_text = self.ear.listen()
                finally:
                    if self.dashboard and (fall_check or self.dashboard.state.conversation_enabled()):
                        self.dashboard.state.update_mic(getattr(self.ear, "unavailable", None) or "대기 중")
                if self.gate.called or user_text:
                    self.publish_direction()
                if self.gate.called:
                    st = self.observation()
                    line, t_line = self.say("wake", st, "", [], line=WAKE_TEXT)
                    write("호출", st, "", line, t_line)
                    last_talk = time.time()
                    continue
                if not user_text:
                    continue
                if self.gate.enabled:
                    sure = getattr(getattr(self, "stt_engine", None), "sure", None)
                    self.get_logger().info(f"들은 말 · {user_text}" + ("" if sure is None else f" · 확신 {sure:.2f}"))
                # 기다리는 동안 다른 노드의 CHECK_ON이 와도 낙상 노드가 대답을 받게, 기다리는 번호마다 보낸다
                for reply_id in (sorted(self.check_ids | {action_id}) if fall_check else [action_id]):
                    self.publish_heard(user_text, reply_id)
                if self.dashboard:
                    self.dashboard.state.update_dialogue(user_text=user_text)

                # 3) 대답 (낙상 대답은 care_emotion의 판정을 받아 0)에서 안내)
                if fall_check:
                    fall_reply = user_text
                    continue
                answer(user_text)
                last_talk = time.time()
        finally:
            self.publish_state(InteractionState.IDLE)
            log.close()

    def close(self):
        self.stop_event.set()
        self.ear.close()
        if self.dashboard:
            self.dashboard.stop()


def main():
    rclpy.init()
    node = None
    try:
        node = Conversation()
        while rclpy.ok() and node.loop.is_alive():
            rclpy.spin_once(node, timeout_sec=0.25)
        if node.loop_error is not None:
            raise RuntimeError("대화 루프 중단") from node.loop_error
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.close()
            node.destroy_node()
        rclpy.try_shutdown()
