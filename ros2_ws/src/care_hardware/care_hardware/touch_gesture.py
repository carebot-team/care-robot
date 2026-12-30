"""터치 프레임으로 톡·쓰다듬기·손 대기를 판정한다 (docs/serial_protocol.md 3.3장 [합의] 판정 위치).

ROS에 의존하지 않는다. 기준값은 부품 도착 후 맞출 수 있게 모두 생성자 인자(ROS 파라미터)로 받는다.

한 번 닿은 동안(contact) 판정은 한 번만 낸다 (Touch.msg: "판정되는 순간 한 번").
- 쓰다듬기: 몸통은 서로 다른 전극을 stroke_min_electrodes개 이상 지나감, 머리는 손가락이 stroke_min_px 이상 움직임
- 손 대기: 쓰다듬기 없이 hold_s 이상 닿아 있음
- 톡: 쓰다듬기·손 대기로 판정되기 전에 tap_max_s 안에 뗌
- 기본값은 tap_max_s = hold_s라 어떤 길이로 만져도 셋 중 하나가 나온다.
  tap_max_s를 더 짧게 주면 그 사이 길이로 닿았다 뗀 것은 아무것도 내지 않는다
- 뗌: 몸통 electrodes=0, 머리 event=뗌, 또는 release_timeout_s 동안 프레임이 안 옴 (뗌 프레임 유실 대비)
"""

import math
from dataclasses import dataclass


@dataclass
class Gesture:
    part: str          # "head" / "body"
    gesture: str       # "tap" / "stroke" / "hold"
    start: float       # 터치가 시작된 시각 (처음 닿은 프레임을 받은 시각)
    duration: float    # 판정 순간까지 닿아 있던 시간 (초)


class TouchClassifier:
    def __init__(self, part, tap_max_s=1.2, hold_s=1.2, release_timeout_s=0.5,
                 stroke_min_electrodes=3, stroke_min_px=120.0):
        self.part = part
        self.tap_max_s = tap_max_s
        self.hold_s = hold_s
        self.release_timeout_s = release_timeout_s
        self.stroke_min_electrodes = stroke_min_electrodes
        self.stroke_min_px = stroke_min_px
        self._reset()

    def _reset(self):
        self.active = False
        self.start = None
        self.last_frame_at = None
        self.judged = False
        self.electrodes_seen = 0
        self.last_xy = None
        self.path_px = 0.0

    # ---- 프레임 입력 (각각 판정이 나면 Gesture, 아니면 None) ----

    def body_frame(self, electrodes, now):
        if electrodes == 0:
            return self._release(now)
        result = None
        if not self.active:
            self._begin(now)
        self.last_frame_at = now
        self.electrodes_seen |= electrodes
        if (not self.judged
                and bin(self.electrodes_seen).count("1") >= self.stroke_min_electrodes):
            result = self._judge("stroke", now)
        return result or self.tick(now)

    def head_frame(self, event, x, y, now):
        if event not in (0, 1, 2):
            return None  # 모르는 event 값
        if event == 2:  # 뗌
            if not self.active:
                return None
            self._move(x, y)
            if not self.judged and self.path_px >= self.stroke_min_px:
                # 뗌 프레임의 이동까지 더해 쓰다듬기 기준을 넘은 빠른 쓰다듬기
                result = self._judge("stroke", now)
                self._reset()
                return result
            return self._release(now)
        result = None
        if event == 0 and self.active:
            # 앞 터치의 뗌 프레임을 놓친 채 새로 닿음: 앞 터치를 마지막 프레임 시각에 끝내고 새로 시작
            result = self._release(self.last_frame_at)
        if not self.active:
            self._begin(now)
            self.last_xy = (x, y)
        else:
            self._move(x, y)
        self.last_frame_at = now
        if not self.judged and self.path_px >= self.stroke_min_px:
            result = result or self._judge("stroke", now)
        return result or self.tick(now)

    def tick(self, now):
        """주기적으로 불러 손 대기 판정과 뗌 타임아웃을 처리한다."""
        if not self.active:
            return None
        if now - self.last_frame_at > self.release_timeout_s:
            # 뗌 프레임을 놓쳤다. 마지막 프레임 시각을 뗀 시각으로 본다
            return self._release(self.last_frame_at)
        if not self.judged and now - self.start >= self.hold_s:
            return self._judge("hold", now)
        return None

    # ---- 내부 ----

    def _begin(self, now):
        self._reset()
        self.active = True
        self.start = now
        self.last_frame_at = now

    def _move(self, x, y):
        if self.last_xy is not None:
            self.path_px += math.hypot(x - self.last_xy[0], y - self.last_xy[1])
        self.last_xy = (x, y)

    def _judge(self, gesture, now):
        self.judged = True
        return Gesture(self.part, gesture, self.start, now - self.start)

    def _release(self, now):
        if not self.active:
            return None
        result = None
        duration = now - self.start
        if not self.judged:
            if duration >= self.hold_s:
                result = self._judge("hold", now)
            elif duration <= self.tap_max_s:
                result = self._judge("tap", now)
        self._reset()
        return result
