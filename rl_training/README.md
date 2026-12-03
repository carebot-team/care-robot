# rl_training — 모비(Mobi) 월드모델 · 강화학습 개발 및 시뮬레이션

모비(Mobi)가 어르신의 상황·감정·이동을 기억하고 **언제 다가가고, 언제 말을 걸고, 낙상 시 어떻게 확인하러 갈지** 스스로 판단·제어하도록 훈련하는 **월드모델(World Model) + 강화학습(RL)** 패키지입니다.

- **빌드 분리 원칙**: Jetson Orin의 `ros2_ws/` (`colcon build`)에 무거운 PyTorch 학습 의존성이 섞이지 않도록 저장소 루트 아래 `rl_training/`에 독립 구성했습니다.
- **학습 ↔ 배포 분리**: 학습은 외부 GPU PC(**RTX 4060 본학습** / **GTX 1660 개발·검증**)에서 수행하고, Orin Nano 8GB에는 **Decoder를 제거한 경량 `.onnx` / TensorRT FP16 정책 파일 1개**만 배포합니다.
- 상세 모델 규격 및 하드웨어 토픽 계약: **[MODEL_SPEC.md](MODEL_SPEC.md)**

---

## 1. 한눈에 보는 작동 구조 (다른 모듈과의 연결)

카메라(YOLO)·터치·바퀴·카나나(LLM)는 각자 속도가 다르므로 **모두 멈춰 기다리지 않고(No All-Stop)**, **10 Hz 공용 화이트보드(`StateAggregator`)** 와 **4단계 안전 브레이크(`SafetyShield`)** 를 통해 맞물립니다.

```text
[D435 카메라 / YOLO] ──┐
[STM32 몸통터치/IMU] ──┼─▶ StateAggregator (10 Hz 비동기 화이트보드)
[ESP32 머리터치]     ──┤    · 40차원 정규화 상태벡터 (Qwen 동작·터치종류·발화감정 + obs_age 포함)
[RPi 터틀봇 / LiDAR] ──┤    · 64x64 로컬 깊이/점유 격자 (멀티모달 옵션)
[마이크 / 카나나 상태] ─┘
                                │
                                ▼
             ★ 월드모델(STORM / TD-MPC2) + 강화학습(Actor-Critic) ★
              · STORM: 과거 기억 요약 + 꿈속 상상(Imagination) 기반 행동 선택
              · TD-MPC2: 충돌/안전비용을 반영한 연속 주행·서보 계획 (Safe-MPPI)
                                │
                                ▼
             🛡️ SafetyShield (100% 고정 우선순위 안전 브레이크 + ESP32 17종 표정 매퍼)
              · 0순위: STM32 들림/기울기(>=35°) → 바퀴 정지 + 서보 토크 해제 (`surprised`)
              · 1순위: YOLO 낙상 (`FallEvent.CONFIRMED`는 `fall_response.py`에 자동 양보 가능)
              · 2순위: RPi LiDAR < 0.50m → 전진 차단 + 바퀴 정지
              · 3순위: 카나나 대화 중(`speaking/listening/thinking`) / 쿨다운(<2분) → 선제발화 잠금
              · 4순위: 목 서보 각도 클램핑 및 급격한 회전(Slew-rate) 제한
                                │
                                ▼
  care_interfaces v1 출력: /emotion/action · /robot/expression (17종 표정) · /emotion/state
```

### STORM 월드모델과 Actor-Critic 강화학습의 맞물림 원리
- **실행 시 (0.1초마다)**: `STORM`이 현재 센서와 과거 기억을 요약 코드로 압축하면 → `Actor(행동가)`가 즉시 행동(`WAIT`, `APPROACH_FRONT`, `KEEP_DISTANCE_OBSERVE`, `INITIATE_GREETING`, `CHECK_FALL_AROUND` + 연속 파라미터)을 선택합니다.
- **학습 시 (8스텝마다 1·2교시 교대 학습)**:
  1. **1교시 (`STORM` 학습)**: 실제 경험 기록을 보고 다음 상태와 보상을 맞히며 미래 예측 오차(`loss/wm_total`)를 줄입니다.
  2. **2교시 (`Actor-Critic` 학습)**: 시뮬레이터를 건드리지 않고, `STORM`이 머릿속으로 그려주는 **10~15스텝 가상 미래(꿈)** 속에서 `Critic`이 점수를 채점하고 `Actor`가 높은 점수의 행동을 선택하도록 업데이트합니다.

---

## 2. 폴더 구조

