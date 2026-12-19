# 모비 프로젝트 전체 모델

모비의 목표 구성은 **대화·장면 이해 1종, 음성 2종, 신체·얼굴·표정 인식 4종, 월드모델 2종**입니다. 아래 9종은 외부 음성 합성 서비스와 학습 중인 모델을 포함합니다. 각 실행 모드에서 사용하는 모델은 서로 다릅니다.

| 번호 | 영역 | 모델 | 모비에서 하는 일 | 실행 위치·연결 상태 |
| ---: | --- | --- | --- | --- |
| 1 | 대화·시각 | [Gemma 4 E4B IT](../AI/gemma/README.md) | 한국어 질문에 답하고 장면 속 사람·행동·물체 관계를 설명 | Windows PC · Q4_K_M + Q LoRA |
| 2 | 음성 인식 | [Whisper small](../AI/gemma/voice/stt.py) | 마이크 음성을 한국어 텍스트로 변환 | Orin 마이크 → PC의 faster-whisper |
| 3 | 음성 합성 | [Typecast SSFM v30](../AI/gemma/voice/orin_peer.py) | 답변을 음성으로 합성 | Orin에서 외부 API 호출 후 스피커 재생 |
| 4 | 신체 관측 | [YOLO11n-Pose](../AI/orin/pose_tensorrt_test.py) | 사람과 관절 위치를 검출해 [낙상 판단](../AI/orin/pose_fall_runtime.py)에 제공 | Orin · TensorRT |
| 5 | 얼굴 검출 | [YuNet](../AI/orin/face_identity.py) | 화면에서 얼굴 영역과 특징점 검출 | Orin · OpenCV |
| 6 | 인물 식별 | [SFace](../AI/orin/face_identity.py) | 얼굴 특징을 등록된 프로필과 비교 | Orin · OpenCV |
| 7 | 표정 인식 | [HSEmotion](../AI/orin/face_emotion.py) | 얼굴 이미지에서 표정별 점수 추정 | Orin · `enet_b0_8_va_mtl` |
| 8 | 월드모델 | [STORM](../rl_training/world_model/storm.py) | 관측 이력으로 상태 변화를 예측하고 상위 행동 후보 평가 | 학습 중 · Orin 연동은 입력 단계까지 |
| 9 | 월드모델·연속 제어 | [TD-MPC2](../rl_training/world_model/tdmpc2.py) | 짧은 시간의 상태 변화와 비용을 예측해 연속 행동 후보 비교 | 프로젝트 설계에 포함 · 학습 가중치 연동 전 |

## 모델 간 연결

- **대화** — Whisper가 받아쓴 질문을 Gemma가 처리하고 Typecast가 답변을 읽습니다.
- **관측** — Gemma의 장면 해석과 신체·얼굴 관측은 출처와 시각을 구분합니다. 표정 점수는 사람의 실제 감정을 확정하는 값으로 쓰지 않습니다.
- **상태와 행동** — [StateAggregator](../rl_training/common/state_aggregator.py)가 관측을 모읍니다. [월드모델 설계](../rl_training/MODEL_SPEC.md)에서 STORM의 Actor-Critic은 상위 행동을, TD-MPC2는 연속 제어를 담당합니다. [SafetyShield](../rl_training/common/safety_shield.py)는 행동에 안전 제약을 적용합니다.

Gemma의 이미지 프로젝터와 LoRA는 1번의 구성 파일입니다. STORM 내부의 Actor-Critic, 상태 집계 코드, 안전 규칙도 별도 모델 수에 더하지 않습니다. PPO는 학습 비교용 기준선입니다.

## 모델 파일과 실행

가중치는 Git에 포함하지 않습니다. [Gemma 파일명과 SHA-256](../AI/gemma/configs/weights.json) · [실행 안내](../AI/README.md) · [월드모델 학습 및 검증](../rl_training/README.md)
