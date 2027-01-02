"""ROS 없이 시험할 수 있는 /perception/people 계산 함수 모음.

판단 규칙은 voice_vision_chat_moonshine.py(11/18~11/19 결정)와 같다.
- face_emotion: 장면 판단 모델(Gemma 4 E4B, 예전 Qwen) 표정 5회 다수결이 주 판단.
  표정 모델(HSEmotion)은 평소 대비 상태로 확인만 한다.
- 장면 판단 모델이 판단하지 못하면 unknown (12/02 결정: 표정 모델 혼자서는 단정하지 않음)
- action: 장면 판단 모델의 동작, 사람이 보인 최근 3회 다수결
"""

from collections import Counter, deque
from statistics import fmean, median
import http.client
import json
import math
import select
import socket
import threading
import time
import urllib.parse

# 저장해 둘 장면 판단 개수. 모든 사람이 같이 쓰므로 VOTE_FRAMES보다 크게 두어,
# 얼굴 인식이 끊겼다 이어져도 한 사람의 판단이 VOTE_MIN_FRAMES개 남게 한다
JUDGMENT_KEEP = 10
COVER_MIN_RUN = 3        # cover_face는 연속 이 개수만큼 나와야 인정
COVER_END_SEC = 1.0      # 얼굴이 이 시간(초) 넘게 계속 보이면 얼굴 가림이 끝난 것으로 봄

# ----- voice_vision_chat_moonshine.py와 같은 값 -----
VOTE_FRAMES = 5          # 사람 유무·감정에 쓰는 최근 판단 개수
ACTION_VOTE_FRAMES = 3   # 짧은 행동은 최근 3회만 따로 다수결
VOTE_MIN_FRAMES = 3      # 시작 직후 최소 3회는 본 다음 상태를 확정
FER_EVERY_SEC = 1.0      # 표정 점수를 평소 기준에 넣는 주기(초)
FER_BASE_SEC = 600       # 평소 기준값 = 최근 10분 긍정·부정의 중앙값
FER_MIN_BASE = 15        # 기준값을 낼 최소 기록 수 (약 15초)
FER_AVG_SEC = 10         # 지금 값 = 최근 10초 평균
FER_UP = 0.25            # 평소보다 이만큼 높으면 "밝아짐"
FER_DOWN = -0.15         # 평소보다 이만큼 낮은 상태가
FER_DOWN_HOLD = 20       #   이 시간(초) 넘게 이어지면 "가라앉음"
FER_STRICT = True        # 표정 모델이 판단 못 할 때도 Gemma 혼자 본 슬픔·화남을 안 믿음
FACE_ID_VOTE_FRAMES = 7  # 얼굴 ID는 최근 7회 결과를 모아서 판단
FACE_ID_MIN_VOTES = 5    # 같은 ID가 5표 이상일 때만 최종 확정
FACE_ID_NO_FACE_CLEAR = 5  # 얼굴 없음이 5회 연속이면 확정 ID 해제
REGISTER_GAP_SEC = 0.6   # 얼굴 등록: 장과 장 사이 간격
FACE_DISPLAY_WINDOW_S = 0.7
FACE_DISPLAY_HOLD_S = 1.0
FACE_DISPLAY_NORMAL_GRACE_S = 0.5
FACE_DISPLAY_MIN_SCORE = 0.60

