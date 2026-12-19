# 모비 AI

**모비의 차기 주력 AI는 Gemma 4 E4B IT입니다.** 한국어 대화를 Kanana에서 Gemma로 전환할 계획입니다. 현재 운영은 Kanana와 Qwen3-VL을 유지합니다.

| 구분 | 실행 경로 | 상태 |
| --- | --- | --- |
| [Gemma 독립 시험](gemma/README.md) | `.\AI\gemma\start-mobi-gemma.cmd` | 전환 전 검증용 |
| [Kanana 운영 경로](pc/README.md) | `.\AI\pc\start-mobi-pc.cmd` | 운영 및 복구 기준 |

[전환 계획](reports/model-migration.md) · [학습 이력](reports/gemma-training.md) · [비교 결과](reports/gemma-benchmark.md)

Gemma만 시험할 때는 아래 운영 절차를 실행하지 않습니다.

## AI 폴더 안내

```text
AI/
├── gemma/                    # 차기 주력 모델 독립 시험
│   ├── README.md             # 모델 준비와 음성 시험
│   ├── start-mobi-gemma.cmd  # Windows Gemma 음성 시험 실행
│   ├── inference/            # 4비트 모델과 Q 어댑터 실행
│   ├── dialogue/             # 대화 문맥과 질문 의도
│   ├── vision/               # 저장 사진의 인물·행동·위치 관측
│   ├── semantic/             # 질문에 필요한 관측 항목 선택
│   ├── voice/                # Whisper 음성 인식과 Typecast 합성
│   ├── integration/          # PC와 Orin 간 음성 통신
│   ├── configs/              # 모델·프로젝터·어댑터 해시
│   ├── experiments/          # 대화 문맥 유무 비교
│   └── tests/                # 문맥·관측·연결 검사
├── pc/                       # Windows 운영 서버
│   ├── README.md             # Kanana·Whisper 설치
│   ├── start-mobi-pc.cmd     # 대화·음성 인식 서버와 SSH 터널
│   ├── start-kanana.cmd      # Kanana 모델 실행
│   └── stt_server.py         # Whisper 음성 인식 서버
├── orin/                     # Jetson Orin 앱과 대시보드
│   ├── README.md             # 장치 설정과 문제 해결
│   ├── start-qwen.sh         # Qwen 비전 서버 실행
│   └── robot-start.sh        # 단독 앱 점검과 음성 시험
├── reports/                  # 전환 계획·학습 이력·성능 비교
└── README.md                 # 구성과 실행 순서
```

## 기존 운영 구성 실행 방법

처음 설치할 때는 [Windows 서버 설치](pc/README.md)와 [Orin 설정](orin/README.md)를 먼저 확인하세요. 아래 명령은 각 장비의 **저장소 최상위 폴더**에서 실행합니다.

**1. Windows PowerShell — 대화·음성 인식 서버**

```powershell
.\AI\pc\start-mobi-pc.cmd
```

**2. Orin 터미널 1 — 영상 인식 서버**

```bash
bash AI/orin/start-qwen.sh
```

**3. Orin 터미널 2 — ROS 2 실행**

```bash
bash ros2_ws/start-mobi-ros.sh enable_motion:=false conversation:=true
```

**4. Windows 브라우저 — [대시보드 열기](http://127.0.0.1:18090/)**

실행한 터미널은 열어 둡니다. 위 명령은 로봇 이동을 끄고 카메라와 대화를 확인합니다.

## 모델 현황

- **현재 실행:** Windows의 Kanana·Whisper, Orin의 Qwen3-VL·YOLO Pose.
- **차기 주력:** Gemma 4 E4B IT. Qwen3-VL의 실제 교체 시점은 별도로 정합니다.

v9e LoRA는 별도로 전달합니다. API 키, 얼굴 등록 데이터와 기억 DB는 각 장비에서 관리합니다.

## 상세 문서

- [Gemma 설치와 음성 시험](gemma/README.md)
- [Windows Kanana·Whisper 설치](pc/README.md)
- [Orin 설정과 문제 해결](orin/README.md)
- [모델 파일 위치와 공유 상태](../models/README.md)
- [Gemma 학습·평가 현황](reports/gemma-status.md)
- [Gemma VLM ↔ 월드모델 60D 연동 규격 (gemma_scene_v2)](../rl_training/MODEL_SPEC.md)
