"""모비에게 글자로 말 걸기. 마이크와 스피커를 쓰지 않아 조용한 곳에서도 시험할 수 있다. 모비의 기억에는 남기지 않는다.

  python3 AI/gemma/experiments/type_talk.py             # 평소처럼 (PC Gemma)
  python3 AI/gemma/experiments/type_talk.py --backup    # PC와 끊긴 것처럼 (Orin Gemma. backup-model.sh나 mobi.sh가 켜져 있어야 함)
빈 줄이나 Ctrl+C로 끝낸다. 대화는 ~/mobi_type_talk.txt에 저장된다.
"""

import argparse
import os
from pathlib import Path
import re
import sys
import time

try:
    import readline  # noqa: F401  (한글을 지울 때 글자가 반쪽만 지워지지 않게)
except ImportError:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402

RESULT = Path.home() / "mobi_type_talk.txt"


def show(*words, **_):
    """끊김과 응급 알림만 보여 준다. 버린 대답까지 나오면 대화를 읽기 어렵다"""
    line = " ".join(map(str, words))
    if "끊김" in line or "🚨" in line:
        print(line)


def main():
    sys.stdin.reconfigure(errors="ignore")       # 깨진 글자가 섞여도 멈추지 않게
    rt.print = show
    parser = argparse.ArgumentParser(description="모비에게 글자로 말 걸기")
    parser.add_argument("--backup", action="store_true", help="PC와 끊긴 것처럼")
    if parser.parse_args().backup:
        rt.SLM_URL = "http://127.0.0.1:9/v1/chat/completions"
        if not rt.slm_server_alive(rt.BACKUP_URL):
            raise SystemExit("Orin 모델이 꺼져 있습니다. 먼저 켜세요: MOBI_BACKUP_DELAY=0 bash AI/orin/backup-model.sh $$ &")
    rt.USE_MEMORY = False
    rt.ALERT_LOG = os.devnull            # 시험으로 한 "살려줘"를 응급 기록에 남기지 않는다
    talk = []
    print("모비에게 말을 걸어 보세요. 끝내려면 그냥 Enter")
    with RESULT.open("a", encoding="utf-8") as out:
        out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M')} =====\n")
        while True:
            try:
                said = re.sub(r"\s+", " ", input("\n나: ")).strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not said:
                break
            started = time.monotonic()
            line = rt.slm_line("reply", None, said, talk, "네, 듣고 있어요.")
            who = "Orin 모비" if rt.slm_route()[1] else "모비"
            print(f"{who}: {line}   ({time.monotonic() - started:.1f}초)")
            out.write(f"나: {said}\n  {who}: {line}\n")
            talk += [{"role": "user", "content": said}, {"role": "assistant", "content": line}]
    print(f"저장: {RESULT}")


if __name__ == "__main__":
    main()
