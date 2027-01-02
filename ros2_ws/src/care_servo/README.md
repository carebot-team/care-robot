# care_servo: 목·팔 서보 (STS3215, Jetson Orin Nano, C++17)

- `servo_node`: `/robot/expression`의 몸짓과 시선, `/robot/neck_target`의 목 각도를 받아 서보 6개를 움직이고 `/joint_states`를 보내는 ROS 2 노드
- `emotion_test`: ROS 없이 감정마다 실제 모터를 움직여 보는 프로그램
- `servo_test`: ROS 없이 서보를 하나씩 확인하는 명령줄 프로그램

모두 아직 실제 서보와 Jetson에서 돌려 보지 않았다. `servo_test`로 먼저 확인하고 `emotion_test`, 노드 순서로 켠다.

감정별 토크와 바꾸는 곳은 바로 아래 [토크와 동작 바꾸기](#토크와-동작-바꾸기)에 있다. 설정은 모두 `config` 폴더에 있고, 빌드한 소스 폴더의 것을 읽는다.

## 토크와 동작 바꾸기

**감정별 토크는 [`config/motions.yaml`](config/motions.yaml)에서 바꾼다.** 감정 이름을 찾아 `tune` 줄의 `torque`를 고치고, 저장한 뒤 프로그램을 다시 켠다. 다시 빌드하지 않는다.

```yaml
happy:      # 감정 이름. 아래는 토크 제한(%), 빠르기(%), 각도(%), 횟수, 끝난 자세로 있을지
  tune: {torque: 60, speed: 100, size: 100, repeat: 4, hold: false}
```

바꾼 뒤에는 이렇게 확인한다. `$P`는 서보 포트 이름이다. 빌드와 자세한 사용법은 아래 [빌드](#빌드-jetson에서)와 [emotion_test](#emotion_test-감정별로-움직여-보기)에 있다.

```bash
./build/emotion_test list                # 지금 값 보기 (움직이지 않음)
./build/emotion_test happy --port $P     # 실제로 움직여 보기
```

### 지금 감정별 토크

60%가 기준이다. 빨라야 하는 동작은 높게, 느려도 되는 동작은 낮게 잡았다. 빠르기와 각도는 모두 100%다.

| 감정 | 이름 | 토크 제한 | 동작 | 반복 | 걸리는 시간 |
|---|---|---|---|---|---|
| 신남 | `excited` | **70%** | 고개를 10° 들고 양팔을 20°까지 빠르게 파닥 | 8 | 3.5초 |
| 놀람 | `surprised` | **70%** | 양팔을 30° 번쩍, 고개 뒤로 10°, 잠깐 멈춤 | 1 | 1.7초 |
| 공포 | `fear` | **70%** | 양팔을 앞으로 60° 들어 가리고 고개 숙여 떨기 | 6 | 3.2초 |
| 행복 | `happy` | **60%** | 양팔을 25°까지 파닥 | 4 | 3.1초 |
| 화남 | `angry` | **60%** | 좌우 12°로 짧은 도리도리, 팔을 뒤로 20° | 2 | 3.3초 |
| 윙크 | `wink` | **60%** | 고개 오른쪽 12°, 오른팔 30° 까딱 | 1 | 1.4초 |
| 장난 | `playful` | **60%** | 오른팔을 앞으로 45° 들고 흔들기 | 3 | 3.5초 |
| 까불기 | `silly` | **60%** | 양팔을 25°까지 번갈아 파닥, 고개 좌우 10° | 2 | 3.2초 |
| 사랑 | `love` | **50%** | 양팔을 앞으로 40° 모아 안고 고개 좌우 8° | 1 | 4.5초 |
| 일하는 중 | `working_hard` | **50%** | 양팔을 번갈아 앞뒤로 15~30° | 4 | 4.2초 |
| 울음 | `cry` | **45%** | 고개 20° 숙이고 어깨 들썩 | 4 | 3.8초 |
| 걱정 | `worried` | **45%** | 고개 8° 숙이고 좌우 3°로 떨기 | 2 | 4.1초 |
| 멋짐 | `cool` | **45%** | 턱 8° 들고 오른팔을 35° 천천히 들어 멈춤 | 1 | 3.2초 |
| 혼란 | `confused` | **45%** | 좌우 12°로 번갈아 보고 멈춤 | 1 | 2.6초 |
| 슬픔 | `sad` | **40%** | 고개 20° 숙이고 팔을 뒤로 15°, 천천히 | 1 | 1.8초 |
| 졸림 | `sleepy` | **40%** | 고개를 20° 천천히 떨궜다 퍼뜩 들기 | 2 | 5.9초 |
| 능글 | `smirk` | **40%** | 고개를 옆으로 20° 천천히 | 1 | 3.0초 |
| 평소 | `neutral` | | 움직이지 않음 | | |

- 기본 몸짓: `wave`(오른팔 흔들기) 60%, `flap`(양팔 파닥) 60%, `nod`(끄덕끄덕) 45%, `shake`(도리도리) 45%, `droop`(축 처지기) 40%
- 토크 제한은 그 동작에서 **움직이는 관절이 쓸 수 있는 최대 힘**이다. 멈춘 관절은 5%만 쓰고, 처지거나 밀리면 15%로 버틴다.
- 이 표는 손으로 옮긴 것이다. `motions.yaml`을 고치면 표도 고치고, 다르면 `motions.yaml`이 맞다.
- 공포는 얼굴 화면 신호(`Expression.face`)에 없다. `emotion_test fear`나 `gesture`에 `fear`를 보낼 때만 움직이고, 지금 저장소에서 `fear`를 보내는 곳은 없다.

### 무엇을 어디서 바꾸나

| 바꾸고 싶은 것 | 파일 | 숫자 | 지금 값 |
|---|---|---|---|
| 감정 하나의 토크 | `motions.yaml` | 그 감정의 `torque` (15~80) | 위 표 |
| 감정 하나의 빠르기 | `motions.yaml` | `speed` (10~300) | 100 |
| 감정 하나의 각도 | `motions.yaml` | `size` (5~200) | 100 |
| 감정 하나의 횟수 | `motions.yaml` | `repeat` (1~50) | 위 표 |
| 동작 모양 | `motions.yaml` | `start`, `loop`, `end` 줄. 쓰는 법은 파일 맨 위 | |
| 한 줄(H5, H3)의 토크 합 | `tuning.yaml` | `line_limit` (30~100) | 60 |
| 멈춘 관절의 토크 | `tuning.yaml` | `hold_limit` (1~10) | 5 |
| 관절의 최고 속도 | `tuning.yaml` | `joints`의 `speed` (120까지) | 어깨 앞뒤 120, 어깨 옆 105, 도리도리 70, 끄덕끄덕 60 |
| 쳐다보기와 제자리로 돌아올 때의 토크 | `tuning.yaml` | `joints`의 `torque` (80까지) | 어깨 60, 목 45 |
| 어떤 감정에 어떤 동작을 할지 | `tuning.yaml` | `emotions` | 감정마다 같은 이름의 동작 |
| 서보 번호, 0° 보정값, 방향 | `servo.yaml` | `id`, `zero`, `sign` | `zero`는 아직 안 정함 |

범위를 벗어난 값이나 잘못 적은 이름이 있으면 이유를 알리고 시작하지 않는다.

### 바꿀 때 헷갈리기 쉬운 것

- **`torque`만 올려도 빨라지지 않는다.** 빠르기는 `speed`로 바꾸고, 서보가 따라오지 못할 때 `torque`를 올린다.
- **적은 토크를 다 못 쓸 때가 있다.** 한 줄의 합이 `line_limit`를 넘으면 움직이는 관절끼리 나눠 쓴다. 서보 네 개가 달린 H5(왼쪽 어깨, 목)는 쉬는 세 개가 15%를 쓰므로 한 관절이 45%까지고, 두 개가 달린 H3(오른쪽 어깨)는 55%까지다. 60~70%로 적은 감정도 여기까지만 쓴다.
- **`line_limit`를 올리면 막혔을 때 전류가 커진다.** 지금 60은 계산값 1.9A로, 26AWG 기준으로 잡은 2A 안이다. 75로 올리면 2.3A로 2A를 넘으니, 막힘 전류를 재 본 뒤에 올린다. 자세한 것은 [배선과 토크](#배선과-토크)에 있다.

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
./build/emotion_test list                # 감정과 동작, 지금 토크 보기 (움직이지 않음)
./build/emotion_test happy --port $P     # 감정 하나
./build/emotion_test all --port $P       # 차례로 모두
# 0° 보정 전, 서보 한 대(ID 1)를 오른쪽 어깨로 삼아 시험. 지금 자세가 0°가 된다
./build/emotion_test happy --port $P --joint right_arm_roll --id 1 --here
```

**명령을 치면 바로 움직인다.** 관절마다 움직인 범위, 최고 속도, 서보 내부 전류를 찍는다. 연결되지 않은 서보는 빼고 한다.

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

### 월드모델의 목 각도 (`/robot/neck_target`)

정책 노드가 정한 목 각도를 `sensor_msgs/JointState`로 받는다. 이름은 `neck_pan_joint`, `neck_tilt_joint`이고 단위는 rad, 왼쪽과 아래가 +다. 둘 다 있어야 쓴다.

- 시선이 `hold`, `search`일 때만 따른다. `follow`는 지금처럼 사람을 직접 쳐다본다.
- 0.5초 끊기면 원래대로 움직인다. `hold`는 마지막으로 받은 각도에 머물고, `search`는 보던 방향에서 다시 훑는다.
- 목을 쓰는 몸짓(nod, shake 등)을 하는 동안과 끝난 뒤 0.5초는 그 관절의 시선을 바꾸지 않는다. 고개를 숙인 채 있는 sad, droop 등은 다음 표현이 올 때까지 끄덕임은 그대로 두고 좌우만 따른다. 받은 각도에는 몸짓으로 움직인 만큼이 들어 있어, 그대로 쓰면 몸짓이 지워지거나 두 번 더해진다.
- 막혀서 쉬는 동안 온 각도는 버린다.

```bash
ros2 topic pub -r 10 /robot/neck_target sensor_msgs/msg/JointState "{name: [neck_pan_joint, neck_tilt_joint], position: [0.3, 0.0]}"
```

`care_hardware`의 `servo_node`(Python, 가짜 서보)와는 **하나만 켠다.** 이미 켜져 있으면 이 노드는 시작하지 않는다. Python 쪽을 나중에 켜는 것은 막지 못한다.
세 프로그램은 포트를 혼자 쓰게 잠그므로 동시에 서보를 움직일 수 없다.

관절 범위와 시선 계산은 `care_hardware/care_hardware/servo_motion.py`를 옮긴 것이다. 한쪽을 바꾸면 `src/motion.cpp`도 같이 바꾼다.
nod, shake, wave, flap, droop의 각도와 시간도 그 파일과 같게 두었다. 다른 점은 다섯 가지다.

- 토크나 속도가 모자라는 구간은 각도를 지키고 천천히 한다.
- 켜자마자 온 몸짓은 처음 자세를 잡은 뒤에 시작한다.
- `none`이 오면 하던 몸짓을 그만두고 60도/초로 0°로 돌아온다.
- 사람이 밀거나 막힌 관절은 아래 [멈추기](#멈추기)처럼 다룬다.
- `/robot/neck_target`을 받는다.

## 배선과 토크

```text
어댑터 H5 ─ 왼쪽 어깨 2개 ─ 목 2개      (전류를 많이 쓰는 어깨가 앞)
어댑터 H3 ─ 오른쪽 어깨 2개
```

순서를 바꿔도 서보 번호는 그대로라 코드는 같다. 어깨가 앞이면 어깨와 목 사이 선에는 목 전류만 흐른다. 어댑터에서 첫 서보까지의 선에는 여전히 네 개의 전류가 모두 흐른다.

움직이는 관절에는 동작의 `torque`만큼, 멈춘 관절에는 5%만 준다. 한 줄의 합이 `line_limit`를 넘으면 움직이는 관절끼리 나눠 쓴다. 네 개가 달린 H5에서는 쉬는 세 개가 15%를 쓰므로, 60이면 한 관절이 45%까지 쓴다. 토크를 70으로 적은 동작도 H5에서는 45%까지다. 그래서 몇 대가 함께 막혀도 줄 전류는 아래를 넘지 않는다.

| `line_limit` | 줄이 막혔을 때 전류 (2.7A × 합 × 1.15로 계산, 미실측) | wave 시간 (원래 2.2초) |
|---|---|---|
| 60 (지금) | 1.9A | 2.7초 |
| 75 | 2.3A. 26AWG 기준으로 잡은 2A를 넘는다 | 2.4초 |

shake는 목을 70도/초로 정해서 1.5초가 1.8초로 늘어난다. 나머지 동작은 두 값 모두 적은 시간 그대로다. 부하 없이 잰 속도로 계산한 것이라, 머리와 팔을 달면 더 느릴 수 있다.
쳐다보기와 몸짓이 겹치면 토크를 더 나누므로 이보다 느리거나 각도가 줄 수 있다.

## 멈추기

- Ctrl+C, `kill`, SSH 끊김은 토크를 끄고 끝낸다. Ctrl+Z는 무시한다.
- USB가 빠지거나 `kill -9`로 끝나면 토크를 끌 수 없다. **바로 12V를 끈다.**

`servo_node`는 통신 끊김, 과열, 전압 이상, 서보 오류이면 토크를 끄고 1로 끝난다. 스스로 다시 시작하지 않는다.

막힘은 **움직이는 중인 관절**만 본다. 자세를 잡고 0.5초가 지나 쉬는 관절은 사람이 밀거나 잡아도 15%로만 버티고, 놓으면 30도/초를 목표로 돌아온 뒤 1초 후 다시 `hold_limit`(5%)로 내려간다.
멀리 밀려 있던 관절에 새 동작이 와도 목표 근처에 닿기 전까지는 30도/초로 천천히 따라간다.
움직이는 중 막히면 그 동작을 버리고 현재 자세에서 힘을 `hold_limit`(5%)로 낮춘 뒤 3초 쉬고 다음 명령을 받는다. 쉬고 나면 막히기 전에 보던 쪽(`follow`, `search`, 월드모델의 목 각도를 따르던 `hold`)을 다시 보고, 쉬는 동안 온 명령이 있으면 마지막 것의 시선을 따른다. 이때 몸짓은 하지 않고 0°로 돌아온다.
쉰 뒤 10초 안에 또 막히면(다른 관절이라도) 같은 막힘으로 보고 6초, 12초로 더 쉰다. 같은 막힘이 5번을 넘어 계속 풀리지 않거나(약 1분), 따로 막힌 것이 1분 안에 3번이면 토크를 끄고 1로 끝난다. (`emotion_test`는 한 번만 막혀도 바로 끝난다.)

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
