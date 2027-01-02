"""PC 받아쓰기 서버가 GPU를 쓸 수 있을 때만 쓰고, 안 되면 CPU로 계속 받아쓰는지 확인한다. 모델은 가짜다."""

import base64
from http.server import HTTPServer
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pc"))
import stt_server  # noqa: E402


class Engine:
    broken = False      # GPU 부품이 없거나 메모리가 모자람

    def __init__(self, model, *, remote_url, log_transcript, cpu_threads, device="cpu"):
        self.device, self.model = device, model

    def transcribe(self, audio, hint=None):
        if self.device == "cuda" and Engine.broken:
            raise RuntimeError("cublas64_12.dll is not found")
        return self.device


class SttDevice(unittest.TestCase):
    def setUp(self):
        Engine.broken = False
        for change in (patch.object(stt_server, "WhisperEngine", Engine), patch("builtins.print")):
            change.start()
            self.addCleanup(change.stop)

    def choose(self, device, free):
        with patch.object(stt_server, "gpu_free_mib", lambda: free):
            return stt_server.make_engine("small", 4, device).device

    def test_gpu_only_with_room_and_working_libraries(self):
        self.assertEqual(self.choose("auto", 1538), "cuda")
        self.assertEqual(self.choose("auto", 700), "cpu")
        self.assertEqual(self.choose("cpu", 8000), "cpu")
        self.assertEqual(self.choose("cuda", 700), "cuda")
        with patch.object(stt_server, "gpu_libraries_ready", lambda: False):
            self.assertEqual(self.choose("auto", 1538), "cpu")
        Engine.broken = True
        self.assertEqual(self.choose("auto", 1538), "cpu")

    def test_big_model_gives_way_to_small(self):
        def choose(free, model="large-v3-turbo", device="auto"):
            with patch.object(stt_server, "gpu_free_mib", lambda: free):
                engine = stt_server.make_engine(model, 4, device)
                return engine.model, engine.device

        self.assertEqual(choose(2600), ("large-v3-turbo", "cuda"))
        self.assertEqual(choose(1500), ("small", "cuda"))          # 큰 모델이 들어갈 자리가 없음
        self.assertEqual(choose(700), ("small", "cpu"))
        self.assertEqual(choose(700, device="cpu"), ("small", "cpu"))
        self.assertEqual(choose(700, model="D:/whisper-ko"), ("D:/whisper-ko", "cpu"))
        Engine.broken = True
        self.assertEqual(choose(2600), ("small", "cpu"))

    def test_gpu_test_reports_failure(self):
        with patch.object(stt_server, "gpu_free_mib", lambda: 1538):
            self.assertTrue(stt_server.gpu_test("small", 4, times=3))
            Engine.broken = True
            self.assertFalse(stt_server.gpu_test("small", 4, times=3))

    def test_moves_to_cpu_when_the_gpu_fails_later(self):
        with HTTPServer(("127.0.0.1", 0), stt_server.SttHandler) as server:
            server.engine = Engine("small", remote_url="", log_transcript=False, cpu_threads=4, device="cuda")
            server.cpu_engine = lambda: Engine("small", remote_url="", log_transcript=False, cpu_threads=4)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            body = json.dumps({"audio_f32le": base64.b64encode(np.zeros(1600, "<f4").tobytes()).decode()}).encode()

            def ask():
                url = f"http://127.0.0.1:{server.server_port}/transcribe"
                with urlopen(Request(url, data=body), timeout=5) as response:
                    return json.loads(response.read())["text"]

            self.assertEqual(ask(), "cuda")
            Engine.broken = True
            self.assertEqual([ask(), ask()], ["cpu", "cpu"])
            server.shutdown()
