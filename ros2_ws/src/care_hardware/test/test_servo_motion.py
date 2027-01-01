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


OPT = "camera_color_optical_frame"


def test_pick_person():
    near, far, lost = ("a", (0.0, 0.0, 1.0)), ("b", (0.0, 0.0, 3.0)), ("c", (math.nan, math.nan, math.nan))
    assert pick_person([far, near, lost], "", OPT) == near[1]          # 대상 없음 → 가장 가까운 사람
    assert pick_person([far, near], "b", OPT) == far[1]                # 대상이 있으면 멀어도 그 사람
    assert pick_person([near], "b", OPT) is None                       # 대상이 안 보이면 다른 사람을 보지 않음
    assert pick_person([lost, ("d", (0.0, math.nan, 2.0))], "", OPT) is None   # 위치 모름(NaN)은 건너뜀
    assert pick_person([("e", (math.inf, 0.0, 0.0)), near], "", OPT) == near[1]   # inf도 건너뜀
    assert pick_person([], "", OPT) is None


def test_pick_person_skips_unusable_positions_in_both_branches():
    far = ("a", (0.0, 0.0, 3.0))
    zero, behind = ("z", (0.0, 0.0, 0.0)), ("k", (0.0, 0.0, -1.0))   # 기본값 (0,0,0), 카메라 뒤
    assert pick_person([zero, behind, far], "", OPT) == far[1]          # 더 가까워도 못 보는 위치는 고르지 않음
    lost_a = ("a", (math.nan, math.nan, math.nan))
    assert pick_person([lost_a, far], "a", OPT) == far[1]               # 같은 ID의 뒤쪽 정상 좌표를 고름
    assert pick_person([lost_a], "a", OPT) is None                      # 대상이 있어도 NaN은 None
    # ROS 기본 프레임(x 앞)에서는 x가 앞 거리
    assert pick_person([("a", (2.0, 0.0, 0.0))], "", "base_link") == (2.0, 0.0, 0.0)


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


def follow_person(motion, person, start, seconds, dt=1 / 30):
    """머리 카메라로 몸 기준 person(pan, tilt)°에 가만히 있는 사람을 보며 움직인다. 지나온 자세 목록."""
    t, poses = start, []
    while t < start + seconds:
        motion.see((person[0] - motion.current[NECK_PAN], person[1] - motion.current[NECK_TILT]))
        t += dt
        pose, _ = motion.step(t, dt)
        poses.append(pose)
    return poses


def test_follow_keeps_nod_and_does_not_jump_after():
    motion = Motion()
    motion.set_gaze("follow", 0.0)
    before = follow_person(motion, (0.0, 5.0), 0.0, 5.0)[-1][NECK_TILT]   # 먼저 사람을 바라봄 (데드밴드 안)
    gaze_before = dict(motion.gaze)
    motion.set_gesture("nod", 5.0)
    poses = follow_person(motion, (0.0, 5.0), 5.0, gesture_length("nod") + 2.0)
    assert max(p[NECK_TILT] for p in poses) > before + 14       # 끄덕임(15°)이 시선에 지워지지 않음
    assert abs(motion.gaze[NECK_TILT] - gaze_before[NECK_TILT]) < 1.0   # 시선 자체는 그대로
    assert abs(poses[-1][NECK_TILT] - before) < 0.5             # 끝난 뒤 원래 자리로 돌아옴
    assert min(p[NECK_TILT] for p in poses) > before - 0.5      # 위로 튀지 않음


def test_follow_keeps_droop():
    motion = Motion()
    motion.set_gaze("follow", 0.0)
    follow_person(motion, (0.0, 0.0), 0.0, 2.0)
    motion.set_gesture("droop", 2.0)
    poses = follow_person(motion, (0.0, 0.0), 2.0, 4.0)
    assert poses[-1][NECK_TILT] > 10                            # 따라보는 중에도 고개가 처져 있음


def test_droop_again_does_not_restart():
    motion = Motion()
    motion.set_gesture("droop", 0.0)
    run(motion, 0.0, 1.0)
    motion.set_gesture("droop", 1.0)                            # 진행 중 다시 받음
    pose, peak = run(motion, 1.0, 3.0)
    held = pose[NECK_TILT]
    assert held > 10
    motion.set_gesture("droop", 4.0)                            # 유지 중 다시 받음
    pose, peak = run(motion, 4.0, 2.0)
    assert peak[NECK_TILT][0] > held - 0.5                      # 0° 쪽으로 올라가지 않음
    motion.set_gesture("nod", 6.0)                              # 다른 몸짓이 오면 풀림
    assert motion.held == {}


def test_hold_stops_where_head_is():
    motion = Motion(max_speed=60.0)
    motion.set_gaze("follow", 0.0)
    motion.see((50.0, 0.0))                                     # 왼쪽 50° 쪽으로 출발
    run(motion, 0.0, 0.2)
    moving_at = motion.current[NECK_PAN]
    motion.set_gaze("hold", 0.2)
    pose, _ = run(motion, 0.2, 1.0)
    assert abs(pose[NECK_PAN] - moving_at) < 0.5                # 이전 목표까지 가지 않고 그 자리에 멈춤


def test_long_pause_does_not_jump():
    motion = Motion(max_speed=60.0)
    motion.gaze[NECK_PAN] = 60.0
    pose, velocity = motion.step(2.0, 2.0)                      # Orin이 2초 멈췄다 돌아옴
    assert math.isclose(pose[NECK_PAN], 6.0)                    # 0.1초만큼만 움직임
    pose, _ = motion.step(2.0, -1.0)
    assert math.isclose(pose[NECK_PAN], 6.0)                    # 음수 dt는 0으로


def test_bad_speed_rejected():
    for bad in (0.0, -5.0):
        try:
            Motion(max_speed=bad)
        except ValueError:
            continue
        raise AssertionError(f"max_speed={bad}를 받아들임")


def test_neck_target_moves_hold_and_search_but_not_follow():
    for mode in ("hold", "search"):
        motion = Motion()
        motion.set_gaze(mode, 0.0)
        for i in range(20):
            motion.aim(20.0, -10.0, i * 0.1)
            pose, _ = run(motion, i * 0.1, 0.1)
        assert abs(pose[NECK_PAN] - 20) < 1 and abs(pose[NECK_TILT] + 10) < 1, mode
    motion = Motion()
    motion.set_gaze("follow", 0.0)
    motion.aim(20.0, 0.0, 0.0)
    assert run(motion, 0.0, 0.4)[0][NECK_PAN] == 0


def test_search_sweeps_again_when_the_neck_target_stops():
    motion = Motion()
    motion.set_gaze("search", 0.0)
    for i in range(10):
        motion.aim(30.0, 0.0, i * 0.1)
        run(motion, i * 0.1, 0.1)
    pose, peak = run(motion, 1.0, 9.0)
    assert peak[NECK_PAN][0] < -45 and peak[NECK_PAN][1] > 45


def test_neck_target_is_clamped_and_ignores_nan():
    motion = Motion()
    motion.aim(200.0, 200.0, 0.0)
    assert motion.gaze[NECK_PAN] == LIMITS[NECK_PAN][1] and motion.gaze[NECK_TILT] == LIMITS[NECK_TILT][1]
    motion.aim(math.nan, 0.0, 0.1)
    assert motion.gaze[NECK_PAN] == LIMITS[NECK_PAN][1]
