"""PC와 끊기면 Orin이 대신 듣고 대답하고, 다시 붙으면 PC로 돌아가는지 확인한다. 서버와 모델은 가짜다."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rr  # noqa: E402
import voice_vision_chat_whisper as whisper  # noqa: E402


def serve(test, answer):
    """/health와 대답을 주는 서버. (주소, 끄는 함수)"""
    class Handler(BaseHTTPRequestHandler):
        def send(self, data):
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.send({"status": "ok"})

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send({"choices": [{"message": {"content": answer}}], "text": answer})

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.shutdown()
        server.server_close()

    test.addCleanup(stop)
    return f"http://127.0.0.1:{server.server_port}", stop


DEAD = "http://127.0.0.1:9/v1/chat/completions"


class Backup(unittest.TestCase):
    def setUp(self):
        rr._slm_down_until = 0.0
        rr._suggested.clear()
        self.addCleanup(setattr, rr, "_slm_down_until", 0.0)
        for change in (patch.object(rr, "USE_MEMORY", False), patch.object(rr, "USE_WEATHER", False), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def use(self, pc, orin):
        for name, url in (("SLM_URL", pc), ("BACKUP_URL", orin)):
            change = patch.object(rr, name, url if url in (DEAD, "") else url + "/v1/chat/completions")
            change.start()
            self.addCleanup(change.stop)

    def say(self, text):
        return rr.slm_line("reply", None, text, [], "네, 듣고 있어요.")

    def test_pc_answers_while_connected(self):
        self.use(serve(self, "저는 PC예요.")[0], serve(self, "저는 오린이에요.")[0])
        self.assertEqual(self.say("오늘 시장 다녀왔어"), "저는 PC예요.")
        self.assertFalse(rr.slm_route()[1])

    def test_orin_answers_when_cut_and_pc_comes_back(self):
        pc = serve(self, "저는 PC예요.")[0]
        self.use(DEAD, serve(self, "저는 오린이에요.")[0])
        self.assertEqual(self.say("오늘 시장 다녀왔어"), "저는 오린이에요.")
        with patch.object(rr, "SLM_URL", pc + "/v1/chat/completions"):
            self.assertEqual(self.say("사과를 샀어"), "저는 오린이에요.")      # 10초 동안은 다시 묻지 않음
            rr._slm_down_until = rr.time.time() - 1
            self.assertEqual(self.say("사과를 샀어"), "저는 PC예요.")

    def test_cut_in_the_middle_of_an_answer(self):
        self.use(DEAD, serve(self, "저는 오린이에요.")[0])
        alive = iter([True, True, True])       # 처음엔 살아 있다고 나왔는데 막상 물으니 끊김
        with patch.object(rr, "slm_server_alive", lambda url=None: next(alive)):
            self.assertEqual(rr.slm_chat([{"role": "user", "content": "안녕"}]), "저는 오린이에요.")

    def test_health_words_are_not_left_to_the_small_model(self):
        self.use(DEAD, serve(self, "천천히 일어나세요.")[0])
        self.assertIn("앉거나 누우세요", self.say("좀 어지러워"))
        self.assertIn("병원", self.say("허리가 아파"))
        self.assertIn("로봇이라", self.say("밥은 먹었어?"))

    def test_fixed_words_when_nothing_answers(self):
        self.use(DEAD, "")
        self.assertIn("축하", self.say("손주가 상 받았대"))

    def ear(self, url, local="오린이 들음"):
        with patch.object(whisper.threading, "Thread"):
            engine = whisper.WhisperEngine("small", remote_url=url, log_transcript=False)
        if local:
            engine.model = object()
            engine.transcribe_locally = lambda audio, hint: local
        return engine

    def test_hearing_moves_to_orin_and_back(self):
        sound, url = np.zeros(1600, "f4"), serve(self, "PC가 들음")[0]
        engine = self.ear(url)
        self.assertEqual(engine.transcribe(sound), "PC가 들음")
        engine.remote_url = "http://127.0.0.1:9"
        self.assertEqual(engine.transcribe(sound), "오린이 들음")
        engine.remote_url = url
        self.assertEqual(engine.transcribe(sound), "PC가 들음")
        with patch.object(engine, "remote_alive", lambda: True):               # 보내는 도중에 끊김
            engine.remote_url = "http://127.0.0.1:9"
            self.assertEqual(engine.transcribe(sound), "오린이 들음")
        self.assertEqual(self.ear("http://127.0.0.1:9", local=None).transcribe(sound), "")   # 준비한 모델이 없으면 예전처럼

    def test_backup_model_that_cannot_load_does_not_stop_hearing(self):
        engine = self.ear(serve(self, "PC가 들음")[0], local=None)
        with patch.object(engine, "load", side_effect=SystemExit("faster-whisper 없음")):
            engine.load_backup("small")
        self.assertEqual(engine.transcribe(np.zeros(1600, "f4")), "PC가 들음")


if __name__ == "__main__":
    unittest.main()
