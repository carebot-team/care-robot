"""마이크를 모비에 고정한 뒤 정면과 오른쪽 각도를 재서 방향 보정값을 만든다. 조용할 때 Orin에서 실행한다.

  ~/pyvenv/bin/python ~/care-robot-gemma/AI/gemma/voice/calibrate_direction.py          # 재기만
  ~/pyvenv/bin/python ~/care-robot-gemma/AI/gemma/voice/calibrate_direction.py --save   # 재고 ~/.config/care-robot/env에 저장
"""

import argparse
from pathlib import Path
import re
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from gemma.voice.direction import Direction, read_angle, sector  # noqa: E402

ENV_FILE = Path.home() / ".config" / "care-robot" / "env"
LISTEN_S = 8.0
PLACES = (("앞", "모비 정면"), ("오른쪽", "모비의 오른쪽 (마주 보면 내 왼쪽)"),
          ("왼쪽", "모비의 왼쪽 (마주 보면 내 오른쪽)"), ("뒤", "모비 뒤"))


def middle(angles):
    """한 방향에 모인 각도의 평균. 흩어졌으면 None"""
    found = Direction.__new__(Direction)
    found.angles, found.reason = angles, "no_speech_direction"
    return found.result().get("degrees")


def listen(device):
    angles, end = [], time.monotonic() + LISTEN_S
    while time.monotonic() < end:
        try:
            angle = read_angle(device)
        except OSError as error:
            raise SystemExit(f"마이크를 읽을 수 없습니다: {error}")
        if angle is not None:
            angles.append(angle)
        time.sleep(0.05)
    return angles


def measure(device, place):
    for _ in range(3):
        input(f"\n[{place}]에서 1m쯤 떨어져 서고 Enter를 누른 뒤, {LISTEN_S:.0f}초 동안 '모비야'를 계속 부르세요. ")
        angles = listen(device)
        degrees = middle(angles) if len(angles) >= 5 else None
        print(f"  말소리 {len(angles)}번 · " + (f"{degrees}도" if degrees is not None else "방향이 흩어지거나 말이 적어 다시 잽니다"))
        if degrees is not None:
            return degrees
    raise SystemExit("세 번 모두 재지 못했습니다. 주변이 조용한지, 마이크가 고정됐는지 확인하세요.")


def saved(text, front, right):
    """다른 설정은 두고 두 값만 바꾼 내용"""
    lines = [line for line in text.splitlines() if not re.match(r"\s*(?:export\s+)?MOBI_DOA_(?:FRONT|RIGHT)=", line)]
    return "\n".join(lines + [f"export MOBI_DOA_FRONT={front}", f"export MOBI_DOA_RIGHT={right}"]) + "\n"


def main():
    parser = argparse.ArgumentParser(description="마이크 방향 보정")
    parser.add_argument("--save", action="store_true", help=f"결과를 {ENV_FILE}에 저장 (전 내용은 env.bak)")
    args = parser.parse_args()
    import usb.core
    device = usb.core.find(idVendor=0x2886, idProduct=0x001A)
    if device is None:
        raise SystemExit("ReSpeaker XVF3800을 찾지 못했습니다. USB 연결을 확인하세요.")

    front, right = (measure(device, place) for _, place in PLACES[:2])
    env = dict(MOBI_DOA_FRONT=str(front), MOBI_DOA_RIGHT=str(right))
    if sector(front, env) is None:
        raise SystemExit(f"정면 {front}도와 오른쪽 {right}도의 차이가 60~120도가 아닙니다. 선 자리를 확인하고 다시 재세요.")
    wrong = 0
    for name, place in PLACES[2:]:
        heard = sector(measure(device, place), env)
        wrong += heard != name
        print(f"  확인: {heard}" + ("" if heard == name else f"  ← {name}이어야 합니다"))
    print(f"\nexport MOBI_DOA_FRONT={front}\nexport MOBI_DOA_RIGHT={right}")
    if wrong:
        raise SystemExit("확인한 방향이 맞지 않아 저장하지 않았습니다. 다시 재세요.")
    if args.save:
        ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
        before = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
        if before:
            shutil.copy2(ENV_FILE, ENV_FILE.with_name("env.bak"))
        ENV_FILE.write_text(saved(before, front, right), encoding="utf-8")
        print(f"저장했습니다: {ENV_FILE} · ~/mobi.sh를 다시 켜면 적용됩니다.")


if __name__ == "__main__":
    main()
