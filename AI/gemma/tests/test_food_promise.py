"""로봇이 몸으로 못 하는 음식 약속을 권하는 말로 바꾸는지 확인한다. robot_runtime은 카메라 모듈이 필요해 규칙만 꺼내 본다."""

from pathlib import Path
import re
import unittest

SOURCE = (Path(__file__).resolve().parents[2] / "orin/robot_runtime.py").read_text(encoding="utf-8")
RULES = {"re": re}
exec(re.search(r"^COOK_PROMISE = .*?(?=^THING_TALK)", SOURCE, re.S | re.M).group(0), RULES)
offer_only = RULES["offer_only"]


class FoodPromise(unittest.TestCase):
    def test_promises_become_suggestions(self):   # 앞의 두 개는 2026-12-30 실제로 한 말
        for said, wanted in (
            ("따뜻한 국물이 생각나시나요? 곰탕이나 소고기 무국을 끓여 드릴까요?",
             "따뜻한 국물이 생각나시나요? 곰탕이나 소고기 무국 어떠세요?"),
            ("오늘 저녁 식사로 따뜻한 국을 드릴까요?", "오늘 저녁 식사로 따뜻한 국 어떠세요?"),
            ("제가 죽을 만들어 드릴게요.", "죽 어떠세요?"),
            ("식사를 준비해 드릴게요.", "식사 어떠세요?"),
        ):
            self.assertEqual(offer_only(said), wanted)

    def test_things_the_robot_can_do_are_kept(self):
        for said in ("제가 이야기 들어 드릴게요.", "제가 옆에 있을게요.", "바로 알려 드릴게요.", "말동무가 되어 드릴게요.",
                     "노래를 불러 드릴까요?", "곰탕 어떠세요?", "물을 드시는 건 어떠세요?"):
            self.assertEqual(offer_only(said), said)
