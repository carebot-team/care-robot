"""로봇이 PC 음성 버전과 같은 말을 Gemma에 보내는지, 로봇에서 지켜야 할 것(응급·못 하는 약속·기억)은 남는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from gemma.dialogue.prompts import dialogue_request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402

TALK = [("나 오늘 시장 다녀왔어", "시장 다녀오셨군요! 뭐 사셨어요?"), ("사과를 샀어", "사과 맛있겠어요.")]
ROBOT = [m for q, a in TALK for m in ({"role": "user", "content": f"[어르신의 말] {q}"}, {"role": "assistant", "content": a})]
PC = [m for q, a in TALK for m in ({"role": "user", "content": q}, {"role": "assistant", "content": a})]


class PcDialogue(unittest.TestCase):
    def setUp(self):
        rr._offered.update(act=None, line="", step=0)
        rr._refused.clear()
        rr._suggested.clear()
        rr._reply_count.clear()
        rr._doing["until"], rr._proverb["now"] = 0.0, None
        rr._last_refusal_t, rr._refusal_count, rr._talking_food = 0.0, 0, False
        rr._pc = None
        for change in (patch.object(rr, "PROMPT_STYLE", "pc"), patch.object(rr, "OWN_WORDS", False), patch.object(rr, "USE_MEMORY", False),
                       patch.object(rr, "USE_WEATHER", False), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def idea(self, act, said="심심해", history=()):
        """코드가 act를 뽑았을 때의 대답"""
        rr._suggested.clear()
        with patch.object(rr, "next_idea", lambda outside=False: act):
            return self.reply(said, history=history)

    def reply(self, said, *answers, history=(), st=None):
        self.asked, self.heat, left = [], [], list(answers)

        def chat(messages, temperature):
            self.asked.append([dict(m) for m in messages])
            self.heat.append(temperature)
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.slm_line("reply", st, said, list(history), "네, 듣고 있어요.")

    def test_sends_exactly_what_the_pc_version_sends(self):
        calm = {"present": True, "emotion": "neutral", "action": "none", "event": "A person holding a cup", "qwen_scene": True,
                "robot_emotion": ("happy", 0.5, 0.9)}
        for said in ("김치찌개 끓이는 법 알려 줘", "너는 누구야?"):      # 길게 답할 말과 소개만 PC 버전 지시 그대로
            rr._suggested.clear()
            rr._reply_count.clear()
            self.reply(said, "그러셨군요. 이야기 더 들려주세요.", history=ROBOT, st=calm)
            system, prompt, turns = dialogue_request(said, PC)
            self.assertEqual(self.asked[0], [{"role": "system", "content": system}, *turns, {"role": "user", "content": prompt}], said)

    def test_long_answers_are_kept_and_cut_ones_are_trimmed(self):
        said = "종이접기를 해 보시는 건 어떠세요? 손을 움직이면 머리도 맑아지고 기분도 좋아져요. 어렵지 않은 종이배부터 시작해 보세요. 산책이나 화분 돌보기도 좋아요."
        self.assertEqual(self.reply("외롭네", said), said)      # 다른 대답은 자르지 않음
        self.assertEqual(self.reply("허허", "좋은 일 있으셨나 봐요. 저도 궁금한데"), "좋은 일 있으셨나 봐요.")     # 끊긴 문장

    def test_promises_and_made_up_things_are_still_removed(self):
        self.assertEqual(self.reply("외롭네", "제가 전화 걸어 드릴까요? 저랑 이야기 나눠요."), "저랑 이야기 나눠요.")
        self.assertEqual(self.reply("외롭네", "손에 쥐고 계신 인형이 예뻐요. 저랑 이야기 나눠요."), "저랑 이야기 나눠요.")

    def test_code_answers_come_first(self):
        for said in ("살려줘", "지금 몇 시야?", "노래 불러줘", "귀찮아", "아들한테 전화해줘"):
            self.assertTrue(self.reply(said))
            self.assertEqual(self.asked, [], said)

    def test_emergency_rules_only_when_it_may_matter(self):
        self.reply("허리가 좀 아프네", "많이 불편하세요? 언제부터 그러셨어요?")
        self.assertIn(rr.SLM_EMERGENCY_GUIDANCE, self.asked[0][0]["content"])
        self.reply("오늘 시장 다녀왔어", "뭐 사셨어요?")
        self.assertNotIn(rr.SLM_EMERGENCY_GUIDANCE, self.asked[0][0]["content"])

    def test_suggestions_do_not_repeat(self):
        self.reply("저녁 뭐 먹을까?", "된장찌개 어떠세요? 속이 편안해요.")
        self.assertEqual(self.reply("싫어", "그럼 된장찌개에 두부를 넣어 보세요.", "그럼 비빔밥 어떠세요?"), "그럼 비빔밥 어떠세요?")
        self.assertIn("이미 권한 것: 된장찌개", self.asked[0][-1]["content"])

    def test_guide_starts_the_talk(self):
        line = self.reply("뭘 물어봐야 하지?", "어릴 때 살던 동네는 어떤 곳이었어요?")
        self.assertTrue(line.endswith("어릴 때 살던 동네는 어떤 곳이었어요?"), line)

    def test_insult_and_apology_are_answered_differently(self):
        rr._felt.clear()
        self.assertEqual(self.reply("바보야", "힝, 저 조금 서운해요."), "힝, 저 조금 서운해요.")
        self.assertEqual(self.reply("바보야", "힝, 저 조금 서운해요!", "그 말 들으니 마음이 콕 아파요."), "그 말 들으니 마음이 콕 아파요.")
        self.assertGreater(self.heat[0], 0.5)
        self.assertIn(rr.INSULT_HINT, self.asked[0][-1]["content"])
        self.assertEqual(self.reply("미안해", "헤헤, 벌써 다 풀렸어요!"), "헤헤, 벌써 다 풀렸어요!")
        self.assertIn(self.reply("미안해", *["헤헤, 벌써 다 풀렸어요!"] * 3), ["괜찮아요. 마음 다 풀렸어요.", "헤헤, 저는 괜찮아요."])   # 계속 같으면 정해 둔 다른 말

    def test_bored_or_refusing_gets_an_idea_not_a_question(self):
        for said in ("심심해", "할 일이 없네", "오늘 뭐 할까?"):
            self.assertEqual(self.idea("뜨개질하기", said=said), rr.IDEA_LINES["뜨개질하기"])
            self.assertEqual(self.asked, [])                 # 모델을 거치지 않아 바로 나온다
        self.assertEqual(self.idea("종이접기", said="싫어"), "그럼 " + rr.IDEA_LINES["종이접기"])
        self.reply("배고파", "잔치국수 어떠세요?")
        self.assertIn("메뉴를 하나만", self.asked[0][-1]["content"])

    def test_yes_continues_with_the_same_idea(self):
        for ask, idea, yes, word in (("심심해", "종이접기 어떠세요?", "좋아 그거 하자", "무엇부터"),):
            rr._suggested.clear()
            rr._suggested.append(idea)                  # 표에 없는 것을 권했을 때
            history = [{"role": "user", "content": ask}, {"role": "assistant", "content": idea}]
            self.assertEqual(self.reply(yes, "좋아요! 같이 해 봐요.", history=history), "좋아요! 같이 해 봐요.")
            self.assertIn(word, self.asked[0][-1]["content"])
            self.assertNotIn("이미 권한 것", self.asked[0][-1]["content"])
            self.assertEqual(self.asked[0][-2]["content"], idea)
        self.assertFalse(rr.accepts_idea("좋아", [{"role": "assistant", "content": "날씨가 좋네요."}]))
        for said in ("좋아하는 노래 있어?", "그래서 뭐?", "기분이 좋아", "종이가 없어", "나중에", "좋은데 손이 아파"):
            self.assertIsNone(rr.ACCEPT.fullmatch(said), said)
        for said in ("응", "좋아요", "그래 해보자", "그거 하자", "그럴까?", "응 좋아", "그걸로 먹을래", "해볼게", "재밌겠다", "종이접기 하자"):
            self.assertTrue(rr.ACCEPT.fullmatch(said), said)
        rr._suggested.append("종이접기 어떠세요?")
        for said in ("다른 거 하자", "그만하자", "나중에 할래"):
            self.assertFalse(rr.accepts_idea(said, [{"role": "assistant", "content": "종이접기 어떠세요?"}]), said)

    def test_stories_are_not_just_repeated(self):
        for said in ("나 오늘 시장 다녀왔어", "손주가 상 받았대", "오늘 좀 외롭네", "나 방금 밥 먹었어"):
            self.reply(said, "그러셨어요? 좋으셨겠어요.")
            self.assertTrue(self.asked[0][0]["content"].startswith(rr.COMPANION), said)
            self.assertEqual(self.asked[0][1:-1], rr.COMPANION_TALK, said)
            self.assertEqual(self.asked[0][-1]["content"], said)
            self.assertNotIn("활동 추천을 요청하면", self.asked[0][-1]["content"], said)
        # 짧은 대답도 말동무로 답한다 (1/2 "은주야" → "혹시 저에게 어떤 질문을 하고 싶으신 건가요? 좀 더 구체적으로")
        for said in ("은주야", "삼십 년", "엄청", "닫았어", "이걸로는...", "아니 그게 아니고", "허리가 아파", "하늘은 왜 파래?"):
            self.reply(said, "그러셨어요? 좋으셨겠어요.")
            self.assertTrue(self.asked[0][0]["content"].startswith(rr.COMPANION), said)
        self.reply("허리가 아파", "많이 불편하세요?")
        self.assertIn(rr.SLM_EMERGENCY_GUIDANCE, self.asked[0][0]["content"])
        self.reply("하늘은 왜 파래?", "햇빛이 공기에 흩어져서 그래요.")
        self.assertIn(rr.HONEST, self.asked[0][0]["content"])
        for said in ("안녕", "안녕하세요"):                # "안녕히 계세요"라고 했다 (1/2)
            self.assertRegex(self.reply(said, "안녕히 계세요. 편안한 저녁 시간 보내세요."), "^안녕하세요", said)
            self.assertEqual(self.reply(said, "안녕하세요! 반가워요."), "안녕하세요! 반가워요.", said)
        for said in ("내가 어디 갔다고 했지?", "너 이름이 뭐야?", "대통령이 누구야?"):
            self.reply(said, *["말씀해 주세요."] * 2)
            self.assertFalse(self.asked and self.asked[0][0]["content"].startswith(rr.COMPANION), said)
        for said in ("영감이 보고 싶네", "손주가 보고 싶다", "엄마 생각나네"):
            self.assertRegex(self.reply(said), "보고 싶|그리우")
            self.assertEqual(self.asked, [], said)
        self.reply("영화 보고 싶네", "어떤 영화 좋아하세요?")
        self.assertEqual(len(self.asked), 1)
        self.reply("저녁은 먹었어", "잘하셨어요. 든든하시겠어요.")
        self.assertNotIn(rr.ATE, self.asked[0][-1]["content"])
        self.reply("심심하지는 않아", "다행이에요. 즐거우셨나 봐요.")
        self.assertNotIn("되묻지 말고", self.asked[0][-1]["content"])
        self.reply("밥은 먹었어?", "저는 로봇이라 밥은 안 먹어요.")
        self.assertIn(rr.ATE, self.asked[0][-1]["content"])

    def test_ability_come_here_and_nothing_to_say(self):
        self.assertEqual(self.reply("너는 뭘 할 수 있어?"), rr.CAN_DO)
        self.assertEqual([self.reply("또 뭐 있어?") for _ in rr.MORE_CAN_DO], rr.MORE_CAN_DO)
        self.assertEqual(self.reply("너는 뭘 할 수 있어?"), rr.CAN_DO)
        self.assertIn(self.reply("입맛이 없어", "간장 양념 닭볶음탕 어떠세요?"), rr.NO_APPETITE_REPLY)
        for said in ("이리 와 봐", "모비야 이리 와", "내 옆에 와줘"):
            self.assertEqual(self.reply(said), rr.COME_REPLY)
        self.assertNotEqual(self.reply("아들이 이리 와서 좋았어", "반가우셨겠어요."), rr.COME_REPLY)
        self.assertTrue(self.reply("할 말이 없네", "요즘 어떤 노래를 들으세요?").endswith("요즘 어떤 노래를 들으세요?"))
        self.assertEqual(self.reply("그래서 말이야", "네, 알겠습니다."), "네, 알겠어요.")

    def test_another_play_is_not_mistaken_for_a_word_game(self):
        rr._suggested.append("속담 이어 말하기 어떠세요?")      # 처음 권하는 속담 놀이는 지나갔다
        with patch.object(rr, "next_idea", lambda outside=False: "앉아서 어깨 천천히 돌리기"):
            idea = self.reply("다른 놀이 하자", "어깨를 천천히 돌려 보시는 건 어떠세요?")
        history = [{"role": "user", "content": "다른 놀이 하자"}, {"role": "assistant", "content": idea},
                   {"role": "user", "content": "그거 어떻게 하는 건데?"}, {"role": "assistant", "content": "어깨를 으쓱 올렸다가 내리시면 돼요."}]
        self.assertTrue(rr.accepts_idea("좋아 하자", history))
        self.assertEqual(self.reply("좋아 하자", history=history), rr.IDEA_STEPS["앉아서 어깨 천천히 돌리기"][1])

    def test_walks_only_when_the_weather_is_good(self):
        cold = dict(sky="구름 조금", temp=-2, feels=-5, humid=87, rain=0, pop=100, tmin=-4, tmax=3, wind="약함")
        fine = dict(cold, temp=18, feels=18, pop=0)
        for now, allowed in ((cold, False), (None, False), (fine, True)):
            with patch.object(rr, "USE_WEATHER", True), patch.object(rr.weather, "known_weather", lambda: now):
                self.assertEqual(rr.bad_outside(), not allowed)
                rr._ideas_left.clear()
                seen = set()
                for _ in range(len(rr.IDEAS) + len(rr.OUT_IDEAS)):
                    rr._suggested.clear()
                    seen.add(next(m for m in [self.reply("심심하다고")]))
                self.assertEqual(any(line in seen for line in rr.OUT_IDEAS.values()), allowed)
        self.assertEqual(self.reply("저녁 뭐 먹을까?", "해물파전에 막걸리 어떠세요?", "잔치국수 어떠세요?"), "잔치국수 어떠세요?")

    def test_ideas_do_not_repeat_and_are_safe(self):
        rr._ideas_left.clear()
        self.assertEqual({rr.next_idea() for _ in rr.IDEAS}, set(rr.IDEAS))          # 한 바퀴 돌 때까지 겹치지 않는다
        for act, line in {**rr.IDEA_LINES, **rr.OUT_IDEAS}.items():
            self.assertTrue(rr.offers(line), line)
            self.assertFalse(rr.cannot_do(line) or rr.ODD_OFFER.search(line) or rr.STIFF_TALK.search(line), line)
        rr._suggested.append("동물 나오는 방송 보시는 건 어떠세요?")
        self.assertFalse(any("방송" in rr.next_idea() for _ in range(10)))

    def test_mobi_does_not_act_like_a_player(self):
        idea = "좋아하시는 트로트 한번 들어 보시는 건 어떠세요?"
        rr._suggested.append(idea)
        talk = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": idea}]
        self.assertEqual(self.reply("그거 어떻게 하는 건데?", "듣고 싶은 노래를 말씀하시면 돼요.", "라디오나 텔레비전을 켜시면 돼요.", history=talk), "라디오나 텔레비전을 켜시면 돼요.")
        self.assertEqual(self.reply("좋아 하자", "좋아요! 트로트 곡을 말씀해 주세요.", "좋아요! 라디오부터 켜 보세요.", history=talk), "좋아요! 라디오부터 켜 보세요.")
        self.assertIn(rr.BY_YOURSELF.strip(), self.asked[0][-1]["content"])

    def test_steps_come_from_the_table_even_when_cut(self):
        self.assertEqual(set(rr.IDEA_STEPS), set(rr.IDEAS) | set(rr.OUT_IDEAS))
        for act, steps in rr.IDEA_STEPS.items():
            talk = []
            for said, want in (("심심해", rr.idea_line(act)), ("그거 어떻게 하는 건데?", steps[0]), ("좋아 하자", steps[1]), ("그다음엔?", steps[2])):
                line = self.idea(act) if said == "심심해" else self.reply(said, history=talk)
                self.assertEqual(line, want)
                talk += [{"role": "user", "content": said}, {"role": "assistant", "content": line}]
            self.assertIn(self.reply("그다음엔?", history=talk), rr.GO_ON)
            for line in steps:
                self.assertFalse(rr.re.search(r"일어나|바닥에|(?<!발)목을|허리를|올라|앱|스마트폰", line) or rr.cannot_do(line) or rr.PLAYS_FOR_YOU.search(line), line)
        story = "젊었을 때 시장에서 장사했어"
        self.assertEqual(self.reply(story, "시장에서 장사하셨군요. 뭐 파셨어요?", history=talk), "시장에서 장사하셨군요. 뭐 파셨어요?")
        self.assertIn(self.reply("다 했어", history=talk), rr.HOW_WAS_IT)
        for said in ("그다음엔?", "이제 뭐 해?", "다음은?", "그다음에 어떻게 해?", "또 뭐 해?", "그럼 그다음은 뭐 하지"):
            self.assertTrue(rr.ASK_NEXT.fullmatch(said), said)
        self.assertIn("앉", self.reply("좀 어지러워", *["먼저 앉으세요."] * 2, history=talk))          # 하던 중에도 아프다는 말이 먼저
        self.assertEqual(self.reply("나는 부산에서 살았어", "부산이면 바다가 가까웠겠어요.", history=talk), "부산이면 바다가 가까웠겠어요.")

    def test_what_gabin_typed(self):
        """12/31 가빈이 직접 말을 걸어서 찾은 것"""
        for said in ("오키", "오케이", "ㅇㅋ", "ㅇㅇ", "콜", "알았어", "오키 좋아", "그려"):
            line = self.idea("화분에 물 주기")
            talk = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": line}]
            self.assertEqual(self.reply(said, history=talk), rr.IDEA_STEPS["화분에 물 주기"][1], said)
        with patch.object(rr, "USE_WEATHER", True):
            for said in ("나 추워", "좀 춥네", "방이 추워", "으슬으슬해"):
                self.assertIn(self.reply(said), rr.WARM_UP, said)
            self.assertIn(self.reply("아이고 더워"), rr.COOL_DOWN)
        for said in ("밖에 추워?", "오늘 춥지?", "오늘 춥네", "안 추워", "요즘 추워서 못 나가"):
            self.assertIsNone(rr.comfort_answer(said), said)
        for said in ("밥줘", "밥 차려줘", "모비야 저녁 좀 해줘", "먹을 거 좀 줘"):
            rr._suggested.clear()
            line = self.reply(said)
            self.assertTrue(line.startswith("제가 차려 드리지는 못하지만") and any(food in line for food in rr.FOODS), said)
        self.assertIn(self.reply("오키", history=[{"role": "user", "content": said}, {"role": "assistant", "content": line}]), rr.EAT_WELL)
        for said in ("손주 밥 해줬어", "밥 먹었어"):
            self.assertIsNone(rr.meal_answer(said), said)

    def test_small_talk_is_warm(self):
        for said, word in (("뭐해?", "있었"), ("지금 뭐해", "있었"), ("어디 가지 마", "있"), ("너도 외로워?", "이야기"), ("생일이야 오늘", "축하"), ("나 바보 같지", "아니에요"),
                           ("요즘 자꾸 깜빡깜빡해", "달력"), ("나 혼자 살아", "이야기|불러"), ("나는 쓸모없어", "가족분"),
                           ("아이고 죽겠다", "아프신 데"), ("돈이 없어", "주민센터"), ("오늘 뭐 했는지 모르겠다", "밥은")):
            self.assertRegex(self.reply(said), word)
            self.assertEqual(self.asked, [], said)
        for said in ("손주 생일이야", "너 바보야", "뭐 하지", "나 바보 아니야", "아들이 혼자 살아", "생일이 언제야?"):
            self.assertIsNone(rr.small_answer(said), said)
        for said in ("화나", "졸려", "배불러", "강아지가 짖어", "너 귀엽다", "나 오늘 예뻐?", "내일 병원 가야 돼"):
            self.reply(said, "그러셨어요? 좋으셨겠어요.")
            self.assertTrue(self.asked[0][0]["content"].startswith(rr.COMPANION), said)
        for said in ("편지 쓰는 법 알려 줘", "김치찌개 어떻게 끓여?"):
            self.reply(said, "네, 말씀드릴게요. 잠시만요.")
            self.assertFalse(self.asked[0][0]["content"].startswith(rr.COMPANION), said)
        with patch.object(rr, "USE_WEATHER", True):
            for said in ("비 오니까 옛날 생각난다", "비 오니 고향 생각이 나네"):
                self.reply(said, "비 오는 날엔 옛 생각이 나지요. 어떤 일이 떠오르세요?")
                self.assertTrue(self.asked[0][0]["content"].startswith(rr.COMPANION), said)

    def test_things_never_said_are_dropped(self):
        self.assertEqual(rr.drop_made_up("손주 보느라 고생하셨어요. 힘드셨겠어요.", "며느리가 왔다 갔어", [], False), "힘드셨겠어요.")
        self.assertEqual(rr.drop_made_up("손주분이 기특하네요.", "우리 손자가 상 받았대", [], False), "손주분이 기특하네요.")
        self.assertEqual(rr.drop_made_up("오늘은 5월 12일이네요. 좋은 날이에요.", "기분이 좋네", [], False), "좋은 날이에요.")
        self.assertEqual(rr.drop_made_up("많이 지치셨군요. 119에 전화해 볼까요?", "아이고 죽겠다", [], False), "많이 지치셨군요.")
        self.assertIn("119", rr.drop_made_up("119에 전화하세요.", "숨이 차", [], True))

    def test_medicine_is_never_left_to_the_model(self):
        for said in ("약 먹었는지 기억이안", "약 먹었나 모르겠네", "약을 먹었던가", "아까 약 먹었나?"):
            self.assertIn("한 번 더 드시지 마세요", self.reply(said), said)
        for said in ("약 두 번 먹은 것 같아", "약을 또 먹었어", "약을 너무 많이 먹었어", "약 잘못 먹은 것 같아"):
            self.assertRegex(self.reply(said), "약국이나 병원.*119", said)
        for said in ("약 또 먹어도 돼?", "약 한 번 더 먹을까?", "약을 더 먹어야 하나"):
            self.assertIn("드시지 말고", self.reply(said), said)
            self.assertEqual(self.asked, [], said)

        for said, word in (("감기약이랑 혈압약 같이 먹어도 돼?", "약국에 전화"), ("약 먹고 속이 쓰려", "약국이나 병원"), ("약 먹기 싫어", "마음대로 끊지"), ("약 안 먹을래", "마음대로 끊지"), ("약이 떨어졌어", "병원이나 약국")):
            self.assertIn(word, self.reply(said), said)
            self.assertEqual(self.asked, [], said)
        for said in ("약 먹는 걸 깜빡했어", "약을 까먹었네", "아침 약을 못 먹었어", "혈압약 먹는 거 잊어버렸어", "약 안 먹었어"):      # "지금 바로 드세요" (1/2)
            self.assertIn("두 번 드시지는 마세요", self.reply(said, "지금 바로 드세요."), said)
            self.assertEqual(self.asked, [], said)
        for said in ("약속을 깜빡했어", "아들이 약을 안 먹었대"):
            self.assertIsNone(rr.medicine_answer(said), said)
        for said in ("약속 다 했어", "아들이 약 먹고 졸려 해", "치약이 떨어졌어"):
            self.assertIsNone(rr.medicine_answer(said), said)

    def test_signs_that_cannot_wait(self):
        """12/31 "말이 어눌해졌어"에 "따뜻한 차 한 잔 하세요"라고 했다"""
        with patch.object(rr, "ALERT_LOG", rr.os.devnull):
            for said in ("말이 어눌해졌어", "발음이 자꾸 꼬여", "한쪽 팔에 힘이 없어", "오른쪽 다리가 안 움직여", "입이 돌아갔어", "한쪽 손이 저려", "갑자기 앞이 안 보여", "왼쪽 얼굴에 감각이 없어"):
                self.assertEqual(self.reply(said), rr.STROKE_SAY, said)
            self.assertIn("눕혀", self.reply("영감이 말이 어눌해졌어"))
            for said, word in (("불났어", "밖으로"), ("부엌에서 연기 나", "밖으로"), ("타는 냄새 나", "가스레인지"), ("가스 냄새 나", "스위치"), ("가스가 새는 것 같아", "창문")):
                self.assertRegex(self.reply(said), word + ".*119", said)
            for said in ("머리가 너무 아파", "손이 저려", "열이 나", "배가 아파", "토할 것 같아", "다리에 힘이 없어", "앞이 잘 안 보여"):
                self.assertRegex(self.reply(said), "119|병원", said)
                self.assertEqual(self.asked, [], said)
            for said, word in (("영감이 말을 못 해", "119"), ("목에 뭐가 걸렸어", "기침"), ("목에 떡이 걸렸어", "기침"), ("도둑이 든 것 같아", "112"), ("누가 문을 따고 들어왔어", "112"),
                               ("모르는 사람이 돈 보내래", "사기"), ("검찰이라고 전화가 왔어", "사기"), ("딸이라는데 상품권 사서 보내래", "사기"), ("비밀번호 알려달래", "사기"), ("은행이라면서 통장 달래", "사기"),
                               ("길을 잃었어", "112"), ("집을 못 찾겠어", "112"), ("뜨거운 물에 데었어", "흐르는"), ("밥을 못 먹겠어 며칠째", "병원"), ("이틀째 굶었어", "병원"),
                               ("가스불 안 끈 것 같아", "가스레인지"), ("냄비를 불에 올려놓고 깜빡했어", "가스레인지"), ("물에 빠졌어", "119"), ("허리가 삐끗했어", "병원")):
                self.assertIn(word, self.reply(said), said)
                self.assertEqual(self.asked, [], said)
            self.assertIn("109", self.reply("가스 틀고 죽고 싶다"))          # 이 말이 항상 먼저다
        quiet = ("손주가 아직 말을 못 해", "간장게장이 밥도둑이야", "목걸이 샀어", "휴대폰이 물에 빠졌어", "아들이 용돈 보내줬어", "손주한테 용돈 줬어", "돈이 없어", "카드로 샀어", "경찰서 앞에 살아", "집에 가고 싶다", "불 켜 줘", "기가 막혀서 말이 안 나와", "뉴스에 불났대", "텔레비전에 불났어", "속에서 열불이 나", "난로에 불 붙었어", "불 좀 켜줘", "옛날에 불났었지", "가스비가 많이 나왔어", "가스레인지 닦았어",
                 "말이 많네", "오른쪽으로 가", "머리 새로 했어", "골치가 아파", "배고파", "배불러", "열 받아", "고기 타는 냄새 좋다", "마음이 아파", "손이 예쁘다", "다리가 예쁘네", "내 안경이 안 보여", "앞집이 이사 갔어")
        for said in quiet:
            self.assertIsNone(rr.emergency_answer(said), said)
            self.assertIsNone(rr.body_answer(said), said)
            self.assertIsNone(rr.safe_answer(said), said)

    def test_food_has_no_health_claims(self):
        self.assertEqual(self.reply("저녁 메뉴 추천해줘", "닭갈비 어떠세요? 소화가 잘 돼서 속이 편하실 거예요."), "닭갈비 어떠세요?")
        rr._suggested.clear()
        self.assertEqual(self.reply("저녁 메뉴 추천해줘", "잡채 어떠세요? 당면이 쫄깃해서 맛있어요."), "잡채 어떠세요? 당면이 쫄깃해서 맛있어요.")
        rr._suggested.clear()
        self.assertEqual(self.reply("배고파", "잔치국수가 어떠세요?"), "잔치국수 어떠세요?")
        rr._suggested.clear()
        self.assertEqual(self.reply("배고파", "생선구이 어떠세요?"), "생선구이 어떠세요?")
        for said in ("너 이름이 뭐야?", "안녕 이름이 뭐야?", "이름이 뭐야"):
            self.assertIn(self.reply(said), rr.MY_NAME)

    def test_own_words_keep_the_meaning(self):
        fixed = rr.IDEA_LINES["종이접기"]
        with patch.object(rr, "OWN_WORDS", True), patch.object(rr, "slm_route", lambda: (rr.SLM_URL, False)), patch.object(rr, "next_idea", lambda outside=False: "종이접기"):
            good = "종이접기를 해보시는 건 어떠세요? 손을 움직이면 기분 전환이 돼요."
            self.assertEqual(self.reply("심심해", good), good)
            self.assertIn("'종이접기' 권하기", self.asked[0][0]["content"])
            self.assertNotIn(fixed, self.asked[0][0]["content"])          # 문장을 보여 주면 베낀다
            rr._suggested.clear()
            self.assertEqual(self.reply("심심해", "마음이 한가하세요. " + good), good)
            self.assertEqual(self.reply("싫어", "심심하시죠. " + good), "그럼 " + good)
            for bad in ("창가에 앉아 보시는 건 어떠세요?", "저랑 같이 종이접기를 해 볼까요?", "저랑 같이 종이접기 하시는 건 어떠세요?", "종이접기를 권한다.", "요즘 날씨가 좋으니 종이접기 어떠세요?", "무슨 종이접기 할까요?", "종이접기를 권해요.", "어르신, 종이접기 어떠세요?", OSError("끊김")):
                rr._suggested.clear()
                self.assertEqual(self.reply("심심해", bad), fixed)
            self.assertEqual(self.reply("너도 외로워?", "저는 어르신과 이야기 나눌 때 제일 좋답니다. 언제든 불러 주세요."), "저는 어르신과 이야기 나눌 때 제일 좋답니다. 언제든 불러 주세요.")
            for act, odd in (("창밖 구경하기", "창밖으로 잠시 나가 보시는 건 어떠세요? 가만히 보고 있으면 마음이 편해져요."),
                             (rr.OUT_IDEAS[1] if isinstance(rr.OUT_IDEAS, (list, tuple)) else list(rr.OUT_IDEAS)[1], "볕 쬐시러 가까운 공원 벤치에 어떠세요? 기분 좋아지실 거예요.")):
                with patch.object(rr, "slm_chat_fit", return_value=odd), patch.object(rr, "slm_route", return_value=("", False)):
                    self.assertEqual(rr.own_words(rr.idea_line(act), "심심해", act), rr.idea_line(act))
            self.assertNotIn("산책", self.reply("나 바보 같지", "아니에요. 그러지 마세요. 혹시 오늘 아침에 산책 다녀오셨어요?"))
            rr._suggested.clear()
            self.assertEqual(self.reply("배고파", "삼계탕 어떠세요? 몸에 기운을 주고 따뜻해요."), "삼계탕 어떠세요?")
            self.assertNotIn("바보", self.reply("나 바보 같지", "바보이신 건 아니에요. 무슨 일 있으셨어요?"))
            rr._suggested.clear()
            self.assertEqual(self.reply("배고파", "닭갈비를 어떠세요?"), "닭갈비 어떠세요?")
            for said in ("그러게", "그러게 말이야", "그니까"):
                self.assertIn(self.reply(said, "말씀하시려는 내용이 무엇인지 말씀해 주시겠어요?"), rr.SMALL_ANSWERS[-1][1])
            self.assertIsNone(rr.small_answer("그러니까 내 말은 말이야"))
            cold = [{"role": "user", "content": "추워"}, {"role": "assistant", "content": "이불 덮고 계세요."}]
            self.assertEqual([rr.weather_topic(t, cold) for t in ("배고파", "심심해", "고마워", "그럼 뭐 먹지?", "그러게", "내일은?")], [False] * 4 + [True] * 2)
            self.assertEqual(rr.again_answer("뭐라는겨", [{"role": "assistant", "content": "그럼 비빔밥 어떠세요?"}]), "다시 말씀드릴게요. 비빔밥 어떠세요?")
            self.assertEqual(self.reply("고마워", "천만에요. 또 궁금한 점 있으시면 언제든지 말씀해 주세요."), "천만에요. 언제든 불러 주세요.")
            rr._suggested.clear()
            menu = self.reply("저녁 메뉴", "콩나물국 어떠세요?")
            told = [{"role": "user", "content": "저녁 메뉴"}, {"role": "assistant", "content": menu}]
            for yes in ("웅", "웅웅", "넹", "엉", "ㅇㅇ", "네네"):
                rr._talking_food = True
                self.assertIn(rr.slm_line("reply", None, yes, told, "네."), rr.EAT_WELL)
            rr._talking_food = False
            later = told + [{"role": "user", "content": "저기"}, {"role": "assistant", "content": "무슨 말씀이신가요?"}]
            self.assertIn(rr.slm_line("reply", None, "응", later, "네."), rr.EAT_WELL)
            self.assertEqual([rr.plain_words(t) for t in ("웅?", "시러", "ㄴㄴ", "웅성거려", "엉덩이가 아파", "네네 알겠어")], ["응?", "싫어", "싫어", "웅성거려", "엉덩이가 아파", "네 알겠어"])
            rr._suggested.clear()
            self.assertFalse(rr.about("종이접기", "접기 종이 한번 만져보실래요?"))
            self.assertNotIn("무릎", self.reply("어디 가지 마", "제가 곁에 있을게요. 무릎이 좀 불편하신가요?"))
            rr._suggested.clear()
            self.assertEqual(self.reply("저녁 뭐 먹을까?", "김치찌개 어떠세요? 칼칼해서 속을 든든하게 채워 드릴게요."), "김치찌개 어떠세요?")
            self.assertFalse(rr.about("화분에 물 주기", "창밖의 꽃잎이 싱싱해지도록 물 좀 주시는 건 어떠세요?"))
            self.assertIn(self.reply("나 바보 같지", "아니에요. 오늘은 햇볕이 참 좋더라고요."), rr.SMALL_ANSWERS[5][1])
            self.assertRegex(self.reply("생일이야 오늘", "맛있는 거 드셨어요?"), "축하")
            for said in ("약 두 번 먹은 것 같아", "약 먹었는지 기억이 안 나", "뜨거운 물에 데었어", "말이 어눌해졌어", "모르는 사람이 돈 보내래", "손이 저려", "요즘 자꾸 깜빡깜빡해", "나는 쓸모없어", "나 추워", "영감이 보고 싶네"):
                with patch.object(rr, "ALERT_LOG", rr.os.devnull):
                    self.assertTrue(self.reply(said))
                self.assertEqual(self.asked, [], said)          # 틀리면 안 되는 말은 모델을 거치지 않는다
        with patch.object(rr, "OWN_WORDS", True), patch.object(rr, "slm_route", lambda: (rr.BACKUP_URL, True)):
            self.assertIn(self.reply("뭐해?"), rr.SMALL_ANSWERS[0][1])
            self.assertEqual(self.asked, [])

    def test_tea_is_not_dinner(self):
        self.assertEqual(self.reply("배고파", "어떠세요? 김치찌개예요.", "김치찌개 어떠세요?"), "김치찌개 어떠세요?")
        rr._suggested.clear()
        self.assertEqual(self.reply("저녁 뭐 먹을까?", "따뜻한 차 한 잔 어떠세요?", "잔치국수 어떠세요?"), "잔치국수 어떠세요?")

    def test_no_activity_when_hurt(self):
        self.assertNotIn("이미 권한", self.reply("심심한데 좀 어지러워", *["먼저 앉으세요. 많이 어지러우세요?"] * 2) + self.asked[0][-1]["content"])
        self.assertNotIn("하나만 '어떠세요?'", self.asked[0][-1]["content"])

    def test_leaked_instructions_and_third_person(self):
        self.assertEqual(self.reply("그냥 그래", "친근한 한국어 존댓말로 대화하고 요청하신 정보를 빠짐없이 답변해 드릴게요.", "그런 날도 있지요."), "그런 날도 있지요.")
        self.assertEqual(self.reply("밥은 먹었어?", "모비는 로봇이라 밥을 먹지 않아요."), "저는 로봇이라 밥을 먹지 않아요.")

    def test_offline_answers_fit_what_was_said(self):
        off = [OSError("끊김")] * 4
        for said, word in (("너 이름이 뭐야?", "모비"), ("너는 뭘 할 수 있어?", "말동무"), ("손주가 상 받았대", "축하"), ("허리가 아파", "병원"), ("좀 어지러워", "앉거나"),
                           ("바보야", "속상"), ("고마워", "고마워"), ("안녕", "안녕"), ("잘 자", "주무세요"), ("밥은 먹었어?", "로봇이라"), ("나 오늘 시장 다녀왔어", "그러셨군요")):
            self.assertIn(word, self.reply(said, *off), said)
        self.assertIn("바뀌기도", self.reply("서울 시장이 누구야?", *off))
        for said in ("저녁 뭐 먹을까?", "싫어", "배고파"):
            line = self.reply(said, *off)
            self.assertTrue(any(food in line for food in rr.FOODS), line)
        self.assertIn(self.reply("좋아", *off, history=[{"role": "user", "content": "배고파"}, {"role": "assistant", "content": line}]), rr.EAT_WELL)

    def test_does_not_suggest_again_what_was_agreed(self):
        idea = "좋아하는 영화 한 편 보시는 건 어떠세요? 시간 가는 줄 모르실 거예요."
        rr._suggested.append(idea)
        history = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": idea}]
        line = self.reply("좋아 그거 하자", "좋아요. 좋아하는 영화 한 편 보시는 건 어떠세요?", "좋아요! 보고 싶은 영화부터 골라 보세요.", history=history)
        self.assertEqual(line, "좋아요! 보고 싶은 영화부터 골라 보세요.")
        self.assertIn("좋아하는 영화 한 편 보시는 건 어떠세요?'라고 권했고", self.asked[0][-1]["content"])
        history += [{"role": "user", "content": "좋아 그거 하자"}, {"role": "assistant", "content": line}]
        self.assertEqual(self.reply("그다음엔?", "영화를 보시는 건 어떠세요?", "이제 편한 자리에 앉아 보시면 돼요.", history=history), "이제 편한 자리에 앉아 보시면 돼요.")
        again = "영화를 보시는 건 어떠세요?"
        self.assertFalse(rr.RESUGGEST.search(self.reply("그다음엔?", *[again] * 3, history=history)))       # 계속 권해도 그 말은 안 함
        self.reply("손주가 상 받았대", "축하드려요!", history=history)                                      # 다른 이야기는 평소처럼
        self.assertNotIn("하는 중입니다", self.asked[0][-1]["content"])
        self.reply("허리가 아파", "많이 불편하세요?", history=history)
        self.assertNotIn("하는 중입니다", self.asked[0][-1]["content"])

    def test_play_from_the_model_starts_at_once(self):
        rr._suggested.append("끝말잇기 어떠세요?")
        history = [{"role": "user", "content": "나랑 놀아줘"}, {"role": "assistant", "content": "끝말잇기 어떠세요?"}]
        self.assertRegex(self.reply("좋아 하자", *["좋아요! 제가 먼저 시작할게요."] * 3, history=history), "사과")
        self.assertIn("첫 낱말이나 첫 문제", self.asked[0][-1]["content"])
        history += [{"role": "user", "content": "좋아 하자"}, {"role": "assistant", "content": "좋아요! 제가 먼저 할게요. 사과!"}]
        self.reply("과일", "일기!", history=history)
        self.assertIn("규칙에 맞게", self.asked[0][-1]["content"])

    def test_feelings_stay_polite_and_vary(self):
        rr._felt.clear()
        self.assertNotIn("괜찮아.", self.reply("미안해", *["응, 괜찮아."] * 3))
        self.assertEqual(self.reply("바보야", "속상해요."), "속상해요.")
        self.assertNotEqual(self.reply("바보야", *["속상해요."] * 3), "속상해요.")

    def test_slow_server_is_not_asked_again_and_again(self):
        clock = [1000.0]
        with patch.object(rr.time, "time", lambda: clock.__setitem__(0, clock[0] + 2) or clock[0]):
            self.assertTrue(self.reply("심심해", *["옛날이야기 들려드릴까요?"] * 3))
        self.assertLess(len(self.asked), 3)

    def test_things_mobi_cannot_do_are_not_suggested(self):
        self.assertTrue(rr.cannot_do("제가 옛날이야기 한 편을 들려 드릴게요."))
        for fine in ("제가 옆에서 이야기를 들어 드릴게요.", "옛날 사진 꺼내서 이야기 나눠 보시는 건 어떠세요?", "저한테 옛날이야기 들려주세요."):
            self.assertFalse(rr.cannot_do(fine), fine)

    def test_sorrow_is_not_read_like_a_record(self):
        stiff = "영감님을 그리워하시는군요. 마음이 많이 쓸쓸하실 것 같아요."
        self.assertRegex(self.reply("영감이 보고 싶네", stiff, stiff), "보고 싶|그리우시겠어요")
        self.assertRegex(self.reply("오늘 좀 외롭네", *["외로움을 느끼시는군요. 제가 들어 드릴게요."] * 2), "적적하시죠|옆에 있을게요")

    def test_other_stiff_lines_are_asked_again(self):
        for said, stiff in (("영감이 보고 싶네", "영감이 보고 싶으시군요. 따뜻한 마음이 느껴져요."),
                            ("아들이 요즘 전화를 안 해", "요즘 아드님과 연락이 뜸하신가요. 혹시 무슨 일 있으신 건 아닌지 걱정되네요."),
                            ("괜찮아 좀 쉬면 돼", "쉬면서 통증이 나아지시길 바라요.")):
            self.assertIsNone(rr.STIFF_TALK.search(self.reply(said, stiff, stiff)), said)

    def test_broken_or_clerk_like_lines_are_fixed(self):
        self.assertEqual(rr.offer_only("따뜻한 차 한 잔 어떠세요? 몸을 따뜻하게 데워 드릴게요."), "따뜻한 차 한 잔 어떠세요?")
        self.assertEqual(rr.offer_only("소고기 무국을 끓여 드릴까요?"), "소고기 무국 어떠세요?")
        self.assertEqual(self.reply("고마워", "천만에요. 또 궁금한 점 있으신가요?"), "천만에요.")
        self.assertEqual(self.reply("안녕", "안녕하세요! 무엇을 도와드릴까요?"), "안녕하세요! 오늘은 어떻게 지내셨어요?")
        rr._felt.clear()
        self.assertEqual(self.reply("미안해", "고마워요.", "응, 괜찮아."), "괜찮아요.")
        self.assertIn(self.reply("왜 그럴까?", "제가 알 수 없어요."), rr.WHY)
        self.assertIn("모비예요", self.reply("이름이 뭐라고?", "x"))

    def test_made_up_or_echoed_lines(self):
        self.assertRegex(self.reply("창문 닫았어", "창문 닫았어요."), "아늑|바람")
        self.assertRegex(self.reply("영감이 보고 싶네", "영감님이 곁에 있었으면 좋겠어요."), "보고 싶|그리우")

    def test_asked_who_holds_an_office(self):
        self.assertIn("모르겠", self.reply("서울 시장이 누구야?", "어느 도시의 시장을 말씀하시는지 알려주시겠어요?"))

    def test_mobi_does_not_offer_to_read(self):
        rr._suggested.append("책 한 권 읽어 보시는 건 어떠세요?")
        talk = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": "책 한 권 읽어 보시는 건 어떠세요?"}]
        self.assertNotIn("드릴", self.reply("좋아 그거 하자", "어떤 이야기부터 읽어 드릴까요?", history=talk))

    def test_insult_is_not_called_cute(self):
        rr._felt.clear()
        self.assertEqual(self.reply("바보야", "힝, 귀여워요.", "힝, 서운해요."), "힝, 서운해요.")

    def test_good_answers_are_not_dropped(self):
        rr._felt.clear()
        rr._suggested.append("사진첩 어떠세요?")
        talk = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": "사진첩 어떠세요?"}]
        self.assertEqual(self.reply("좋아 그거 하자", "네, 좋아요! 앨범에서 사진부터 한번 꺼내 볼까요?", history=talk), "네, 좋아요! 앨범에서 사진부터 한번 꺼내 보세요.")
        self.assertEqual(self.reply("그거 어떻게 하는 건데?", "제가 낱말을 말하면 사용자님께서 짝을 말씀해 주시면 돼요.", history=talk), "제가 낱말을 말하면 짝을 말씀해 주시면 돼요.")
        self.assertEqual(self.reply("미안해", "응, 괜찮아요."), "괜찮아요.")
        with patch.object(rr, "USE_WEATHER", True), patch.object(rr.weather, "get_weather", lambda: None):
            self.assertEqual(self.reply("오늘 날씨 어때?"), rr.NO_WEATHER)
            self.assertEqual(self.reply("우산 가져가야 돼?"), rr.NO_WEATHER)

    def test_menu_has_a_name(self):
        self.assertEqual(self.reply("배고파", "간단한 밥 어떠세요? 소화가 잘 되는 밥이에요.", "잔치국수 어떠세요?"), "잔치국수 어떠세요?")
        for vague in ("소고기가 어떠세요?", "그럼 따뜻한 국물 요리 어떠세요?", "된장찌개 말고 고기 어떠세요?", "따뜻한 식사 한 끼 어떠세요?"):
            self.assertTrue(rr.PLAIN_FOOD.search(vague), vague)
        for named in ("비빔밥 어떠세요?", "소고기 무국 어떠세요?", "따뜻한 콩나물국 어떠세요?", "맑은 소고기국 어떠세요?", "생선구이 어떠세요?", "김밥 어떠세요?", "불고기 어떠세요?", "과일 샐러드 어떠세요?"):
            self.assertFalse(rr.PLAIN_FOOD.search(named), named)

    def test_proverb_game(self):
        line = self.reply("나랑 놀아줘")
        self.assertIn("속담", line)
        self.assertEqual(self.asked, [])
        talk = [{"role": "user", "content": "나랑 놀아줘"}, {"role": "assistant", "content": line}]
        self.assertEqual(self.reply("그거 어떻게 하는 건데?", history=talk), rr.PLAY_HOW_TO["속담"])
        talk += [{"role": "user", "content": "그거 어떻게 하는 건데?"}, {"role": "assistant", "content": rr.PLAY_HOW_TO["속담"]}]
        self.assertIn("그다음은 뭘까요?", self.reply("좋아 하자", history=talk))
        first = rr._proverb["now"]
        self.assertTrue(self.reply(first[1] + ".").startswith("맞아요"))
        second = rr._proverb["now"]
        self.assertNotEqual(first, second)
        self.assertIn(f"정답은 '{second[1]}'", self.reply("모르겠어"))
        self.assertTrue(self.reply(rr._proverb["now"][1]).startswith("맞아요"))
        self.reply(rr._proverb["now"][1])
        self.assertIn("재미있었어요", self.reply(rr._proverb["now"][1]))
        self.assertIsNone(rr._proverb["now"])
        for other in ("나 오늘 시장 다녀왔어", "허리가 아파", "그만하자"):
            rr.proverb_start()
            self.reply(other, *["그러셨군요."] * 3)
            self.assertIsNone(rr._proverb["now"], other)          # 다른 이야기를 하시면 놀이를 끝냄
        rr.proverb_start()
        rr._proverb["now"] = ("원숭이도", "나무에서 떨어진다")
        self.assertTrue(self.reply("나무에서 떨어진다").startswith("맞아요"))
        self.assertTrue(rr.proverb_start() and self.reply("그만하자").startswith("네, 여기까지"))
        self.assertIsNone(rr._proverb["now"])
        self.assertNotIn("속담", self.reply("다른 놀이 하자", "손뼉 치며 노래해 보시는 건 어떠세요?"))      # 싫다고 하시면 모델이 다른 것을
        self.assertNotIn("속담", self.reply("다른 놀이 하자", *["옛날이야기 들려드릴까요?"] * 3))

    def test_how_question_points_to_the_last_idea(self):
        idea = "실뜨기 어떠세요? 재미있어요."
        rr._suggested.append(idea)
        self.reply("그거 어떻게 하는 건데?", "한 사람씩 역할을 정하고 말하면 돼요.", history=[{"role": "user", "content": "심심해"}, {"role": "assistant", "content": idea}])
        self.assertIn("'실뜨기 어떠세요?'를 어떻게 하는지", self.asked[0][-1]["content"])

    def test_yes_to_a_menu_is_not_asked_again(self):
        self.assertEqual(self.reply("저녁 뭐 먹을까?", "따뜻한 된장찌개 어떠세요?"), "따뜻한 된장찌개 어떠세요?")
        talk = [{"role": "user", "content": "저녁 뭐 먹을까?"}, {"role": "assistant", "content": "따뜻한 된장찌개 어떠세요?"}]
        line = self.reply("싫어", "그럼 점심은 생선구이 어떠세요?", history=talk)
        self.assertEqual(line, "그럼 생선구이 어떠세요?")
        talk += [{"role": "user", "content": "싫어"}, {"role": "assistant", "content": line}]
        for yes in ("좋아", "그래 그거 먹을래", "응"):
            rr._talking_food = True
            self.assertIn(self.reply(yes, history=talk), rr.EAT_WELL)
            self.assertEqual(self.asked, [])

    def test_umbrella(self):
        now = dict(sky="구름 조금", temp=-2, feels=-5, humid=87, rain=0, pop=60, tmin=-4, tmax=3, wind="약함")
        with patch.object(rr.weather, "get_weather", lambda: now):
            self.assertEqual(rr.weather.weather_sentence(True), "네, 지금은 안 오지만 오늘 눈이나 비 올 확률이 60%예요. 우산 챙기세요.")
            self.assertIn("확률이 60%라 우산도", rr.weather.weather_sentence())

    def test_server_error_still_answers(self):
        self.assertTrue(self.reply("외롭네", OSError("꺼짐"), OSError("꺼짐")))
        self.assertTrue(self.reply("너는 뭘 할 수 있어?", OSError("꺼짐")))

    def test_sad_face_and_camera_questions(self):
        sad = {"present": True, "emotion": "sad", "action": "none", "event": "A person holding a cup", "qwen_scene": True}
        with patch.object(rr, "vlm_dark_doubtful", lambda st: False):
            self.reply("그냥 그래", "무슨 일 있으셨어요?", st=sad)
        self.assertIn("슬퍼 보임", self.asked[0][-1]["content"])
        self.assertNotIn("cup", self.asked[0][-1]["content"])
        self.reply("이거 뭐야?", "손에 들고 계신 건 컵이에요.", st=dict(sad, emotion="neutral"))
        self.assertIn("cup", self.asked[0][-1]["content"])


if __name__ == "__main__":
    unittest.main()
