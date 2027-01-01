# 모비 프로젝트 전체 모델

모비의 모델은 모두 12종입니다. **대화·장면 이해 1종, 음성 2종, 신체·얼굴·표정 인식 4종, 월드모델 2종**이 기본이고, PC나 인터넷과 끊기면 **예비 모델 3종**이 대신합니다. 지금 쓰는 것은 11종이고, TD-MPC2는 Orin에 연결할 예정입니다. Typecast는 외부 음성 합성 서비스입니다.

| 번호 | 영역 | 모델 | 모비에서 하는 일 | 실행 위치·연결 상태 |
| ---: | --- | --- | --- | --- |
| 1 | 대화·시각 | [Gemma 4 E4B IT](../AI/gemma/README.md) | 한국어 질문에 답하고 장면 속 사람·행동·물체 관계를 설명 | Windows PC · Q4_K_M + Q LoRA |
| 2 | 음성 인식 | [Whisper small](../AI/pc/stt_server.py) | 마이크 음성을 한국어 텍스트로 변환 | Orin 마이크 → PC의 faster-whisper |
| 3 | 음성 합성 | [Typecast SSFM v30](../AI/gemma/voice/orin_peer.py) | 답변을 음성으로 합성 | Orin에서 외부 API 호출 후 스피커 재생 |
| 4 | 신체 관측 | [YOLO11n-Pose](../AI/orin/pose_tensorrt_test.py) | 사람과 관절 위치를 검출해 [낙상 판단](../AI/orin/pose_fall_runtime.py)에 제공 | Orin · TensorRT |
| 5 | 얼굴 검출 | [YuNet](../AI/orin/face_identity.py) | 화면에서 얼굴 영역과 특징점 검출 | Orin · OpenCV |
| 6 | 인물 식별 | [SFace](../AI/orin/face_identity.py) | 얼굴 특징을 등록된 프로필과 비교 | Orin · OpenCV |
| 7 | 표정 인식 | [HSEmotion](../AI/orin/face_emotion.py) | 얼굴 이미지에서 표정별 점수 추정 | Orin · `enet_b0_8_va_mtl` |
| 8 | 월드모델 | [STORM](../rl_training/world_model/storm.py) | 관측 이력으로 상태 변화를 예측하고 상위 행동 후보 평가 | Orin · ONNX Runtime · [`mobi-face.sh`](../AI/orin/README.md)로 켬 · 이동 명령은 시험용 토픽으로만 보냄 |
| 9 | 월드모델·연속 제어 | [TD-MPC2](../rl_training/world_model/tdmpc2.py) | 짧은 시간의 상태 변화와 비용을 예측해 연속 행동 후보 비교 | Orin 연결 예정 · 모델과 학습 코드는 있음 |
| 10 | 예비 대화 | [Kanana 1.3B](../AI/orin/backup-model.sh) | PC와 끊기면 Gemma 대신 대화 (화면은 보지 못함) | Orin · Q4_K_M · llama.cpp |
| 11 | 예비 음성 인식 | [SenseVoice](../AI/orin/backup_ear.py) | PC와 끊기면 Whisper 대신 받아쓰기 | Orin |
| 12 | 예비 음성 합성 | [Supertonic 3](../AI/orin/backup_voice.py) | 인터넷과 끊기면 Typecast 대신 말하기 | Orin · Sarah 목소리 |

## 모델 간 연결

