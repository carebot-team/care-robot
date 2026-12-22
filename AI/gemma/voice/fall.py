"""Local speech response only. No sensor state, alerts or robot commands."""

import re

# Keep the urgent response in sync with AI/orin/robot_runtime.py (FALL_HELP_REPLY).
# Importing that runtime would also pull hardware dependencies into the PC client.
HELP_REPLY = (
    "가까운 분에게 지금 바로 도움을 요청하고 119에 전화해 주세요. "
    "직접 전화하기 어려우시면 가까운 분께 대신 전화해 달라고 해 주세요."
)
CHECK = "괜찮으세요? 다치거나 아픈 곳이 있나요?"
HURT_REPLY = "가까운 분에게 도움을 요청해 주세요."
FALL = re.compile(r"넘어졌|넘어져|미끄러졌|미끄러져|자빠졌|낙상(?:했|이야|이에요|당|후|으로|$)")
UNABLE = re.compile(
    r"못(?:일어나|일어서|움직)|(?:일어날|일어설|움직일)수가?없|"
    r"(?:일어나|일어서|움직이)(?:지를?|질)못|일어날수가?안돼"
)
CANNOT_BREATHE = re.compile(r"숨(?:을|이)?(?:못쉬|안쉬)")
HELP = re.compile(r"살려|119|도움이?필요해|안괜찮|괜찮지않")
REQUEST = re.compile(r"도와(?:줘|주|달|요)")
HURT = re.compile(r"아파|아프|다쳤|다쳐|어지러|피가?나(?:요|고|서|$)")
NOT_HURT = re.compile(r"안(?:아파|다쳤|다쳐|어지러)|(?:아프|다치|어지럽)지않")
RECOVERED = re.compile(r"(?:이제는?|지금은?)괜찮(?:아|아요|습니다)?$")
OTHER = re.compile(
    r"안(?:넘어졌|미끄러졌)|넘어지지않|(?:넘어졌|미끄러졌)(?:다면|으면|을때|을경우)|"
    r"못일어나면|(?:영상|사진|영화|드라마)(?:속|에서)|(?:라고|라는)말|번역|"
    r"넘어졌다는|넘어졌을까|낙상후(?:대처|예방)|"
    r"(?:컵|물병|의자|화분|로봇)(?:이|가|은|는)넘어"
)


class FallResponse:
    """Use only the next active utterance as a possible check-in reply."""

    def __init__(self):
        self.pending = False

    def handle(self, question, exchange):
        pending, self.pending = self.pending, False
        text = re.sub(r"[\s,.!?。！？]+", "", question)
        if not text:
            return False
        # A correction or a second, unrelated request is not a check-in answer.
        if OTHER.search(text):
            return False
        fall = FALL.search(text)
        if not fall and not pending:
            return False
        # A resolved past event must not trigger a new emergency announcement.
        if RECOVERED.search(text) and not HELP.search(text):
            return False
        asks_help = REQUEST.search(text) if fall else re.fullmatch(
            r"(?:네|저|저좀|좀|빨리|제발|지금|여기)*도와(?:줘요?|주세요|주실래요|요)", text
        )
        if UNABLE.search(text) or CANNOT_BREATHE.search(text) or HELP.search(text) or asks_help:
            reply = HELP_REPLY
        elif HURT.search(NOT_HURT.sub("", text)):
            reply = HURT_REPLY
        elif pending and re.fullmatch(r"(?:네|응)?괜찮(?:아|아요|습니다)?", text):
            reply = "다행이에요. 불편한 곳이 생기면 바로 말씀해 주세요."
        elif fall and not re.search(r"어제|작년|예전에|지난주", text):
            reply = CHECK
        else:
            return False
        playback = exchange(op="say", text=reply)
        if playback.get("error") or playback.get("exit") != 0:
            raise RuntimeError("Orin fall response playback failed")
        # Only a new fall report can open a follow-up, never an unrelated turn.
        self.pending = bool(fall) and reply in (CHECK, HURT_REPLY)
        return True
