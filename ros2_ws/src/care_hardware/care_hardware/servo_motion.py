"""목·팔 서보 6개의 움직임 계산. ROS 없이 시험할 수 있게 노드(servo_node.py)와 나눴다.

각도는 모두 도(°). 노드가 /joint_states로 보낼 때만 라디안으로 바꾼다.
관절 이름·범위·몸짓 각도는 부품 도착 전 [가정] 값이다. 실물·URDF가 정해지면 여기 숫자만 고친다.
"""

import math

NECK_PAN = "neck_pan_joint"          # 고개 좌우. + = 로봇 왼쪽 (ROS 기준 z축 반시계)
NECK_TILT = "neck_tilt_joint"        # 고개 끄덕임. + = 아래로 숙임 (cad/assembly.scad의 nod와 같은 방향)
L_ARM_PITCH = "left_arm_pitch_joint"     # 어깨 1축: 팔을 앞뒤로. + = 앞으로 듦
L_ARM_ROLL = "left_arm_roll_joint"       # 어깨 2축: 팔을 옆으로 벌림. + = 바깥으로
R_ARM_PITCH = "right_arm_pitch_joint"
R_ARM_ROLL = "right_arm_roll_joint"

JOINTS = (NECK_PAN, NECK_TILT, L_ARM_PITCH, L_ARM_ROLL, R_ARM_PITCH, R_ARM_ROLL)
NECK = (NECK_PAN, NECK_TILT)

# [가정] 움직일 수 있는 범위 (최소, 최대). 끄덕임은 06 머리 프레임 nod_up 20°, nod_down 30°
LIMITS = {
    NECK_PAN: (-60.0, 60.0),
    NECK_TILT: (-20.0, 30.0),
    L_ARM_PITCH: (-30.0, 90.0),
    L_ARM_ROLL: (0.0, 60.0),
    R_ARM_PITCH: (-30.0, 90.0),
    R_ARM_ROLL: (0.0, 60.0),
}

HOME = {name: 0.0 for name in JOINTS}

# 몸짓: (시각 초, {관절: 각도}) 키프레임. 사이는 직선으로 잇는다.
# 목 관절 값은 시선 방향에 더하는 차이값이고, 팔 관절 값은 그대로 쓰는 각도다.
# hold=True면 끝난 뒤에도 마지막 자세를 유지한다 (다음 몸짓이 올 때까지).
GESTURES = {
    "nod": {"frames": [(0.0, {NECK_TILT: 0}), (0.3, {NECK_TILT: 15}), (0.6, {NECK_TILT: 0}),
                       (0.9, {NECK_TILT: 15}), (1.2, {NECK_TILT: 0})]},
    "shake": {"frames": [(0.0, {NECK_PAN: 0}), (0.3, {NECK_PAN: 20}), (0.7, {NECK_PAN: -20}),
                         (1.1, {NECK_PAN: 20}), (1.5, {NECK_PAN: 0})]},
    "wave": {"frames": [(0.0, {R_ARM_PITCH: 0, R_ARM_ROLL: 0}),
                        (0.5, {R_ARM_PITCH: 60, R_ARM_ROLL: 45}),
                        (0.8, {R_ARM_PITCH: 60, R_ARM_ROLL: 20}),
                        (1.1, {R_ARM_PITCH: 60, R_ARM_ROLL: 45}),
                        (1.4, {R_ARM_PITCH: 60, R_ARM_ROLL: 20}),
                        (1.7, {R_ARM_PITCH: 60, R_ARM_ROLL: 45}),
                        (2.2, {R_ARM_PITCH: 0, R_ARM_ROLL: 0})]},
    # 몸짓 속도는 Motion.max_speed(기본 120°/s)보다 느리게 짠다. 빠르면 끝까지 못 가고 돌아온다
    "flap": {"frames": [(0.0, {L_ARM_ROLL: 0, R_ARM_ROLL: 0}),
                        (0.35, {L_ARM_ROLL: 35, R_ARM_ROLL: 35}), (0.7, {L_ARM_ROLL: 5, R_ARM_ROLL: 5}),
                        (1.05, {L_ARM_ROLL: 35, R_ARM_ROLL: 35}), (1.4, {L_ARM_ROLL: 5, R_ARM_ROLL: 5}),
                        (1.75, {L_ARM_ROLL: 35, R_ARM_ROLL: 35}), (2.1, {L_ARM_ROLL: 0, R_ARM_ROLL: 0})]},
    "droop": {"frames": [(0.0, {L_ARM_PITCH: 0, R_ARM_PITCH: 0, NECK_TILT: 0}),
                         (1.5, {L_ARM_PITCH: -20, R_ARM_PITCH: -20, NECK_TILT: 15})],
              "hold": True},
}

