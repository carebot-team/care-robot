"""낙상 안부("괜찮으세요?") 뒤 대답 해석. ROS 없이 시험할 수 있다.

반환: "ok"(괜찮음) | "help"(도움 필요) | None(판단 못 함 → 계속 기다림, 시간이 지나면 무응답)
안전 쪽으로 판단한다: 도움 표현이 하나라도 있으면 help, 부정("안 아파")이 붙은 경우만 ok.
"""

import re

NOT_HURT = re.compile(r"안\s*아파|안\s*다쳤|안\s*다쳐|아프지\s*않|다치지\s*않|안\s*어지러")
HELP = re.compile(
    r"도와|살려|아파|아프|다쳤|다쳐|못\s*일어|일어날\s*수가?\s*없|안\s*일어나|어지러|숨|피\s*나|"
    r"119|구급|병원|신고|부러|움직일\s*수가?\s*없|안\s*움직"
)
OK = re.compile(r"괜찮|괜찬|문제\s*없|멀쩡|일어났|일어날\s*수\s*있")
NOT_OK = re.compile(r"안\s*괜찮|괜찮지\s*않|괜찮지\s*못|안\s*괜찬")
YES_ONLY = re.compile(r"^\s*(네|예|응|어|그래|그럼)\s*[.!?~요]*\s*$")


def classify(text):
    if not text or not text.strip():
        return None
    if NOT_OK.search(text):
        return "help"
    if NOT_HURT.search(text):
        rest = NOT_HURT.sub("", text)
        return "help" if HELP.search(rest) else "ok"
    if HELP.search(text):
        return "help"
    if OK.search(text) or YES_ONLY.match(text):
        return "ok"
    return None
