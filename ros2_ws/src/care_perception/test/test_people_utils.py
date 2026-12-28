import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from care_perception.people_utils import CoverEnd, JudgeRequest, confirm_cover, judgments_for, stable_state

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


def test_brief_face_does_not_end_cover():
    # 가리는 중에 얼굴이 잠깐 잡힌 것(1초 미만)이나 영상이 끊긴 사이는 가림이 끝난 것으로 보지 않는다
    end = cover_end((97.0, True), (97.6, True), (97.8, False), (98.0, True), (98.6, True))
    assert end.keep(COVERED) == COVERED
    assert cover_end((97.0, True), (99.5, True)).keep(COVERED) == COVERED


def confirmed(actions, hidden_since, start=90.0):
    recent = [judgment("unknown", a, captured_at=start + i) for i, a in enumerate(actions)]
    stable = confirm_cover(stable_state(recent), recent, hidden_since)
    return stable and stable["action"]


def test_cover_face_needs_two_in_a_row():
    cover = "cover_face"
    assert confirmed([cover], 89.0) is None
    assert confirmed([cover, cover], 89.0) == cover            # 얼굴이 계속 안 보였으면 2개로 확정
    assert confirmed([cover, cover], None) is None              # 얼굴이 보이면 3개를 기다림
    assert confirmed([cover, cover], 90.5) is None              # 첫 사진 뒤에 얼굴이 보였으면 3개를 기다림
    assert confirmed([cover, "none"], 89.0) is None
    assert confirmed([cover, "none", cover], 89.0) == "none"    # 떨어진 2개는 오감지로 봄
    assert confirmed(["none", cover, cover], None) == cover
    assert confirmed(["clap", "clap"], 89.0) is None            # 다른 동작은 그대로 3개
    assert confirmed(["clap", "none", "clap"], 89.0) == "clap"


def test_hidden_since_restarts_when_face_seen_or_video_stops():
    assert cover_end((1.0, False), (1.2, False)).hidden_since == 1.0
    assert cover_end((1.0, False), (1.2, True), (1.4, False)).hidden_since == 1.4
    assert cover_end((1.0, False), (5.0, False)).hidden_since == 5.0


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