```text
rl_training/
├─ MODEL_SPEC.md                # 모델 사양 및 ROS 2 / STM32 / ESP32 / RPi / Mic 통합 계약서
├─ pyproject.toml               # Python 패키지 의존성 정의
├─ configs/
│  ├─ dev_1660.yaml             # 로컬 개발/스모크용 (GTX 1660 6GB, FP16, 30D 벡터)
│  └─ train_4060.yaml           # 팀 주력 본학습용 (RTX 4060 8GB, BF16, 64x64 Depth CNN 포함)
├─ common/
│  ├─ schema.py                 # 보드/센서별 패킷 스키마 및 30D 관측 / 9D 행동 규격
│  ├─ state_aggregator.py       # 비동기 다중 주기 화이트보드 + 지연 마스크(obs_age) 집계기
│  └─ safety_shield.py          # 0~4순위 안전 오버라이드 및 목 서보 중재기
├─ envs/
│  ├─ care_sim_env.py           # 초고속 2D 가상 거실 Gymnasium 환경 (인터랙티브 이벤트 지원)
│  └─ gazebo_care_env.py        # 3D Gazebo Harmonic + ROS 2 Jazzy 연동 Gymnasium 환경
├─ world_model/
│  ├─ storm.py                  # STORM (Causal Transformer WM + Imagination Actor-Critic + Deploy 래퍼)
│  └─ tdmpc2.py                 # TD-MPC2 (SimNorm 암묵적 동역학 + Safe-MPPI 플래너)
├─ algorithms/
│  ├─ train_storm.py            # STORM 월드모델 + 강화학습 통합 학습 스크립트
│  └─ train_ppo.py              # Stable-Baselines3 PPO 비교 기준선 학습 스크립트
├─ export/
│  └─ export_onnx.py            # Decoder 제거 후 Jetson Orin용 정적 ONNX 추출 및 오차 검증
├─ ros2_bridge/
│  └─ care_policy_node.py       # Orin/Gazebo 겸용 ROS 2 Jazzy 정책 노드 (Shadow Mode + RLPD 로깅)
├─ gazebo/
│  ├─ worlds/mobi_living_room.sdf   # 자체 완결형 3D 거실 + 모비 + 어르신(90° 낙상 연출) 월드
│  ├─ config/ros_gz_bridge.yaml     # Gazebo Harmonic <-> ROS 2 Jazzy 토픽 브리지 설정
│  └─ launch_mobi_gazebo.sh         # 3D Gazebo + 브리지 원클릭 실행 스크립트
├─ scripts/
│  ├─ check_env.py              # GPU CUDA (FP32/FP16) 및 ONNX 런타임 점검
│  ├─ visualize_sim.py          # 실시간 2D 시뮬레이터 뷰어 (웹 브라우저 / Tkinter / GIF)
│  ├─ train_gazebo_demo.py      # 3D Gazebo 실시간 STORM 학습 데모
│  └─ setup_wsl_ros2_gazebo.sh  # Ubuntu 24.04 (WSL2) ROS 2 Jazzy + Gazebo + 통합 venv 설치
└─ tests/
   ├─ test_pipeline.py          # 스키마, SafetyShield, 2D 환경, STORM/TD-MPC2, ONNX 테스트
   └─ test_gazebo_pipeline.py   # 3D SDF/브리지, LF 줄바꿈, Gazebo 환경 및 스모크 학습 테스트
```

---

## 3. 환경 설치 및 실행 방법

모든 명령은 저장소 루트(`care-robot/`) 기준입니다.

### 3.1 Windows GPU 파이썬 환경 설치 (`uv`)

```powershell
uv venv rl_training\.venv --python 3.11
uv pip install --python rl_training\.venv\Scripts\python.exe torch torchvision --index-url https://download.pytorch.org/whl/cu124
uv pip install --python rl_training\.venv\Scripts\python.exe gymnasium stable-baselines3 numpy scipy pyyaml einops tqdm tensorboard onnx onnxruntime onnxscript pillow pytest
uv pip install --python rl_training\.venv\Scripts\python.exe --reinstall torch torchvision --index-url https://download.pytorch.org/whl/cu124

# 설치 및 GPU/ONNX 검증
rl_training\.venv\Scripts\python.exe rl_training\scripts\check_env.py
```

### 3.2 실시간 2D 인터랙티브 시뮬레이터 보기

```powershell
rl_training\.venv\Scripts\python.exe rl_training\scripts\visualize_sim.py --mode web --port 8095
```
- 브라우저에서 **`http://127.0.0.1:8095`** 접속 → 지도 클릭으로 어르신 이동, **낙상 발생 / STM32 들어올림 / 터치** 버튼 테스트 및 정책(`Smart Demo`, `STORM`, `PPO`, `Random`) 실시간 전환 가능 (`--mode tk` 데스크톱 창, `--save-gif out.gif` 저장도 지원)

