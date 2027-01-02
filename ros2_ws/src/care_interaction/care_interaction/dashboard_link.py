"""기존 AI 대시보드(dashboard_server.py)를 ROS 노드들과 연결한다.

대시보드 서버는 대화 노드 안에서 켜고, 화면 값은 토픽에서 받는다.
- 카메라 영상: D435 컬러 토픽 → JPEG (VIDEO_FPS만큼)
- 얼굴 ID·관찰: /perception/people
- 현재 표정 표시: /perception/face_display
- 얼굴 등록: /perception/register_face 액션 (카메라를 가진 people_tracker가 처리, 피드백으로 진행률)
- 대화·마이크·기억·목소리 설정: 대화 노드 안에서 직접
"""

import importlib.util
from pathlib import Path
import threading
import time
import urllib.request

from std_msgs.msg import String

FACE_DISPLAY_TIMEOUT_S = 3.0
# RegisterFace.Result.reason → 대시보드 안내 (message가 비어 있을 때)
REASON_KO = {
    "ok": "등록 완료",
    "duplicate_id": "이미 등록된 ID예요",
    "invalid_input": "ID는 영문·숫자·_·-, 이름은 1~30자로 입력해 주세요",
    "no_face": "얼굴이 충분히 보이지 않았어요. 화면 중앙에서 다시 시도해 주세요",
    "busy": "다른 얼굴 등록이 진행 중이에요",
    "canceled": "등록을 취소했어요",
    "save_failed": "얼굴 정보를 저장하지 못했어요",
}


def list_profiles(face_dir):
    """등록된 얼굴 목록 [{"user_id", "name"}]. 모델을 불러오지 않고 특징값 파일만 읽는다."""
    import numpy as np

    face_dir = Path(face_dir)
    paths = []
    if (face_dir / "face_identity.npz").exists():
        paths.append((face_dir / "face_identity.npz", "user_001"))
    paths += [(path, path.stem) for path in sorted((face_dir / "face_profiles").glob("*.npz"))]
    users = {}
    for path, default_id in paths:
        try:
            with np.load(path, allow_pickle=False) as data:
                user_id = str(data["user_id"].item()) if "user_id" in data.files else default_id
                users[user_id] = {"user_id": user_id, "name": str(data["name"].item())}
        except (OSError, KeyError, ValueError):
            continue
    return list(users.values())


