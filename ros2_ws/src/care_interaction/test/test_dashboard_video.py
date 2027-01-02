"""대시보드 영상: 사진 요청이 새 사진을 기다렸다가 바로 받는지. ROS, 카메라, 브라우저 없이 실행한다."""

from pathlib import Path
import sys
import threading
import time
from urllib.request import urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "AI/orin"))
from dashboard_server import DashboardServer  # noqa: E402


@pytest.fixture
def dashboard():
    server = DashboardServer("127.0.0.1", 0)
    server.start()

    def get(after):
        started = time.monotonic()
        with urlopen(f"http://127.0.0.1:{server.server.server_port}/frame.jpg{after}", timeout=5) as reply:
            return int(reply.headers["X-Frame-Number"]), reply.read(), time.monotonic() - started

    server.get = get
    yield server
    server.stop()


def test_newest_picture_comes_at_once(dashboard):
    for name in (b"one", b"two", b"three"):
        dashboard.state.update_frame(name)
    for after in ("", "?after=0", "?after=1", "?after=abc"):
        number, picture, seconds = dashboard.get(after)
        assert (number, picture) == (3, b"three") and seconds < 0.5


def test_request_waits_for_the_next_picture(dashboard):
    dashboard.state.update_frame(b"one")
    threading.Timer(0.3, dashboard.state.update_frame, (b"two",)).start()
    number, picture, seconds = dashboard.get("?after=1")
    assert (number, picture) == (2, b"two") and 0.2 < seconds < 0.9


def test_stopped_camera_does_not_hang_the_page(dashboard):
    dashboard.state.update_frame(b"one")
    assert dashboard.get("?after=1")[0] == 1


def test_page_left_open_while_the_robot_restarts(dashboard):
    """다시 켜면 사진 번호가 1부터라, 열어 둔 화면이 기다리는 큰 번호는 무시한다."""
    dashboard.state.update_frame(b"one")
    number, _, seconds = dashboard.get("?after=5000")
    assert number == 1 and seconds < 0.5


def test_old_photo_is_not_used_to_answer():
    """카메라가 멈추면 예전 사진으로 "이거 무슨 색이야?"에 답하지 않는다."""
    pytest.importorskip("rclpy")
    from care_interaction.dashboard_link import DashboardLink, PHOTO_MAX_AGE

    link = DashboardLink.__new__(DashboardLink)
    link.photo = (time.monotonic(), b"now")
    assert link.latest_photo() == b"now"
    link.photo = (time.monotonic() - PHOTO_MAX_AGE - 1, b"old")
    assert link.latest_photo() is None
    link.photo = (0.0, None)
    assert link.latest_photo() is None
