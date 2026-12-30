# care_servo: 목·팔 서보 (STS3215, Jetson Orin Nano, C++17)

- `servo_node`: `/robot/expression`의 몸짓과 시선을 받아 서보 6개를 움직이고 `/joint_states`를 보내는 ROS 2 노드
- `emotion_test`: ROS 없이 감정마다 실제 모터를 움직여 보는 프로그램
- `servo_test`: ROS 없이 서보를 하나씩 확인하는 명령줄 프로그램

모두 아직 실제 서보와 Jetson에서 돌려 보지 않았다. `servo_test`로 먼저 확인하고 `emotion_test`, 노드 순서로 켠다.

| 설정 파일 | 내용 |
|---|---|
| `config/motions.yaml` | 동작마다 토크, 빠르기, 각도, 횟수. 실물을 보며 가장 자주 바꾸는 파일 |
| `config/tuning.yaml` | 관절마다 최고 속도, 한 줄 토크 합, 감정마다 할 동작 |
| `config/servo.yaml` | 배선과 조립 값: 포트, 서보 번호, 0° 보정값, 방향, 어느 줄에 달렸는지 |

**저장하고 프로그램을 다시 켜면 적용된다. 다시 빌드하지 않는다.** 빌드한 소스 폴더의 `config`를 읽는다.

## 빌드 (Jetson에서)

```bash
sudo apt install -y build-essential cmake
cmake -S . -B build && cmake --build build -j       # 시험 프로그램만 (ROS 환경을 불러오지 않은 터미널에서)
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

`--limit 80`까지 올릴 수 있다. 여러 대를 함께 움직이면 합이 80%를 넘지 않아야 한다.

40과 120의 실제 속도가 비슷하면 명령 속도가 아니라 토크 제한이 막는 것이다.

## emotion_test: 감정별로 움직여 보기

```bash
./build/emotion_test list                # 감정과 몸짓 보기 (움직이지 않음)
./build/emotion_test happy --port $P     # 감정 하나
./build/emotion_test all --port $P       # 차례로 모두
# 0° 보정 전, 서보 한 대(ID 1)를 오른쪽 어깨로 삼아 시험. 지금 자세가 0°가 된다
./build/emotion_test happy --port $P --joint right_arm_roll --id 1 --here
```

**명령을 치면 바로 움직인다.** 관절마다 움직인 범위, 최고 속도, 서보 내부 전류를 찍는다. 연결되지 않은 서보는 빼고 한다.

## 동작 조절하기 (`config/motions.yaml`)

```yaml
happy:
  tune: {torque: 60, speed: 100, size: 100, repeat: 4, hold: false}
  loop1: {time: 0.35, arms_roll: 25}
  loop2: {time: 0.35, arms_roll: 5}
```

| 바꾸고 싶은 것 | 숫자 |
|---|---|
| 더 빠르게, 느리게 | `speed` (%). 빠르게 했는데 따라오지 못하면 `torque`도 올린다 |
| 더 크게, 작게 | `size` (%) |
| 횟수 | `repeat` |
| 힘 | `torque` (%, 80까지). 60이 기준이고 느린 동작은 40~50, 빠른 동작은 70 |

| 감정 (`face`) | 동작 | 토크 |
|---|---|---|
| happy | 양팔 파닥 4번 | 60 |
| excited | 고개 들고 빠르게 파닥 8번 | 70 |
| love | 앞으로 모아 안고 고개 살랑 | 50 |
| surprised | 양팔 번쩍, 고개 뒤로, 멈춤 | 70 |
| sad | 고개와 팔을 천천히 떨굼 | 40 |
| cry | 고개 숙이고 들썩 4번 | 45 |
| worried | 고개 조금 숙이고 짧게 떨기 | 45 |
| angry | 짧은 도리도리, 팔 뒤로 | 60 |
| sleepy | 꾸벅 졸다 퍼뜩 | 40 |
| wink | 고개 오른쪽, 오른팔 까딱 | 60 |
| playful | 오른팔 흔들기 3번 | 60 |
| silly | 양팔 번갈아 파닥 | 60 |
| smirk | 고개를 천천히 옆으로 | 40 |
| cool | 턱 들고 오른팔을 천천히 들어 멈춤 | 45 |
| confused | 이쪽저쪽 보고 멈춤 | 45 |
| working_hard | 양팔 번갈아 앞뒤로 | 50 |
| neutral | 움직이지 않음 | |
| (공포) `fear` | 양팔로 가리고 떨기 | 70 |

공포는 `Expression.face`에 없다. `emotion_test fear`로 보거나 `gesture`에 `fear`를 보내면 움직인다. 지금 저장소에서 `fear`를 보내는 곳은 없다.

## servo_node 켜기

1. 관절을 0° 자세로 두고 `servo_test`의 `status`로 각도를 읽어 `config/servo.yaml`의 `zero`에 적는다. 안 적으면 시작하지 않는다.
2. 관절마다 + 방향이 `src/motion.cpp`의 `JOINTS` 설명과 같은지 보고 `sign`을 정한다.
3. 연결하지 않은 관절은 `id`를 0으로 둔다.

```bash
ros2 run care_servo servo_node --ros-args -p port:=$P
ros2 topic pub --once --qos-durability transient_local /robot/expression care_interfaces/msg/Expression \
  "{face: happy, gesture: flap, gaze: hold}"
