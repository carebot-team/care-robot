import os
import struct
import unittest
from unittest.mock import Mock, patch

from gemma.voice.direction import Direction, read_angle, sector
from gemma.voice.wake import WakeListener
from gemma.voice.devices import CaptureDevice


class WakeTests(unittest.TestCase):
    def setUp(self):
        self.listener = WakeListener()
        self.exchange = Mock()

    def hear(self, text, **details):
        self.exchange.return_value = dict(text=text, **details)
        with patch("builtins.print"):
            return self.listener.listen(self.exchange)

    def test_standby(self):
        for text in (
            "",
            "그만",
            "어제 모비야 불렀어",
            "모비야구",
            "오늘 뭐 할까?",
        ):
            self.assertIsNone(self.hear(text))
        self.assertFalse(self.listener.active)

    def test_standby_drops_non_calls_without_printing(self):
        for text in ("모비는 귀여워", "비야", "모피어스", "지금 모비야?", "모비야구"):
            with self.subTest(text=text), patch("builtins.print") as output:
                self.exchange.return_value = dict(text=text, direction={"degrees": 45})
                self.assertIsNone(self.listener.listen(self.exchange))
                self.assertFalse(self.listener.active)
                self.assertFalse(self.listener.cue)
                output.assert_not_called()

    def test_whisper_punctuation_and_spacing(self):
        for text in ("모비야.", "모 비 야！", "모비 야…", "모비아", "무비야", "보비야", "모비야 모비야"):
            with self.subTest(text=text):
                self.listener = WakeListener()
                self.assertIsNone(self.hear(text))
                self.assertTrue(self.listener.active)
                self.assertTrue(self.listener.cue)

    def test_one_breath_and_followup(self):
        self.assertEqual(self.hear("모비야, 지금 몇 시야?")["text"], "지금 몇 시야?")
        self.assertEqual(self.hear("또 뭐가 있어?")["text"], "또 뭐가 있어?")
        self.assertIsNone(self.hear(""))
        self.assertIsNone(self.hear("무시할 대화"))
        self.assertEqual(self.hear("모비야! 종료")["text"], "종료")

    def test_cue_once_only_after_call(self):
        self.assertIsNone(self.hear("모 비야."))
        self.exchange.assert_called_once_with(op="listen", cue=False)
        self.hear("오늘 뭐 할까?")
        self.exchange.assert_called_with(op="listen", cue=True)
        self.hear("다른 것도 알려줘")
        self.exchange.assert_called_with(op="listen", cue=False)

    def test_unrecognized_speech_is_not_silence(self):
        self.hear("모비야")
        self.hear("", stt_after_voice_s=0.55)
        self.hear("", endpoint_s=0.55)
        self.assertEqual(self.hear("오늘은?")["text"], "오늘은?")

    def test_no_direction_reuse(self):
        self.hear("모비야", direction={"degrees": 10})
        self.assertNotIn("direction", self.hear("어디야?"))


class DirectionTests(unittest.TestCase):
    def test_packet(self):
        device = Mock()
        for status, angle, speech, expected in [
            (0, 0, 1, 0),
            (0, 359, 1, 359),
            (0, 360, 1, None),
            (0, 80, 0, None),
            (64, 20, 1, None),
        ]:
            device.ctrl_transfer.return_value = struct.pack(
                "<BHH", status, angle, speech
            )
            self.assertEqual(read_angle(device), expected)
            device.ctrl_transfer.assert_called_with(0xC0, 0, 146, 20, 5, timeout=15)
        device.ctrl_transfer.return_value = bytes(3)
        self.assertIsNone(read_angle(device))

    def test_mount(self):
        for sign in (-1, 1):
            env = dict(
                MOBI_DOA_FRONT="350", MOBI_DOA_RIGHT=str((350 + 90 * sign) % 360)
            )
            for i, label in enumerate(["앞", "오른쪽", "뒤", "왼쪽"]):
                self.assertEqual(sector((350 + 90 * sign * i) % 360, env), label)
        self.assertIsNone(sector(10, {}))
        self.assertIsNone(sector(10, dict(MOBI_DOA_FRONT="20", MOBI_DOA_RIGHT="25")))

    @patch.dict(os.environ, {}, clear=True)
    def test_wrap_and_ambiguity(self):
        reader = Direction(CaptureDevice("other", "plughw:1,0", 16000, 1, 0, False))
        for angles in ([], [4], [0, 180], [90, 270]):
            reader.angles = angles
            self.assertNotIn("degrees", reader.result())
        reader.angles = [358, 2]
        self.assertEqual(reader.result()["degrees"], 0)
        self.assertIsNone(reader.result()["sector"])

    def test_capture_attaches_one_direction_to_selected_channel(self):
        import io
        from gemma.voice import orin_peer as peer

        mic = CaptureDevice("reSpeaker 3800", "plughw:2,0", 16000, 2, 1, True)
        recorder = Mock()
        recorder.stdout = io.BytesIO(struct.pack("<hh", 0, 2000) * 2400 + bytes(3200))
        recorder.poll.return_value = 0
        direction = {}
        with patch.object(peer, "capture_device", return_value=mic), patch.object(
            peer.sp, "Popen", return_value=recorder
        ), patch.object(
            peer.select, "select", return_value=([recorder.stdout], [], [])
        ), patch.object(
            peer, "clock", side_effect=[1, 1, 1.05, 1.05, 1.1, 1.1, 1.7]
        ), patch.object(
            peer, "Direction"
        ) as factory:
            factory.return_value.result.return_value = {"degrees": 92}
            pcm, end = peer.capture(direction)
        self.assertTrue(pcm)
        self.assertEqual(end, 1.1)
        self.assertEqual(factory.return_value.sample.call_count, 2)
        factory.return_value.close.assert_called_once()
        self.assertEqual(direction, {"degrees": 92})

    def test_permission_failure(self):
        reader = Direction(CaptureDevice("other", "plughw:1,0", 16000, 1, 0, False))
        reader.device = Mock()
        reader.dispose = Mock()
        reader.device.ctrl_transfer.side_effect = PermissionError()
        reader.sample()
        reader.dispose.assert_called_once()
        self.assertEqual(reader.result()["reason"], "usb_read_failed")