SEARCH_PAN = 50.0       # 사람 찾기: 좌우로 훑는 폭
SEARCH_PERIOD = 8.0     # 한 번 왕복하는 시간 (초)
SEARCH_TILT = 15.0      # 찾을 때는 조금 아래를 봄 (쓰러진 사람)
FOLLOW_GAIN = 0.5       # 쳐다보기: 한 번에 오차의 몇 배만큼 따라갈지 (흔들림 방지)
FOLLOW_DEADBAND = 2.0   # 이보다 작은 오차는 무시 (도)
NECK_TARGET_KEEP = 0.5  # 정책 노드가 보낸 목 각도를 쓰는 시간 (초). 끊기면 원래 hold, search로 돌아감
MAX_DT = 0.1            # 한 번에 계산하는 시간 상한 (초). Orin이 잠깐 멈췄다 돌아와도 크게 꺾이지 않게


def clamp(name, value):
    low, high = LIMITS[name]
    return max(low, min(high, value))


def sample(frames, t):
    """키프레임을 t초 시점에서 읽는다. 관절별로 그 관절이 나오는 키프레임끼리만 잇는다."""
    pose = {}
    names = {n for _, values in frames for n in values}
    for name in names:
        points = [(time, values[name]) for time, values in frames if name in values]
        if t <= points[0][0]:
            pose[name] = points[0][1]
            continue
        pose[name] = points[-1][1]
        for (t0, v0), (t1, v1) in zip(points, points[1:]):
            if t0 <= t <= t1:
                pose[name] = v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v1
                break
    return pose


def gesture_length(name):
    return GESTURES[name]["frames"][-1][0] if name in GESTURES else 0.0


def look_error(position, frame_id):
    """카메라 기준 사람 위치 → (좌우 오차, 위아래 오차) 도. 고개를 그만큼 더 돌리면 사람이 가운데 온다.

    *_optical_frame이면 x 오른쪽·y 아래·z 앞 (D435 color), 아니면 ROS 기본 x 앞·y 왼쪽·z 위.
    위치를 모르면(NaN·inf, 뒤쪽) None.
    """
    x, y, z = position
    if not all(math.isfinite(v) for v in (x, y, z)):
        return None
    if "optical" in frame_id:
        forward, left, up = z, -x, -y
    else:
        forward, left, up = x, y, z
    if forward <= 0.05:
        return None
    pan = math.degrees(math.atan2(left, forward))
    tilt = math.degrees(math.atan2(-up, math.hypot(forward, left)))  # 아래가 +
    return pan, tilt


def pick_person(people, target_id, frame_id):
    """쳐다볼 사람의 위치. people은 (person_id, (x, y, z)) 목록, frame_id는 그 좌표의 기준 프레임.

    쳐다볼 수 있는 위치(look_error가 None이 아님: 값이 정상이고 카메라 앞)만 후보로 삼는다.
    target_id가 있으면 그 사람만 본다. 안 보이면 None (다른 사람에게 고개를 돌리지 않음).
    target_id가 비었으면 후보 중 가장 가까운 사람.
    """
    known = [(pid, pos) for pid, pos in people if look_error(pos, frame_id) is not None]
    if target_id:
        return next((pos for pid, pos in known if pid == target_id), None)
    return min((pos for _, pos in known), key=lambda pos: math.hypot(*pos), default=None)


