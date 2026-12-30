"""Gate PC Whisper transcripts before scene lookup, logging or dialogue."""

import re

# 발음이 흘러 "모비아", "무비야"처럼 받아써도 부른 것으로 본다
CALL_PATTERN = (
    r"^(?:(?:야|어|음|저기|안녕|헤이)[\s,，.。!?！？…~:]+)?"
    r"(?:(?:[모무보]\s*[비삐피]\s*[야아여](?=$|[\s,，.。!?！？…~:])|모비(?=[,，.。!?！？…~:]*$))[\s,，.。!?！？…~:]*)+"
)
_CALL = re.compile(CALL_PATTERN)


class WakeListener:
    def __init__(self):
        self.active = False
        self.cue = False

    def listen(self, exchange):
        packet = exchange(op="listen", cue=self.cue)
        self.cue = False
        text = packet["text"].strip()
        if not text:
            # Both PC clients keep an endpoint duration when speech reached STT.
            if (
                packet.get("stt_after_voice_s") is not None
                or packet.get("endpoint_s") is not None
            ):
                return None
            if self.active:
                print("대기 중 · 모비야", flush=True)
            self.active = False
            return None
        match = _CALL.match(text)
        if not match and not self.active:
            return None
        if match:
            self.active = True
            text = text[match.end() :].strip()
            self.cue = not text
        doa = packet.get("direction") or {}
        if doa.get("degrees") is not None:
            print(
                "호출" if match else "발화",
                "방향",
                doa.get("sector") or "보드 기준",
                str(doa["degrees"]) + "°",
                flush=True,
            )
        elif match:
            print("호출 감지 · 방향 미확인", flush=True)
        return dict(packet, text=text) if text else None
