import unittest
from unittest.mock import patch

from gemma.dialogue.dialogue import Dialogue
from gemma.dialogue.guide import Guide
from gemma.dialogue.prompts import dialogue_request


class TestDialogue(unittest.TestCase):
    def setUp(self):
        self.d = Dialogue()
        self.g = Guide()

    def add(self, q="질문", a="답변", finish="stop", exit=0):
        return self.d.commit(q, dict(text=a, finish=finish), dict(exit=exit))

    def test_bounds(self):
        for i in range(5):
            self.add(str(i))
        h = self.d.prepare("이어서", self.g)
        self.assertEqual(len(h), 6)
        self.assertEqual(h[0], dict(role="user", content="2"))
        self.assertFalse(self.add(a="가" * 551))
        self.assertFalse(self.d.turns)

    def test_drop(self):
        self.assertFalse(self.add(exit=1))
        self.assertFalse(self.add(finish="length"))
        self.assertFalse(self.add(a=""))
        self.assertFalse(self.d.turns)

    def test_reset(self):
        for q in ("이전 대화는 잊어", "다른 주제로, 계산 좀 해줘", "새 대화"):
            self.add()
            self.g.previous = True
            self.assertFalse(self.d.prepare(q, self.g))
            self.assertFalse(self.g.previous)

    def test_expire(self):
        self.add()
        with patch(
            "gemma.dialogue.dialogue.time.monotonic", return_value=self.d.last + 180.01   # 딱 180이면 소수 오차로 가끔 떨어진다
        ):
            self.assertFalse(self.d.prepare("그거", self.g))

    def test_isolate(self):
        self.add()
        h = self.d.prepare("그거", self.g)
        self.assertFalse(dialogue_request("너 이름 뭐야?", h)[2])
        self.assertFalse(Dialogue().turns)
        self.assertFalse(self.d.prepare("누구야?", self.g, True))
        self.assertFalse(self.d.turns)