# 공용 Person.action 값과 모비 내부에서만 사용하는 세부 동작.
EMOTIONS = ["happy", "sad", "angry", "surprised", "neutral", "unknown"]
ACTIONS = ["smile", "cover_face", "hug", "clap", "none", "other"]
SCENE_ACTIONS = ("wave", "sleepy", "head_down")
WAVE_MAX_AGE_S = 10.0    # 손 흔들기는 금방 끝난다. 이보다 오래된 사진의 손 흔들기는 지금 하는 것으로 보내지 않는다
SCENE_EVENT_MAX_CHARS = 240
# 답이 길수록 느리고, 그동안 새 동작을 확인하지 못한다. 평소에는 동작만 짧게 묻고(JUDGE_PROMPT)
# 나머지는 한 번에 하나씩 덧붙여 묻는다(ASKS)
JUDGE_PROMPT = "\n".join([
    "사진을 보고 JSON으로만 답해. 다른 말은 쓰지 마.",
    "- person: 사진 속 사람 수 (숫자)",
    f"- emotion: {', '.join(EMOTIONS)} 중 하나",
    f"- action: {', '.join((*ACTIONS, *SCENE_ACTIONS))} 중 하나",
    "  wave는 손을 흔드는 모습, sleepy는 졸려 보이는 모습, head_down은 고개를 숙인 모습.",
])
ROOMS = ("living", "kitchen", "bedroom", "bathroom", "entrance", "unknown")
FALLS = ("none", "resting_lying", "suspected_fall")
POSTURES = ("standing", "sitting", "lying", "unknown")
OUTFIT_KEYS = ("top_color", "top_type", "bottom_color")
SCENE_KEEP = 3           # 장면 값은 최근 이 개수의 가운데 값(숫자)·다수결(낱말)로 보냄
# 이름: (덧붙이는 질문, 답의 최대 토큰, 다시 묻는 간격(초))
ASKS = {
    "event": (["- event: one sentence describing what is visible in the photo (English)"], 120, 5.0),
    "scene": ([
        f"- room: {', '.join(ROOMS)} 중 하나. 확실하지 않으면 unknown",
        f"- posture: {', '.join(POSTURES)} 중 하나",
        f"- fall: {', '.join(FALLS)} 중 하나",
        "  resting_lying은 침대·소파·이불에서 쉬는 모습, suspected_fall은 맨바닥에 쓰러진 모습. 누워 있지 않으면 none.",
        "- to_robot: 카메라 쪽 사람의 태도. 1(부르거나 손짓함), 0(관심 없음), -1(밀어내거나 싫어함) 사이 숫자",
        "- tone: 장면 분위기. 1(밝고 편안함), 0(평범함), -1(다투거나 위급함) 사이 숫자",
        "- rapport: 사람이 둘 이상일 때 서로의 사이. 1(친함), 0(모름, 한 명), -1(다툼) 사이 숫자",
        "- hazard: 바닥의 물기, 걸려 넘어질 물건, 불 같은 위험. 0(없음)부터 1(매우 위험) 사이 숫자",
    ], 160, 5.0),
    "outfit": (["- top_color, top_type, bottom_color: 옷 색과 종류를 영어 한 단어로. 안 보이면 unknown"], 100, 60.0),
}


def ask_prompt(ask=None):
    return "\n".join([JUDGE_PROMPT, *(ASKS[ask][0] if ask else ())])


def clip_valence(value):
    """표정 점수를 -1~+1로 자른다. 계산 못 했으면 0 (Person.msg 약속)."""
    if value is None:
        return 0.0
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value):
        return 0.0
    return max(-1.0, min(1.0, value))


def id_confidence(score):
    """SFace 코사인 유사도(-1~1) → 0~1. 없으면 0."""
    if score is None or not math.isfinite(score):
        return 0.0
    return max(0.0, min(1.0, float(score)))


def face_center_depth(depth_image, box, depth_scale, window=5):
    """얼굴 상자 중심 주변 window×window 픽셀의 Depth 중앙값(m). 유효 값이 없으면 None."""
    import numpy as np

    height, width = depth_image.shape[:2]
    x, y, w, h = (float(v) for v in box[:4])
    cx, cy = int(round(x + w / 2)), int(round(y + h / 2))
    if not (0 <= cx < width and 0 <= cy < height):
        return None
    half = window // 2
    patch = depth_image[max(0, cy - half):cy + half + 1, max(0, cx - half):cx + half + 1]
    values = patch.astype(np.float64).ravel() * depth_scale
    values = values[np.isfinite(values) & (values > 0)]
    if values.size == 0:
        return None
    return float(np.median(values))


def deproject(u, v, depth_m, fx, fy, cx, cy):
    """픽셀(u, v)과 깊이(m) → 카메라 광학 좌표 (x 오른쪽, y 아래, z 앞), 단위 m."""
    return ((u - cx) * depth_m / fx, (v - cy) * depth_m / fy, depth_m)


def parse_judge(text, ask=None):
    """장면 판단 JSON에서 사람 수, 표정, 동작 및 장면 설명을 읽는다. 덧붙여 물은 값(ASKS)은 그 이름으로 담는다."""
    try:
        data = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return None
    if isinstance(data, dict) and len(data) == 1 and isinstance(next(iter(data.values())), dict):
        data = next(iter(data.values()))
    if not isinstance(data, dict):
        return None
    try:
        person = int(data.get("person", 0))
    except (TypeError, ValueError):
        person = 0
    emotion = str(data.get("emotion", "unknown")).strip().lower()
    action = str(data.get("action", "none")).strip().lower()
    event = data.get("event", "")
    event = " ".join(event.split())[:SCENE_EVENT_MAX_CHARS] if isinstance(event, str) else ""
    if person == 0:
        emotion, action = "unknown", "none"
    result = {
        "person": person,
        "emotion": emotion if emotion in EMOTIONS else "unknown",
        "action": action if action in ACTIONS or action in SCENE_ACTIONS else "other",
        "event": event,
    }
    if ask == "scene":
        result["scene"] = {"action": result["action"], **parse_scene(data, person)}
    elif ask == "outfit":
        result["outfit"] = {key: str(data.get(key) or "unknown").strip().lower()[:20]
                            for key in OUTFIT_KEYS} if person == 1 else {}
    return result


