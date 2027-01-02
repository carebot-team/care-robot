# 모비 (Mobi) — 저장소 구조

> 상태: v0.5 (2026-12-23) · 4장 토픽 약속은 v1 (2026-12-02 확정)에 낙상 응답용 항목을 추가 (2026-12-28, AI 브랜치)
> 하드웨어·전원 설계는 [Notion 시스템 구성 (확정본)](https://app.notion.com/p/41588052fe5d81ad92b8ead11e941313)이 원본이다. 이 문서는 저장소 구조와 모듈 간 약속만 정한다.

## 1. 목적

4명이 한 저장소에서 git 병합 충돌 없이 나눠 작업할 수 있도록 폴더 구조, 모듈 책임, 협업 규칙을 정한다.

## 2. 시스템 개요

| 구성 | 역할 |
|---|---|
| Jetson Orin Nano 8GB (JetPack 7.2.1, Ubuntu 24.04) | 중심 기기. 인식, SLAM·Nav2, 감정 엔진, 대화 기억, 서보 제어 |
| TurtleBot3 Waffle Pi (11/25 Burger에서 변경) | 이동 베이스. 라즈베리파이는 표준 `turtlebot3_bringup`만 실행 |
| 외부 PC (Windows, Wi-Fi) | LLM 실행 (11/25 확정). 대화·시각 모델은 Gemma 4 E4B로 정함 (12/21). 지금은 STT(Whisper)도 여기서 실행하며, 위치는 최종 확정 전 |
| ESP32-S3 화면, Nucleo-F411RE | MCU. 얼굴 표정·머리 터치 / 몸통 터치·기울기 감지. Orin과 USB 시리얼 |
| STS3215 서보 ×6 | 목 2축, 양팔 각 2축 |

- ROS 2 배포판: **Jazzy**
- Orin에서 도는 모듈은 ROS 2 노드로 만든다. MCU는 시리얼로, 외부 PC는 Wi-Fi로 연결한다.

## 3. 저장소 구조

구분 기준은 사람이 아니라 시스템 구성요소다.

```text
care-robot/
├─ AI/                   # 대화·인식 AI 코드
│  ├─ gemma/             # Gemma 대화·장면 이해, 음성 모드 (외부 PC + Orin)
│  ├─ pc/                # Whisper STT 서버 (외부 PC)
│  ├─ orin/              # Orin 앱과 대시보드. ROS 노드가 불러서 쓴다
│  ├─ legacy/            # 이전 Kanana·Qwen 구성
│  └─ reports/           # 모델 전환 계획, 학습·비교 기록
├─ docs/                 # 설계 문서
│  └─ serial_protocol.md # MCU 시리얼 명령표 (펌웨어와 care_hardware가 함께 따름)
├─ ros2_ws/src/
│  ├─ care_bringup/      # launch 파일, 파라미터 (실기/Gazebo 전환 포함)
│  ├─ care_interfaces/   # 공용 메시지 정의
│  ├─ care_perception/   # D435 입력, 사람 식별, 낙상 감지
│  ├─ care_emotion/      # 감정·친밀도, 다음 행동 결정
│  ├─ care_navigation/   # 이동 (Nav2 사용)
│  ├─ care_interaction/  # 음성, LLM·STT 호출 (외부 PC), 대화 기억, 대시보드
│  └─ care_hardware/     # MCU 시리얼 연결, 서보·화면 출력
├─ firmware/
│  ├─ esp32_face/        # ESP32-S3 화면
│  └─ nucleo_body/       # Nucleo 바디 MCU
├─ cad/                  # 3D 출력 부품 (OpenSCAD). STL은 git 미포함, export.sh로 만든다
├─ models/               # 쓰는 AI 모델 목록 (가중치는 git 미포함)
├─ rl_training/          # 월드모델·강화학습 (학습은 외부 PC, ROS 정책 노드 포함)
├─ gazebo_world/         # Gazebo 가정집 시뮬레이터 (ros2_ws와 따로 빌드)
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
 │ ← firmware/   │ │ 표준 프로그램 │ │ LLM, STT      │
 │   esp32_face  │ │ (우리 코드 X) │ │ ← AI/         │
 ├───────────────┤ └───────────────┘ └───────────────┘
 │ Nucleo 보드   │
 │ ← firmware/   │
 │   nucleo_body │
 └───────────────┘
```

- `ros2_ws/`는 Orin 한 대에서 돈다. 패키지 하나하나가 동시에 실행되는 프로그램이다.
- `firmware/`의 두 폴더는 각각 ESP32-S3와 Nucleo 보드에 올린다. 이 보드들은 ROS를 쓰지 않고, USB로 `care_hardware`와 바이트를 주고받는다(명령표는 `serial_protocol.md`). `care_hardware`가 이 바이트를 ROS 토픽으로 바꿔 주는 통역 역할을 한다.
- 외부 PC에서는 `AI/gemma/`, `AI/pc/`(이전 구성은 `AI/legacy/kanana/`)를 실행한다. `rl_training/` 학습과 `gazebo_world/` 시뮬레이션은 로봇 밖 개발 PC에서 돌린다.
- 터틀봇의 라즈베리파이에서는 표준 `turtlebot3_bringup`만 돈다. 바퀴를 굴리고 라이다 값을 보낸다.

## 4. 모듈 간 연결 (토픽 약속 v1)

> 상태: v1 (2026-12-02 확정). 2026-12-28에 `RobotAction`의 `fall_*` 값과 `InteractionState`, `Utterance`의 `action_id`를 추가했다. 기존 항목은 그대로다. 바꿀 때는 4.8의 방법을 따른다.
> 메시지·액션 정의 원본은 [`ros2_ws/src/care_interfaces/msg/`](../ros2_ws/src/care_interfaces/msg/)와 [`action/`](../ros2_ws/src/care_interfaces/action/)이다. 이 장과 `.msg`·`.action` 파일이 다르면 정의 파일을 따르고, 이 장을 고친다.

**토픽이란:** ROS 프로그램(노드)끼리 메시지를 주고받는 이름 붙은 채널이다. 단톡방과 비슷하다. 한 노드가 `/hardware/touch` 같은 토픽에 메시지를 올리면(발행), 그 토픽을 구독하는 노드가 모두 받는다. 보내는 쪽은 누가 받는지 몰라도 되고, 토픽 이름과 메시지 양식만 맞추면 된다. 이 장은 그 이름과 양식을 정한 약속표다.

**예시 (쓰다듬으면 표정이 바뀜):** Nucleo가 몸통 터치를 감지해 시리얼로 보낸다 → `care_hardware`가 `/hardware/touch`에 올린다 → `care_emotion`이 받아 기분을 "happy"로 바꾸고 `/emotion/state`에, 하트 표정과 팔 파닥을 `/robot/expression`에 올린다 → `care_hardware`가 받아 ESP32 화면과 서보를 움직인다.

### 4.1 설계 원칙

1. **메시지는 `care_interfaces`에 직접 만든다.** `std_msgs/String`에 여러 값을 섞어 보내지 않는다. 필드마다 이름과 타입을 붙여야 받는 쪽이 헷갈리지 않고, 오타가 빌드 단계에서 잡힌다.
2. **값 목록은 문자열 상수로 쓴다.** 예: `Touch.STROKE = "stroke"`. `ros2 topic echo`로 볼 때 바로 읽히고, Python과 C++ 양쪽에서 같은 이름으로 쓴다. 코드에는 문자열을 직접 쓰지 말고 상수를 쓴다(`msg.gesture = Touch.STROKE`).
3. **상태와 사건을 구분한다.**
   - 상태(계속 보냄): 지금 보이는 사람처럼 계속 바뀌는 값. 할 말이 없어도 주기적으로 보낸다(사람이 없으면 빈 목록). 그래야 받는 쪽이 "없음"과 "노드가 멈춤"을 구분한다.
   - 사건(일 생기면 보냄): 쓰러짐, 터치처럼 한 번 일어나는 일. 일이 생긴 순간에 한 번 보낸다.
   - 바뀔 때만 보내는 상태: 표정 명령, 대화 상태처럼 자주 안 바뀌는 값. 나중에 켜진 노드도 마지막 값을 받을 수 있게 QoS를 `transient_local`로 한다.
4. **모든 메시지에 `std_msgs/Header`를 붙인다.** `stamp`는 언제 잰 값인지, `frame_id`는 위치가 어느 좌표 기준인지 알려준다. 인식 노드는 카메라 기준 좌표 그대로 보내고, 지도 기준이 필요한 쪽(care_navigation)이 TF로 바꿔 쓴다.
5. **사람의 감정과 로봇의 감정을 섞지 않는다.** 카메라로 본 사람 표정은 `Person.face_emotion`(인식 결과), 모비의 기분은 `EmotionState.mood`(감정 엔진 결과)다.
6. **서보와 화면은 `care_hardware`만 움직인다.** 다른 노드는 토픽으로 요청만 한다. 감정을 어떤 표정·몸짓으로 보여줄지는 `care_emotion`이 정하고, `care_hardware`는 받은 대로 실행한다.

### 4.2 토픽 목록

| 토픽 | 메시지 | 보내는 쪽 → 받는 쪽 | 언제 보내나 | QoS |
|---|---|---|---|---|
| `/perception/people` | `PersonArray` | perception → emotion, interaction, hardware(쳐다보기) | 계속, 5Hz | 기본 |
| `/perception/fall` | `FallEvent` | perception → emotion, interaction(낙상 중 먼저 말 걸지 않기) | 사건 (의심·확정) | 기본 |
| `/hardware/touch` | `Touch` | hardware → emotion | 사건 (톡·쓰다듬기·손 대기가 판정될 때) | 기본 |
| `/hardware/body` | `BodyEvent` | hardware → emotion | 사건 (들어 올림·내려놓음·기울어짐) | 기본 |
| `/emotion/state` | `EmotionState` | emotion → interaction(말투·대시보드) | 바뀔 때 + 1Hz | 기본 |
| `/robot/expression` | `Expression` | emotion → hardware, emotion(낙상 표정 지키기) | 바뀔 때 | transient_local |
| `/emotion/action` | `RobotAction` | emotion → navigation, interaction | 사건 (행동을 정할 때) | 기본 |
| `/navigation/result` | `NavigationResult` | navigation → emotion | 사건 (이동이 끝날 때) | 기본 |
| `/interaction/state` | `InteractionState` | interaction → emotion | 바뀔 때 | transient_local |
| `/interaction/heard` | `Utterance` | interaction → emotion | 사건 (사람 말이 끝날 때) | 기본 |

- 표의 패키지 이름은 `care_` 를 뺀 것이다(perception = `care_perception`).
- "기본" QoS는 ROS 2 기본값(Reliable, depth 10)이다.
- 주기는 오린 부하를 보고 바꿀 수 있다. 바꾸면 이 표를 고친다.
- 코드에는 약속 v1에 없는 `std_msgs/String` 토픽도 있다. 정식 메시지로 바꿀지는 아직 정하지 않았다(6장). 정책 노드는 `rl_training/ros2_bridge/care_policy_node.py`이다.
  - `/perception/face_display`: perception → interaction(대시보드)
  - `/perception/scene_context`: perception → interaction, 정책 노드
  - `/audio/noise_event`: interaction → navigation(`sound_turn`), 정책 노드. 짧고 큰 소리 `{"level": 0.65~1, "bearing_rad"}`
  - `/audio/doa`: interaction → navigation(`sound_turn`), 정책 노드. 로봇에게 한 말의 방향 `{"bearing_rad", "kind": "voice"|"help"}`
  - 두 토픽의 `bearing_rad`는 로봇 정면이 0, 왼쪽이 +이고, 방향을 모르면 넣지 않거나 보내지 않는다
  - `/perception/gemma_context`: perception(`people_tracker`) → 정책 노드. Gemma가 본 방, 분위기, 태도, 위험물, 자세 등. 새로 판단할 때마다 한 번 (형식은 `rl_training/README.md` 7장). 지금 정책 노드는 5Hz로 오는 `/perception/scene_context`를 받으면 이 값을 덮어쓴다
  - `/perception/posture`: perception(`realsense_fall`) → 정책 노드. 상체 기울기 `{"torso_angle_deg": 0~90}`, 5Hz. 한 명일 때와, 여러 명이면 낙상을 알린 사람의 것만. 정책 노드에 받는 코드는 아직 없다
  - `/perception/tracks`: perception(`realsense_fall`) → perception(`people_tracker`). 몸마다 붙인 번호 `{"stamp", "people": [{"id", "box", "head", "position", "score", "age", "mixed_ago"}]}`
  - `/rl/shadow_decision`: 정책 노드가 발행한다
- 정책 노드가 10Hz로 보내는 숫자 토픽도 약속 v1에 없다. 자세한 내용은 `rl_training/README.md` 3.3에 있다.
  - `/robot/neck_target` (`sensor_msgs/JointState`): 정책 노드 → hardware. 목 목표 각도. 받는 코드는 아직 없다
  - `/emotion/approach_distance` (`std_msgs/Float32`): 정책 노드 → navigation. 사람 앞에 멈출 거리(m). 받는 코드는 아직 없다
  - `/joint_states`는 정책 노드도 받아 실제 목 각도를 쓴다. 가짜 서보가 보낸 것(`header.frame_id`가 `mock_servo`)은 쓰지 않는다
  - Gazebo 시뮬레이터에서만 쓰는 토픽은 이 목록에 넣지 않았다

### 4.3 메시지 요약

자세한 필드 설명은 `.msg`·`.action` 파일 주석에 있다.

| 메시지 | 주요 필드 | 값 목록 |
|---|---|---|
| `Person` | `person_id`, `id_confidence`, `position`, `face_emotion`, `valence`, `action` | face_emotion: happy, sad, angry, surprised, neutral, unknown / action: smile, cover_face, hug, clap, none, other (AI 브랜치 `robot_runtime.py`의 값과 같음) |
| `PersonArray` | `header`, `people[]` | |
| `FallEvent` | `level`, `person_id`, `position`, `confidence` | level: suspect, confirmed / confirmed의 confidence가 0.75보다 낮으면(0은 제외) 안부만 묻고, 대답이 없어도 가족 알림은 보내지 않음 |
| `Touch` | `part`, `gesture`, `duration` | part: head, body / gesture: tap, stroke, hold |
| `BodyEvent` | `kind` | lifted, put_down, tilted |
| `EmotionState` | `mood`, `intensity`, `person_id`, `intimacy` | mood 처음 값: neutral, happy, sulky, worried |
| `Expression` | `face`, `gesture`, `gaze`, `target_person_id` | face: `face_ui.h` 표정 이름 소문자 / gesture: none, nod, shake, wave, flap, droop / gaze: follow, search, hold |
| `RobotAction` | `action_id`, `type`, `target_person_id`, `target_point` | type: greet, check_on, approach, patrol, stop / 낙상 안부 결과: fall_ok, fall_help, fall_urgent, fall_no_response |
| `NavigationResult` | `action_id`, `result`, `message` | result: succeeded, failed, canceled |
| `InteractionState` | `state`, `person_id`, `action_id` | state: idle, listening, thinking, speaking / action_id: 낙상 확인 번호, 일반 대화는 0 |
| `Utterance` | `person_id`, `text`, `action_id` | action_id: 낙상 확인 번호, 일반 대화는 0 |

### 4.3.1 액션

시간이 걸리고 진행 상황을 봐야 하는 요청은 액션으로 한다. 정의 원본은 [`ros2_ws/src/care_interfaces/action/`](../ros2_ws/src/care_interfaces/action/)이다.

| 액션 | 타입 | 부르는 쪽 → 처리하는 쪽 | 목표 → 피드백 → 결과 |
|---|---|---|---|
| `/perception/register_face` | `RegisterFace` | interaction(대시보드) → perception | `user_id`, `name`, `samples` → `collected`, `target`, `face_visible` → `success`, `reason`, `message` |

- 얼굴 등록은 카메라를 가진 care_perception만 할 수 있어서 액션으로 요청한다. 피드백으로 진행률을 보여주고, 중간에 취소할 수 있다.
- 실패 이유는 `reason` 상수로 구분한다: `ok`, `duplicate_id`, `invalid_input`, `no_face`, `busy`, `canceled`, `save_failed`. `message`는 사람이 읽는 설명이다.
- 처리하는 쪽은 등록하는 동안에도 `/perception/people`를 계속 보낸다(4.1절 원칙 3). 액션 처리는 영상 처리와 다른 콜백 그룹에서 한다.
- 얼굴 사진은 저장하지 않고 얼굴 특징값만 Orin 안에 저장한다.
- 대시보드는 care_interaction 안에서 돈다.

### 4.4 시연 흐름으로 보기

**시연 1 (기억한 이야기 먼저 꺼내기):** `/perception/people`에 아는 사람이 나타남 → care_emotion이 `/emotion/action`에 `greet` → care_interaction이 대화 기억에서 이야기를 골라 말함 → `/interaction/state`가 `speaking` → 사람이 대답하면 `/interaction/heard`.

**시연 2 (쓰다듬기, 친밀도):** `/hardware/touch` (body, stroke) → care_emotion이 기분·친밀도를 올리고 `/emotion/state`, `/robot/expression` (love, flap) → care_hardware가 화면과 팔을 움직임. 친밀도가 높을수록 다른 표정·몸짓을 고른다.

**시연 3 (쓰러진 사람에게 다가가기):** `/perception/fall` (suspect → confirmed) → care_emotion이 `/robot/expression` (worried, gaze follow)과 `/emotion/action` (approach, target_point = 쓰러진 위치) → care_navigation이 Nav2 `NavigateToPose`로 이동 → `/navigation/result` (succeeded) → care_emotion이 `/emotion/action` (check_on) → care_interaction이 "괜찮으세요?" 하고 말함 → 대답을 `/interaction/heard`로 보냄 → care_emotion이 판단해 `/emotion/action` (fall_ok, fall_help, fall_urgent, fall_no_response) → care_interaction이 결과에 맞는 안내를 말함. 안부부터 결과까지 같은 `action_id`를 쓴다.

### 4.5 직접 만들지 않는 표준 토픽

다른 패키지가 만드는 토픽이다. 이름은 실기·Gazebo에서 `ros2 topic list`로 확인하고 고친다.

| 토픽 | 만드는 쪽 | 쓰는 쪽 |
|---|---|---|
| `/scan`, `/odom` | 터틀봇 bringup | SLAM, Nav2 |
| `/cmd_vel` | Nav2 | 터틀봇 (care 패키지는 직접 보내지 않음) |
| `/tf`, `/tf_static` | robot_state_publisher, SLAM | 좌표 변환이 필요한 모든 노드 |
| `/joint_states` | care_hardware (목·팔 서보 각도) | robot_state_publisher → 머리에 달린 카메라 위치 계산 |
| `/camera/camera/color/image_raw`, `/camera/camera/aligned_depth_to_color/image_raw` | realsense2_camera | care_perception |

### 4.6 지금 AI 코드와의 연결

`AI/orin/`의 코드는 ROS 없이도 한 프로그램(`robot_runtime.py`)으로 돌지만, 지금은 아래 ROS 노드가 불러서 쓴다. 카메라를 함께 열 수 없으므로 두 방식을 동시에 켜지 않는다.

| `AI/orin/` 코드 | 불러 쓰는 노드 | 내보내는 토픽 |
|---|---|---|
| face_emotion, face_identity | care_perception `people_tracker` | `/perception/people` |
| pose_fall_runtime, person_mot | care_perception `realsense_fall` | `/perception/fall`, `/perception/tracks` |
| Listener(STT), Speaker(TTS), LLM 호출, memory_store, 날씨·시간·약 답변 | care_interaction `conversation` | `/interaction/state`, `/interaction/heard` |
| 먼저 말 걸기 시점(opener) 판단 | 1차 통합까지는 care_interaction 안에 둔다. 이후 care_emotion의 `greet`로 옮길지 AI 담당과 감정 담당이 정한다 | |

- ROS 노드는 PC의 Gemma 서버(`AI/gemma/start-mobi-ros-pc.cmd`, 8081) 하나로 장면 판단과 대화를 한다. `AI/gemma/`의 음성 모드는 ROS와 따로 실행한다.
- 대화 기억(memory_store)은 care_interaction 안에서만 쓴다. 다른 노드가 기억이 필요해지면 그때 서비스를 추가한다.
- 사용자 만들기: 대시보드에서 얼굴을 등록하면 care_perception이 `user_id`를 확정한다. 대화 기억에는 사용자 표가 따로 없고, 그 `user_id`로 기억할 일이 생길 때 care_interaction이 기록을 쌓는다. 얼굴 삭제·다시 등록(`DeleteFace`)은 후속으로 정한다.
- `face_emotion.py`는 표정을 한국어("기쁨")로 돌려준다. 토픽에 넣을 때는 영어 값(`happy`)으로 바꾼다.

### 4.7 부품 도착 후 확정할 것

토픽 이름과 메시지 구조는 부품과 관계없이 지금 확정한다. 아래 값만 부품을 보고 정한다.

- `Touch.gesture` 구분 기준. 초안 값은 [serial_bridge.md](../ros2_ws/src/care_hardware/serial_bridge.md)에 있다 (톡 1.2초 미만, 손 대기 1.2초 이상 등)
- `Person.position`의 좌표 축: RealSense 광학 좌표(앞 z, 오른쪽 x, 아래 y) 기준인지 실기에서 확인
- `BodyEvent` 판단 기준 (기울기 각도, 들어 올림 가속도)
- `Expression.gesture` 각 몸짓의 실제 서보 각도·속도. 가짜 서보용 가정값은 `care_hardware/servo_motion.py`에 있다
- `/joint_states`의 관절 이름. 제안은 [care_hardware](../ros2_ws/src/care_hardware/README.md)에 있고 URDF와 맞춰야 한다
- 시리얼 명령표 v0.1 초안의 **[합의]** 항목 ([serial_protocol.md](serial_protocol.md))

### 4.8 바꾸는 방법

`care_interfaces`와 이 장은 공용 약속이다. 바꿀 때는 `.msg`·`.action` 파일과 이 장을 같은 PR에서 고치고, 보내는 쪽과 받는 쪽 담당자에게 리뷰를 받고, Slack에 알린다.

**MCU 시리얼:** ESP32-S3, Nucleo와 주고받는 명령 번호와 데이터 형식은 [serial_protocol.md](serial_protocol.md)에 적는다. 펌웨어와 care_hardware는 이 표만 따른다.

## 5. 협업 규칙

- **브랜치:** `main`은 `colcon build`가 통과하는 상태로 유지한다. 작업은 `feat/<패키지명>-<내용>` 브랜치에서 하고 PR로 병합한다.
- **리뷰:** PR은 최소 1명이 승인해야 병합한다.
- **공용 부분 변경:** `care_interfaces`, `serial_protocol.md`, 이 문서 4장은 팀에 알리고 합의한 뒤 바꾼다.
- **큰 파일:** 모델, 데이터셋, rosbag, 펌웨어 빌드 결과물은 git에 넣지 않는다.

## 6. 미정 사항

- [ ] 분야별 담당: 분담안(11/25 작성, 12/22 수정)은 있고 팀 확인이 남았다. 원본은 [Notion 메인의 '팀원과 역할'](https://app.notion.com/p/40988052fe5d817ea261e7fe704e80b5)
- [x] LLM 실행 위치: 외부 PC (11/25)
- [x] 대화·시각 모델: Gemma 4 E4B (12/21)
- [x] ROS 노드의 Kanana·Qwen을 Gemma로 전환 (12/23, AI 브랜치)
- [ ] STT 실행 위치: 지금은 외부 PC의 Whisper를 쓴다 (12/10). 최종 위치는 확정 전이다. 어느 쪽이든 care_interaction 안에서만 바뀌고 폴더 구조와 토픽은 그대로다
- [x] librealsense가 JetPack 7에서 동작하는지 (확인 완료)
- [ ] 감정 상태 규칙 (기쁨, 시무룩함, 걱정에서 시작). 토픽에 쓰는 값은 4장 `EmotionState.mood`
- [ ] 모델 파일 공유 방법
- [ ] 목 서보 우선순위 규칙: 시선 모드(follow/search/hold)는 care_emotion이 `/robot/expression`으로 정한다. 쳐다보기와 몸짓(끄덕 등)이 겹칠 때의 처리는 care_hardware 안에서 정한다
- [ ] MCU 명령표: v0.1 초안(12/17)의 **[합의]** 항목을 정하고 v1.0으로 올리기
- [ ] 약속 v1에 없는 `String` 토픽(4.2)을 정식 메시지로 바꿀지
