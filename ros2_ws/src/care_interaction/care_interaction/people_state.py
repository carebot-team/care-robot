"""/perception/people → robot_runtime.py 대화 코드가 쓰는 관찰 상태(st) 만들기. ROS 없이 시험할 수 있다.

robot_runtime.py의 Observer(카메라·VLM 직접 사용)를 대신한다.
st = {"present", "emotion", "action", "event", "trend", "face": {"state", "identity"}}
"""

from collections import deque
import math
import threading

from care_perception.people_utils import FaceBaseline

TIMELINE_EVERY_SEC = 4.5   # 감정 흐름 기록 간격. 기존 코드는 Qwen 판단(약 4~5초)마다 1개씩 쌓았다
ABSENT_AFTER_SEC = 3.0     # 사람 목록이 이 시간 넘게 비어야 "사람 없음"으로 본다 (얼굴 잠깐 놓침 무시)
TREND_WINDOW_SEC = 1800    # robot_runtime.TREND_WINDOW_SEC와 같음


def person_dict(person):
    """care_interfaces/Person 메시지 → dict (시험하기 쉽게)."""
    return {
        "person_id": person.person_id,
        "id_confidence": float(person.id_confidence),
        "position": (person.position.x, person.position.y, person.position.z),
        "face_emotion": person.face_emotion,
        "valence": float(person.valence),
        "action": person.action,
    }


def face_found(person):
    """얼굴 분석값이 있는 사람인지. people_tracker는 얼굴이 안 보이면 valence 0·위치 NaN으로 보낸다."""
    return person["valence"] != 0.0 or math.isfinite(person["position"][2])


class PeopleState:
    """토픽 값을 받아 대화 코드용 관찰 상태와 '먼저 말 걸 이유'를 만든다."""

    def __init__(self, opener_key, trend_summary, unknown_id="unknown"):
        self.opener_key = opener_key          # robot_runtime.opener_key
        self.trend_summary = trend_summary    # robot_runtime.trend_summary
        self.unknown_id = unknown_id
        self.lock = threading.Lock()
        self.baseline = FaceBaseline()
        self.timeline = deque()               # (시각, 사람 수, 감정, 행동)
        self.last_timeline = float("-inf")
        self.last_seen = float("-inf")
        self.left_at = float("-inf")          # 마지막으로 아무도 안 보이게 된 시각
        self.came_at = float("-inf")          # 아무도 없다가 사람이 보이기 시작한 시각
        self.last_message = float("-inf")
        self.people = []
        self.state = None                     # {"present", "emotion", "action"}
        self.prev = None
        self.pending = None                   # (이유, st)

    def update(self, now, people):
        """people: person_dict 목록. 반환: 감정 흐름에 새로 기록한 (사람 수, 감정, 행동) 또는 None."""
        with self.lock:
            self.last_message = now
            if people:
                self.last_seen = now
                self.people = people
            elif now - self.last_seen >= ABSENT_AFTER_SEC:
                if self.people:
                    self.left_at = now
                self.people = []
            first = self.people[0] if self.people else None
            self.baseline.update(now, bool(first and face_found(first)), first["valence"] if first else None)

            if first is None:
                state = {"present": False, "emotion": "unknown", "action": "none"}
            else:
                state = {"present": True, "emotion": first["face_emotion"], "action": first["action"]}
            if state != self.state:
                # 기존 Observer와 같음: 바로 직전 확정 상태와 비교해서 먼저 말 걸 이유를 정한다
                key = self.opener_key(self.state, state)
                if state["present"] and not (self.state and self.state["present"]):
                    self.came_at = now
                self.prev, self.state = self.state, state
                if key:
                    self.pending = (key, self._st(state))

            logged = None
            if now - self.last_timeline >= TIMELINE_EVERY_SEC:
                self.last_timeline = now
                logged = (len(self.people), state["emotion"], state["action"])
                self.timeline.append((now, *logged))
                while self.timeline and now - self.timeline[0][0] > TREND_WINDOW_SEC:
                    self.timeline.popleft()
            return logged

    def fresh(self, now, max_age):
        with self.lock:
            return now - self.last_message <= max_age

    def company(self):
        """(보이는 사람 수, 마지막으로 아무도 안 보이게 된 시각)"""
        with self.lock:
            return len(self.people), self.left_at

    def bearings(self):
        """보이는 사람들의 방향(카메라 정면이 0, 왼쪽이 +인 라디안). 위치를 모르는 사람이 있으면 빈 목록"""
        with self.lock:
            places = [person["position"] for person in self.people]
        if not all(math.isfinite(x) and math.isfinite(z) and z > 0 for x, _, z in places):
            return []
        return [math.atan2(-x, z) for x, _, z in places]

    def _st(self, state):
        st = {"present": state["present"], "emotion": state["emotion"], "action": state["action"], "event": ""}
        first = self.people[0] if self.people else None
        identity = None
        if first and first["person_id"] != self.unknown_id:
            identity = {"matched": True, "user_id": first["person_id"], "name": first["person_id"],
                        "score": first["id_confidence"]}
        st["face"] = {"state": self.baseline.state, "identity": identity, "visible": bool(first and face_found(first))}
        st["trend"] = self.trend_summary(list(self.timeline))
        return st

    def snapshot(self):
        """대화 코드에 넘길 지금 관찰 상태. 아직 아무 값도 못 받았으면 None."""
        with self.lock:
            if self.state is None:
                return None
            return self._st(self.state)

    def take_pending(self):
        with self.lock:
            pending, self.pending = self.pending, None
            return pending
