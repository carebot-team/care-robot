#!/usr/bin/env python3
"""Serve Whisper on the Windows PC through a loopback SSH forward."""

import argparse
import base64
import json
import os
import site
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "orin"))
from voice_vision_chat_whisper import STT_MAX_HINT_CHARS, STT_MAX_SAMPLES, WhisperEngine


MAX_AUDIO_BYTES = STT_MAX_SAMPLES * np.dtype("<f4").itemsize
MAX_REQUEST_BYTES = 4 * ((MAX_AUDIO_BYTES + 2) // 3) + 8192


SMALL = "small"
# 이보다 적게 남았으면 Gemma를 느리게 하지 않게 그 모델을 GPU에 올리지 않는다 (small은 1GB 안쪽, turbo는 int8로 1.5GB쯤)
GPU_FREE_MIB = {SMALL: 1200, "large-v3-turbo": 2000}


def add_gpu_libraries():
    """pip으로 넣은 nvidia-cublas-cu12, nvidia-cudnn-cu12의 DLL을 찾게 한다. 모델을 불러오기 전에 부른다."""
    if sys.platform != "win32":
        return
    for folder in site.getsitepackages():
        for path in sorted(Path(folder, "nvidia").glob("*/bin")):
            os.add_dll_directory(str(path))
            os.environ["PATH"] = f"{path}{os.pathsep}{os.environ.get('PATH', '')}"


def gpu_libraries_ready():
    """필요한 DLL이 없으면 오류 없이 프로그램이 꺼질 수 있어, auto는 둘 다 설치돼 있을 때만 GPU를 써 본다."""
    if sys.platform != "win32":
        return True
    return all(any(Path(folder, "nvidia", name, "bin").is_dir() for folder in site.getsitepackages())
               for name in ("cublas", "cudnn"))


def gpu_free_mib():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5, check=True).stdout
        return int(out.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return 0


def make_engine(model, threads, device):
    """GPU로 받아써 보고, 큰 모델이 들어갈 자리가 없으면 small을 GPU로, 그것도 안 되면 small을 CPU로 돌린다.
    auto는 GPU에 자리가 있을 때만 써 본다. 큰 모델을 CPU로 돌리면 한마디에 몇 초씩 걸려서 쓰지 않는다."""
    named = model in GPU_FREE_MIB             # 따로 준비한 모델 폴더는 바꾸지 않는다
    for name in dict.fromkeys((model, SMALL) if named else (model,)) if device != "cpu" else ():
        free = gpu_free_mib()
        try:
            if device == "auto" and not gpu_libraries_ready():
                raise RuntimeError("nvidia-cublas-cu12, nvidia-cudnn-cu12가 설치되지 않음")
            if device == "auto" and free < GPU_FREE_MIB.get(name, GPU_FREE_MIB[SMALL]):
                raise RuntimeError(f"남은 GPU 메모리 {free} MiB")
            add_gpu_libraries()
            engine = WhisperEngine(name, remote_url="", log_transcript=False, cpu_threads=threads, device="cuda")
            started = time.monotonic()
            engine.transcribe(np.zeros(16000, dtype=np.float32))   # DLL이 없으면 여기서 오류가 난다
            print(f"[STT] {name}를 GPU로 실행 · 시험 {time.monotonic() - started:.2f}초 · 남은 GPU 메모리 {gpu_free_mib()} MiB", flush=True)
            return engine
        except Exception as error:
            print(f"[STT] {name}를 GPU로 쓸 수 없음 · {type(error).__name__}: {error}", flush=True)
            engine = None                     # 반쯤 올라간 모델이 차지한 메모리를 돌려준다
    name = SMALL if named else model
    print(f"[STT] {name}를 CPU로 실행", flush=True)
    return WhisperEngine(name, remote_url="", log_transcript=False, cpu_threads=threads)


def gpu_test(model, threads, times=100):
    """실행 중인 서버와 따로 GPU 받아쓰기를 되풀이한다. 끝까지 GPU로 돌면 True."""
    print(f"[시험] 시작 전 남은 GPU 메모리 {gpu_free_mib()} MiB", flush=True)
    engine = make_engine(model, threads, "cuda")
    if engine.device != "cuda":
        return False
    noise = np.random.default_rng(0).normal(0, 0.01, 3 * 16000).astype(np.float32)
    spent, free = [], []
    for _ in range(times):
        started = time.monotonic()
        engine.transcribe(noise)
        spent.append(time.monotonic() - started)
        free.append(gpu_free_mib())
    print(f"[시험] {times}번 성공 · 보통 {sorted(spent)[times // 2]:.2f}초 · 가장 느릴 때 {max(spent):.2f}초"
          f" · 가장 적게 남은 GPU 메모리 {min(free)} MiB", flush=True)
    return True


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
        except ConnectionError:                 # 모델을 읽는 동안 기다리다 먼저 끊은 /health 요청 (1/2 WinError 10053)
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
            try:
                text = self.server.engine.transcribe(audio, hint)
            except Exception as error:
                if self.server.engine.device != "cuda":
                    raise
                print(f"[STT] GPU 받아쓰기 실패, CPU로 바꿈 · {type(error).__name__}: {error}", flush=True)
                self.server.engine = self.server.cpu_engine()
                text = self.server.engine.transcribe(audio, hint)
        except Exception as error:
            print(f"[STT] 받아쓰기 실패 · {type(error).__name__}", flush=True)
            self.send_json(500, {"error": "Transcription failed"})
            return
        self.send_json(200, {"text": text, "sure": getattr(self.server.engine, "sure", None)})

    def log_message(self, *_):
        pass


def main():
    parser = argparse.ArgumentParser(description="Whisper STT 서버 (SSH 터널용)")
    parser.add_argument("--model", default=os.environ.get("MOBI_STT_MODEL") or SMALL,
                        help="Whisper 모델 이름(small, large-v3-turbo) 또는 로컬 모델 폴더. 처음 쓰는 모델은 내려받는다")
    parser.add_argument("--port", type=int, default=8082)
    # 기본값 4개로는 짧은 말도 몇 초가 걸려 물리 코어만큼(최대 8개) 쓴다
    parser.add_argument("--threads", type=int, default=max(4, min(8, (os.cpu_count() or 8) // 2)),
                        help="받아쓰기에 쓸 CPU 스레드 수")
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default=os.environ.get("MOBI_STT_DEVICE", "cpu"),
                        help="기본 cpu. auto: GPU 메모리가 남으면 GPU, 아니면 CPU")
    parser.add_argument("--gpu-test", action="store_true", help="서버를 켜지 않고 GPU 받아쓰기 시간과 남는 메모리만 잰다")
    args = parser.parse_args()
    if args.gpu_test:
        raise SystemExit(0 if gpu_test(args.model, args.threads) else 1)

    with HTTPServer(("127.0.0.1", args.port), SttHandler) as server:
        print(f"[STT] Whisper {args.model} / {args.device} · CPU 스레드 {args.threads}개 로딩 중...", flush=True)
        server.cpu_engine = lambda: make_engine(args.model, args.threads, "cpu")
        server.engine = make_engine(args.model, args.threads, args.device)
        print(f"[STT] 준비 완료 · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
