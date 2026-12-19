import unittest
from unittest.mock import patch

from gemma.dialogue.guide import Guide
from gemma.dialogue.prompts import GENERAL, IDENTITY, dialogue_request
from gemma.integration.audio import ssh
from gemma.vision.observe import observe


class PathTests(unittest.TestCase):
    def test_empty(self):
        calls, obs = observe(
            lambda *args: {"text": "N"}, "사람", ["saved.jpg"], ["어디에 있어?"]
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(obs, {"person": "NO", "pose": "UNKNOWN"})

    def test_unknown(self):
        self.assertEqual(
            observe(lambda *args: {"text": ""}, "사람", ["saved.jpg"], ["자세"])[1][
                "person"
            ],
            "UNKNOWN",
        )

    def test_identity(self):
        self.assertEqual(dialogue_request("너 이름이 뭐야?", [])[0], IDENTITY)
        self.assertEqual(dialogue_request("내 이름이 뭐야?", [])[0], GENERAL)
        self.assertTrue(Guide().eligible("질문해야 할까?", "general"))

    @patch.dict("os.environ", {"MOBI_SSH": "-oBad"})
    def test_alias(self):
        with self.assertRaises(ValueError):
            ssh()

    def test_reset_scoring(self):
        from gemma.experiments.dialogue_eval import score

        self.assertTrue(score("초기화", "모르", "이전 대화는 기억하지 못해요."))
        self.assertFalse(score("초기화", "모르", "노을이 맞는지 모르겠어요."))
