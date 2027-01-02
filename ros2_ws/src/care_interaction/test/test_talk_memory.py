"""같은 사람과의 대화는 얼굴을 놓쳐도 이어지고, 다른 사람에게는 넘어가지 않는지 확인한다."""

from care_interaction.talk_memory import JOIN_S, KEEP_TURNS, UNIDENTIFIED, TalkMemory

AWAY = float("-inf")


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def talk(memory, user_id, said, people=1, left_at=AWAY):
    key, history = memory.session(user_id, people, left_at)
    seen = [m["content"] for m in history if m["role"] == "user"]
    history += [{"role": "user", "content": said}, {"role": "assistant", "content": "네"}]
    memory.keep(key, history)
    return seen


def test_face_lost_for_a_moment_keeps_the_talk():
    memory = TalkMemory(Clock())
    talk(memory, "ga_bin", "시장 다녀왔어")
    assert talk(memory, None, "피곤하네") == ["시장 다녀왔어"]
    assert talk(memory, "ga_bin", "다시 나야") == ["시장 다녀왔어", "피곤하네"]


def test_recognized_during_the_talk():
    memory = TalkMemory(Clock())
    talk(memory, None, "안녕")
    assert talk(memory, "ga_bin", "심심해") == ["안녕"]
    assert UNIDENTIFIED not in memory.histories


def test_same_person_comes_back_hours_later():
    clock = Clock()
    memory = TalkMemory(clock)
    talk(memory, "ga_bin", "시장 다녀왔어")
    clock.now += 5 * 3600
    assert talk(memory, "ga_bin", "나 왔어", left_at=clock.now - 60) == ["시장 다녀왔어"]


def test_another_person_never_gets_the_talk():
    clock = Clock()
    for people, left_after, later in ((2, None, 5), (1, 3, 10), (1, None, JOIN_S + 1)):   # 둘이 보임, 자리를 비움, 오래 지남
        memory = TalkMemory(clock)
        talk(memory, "ga_bin", "허리가 아파")
        left_at = clock.now + left_after if left_after else AWAY
        clock.now += later
        assert talk(memory, None, "안녕", people=people, left_at=left_at) == []
        assert talk(memory, "other", "안녕", people=people, left_at=left_at) != ["허리가 아파"]
    memory = TalkMemory(clock)
    talk(memory, "ga_bin", "허리가 아파")
    assert talk(memory, "other", "안녕") == []


def test_only_so_much_is_kept():
    memory = TalkMemory(Clock())
    for number in range(KEEP_TURNS + 10):
        seen = talk(memory, "ga_bin", str(number))
    assert len(seen) == KEEP_TURNS


def test_leaving_is_noticed():
    from care_interaction.people_state import ABSENT_AFTER_SEC, PeopleState
    state = PeopleState(lambda *a: None, lambda *a: None)
    person = {"person_id": "ga_bin", "id_confidence": 1.0, "position": (0.0, 0.0, 1.0), "face_emotion": "neutral",
              "valence": 0.1, "action": "none"}
    state.update(10.0, [person])
    state.update(11.0, [])                                   # 잠깐 놓침
    assert state.company() == (1, float("-inf"))
    state.update(10.0 + ABSENT_AFTER_SEC, [])
    state.update(20.0, [])
    assert state.company() == (0, 10.0 + ABSENT_AFTER_SEC)
