"""로봇이 PC 음성 버전과 같은 말을 Gemma에 보내는지, 로봇에서 지켜야 할 것(응급·못 하는 약속·기억)은 남는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from gemma.dialogue.prompts import dialogue_request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402

TALK = [("나 오늘 시장 다녀왔어", "시장 다녀오셨군요! 뭐 사셨어요?"), ("사과를 샀어", "사과 맛있겠어요.")]
ROBOT = [m for q, a in TALK for m in ({"role": "user", "content": f"[어르신의 말] {q}"}, {"role": "assistant", "content": a})]
PC = [m for q, a in TALK for m in ({"role": "user", "content": q}, {"role": "assistant", "content": a})]


class PcDialogue(unittest.TestCase):
    def setUp(self):
        rr._refused.clear()
        rr._suggested.clear()
        rr._reply_count.clear()
        rr._last_refusal_t, rr._refusal_count, rr._talking_food = 0.0, 0, False
        rr._pc = None
        for change in (patch.object(rr, "PROMPT_STYLE", "pc"), patch.object(rr, "USE_MEMORY", False),
                       patch.object(rr, "USE_WEATHER", False), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def reply(self, said, *answers, history=(), st=None):
        self.asked, self.heat, left = [], [], list(answers)

        def chat(messages, temperature):
            self.asked.append([dict(m) for m in messages])
            self.heat.append(temperature)
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.slm_line("reply", st, said, list(history), "네, 듣고 있어요.")

    def test_sends_exactly_what_the_pc_version_sends(self):
        calm = {"present": True, "emotion": "neutral", "action": "none", "event": "A person holding a cup", "qwen_scene": True,
                "robot_emotion": ("happy", 0.5, 0.9)}
        for said in ("오늘 좀 외롭네", "손주가 상 받았대", "그걸로 뭐 만들까?", "너 이름이 뭐야?", "심심해", "오늘 뭐 할까?", "저녁 뭐 먹을까?"):
            rr._suggested.clear()
            rr._reply_count.clear()
            self.reply(said, "그러셨군요. 이야기 더 들려주세요.", history=ROBOT, st=calm)
            system, prompt, turns = dialogue_request(said, PC)
            self.assertEqual(self.asked[0], [{"role": "system", "content": system}, *turns, {"role": "user", "content": prompt}], said)

    def test_long_answers_are_not_cut(self):
        said = "종이접기를 해 보시는 건 어떠세요? 손을 움직이면 머리도 맑아지고 기분도 좋아져요. 어렵지 않은 종이배부터 시작해 보세요. 산책이나 화분 돌보기도 좋아요."
        self.assertEqual(self.reply("오늘 뭐 할까?", said), said)
        self.assertEqual(self.reply("허허", "좋은 일 있으셨나 봐요. 저도 궁금한데"), "좋은 일 있으셨나 봐요.")     # 끊긴 문장

    def test_promises_and_made_up_things_are_still_removed(self):
        self.assertEqual(self.reply("외롭네", "제가 전화 걸어 드릴까요? 저랑 이야기 나눠요."), "저랑 이야기 나눠요.")
        self.assertEqual(self.reply("외롭네", "손에 쥐고 계신 인형이 예뻐요. 저랑 이야기 나눠요."), "저랑 이야기 나눠요.")

    def test_code_answers_come_first(self):
        for said in ("살려줘", "지금 몇 시야?", "노래 불러줘", "귀찮아", "아들한테 전화해줘"):
            self.assertTrue(self.reply(said))
            self.assertEqual(self.asked, [], said)

    def test_emergency_rules_only_when_it_may_matter(self):
        self.reply("허리가 좀 아프네", "많이 불편하세요? 언제부터 그러셨어요?")
        self.assertIn(rr.SLM_EMERGENCY_GUIDANCE, self.asked[0][0]["content"])
        self.reply("오늘 시장 다녀왔어", "뭐 사셨어요?")
        self.assertNotIn(rr.SLM_EMERGENCY_GUIDANCE, self.asked[0][0]["content"])

    def test_suggestions_do_not_repeat(self):
        self.reply("저녁 뭐 먹을까?", "된장찌개 어떠세요? 속이 편안해요.")
        self.assertEqual(self.reply("싫어", "그럼 된장찌개에 두부를 넣어 보세요.", "그럼 비빔밥 어떠세요?"), "그럼 비빔밥 어떠세요?")
        self.assertIn("이미 권한 것: 된장찌개", self.asked[0][-1]["content"])

    def test_guide_starts_the_talk_and_introduces_what_it_can_do(self):
        line = self.reply("뭘 물어봐야 하지?", "어릴 때 살던 동네는 어떤 곳이었어요?")
        self.assertTrue(line.endswith("어릴 때 살던 동네는 어떤 곳이었어요?"), line)
        told = set()
        for _ in range(30):                                    # 소개를 다 해도 멈추지 않고, 동화는 권하지 않음
            line = self.reply("너는 뭘 할 수 있어?", *['남은 재료로 요리법을 알려 드려요. "냉장고에 두부가 있는데 뭘 만들까?"라고 물어보세요.'] * 3)
            self.assertTrue(line)
            told.update(m[-1]["content"].split("소개할 기능은 ")[1].split("입니다")[0] for m in self.asked if "소개할 기능은" in m[-1]["content"])
        self.assertGreater(len(told), 5)
        self.assertFalse(any("동화" in topic for topic in told))

    def test_insult_and_apology_are_answered_differently(self):
        rr._felt.clear()
        self.assertEqual(self.reply("바보야", "힝, 저 조금 서운해요."), "힝, 저 조금 서운해요.")
        self.assertEqual(self.reply("바보야", "힝, 저 조금 서운해요!", "그 말 들으니 마음이 콕 아파요."), "그 말 들으니 마음이 콕 아파요.")
        self.assertGreater(self.heat[0], 0.5)
        self.assertIn(rr.INSULT_HINT, self.asked[0][-1]["content"])
        self.assertEqual(self.reply("미안해", "헤헤, 벌써 다 풀렸어요!"), "헤헤, 벌써 다 풀렸어요!")
        self.assertEqual(self.reply("미안해", *["헤헤, 벌써 다 풀렸어요!"] * 3), "헤헤, 벌써 다 풀렸어요!")   # 계속 같아도 대답은 한다

    def test_server_error_still_answers(self):
        self.assertTrue(self.reply("외롭네", OSError("꺼짐"), OSError("꺼짐")))
        self.assertTrue(self.reply("너는 뭘 할 수 있어?", OSError("꺼짐")))

    def test_sad_face_and_camera_questions(self):
        sad = {"present": True, "emotion": "sad", "action": "none", "event": "A person holding a cup", "qwen_scene": True}
        with patch.object(rr, "vlm_dark_doubtful", lambda st: False):
            self.reply("그냥 그래", "무슨 일 있으셨어요?", st=sad)
        self.assertIn("슬퍼 보임", self.asked[0][-1]["content"])
        self.assertNotIn("cup", self.asked[0][-1]["content"])
        self.reply("이거 뭐야?", "손에 들고 계신 건 컵이에요.", st=dict(sad, emotion="neutral"))
        self.assertIn("cup", self.asked[0][-1]["content"])


if __name__ == "__main__":
    unittest.main()