def parse_scene(data, person):
    """장면 값. 빠지거나 잘못된 값은 "모름"(0, unknown, none)으로 둔다."""
    def number(key, low):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return 0.0
        return max(low, min(1.0, float(value)))

    def word(key, allowed, default):
        value = str(data.get(key, default)).strip().lower()
        return value if value in allowed else default

    return {
        "room": word("room", ROOMS, "unknown"),
        "hazard": number("hazard", 0.0),
        "posture": word("posture", POSTURES, "unknown") if person == 1 else "unknown",
        "fall": word("fall", FALLS, "none") if person else "none",
        "to_robot": number("to_robot", -1.0) if person == 1 else 0.0,   # 여럿이면 누구의 태도인지 알 수 없음
        "tone": number("tone", -1.0) if person else 0.0,
        "rapport": number("rapport", -1.0) if person > 1 else 0.0,
    }


def is_settled(stable, judgments):
    """가장 최근 판단이 확정된 동작과 같은지. 다르거나 아직 확정 전이면 다음 판단을 쉬지 않고 바로 보낸다."""
    return stable is not None and bool(judgments) and stable["action"] == judgments[-1]["action"]


SLOW_JUDGE_S = 1.0       # 장면 판단 한 번이 이보다 오래 걸리면 느린 모델(Orin)로 보고 쉬엄쉬엄 본다
SAME_POSE_IOU = 0.6      # 몸 상자가 이만큼 겹치면 같은 자세로 본다


def calm_rest(judgments, took, max_age_s):
    """한 분이 한참 그대로 계실 때 다음 장면 판단까지 쉬는 시간(초). 쉬지 말아야 하면 0.

    Orin 모델은 대화와 장면을 혼자 맡으므로 쉴 틈을 준다. 판단은 max_age_s까지만 쓰므로, 쉬어도 다수결에 필요한
    VOTE_MIN_FRAMES개가 그 안에 모이게 한다.
    """
    last = list(judgments)[-VOTE_MIN_FRAMES:]
    if took < SLOW_JUDGE_S or len(last) < VOTE_MIN_FRAMES:
        return 0.0
    if len({(j["person"], j["action"], j["emotion"]) for j in last}) > 1:
        return 0.0
    if last[0]["person"] != 1 or last[0]["action"] != "none" or last[0]["emotion"] in ("sad", "angry"):
        return 0.0
    return max(0.0, min(took, 0.8 * max_age_s / VOTE_MIN_FRAMES - took))


def pose_changed(before, after):
    """몸 상자 (x1, y1, x2, y2)가 눈에 띄게 달라졌는지. 안 보이다가 보이거나 그 반대도 달라진 것이다."""
    if before is None or after is None:
        return before is not after
    width = min(before[2], after[2]) - max(before[0], after[0])
    height = min(before[3], after[3]) - max(before[1], after[1])
    both = max(0.0, width) * max(0.0, height)
    areas = sum((box[2] - box[0]) * (box[3] - box[1]) for box in (before, after))
    return both < SAME_POSE_IOU * (areas - both)


def scene_event(judgments):
    """가장 최근 장면 설명. 그 뒤에 사람 수나 동작이 바뀌었으면 지난 이야기이므로 쓰지 않는다."""
    now = judgments[-1]
    for j in reversed(judgments):
        if (j["person"], j["action"]) != (now["person"], now["action"]):
            return ""
        if j["event"]:
            return j["event"]
    return ""


class OutfitMemory:
    """등록된 사람의 오늘 옷차림. 셋 중 몇 개가 같은지로 일치 정도를 낸다.

    옷차림 낱말 자체는 정책 노드에 보내지 않는다. 받는 쪽 비교는 윗옷 색이 다른 두 사람도 31%를 같은 사람으로
    봐서(2026-12-29 계산), 손님이 어르신으로 바뀔 수 있다.
    """

    def __init__(self):
        self.seen = {}

    def match(self, person_id, outfit):
        """얼굴로 알아본 사람의 옷을 기억하고 전에 본 옷과의 일치 정도(0~1)를 돌려준다. 모르는 사람은 0."""
        if person_id == "unknown" or not outfit or "unknown" in outfit.values():
            return 0.0
        before = self.seen.get(person_id, outfit)
        self.seen[person_id] = dict(outfit)
        return sum(before[key] == outfit[key] for key in OUTFIT_KEYS) / len(OUTFIT_KEYS)


