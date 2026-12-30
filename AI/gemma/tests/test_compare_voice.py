"""목소리 비교 도구가 말소리만 잘라 쓰고, 이상한 이름은 받지 않는지 확인한다."""

import unittest

import numpy as np

from gemma.experiments import compare_voice as voice


class CompareVoice(unittest.TestCase):
    def test_strange_names_are_refused_before_recording(self):
        for name in ("..", "../keep", "/", "gabin/x", "a b", ""):
            with self.assertRaises(SystemExit):
                voice.record(name)

    def test_only_speech_is_kept(self):
        tone = (np.sin(np.arange(16000) / 5) * 8000).astype("<i2")
        quiet = np.zeros(16000, "<i2")
        self.assertTrue(16000 <= len(voice.speech_part(np.r_[quiet, tone, quiet])) <= 19200)
        self.assertIsNone(voice.speech_part(quiet))
        self.assertIsNone(voice.speech_part(np.r_[quiet, tone[:1600], quiet]))   # 0.1초 소리


if __name__ == "__main__":
    unittest.main()
