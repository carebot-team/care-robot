"""Orin 모델이 대답을 만드는 동안 첫 문장부터 말하는지, 그래도 걸러야 할 말은 안 하는지 확인한다. 서버와 목소리는 가짜다."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402


class Early(unittest.TestCase):
    def setUp(self):
        rr._slm_down_until = 0.0
        self.addCleanup(setattr, rr, "speak_first", None)

    def serve(self, *answers, gap=0.02, cut=False):
        """두 글자씩 gap초마다 보내는 Orin 서버. cut이면 중간에 끊긴다"""
        left, sent = list(answers), []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status": "ok"}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                checking = body["messages"][0]["content"] == rr.guess_heard.MAKES_SENSE      # 받아쓴 말이 말이 되는지 묻는 짧은 질문
                sent.append((body["id_slot"], checking))
                text = "O" if checking else left.pop(0) if len(left) > 1 else left[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for i in range(0, len(text), 2):
                    self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": text[i:i + 2]}}]}).encode() + b"\n\n")
                    self.wfile.flush()
                    time.sleep(gap)
                if cut:
                    self.wfile.write(b'data: {"error": {"message": "stopped"}}\n\n')
                self.wfile.write(b"data: [DONE]\n\n")

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.sent = sent
        return f"http://127.0.0.1:{server.server_port}/v1/chat/completions"

    def reply(self, text, url, history=(), early=True):
        """(대답, 먼저 말한 것 [(글, 시각)], 대답이 다 된 시각)"""
        spoke, started = [], time.monotonic()
        rr.speak_first = (lambda first: spoke.append((first, time.monotonic() - started))) if early else None
        with patch.object(rr, "BACKUP_URL", url), patch.object(rr, "SLM_URL", "http://127.0.0.1:9/v1/chat/completions"), \
                patch.object(rr, "slm_route", lambda: (url, True)), patch.object(rr, "USE_WEATHER", False), patch.object(rr, "USE_MEMORY", False):
            line = rr.make_line("reply", None, text, b"", list(history))
        return line, spoke, time.monotonic() - started

    def test_speaks_before_the_answer_is_done(self):
        url = self.serve("손주가 그림을 그렸군요. 어떤 그림인지 저도 정말 궁금해요.", gap=0.05)
        line, spoke, done = self.reply("손주가 그림을 그려 줬어", url)
        self.assertEqual([said for said, _ in spoke], ["손주가 그림을 그렸군요."])
        self.assertLess(spoke[0][1], done - 0.3)
        self.assertTrue(line.startswith("손주가 그림을 그렸군요.") and "궁금해요" in line, line)
        self.assertEqual(self.sent, [(1, True), (0, False)])        # 짧은 질문은 대화가 외워 둔 자리를 건드리지 않는다

    def test_same_answer_as_without_it(self):
        for said, answer in (("어제 시장에 다녀왔어", "시장에 다녀오셨군요. 맛있는 것도 사셨어요?"),
                             ("감나무에 감이 열렸어", "네, 잘 익었겠네요. 가을이 온 것 같아요.")):
            early = self.reply(said, self.serve(answer))[0]
            self.assertEqual(early, self.reply(said, self.serve(answer), early=False)[0])

    def test_short_answer_has_nothing_to_speak_early(self):
        line, spoke, _ = self.reply("어제 시장에 다녀왔어", self.serve("시장에 다녀오셨군요."))
        self.assertEqual((line, spoke), ("시장에 다녀오셨군요.", []))

    def test_wrong_first_sentence_is_not_spoken(self):
        """반대로 알아들은 말은 먼저 말하지 않고, 전처럼 다시 시킨다"""
        url = self.serve("라면이 싱거우셨군요. 물을 적게 넣어 보세요.", "라면이 많이 짜셨군요. 물을 드세요.")
        line, spoke, _ = self.reply("라면을 먹었는데 짜더라", url)
        self.assertNotIn("싱거", line)
        self.assertFalse(any("싱거" in said for said, _ in spoke))

    def test_wrong_later_sentence_is_dropped(self):
        url = self.serve("라면을 드셨군요. 그런데 좀 싱거우셨겠어요.")
        line, spoke, _ = self.reply("라면을 먹었는데 짜더라", url)
        self.assertEqual((spoke[0][0], line), ("라면을 드셨군요.", "라면을 드셨군요."))

    def test_hurt_or_emergency_waits_for_the_whole_answer(self):
        for said in ("허리가 아파", "숨을 못 쉬겠어", "가슴이 답답하고 아파"):
            self.assertEqual(self.reply(said, self.serve("많이 아프시겠어요. 병원에 가 보세요."))[1], [], said)

    def test_repeating_himself_is_not_spoken(self):
        history = [{"role": "user", "content": "[어르신의 말] 손주가 왔어"}, {"role": "assistant", "content": "손주가 와서 정말 반가우셨겠어요."}]
        spoke = self.reply("같이 밥도 먹었어", self.serve("손주가 와서 정말 반가우셨겠어요. 뭘 드셨어요?"), history)[1]
        self.assertEqual(spoke, [])

    def test_broken_connection_keeps_what_was_said(self):
        line, spoke, _ = self.reply("손주가 그림을 그려 줬어", self.serve("손주가 그림을 그렸군요. 어떤 그림", cut=True))
        self.assertEqual(line, spoke[0][0])

    def test_long_answer_is_not_thrown_away(self):
        """한 번에 받을 때는 SLM_TIMEOUT을 넘긴 대답을 버리고 정해 둔 말을 했다"""
        answer = "옛날에는 마당에 모여 놀았대요. 아이들은 해가 질 때까지 뛰어다녔고요. 어른들은 평상에서 부채질을 하셨대요."
        with patch.object(rr, "SLM_TIMEOUT", 0.5):
            line = self.reply("옛날 시골 마을 이야기 자세히 알려 줘", self.serve(answer, gap=0.05), early=False)[0]
        self.assertIn("부채질", line)


class TwoParts(unittest.TestCase):
    """첫 문장을 말하는 동안 다음 문장을 만들어 이어서 말한다"""

    def talk(self, first, line, make=0.05, play=0.2):
        log, lock = [], threading.Lock()

        class Voice:
            def make(self, text, timeout=12, slot=0, tempo=1.0):
                with lock:
                    time.sleep(make)
                    log.append(("make", text, slot))
                    return f"{slot}:{text}"

        def run(command, check):
            log.append(("start", command[-1]))
            time.sleep(play)
            log.append(("end", command[-1]))

        with patch.object(rr, "Voice", Voice), patch.object(rr.subprocess, "run", run):
            mouth = rr.Speaker("sarah")
            if first:
                mouth.begin(first)
                time.sleep(0.1)
            mouth.say(line)
            self.assertIsNone(mouth.talking)
        return log

    def test_in_order_without_overlap(self):
        log = self.talk("첫 문장이에요.", "첫 문장이에요. 두 번째예요. 세 번째예요.")
        played = [entry for entry in log if entry[0] != "make"]
        self.assertEqual([kind for kind, _ in played], ["start", "end"] * 3)
        self.assertEqual([name.split(":")[1] for kind, name in played if kind == "start"], ["첫 문장이에요.", "두 번째예요.", "세 번째예요."])
        self.assertLess(log.index(("make", "두 번째예요.", 2)), log.index(("end", "0:첫 문장이에요.")))     # 말하는 동안 다음 것을 만든다
        self.assertEqual(len({name for _, name in played}), 3)

    def test_nothing_left_to_say(self):
        self.assertEqual([entry[1] for entry in self.talk("첫 문장이에요.", "첫 문장이에요.") if entry[0] == "start"], ["0:첫 문장이에요."])

    def test_plain_answer_is_as_before(self):
        self.assertEqual([entry[1] for entry in self.talk("", "하나예요, 여기. 둘이에요, 여기.") if entry[0] == "start"],
                         ["0:하나예요, 여기.", "1:둘이에요, 여기."])


if __name__ == "__main__":
    unittest.main()
