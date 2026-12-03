# 모비(로봇)의 현재 감정. 토픽 /emotion/state
# 사람의 표정이 아니라 로봇의 기분이다 (사람 표정은 Person.face_emotion)
# 보내는 쪽: care_emotion, 받는 쪽: care_interaction (말투), 대시보드 등
# 바뀔 때 보내고, 바뀌지 않아도 1초마다 한 번 보낸다

std_msgs/Header header
string mood                     # 처음 값: neutral, happy, sulky(시무룩), worried(걱정). 목록은 감정 엔진 담당이 확정
float32 intensity               # 0~1. 감정의 세기
string person_id                # 지금 상대하는 사람. 없으면 "unknown"
float32 intimacy                # 0~1. 그 사람과의 친밀도
