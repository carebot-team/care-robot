"""대통령과 총리 이름을 뒤에서 확인하고, 바뀌면 확실할 때만 바꾸는지. 인터넷 없이 실행한다."""

from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import offices  # noqa: E402


def claim(who, rank="normal", ended=False, kind="value"):
    snak = {"snaktype": kind}
    if kind == "value":
        snak["datavalue"] = {"value": {"id": who}}
    return {"mainsnak": snak, "rank": rank, "qualifiers": {"P582": []} if ended else {}}


class Offices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for change in (patch.object(offices, "FILE", Path(folder.name) / "a/offices.json"), patch("builtins.print"),
                       patch.object(offices, "CHECKED_AT", datetime.now().isoformat()),
                       patch.dict(offices._state, data=None, trying=False, tried=float("-inf"))):
            change.start()
            self.addCleanup(change.stop)

    def test_one_person_in_office(self):
        self.assertEqual(offices.in_office([claim("Q1", ended=True), claim("Q2"), claim("", kind="somevalue")]), "Q2")
        self.assertEqual(offices.in_office([claim("Q1"), claim("Q2", "preferred")]), "Q2")
        self.assertIsNone(offices.in_office([claim("Q1"), claim("Q2")]))          # 누가 맞는지 모르면 쓰지 않는다
        self.assertIsNone(offices.in_office([]))

    def test_new_name_is_believed_the_second_time(self):
        now = datetime.now()
        self.assertEqual(offices.who("대통령"), "이재명")
        offices.note("대통령", "김모비", now)
        self.assertIsNone(offices.who("대통령"))                      # 바뀌었다는 말이 있으면 확실해질 때까지 모른다고 한다
        offices.note("대통령", "김모비", now + timedelta(hours=1))
        self.assertIsNone(offices.who("대통령"))
        offices.note("대통령", "김모비", now + timedelta(hours=24))
        self.assertEqual(offices.who("대통령"), "김모비")
        self.assertEqual(offices.who("총리"), "한성숙")

    def test_prank_that_is_undone_changes_nothing(self):
        now = datetime.now()
        offices.note("대통령", "홍길동", now)
        offices.note("대통령", "이재명", now + timedelta(hours=24))
        self.assertEqual(offices.who("대통령"), "이재명")

    def test_kept_in_a_file_and_survives_no_internet(self):
        with patch.object(offices, "look_up", {"대통령": "이재명", "총리": "박모비"}.get):
            offices.check()
        self.assertTrue(offices.FILE.exists())
        offices._state["data"] = None
        self.assertEqual(offices.load()["총리"]["new"], "박모비")
        with patch.object(offices, "look_up", side_effect=OSError("끊김")):
            offices.check()
        self.assertEqual(offices.who("대통령"), "이재명")
        offices.load()["대통령"]["at"] = (datetime.now() - timedelta(days=offices.KEEP_DAYS + 1)).isoformat()
        self.assertIsNone(offices.who("대통령"))                      # 너무 오래 확인하지 못했다

    def test_checks_once_a_day(self):
        with patch.object(offices.threading, "Thread") as thread:
            offices.refresh()
            offices.refresh()
            self.assertEqual(thread.call_count, 1)
            offices._state.update(trying=False, tried=float("-inf"))
            offices.load()["checked"] = datetime.now().isoformat()
            offices.refresh()
            self.assertEqual(thread.call_count, 1)


if __name__ == "__main__":
    unittest.main()
