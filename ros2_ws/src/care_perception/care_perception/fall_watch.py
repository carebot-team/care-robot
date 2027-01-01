"""한 사람의 낙상 규칙 결과를 보고 언제 알릴지 정한다. ROS 없이 시험할 수 있다.

pose_fall_runtime이 사람마다 낸 상태를 프레임마다 넣는다. 여러 명이면 사람마다 하나씩 둔다.
"""

import math

SUSPECT, CONFIRMED = "suspect", "confirmed"     # FallEvent.SUSPECT, FallEvent.CONFIRMED와 같음
STAY_DOWN_S = 5.0             # 거리를 못 잰 낙상은 이만큼 누워 있을 때만 알림 (숙였다 일어나는 것과 구분)
LYING_DEG = 60.0              # fall_response의 LYING_DEG와 같음
ROSE_S = 1.0                  # 이만큼 누운 자세가 아니면 일어난 것으로 봄
UNMEASURED_CONFIDENCE = 0.6   # 떨어진 거리를 재지 못한 낙상 (fall_response의 ALERT_CONFIDENCE보다 낮고, 누운 이유를 모를 때의 0.5보다 높게)


def fall_position(status):
    position = (status["depth_x_m"], status["depth_y_m"], status["depth_m"])
    if not all(value is not None and math.isfinite(value) for value in position) or position[2] <= 0:
        return (math.nan, math.nan, math.nan)
    return position


def fallen_angle(persons, key):
    """여러 명이 보일 때 낙상을 알린 사람(key)의 상체 기울기. 모르면 None.

    그 사람이 가려져 있으면 옆에 서 있는 사람의 자세를 대신 보내지 않는다. 일어난 것으로 잘못 보게 된다.
    오래 가려져 번호가 새로 바뀌었으면 누워 있는 사람을 그 사람으로 본다.
    """
    if key is None:
        return None
    for person in persons:
        if person["key"] == key:
            return person["torso_angle"]
    lying = [p["torso_angle"] for p in persons if p["torso_angle"] is not None and p["torso_angle"] >= LYING_DEG]
    return max(lying, default=None)


class FallWatch:
    def __init__(self, hold_seconds, log=lambda text: None):
        self.hold_seconds = hold_seconds    # MotionFallTracker가 낙상으로 보기까지 기다린 시간
        self.log = log
        self.reset()

    def reset(self):
        """괜찮다고 한 뒤 다시 쓰러지면 새 낙상으로 알리게 처음부터 본다."""
        self.last_fall_evidence = self.last_depth_evidence = float("-inf")
        self.down_since = None        # 거리를 못 잰 낙상이 진짜인지 지켜보기 시작한 때
        self.down_at = 0.0            # 마지막으로 누운 자세로 보인 때
        self.last_level = None

    def step(self, status, now):
        """이번 프레임에 알릴 (단계, 신뢰도) 목록과, 낙상 규칙의 경고를 지워야 하는지."""
        if self.down_since is not None:
            watching, events, dismiss = self._watch_down(status, now)
            if watching:
                return events, dismiss
        if not status["visible"]:
            self.last_fall_evidence = self.last_depth_evidence = float("-inf")
            if status["state"] != "FALL SUSPECT":
                self.last_level = None
            return [], False

        # 다른 사람과 겹쳐 보이면 관절과 거리가 섞일 수 있어 거리로 확인한 것으로 치지 않는다
        depth_confirmed = status["depth_confirmed"] and not status["crowded"]
        if status["rapid_motion"] and (depth_confirmed or not status["depth_valid"] or status["crowded"]):
            self.last_fall_evidence = now
            if depth_confirmed:
                self.last_depth_evidence = now
        if status["state"] != "FALL SUSPECT":
            self.last_level = None
            return [], False
        if self.last_level == CONFIRMED:
            return [], False
        duration = self.hold_seconds + 0.6
        confirmed = now - self.last_fall_evidence <= duration
        if confirmed and now - self.last_depth_evidence > duration:
            # 카메라에 가까우면 골반이 화면 밖이라 거리를 못 재고, 몸을 숙이기만 해도 낙상처럼 보인다.
            # 거리로 확인하지 못한 낙상은 계속 누워 있는지 지켜본 뒤 안부만 묻고, 가족에게는 알리지 않게 신뢰도를 낮춘다.
            self.down_since = now - self.hold_seconds
            self.down_at = now
            return [], False
        events = [] if self.last_level is not None else [(SUSPECT, 0.5)]
        if confirmed:
            events.append((CONFIRMED, 1.0))
        self.last_level = CONFIRMED if confirmed else SUSPECT
        return events, False

    def _watch_down(self, status, now):
        """거리를 못 잰 낙상을 지켜본다. (계속 지켜보거나 여기서 끝냈는지, 알릴 것, 경고를 지울지)"""
        if status["rapid_motion"] and status["depth_confirmed"] and not status["crowded"]:
            self.down_since = None          # 거리로 확인되면 기다리지 않고 바로 알린다
            return False, [], False
        # 사람이 안 보이면 화면 아래로 쓰러졌을 수 있어 일어났다고 보지 않는다
        if status["visible"]:
            if status["fall_like"]:
                self.down_at = now
            elif now - self.down_at > ROSE_S:
                self.log(f"낙상 아님 · {now - self.down_since:.1f}초 만에 일어남")
                self.down_since = None
                self.last_fall_evidence = self.last_depth_evidence = float("-inf")
                return True, [], True
        if now - self.down_since >= STAY_DOWN_S:
            self.down_since = None
            self.last_level = CONFIRMED
            return True, [(SUSPECT, 0.5), (CONFIRMED, UNMEASURED_CONFIDENCE)], False
        return True, [], False
