"""모비의 목소리. Orin 안에서 소리를 만든다 (Supertonic 3 Sarah, 인터넷을 쓰지 않음).

robot_runtime.py의 Speaker가 따로 켜서 쓴다. 표준 입력으로 {"text": 말, "wav": 저장할 곳, "speed": 말 속도}을 한 줄씩 받고 {"ok": true}를 돌려준다.
부른 프로그램이 끝나면 입력이 닫혀 함께 끝난다. 설치: bash AI/orin/setup-voice.sh
시험: ~/voicevenv/bin/python AI/orin/sarah_voice.py --test ~/sarah.wav "괜찮으세요?"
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
SAY = (("TV", "티비"), ("AI", "에이아이"), ("LED", "엘이디"), ("%", " 퍼센트"), ("℃", "도"), ("km", "킬로미터"), ("kg", "킬로그램"), ("ml", "밀리리터"), ("mL", "밀리리터"), ("cm", "센티미터"))
DIGITS = "영일이삼사오육칠팔구"
NATIVE = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉")
TENS = ("", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔")
COUNTED = r"(?:시간|시|번(?!지|길|째 ?줄)|명|개(?!월|년)|살|잔|마리|가지|군데|그릇|숟가락|큰술|작은술|사람|분(?=이 ?(?:오|계|가))|알|송이|벌|켤레|곡|달)"   # "3시"는 세 시, "3분"은 삼 분


def sino(number):
    """325 → 삼백이십오"""
    if number == 0:
        return "영"
    out, units = "", ("", "만", "억", "조")
    for big in range(len(units) - 1, -1, -1):
        part = number // 10000 ** big % 10000
        if not part:
            continue
        said = ""
        for place, unit in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
            digit = part // place % 10
            if digit:
                said += ("" if digit == 1 and unit else DIGITS[digit]) + unit
        out += ("" if said == "일" and units[big] == "만" else said) + units[big]
    return out


def native(number):
    """3 → 세, 20 → 스무, 25 → 스물다섯"""
    return "스무" if number == 20 else TENS[number // 10] + NATIVE[number % 10]


def spoken(text):
    """숫자와 기호를 소리 나는 대로 바꾼 글. 숫자를 그대로 주면 "1.5"를 "점 오", "영하 12도"를 "영하 휴도"처럼 읽는다 (1/2)"""
    for sign, word in SAY:
        text = text.replace(sign, word)
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    text = re.sub(r"(?<!\d)(119|112|109)(?!\d)", lambda m: "".join("공" if c == "0" else DIGITS[int(c)] for c in m[0]), text)
    text = re.sub(r"(?<!\d)0\d{1,3}(?:-\d{3,4}){1,2}(?!\d)|(?<!\d)\d{3,4}-\d{4}(?!\d)",        # 전화번호
                  lambda m: " ".join("".join("공" if c == "0" else DIGITS[int(c)] for c in part) for part in m[0].split("-")), text)
    text = re.sub(r"(?<![\d가-힣])[-−](?=\d+(?:\.\d+)? ?도)", "영하 ", text)
    text = re.sub(r"(?<!\d)(\d+)/(\d+)(?!\d)", lambda m: "반 " if m[0] == "1/2" else f"{sino(int(m[2]))} 분의 {sino(int(m[1]))} ", text)
    text = re.sub(rf"(\d+)\s*[~∼]\s*(\d+) ?({COUNTED})", r"\1\3에서 \2\3", text)           # "3~4개"는 세 개에서 네 개
    text = re.sub(r"(\d+)\s*[~∼]\s*(?=\d)", r"\1에서 ", text)
    text = re.sub(r"(\d+)\.(\d+)", lambda m: sino(int(m[1])) + "쩜" + "".join(DIGITS[int(c)] for c in m[2]), text)
    text = re.sub(rf"(\d+) ?(?={COUNTED})", lambda m: (native(int(m[1])) if 0 < int(m[1]) < 100 else sino(int(m[1]))) + " ", text)
    text = re.sub(r"(?<![가-힣\d])6월", "유월", re.sub(r"(?<![가-힣\d])10월", "시월", text))
    text = re.sub(r"(\d+) ?(?=분|초|층|호|퍼센트|킬로|미터|리터|그램|밀리|인분|개월|주|회|대|번지)", lambda m: sino(int(m[1])) + " ", text)
    text = re.sub(r"\d+", lambda m: sino(int(m[0])), text).replace("!", ".")
    return re.sub(r"\s+", " ", re.sub(r"[\"“”'~()]|[\U0001F000-\U0001FAFF\u2600-\u27BF]", " ", text)).strip()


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

    def say(text, speed=SPEED):
        how.speed = speed
        return voice.generate(spoken(text), how)

    return say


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
            save(say(order["text"], float(order.get("speed", SPEED))), order["wav"])
            print(json.dumps({"ok": True}), flush=True)
        except Exception as error:
            print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}), flush=True)


if __name__ == "__main__":
    main()
