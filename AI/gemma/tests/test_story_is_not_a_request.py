"""지난 이야기를 부탁이나 사고로 알아듣지 않는지, 진짜 급한 말은 그대로 알아듣는지. 모델 없이 실행한다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402

MODEL = "그때 이야기를 더 들려주세요."


class StoryIsNotARequest(unittest.TestCase):
    def setUp(self):
        for name, value in (("USE_MEMORY", False), ("USE_WEATHER", False), ("print", lambda *a, **k: None)):
            change = patch.object(rt, name, value, create=True)
            change.start()
            self.addCleanup(change.stop)

    def reply(self, text, history=()):
        rt._suggested.clear()                    # 한마디마다 처음 만난 것처럼. 앞에서 권한 놀이는 다시 권하지 않는다
        rt._refused.clear()
        rt._doing["until"], rt._proverb["now"] = 0.0, None
        with patch.object(rt, "slm_chat_fit", lambda *args: MODEL), patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)):
            return rt.slm_line("reply", None, text, list(history), "네, 듣고 있어요.")

    def test_story_goes_to_the_model(self):      # 2027-01-02 "경로당에서 윷놀이했어" → "속담 이어 말하기 어떠세요?"
        for said in ("경로당에서 윷놀이했어", "우리 손주가 게임을 좋아해", "심심해서 밖에 나갔다 왔어", "젊을 때 약국을 했어",
                     "딸이 병원에서 일했어", "어릴 때 나무에서 떨어진 적이 있어", "애들한테 미안해"):
            with self.subTest(said):
                self.assertEqual(self.reply(said), MODEL)

    def test_real_emergencies_are_still_heard(self):
        for said, kept in (("나 지금 넘어졌어", "119"), ("어릴 때처럼 넘어졌어 지금 아파", "119"), ("친구가 쓰러졌어", "119"), ("아침에 쓰러졌었어", "119"),
                           ("아들이 쓰러진 적이 있는데 지금 또 쓰러졌어", "119"), ("젊어서부터 가슴이 아파서 숨이 차", "119"), ("숨이 안 쉬어져", "119"),
                           ("집에 도둑이 들었어", "112"), ("모르는 사람이 집에 들어왔어", "112"), ("길을 잃었어", "112"),
                           ("어릴 때부터 죽고 싶었어", "109"), ("약을 두 번 먹었어", "약국이나 병원"), ("불이 났어", "119")):
            with self.subTest(said):
                self.assertIn(kept, self.reply(said))

    def test_enough_means_enough(self):          # "아니야 됐어"에 다른 놀이를 또 권했다
        answer = self.reply("아니야 됐어")
        self.assertNotIn("어떠세요", answer)
        self.assertNotEqual(answer, MODEL)

    def test_asking_to_play_still_works(self):
        for said in ("나랑 놀자", "게임하자", "심심해"):
            with self.subTest(said):
                self.assertIn("어떠세요", self.reply(said))

    def test_place_is_not_a_lost_thing(self):    # "제주도는 어디에 있어?" → "마지막으로 쓰신 데부터 천천히 찾아보세요."
        for said in ("제주도는 어디에 있어?", "부산 어디 있어?", "서울역은 어디 있어?"):
            with self.subTest(said):
                self.assertEqual(self.reply(said), MODEL)
        for said in ("우산 어디 있어?", "내 안경 어디 뒀지", "접시 어디 있어"):
            with self.subTest(said):
                self.assertIn("찾아보세요", self.reply(said))

    def test_remembers_five_exchanges(self):     # 세 번만 기억해서 "은주"라는 이름을 잊었다
        self.assertEqual(rt.PC_PAIRS, 5)


if __name__ == "__main__":
    unittest.main()
