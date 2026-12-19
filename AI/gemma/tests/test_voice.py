import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from gemma.__main__ import voice


class ContinuousVoiceTests(unittest.TestCase):
    def run_voice(self, exchange, reply):
        with patch("gemma.__main__.connect", return_value=nullcontext(exchange)), \
             patch("gemma.__main__.answer", side_effect=reply), \
             patch("builtins.input", side_effect=AssertionError("keyboard prompt")), \
             patch("builtins.print"):
            voice(Mock())

    def test_listen_after_playback_and_silent_retry(self):
        turns = iter([""] + ["하늘은 왜 파래요?"] * 12 + ["그만."])
        events = []

        def exchange(op, cue):
            self.assertEqual(op, "listen")
            events.append("cue" if cue else "listen")
            return {"text": next(turns)}

        def reply(*args):
            events.append("played")
            return {"text": "빛이 산란하기 때문이에요.", "finish": "stop"}, {"exit": 0}

        self.run_voice(exchange, reply)
        self.assertEqual(events, ["cue"] + ["listen", "played"] * 12 + ["listen"])

    def test_interrupt_stops_listening(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_voice(Mock(side_effect=KeyboardInterrupt), None)

    def test_failed_playback_stops_capture(self):
        exchange = Mock(return_value={"text": "하늘은 왜 파래요?"})
        with self.assertRaisesRegex(RuntimeError, "playback"):
            self.run_voice(exchange, lambda *args: ({"text": "빛", "finish": "stop"}, {"exit": 1}))
        exchange.assert_called_once()

    @patch.dict("os.environ", {"MOBI_SSH": "test-orin", "MOBI_ORIN_LAYOUT": "mobi"})
    def test_check_and_voice_use_same_peer(self):
        from gemma.integration.audio import peer_command

        for mode in ("check", "voice"):
            self.assertEqual(peer_command(mode)[-1], "~/mobi/mobi " + mode)
        with patch.dict("os.environ", MOBI_ORIN_LAYOUT="trial"):
            self.assertEqual(peer_command("voice")[-1], "~/mobi-gemma-trial/orin.sh voice")
        with patch.dict("os.environ", MOBI_ORIN_LAYOUT="invalid"):
            with self.assertRaises(ValueError):
                peer_command("voice")
