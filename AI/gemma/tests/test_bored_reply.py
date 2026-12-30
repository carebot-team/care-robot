"""심심하다는 말에 할 일을 권하고, 대답이 걸러지면 이유를 알려 주며 다시 묻는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402


class BoredReply(unittest.TestCase):
    def setUp(self):
        rr._refused.clear()
        for change in (patch.object(rr, "USE_MEMORY", False), patch.object(rr, "USE_WEATHER", False), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def reply(self, said, *answers, st=None):
        self.asked, left = [], list(answers)

        def chat(messages, temperature):
            self.asked.append(messages[-1]["content"])
            return left.pop(0)

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.slm_line("reply", st, said, [], "네, 듣고 있어요.")

    def test_bored_words(self):   # 앞의 네 개는 2026-12-30 실제로 한 말
        for said in ("아니 오늘 뭐 할까?", "오늘 뭐 할까?", "심심해", "심심하다고.", "뭐 하지?", "할 일이 없네", "나랑 놀아줘"):
            self.assertTrue(rr.BORED.search(said), said)
        for said in ("오늘 날씨 어때?", "뭐 하지 마", "뭐 먹을까?", "오늘 뭐 했어?", "저녁 약 먹었어", "안녕하세요"):
            self.assertFalse(rr.BORED.search(said), said)

    def test_bored_gets_an_idea_even_if_gemma_is_filtered(self):
        promise = "재미있는 이야기를 들려 드릴까요?"
        for said in ("심심해", "오늘 뭐 할까?"):
            first, second = self.reply(said, promise, promise), self.reply(said, promise, promise)
            self.assertTrue(first.endswith("어떠세요?"), first)
            self.assertNotEqual(first, second)
        self.assertIn(rr.BORED_HINT, self.asked[0])
        self.assertFalse(any(idea in self.asked[0] for idea in rr.IDEAS))   # 정해 둔 것만 권하지 않게 목록은 주지 않는다
        self.assertEqual(self.reply("심심해", "화분에 물을 주시는 건 어떠세요?"), "화분에 물을 주시는 건 어떠세요?")

    def test_every_idea_passes_the_filters(self):
        for idea in rr.IDEAS:
            line = f"{idea} 어떠세요?"
            self.assertEqual(rr.drop_unwanted(rr.offer_only(rr.clean_reply(line)), "심심해"), line)

    def test_refused_idea_is_skipped(self):
        rr._refused["노래"] = rr.time.time()
        self.assertFalse(any("노래" in rr.next_idea() for _ in range(20)))

    def test_camera_notes_only_when_asked_or_not_calm(self):
        calm = {"present": True, "emotion": "neutral", "action": "none", "event": "A person holding a cup", "qwen_scene": True}
        for said in ("심심해", "뭐지?", "안녕"):       # 12/30 "심심해" → "평온한 얼굴이네요"
            self.reply(said, "네, 말씀하세요.", st=calm)
            self.assertNotIn("보이는 모습", self.asked[0], said)
        for said in ("이거 뭐야?", "내 표정 어때?", "나 지금 뭐 하고 있어?"):
            self.reply(said, "컵을 들고 계시네요.", st=calm)
            self.assertIn("A person holding a cup", self.asked[0], said)
        with patch.object(rr, "vlm_dark_doubtful", lambda st: False):
            self.reply("안녕", "괜찮으세요?", st=dict(calm, emotion="sad"))
        self.assertIn("슬퍼 보임", self.asked[0])
        self.assertNotIn("cup", self.asked[0])

    def test_retry_is_told_why(self):
        line = self.reply("요즘 재미가 없어", "노래를 불러 드릴까요?", "요즘 많이 적적하셨군요.")
        self.assertEqual(line, "요즘 많이 적적하셨군요.")
        self.assertNotIn(rr.RETRY_HINT, self.asked[0])
        self.assertIn(rr.RETRY_HINT, self.asked[1])


if __name__ == "__main__":
    unittest.main()
