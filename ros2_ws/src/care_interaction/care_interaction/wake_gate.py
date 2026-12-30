"""호출어 "모비야": 부르기 전에 들은 말은 버리고, 부른 뒤에는 이어서 듣는다.

호출어 규칙은 AI/gemma/voice/wake.py(Gemma 음성 모드)와 같다. 한쪽을 바꾸면 같이 바꾼다.
"""

import re
import time

# 발음이 흘러 "모비아", "무비야"처럼 받아써도 부른 것으로 본다
CALL = re.compile(
    r"^(?:(?:야|어|음|저기|안녕|헤이)[\s,，.。!?！？…~:]+)?"
    r"(?:(?:[모무보]\s*[비삐피]\s*[야아여](?=$|[\s,，.。!?！？…~:])|모비(?=[,，.。!?！？…~:]*$))[\s,，.。!?！？…~:]*)+"
)
HELP = re.compile(r"도와\s*(?:줘|줄|주세요|주시|주십|달라)")   # robot_runtime.EMERGENCY에 없는 도움 요청
TALK_S = 15.0   # 마지막 말이 끝난 뒤 이 시간 동안은 부르지 않아도 듣는다


class WakeGate:
    def __init__(self, enabled=True, clock=time.monotonic):
        self.enabled = enabled
        self.clock = clock
        self.open_until = float("-inf")
        self.open = not enabled      # 이번 듣기에서 호출 없이도 받는지
        self.fall_reply = False
        self.called = False          # 이번 듣기에서 "모비야"만 들었는지
        self.help = False            # 이번 듣기에서 도움 요청이나 응급 표현을 들었는지

    def touch(self):
        """로봇이나 사람의 말이 끝남. 지금부터 TALK_S 동안 대화를 이어 간다."""
        self.open_until = self.clock() + TALK_S

    def begin(self, fall_reply=False):
        """듣기 시작. 듣는 도중에 시간이 지나도 이미 시작한 말은 받도록 여기서 정한다."""
        self.fall_reply = fall_reply
        self.open = not self.enabled or fall_reply or self.clock() < self.open_until
        self.called = self.help = False

    def only_follows(self, text, urgent=False):
        """부르지도 도움을 청하지도 않았는데 대화 중이라서 받는 말인지. 낙상 대답은 아니다."""
        return (self.open and not self.fall_reply and not urgent
                and not CALL.match(text) and not HELP.search(text))

    def accept(self, text, urgent=False):
        """받아쓴 말에서 대답할 말만 돌려준다. 부르지 않은 말이면 ''."""
        self.help = bool(urgent or HELP.search(text))
        if not self.enabled:
            return text
        call = CALL.match(text)
        said = text[call.end():].strip() if call else text
        if self.fall_reply:
            return said or text
        if call and not said:
            self.called = True
        elif not (call or self.open or urgent or HELP.search(said)):
            return ""
        self.touch()
        return said
