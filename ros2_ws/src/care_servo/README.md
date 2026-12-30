# care_servo: 목·팔 서보 (STS3215, Jetson Orin Nano, C++17)

- `servo_node`: `/robot/expression`의 몸짓과 시선을 받아 서보 6개를 움직이고 `/joint_states`를 보내는 ROS 2 노드
- `servo_test`: ROS 없이 서보를 하나씩 확인하는 명령줄 프로그램

둘 다 아직 실제 서보와 Jetson에서 돌려 보지 않았다. `servo_test`로 먼저 확인하고 노드를 켠다.

## 빌드 (Jetson에서)

```bash
sudo apt install -y build-essential cmake
cmake -S . -B build && cmake --build build -j       # servo_test만 (ROS 환경을 불러오지 않은 터미널에서)
cd ~/care-robot/ros2_ws && colcon build --packages-up-to care_servo     # 노드까지
```

## 처음 한 번

```bash
sudo usermod -aG dialout $USER      # 포트 권한. 로그아웃했다가 다시 로그인
ls -l /dev/serial/by-id/            # 어댑터를 꽂기 전후로 비교해 이름 찾기
```

어댑터의 점퍼는 B(USB)로 두고 USB를 Jetson에 꽂는다. 12V를 켜야 서보가 찾아진다.

## servo_test 실행 순서

```bash
P=/dev/serial/by-id/<어댑터 이름>   # 화면 보드도 ttyACM*라서 번호로 적으면 헷갈릴 수 있다
./build/servo_test $P scan                       # 1. 서보 찾기
./build/servo_test $P status                     # 2. 주소 16과 48이 15%인지 보기
./build/servo_test $P save-limit 15              # 3. 아니면 저장하고 12V를 껐다 켠 뒤 다시 status
./build/servo_test $P move 20                    # 4. 움직이기
./build/servo_test $P move 80 --speed 80         # 5. 막대로 막고 막힘 감지 시험
./build/servo_test $P stall --csv stall.csv      # 6. 혼을 고정하고 막힘 전류 재기 (4초)
```

**명령을 치면 확인 창 없이 바로 움직인다.** 주변에 손이 없는지, 전원 스위치에 손이 닿는지 먼저 본다.
전체 명령은 `./build/servo_test --help`.

## 속도가 어디서 막히는지 재기

부하 없이, 토크 제한은 15% 그대로 두고 명령 속도만 바꾼다. 도착 줄의 "실제 최고 속도"를 비교한다.

```bash
./build/servo_test $P move 40 --speed 20
./build/servo_test $P move 40 --speed 40
./build/servo_test $P move 40 --speed 120
```

`--limit 60`까지 올릴 수 있다. 여러 대를 함께 움직이면 합이 60%를 넘지 않아야 한다.

40과 120의 실제 속도가 비슷하면 명령 속도가 아니라 토크 제한이 막는 것이다.

## servo_node 켜기

1. 관절을 0° 자세로 두고 `servo_test`의 `status`로 각도를 읽어 `config/servo.yaml`의 `servo_zero_deg`에 적는다. 안 적으면 시작하지 않는다.
2. 관절마다 + 방향이 `src/motion.cpp`의 `JOINTS` 설명과 같은지 보고 `servo_signs`를 정한다.
3. 하나씩 시험하려면 나머지 관절의 `servo_ids`를 0으로 둔다.

```bash
ros2 run care_servo servo_node --ros-args --params-file config/servo.yaml -p port:=$P
ros2 topic pub --once --qos-durability transient_local /robot/expression care_interfaces/msg/Expression \
  "{face: happy, gesture: flap, gaze: hold}"
```

감정에 맞는 몸짓은 보내는 쪽(`care_emotion` 등)이 고른다. 이 노드는 `gesture`와 `gaze`만 따른다.

`care_hardware`의 `servo_node`(Python, 가짜 서보)와는 **하나만 켠다.** 이미 켜져 있으면 이 노드는 시작하지 않는다. Python 쪽을 나중에 켜는 것은 막지 못한다.
`servo_test`와 노드는 포트를 혼자 쓰게 잠그므로 동시에 서보를 움직일 수 없다.

몸짓 각도와 관절 범위는 `care_hardware/care_hardware/servo_motion.py`를 옮긴 것이다. 한쪽을 바꾸면 `src/motion.cpp`도 같이 바꾼다.
다른 점은 하나다. 토크나 `max_speeds_deg`가 모자라는 구간은 각도를 지키고 천천히 한다.

### 토크 나누기

움직이는 관절에만 속도에 필요한 만큼 토크 제한을 주고, 멈춘 관절은 5%로 낮춘다. 한 줄에 달린 서보의 합은 항상 `line_limit`(60%) 이하라서 몇 대가 함께 막혀도 줄 전류는 약 1.9A다.
2.7A × 비율 × 1.15로 계산한 값이고 아직 재지 않았다. 막힘 전류를 멀티미터로 재서 작게 나오면 `config/servo.yaml`의 `line_limit`를 올린다.

최고 속도는 관절마다 `max_speeds_deg`로 정한다. 지금은 목 70도/초(토크 최대 40%), 어깨 105도/초(최대 60%)다.

| 몸짓 (목 70, 어깨 105도/초) | 원래 | H5 4대, H3 2대 배선 |
|---|---|---|
| nod, flap, droop | 1.2, 2.1, 1.5초 | 그대로 |
| shake | 1.5초 | 1.8초. 원래는 목을 100도/초로 움직인다 |
| wave | 2.2초 | 2.7초. 오른팔 두 축이 H3의 60%를 나눠 쓴다 |

쳐다보기와 몸짓이 겹치면 토크를 더 나누므로 이보다 느리거나 각도가 줄 수 있다.

## 멈추기

- Ctrl+C, `kill`, SSH 끊김은 토크를 끄고 끝낸다. Ctrl+Z는 무시한다.
- USB가 빠지거나 `kill -9`로 끝나면 토크를 끌 수 없다. **바로 12V를 끈다.**

`servo_node`는 막힘, 통신 끊김, 과열, 전압 이상이면 토크를 끄고 1로 끝난다. 스스로 다시 시작하지 않는다.

`servo_test` 종료 코드: 0 정상, 1 문제로 멈춤, 2 막힘 감지 또는 잘못된 인수, 130 사용자가 멈춤

## 파일

| 파일 | 내용 |
|---|---|
| `src/servo.hpp`, `servo.cpp` | 통신, 토크 제한, 막힘 감지. 안전 값은 `servo.hpp` 맨 위 |
| `src/serial_port.cpp` | 리눅스 시리얼 포트 |
| `src/commands.cpp`, `main.cpp` | `servo_test`의 명령 |
| `src/motion.cpp` | 몸짓, 시선, 관절 범위 |
| `src/torque_share.cpp` | 움직이는 관절에 토크를 몰아주고 줄마다 합을 지키기 |
| `src/arm_servos.cpp` | 서보 여러 개를 함께 움직이기, 설정 확인 |
| `src/servo_node.cpp` | ROS 2 노드 |
