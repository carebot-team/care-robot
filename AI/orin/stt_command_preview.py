#!/usr/bin/env python3
"""Preview how Whisper transcripts would be handled by the robot."""

import argparse
import math
import re
import unicodedata
from pathlib import Path

BASE_MODEL = "openai/whisper-small"
SAMPLE_RATE = 16_000
DEFAULT_CACHE = (
    Path(__file__).resolve().parents[1] / "work" / "whisper-dialect-20261125" / "hf" / "hub"
)
MEDICATION_HINT = "약은, 약이, 약을, 알약, 복용, 복약, 정오."
CONTACT_HINT = "가족 연락. 아들, 딸, 아내, 남편. 통화 목록과 전화번호부."
CONTEXT_HINTS = {"medication": MEDICATION_HINT, "contact": CONTACT_HINT}

TV_PREFIX = r"(?:tv|티브이|텔레비전|테레비|티비)(?:를|을|좀|가|는|도|이|만)?(?:지금|그만|좀|바로)*"
TV_OFF = r"꺼(?:줘|주세요|줘요|주실래요|주시겠어요)"
TV_ON = r"켜(?:줘|주세요|줘요|주실래요|주시겠어요)|켜지게해(?:줘|봐라|주세요)"
TV_NEGATED = r"(?:끄|켜|꺼주|켜주)지(?:마(?:세요|요)?|말아(?:줘|주세요))"
MEDICATION_TERM = re.compile(r"복약|복용|혈압약|감기약|처방약|(?<!예)약(?:을|은|이|도)?(?=먹|챙|드|알림)")
MEDICATION_WORD = re.compile(r"(?<![가-힣])약(?:을|은|이|도)?(?![가-힣])")
REMINDER_REQUEST = re.compile(r"알려(?:줘|주세요|줘요|줄래)|알림|알람|시간맞춰")
REMINDER_BLOCK = re.compile(r"알리지마|알려주지마|하지마|해주지마|말아줘|취소")
HOURS = {
    word: i for i, word in enumerate(
        ("한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열", "열한", "열두"),
        start=1,
    )
}
CLOCK_TIME = re.compile(
    r"(?P<period>오전|오후|아침|저녁|낮|밤)?"
    r"(?P<hour>열두|열한|열|다섯|여섯|일곱|여덟|아홉|한|두|세|네|[0-9]+)시"
    r"(?:(?P<minute>[0-9]+)분|(?P<half>반))?"
)


def compact(text):
    return "".join(char for char in text if char.isalnum())


def medication_time(text):
    candidates = []
    if "정오" in text:
        candidates.append(("낮 12시", None))
    if "자정" in text:
        candidates.append(("밤 12시", None))
    for match in CLOCK_TIME.finditer(text):
        hour_text = match["hour"]
        hour = int(hour_text) if hour_text.isascii() else HOURS[hour_text]
        minute = int(match["minute"] or ("30" if match["half"] else "0"))
        period = match["period"]
        if not 0 <= hour <= 23 or not 0 <= minute <= 59 or (period and not 1 <= hour <= 12):
            return None, "알림 시간을 다시 말씀해 주세요."
        label = f"{hour}시" + (f" {minute}분" if minute else "")
        if period:
            candidates.append((f"{period} {label}", None))
        elif hour == 0 or hour > 12:
            candidates.append((label, None))
        else:
            candidates.append((None, f"오전 {label}인가요, 오후 {label}인가요?"))

    if len(candidates) == 1:
        return candidates[0]
    return None, "알림을 몇 시에 맞출까요?"