class Motion:
    """목표 자세를 정하고, 속도 제한을 지키며 현재 자세를 목표 쪽으로 옮긴다."""

    def __init__(self, max_speed=120.0):
        if not max_speed > 0:
            raise ValueError(f"max_speed는 0보다 커야 합니다 (받은 값 {max_speed})")
        self.max_speed = max_speed               # 도/초. STS3215 무부하 약 300°/s보다 낮게
        self.current = dict(HOME)
        self.gaze_mode = "hold"
        self.gaze = {NECK_PAN: 0.0, NECK_TILT: 0.0}   # 시선이 정한 목 방향 (몸짓 전)
        self.gesture = "none"
        self.gesture_start = 0.0
        self.held = {}                            # hold 몸짓이 끝난 뒤 남는 자세
        self.held_name = "none"                   # held를 만든 몸짓 이름
        self.pose = {}                            # 지금 몸짓이 정한 자세 (목은 차이값)
        self.search_start = 0.0
        self.neck_target_until = -math.inf        # 정책 노드의 목 각도를 따르는 중이면 그 끝 시각

    # ---- 명령 ----
    def set_gesture(self, name, now):
        """몸짓 시작. 모르는 이름이면 False. none이면 팔을 내리고 남은 자세를 푼다."""
        if name not in GESTURES and name != "none":
            return False
        if GESTURES.get(name, {}).get("hold") and name in (self.gesture, self.held_name):
            # 같은 유지 몸짓(droop)이 진행 중이거나 이미 유지 중이면 처음(0°)부터 다시 하지 않는다
            return True
        self.gesture = name
        self.gesture_start = now
        self.held = {}
        self.held_name = "none"
        return True

    def set_gaze(self, mode, now):
        if mode not in ("follow", "search", "hold"):
            return False
        if mode != self.gaze_mode:
            # 모드가 바뀌면 이전 목표가 아니라 지금 고개 방향(몸짓 차이값을 뺀 것)에서 시작한다.
            # hold면 그 자리에 멈추고, search면 그 방향에서 훑기를 시작한다
            self.gaze = {n: clamp(n, self.current[n] - self.pose.get(n, 0.0)) for n in NECK}
        if mode == "search" and self.gaze_mode != "search":
            self.sweep_from_here(now)
        self.gaze_mode = mode
        return True

    def sweep_from_here(self, now):
        """지금 고개 방향에서 훑기를 시작해 갑자기 꺾이지 않게 한다."""
        start = math.asin(max(-1.0, min(1.0, self.gaze[NECK_PAN] / SEARCH_PAN)))
        self.search_start = now - start * SEARCH_PERIOD / (2 * math.pi)

    def see(self, error):
        """쳐다보기 모드에서 사람 방향 오차(look_error 결과)를 받아 시선을 옮긴다."""
        if self.gaze_mode != "follow" or error is None:
            return
        for name, value in zip(NECK, error):
            # 카메라가 머리에 있어 오차는 지금 머리 각도(몸짓 포함) 기준이다.
            # 몸 기준 사람 방향 = current + value. 시선(몸짓 전)과의 차이로 옮기면 끄덕이는 중에도 시선이 흔들리지 않는다
            diff = self.current[name] + value - self.gaze[name]
            if abs(diff) > FOLLOW_DEADBAND:
                self.gaze[name] = clamp(name, self.gaze[name] + FOLLOW_GAIN * diff)

    def aim(self, pan, tilt, now):
        """정책 노드(/robot/neck_target)가 정한 목 각도(도)를 따른다. 쳐다보기(follow)는 사람 위치로 직접 하므로 쓰지 않는다."""
        if self.gaze_mode == "follow" or not (math.isfinite(pan) and math.isfinite(tilt)):
            return
        self.neck_target_until = now + NECK_TARGET_KEEP
        for name, value in zip(NECK, (pan, tilt)):
            # 목표는 지금 머리 각도(몸짓 포함)에서 조금 옮긴 값이라 see()처럼 몸짓의 차이값을 뺀다
            self.gaze[name] = clamp(name, value - self.pose.get(name, 0.0))

    # ---- 계산 ----
    def target(self, now):
        if self.gaze_mode == "search" and now < self.neck_target_until:
            self.sweep_from_here(now)   # 끊기면 보던 방향에서 이어서 훑는다
        elif self.gaze_mode == "search":
            phase = 2 * math.pi * (now - self.search_start) / SEARCH_PERIOD
            self.gaze = {NECK_PAN: SEARCH_PAN * math.sin(phase), NECK_TILT: SEARCH_TILT}

        pose = dict(self.held)
        if self.gesture in GESTURES:
            t = now - self.gesture_start
            pose.update(sample(GESTURES[self.gesture]["frames"], t))
            if t >= gesture_length(self.gesture):
                if GESTURES[self.gesture].get("hold"):
                    self.held = dict(pose)
                    self.held_name = self.gesture
                self.gesture = "none"
        self.pose = pose

        goal = {}
        for name in JOINTS:
            if name in NECK:
                goal[name] = self.gaze[name] + pose.get(name, 0.0)
            else:
                goal[name] = pose.get(name, HOME[name])
            goal[name] = clamp(name, goal[name])
        return goal

    def step(self, now, dt):
        """dt초 동안 움직인 뒤의 자세와 속도(도/초)."""
        dt = min(max(dt, 0.0), MAX_DT)
        goal = self.target(now)
        velocity = {}
        limit = self.max_speed * dt
        for name in JOINTS:
            delta = max(-limit, min(limit, goal[name] - self.current[name]))
            self.current[name] += delta
            velocity[name] = delta / dt if dt > 0 else 0.0
        return dict(self.current), velocity
