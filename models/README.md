# 모비 프로젝트 전체 모델

모비의 모델은 모두 12종입니다. **대화·장면 이해 1종, 음성 2종, 신체·얼굴·표정 인식 4종, 월드모델 2종**이 기본이고, PC나 인터넷과 끊기면 **예비 모델 3종**이 대신합니다. 지금 쓰는 것은 11종이고, TD-MPC2는 연결 코드까지 만들었고 Orin 시험이 남았습니다. Typecast는 외부 음성 합성 서비스입니다.

## 모델 관계도

### 전체 구조

![PC의 Gemma와 Whisper, 인터넷의 Typecast와 날씨 API가 공유기를 거쳐 Orin과 이어지고, 끊기면 Orin의 Kanana, SenseVoice, Supertonic이 대신합니다.](images/model-map-overall.png)

### 카메라 모델

얼굴과 낙상은 Orin이, 행동과 장면은 PC의 Gemma가 봅니다. 표정은 둘이 함께 봅니다.

![D435 카메라 영상을 얼굴, 표정, 낙상, 행동과 장면 네 가지로 나눠 봅니다.](images/model-map-camera.png)

PC와 끊기면 누구인지 알아보기와 낙상 감지는 그대로 되고, 행동과 장면 보기는 멈춥니다. 표정은 Gemma가 확인하지 못해 `unknown`이 됩니다.

### 월드모델이 받는 60칸

![Gemma가 채우는 16칸은 행동 9, 사람 4, 주변 3이고, Orin이 채우는 44칸은 사람과 표정 10, 낙상 4, 움직임과 장애물 9, 터치 4, 대화와 소리 8, 모비 마음 8, Gemma 답이 새것인지 1입니다.](images/model-map-60-inputs.png)

칸 순서는 [`state_aggregator.py`](../rl_training/common/state_aggregator.py)의 `build_observation()`에 있습니다. 그림 원본은 [`images/model-map.html`](images/model-map.html)입니다.

## 모델 목록

| 번호 | 영역 | 모델 | 모비에서 하는 일 | 실행 위치·연결 상태 |
| ---: | --- | --- | --- | --- |
| 1 | 대화·시각 | [Gemma 4 E4B IT](../AI/gemma/README.md) | 한국어 질문에 답하고 장면 속 사람·행동·물체 관계를 설명 | Windows PC · Q4_K_M + Q LoRA |
| 2 | 음성 인식 | [Whisper small](../AI/pc/stt_server.py) | 마이크 음성을 한국어 텍스트로 변환 | Orin 마이크 → PC의 faster-whisper |
| 3 | 음성 합성 | [Typecast SSFM v30](../AI/gemma/voice/orin_peer.py) | 답변을 음성으로 합성 | Orin에서 외부 API 호출 후 스피커 재생 |
| 4 | 신체 관측 | [YOLO11n-Pose](../AI/orin/pose_tensorrt_test.py) | 사람과 관절 위치를 검출해 [사람 번호 붙이기(MOT)](../AI/orin/person_mot.py)와 [낙상 판단](../AI/orin/pose_fall_runtime.py)에 제공 | Orin · TensorRT |
| 5 | 얼굴 검출 | [YuNet](../AI/orin/face_identity.py) | 화면에서 얼굴 영역과 특징점 검출 | Orin · OpenCV |
| 6 | 인물 식별 | [SFace](../AI/orin/face_identity.py) | 얼굴 특징을 등록된 프로필과 비교 | Orin · OpenCV |
| 7 | 표정 인식 | [HSEmotion](../AI/orin/face_emotion.py) | 얼굴 이미지에서 표정별 점수 추정 | Orin · `enet_b0_8_va_mtl` |
| 8 | 월드모델 | [STORM](../rl_training/world_model/storm.py) | 관측 이력으로 상태 변화를 예측하고 상위 행동 후보 평가 | Orin · ONNX Runtime · [`mobi-face.sh`](../AI/orin/README.md)로 켬 · 이동 명령은 시험용 토픽으로만 보냄 |
| 9 | 월드모델·연속 제어 | [TD-MPC2](../rl_training/world_model/tdmpc2.py) | 짧은 시간의 상태 변화와 비용을 예측해 연속 행동 후보 비교 | Orin 연결 코드 있음 · 모델 파일을 바꾸면 켜짐 ([내보내는 방법](../rl_training/README.md#storm과-td-mpc2를-함께-내보내기)) · Orin 시험 전 |
| 10 | 예비 대화 | [Kanana 1.3B](../AI/orin/backup-model.sh) | PC와 끊기면 Gemma 대신 대화 (화면은 보지 못함) | Orin · Q4_K_M · llama.cpp |
| 11 | 예비 음성 인식 | [SenseVoice](../AI/orin/backup_ear.py) | PC와 끊기면 Whisper 대신 받아쓰기 | Orin |
| 12 | 예비 음성 합성 | [Supertonic 3](../AI/orin/backup_voice.py) | 인터넷과 끊기면 Typecast 대신 말하기 | Orin · Sarah 목소리 |

## 모델 간 연결

- **대화** — Whisper가 받아쓴 질문을 Gemma가 처리하고 Typecast가 답변을 읽습니다. 끊겼을 때 바뀌는 기능은 [연결이 끊겼을 때](../AI/orin/README.md#연결이-끊겼을-때)에 있습니다.
- **관측** — Gemma의 장면 해석과 신체·얼굴 관측은 출처와 시각을 구분합니다. 표정 점수는 사람의 실제 감정을 확정하는 값으로 쓰지 않습니다.
- **상태와 행동** — [StateAggregator](../rl_training/common/state_aggregator.py)가 관측을 모읍니다. [월드모델 설계](../rl_training/MODEL_SPEC.md)에서 STORM의 Actor-Critic은 상위 행동을, TD-MPC2는 연속 제어를 담당합니다. [SafetyShield](../rl_training/common/safety_shield.py)는 행동에 안전 제약을 적용합니다.

Gemma의 이미지 프로젝터와 LoRA는 1번의 구성 파일입니다. STORM 내부의 Actor-Critic, 상태 집계 코드, 안전 규칙도 별도 모델 수에 더하지 않습니다. PPO는 학습 비교용 기준선입니다.

## 모델 파일과 실행

가중치는 Git에 포함하지 않습니다. [Gemma 파일명과 SHA-256](../AI/gemma/configs/weights.json) · [실행 안내](../AI/README.md) · [월드모델 학습 및 검증](../rl_training/README.md)
