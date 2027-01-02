"""D435 영상 → 등록 얼굴·표정·위치·동작 → /perception/people (팀 토픽 약속 v1).

- 얼굴 신원: ~/brain/face_identity.py (YuNet + SFace)
- 표정: Gemma 표정 5회 다수결이 주 판단, ~/brain/face_emotion.py(HSEmotion)의 평소 대비 상태로 확인
       (둘이 맞지 않거나 Gemma가 판단 못 하면 unknown) — 기존 대화 코드와 같은 규칙
- 위치: 얼굴 중심의 정렬된 Depth → 카메라 광학 좌표 (m)
- 동작: Gemma 동작, 사람이 보인 최근 3회 다수결
  장면 판단은 PC의 Gemma 4 E4B(llama-server, SSH 터널 18081)에 이 노드만 요청한다.
  대화 쪽은 이 토픽을 구독해서 쓴다.
- 여러 명: realsense_fall이 몸에 붙인 번호(/perception/tracks)로 사람마다 위의 값을 따로 모은다 (people_views.py).
  목록의 첫 사람이 대표다. multi_person:=false면 예전처럼 가장 큰 얼굴 하나만 본다.
"""

import base64
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import threading
import json
import math
from pathlib import Path
import site
import sys
import time

import message_filters
import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String

from care_interfaces.msg import InteractionState, Person, PersonArray
from care_interfaces.action import RegisterFace
from care_perception.people_utils import (
    ASKS, FER_EVERY_SEC, REGISTER_GAP_SEC, SCENE_ACTIONS, SCENE_KEEP,
    ask_prompt, calm_rest, check_registration, pose_changed,
    CLEAR_FACE_SCORE, check_cover, clip_valence, confirm_cover, deproject, face_center_depth, face_clear, face_is_in_frame, final_emotion_action,
    JudgeRequest, OutfitMemory, gemma_context, id_confidence, is_settled, judgments_for, parse_judge,
    anger_backed, person_without_face, quick_anger, scene_action, scene_event, stable_state,
)
from care_perception.people_views import GONE_S, NOWHERE, PeopleViews
from care_perception.realsense_fall import read_image


TRACK_GAP_S = 0.25


