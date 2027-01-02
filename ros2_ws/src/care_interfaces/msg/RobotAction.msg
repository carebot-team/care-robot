# 감정 엔진이 정한 다음 행동. 토픽 /emotion/action (정할 때만 보냄)
# 보내는 쪽: care_emotion
# 받는 쪽: care_navigation (APPROACH, PATROL, STOP), care_interaction (GREET, CHECK_ON, FALL_*)
# 각자 자기가 맡은 type만 처리하고 나머지는 무시한다

# 먼저 말 걸기 (기억한 이야기 꺼내기 포함)
string GREET="greet"
# 괜찮은지 묻기 (쓰러짐 확인 후)
string CHECK_ON="check_on"
# 사람에게 다가가기
string APPROACH="approach"
# 순찰하기
string PATROL="patrol"
# 이동 멈추기
string STOP="stop"
# 낙상 안부 결과. action_id는 CHECK_ON과 같은 번호
string FALL_OK="fall_ok"
string FALL_HELP="fall_help"
string FALL_URGENT="fall_urgent"
string FALL_NO_RESPONSE="fall_no_response"

std_msgs/Header header
uint32 action_id                # 행동 번호. 결과(/navigation/result)와 짝을 맞출 때 쓴다
string type                     # 위 값 중 하나
string target_person_id         # 대상 사람. 없으면 "unknown"
geometry_msgs/PointStamped target_point # APPROACH 목적지 (사람이 있는 점). 어느 좌표 기준이든 frame_id만 맞게 넣으면
                                        # care_navigation이 지도 기준으로 바꾸고, 사람 앞 멈출 위치와 바라볼 방향을 계산한다
