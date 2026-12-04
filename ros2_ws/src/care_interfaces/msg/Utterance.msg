# 사람이 한 말 (음성 인식 결과). 토픽 /interaction/heard (말이 끝날 때마다 보냄)
# 보내는 쪽: care_interaction, 받는 쪽: care_emotion (칭찬·인사 등에 감정 반응)

std_msgs/Header header
string person_id                # 말한 사람. 모르면 "unknown"
string text                     # 인식된 문장
