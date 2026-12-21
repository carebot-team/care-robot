"""servo_motion 계산 시험 (ROS 없이). 실행: cd ros2_ws/src/care_hardware && python -m pytest test"""

import math

from care_hardware.servo_motion import (
    GESTURES, LIMITS, L_ARM_ROLL, NECK_PAN, NECK_TILT, R_ARM_ROLL, Motion, gesture_length, look_error,
    pick_person, sample,
)


def run(motion, start, seconds, dt=1 / 30):
    t = start
    pose = dict(motion.current)
    peak = {name: (value, value) for name, value in pose.items()}
    while t < start + seconds:
        t += dt
        pose, _ = motion.step(t, dt)
        peak = {n: (min(peak[n][0], pose[n]), max(peak[n][1], pose[n])) for n in pose}
    return pose, peak


def test_sample_interpolates_between_frames():
    frames = [(0.0, {NECK_TILT: 0}), (1.0, {NECK_TILT: 10})]
    assert sample(frames, 0.5)[NECK_TILT] == 5
    assert sample(frames, 2.0)[NECK_TILT] == 10


def test_every_gesture_stays_inside_limits():
    for name in GESTURES:
        for _, values in GESTURES[name]["frames"]:
            for joint, value in values.items():
                low, high = LIMITS[joint]
                assert low <= value <= high, (name, joint, value)


def test_every_gesture_is_slower_than_speed_limit():
    limit = Motion().max_speed
    for name in GESTURES:
        frames = GESTURES[name]["frames"]
        for (t0, a), (t1, b) in zip(frames, frames[1:]):
            for joint in set(a) & set(b):
                assert abs(b[joint] - a[joint]) / (t1 - t0) <= limit + 1e-9, (name, joint, t0)


def test_nod_moves_head_then_returns():
    motion = Motion()
    motion.set_gesture("nod", 0.0)
    pose, peak = run(motion, 0.0, gesture_length("nod") + 1.0)
    assert peak[NECK_TILT][1] > 10
    assert abs(pose[NECK_TILT]) < 0.5


def test_flap_moves_both_arms_and_returns():
    motion = Motion()
    motion.set_gesture("flap", 0.0)
    pose, peak = run(motion, 0.0, gesture_length("flap") + 1.0)
    assert peak[L_ARM_ROLL][1] > 30 and peak[R_ARM_ROLL][1] > 30
    assert abs(pose[L_ARM_ROLL]) < 0.5


def test_droop_holds_until_next_gesture():
    motion = Motion()
    motion.set_gesture("droop", 0.0)
    pose, _ = run(motion, 0.0, 4.0)
    assert pose[NECK_TILT] > 10
    motion.set_gesture("none", 4.0)
    pose, _ = run(motion, 4.0, 2.0)
    assert abs(pose[NECK_TILT]) < 0.5


def test_speed_limit():
    motion = Motion(max_speed=60.0)
    motion.gaze[NECK_PAN] = 60.0
    pose, _ = motion.step(0.1, 0.1)
    assert math.isclose(pose[NECK_PAN], 6.0)


def test_unknown_gesture_rejected():
    assert not Motion().set_gesture("dance", 0.0)


def test_look_error_optical_frame():
    # 오른쪽 앞 1m, 0.5m 오른쪽 → 오른쪽(-)으로 약 27°
    pan, tilt = look_error((0.5, 0.0, 1.0), "camera_color_optical_frame")
    assert math.isclose(pan, -math.degrees(math.atan2(0.5, 1.0)))
    assert abs(tilt) < 1e-9
    # 카메라보다 아래 → 숙임(+)
    _, tilt = look_error((0.0, 0.5, 1.0), "camera_color_optical_frame")
    assert tilt > 0
    assert look_error((math.nan, 0, 1), "camera_color_optical_frame") is None
    assert look_error((0, 0, math.inf), "camera_color_optical_frame") is None   # inf도 위치 모름


def test_pick_person():
    near, far, lost = ("a", (0.0, 0.0, 1.0)), ("b", (0.0, 0.0, 3.0)), ("c", (math.nan, math.nan, math.nan))
    assert pick_person([far, near, lost], "") == near[1]          # 대상 없음 → 가장 가까운 사람
    assert pick_person([far, near], "b") == far[1]                # 대상이 있으면 멀어도 그 사람
    assert pick_person([near], "b") is None                       # 대상이 안 보이면 다른 사람을 보지 않음
    assert pick_person([lost, ("d", (0.0, math.nan, 2.0))], "") is None   # 위치 모름(NaN)은 건너뜀
    assert pick_person([("e", (math.inf, 0.0, 0.0)), near], "") == near[1]   # inf도 건너뜀
    assert pick_person([], "") is None


def test_follow_turns_toward_person_and_stays_in_limits():
    motion = Motion()
    motion.set_gaze("follow", 0.0)
    t = 0.0
    for _ in range(300):
        motion.see((40.0 - motion.current[NECK_PAN], 0.0))   # 사람이 왼쪽 40°에 가만히 있음
        t += 1 / 30
        motion.step(t, 1 / 30)
    assert abs(motion.current[NECK_PAN] - 40.0) < 3

    motion.see((500.0, 0.0))
    assert motion.gaze[NECK_PAN] <= LIMITS[NECK_PAN][1]


def test_search_sweeps_without_jump():
    motion = Motion()
    motion.gaze[NECK_PAN] = 20.0
    motion.current[NECK_PAN] = 20.0
    motion.set_gaze("search", 0.0)
    assert abs(motion.target(0.0)[NECK_PAN] - 20.0) < 0.5
    _, peak = run(motion, 0.0, 10.0)
    assert peak[NECK_PAN][0] < -40 and peak[NECK_PAN][1] > 40