### 3.3 2D 고속 학습 (`CareSimEnv`) 및 Orin 배포용 ONNX 변환

| 구분 | 로컬 개발·스모크 (`GTX 1660 6GB`) | 팀 주력 본학습 (`RTX 4060 8GB`) |
|---|---|---|
| **설정 파일** | `rl_training/configs/dev_1660.yaml` | `rl_training/configs/train_4060.yaml` |
| **자동 정밀도** | `float16` (`sm_75` 자동 폴백) | **`bfloat16` 네이티브 (`sm_80+`) + `torch.compile`** |
| **관측 / 크기** | 40차원 벡터, `d_model=256`, `16x16` 잠재변수 | 40차원 + **`64x64` Depth CNN**, `d_model=512`, `32x32` 잠재변수 |

```powershell
# 1) STORM 학습 (개발 PC는 dev_1660.yaml, 4060 학습 PC는 train_4060.yaml 지정)
rl_training\.venv\Scripts\python.exe rl_training\algorithms\train_storm.py `
  --config rl_training\configs\train_4060.yaml --total-steps 200000 `
  --log-dir rl_training\runs\storm --save-path rl_training\checkpoints\storm_latest.pt

# 2) Decoder를 제거한 Orin 배포용 정적 ONNX 추출 및 오차 검증
rl_training\.venv\Scripts\python.exe rl_training\export\export_onnx.py `
  --checkpoint rl_training\checkpoints\storm_latest.pt `
  --output rl_training\checkpoints\storm_policy.onnx

# 3) TensorBoard 학습 곡선 확인 (http://localhost:6006)
rl_training\.venv\Scripts\tensorboard.exe --logdir rl_training\runs
```

---

## 4. 3D Gazebo Harmonic + ROS 2 Jazzy 실시간 시뮬레이션 (WSL2 Ubuntu 24.04)

> **참고**: WSL2 설치 시 C 드라이브 여유 공간이 최소 15GB 이상 필요하며, 부족할 경우 `wsl --manage Ubuntu-24.04 --move D:\WSL\Ubuntu-24.04`로 가상 디스크를 여유 드라이브로 옮긴 뒤 진행하세요.

```powershell
# 1) [최초 1회] ROS 2 Jazzy + Gazebo Harmonic + 통합 CUDA venv(~/mobi_wsl_venv) 설치
wsl -d Ubuntu-24.04 -- bash /mnt/d/robotics/care-robot/rl_training/scripts/setup_wsl_ros2_gazebo.sh

# 2) [터미널 1] 3D 거실 월드 + ROS 2 브리지 실행 (화면이 검으면 뒤에 --software-gl 추가)
wsl -d Ubuntu-24.04 -- bash /mnt/d/robotics/care-robot/rl_training/gazebo/launch_mobi_gazebo.sh

# 3) [터미널 2] 3D Gazebo 안에서 실시간 STORM 월드모델 + 강화학습 실행
#    (2D에서 미리 학습한 체크포인트가 있으면 --resume 으로 이어서 빠른 적응 가능!)
wsl -d Ubuntu-24.04 -- bash -lc "source /opt/ros/jazzy/setup.bash && export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST && source ~/mobi_wsl_venv/bin/activate && python /mnt/d/robotics/care-robot/rl_training/scripts/train_gazebo_demo.py --backend ros2 --total-steps 1000 --print-every 10"
```

---

## 5. 자동 테스트 검증 (`pytest`)

```powershell
rl_training\.venv\Scripts\python.exe -m pytest rl_training\tests -v
```
- 비동기 화이트보드 지연 마스크, `care_interfaces` v1 입출력 정합성(Qwen `Person.action` · `Touch.gesture` · `/interaction/heard` · ESP32 17종 표정 · `fall_response.py` 양보), `SafetyShield` 0~4순위 개입, 2D/3D 환경, STORM/TD-MPC2 CUDA 학습, ONNX 변환 수치 일치(`max_abs_diff < 1e-4`), WSL 스크립트 LF 줄바꿈까지 총 **14개 테스트**를 자동 검증합니다.

---

## 6. 팀 협업 개선 권고 사항 (풍부한 감정 표현을 위한 Qwen · Kanana · `care_interfaces` 제안)

`rl_training/` 측(`schema.py`, `state_aggregator.py`, `safety_shield.py`, `care_policy_node.py`)은 최신 `main`의 **`care_interfaces` v1** 및 **ESP32 17종 표정(`firmware/esp32_face/face/face_ui.h`)** 에 맞춰 100% 정렬을 완료했습니다.  
추가로 **`origin/AI`의 Qwen(`people_utils.py`) 및 Kanana(`conversation.py` / `robot_runtime.py`)** 와 연동해 모비가 더 풍부하고 자연스러운 감정을 표현할 수 있도록 아래 **4가지 개선안**을 팀에 제안합니다. *(공용 `.msg` 변경은 팀 합의 후 반영)*

