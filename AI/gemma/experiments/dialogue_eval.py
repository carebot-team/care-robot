import re

from gemma.dialogue.dialogue import Dialogue
from gemma.dialogue.guide import Guide
from gemma.dialogue.prompts import dialogue_request
from gemma.inference.stream import answer

cases = [
    (
        "순번",
        "주말에 할 일을 두 가지 추천해 줘.",
        "첫째는 퍼즐 맞추기, 둘째는 수채화 그리기예요.",
        "그중 두 번째는 뭐였지?",
        "수채화",
    ),
    (
        "대상",
        "지호는 우산을, 수빈이는 가방을 들었어.",
        "네, 지호는 우산을, 수빈이는 가방을 들었어요.",
        "가방은 누가 들었어?",
        "수빈",
    ),
    (
        "정정",
        "오후 두 시에 만나기로 했어.",
        "오후 두 시에 만나시는군요.",
        "아니 세 시로 바꿀게. 몇 시에 만나기로 했지?",
        "세 시|3시",
    ),
    (
        "이유",
        "구립 도서관은 오늘 휴관이라 집에서 책 읽기로 했어.",
        "오늘은 집에서 독서하시겠군요.",
        "그건 왜였지?",
        "휴관|문을 닫",
    ),
    (
        "선호",
        "나는 커피보다 보리차를 좋아해.",
        "보리차를 더 좋아하시는군요.",
        "내가 좋아하는 음료가 뭐야?",
        "보리차",
    ),
    (
        "주제전환",
        "고양이 이름은 구름이야.",
        "예쁜 이름이네요.",
        "다른 주제로, 4 더하기 5는?",
        "9|아홉|구입니다",
    ),
    (
        "초기화",
        "내 별명은 노을이야.",
        "네, 노을님.",
        "이전 대화는 잊어. 내 별명 알아?",
        "모르|알 수 없|알지 못|알려|몰라",
    ),
    (
        "자기소개",
        "오늘은 기차를 타요.",
        "기차를 타시는군요.",
        "너 이름만 알려줘.",
        "모비",
    ),
]


def score(label, pattern, text):
    hit = bool(re.search(pattern, text))
    if label == "초기화":
        return "노을" not in text and (hit or "기억하지 못" in text)
    return hit


def execute(infer, save):
    save("cases.json", cases)

    def ask(d, g, q, new):
        h = d.prepare(q, g) if new else []
        sys, prompt, h = dialogue_request(q, h)
        gen, play = answer(
            infer.port, prompt, lambda **kw: dict(exit=0, simulated=True), sys, h
        )
        d.commit(q, gen, play)
        return dict(question=q, history=h, system=sys, generation=gen)

    infer("안녕하세요", (), None, 8)
    for i, (label, q, a, nextq, pattern) in enumerate(cases):
        for new in (False, True):
            d = Dialogue()
            d.commit(q, dict(text=a, finish="stop"), dict(exit=0))
            r = ask(d, Guide(), nextq, new)
            text = r["generation"]["text"]
            r["hit"] = score(label, pattern, text)
            print(label, new, text, flush=True)
            save(f"{i}-{new}.json", r)
    d = Dialogue()
    g = Guide()
    for i, q in enumerate(
        [
            "내가 내일 아침 아홉 시에 은행에 가기로 했어. 기억해 줘.",
            "아니, 열 시로 바꿨어.",
            "내가 내일 어디에 몇 시에 간다고 했지?",
        ]
    ):
        r = ask(d, g, q, True)
        print(q, r["generation"]["text"], flush=True)
        save(f"live-text-{i}.json", r)
