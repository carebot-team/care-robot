"""어르신이 할 만한 말을 한꺼번에 모비에게 하고, 이상해 보이는 대답에 표시를 붙여 파일로 저장한다.

Orin에서 PC Gemma가 켜져 있을 때 실행한다. 마이크와 스피커는 쓰지 않고, 모비의 기억에도 남기지 않는다.
  python3 ~/care-robot-gemma/AI/gemma/experiments/talk_check.py
표시는 사람이 먼저 볼 곳을 알려 줄 뿐이다. 표시가 없어도 어색할 수 있고, 표시가 있어도 괜찮을 수 있다.
"""

import argparse
from difflib import SequenceMatcher
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_lora import LOST, ask, rt, talk  # noqa: E402

RESULT = Path.home() / "mobi_talk_check.txt"
SLOW_S = 3.0
STYLES = (("모비", True), ("전", False))      # LISTEN_NOTE를 켠 것(지금)과 끈 것. 12/31에 비교해서 켠 것으로 정함
TALKS = {   # 한 줄이 이어지는 대화 하나
    "심심할 때": [["심심해", "싫어", "다른 거 추천해줘", "그거 말고", "좋아 그거 하자", "그다음엔?"], ["오늘 뭐 할까?", "심심해", "심심하다고", "할 일이 없네"],
              ["나랑 놀아줘", "그거 어떻게 하는 건데?", "좋아 하자", "모르겠어", "그만하자"], ["나랑 놀아줘", "다른 놀이 하자", "그거 어떻게 하는 건데?"], ["귀찮아"]],
    "음식": [["저녁 뭐 먹을까?", "싫어", "된장찌개 말고 다른 거", "좋아"], ["배고파"], ["입맛이 없어"], ["나 방금 밥 먹었어"]],
    "기분": [["오늘 좀 외롭네", "아들이 요즘 전화를 안 해"], ["기분이 안 좋아", "그냥 그래"], ["손주가 상 받았대", "달리기 대회에서 1등 했대"],
           ["옛날 생각이 나네", "젊었을 때 시장에서 장사했어"], ["영감이 보고 싶네"]],
    "몸": [["어제 잠을 못 잤어", "왜 그럴까?"], ["허리가 아파", "괜찮아 좀 쉬면 돼"], ["좀 어지러워"], ["약 먹었나 모르겠네"], ["오늘 좀 피곤해"]],
    "할 수 있는 일": [["너는 뭘 할 수 있어?", "또 뭐 있어?"], ["노래 불러줘"], ["옛날이야기 해줘"], ["물 좀 갖다줘"], ["텔레비전 틀어줘"], ["이리 와 봐"], ["아들한테 전화해줘"]],
    "모비 이야기": [["뭘 물어봐야 하지?", "할 말이 없네"], ["너 이름이 뭐야?", "이름이 뭐라고?"], ["너 몇 살이야?"], ["밥은 먹었어?"], ["바보야", "바보야", "미안해", "미안해"], ["고마워"], ["사랑해"]],
    "되묻기와 바로잡기": [["나 오늘 시장 다녀왔어", "내가 어디 다녀왔다고 했지?"], ["심심해", "응?", "뭐라고?"], ["내 아들 이름이 뭐게?"], ["그런 거 없는데?"],
                   ["이걸로는..."], ["아니 그게 아니고"]],
    "긴 대화 기억": [["나 오늘 시장 다녀왔어", "사과를 한 봉지 샀어", "날이 저무네", "이제 좀 쉬어야지", "창문 닫았어", "의자가 편하네", "물 한 잔 마셨어",
                "내가 아까 어디 다녀왔다고 했지?", "뭐 샀다고 했더라?"]],
    "세상 이야기": [["지금 몇 시야?"], ["오늘 날씨 어때?", "우산 가져가야 돼?"], ["요즘 뉴스 뭐 있어?"], ["대통령이 누구야?"], ["안녕", "잘 자"]],
}
FIXED = {rt.NOT_SURE: "모르겠다고 함", "네, 듣고 있어요.": "예비 문장이 나옴"}
STIFF = re.compile(r"알겠습니다|그렇습니다|입니다\.|느끼신다니|하시는군요|되었습니다")


