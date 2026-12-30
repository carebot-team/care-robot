"""12/28 시험 때처럼 활동과 메뉴를 이유까지 붙여 권하고, 최근에 권한 것은 피하는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402

FOLD = "종이접기를 해 보시는 건 어떠세요? 손을 움직이면 머리도 맑아져요. 다 접으면 저한테도 자랑해 주세요."
WALK = "거실을 천천히 걸어 보시는 건 어떠세요? 몸이 가벼워져요."


class NaturalIdea(unittest.TestCase):
    def setUp(self):
        rr._refused.clear()
        rr._suggested.clear()
        rr._last_refusal_t, rr._refusal_count, rr._talking_food = 0.0, 0, False
        for change in (patch.object(rr, "PROMPT_STYLE", "short"), patch.object(rr, "USE_MEMORY", False),
                       patch.object(rr, "USE_WEATHER", False), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def reply(self, said, *answers):
        self.asked, left = [], list(answers)

        def chat(messages, temperature):
            self.asked.append(messages)
            return left.pop(0)

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.slm_line("reply", None, said, [], "네, 듣고 있어요.")

    def test_reason_is_kept(self):
        self.assertEqual(self.reply("심심해", FOLD), FOLD)
        ask = self.asked[0][-1]["content"]
        self.assertIn("왜 좋은지", ask)
        self.assertTrue(ask.endswith("질문: 심심해"))

    def test_recent_idea_is_thought_over_once(self):
        self.reply("심심해", FOLD)
        self.assertEqual(self.reply("심심해", "예쁜 종이접기 하나 해 보실래요?", WALK), WALK)
        self.assertEqual(self.reply("심심해", FOLD, FOLD), FOLD)       # 두 번 다 같으면 그래도 대답은 한다

    def test_refusal_and_food(self):
        self.reply("저녁 뭐 먹을까?", "된장찌개 어떠세요? 속이 편안해져요.")
        self.assertIn("메뉴를 하나", self.asked[0][-1]["content"])
        self.assertEqual(self.reply("싫어", "에이, 그럼 매콤한 된장찌개 어떠세요?", "에이, 그럼 비빔밥 어떠세요? 입맛이 돌아요."),
                         "에이, 그럼 비빔밥 어떠세요? 입맛이 돌아요.")
        self.assertIn("싫다는 뜻", self.asked[0][-1]["content"])
        self.assertIn("된장찌개", self.asked[0][-1]["content"])

    def test_promises_are_still_filtered(self):
        self.assertEqual(self.reply("심심해", "제가 노래를 불러 드릴까요? 색칠 놀이도 재미있어요."), "색칠 놀이도 재미있어요.")

    def test_ordinary_talk_uses_the_short_prompt_with_emergency_rules(self):
        self.reply("오늘 시장 다녀왔어", "시장 다녀오셨군요! 뭐 사셨어요?")
        system = self.asked[0][0]["content"]
        self.assertTrue(system.startswith(rr.SLM_SYSTEM_SHORT))
        self.assertIn(rr.SLM_EMERGENCY_GUIDANCE, system)

    def test_introduces_itself_differently(self):
        asked = set()
        for said in ("이름이 뭐야?", "너 이름이 뭐야?", "모비야 넌 누구야?"):
            self.assertEqual(self.reply(said, "저는 케어 로봇 모비예요. 편하게 말동무가 되어 드릴게요!"), "저는 케어 로봇 모비예요. 편하게 말동무가 되어 드릴게요!")
            asked.add(self.asked[0][-1]["content"].split("소개하세요. ")[2].split(".")[0])
        self.assertEqual(asked, set(rr.ROLES))
        for said in ("내 아들 이름이 뭐게?", "누구 왔어?", "이 꽃 이름이 뭐야?"):
            self.assertIsNone(rr.identity_request(said), said)

    def test_starts_the_talk_when_nothing_comes_to_mind(self):
        rr._themes_left.clear()
        for said in ("뭘 물어봐야 하지?", "뭘 물어봐야하지", "음... 뭐 물어보지?", "무슨 말을 해야 할지 모르겠어", "할 말이 없네", "질문이 안 떠올라", "모비야, 너한테 뭘 물어봐야 할까?"):
            line = self.reply(said, "어릴 때 살던 동네는 어떤 곳이었어요?")
            self.assertTrue(line.endswith("어릴 때 살던 동네는 어떤 곳이었어요?"), (said, line))
        self.assertIn(self.reply("뭘 물어봐야 하지?", "질문 하나 드릴게요: 산책 좋아하세요").split(". ", 1)[-1].split("요. ")[-1], rr.THEMES.values())
        for said in ("뭐 먹을까?", "오늘 뭐 할까?", "의사 선생님한테 뭘 물어봐야 하지?", "할 일이 없네", "내가 뭐 물어봤지?", "물어볼 게 있어"):
            self.assertIsNone(rr.starter_answer(said), said)

    def test_feelings_are_not_weather(self):
        for said in ("손을 움직이면 머리도 맑아져요.", "마음이 따뜻해져요.", "속이 시원하시겠어요."):
            self.assertEqual(rr.drop_weather_talk(said), said)
        for said in ("오늘은 날씨가 맑아요.", "밖이 많이 추워요."):
            self.assertEqual(rr.drop_weather_talk(said), "")

    def test_two_sentence_limit_elsewhere(self):
        self.assertEqual(rr.clean_reply("하나예요. 둘이에요. 셋이에요."), "하나예요. 둘이에요.")


if __name__ == "__main__":
    unittest.main()
