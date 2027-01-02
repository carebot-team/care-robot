"""누운 자세 확인: 언제 묻고 언제 묻지 않는지. Gemma의 답은 정해 둔 값이다. 실제 사진 판단은 lying_photos로 확인해야 한다."""

from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
import sys
import threading
from types import ModuleType, SimpleNamespace

import pytest

from care_perception import lying_check
from care_perception.lying_check import LyingCheck, ask_gemma, decide, hip_height, parse_place

BOX, FAR_BOX = (100, 300, 400, 420), (450, 300, 630, 380)
CAMERA_H = 0.6
FLOOR, SOFA = (0.1, 0.45, 2.0), (0.1, 0.05, 2.0)   # 골반 높이 0.15m, 0.55m
BESIDE = (0.8, 0.45, 2.0)                           # 이불 옆 맨바닥
STANDING = (0.1, -0.3, 2.0)                         # 골반 높이 0.9m


class Pool:
    """바로 답하는 작업 스레드."""

    def submit(self, ask, *args):
        future = Future()
        try:
            future.set_result(ask(*args))
        except Exception as error:
            future.set_exception(error)
        return future

    def shutdown(self, **_):
        pass


class Room:
    def __init__(self, *answers, mode="on", camera_height=CAMERA_H, **options):
        self.now, self.asked, self.reports, self.logs = 1000.0, 0, [], []
        self.answers = answers or ("floor",)

        def ask(_, request):
            answer = self.answers[self.asked % len(self.answers)]
            self.asked += 1
            if answer is None:
                raise ConnectionError("Gemma 꺼짐")
            return answer

        self.check = LyingCheck(mode, ask, lambda *r: self.reports.append(r), self.logs.append, camera_height, **options)
        self.check.pool = Pool()

    def see(self, seconds, *boxes, people=None, position=FLOOR):
        for _ in range(round(seconds * 10)):
            self.now += 0.1
            lying = [{"box": box, "position": position} for box in boxes]
            self.check.step(self.now, len(boxes) if people is None else people, lying, lambda: b"jpeg", position)
        return self


def test_person_on_the_floor_is_asked_once():
    room = Room().see(6.8, BOX)
    assert room.reports == [] and room.asked == 2   # 지켜보는 동안 미리 물어 둔다
    room.see(0.5, BOX)
    assert room.reports == [(FLOOR, 1.0)]
    room.see(60, BOX)
    assert len(room.reports) == 1 and room.asked == 2


@pytest.mark.parametrize("answers", [("bedding",), ("sofa_bed",), ("not_lying",), ("bedding", "floor", "bedding")])
def test_resting_person_is_not_asked(answers):
    room = Room(*answers).see(60, BOX)
    assert room.reports == [] and "묻지 않음" in room.logs[-1]


def test_sofa_height_skips_gemma():
    room = Room("floor").see(60, BOX, position=SOFA)
    assert room.reports == [] and room.asked == 0


@pytest.mark.parametrize("answers", [(None,), ("unknown",), ("floor", "bedding", "sofa_bed")])
def test_unknown_reason_is_asked_without_alert_and_not_repeated(answers):
    room = Room(*answers).see(30, BOX)
    assert room.reports == [(FLOOR, 0.5)]
    room.see(40).see(30, BOX)                     # 밤에 뒤척여 다시 확인하게 돼도
    assert len(room.reports) == 1
    room.now += lying_check.UNSURE_GAP_S
    room.see(30, BOX)
    assert len(room.reports) == 2


def test_nothing_is_said_without_camera_height_or_in_log_mode():
    unknown_height = Room(camera_height=0.0).see(60, BOX)
    log_only = Room(mode="log").see(60, BOX)
    log_sofa = Room("sofa_bed", mode="log").see(60, BOX, position=SOFA)
    assert unknown_height.reports == log_only.reports == log_sofa.reports == []
    assert "안부를 물을 상황" in log_only.logs[-1]
    assert log_sofa.asked == 2                    # 기록할 때는 높이와 상관없이 Gemma 답도 남긴다


def test_short_or_broken_lying_is_not_asked():
    room = Room().see(5, BOX).see(3, people=1).see(5, BOX)
    assert room.reports == []
    assert len(Room().see(5, BOX).see(1, people=1).see(2, BOX).reports) == 1   # 1초 끊긴 것은 이어서 셈


def test_getting_up_while_asking_gemma_cancels():
    room = Room().see(5, BOX)
    assert room.asked >= 1
    room.see(20, people=1)
    assert room.reports == []


