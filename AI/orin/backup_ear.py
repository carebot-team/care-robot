"""PC의 Whisper와 끊겼을 때 Orin에서 받아쓰는 프로그램 (SenseVoice small, int8).

Orin CPU의 Whisper small은 짧은 말에도 4.6초가 걸려(12/31 실측) 대신 쓴다. voice_vision_chat_whisper.py가 따로 켜서,
표준 입력으로 {"audio": 16kHz float32를 base64로}를 한 줄씩 받고 {"text": 글자}를 돌려준다. 부른 프로그램이 끝나면 함께 끝난다.
설치: bash AI/orin/setup-voice.sh    시험: ~/voicevenv/bin/python AI/orin/backup_ear.py --test ~/sarah.wav
"""

import base64
import ctypes
import json
from pathlib import Path
import re
import sys
import time

import numpy as np

MODEL = Path.home() / "models/voice/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
RATE = 16000


def load():
    libc = ctypes.CDLL("libc.so.6")    # 모델을 읽을 때 잠깐 쓴 메모리를 쥐고 있지 않고 바로 돌려준다 (80MB 줄어듦)
    libc.mallopt(-3, 65536)            # M_MMAP_THRESHOLD
    libc.mallopt(-1, 131072)           # M_TRIM_THRESHOLD
    import sherpa_onnx
    ear = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(MODEL / "model.int8.onnx"), tokens=str(MODEL / "tokens.txt"), language="ko", use_itn=True, num_threads=4)

    def hear(samples, rate=RATE):
        stream = ear.create_stream()
        stream.accept_waveform(rate, samples)
        ear.decode_stream(stream)
        return clean(stream.result.text)

    hear(np.zeros(RATE, "f4"))         # 첫 말이 늦지 않게 미리 한 번
    return hear


def clean(text):
    """말이 없을 때 지어내는 "그."와 문장부호만 남은 것은 버린다"""
    text = text.strip()
    return "" if re.sub(r"[^가-힣a-zA-Z0-9]", "", text) in ("", "그") else text


def main():
    hear = load()
    if sys.argv[1:2] == ["--test"]:
        import wave
        with wave.open(sys.argv[2]) as clip:
            samples = np.frombuffer(clip.readframes(clip.getnframes()), "<i2").astype("f4") / 32768
            rate = clip.getframerate()
        for _ in range(3):
            started = time.monotonic()
            print(f"{hear(samples, rate)} → {time.monotonic() - started:.2f}초")
        return
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            samples = np.frombuffer(base64.b64decode(json.loads(line)["audio"]), "<f4")
            print(json.dumps({"text": hear(samples)}), flush=True)
        except Exception as error:
            print(json.dumps({"text": "", "error": f"{type(error).__name__}: {error}"}), flush=True)


if __name__ == "__main__":
    main()
