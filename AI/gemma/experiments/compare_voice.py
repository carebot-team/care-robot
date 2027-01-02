"""목소리로 사람을 구분할 수 있는지 재 본다. 모비 코드와 따로 돌고, 모비의 설정이나 기억은 바꾸지 않는다.

준비 (Orin, 처음 한 번. 다른 가상환경을 건드리지 않게 따로 만든다)
  python3 -m venv ~/voicevenv && ~/voicevenv/bin/pip install sherpa-onnx numpy
녹음 (한 사람씩, mobi.sh를 끄고)
  ~/voicevenv/bin/python ~/care-robot-gemma/AI/gemma/experiments/compare_voice.py --record gabin
비교 (두 명 이상 녹음한 뒤)
  ~/voicevenv/bin/python ~/care-robot-gemma/AI/gemma/experiments/compare_voice.py

녹음은 ~/mobi_voice_test에만 저장하고 GitHub에는 올리지 않는다. 다 쓰면 그 폴더를 직접 지운다. 녹음하기 전에 본인 동의를 받는다.
모델: 3D-Speaker CAM++ (중국어·영어 학습, 28MB). 한국어로 학습한 모델이 아니라서 실제 목소리로 재 봐야 한다.
"""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request
import wave

import numpy as np

FOLDER = Path.home() / "mobi_voice_test"
MODEL = Path.home() / "models/voice/campplus_zh_en_advanced.onnx"
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
             "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx")
MODEL_SHA256 = "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"
RATE = 16000
LINES = [("짧은 말", "모비야", 2.0)] * 5 + [("문장", "모비야, 오늘 날씨 어때?", 4.0), ("문장", "나 지금 너무 심심한데 뭐 할까?", 4.0),
                                    ("문장", "오늘 시장에 가서 사과를 사 왔어.", 4.0)]


def microphone():
    """robot_runtime과 같은 마이크와 채널"""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from gemma.voice.devices import capture_device
    return capture_device()


def record_clip(mic, seconds):
    frames = int(RATE * seconds)
    raw = subprocess.run(["arecord", "-q", "-D", mic.alsa, "-f", "S16_LE", "-r", str(RATE), "-c", str(mic.channels), "-t", "raw",
                          "-s", str(frames)], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype="<i2")[mic.channel::mic.channels].copy()


def speech_part(samples):
    """말소리만 남긴다. 너무 작거나 짧으면 None"""
    step = RATE // 50
    x = samples.astype(np.float32) / 32768
    level = np.sqrt(np.mean(x[:len(x) // step * step].reshape(-1, step) ** 2, axis=1) + 1e-12)
    loud = np.flatnonzero(level > max(0.2 * np.percentile(level, 98), 0.003))
    if len(loud) < 15:                            # 0.3초
        return None
    return x[max(loud[0] - 3, 0) * step:(loud[-1] + 4) * step]


def record(name):
    if not re.fullmatch(r"[\w-]{1,20}", name):
        raise SystemExit("이름은 글자, 숫자, -, _만 20자까지 쓸 수 있습니다.")
    folder = FOLDER / name
    if folder.exists():
        raise SystemExit(f"{name}은(는) 이미 녹음했습니다. 다시 하려면 다른 이름으로 하거나 {folder} 폴더를 직접 지우세요.")
    mic = microphone()
    print(f"마이크: {mic.name}\n{name} 님, 모비 앞 1m에서 평소 말투로 말해 주세요. 녹음은 이 기기에만 저장됩니다.")
    clips = []
    for number, (kind, text, seconds) in enumerate(LINES, 1):
        while True:
            input(f"\n[{number}/{len(LINES)}] Enter를 누르고 바로 \"{text}\" ")
            samples = record_clip(mic, seconds)
            if speech_part(samples) is not None:
                clips.append((kind, samples))
                print("  녹음됨")
                break
            print("  말소리가 너무 작습니다. 다시 해 주세요.")
    folder.mkdir(parents=True)
    for number, (kind, samples) in enumerate(clips, 1):
        with wave.open(str(folder / f"{number:02d}_{'short' if kind == '짧은 말' else 'long'}.wav"), "wb") as out:
            out.setnchannels(1), out.setsampwidth(2), out.setframerate(RATE)
            out.writeframes(samples.astype("<i2").tobytes())
    print(f"\n다 됐습니다: {folder}")


def load_model():
    if not MODEL.exists():
        print("목소리 모델을 받는 중 (28MB)...", flush=True)
        MODEL.parent.mkdir(parents=True, exist_ok=True)
        part = MODEL.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL, part)
        part.replace(MODEL)
    if hashlib.sha256(MODEL.read_bytes()).hexdigest() != MODEL_SHA256:
        raise SystemExit(f"모델 파일이 다릅니다. 지우고 다시 실행하세요: {MODEL}")
    import sherpa_onnx
    return sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODEL), num_threads=2))


