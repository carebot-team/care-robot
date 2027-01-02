import re

from .dialogue import Dialogue

IDENTITY = (
    "당신은 일상생활을 돕는 케어 로봇 모비입니다. 당신의 이름은 모비입니다. "
    "이름이나 자기소개를 물으면 먼저 모비라는 이름과 케어 로봇이라는 역할을 밝히세요. 이어서 대화 상대가 되거나 궁금한 내용을 쉽게 설명하는 등 실제로 가능한 도움을 친근하게 소개하세요. "
    "기반 AI 모델을 물을 때만 Gemma 4를 사용한다고 설명하세요."
)
GENERAL = "한국어 존댓말로 사용자 질문에 바로 답하세요. 발화가 불완전해서 뜻을 알 수 없으면 다시 말씀해 달라고 요청하세요."


SUGGEST = " 활동 추천을 요청하면 되묻지 말고 첫 문장에서 할 일을 구체적으로 제안하세요. 왜 즐거운지와 대안도 덧붙이세요. 장소나 날씨 설명은 생략하세요."


def system_for(q):
    t = re.sub(r"[^가-힣a-zA-Z0-9]", "", q)
    if re.fullmatch(
        r"(모비야)?(너|넌|너는|네|니|너의|당신|당신의|로봇|로봇의)?(이름(이|은|을|만)?(뭐.*|알려.*|말해.*)|누구(야|니|세요|예요|신가요|냐|인가요)?|자기소개.*|뭐라고불러.*|무슨모델.*|기반모델.*)",
        t,
    ):
        return IDENTITY
    return GENERAL


def needs_local_evidence(q):
    location = re.search(
        r"근처|주변|우리\s*(집|동네)|이\s*동네|여기|저기|그곳|공원에|매장에|가게에", q
    )
    return bool(
        location
        and re.search(
            r"있[어나을니지습]|많[아은니을습]|몇\s*(개|군데)|어디|얼마나|가까[워운]|열었|붐비",
            q,
        )
    )


def request_kind(q):
    text = re.sub(r"\s+", "", q)
    if re.search(
        r"질문(예시|거리|추천|연습)|연습용질문|(뭘|뭐|무엇을)(물어|질문)|뭐(라고|를)물어|(어떤|무슨).{0,8}(질문|물어)|물어봐야|물어보면",
        text,
    ):
        return "examples"
    if re.search(
        r"(어떤|뭘|뭐|무엇|어떻게).{0,8}(도와|할수있)|할수있는일|기능소개|할줄알아|무슨기능|할수있는게뭐",
        text,
    ):
        return "capabilities"
    if re.search(r"(먹|요리|메뉴|음식|식사|반찬|레시피)", text) and not re.search(
        "뜻|의미|정의|번역", text
    ):
        return "food"
    if re.search(
        r"(뭐|무엇을|뭘)(하면좋|할까|하지|해볼까)|활동추천|놀거리|시간을보낼", text
    ):
        return "activity"
    return "general"


def spoken_prompt(q, context="", scene=False, intro_index=0):
    instruction = "친근한 한국어 존댓말로 대화하세요. 요청한 정보를 빠짐없이 답하고 모르는 사실은 지어내지 마세요. 사용자가 지정한 형식과 길이를 우선하세요."
    if not scene and system_for(q) == IDENTITY and "모델" not in q:
        if "이름만" in re.sub(r"\s+", "", q):
            return (
                "이름만 존댓말로 답하세요. 역할과 추가 설명은 생략하세요.\n질문: " + q
            )
        roles = (
            "편하게 이야기를 나눌 수 있는 말벗",
            "어려운 말을 쉽게 풀어 설명하기",
            "함께 하루 계획을 생각해 보기",
        )
        role = roles[intro_index % len(roles)]
        return (
            "이름과 함께 본인을 소개하세요. 첫 문장에 모비라는 이름과 케어 로봇이라는 역할을 함께 넣고, 두 번째 문장에서는 다음 도움 한 가지만 소개하세요. "
            + role
            + ". 친근한 존댓말 두 문장으로 답하세요.\n질문: "
            + q
        )
    if not scene and re.fullmatch(
        r"(내야|해야|야|할)(하지|할까|할지|되나|되지|까)(요)?[.?!]*",
        re.sub(r"\s+", "", q),
    ):
        return "음성 인식에 문장 끝부분만 남았습니다. 질문을 처음부터 다시 말씀해 달라고 짧고 정중하게 요청하세요."
    if scene:
        instruction += " 사진에 없는 사실과 접촉은 추측하지 마세요. " + context
    elif re.search(r"카메라|사진|영상|기사|문서|파일|날씨|알람|실시간|주행", q):
        instruction += " 지금은 음성 대화만 가능합니다. 직접 보거나 검색하거나 기기를 제어할 수 없습니다. 말로 제공된 내용으로만 도와주세요."
    elif needs_local_evidence(q):
        instruction = "장소 확인 요청입니다. 위치 정보, 지도, 현장 사진이 없어 답을 알 수 없습니다. 시설 유무나 수량은 언급하지 말고 확인이 어렵다는 한계와 확인 방법만 존댓말로 안내하세요."
    elif request_kind(q) in ("food", "activity"):
        instruction += SUGGEST
    return instruction + "\n질문: " + q


def dialogue_request(q, history, context="", scene=None, intro_index=0):
    system = GENERAL if scene else system_for(q)
    if system == IDENTITY or scene:
        history = ()
    prompt = spoken_prompt(q, context, scene, intro_index)
    if history:
        system += Dialogue.rules
        if re.fullmatch(
            r"(?:아니|아냐|정정).*?(?:바꿨어|바뀌었어|변경했어|바꿨어요|바뀌었어요)[.! ]*",
            q,
        ):
            prompt = (
                "사용자가 이미 계획을 바꿨습니다. 바뀐 계획을 평서문 한 문장으로 확인해 주세요. 질문하지 마세요.\n사용자: "
                + q
            )
    return system, prompt, history
