"""사람별 최근 대화. 얼굴을 잠깐 놓쳐도 같은 사람이면 이어 간다. ROS 없이 시험할 수 있다.

프로그램을 끄면 사라진다. 가족 이름, 약, 방문처럼 오래 남길 것은 AI/orin/memory_store.py가 따로 저장한다.
"""

import time

KEEP_TURNS = 200    # 사람마다 남겨 둘 문답 수. 그중 얼마를 Gemma에 보낼지는 robot_runtime.slm_line이 정한다
JOIN_S = 120.0      # 마지막 말 뒤 이 시간 안에 얼굴을 놓치거나 알아보면 같은 사람의 대화로 잇는다
UNIDENTIFIED = "__unidentified__"


class TalkMemory:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.histories = {}
        self.last_key = None
        self.last_at = float("-inf")

    def _same_person(self, people, left_at):
        """마지막 말 뒤로 한 사람만 계속 보였는지. 여럿이거나 자리를 비웠으면 이름 모를 사람이 누구인지 알 수 없다."""
        return people == 1 and left_at < self.last_at and self.clock() - self.last_at <= JOIN_S

    def session(self, user_id, people, left_at):
        """(대화 이름, 대화 기록). people: 보이는 사람 수, left_at: 마지막으로 아무도 안 보이게 된 시각"""
        same = self._same_person(people, left_at)
        if user_id is None:
            if same and self.last_key:
                return self.last_key, self.histories.setdefault(self.last_key, [])
            self.histories.pop(UNIDENTIFIED, None)        # 앞에 있던 모르는 사람의 이야기를 넘기지 않는다
            return UNIDENTIFIED, self.histories.setdefault(UNIDENTIFIED, [])
        history = self.histories.setdefault(user_id, [])
        if same and self.last_key == UNIDENTIFIED:        # 말하는 도중에 얼굴을 알아봄
            history += self.histories.pop(UNIDENTIFIED, [])
        return user_id, history

    def keep(self, key, history):
        self.histories[key] = history[-KEEP_TURNS * 2:]
        self.last_key, self.last_at = key, self.clock()
