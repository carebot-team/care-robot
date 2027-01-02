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
import backup_voice  # noqa: E402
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

    def test_health_words_are_not_left_to_the_small_model(self):
        self.use(DEAD, serve(self, "천천히 일어나세요.")[0])
        self.assertIn("앉거나 누우세요", self.say("좀 어지러워"))
        self.assertIn("병원", self.say("허리가 아파"))
        self.assertIn("로봇이라", self.say("밥은 먹었어?"))

    def test_family_words_are_not_guessed(self):
        self.use(DEAD, serve(self, "아드님이 전화를 안 받으시면 엄마 마음이 허전하시죠. 무슨 일이 있었는지 들려주실래요?")[0])
        self.assertIn(self.say("내 아들 이름이 뭐게?"), rr.NAME_UNKNOWN)
        self.assertIn(self.say("우리 손자 이름 알아?"), rr.NAME_UNKNOWN)
        self.assertEqual(rr.name_answer("내 아들 이름이 뭐게?", [{"role": "user", "content": "우리 아들 이름은 민수야"}]), "아들 이름은 민수라고 하셨어요.")
        self.assertIsNone(rr.name_answer("너 이름이 뭐야?", []))
        self.assertIn("기다려지시겠어요", self.say("아들이 요즘 전화를 안 해"))
        self.assertIn("쉬세요", self.say("괜찮아 좀 쉬면 돼"))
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

    def test_small_model_does_not_pick_menus_or_next_steps(self):
        self.use(DEAD, serve(self, "그럼 생선구수는 어떠세요?")[0])
        talk = []
        for said in ("저녁 뭐 먹을까?", "싫어", "배고파"):
            line = rr.slm_line("reply", None, said, talk, "네.")
            self.assertTrue(any(f"{food} 어떠세요?" in line for food in rr.FOODS), line)
            talk += [{"role": "user", "content": said}, {"role": "assistant", "content": line}]
        rr._suggested.append("어깨를 돌려 보시는 건 어떠세요?")
        rr._talking_food = False
        talk = [{"role": "user", "content": "심심해"}, {"role": "assistant", "content": "어깨를 돌려 보시는 건 어떠세요?"}]
        line = rr.slm_line("reply", None, "좋아 그거 하자", talk, "네.")
        self.assertIn(line, rr.START_WELL)
        talk += [{"role": "user", "content": "좋아 그거 하자"}, {"role": "assistant", "content": line}]
        self.assertIn(rr.slm_line("reply", None, "그다음엔?", talk, "네."), rr.GO_ON)

    def test_nonsense_after_the_first_sentence_is_cut(self):
        self.use(DEAD, serve(self, "오늘은 한가하시군요. 내일 아침까지 잘 보관하세요.")[0])
        self.assertEqual(self.say("오늘은 한가하네"), "오늘은 한가하시군요.")
        self.assertRegex(self.say("창문 닫았어"), "아늑|바람")
        self.assertRegex(self.say("물 한 잔 마셨어"), "목이|개운")
        with patch.object(rr, "BACKUP_URL", serve(self, "시장 다녀오셨군요! 뭐 사 오셨어요?")[0] + "/v1/chat/completions"):
            self.assertEqual(self.say("나 오늘 시장 다녀왔어"), "시장 다녀오셨군요! 뭐 사 오셨어요?")

    def test_kind_words_after_the_first_sentence_stay(self):
        for said, raw, want in (("오늘 좀 피곤해", "피곤하시군요. 오늘은 푹 쉬세요.", "피곤하시군요. 오늘은 푹 쉬세요."),
                                ("안녕", "안녕하세요, 사용자님! 오늘 기분은 어떠세요?", "안녕하세요! 오늘 기분은 어떠세요?"),
                                ("이걸로는...", "죄송해요, 잘 모르겠어요. 자세히 알려주시면 도와드릴게요.", "제가 잘못 알아들었나 봐요. 다시 한번 말씀해 주실래요?")):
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
                              ("뭐 샀다고 했더라?", "사과를 한 봉지 샀다고 하셨어요."), ("내가 뭐 먹었다고 했지?", "점심에 국수 먹었다고 하셨어요."),
                              ("내가 누구 만났다고 했지?", rr.NOT_HEARD)):
            self.assertEqual(rr.slm_line("reply", None, asked, talk, "네."), answer, asked)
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
        """가짜 예비 목소리로 말하는 스피커. 재생한 파일 이름을 self.played에 모은다"""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        python = Path(folder.name, "python")
        python.write_text(f"#!{sys.executable}\n{worker}")
        python.chmod(0o755)
        self.played = []
        for change in (patch.object(rr, "VOICE_PYTHON", python), patch.object(rr.subprocess, "run", lambda cmd, **k: self.played.append(Path(cmd[-1]).name)),
                       patch.dict(rr.os.environ, {"TYPECAST_API_KEY": "x"})):
            change.start()
            self.addCleanup(change.stop)
        speaker = rr.Speaker("typecast")
        for _ in range(100):
            if speaker.backup.ready:
                break
            time.sleep(0.05)
        if speaker.backup.process:
            process = speaker.backup.process
            self.addCleanup(lambda: (process.stdin.close(), process.stdout.close(), process.wait(5)))
        return speaker

    WORKER = """import json, sys
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    if "멈춤" in json.loads(line)["text"]:
        import time; time.sleep(30)
    print(json.dumps({"ok": True}), flush=True)
"""

    def test_voice_moves_to_orin_and_back(self):
        speaker, calls = self.speaker(self.WORKER), []

        def urlopen(request, timeout):
            calls.append(1)
            if self.cut:
                raise OSError("인터넷 끊김")
            return io.BytesIO(b"RIFF")

        with patch.object(rr.urllib.request, "urlopen", urlopen):
            self.cut = False
            speaker.say("안녕하세요.")
            self.cut = True
            speaker.say("괜찮으세요?")
            speaker.say("듣고 있어요.")               # 30초 동안은 Typecast를 기다리지 않음
            self.assertEqual(len(calls), 2)
            self.cut, speaker.down_until = False, 0.0
            speaker.say("다시 왔어요.")
        self.assertEqual(self.played, ["voice_chat_out.wav", "voice_chat_backup0.wav", "voice_chat_backup0.wav", "voice_chat_out.wav"])

    def test_pause_before_the_funny_words(self):
        speaker, asked = self.speaker(self.WORKER), []
        story, slept = rr.FUNNY_STORIES[0], []
        front, punch = rr.split_punch(story)
        speaker.typecast = lambda text: asked.append(text) or b"RIFF"
        with patch.object(rr.time, "sleep", slept.append):
            speaker.say(story)
        self.assertEqual(asked, [rr.spoken(front), rr.spoken(punch)])
        self.assertEqual(self.played, ["voice_chat_out.wav"] * 2)
        self.assertTrue(0.5 < slept[-1] <= rr.PUNCH_PAUSE_S, slept)

        def cut(text):                                # 마지막 말을 만들다 인터넷이 끊기면 Orin 목소리로 끝까지 말한다
            if text == rr.spoken(punch):
                raise OSError("인터넷 끊김")
            return b"RIFF"
        speaker.typecast = cut
        self.played.clear()
        speaker.say(story)
        self.assertEqual(self.played[0], "voice_chat_out.wav")
        self.assertTrue(self.played[1].startswith("voice_chat_backup"), self.played)

    def test_long_talk_starts_with_the_first_sentence(self):
        speaker, asked = self.speaker(self.WORKER), []
        make = speaker.backup.make
        speaker.backup.make = lambda text, slot=0: asked.append(text) or make(text, slot=slot)
        self.assertTrue(speaker.say_backup("네. 시장 다녀오셨군요! 뭐 사 오셨어요? 궁금해요."))
        self.assertEqual(asked, ["네. 시장 다녀오셨군요!", "뭐 사 오셨어요?", "궁금해요."])
        self.assertEqual(self.played, ["voice_chat_backup0.wav", "voice_chat_backup1.wav", "voice_chat_backup0.wav"])
        self.assertFalse(speaker.say_backup("..."))

    def test_stuck_or_missing_voice_does_not_stop_the_talk(self):
        speaker = self.speaker(self.WORKER)
        self.assertIsNone(speaker.backup.make("멈춤", timeout=0.3))
        self.assertFalse(speaker.backup.ready)
        with patch.object(rr.urllib.request, "urlopen", side_effect=OSError("끊김")):
            speaker.say("괜찮으세요?")
        self.assertEqual(self.played, [])

    def test_text_is_read_naturally(self):
        self.assertEqual(backup_voice.spoken("지금 바로 119에 전화해 주세요!"), "지금 바로 일일구에 전화해 주세요.")
        self.assertEqual(backup_voice.spoken("체감 -5도에 습도 87%라"), "체감 영하 5도에 습도 87 퍼센트라")
        self.assertEqual(backup_voice.spoken("2119번"), "2119번")


if __name__ == "__main__":
    unittest.main()
