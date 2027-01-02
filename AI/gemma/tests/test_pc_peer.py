import base64
import importlib
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

import numpy as np

from gemma.integration.audio import check, peer_command

DEVICES = [
    dict(index=0, name="Speakers", max_input_channels=0, max_output_channels=2),
    dict(index=1, name="Laptop Mic", max_input_channels=1, max_output_channels=0),
    dict(index=2, name="USB Mic", max_input_channels=1, max_output_channels=0),
]


def blocks(*levels):
    return [(np.full(800, v, "<i2").tobytes(), False) for v in levels]


class PcPeerTests(unittest.TestCase):
    def setUp(self):
        self.sd = MagicMock()
        self.sd.PortAudioError = type("PortAudioError", (Exception,), {})
        self.sd.query_devices.return_value = DEVICES
        self.sd.default.device = dict(input=1, output=0)
        self.read = self.sd.RawInputStream.return_value.__enter__.return_value.read
        # PortAudio가 없는 장치에서도 시험할 수 있게 sounddevice를 가짜로 바꾼다
        with patch.dict(sys.modules, sounddevice=self.sd):
            sys.modules.pop("gemma.voice.pc_peer", None)
            self.peer = importlib.import_module("gemma.voice.pc_peer")
        self.addCleanup(sys.modules.pop, "gemma.voice.pc_peer", None)

    def serve(self, *requests):
        out = io.StringIO()
        lines = io.StringIO("\n".join(json.dumps(r) for r in requests))
        voice = (np.full(441, 1000, "<i2"), 44100)
        with patch.object(self.peer, "synth", return_value=voice), patch.object(
            self.peer, "play"
        ) as self.play, patch("sys.stdin", lines), redirect_stdout(out):
            self.peer.serve(1, 0, 0.000035)
        # 다른 시험이 남긴 스레드(날씨 등)가 같은 화면에 찍은 글자는 뺀다
        return [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]

    def test_command_needs_no_ssh(self):
        with patch.dict("os.environ", {"MOBI_AUDIO": "pc"}, clear=True):
            self.assertEqual(peer_command("check")[-2:], ["gemma.voice.pc_peer", "check"])

    def test_pick_device(self):
        self.assertEqual(self.peer.pick("input", None), (1, "Laptop Mic"))
        self.assertEqual(self.peer.pick("input", "usb"), (2, "USB Mic"))
        self.assertEqual(self.peer.pick("input", "2"), (2, "USB Mic"))
        with self.assertRaisesRegex(RuntimeError, "1: Laptop Mic"):
            self.peer.pick("input", "Speakers")

    def test_missing_default_input_lists_candidates(self):
        self.sd.default.device = dict(input=-1, output=0)
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(SystemExit) as stop:
                self.peer.main("check")
        message = stop.exception.code
        for part in ("마이크", "1: Laptop Mic", "2: USB Mic", "MOBI_PC_MIC"):
            self.assertIn(part, message)
        self.assertNotIn("MOBI_PC_SPEAKER", message)
        self.sd.RawInputStream.assert_not_called()

    def test_missing_default_output(self):
        self.sd.default.device = dict(input=1, output=-1)
        with self.assertRaisesRegex(RuntimeError, "(?s)스피커.*0: Speakers.*MOBI_PC_SPEAKER"):
            self.peer.pick("output", None)

    def test_explicit_device_works_without_defaults(self):
        self.sd.default.device = dict(input=-1, output=-1)
        chosen = {"MOBI_PC_MIC": "usb", "MOBI_PC_SPEAKER": "0"}
        with patch.dict("os.environ", chosen, clear=True):
            self.assertEqual(self.peer.pick_both(), [(2, "USB Mic"), (0, "Speakers")])

    def test_failed_check_has_no_traceback_only_on_pc(self):
        failed = subprocess.CalledProcessError(1, "peer")
        with patch("gemma.integration.audio.sp.run", side_effect=failed):
            with patch.dict("os.environ", {"MOBI_AUDIO": "pc"}, clear=True):
                with self.assertRaises(SystemExit) as stop:
                    check()
                self.assertEqual(stop.exception.code, 1)
                failed.returncode = 3221225477  # Windows 비정상 종료
                with self.assertRaises(subprocess.CalledProcessError):
                    check()
                failed.returncode = 1
            with patch.dict("os.environ", {"MOBI_SSH": "orin"}, clear=True):
                with self.assertRaises(subprocess.CalledProcessError):
                    check()

    def test_capture_ends_after_silence(self):
        now = [0.0]

        def read(_):
            now[0] += 0.05
            speaking = 1.0 < now[0] < 2.0
            return blocks(3000 if speaking else 0)[0]

        self.read.side_effect = read
        with patch.object(self.peer, "clock", lambda: now[0]):
            pcm, end = self.peer.capture(1, 0.000035)
        self.assertAlmostEqual(end, 1.95, delta=0.06)
        self.assertLess(now[0], 2.7)
        seconds = len(base64.b64decode(pcm)) / 32000
        self.assertTrue(1.5 < seconds < 2.3, seconds)

    def test_silence_returns_no_audio(self):
        self.read.side_effect = lambda _: blocks(0)[0]
        self.assertEqual(self.peer.capture(1, 0.000035), ("", None))

    def test_threshold_follows_room_noise(self):
        self.read.side_effect = blocks(*[0] * 20)
        self.assertEqual(self.peer.room_level(1), self.peer.FLOOR)
        self.read.side_effect = blocks(*[400] * 20)
        noisy = self.peer.room_level(1)
        self.assertGreater(noisy, self.peer.level(blocks(400)[0][0]))
        self.assertLess(noisy, self.peer.level(blocks(3000)[0][0]))

    def test_protocol(self):
        self.read.side_effect = lambda _: blocks(0)[0]
        ready, say, lead, blocked, tail, silent, bad = self.serve(
            dict(op="say", text="안녕"),
            dict(op="lead", text="하나."),
            dict(op="listen"),
            dict(op="tail", text="둘."),
            dict(op="listen", cue=False),
            dict(op="bad"),
        )
        self.assertTrue(ready["ready"] and ready["pcm"])
        self.assertEqual((say["exit"], tail["exit"]), (0, 0))
        self.assertNotIn("error", lead)
        self.assertIn("pending", blocked["error"])
        self.assertEqual(silent, dict(pcm="", stt_after_voice_s=None))
        self.assertIn("error", bad)
        self.assertEqual(self.play.call_count, 3)

    def test_windows_voice_text_is_not_in_the_command(self):
        text = "'; exit 9 #"
        done = MagicMock(returncode=0, stdout=base64.b64encode(b"wav"))
        with patch.object(self.peer.sp, "run", return_value=done) as run:
            self.assertEqual(self.peer.windows_tts(text), b"wav")
        self.assertNotIn(text, " ".join(run.call_args.args[0]))
        self.assertEqual(
            base64.b64decode(run.call_args.kwargs["env"]["MOBI_SAY"]).decode(), text
        )
        done.returncode = 3
        with patch.object(self.peer.sp, "run", return_value=done):
            with self.assertRaisesRegex(RuntimeError, "Korean voice"):
                self.peer.windows_tts(text)


if __name__ == "__main__":
    unittest.main()
