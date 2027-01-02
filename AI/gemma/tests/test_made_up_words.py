"""Whisper가 소음에서 지어낸 되풀이를 버리고, 사람이 되풀이해 한 말은 남기는지 확인한다."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
from voice_vision_chat_whisper import made_up_caption, made_up_loop, short_laugh  # noqa: E402

from gemma.voice.direction import Direction  # noqa: E402


class MadeUpWords(unittest.TestCase):
    def test_loops_are_dropped(self):   # 앞의 두 개는 2026-12-30 Orin에서 실제로 나온 말
        for text in (
            "다음날, " + "일상에 " * 60 + "일",
            "2. 면을 만들고, " + ", ".join(f"{i}. 면을 만들고" for i in range(2, 22)) + ",",
            "감사합니다. " * 8,
        ):
            self.assertTrue(made_up_loop(text), text)

    def test_real_words_are_kept(self):
        for text in (
            "", "모비야 오늘 날씨 어때", "네 네 네", "하나 둘 셋 넷 다섯 여섯",
            "아파 " * 8, "살려줘 " * 8, "도와줘 " * 8, "괜찮아 " * 6, "못 일어나겠어 " * 5,
            "아니 아니 아니 그게 아니고 물 좀 줘",
        ):
            self.assertFalse(made_up_loop(text), text)

    def test_laughter_is_shortened(self):
        for text, wanted in (("ㅋ ㅋ \ufffd\ufffdㅋ ㅋ " * 30, "ㅋㅋㅋ"), ("ㅋㅋㅋㅋㅋㅋ 웃기다", "ㅋㅋㅋ 웃기다"), ("ㅋㅋ", "ㅋㅋ"), ("흐" + "으" * 60, "흐으으으"), ("안녕", "안녕")):
            self.assertEqual(short_laugh(text), wanted)

    def test_captions_are_dropped(self):
        for text in ("MBC 뉴스 김성현입니다.", "MBC 뉴스 이덕영입니다.", "시청해주셔서 감사합니다.", "시청해 주셔서 감사합니다!",
                     "구독과 좋아요 부탁드립니다.", "다음 영상에서 만나요.", "한글자막 by 한효정", "오늘도 시청해주셔서 감사합니다"):
            self.assertTrue(made_up_caption(text), text)
        for text in ("잠시 후, 잠시 후, 잠시 후.", "잠시.", "아멘."):
            self.assertTrue(made_up_caption(text), text)
        for text in ("잠시 후에 올게", "잠시만", "잠시 쉬자"):
            self.assertFalse(made_up_caption(text), text)

    def test_unsure_words_are_dropped(self):              # 1/2 아무 말도 안 했는데 "김희인님"
        import voice_vision_chat_whisper as ww

        class Recorder:
            def __init__(self, mode):
                pass
            _start_recorder = _record_utterance = _stop_recorder = lambda self: None

        class Engine:
            def transcribe(self, audio, hint=None):
                self.sure, text = audio
                return text
        engine = Engine()
        runtime = SimpleNamespace(Listener=Recorder, make_line=lambda *a, **k: "", EMERGENCY=(), REPLY_MODE="slm")
        hear = ww.install_whisper(runtime, engine)
        for sure, text, kept in ((-1.4, "김희인님.", False), (-1.3, "잘생겼어.", False), (-0.73, "도와줘.", True), (-0.5, "음.", True), (-0.55, "두둑 깼긴 해도.", True),
                                 (None, "김희인님.", True), (-1.8, "살려줘", True), (-1.8, "아파", True), (-2.0, "모비야", True)):
            self.assertEqual(bool(hear((sure, text))), kept, (sure, text))
        engine.keep_unsure = lambda: True                 # 넘어지신 뒤의 작은 대답
        self.assertTrue(hear((-1.4, "괜찮아")))

    def test_talking_about_the_news_is_kept(self):
        for text in ("감사합니다", "MBC 뉴스 틀어 줘", "오늘 뉴스 뭐 나왔어?", "뉴스 봤어?", "나는 김성현입니다", "좋아요",
                     "이 노래 좋아요", "다음에 또 만나요", "자막 좀 키워 줘", "뉴스 보고 싶어"):
            self.assertFalse(made_up_caption(text), text)

    def test_direction_ignores_sounds_around(self):
        """정면에서 센 값, 모비 오른쪽에서 센 값, 아무도 말하지 않은 값 (2026-12-30 교실에서 잰 분포)"""
        reader = Direction(SimpleNamespace(respeaker=False))
        reader.angles = [195] * 41 + [155, 165, 182, 183]
        self.assertAlmostEqual(reader.result()["degrees"], 195, delta=3)
        reader.angles = [145] * 9 + [165, 255] + [285] * 2 + [295] * 33
        self.assertAlmostEqual(reader.result()["degrees"], 295, delta=3)
        reader.angles = [145] * 17 + [155] + [182, 183] + [195] * 23
        self.assertEqual(reader.result()["reason"], "unstable")


if __name__ == "__main__":
    unittest.main()
