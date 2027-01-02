"""장면 판단이 몇 초 걸리는지 잰다. 사진 인코더를 CPU와 GPU에 둔 경우를 차례로 비교한다.

AI 폴더에서 실행한다. 켜 둔 Gemma 창은 먼저 닫는다(GPU 메모리를 같이 쓰면 결과가 달라진다).
python -m gemma.inference.speed 사진.jpg
"""

import argparse
import os
import subprocess
import sys
from statistics import median

from . import server

sys.path.insert(0, str(server.ROOT.parents[1] / "ros2_ws/src/care_perception"))
from care_perception.people_utils import ASKS, ask_prompt, parse_judge  # noqa: E402

NAMES = {None: "동작만", "event": "동작 + 장면 설명", "scene": "동작 + 장면 값", "outfit": "동작 + 옷차림"}


def used_mb():
    try:
        return subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=10, check=True).stdout.split("\n")[0].strip()
    except (OSError, subprocess.SubprocessError):
        return "알 수 없음"


def main():
    parser = argparse.ArgumentParser(prog="python -m gemma.inference.speed")
    parser.add_argument("photo")
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    for place in ("cpu", "gpu"):
        os.environ["MOBI_VISION"] = place
        try:
            with server.session() as infer:
                print(f"\n[사진 인코더 {place.upper()}] GPU 메모리 {used_mb()}")
                infer("준비", [args.photo], limit=1)          # 첫 요청은 준비 때문에 느려서 뺌
                for ask, name in NAMES.items():
                    replies = [infer(ask_prompt(ask), [args.photo], limit=ASKS[ask][1] if ask else 60) for _ in range(args.repeat)]
                    read = sum(parse_judge(r["text"].removeprefix("```json").removesuffix("```").strip(), ask) is not None
                               for r in replies)
                    times = [r["s"] for r in replies]
                    print(f"  {name}: 보통 {median(times):.2f}초, 최대 {max(times):.2f}초 · 답을 읽은 횟수 {read}/{len(replies)}")
        except (RuntimeError, OSError) as error:
            print(f"  실패: {error}")


if __name__ == "__main__":
    main()
