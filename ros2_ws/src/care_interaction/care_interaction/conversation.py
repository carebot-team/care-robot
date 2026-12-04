"""대화 노드: 기존 AI 대화 앱(robot_runtime.py + Whisper 실행본)을 ROS 2에 연결한다.

- 듣기: voice_vision_chat_whisper.py의 Whisper 듣기 (MIC_DEVICE 등 설정은 robot_runtime.py 그대로)
- 대사: robot_runtime.make_line (Kanana, 기억·약·응급·날씨·시간 대답 포함)
- 말하기: robot_runtime.Speaker (Typecast 은경)
- 관찰: 카메라를 직접 열지 않고 /perception/people을 구독 (Qwen은 people_tracker만 부름)
- 대시보드: 기존 dashboard_server.py를 이 노드 안에서 켬 (얼굴 등록은 /perception/register_face 액션)

토픽
- 구독: /perception/people (PersonArray), /emotion/action (RobotAction: check_on, greet)
- 발행: /interaction/state (InteractionState, 바뀔 때만, transient_local), /interaction/heard (Utterance)

기존 robot_runtime.py와 voice_vision_chat_whisper.py는 고치지 않고 불러서 쓴다.
"""

import csv
from datetime import datetime
import importlib
import json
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

from care_interfaces.msg import EmotionState, InteractionState, Person, PersonArray, RobotAction, Utterance
from care_interfaces.action import RegisterFace
from care_interaction.dashboard_link import DashboardLink
from care_interaction.people_state import PeopleState, person_dict
from care_perception.people_utils import SCENE_ACTIONS, SCENE_EVENT_MAX_CHARS


FALL_RESULTS = {
    RobotAction.FALL_OK: "다행이에요. 불편한 곳이 생기면 바로 말씀해 주세요.",
    RobotAction.FALL_HELP: "가까운 분에게 도움을 요청해 주세요.",
    RobotAction.FALL_URGENT: None,  # 기존 런타임의 119 안내를 사용
    RobotAction.FALL_NO_RESPONSE: None,
}
EMOTION_MAX_AGE_S = 3.0