class PeopleTracker(Node):
    def __init__(self):
        super().__init__("people_tracker")
        self.declare_parameter("runtime_dir", str(Path.home() / "brain"))
        self.declare_parameter("python_site_packages", "")
        self.declare_parameter("color_topic", "/camera/camera/color/image_raw")
        self.declare_parameter("depth_topic", "/camera/camera/aligned_depth_to_color/image_raw")
        self.declare_parameter("info_topic", "/camera/camera/color/camera_info")
        self.declare_parameter("rate_hz", 5.0)            # 팀 약속: 계속, 5Hz
        self.declare_parameter("max_age_s", 1.0)          # 이보다 오래된 얼굴 분석은 보내지 않음 (카메라 멈춤 표시)
        self.declare_parameter("multi_person", True)      # 보이는 사람을 모두 따로 본다
        self.declare_parameter("use_vlm", True)
        self.declare_parameter("vlm_url", "http://127.0.0.1:18081/v1/chat/completions")   # PC Gemma (SSH 터널)
        self.declare_parameter("vlm_timeout_s", 15.0)
        self.declare_parameter("vlm_gap_s", 0.5)          # 판단 사이 쉬는 시간
        self.declare_parameter("vlm_max_age_s", 20.0)     # 그 사람의 마지막 Gemma 판단이 이보다 오래되면 unknown/other
        # Gemma 서버는 -np 1(요청 하나씩)이라 대화 노드가 대답을 만드는 동안(THINKING) 새 장면 판단을 보내지 않는다.
        # THINKING이 되면 이미 보낸 판단도 끊어 대화 요청이 기다리지 않게 한다(on_interaction_state).
        # THINKING이 vlm_pause_max_s보다 길면(대화 노드 멈춤 등) 다시 판단한다.
        self.declare_parameter("vlm_pause_on_talk", True)
        self.declare_parameter("vlm_pause_max_s", 20.0)

        runtime = Path(self.get_parameter("runtime_dir").value).expanduser()
        site_packages = self.get_parameter("python_site_packages").value
        if site_packages:
            venv = str(Path(site_packages).expanduser())
            # 시스템 OpenCV(4.6)는 YuNet/SFace를 못 써서 cv2만 pyvenv(OpenCV 5)에서 가져온다.
            # numpy는 ROS 메시지가 맞춰 빌드된 시스템 버전(1.26)을 먼저 불러 고정한다.
            import numpy  # noqa: F401
            sys.path.insert(0, venv)
            try:
                import cv2  # noqa: F401
            finally:
                sys.path.remove(venv)
            site.addsitedir(venv)   # 나머지(hsemotion, onnxruntime)는 기존처럼 뒤에서 찾음
        for name in ("face_identity.py", "face_emotion.py"):
            if not (runtime / name).is_file():
                raise FileNotFoundError(f"기존 얼굴 코드를 찾을 수 없습니다: {runtime / name}")
        sys.path.insert(0, str(runtime))
        import cv2
        import numpy as np
        import face_emotion
        import face_identity

        cv2.setNumThreads(face_emotion.THREADS)    # 얼굴 찾기·얼굴 ID도 코어를 다 쓰지 않게
        self.cv2, self.np = cv2, np
        self.face_emotion = face_emotion
        self.normalize = face_identity._normalize
        self.identity = face_identity.FaceIdentity()
        self.get_logger().info(f"등록된 얼굴 {self.identity.profile_count}명")
        self.views = PeopleViews()                  # 사람마다 얼굴 ID 다수결·표정·Gemma 판단
        self.tracks = deque(maxlen=30)              # 최근 (프레임 시각, 번호 붙은 몸 목록)
        self.registration = None                    # 진행 중인 얼굴 등록
        self.registration_lock = threading.Lock()
        # 등록은 끝날 때까지 기다리므로 영상 처리와 다른 콜백 그룹에서 처리한다 (등록 중에도 /perception/people 계속 발행)
        # Reentrant: 등록이 도는 동안에도 취소 요청과 다른 요청(busy 응답)을 받을 수 있게
        self.register_server = ActionServer(
            self, RegisterFace, "/perception/register_face", execute_callback=self.execute_register,
            goal_callback=self.accept_goal, cancel_callback=self.accept_cancel,
            callback_group=ReentrantCallbackGroup())

        self.camera_info = None
        self.frame = None              # (color, depth, info, 받은 시각) 가장 최근 프레임
        self.frame_seq = 0
        self.done_seq = 0
        self.face_pool = ThreadPoolExecutor(max_workers=1)
        self.vlm_pool = ThreadPoolExecutor(max_workers=1)
        self.face_future = None
        self.vlm_future = None
        self.latest = None             # (header, [(PersonView, 얼굴 분석 dict 또는 None)], jpeg, 분석 끝난 시각, 프레임 받은 시각, 그림)
        self.turn = 0                  # 여러 명일 때 Gemma에 보여 줄 차례
        self.scenes = deque(maxlen=SCENE_KEEP)     # 최근 장면 값
        self.scene_for = None          # 그 장면 값이 누구 것인지
        self.scene_view = None
        self.outfits, self.outfit_match = OutfitMemory(), 0.0
        self.asked = {}                # 덧붙인 질문별 (다시 물을 시각, 물었을 때의 사람 수와 동작)
        self.ask_failed = False        # 덧붙인 질문의 답을 못 읽음 → 다음에는 동작만 묻는다
        self.next_mismatch_log = 0.0
        self.next_vlm_at = 0.0
        self.calm_until, self.calm_look = 0.0, None    # 그대로 계신 분을 쉬엄쉬엄 볼 때: 쉬는 끝 시각, 그때의 모습
        self.last_vlm_error = float("-inf")
        self.vlm_times = []            # 장면 판단 한 번에 걸린 시간(초), 10번마다 로그로 남김
        self.last_face_error = float("-inf")
        self.last_summary = None
        self.talk_state = InteractionState.IDLE
        self.talk_state_at = 0.0

        self.publisher = self.create_publisher(PersonArray, "/perception/people", 10)
        self.face_display = self.create_publisher(String, "/perception/face_display", 1)
        self.scene_context = self.create_publisher(String, "/perception/scene_context", 1)
        self.gemma_context = self.create_publisher(String, "/perception/gemma_context", 1)   # 새 장면 값이 올 때마다 한 번
        self.create_subscription(
            CameraInfo, self.get_parameter("info_topic").value, self.on_info, qos_profile_sensor_data
        )
        color = message_filters.Subscriber(
            self, Image, self.get_parameter("color_topic").value, qos_profile=qos_profile_sensor_data
        )
        depth = message_filters.Subscriber(
            self, Image, self.get_parameter("depth_topic").value, qos_profile=qos_profile_sensor_data
        )
        self.sync = message_filters.ApproximateTimeSynchronizer([color, depth], queue_size=3, slop=0.035)
        self.sync.registerCallback(self.on_frames)
        self.create_subscription(
            InteractionState, "/interaction/state", self.on_interaction_state,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),   # 대화 노드 발행 QoS와 같게
        )
        self.create_subscription(String, "/perception/tracks", self.on_tracks, 1)
        self.create_timer(1.0 / float(self.get_parameter("rate_hz").value), self.tick)
        vlm = "켜짐" if self.get_parameter("use_vlm").value else "꺼짐"
        self.get_logger().info(f"D435 영상 대기 중 · Gemma 장면 판단 {vlm} ({self.get_parameter('vlm_url').value})")

    # ---------- 입력 ----------
    def on_info(self, info):
        self.camera_info = info

    def on_frames(self, color, depth):
        info = self.camera_info
        if info is None or (color.width, color.height) != (depth.width, depth.height):
            return
        self.frame = (color, depth, info, time.monotonic())
        self.frame_seq += 1

    def on_tracks(self, message):
        data = json.loads(message.data)
        self.tracks.append((data["stamp"], data["people"]))

    def tracks_at(self, header):
        """그 프레임의 몸 번호. 없으면 앞뒤 TRACK_GAP_S 안의 가장 가까운 것, 그것도 없으면 빈 목록."""
        at = header.stamp.sec + header.stamp.nanosec * 1e-9
        stamp, people = min(list(self.tracks), key=lambda item: abs(item[0] - at), default=(math.inf, []))
        return people if abs(stamp - at) <= TRACK_GAP_S else []

    # ---------- 얼굴 분석 (작업 스레드) ----------
    def analyze_faces(self, color, depth, info, header):
        np, cv2 = self.np, self.cv2
        if color.encoding not in ("rgb8", "bgr8"):
            raise ValueError(f"지원하지 않는 컬러 인코딩: {color.encoding}")
        pixels = read_image(np, color, np.dtype("u1"), 3)
        image = np.ascontiguousarray(pixels if color.encoding == "bgr8" else pixels[:, :, ::-1])
        ok, buffer = cv2.imencode(".jpg", image)
        if not ok:
            raise ValueError("JPEG 변환 실패")
        jpeg = buffer.tobytes()
        # 기존 앱처럼 얼굴 ID도 표정 모델과 같은 JPEG 그림으로 본다 (compare_jpeg와 같은 입력)
        image = cv2.imdecode(buffer, cv2.IMREAD_COLOR)

        found = self.identity.all_faces(image)
        multi = self.get_parameter("multi_person").value
        if not multi:
            found = found[:1]
        spec = {"16UC1": ("u2", 0.001), "32FC1": ("f4", 1.0)}.get(depth.encoding)
        depth_image = None
        if spec is not None and found and min(info.k[0], info.k[4]) > 0:
            depth_image = read_image(np, depth, np.dtype((">" if depth.is_bigendian else "<") + spec[0]))
        faces = []
        for face in found:
            x, y, w, h = (float(v) for v in face[:4])
            depth_m = face_center_depth(depth_image, face, spec[1]) if depth_image is not None else None
            position = NOWHERE
            if depth_m is not None:
                position = deproject(x + w / 2, y + h / 2, depth_m, info.k[0], info.k[4], info.k[2], info.k[5])
            faces.append({"box": (x, y, w, h), "raw": face, "position": position,
                          "width_m": w * depth_m / info.k[0] if depth_m is not None else None})

        now = time.monotonic()
        before = self.views.main, self.views.main.swapped
        seen = self.views.update(now, faces, self.tracks_at(header) if multi else [])
        if self.views.main.swapped and before == (self.views.main, False):
            self.get_logger().info("옷이 달라져 얼굴을 다시 볼 때까지 이름을 부르지 않음")
        people = []
        for view, face in seen:
            main = view is self.views.main
            vote = self.identity.profile_count and time.monotonic() - view.last_vote_at >= FER_EVERY_SEC
            embedding = None
            if face is not None and (main or vote):
                aligned = self.identity.recognizer.alignCrop(image, face["raw"])
                embedding = self.normalize(self.identity.recognizer.feature(aligned))
                if self.identity.profile_count:
                    view.likeness = self.identity.compare_embedding(embedding)["score"]
                    if view.likeness >= CLEAR_FACE_SCORE:
                        view.known_at = time.monotonic()
                    if view.look(view.likeness, float(face["raw"][14]), time.monotonic()) and main:
                        self.get_logger().info(f"처음 보는 얼굴 · 닮은 정도 {view.likeness:.2f}")
            if main:
                self.registration_step(embedding, time.monotonic())
            if vote:                         # 기존 앱처럼 1초에 한 번만 투표 (7표 ≈ 7초)
                view.last_vote_at = time.monotonic()
                if embedding is not None:
                    view.vote(self.identity.compare_embedding(embedding))
                    if multi:
                        self.views.remember(view)
                elif view.body_at != now:    # 같은 번호의 몸이 보이면 뒤돌아 있어도 이름을 잊지 않는다
                    view.vote({"score": None})
            people.append((view, self.face_person(image, view, face, color) if face is not None else None))
        return people, jpeg, image

    def known_as(self, view):
        """얼굴로 확정한 (person_id, 확신도). 모르는 분의 확신도는 처음 보는 얼굴이 분명하면 1, 아직 모르면 0이다"""
        stable = view.votes.stable if self.identity.profile_count else None
        if stable and stable["matched"] and not view.swapped:
            return stable["user_id"], id_confidence(stable["score"])
        return Person.UNKNOWN_ID, 1.0 if view.is_stranger() else 0.0

    def face_person(self, image, view, face, color):
        person_id, confidence = self.known_as(view)
        emotion = self.face_emotion.analyze_face(image, face["raw"][:4])
        visible = face_is_in_frame(face["raw"], color.width, color.height)
        raw_valence = emotion["valence"] if emotion else None
        clear = face_clear(view.likeness, float(face["raw"][14]), view.known_at, time.monotonic())
        return {"person_id": person_id, "id_confidence": confidence, "position": face["position"], "clear": clear,
                "face_scores": emotion["probs"] if emotion and visible else None,
                "raw_valence": raw_valence, "valence": clip_valence(raw_valence)}

    # ---------- 얼굴 등록 액션 (기존 begin_registration / registration_step과 같은 규칙) ----------
    def accept_goal(self, _goal):
        return GoalResponse.ACCEPT        # 형식 검사·중복 등록은 실행하면서 reason으로 알려 준다

    def accept_cancel(self, goal_handle):
        with self.registration_lock:
            registration = self.registration
            if (registration is None or registration["goal_handle"] is not goal_handle
                    or registration["saving"]):
                return CancelResponse.REJECT
            registration["canceling"] = True
            return CancelResponse.ACCEPT

    def finish_register(self, goal_handle, success, reason, message):
        result = RegisterFace.Result()
        result.success, result.reason, result.message = success, reason, message
        if reason == RegisterFace.Result.CANCELED:
            goal_handle.canceled()
        elif success:
            goal_handle.succeed()
        else:
            goal_handle.abort()
        log = self.get_logger().info if success else self.get_logger().warning
        log(f"얼굴 등록 결과 · {reason} · {message}")
        return result

    def execute_register(self, goal_handle):
        goal = goal_handle.request
        try:
            user_id, name, samples = check_registration(
                goal.user_id, goal.name, goal.samples, self.identity.has_user_id)
        except FileExistsError as error:
            return self.finish_register(goal_handle, False, RegisterFace.Result.DUPLICATE_ID, str(error))
        except ValueError as error:
            return self.finish_register(goal_handle, False, RegisterFace.Result.INVALID_INPUT, str(error))
        registration = {"user_id": user_id, "name": name, "samples": samples, "embeddings": [],
                        "next_at": 0.0, "done": threading.Event(), "result": None, "face_visible": False,
                        "goal_handle": goal_handle, "canceling": False, "saving": False}
        with self.registration_lock:
            if self.registration is not None:
                return self.finish_register(goal_handle, False, RegisterFace.Result.BUSY, "다른 얼굴 등록이 진행 중")
            self.registration = registration
        self.get_logger().info(f"얼굴 등록 시작 · {user_id} / {name} · {samples}장")

        deadline = time.monotonic() + samples * REGISTER_GAP_SEC + 30
        sent = None
        while not registration["done"].wait(timeout=0.2):
            with self.registration_lock:
                canceled = goal_handle.is_cancel_requested
                expired = (not registration["saving"] and not registration["canceling"]
                           and time.monotonic() > deadline)
                if canceled or expired:
                    self.registration = None
            if canceled:
                return self.finish_register(goal_handle, False, RegisterFace.Result.CANCELED, "등록 취소")
            if expired:
                return self.finish_register(goal_handle, False, RegisterFace.Result.NO_FACE,
                                            "시간 안에 얼굴이 충분히 보이지 않음")
            feedback = (len(registration["embeddings"]), samples, registration["face_visible"])
            if feedback != sent:
                message = RegisterFace.Feedback()
                message.collected, message.target, message.face_visible = feedback
                goal_handle.publish_feedback(message)
                sent = feedback
        return self.finish_register(goal_handle, *registration["result"])

    def registration_step(self, embedding, now):
        """얼굴 분석 스레드에서 매 프레임 부른다. 0.6초마다 한 장씩 모아 평균 특징값을 저장."""
        with self.registration_lock:
            registration = self.registration
            if (registration is None or registration["canceling"] or registration["saving"]
                    or now < registration["next_at"]):
                return
            registration["next_at"] = now + REGISTER_GAP_SEC
            registration["face_visible"] = embedding is not None
            if embedding is None:
                return
            registration["embeddings"].append(embedding)
            if len(registration["embeddings"]) < registration["samples"]:
                return
            registration["saving"] = True
        try:
            self.identity.save_profile(registration["embeddings"], user_id=registration["user_id"],
                                       name=registration["name"])
            registration["result"] = (True, RegisterFace.Result.OK,
                                      f"등록 완료: {registration['user_id']} / {registration['name']}")
        except Exception as error:
            registration["result"] = (False, RegisterFace.Result.SAVE_FAILED,
                                      f"등록 실패: {type(error).__name__}: {error}")
        for view in [self.views.main, *self.views.others]:
            view.votes.clear()
        with self.registration_lock:
            self.registration = None
            registration["done"].set()

    def on_interaction_state(self, message):
        self.talk_state = message.state
        self.talk_state_at = time.monotonic()
        # 대답을 만들기 시작하면 이미 보낸 장면 판단도 끊는다. 서버가 하나씩 처리해서(-np 1)
        # 판단이 끝날 때까지 대화 요청이 기다리다 8초(SLM_TIMEOUT)를 넘기지 않게 한다.
        if (message.state == InteractionState.THINKING and self.get_parameter("vlm_pause_on_talk").value
                and self.vlm_future is not None):
            self.vlm_future.request.abort()

    def talk_busy(self, now):
        """대화 노드가 대답을 만드는 중이면 True (그동안 새 장면 판단을 보내지 않음)."""
        return (self.get_parameter("vlm_pause_on_talk").value
                and self.talk_state == InteractionState.THINKING
                and now - self.talk_state_at < float(self.get_parameter("vlm_pause_max_s").value))

    # ---------- 동작 판단 (Gemma, 작업 스레드) ----------
    def judge(self, jpeg, request, ask=None):
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}},
            {"type": "text", "text": ask_prompt(ask)},
        ]
        body = {"messages": [{"role": "user", "content": content}], "max_tokens": ASKS[ask][1] if ask else 60,
                "temperature": 0.2, "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False}}   # Gemma 생각 단계 끔 (JSON만 바로)
        started = time.monotonic()
        reply = request.post(self.get_parameter("vlm_url").value, body,
                             float(self.get_parameter("vlm_timeout_s").value))
        request.took = time.monotonic() - started
        return parse_judge(reply["choices"][0]["message"]["content"], ask)

    def current_stable(self, judgments):
        """지금 보낼 사람의 Gemma 판단 다수결. 꺼져 있거나 남은 판단이 부족하면 None (판단 불가)."""
        if not self.get_parameter("use_vlm").value:
            return None
        return confirm_cover(stable_state(judgments), judgments)

    def recent_judgments(self, view, person_id, now):
        """그 사람의 판단 중 다수결에 쓸 것 (오래된 것 → 최근 것)."""
        return judgments_for(view.cover_end.keep(view.judgments), person_id, now,
                             float(self.get_parameter("vlm_max_age_s").value))

    def is_settled(self, view, person_id, now):
        judgments = self.recent_judgments(view, person_id, now)
        return is_settled(self.current_stable(judgments), judgments)

    def next_ask(self, view, person_id, now):
        """이번 사진에 덧붙일 질문. 동작을 확인하는 중에는 짧은 질문만 보내 확정을 늦추지 않는다(None)."""
        if self.ask_failed or not self.is_settled(view, person_id, now):
            return None
        last = self.recent_judgments(view, person_id, now)[-1]
        seen = (last["person"], last["action"])
        for ask in ("event", "scene"):         # 동작이 바뀌었으면 간격과 상관없이 바로 묻는다
            if self.asked.get(ask, (0.0, None))[1] != seen:
                return ask
        due = {ask: at for ask, (at, _) in {"outfit": (0.0, None), **self.asked}.items()
               if at <= now and (ask != "outfit" or person_id != Person.UNKNOWN_ID)}
        return min(due, key=due.get, default=None)

    # ---------- 5Hz 주기 ----------
    def tick(self):
        now = time.monotonic()
        self.collect_face(now)
        self.collect_vlm(now)
        if self.face_future is None and self.frame is not None and self.frame_seq != self.done_seq:
            self.done_seq = self.frame_seq
            color, depth, info, frame_at = self.frame
            self.face_future = self.face_pool.submit(self.analyze_faces, color, depth, info, color.header)
            self.face_future.header = color.header
            self.face_future.frame_at = frame_at
        if (self.get_parameter("use_vlm").value and self.vlm_future is None
                and self.latest is not None and now >= self.next_vlm_at and not self.talk_busy(now)
                and (now >= self.calm_until or self.looks_different(now))
                # 카메라가 멈췄을 때 같은 사진을 계속 보내면 사진 한 장이 다수결 여러 표가 된다
                and now - self.latest[3] <= float(self.get_parameter("max_age_s").value)):
            self.ask_gemma(now)
        self.publish(now)

    def look_now(self, now):
        """대표 한 분의 지금 모습. 쉬는 동안 달라졌는지 보는 데 쓴다."""
        view, person = self.latest[1][0]
        body = view.body_box if now - view.body_at <= GONE_S else None
        return len(self.latest[1]), view, person is not None and (person["person_id"], person["clear"]), view.face_label, body

    def looks_different(self, now):
        """사람, 얼굴, 표정, 자세 중 하나라도 달라졌으면 쉬지 않고 바로 본다."""
        look = self.look_now(now)
        return look[:4] != self.calm_look[:4] or pose_changed(self.calm_look[4], look[4])

    def rest_if_calm(self, future, now):
        """혼자 계신 분이 한참 그대로면 다음 판단을 조금 늦춘다. 누워 계시면 늦추지 않는다."""
        self.calm_until, self.calm_look = 0.0, self.look_now(now)
        box = self.calm_look[4]
        if self.calm_look[0] > 1 or box is not None and box[2] - box[0] > box[3] - box[1]:
            return
        judgments = self.recent_judgments(future.view, future.scene_person_id, now)
        self.calm_until = now + calm_rest(judgments, future.request.took, float(self.get_parameter("vlm_max_age_s").value))

    def next_target(self):
        """이번에 Gemma에 보여 줄 사람. 여러 명이면 세 번에 두 번은 대표, 한 번은 나머지를 돌아가며."""
        seen = self.latest[1]
        if len(seen) == 1:
            return seen[0]
        self.turn += 1
        return seen[0] if self.turn % 3 else seen[1 + self.turn // 3 % (len(seen) - 1)]

    def ask_gemma(self, now):
        view, person = self.next_target()
        main, several = view is self.latest[1][0][0], len(self.latest[1]) > 1
        person_id = person["person_id"] if person else Person.UNKNOWN_ID
        ask = None
        if main:
            if (view, person_id) != (self.scene_view, self.scene_for):   # 다른 사람의 장면 값과 섞지 않는다
                self.scenes.clear()
                self.asked.clear()
                self.scene_view, self.scene_for, self.outfit_match = view, person_id, 0.0
            ask = self.next_ask(view, person_id, now)
            if ask:                                # 답을 못 읽어도 같은 질문만 되풀이하지 않게 물은 때에 적어 둔다
                last = self.recent_judgments(view, person_id, now)[-1]
                self.asked[ask] = (now + ASKS[ask][2], (last["person"], last["action"]))
        # 장면 질문(방, 분위기, 서로의 사이)은 사진 전체를, 나머지는 그 사람만 잘라 보여 준다
        whole = several and ask == "scene"
        jpeg = self.latest[2] if whole or not several else self.cut_out(view, self.latest[5])
        request = JudgeRequest()
        self.vlm_future = self.vlm_pool.submit(self.judge, jpeg, request, ask)
        self.vlm_future.request = request
        self.vlm_future.ask = ask
        self.vlm_future.captured_at = self.latest[4]
        self.vlm_future.face_visible = person is not None and person["clear"]
        self.vlm_future.scene_person_id = person_id
        self.vlm_future.view = view
        self.vlm_future.whole = whole

    def cut_out(self, view, image):
        """그 사람만 나오게 자른 JPEG. 몸이 안 잡히면 얼굴 둘레를 자른다."""
        boxes = []
        if view.body_box is not None and view.body_at >= view.face_at:
            boxes.append(view.body_box)
        if view.face_box is not None and view.face_at >= view.body_at:
            x, y, w, h = view.face_box
            boxes.append((x - w / 2, y - h / 2, x + 1.5 * w, y + 1.5 * h) if boxes else (x - w, y - h / 2, x + 2 * w, y + 4 * h))
        if not boxes:
            return self.latest[2]
        x1, y1, x2, y2 = (pick(box[i] for box in boxes) for i, pick in enumerate((min, min, max, max)))
        pad = 0.08 * max(x2 - x1, y2 - y1)
        height, width = image.shape[:2]
        x1, y1 = int(max(0, x1 - pad)), int(max(0, y1 - pad))
        x2, y2 = int(min(width, x2 + pad)), int(min(height, y2 + pad))
        ok, buffer = self.cv2.imencode(".jpg", self.np.ascontiguousarray(image[y1:y2, x1:x2]))
        if not ok:
            raise ValueError("JPEG 변환 실패")
        return buffer.tobytes()

    def collect_face(self, now):
        if self.face_future is None or not self.face_future.done():
            return
        future, self.face_future = self.face_future, None
        try:
            people, jpeg, image = future.result()
        except Exception as error:  # 한 프레임 실패해도 노드는 계속
            if now - self.last_face_error >= 5:
                self.get_logger().warning(f"얼굴 분석 오류 · {error}")
                self.last_face_error = now
            return
        self.latest = (future.header, people, jpeg, now, future.frame_at, image)
        for view, person in people:
            view.cover_end.update(future.frame_at, person is not None and person["clear"])
            scores = person["face_scores"] if person else None
            view.face_label = view.face_vote.update(now, scores, future.frame_at)
            baseline = view.baseline
            delta = baseline.delta if baseline.state in ("평소", "밝아짐", "가라앉음") else None
            label = view.display.update(now, scores, face_present=person is not None,
                                        baseline_state=baseline.state, delta=delta)
            if view is people[0][0]:
                self.face_display.publish(String(data=label))
            baseline.update(now, person is not None, person["raw_valence"] if person else None)

    def collect_vlm(self, now):
        if self.vlm_future is None or not self.vlm_future.done():
            return
        future, self.vlm_future = self.vlm_future, None
        self.ask_failed = bool(future.ask)
        self.next_vlm_at = now + float(self.get_parameter("vlm_gap_s").value)
        try:
            result = future.result()
        except Exception as error:  # Gemma 꺼짐·터널 끊김·시간 초과: action만 other로, 나머지는 계속
            if future.request.aborted:   # 대화 때문에 일부러 끊은 판단: 경고·5초 쉬기 없이 다음 판단으로
                self.asked.pop(future.ask, None)
                self.ask_failed = False
                return
            if now - self.last_vlm_error >= 30:
                self.get_logger().warning(f"Gemma 장면 판단 실패 · action=other로 보냄 · {error}")
                self.last_vlm_error = now
            self.next_vlm_at = now + 5.0
            return
        self.vlm_times.append((future.ask, future.request.took))
        if len(self.vlm_times) >= 10:
            times, self.vlm_times = self.vlm_times, []
            text = " · ".join(
                f"{name} {len(took)}번 평균 {sum(took) / len(took):.1f}초, 최대 {max(took):.1f}초"
                for name, took in (("동작만", [t for ask, t in times if not ask]),
                                   ("덧붙인 질문", [t for ask, t in times if ask])) if took)
            self.get_logger().info(f"Gemma 장면 판단 시간 · {text}")
        if result is not None:
            self.ask_failed = False
            result = check_cover(result, future.face_visible)
            result["scene_person_id"] = future.scene_person_id
            result["captured_at"] = future.captured_at
            if not future.whole:             # 여러 명이 나온 사진의 표정·동작은 누구 것인지 알 수 없다
                future.view.judgments.append(result)
            if not self.is_settled(future.view, future.scene_person_id, now):   # 확인에 필요한 다음 판단을 쉬지 않고 바로 보낸다
                self.next_vlm_at = now
            self.rest_if_calm(future, now)
            if future.ask and (future.view, future.scene_person_id) == (self.scene_view, self.scene_for):
                if not future.whole:
                    self.asked[future.ask] = (now + ASKS[future.ask][2], (result["person"], result["action"]))
                if future.ask == "outfit":
                    self.outfit_match = self.outfits.match(self.scene_for, result["outfit"])
                elif future.ask == "scene":
                    self.publish_gemma_context(result["scene"], now - future.captured_at)

    def publish_gemma_context(self, scene, age):
        """장면 값은 새로 판단했을 때만 한 번 보낸다. 되풀이해 보내면 받는 쪽이 오래된 값을 새것으로 본다."""
        self.scenes.append(scene)
        context = gemma_context(self.scenes, self.scene_for, self.outfit_match, age)
        self.gemma_context.publish(String(data=json.dumps(context, ensure_ascii=False)))

    def describe(self, view, person, now, main):
        """그 사람에 대해 보낼 값. 대표인데 사람이 없다고 보면 None."""
        # 판단은 보낼 때 찍힌 사람별로 나눠 쓴다 (얼굴이 없으면 얼굴 없이 찍은 판단만)
        target = person["person_id"] if person else Person.UNKNOWN_ID
        judgments = self.recent_judgments(view, target, now)
        scores = view.face_vote.scores_at(judgments[-1]["captured_at"]) if judgments else {}   # Gemma가 본 사진 때의 점수
        stable = quick_anger(self.current_stable(judgments), judgments, scores)
        emotion, action = final_emotion_action(stable, view.baseline.state, view.face_label, anger_backed(scores))
        if person and view.face_vote.clear_anger():
            emotion = "angry"
        seen = stable["emotion"] if stable is not None and stable["present"] else "판단 못 함"
        blocked = seen in ("sad", "angry") and emotion != seen
        if (blocked or (anger_backed(scores) and emotion != "angry")) and now >= self.next_mismatch_log:
            self.next_mismatch_log = now + 2.0
            top = sorted(scores.items(), key=lambda item: -item[1])[:4]
            text = " ".join(f"{label} {score:.2f}" for label, score in top) or "얼굴 안 보임"
            self.get_logger().info(f"표정 엇갈림 · Gemma {seen} · 표정 모델 {text}")
        body = now - view.body_at <= GONE_S      # 얼굴을 본 적 있는 몸이 아직 보인다
        if person or (stable is not None and stable["present"]) or body:
            view.present_at = now
        if person is None:
            if main and not body and not (self.get_parameter("use_vlm").value and person_without_face(
                    stable, now, view.present_at, float(self.get_parameter("vlm_max_age_s").value))):
                return None
            # 얼굴은 안 보이지만 사람은 있음 (예: 손으로 얼굴 가림, 뒤돌아 있음) 또는 아직 판단 중 → 표정·위치는 모름으로 보냄
            # 표정 모델은 "얼굴 안 보임" → 기존 규칙대로 Gemma의 슬픔·화남은 unknown, 나머지는 Gemma 판단
            # 신원은 기존 앱처럼 확정 ID가 아직 살아 있으면(얼굴 없음 5회 전) 그대로 쓴다
            person_id, confidence = self.known_as(view)
            person = {"person_id": person_id, "id_confidence": confidence, "valence": 0.0, "position": NOWHERE}
        if not main and not math.isfinite(person["position"][2]):
            person = {**person, "position": view.position}   # 얼굴이 안 보이면 몸의 위치. 대표는 NaN이 "얼굴 안 보임"의 뜻이다
        return {**person, "view": view, "emotion": emotion, "action": action, "stable": stable, "judgments": judgments}

    def publish(self, now):
        if self.latest is None or now - self.latest[3] > float(self.get_parameter("max_age_s").value):
            return  # 최신 분석이 없으면 보내지 않음 → 받는 쪽이 "인식 멈춤"으로 판단
        header, seen = self.latest[:2]
        people = []
        for view, person in seen:
            item = self.describe(view, person, now, main=view is seen[0][0])
            if item is not None:
                people.append(item)
        for item in people:                  # 한 사람이 두 곳에 있을 수 없다. 더 비슷한 쪽만 그 이름으로 보낸다
            if any(other["person_id"] == item["person_id"] and other["id_confidence"] > item["id_confidence"]
                   for other in people):
                item["person_id"], item["id_confidence"] = Person.UNKNOWN_ID, 0.0

        message = PersonArray()
        message.header = header
        for item in people:
            person = Person()
            person.person_id = item["person_id"]
            person.id_confidence = float(item["id_confidence"])
            person.position.x, person.position.y, person.position.z = (float(v) for v in item["position"])
            person.face_emotion = item["emotion"]
            person.valence = float(item["valence"])
            person.action = "other" if item["action"] in SCENE_ACTIONS else item["action"]
            message.people.append(person)
        self.publisher.publish(message)

        scene = {}
        main = people[0] if people and people[0]["view"] is seen[0][0] else None
        if main is not None and main["stable"] is not None and main["stable"]["present"]:
            judgments, action = main["judgments"], main["action"]
            latest_judgment = judgments[-1]
            person_id = main["person_id"]
            if latest_judgment["person"] == 1 and latest_judgment["scene_person_id"] == person_id:
                # 아직 확정하지 않은 얼굴 가림은 장면 설명으로도 대화에 넘기지 않는다
                unconfirmed = latest_judgment["action"] == "cover_face" and action != "cover_face"
                scene = {"person_id": person_id, "event": "" if unconfirmed else scene_event(judgments)}
                if scene_action(action, latest_judgment, now):
                    scene["action"] = action
                if main["view"].face_label == "경멸":   # Person.face_emotion에 없는 값이라 장면 설명으로 보낸다
                    scene["expression"] = "contempt"
        self.scene_context.publish(String(data=json.dumps(scene, ensure_ascii=False)))

        summary = tuple((p.person_id, p.face_emotion, p.action) for p in message.people)
        if summary != self.last_summary:
            text = ", ".join(f"{pid} / {emo} / {act}" for pid, emo, act in summary) or "사람 없음"
            self.get_logger().info(f"사람 인식 · {text} · 표정 모델 {seen[0][0].baseline.state}")
            self.last_summary = summary


def main():
    rclpy.init()
    node = None
    try:
        node = PeopleTracker()
        executor = MultiThreadedExecutor(num_threads=4)   # 얼굴 등록이 도는 동안에도 영상 처리·발행 계속
        executor.add_node(node)
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.face_pool.shutdown(wait=False, cancel_futures=True)
            node.vlm_pool.shutdown(wait=False, cancel_futures=True)
            node.destroy_node()
        rclpy.try_shutdown()
