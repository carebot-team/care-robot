import ast
import base64
import io
import json
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from gemma.voice import orin_peer as peer
from gemma.voice.devices import CaptureDevice
from gemma.voice.speaker import Speaker


class ReSpeakerStreamTests(unittest.TestCase):
    def test_capture_selects_processed_channel_without_raw_mix(self):
        dev = CaptureDevice("reSpeaker 3800", "plughw:2,0", 16000, 6, 1, True)
        sound = np.full((800, 6), 25000, dtype="<i2")
        sound[:, 1] = 1000
        silence = sound.copy()
        silence[:, 1] = 0
        recorder = Mock()
        recorder.stdout = io.BytesIO(sound.tobytes() + silence.tobytes())
        recorder.poll.return_value = None
        with patch.object(peer, "capture_device", return_value=dev), patch.object(
            peer.sp, "Popen", return_value=recorder
        ) as popen, patch.object(peer.select, "select", return_value=([recorder.stdout], [], [])), patch.object(
            peer, "clock", side_effect=[10.0, 10.0, 10.6]
        ), patch.object(peer, "microphone", None):
            encoded, end = peer.capture()
        actual = np.frombuffer(base64.b64decode(encoded), dtype="<i2")
        np.testing.assert_array_equal(actual[:800], 1000)
        np.testing.assert_array_equal(actual[800:], 0)
        self.assertEqual(end, 10.0)
        args = popen.call_args.args[0]
        self.assertEqual(args[args.index("-c") + 1], "6")
        self.assertEqual(args[args.index("-r") + 1], "16000")
        recorder.terminate.assert_called_once()

    def test_changed_device_is_rejected_before_recording(self):
        old = CaptureDevice("reSpeaker 3800", "plughw:2,0", 16000, 6, 1, True)
        other = CaptureDevice("USB PnP Sound Device", "plughw:3,0", 16000, 1, 0, False)
        with patch.object(peer, "microphone", old), patch.object(
            peer, "capture_device", return_value=other
        ), patch.object(peer.sp, "Popen") as popen:
            with self.assertRaisesRegex(RuntimeError, "Microphone changed"):
                peer.capture()
        popen.assert_not_called()

    def test_48k_capture_selects_before_resampling(self):
        dev = CaptureDevice("reSpeaker 3800", "plughw:2,0", 48000, 2, 1, True)
        sound = np.full((2400, 2), 25000, dtype="<i2")
        sound[:, 1] = -1000
        silence = sound.copy()
        silence[:, 1] = 0
        recorder = Mock()
        recorder.stdout = io.BytesIO(sound.tobytes() + silence.tobytes())
        recorder.poll.return_value = None
        with patch.object(peer, "capture_device", return_value=dev), patch.object(
            peer.sp, "Popen", return_value=recorder
        ), patch.object(peer.select, "select", return_value=([recorder.stdout], [], [])), patch.object(
            peer, "clock", side_effect=[10.0, 10.0, 10.6]
        ), patch.object(peer, "pcm_for_stt", return_value=b"\x01\x00") as resample, patch.object(
            peer, "microphone", None
        ):
            encoded, _ = peer.capture()
        samples, rate = resample.call_args.args
        self.assertEqual(rate, 48000)
        actual = np.frombuffer(samples, dtype="<i2")
        np.testing.assert_array_equal(actual[:2400], -1000)
        np.testing.assert_array_equal(actual[2400:], 0)
        self.assertEqual(base64.b64decode(encoded), b"\x01\x00")

    def test_resampling_requests_sox_rate_conversion(self):
        with patch.object(peer.sp, "run", return_value=Mock(stdout=b"converted")) as run:
            self.assertEqual(peer.pcm_for_stt(b"native", 48000), b"converted")
            self.assertEqual(peer.pcm_for_stt(b"already16k", 16000), b"already16k")
        run.assert_called_once()
        args = run.call_args.args[0]
        rates = [args[i + 1] for i, item in enumerate(args) if item == "-r"]
        self.assertEqual(rates, ["48000", "16000"])
        self.assertEqual(run.call_args.kwargs["input"], b"native")
        self.assertTrue(run.call_args.kwargs["check"])

    def test_usb_speaker_skips_bluetooth_keep_alive(self):
        dev = Speaker("alsa_output.usb-respeaker", False, 19661)
        with patch.object(peer, "speaker", dev), patch.object(peer.sp, "Popen") as popen, patch.object(
            peer.time, "sleep"
        ) as sleep:
            self.assertIsNone(peer.keep_awake())
        popen.assert_not_called()
        sleep.assert_not_called()

    def test_usb_wav_duplicates_to_left_and_right_without_length_change(self):
        mono = np.array([100, -200, 300, 0], dtype="<i2")
        data = io.BytesIO()
        with wave.open(data, "wb") as w:
            w.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            w.writeframes(mono.tobytes())
        dev = Speaker("alsa_output.usb-respeaker", False, 19661)
        converted = peer.playback_wav(data.getvalue(), dev)
        with wave.open(io.BytesIO(converted)) as w:
            self.assertEqual((w.getnchannels(), w.getframerate(), w.getnframes()), (2, 48000, 4))
            stereo = np.frombuffer(w.readframes(4), dtype="<i2").reshape(-1, 2)
        np.testing.assert_array_equal(stereo[:, 0], mono)
        np.testing.assert_array_equal(stereo[:, 1], mono)
        self.assertIn("--device=" + dev.name, peer.playback_args(dev))
        self.assertIn("--volume=19661", peer.playback_args(dev))
        bt = Speaker("bluez_output.test", True, 65536)
        self.assertEqual(peer.playback_wav(data.getvalue(), bt), data.getvalue())

    def test_split_playback_keeps_stereo_tail_and_mono_duration(self):
        dev = Speaker("alsa_output.usb-respeaker", False, 19661)
        mono = np.ones(480, dtype="<i2").tobytes()
        player = Mock()
        player.wait.return_value = 0
        write = Mock()
        pool = Mock()
        pool.submit.return_value = write
        with patch.object(peer, "speaker", dev), patch.object(peer, "pool", pool, create=True), patch.object(
            peer, "pcm_part", return_value=(mono, 0.1)
        ), patch.object(peer.sp, "Popen", return_value=player) as popen:
            pair = peer.play_pair("first")
            result = peer.complete(pair, "second")
        self.assertIn("--channels=2", popen.call_args.args[0])
        self.assertIn("--channel-map=front-left,front-right", popen.call_args.args[0])
        self.assertEqual(len(pool.submit.call_args.args[2]), 1920)
        self.assertEqual(pool.submit.call_count, 2)
        self.assertEqual(pool.submit.call_args.args[:2], (peer.write_part, player.stdin))
        self.assertEqual(len(pool.submit.call_args_list[0].args[2]), 1920)
        self.assertEqual(result["duration_first"], 0.01)
        self.assertEqual(result["duration_second"], 0.01)
        self.assertEqual(result["exit"], 0)

    def test_buffered_close_failure_still_waits_and_is_not_success(self):
        dev = Speaker("alsa_output.usb-respeaker", False, 19661)
        for failure in (BrokenPipeError("disconnected sink"), OSError("close failed")):
            with self.subTest(failure=type(failure).__name__):
                class FailingRaw(io.RawIOBase):
                    def writable(self):
                        return True

                    def write(self, data):
                        raise failure

                player = Mock()
                player.stdin = io.BufferedWriter(FailingRaw(), buffer_size=1024)
                player.stdin.write(b"pending PCM")
                player.wait.return_value = 0
                log = {"started": 10.0}
                with patch.object(peer, "clock", return_value=11.0):
                    with self.assertRaises(OSError) as caught:
                        peer.complete((player, Mock(), log, dev), "")
                self.assertIs(caught.exception, failure)
                player.wait.assert_called_once_with(timeout=30)
                self.assertTrue(player.stdin.closed)
                self.assertEqual(log["play_s"], 1.0)

    def test_original_playback_error_survives_close_failure(self):
        dev = Speaker("alsa_output.usb-respeaker", False, 19661)
        for stage in ("write", "synthesis"):
            with self.subTest(stage=stage):
                original = RuntimeError(stage + " failed")
                player = Mock()
                player.stdin.close.side_effect = BrokenPipeError("close failed")
                player.wait.return_value = 1
                write = Mock()
                if stage == "write":
                    write.result.side_effect = original
                with patch.object(peer, "pcm_part", side_effect=original):
                    with self.assertRaises(RuntimeError) as caught:
                        peer.complete(
                            (player, write, {"started": 0.0}, dev),
                            "tail" if stage == "synthesis" else "",
                        )
                self.assertIs(caught.exception, original)
                player.stdin.close.assert_called_once()
                player.wait.assert_called_once_with(timeout=30)

    def test_wait_failure_preserves_the_first_failure(self):
        dev = Speaker("alsa_output.usb-respeaker", False, 19661)
        for stage in ("write", "close", "wait"):
            with self.subTest(stage=stage):
                original = RuntimeError("write failed") if stage == "write" else None
                close_error = OSError("close failed") if stage != "wait" else None
                wait_error = peer.sp.TimeoutExpired("pacat", 30)
                player = Mock()
                player.stdin.close.side_effect = close_error
                player.wait.side_effect = wait_error
                write = Mock()
                write.result.side_effect = original
                expected = original or close_error or wait_error
                with self.assertRaises(type(expected)) as caught:
                    peer.complete((player, write, {"started": 0.0}, dev), "")
                self.assertIs(caught.exception, expected)
                player.wait.assert_called_once_with(timeout=30)


    def test_stalled_recorder_reaped(self):
        dev = CaptureDevice("reSpeaker 3800", "plughw:2,0", 16000, 6, 1, True)
        recorder = Mock()
        recorder.poll.return_value = None
        recorder.wait.side_effect = [peer.sp.TimeoutExpired("arecord", 4), -9]
        with patch.object(peer, "capture_device", return_value=dev), patch.object(
            peer.sp, "Popen", return_value=recorder
        ), patch.object(peer.select, "select", return_value=([], [], [])):
            with self.assertRaisesRegex(TimeoutError, "stalled"):
                peer.capture()
        recorder.terminate.assert_called_once()
        recorder.kill.assert_called_once()
        self.assertEqual(recorder.wait.call_count, 2)
        recorder.stdout.close.assert_called_once()

    def test_small_part_is_flushed_before_completion(self):
        raw = io.BytesIO()
        with io.BufferedWriter(raw) as stream:
            peer.write_part(stream, b"tail")
            self.assertEqual(raw.getvalue(), b"tail")

    def test_flush_failure_propagates_to_writer(self):
        stream = Mock()
        stream.flush.side_effect = BrokenPipeError("player closed")
        with self.assertRaises(BrokenPipeError):
            peer.write_part(stream, b"tail")
        stream.write.assert_called_once_with(b"tail")

    def test_stalled_player_reaped(self):
        player = Mock()
        player.poll.return_value = None
        player.wait.side_effect = [peer.sp.TimeoutExpired("pacat", 30), -15]
        with self.assertRaises(peer.sp.TimeoutExpired):
            peer.complete((player, Mock(), {"started": 0.0}, None), "")
        player.terminate.assert_called_once()
        self.assertEqual(player.wait.call_count, 2)


class PeerProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Exercise the shipped command loop with all external I/O replaced.
        module = ast.parse(Path(peer.__file__).read_text(encoding="utf-8"))
        main = next(
            node for node in module.body
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
        )
        cls.main = compile(
            ast.Module(body=main.body, type_ignores=[]), peer.__file__, "exec"
        )

    def run_protocol(self, commands):
        events, messages = [], []
        mic = CaptureDevice("ReSpeaker 3800", "plughw:2,0", 16000, 6, 1, True)
        dev = Speaker("alsa_output.usb-respeaker", False, 19661)
        pair = (Mock(), Mock(), {"first_synthesis_s": 0.1}, dev)

        def lead(text):
            events.append("lead")
            return pair

        def complete(current, text):
            events.append("tail" if text else "eof")
            return {"exit": 0}

        namespace = dict(vars(peer))
        namespace.update(
            sys=SimpleNamespace(
                argv=["orin_peer.py"],
                stdin=io.StringIO("".join(json.dumps(cmd) + "\n" for cmd in commands)),
            ),
            os=SimpleNamespace(environ={"TYPECAST_API_KEY": "offline-test"}),
            sp=SimpleNamespace(
                run=Mock(return_value=SimpleNamespace(stdout=b"cue")),
                PIPE=peer.sp.PIPE,
                SubprocessError=peer.sp.SubprocessError,
            ),
            capture_device=Mock(return_value=mic),
            playback_device=Mock(return_value=dev),
            synth=Mock(return_value=b"mock WAV"),
            ThreadPoolExecutor=Mock(return_value=Mock()),
            send=lambda **message: messages.append(message),
            play_pair=Mock(side_effect=lead),
            complete=Mock(side_effect=complete),
            capture=Mock(side_effect=lambda direction: events.append("capture") or ("", None)),
            keep_awake=Mock(side_effect=lambda: events.append("awake")),
            play=Mock(side_effect=lambda data: events.append("cue") or {"exit": 0}),
            release=Mock(side_effect=lambda proc: events.append("release")),
            clock=lambda: 100.0,
        )
        exec(self.main, namespace)
        return namespace, events, messages, pair

    def test_pending_split_rejects_other_commands_until_tail(self):
        blocked = [
            {"op": "listen", "cue": False},
            {"op": "idle"},
            {"op": "say", "text": "overlap"},
            {"op": "lead", "text": "overlap"},
            {"op": "unknown"},
        ]
        namespace, events, messages, pair = self.run_protocol([
            {"op": "lead", "text": "first"},
            *blocked,
            {"op": "tail", "text": "second"},
            {"op": "listen", "cue": False},
            {"op": "idle"},
        ])
        errors = [message["error"] for message in messages if "error" in message]
        self.assertEqual(len(errors), len(blocked))
        self.assertTrue(all("pending" in error and "tail" in error for error in errors))
        namespace["play_pair"].assert_called_once_with("first")
        namespace["complete"].assert_called_once_with(pair, "second")
        namespace["capture"].assert_called_once()
        namespace["synth"].assert_called_once()
        namespace["play"].assert_not_called()
        self.assertEqual(events, ["lead", "tail", "awake", "capture", "release", "release"])
        self.assertEqual(messages[-1], {"idle": True})

    def test_missing_tail_text_keeps_player_until_valid_tail(self):
        _, events, messages, _ = self.run_protocol([
            {"op": "lead", "text": "first"}, {"op": "tail"},
            {"op": "listen"}, {"op": "tail", "text": "second"},
        ])
        self.assertIn("KeyError", messages[2]["error"])
        self.assertIn("pending", messages[3]["error"])
        self.assertEqual(events, ["lead", "tail", "release"])

    def test_normal_split_listen_idle_keeps_order_and_responses(self):
        namespace, events, messages, pair = self.run_protocol([
            {"op": "lead", "text": "first"},
            {"op": "tail", "text": "second"},
            {"op": "listen"},
            {"op": "idle"},
        ])
        self.assertEqual(events, ["lead", "tail", "awake", "cue", "capture", "release", "release"])
        self.assertTrue(messages[0]["ready"])
        self.assertEqual(messages[0]["mic"]["channel"], 1)
        self.assertEqual(messages[0]["speaker"]["volume_percent"], 30)
        self.assertIsNone(messages[0]["warm_stt_s"])
        self.assertEqual(messages[1], {"first_synthesis_s": 0.1})
        self.assertEqual(messages[2], {"exit": 0})
        self.assertEqual(messages[3], {"pcm": "", "stt_after_voice_s": None})
        self.assertEqual(messages[4], {"idle": True})
        namespace["complete"].assert_called_once_with(pair, "second")
        namespace["pool"].shutdown.assert_called_once()

    def test_eof_still_finishes_pending_split_after_rejected_listen(self):
        namespace, events, messages, pair = self.run_protocol([
            {"op": "lead", "text": "first"},
            {"op": "listen", "cue": False},
        ])
        self.assertIn("pending", messages[-1]["error"])
        namespace["capture"].assert_not_called()
        namespace["play"].assert_not_called()
        namespace["complete"].assert_called_once_with(pair, "")
        namespace["pool"].shutdown.assert_called_once()
        self.assertEqual(events, ["lead", "eof", "release"])


if __name__ == "__main__":
    unittest.main()
