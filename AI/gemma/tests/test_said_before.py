"""최근 문답보다 앞에서 하신 말을, 다시 물으시거나 같은 이야기를 꺼내실 때만 Gemma에 보내는지 확인한다."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402


def history(*lines):
    return [m for said in lines for m in ({"role": "user", "content": f"[어르신의 말] {said}"}, {"role": "assistant", "content": "네, 그러셨군요."})]


OLD = ("나 오늘 시장 다녀왔어", "손주가 상을 받았대", "심심해", "저녁 뭐 먹을까?")
NEW = ("날이 저무네", "이제 좀 쉬어야지", "물 한 잔 마셨어", "창문 닫았어", "의자가 편하네")


class SaidBefore(unittest.TestCase):
    def sent(self, said):
        for change in (patch.object(rr, "USE_MEMORY", False), patch.object(rr, "USE_WEATHER", False), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)
        with patch.object(rr, "slm_chat_fit", lambda messages, temperature: self.asked.append(messages) or "시장에 다녀오셨다고 하셨어요."):
            self.asked = []
            rr.slm_line("reply", None, said, history(*OLD, *NEW), "네.")
        return self.asked[0]

    def test_recalled_when_asked(self):
        for said in ("내가 아까 어디 다녀왔다고 했지?", "시장에서 뭐 샀게"):
            text = self.sent(said)[-1]["content"]
            self.assertIn("나 오늘 시장 다녀왔어", text, said)
            self.assertNotIn("심심해", text)

    def test_not_sent_for_other_talk(self):
        self.assertNotIn("앞서 하신 말", self.sent("오늘은 기분이 좋네")[-1]["content"])

    def test_sample_talk_is_not_mixed_in(self):      # 1/2 보기 대화의 시금치를 어르신이 심었다고 했다
        for said in ("내가 오늘 뭐 했다고 했지?", "내 고향이 어디게?", "우리 딸이 어디 산다고 했지?"):
            whole = "\n".join(m["content"] for m in self.sent(said))
            self.assertNotIn("시금치", whole, said)
            self.assertNotIn("여수", whole, said)
        self.assertIn("시금치", "\n".join(m["content"] for m in self.sent("우리 손주가 상을 받았어")))

    def test_recent_talk_is_still_sent_once(self):
        messages = self.sent("내가 아까 어디 다녀왔다고 했지?")
        whole = "\n".join(m["content"] for m in messages)
        for said in ("의자가 편하네", "나 오늘 시장 다녀왔어"):
            self.assertEqual(whole.count(said), 1, said)
        self.assertLessEqual(sum(len(m["content"]) for m in messages), rr.SLM_PROMPT_CHARS)

    def test_short_history(self):
        self.assertIsNone(rr.said_before("아까 뭐라고 했지?", [], 0))
        self.assertIsNone(rr.said_before("아까 뭐라고 했지?", history("시장 다녀왔어"), 1))


if __name__ == "__main__":
    unittest.main()
