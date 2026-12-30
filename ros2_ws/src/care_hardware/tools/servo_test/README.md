# 서보 시험 C++ 버전 (STS3215, Jetson Orin Nano)

ROS 없이 서보를 하나씩 확인하는 C++17 명령줄 프로그램이다. 외부 라이브러리는 쓰지 않는다. 이 C++ 버전은 아직 실제 서보와 Jetson에서 돌려 보지 않았다.

## 빌드 (Jetson에서)

```bash
sudo apt install -y build-essential cmake
cmake -S . -B build && cmake --build build -j
```

## 처음 한 번

```bash
sudo usermod -aG dialout $USER      # 포트 권한. 로그아웃했다가 다시 로그인
ls -l /dev/serial/by-id/            # 어댑터를 꽂기 전후로 비교해 이름 찾기
```

어댑터의 점퍼는 B(USB)로 두고 USB를 Jetson에 꽂는다. 12V를 켜야 서보가 찾아진다.

## 실행 순서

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

40과 120의 실제 속도가 비슷하면 명령 속도가 아니라 토크 제한이 막는 것이다.

## 멈추기

- Ctrl+C, `kill`, SSH 끊김은 토크를 끄고 끝낸다. Ctrl+Z는 무시한다.
- USB가 빠지거나 `kill -9`로 끝나면 토크를 끌 수 없다. **바로 12V를 끈다.**

종료 코드: 0 정상, 1 문제로 멈춤, 2 막힘 감지 또는 잘못된 인수, 130 사용자가 멈춤

## 파일

| 파일 | 내용 |
|---|---|
| `src/servo.hpp`, `servo.cpp` | 통신, 토크 제한, 막힘 감지. 안전 값은 `servo.hpp` 맨 위 |
| `src/serial_port.cpp` | 리눅스 시리얼 포트 |
| `src/commands.cpp`, `main.cpp` | 명령과 종료 신호 처리 |
