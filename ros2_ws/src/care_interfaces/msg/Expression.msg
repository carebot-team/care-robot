# 표정·몸짓·시선 명령. 토픽 /robot/expression (바뀔 때만 보냄)
# 보내는 쪽: care_emotion, 받는 쪽: care_hardware (화면과 서보를 실제로 움직임)
# 감정을 어떤 표정·몸짓으로 보여줄지는 care_emotion이 정하고, care_hardware는 그대로 실행만 한다

# /perception/people의 사람을 쳐다봄
string GAZE_FOLLOW="follow"
# 고개를 돌려 사람을 찾음 (쓰러진 사람 찾기)
string GAZE_SEARCH="search"
# 지금 방향 유지
string GAZE_HOLD="hold"

std_msgs/Header header
string face                     # 화면 표정 이름. firmware/esp32_face/face/face_ui.h의 FACE_EXPR_ 뒤 이름을 소문자로
                                # 예: neutral, happy, worried, sad, surprised, sleepy, love, excited, confused
string gesture                  # 몸짓 이름: none, nod(끄덕), shake(도리도리), wave(손 흔들기), flap(팔 파닥), droop(팔 처짐)
                                # 목록은 감정 엔진 담당이 확정, 실제 서보 각도는 부품 도착 후 care_hardware에서 정함
string gaze                     # GAZE_FOLLOW, GAZE_SEARCH, GAZE_HOLD
string target_person_id         # GAZE_FOLLOW일 때 쳐다볼 사람. 비우면 가장 가까운 사람
