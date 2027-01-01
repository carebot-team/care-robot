# care_hardware

서보와 화면을 실제로 움직이는 패키지입니다. 다른 노드는 토픽으로 요청만 합니다 ([architecture.md](../../../docs/architecture.md) 4.1 설계 원칙 6).

| 실행 파일 | 하는 일 |
|---|---|
| `servo_node` | `/robot/expression`의 몸짓·시선을 받아 목·팔 서보 6개를 움직이고 `/joint_states`를 보냄. 지금은 가짜 서보 (`use_mock:=true`) |
| `gazebo_led` | Gazebo에서 worried 표정을 노란 LED로 보여 줌 |
| `serial_bridge` | ESP32 화면·Nucleo 바디와 USB 시리얼로 연결. 표정 명령을 보내고 터치·몸 사건을 토픽으로 올림 ([serial_bridge.md](serial_bridge.md)) |
| `fake_mcu`, `serial_loop_check` | 보드 없이 시리얼 브리지를 시험하는 가짜 MCU와 한 바퀴 시험 ([serial_bridge.md](serial_bridge.md)) |

## servo_node

```bash
ros2 run care_hardware servo_node                      # 가짜 서보 (기본)
ros2 run care_hardware servo_node --ros-args -p use_mock:=false -p port:=/dev/ttyUSB0   # 실제 서보 (부품 도착 후 구현)
```

| 받는 토픽 | 쓰는 값 |
|---|---|
| `/robot/expression` (`Expression`, transient_local) | `gesture`: none, nod, shake, wave, flap, droop / `gaze`: follow, search, hold / `target_person_id` |
| `/perception/people` (`PersonArray`) | 쳐다보기(follow)일 때 사람 위치. `target_person_id`가 있으면 그 사람만 보고, 안 보이면 지금 방향을 유지. 비었으면 가장 가까운 사람 |
| `/robot/neck_target` (`sensor_msgs/JointState`) | 정책 노드가 정한 목 각도(rad). 시선이 hold, search일 때 따르고, 0.5초 끊기면 원래대로 움직임 |

| 보내는 토픽 | 내용 |
|---|---|
| `/joint_states` (`sensor_msgs/JointState`, 30Hz) | 관절 6개 각도(rad)·속도. URDF가 생기면 RViz에서 목·팔이 움직이는 것을 볼 수 있음 |

가짜 서보는 모터 대신 각도만 계산해서, 움직이는 동안 1초마다 로그에 찍습니다. 속도 제한(기본 120°/s)도 실제처럼 적용합니다.

```
[servo_node]: 표현 받음: 몸짓 droop, 시선 hold
[servo_node]: 멈춤 (도): neck_pan +0, neck_tilt +15, left_arm_pitch -20, left_arm_roll +0, right_arm_pitch -20, right_arm_roll +0
```

### 관절 이름 (제안, URDF와 맞출 것)

| 이름 | 축 | + 방향 | 범위 [가정] |
|---|---|---|---|
| `neck_pan_joint` | 고개 좌우 | 로봇 왼쪽 | ±60° |
| `neck_tilt_joint` | 고개 끄덕임 | 아래로 숙임 (cad `nod`와 같음) | 위 20° ~ 아래 30° (06 머리 프레임) |
| `left_arm_pitch_joint`, `right_arm_pitch_joint` | 어깨 1축, 팔 앞뒤 | 앞으로 듦 | −30° ~ 90° |
| `left_arm_roll_joint`, `right_arm_roll_joint` | 어깨 2축, 팔 옆으로 벌림 | 바깥으로 | 0° ~ 60° |

범위와 몸짓 각도는 `care_hardware/servo_motion.py` 위쪽 숫자만 고칩니다. 실물 조립 후 다시 잽니다.

### 몸짓과 시선이 겹칠 때

- 목: 시선이 정한 방향에 몸짓(끄덕, 도리도리)의 차이값을 더합니다. 끄덕이면서도 사람을 계속 쳐다봅니다.
- 팔: 몸짓이 그대로 정합니다. 몸짓이 없으면 0°(내림).
- `droop`(처짐)은 끝난 뒤에도 자세를 유지하고, 다음 몸짓(`none` 포함)이 오면 풀립니다. 나머지는 끝나면 제자리로 돌아옵니다.
- 모르는 몸짓·시선 이름은 경고만 하고 무시합니다 (지금 자세 유지).

### 시험

```bash
cd ros2_ws/src/care_hardware && python3 -m pytest test   # ROS 없이 움직임 계산만
```

### 부품 도착 후 할 일

- `RealServos`: Waveshare 버스 서보 어댑터(USB 시리얼)로 STS3215 6개 제어. 서보 ID, 0° 위치 보정, 토크 켜기·끄기
- 범위·몸짓 각도를 실물에서 확인
