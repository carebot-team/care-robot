# 모비 (Mobi) — 저장소 구조

> 상태: 초안 v0.3 (2026-11-30) · 팀 합의 전
> 하드웨어·전원 설계는 [Notion 시스템 구성 (확정본)](https://app.notion.com/p/41588052fe5d81ad92b8ead11e941313)이 원본이다. 이 문서는 저장소 구조와 모듈 간 약속만 정한다.

## 1. 목적

4명이 한 저장소에서 git 병합 충돌 없이 나눠 작업할 수 있도록 폴더 구조, 모듈 책임, 협업 규칙을 정한다.

## 2. 시스템 개요

| 구성 | 역할 |
|---|---|
| Jetson Orin Nano 8GB (JetPack 7.2.1, Ubuntu 24.04) | 중심 기기. 인식, SLAM·Nav2, 감정 엔진, 대화 기억, 서보 제어 |
| TurtleBot3 Waffle Pi (11/25 Burger에서 변경) | 이동 베이스. 라즈베리파이는 표준 `turtlebot3_bringup`만 실행 |
| 외부 PC | LLM 실행 (11/25 확정, Wi-Fi). STT는 Orin 로컬과 비교 중 |
| ESP32-S3 화면, Nucleo-F411RE | MCU. 얼굴 표정·머리 터치 / 몸통 터치·기울기 감지. Orin과 USB 시리얼 |
| STS3215 서보 ×6 | 목 2축, 양팔 각 2축 |

- ROS 2 배포판: **Jazzy**
- Orin에서 도는 모듈은 ROS 2 노드로 만든다. MCU는 시리얼로, 외부 PC는 Wi-Fi로 연결한다.

## 3. 저장소 구조

구분 기준은 사람이 아니라 시스템 구성요소다.

```text
care-robot/
├─ docs/                 # 설계 문서
│  └─ serial_protocol.md # MCU 시리얼 명령표 (펌웨어와 care_hardware가 함께 따름)
├─ ros2_ws/src/
│  ├─ care_bringup/      # launch 파일, 파라미터 (실기/Gazebo 전환 포함)
│  ├─ care_interfaces/   # 공용 메시지 정의
│  ├─ care_perception/   # D435 입력, 사람 식별, 낙상 감지
│  ├─ care_emotion/      # 감정·친밀도, 다음 행동 결정
│  ├─ care_navigation/   # 이동 (Nav2 사용)
│  ├─ care_interaction/  # 음성, LLM 호출 (외부 PC), STT (Orin 로컬 또는 외부 PC), 대화 기억
│  └─ care_hardware/     # MCU 시리얼 연결, 서보·화면 출력
├─ firmware/
│  ├─ esp32_face/        # ESP32-S3 화면
│  └─ nucleo_body/       # Nucleo 바디 MCU
├─ cad/                  # 3D 출력 부품 (OpenSCAD). STL은 git 미포함, export.sh로 만든다
├─ models/               # AI 모델 (git 미포함, 받는 방법은 README)
└─ README.md
```

패키지는 필요해질 때 추가해도 된다. 추가할 때는 이 트리를 같이 고친다.

### 어느 폴더가 어느 보드에서 실행되나

```text
 ┌───────────── Jetson Orin (로봇의 두뇌) ─────────────┐
 │  ros2_ws/src/ 의 패키지가 모두 여기서 실행된다      │
 │  care_perception  care_emotion  care_navigation     │
 │  care_interaction  care_hardware  (+ Nav2, SLAM)    │
 └───┬────────────────┬───────────────┬────────────────┘
     │ USB 시리얼     │ 이더넷선      │ Wi-Fi
     │ (명령표)       │ (ROS 토픽)    │ (인터넷 요청)
 ┌───┴───────────┐ ┌──┴────────────┐ ┌┴──────────────┐
 │ ESP32-S3 화면 │ │ 터틀봇 RPi    │ │ 외부 PC       │
 │ ← firmware/   │ │ 표준 프로그램 │ │ LLM, STT 후보 │
 │   esp32_face  │ │ (우리 코드 X) │ │ (우리 코드 X) │
 ├───────────────┤ └───────────────┘ └───────────────┘
 │ Nucleo 보드   │
 │ ← firmware/   │
 │   nucleo_body │
 └───────────────┘
```

- `ros2_ws/`는 Orin 한 대에서 돈다. 패키지 하나하나가 동시에 실행되는 프로그램이다.
- `firmware/`의 두 폴더는 각각 ESP32-S3와 Nucleo 보드에 올린다. 이 보드들은 ROS를 쓰지 않고, USB로 `care_hardware`와 바이트를 주고받는다(명령표는 `serial_protocol.md`). `care_hardware`가 이 바이트를 ROS 토픽으로 바꿔 주는 통역 역할을 한다.
- 터틀봇의 라즈베리파이에서는 표준 `turtlebot3_bringup`만 돈다. 바퀴를 굴리고 라이다 값을 보낸다.

## 4. 모듈 간 연결 (가안)

**토픽이란:** ROS 프로그램끼리 메시지를 주고받는 이름 붙은 채널이다. 단톡방과 비슷하다. 한 패키지가 `/hardware/touch` 같은 토픽에 메시지를 올리면(발행), 그 토픽을 구독하는 패키지가 모두 받는다. 보내는 쪽은 누가 받는지 몰라도 되고, 토픽 이름과 메시지 모양만 맞추면 된다. 아래 표는 어떤 토픽이 있고 누가 보내고 누가 받는지를 정한 목록이다.

**예시 (쓰다듬으면 표정이 바뀜):** Nucleo가 몸통 터치를 감지해 USB로 보낸다 → `care_hardware`가 `/hardware/touch`에 올린다 → `care_emotion`이 받아 감정을 "기쁨"으로 바꾸고 `/emotion/state`에 올린다 → `care_hardware`가 받아 ESP32 화면에 웃는 표정을 보내고 서보로 몸짓을 한다.

첫 주에 실제로 연결하면서 확정한다. 확정된 메시지는 `care_interfaces`에 정의한다.

| 토픽 | 보내는 쪽 | 받는 쪽 | 내용 |
|---|---|---|---|
| `/perception/person` | care_perception | care_emotion, care_interaction, care_hardware | 누구인지, 위치 |
| `/perception/fall` | care_perception | care_emotion | 쓰러진 사람 감지, 위치 |
| `/hardware/touch` | care_hardware | care_emotion | 머리·몸통 터치 |
| `/emotion/state` | care_emotion | care_interaction, care_hardware | 현재 감정 (표정·몸짓에 사용) |
| `/emotion/action` | care_emotion | care_navigation, care_interaction | 다가가기, 말 걸기, 대기 등. 다가가기에는 목표 위치나 대상 사람 ID를 담는다 |
| `/navigation/result` | care_navigation | care_emotion | 이동 결과: 도착, 실패, 취소 |

**이동:** care_navigation은 다가가기 명령을 Nav2 `NavigateToPose` 액션으로 보내고, Nav2가 돌려준 결과를 `/navigation/result`로 알린다. 주행 속도(`/cmd_vel`)는 Nav2가 내보내며, care_navigation이 직접 보내지 않는다. 말 걸기는 도착 결과를 받은 뒤에 한다.

**서보와 화면:** 서보와 화면은 care_hardware만 움직인다. 다른 패키지는 위 토픽으로 요청만 한다. 목 서보는 사람 쪽 쳐다보기(`/perception/person`의 위치)와 감정 몸짓(`/emotion/state`)에 함께 쓰이므로, 둘이 겹칠 때 무엇을 먼저 할지도 care_hardware가 정한다.

**MCU 시리얼:** ESP32-S3, Nucleo와 주고받는 명령 번호와 데이터 형식은 [serial_protocol.md](serial_protocol.md)에 적는다. 펌웨어와 care_hardware는 이 표만 따른다.

## 5. 협업 규칙

- **브랜치:** `main`은 `colcon build`가 통과하는 상태로 유지한다. 작업은 `feat/<패키지명>-<내용>` 브랜치에서 하고 PR로 병합한다.
- **리뷰:** PR은 최소 1명이 승인해야 병합한다.
- **공용 부분 변경:** `care_interfaces`, `serial_protocol.md`, 이 문서 4장은 팀에 알리고 합의한 뒤 바꾼다.
- **큰 파일:** 모델, 데이터셋, rosbag, 펌웨어 빌드 결과물은 git에 넣지 않는다.

## 6. 미정 사항

- [ ] 패키지별 담당자
- [x] LLM 실행 위치: 외부 PC (11/25)
- [ ] STT 실행 위치: Orin 로컬 / 외부 PC (Orin 로컬 테스트 중). SLAM·Nav2·D435 인식을 함께 켠 상태에서 메모리와 응답 시간을 재고 정한다. 어느 쪽이든 care_interaction 안에서만 바뀌고 폴더 구조와 토픽은 그대로다
- [x] librealsense가 JetPack 7에서 동작하는지 (확인 완료)
- [ ] 감정 상태 규칙 (기쁨, 시무룩함, 걱정에서 시작)
- [ ] 모델 파일 공유 방법
- [ ] 목 서보 우선순위 규칙 (쳐다보기, 감정 몸짓, 쓰러진 사람 찾기가 겹칠 때)
- [ ] MCU 명령표 내용 (`serial_protocol.md`)
