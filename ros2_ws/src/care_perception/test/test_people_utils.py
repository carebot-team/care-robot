import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from care_perception.people_utils import (
    ASKS, SCENE_KEEP, CoverEnd, FaceVote, JudgeRequest, OutfitMemory, ask_prompt, check_cover, confirm_cover, face_clear, final_emotion_action, gemma_context,
    is_settled,
    judgments_for, parse_judge, anger_backed, person_without_face, quick_anger, scene_action, scene_event, stable_state,
)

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


def test_slow_judgments_still_reach_votes():
    # 판단이 6.5초마다 오고 대화로 한 번 쉬어도, 최근 판단이 20초 안이면 앞의 판단까지 다수결에 쓴다
    recent = [judgment("A", "clap", captured_at=t) for t in (70.0, 76.5, 90.0)]
    assert stable_for(recent, "A", now=100.0)["action"] == "clap"
    assert stable_for(recent, "A", now=110.5) is None         # 최근 판단이 20초를 넘으면 모두 버림


def test_age_uses_latest_judgment_of_that_person():
    # B의 새 판단이 A의 오래된 판단을 살려 두면 안 된다
    recent = [judgment("A", "clap", captured_at=75.0)] * 3 + [judgment("B", "none", captured_at=99.0)]
    assert judgments_for(recent, "A", 100.0, MAX_AGE) == []


def test_votes_before_long_gap_are_dropped():
    # 20초 넘게 판단이 없다가(자리 비움, Gemma 끊김) 다시 시작하면 그 앞의 동작은 쓰지 않는다
    recent = [judgment("A", "clap", captured_at=60.0)] * 2 + [judgment("A", "none", captured_at=95.0)]
    assert judgments_for(recent, "A", 100.0, MAX_AGE) == recent[2:]
    assert stable_for(recent, "A") is None


def cover_end(*frames):
    end = CoverEnd()
    for frame_at, face in frames:
        end.update(frame_at, face)
    return end


COVERED = [judgment("unknown", "cover_face", captured_at=t) for t in (90.0, 93.0, 96.0)]


def test_old_cover_face_is_dropped_when_face_returns():
    # 97초부터 얼굴이 계속 보였으면, 다시 고개를 돌려 얼굴이 안 보여도 예전 가림을 쓰지 않는다
    end = cover_end((96.0, False), (97.0, True), (97.5, True), (98.0, True), (99.0, False))
    assert stable_for(COVERED, "unknown")["action"] == "cover_face"
    assert stable_for(end.keep(COVERED), "unknown") is None
    # 그 뒤 다시 가린 것과 다른 동작은 그대로 쓴다
    again = [judgment("unknown", "cover_face", captured_at=t) for t in (99.0, 99.5, 100.0)]
    assert end.keep(COVERED + again) == again
    clap = [judgment("unknown", "clap", captured_at=90.0)]
    assert end.keep(clap) == clap


def test_old_empty_room_is_dropped_when_face_appears():
    # 빈 방을 찍은 판단이 남아 있어도, 들어온 사람이 곧 얼굴을 가렸을 때 "나갔다"고 하지 않는다
    empty = [dict(judgment("unknown", "none", captured_at=t), person=0) for t in (90.0, 93.0, 96.0)]
    end = cover_end((96.0, False), (97.0, True), (97.5, True), (98.0, True), (99.0, False))
    assert person_without_face(stable_for(empty, "unknown"), 100.0, 98.0, MAX_AGE) is False
    assert person_without_face(stable_for(end.keep(empty), "unknown"), 100.0, 98.0, MAX_AGE) is True
    # 얼굴이 보인 뒤에 찍은 "사람 없음"은 실제로 나간 것이므로 그대로 쓴다
    left = [dict(judgment("unknown", "none", captured_at=t), person=0) for t in (99.0, 99.5, 100.0)]
    assert person_without_face(stable_for(end.keep(empty + left), "unknown"), 100.0, 98.0, MAX_AGE) is False


def test_brief_face_does_not_end_cover():
    # 가리는 중에 얼굴이 잠깐 잡힌 것(1초 미만)이나 영상이 끊긴 사이는 가림이 끝난 것으로 보지 않는다
    end = cover_end((97.0, True), (97.6, True), (97.8, False), (98.0, True), (98.6, True))
    assert end.keep(COVERED) == COVERED
    assert cover_end((97.0, True), (99.5, True)).keep(COVERED) == COVERED


