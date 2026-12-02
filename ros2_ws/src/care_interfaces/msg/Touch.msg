# 로봇 몸에 닿은 터치. 토픽 /hardware/touch (터치가 끝났을 때 한 번 보냄)
# 보내는 쪽: care_hardware (ESP32 화면 터치, Nucleo MPR121), 받는 쪽: care_emotion

# 머리 (ESP32 화면)
string HEAD="head"
# 몸통 앞면 커버 (MPR121 + 동박 테이프)
string BODY="body"

# 톡 치기
string TAP="tap"
# 쓰다듬기
string STROKE="stroke"
# 손 대고 있기
string HOLD="hold"

std_msgs/Header header          # stamp: 터치가 시작된 시각
string part                     # HEAD 또는 BODY
string gesture                  # TAP, STROKE, HOLD. 구분 기준(시간·움직임)은 부품 도착 후 확정
float32 duration                # 닿아 있던 시간 (초)