def test_asks_again_only_after_getting_up():
    room = Room().see(20, BOX).see(5, people=1).see(20, BOX)
    assert len(room.reports) == 1                 # 자세 인식이 잠깐 끊긴 것
    room.see(12, people=1).see(20, BOX)
    assert len(room.reports) == 2


@pytest.mark.parametrize("box", [BOX, FAR_BOX])      # 화면에서 이어 보이든 떨어져 보이든
def test_sliding_from_the_sofa_to_the_floor_is_asked(box):
    room = Room("floor").see(60, BOX, position=SOFA).see(15, box)
    assert room.reports == [(FLOOR, 1.0)]
    assert len(room.see(300, box).reports) == 1


@pytest.mark.parametrize("box", [BOX, FAR_BOX])
def test_rolling_off_the_bedding_is_asked(box):
    room = Room("bedding").see(60, BOX)
    room.answers = ("floor",)
    assert room.see(15, box, position=BESIDE).reports == [(BESIDE, 1.0)]


def test_lying_down_elsewhere_right_after_getting_up_is_asked():
    room = Room("floor").see(60, BOX, position=SOFA).see(5, people=1, position=STANDING).see(15, BOX)
    assert room.reports == [(FLOOR, 1.0)]


def test_falling_again_soon_after_standing_up_is_asked():
    room = Room().see(20, BOX).see(6, people=1, position=STANDING).see(20, BOX)
    assert len(room.reports) == 2


def test_turning_over_in_bed_does_not_ask_gemma_again():
    room = Room("bedding").see(60, BOX)
    for x in (0.35, -0.1, 0.3, 0.1):
        room.see(30, BOX, position=(x, 0.45, 2.0))
    assert room.asked == 2 and room.reports == []


@pytest.mark.parametrize("fell_fast", [False, True])
def test_robot_moving_does_not_repeat_the_question(fell_fast):
    """안부를 물으러 다가가면 가만히 있는 사람도 카메라 기준 위치가 바뀐다."""
    room = Room().see(20, BOX) if not fell_fast else Room().see(1, BOX)
    if fell_fast:
        room.check.handled(room.now)
    count = len(room.reports)
    for z in (1.6, 1.2, 0.8):
        room.see(30, BOX, position=(0.1, 0.45, z))
    assert len(room.reports) == count


def test_standing_visitor_or_short_glitch_is_not_getting_up():
    room = Room().see(20, BOX).see(6, people=2, position=STANDING).see(20, BOX)
    room.see(1.5, people=1, position=STANDING).see(20, BOX)
    assert len(room.reports) == 1


def test_fall_already_reported_is_not_asked_again():
    room = Room().see(1, BOX)
    room.check.handled(room.now)
    assert room.see(60, BOX).reports == []


def test_visitor_does_not_hide_the_person_on_the_floor():
    assert len(Room().see(20, BOX, people=2).reports) == 1


def test_another_lying_person_does_not_shorten_the_wait():
    room = Room().see(5, BOX).see(5, FAR_BOX)
    assert room.reports == []


def test_gemma_waits_while_the_robot_is_talking():
    room = Room().see(2, BOX)
    room.check.talking(True, room.now)
    room.see(10, BOX)
    assert room.asked == 0
    room.check.talking(False, room.now)
    assert len(room.see(10, BOX).reports) == 1


def test_running_request_is_stopped_when_talk_starts():
    room = Room()
    room.check.pool = SimpleNamespace(submit=lambda *a: Future())
    room.see(5, BOX)
    request = room.check.future.request
    room.check.talking(True, room.now)
    assert request.aborted and room.check.future is None


def test_gemma_that_never_answers_ends_as_unknown():
    room = Room()
    room.check.pool = SimpleNamespace(submit=lambda *a: Future())
    assert room.see(17, BOX).reports == []
    assert room.see(2, BOX).reports == [(FLOOR, 0.5)]


def test_photo_is_saved_once(tmp_path):
    Room(mode="log", photo_dir=tmp_path / "a").see(30, BOX)
    assert [p.read_bytes() for p in (tmp_path / "a").iterdir()] == [b"jpeg"]


