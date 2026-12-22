import io
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gemma.inference import server
from gemma.integration.world_link import world_link
from gemma.voice import orin_peer


class RuntimeChecks(unittest.TestCase):
    @patch("gemma.integration.world_link.close")
    @patch("gemma.integration.world_link.subprocess.Popen")
    def test_remote_directory(self, popen, close):
        for directory in ("", "~/trial one's/AI", "/tmp/test; echo wrong/AI"):
            with self.subTest(directory=directory), patch.dict(
                os.environ, MOBI_WORLD_DIR=directory
            ):
                popen.return_value.stdout = io.BytesIO(b'{"ready":true}')
                with world_link(["ssh", "test"]):
                    command = popen.call_args.args[0][-1]
                    expected = (directory or "~/mobi/world-input-01/AI").replace(
                        "~/", "$HOME/"
                    )
                    self.assertEqual(shlex.split(command)[:3], ["cd", expected, "&&"])
                    if directory:
                        self.assertIn(
                            shlex.quote(directory.removeprefix("~/")), command
                        )
        with patch.dict(os.environ, MOBI_WORLD_DIR="relative"):
            with self.assertRaises(ValueError), world_link(["ssh", "test"]):
                self.fail("unexpected connection")

    @patch.object(server, "http")
    def test_image_types(self, http):
        http.return_value = {"choices": [{"message": {"content": "ok"}}]}
        with tempfile.TemporaryDirectory() as tmp:
            for suffix in (".JPG", ".jpeg", ".JPEG", ".jpg", ".PNG"):
                path = Path(tmp) / ("image" + suffix)
                path.write_bytes(b"image")
                server.infer("test", [path])
                url = http.call_args.args[1]["messages"][-1]["content"][0]["image_url"][
                    "url"
                ]
                mime = "png" if suffix == ".PNG" else "jpeg"
                self.assertTrue(url.startswith(f"data:image/{mime};base64,"))

    @patch.object(server, "http")
    def test_invalid_reuse(self, http):
        with self.assertRaises(RuntimeError):
            server.infer("test", reuse={"text": "N"})
        http.assert_not_called()

    def test_missing_audio_device_reports_actionable_error(self):
        env = os.environ.copy()
        env.pop("MOBI_SINK", None)
        env["MOBI_MIC_NAME"] = "missing-mobi-test-device"
        result = subprocess.run(
            [sys.executable, "-B", orin_peer.__file__, "--check"],
            env=env,
            capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Audio device check failed:", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    @patch.object(orin_peer, "link", None, create=True)
    @patch.object(orin_peer, "synth")
    def test_bad_pcm(self, synth):
        synth.return_value = b""
        with patch.object(orin_peer.wave, "open") as opened:
            opened.return_value.__enter__.return_value.getframerate.return_value = 16000
            with self.assertRaisesRegex(RuntimeError, "48 kHz"):
                orin_peer.pcm_part("test", True)

    @patch.dict(os.environ, MOBI_TYPECAST_VOICE="test")
    @patch.object(orin_peer, "key", "test", create=True)
    @patch.object(orin_peer.urllib.request, "urlopen")
    @patch.object(orin_peer.sp, "run")
    @patch.object(orin_peer.wave, "open")
    def test_bad_duration(self, opened, run, urlopen):
        wav = opened.return_value.__enter__.return_value
        wav.getframerate.return_value = 48000
        for seconds in (0, 180):
            wav.getnframes.return_value = seconds * 48000
            with self.assertRaisesRegex(RuntimeError, "duration"):
                orin_peer.synth("test")
