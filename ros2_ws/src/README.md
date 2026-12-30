# ROS 2 패키지

이 폴더에는 아래 패키지가 있습니다. 책임과 연결 토픽은 [docs/architecture.md](../../docs/architecture.md)를 따릅니다.

| 패키지 | 책임 |
|---|---|
| `care_bringup` | launch 파일과 파라미터. 실기/Gazebo 전환, 표준 SLAM·Nav2 실행 설정 |
| `care_interfaces` | 공용 메시지·액션 정의. 바꿀 때는 팀 합의 후 |
| `care_perception` | D435 입력, 사람 식별(누구인지), 낙상 감지 |
| `care_emotion` | 감정·친밀도 상태, 다음 행동 결정 |
| `care_navigation` | 이동. Nav2를 사용하며 `/cmd_vel`은 직접 보내지 않음 |
| `care_interaction` | 음성 입출력, LLM 호출 (외부 PC), STT 호출 (지금은 외부 PC, 최종 위치는 미정), 대화 기억, 대시보드 |
| `care_hardware` | MCU(ESP32-S3, Nucleo) 시리얼 연결, 서보·화면 출력 (서보와 화면은 이 패키지만 움직임) |

## 패키지 만드는 방법

담당자가 WSL(Ubuntu 24.04, ROS 2 Jazzy)에서 이 폴더로 이동해 만듭니다. 같은 이름의 폴더가 이미 있으면 `ros2 pkg create`가 중단되므로, 폴더를 미리 만들지 않습니다.

```bash
cd ros2_ws/src
ros2 pkg create care_perception --build-type ament_python   # Python
ros2 pkg create care_hardware --build-type ament_cmake      # C++
```

`care_interfaces`는 메시지·액션 정의용 `ament_cmake` 패키지로 이미 만들어 두었습니다. 메시지는 `care_interfaces/msg/`, 액션은 `care_interfaces/action/`에 있고, 토픽·액션 약속은 [architecture.md 4장](../../docs/architecture.md#4-모듈-간-연결-토픽-약속-v1)을 따릅니다.

```bash
cd ros2_ws
colcon build --packages-select care_interfaces
source install/setup.bash
ros2 interface show care_interfaces/msg/Touch   # 메시지 양식 확인
ros2 interface show care_interfaces/action/RegisterFace   # 액션 양식 확인
```
