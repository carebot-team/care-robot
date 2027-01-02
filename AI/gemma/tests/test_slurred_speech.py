"""흐린 발음으로 잘못 받아쓴 말을 바로잡고, 위험한 말을 놓치지 않는지. 마이크와 모델 없이 실행한다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import guess_heard  # noqa: E402
import robot_runtime as rt  # noqa: E402
import voice_vision_chat_whisper as ww  # noqa: E402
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

    def tearDown(self):
        rt._guessed.clear()

    def guessed(self, text, line="", pick="2", sense="X"):
        said = [{"role": "assistant", "content": line}] if line else []
        with patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)), patch.object(rt, "slm_chat", lambda messages, **k: sense if messages[0]["content"] == guess_heard.MAKES_SENSE else pick):
            return rt.guess_said(text, said)

    def test_guesses_from_sound_and_talk(self):           # 1/2 실제로 잘못 받아쓴 말
        meal, offer = "점심은 맛있게 드셨어요?", "그럼 퍼즐 한 판 어떠세요?"
        for text, line, meant in (("나 힘심해", "", "나 심심해"), ("음... 김심해!", "", "심심해"), ("손에 들고 있는 거 먹에.", "", "손에 들고 있는 거 뭐게"),
                                  ("나 양 먹어 없나?", "", "나 약 먹었나"), ("나 좀 힘 먹었어.", meal, "나 점심 먹었어"), ("일 가고.", offer, "싫다고"),
                                  ("너무 지지 않게 해줘 아파.", "", "넘어지지 않게 해줘"), ("이름 오게.", "", "이름이 뭐게"), ("허디가 아바", "", "허리가 아파"), ("무르피 시큰거녀", "", "무릎이 시큰거려")):
            guess = self.guessed(text, line)
            self.assertEqual("".join(guess.split()).removeprefix("나"), "".join(meant.split()).removeprefix("나"), text)
            self.assertIsNone(self.guessed(text, line, sense="O"), text)      # 말이 되는 문장이면 그대로 듣고
            self.assertIsNone(self.guessed(text, line, "1"), text)        # 모델이 그대로가 맞다고 하면 두고
        self.assertIsNone(self.guessed("일 가고."))                         # 권한 것이 없으면 "싫다고"로 듣지 않는다

    def test_plain_words_are_not_guessed(self):
        for text, line in (("허리가 안 아파", ""), ("배고팠어", ""), ("점심 먹을 거야", "점심은 드셨어요?"), ("시장 갔다 올게", ""), ("우리 손주가 내일 온대", ""),
                           ("무 하나 샀어", ""), ("표정이 무서워", ""), ("보리차", "어떤 차를 드실래요?"), ("안 아바", "괜찮으세요? 다치거나 아픈 곳이 있나요?"),
                           ("약 먹었다", ""), ("싫어", "퍼즐 어떠세요?")):
            self.assertNotIn("먹었어", self.guessed(text, line) or "", text) if text == "약 먹었다" else self.assertIsNone(self.guessed(text, line), text)

    def test_model_fixes_only_what_sounds_alike(self):    # 평소 말 목록에 없는 말
        for text, fixed, meant in (("톤주가 학교 갔어.", "손주가 학교 갔어.", "손주가 학교 갔어."), ("병원 가기 티러.", "병원 가기 싫어.", "병원 가기 싫어."),
                                   ("고왕 가고 싶어.", "병원 가고 싶어.", None), ("신발 탔어.", "신발 탔어.", None), ("팅발 샀어.", "등불 샀어.", None),
                                   ("굽투모.", "모름", None), ("숨이 타.", "손이 타.", None), ("야을 먹었어", "약을 먹었어", None)):
            answers = {guess_heard.MAKES_SENSE: "X", guess_heard.CHOOSE: "1", guess_heard.FIX: fixed}
            with patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)), patch.object(rt, "slm_chat", lambda messages, **k: answers[messages[0]["content"]]):
                self.assertEqual(rt.guess_said(text, []), meant, text)

    def test_known_words_are_not_asked_about(self):      # "사과가 달아"를 "사과가 다다"로 고쳐 썼다
        with patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)), patch.object(rt, "slm_chat", side_effect=AssertionError("물었다")), \
                patch.object(rt, "print", lambda line: self.fail(line)):
            for text in ("사과가 달아.", "손주가 학교 갔어", "심심해 심심해"):
                self.assertIsNone(rt.guess_said(text, []), text)

    def test_guess_is_answered_and_remembered(self):
        self.addCleanup(rt._guessed.clear)
        with patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)), patch.object(rt, "slm_chat", lambda messages, **k: "X" if messages[0]["content"] == guess_heard.MAKES_SENSE else "2"):
            self.assertRegex(self.reply("나 양 먹어 없나?"), "약통|약 봉투|확실하지")
            self.reply("나 힘심해")
            talk = [{"role": "user", "content": "나 힘심해"}, {"role": "assistant", "content": "뜨개질 어떠세요?"}]
            self.assertRegex(self.reply("내가 뭐라고 했더라?", talk), "심심해")
        with patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)), patch.object(rt, "slm_chat", side_effect=OSError("끊김")):
            self.assertIsNone(rt.guess_said("나 힘심해", []))             # 모델이 답하지 못하면 들은 대로

    def test_one_hint_word_is_heard_twice(self):
        engine = ww.WhisperEngine.__new__(ww.WhisperEngine)
        engine.remote_url, engine.model, engine.ear, engine.log_transcript = "http://pc", None, None, False
        for first, plain, meant in (("화장실 가고 싶어.", "왜 그러는 거야?", "왜 그러는 거야?"), ("화장실 가고 싶어.", "", ""),      # 1/2 말한 적 없는 말
                                    ("화장실 가고 싶어.", "화장실 가고 씹어.", "화장실 가고 싶어."), ("심심해.", "힘심해.", "심심해.")):
            heard = [first, plain]
            with patch.object(engine, "transcribe_remotely", lambda audio, hint: heard.pop(0)):
                self.assertEqual(engine.transcribe([0.0]), meant, (first, plain))
        with patch.object(engine, "transcribe_remotely", lambda audio, hint: "이름이 뭐야?"):
            self.assertEqual(engine.transcribe([0.0]), "이름이 뭐야?")

    def test_riddle_is_heard(self):                       # 1/2 실제로 받아쓴 말
        for said in ("심심해. 소속 깨끼내죠.", "수수 깨기 하나만 내줘.", "수수 깨깨 하나만 내줄래?"):
            self.assertIn("뭘까요?", self.reply(said), said)
        for said in ("수수께기 내줘", "수수 깨 먹었어", "소속이 어디야"):
            self.assertNotIn("수수께끼께", unslur(said))
        self.assertEqual(unslur("소속이 어디야"), "소속이 어디야")
        rt._riddle["now"] = None

    def test_hint_read_back_from_noise_is_dropped(self):
        for said in ("히로.", "히어로.", "힐러.", "힐아.", "히러 히러.", "히로 히로 히로.", "아니 히로", "싫어 싫어 싫어"):           # 1/2 실제로 받아쓴 말
            self.assertEqual(unslur(said), "싫어.", said)
        self.assertEqual(unslur("히로. 다른 거 추천해 줘."), "싫어. 다른 거 추천해 줘.")
        for said in ("히어로 영화 봤어", "실로 꿰매", "시로미 먹었어", "짐 실어 줘", "힐러리"):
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
