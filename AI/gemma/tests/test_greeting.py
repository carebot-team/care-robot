"""인사가 켤 때마다, 사람마다 달라지는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402

KNOWN = {"identity": {"matched": True, "user_id": "ga_bin"}}
CALM = {"face": KNOWN, "present": True, "emotion": "neutral", "action": "none", "event": "A person holding a cup", "qwen_scene": True}
MANY = "안녕하세요! 오늘 기분은 어떠세요?\n좋은 저녁이에요! 저녁은 드셨어요?\n따뜻한 차 한 잔 드릴까요?\n오셨네요! 보고 싶었어요.\n손에 쥐고 계신 인형이 예뻐요.\n반가워요, 별일 없으셨죠?"


class Greeting(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for change in (patch.object(rr.memory_store, "DB_FILE", str(Path(folder.name, "memory.db"))), patch.object(rr, "USE_WEATHER", False),
                       patch.object(rr, "drop_wrong_time", lambda line, said: line), patch.object(rr, "REPLY_MODE", "slm"), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)
        self.restart()
        self.addCleanup(self.restart)

    def restart(self):
        rr._greeted.clear()
        rr._greeted.loaded = False
        rr._pick_count.clear()

    def greet(self, answer, st=CALM, reason="appear"):
        self.asked = []

        def chat(messages, temperature):
            self.asked.append(messages[-1]["content"])
            if isinstance(answer, Exception):
                raise answer
            return answer

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.make_line("opener", st, "", b"", [], opener=reason)

    def test_different_after_every_restart(self):
        said = []
        for _ in range(6):
            self.restart()
            said.append(self.greet(MANY))
        self.assertEqual(len(set(said)), 6, said)
        self.assertTrue(set(said) <= set(rr.greetings_now()), said)
        self.assertEqual(self.asked, [])            # 1/2 Gemma가 "편히 앉으셨어요?"라고 지어서 정해 둔 인사만 한다

    def test_fits_the_time_of_day(self):
        meals = {"아침": range(5, 10), "점심": range(11, 17), "저녁": range(17, 23)}
        for hour in range(24):
            lines = rr.greetings_now(hour)
            self.assertGreaterEqual(len(lines), 2)
            for line in lines:
                self.assertTrue(re.search(r"[?!]$|이야기해요\.$|있었어요\.$", line), line)
                for word, hours in meals.items():
                    self.assertFalse(word in line and hour not in hours, f"{hour}시 {line}")
        self.assertIn("안 주무셨어요", rr.greetings_now(2)[0])

    def test_strangers_are_met_for_the_first_time(self):
        stranger = dict(CALM, face={"identity": None})
        for _ in range(8):
            line = self.greet(MANY, stranger)
            self.assertIn(line, rr.OPENERS["meet"])
            self.assertIn("모비", line)
            self.assertIsNone(rr.KNOWS_YOU.search(line), line)

    def test_sad_face_is_still_noticed(self):
        with patch.object(rr, "vlm_dark_doubtful", lambda st: False):
            said = self.greet(MANY, dict(CALM, emotion="sad"), "sad")
        self.assertIn(said, rr.OPENERS["sad"])      # 이유가 있는 말은 Gemma가 짓지 않는다 (1/2)
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
