"""인사가 켤 때마다, 사람마다 달라지는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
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
        for _ in range(3):
            self.restart()
            said.append(self.greet(MANY))
        self.assertEqual(sorted(said), sorted(["좋은 저녁이에요! 저녁은 드셨어요?", "오셨네요! 보고 싶었어요.", "반가워요, 별일 없으셨죠?"]))

    def test_different_even_when_gemma_only_offers_tea_or_fails(self):    # 2026-12-30 늘 같은 인사가 나온 까닭
        for answer in ("따뜻한 차 한 잔 드릴까요?", OSError("서버 꺼짐")):
            said = []
            for _ in range(4):
                self.restart()
                said.append(self.greet(answer))
            self.assertEqual(len(set(said)), 4, said)

    def test_calm_scene_and_past_greetings_are_not_sent(self):
        self.greet(MANY)
        self.greet(MANY)
        self.assertNotIn("보이는 모습", self.asked[0])
        self.assertNotIn("저녁은 드셨어요", self.asked[0])
        self.assertIn("전에도 뵌 분", self.asked[0])

    def test_strangers_are_met_for_the_first_time(self):
        stranger = dict(CALM, face={"identity": None})
        many = "오셨네요! 기다리고 있었어요.\n또 뵙네요!\n안녕하세요, 저는 모비예요. 처음 뵙겠습니다!\n별일 없으셨죠?"
        self.assertEqual(self.greet(many, stranger), "안녕하세요, 저는 모비예요. 처음 뵙겠습니다!")
        self.assertIn("처음 뵙는 분", self.asked[0])
        self.assertNotIn("전에도 뵌", self.asked[0])
        for _ in range(8):
            line = self.greet(OSError("서버 꺼짐"), stranger)
            self.assertIn(line, rr.OPENERS["meet"])
            self.assertIn("모비", line)
            self.assertIsNone(rr.KNOWS_YOU.search(line), line)
            self.assertIn(self.greet(OSError("서버 꺼짐")), rr.OPENERS["appear"])

    def test_sad_face_is_still_noticed(self):
        with patch.object(rr, "vlm_dark_doubtful", lambda st: False):
            said = self.greet(MANY, dict(CALM, emotion="sad"), "sad")
        self.assertIn(said, rr.OPENERS["sad"])      # 이유가 있는 말은 Gemma가 짓지 않는다 (1/2)
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
