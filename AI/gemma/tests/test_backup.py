"""PC와 끊기면 Orin이 대신 듣고 대답하고, 다시 붙으면 PC로 돌아가는지 확인한다. 서버와 모델은 가짜다."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import backup_ear  # noqa: E402
import robot_runtime as rr  # noqa: E402
import sarah_voice  # noqa: E402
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
        rr._proverb["now"] = None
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
            self.assertEqual(self.say("오늘 동네 한 바퀴 돌았어"), "저는 오린이에요.")      # 10초 동안은 다시 묻지 않음
            rr._slm_down_until = rr.time.time() - 1
            self.assertEqual(self.say("오늘 동네 한 바퀴 돌았어"), "저는 PC예요.")

    def test_cut_in_the_middle_of_an_answer(self):
        self.use(DEAD, serve(self, "저는 오린이에요.")[0])
        with patch.object(rr, "slm_server_alive", lambda url=None: True):       # 살아 있다고 나왔는데 막상 물으니 끊김
            self.assertEqual(rr.slm_chat([{"role": "user", "content": "안녕"}]), "저는 오린이에요.")

    def test_slow_pc_is_not_waited_for(self):
        import socket
        slow = socket.socket()                 # 연결은 되는데 대답하지 않음
        slow.bind(("127.0.0.1", 0))
        slow.listen(5)
        self.addCleanup(slow.close)
        self.use(f"http://127.0.0.1:{slow.getsockname()[1]}", serve(self, "저는 오린이에요.")[0])
        started = time.monotonic()
        alive = rr.slm_server_alive
        with patch.object(rr, "SLM_SWITCH_SEC", 0.3), patch.object(rr, "slm_server_alive", lambda url=None: True if url is None else alive(url)):
            self.assertEqual(self.say("오늘 시장 다녀왔어"), "저는 오린이에요.")
        self.assertLess(time.monotonic() - started, 2)

    def test_what_was_said_is_found_without_any_model(self):
        self.use(DEAD, "")
        talk = [{"role": "user", "content": "나 오늘 시장 다녀왔어"}, {"role": "assistant", "content": "그러셨군요."}]
        self.assertEqual(rr.slm_line("reply", None, "내가 어디 다녀왔다고 했지?", talk, "네."), "시장 다녀왔다고 하셨어요.")

    def test_dizziness_is_not_left_to_the_model(self):
        self.use(DEAD, serve(self, "천천히 일어나세요.")[0])
        self.assertIn("앉거나 누우세요", self.say("좀 어지러워"))

    def test_family_words_are_not_guessed(self):
        self.use(DEAD, serve(self, "아드님이 전화를 안 받으시면 엄마 마음이 허전하시죠. 무슨 일이 있었는지 들려주실래요?")[0])
        self.assertIn(self.say("내 아들 이름이 뭐게?"), rr.NAME_UNKNOWN)
        self.assertIn(self.say("우리 손자 이름 알아?"), rr.NAME_UNKNOWN)
        self.assertEqual(rr.name_answer("내 아들 이름이 뭐게?", [{"role": "user", "content": "우리 아들 이름은 민수야"}]), "아들 이름은 민수라고 하셨어요.")
        self.assertIsNone(rr.name_answer("너 이름이 뭐야?", []))
        self.assertEqual(self.say("딸이 바쁘대"), "무슨 일이 있었는지 들려주실래요?")
        self.assertIn("엄마", rr.drop_wrong_calls("엄마가 보고 싶으시군요.", "우리 엄마 생각이 나", []))
        self.assertEqual(rr.drop_wrong_calls("저는 나이가 없어요. 당신은 몇 살이에요?", "너 몇 살이야?", []), "저는 나이가 없어요.")

    def test_play_is_explained_and_started_properly(self):
        self.use(DEAD, serve(self, "네, 좋아요! 저랑 끝말잇기 한 판 하실래요?")[0])
        talk = []
        for said, word in (("나랑 놀아줘", "속담"), ("그거 어떻게 하는 건데?", "뒷부분을 이어"), ("좋아 하자", "그다음은 뭘까요?")):
            line = rr.slm_line("reply", None, said, talk, "네.")
            self.assertIn(word, line, said)
            talk += [{"role": "user", "content": said}, {"role": "assistant", "content": line}]

    def test_kind_words_after_the_first_sentence_stay(self):
        for said, raw, want in (("오늘 좀 피곤해", "피곤하시군요. 오늘은 푹 쉬세요.", "피곤하시군요. 오늘은 푹 쉬세요."),
                                ("안녕", "안녕하세요, 사용자님! 오늘 기분은 어떠세요?", "안녕하세요! 오늘 기분은 어떠세요?"),
                                ("나 오늘 시장 다녀왔어", "시장 다녀오셨군요! 뭐 사 오셨어요?", "시장 다녀오셨군요! 뭐 사 오셨어요?"),
                                # 카나나에 맞춘 규칙이 멀쩡한 말까지 지웠다 (1/2 "입원했대" → "그러셨군요.")
                                ("입원했대", "많이 걱정되시겠어요. 언제쯤 퇴원하세요?", "많이 걱정되시겠어요. 언제쯤 퇴원하세요?"),
                                ("내일 가 보려고", "잘 다녀오시길 바라요. 언니도 반가워하실 거예요.", "잘 다녀오세요. 언니도 반가워하실 거예요."),
                                ("창문이 덜컹거려", "혹시 바람이 많이 부는 건가요? 괜찮으세요?", "혹시 바람이 많이 부는 건가요? 괜찮으세요?")):
            self.use(DEAD, serve(self, raw)[0])
            self.assertEqual(self.say(said), want)
        self.use(DEAD, serve(self, "창문에 붙인 스티커 구경하실래요?")[0])
        line = self.say("심심해")
        self.assertIn(line, [rr.idea_line(a) for a in [*rr.IDEAS, *rr.OUT_IDEAS]])
        line = self.say("입맛이 없어")
        self.assertIn(line, rr.NO_APPETITE_REPLY)

    def test_what_was_said_is_found_not_guessed(self):
        self.use(DEAD, serve(self, "네, 사과를 한 봉지 사 오셨어요.")[0])
        talk = [m for said in ("나 오늘 시장 다녀왔어", "사과를 한 봉지 샀어", "점심에 국수 먹었어요.", "바보야", "미안해", "밥은 먹었어?")
                for m in ({"role": "user", "content": said}, {"role": "assistant", "content": "네."})]
        for asked, answer in (("내가 어디 다녀왔다고 했지?", "시장 다녀왔다고 하셨어요."), ("내가 아까 어디 다녀왔다고 했지?", "시장 다녀왔다고 하셨어요."),
                              ("뭐 샀다고 했더라?", "사과를 한 봉지 샀다고 하셨어요."), ("내가 뭐 먹었다고 했지?", "점심에 국수 먹었다고 하셨어요.")):
            said = rr.slm_line("reply", None, asked, talk, "네.")
            self.assertTrue(rr.keeps_words(said, answer), (asked, said))
        self.assertEqual(rr.recall_answer("내가 누구 만났다고 했지?", talk), rr.NOT_HEARD)
        for other in ("뭐 먹을까?", "오늘 뭐 했어?", "너 이름이 뭐라고 했지?", "어디 아파?", "이름이 뭐라고?", "나 뭐 하지?"):
            self.assertFalse((rr.recall_answer(other, talk) or "").endswith("하셨어요."), other)
        self.assertIsNone(rr.recall_answer("나 뭐 하지?", talk))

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

    def test_light_ear_is_used_first(self):
        script = Path(tempfile.mkdtemp(), "ear.py")
        script.write_text("""import json, sys
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    print(json.dumps({"text": "가볍게 들음"}), flush=True)
    break
