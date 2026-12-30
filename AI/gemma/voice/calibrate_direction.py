"""마이크를 모비에 고정한 뒤 네 방향을 두 번씩 재서 방향 보정값을 만든다. 조용할 때, mobi.sh를 끄고 Orin에서 실행한다.

  ~/pyvenv/bin/python ~/care-robot-gemma/AI/gemma/voice/calibrate_direction.py --save    # 재고 ~/.config/care-robot/env에 저장
  ~/pyvenv/bin/python ~/care-robot-gemma/AI/gemma/voice/calibrate_direction.py --check   # 저장한 값으로 지금 들리는 방향 보기
"""

import argparse
import math
from pathlib import Path
import re
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from gemma.voice.direction import Direction, read_angle, sector  # noqa: E402

ENV_FILE = Path.home() / ".config" / "care-robot" / "env"
LISTEN_S = 6.0
REPEATS = 2             # 한 자리에서 재는 횟수
SAME_DEG = 10           # 두 번 잰 값이 이보다 다르면 다시 잰다
ALLOW_DEG = 15          # 어느 자리든 이보다 틀리면 저장하지 않는다
# (이름, 서는 곳, 정면에서 오른쪽으로 돈 각도)
PLACES = (("앞", "모비 정면", 0), ("오른쪽", "모비의 오른쪽 (마주 보면 내 왼쪽)", 90),
          ("뒤", "모비 뒤", 180), ("왼쪽", "모비의 왼쪽 (마주 보면 내 오른쪽)", 270))


def gap(a, b):
    """두 각도의 차이 (-180~180)"""
    return (a - b + 180) % 360 - 180


def mean(angles):
    x = sum(math.cos(math.radians(a)) for a in angles)
    y = sum(math.sin(math.radians(a)) for a in angles)
    return math.degrees(math.atan2(y, x)) % 360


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
    """한 자리에서 REPEATS번 잰 값의 평균. 서로 다르면 처음부터 다시"""
    for _ in range(3):
        input(f"\n▶ [{place}]에서 1m 떨어져 입 높이를 마이크 쪽으로 하고 Enter. 그다음 '모비야'를 계속 부르세요. ")
        found = []
        for turn in range(REPEATS):
            print(f"  {turn + 1}번째 재는 중 ({LISTEN_S:.0f}초)...", flush=True)
            angles = listen(device)
            degrees = middle(angles) if len(angles) >= 5 else None
            print(f"    말소리 {len(angles)}번 · " + (f"{degrees}도" if degrees is not None else "흩어지거나 말이 적음"))
            if degrees is None:
                break
            found.append(degrees)
        if len(found) == REPEATS and max(abs(gap(a, found[0])) for a in found) <= SAME_DEG:
            return mean(found)
        print("  두 번 잰 값이 맞지 않아 이 자리를 다시 잽니다.")
    raise SystemExit("세 번 모두 재지 못했습니다. 주변이 조용한지, 마이크가 고정됐는지 확인하세요.")


def solve(heard):
    """네 자리에서 잰 각도 → (정면, 오른쪽, 자리마다 틀린 각도). 한 자리의 오차에 끌려가지 않게 모두 써서 정면을 정한다"""
    turn = 1 if sum(gap(heard[(i + 1) % 4], heard[i]) for i in range(4)) > 0 else -1
    front = round(mean([angle - turn * place[2] for angle, place in zip(heard, PLACES)])) % 360
    errors = [round(gap(angle, front + turn * place[2])) for angle, place in zip(heard, PLACES)]
    return front, (front + turn * 90) % 360, errors


def saved(text, front, right):
    """다른 설정은 두고 두 값만 바꾼 내용"""
    lines = [line for line in text.splitlines() if not re.match(r"\s*(?:export\s+)?MOBI_DOA_(?:FRONT|RIGHT)=", line)]
    return "\n".join(lines + [f"export MOBI_DOA_FRONT={front}", f"export MOBI_DOA_RIGHT={right}"]) + "\n"


def check(device):
    """저장한 값으로 들리는 방향을 계속 보여 준다"""
    env = dict(re.findall(r"^\s*(?:export\s+)?(MOBI_DOA_\w+)=(\d+)", ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else "", re.M))
    if sector(0, env) is None:
        raise SystemExit("저장한 보정값이 없습니다. --save로 먼저 재세요.")
    front = int(env["MOBI_DOA_FRONT"])
    turn = 1 if gap(int(env["MOBI_DOA_RIGHT"]), front) > 0 else -1
    print("모비 둘레를 돌며 말해 보세요. 끝내려면 Ctrl+C")
    recent = []
    while True:
        angle = read_angle(device)
        if angle is not None:
            recent = (recent + [angle])[-10:]
            if len(recent) == 10 and middle(recent) is not None:
                off = round(turn * gap(middle(recent), front))
                side = "정면" if off == 0 else f"{'오른쪽' if off > 0 else '왼쪽'}으로 {abs(off)}도"
                print(f"\r  {sector(middle(recent), env)} · {side}          ", end="", flush=True)
        time.sleep(0.05)


def main():
    parser = argparse.ArgumentParser(description="마이크 방향 보정")
    parser.add_argument("--save", action="store_true", help=f"결과를 {ENV_FILE}에 저장 (전 내용은 env.bak)")
    parser.add_argument("--check", action="store_true", help="저장한 값으로 지금 들리는 방향 보기")
    args = parser.parse_args()
    import usb.core
    device = usb.core.find(idVendor=0x2886, idProduct=0x001A)
    if device is None:
        raise SystemExit("ReSpeaker XVF3800을 찾지 못했습니다. USB 연결을 확인하세요.")
    if args.check:
        try:
            check(device)
        except KeyboardInterrupt:
            print()
        return

    print("네 자리를 재는 동안 다른 사람은 말하지 않게 해 주세요.")
    front, right, errors = solve([measure(device, place) for _, place, _ in PLACES])
    print("\n자리마다 틀린 각도")
    for (name, _, _), error in zip(PLACES, errors):
        print(f"  {name}: {error:+d}도" + ("  ← 너무 큼" if abs(error) > ALLOW_DEG else ""))
    print(f"\nexport MOBI_DOA_FRONT={front}\nexport MOBI_DOA_RIGHT={right}")
    if max(map(abs, errors)) > ALLOW_DEG:
        raise SystemExit(f"{ALLOW_DEG}도 넘게 틀린 자리가 있어 저장하지 않았습니다. 선 자리와 순서를 확인하고 다시 재세요.")
    if args.save:
        ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
        before = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
        if before:
            shutil.copy2(ENV_FILE, ENV_FILE.with_name("env.bak"))
        ENV_FILE.write_text(saved(before, front, right), encoding="utf-8")
        print(f"저장했습니다: {ENV_FILE} · ~/mobi.sh를 다시 켜면 적용됩니다.")
    else:
        print("재기만 했습니다. 저장하려면 --save를 붙여 다시 실행하세요.")


if __name__ == "__main__":
    main()
