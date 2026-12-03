# 쓰러짐 감지. 토픽 /perception/fall (일이 생겼을 때만 보냄)
# 보내는 쪽: care_perception, 받는 쪽: care_emotion

# 쓰러진 것 같음 (확인 중)
string SUSPECT="suspect"
# 쓰러짐 확정 (누운 채 일정 시간 지남)
string CONFIRMED="confirmed"

std_msgs/Header header          # stamp: 감지 시각, frame_id: position의 좌표 기준
string level                    # SUSPECT 또는 CONFIRMED
string person_id                # 누가 쓰러졌는지. 모르면 "unknown"
geometry_msgs/Point position    # 쓰러진 위치 (m)
float32 confidence              # 0~1
