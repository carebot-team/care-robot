import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from gemma.__main__ import voice
from gemma.voice.fall import CHECK, HELP_REPLY, FallResponse


class ContinuousVoiceTests(unittest.TestCase):
    def test_urgent_without_fall_after_wake(self):
        for text in ("숨을 못 쉬겠어요", "살려줘", "119 불러줘", "119에 전화해 주세요",
                     "숨이 안 쉬어져요", "제발 살려주세요", "안 넘어졌지만 숨을 못 쉬겠어요"):
            with self.subTest(text=text):
                exchange = Mock(side_effect=[
                    {"text": "모비야, " + text}, {"exit": 0}, {"text": "그만"}
                ])
                self.run_voice(exchange, AssertionError("unexpected generation"))
                exchange.assert_any_call(op="say", text=HELP_REPLY)

    def test_no_urgent_keyword_only_matches(self):
        for text in ("119 번호가 뭐예요", "119 부르지 마세요", "119 불러주지 마",
                     "사진을 살려줘", "번역해 줘: 살려줘", "숨을 못 쉬면 어떻게 해?",
                     "영상에서 살려줘라고 했어", "할머니가 넘어지셨다면 어떻게 해요?",
                     "할머니가 안 넘어지셨어요", "아버지는 넘어지지 않으셨어요",
                     "어제 숨을 못 쉬었는데 지금은 괜찮아요"):
            for pending in (False, True):
                with self.subTest(text=text, pending=pending):
                    fall = FallResponse()
                    fall.pending = pending
                    exchange = Mock()
                    self.assertFalse(fall.handle(text, exchange))
                    exchange.assert_not_called()
        for text in ("안 괜찮아요", "괜찮지 않아요", "도움이 필요해요", "안 아파요"):
            self.assertFalse(FallResponse().handle(text, Mock()))

    def test_honorific_fall_reports(self):
        for text, expected in [
            ("할머니가 넘어지셨어요", CHECK), ("할아버지가 미끄러지셨어요", CHECK),
            ("아버지가 넘어지셔서 못 일어나세요", HELP_REPLY),
            ("어머니가 미끄러지셔서 일어나지 못하세요", HELP_REPLY),
        ]:
            with self.subTest(text=text):
                exchange = Mock(return_value={"exit": 0})
                self.assertTrue(FallResponse().handle(text, exchange))
                exchange.assert_called_once_with(op="say", text=expected)

    def test_fall_precedes_scene_and_free_generation(self):
        exchange = Mock(side_effect=[
            {"text": "모비야, 넘어졌는데 못 일어나요."}, {"exit": 0}, {"text": "그만"}
        ])
        with patch("gemma.__main__.connect", return_value=nullcontext(exchange)), patch(
            "gemma.__main__.world_link", return_value=nullcontext(Mock())
        ), patch("gemma.__main__.load_scene"), patch("gemma.__main__.route") as route, patch(
            "gemma.__main__.answer"
        ) as answer, patch("builtins.print"):
            voice(Mock(), image="saved.png")
        route.assert_not_called()
        answer.assert_not_called()
        exchange.assert_any_call(op="say", text=HELP_REPLY)

    def test_check_then_help(self):
        exchange = Mock(side_effect=[
            {"text": "모비야, 넘어졌어"}, {"exit": 0},
            {"text": "일어날 수가 없어요"}, {"exit": 0}, {"text": "그만"}
        ])
        self.run_voice(exchange, AssertionError("unexpected generation"))
        self.assertEqual(
            [c.kwargs["text"] for c in exchange.call_args_list if c.kwargs["op"] == "say"],
            [CHECK, HELP_REPLY],
        )

    def test_silence_resets_check(self):
        exchange = Mock(side_effect=[
            {"text": "모비야 넘어졌어"}, {"exit": 0}, {"text": ""},
            {"text": "모비야, 도와주세요"}, {"text": "그만"},
        ])
        reply = Mock(return_value=({"text": "어떤 요리인가요?", "finish": "stop"}, {"exit": 0}))
        self.run_voice(exchange, reply)
        reply.assert_called_once()

    def test_urgent_fall_variants(self):
        for text in (
            "미끄러져서 못 일어나요", "넘어졌는데 일어나질 못해요",
            "넘어졌는데 숨이 안 쉬어져요", "넘어져서 숨을 못 쉬겠어요",
            "넘어졌어요. 일어설 수가 없어요",
        ):
            with self.subTest(text=text):
                exchange = Mock(return_value={"exit": 0})
                self.assertTrue(FallResponse().handle(text, exchange))
                exchange.assert_called_once_with(op="say", text=HELP_REPLY)

    def test_injury_followed_by_urgent_request(self):
        exchange = Mock(return_value={"exit": 0})
        fall = FallResponse()
        self.assertTrue(fall.handle("넘어졌는데 무릎이 아파요", exchange))
        self.assertTrue(fall.handle("못 일어나요", exchange))
        exchange.assert_called_with(op="say", text=HELP_REPLY)
        self.assertFalse(fall.pending)

    def test_fall_boundaries(self):
        for text in ("컵이 넘어졌어", "넘어졌다면 어떻게 해?", "어제 넘어졌는데 지금은 괜찮아요",
                     "안 넘어졌어", "영상에서 넘어졌어?", "도와주세요", "오늘 날씨는?"):
            with self.subTest(text=text):
                exchange = Mock()
                self.assertFalse(FallResponse().handle(text, exchange))
                exchange.assert_not_called()

    def test_failure_does_not_start_followup(self):
        for result in ({"exit": 1}, {"error": "failed"}, {}):
            fall = FallResponse()
            with self.assertRaises(RuntimeError):
                fall.handle("미끄러졌어요", Mock(return_value=result))
            self.assertFalse(fall.pending)

    def test_check_in_is_scoped_to_the_next_answer(self):
        for text, expected in [
            ("괜찮아요", "다행이에요"), ("무릎이 아파요", "도움을 요청"),
            ("도와주세요", "119"), ("괜찮지 않아요", "119"),
            ("숙제를 도와줘", None), ("안 아파요", "다행이에요"),
            ("아니요 괜찮아요", "다행이에요"), ("아뇨, 괜찮아요", "다행이에요"),
            ("안 다쳤어요", "다행이에요"), ("아프지 않아요", "다행이에요"),
            ("아니요 안 괜찮아요", "119"), ("안 아파요 근데 못 일어나요", "119"),
            ("제발 살려주세요 무서워요", "119"), ("119에 신고 좀 해주세요", "119"),
            ("넘어졌어요 119 좀 불러주세요 무서워요", "119"), ("119 부탁해요", "119"),
            ("안 아픈데 어지러워요", "도움을 요청"),
        ]:
            with self.subTest(text=text):
                fall = FallResponse()
                exchange = Mock(return_value={"exit": 0})
                fall.handle("넘어졌어요", exchange)
                exchange.reset_mock()
                self.assertEqual(fall.handle(text, exchange), expected is not None)
                if expected:
                    self.assertIn(expected, exchange.call_args.kwargs["text"])
                else:
                    exchange.assert_not_called()
                self.assertFalse(fall.pending)

    def run_voice(self, exchange, reply):
        with patch("gemma.__main__.connect", return_value=nullcontext(exchange)), patch(
            "gemma.__main__.answer", side_effect=reply
        ), patch(
            "builtins.input", side_effect=AssertionError("keyboard prompt")
        ), patch(
            "builtins.print"
        ):
            voice(Mock())

    def test_listen_after_playback_and_silent_retry(self):
        turns = iter(["모비야", "", "모비야"] + ["하늘은 왜 파래요?"] * 12 + ["그만."])
        events = []

        def exchange(op, cue):
            self.assertEqual(op, "listen")
            events.append("cue" if cue else "listen")
            return {"text": next(turns)}

        def reply(*args):
            events.append("played")
            return {"text": "빛이 산란하기 때문이에요.", "finish": "stop"}, {"exit": 0}

        self.run_voice(exchange, reply)
        self.assertEqual(events, ["listen", "cue", "listen", "cue", "played"] + ["listen", "played"] * 11 + ["listen"])

    def test_interrupt_stops_listening(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_voice(Mock(side_effect=KeyboardInterrupt), None)

    def test_failed_playback_stops_capture(self):
        exchange = Mock(return_value={"text": "모비야, 하늘은 왜 파래요?"})
        with self.assertRaisesRegex(RuntimeError, "playback"):
            self.run_voice(
                exchange, lambda *args: ({"text": "빛", "finish": "stop"}, {"exit": 1})
            )
        exchange.assert_called_once()

    @patch.dict("os.environ", {"MOBI_SSH": "test-orin", "MOBI_ORIN_LAYOUT": "mobi"})
    def test_check_and_voice_use_same_peer(self):
        from gemma.integration.audio import peer_command

        for mode in ("check", "voice"):
            self.assertEqual(peer_command(mode)[-1], "~/mobi/mobi " + mode)
        with patch.dict("os.environ", MOBI_ORIN_LAYOUT="trial"):
            self.assertEqual(
                peer_command("voice")[-1], "~/mobi-gemma-trial/orin.sh voice"
            )
        with patch.dict("os.environ", MOBI_ORIN_LAYOUT="invalid"):
            with self.assertRaises(ValueError):
                peer_command("voice")

    def test_saved_scene_once_then_query_then_dialogue(self):
        speech = iter(
            ["모비야, 그 사람 어디 있어?", "무엇을 하고 있어?", "오늘 뭐 할까?", "그만"]
        )
        played = []

        def exchange(op, **kw):
            if op == "listen":
                return {"text": next(speech)}
            self.assertEqual(op, "say")
            played.append(kw["text"])
            return {"exit": 0}

        def rpc(op, text):
            self.assertEqual(op, "query")
            if "오늘" in text:
                return {"result": {"status": "dialogue"}}
            return {
                "result": {
                    "status": "answered",
                    "answer": "위치" if "어디" in text else "행동",
                    "remaining": 5,
                },
                "roundtrip_ms": 4,
            }

        with patch("gemma.__main__.world_link", return_value=nullcontext(rpc)), patch(
            "gemma.__main__.connect", return_value=nullcontext(exchange)
        ), patch(
            "gemma.__main__.load_scene", return_value={"accepted": True}
        ) as load, patch(
            "gemma.__main__.answer",
            return_value=({"text": "산책은 어떠세요?", "finish": "stop"}, {"exit": 0}),
        ) as answer, patch(
            "builtins.print"
        ):
            voice(Mock(), "saved.png")
        load.assert_called_once()
        self.assertEqual(played, ["위치", "행동"])
        answer.assert_called_once()

    def test_expired_in_transit_no_audio(self):
        from gemma.integration.world_link import route

        audio = Mock()
        result = route(
            Mock(
                return_value={
                    "roundtrip_ms": 100,
                    "result": {
                        "answer": "old",
                        "remaining": 0.01,
                        "status": "answered",
                    },
                }
            ),
            "위치",
            audio,
        )
        self.assertTrue(result["playback"]["expired"])
        audio.assert_not_called()
