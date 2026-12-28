"""낙상 안부("괜찮으세요?") 뒤 대답 해석. ROS 없이 시험할 수 있다.

반환: "ok"(괜찮음) | "help"(도움 필요) | "urgent"(119 안내) | None(판단 못 함 → 계속 기다림)
안전 쪽으로 판단한다: 도움 표현이 하나라도 있으면 help나 urgent, 부정("안 아파")이 붙은 경우만 ok.
"""

import re

NOT_HURT = re.compile(
    r"안\s*아파|안\s*다쳤|안\s*다쳐|아프지\s*않|다치지\s*않|안\s*어지러|"
    r"(다친|아픈)\s*(데|곳)\s*(가|이|은|는|도)?\s*없"
)
URGENT = re.compile(
    r"못\s*일어|일어(?:날|설)\s*수(?:가)?\s*없|일어(?:나|서)지\s*못|"
    r"심하게\s*다쳤|크게\s*다쳤|부러|119|구급|살려|"
    r"움직일\s*수(?:가)?\s*없|한쪽이\s*(마비|안\s*움직)|"
    r"(팔|다리)에?\s*힘이\s*(안|빠)|말이\s*(잘\s*)?안\s*나와|"
    r"숨(을|이)?\s*(못\s*쉬|안\s*쉬)|피가\s*(안\s*멈|많이)|"
    r"쓰러졌|쓰러져|정신을\s*잃|의식이\s*없|기절"
)
HELP = re.compile(
    r"도와|살려|아파|아프|다쳤|다쳐|못\s*일어|일어날\s*수가?\s*없|안\s*일어나|어지러|숨|피\s*나|"
    r"119|구급|병원|신고|부러|움직일\s*수가?\s*없|안\s*움직|"
    r"가슴.{0,6}(답답|조여|조이|쥐어|뻐근)|피가\s*나|응급"
)
OK = re.compile(r"괜찮|괜찬|문제\s*없|멀쩡|일어났|일어날\s*수\s*있")
NOT_OK = re.compile(r"안\s*괜찮|괜찮지\s*않|괜찮지\s*못|안\s*괜찬")


def classify(text):
    if not text or not text.strip():
        return None
    rest = NOT_HURT.sub("", text)
    if URGENT.search(rest):
        return "urgent"
    if NOT_OK.search(rest) or HELP.search(rest):
        return "help"
    if NOT_HURT.search(text) or OK.search(rest):
        return "ok"
    return None
