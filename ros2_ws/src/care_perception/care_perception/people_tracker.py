"""D435 영상 → 등록 얼굴·표정·위치·동작 → /perception/people (팀 토픽 약속 v1).

- 얼굴 신원: ~/brain/face_identity.py (YuNet + SFace)
- 표정: Gemma 표정 5회 다수결이 주 판단, ~/brain/face_emotion.py(HSEmotion)의 평소 대비 상태로 확인
       (둘이 맞지 않거나 Gemma가 판단 못 하면 unknown) — 기존 대화 코드와 같은 규칙
- 위치: 얼굴 중심의 정렬된 Depth → 카메라 광학 좌표 (m)
- 동작: Gemma 동작, 사람이 보인 최근 3회 다수결
  장면 판단은 PC의 Gemma 4 E4B(llama-server, SSH 터널 18081)에 이 노드만 요청한다.
  대화 쪽은 이 토픽을 구독해서 쓴다.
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
    FaceVote,
    ASKS, FER_EVERY_SEC, JUDGMENT_KEEP, REGISTER_GAP_SEC, SCENE_ACTIONS, SCENE_KEEP,
    CoverEnd, FaceBaseline, FaceDisplay, IdentityVote, ask_prompt, check_registration,
    check_cover, clip_valence, confirm_cover, deproject, face_center_depth, face_is_in_frame, final_emotion_action,
    JudgeRequest, OutfitMemory, gemma_context, id_confidence, is_settled, judgments_for, parse_judge,
    anger_backed, person_without_face, quick_anger, scene_event, stable_state,
)
from care_perception.realsense_fall import read_image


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
        self.votes = IdentityVote()                 # 얼굴 ID 다수결 (기존 대화 코드와 같음)
        self.last_vote_at = float("-inf")           # 기존 face_step처럼 1초에 한 표만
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
        self.latest = None             # (header, people[dict], jpeg, 분석 끝난 시각, 프레임 받은 시각)
        self.judgments = deque(maxlen=JUDGMENT_KEEP)
        self.scenes = deque(maxlen=SCENE_KEEP)     # 최근 장면 값
        self.scene_for = None          # 그 장면 값이 누구 것인지
        self.outfits, self.outfit_match = OutfitMemory(), 0.0
        self.asked = {}                # 덧붙인 질문별 (다시 물을 시각, 물었을 때의 사람 수와 동작)
        self.ask_failed = False        # 덧붙인 질문의 답을 못 읽음 → 다음에는 동작만 묻는다
        self.cover_end = CoverEnd()
        self.present_at = float("-inf")   # 사람이 있다고 마지막으로 확인한 시각 (얼굴 또는 Gemma 다수결)
        self.baseline = FaceBaseline()
        self.display = FaceDisplay()
        self.face_vote, self.face_label = FaceVote(), ""
        self.next_mismatch_log = 0.0
        self.next_vlm_at = 0.0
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

    # ---------- 얼굴 분석 (작업 스레드) ----------
    def analyze_face(self, color, depth, info):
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

        face = self.identity._biggest_face(image)
        embedding = None
        if face is not None:
            aligned = self.identity.recognizer.alignCrop(image, face)
            embedding = self.normalize(self.identity.recognizer.feature(aligned))
        self.registration_step(embedding, time.monotonic())
        stable = None
        if self.identity.profile_count:
            stable = self.votes.stable
            now = time.monotonic()
            if now - self.last_vote_at >= FER_EVERY_SEC:   # 기존 앱처럼 1초에 한 번만 투표 (7표 ≈ 7초)
                self.last_vote_at = now
                raw = self.identity.compare_embedding(embedding) if embedding is not None else {"score": None}
                stable = self.votes.add(raw)
        if face is None:
            return [], jpeg

        person = {"person_id": Person.UNKNOWN_ID, "id_confidence": 0.0}
        if stable and stable["matched"]:
            person = {"person_id": stable["user_id"], "id_confidence": id_confidence(stable["score"])}

        emotion = self.face_emotion.analyze(jpeg)
        face_visible = face_is_in_frame(face, color.width, color.height)
        person["face_scores"] = emotion["probs"] if emotion and face_visible else None
        person["raw_valence"] = emotion["valence"] if emotion else None
        person["valence"] = clip_valence(person["raw_valence"])

        spec = {"16UC1": ("u2", 0.001), "32FC1": ("f4", 1.0)}.get(depth.encoding)
        position = (math.nan, math.nan, math.nan)
        if spec is not None:
            dtype = np.dtype((">" if depth.is_bigendian else "<") + spec[0])
            depth_m = face_center_depth(read_image(np, depth, dtype), face, spec[1])
            if depth_m is not None and min(info.k[0], info.k[4]) > 0:
                x, y, w, h = (float(v) for v in face[:4])
                position = deproject(x + w / 2, y + h / 2, depth_m, info.k[0], info.k[4], info.k[2], info.k[5])
        person["position"] = position
        return [person], jpeg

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
        self.votes.clear()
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

    def recent_judgments(self, person_id, now):
        """그 사람의 판단 중 다수결에 쓸 것 (오래된 것 → 최근 것)."""
        return judgments_for(self.cover_end.keep(self.judgments), person_id, now,
                             float(self.get_parameter("vlm_max_age_s").value))

    def is_settled(self, person_id, now):
        judgments = self.recent_judgments(person_id, now)
        return is_settled(self.current_stable(judgments), judgments)

    def next_ask(self, person_id, now):
        """이번 사진에 덧붙일 질문. 동작을 확인하는 중에는 짧은 질문만 보내 확정을 늦추지 않는다(None)."""
        if self.ask_failed or not self.is_settled(person_id, now):
            return None
        last = self.recent_judgments(person_id, now)[-1]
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
            self.face_future = self.face_pool.submit(self.analyze_face, color, depth, info)
            self.face_future.header = color.header
            self.face_future.frame_at = frame_at
        if (self.get_parameter("use_vlm").value and self.vlm_future is None
                and self.latest is not None and now >= self.next_vlm_at and not self.talk_busy(now)
                # 카메라가 멈췄을 때 같은 사진을 계속 보내면 사진 한 장이 다수결 여러 표가 된다
                and now - self.latest[3] <= float(self.get_parameter("max_age_s").value)):
            people = self.latest[1]
            person_id = people[0]["person_id"] if len(people) == 1 else Person.UNKNOWN_ID if not people else None
            if person_id != self.scene_for:        # 다른 사람의 장면 값과 섞지 않는다
                self.scenes.clear()
                self.asked.clear()
                self.scene_for, self.outfit_match = person_id, 0.0
            ask = self.next_ask(person_id, now)
            if ask:                                # 답을 못 읽어도 같은 질문만 되풀이하지 않게 물은 때에 적어 둔다
                last = self.recent_judgments(person_id, now)[-1]
                self.asked[ask] = (now + ASKS[ask][2], (last["person"], last["action"]))
            request = JudgeRequest()
            self.vlm_future = self.vlm_pool.submit(self.judge, self.latest[2], request, ask)
            self.vlm_future.request = request
            self.vlm_future.ask = ask
            self.vlm_future.captured_at = self.latest[4]
            self.vlm_future.face_visible = bool(people)
            self.vlm_future.scene_person_id = person_id
        self.publish(now)

    def collect_face(self, now):
        if self.face_future is None or not self.face_future.done():
            return
        future, self.face_future = self.face_future, None
        try:
            people, jpeg = future.result()
        except Exception as error:  # 한 프레임 실패해도 노드는 계속
            if now - self.last_face_error >= 5:
                self.get_logger().warning(f"얼굴 분석 오류 · {error}")
                self.last_face_error = now
            return
        self.latest = (future.header, people, jpeg, now, future.frame_at)
        self.cover_end.update(future.frame_at, bool(people))
        scores = people[0]["face_scores"] if people else None
        self.face_label = self.face_vote.update(now, scores, future.frame_at)
        baseline_state = self.baseline.state
        delta = self.baseline.delta if baseline_state in ("평소", "밝아짐", "가라앉음") else None
        label = self.display.update(now, scores, face_present=bool(people), baseline_state=baseline_state, delta=delta)
        self.face_display.publish(String(data=label))
        valence = people[0]["raw_valence"] if people else None
        self.baseline.update(now, bool(people), valence)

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
            self.judgments.append(result)
            if not self.is_settled(future.scene_person_id, now):   # 확인에 필요한 다음 판단을 쉬지 않고 바로 보낸다
                self.next_vlm_at = now
            if future.ask and future.scene_person_id == self.scene_for:
                self.asked[future.ask] = (now + ASKS[future.ask][2], (result["person"], result["action"]))
                if future.ask == "outfit":
                    self.outfit_match = self.outfits.match(self.scene_for, result["outfit"])
                elif future.ask == "scene":
                    self.publish_gemma_context(result["scene"])

    def publish_gemma_context(self, scene):
        """장면 값은 새로 판단했을 때만 한 번 보낸다. 되풀이해 보내면 받는 쪽이 오래된 값을 새것으로 본다."""
        self.scenes.append(scene)
        context = gemma_context(self.scenes, self.scene_for, self.outfit_match)
        self.gemma_context.publish(String(data=json.dumps(context, ensure_ascii=False)))

    def publish(self, now):
        if self.latest is None or now - self.latest[3] > float(self.get_parameter("max_age_s").value):
            return  # 최신 분석이 없으면 보내지 않음 → 받는 쪽이 "인식 멈춤"으로 판단
        header, people = self.latest[:2]
        # 판단은 보낼 때 찍힌 사람별로 나눠 쓴다 (얼굴이 없으면 얼굴 없이 찍은 판단만)
        target = people[0]["person_id"] if people else Person.UNKNOWN_ID
        max_age = float(self.get_parameter("vlm_max_age_s").value)
        judgments = self.recent_judgments(target, now)
        scores = self.face_vote.scores_at(judgments[-1]["captured_at"]) if judgments else {}   # Gemma가 본 사진 때의 점수
        stable = quick_anger(self.current_stable(judgments), judgments, scores)
        emotion, action = final_emotion_action(stable, self.baseline.state, self.face_label, anger_backed(scores))
        if people and self.face_vote.clear_anger():
            emotion = "angry"
        seen = stable["emotion"] if stable is not None and stable["present"] else "판단 못 함"
        blocked = seen in ("sad", "angry") and emotion != seen
        if (blocked or (anger_backed(scores) and emotion != "angry")) and now >= self.next_mismatch_log:
            self.next_mismatch_log = now + 2.0
            top = sorted(scores.items(), key=lambda item: -item[1])[:4]
            text = " ".join(f"{label} {score:.2f}" for label, score in top) or "얼굴 안 보임"
            self.get_logger().info(f"표정 엇갈림 · Gemma {seen} · 표정 모델 {text}")
        if people or (stable is not None and stable["present"]):
            self.present_at = now
        if (not people and self.get_parameter("use_vlm").value
                and person_without_face(stable, now, self.present_at, max_age)):
            # 얼굴은 안 보이지만 Gemma는 사람을 봄 (예: 손으로 얼굴 가림) 또는 아직 판단 중 → 신원·표정·위치는 모름으로 보냄
            # 표정 모델은 "얼굴 안 보임" → 기존 규칙대로 Gemma의 슬픔·화남은 unknown, 나머지는 Gemma 판단
            # 신원은 기존 앱처럼 확정 ID가 아직 살아 있으면(얼굴 없음 5회 전) 그대로 쓴다
            person_id, confidence = Person.UNKNOWN_ID, 0.0
            voted = self.votes.stable if self.identity.profile_count else None
            if voted and voted["matched"]:
                person_id, confidence = voted["user_id"], id_confidence(voted["score"])
            people = [{"person_id": person_id, "id_confidence": confidence,
                       "valence": 0.0, "position": (math.nan, math.nan, math.nan)}]

        message = PersonArray()
        message.header = header
        for item in people:
            person = Person()
            person.person_id = item["person_id"]
            person.id_confidence = float(item["id_confidence"])
            person.position.x, person.position.y, person.position.z = (float(v) for v in item["position"])
            person.face_emotion = emotion
            person.valence = float(item["valence"])
            person.action = "other" if action in SCENE_ACTIONS else action
            message.people.append(person)
        self.publisher.publish(message)

        scene = {}
        if stable is not None and stable["present"] and len(people) == 1:
            latest_judgment = judgments[-1]
            person_id = people[0]["person_id"]
            if latest_judgment["person"] == 1 and latest_judgment["scene_person_id"] == person_id:
                # 아직 확정하지 않은 얼굴 가림은 장면 설명으로도 대화에 넘기지 않는다
                unconfirmed = latest_judgment["action"] == "cover_face" and action != "cover_face"
                scene = {"person_id": person_id, "event": "" if unconfirmed else scene_event(judgments)}
                if action in SCENE_ACTIONS and latest_judgment["action"] == action:
                    scene["action"] = action
                if self.face_label == "경멸":   # Person.face_emotion에 없는 값이라 장면 설명으로 보낸다
                    scene["expression"] = "contempt"
        self.scene_context.publish(String(data=json.dumps(scene, ensure_ascii=False)))

        summary = tuple((p.person_id, p.face_emotion, p.action) for p in message.people)
        if summary != self.last_summary:
            text = ", ".join(f"{pid} / {emo} / {act}" for pid, emo, act in summary) or "사람 없음"
            self.get_logger().info(f"사람 인식 · {text} · 표정 모델 {self.baseline.state}")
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
