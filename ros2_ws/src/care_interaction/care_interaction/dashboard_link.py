"""기존 AI 대시보드(dashboard_server.py)를 ROS 노드들과 연결한다.

대시보드 서버는 대화 노드 안에서 켜고, 화면 값은 토픽에서 받는다.
- 카메라 영상: D435 컬러 토픽 → JPEG (DASHBOARD_FPS만큼)
- 얼굴·표정·관찰: /perception/people
- 얼굴 등록: /perception/register_face 서비스 (카메라를 가진 people_tracker가 처리)
- 대화·마이크·기억·목소리 설정: 대화 노드 안에서 직접
"""

import importlib.util
from pathlib import Path
import threading
import time
import urllib.request

FACE_KO = {"happy": "기쁨", "sad": "슬픔", "angry": "화남", "surprised": "놀람", "neutral": "평온"}
REGISTER_GAP_SEC = 0.6   # people_tracker와 같은 간격 (진행률 표시용)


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


class DashboardLink:
    def __init__(self, node, rt, runtime_dir, face_dir, mouth, register_service):
        """node: 대화 노드, rt: robot_runtime 모듈, register_service: (user_id, name, samples) → future"""
        self.node, self.rt, self.mouth = node, rt, mouth
        self.face_dir = Path(face_dir)
        self.register_service = register_service
        self.names = {}
        self.identity = None          # 이름 바꾸기용 FaceIdentity (처음 쓸 때 불러옴)
        self.last_frame = 0.0
        self.frame_error = False
        self.np = self.cv2 = None

        spec = importlib.util.spec_from_file_location("dashboard_server", Path(runtime_dir) / "dashboard_server.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.server = module.DashboardServer(rt.DASHBOARD_HOST, rt.DASHBOARD_PORT)
        self.state = self.server.state
        self.state.memory_reader = lambda user_id: rt.memory_store.summary_line(user_id=user_id)
        self.state.update_services(typecast=(rt.TTS_MODE == "typecast"))
        self.state.update_mic("대기 중")
        self.state.admin_handlers.update({
            "users": lambda payload: self.users(),
            "register_face": self.start_registration,
            "rename_user": lambda payload: self.rename(payload.get("user_id", ""), payload.get("name", "")),
            "memory_items": lambda payload: rt.memory_store.memory_items(payload.get("user_id", "")),
            "delete_memory": lambda payload: rt.memory_store.trash_memory_item(
                payload.get("user_id", ""), payload.get("table", ""), payload.get("id", 0)),
            "settings": lambda payload: mouth.set_settings(
                payload.get("tempo", rt.TYPECAST_TEMPO), payload.get("volume", 80)),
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
        future = self.register_service(user_id, name, total)
        if future is None:
            raise RuntimeError("얼굴 등록 서비스(people_tracker)가 켜져 있지 않음")
        self.state.set_conversation_enabled(False)   # 기존과 같음: 등록 중에는 대화를 멈춤
        self.state.update_registration(active=True, progress=0, total=total, message="정면을 바라봐 주세요")
        threading.Thread(target=self.follow_registration, args=(future, total), daemon=True).start()
        return {"started": True, "user_id": user_id, "name": name}

    def follow_registration(self, future, total):
        started = time.monotonic()
        while not future.done():
            progress = min(total - 1, int((time.monotonic() - started) / REGISTER_GAP_SEC))
            self.state.update_registration(progress=progress, total=total,
                                           message=registration_message(progress, total))
            time.sleep(0.3)
        try:
            result = future.result()
            success, message = result.success, result.message
        except Exception as error:
            success, message = False, f"등록 실패: {type(error).__name__}: {error}"
        self.state.update_registration(active=False, progress=total if success else 0, total=total, message=message)
        self.users()

    def watch_services(self):
        rt = self.rt
        qwen = rt.VLM_URL.split("/v1/")[0] + "/health"
        kanana = rt.SLM_URL.split("/v1/")[0] + "/health"
        while True:
            self.state.update_services(qwen=health(qwen), kanana=health(kanana))
            time.sleep(30)

    # ---------- 토픽 → 화면 ----------
    def update_people(self, people, baseline):
        first = people[0] if people else None
        if first is None:
            self.state.update_face(None, None)
        else:
            pid = first["person_id"]
            matched = pid != "unknown"
            identity = {"matched": matched, "user_id": pid if matched else None,
                        "name": self.names.get(pid, pid) if matched else None, "score": first["id_confidence"]}
            face = {"emotion": FACE_KO.get(first["face_emotion"]), "state": baseline.state,
                    "valence": first["valence"], "base": baseline.base, "avg": baseline.avg, "delta": baseline.delta}
            self.state.update_face(identity, face)
        self.state.update_observation({
            "person": len(people),
            "emotion": first["face_emotion"] if first else "unknown",
            "action": first["action"] if first else "none",
            "event": "",
        })

    def update_frame(self, image):
        """sensor_msgs/Image → JPEG. DASHBOARD_FPS보다 자주 오면 건너뜀."""
        now = time.monotonic()
        if now - self.last_frame < 1.0 / self.rt.DASHBOARD_FPS:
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
            ok, buffer = self.cv2.imencode(".jpg", frame)
            if ok:
                self.state.update_frame(buffer.tobytes())
        except Exception as error:
            if not self.frame_error:
                self.node.get_logger().warning(f"대시보드 영상 오류 · {error}")
                self.frame_error = True

    def stop(self):
        self.server.stop()
