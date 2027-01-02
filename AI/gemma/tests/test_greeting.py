"""인사가 켤 때마다, 사람마다 달라지는지 확인한다. Gemma는 가짜다."""

from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402

KNOWN = {"identity": {"matched": True, "user_id": "ga_bin"}}
CALM = {"face": KNOWN, "present": True, "emotion": "neutral", "action": "none", "event": "A person holding a cup", "qwen_scene": True}
MANY = "안녕하세요! 오늘 기분은 어떠세요?\n좋은 저녁이에요! 저녁은 드셨어요?\n따뜻한 차 한 잔 드릴까요?\n오셨네요! 보고 싶었어요.\n손에 쥐고 계신 인형이 예뻐요.\n반가워요, 별일 없으셨죠?"


class Greeting(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for change in (patch.object(rr.memory_store, "DB_FILE", str(Path(folder.name, "memory.db"))), patch.object(rr, "USE_WEATHER", False),
                       patch.object(rr, "drop_wrong_time", lambda line, said: line), patch.object(rr, "REPLY_MODE", "slm"), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)
        self.restart()
        self.addCleanup(self.restart)

    def restart(self):
        rr._greeted.clear()
        rr._greeted.loaded = False
        rr._pick_count.clear()

    def greet(self, answer, st=CALM, reason="appear"):
        self.asked = []

        def chat(messages, temperature):
            self.asked.append(messages[-1]["content"])
            if isinstance(answer, Exception):
                raise answer
            return answer

        with patch.object(rr, "slm_chat_fit", chat):
            return rr.make_line("opener", st, "", b"", [], opener=reason)

    def test_different_after_every_restart(self):
        at = rr.greetings_now                       # 밤 11시가 넘으면 인사가 적어서 낮으로 고정한다
        noon = patch.object(rr, "greetings_now", lambda hour=12: at(hour))
        noon.start()
        self.addCleanup(noon.stop)
        said = []
        for _ in range(6):
            self.restart()
            said.append(self.greet(MANY))
        self.assertEqual(len(set(said)), 6, said)
        self.assertTrue(set(said) <= set(rr.greetings_now()), said)
        self.assertEqual(self.asked, [])            # 1/2 Gemma가 "편히 앉으셨어요?"라고 지어서 정해 둔 인사만 한다

    def test_fits_the_time_of_day(self):
        meals = {"아침": range(5, 10), "점심": range(11, 17), "저녁": range(17, 23)}
        for hour in range(24):
            lines = rr.greetings_now(hour)
            self.assertGreaterEqual(len(lines), 2)
            for line in lines:
                self.assertTrue(re.search(r"[?!]$|이야기해요\.$|있었어요\.$", line), line)
                for word, hours in meals.items():
                    self.assertFalse(word in line and hour not in hours, f"{hour}시 {line}")
        self.assertIn("안 주무셨어요", rr.greetings_now(2)[0])

    def test_short_answers_to_the_greeting(self):         # 1/2 진짜 Gemma가 이상하게 이은 말들
        for greeting, said, must in (("안녕하세요! 점심은 드셨어요?", "응 먹었어", "뭐 드셨어요"), ("안녕하세요! 점심은 드셨어요?", "아니 아직", "출출"),
                                     ("좋은 아침이에요! 잘 주무셨어요?", "잘 잤어", "푹 주무셨다니"), ("좋은 아침이에요! 잘 주무셨어요?", "아니 한숨도 못 잤어", "피곤"),
                                     ("안녕하세요! 오늘 바깥에는 다녀오셨어요?", "응 산책 갔다 왔어", "바람 쐬고"), ("안녕하세요! 오늘 바깥에는 다녀오셨어요?", "아니", "집에서는"),
                                     ("반가워요! 별일 없으셨죠?", "응", "다행"), ("반가워요! 별일 없으셨죠?", "없었어", "다행"),
                                     ("안녕하세요! 오늘은 뭐 하실 거예요?", "글쎄", "편하게"), ("안녕하세요! 오늘 컨디션은 어떠세요?", "그냥 그래", "불편하신"),
                                     ("좋은 오후예요! 오늘 재미있는 일 있으셨어요?", "없어", "그런 날도"), ("오셨네요! 심심하시면 저랑 이야기해요.", "그래", "좋아요")):
            self.assertIn(greeting, rr.ALL_GREETINGS)
            self.assertIn(must, rr.greet_reply_answer(said, [{"role": "assistant", "content": greeting}]) or "", f"{greeting} {said}")
        for greeting, said in (("안녕하세요! 오늘 컨디션은 어떠세요?", "허리가 아파"), ("반가워요! 별일 없으셨죠?", "어제 넘어졌어"), ("네, 말씀하세요.", "응"),
                               ("안녕하세요! 점심은 드셨어요?", "약 먹었나?")):
            self.assertIsNone(rr.greet_reply_answer(said, [{"role": "assistant", "content": greeting}]), said)

    def test_lunch_said_again(self):                      # 1/2 "나 좀 힘 먹었어"(점심 먹었어) → "힘드신가요"
        asked = {"role": "assistant", "content": "안녕하세요! 점심은 맛있게 드셨어요?"}
        for said, must in (("점심 먹었다고", "뭐 드셨어요"), ("나 점심 먹었어", "뭐 드셨어요"), ("먹었다니까", "뭐 드셨어요"), ("김치찌개 먹었어", "맛있게"), ("나 좀 힘 먹었어.", "맛있게")):
            self.assertIn(must, rr.greet_reply_answer(said, [asked]) or "", said)
            self.assertIn(must, rr.greet_reply_answer(said, [asked, {"role": "user", "content": "…"}, {"role": "assistant", "content": "네?"}]) or "", said)
        for said in ("아침 약 먹었어?", "뭐 먹었더라", "약 먹었어"):
            self.assertIsNone(rr.greet_reply_answer(said, [asked]), said)

    def test_numbers_are_read_out(self):
        self.assertEqual(rr.spoken("지금 바로 119에 전화해 주세요."), "지금 바로 일일구에 전화해 주세요.")
        self.assertEqual(rr.spoken("112나 109에 전화하세요. 기온은 -3도, 1190원"), "일일이나 일공구에 전화하세요. 기온은 영하 3도, 1190원")

    def test_says_nothing_about_claps(self):              # 1/2 손뼉을 안 쳤는데 "와, 박수 치시네요!"
        calm = {"present": True, "emotion": "neutral", "action": "none"}
        for action in ("clap", "hug"):
            self.assertIsNone(rr.opener_key(calm, dict(calm, action=action)))
        self.assertEqual(rr.opener_key(calm, dict(calm, action="cover_face")), "cover_face")

    def test_calls_the_registered_name(self):
        with patch.object(rr, "USER_NAME", {"ga_bin": "가빈", "kim": "ga_bin"}.get):
            self.assertTrue(self.greet(MANY).startswith("가빈님, "))
            self.assertEqual(rr.slm_line("reply", CALM, "내 이름이 뭐야?", [], "네"), "가빈님이시잖아요. 잘 알고 있어요.")
            self.assertIsNone(rr.called("kim"))             # 한글 이름이 아니면 부르지 않는다
            self.assertIsNone(rr.called(None))
            self.assertIn("뭐 드셨어요", rr.greet_reply_answer("응 먹었어", [{"role": "assistant", "content": "가빈님, 안녕하세요! 점심은 드셨어요?"}]))
            for said in ("내가 누구야?", "나 누구게?", "너 내 이름 알아?"):
                self.assertIn("가빈님", rr.who_am_i_answer(said, "ga_bin") or "", said)
        self.assertIn(rr.who_am_i_answer("내 이름이 뭐야?", "ga_bin"), rr.NAME_NOT_KNOWN)
        for said in ("네 이름이 뭐야?", "이름이 뭐야?", "내 손주 이름이 뭐야?", "내가 누구한테 전화했지?"):
            self.assertIsNone(rr.who_am_i_answer(said, "ga_bin"), said)

    def test_strangers_are_met_for_the_first_time(self):
        stranger = dict(CALM, face={"identity": None})
        for _ in range(8):
            line = self.greet(MANY, stranger)
            self.assertIn(line, rr.OPENERS["meet"])
            self.assertIn("누구", line)
            self.assertNotRegex(line, "반가|반갑")       # 모르는 분은 조심스럽게 맞는다
            self.assertIsNone(rr.KNOWS_YOU.search(line), line)

    def test_stranger_says_who_they_are(self):
        for asked in rr.OPENERS["meet"]:
            talk = [{"role": "assistant", "content": asked}]
            for said, must in (("가빈이 친구야", "저는 모비예요"), ("정환이라고 해", "저는 모비예요"), ("요양보호사예요.", "저는 모비예요"), ("몰라도 돼", "알겠습니다"), ("나야 가빈이", "얼굴을")):
                self.assertIn(must, rr.greet_reply_answer(said, talk) or "", f"{asked} {said}")
            for said in ("너는 누구야?", "오늘 날씨 알려줘", "나 허리가 아파", "도와줘"):
                self.assertIsNone(rr.greet_reply_answer(said, talk), said)

    def test_sad_face_is_still_noticed(self):
        with patch.object(rr, "vlm_dark_doubtful", lambda st: False):
            said = self.greet(MANY, dict(CALM, emotion="sad"), "sad")
        self.assertIn(said, rr.OPENERS["sad"])      # 이유가 있는 말은 Gemma가 짓지 않는다 (1/2)
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
