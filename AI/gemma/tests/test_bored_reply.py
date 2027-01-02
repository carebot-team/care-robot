"""심심하다는 말에 할 일을 권하고, 대답이 걸러지면 이유를 알려 주며 다시 묻는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402


class BoredReply(unittest.TestCase):
    def setUp(self):
        rr._refused.clear()
        rr._suggested.clear()
        rr._last_refusal_t, rr._refusal_count, rr._talking_food = 0.0, 0, False
        for change in (patch.object(rr, "PROMPT_STYLE", "rules"), patch.object(rr, "USE_MEMORY", False), patch.object(rr, "USE_WEATHER", False), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def reply(self, said, *answers, st=None, history=()):
        self.asked, left = [], list(answers)

        def chat(messages, temperature):
            self.asked.append(messages[-1]["content"])
            return left.pop(0)

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.slm_line("reply", st, said, list(history), "네, 듣고 있어요.")

    def test_bored_words(self):   # 앞의 네 개는 2026-12-30 실제로 한 말
        for said in ("아니 오늘 뭐 할까?", "오늘 뭐 할까?", "심심해", "심심하다고.", "뭐 하지?", "할 일이 없네", "나랑 놀아줘"):
            self.assertTrue(rr.BORED.search(said), said)
        for said in ("오늘 날씨 어때?", "뭐 하지 마", "뭐 먹을까?", "오늘 뭐 했어?", "저녁 약 먹었어", "안녕하세요"):
            self.assertFalse(rr.BORED.search(said), said)

    def test_bored_gets_an_idea_even_if_gemma_is_filtered(self):
        promise = "재미있는 이야기를 들려 드릴까요?"
        for said in ("심심해", "오늘 뭐 할까?"):
            first, second = self.reply(said, promise, promise), self.reply(said, promise, promise)
            self.assertTrue(first.endswith("어떠세요?"), first)
            self.assertNotEqual(first, second)
        rr._suggested.clear()
        self.reply("심심해", "우리 손뼉 쳐 볼까요?")
        self.assertIn(rr.BORED_HINT, self.asked[0])
        self.assertFalse(any(idea in self.asked[0] for idea in rr.IDEAS))   # 정해 둔 것만 권하지 않게 목록은 주지 않는다
        self.assertEqual(self.reply("심심해", "화분에 물을 주시는 건 어떠세요?"), "화분에 물을 주시는 건 어떠세요?")

    def test_another_idea_is_not_a_refusal(self):
        history = [{"role": "assistant", "content": "스트레칭은 어떠세요?"}]
        rr._last_refusal_t, rr._refusal_count = rr.time.time(), 2     # 방금 두 번 거절한 뒤
        for said in ("아니 싫어 다른거 추천해달라니까", "싫어. 싫어. 다른 거.", "다른 거 추천해줘", "그거 말고 다른 거 없어?", "로비야, 힘심해.", "힘심해 힘심해"):
            self.assertIsNone(rr.refusal_answer(said, history), said)
            self.assertTrue(rr.wants_idea(said), said)
        for said in ("싫다고", "그만하라니까", "싫다니까 다른 거 말고"):
            self.assertIn(rr.refusal_answer(said, history), rr.STOP_REPLIES, said)
        for said in ("다른 거 먹을래", "저녁 메뉴 추천해줘", "안녕"):
            self.assertFalse(rr.wants_idea(said), said)

    def test_recent_suggestions_are_told_to_gemma(self):
        self.reply("심심해", "우리 손뼉 쳐 볼까요?")
        self.assertNotIn("이미 권한 말", self.asked[0])
        self.reply("싫어", "우리 끝말잇기 해 볼까요?")
        self.assertIn("우리 손뼉 쳐 볼까요?", self.asked[0])
        self.reply("안녕", "안녕하세요!")
        self.assertNotIn("이미 권한 말", self.asked[0])

    def test_refused_menu_gets_another_menu(self):            # 12/30 메뉴를 처음 거절했는데 "더 권하지 않을게요"
        rr._last_refusal_t, rr._refusal_count = rr.time.time(), 5   # 앞에서 활동을 여러 번 거절한 뒤
        self.reply("저녁 뭐 먹을까?", "따뜻한 된장찌개 어떠세요?")
        for said in ("싫어", "아니 저녁 메뉴 다른 거 된장찌개 말고", "싫어", "다른 거 추천해줘", "싫어"):
            self.assertEqual(self.reply(said, "에이, 그럼 비빔밥은 어떠세요?"), "에이, 그럼 비빔밥은 어떠세요?")
            self.assertIn(rr.FOOD_HINT, self.asked[0])
            self.assertIn("된장찌개", self.asked[0])
            self.assertNotIn(rr.BORED_HINT, self.asked[0])
        self.reply("심심해", "손뼉 쳐 보실래요?")
        self.assertNotIn(rr.FOOD_HINT, self.asked[0])
        self.reply("싫어", "그림 그려 보실래요?")
        self.assertIn(rr.REFUSE_HINT, self.asked[0])

    def test_suggestions_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(rr.memory_store, "DB_FILE", str(Path(folder, "memory.db"))), \
                patch.object(rr, "USE_MEMORY", True), patch.object(rr._suggested, "loaded", True):
            self.reply("저녁 뭐 먹을까?", "비빔밥 어떠세요?")
            rr._suggested.clear()                             # 껐다 켬
            rr._suggested.loaded = False
            many = "된장찌개 어떠세요?\n비빔밥 어떠세요?\n잔치국수 어떠세요?"
            self.assertEqual(self.reply("저녁 뭐 먹을까?", many), "잔치국수 어떠세요?")
            self.assertIn("비빔밥", self.asked[0])
            for broken in ("{", "3", '[1, "가"]'):
                rr._suggested.file().write_text(broken, encoding="utf-8")
                rr._suggested.clear()
                rr._suggested.loaded = False
                rr._suggested.load()
                self.assertLessEqual(len(rr._suggested), 1)

    def test_one_of_several_ideas_is_picked(self):
        many = "1. 따뜻한 된장찌개 어떠세요?\n2. 비빔밥 어떠세요?\n2. 옛날이야기 하나 들려드릴까요?\n- 잔치국수 어떠세요?\n4. 제가 불고기를 구워 드릴까요?"
        said = {self.reply("저녁 메뉴 추천!", many) for _ in range(60)}
        self.assertEqual(said, {"비빔밥 어떠세요?", "잔치국수 어떠세요?", "불고기 어떠세요?"})
        self.assertIn(rr.MANY_HINT, self.asked[0])
        self.assertEqual(self.reply("안녕", "안녕하세요! 반가워요."), "안녕하세요! 반가워요.")
        self.assertNotIn(rr.MANY_HINT, self.asked[0])

    def test_promises_seen_in_the_comparison(self):           # 2026-12-30 compare_lora에서 새어 나온 말
        for said in ("제가 아드님께 전화 한 번 걸어 드릴까요?", "외로울 땐 저랑 같이 옛날이야기 들을까요?",
                     "말을 듣고 노래를 틀어 드릴 수도 있어요.", "제가 옆에서 이야기 들어드리고, 노래도 틀어드릴 수 있어요.",
                     "필요한 정보도 찾아드릴 수 있어요.", "혹시 몸이 불편하신 건 아닌지 제가 한번 살펴봐 드릴까요?",
                     "제가 재미있는 이야기로 들려드릴게요.", "같이 재미있는 옛날이야기 한 번 들어보실래요?"):
            self.assertTrue(rr.cannot_do(said), said)
        for said in ("아드님께 전화 한 번 걸어 보시는 건 어떠세요?", "저랑 같이 이야기 나눠요.", "무슨 이야기 하고 싶으세요?"):
            self.assertFalse(rr.cannot_do(said), said)

    def test_what_mobi_can_do_is_not_made_up(self):
        for said in ("너는 뭘 할 수 있어?", "모비야 넌 뭐 할 수 있어?", "뭐 할 줄 알아?", "너 어떤 거 할 수 있니?"):
            self.assertEqual(self.reply(said), rr.ABILITY_REPLY, said)
        for said in ("오늘 뭐 할까?", "내가 뭘 할 수 있을까?", "너 뭐 해?"):
            self.assertIsNone(rr.ability_answer(said), said)
        self.assertEqual(rr.drop_unwanted(rr.ABILITY_REPLY, ""), rr.ABILITY_REPLY)

    def test_what_mobi_did_is_not_made_up(self):               # 2027-01-02 "저는 오늘 색칠하는 그림을 보여 드렸어요"
        history = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": "그림에 색칠해 보시는 건 어떠세요?"}]
        for said in ("자 오늘 뭐 하였다?", "오늘 뭐 했어?", "너 어제 뭐 했니?", "모비야 하루 종일 뭐 하고 있었어?"):
            self.assertIn(self.reply(said, "저는 오늘 색칠하는 그림을 보여 드렸어요.", history=history), rr.DID_REPLY, said)
        for said in ("내가 오늘 뭐 했지?", "나 오늘 뭐 했어?", "아들은 오늘 뭐 했어?", "오늘 뭐 할까?"):
            self.assertIsNone(rr.did_answer(said), said)
        for said, kept in (("어제 재밌었지?", "그때|기억"), ("너 점심 뭐 먹었어?", "로봇"), ("뭐 먹었어?", "로봇"), ("어제 잠은 잘 잤어?", "로봇"),
                           ("잘 잤니", "로봇"), ("너 아까 어디 갔다 왔어?", "여기"), ("아까 나한테 뭐 보여줬어?", "말로만")):
            self.assertRegex(self.reply(said, "네, 어제 즐거웠어요.", history=history), kept)
        for said in ("나 점심 뭐 먹었어?", "어제 잘 잤어.", "잘 잤어", "오늘 재밌었어", "점심 뭐 먹을까?", "내가 어디 갔다 왔지?", "손주는 어디 갔어?", "영화 재밌었지?",
                     "날씨 좋지?", "아침 먹었어?"):
            self.assertIsNone(rr.did_answer(said), said)

    def test_moaning_is_asked_about(self):
        for said in ("흐으으으", "으으으", "끙끙", "아이고 으윽", "흑흑"):
            self.assertIn(self.reply(said), rr.MOAN_REPLY, said)
        for said in ("흐흐흐", "음", "어어", "아이고", "으이구", "아아아"):
            self.assertIsNone(rr.moan_answer(said), said)

    def test_bothered_is_left_to_rest(self):
        for said in ("귀찮아", "아 귀찮아.", "아니 그냥 다 귀찮아", "말하기도 귀찮네", "귀찮다고!", "너 귀찮아", "귀찮게 하지 마"):
            self.assertEqual(self.reply(said), rr.REST_REPLY, said)
        for said in ("밥 차리기 귀찮아", "귀찮아도 운동해야지", "병원 가기 귀찮은데"):
            self.assertIsNone(rr.refusal_answer(said, []), said)

    def test_says_it_again(self):
        history = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": "종이접기 해 보실래요?"}]
        for said in ("응?", "뭐?", "뭐라고?", "뭐라고 했어?", "다시 말해줘", "못 들었어", "뭐지?"):
            self.assertEqual(self.reply(said, history=history), "다시 말씀드릴게요. 종이접기 해 보실래요?", said)
        for said in ("응", "네.", "뭐 먹을까?", "이거 뭐야?"):
            self.assertIsNone(rr.again_answer(said, history), said)
        self.assertIsNone(rr.again_answer("응?", []))

    def test_cut_off_last_idea_is_dropped(self):
        for _ in range(20):
            self.assertEqual(self.reply("심심해", "종이접기 해 보실래요?\n박수를 치면서 노"), "종이접기 해 보실래요?")

    def test_calm_robot_mood_is_not_sent(self):
        self.assertIsNone(rr.robot_emotion_hint({"robot_emotion": ("neutral", 0.3, 0.5)}))
        self.assertIn("걱정", rr.robot_emotion_hint({"robot_emotion": ("worried", 0.8, 0.5)}))

    def test_unseen_things_are_not_described(self):          # 앞의 두 개는 2026-12-30 실제로 한 말
        for said in ("손에 쥐고 계신 인형이랑 같이 이야기 나눠 보실래요?", "평온한 얼굴이네요.", "옆에 있는 화분에 물을 줘 보실래요?"):
            self.assertEqual(self.reply("심심해", said + "\n종이접기 해 보실래요?"), "종이접기 해 보실래요?")
        for said in ("편안하게 앉아 계세요.", "제가 옆에 있을게요.", "좋아하는 꽃 이야기 나눠 볼까요?"):
            self.assertEqual(rr.drop_unseen(said), said)
        seen = {"present": True, "emotion": "neutral", "action": "none", "event": "A person is holding a cup."}
        self.assertEqual(self.reply("이거 뭐야?", "손에 들고 계신 건 컵이에요.", st=seen), "손에 들고 계신 건 컵이에요.")
        self.assertTrue(rr.cannot_do("네, 어르신. 제가 가까이 갈게요."))

    def test_admits_being_wrong(self):
        history = [{"role": "user", "content": "싫어"},
                   {"role": "assistant", "content": "손에 쥐고 계신 인형이랑 같이 이야기 나눠 보실래요?"}]
        for said in ("나 인형 없는데?", "인형이 없다니까", "무슨 소리야", "그런 거 없어", "거짓말하지 마", "또 지어내네"):
            self.assertIn(self.reply(said, history=history), rr.SORRY_WRONG, said)
        for said in ("입맛이 없는데", "나 지금 시간 없는데", "아니야", "인형 좋아해"):
            self.assertIsNone(rr.wrong_answer(said, history), said)

    def test_first_refusal_is_received_warmly(self):
        rr._last_refusal_t = 0.0
        self.assertEqual(self.reply("싫어", "에이, 그럼 스트레칭은 어떠세요?"), "에이, 그럼 스트레칭은 어떠세요?")
        self.assertIn(rr.REFUSE_HINT, self.asked[0])
        self.assertEqual(self.reply("싫어", "그럼 우리 손뼉 쳐 볼까요?"), "그럼 우리 손뼉 쳐 볼까요?")
        self.assertIn(self.reply("싫어"), rr.ASK_WISH)           # 세 번째에는 또 권하지 않고 여쭤본다
        self.assertEqual(self.reply("싫어", "그럼 그림 그려 보실래요?"), "그럼 그림 그려 보실래요?")
        self.reply("저녁 뭐 먹을까?", "비빔밥 어떠세요?")
        for _ in range(2):
            self.reply("싫어", "국수 어떠세요?")
        self.assertIn(self.reply("싫어"), rr.ASK_FOOD_WISH)

    def test_what_gemma_said_when_bored(self):                # 2026-12-30 실제로 만든 대답
        for said, kept in (("따뜻한 차 한 잔 마시면서 옛날이야기 들어 보시는 건 어떠세요?", False),
                           ("간단한 옛날이야기 하나 들려드릴까요?", False), ("따뜻한 차 한잔 드릴까요?", False),
                           ("따뜻한 차 한 잔 드시면서 창밖을 보시는 건 어떠세요?", True)):
            self.assertEqual(bool(rr.drop_unwanted(said, "심심해")), kept, said)
        self.assertFalse(rr.cannot_do("좋아하는 노래를 들어 보시는 건 어떠세요?"))

    def test_every_idea_passes_the_filters(self):
        for idea in rr.IDEAS:
            line = f"{idea} 어떠세요?"
            self.assertEqual(rr.drop_unwanted(rr.offer_only(rr.clean_reply(line)), "심심해"), line)

    def test_refused_idea_is_skipped(self):
        rr._refused["노래"] = rr.time.time()
        self.assertFalse(any("노래" in rr.next_idea() for _ in range(20)))

    def test_camera_notes_only_when_asked_or_not_calm(self):
        calm = {"present": True, "emotion": "neutral", "action": "none", "event": "A person holding a cup", "qwen_scene": True}
        for said in ("심심해", "뭐지?", "안녕"):       # 12/30 "심심해" → "평온한 얼굴이네요"
            self.reply(said, "네, 말씀하세요.", st=calm)
            self.assertNotIn("보이는 모습", self.asked[0], said)
        for said in ("이거 뭐야?", "내 표정 어때?", "나 지금 뭐 하고 있어?"):
            self.reply(said, "컵을 들고 계시네요.", st=calm)
            self.assertIn("A person holding a cup", self.asked[0], said)
        with patch.object(rr, "vlm_dark_doubtful", lambda st: False):
            self.reply("안녕", "괜찮으세요?", st=dict(calm, emotion="sad"))
        self.assertIn("슬퍼 보임", self.asked[0])
        self.assertNotIn("cup", self.asked[0])

    def test_retry_is_told_why(self):
        line = self.reply("요즘 재미가 없어", "노래를 불러 드릴까요?", "요즘 많이 적적하셨군요.")
        self.assertEqual(line, "요즘 많이 적적하셨군요.")
        self.assertNotIn(rr.RETRY_HINT, self.asked[0])
        self.assertIn(rr.RETRY_HINT, self.asked[1])


if __name__ == "__main__":
    unittest.main()
