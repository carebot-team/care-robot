# 모비 (Mobi) — 감정을 가진 돌봄 로봇

**모비**(Mobi)는 혼자 계신 어르신 곁에서 감정을 표현하며 지내다가, 이상한 낌새가 있으면 직접 찾아가 확인하는 작은 돌봄 로봇입니다.

<img src="cad/img/assembly_iso.png" alt="모비 전체 조립 모델 초안. 터틀봇 위에 4층 몸통, 팔, 화면이 달린 머리가 있다" width="420">

*3D 조립 모델 초안입니다. 실물은 아직 조립 전입니다.*

- **감정 표현:** 화면 얼굴과 목·팔 몸짓으로 기쁨, 시무룩함, 걱정을 보여 줍니다.
- **관계 기억:** 사람을 알아보고, 전에 들은 이야기를 대화에 다시 꺼냅니다.
- **찾아가 확인:** 쓰러진 사람을 감지하면 다가가서 말을 겁니다.

위 세 가지가 최종 시연 목표입니다. 지금 되는 것은 [진행 상황](#진행-상황)에 있습니다.

## 시스템 구성

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TB
    PC["외부 Windows PC<br/>Gemma 4 E4B, Whisper"]
    ORIN["Jetson Orin Nano 8GB<br/>ROS 2 Jazzy<br/>인식, 감정, 이동, 대화"]
    TB["TurtleBot3 Waffle Pi<br/>바퀴, 라이다"]
    CAM["RealSense D435<br/>머리 카메라"]
    SERVO["서보 어댑터<br/>STS3215 6개<br/>목 2축, 팔 각 2축"]
    HUB["전원형 USB 허브"]
    MIC["XVF3800<br/>마이크, 스피커"]
    FACE["ESP32-S3<br/>4.3인치 화면<br/>얼굴 표정, 머리 터치"]
    BODY["Nucleo-F411RE<br/>몸통 터치, 기울기"]

    PC <-->|Wi-Fi| ORIN
    ORIN <-->|이더넷| TB
    CAM -->|USB| ORIN
    ORIN <-->|USB| SERVO
    ORIN <-->|USB| HUB
    HUB <--> MIC
    HUB <--> FACE
    HUB <--> BODY
```

최종 설계 기준의 그림입니다. 하드웨어와 전원의 원본은 [Notion 시스템 구성 (확정본)](https://app.notion.com/p/41588052fe5d81ad92b8ead11e941313), ROS 토픽과 모듈 간 약속의 원본은 [docs/architecture.md](docs/architecture.md)입니다.

## 진행 상황

2026-12-23, `main` 브랜치 기준입니다.

| 분야 | 지금 되는 것 | 남은 일 |
|---|---|---|
| [얼굴 화면](firmware/esp32_face/README.md) | 표정 17개를 실물 보드에서 표시, 머리 터치와 Orin 시리얼 통신, PC 시뮬레이터 | 감정 노드까지 이은 시험 |
| [음성 대화](AI/README.md) | Gemma 대화, "모비야" 호출, 낙상 호소 대응 | 실제 XVF3800 마이크로 확인 |
| [ROS 2](ros2_ws/src/README.md) | 사람 인식 노드와 대시보드를 Orin에서 실행, Gazebo용 낙상 접근 흐름 | 시리얼 브리지와 터치 감정 노드를 전체 실행에 연결, 실물 주행 |
| [서보](ros2_ws/src/care_hardware/README.md) | 가짜 서보로 목·팔 움직임 계산 | 실제 STS3215 구동 |
| [몸통 보드](firmware/nucleo_body/README.md) | FreeRTOS 설계, [시리얼 명령표 v0.1 초안](docs/serial_protocol.md) | 펌웨어 작성 |
| [3D 상체](cad/README.md) | 출력 부품 01~18 초안과 전체 조립 모델 | 부품 실측, 수정, 출력, 조립 |
| [월드모델·강화학습](rl_training/README.md) | 학습 코드, 안전 제한, ROS 정책 노드 | 학습한 정책을 실제 로봇 동작에 연결 |

> 음성 대화는 지금 두 갈래입니다. **Gemma 음성 모드**는 ROS 없이 따로 실행하고, **ROS 전체 실행**은 PC에서 `AI\gemma\start-mobi-ros-pc.cmd`로 켠 Gemma 서버 하나를 장면 판단과 대화에 함께 씁니다.

## 실행해 보기

```bash
git clone https://github.com/carebot-team/care-robot.git
cd care-robot
```

모델 가중치와 API 키는 저장소에 없습니다. 준비할 것은 각 안내 문서에 있습니다.

| 해 볼 것 | 어디서 | 명령 (저장소 최상위에서) | 안내 |
|---|---|---|---|
| 낙상 대응 시뮬레이션 | WSL Ubuntu | `bash ros2_ws/run-sim.sh` | [care_bringup](ros2_ws/src/care_bringup/README.md) |
| 가정집 시뮬레이터 | WSL Ubuntu | `bash gazebo_world/build_gazebo_ws.sh` 후 안내대로 실행 | [gazebo_world](gazebo_world/README.md) |
| 얼굴 표정 보기 | Ubuntu, WSL | 서브모듈을 받은 뒤 `sim/`에서 `make run` | [esp32_face](firmware/esp32_face/README.md#pc-시뮬레이터-sim) |
| Gemma 음성 대화 | Windows PC + Orin | `.\AI\gemma\start-mobi-gemma.cmd` | [AI/gemma](AI/gemma/README.md) |
| ROS 전체 실행 | Windows PC + Orin | PC `.\AI\gemma\start-mobi-ros-pc.cmd` 후 Orin `bash ros2_ws/start-mobi-ros.sh`. 월드모델과 LCD 표정은 [`mobi-face.sh`](AI/orin/README.md#짧은-명령으로-켜기)로 따로 켭니다 | [AI/orin](AI/orin/README.md) |

ROS 전체 실행에서 바퀴 주행은 기본으로 꺼져 있습니다.

### 개발 환경

- Ubuntu 24.04, ROS 2 Jazzy (Orin은 JetPack 7.2.1)
- ROS 2 패키지 빌드 (코드를 고친 뒤에는 다시 빌드합니다. 실행 스크립트마다 빌드 폴더가 다릅니다)
  - WSL, `run-sim.sh`용: `bash ros2_ws/build.sh` (결과는 `~/mobi_fall_ros2_build`)
  - Orin, `start-mobi-ros.sh`용: `MOBI_ROS_STATE_DIR="$HOME/mobi_ai_readme_build" bash ros2_ws/build.sh`
- 화면 펌웨어: ESP-IDF v5.5, LVGL v9.5.0

## 폴더

| 폴더 | 내용 |
|---|---|
| [`docs/`](docs/) | 저장소 구조, ROS 토픽 약속, MCU 시리얼 명령표 |
| [`AI/`](AI/README.md) | Gemma 대화·장면 이해, 음성 인식·합성, Orin 앱. 이전 Kanana·Qwen 구성은 `AI/legacy/` |
| [`ros2_ws/src/`](ros2_ws/src/README.md) | Orin에서 실행하는 ROS 2 패키지 7개 |
| [`firmware/`](firmware/) | ESP32-S3 화면과 Nucleo 몸통 보드 |
| [`cad/`](cad/README.md) | 3D 출력 부품과 조립 모델 (OpenSCAD) |
| [`models/`](models/README.md) | 쓰는 AI 모델 목록 (가중치는 git 미포함) |
| [`rl_training/`](rl_training/README.md) | 월드모델·강화학습 (외부 PC에서 학습) |
| [`gazebo_world/`](gazebo_world/README.md) | Gazebo Harmonic 가정집 시뮬레이터 |

## 함께 작업하기

- `main`에는 직접 push하지 않습니다. `feat/<패키지명>-<내용>` 브랜치에서 작업하고, 1명의 승인을 받아 PR로 합칩니다.
- `docs/`, `care_interfaces`처럼 함께 쓰는 약속은 팀에 알리고 합의한 뒤 바꿉니다.
- 공개 저장소입니다. API 키, 비밀번호, 모델 가중치, 빌드 결과물은 커밋하지 않습니다.

자세한 규칙은 [협업 규칙](docs/architecture.md#5-협업-규칙), 설계와 결정 기록은 [Notion](https://app.notion.com/p/40988052fe5d817ea261e7fe704e80b5)에 있습니다.
