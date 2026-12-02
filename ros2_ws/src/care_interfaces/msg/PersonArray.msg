# 지금 카메라에 보이는 사람 전부. 토픽 /perception/people
# 아무도 없으면 people을 빈 목록으로 보낸다 (안 보내면 "인식 노드가 멈춤"으로 본다)

std_msgs/Header header          # stamp: 촬영 시각, frame_id: 카메라 좌표 기준
Person[] people
