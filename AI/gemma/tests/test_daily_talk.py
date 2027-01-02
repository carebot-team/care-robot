"""어르신이 자주 하시는 말에 엉뚱하게 답하지 않는지. 모델 없이 실행한다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402


class DailyTalk(unittest.TestCase):
    def setUp(self):
        for name, value in (("USE_MEMORY", False), ("USE_WEATHER", False), ("print", lambda *a, **k: None)):
            change = patch.object(rt, name, value, create=True)
            change.start()
            self.addCleanup(change.stop)

    def reply(self, text, *answers, backup=False):
        left = list(answers) or ["엉뚱한 말이에요."]
        with patch.object(rt, "slm_chat_fit", lambda *args: left.pop(0) if len(left) > 1 else left[0]), \
                patch.object(rt, "slm_route", lambda: (rt.SLM_URL, backup)):
            return rt.slm_line("reply", None, text, [], "네, 듣고 있어요.")

    def test_ready_answers(self):        # 2027-01-02 Gemma나 카나나가 엉뚱하게 답한 말
        for said, kept in (("우리 강아지가 죽었어", "아프|허전"), ("어제 친구가 돌아가셨어", "아프|허전"), ("내일이 제사야", "쉬엄"), ("목말라", "물"), ("귀가 잘 안 들려", "이비인후과"),
                           ("다리에 쥐가 났어", "주물러"), ("밥이 안 넘어가", "억지로"), ("여기가 어디야?", "위치"), ("왜 대답을 안 해", "못 들었"), ("보일러가 안 켜져", "관리실"),
                           ("의사가 혈압이 높대", "의사 선생님"), ("나 늙었나 봐", "아니에요"), ("티비가 재미없어", "이야기"), ("잠이 안 와", "눈 감고|편하게"), ("심장이 두근거려", "119"), ("비 오면 무릎이 쑤셔", "궂으면"), ("오줌 쌌어", "괜찮아요"),
                           ("누가 왔나 봐", "물어보세요"), ("초인종 소리 났어", "물어보세요"), ("냄새가 나", "가스"), ("고향 가고 싶다", "고향은"), ("국이 짜", "입에"),
                           ("너 때문에 못 살아", "죄송"), ("내가 몇 살이더라", "태어나")):
            for backup in (False, True):
                self.assertRegex(self.reply(said, backup=backup), kept, said)

    def test_film_is_not_a_person(self):
        self.assertIn("어떤 게", rt.offline_answer("영화 보고 싶다"))

    def test_other_talk_is_left_to_the_model(self):
        for said in ("목소리가 좋네", "내 목도리 어디 있지?", "쥐 잡았어", "전기밥솥 샀어", "젊었을 때 제사를 많이 지냈어", "여기 어디 앉을까?", "개나리가 폈어", "전화가 안 와", "약국에 갔다 왔어",
                     "당근이 있다고?", "새 옷 샀어", "영감이 보고 싶네", "너 몇 살이야?", "누가 전화했어?", "좋은 냄새 나네", "내 고향은 여수야", "딸이 왔어",
                     "오늘 비 와?", "눈 온다"):
            self.assertIsNone(rt.daily_answer(said), said)

    def test_small_model_does_not_make_up_time_or_holidays(self):
        for wrong in ("아, 오늘이 말복이네요.", "지금 밤 11시 반이에요.", "천천히 한 숟."):
            self.assertNotIn(wrong[:6], self.reply("내일 딸이 온대", wrong, backup=True))
        self.assertIn("추석", self.reply("추석에 딸이 온대", "추석에 오신다니 반가우시겠어요.", backup=True))

    def test_suggestion_is_not_lost_with_the_first_words(self):
        with patch.object(rt._suggested, "remember", lambda line: None):
            self.assertEqual(rt.suggest("심심하시다면 손가락을 접었다 펴 보세요. 손이 한결 부드러워져요.", True, "손"),
                             "에이, 그럼 손가락을 접었다 펴 보세요. 손이 한결 부드러워져요.")
            self.assertEqual(rt.suggest("심심하시군요. 여행 방송 한번 어떠세요?", True, "방송"), "에이, 그럼 여행 방송 한번 어떠세요?")


if __name__ == "__main__":
    unittest.main()
