"""못 하는 일을 시키면 못 한다고 바로 말하고, 할 수 있는 부탁은 그대로 넘기는지 확인한다."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402


class CannotAnswer(unittest.TestCase):
    def test_says_it_cannot(self):
        for text in ("밥 좀 해줘", "방 청소해 줘", "노래 불러줘", "노래 한 곡 불러 줄래?", "옛날이야기 들려줘", "재밌는 얘기 해줘",
                     "물 좀 가져다줘", "내 안경 찾아줘", "창문 좀 열어줘", "음악 틀어줘", "어깨 주물러 줘", "책 읽어 줘",
                     "7시에 깨워줘", "라면 끓여 줘", "치킨 시켜줘", "사진 찍어 줄 수 있어?"):
            self.assertIn(rt.cannot_answer(text), rt.CANNOT_REPLIES, text)

    def test_replies_take_turns(self):
        self.assertEqual({rt.cannot_answer("노래 불러줘") for _ in range(3)}, set(rt.CANNOT_REPLIES))

    def test_lifting_points_to_people(self):
        self.assertIn("119", rt.cannot_answer("나 좀 일으켜 줘"))
        self.assertIn("옆에", rt.cannot_answer("나 좀 안아 줘"))

    def test_other_words_pass(self):
        for text in ("", "심심해", "내 얘기 좀 들어줘", "내 이야기 들어 줄래?", "지금 몇 시인지 알려줘", "내일 날씨 알려줘", "도와줘", "기억해 줘",
                     "말동무 해줘", "딸이 청소해 줘서 고마웠어", "아들이 밥 해 줬어", "오늘 저녁 뭐 먹을까?", "끝말잇기 하자",
                     "다시 말해 줘", "무슨 일인지 얘기해 줘", "바보야", "미안해"):
            self.assertIsNone(rt.cannot_answer(text), text)