def confirmed(*actions):
    recent = [judgment("unknown", a, captured_at=90.0 + i) for i, a in enumerate(actions)]
    stable = confirm_cover(stable_state(recent), recent)
    return stable and stable["action"]


def test_cover_face_needs_three_in_a_row():
    cover = "cover_face"
    assert confirmed(cover, cover) is None
    assert confirmed(cover, cover, cover) == cover
    assert confirmed(cover, cover, "none") == "none"
    assert confirmed(cover, "none", cover, cover) == "none"
    assert confirmed(cover, cover, cover, "none") == cover      # 확정된 뒤 하나 틀린 것은 유지
    assert confirmed(cover, cover, cover, "none", "none") == "none"
    assert confirmed("clap", "none", "clap") == "clap"          # 다른 동작은 그대로


def test_cover_face_is_ignored_when_face_is_visible():
    cover, clap = judgment("A", "cover_face"), judgment("A", "clap")
    assert check_cover(cover, True)["action"] == "none"
    assert check_cover(cover, False) == cover
    assert check_cover(clap, True) == clap
    assert check_cover({**cover, "event": "A person is covering the face."}, True)["event"] == ""


def test_person_stays_while_judging_without_face():
    # 얼굴이 안 보인 뒤 판단이 모이기 전에는 "판단 중"으로 사람을 유지한다 (새 사람 인사 막기)
    assert person_without_face(None, 109.0, 100.0, MAX_AGE)
    assert not person_without_face(None, 121.0, 100.0, MAX_AGE)          # 판단이 계속 안 오면 없다고 봄
    assert not person_without_face(None, 5.0, float("-inf"), MAX_AGE)    # 처음부터 아무도 없었음
    assert person_without_face({"present": True}, 200.0, 100.0, MAX_AGE)
    assert not person_without_face({"present": False}, 101.0, 100.0, MAX_AGE)   # 나간 것이 확인되면 바로 없음


class SlowGemma:
    """delay초 뒤에 답하는 가짜 llama-server. 클라이언트가 끊었는지 기록한다."""

    def __init__(self, delay, status=200):
        self.disconnected = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                end = time.monotonic() + delay
                while time.monotonic() < end:
                    time.sleep(0.05)
                body = json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    self.wfile.flush()
                    self.connection.settimeout(1)
                    if self.connection.recv(1) == b"":   # 클라이언트가 소켓을 닫음
                        owner.disconnected.set()
                except OSError:
                    owner.disconnected.set()

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1/chat/completions"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def run_post(request, url, timeout=10):
    out = {}

    def target():
        t0 = time.monotonic()
        try:
            out["reply"] = request.post(url, {"messages": []}, timeout)
        except Exception as error:
            out["error"] = error
        out["took"] = time.monotonic() - t0

    thread = threading.Thread(target=target)
    thread.start()
    return thread, out


def test_judge_request_returns_reply():
    server = SlowGemma(0.0)
    try:
        reply = JudgeRequest().post(server.url, {"messages": []}, 5)
        assert reply["choices"][0]["message"]["content"] == "{}"
    finally:
        server.close()


def test_judge_request_non_200_is_error():
    server = SlowGemma(0.0, status=503)
    try:
        try:
            JudgeRequest().post(server.url, {"messages": []}, 5)
            raise AssertionError("503 must raise")
        except OSError as error:
            assert "503" in str(error) and not isinstance(error, ConnectionAbortedError)
    finally:
        server.close()


def test_abort_wakes_waiting_request():
    # 대화가 대답을 만들기 시작하면 5초 걸릴 판단을 기다리지 않고 바로 끊는다
    server = SlowGemma(5.0)
    try:
        request = JudgeRequest()
        thread, out = run_post(request, server.url)
        time.sleep(0.5)
        request.abort()
        thread.join(3)
        assert not thread.is_alive()
        assert isinstance(out.get("error"), ConnectionAbortedError)
        assert out["took"] < 2.0
        assert request.aborted
        # 서버 쪽에서도 연결이 닫힌 것이 보여야 llama-server가 그 작업을 취소한다
        assert server.disconnected.wait(8)
    finally:
        server.close()


def test_slow_reply_times_out():
    server = SlowGemma(3.0)
    try:
        t0 = time.monotonic()
        try:
            JudgeRequest().post(server.url, {"messages": []}, 1)
            raise AssertionError("slow reply must time out")
        except TimeoutError:
            pass
        assert time.monotonic() - t0 < 2.0
    finally:
        server.close()


