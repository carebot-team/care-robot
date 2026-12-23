from care_perception.people_utils import judgments_for, stable_state

MAX_AGE = 20.0


def judgment(person_id, action, emotion="neutral", captured_at=100.0):
    return {"person": 1, "emotion": emotion, "action": action, "event": "",
            "scene_person_id": person_id, "captured_at": captured_at}


def stable_for(recent, person_id, now=100.0):
    return stable_state(judgments_for(recent, person_id, now, MAX_AGE))


def test_other_person_action_is_not_voted():
    # A가 박수 두 번, 이어서 B는 동작 없음 → B에게 A의 박수가 나가면 안 된다
    recent = [judgment("A", "clap"), judgment("A", "clap"), judgment("B", "none")]
    assert stable_state(recent)["action"] == "clap"          # 섞으면 생기던 오류
    assert stable_for(recent, "B") is None                    # B는 아직 판단 부족
    assert stable_for(recent + [judgment("A", "clap")], "A")["action"] == "clap"


def test_new_person_needs_own_votes():
    recent = [judgment("A", "wave", "happy")] * 3 + [judgment("B", "none", "sad")] * 3
    assert stable_for(recent, "B") == {"present": True, "emotion": "sad", "action": "none"}


def test_face_hidden_uses_faceless_judgments():
    recent = [judgment("A", "clap")] * 2 + [judgment("unknown", "cover_face")] * 3
    assert stable_for(recent, "unknown")["action"] == "cover_face"


def test_age_counts_from_capture_not_reply():
    # 85초에 찍은 사진의 판단이 15초 늦게(100초) 왔어도 105초에는 이미 20초가 지났다
    recent = [judgment("A", "clap", captured_at=85.0)] * 3
    assert stable_for(recent, "A", now=104.0)["action"] == "clap"
    assert stable_for(recent, "A", now=105.5) is None


def test_expired_votes_drop_out_one_by_one():
    recent = [judgment("A", "clap", captured_at=70.0)] * 2 + [judgment("A", "none", captured_at=95.0)] * 3
    assert stable_for(recent, "A")["action"] == "none"
    assert len(judgments_for(recent, "A", 100.0, MAX_AGE)) == 3