""")
        engine = self.ear("http://127.0.0.1:9", local=None)
        with patch.object(whisper, "BACKUP_EAR", (sys.executable, script)):
            engine.load_backup("small")
        process = engine.ear.process
        self.addCleanup(lambda: (process.stdout.close(), process.wait(5)))
        self.assertEqual(engine.transcribe(np.zeros(1600, "f4")), "가볍게 들음")
        process.wait(5)
        self.assertEqual(engine.transcribe(np.zeros(1600, "f4")), "")          # 꺼져도 대화는 계속
        self.assertIsNone(engine.ear)
        engine.remote_url = serve(self, "PC가 들음")[0]
        self.assertEqual(engine.transcribe(np.zeros(1600, "f4")), "PC가 들음")
        self.assertEqual([backup_ear.clean(text) for text in ("그.", ".", "응.", " 모비야. ")], ["", "", "응.", "모비야."])

    def test_backup_model_that_cannot_load_does_not_stop_hearing(self):
        engine = self.ear(serve(self, "PC가 들음")[0], local=None)
        with patch.object(whisper, "BACKUP_EAR", ("/없음",)), patch.object(engine, "load", side_effect=SystemExit("faster-whisper 없음")):
            engine.load_backup("small")
        self.assertEqual(engine.transcribe(np.zeros(1600, "f4")), "PC가 들음")

    def speaker(self, worker):
        """가짜 목소리로 말하는 스피커. 재생한 파일 이름을 self.played에 모은다"""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        python = Path(folder.name, "python")
        python.write_text(f"#!{sys.executable}\n{worker}")
        python.chmod(0o755)
        self.played = []
        for change in (patch.object(rr, "VOICE_PYTHON", python), patch.object(rr.subprocess, "run", lambda cmd, **k: self.played.append(Path(cmd[-1]).name))):
            change.start()
            self.addCleanup(change.stop)
        speaker = rr.Speaker("sarah")
        self.wait_ready(speaker)
        return speaker

    def wait_ready(self, speaker):
        for _ in range(100):
            if speaker.voice.ready:
                break
            time.sleep(0.05)
        process = speaker.voice.process
        self.addCleanup(lambda: (process.stdin.close(), process.stdout.close(), process.wait(5)))

    WORKER = """import json, sys
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    if "멈춤" in json.loads(line)["text"]:
        import time; time.sleep(30)
    print(json.dumps({"ok": True}), flush=True)