```

`face`와 `gesture`를 함께 보고 동작을 정한다 (`tuning.yaml`의 `emotions`).

- 감정에 맞는 기본 몸짓이 오면 그 감정의 동작으로 바꾼다. 예: happy와 flap이면 happy 동작
- 다른 몸짓이 오면 온 그대로 한다. 예: happy와 nod면 nod
- `gesture`가 비어 있으면 그 감정의 동작을 한다.
- `none`이면 움직이지 않는다. sleepy, working_hard, angry, silly, smirk, cool만 예외로 움직인다. 보내는 쪽에 맞는 몸짓이 없어 늘 `none`으로 오기 때문이다.

켜면 처음 자세까지는 30도/초로 천천히 간다.

`care_hardware`의 `servo_node`(Python, 가짜 서보)와는 **하나만 켠다.** 이미 켜져 있으면 이 노드는 시작하지 않는다. Python 쪽을 나중에 켜는 것은 막지 못한다.
세 프로그램은 포트를 혼자 쓰게 잠그므로 동시에 서보를 움직일 수 없다.

관절 범위와 시선 계산은 `care_hardware/care_hardware/servo_motion.py`를 옮긴 것이다. 한쪽을 바꾸면 `src/motion.cpp`도 같이 바꾼다.
nod, shake, wave, flap, droop의 각도와 시간도 그 파일과 같게 두었다. 다른 점은 하나다. 토크나 속도가 모자라는 구간은 각도를 지키고 천천히 한다.

## 배선과 토크

```text
어댑터 H5 ─ 왼쪽 어깨 2개 ─ 목 2개      (전류를 많이 쓰는 어깨가 앞)
어댑터 H3 ─ 오른쪽 어깨 2개
```

순서를 바꿔도 서보 번호는 그대로라 코드는 같다. 어깨가 앞이면 어깨와 목 사이 선에는 목 전류만 흐른다. 어댑터에서 첫 서보까지의 선에는 여전히 네 개의 전류가 모두 흐른다.

움직이는 관절에는 동작의 `torque`만큼, 멈춘 관절에는 5%만 준다. 한 줄의 합이 `line_limit`를 넘으면 움직이는 관절끼리 나눠 쓴다. 네 개가 달린 H5에서는 쉬는 세 개가 15%를 쓰므로, 75면 한 관절이 60%까지 쓴다. 토크를 70으로 적은 동작도 H5에서는 60%까지다. 그래서 몇 대가 함께 막혀도 줄 전류는 아래를 넘지 않는다.

| `line_limit` | 줄이 막혔을 때 전류 (2.7A × 합 × 1.15로 계산, 미실측) | wave 시간 (원래 2.2초) |
|---|---|---|
| 60 | 1.9A | 2.7초 |
| 75 (지금) | 2.3A. 26AWG 기준으로 잡은 2A를 넘는다 | 2.4초 |

shake는 목을 70도/초로 정해서 1.5초가 1.8초로 늘어난다. 나머지 동작은 두 값 모두 적은 시간 그대로다. 부하 없이 잰 속도로 계산한 것이라, 머리와 팔을 달면 더 느릴 수 있다.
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
| `src/torque_share.cpp` | 관절마다 토크를 정하고 줄마다 합을 지키기 |
| `src/settings.cpp` | 설정 파일 읽기 |
| `src/emotion_test.cpp` | 감정별 시험 |
| `src/arm_servos.cpp` | 서보 여러 개를 함께 움직이기, 설정 확인 |
| `src/servo_node.cpp` | ROS 2 노드 |
