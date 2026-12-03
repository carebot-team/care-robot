# 이동 결과. 토픽 /navigation/result
# 보내는 쪽: care_navigation, 받는 쪽: care_emotion

# 도착
string SUCCEEDED="succeeded"
# 길을 못 찾음, 막힘
string FAILED="failed"
# STOP이나 새 명령으로 취소됨
string CANCELED="canceled"

std_msgs/Header header
uint32 action_id                # 어떤 RobotAction의 결과인지
string result                   # 위 값 중 하나
string message                  # 실패 이유 등 사람이 읽을 설명 (없으면 비움)
