"""흐린 발음으로 잘못 받아쓴 말을 바로잡고, 위험한 말을 놓치지 않는지. 마이크와 모델 없이 실행한다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402
from voice_vision_chat_whisper import LISTEN_HINT, echoed_hint, listening_hint, remember_asked, unslur  # noqa: E402


class SlurredSpeech(unittest.TestCase):
    def setUp(self):
        for name, value in (("USE_MEMORY", False), ("USE_WEATHER", False), ("ALERT_LOG", "/dev/null"), ("print", lambda *a, **k: None)):
            change = patch.object(rt, name, value, create=True)
            change.start()
            self.addCleanup(change.stop)

    def reply(self, text, history=()):
        with patch.object(rt, "slm_chat_fit", lambda *args: "(Gemma)"):
            return rt.slm_line("reply", None, unslur(text), list(history), "예비 문장")

    def test_danger_is_heard(self):       # 2027-01-02 흐린 발음을 PC Whisper에 넣어 나온 글
        for heard in ("살려줘", "사려줘.", "사여줘.", "살여줘", "사려저", "숨을 못시게써", "숨 모 쉬겠어", "스러졌어", "피나", "일일구 불러"):
            self.assertRegex(self.reply(heard), "지금 바로 119", heard)
        for heard in ("숨이 맞혀", "숨이 맞춰.", "가스미 답다패", "너머졌어", "뭐 일어나겠어?", "뭐닐라겠어?", "못 일 나겠어.", "못 일어나겠어", "일어날 수가 없어"):
            self.assertRegex(self.reply(heard), "119", heard)
        for heard in ("도와줘", "도아줘", "도와조", "나 좀 도와저", "모비아 도와줘."):
            self.assertEqual(self.reply(heard), rt.HELP_REPLY, heard)
        self.assertRegex(self.reply("어지어"), "앉")

    def test_very_unclear_cry_is_asked_first(self):
        for heard in ("파려줘", "파여줘.", "파워줘", "화려적"):
            self.assertEqual(self.reply(heard), rt.SAVE_ME_ASK, heard)
        asked = [{"role": "assistant", "content": rt.SAVE_ME_ASK}]
        for said in ("응", "어 그래", "네."):
            self.assertRegex(self.reply(said, asked), "지금 바로 119", said)
        for said in ("아니", "아니야 밥 먹자고"):
            self.assertNotRegex(self.reply(said, asked), "119", said)

    def test_everyday_words_are_left_alone(self):
        for said in ("차려줘", "알려줘", "빌려줘", "옷 사려고", "사려 저기 가", "가스미터 봐줘", "뭔 일 나겠어?", "무슨 일이 나겠어", "시간 맞춰", "껌 씹어",
                     "설거지 도와줘", "일일이 말해줘", "너머에 뭐 있어", "이제 일어나야겠어", "아침에 못 일어났어", "커피 나왔어", "어지간히 해", "숨 좀 돌리자"):
            self.assertEqual(unslur(said), said)
            self.assertNotRegex(self.reply(said), "119", said)

    def test_daily_needs(self):
        for heard, meant in (("목마이다", "목말라"), ("화장실 가고 씹어.", "화장실 가고 싶어."), ("오는 날씨 어때?", "오늘 날씨 어때?"), ("야, 먹었나?", "약 먹었나?")):
            self.assertEqual(unslur(heard), meant)

    def test_hint_read_back_from_noise_is_dropped(self):
        for said in ("히로.", "히어로.", "힐러.", "힐아."):           # 1/2 실제로 받아쓴 말
            self.assertEqual(unslur(said), "싫어.", said)
        for said in ("히어로 영화 봤어", "짐 실어 줘", "힐러리"):
            self.assertEqual(unslur(said), said)
        remember_asked("안녕하세요! 점심은 맛있게 드셨어요?")
        self.assertTrue(listening_hint().endswith("점심은 맛있게 드셨어요? 응, 먹었어. 점심 먹었어. 아직 안 먹었어."), listening_hint())
        self.assertTrue(echoed_hint("응, 먹었어. 점심 먹었어. 아직 안 먹었어."))
        self.assertFalse(echoed_hint("응, 먹었어."))
        for line in ("괜찮으세요? 다치거나 아픈 곳이 있나요?", "네, 말씀하세요."):      # 낙상 안부에는 대답을 미리 알려 주지 않는다
            remember_asked(line)
            self.assertEqual(listening_hint(), LISTEN_HINT)
        self.assertTrue(echoed_hint(LISTEN_HINT))
        self.assertTrue(echoed_hint("배고파. 목말라. 심심해."))
        for said in ("배고파.", "심심해. 졸려.", "모비야, 오늘 날씨 어때?", "배고파. 밥 줘. 얼른."):
            self.assertFalse(echoed_hint(said), said)


if __name__ == "__main__":
    unittest.main()
