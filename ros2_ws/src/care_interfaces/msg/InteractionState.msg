# 대화 상태. 토픽 /interaction/state (바뀔 때만 보냄)
# 보내는 쪽: care_interaction, 받는 쪽: care_emotion (대화 중엔 순찰하지 않기, 표정 고르기)

# 대화 안 함
string IDLE="idle"
# 사람 말 듣는 중
string LISTENING="listening"
# 대답 만드는 중 (LLM)
string THINKING="thinking"
# 말하는 중 (TTS)
string SPEAKING="speaking"

std_msgs/Header header
string state                    # 위 값 중 하나
string person_id                # 대화 상대. 없으면 "unknown"
uint32 action_id                # 낙상 확인 요청 번호. 일반 대화는 0
