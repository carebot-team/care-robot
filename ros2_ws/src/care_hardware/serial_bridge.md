# MCU 시리얼 브리지

`docs/serial_protocol.md` (v0.1) 명령표의 Orin 쪽 구현이다. 펌웨어는 이 문서가 아니라 명령표를 따른다.

| 파일 | 하는 일 |
|---|---|
| `care_hardware/serial_protocol.py` | 프레임 묶기·풀기, CRC-8, 명령 번호와 데이터 형식, 표정 번호표. ROS 없이 쓴다 |
| `care_hardware/mcu_link.py` | MCU 하나와의 연결: DTR·RTS 끄고 열기, HELLO, 하트비트 500ms, ACK 100ms·같은 SEQ로 2번 재전송, STATUS 3초 감시, 1초마다 다시 열기, 재부팅 감지 뒤 상태 다시 보내기 |
| `care_hardware/touch_gesture.py` | 터치 프레임 → 톡·쓰다듬기·손 대기 판정 (명령표 3.3장 초안대로 Orin에서 판정) |
| `care_hardware/battery_monitor.py` | 배터리 전압 → 부족한지 판정. ROS 없이 쓴다 |
| `care_hardware/serial_bridge.py` | ROS 노드 `serial_bridge` |
| `care_hardware/fake_mcu.py` | 가짜 ESP32·Nucleo. 가상 시리얼 포트(pty)를 만든다. Linux 전용 |
| `care_hardware/serial_loop_check.py` | 가짜 MCU + 브리지로 한 바퀴 시험 |

## 토픽

| 방향 | 토픽 | 시리얼 |
|---|---|---|
| 구독 | `/robot/expression` (`face`만) | `SET_EXPRESSION` → ESP32 |
| 구독 | `/battery_state` (터틀봇, `voltage`만) | `SET_BATTERY_LOW` → ESP32 |
| 발행 | `/hardware/touch` | `HEAD_TOUCH`(part=head), `BODY_TOUCH`(part=body) 판정 결과 |
| 발행 | `/hardware/body` | `BODY_EVENT` |

`IMU_SAMPLE` → `/hardware/imu_raw`, `STATUS` → `/diagnostics`는 아직 안 만들었다 (명령표 7장 합의 대상). `STATUS`의 `error_flags`가 바뀌면 경고 로그만 남긴다.

## 실행

```bash
ros2 run care_hardware serial_bridge --ros-args \
  -p face_port:=/dev/mobi_face -p body_port:=/dev/mobi_body
```

| 파라미터 | 기본값 | 뜻 |
|---|---|---|
| `face_port`, `body_port` | `/dev/mobi_face`, `/dev/mobi_body` | 포트 경로. pyserial URL도 된다 |
| `enable_face`, `enable_body` | `true` | 한쪽 보드만 있을 때 끈다 |
| `baud` | 115200 | |
| `imu_stream_hz` | 0 | `SET_IMU_STREAM` 값 (0=끔, 최대 50) |
| `tap_max_s` | 1.2 | 이보다 짧게 닿았다 떼면 톡. `hold_s`보다 작게 하면 그 사이 길이의 터치는 무시된다 |
| `hold_s` | 1.2 | 쓰다듬기 없이 이만큼 닿아 있으면 손 대기 |
| `stroke_min_electrodes` | 3 | 몸통: 서로 다른 전극을 이만큼 지나가면 쓰다듬기 |
| `stroke_min_px` | 120 | 머리: 손가락이 이만큼 움직이면 쓰다듬기 |
| `body_release_timeout_s`, `head_release_timeout_s` | 0.5, 0.3 | 프레임이 이만큼 안 오면 뗀 것으로 봄 (명령표 3.3장) |

| `battery_topic` | `/battery_state` | 바퀴 배터리 전압 토픽 |
| `battery_low_v` | 11.0 | 이보다 낮은 전압이 `battery_hold_s` 동안 이어지면 부족. OpenCR 펌웨어의 경고 기준과 같다 |
| `battery_ok_v` | 11.3 | 이 이상이 `battery_hold_s` 동안 이어지면 부족을 푼다 |
| `battery_hold_s` | 10 | |

배터리 기준값은 실제 로봇에서 아직 확인하지 않았다. 전압이 10초 동안 안 오거나 7V 이하(USB로만 켬)면 알림을 끈다. 서보와 허브 배터리, 오린 보조배터리는 아직 보지 않는다.

터치 기준값은 부품이 오면 맞춘다. 한 번 닿은 동안 판정은 한 번만 낸다.

## Orin 포트 설정 (처음 한 번)

기본 상태에서는 Orin 계정이 시리얼 포트를 열 수 없다. `udev/99-mobi-serial.rules`를 설치하면 관리자 권한 없이 열 수 있고, 꽂는 순서와 상관없이 `/dev/mobi_face`로 잡힌다.

```bash
sudo install -m 644 ros2_ws/src/care_hardware/udev/99-mobi-serial.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=tty
ls -l /dev/mobi_face
```

- 계정이 `plugdev` 그룹에 있어야 한다 (`id`로 확인).
- 규칙은 지금 쓰는 화면 보드의 시리얼 번호에 맞춰져 있다. 보드를 바꾸면 `udevadm info -a -n /dev/ttyACM0 | grep serial`로 새 번호를 찾아 고친다.
- `/dev/mobi_body` 규칙은 Nucleo를 연결할 때 추가한다.
- 되돌리려면 `/etc/udev/rules.d/99-mobi-serial.rules`를 지운다.

Orin에서는 DTR·RTS를 끄고 열어도 포트를 열 때마다 화면 보드가 한 번 재부팅된다 (4번 열어 4번, 2026-12-30). 브리지가 약 0.6초 뒤 다시 연결하고 마지막 표정을 다시 보낸다.

## 보드 없이 시험

```bash
# 단위 시험 (코덱 예시 프레임, 연결 관리, 터치 판정)
cd ros2_ws/src/care_hardware && python3 -m pytest -q test

# 한 바퀴 시험: 가짜 ESP32·Nucleo + 브리지 + 감정 노드 대신 답하는 스크립트
ros2 run care_hardware serial_loop_check      # -v: 자식 프로세스 출력도 보기
```

한 바퀴 시험은 `ROS_DOMAIN_ID=77`, localhost 안에서만 통신하므로 돌고 있는 로봇 노드와 섞이지 않는다.
확인하는 것: 연결·HELLO, 표정 전달, 몸통 쓰다듬기 → love 표정, 톡, 손 대기, 머리 쓰다듬기·톡, 들어 올림 → surprised,
ACK 유실 뒤 재전송, 깨진 바이트, MCU 재부팅, ESP32 케이블 뽑힘·다시 꽂힘, Nucleo 응답 멈춤, 바퀴 배터리 부족·회복, 브리지 멈춤 → ESP32 sleepy → 복구.

가짜 MCU만 따로 띄워 손으로 시험할 수도 있다. 표준 입력에 `stroke`, `tap`, `hold`, `lift`, `htap`, `hstroke`, `garbage`, `reboot`, `drop-ack 1`, `mute 4` 등을 친다.

```bash
ros2 run care_hardware fake_mcu --device body --link /tmp/mobi/body
ros2 run care_hardware fake_mcu --device face --link /tmp/mobi/face
ros2 run care_hardware serial_bridge --ros-args -p face_port:=/tmp/mobi/face -p body_port:=/tmp/mobi/body
```

펌웨어 담당은 가짜 MCU(`fake_mcu.py`)를 MCU 쪽 동작의 비교 기준으로 쓸 수 있다.
