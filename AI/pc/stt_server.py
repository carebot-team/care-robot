#!/usr/bin/env python3
"""Serve Whisper on the Windows PC through a loopback SSH forward."""

import argparse
import base64
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orin"))
from voice_vision_chat_whisper import STT_MAX_HINT_CHARS, STT_MAX_SAMPLES, WhisperEngine


MAX_AUDIO_BYTES = STT_MAX_SAMPLES * np.dtype("<f4").itemsize
MAX_REQUEST_BYTES = 4 * ((MAX_AUDIO_BYTES + 2) // 3) + 8192


class SttHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10.0)

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
        else:
            self.send_json(404, {"error": "Unknown endpoint"})

    def do_POST(self):
        if self.path != "/transcribe":
            self.send_json(404, {"error": "Unknown endpoint"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_REQUEST_BYTES:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or not isinstance(payload.get("audio_f32le"), str):
                raise ValueError("Expected base64-encoded audio_f32le")
            hint = payload.get("hint")
            if hint is not None and (not isinstance(hint, str) or len(hint) > STT_MAX_HINT_CHARS):
                raise ValueError("Invalid hint")
            raw = base64.b64decode(payload["audio_f32le"], validate=True)
            if not 0 < len(raw) <= MAX_AUDIO_BYTES or len(raw) % 4:
                raise ValueError("Invalid audio size")
            audio = np.frombuffer(raw, dtype="<f4")
            if not np.isfinite(audio).all():
                raise ValueError("Invalid audio samples")
        except (OSError, ValueError):
            self.send_json(400, {"error": "Invalid transcription request"})
            return

        try:
            text = self.server.engine.transcribe(audio, hint)
        except Exception as error:
            print(f"[STT] 받아쓰기 실패 · {type(error).__name__}", flush=True)
            self.send_json(500, {"error": "Transcription failed"})
            return
        self.send_json(200, {"text": text})

    def log_message(self, *_):
        pass


def main():
    parser = argparse.ArgumentParser(description="Whisper STT 서버 (SSH 터널용)")
    parser.add_argument("--model", default="small", help="Whisper 모델 이름 또는 로컬 모델 폴더")
    parser.add_argument("--port", type=int, default=8082)
    # 기본값 4개로는 짧은 말도 몇 초가 걸려 물리 코어만큼(최대 8개) 쓴다
    parser.add_argument("--threads", type=int, default=max(4, min(8, (os.cpu_count() or 8) // 2)),
                        help="받아쓰기에 쓸 CPU 스레드 수")
    args = parser.parse_args()

    with HTTPServer(("127.0.0.1", args.port), SttHandler) as server:
        print(f"[STT] Whisper {args.model} / CPU INT8 · 스레드 {args.threads}개 로딩 중...", flush=True)
        server.engine = WhisperEngine(args.model, remote_url="", log_transcript=False, cpu_threads=args.threads)
        print(f"[STT] 준비 완료 · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
