"""터치·몸 사건 → 표정·몸짓 규칙. ROS에 의존하지 않는다.

나중에 강화학습 정책으로 바꿀 때는 RulePolicy와 같은 react(event, now) / idle(now)을 가진
클래스를 만들어 touch_emotion 노드의 policy만 바꾸면 된다.

face는 docs/serial_protocol.md 3.2.1 표정 번호표의 이름, gesture는 Expression.msg의 6종
(none, nod, shake, wave, flap, droop) 안에서만 고른다.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Reaction:
    face: str
    gesture: str
    hold_s: float  # 이만큼 새 사건이 없으면 neutral로 돌아간다


# (종류, 부위 또는 사건) → 반응
# 만지면(톡, 손 대기) 웃고, 쓰다듬으면 하트
RULES = {
    ("touch", "body", "stroke"): Reaction("love", "flap", 6.0),
    ("touch", "head", "stroke"): Reaction("love", "nod", 6.0),
    ("touch", "body", "tap"): Reaction("happy", "none", 3.0),
    ("touch", "head", "tap"): Reaction("happy", "nod", 3.0),
    ("touch", "body", "hold"): Reaction("happy", "none", 6.0),
    ("touch", "head", "hold"): Reaction("happy", "none", 6.0),
    ("body", "lifted"): Reaction("surprised", "flap", 5.0),
    ("body", "put_down"): Reaction("neutral", "none", 0.0),
    ("body", "tilted"): Reaction("worried", "droop", 5.0),
}

# 짧은 시간에 쓰다듬기가 이어지면 팔을 파닥이고 하트를 더 오래 보여 준다
STROKE_STREAK_WINDOW_S = 15.0
STROKE_STREAK_COUNT = 3
STREAK_REACTION = Reaction("love", "flap", 8.0)

NEUTRAL = Reaction("neutral", "none", 0.0)


class RulePolicy:
    def __init__(self):
        self.current = NEUTRAL
        self.until = None
        self.strokes = []

    def react(self, event, now):
        """event: ("touch", part, gesture) 또는 ("body", kind). 바꿀 표정이 있으면 Reaction, 없으면 None."""
        reaction = RULES.get(event)
        if reaction is None:
            return None
        if event[0] == "touch" and event[2] == "stroke":
            self.strokes = [t for t in self.strokes if now - t <= STROKE_STREAK_WINDOW_S]
            self.strokes.append(now)
            if len(self.strokes) >= STROKE_STREAK_COUNT:
                reaction = STREAK_REACTION
        return self._set(reaction, now)

    def idle(self, now):
        """주기적으로 부른다. 표정을 유지할 시간이 지나면 neutral을 돌려준다."""
        if self.until is not None and now >= self.until:
            return self._set(NEUTRAL, now)
        return None

    def _set(self, reaction, now):
        self.until = now + reaction.hold_s if reaction.hold_s > 0 else None
        if reaction == self.current and reaction.gesture == "none":
            return None  # 같은 표정이면 다시 보내지 않고 시간만 늘린다
        self.current = reaction
        return reaction
