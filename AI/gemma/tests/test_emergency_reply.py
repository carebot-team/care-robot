"""보내지 않은 알림을 보냈다고 말하지 않는지 확인한다."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402


SAID = ("살려줘", "숨을 못 쉬겠어", "피가 많이 나", "할머니가 쓰러졌어요", "남편이 정신을 잃었어요", "구급차 불러줘")


class EmergencyReply(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for change in (patch.object(rt, "ALERT_LOG", str(Path(folder.name) / "alerts.csv")), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def replies(self):
        return [rt.emergency_answer(text) for text in SAID for _ in range(3)]

    def test_no_alert_is_claimed_and_119_is_told(self):
        for reply in self.replies():
            self.assertIn("119에", reply)
            self.assertNotIn("알림", reply)

    def test_sent_only_when_delivery_is_confirmed(self):
        def broken(kind, text):
            raise OSError("와이파이 끊김")

        for send, claimed in ((lambda kind, text: True, True), (lambda kind, text: None, False), (broken, False)):
            with patch.object(rt, "ALERT_READY", True), patch.object(rt, "send_alert", send):
                replies = self.replies()
            self.assertFalse(any("{" in reply for reply in replies))
            self.assertTrue(all("119에" in reply for reply in replies))
            self.assertEqual(any("알림을 보냈어요" in reply for reply in replies), claimed)

    def test_fall_and_chest_checks_do_not_promise_alerts(self):
        for text in ("방금 넘어졌어", "가슴이 답답해"):
            for _ in range(3):
                self.assertNotIn("알림", rt.emergency_answer(text) or "")