def voiceprint(extractor, samples):
    stream = extractor.create_stream()
    stream.accept_waveform(RATE, samples)
    stream.input_finished()
    vector = np.array(extractor.compute(stream))
    return vector / np.linalg.norm(vector)


def score(vector, prints):
    """등록한 목소리(여러 녹음의 평균)와 얼마나 비슷한지. 1이면 같음"""
    center = np.mean(prints, axis=0)
    return float(vector @ center / np.linalg.norm(center))


def compare():
    people = {}
    for path in sorted(FOLDER.glob("*/*.wav")):
        with wave.open(str(path)) as clip:
            speech = speech_part(np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2"))
        if speech is not None:
            people.setdefault(path.parent.name, []).append(("짧은 말" if "short" in path.name else "문장", speech))
    if len(people) < 2:
        raise SystemExit(f"두 명 이상 녹음해야 비교할 수 있습니다 (지금 {len(people)}명). --record 이름")
    extractor = load_model()
    spent, prints = [], {}
    for name, clips in people.items():
        prints[name] = []
        for kind, speech in clips:
            started = time.monotonic()
            prints[name].append((kind, voiceprint(extractor, speech)))
            spent.append(time.monotonic() - started)

    print(f"\n등록: {', '.join(f'{name} {len(clips)}개' for name, clips in people.items())}")
    print("맞힌 수는 그 녹음을 빼고 등록했을 때 본인을 가장 비슷하다고 고른 수입니다.\n")
    for kind in ("짧은 말", "문장"):
        same, other = [], []
        print(f"===== {kind} =====")
        for name, clips in prints.items():
            right = total = 0
            for index, (clip_kind, vector) in enumerate(clips):
                if clip_kind != kind:
                    continue
                own = score(vector, [v for i, (_, v) in enumerate(clips) if i != index])
                rest = {n: score(vector, [v for _, v in c]) for n, c in prints.items() if n != name}
                same.append(own)
                other += rest.values()
                total, right = total + 1, right + (own > max(rest.values()))
            print(f"  {name}: {total}번 중 {right}번 맞힘")
        same, other = np.array(same), np.array(other)
        print(f"  본인 {same.min():.2f}~{same.max():.2f} · 다른 사람 {other.min():.2f}~{other.max():.2f}")
        if same.min() > other.max():
            print(f"  → 확실히 나뉨. 기준은 {(same.min() + other.max()) / 2:.2f}쯤")
        else:
            limit = other.max()
            print(f"  → 겹침. 다른 사람을 본인으로 착각하지 않으려면 {limit:.2f}보다 커야 하고, 그러면 본인도 {np.mean(same <= limit) * 100:.0f}%는 못 알아봄")
        print()
    print(f"한 번 비교하는 데 보통 {np.median(spent) * 1000:.0f}ms")


def main():
    parser = argparse.ArgumentParser(description="목소리로 사람을 구분할 수 있는지 재기")
    parser.add_argument("--record", metavar="이름", help="이 사람의 목소리를 녹음")
    args = parser.parse_args()
    if args.record:
        record(args.record)
    else:
        compare()


if __name__ == "__main__":
    main()
