import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from gemma.__main__ import voice


class ContinuousVoiceTests(unittest.TestCase):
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