- **대화** — Whisper가 받아쓴 질문을 Gemma가 처리하고 Typecast가 답변을 읽습니다. 끊겼을 때 바뀌는 기능은 [연결이 끊겼을 때](../AI/orin/README.md#연결이-끊겼을-때)에 있습니다.
- **관측** — Gemma의 장면 해석과 신체·얼굴 관측은 출처와 시각을 구분합니다. 표정 점수는 사람의 실제 감정을 확정하는 값으로 쓰지 않습니다.
- **상태와 행동** — [StateAggregator](../rl_training/common/state_aggregator.py)가 관측을 모읍니다. [월드모델 설계](../rl_training/MODEL_SPEC.md)에서 STORM의 Actor-Critic은 상위 행동을, TD-MPC2는 연속 제어를 담당합니다. [SafetyShield](../rl_training/common/safety_shield.py)는 행동에 안전 제약을 적용합니다.

Gemma의 이미지 프로젝터와 LoRA는 1번의 구성 파일입니다. STORM 내부의 Actor-Critic, 상태 집계 코드, 안전 규칙도 별도 모델 수에 더하지 않습니다. PPO는 학습 비교용 기준선입니다.

## 모델 관계도

색은 평소에 쓰는 모델(보라), 끊기면 대신하는 모델(노랑), 모델이 아닌 것(흰색)입니다.

### 전체 구조

```mermaid
flowchart TB
    subgraph PC["센터 PC"]
        GEMMA["Gemma 4 E4B<br/>VLM<br/>대화, 화면 보기"]
        WHISPER["Whisper<br/>STT<br/>말 알아듣기"]
    end
    subgraph NET["인터넷 (API)"]
        TYPECAST["Typecast<br/>TTS API<br/>모비 목소리"]
        WEATHER["Open-Meteo<br/>날씨 API<br/>날씨 정보"]
    end
    ROUTER["공유기"]
    subgraph ORIN["Orin (모비 안)"]
        direction TB
        CAM["카메라 모델 4개<br/>비전 모델<br/>얼굴, 표정, 낙상"]
        STORM["STORM<br/>월드모델<br/>행동 6개 중 고르기"]
        SHIELD["안전 규칙<br/>코드 (조건문)<br/>위험하면 바꾸기"]
        REACT["모비 반응<br/>LCD, 서보<br/>표정, 몸짓"]
        CAM --> STORM --> SHIELD --> REACT
        subgraph BACKUP["끊기면 대신하는 모델"]
            KANANA["Kanana 1.3B<br/>LLM<br/>Gemma 대신 대화"]
            SENSE["SenseVoice<br/>STT<br/>Whisper 대신 듣기"]
            SUPER["Supertonic 3<br/>TTS<br/>Typecast 대신 말하기"]
        end
    end
    PC <-->|랜선| ROUTER
    NET <-->|인터넷선| ROUTER
    ROUTER <-->|와이파이| ORIN

    classDef use fill:#5b3fc4,stroke:#5b3fc4,color:#ffffff
    classDef alt fill:#ffb547,stroke:#ffb547,color:#2a1a00
    classDef etc fill:#ffffff,stroke:#8a80a8,color:#1d1830
    class GEMMA,WHISPER,TYPECAST,CAM,STORM use
    class KANANA,SENSE,SUPER alt
    class WEATHER,ROUTER,SHIELD,REACT etc
    classDef box fill:#f3f0fb,stroke:#8a80a8,color:#1d1830
    class PC,NET,ORIN,BACKUP box
```

### 카메라 모델

얼굴과 낙상은 Orin이, 행동과 장면은 PC의 Gemma가 봅니다. 표정은 둘이 함께 봅니다.

```mermaid
flowchart LR
    D435["D435 카메라<br/>색 영상 + 거리(Depth)"]
    YUNET["YuNet<br/>얼굴 찾기"]
    SFACE["SFace<br/>누구인지 비교"]
    FACE["Gemma<br/>표정 5번 보고 다수결"]
    HSE["HSEmotion<br/>평소 표정과 비교해 확인"]
    POSE["YOLO11n-pose<br/>관절 17개 찾기"]
    RULE["낙상 규칙<br/>코드: 기울기, 속도, 거리"]
    SCENE["Gemma<br/>행동과 장면 보기"]
    STORM["STORM<br/>월드모델 입력 60칸"]
    D435 --> YUNET --> SFACE --> STORM
    D435 --> FACE --> HSE --> STORM
    D435 --> POSE --> RULE --> STORM
    D435 --> SCENE --> STORM

    classDef use fill:#5b3fc4,stroke:#5b3fc4,color:#ffffff
    classDef etc fill:#ffffff,stroke:#8a80a8,color:#1d1830
    class YUNET,SFACE,FACE,HSE,POSE,SCENE,STORM use
    class D435,RULE etc
```

PC와 끊기면 누구인지 알아보기와 낙상 감지는 그대로 되고, 행동과 장면 보기는 멈춥니다. 표정은 Gemma가 확인하지 못해 `unknown`이 됩니다.

### 월드모델이 받는 60칸

STORM은 지금 상황을 숫자 60개로 받아 행동 6개 중 하나를 고릅니다. 16칸은 Gemma가, 44칸은 Orin이 채웁니다.

| 채우는 곳 | 종류 | 칸 | 내용 |
|---|---|---:|---|
| Gemma | 행동 | 9 | 웃기, 손 흔들기, 졸기 등 |
| Gemma | 사람 | 4 | 사람들 사이, 진짜 낙상인지, 모비에게 관심, 옷차림 |
| Gemma | 주변 | 3 | 분위기, 바닥 위험, 방 종류 |
| Orin | 사람과 표정 | 10 | 있는지, 거리, 방향, 누구인지, 표정 |
| Orin | 낙상 | 4 | 의심, 확정, 기울기, 시간 |
| Orin | 움직임과 장애물 | 9 | 바퀴, 목, 라이다 거리 |
| Orin | 터치 | 4 | 머리, 몸, 쓰다듬기, 두드리기 |
| Orin | 대화와 소리 | 8 | 말하는 중, 좋은 말, 큰 소리 |
| Orin | 모비 마음 | 8 | 기쁨, 걱정, 친밀도, 경계심 |
| Orin | Gemma 답이 새것인지 | 1 | 답을 받은 뒤 지난 시간 |
| | **합계** | **60** | |

칸 순서는 [`state_aggregator.py`](../rl_training/common/state_aggregator.py)의 `build_observation()`에 있습니다.

## 모델 파일과 실행

가중치는 Git에 포함하지 않습니다. [Gemma 파일명과 SHA-256](../AI/gemma/configs/weights.json) · [실행 안내](../AI/README.md) · [월드모델 학습 및 검증](../rl_training/README.md)
