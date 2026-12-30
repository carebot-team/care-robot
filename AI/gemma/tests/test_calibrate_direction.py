"""방향 보정이 네 방향을 확인하고, 다른 설정을 지우지 않고 저장하는지 확인한다. 마이크는 가짜다."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gemma.voice import calibrate_direction as calibrate


class CalibrateDirection(unittest.TestCase):
    def run_with(self, *angles):
        heard = iter(angles)
        core = SimpleNamespace(find=lambda **_: object())
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder, "env")
            env.write_text("export TYPECAST_API_KEY=x\nexport MOBI_DOA_FRONT=1\nexport MOBI_DOA_RIGHT=2\n")
            with patch.object(calibrate, "ENV_FILE", env), patch.object(sys, "argv", ["x", "--save"]), \
                    patch.dict(sys.modules, {"usb": SimpleNamespace(core=core), "usb.core": core}), \
                    patch("builtins.input"), patch("builtins.print"), \
                    patch.object(calibrate, "listen", lambda device: [next(heard)] * 10):
                try:
                    calibrate.main()
                except SystemExit as stop:
                    return str(stop), env.read_text()
            return "", env.read_text()

    def test_saves_only_the_two_values(self):
        stop, text = self.run_with(195, 285, 105, 15)
        self.assertEqual(stop, "")
        self.assertEqual(text, "export TYPECAST_API_KEY=x\nexport MOBI_DOA_FRONT=195\nexport MOBI_DOA_RIGHT=285\n")

    def test_wrong_places_are_not_saved(self):
        for angles in ((195, 205), (195, 285, 285, 15)):
            stop, text = self.run_with(*angles)
            self.assertTrue(stop)
            self.assertIn("MOBI_DOA_FRONT=1\n", text)

    def test_scattered_voices_are_not_a_direction(self):
        self.assertIsNone(calibrate.middle([0, 90, 180, 270, 45, 135]))


if __name__ == "__main__":
    unittest.main()