def gemma_context(scenes, person_id, outfit_match=0.0, age=0.0):
    """장면 값(오래된 것 → 최근 것) → /perception/gemma_context 내용 (rl_training/README.md 7장 gemma_scene_v2).

    동작은 넣지 않는다. 다수결을 거친 동작은 /perception/people과 /perception/scene_context가 보낸다.
    age는 사진을 찍고 지금까지 지난 시간(초). 받는 쪽이 도착한 때가 아니라 찍은 때를 기준으로 오래됐는지 본다.
    """
    recent = list(scenes)[-SCENE_KEEP:]
    last = recent[-1]

    same = [d for d in recent if d["action"] == last["action"]]   # 태도와 분위기는 동작이 바뀌면 새로 센다

    def middle(key, among=recent):
        return round(float(median(d[key] for d in among)), 3)

    def common(key, default):
        value, count = Counter(d[key] for d in recent).most_common(1)[0]
        return value if count > len(recent) // 2 else default

    # 사진 한 장으로 낙상이라 하지 않는다. 두 번 이어서 그렇게 봤을 때만 "의심"으로 보낸다
    # none의 confidence는 0으로 보낸다. 받는 쪽이 상태와 상관없이 이 숫자를 낙상 정도로 읽는다
    fall = last["fall"]
    if fall == "suspected_fall" and not (len(recent) > 1 and recent[-2]["fall"] == fall):
        fall = "none"
    return {
        "schema_version": "gemma_scene_v2",
        "age_sec": round(max(0.0, age), 2),
        "person_id": person_id,
        "room_type": common("room", "unknown"),
        "posture": last["posture"],
        "fall_assessment": {"state": fall, "confidence": 0.55 if fall == "suspected_fall" else 0.0 if fall == "none" else 1.0},
        "owner_visitor_rapport": middle("rapport"),
        "person_intent_to_robot": middle("to_robot", same),
        "vlm_appearance_match": round(outfit_match, 3),
        "scene_social_tone": middle("tone", same),
        "visual_hazard_score": middle("hazard"),
    }


ORIN_GEMMA_PORT = 18099  # AI/orin/backup-model.sh와 같게


