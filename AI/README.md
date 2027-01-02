# 모비 AI · Gemma 4 E4B IT

모비의 한국어 대화와 시각적 장면 이해에는 **Gemma 4 E4B IT 하나를 사용합니다.** 음성 인식은 Whisper, 음성 합성은 Orin 안의 Supertonic 3이 담당합니다. ROS 2 실행에서 PC와 끊기면 Orin의 [예비 모델](orin/README.md#연결이-끊겼을-때)이 대신합니다.

## 음성 대화 시작

처음에는 [Gemma 설치 및 장치 설정](gemma/README.md)에 따라 PC의 모델 파일과 Orin의 음성 장치를 준비하세요. 설정을 마친 Windows PowerShell에서 저장소 최상위 폴더로 이동해 실행합니다.

```powershell
.\AI\gemma\start-mobi-gemma.cmd
```

“모비야”라고 부르면 안내 후 질문을 듣습니다. “모비야, 오늘 뭐 할까?”처럼 한 번에 말해도 됩니다. 대화 중에는 호출 없이 이어서 말할 수 있고 15초간 발화가 없으면 호출 대기로 돌아갑니다. 대기 중에도 오린 마이크와 PC Whisper가 작동합니다. 호출어가 없는 대기 발화는 Gemma에 전달하지 않습니다. 대화 횟수 제한은 없습니다. 대화 중 “그만” 또는 “종료”라고 말하거나 대기 중 “모비야, 종료”라고 말하세요. 또는 PC에서 `Ctrl+C`를 누르면 종료합니다.

Gemma는 PC에서 실행하고 Orin의 마이크와 스피커를 사용합니다. [저장 이미지 분석](gemma/README.md#pc-준비)은 별도 모드입니다. 음성 명령으로 실시간 카메라나 로봇 제어가 시작되지는 않습니다.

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