def test_abort_before_send_skips_request():
    server = SlowGemma(5.0)
    try:
        request = JudgeRequest()
        request.abort()
        t0 = time.monotonic()
        try:
            request.post(server.url, {"messages": []}, 10)
            raise AssertionError("aborted request must raise")
        except ConnectionAbortedError:
            pass
        assert time.monotonic() - t0 < 1.0
    finally:
        server.close()


def test_abort_after_finish_is_harmless():
    server = SlowGemma(0.0)
    try:
        request = JudgeRequest()
        reply = request.post(server.url, {"messages": []}, 5)
        request.abort()
        assert reply["choices"][0]["message"]["content"] == "{}"
    finally:
        server.close()


REPLY = {"person": 1, "emotion": "neutral", "action": "wave", "event": "A person waves.", "posture": "sitting",
         "room": "living", "fall": "none", "to_robot": 1, "tone": 0.5, "rapport": 0.9, "hazard": 0.25,
         "top_color": "Gray", "top_type": "cardigan", "bottom_color": "black"}


def answer(ask, **change):
    return parse_judge(json.dumps({**REPLY, **change}), ask)[ask]


def test_scene_values_are_read():
    scene = answer("scene")
    assert (scene["room"], scene["posture"], scene["to_robot"], scene["hazard"]) == ("living", "sitting", 1.0, 0.25)
    assert scene["rapport"] == 0.0                           # 한 명뿐이면 사람 사이의 관계는 없다
    assert not {"scene", "outfit"} & set(parse_judge(json.dumps(REPLY)))


def test_extra_question_is_added_one_at_a_time():
    assert all(ask_prompt(ask).startswith(ask_prompt()) for ask in ASKS)
    assert "room" not in ask_prompt("event") and "event" not in ask_prompt("scene") and "event" not in ask_prompt()


def test_bad_scene_values_become_unknown():
    scene = answer("scene", room="garage", posture=3, fall="yes", to_robot="high", tone=float("nan"), hazard=7)
    assert (scene["room"], scene["posture"], scene["fall"]) == ("unknown", "unknown", "none")
    assert (scene["to_robot"], scene["tone"], scene["hazard"]) == (0.0, 0.0, 1.0)
    assert answer("outfit", top_color=None)["top_color"] == "unknown"


def test_several_people_or_nobody():
    crowd = answer("scene", person=2)
    assert crowd["rapport"] == 0.9 and crowd["to_robot"] == 0.0 and crowd["posture"] == "unknown"
    assert answer("outfit", person=2) == {}
    empty = answer("scene", person=0, fall="suspected_fall")
    assert (empty["fall"], empty["tone"], empty["room"], empty["hazard"]) == ("none", 0.0, "living", 0.25)


def test_one_wrong_photo_does_not_change_context():
    good, wrong = answer("scene"), answer("scene", room="bathroom", hazard=1, tone=-1, fall="suspected_fall")
    context = gemma_context([good, good, wrong], "A")
    assert context["room_type"] == "living" and context["visual_hazard_score"] == 0.25
    assert context["scene_social_tone"] == 0.5 and context["fall_assessment"]["state"] == "none"
    assert gemma_context([good, wrong, wrong], "A")["fall_assessment"] == {"state": "suspected_fall", "confidence": 0.55}
    assert context["age_sec"] == 0.0 and gemma_context([good], "A", age=2.345)["age_sec"] == 2.35   # 사진을 찍고 지난 시간
    assert "action" not in context                            # 동작은 다수결을 거친 것만 다른 토픽으로 나간다
    assert SCENE_KEEP == 3


def test_attitude_follows_a_new_action_at_once():
    calm, waving = answer("scene", action="none", to_robot=0, tone=0), answer("scene")
    context = gemma_context([calm, calm, waving], "A")
    assert context["person_intent_to_robot"] == 1.0 and context["scene_social_tone"] == 0.5


def test_outfit_match_only_for_known_person():
    memory, outfit = OutfitMemory(), answer("outfit")
    assert memory.match("A", outfit) == 1.0
    assert round(memory.match("A", {**outfit, "top_color": "red"}), 2) == 0.67
    assert memory.match("unknown", outfit) == 0.0 and memory.match("B", {}) == 0.0


def test_settled_only_when_latest_agrees():
    calm = [judgment("A", "none")] * 3
    assert not is_settled(None, []) and is_settled(stable_state(calm), calm)
    waved = calm + [judgment("A", "wave")]
    assert not is_settled(stable_state(waved), waved)         # 다시 확인하는 중 → 쉬지 않고 바로 판단
    waved = waved + [judgment("A", "wave")]
    assert is_settled(stable_state(waved), waved)