class Conversation(Node):
    def __init__(self):
        super().__init__("conversation")
        self.declare_parameter("runtime_dir", str(Path.home() / "brain"))   # robot_runtime.py가 있는 폴더
        self.declare_parameter("python_site_packages", "")
        self.declare_parameter("whisper_model", "small")
        self.declare_parameter("check_on_text", "괜찮으세요? 다치거나 아픈 곳이 있나요?")
        self.declare_parameter("people_max_age_s", 2.0)   # /perception/people이 이보다 오래 끊기면 관찰 없음으로 대화
        self.declare_parameter("proactive", True)         # 먼저 말 걸기
        self.declare_parameter("dashboard", True)         # 기존 웹 대시보드 (포트는 robot_runtime.DASHBOARD_PORT)
        self.declare_parameter("face_dir", "")            # 얼굴 특징값 폴더 = people_tracker의 runtime_dir (비우면 runtime_dir)
        self.declare_parameter("color_topic", "/camera/camera/color/image_raw")   # 대시보드 영상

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
        whisper.install_whisper(self.rt, whisper.WhisperEngine(model))

        rt = self.rt
        rt.memory_store.DB_FILE = str(runtime / rt.MEMORY_DB)
        if rt.USE_MEMORY or rt.OBS_LOG:
            rt.memory_store.cleanup()
        self.log_path = runtime / rt.LOG_FILE
        self.people = PeopleState(rt.opener_key, rt.trend_summary, Person.UNKNOWN_ID)
        self.actions = queue.Queue()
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
        self.create_subscription(EmotionState, "/emotion/state", self.on_emotion, 1)
        self.create_subscription(String, "/perception/scene_context", self.on_scene_context, 1)

        self.ear = rt.Listener(rt.LISTEN_MODE)
        self.mouth = rt.Speaker(rt.TTS_MODE)
        self.dashboard = None
        if self.get_parameter("dashboard").value and rt.DASHBOARD_ENABLED:
            self.register_client = ActionClient(self, RegisterFace, "/perception/register_face")
            face_dir = self.get_parameter("face_dir").value or str(runtime)
            try:
                self.dashboard = DashboardLink(self, rt, runtime, Path(face_dir).expanduser(), self.mouth,
                                               self.request_registration)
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
        self.get_logger().info(f"대화 준비 완료 · 듣기={rt.LISTEN_MODE}, 말하기={rt.TTS_MODE}, 대사={rt.REPLY_MODE}")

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

    def on_action(self, action):
        if action.type in (RobotAction.CHECK_ON, RobotAction.GREET) or action.type in FALL_RESULTS:
            self.actions.put(action)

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
        state_key = (state, self.person_id, action_id)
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

    # ---------- 대화 ----------
    def observation(self):
        """대화 코드용 관찰 상태. 토픽이 끊겼으면 None (기존 코드에서 '아직 확실하지 않음'과 같음)."""
        if not self.people.fresh(time.time(), float(self.get_parameter("people_max_age_s").value)):
            return None
        return self.people.snapshot()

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
        t0 = time.time()
        if line is None:
            # 이미지 대신 b"": REPLY_MODE="slm"(Kanana)은 사진을 쓰지 않는다. None이면 고정 문장으로 바뀐다
            prompt_state = self.with_scene_context(st, person_id)
            prompt_state = self.with_robot_emotion(prompt_state, person_id)
            line = rt.make_line(kind, prompt_state, user_text, b"", history, opener=opener)
        self.publish_state(InteractionState.SPEAKING, action_id=action_id)
        self.mouth.say(line)
        if self.dashboard:
            self.dashboard.state.update_dialogue(ai_text=line)
        return line, time.time() - t0

    def run_worker(self):
        try:
            self.run()
        except Exception as error:
            self.loop_error = error

    def run(self):
        rt = self.rt
        histories = {}
        last_opener = last_talk = last_trend_opener = 0.0
        last_by_key = {}
        fall_action = None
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
            key = rt.current_user_id(st) or "__unidentified__"
            return key, histories.setdefault(key, [])

        try:
            while not self.stop_event.is_set():
                # 0) 감정 노드 요청: 낙상 안부(check_on)는 무엇보다 먼저
                try:
                    action = self.actions.get_nowait()
                except queue.Empty:
                    action = None
                if action is not None:
                    st = self.observation()
                    key, history = session(st)
                    if action.type == RobotAction.CHECK_ON:
                        fall_action = action
                        if self.dashboard:
                            self.dashboard.state.update_fall_status("")
                        line, t_line = self.say("check_on", st, "", history,
                                                line=self.get_parameter("check_on_text").value,
                                                person_id=action.target_person_id,
                                                action_id=action.action_id)
                        self.get_logger().info(f"낙상 안부 · {line}")
                    elif action.type in FALL_RESULTS:
                        if fall_action is not None and fall_action.action_id != action.action_id:
                            continue
                        fall_action = None
                        if action.type == RobotAction.FALL_NO_RESPONSE:
                            if self.dashboard:
                                self.dashboard.state.update_fall_status("응답 없음 · 사람 확인 필요")
                            continue
                        line = rt.FALL_HELP_REPLY if action.type == RobotAction.FALL_URGENT else FALL_RESULTS[action.type]
                        if self.dashboard and action.type != RobotAction.FALL_OK:
                            self.dashboard.state.update_fall_status("도움 필요")
                        line, t_line = self.say("fall_result", st, "", history, line=line,
                                                person_id=action.target_person_id)
                        write("낙상응답", st, "", line, t_line)
                        last_talk = time.time()
                        continue
                    else:
                        if fall_action is not None:
                            continue
                        line, t_line = self.say("opener", st, "", history, opener="appear")
                    history.append({"role": "assistant", "content": line})
                    histories[key] = history[-rt.HISTORY_TURNS * 2:]
                    write("낙상안부" if action.type == RobotAction.CHECK_ON else "인사", st, "", line, t_line)
                    last_opener = last_talk = time.time()

                # 1) 먼저 말 걸기 (기존 main()과 같은 규칙)
                can_open = fall_action is None and self.get_parameter("proactive").value
                pending = self.people.take_pending() if can_open else None
                st_now = self.observation()
                if pending and pending[0] in ("sad", "angry") and rt.vlm_dark_doubtful(st_now):
                    pending = None
                now = time.time()
                if (can_open and rt.USE_TREND and not pending
                        and now - last_trend_opener > rt.TREND_OPENER_GAP
                        and now - last_opener > rt.PROACTIVE_COOLDOWN and now - last_talk > rt.QUIET_AFTER_TALK):
                    if st_now and st_now.get("trend") and st_now["trend"][0] == "down":
                        pending, last_trend_opener = ("trend_down", st_now), now
                    elif rt.face_mood(st_now) and rt.face_mood(st_now)[0] == "down":
                        pending, last_trend_opener = ("trend_down", st_now), now
                if pending and now - last_by_key.get(pending[0], 0.0) < rt.SAME_OPENER_GAP:
                    pending = None
                if pending and now - last_opener > rt.PROACTIVE_COOLDOWN and now - last_talk > rt.QUIET_AFTER_TALK:
                    reason, st = pending
                    last_by_key[reason] = now
                    if st and st_now and st_now.get("face"):
                        st = dict(st, face=st_now["face"])
                    key, history = session(st)
                    line, t_line = self.say("opener", st, "", history, opener=reason)
                    history.append({"role": "assistant", "content": line})
                    histories[key] = history[-rt.HISTORY_TURNS * 2:]
                    write("먼저말걸기", st, "", line, t_line)
                    last_opener = time.time()

                # 일시정지 중에도 낙상 확인 답변은 듣는다.
                if fall_action is None and self.dashboard and not self.dashboard.state.conversation_enabled():
                    self.dashboard.state.update_mic("대화 일시정지")
                    self.publish_state(InteractionState.IDLE)
                    time.sleep(0.2)
                    continue
                listener_person = fall_action.target_person_id if fall_action else rt.current_user_id(self.observation())
                action_id = fall_action.action_id if fall_action else 0
                self.publish_state(InteractionState.LISTENING, listener_person, action_id)
                if self.dashboard:
                    self.dashboard.state.update_mic("듣는 중")
                try:
                    user_text = self.ear.listen()
                finally:
                    if self.dashboard and (fall_action or self.dashboard.state.conversation_enabled()):
                        self.dashboard.state.update_mic("대기 중")
                if not user_text:
                    continue
                self.publish_heard(user_text, action_id)
                if self.dashboard:
                    self.dashboard.state.update_dialogue(user_text=user_text)

                if fall_action is not None:
                    continue

                st = self.observation()
                key, history = session(st)
                line, t_line = self.say("reply", st, user_text, history)
                history += [{"role": "user", "content": f"[어르신의 말] {user_text}"},
                            {"role": "assistant", "content": line}]
                histories[key] = history[-rt.HISTORY_TURNS * 2:]
                write("대답", st, user_text, line, t_line)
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
