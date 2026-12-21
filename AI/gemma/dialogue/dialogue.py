"""Short-lived text turns only. Never import conversation from previous sessions."""

import re
import time
from collections import deque


class Dialogue:
    rules = (
        " 사용자가 일정을 정정하면 새 내용을 그대로 확인해 주세요. 외부 일정 변경을 제안하거나 실행하지 마세요. 이전 대화는 맥락으로만 사용하세요. 사용자가 고친 내용과 최신 질문을 우선하고, "
        "그것이나 순번은 직전 대화에서 찾아 구체적으로 답하세요. 새 주제에는 이전 내용을 덧붙이지 마세요."
    )

    def __init__(self):
        self.turns = deque(maxlen=3)
        self.last = None

    def clear(self, guide):
        self.turns.clear()
        self.last = None
        guide.previous = guide.last_was_opening = False

    def prepare(self, q, guide, scene=False):
        text = re.sub(r"\s+", "", q)
        if (
            scene
            or self.last is None
            or not 0 <= time.monotonic() - self.last < 180
            or re.match(
                r"^(?:모비야[,，]?)?(?:새대화|다른주제로|주제바꾸|화제바꾸|다른얘기|(?:이전|앞|방금)(?:대화|내용|얘기|말)(?:은|는|을|를)?잊|처음부터다시시작)",
                text,
            )
        ):
            self.clear(guide)
        return [
            dict(role=role, content=s)
            for pair in self.turns
            for role, s in zip(("user", "assistant"), pair)
        ]

    def commit(self, q, gen, play):
        finish = gen.get("finish")
        if finish is None and isinstance(gen.get("raw"), dict):
            finish = gen["raw"]["choices"][0]["finish_reason"]
        if (
            play.get("exit") != 0
            or play.get("expired")
            or finish != "stop"
            or not gen["text"].strip()
        ):
            return False
        self.turns.append((q, gen["text"]))
        self.last = time.monotonic()
        while sum(len(q) + len(a) for q, a in self.turns) > 550:
            self.turns.popleft()
        return bool(self.turns)