def registration_message(progress, total):
    """기존 대시보드와 같은 안내 (정면 → 약간 왼쪽 → 약간 오른쪽)."""
    third = max(1, total // 3)
    pose = "정면" if progress < third else ("약간 왼쪽" if progress < third * 2 else "약간 오른쪽")
    return f"{pose}을 봐 주세요"


def health(url, timeout=1.5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as reply:
            return reply.status == 200
    except Exception:
        return False

VIDEO_FPS = 15       # 카메라와 같은 속도
VIDEO_QUALITY = 70   # 기본값 95보다 사진 한 장이 절반 이하라 Wi-Fi와 SSH 터널에서 덜 끊김

PHOTO_MAX_AGE = 2.0


class DashboardLink:
    def __init__(self, node, rt, runtime_dir, face_dir, mouth, register_service, vlm_url=""):
        """node: 대화 노드, rt: robot_runtime 모듈
        vlm_url: people_tracker가 쓰는 장면 판단 주소 (비우면 rt.VLM_URL)
        register_service: (user_id, name, samples, on_feedback) → 목표 전송 future (액션 서버가 없으면 None)"""
        self.node, self.rt, self.mouth = node, rt, mouth
        self.face_dir = Path(face_dir)
        self.register_service = register_service
        self.vlm_url = vlm_url or rt.VLM_URL
        self.names = {}
        self.identity = None          # 이름 바꾸기용 FaceIdentity (처음 쓸 때 불러옴)
        self.last_frame = 0.0
        self.photo = (0.0, None)      # (받은 시각, JPEG) "이거 무슨 색이야?"에 보여 줄 가장 최근 사진
        rt.PHOTO = self.latest_photo
        rt.USER_NAME = lambda user_id: self.names.get(user_id)      # 등록하거나 이름을 바꾸면 바로 반영된다
        self.frame_error = False
        self.np = self.cv2 = None

        spec = importlib.util.spec_from_file_location("dashboard_server", Path(runtime_dir) / "dashboard_server.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.server = module.DashboardServer(rt.DASHBOARD_HOST, rt.DASHBOARD_PORT)
        self.state = self.server.state
        self.face_display_at = time.monotonic()
        self.face_display_sub = node.create_subscription(
            String, "/perception/face_display", self.on_face_display, 1
        )
        self.face_display_timer = node.create_timer(0.5, self.expire_face_display)
        self.state.memory_reader = lambda user_id: rt.memory_store.summary_line(user_id=user_id)
        self.state.update_services(voice=False)
        self.state.update_mic("대기 중")
        self.state.admin_handlers.update({
            "users": lambda payload: self.users(),
            "register_face": self.start_registration,
            "rename_user": lambda payload: self.rename(payload.get("user_id", ""), payload.get("name", "")),
            "memory_items": lambda payload: rt.memory_store.memory_items(payload.get("user_id", "")),
            "delete_memory": lambda payload: rt.memory_store.trash_memory_item(
                payload.get("user_id", ""), payload.get("table", ""), payload.get("id", 0)),
            "settings": lambda payload: mouth.set_settings(
                payload.get("tempo", rt.TTS_TEMPO), payload.get("volume", 80)),
        })
        self.users()
        self.server.start()
        threading.Thread(target=self.watch_services, daemon=True).start()

    # ---------- 관리 기능 ----------
    def users(self):
        users = list_profiles(self.face_dir)
        self.names = {user["user_id"]: user["name"] for user in users}
        return users

    def rename(self, user_id, name):
        if self.identity is None:
            spec = importlib.util.spec_from_file_location("face_identity", self.face_dir / "face_identity.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.identity = module.FaceIdentity()
        self.identity.load_profiles()
        result = self.identity.rename_profile(str(user_id), str(name))
        self.users()
        return result

    def start_registration(self, payload):
        user_id = str(payload.get("user_id", "")).strip()
        name = str(payload.get("name", "")).strip()
        total = max(5, min(30, int(payload.get("samples", 15) or 15)))
        if any(user["user_id"] == user_id for user in self.users()):
            raise FileExistsError(f"이미 등록된 ID: {user_id}")
        future = self.register_service(user_id, name, total, self.on_feedback)
        if future is None:
            raise RuntimeError("얼굴 등록 기능(people_tracker)이 켜져 있지 않음")
        self.state.set_conversation_enabled(False)   # 기존과 같음: 등록 중에는 대화를 멈춤
        self.state.update_registration(active=True, progress=0, total=total, message="정면을 바라봐 주세요")
        threading.Thread(target=self.follow_registration, args=(future, total), daemon=True).start()
        return {"started": True, "user_id": user_id, "name": name}

    def on_feedback(self, feedback):
        """people_tracker가 보내는 실제 진행률 (모은 장수 / 목표 장수)."""
        message = (registration_message(feedback.collected, feedback.target) if feedback.face_visible
                   else "얼굴을 화면 중앙에 보여 주세요")
        self.state.update_registration(progress=feedback.collected, total=feedback.target, message=message)

    @staticmethod
    def wait(future, timeout):
        deadline = time.monotonic() + timeout
        while not future.done():
            if time.monotonic() > deadline:
                raise TimeoutError("응답 없음")
            time.sleep(0.1)
        return future.result()

    def follow_registration(self, send_future, total):
        try:
            goal_handle = self.wait(send_future, 10)
            if not goal_handle.accepted:
                raise RuntimeError("등록 요청이 거절됨")
            result = self.wait(goal_handle.get_result_async(), total * 0.6 + 60).result
            success, reason = result.success, result.reason
            message = result.message or REASON_KO.get(reason, reason)
        except Exception as error:
            success, reason, message = False, "error", f"등록 실패: {type(error).__name__}: {error}"
        self.state.update_registration(active=False, progress=total if success else 0, total=total,
                                       message=message, reason=reason)
        self.users()

    def watch_services(self):
        # 장면 판단과 대화가 같은 Gemma 서버면 한 번만 확인. 주소를 따로 바꿨으면 둘 다 살아 있어야 정상
        urls = {url.split("/v1/")[0] + "/health" for url in (self.vlm_url, self.rt.SLM_URL)}
        while True:
            voice = getattr(self.mouth, "voice", None)
            self.state.update_services(gemma=all(health(url) for url in urls), voice=bool(voice and voice.ready))
            time.sleep(30)

    # ---------- 토픽 → 화면 ----------
    def on_face_display(self, message):
        self.face_display_at = time.monotonic()
        label = "화남" if message.data == "분노" else message.data
        self.state.update_face_emotion(label or None)

    def expire_face_display(self):
        if self.face_display_at and time.monotonic() - self.face_display_at >= FACE_DISPLAY_TIMEOUT_S:
            self.face_display_at = 0.0
            self.state.update_face_emotion(None)

    def update_people(self, people, baseline):
        first = people[0] if people else None
        if first is None:
            self.state.update_face(None, None, update_emotion=False)
        else:
            pid = first["person_id"]
            matched = pid != "unknown"
            identity = {"matched": matched, "user_id": pid if matched else None,
                        "name": self.names.get(pid, pid) if matched else None, "score": first["id_confidence"]}
            face = {"state": baseline.state,
                    "valence": first["valence"], "base": baseline.base, "avg": baseline.avg, "delta": baseline.delta}
            self.state.update_face(identity, face, update_emotion=False)
        self.state.update_observation({
            "person": len(people),
            "emotion": first["face_emotion"] if first else "unknown",
            "action": first["action"] if first else "none",
            "event": "",
        })

    def update_frame(self, image):
        """sensor_msgs/Image → JPEG. VIDEO_FPS보다 자주 오면 건너뜀."""
        now = time.monotonic()
        if now - self.last_frame < 0.8 / VIDEO_FPS:   # 카메라 간격이 조금 흔들려도 한 장씩 빠지지 않게
            return
        self.last_frame = now
        try:
            if self.cv2 is None:
                import cv2
                import numpy as np
                self.cv2, self.np = cv2, np
            if image.encoding not in ("rgb8", "bgr8"):
                raise ValueError(f"지원하지 않는 컬러 인코딩: {image.encoding}")
            np = self.np
            pixels = np.ndarray((image.height, image.width, 3), dtype=np.uint8, buffer=image.data,
                                strides=(image.step, 3, 1))
            frame = np.ascontiguousarray(pixels if image.encoding == "bgr8" else pixels[:, :, ::-1])
            ok, buffer = self.cv2.imencode(".jpg", frame, [self.cv2.IMWRITE_JPEG_QUALITY, VIDEO_QUALITY])
            if ok:
                jpeg = buffer.tobytes()
                self.photo = (now, jpeg)
                self.state.update_frame(jpeg)
        except Exception as error:
            if not self.frame_error:
                self.node.get_logger().warning(f"대시보드 영상 오류 · {error}")
                self.frame_error = True

    def latest_photo(self):
        """방금 찍은 사진. 카메라가 PHOTO_MAX_AGE초 넘게 멈춰 있으면 None (예전 장면을 지금처럼 말하지 않게)"""
        taken, jpeg = self.photo
        return jpeg if jpeg and time.monotonic() - taken <= PHOTO_MAX_AGE else None

    def stop(self):
        self.server.stop()