def test_old_wave_is_not_sent_as_now():
    def seen(action, at=100.0):
        return {"action": action, "captured_at": at}

    assert scene_action("wave", seen("wave"), 109.0) == "wave"
    assert scene_action("wave", seen("wave"), 111.0) is None          # 20초 전 손 흔들기를 지금처럼 보냈다 (1/2)
    assert scene_action("sleepy", seen("sleepy"), 119.0) == "sleepy"   # 졸기와 고개 숙임은 이어지는 자세다
    assert scene_action("wave", seen("none"), 101.0) is None
    assert scene_action("smile", seen("smile"), 101.0) is None


def test_scene_event_is_dropped_when_action_changes():
    told = {**judgment("A", "none"), "event": "A person sits."}
    assert scene_event([told, judgment("A", "none")]) == "A person sits."
    assert scene_event([told, judgment("A", "wave")]) == ""
    assert scene_event([judgment("A", "none")]) == ""


def test_dark_emotion_needs_the_face_model_to_agree():
    angry = {"present": True, "emotion": "angry", "action": "none"}
    assert final_emotion_action(angry, "평소")[0] == "unknown"
    assert final_emotion_action(angry, "평소", "평온")[0] == "unknown"
    assert final_emotion_action(angry, "평소", "슬픔")[0] == "unknown"
    assert final_emotion_action(angry, "평소", "화남")[0] == "angry"
    assert final_emotion_action(angry, "가라앉음")[0] == "angry"
    assert final_emotion_action(angry, "평소", "", anger_backed=True)[0] == "angry"
    sad, neutral = dict(angry, emotion="sad"), dict(angry, emotion="neutral")
    assert final_emotion_action(sad, "평소", "", anger_backed=True)[0] == "unknown"
    assert final_emotion_action(neutral, "평소", "", anger_backed=True)[0] == "neutral"   # 표정 모델 혼자서는 안 됨


def test_clear_anger_needs_only_the_latest_gemma_judgment():
    recent = [judgment("a", "none"), judgment("a", "none"), judgment("a", "none", "angry")]
    stable = {"present": True, "emotion": "neutral", "action": "none"}
    assert quick_anger(stable, recent, {"화남": 0.6})["emotion"] == "angry"
    assert quick_anger(stable, recent, {"화남": 0.4}) == stable
    assert quick_anger(stable, recent[:2], {"화남": 0.6}) == stable
    assert quick_anger(None, recent, {"화남": 0.6}) is None


def test_gemma_is_compared_with_the_face_in_its_photo():
    """화난 얼굴 2초 뒤 무표정으로 돌아가고 6초 뒤에 Gemma 답이 와도 사진 찍은 때의 점수를 쓴다."""
    vote = FaceVote()
    for i in range(50):
        at = i * 0.2
        angry = 2.0 <= at < 4.0
        vote.update(at + 0.1, {"화남": 0.7 if angry else 0.05, "혐오": 0.0, "평온": 0.3 if angry else 0.95}, at)
    assert vote.scores_at(3.0)["화남"] == pytest.approx(0.7)
    assert not anger_backed(vote.scores_at(8.0))
    assert vote.scores_at(20.0) == {}


def test_clear_anger_lasts_a_while_without_gemma():
    vote, seen = FaceVote(), []
    for i in range(40):          # 2초부터 4초 동안 화난 얼굴
        at = i * 0.2
        vote.update(at, {"화남": 0.75, "평온": 0.25} if 2.0 <= at < 4.0 else {"화남": 0.05, "평온": 0.95})
        seen.append((at, vote.clear_anger()))
    angry = [at for at, clear in seen if clear]
    assert 3.0 <= angry[0] <= 3.6 and angry[-1] <= 4.6
    for i in range(20):          # 약하게 찡그린 얼굴은 Gemma 동의가 필요
        vote.update(10 + i * 0.2, {"화남": 0.45, "평온": 0.55})
    assert not vote.clear_anger()
    vote.update(15, None)
    assert not vote.clear_anger()


def test_weak_anger_is_enough_to_back_gemma():
    assert anger_backed({"화남": 0.25, "혐오": 0.15, "평온": 0.6})
    assert not anger_backed({"화남": 0.1, "혐오": 0.05, "평온": 0.85})
    assert not anger_backed({})