### 1순위 (필수): `care_interaction/conversation.py` → Kanana 입력에 `/emotion/state` 반영
- **현재 상태**: `docs/architecture.md`에는 `/emotion/state` (`EmotionState`: `mood`, `intensity`, `intimacy`)를 말투에 사용한다고 명시되어 있으나, `conversation.py`가 `/emotion/state`를 아직 구독하지 않아 Kanana 입력에 모비의 기분·친밀도가 들어가지 않습니다. 이로 인해 ESP32 얼굴·몸짓(예: 하트 눈 `love`, 시무룩함 `sulky`)과 Kanana 말투가 따로 노는 문제가 생깁니다.
- **권고 변경**:
  1. `conversation.py`에 `/emotion/state` 구독 추가
  2. `slm_line()`(Kanana 프롬프트)의 기존 `[참고]` 태그에 모비의 기분·친밀도 한 줄 추가 *(v6 LoRA 호환성 유지)*:
     - 예: `[참고] 지금 너는 어르신과 매우 친하고 기분이 들떠 있어(친밀도 0.8). 반갑고 다정하게 말해.`
  3. `care_emotion`의 STORM 정책이 선제 발화(`RobotAction.GREET`)를 지휘할 때는 `conversation.py` 실행 파라미터를 **`proactive:=false`** 로 두어 중복 발화 방지

### 2순위 (강력 추천): `RobotAction.GREET`에 발화 이유(`reason`) 전달
- **현재 상태**: `conversation.py`는 `RobotAction.GREET`를 받으면 이유를 알 수 없어 무조건 `opener="appear"`(첫인사)로 고정 발화합니다. 어르신 옆에 오래 함께 있다가 위로·감사·오랜 침묵 깨기 용도로 말을 걸어도 매번 *"안녕하세요! 오늘 기분은 어떠세요?"*가 반복됩니다.
- **권고 변경**:
  - `RobotAction.msg`에 `string reason` (`appear` / `comfort` / `touched` / `silence` / `memory`) 추가를 팀 합의로 검토 *(우리 `safety_shield.py`는 이미 상황별 `greet_reason`을 계산해 두고 있습니다)*
  - `.msg` 변경 전 임시 대안으로는 `conversation.py`가 구독한 `/emotion/state`의 `mood`가 `worried`/`sulky`일 때 `opener="sad"` 등으로 분기

### 3순위 (인식 품질 향상): Qwen(`people_utils.py`) 출력 확장 및 지연 완화
- **현재 상태**:
  1. Qwen `ACTIONS`가 6종(`smile`, `cover_face`, `hug`, `clap`, `none`, `other`)뿐이라 돌봄 핵심 상황인 **졸림/피곤(`sleepy`)**, **손짓 호출(`wave`)**, **고개 숙임(`head_down`)** 이 모두 `other`로 묻히며, 이미 생성 중인 `event` 문장도 버려집니다.
  2. Qwen 4~5초 주기 × 5회 다수결(`VOTE_FRAMES=5`)로 표정 확정에 **15~25초**가 걸려 STORM의 즉각적인 공감 반응이 둔해집니다.
  3. `Person.msg`에 긍정/부정(`valence`)만 있고 활력도(`arousal`)가 없어 차분한 기쁨(`happy`)과 신남(`excited`) 구분이 제한적입니다.
- **권고 변경**:
  - `Person.msg`의 `valence`(HSEmotion 1초 주기)는 다수결 지연 없이 실시간 발행 유지 (STORM 시계열이 자체 스무딩 수행)
  - 추후 `care_interfaces` v2 논의 시 Qwen `ACTIONS`에 `wave`, `sleepy`, `head_down` 추가 및 `Person.arousal` 검토

### 4순위 (운영 안정성): `care_emotion/fall_response.py`와의 역할 분담
- `origin/AI`에 이미 규칙 기반 `fall_response.py`가 `/emotion/action`과 `/robot/expression`을 발행 중입니다.
- 우리 `care_policy_node.py`는 기본값 **`delegate_confirmed_fall:=true`** 로 설정해 `FallEvent.CONFIRMED` 구간에서는 `fall_response.py`에 제어권을 자동 양보하고, 평상시 돌봄·접근·순찰·선제대화·17종 표정/몸짓 표현을 전담하도록 충돌을 원천 차단했습니다.

