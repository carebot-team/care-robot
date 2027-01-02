"""느린 모델(Orin)에서 한 분이 그대로 계실 때만 장면을 쉬엄쉬엄 보고, 달라지면 바로 보는지 실제 노드의 순서로 시험한다. 카메라와 Gemma는 가짜다."""

from collections import deque
from types import SimpleNamespace

import pytest

pytest.importorskip("care_interfaces.msg")
from care_interfaces.msg import InteractionState  # noqa: E402
from care_perception import people_tracker  # noqa: E402
from care_perception.people_views import PersonView  # noqa: E402

SIT, LIE = (200, 150, 350, 450), (120, 330, 470, 460)


class Room:
    """시계를 0.2초씩 돌리며 노드의 tick을 부른다. Gemma는 took초 걸려 그때 찍은 모습을 답한다."""

    def __init__(self, monkeypatch, took):
        self.now, self.took, self.body, self.action, self.asked = 1000.0, took, SIT, "none", []
        monkeypatch.setattr(people_tracker, "time", SimpleNamespace(monotonic=lambda: self.now))
        node = self.node = people_tracker.PeopleTracker.__new__(people_tracker.PeopleTracker)
        values = {"use_vlm": True, "max_age_s": 1.0, "vlm_max_age_s": 20.0, "vlm_gap_s": 0.5, "vlm_pause_on_talk": True, "vlm_pause_max_s": 20.0}
        node.get_parameter = lambda name: SimpleNamespace(value=values[name])
        node.get_logger = lambda: SimpleNamespace(info=lambda text: None, warning=lambda text: None)
        node.frame = node.face_future = node.vlm_future = node.scene_view = node.scene_for = None
        node.next_vlm_at = node.calm_until = node.outfit_match = node.talk_state_at = 0.0
        node.last_vlm_error = float("-inf")
        node.calm_look, node.turn, node.ask_failed, node.talk_state = None, 0, False, InteractionState.IDLE
        node.asked, node.vlm_times, node.scenes = {}, [], deque(maxlen=5)
        node.outfits = SimpleNamespace(match=lambda *args: 0.0)
        node.publish = node.collect_face = node.publish_gemma_context = lambda *args: None
        node.vlm_pool = SimpleNamespace(submit=self.submit)
        self.view = PersonView()

    def submit(self, judge, jpeg, request, ask):
        ready, action = self.now + self.took, self.action
        self.asked.append(self.now)
        request.took = self.took
        answer = {"person": 1, "emotion": "neutral", "action": action, "event": "", "scene": {}, "outfit": {}}
        return SimpleNamespace(done=lambda: self.now >= ready, result=lambda: dict(answer))

    def run(self, seconds):
        """그동안 Gemma에 물은 횟수"""
        before = len(self.asked)
        for _ in range(round(seconds / 0.2)):
            self.now += 0.2
            self.view.body_box, self.view.body_at = self.body, self.now
            person = {"person_id": "user_001", "clear": True}
            self.node.latest = (None, [(self.view, person)], b"", self.now, self.now, None)
            self.node.tick()
        return len(self.asked) - before

    def until_asked(self):
        """다음에 물을 때까지 걸린 시간"""
        start, before = self.now, len(self.asked)
        while len(self.asked) == before and self.now - start < 30:
            self.run(0.2)
        return self.now - start

    def rest(self):
        """쉬고 있는 때까지 돌린다"""
        while not (self.node.vlm_future is None and self.node.calm_until > self.now + 1.0):
            self.run(0.2)
            assert self.now < 2000, "쉬지 않는다"


def test_slow_model_gets_time_to_rest(monkeypatch):
    often = Room(monkeypatch, 2.0)
    monkeypatch.setattr(people_tracker, "calm_rest", lambda *args: 0.0)
    often.run(20)
    without = often.run(120)
    monkeypatch.undo()
    calm = Room(monkeypatch, 2.0)
    calm.run(20)
    assert calm.run(120) < 0.75 * without


@pytest.mark.parametrize("took", [1.0, 2.0, 3.0, 4.0, 5.0])
def test_state_never_goes_unknown_while_resting(monkeypatch, took):
    """쉬는 동안에도 다수결에 필요한 판단이 늘 남아 있어 "모름"이 되지 않는다."""
    room = Room(monkeypatch, took)
    room.run(40)
    for _ in range(600):
        room.run(0.2)
        assert room.node.current_stable(room.node.recent_judgments(room.view, "user_001", room.now)) is not None


def test_fast_model_is_as_before(monkeypatch):
    counts = [Room(monkeypatch, 0.5).run(60)]
    monkeypatch.setattr(people_tracker, "calm_rest", lambda *args: 0.0)
    counts.append(Room(monkeypatch, 0.5).run(60))
    assert counts[0] == counts[1] > 40


@pytest.mark.parametrize("change", ["lies down", "stands up", "someone else", "covers face"])
def test_any_change_is_looked_at_at_once(monkeypatch, change):
    room = Room(monkeypatch, 2.0)
    room.run(20)
    room.rest()
    if change == "lies down":
        room.body = LIE
    elif change == "stands up":
        room.body = (150, 20, 300, 470)
    elif change == "someone else":
        room.view = PersonView()
    else:
        room.view.face_label = "슬픔"
    assert room.until_asked() <= 0.7               # 전부터 있던 판단 사이 간격 0.5초


def test_lying_person_is_watched_without_rest(monkeypatch):
    room = Room(monkeypatch, 2.0)
    room.body = LIE
    room.run(40)
    for _ in range(200):
        room.run(0.2)
        assert room.node.calm_until <= room.now


def test_waving_is_seen_soon(monkeypatch):
    """몸 상자가 그대로인 작은 손짓도 쉬는 시간이 짧아 몇 초 안에 본다."""
    room = Room(monkeypatch, 2.0)
    room.run(20)
    room.rest()
    room.action = "wave"
    assert room.until_asked() <= 2.2


def test_talking_still_comes_first(monkeypatch):
    room = Room(monkeypatch, 2.0)
    room.run(20)
    room.node.talk_state, room.node.talk_state_at = InteractionState.THINKING, room.now
    room.node.vlm_future = None
    assert room.run(5) == 0
