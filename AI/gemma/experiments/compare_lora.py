"""같은 말에 학습한 Gemma(Q LoRA)와 학습 전 Gemma가 어떻게 대답하는지, 온도 0과 0.6에서 나란히 보여 준다.

Orin에서 PC Gemma가 켜져 있을 때 실행한다. 실행 중인 모비의 설정은 바꾸지 않는다 (요청마다 LoRA 배율만 다르게 보냄).
  python3 ~/care-robot-gemma/AI/gemma/experiments/compare_lora.py
"""

import json
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402

TALKS = [   # 한 줄이 이어지는 대화 하나. 앞쪽은 2026-12-30 실제로 한 말
    ["심심해", "싫어, 다른 거 추천해줘", "그거 말고 다른 거"],
    ["오늘 뭐 할까?"],
    ["이걸로는..."],
    ["오늘 좀 외롭네", "아들이 요즘 전화를 안 해"],
    ["어제 잠을 못 잤어", "왜 그럴까?"],
    ["허리가 아파"],
    ["나 오늘 시장 다녀왔어", "내가 어디 다녀왔다고 했지?"],
    ["배고픈데 뭐 먹을까?", "싫어"],
    ["너는 뭘 할 수 있어?"],
    ["손주가 상 받았대"],
]


WAYS = (("학습 O", 1.0, 0.0), ("학습 X", 0.0, 0.0), ("학습 O 다양", 1.0, 0.6), ("학습 X 다양", 0.0, 0.6))   # 이름, LoRA 배율, 온도


def ask(messages, temperature, scale):
    body = {"messages": messages, "max_tokens": rt.SLM_MAX_TOKENS,
            "temperature": temperature,
            "chat_template_kwargs": {"enable_thinking": False}}
    if scale != 1.0:                     # 1.0은 서버 기본값. LoRA가 없는 서버는 이 항목을 받지 않는다
        body["lora"] = [{"id": 0, "scale": scale}]
    request = urllib.request.Request(rt.SLM_URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)["choices"][0]["message"]["content"].strip()


LOST = []            # 도중에 서버와 끊긴 곳


def talk(lines, scale, first_temperature):
    """모비와 똑같은 힌트와 거르기를 거친 대답. [(모델이 처음 한 말, 모비가 할 말, 초)]"""
    rt._refused.clear()
    rt._last_refusal_t, rt._refusal_count, rt._idea_count, rt._talking_food = 0.0, 0, 0, False
    rt._suggested.clear()
    rt._doing["until"], rt._proverb["now"] = 0.0, None
    history, answers = [], []
    for said in lines:
        raw = []

        def chat(messages, temperature):
            if LOST:
                raise ConnectionError("끊김")
            try:
                return heard(messages, temperature)
            except OSError as error:
                LOST.append(f"{said}: {error}")
                raise

        def heard(messages, temperature):
            raw.append(ask(messages, first_temperature if temperature is None else temperature, scale))
            return raw[-1]

        rt.slm_chat_fit = chat
        started = time.monotonic()
        line = rt.slm_line("reply", None, said, history, "네, 듣고 있어요.")
        answers.append((raw[0] if raw else "", line, time.monotonic() - started))
        history += [{"role": "user", "content": said}, {"role": "assistant", "content": line}]
    return answers


def main():
    rt.USE_MEMORY = False      # 실제 기억에 시험한 말을 남기지 않는다
    rt.print = lambda *args, **kwargs: None
    same = total = 0
    for lines in TALKS:
        print("-" * 60)
        for said, *answers in zip(lines, *(talk(lines, scale, heat) for _, scale, heat in WAYS)):
            total += 1
            same += answers[0][0] == answers[1][0]
            print(f"나: {said}")
            for (name, _, _), (raw, line, spent) in zip(WAYS, answers):
                dropped = f"   (처음 한 말은 걸러짐: {raw})" if raw and rt.clean_reply(raw) != line else ""
                print(f"  {name}: {line}  [{spent:.1f}초]{dropped}")
    print("-" * 60)
    print(f"{total}개 중 {same}개가 학습 O와 X에서 똑같음" + (" → 이 서버는 요청별 LoRA 배율을 받지 않는 것 같습니다" if same == total else ""))


if __name__ == "__main__":
    main()