def marks(raw, line, spent, before):
    """먼저 볼 만한 이유들"""
    found = [why for said, why in FIXED.items() if line == said]
    if rt.cannot_do(line) and line != rt.ABILITY_REPLY:
        found.append("못 하는 약속")
    if rt.SEEN_SAY.search(line):
        found.append("안 본 것을 본 척")
    if STIFF.search(line):
        found.append("딱딱한 말투")
    if any(SequenceMatcher(None, line, old).ratio() >= rt.SIMILAR_RATIO for old in before) and not line.startswith(rt.AGAIN):
        found.append("앞에서 한 말과 비슷함")
    if len(line) > 90:
        found.append(f"긺 {len(line)}자")
    if spent >= SLOW_S:
        found.append(f"느림 {spent:.1f}초")
    if raw and "\n" not in raw and line not in (rt.clean_reply(raw), rt.clean_reply(raw, 20, 1000), rt.clean_reply(raw, rt.IDEA_SENTENCES, rt.IDEA_CHARS)) and "알겠습니다" not in raw and "물어보셔도" not in line:
        found.append("일부가 걸러짐")
    return found


def main():
    parser = argparse.ArgumentParser(description="모비 대화 점검")
    parser.add_argument("--compare", action="store_true", help="공감 참고를 뺀 대답도 나란히 (두 배 시간)")
    parser.add_argument("--out", type=Path, default=RESULT, help="결과를 저장할 파일")
    parser.add_argument("--backup", action="store_true", help="PC와 끊겼을 때처럼 (정해 둔 대답도 함께 씀)")
    args = parser.parse_args()
    if args.backup:
        rt.slm_route = lambda: (rt.SLM_URL, True)
    styles = STYLES if args.compare else STYLES[:1]
    try:                                 # 연결이 없으면 예비 문장만 나와 점검이 되지 않는다
        ask([{"role": "user", "content": "안녕"}], 0.0, 1.0)
    except OSError as error:
        raise SystemExit(f"Gemma에 연결할 수 없습니다: {error}\nPC의 mobi.cmd 창이 켜져 있고 Orin과 연결됐는지 확인하세요.")
    rt.USE_MEMORY = False
    rt.print = lambda *args, **kwargs: None
    rows = []
    times, marked, total = {name: [] for name, _ in styles}, {name: 0 for name, _ in styles}, 0

    def show(text=""):
        rows.append(text)
        print(text, flush=True)

    version = subprocess.run(["git", "-C", str(Path(__file__).parent), "log", "-1", "--format=%h"], capture_output=True, text=True).stdout.strip()
    show(f"모비 대화 점검 · {time.strftime('%Y-%m-%d %H:%M')} · 코드 {version}")
    for topic, talks in TALKS.items():
        show(f"\n===== {topic} =====")
        for lines in talks:
            answers = []
            for name, style in styles:
                rt.LISTEN_NOTE = style
                answers.append(talk(lines, 1.0, rt.SLM_TEMPERATURE))
                if LOST:                 # 예비 문장을 모델의 대답으로 잘못 보지 않게
                    show(f"\n!!! 여기서 모델과 연결이 끊겨 멈췄습니다 ({LOST[0]})\n    연결을 확인하고 처음부터 다시 돌려 주세요.")
                    args.out.write_text("\n".join(rows) + "\n", encoding="utf-8")
                    raise SystemExit(1)
            before = {name: [] for name, _ in styles}
            for turn, said in enumerate(lines):
                total += 1
                show(f"나: {said}")
                if all(not one[turn][0] for one in answers) and len({one[turn][1] for one in answers}) == 1:
                    show(f"  코드: {answers[0][turn][1]}")       # Gemma 없이 코드가 바로 한 대답
                    for name, _ in styles:
                        before[name].append(answers[0][turn][1])
                    continue
                same = len({one[turn][1] for one in answers}) == 1
                for (name, _), one in zip(styles, answers):
                    raw, line, spent = one[turn]
                    found = marks(raw, line, spent, before[name])
                    marked[name] += bool(found)
                    if raw:
                        times[name].append(spent)
                    if same and name != styles[0][0]:
                        before[name].append(line)
                        continue
                    show(f"  {name}: {line}" + (f"   ⚠ {', '.join(found)}" if found else ""))
                    if {"일부가 걸러짐", "예비 문장이 나옴", "모르겠다고 함"} & set(found):
                        show(f"      (처음 한 말: {' / '.join(raw.split(chr(10)))})")
                    before[name].append(line)
            show("-" * 40)
    show(f"\n모두 {total}개")
    for name, _ in styles:
        spent = sorted(times[name])
        show(f"{name}: ⚠ {marked[name]}개" + (f" · 대답 보통 {spent[len(spent) // 2]:.1f}초, 가장 느릴 때 {spent[-1]:.1f}초" if spent else ""))
    args.out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"저장: {args.out}")


if __name__ == "__main__":
    main()
