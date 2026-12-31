"""인터넷이 끊겨 Typecast를 못 쓸 때 Orin에서 소리를 만드는 프로그램 (Supertonic 3 Sarah).

robot_runtime.py의 Speaker가 따로 켜서 쓴다. 표준 입력으로 {"text": 말, "wav": 저장할 곳}을 한 줄씩 받고 {"ok": true}를 돌려준다.
부른 프로그램이 끝나면 입력이 닫혀 함께 끝난다. 설치: bash AI/orin/setup-backup-voice.sh
시험: ~/voicevenv/bin/python AI/orin/backup_voice.py --test ~/sarah.wav "괜찮으세요?"
"""

import json
from pathlib import Path
import re
import sys
import time
import wave

MODEL = Path.home() / "models/voice/sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
SARAH = 0            # voice.bin의 순서 (F1)
SPEED, STEPS = 0.92, 5        # 8단계는 Orin에서 말 길이만큼 걸린다 (12/31 실측 3.8초짜리에 3.7초). 5단계도 받아쓴 정확도는 거의 같다
SAY = (("119", "일일구"), ("112", "일일이"), ("109", "일공구"))


def spoken(text):
    """숫자와 느낌표를 자연스럽게 읽도록 다듬은 글"""
    for number, word in SAY:
        text = re.sub(rf"(?<!\d){number}(?!\d)", word, text)
    text = re.sub(r"(?<![\d가-힣])-(\d+)도", r"영하 \1도", text)
    text = text.replace("%", " 퍼센트").replace("!", ".")
    return re.sub(r"\s+", " ", re.sub(r"[\"“”'~()]", " ", text)).strip()


def load():
    import sherpa_onnx
    files = {name: str(MODEL / f"{name}.int8.onnx") for name in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")}
    parts = sherpa_onnx.OfflineTtsSupertonicModelConfig(
        **files, tts_json=str(MODEL / "tts.json"), unicode_indexer=str(MODEL / "unicode_indexer.bin"), voice_style=str(MODEL / "voice.bin"))
    voice = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(supertonic=parts, num_threads=4, provider="cpu")))
    how = sherpa_onnx.GenerationConfig()
    how.sid, how.speed, how.num_steps = SARAH, SPEED, STEPS
    how.extra["lang"] = "ko"
    return lambda text: voice.generate(spoken(text), how)


def save(sound, path):
    import numpy as np
    samples = np.clip(np.asarray(sound.samples, dtype="f4"), -1, 1)
    if not len(samples):
        raise ValueError("소리가 만들어지지 않음")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sound.sample_rate)
        out.writeframes((samples * 32767).astype("<i2").tobytes())
    return len(samples) / sound.sample_rate


def main():
    say = load()
    if sys.argv[1:2] == ["--test"]:
        for text in sys.argv[3:] or ["괜찮으세요? 다치거나 아픈 곳이 있나요?"]:
            started = time.monotonic()
            seconds = save(say(text), sys.argv[2])
            print(f"{seconds:.1f}초짜리 소리를 {time.monotonic() - started:.2f}초 만에 만듦 · {sys.argv[2]}")
        return
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            order = json.loads(line)
            save(say(order["text"]), order["wav"])
            print(json.dumps({"ok": True}), flush=True)
        except Exception as error:
            print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}), flush=True)


if __name__ == "__main__":
    main()