class JudgeRequest:
    """장면 판단 HTTP 요청 한 번. 다른 스레드에서 abort()로 끊을 수 있다.

    PC의 Gemma 서버는 요청을 하나씩 처리한다(-np 1). 대화 노드가 대답을 만들기 시작할 때
    이미 보낸 장면 판단을 끊으면, 서버가 그 요청을 멈추고 대화 요청을 바로 처리한다
    (llama-server는 연결이 끊기면 작업을 취소한다). 끊긴 요청은 ConnectionAbortedError를 낸다.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._sock = None
        self.aborted = False
        self.took = 0.0   # 답을 받기까지 걸린 시간(초)

    def post(self, url, body, timeout):
        """url에 body(JSON)를 POST하고 응답 JSON을 돌려준다. 200이 아니면 OSError."""
        parts = urllib.parse.urlsplit(url)
        if parts.port == ORIN_GEMMA_PORT:
            body = {**body, "id_slot": 1}     # 0번 자리는 대화가 쓴다. 사진이 끼어들면 외워 둔 앞 대화가 지워진다
        cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        conn = cls(parts.hostname, parts.port, timeout=timeout)
        try:
            conn.connect()
            with self._lock:   # 연결 전에 끊으라고 했으면 보내지 않음, 연결 뒤면 abort()가 소켓을 닫음
                if self.aborted:
                    raise ConnectionAbortedError("대화가 대답을 만드는 중이라 장면 판단을 취소함")
                self._sock = conn.sock
            path = parts.path + ("?" + parts.query if parts.query else "")
            conn.request("POST", path or "/", body=json.dumps(body).encode(),
                         headers={"Content-Type": "application/json"})
            # 답이 올 때까지 0.1초마다 abort()를 확인하며 기다린다. 다른 스레드의 shutdown()만으로는
            # 멈춘 recv가 깨지 않는 OS(Windows)가 있어서, OS와 관계없이 0.1초 안에 끊기게 한다
            deadline = time.monotonic() + timeout
            while not select.select([conn.sock], [], [], 0.1)[0]:
                if self.aborted:
                    raise ConnectionAbortedError("대화가 대답을 만드는 중이라 장면 판단을 취소함")
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"장면 판단 {timeout:g}초 안에 답 없음")
            reply = conn.getresponse()
            data = reply.read()
            if reply.status != 200:
                raise OSError(f"HTTP {reply.status}")
            return json.loads(data)
        except Exception:
            if self.aborted:
                raise ConnectionAbortedError("대화가 대답을 만드는 중이라 장면 판단을 취소함") from None
            raise
        finally:
            with self._lock:
                self._sock = None
            conn.close()

    def abort(self):
        with self._lock:
            self.aborted = True
            sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)   # 응답을 기다리며 멈춘 recv를 바로 깨움
            except OSError:
                pass


def judgments_for(judgments, person_id, now, max_age):
    """지금 보낼 사람의 판단 중 다수결에 쓸 것만 남긴다 (오래된 것 → 최근 것 순서).

    - 판단을 보낼 때 화면에 있던 사람(scene_person_id)이 person_id인 것만 쓴다.
      다른 사람을 찍은 판단이 다수결에 섞이면 A의 박수가 B의 동작으로 나간다.
      등록되지 않은 사람끼리는 모두 unknown이라 서로 구분하지 못한다.
    - 유효 시간(max_age)은 그 사람의 가장 최근 판단에만 적용한다. 판단마다 적용하면 Gemma가 느리거나
      대화로 쉴 때 3개(VOTE_MIN_FRAMES)가 모이기 전에 첫 판단이 빠져 계속 unknown/other가 된다.
      대신 다수결에는 max_age보다 오래된 판단이 섞일 수 있다.
    - 판단 사이가 max_age보다 길게 비었으면(자리 비움, Gemma 끊김) 그 앞의 판단은 쓰지 않는다.
    - 시각은 결과를 받은 때가 아니라 그 사진의 프레임을 받은 때(captured_at)로 잰다.
    """
    kept = []
    newer_at = now
    for j in reversed(judgments):
        if j.get("scene_person_id") != person_id:
            continue
        if newer_at - j["captured_at"] > max_age:
            break
        kept.append(j)
        newer_at = j["captured_at"]
    return kept[::-1]


def scene_action(action, latest, now):
    """장면 설명으로 보낼 동작. 가장 최근 판단에도 있고, 지금 하고 있다고 볼 수 있을 때만. 아니면 None"""
    if action not in SCENE_ACTIONS or latest["action"] != action:
        return None
    return None if action == "wave" and now - latest["captured_at"] > WAVE_MAX_AGE_S else action


class CoverEnd:
    """얼굴이 다시 보이면 그 전에 찍은 cover_face와 "사람 없음" 판단을 다수결에서 뺀다.

    저장 개수(JUDGMENT_KEEP)를 늘리면 끝난 얼굴 가림이 더 오래 남는다. 얼굴이 계속 보이는 것은
    가림이 끝났다는 확실한 근거이고 Gemma 판단보다 빨리(5Hz) 알 수 있다.
    빈 방을 찍은 "사람 없음"도 남겨 두면, 들어온 사람이 곧 얼굴을 가렸을 때 나간 것으로 본다.
    다른 동작은 얼굴이 보인다고 틀린 판단이 되지 않으므로 그대로 둔다.
    """

    def __init__(self):
        self.since = None                 # 얼굴이 계속 보이기 시작한 시각 (안 보이면 None)
        self.frame_at = float("-inf")
        self.ended_at = float("-inf")     # 이 시각 전에 찍은 cover_face와 "사람 없음"은 쓰지 않음

    def update(self, frame_at, face_present):
        if frame_at - self.frame_at > COVER_END_SEC:   # 중간에 영상이 끊겼으면 처음부터
            self.since = None
        self.frame_at = frame_at
        if not face_present:
            self.since = None
            return
        if self.since is None:
            self.since = frame_at
        if frame_at - self.since >= COVER_END_SEC:
            self.ended_at = self.since

    def keep(self, judgments):
        return [j for j in judgments
                if (j["action"] != "cover_face" and j["person"] > 0) or j["captured_at"] >= self.ended_at]


def stable_state(recent):
    """최근 장면 판단(최대 VOTE_FRAMES개) → 항목별 다수결. 기존 StateTracker.stable()과 같음.

    반환: None(아직 확실하지 않음) 또는 {"present", "emotion", "action"}
    """
    recent = list(recent)[-VOTE_FRAMES:]
    if len(recent) < VOTE_MIN_FRAMES:
        return None
    present_votes = [j["person"] > 0 for j in recent]
    present, present_count = Counter(present_votes).most_common(1)[0]
    if present_count < (len(present_votes) // 2 + 1):
        return None
    if not present:
        return {"present": False, "emotion": "unknown", "action": "none"}

    visible = [(j["emotion"], j["action"]) for j in recent if j["person"] > 0]
    emotion_votes = [emotion for emotion, _ in visible]
    emotion, emotion_count = Counter(emotion_votes).most_common(1)[0]
    if emotion_count < (len(emotion_votes) // 2 + 1):
        emotion = "unknown"
    action_votes = [action for _, action in visible[-ACTION_VOTE_FRAMES:]]
    action, action_count = Counter(action_votes).most_common(1)[0]
    if action_count < (len(action_votes) // 2 + 1):
        action = "none"
    return {"present": True, "emotion": emotion, "action": action}


class FaceBaseline:
    """표정 모델 valence의 평소 대비 상태. 기존 Observer.face_step()과 같은 규칙.

    상태: "얼굴 안 보임" | "기준 재는 중" | "평소" | "밝아짐" | "가라앉음"
    """

    def __init__(self):
        self.values = deque()        # (시각, valence)
        self.down_since = None
        self.last_add = float("-inf")
        self.state = "얼굴 안 보임"
        self.base = self.avg = self.delta = None   # 대시보드 표시용

    def update(self, now, face_found, valence):
        """얼굴 분석 결과 하나를 넣는다. FER_EVERY_SEC보다 자주 들어오면 기준에는 넣지 않는다."""
        if now - self.last_add < FER_EVERY_SEC:
            return self.state
        self.last_add = now
        if face_found and valence is not None and math.isfinite(valence):
            self.values.append((now, valence))
        while self.values and now - self.values[0][0] > FER_BASE_SEC:
            self.values.popleft()
        if not face_found:
            self.state = "얼굴 안 보임"
        elif len(self.values) < FER_MIN_BASE:
            self.state = "기준 재는 중"
        else:
            base = median(v for _, v in self.values)
            avg = fmean(v for t, v in self.values if now - t <= FER_AVG_SEC)
            delta = avg - base
            self.base, self.avg, self.delta = base, avg, delta
            if delta >= FER_UP:
                self.state, self.down_since = "밝아짐", None
            elif delta <= FER_DOWN:
                self.down_since = self.down_since or now
                self.state = "가라앉음" if now - self.down_since >= FER_DOWN_HOLD else "평소"
            else:
                self.state, self.down_since = "평소", None
        return self.state


CLEAR_FACE_SCORE = 0.45    # 등록된 얼굴과 이만큼 닮으면 얼굴이 그대로 보이는 것 (1/2 실측: 보일 때 0.6~0.88, 가리면 0.32 이하)
CLEAR_DETECT_SCORE = 0.88  # 등록하지 않은 분은 얼굴 찾기 점수로 본다 (보일 때 0.92~0.95, 두 손으로 가리면 0.66~0.87)
KNOWN_S = 30.0             # 이 시간 안에 아는 얼굴로 보였으면 닮은 정도만 믿는다


def face_clear(likeness, detected, known_at, now):
    """얼굴이 가려지지 않고 보이는지. 얼굴 찾기 모델은 손으로 가린 얼굴도 0.9까지 얼굴이라고 한다 (1/2)
    likeness: 등록된 얼굴과 닮은 정도(없으면 None), detected: 얼굴 찾기 점수, known_at: 아는 얼굴로 마지막으로 보인 시각"""
    if likeness is not None and likeness >= CLEAR_FACE_SCORE:
        return True
    return now - known_at > KNOWN_S and detected >= CLEAR_DETECT_SCORE


def check_cover(result, face_visible):
    """같은 사진에서 얼굴이 그대로 보였으면 cover_face를 none으로 바꾼다 (안경 만지기, 턱 괴기 등의 오감지 막기)."""
    if face_visible and result["action"] == "cover_face":
        return {**result, "action": "none", "event": ""}   # 장면 설명에도 가렸다고 적혀 있을 수 있음
    return result


def person_without_face(stable, now, present_at, max_age):
    """얼굴이 안 보일 때도 사람이 있다고 보낼지 정한다.

    Gemma 판단이 3개 모이기 전(stable None)은 "판단 중"이다. 이때 빈 목록을 보내면 대화 쪽이 사람이
    나갔다고 보고, 다시 사람이 확인될 때 새 사람 등장 인사를 한다. 그래서 방금까지 있던 사람은 있다고 본다.
    present_at: 사람이 있다고 마지막으로 확인한 시각. max_age가 지나도 판단이 없으면(Gemma 끊김) 없다고 본다.
    """
    if stable is not None:
        return stable["present"]
    return now - present_at <= max_age


def confirm_cover(stable, judgments):
    """cover_face는 최근 VOTE_FRAMES개 안에 연속 COVER_MIN_RUN개가 있을 때만 인정한다. 아니면 none.

    cover_face는 로봇이 "괜찮으세요?"라고 먼저 말을 거는 이유가 되므로, 늦더라도 오감지를 줄인다.
    한 번 확정된 뒤에는 판단 하나가 틀려도 바로 풀리지 않게 3개 중 2개 다수결을 그대로 쓴다.
    """
    if stable is None or stable["action"] != "cover_face":
        return stable
    covered = [j["action"] == "cover_face" for j in judgments if j["person"] > 0][-VOTE_FRAMES:]
    if any(all(covered[i:i + COVER_MIN_RUN]) for i in range(len(covered) - COVER_MIN_RUN + 1)):
        return stable
    return {**stable, "action": "none"}


def vlm_dark_doubtful(emotion, face_state):
    """Gemma는 슬픔·화남이라는데 표정 모델은 평소·밝아짐이면 True. 기존 vlm_dark_doubtful()과 같음."""
    if emotion not in ("sad", "angry"):
        return False
    if face_state == "가라앉음":
        return False
    if face_state in ("평소", "밝아짐"):
        return True
    return FER_STRICT


class FaceVote:
    """표정 모델이 최근 몇 초 동안 뚜렷하게 본 표정. Gemma 판단을 빨리 믿어도 되는지 확인할 때 쓴다."""

    WINDOW_S = 3.0
    MIN_SAMPLES = 6       # 얼굴 분석 초당 5번 기준 약 1.2초
    MIN_SCORE = 0.5
    CONTEMPT_SCORE = 0.6  # 입꼬리만 올라가도 경멸로 볼 때가 있어 더 높게
    ANGER_BACKING = 0.35  # Gemma도 화남이라고 할 때만 쓰는 낮은 기준. 찡그린 얼굴은 화남과 혐오로 나뉘어 나와 더해서 본다
    CLEAR_ANGER_SCORE = 0.6   # 대시보드에 화남이 찍히는 기준(FACE_DISPLAY_MIN_SCORE)과 같음
    CLEAR_ANGER_S = 1.5       # 이만큼 이어지면 Gemma가 동의하지 않아도 화남으로 본다
    AROUND_S = 0.8
    HISTORY_S = 30.0      # Gemma 판단을 쓰는 기간(20초)보다 길게

    def __init__(self):
        self.samples = deque()
        self.history = deque()   # (프레임 시각, 점수). Gemma가 본 사진과 같은 때의 점수를 찾는 데 쓴다

    def clear_anger(self):
        """화남이 뚜렷하게 이어지는 중인지. Gemma는 화난 얼굴을 평소로 볼 때가 많아 이때는 표정 모델만 믿는다."""
        if len(self.samples) < self.MIN_SAMPLES or self.samples[-1][0] - self.samples[0][0] < self.CLEAR_ANGER_S:
            return False
        since = self.samples[-1][0] - self.CLEAR_ANGER_S
        return fmean(s.get("화남", 0.0) for at, s in self.samples if at >= since) >= self.CLEAR_ANGER_SCORE

    def scores_at(self, frame_at):
        """그 사진을 찍은 때(앞뒤 AROUND_S)의 평균 점수. 얼굴을 두 번도 못 봤으면 비어 있음"""
        near = [scores for at, scores in self.history if abs(at - frame_at) <= self.AROUND_S]
        return {label: fmean(s.get(label, 0.0) for s in near) for label in near[0]} if len(near) >= 2 else {}

    def update(self, now, scores, frame_at=None):
        """scores: {"화남": 0~1, ...}, 얼굴이 없으면 None. 뚜렷한 표정의 이름 또는 "" """
        at = now if frame_at is None else frame_at
        while self.history and at - self.history[0][0] > self.HISTORY_S:
            self.history.popleft()
        if scores:
            self.history.append((at, scores))
        if not scores:
            self.samples.clear()
            return ""
        self.samples.append((now, scores))
        while now - self.samples[0][0] > self.WINDOW_S:
            self.samples.popleft()
        if len(self.samples) < self.MIN_SAMPLES:
            return ""
        mean = {label: fmean(s.get(label, 0.0) for _, s in self.samples) for label in scores}
        label = max(mean, key=mean.get)
        return label if mean[label] >= (self.CONTEMPT_SCORE if label == "경멸" else self.MIN_SCORE) else ""


FACE_LABEL = {"sad": "슬픔", "angry": "화남"}


def anger_backed(scores):
    return scores.get("화남", 0.0) + scores.get("혐오", 0.0) >= FaceVote.ANGER_BACKING


def quick_anger(stable, judgments, scores):
    """같은 사진에서 표정 모델도 화남이 뚜렷하면(scores) Gemma의 다수결을 기다리지 않고 가장 최근 판단 한 번으로 인정한다.

    Gemma의 답은 몇 초 늦게 온다. 답이 온 때의 표정과 비교하면 그사이 표정을 푼 사람의 화남을 놓친다.
    """
    if (stable is not None and stable["present"] and judgments
            and judgments[-1]["emotion"] == "angry" and scores.get("화남", 0.0) >= FaceVote.MIN_SCORE):
        return dict(stable, emotion="angry")
    return stable


def final_emotion_action(stable, face_state, face_label="", anger_backed=False):
    """Person.face_emotion, Person.action에 넣을 값.

    Gemma가 판단하지 못했거나(stable None·사람 없음 판단) → unknown / other
    Gemma의 슬픔·화남을 표정 모델이 뒷받침하지 않으면 → unknown
    표정 모델도 같은 표정이 뚜렷하다고 보면(face_label) 20초를 기다리지 않고 바로 인정한다.
    화남은 표정 모델이 약하게만 뒷받침해도(anger_backed) 인정한다.
    """
    if stable is None or not stable["present"]:
        return "unknown", "other"
    agreed = FACE_LABEL.get(stable["emotion"]) == face_label != "" or (stable["emotion"] == "angry" and anger_backed)
    doubtful = not agreed and vlm_dark_doubtful(stable["emotion"], face_state)
    emotion = "unknown" if doubtful else stable["emotion"]
    return emotion, stable["action"]


class IdentityVote:
    """얼굴 ID 다수결. 기존 Observer.vote_identity()와 같은 규칙.

    raw: compare_embedding() 결과 {"user_id", "matched", "score"}, 얼굴이 없으면 {"score": None}
    반환: 확정된 결과(같은 형식) 또는 None(아직 확실하지 않음)
    """

    def __init__(self):
        self.votes = deque(maxlen=FACE_ID_VOTE_FRAMES)
        self.no_face = 0
        self.stable = None

    def clear(self):
        self.votes.clear()
        self.no_face = 0
        self.stable = None

    def add(self, raw):
        if raw is None:
            return self.stable
        if raw.get("score") is None:
            self.no_face += 1
            if self.no_face >= FACE_ID_NO_FACE_CLEAR:
                self.votes.clear()
                self.stable = None
            return self.stable
        self.no_face = 0
        label = raw["user_id"] if raw["matched"] else "__unknown__"
        self.votes.append((label, raw))
        winner, count = Counter(label for label, _ in self.votes).most_common(1)[0]
        if count >= FACE_ID_MIN_VOTES:
            self.stable = next(result for result_label, result in reversed(self.votes) if result_label == winner)
        return self.stable


def face_is_in_frame(face, width, height):
    x, y, box_width, box_height = face[:4]
    right, bottom = x + box_width, y + box_height
    if not (0 < x < right < width and 0 < y < bottom < height):
        return False
    # YuNet 순서: 오른쪽 눈, 왼쪽 눈, 코 끝.
    return all(x < face[i] < right and y < face[i + 1] < bottom for i in (4, 6, 8))


class FaceDisplay:
    """대시보드에 표시할 표정에만 최근 모델 점수를 적용한다."""

    def __init__(self):
        self.samples = deque()
        self.label = ""
        self.confirmed_at = float("-inf")
        self.normal_at = float("-inf")

    def update(self, now, scores, *, face_present, baseline_state, delta):
        baseline_ready = delta is not None and math.isfinite(delta)
        baseline_normal = baseline_ready and baseline_state == "평소" and delta > FER_DOWN
        recent_normal = now - self.normal_at < FACE_DISPLAY_NORMAL_GRACE_S
        if not face_present or not scores:
            self.samples.clear()
            self.confirmed_at = float("-inf")
            if face_present and baseline_normal and recent_normal:
                return "평소"
            self.normal_at = float("-inf")
            return "표정 확인 어려움" if face_present else ""

        while self.samples and now - self.samples[0][0] > FACE_DISPLAY_WINDOW_S:
            self.samples.popleft()

        self.samples.append((now, scores))
        if len(self.samples) >= 2:
            recent = [sample for _, sample in self.samples]
            averages = {label: fmean(sample.get(label, 0.0) for sample in recent) for label in scores}
            winner = max(averages, key=averages.get)
            # 점수가 아주 높은 결과 하나로 화면이 바뀌는 것을 막는다.
            wins = sum(max(sample, key=sample.get) == winner for sample in recent)
            if averages[winner] >= FACE_DISPLAY_MIN_SCORE and wins >= 2:
                self.label = winner
                self.confirmed_at = now

        label = self.label if now - self.confirmed_at < FACE_DISPLAY_HOLD_S else ""
        if label == "슬픔":
            if not baseline_ready:
                label = ""
            elif delta > FER_DOWN:
                label = "평소"
        if not label and baseline_normal:
            if len(self.samples) >= 2:
                label = "평소"
            elif recent_normal:
                return "평소"
        self.normal_at = now if label == "평소" else float("-inf")
        return label or "표정 확인 어려움"


def check_registration(user_id, name, samples, has_user_id):
    """얼굴 등록 요청 검사 (기존 begin_registration과 같은 규칙). 문제가 없으면 (user_id, name, samples)."""
    import re

    user_id, name = str(user_id).strip(), str(name).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", user_id):
        raise ValueError("ID는 영문, 숫자, _, -만 사용")
    if not name or len(name) > 30:
        raise ValueError("이름은 1~30자로 입력")
    if has_user_id(user_id):
        raise FileExistsError(f"이미 등록된 ID: {user_id}")
    return user_id, name, max(5, min(30, int(samples) or 15))
