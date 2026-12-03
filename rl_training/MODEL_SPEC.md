# 모비(Mobi) 월드모델 · 강화학습 모델 사양 및 하드웨어 통합 계약

> 브랜치: `feat/care_rl-world-model` (`care_interfaces` v1 및 `firmware/esp32_face/face/face_ui.h` 17종 표정 정합본)  
> 대상 시스템: **외부 서버/학습 PC (RTX 4070 Super 12GB: Qwen3-VL + Kanana 추론 및 본학습 / RTX 4060·GTX 1660 겸용)** ↔ **Jetson Orin Nano 8GB (STORM + TD-MPC2 + STT/TTS + 경량 비전 + ROS 2 Jazzy)** ↔ **STM32 · ESP32-S3 · Raspberry Pi · D435 · USB 마이크**

---

## 1. 선정된 월드모델 및 강화학습 알고리즘

| 구분 | 모델 / 알고리즘 | 적용 모듈 | 역할 및 선택 이유 |
|---|---|---|---|
| **월드모델 1 (주력)** | **STORM** *(Stochastic Transformer World Model)* | `care_emotion` (고수준 돌봄 · 감정 · 선제 대화 · 경계/돌발반응) | Causal Transformer + 이산 범주형 잠재변수(`stoch_dims x stoch_classes`) + **52차원 벡터(Qwen 9종·터치·발화·인원수·낯선사람·공간친숙도·WM 놀람도 `wm_surprise`·다방면 경계심 `caution`·사람별 친숙도·돌발소음/방향)** / `64x64` Depth CNN. 배포 시 Decoder를 제거하고 `prior_head`만 유지해 Orin에서 `< 10ms`, `< 150MB`로 **실시간 환경 낯섦(`KL surprise`)** 까지 동시 계산. |
| **월드모델 2 (연속 제어)** | **TD-MPC2** *(SimNorm + Constraint-Aware Safe-MPPI)* | `care_navigation` (소셜 접근), `care_hardware` (6축 서보 고도화) | 픽셀 복원(Decoder)이 없는 암묵적 잠재 동역학 모델. STORM의 경계도·감정(`caution`/`motion_style`/`tremble_intensity`)을 반영해 충돌·최소거리 위반 비용을 차감하며 자연스러운 연속 제어 수행. |
| **강화학습 1 (주력)** | **Imagination Actor-Critic** *(STORM 내장)* | `care_emotion` | 월드모델이 상상한 미래 잠재 궤적(`imagination_horizon=10~15`) 위에서 Symlog/Lambda-Return으로 11차원 행동(6종 의도 `SEEK_COVER_OR_COWER` 포함 + 거리·목각도·표현강도·속도배율 `speed_scale`)을 학습. |
| **강화학습 2 (기준선)** | **PPO** *(Stable-Baselines3)* | `envs/CareSimEnv` | 보상함수와 52차원 관측 / 11차원 행동 공간 검증용 고속 기준선. |
| **강화학습 3 (실기 개선)** | **RLPD-ready 익명 전이 로깅** | `ros2_bridge` → RTX 4070 Super / 4060 | Orin 운용 중 얼굴·음성 원본을 제외한 수치 전이 `(obs[52], action[11], reward_proxy, next_obs[52])`만 `.npz`로 저장해 추후 오프라인-온라인 혼합 미세조정 지원. |

---

## 2. 하드웨어 · ROS 2 노드 통합 계약 매트릭스 (`care_interfaces` v1 일치)

모든 토픽 이름·타입·QoS는 `docs/architecture.md` 4장(토픽 약속 v1)을 따릅니다.