"""

    def test_talks_without_the_internet(self):
        speaker = self.speaker(self.WORKER)
        with patch.object(rr.urllib.request, "urlopen", side_effect=AssertionError("인터넷을 쓰면 안 된다")):
            speaker.say("안녕하세요.")
        self.assertEqual(self.played, ["mobi_voice0.wav"])

    def test_pause_before_the_funny_words(self):
        speaker, asked = self.speaker(self.WORKER), []
        make, slept, story = speaker.voice.make, [], rr.FUNNY_STORIES[0]
        punch = rr.split_punch(story)[1]
        speaker.voice.make = lambda text, **k: asked.append(text) or make(text, **k)
        with patch.object(rr.time, "sleep", slept.append):
            speaker.say(story)
        self.assertEqual(asked[-1], rr.spoken(punch))
        self.assertEqual(len(self.played), len(asked))
        self.assertEqual(len(slept), 1)               # 웃음이 나는 말 앞에서만 쉰다
        self.assertTrue(0.5 < slept[0] <= rr.PUNCH_PAUSE_S, slept)

    def test_long_talk_starts_with_the_first_sentence(self):
        speaker, asked = self.speaker(self.WORKER), []
        make = speaker.voice.make
        speaker.voice.make = lambda text, **k: asked.append(text) or make(text, **k)
        self.assertTrue(speaker.speak("네. 시장 다녀오셨군요! 뭐 사 오셨어요? 궁금해요."))
        self.assertEqual(asked, ["네. 시장 다녀오셨군요!", "뭐 사 오셨어요?", "궁금해요."])
        self.assertEqual(self.played, ["mobi_voice0.wav", "mobi_voice1.wav", "mobi_voice0.wav"])
        self.assertFalse(speaker.speak("..."))

    def test_stuck_voice_is_started_again(self):           # 목소리가 하나뿐이라 한 번 멈췄다고 계속 조용하면 안 된다
        speaker = self.speaker(self.WORKER)
        with patch.object(rr, "VOICE_RESTART_SEC", 0):
            self.assertIsNone(speaker.voice.make("멈춤", timeout=0.3))
            self.assertFalse(speaker.voice.ready)
            speaker.voice.process.wait(5)
            self.wait_ready(speaker)
        speaker.say("괜찮으세요?")
        self.assertEqual(self.played, ["mobi_voice0.wav"])

    def test_missing_voice_does_not_stop_the_talk(self):
        with patch.object(rr, "VOICE_PYTHON", Path("/없음")), patch.object(rr.subprocess, "run", side_effect=AssertionError):
            rr.Speaker("sarah").say("괜찮으세요?")

    def test_text_is_read_naturally(self):
        for text, want in (("지금 바로 119에 전화해 주세요!", "지금 바로 일일구에 전화해 주세요."), ("체감 -5도에 습도 87%라", "체감 영하 오도에 습도 팔십칠 퍼센트라"),
                           ("2119번", "이천백십구 번"), ("오후 3시 25분", "오후 세 시 이십오 분"), ("1월 3일", "일월 삼일"), ("10월 6일", "시월 육일"),
                           ("하루 3번 20분", "하루 세 번 이십 분"), ("3~4개", "세 개에서 네 개"), ("30~35도", "삼십에서 삼십오도"), ("15,000원", "만오천원"),
                           ("1/2숟가락", "반 숟가락"), ("010-1234-5678", "공일공 일이삼사 오육칠팔"), ("100세", "백세"), ("2인분", "이 인분"), ("TV 😊", "티비")):
            self.assertEqual(sarah_voice.spoken(text), want, text)


if __name__ == "__main__":
    unittest.main()
