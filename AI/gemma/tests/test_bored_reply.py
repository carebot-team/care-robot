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

    def reply(self, said, *answers):
        self.asked, left = [], list(answers)

        def chat(messages, temperature):
            self.asked.append(messages[-1]["content"])
            return left.pop(0)

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.slm_line("reply", None, said, [], "네, 듣고 있어요.")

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
        self.assertIn("이것 하나만", self.asked[0])

    def test_every_idea_passes_the_filters(self):
        for idea in rr.IDEAS:
            line = f"{idea} 어떠세요?"
            self.assertEqual(rr.drop_unwanted(rr.offer_only(rr.clean_reply(line)), "심심해"), line)

    def test_refused_idea_is_skipped(self):
        rr._refused["노래"] = rr.time.time()
        self.assertFalse(any("노래" in rr.next_idea() for _ in range(20)))

    def test_retry_is_told_why(self):
        line = self.reply("요즘 재미가 없어", "노래를 불러 드릴까요?", "요즘 많이 적적하셨군요.")
        self.assertEqual(line, "요즘 많이 적적하셨군요.")
        self.assertNotIn(rr.RETRY_HINT, self.asked[0])
        self.assertIn(rr.RETRY_HINT, self.asked[1])


if __name__ == "__main__":
    unittest.main()
