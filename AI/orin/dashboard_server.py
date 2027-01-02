"""인터넷 없이 동작하는 감정 돌봄 로봇 로컬 웹 대시보드."""
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import hmac
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import tempfile
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "dashboard"
USER_ID = re.compile(r"[A-Za-z0-9_-]+")
ADMIN_PIN = re.compile(r"[0-9]{6,12}")
LOCAL_DASHBOARD_HOST = re.compile(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?")


def _pin_digest(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, 600_000)


def _number(value):
    try:
        number = float(value)
        return number if number == number else None
    except (TypeError, ValueError):
        return None


class DashboardState:
    def __init__(self):
        self.lock = threading.RLock()
        self.frame_ready = threading.Condition(self.lock)
        self.frame = None
        self.frame_number = 0
        self.memory_reader = None
        self.face_emotion_candidate = None
        self.face_emotion_pending_since = None
        self.admin_pin = os.environ.get("DASHBOARD_ADMIN_PIN", "")
        self.admin_pin_path = Path.home() / ".config" / "care-robot" / "dashboard-admin-pin"
        self.admin_pin_hash = None
        self.admin_pin_file_error = False
        try:
            salt_text, digest_text = self.admin_pin_path.read_text(encoding="ascii").strip().split(":")
            salt, digest = bytes.fromhex(salt_text), bytes.fromhex(digest_text)
            if len(salt) != 16 or len(digest) != 32:
                raise ValueError("잘못된 PIN 파일")
            self.admin_pin_hash = (salt, digest)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.admin_pin_file_error = True
            print("[대시보드] 관리자 PIN 설정 파일을 읽을 수 없습니다.")
        self.admin_handlers = {}
        self.emotion_history = deque(maxlen=600)  # 약 10분(1초 간격), 메모리에만 보관
        self.data = {
            "updated_at": time.time(),
            "identity_state": "확인 전",
            "user_id": None,
            "user_name": None,
            "similarity": None,
            "emotion_state": "확인 전",
            "valence": None,
            "base": None,
            "avg": None,
            "delta": None,
            "present": None,
            "vlm_emotion": "unknown",
            "face_emotion": "판단 중",
            "action": "none",
            "scene": "",
            "mic_status": "준비 중",
            "user_text": "",
            "ai_text": "",
            "fall_status": "",
            "conversation_enabled": True,
            "admin_available": bool(self.admin_pin or self.admin_pin_hash),
            "registration": {"active": False, "progress": 0, "total": 0, "message": ""},
            "services": {"gemma": False, "typecast": False},
            "pose": {
                "available": False,
                "state": "DISABLED",
                "state_seconds": 0.0,
                "people": 0,
                "fps": 0.0,
                "inference_ms": 0.0,
                "box_ratio": None,
                "torso_angle": None,
                "center_y": None,
                "wide": False,
                "tilted": False,
                "low": False,
                "center_drop": 0.0,
                "drop_speed": 0.0,
                "angle_change": 0.0,
                "ratio_change": 0.0,
                "rapid_motion": False,
                "recent_rapid": False,
                "error": "",
            },
        }

    def update_frame(self, jpeg):
        with self.frame_ready:
            self.frame = jpeg
            self.frame_number += 1
            self.frame_ready.notify_all()

    def update_face_emotion(self, emotion):
        """Set the dashboard label already confirmed by the ROS 2 face tracker."""
        with self.lock:
            self.data["face_emotion"] = emotion or "얼굴 안 보임"

    def _update_face_emotion(self, emotion, *, present):
        current = self.data["face_emotion"]
        if not present:
            self.data["face_emotion"] = "얼굴 안 보임"
            self.face_emotion_pending_since = None
        elif emotion:
            confirmed = current in ("판단 중", "얼굴 안 보임") or emotion == self.face_emotion_candidate
            if not confirmed and emotion != current:
                now = time.monotonic()
                if self.face_emotion_pending_since is None:
                    self.face_emotion_pending_since = now
                confirmed = now - self.face_emotion_pending_since >= 2.0
            if confirmed:
                self.data["face_emotion"] = emotion
                self.face_emotion_pending_since = None
        self.face_emotion_candidate = emotion

    def update_face(self, identity, face, *, update_emotion=True):
        with self.lock:
            if identity is None:
                identity_state = "사용자 확인 중"
                user_id = user_name = similarity = None
            elif identity.get("matched"):
                identity_state = "등록 사용자"
                user_id = identity.get("user_id")
                user_name = identity.get("name")
                similarity = _number(identity.get("score"))
            else:
                identity_state = "미등록 사용자/불확실"
                user_id = user_name = None
                similarity = _number(identity.get("score"))

            face = face or {}
            if update_emotion:
                self._update_face_emotion(face.get("emotion"), present=bool(face))

            values = {
                "identity_state": identity_state,
                "user_id": user_id,
                "user_name": user_name,
                "similarity": similarity,
                "emotion_state": face.get("state", "얼굴 안 보임"),
                "valence": _number(face.get("valence")),
                "base": _number(face.get("base")),
                "avg": _number(face.get("avg")),
                "delta": _number(face.get("delta")),
                "updated_at": time.time(),
            }
            self.data.update(values)
            if values["valence"] is not None:
                self.emotion_history.append({
                    "t": values["updated_at"],
                    "user_id": user_id,
                    "valence": values["valence"],
                    "avg": values["avg"],
                    "delta": values["delta"],
                })

    def update_observation(self, observation):
        if not observation:
            return
        with self.lock:
            self.data.update({
                "present": observation.get("person"),
                "vlm_emotion": observation.get("emotion", "unknown"),
                "action": observation.get("action", "none"),
                "scene": observation.get("event", ""),
                "updated_at": time.time(),
            })

    def update_pose(self, values):
        if not values:
            return
        with self.lock:
            pose = dict(self.data["pose"])
            pose.update(values)
            self.data["pose"] = pose
            self.data["updated_at"] = time.time()

    def update_fall_status(self, status):
        with self.lock:
            self.data["fall_status"] = status

    def update_dialogue(self, user_text=None, ai_text=None):
        with self.lock:
            if user_text is not None:
                self.data["user_text"] = user_text
            if ai_text is not None:
                self.data["ai_text"] = ai_text
            self.data["updated_at"] = time.time()

    def update_mic(self, status):
        with self.lock:
            self.data["mic_status"] = status
            self.data["updated_at"] = time.time()

    def update_services(self, **services):
        with self.lock:
            self.data["services"].update({k: bool(v) for k, v in services.items()})

    def update_registration(self, **values):
        with self.lock:
            self.data["registration"].update(values)
            self.data["updated_at"] = time.time()

    def setup_admin_pin(self, pin):
        if not isinstance(pin, str) or not ADMIN_PIN.fullmatch(pin):
            raise ValueError("관리자 PIN은 숫자 6~12자리로 입력해 주세요.")
        salt = secrets.token_bytes(16)
        digest = _pin_digest(pin, salt)
        path = self.admin_pin_path
        with self.lock:
            if self.data["admin_available"] or self.admin_pin_file_error:
                raise PermissionError("관리자 PIN이 이미 설정되어 있거나 설정 파일을 읽을 수 없습니다.")
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temporary = tempfile.NamedTemporaryFile(
                mode="w", encoding="ascii", dir=path.parent, delete=False
            )
            try:
                with temporary as stream:
                    stream.write(f"{salt.hex()}:{digest.hex()}\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                # 완성된 파일을 기존 설정과 충돌 없이 저장한다.
                os.link(temporary.name, path)
            except FileExistsError:
                raise PermissionError("관리자 PIN이 이미 설정되어 있습니다.") from None
            except OSError:
                raise RuntimeError("관리자 PIN 설정 파일을 저장할 수 없습니다.") from None
            finally:
                Path(temporary.name).unlink(missing_ok=True)
            self.admin_pin_hash = (salt, digest)
            self.data["admin_available"] = True

    def admin_action(self, action, payload):
        pin = payload.get("pin", "")
        if not isinstance(pin, str):
            raise PermissionError("관리자 PIN을 입력해 주세요.")
        if self.admin_pin_hash:
            salt, digest = self.admin_pin_hash
            matches = bool(ADMIN_PIN.fullmatch(pin)) and hmac.compare_digest(_pin_digest(pin, salt), digest)
        elif self.admin_pin:
            matches = hmac.compare_digest(pin.encode("utf-8"), self.admin_pin.encode("utf-8"))
        else:
            raise PermissionError("관리자 PIN을 먼저 설정해 주세요.")
        if not matches:
            raise PermissionError("관리자 PIN이 올바르지 않음")
        if action == "read_memory":
            return self.memory(payload.get("user_id")) or "저장된 기억 없음"
        if action == "conversation":
            enabled = payload.get("enabled")
            if not isinstance(enabled, bool):
                raise ValueError("대화 상태는 true 또는 false여야 합니다.")
            self.set_conversation_enabled(enabled)
            return {"conversation_enabled": enabled}
        handler = self.admin_handlers.get(action)
        if not handler:
            raise ValueError("지원하지 않는 관리자 기능")
        return handler(payload)

    def set_conversation_enabled(self, enabled):
        with self.lock:
            self.data["conversation_enabled"] = bool(enabled)

    def conversation_enabled(self):
        with self.lock:
            return self.data["conversation_enabled"]

    def snapshot(self):
        with self.lock:
            result = dict(self.data)
            result["services"] = dict(self.data["services"])
            result["pose"] = dict(self.data["pose"])
            result["emotion_history"] = list(self.emotion_history)
            return result

    def memory(self, user_id):
        if not self.memory_reader or not isinstance(user_id, str) or not USER_ID.fullmatch(user_id):
            return None
        return self.memory_reader(user_id)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):     # 탭을 닫아서 끊긴 것은 오류가 아니다
            super().handle_error(request, client_address)


def _handler_for(state):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True   # 머리말과 본문을 따로 보낼 때 본문이 최대 40ms씩 늦지 않게

        def log_message(self, *_):
            return

        def _json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _local_dashboard(self):
            host = self.headers.get("Host", "").lower()
            return self.client_address[0] == "127.0.0.1" and bool(LOCAL_DASHBOARD_HOST.fullmatch(host))

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/api/state":
                data = state.snapshot()
                data["video_available"] = self._local_dashboard()
                data["admin_setup_available"] = (
                    self._local_dashboard() and not data["admin_available"] and not state.admin_pin_file_error
                )
                return self._json(data)
            if parsed.path == "/api/memory":
                return self.send_error(403)
            if parsed.path in ("/frame.jpg", "/stream.mjpg") and not self._local_dashboard():
                return self.send_error(403)
            if parsed.path == "/frame.jpg":
                return self._frame(parse_qs(parsed.query).get("after", ["0"])[0])
            if parsed.path == "/stream.mjpg":
                return self._stream()
            path = "index.html" if parsed.path == "/" else parsed.path.lstrip("/")
            file_path = (STATIC_DIR / path).resolve()
            try:
                file_path.relative_to(STATIC_DIR.resolve())
            except ValueError:
                return self.send_error(403)
            if not file_path.is_file():
                return self.send_error(404)
            body = file_path.read_bytes()
            content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if urlparse(self.path).path != "/api/control":
                return self.send_error(404)
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                payload = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(payload, dict):
                    raise ValueError
            except (ValueError, json.JSONDecodeError):
                return self._json({"ok": False, "error": "잘못된 요청"}, 400)
            action = payload.get("action")
            try:
                if action == "setup_admin_pin":
                    origin = "http://" + self.headers.get("Host", "").lower()
                    if (not self._local_dashboard()
                            or self.headers.get("Origin") != origin
                            or self.headers.get_content_type() != "application/json"):
                        raise PermissionError("Orin의 로컬 대시보드에서 처음 설정해 주세요.")
                    state.setup_admin_pin(payload.get("pin"))
                    return self._json({"ok": True})
                result = state.admin_action(action, payload)
                return self._json({"ok": True, "result": result})
            except PermissionError as e:
                return self._json({"ok": False, "error": str(e)}, 403)
            except (ValueError, KeyError, RuntimeError, FileExistsError) as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                return self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        def _frame(self, after):
            """가장 최신 JPEG 한 장만 반환. after를 주면 그 번호보다 새 사진이 올 때까지 최대 1초 기다린다."""
            after = int(after) if after.isdecimal() else 0
            with state.frame_ready:
                if after > state.frame_number + 30:     # 모비를 다시 켜기 전의 번호
                    after = 0
                state.frame_ready.wait_for(lambda: state.frame is not None and state.frame_number > after, timeout=1.0)
                frame = state.frame
                frame_number = state.frame_number
            if not frame:
                return self.send_error(503)   # 상태 줄에는 한글을 넣을 수 없다 (latin-1)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Content-Length", str(len(frame)))
                self.send_header("X-Frame-Number", str(frame_number))
                self.end_headers()
                self.wfile.write(frame)
            except (BrokenPipeError, ConnectionResetError):     # 그사이 탭을 닫거나 영상을 숨김
                self.close_connection = True

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            last = -1
            try:
                while True:
                    with state.frame_ready:
                        state.frame_ready.wait_for(
                            lambda: state.frame_number != last, timeout=2.0)
                        frame = state.frame
                        last = state.frame_number
                    if not frame:
                        continue
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                    self.wfile.write(f"Content-Length: {len(frame)}\r\n\r\n".encode())
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                return

    return Handler


class DashboardServer:
    def __init__(self, host="0.0.0.0", port=8090):
        self.state = DashboardState()
        self.server = _Server((host, int(port)), _handler_for(self.state))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
