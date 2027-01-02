"""Local speech response only. No sensor state, alerts or robot commands."""

import re

# Keep the urgent response in sync with AI/orin/robot_runtime.py (FALL_HELP_REPLY).
# Importing that runtime would also pull hardware dependencies into the PC client.
HELP_REPLY = (
    "지금 바로 119에 전화해 주세요. 억지로 일어나지 마시고, "
    "곁에 누가 계시면 대신 전화해 달라고 하세요."
)
CHECK = "괜찮으세요? 다치거나 아픈 곳이 있나요?"
HURT_REPLY = "억지로 일어나지 마세요. 많이 아프시면 119에 전화하시고, 곁에 누가 계시면 도와 달라고 하세요."
FALL = re.compile(
    r"(?:넘어|미끄러)(?:졌|져|지셨|지셔)|자빠졌|낙상(?:했|하셨|이야|이에요|당|후|으로|$)"
)
UNABLE = re.compile(
    r"못(?:일어나|일어서|움직)|(?:일어날|일어설|움직일)수가?없|"
    r"(?:일어나|일어서|움직이)(?:지를?|질)못|일어날수가?안돼"
)
CANNOT_BREATHE = re.compile(r"숨(?:을|이)?(?:못쉬|안쉬)(?!면|는다면|어지면|는경우)")
# Outside a fall check-in, require a distress call rather than a number or
# a generic request for help.
RESCUE = re.compile(
    r"(?:제발|빨리|저를?|사람|나를?|좀|여기|지금|누가)*"
    r"살려(?:줘요?|주세요|주십시오|주실래요|요)?(?:제발|빨리|무서워요?)?"
)
CALL_119 = re.compile(
    r"(?<!\d)119(?:에|로|좀|를|빨리|지금)*(?:불러|(?:전화|신고|연락)(?:좀)?(?:부탁)?해|부탁해)"
    r"(?:줘요?|주세요|주십시오|주실래요|요)?(?:제발|빨리|무서워요?)?$"
)
HELP = re.compile(r"도움이?필요해|안괜찮|괜찮지않")
REQUEST = re.compile(r"도와(?:줘|주|달|요)")
HURT = re.compile(r"아파|아프|다쳤|다쳐|어지러|피가?나(?:요|고|서|$)")
NOT_HURT = re.compile(r"안(?:아파|다쳤|다쳐|어지러)|(?:아프|다치|어지럽)지않")
RECOVERED = re.compile(r"(?:이제는?|지금은?)괜찮(?:아|아요|습니다)?$")
REASSURED = re.compile(
    r"(?:네|응|아니요?|아뇨)?(?:괜찮(?:아|아요|습니다)?|안아파요?|안다쳤(?:어|어요|습니다)?|"
    r"안어지러워요?|(?:아프|다치|어지럽)지않(?:아|아요|습니다))"
)
OTHER = re.compile(
    r"(?:넘어|미끄러)(?:졌|지셨)(?:다면|으면|을때|을경우)|"
    r"못일어나면|(?:영상|사진|영화|드라마)(?:속|에서)|(?:라고|라는)말|번역|"
    r"넘어졌다는|넘어졌을까|낙상후(?:대처|예방)|"
    r"(?:컵|물병|의자|화분|로봇)(?:이|가|은|는)넘어"
)
NEGATED_FALL = re.compile(r"안(?:넘어|미끄러)(?:졌|지셨|져|지셔)|(?:넘어|미끄러)지지않")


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
        fall = FALL.search(NEGATED_FALL.sub("", text))
        urgent = CANNOT_BREATHE.search(text) or CALL_119.search(text) or RESCUE.fullmatch(text)
        if not fall and not pending and not urgent:
            return False
        # A resolved past event must not trigger a new emergency announcement.
        if RECOVERED.search(text) and not RECOVERED.fullmatch(text) and not HELP.search(text):
            return False
        asks_help = REQUEST.search(text) if fall else re.fullmatch(
            r"(?:네|저|좀|빨리|제발|지금|여기)*도와(?:줘요?|주세요|주실래요|요)", text
        )
        if urgent or UNABLE.search(text) or HELP.search(text) or asks_help or (fall and "살려" in text):
            reply = HELP_REPLY
        elif HURT.search(NOT_HURT.sub("", text)):
            reply = HURT_REPLY
        elif pending and (REASSURED.fullmatch(text) or RECOVERED.fullmatch(text)):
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
