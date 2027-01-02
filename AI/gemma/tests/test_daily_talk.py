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

    def reply(self, text, *answers, backup=False, history=()):
        left = list(answers) or ["엉뚱한 말이에요."]
        with patch.object(rt, "slm_chat_fit", lambda *args: left.pop(0) if len(left) > 1 else left[0]), \
                patch.object(rt, "slm_route", lambda: (rt.SLM_URL, backup)):
            return rt.slm_line("reply", None, text, list(history), "네, 듣고 있어요.")

    def test_ready_answers(self):        # 2027-01-02 Gemma나 카나나가 엉뚱하게 답한 말
        for said, kept in (("우리 강아지가 죽었어", "아프|허전"), ("어제 친구가 돌아가셨어", "아프|허전"), ("내일이 제사야", "쉬엄"), ("목말라", "물"), ("귀가 잘 안 들려", "이비인후과"),
                           ("다리에 쥐가 났어", "주물러"), ("밥이 안 넘어가", "억지로"), ("여기가 어디야?", "위치"), ("왜 대답을 안 해", "못 들었"), ("보일러가 안 켜져", "관리실"),
                           ("의사가 혈압이 높대", "의사 선생님"), ("나 늙었나 봐", "아니에요"), ("티비가 재미없어", "이야기"), ("잠이 안 와", "눈 감고|편하게"), ("심장이 두근거려", "119"), ("비 오면 무릎이 쑤셔", "궂으면"), ("오줌 쌌어", "괜찮아요"),
                           ("누가 왔나 봐", "물어보세요"), ("초인종 소리 났어", "물어보세요"), ("냄새가 나", "가스"), ("고향 가고 싶다", "고향은"), ("국이 짜", "입에"),
                           ("너 때문에 못 살아", "죄송"), ("내가 몇 살이더라", "태어나")):
            for backup in (False, True):
                self.assertRegex(self.reply(said, backup=backup), kept, said)

    def test_does_not_pretend_to_know(self):
        for said, kept in (("문 잠갔나?", "볼 수 없어요"), ("현관문 잠갔는지 모르겠네", "볼 수 없어요"), ("가스 불 껐나?", "눈으로"), ("내가 불 끄고 왔나?", "눈으로"), ("다리미 껐던가", "눈으로"),
                           ("어제 누가 왔다 갔어?", "몰라요"), ("우리 아들 언제 온대?", "몰라요"), ("옆집 할머니 어디 갔어?", "몰라요"), ("손주가 몇 살이지?", "못 들었"), ("내 안경 어디 있어?", "못 봤"),
                           ("리모컨 어디 뒀더라", "못 봤"), ("병원 예약이 언제지?", "예약을 볼 수"), ("너 가족 있어?", "로봇"), ("너 나랑 어제 산책 갔었지?", "기억이 없"), ("우리 어제 윷놀이 했지?", "기억이 없"),
                           ("너 몇 시에 일어났어?", "안 자요"), ("내가 아침에 뭐 먹었지?", "못 들었|몰라"), ("내가 아까 뭐라고 했어?", "못 들었|몰라")):
            for backup in (False, True):
                self.assertRegex(self.reply(said, "네, 그럼요. 잠겨 있어요.", backup=backup), kept, said)
        for said in ("문 닫았어", "창문 닫았어", "불 껐어", "아들이 왔어", "딸이 내일 온대", "화장실 어디 있어?", "나 어제 시장 갔어", "너 어디 있어?", "우리 집에 놀러 와", "병원 어디 있어?"):
            self.assertIsNone(rt.unknown_answer(said, []), said)

    def test_says_it_does_not_know(self):
        for said in ("저 산 이름이 뭐야?", "삼각형 넓이는 어떻게 구해", "김장은 언제 하지?", "저 가수 이름이 뭐더라"):
            self.assertIn(self.reply(said, "벌써 3월이에요.", backup=True), rt.DONT_KNOW, said)      # 작은 모델에는 묻지 않는다
        asked = []
        with patch.object(rt, "slm_chat_fit", lambda messages, temperature: asked.append(messages[0]["content"]) or "한글을 만드신 분이에요."), \
                patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)):
            self.assertIn("한글", rt.slm_line("reply", None, "세종대왕이 누구야?", [], "네."))
            rt.slm_line("reply", None, "오늘 병원 갔다 왔어", [], "네.")
        self.assertTrue(asked[0].endswith(rt.HONEST) and not asked[1].endswith(rt.HONEST))
        for said in ("뭐라도 먹어야지", "어디 좀 다녀왔어", "진짜?", "그치?", "우리 뭐 할까?", "오늘 시장 갔다 왔어"):
            self.assertFalse(rt.asks(said), said)

    def test_sees_nothing_without_a_scene(self):
        for said in ("지금 내 손에 뭐 있어?", "이거 뭐야?", "내 옷 무슨 색이야?"):
            self.assertIn(self.reply(said, "컵이에요."), rt.CANNOT_SEE, said)
        seen = {"present": True, "emotion": "neutral", "action": "none", "event": "A person is holding a cup."}
        self.assertIsNone(rt.blind_answer("지금 내 손에 뭐 있어?", seen))
        self.assertIn(rt.blind_answer("이 컵 무슨 색이야?", seen), rt.CANNOT_SEE)           # 장면 글에 색이 없다
        self.assertIsNone(rt.blind_answer("이 컵 무슨 색이야?", {**seen, "event": "빨간 컵을 들고 있다"}))
        sitting = {**seen, "event": "의자에 앉아 정면을 보고 있다"}      # 1/2 "파란색이에요", "그림이에요"라고 지어냈다
        for said in ("지금 내 손에 뭐 있어?", "이거 무슨 색이야?", "이거 뭐야?", "내 뒤에 누구 있어?"):
            self.assertIn(rt.blind_answer(said, sitting), rt.CANNOT_SEE, said)

    def test_remembers_what_was_just_said(self):           # 1/2 실제 대화. "저녁 메뉴 추천해달라고 하셨어요"라고 했다
        history = []
        for said, line in (("저녁 메뉴 추천해줘.", "된장찌개 어떠세요?"), ("오늘 날씨 어때?", "맑아요."),
                           ("시장에 다녀왔어.", "신선한 거 많이 사 오셨어요?"), ("사과 하나 샀어.", "사과요.")):
            history += [{"role": "user", "content": said}, {"role": "assistant", "content": line}]
        for ask in ("내가 뭐라고 했더라?", "내가 아까 뭐라 그랬지?", "우리 무슨 얘기 했지?", "내가 뭐라고 했어"):
            answer = self.reply(ask, "저녁 메뉴 추천해달라고 하셨어요.", history=history)
            self.assertTrue("시장에 다녀왔어" in answer and "사과 하나 샀어" in answer, f"{ask} {answer}")
        self.assertEqual(rt.i_said_answer("내가 방금 뭐라고 했지?", history), "'사과 하나 샀어'라고 하셨어요.")
        asked = history + [{"role": "user", "content": "내가 뭐라고 했더라?"}, {"role": "assistant", "content": "…"}]
        self.assertIn("사과 하나 샀어", rt.i_said_answer("내가 뭐라고 했더라?", asked))
        self.assertIn("날씨", rt.i_said_answer("그전에는?", asked))
        self.assertIn("시장에 다녀왔", rt.recall_answer("나 어디 갔다 왔지?", history))
        self.assertIn(rt.i_said_answer("내가 뭐라고 했더라?", []), rt.NEVER_HEARD)
        self.assertIn("사과요", rt.again_answer("너 방금 뭐라고 했어?", history))
        for said in ("의사가 뭐라고 했더라?", "내가 뭐 샀다고 했지?", "뭐 먹을까?", "그전에 밥부터 먹자"):
            self.assertIsNone(rt.i_said_answer(said, history), said)

    def test_family_name_is_not_a_question_about_mobi(self):      # 1/2 "저는 돌봄 로봇 모비예요."
        for said, name in (("내 손주의 이름은 은주야.", "은주라는"), ("손주의 이름은 은주.", "은주라는"), ("우리 딸 이름은 지연이야", "지연이라는"),
                           ("아들 이름은 민수예요", "민수라는")):
            self.assertIn(name, self.reply(said, "저는 돌봄 로봇 모비예요."), said)
        told = [{"role": "user", "content": "내 손주의 이름은 은주야."}, {"role": "assistant", "content": "은주라는 이름이 참 예쁘네요."}]
        self.assertEqual(rt.name_answer("어? 내 손주 이름이 뭐더라?", told), "손주 이름은 은주라고 하셨어요.")
        for said in ("내 손주 이름이 뭐더라?", "우리 딸 이름 알아?", "이름이 뭐야?", "손주 이름 기억나?", "딸 이름이 예뻐"):
            self.assertIsNone(rt.told_name_answer(said), said)

    def test_alone_after_a_fall(self):                    # 1/2 "가까운 사람이 없어" → "외로우시겠어요. 제가 옆에 있을게요."
        with patch.object(rt, "FELL_LATELY", lambda: True):
            for said, must in (("가까운 사람이 없어.", "119"), ("아니 가까운 사람 없다니까", "119"), ("주변에 아무도 없어", "119"), ("혼자 있어", "119"),
                               ("전화기가 없어", "도와주세요"), ("핸드폰이 멀리 있어", "도와주세요"), ("네가 전화해줘", "전화를 걸 수 없어요"),
                               ("어떡하지?", "119"), ("움직일 수가 없어", "119"), ("허리가 아파", "119")):
                for backup in (False, True):
                    self.assertIn(must, self.reply(said, "외로우시겠어요.", backup=backup), said)
            for said in ("괜찮아", "이제 안 아파", "응 괜찮아. 괜찮다고."):
                self.assertIn(self.reply(said, "많이 불편하시겠어요."), rt.FINE_REPLY, said)
            self.assertIn("모비", self.reply("이름이 뭐야?"))
        with patch.object(rt, "FELL_LATELY", None):
            self.assertIsNone(rt.after_fall_answer("집에 아무도 없어"))

    def test_fine_after_being_asked(self):                # 1/2 "괜찮아." → "혹시 괜찮으신지 제가 확인할 수 있을까요?"
        asked = [{"role": "assistant", "content": rt.OPENERS["cover_face"][1]}]
        for said in ("괜찮아.", "괜찮다고. 괜찮아.", "아니야 괜찮아"):
            self.assertIn(self.reply(said, "제가 확인할 수 있을까요?", history=asked), rt.FINE_REPLY, said)
        self.assertIsNone(rt.fine_answer("괜찮아", []))
        self.assertIsNone(rt.fine_answer("안 괜찮아", asked))

    def test_backup_talk_on_the_robot(self):              # 1/2 PC와 끊고 카나나와 나눈 실제 대화
        for said in ("나 가스 불 건나 기억이 안 나.", "가스 불 껐나 모르겠네", "가스 켜 놓고 나온 것 같아", "다리미 껐는지 깜빡했어"):
            self.assertIn("눈으로 꼭 확인", self.reply(said, "가스 불 건드린 거면 더 위험할 수 있어요.", backup=True), said)
        for said in ("세종 대왕이 누구게.", "저기가 어디게", "오늘 무슨 요일이게"):
            self.assertTrue(rt.asks(said), said)
        self.assertIn(self.reply("세종 대왕이 누구게.", "세종 대왕은 조선의 5대 왕이에요.", backup=True), rt.DONT_KNOW)
        self.assertNotIn(self.reply("응 오케이 좋아?", "좋아요!", backup=True), rt.DONT_KNOW)
        for said in ("가스 요금이 올랐어", "불고기 먹었어"):
            self.assertIsNone(rt.unknown_answer(said, []), said)

    def test_tells_a_whole_story(self):                   # 1/2 "곰이 꿀벌 떼를 만났어요."에서 끝났다
        for said in ("재미있는 이야기 해봐.", "재미있는 이야기 들려줘", "재밌는 얘기 해줘", "웃긴 얘기 하나 해줘", "심심해 이야기 좀 해줘", "이야기 하나 해줘",
                     "개민은 이야기 하나만 해 줘.", "재미있는 이야기 하나만 해달라고.", "있는 이야기 하나만 해줘.", "재밌는 이야기 해달라니까"):
            self.assertIn(self.reply(said, "옛날에 곰 한 마리가"), rt.FUNNY_STORIES, said)
        for said in ("옛날이야기 해줘", "옛날 얘기 들려줘", "무서운 얘기 해줘"):
            self.assertIn(self.reply(said), rt.OLD_STORIES, said)
        history, told = [], []
        for said in ("재미있는 이야기 해줘", "하나 더", "또 해줘", "재밌다 더 해줘", *["하나 더"] * (len(rt.FUNNY_STORIES) - 4)):
            line = self.reply(said, history=history)
            told.append(line)
            history += [{"role": "user", "content": said}, {"role": "assistant", "content": line}]
        self.assertEqual(sorted(told), sorted(rt.FUNNY_STORIES))      # 같은 이야기를 되풀이하지 않는다
        self.assertTrue(self.reply("재미없어", history=history).startswith("그럼 다른 이야기"))
        for story in rt.FUNNY_STORIES + rt.OLD_STORIES:
            self.assertTrue(80 < len(story) < 260 and story[-1] in "?.'", story)
            self.assertLess(len(story), 185, story)
        for story in rt.FUNNY_STORIES:                     # 마지막 말 앞에서 잠깐 쉰다
            front, punch = rt.split_punch("그럼 다른 이야기 해 드릴게요. " + story)
            self.assertTrue(punch.startswith("'") and len(punch) < 60 and front.endswith((".", "도", ",", "면서")), (front[-10:], punch))
        self.assertEqual(rt.split_punch("된장찌개 어떠세요?"), ("된장찌개 어떠세요?", ""))
        for said in ("이상해.", "그냥 이상하다고.", "재미없어.", "이게 재밌는 거야? 좀 아닌 것 같은데?", "별로야"):      # 1/2 실제로 하신 말
            for since in ([], [{"role": "user", "content": "이건 또 뭐야"}, {"role": "assistant", "content": "제가 방금 해드린 이야기요."}]):
                line = self.reply(said, history=[{"role": "assistant", "content": rt.FUNNY_STORIES[0]}, *since])
                self.assertIn(line.removeprefix("그럼 다른 이야기 해 드릴게요. "), rt.OLD_STORIES, said)
        for said in ("우리 손주 이야기 하나 해줘", "친구 얘기 하나만 해줘", "내 이야기 하나 해 줄래", "내 이야기 좀 들어줘", "이야기하자", "하나 더", "이상해", "재미없어", "친구가 얘기 해줬어", "무슨 이야기 했더라"):
            self.assertIsNone(rt.story_answer(said, []), said)

    def test_question_at_the_end_is_heard(self):         # 1/2 실제로 하신 말
        with patch.object(rt, "USER_NAME", lambda user_id: "가빈"), patch.object(rt, "current_user_id", lambda st: "ga_bin"):
            for said in ("여기 나중에 얼굴을 등록해야지. 얘가 알아보거든요. 내 이름이 뭐게?", "몇 살이냐 물어본 거야. 내 이름 뭐게.", "내 이름 뭐게?",
                         "응. 내 이름 뭐게?", "응, 내 이름 뭐게?", "야. 내 이름이 뭐야?", "어 내 이름 뭐게"):
                self.assertIn("가빈님이시잖아요", self.reply(said), said)
        self.assertIn(self.reply("재민이 이거 위치. 재밌는 이야기 하나만 해줘."), rt.FUNNY_STORIES)
        self.assertRegex(self.reply("아까 물어본 거 말고. 지금 몇 시야?"), "시")
        self.assertRegex(self.reply("쟤 이름이 뭐야? 아니 숨이 안 쉬어져"), "119")
        for said in ("나 고마워.", "응 고마워", "나 진짜 고맙다"):
            self.assertRegex(self.reply(said), "천만에요|기뻐요", said)

    def test_my_name_in_many_ways(self):
        from voice_vision_chat_whisper import unslur
        with patch.object(rt, "USER_NAME", lambda user_id: "가빈"), patch.object(rt, "current_user_id", lambda st: "ga_bin"):
            for said in ("내 이름 뭐게", "내 이름 오게.", "내 이름이 모게?", "모비야, 내 이름 뭐게?", "그럼 내 이름 뭐게?", "내 이름은 뭐게?", "나 누구게?", "너 내 이름 뭔지 알아?"):
                self.assertIn("가빈님이시잖아요", self.reply(unslur(said), "저는 돌봄 로봇 모비예요."), said)
            for said in ("네 이름이 뭐게?", "네 이름이 뭐야?", "네 이름 뭐야", "너 이름이 뭐야?", "이름 오게."):
                self.assertNotIn("가빈", self.reply(unslur(said), "저는 모비예요."), said)
        for said in ("이름 보게 좀 비켜", "내 이름 바꿨어"):
            self.assertEqual(unslur(said), said)

    def test_who_holds_office_now(self):                 # 1/2 지난 대통령을 "현재 대통령"이라고 했다
        for said, must in (("우리나라 대통령이 누구야?", "이재명"), ("대통령 누구야", "이재명"), ("대통령 이름이 뭐야?", "이재명"), ("지금 총리 이름이 뭐야", "한성숙"), ("총리가 누구야?", "한성숙"),
                           ("아까 물어본 거 말고. 대통령이 누구야?", "이재명")):
            with patch.object(rt.offices, "who", {"대통령": "이재명", "총리": "한성숙"}.get):
                self.assertIn(must, self.reply(said, "현재 대통령은 아무개예요."), said)
            with patch.object(rt.offices, "who", lambda office: None):         # 확인하지 못했으면 아는 척하지 않는다
                self.assertIn("모르겠어요", self.reply(said, "현재 대통령은 아무개예요."), said)
        self.assertIn("모르겠어요", self.reply("서울 시장이 누구지?", "아무개예요."))
        for said in ("미국 대통령이 누구야?", "초대 대통령이 누구야?", "전 대통령이 누구야?", "세종대왕이 누구야?", "시장에서 누구 만났어", "시장 뭐 사러 가지"):
            self.assertNotRegex(self.reply(said, "글쎄요."), "이재명|한성숙", said)

    def test_passing_by_is_not_weather(self):
        self.assertFalse(rt.weather_topic("마이크가 이렇게 방향을 지나가지고 안 돼요", []))
        self.assertTrue(rt.weather_topic("오늘 나가도 될까", []))

    def test_goes_on_with_what_mobi_offered(self):        # 1/2 "또 해 드릴까요?" → "해줘" → "어떤 것을 해 드릴까요?"
        def after(line, said):
            return self.reply(said, history=[{"role": "user", "content": "음"}, {"role": "assistant", "content": line}])
        for said in ("해줘.", "응", "어, 해 줘", "그래 해봐"):
            self.assertIn(after("다른 재미난 이야기 또 해 드릴까요?", said), rt.FUNNY_STORIES, said)
        for said in ("다른 재미난 이야기 또 알려줘.", "재미있는 이야기 더 해줘"):
            self.assertIn(self.reply(said), rt.FUNNY_STORIES, said)
        for said in ("어, 내줘.", "응"):
            self.assertIn("뭘까요?", after("수수께끼 하나 내 드릴까요?", said), said)
        rt._riddle["now"] = None
        self.assertIn(after(rt.FUNNY_STORIES[0], "또 해줘"), rt.FUNNY_STORIES[1:])
        for said in ("싫어", "아니", "저녁 먹었어"):
            self.assertEqual(rt.go_ahead(said, [{"role": "assistant", "content": "이야기 하나 해 드릴까요?"}]), said)
        self.assertEqual(rt.go_ahead("응", [{"role": "assistant", "content": "저녁은 드셨어요?"}]), "응")

    def test_no_thanks_to_an_offer(self):
        offer = [{"role": "assistant", "content": "정답은 무지개예요. 비가 그치면 하늘에 뜨지요. 수수께끼 하나 더 해 볼까요?"}]
        for said in ("괜찮아.", "아니 됐어", "아니야 나중에", "이제 그만할래", "아니"):
            self.assertIn(self.reply(said, history=offer), rt.NO_THANKS_REPLY, said)
        self.assertNotIn(self.reply("괜찮아", history=[{"role": "assistant", "content": "괜찮으세요? 다치거나 아픈 곳이 있나요?"}]), rt.NO_THANKS_REPLY)

    def test_riddles(self):
        self.addCleanup(rt._riddle.update, now=None, used=[])
        for asked in ("수수께끼 하나 내줘.", "수수께끼 하나만 내줄래?"):
            line = self.reply(asked)
            self.assertTrue(line.startswith("좋아요") and line.endswith("뭘까요?"), line)
        question, answers, why = rt._riddle["now"]
        self.assertIn(self.reply("코끼리"), rt.RIDDLE_WRONG)      # "감자"는 정답이 "탁자"일 때 비슷한 소리로 통한다
        self.assertIn(f"'{answers[0][0]}' 자로", self.reply("힌트 줘"))
        for said in ("뭐라고?", "어, 내줘.", "문제 다시"):
            self.assertEqual(self.reply(said), question, said)
        for said in ("음...", "그리고."):
            self.assertIn("천천히 생각", self.reply(said), said)
        line = self.reply(answers[0] + "!")
        self.assertRegex(line, "^딩동댕")
        for said in ("응", "하나 더", "그래 해줘"):
            self.assertRegex(self.reply(said, history=[{"role": "assistant", "content": line}]), "뭘까요\\?$", said)
        for said in ("뭔데?", "모르겠어", "정답이 뭐야?", "답 알려줘", "그게 뭐야?", "몰라 포기"):      # 1/2 "뭔데?" → "계절이에요"
            _, answers, why = rt._riddle["now"]
            for riddle in rt.RIDDLES:                     # 설명이 길어도 이어진다
                told = [{"role": "assistant", "content": f"정답은 {riddle[1][0]}예요. {riddle[2]} {rt.RIDDLE_AGAIN}"}]
                self.assertEqual(rt.go_ahead("응 응.", told), "수수께끼 내줘", riddle)
            line = self.reply(said, "옷을 벗고 입는 것은 '계절'이에요.")
            self.assertRegex(line, f"^정답은 {answers[0]}(?:예|이에)요\\. ", said)
            self.assertIn(why, line)
            self.reply("수수께끼 내줘")
        pick = {riddle[1][0]: riddle for riddle in rt.RIDDLES}
        for answer, said, right in (("베개", "피겟?", True), ("베개", "배게", True), ("나무", "나모지", True), ("바지", "파지야", True), ("무지개", "무찌개", True), ("사람", "사라미야", True),
                                    ("베개", "이불", False), ("나무", "꽃", False), ("바지", "양말", False), ("우산", "장화", False), ("나이", "밥", False), ("나무", "감자", False)):
            rt._riddle.update(now=pick[answer], until=rt.time.time() + 60)
            self.assertEqual(self.reply(said).startswith("딩동댕"), right, (answer, said))
        self.reply("수수께끼 내줘")
        self.assertIn("여기까지", self.reply("그만할래"))
        self.assertIsNone(rt.riddle_answer("감자"))
        self.reply("수수께끼 내줘")
        self.assertRegex(self.reply("가슴이 아파"), "119")       # 놀이보다 응급이 먼저다
        self.reply("수수께끼 내줘")
        self.assertEqual(self.reply("우리 손주가 내일 놀러 온다고 전화했어", "손주분 오시면 좋으시겠어요."), "손주분 오시면 좋으시겠어요.")

    def test_recipe_then_another_menu(self):              # 1/2 "화분에 물 주시는 건 어떠세요?"
        rt._talking_food = True
        self.addCleanup(setattr, rt, "_talking_food", False)
        self.assertEqual(rt.idea_topic("레시피 알려줘"), (False, False, False))
        self.assertTrue(rt.idea_topic("다른 것도 알려줘.")[2])

    def test_asks_again_kindly(self):
        for stiff in ("요청하신 내용이 불완전하여 뜻을 알 수 없습니다. 다시 말씀해 주시겠어요?", "말씀하신 내용이 불완전하여 정확한 답변을 드리기 어렵습니다."):
            self.assertIn(self.reply("어 그게 거시기 뭐냐 그 위에", stiff), rt.ASK_ONCE_MORE)

    def test_first_words_match_the_reason(self):          # 1/2 얼굴을 가렸는데 Gemma가 "만나서 반가워요."
        st = {"present": True, "emotion": "neutral", "action": "cover_face", "event": ""}
        with patch.object(rt, "slm_chat_fit", lambda *args: "만나서 반가워요."), patch.object(rt, "slm_route", lambda: (rt.SLM_URL, False)):
            said = [rt.make_line("opener", st, "", b"", [], opener="cover_face") for _ in range(4)]
            self.assertTrue(all("얼굴을 가리" in line for line in said), said)
            self.assertEqual(len(set(said)), 2)           # 같은 말만 되풀이하지 않는다
            for reason in ("sad", "angry", "trend_down"):
                self.assertIn(rt.make_line("opener", st, "", b"", [], opener=reason), rt.OPENERS[reason])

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
                             "그럼 손가락을 접었다 펴 보세요. 손이 한결 부드러워져요.")
            self.assertEqual(rt.suggest("심심하시군요. 여행 방송 한번 어떠세요?", True, "방송"), "그럼 여행 방송 한번 어떠세요?")


if __name__ == "__main__":
    unittest.main()