def classify(text, context="general"):
    normalized = unicodedata.normalize("NFKC", text).strip().casefold()
    line = compact(normalized)
    if not line:
        return "no_speech", "다시 말씀해 주세요."

    if re.fullmatch(TV_PREFIX + TV_NEGATED, line):
        return "no_action", "TV 전원 유지"
    if re.fullmatch(TV_PREFIX + TV_OFF, line):
        return "tv_off_request", "TV 끄기 요청으로 인식"
    if re.fullmatch(TV_PREFIX + f"(?:{TV_ON})", line):
        return "tv_on_request", "TV 켜기 요청으로 인식"
    if re.fullmatch(TV_PREFIX + r"(?:꺼져|꺼|켜져|켜)", line):
        question = "TV를 끌까요?" if "꺼" in line else "TV를 켤까요?"
        return "confirm", question
    if re.fullmatch(TV_PREFIX + r"(?:꺼졌어|꺼졌어요|켜졌어|켜졌어요)", line):
        return "no_action", "TV 상태를 알리는 말로 인식"

    medicine = MEDICATION_TERM.search(line) or MEDICATION_WORD.search(normalized)
    reminder = REMINDER_REQUEST.search(line)
    if REMINDER_BLOCK.search(line) and (medicine or (context == "medication" and reminder)):
        return "no_action", "복약 알림을 설정하지 않음"
    if reminder and (medicine or context == "medication"):
        if not medicine:
            return "clarify", "어떤 알림을 말씀하시는지 다시 알려 주세요."
        when, question = medication_time(line)
        if question:
            return "clarify", question
        recurrence = "매일 " if "매일" in line else ("내일 " if "내일" in line else "")
        return "confirm", f"{recurrence}{when}에 약 알림을 원하세요?"

    if context == "medication" and not medicine and re.search(r"먹으면|먹어도|먹는시간", line):
        return "clarify", "어떤 약을 말씀하시는지 다시 알려 주세요."
    return "conversation", "일반 대화로 처리"


class WhisperPreview:
    def __init__(self, cache, context):
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.processor = WhisperProcessor.from_pretrained(
            BASE_MODEL, cache_dir=cache, local_files_only=True
        )
        self.model = WhisperForConditionalGeneration.from_pretrained(
            BASE_MODEL, cache_dir=cache, use_safetensors=True, local_files_only=True
        ).to(self.device).eval()
        self.options = {}
        hint = CONTEXT_HINTS.get(context)
        if hint:
            self.options["prompt_ids"] = self.processor.get_prompt_ids(
                hint, return_tensors="pt"
            ).to(self.device)

    def transcribe(self, path):
        import numpy as np
        from scipy.io import wavfile
        from scipy.signal import resample_poly

        rate, data = wavfile.read(path)
        audio = data.astype(np.float32)
        if data.dtype.kind == "i":
            audio /= float(-np.iinfo(data.dtype).min)
        elif data.dtype.kind == "u":
            midpoint = (np.iinfo(data.dtype).max + 1) / 2
            audio = (audio - midpoint) / midpoint
        if audio.ndim == 2:
            audio = audio.mean(axis=1)
        if not audio.size or not np.isfinite(audio).all():
            raise ValueError("비어 있거나 읽을 수 없는 음성입니다.")
        if audio.size > rate * 30:
            raise ValueError("한 문장(30초 이하)의 WAV 파일을 넣어 주세요.")
        if rate != SAMPLE_RATE:
            common = math.gcd(rate, SAMPLE_RATE)
            audio = resample_poly(audio, SAMPLE_RATE // common, rate // common)
        features = self.processor(
            audio, sampling_rate=SAMPLE_RATE, return_attention_mask=True, return_tensors="pt"
        ).to(self.device)
        with self.torch.inference_mode():
            ids = self.model.generate(
                **features, language="ko", task="transcribe", max_new_tokens=64, **self.options
            )
        return self.processor.batch_decode(ids, skip_special_tokens=True)[0].strip()


def show(text, context):
    action, message = classify(text, context)
    print(f"인식: {text}")
    print(f"판정 [{action}]: {message}")


def main():
    parser = argparse.ArgumentParser(description="Whisper 받아쓰기와 명령 확인을 시험합니다.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--wav", type=Path, nargs="+", help="시험할 WAV 파일")
    source.add_argument("--text", nargs="+", help="받아쓰기 없이 명령 문장만 시험")
    parser.add_argument("--context", choices=("general", *CONTEXT_HINTS), default="general")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    args = parser.parse_args()

    print(f"명령 미리보기 ({args.context})")
    if args.text:
        for text in args.text:
            show(text, args.context)
        return

    for path in args.wav:
        if not path.is_file():
            parser.error(f"WAV 파일을 찾을 수 없습니다: {path}")
    whisper = WhisperPreview(args.cache, args.context)
    for path in args.wav:
        print(f"\n파일: {path.name}")
        show(whisper.transcribe(path), args.context)


if __name__ == "__main__":
    main()

