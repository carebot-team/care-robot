"""사람 앞에 멈출 거리 정하기. 실제 로봇은 움직이지 않는다."""

import math

import pytest

pytest.importorskip("rclpy")
pytest.importorskip("nav2_msgs.action")
from care_navigation.person_approach import goal_xy, pick_standoff  # noqa: E402


@pytest.mark.parametrize("asked, age, expected", [
    (None, 0.0, 0.9),       # 정책 노드가 없음
    (1.2, 0.1, 1.2),
    (1.2, 3.0, 0.9),        # 끊긴 지 오래됨
    (0.3, 0.1, 0.7),        # 너무 가까움
    (5.0, 0.1, 1.5),
    (math.nan, 0.1, 0.9),
])
def test_pick_standoff(asked, age, expected):
    assert pick_standoff(0.9, asked, age) == expected


def test_goal_stops_short_by_the_standoff():
    distance, x, y, _ = goal_xy(0.0, 0.0, 3.0, 0.0, 1.2)
    assert (distance, x, y) == (3.0, pytest.approx(1.8), 0.0)