def test_hip_height_and_answers():
    assert hip_height((0, 0.45, 2.0), 0.6, 0) == pytest.approx(0.15)
    # 20도 아래를 보는 0.6m 카메라: 앞 1.5m 바닥의 점
    tilt, y, z = math.radians(20), 0.6, 1.5
    point = (0, y * math.cos(tilt) - z * math.sin(tilt), z * math.cos(tilt) + y * math.sin(tilt))
    assert hip_height(point, 0.6, 20) == pytest.approx(0.0, abs=1e-9)
    assert hip_height((None, None, None), 0.6, 0) is hip_height((0, math.nan, 2), 0.6, 0) is hip_height(FLOOR, 0, 0) is None
    assert decide([]) == decide(["floor"]) == decide(["floor", "bedding", "unknown"]) == "unknown"
    assert parse_place('{"place": "Bedding"}') == "bedding"
    assert parse_place('{"place": "roof"}') == parse_place("[]") == parse_place("엉뚱한 답") == "unknown"


@pytest.fixture
def gemma():
    """llama-server와 같은 형식으로, 사진 내용(글자)을 그대로 답하는 서버."""
    import base64

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            image = body["messages"][0]["content"][0]["image_url"]["url"].split(",")[1]
            text = json.dumps({"place": base64.b64decode(image).decode()})
            data = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
    server.shutdown()
    server.server_close()


def test_request_and_photo_report(gemma, tmp_path, capsys):
    assert ask_gemma(gemma, b"bedding", lying_check.JudgeRequest()) == "bedding"
    for truth, answer in (("floor", "floor"), ("floor", "bedding"), ("bedding", "bedding"), ("bedding", "floor")):
        (tmp_path / truth).mkdir(exist_ok=True)
        (tmp_path / truth / f"{answer}.jpg").write_bytes(answer.encode())
    lying_check.main([str(tmp_path), "--url", gemma])
    out = capsys.readouterr().out
    assert "맨바닥: 1/2장 맞음" in out and "잘못 물을 사진 1장 · 맨바닥인데 놓칠 사진 1장" in out


def test_node_reports_a_slow_fall(gemma, tmp_path, monkeypatch):
    """영상 → 실제 노드 → Gemma 요청 → /perception/fall. 자세 인식(TensorRT)만 가짜다."""
    np = pytest.importorskip("numpy")
    rclpy = pytest.importorskip("rclpy")
    pytest.importorskip("care_interfaces.msg")
    from sensor_msgs.msg import CameraInfo, Image
    from care_perception import realsense_fall

    status = dict(people=2, state="NORMAL", depth_x_m=None, depth_y_m=None, depth_m=None, rapid_motion=False, depth_confirmed=False, depth_valid=True,
                  torso_angle=None, persons=[], lying=[{"box": BOX, "position": FLOOR}])
    runtime = ModuleType("pose_fall_runtime")
    runtime.FallPoseProcessor = lambda engine: SimpleNamespace(
        process_bgr=lambda image, **_: (image, status), close=lambda: None, tracker=None)
    cv2 = ModuleType("cv2")
    cv2.imencode = lambda kind, image: (True, np.frombuffer(b"floor", dtype=np.uint8))
    monkeypatch.setitem(sys.modules, "pose_fall_runtime", runtime)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setattr(sys, "path", list(sys.path))
    (tmp_path / "pose_fall_runtime.py").write_text("")
    for name, value in (("ASK_S", 0.1), ("HOLD_S", 0.2), ("RETRY_S", 0.0)):
        monkeypatch.setattr(lying_check, name, value)
    rclpy.init(args=["--ros-args", "-p", f"runtime_dir:={tmp_path}", "-p", "lying_check:='on'",
                     "-p", "camera_height_m:=0.6", "-p", f"vlm_url:={gemma}"])
    node = realsense_fall.RealSenseFall()
    try:
        events = []
        node.publisher.publish = events.append
        color = Image(width=8, height=4, step=24, encoding="bgr8", data=bytes(96))
        depth = Image(width=8, height=4, step=16, encoding="16UC1", data=bytes(64))
        color.header.frame_id = "camera_color_optical_frame"
        info = CameraInfo(width=8, height=4, k=[5.0, 0, 4, 0, 5, 2, 0, 0, 1])
        info.header.frame_id = color.header.frame_id
        node.on_info(info)
        import time
        deadline = time.monotonic() + 5
        while not events and time.monotonic() < deadline:
            node.on_frames(color, depth)
            time.sleep(0.02)
        for _ in range(20):
            node.on_frames(color, depth)
            time.sleep(0.02)
        assert [(e.level, e.confidence, round(e.position.y, 2)) for e in events] == [("confirmed", 1.0, 0.45)]
    finally:
        node.lying.close()
        node.destroy_node()
        rclpy.try_shutdown()
