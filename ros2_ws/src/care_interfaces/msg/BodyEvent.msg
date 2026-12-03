# 로봇 몸 자체의 움직임 감지 (MPU-6050). 토픽 /hardware/body (일이 생겼을 때만 보냄)
# 보내는 쪽: care_hardware, 받는 쪽: care_emotion
# 종류와 판단 기준은 부품 도착 후 확정

# 들어 올려짐
string LIFTED="lifted"
# 다시 내려놓아짐
string PUT_DOWN="put_down"
# 많이 기울어짐 (넘어질 위험)
string TILTED="tilted"

std_msgs/Header header
string kind                     # LIFTED, PUT_DOWN, TILTED