def test_face_vote_needs_a_clear_expression_for_a_while():
    vote = FaceVote()
    angry = {"화남": 0.7, "평온": 0.2, "경멸": 0.1}
    seen = [vote.update(i * 0.2, angry) for i in range(10)]
    assert seen[:5] == [""] * 5 and set(seen[5:]) == {"화남"}
    assert vote.update(2.0, None) == ""                                          # 얼굴이 사라지면 처음부터
    unclear = {"화남": 0.4, "평온": 0.35, "경멸": 0.25}
    assert {vote.update(3 + i * 0.2, unclear) for i in range(20)} == {""}
    smirk = {"화남": 0.1, "평온": 0.35, "경멸": 0.55}
    assert {vote.update(20 + i * 0.2, smirk) for i in range(20)} == {""}          # 경멸은 더 뚜렷해야


def test_hand_over_the_face_is_not_a_clear_face():
    """1/2 실측값 (닮은 정도, 얼굴 찾기 점수). 가려도 얼굴 찾기 점수는 0.9까지 나왔다."""
    never = float("-inf")
    for likeness, detected in ((0.18, 0.75), (-0.13, 0.83), (0.32, 0.90), (0.17, 0.89)):      # 두 손, 한 손
        assert not face_clear(likeness, detected, 100.0, 105.0)
    for likeness, detected in ((0.83, 0.93), (0.75, 0.93), (0.60, 0.93), (0.70, 0.92)):       # 그냥 보기, 턱 괴기, 안경 만지기
        assert face_clear(likeness, detected, 100.0, 105.0)
    assert face_clear(0.1, 0.93, never, 105.0) and not face_clear(0.1, 0.80, never, 105.0)    # 등록하지 않은 분
    assert face_clear(None, 0.93, never, 105.0)


# ---------- 그대로 계신 분은 쉬엄쉬엄 보기 (Orin) ----------
def same(count, **change):
    return [dict({"person": 1, "action": "none", "emotion": "neutral"}, **change) for _ in range(count)]


def test_rest_only_when_slow_and_nothing_changes():
    from care_perception.people_utils import calm_rest
    assert calm_rest(same(5), 2.0, 20.0) == pytest.approx(2.0)
    assert calm_rest(same(5), 0.5, 20.0) == 0                       # 빠른 PC에서는 전처럼 계속 본다
    assert calm_rest(same(2), 2.0, 20.0) == 0                       # 아직 확정 전
    assert calm_rest(same(4) + same(1, action="wave"), 2.0, 20.0) == 0
    for change in ({"action": "cover_face"}, {"emotion": "sad"}, {"emotion": "angry"}, {"person": 2}, {"person": 0}):
        assert calm_rest(same(5, **change), 2.0, 20.0) == 0, change


def test_rest_keeps_enough_judgments():
    """쉬어도 20초 안에 다수결에 필요한 세 번은 본다."""
    from care_perception.people_utils import calm_rest
    for took in (1.0, 2.0, 3.0, 4.0, 5.0, 8.0):
        assert 3 * (took + calm_rest(same(5), took, 20.0)) <= max(20.0, 3 * took)


def test_pose_changes():
    from care_perception.people_utils import pose_changed
    sitting = (200, 150, 350, 450)
    assert not pose_changed(sitting, sitting) and not pose_changed(sitting, (205, 145, 358, 452)) and not pose_changed(None, None)
    assert pose_changed(sitting, (150, 60, 300, 470))               # 일어섬
    assert pose_changed(sitting, (120, 330, 470, 460))              # 누움
    assert pose_changed(sitting, None) and pose_changed(None, sitting)
    assert pose_changed(sitting, (400, 150, 550, 450))              # 자리를 옮김


def test_scene_uses_its_own_place_on_the_robot(monkeypatch):
    """Orin 모델에서는 장면이 1번 자리를 써서 대화가 외워 둔 것을 지우지 않는다. PC 모델에는 보내지 않는다."""
    from care_perception import people_utils
    sent = []

    class Connection:
        def __init__(self, host, port, timeout):
            self.sock = None

        def connect(self):
            pass

        def request(self, method, path, body, headers):
            sent.append(json.loads(body))
            raise OSError

        def close(self):
            pass

    monkeypatch.setattr(people_utils.http.client, "HTTPConnection", Connection)
    for port in (18099, 18081):
        with pytest.raises(OSError):
            people_utils.JudgeRequest().post(f"http://127.0.0.1:{port}/v1/chat/completions", {"max_tokens": 1}, 1.0)
    assert sent == [{"max_tokens": 1, "id_slot": 1}, {"max_tokens": 1}]