| 하드웨어 / 보드 | 담당 ROS 2 패키지 | 주고받는 정식 토픽 (`care_interfaces` v1) | 주기 / QoS | 통합 및 안전 규칙 |
|---|---|---|---|---|
| **D435 카메라** (`Qwen3-VL`, `YOLO11n-pose`, `YuNet/SFace`, `HSEmotion`) | `care_perception` | `/perception/people` (`PersonArray`: `position`, `face_emotion`, `valence`, `action`)<br>`/perception/scene_context` (`std_msgs/String` JSON: `wave`/`sleepy`/`head_down`, `event`)<br>`/perception/fall` (`FallEvent`: `suspect` / `confirmed`, `position`) | People: 5 Hz<br>Scene: 변동 시 (depth 1)<br>Fall: 사건<br>**기본 QoS (`RELIABLE`, `VOLATILE`, depth 10)** | 카메라 드롭 시 블로킹 없이 `obs_age` 증가. `sleepy` 감지 시 선제 발화 억제(`ELDER_SLEEPY_QUIET`), `FallEvent.CONFIRMED`는 `delegate_confirmed_fall:=true` 시 기존 `fall_response.py`에 자동 양보 |
| **STM32 (Nucleo-F411RE)** (`MPR121`, `MPU-6050`) | `care_hardware` | `/hardware/touch` (`Touch`: `part="body"`, `gesture=tap/stroke/hold`)<br>`/hardware/body` (`BodyEvent`: `lifted` / `put_down` / `tilted`) | 사건<br>기본 QoS (depth 10) | **Priority 0 (최상위 안전)**: `lifted`/`tilted` 시 바퀴 즉시 정지 + 서보 토크 해제 + `surprised` 표정 |
| **ESP32-S3** (LVGL 17종 화면, 머리 터치) | `care_hardware` | 수신: `/hardware/touch` (`part="head"`)<br>송신: `/robot/expression` (`Expression`: `face[17종]`, `gesture[9종]`, `gaze[3종]`) | 바뀔 때<br>**`TRANSIENT_LOCAL` (depth 1)** | STORM `(mood, intensity, intimacy, caution)`으로 17종 표정 + 9종 몸짓(`flinch`, `cover_eyes`, `tremble` 포함) 제어 |
| **Raspberry Pi** (TurtleBot3 Waffle Pi + LiDAR) | `care_navigation` + `Nav2` | `/odom` (공간 친숙도 추적), `/scan` (표준 토픽)<br>송신: `/emotion/action` (`RobotAction`: `approach`/`patrol`/`stop`), `/speed_limit` (선택: 경계/경쾌 속도 배율)<br>수신: `/navigation/result` (`NavigationResult`) | 사건<br>기본 QoS (depth 10) | **Priority 2**: 최소 LiDAR 거리 `< 0.50m` 시 접근 차단 및 `stop`. 경계심(`caution >= 0.6`) 시 `hesitant` 속도 감속·멈칫·거리 유지(`>= 1.75m`) |
| **USB 마이크 & 스피커** (`Whisper`, `Kanana`, `Typecast`) | `care_interaction` | 수신: `/interaction/state` (`InteractionState`, **`TRANSIENT_LOCAL`**), `/interaction/heard` (`Utterance`)<br>송신: `/emotion/action` (`greet`/`check_on`), `/emotion/state` (`EmotionState`, 바뀔 때 + 1Hz) | 상태 변화 / 1 Hz | **Priority 3**: `speaking`/`listening`/`thinking` 중이거나 쿨다운(`< 2분`) 시 `greet` 억제. `/interaction/heard` 발화 감정(긍정/거절)을 상태벡터에 반영 |
| **STS3215 서보 6축** (목 2축, 양팔 각 2축) | `care_hardware` | `care_emotion`은 `/robot/expression` (`gesture`, `gaze`)으로 고수준 요청, 실제 각도/보간은 `care_hardware`가 실행 | 바뀔 때 (`TRANSIENT_LOCAL`) | 시뮬레이터 및 추후 `care_hardware` TD-MPC2 연동 시 목 각도 하드 클램핑(`yaw ±1.22 rad`, `pitch -0.44~0.61 rad`) 및 Slew-rate 제한 적용 |
