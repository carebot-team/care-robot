# 사람 한 명의 인식 결과. 혼자 보내지 않고 PersonArray 안에 담아 보낸다.
# 보내는 쪽: care_perception

string UNKNOWN_ID="unknown"

string person_id                # 얼굴로 알아본 사람 ID (대화 기억의 user_id와 같은 값). 모르면 UNKNOWN_ID
float32 id_confidence           # 0~1. 누구인지 얼마나 확실한지
geometry_msgs/Point position    # 사람 위치 (m). 기준 좌표는 PersonArray의 header.frame_id
string face_emotion             # 사람의 표정: happy, sad, angry, surprised, neutral, unknown
float32 valence                 # 표정 점수 -1(부정) ~ +1(긍정). 계산 못 했으면 0
string action                   # 사람의 동작: smile, cover_face, hug, clap, none, other
