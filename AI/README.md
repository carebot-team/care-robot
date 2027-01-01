# 모비 AI · Gemma 4 E4B IT

모비의 한국어 대화와 시각적 장면 이해에는 **Gemma 4 E4B IT 하나를 사용합니다.** 음성 인식은 Whisper, 음성 합성은 Typecast가 담당합니다. ROS 2 실행에서 PC나 인터넷과 끊기면 Orin의 [예비 모델](orin/README.md#연결이-끊겼을-때)이 대신합니다.

## 음성 대화 시작

처음에는 [Gemma 설치 및 장치 설정](gemma/README.md)에 따라 PC의 모델 파일과 Orin의 음성 장치를 준비하세요. 설정을 마친 Windows PowerShell에서 저장소 최상위 폴더로 이동해 실행합니다.

```powershell
.\AI\gemma\start-mobi-gemma.cmd
```

“모비야”라고 부르면 안내 후 질문을 듣습니다. “모비야, 오늘 뭐 할까?”처럼 한 번에 말해도 됩니다. 대화 중에는 호출 없이 이어서 말할 수 있고 15초간 발화가 없으면 호출 대기로 돌아갑니다. 대기 중에도 오린 마이크와 PC Whisper가 작동합니다. 호출어가 없는 대기 발화는 Gemma에 전달하지 않습니다. 대화 횟수 제한은 없습니다. 대화 중 “그만” 또는 “종료”라고 말하거나 대기 중 “모비야, 종료”라고 말하세요. 또는 PC에서 `Ctrl+C`를 누르면 종료합니다.

Gemma는 PC에서 실행하고 Orin의 마이크와 스피커를 사용합니다. [저장 이미지 분석](gemma/README.md#pc-준비)은 별도 모드입니다. 음성 명령으로 실시간 카메라나 로봇 제어가 시작되지는 않습니다.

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

## AI 폴더 안내

```text
AI/
├── gemma/                    # Gemma 대화·장면 이해
│   ├── README.md             # 모델 준비와 음성 시험
│   ├── start-mobi-gemma.cmd  # Windows Gemma 음성 시험 실행
│   ├── start-mobi-gemma-pc.cmd # PC 마이크·스피커로 음성 시험 (Orin 불필요)
│   ├── start-mobi-ros-pc.cmd # ROS 2 실행용 PC 준비 (Gemma 8081, Whisper, SSH 터널)
│   ├── inference/            # 4비트 모델과 Q 어댑터 실행
│   ├── dialogue/             # 대화 문맥과 질문 의도
│   ├── vision/               # 저장 사진의 인물·행동·위치 관측
│   ├── semantic/             # 질문에 필요한 관측 항목 선택
│   ├── voice/                # Whisper 음성 인식과 Typecast 합성
│   ├── integration/          # PC와 Orin 간 음성 통신
│   ├── configs/              # 모델·프로젝터·어댑터 해시
│   ├── experiments/          # 대화 문맥 유무 비교
│   └── tests/                # 문맥·관측·연결 검사
├── legacy/                   # 이전 구성과 연결 안내
│   ├── kanana/               # Windows 카나나 서버와 SSH 터널
│   └── qwen/                 # Orin Qwen 비전 서버
├── pc/                       # Whisper STT 서버
├── orin/                     # Orin 앱과 대시보드 (ROS 2 노드가 불러서 씀)
├── reports/                  # 전환 기록·학습 이력·성능 비교
└── README.md                 # 구성과 실행 순서
```

## 관련 문서

[모델 전환 기록](reports/model-migration.md) · [학습 이력](reports/gemma-training.md) · [비교 결과](reports/gemma-benchmark.md) · [월드모델 연동 규격](../rl_training/MODEL_SPEC.md)

ROS 2로 모비를 실행하는 방법은 [Orin 문서](orin/README.md)에 있습니다. [Kanana·Qwen 연결 안내](legacy/SETUP.md)는 예전 구성의 유지보수용이며, Gemma 실행에는 Kanana·Qwen 서버를 시작할 필요가 없습니다.
