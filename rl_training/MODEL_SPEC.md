# 모비(Mobi) 월드모델 · 강화학습 모델 사양 및 하드웨어 통합 계약

> 브랜치: `feat/care_rl-world-model`  
> 대상 시스템: **외부 GPU PC (GTX 1660 개발 / RTX 4060 본학습)** → **Jetson Orin Nano 8GB (ROS 2 Jazzy)** ↔ **STM32 · ESP32-S3 · Raspberry Pi · D435 · USB 마이크**

---

## 1. 선정된 월드모델 및 강화학습 알고리즘

| 구분 | 모델 / 알고리즘 | 적용 모듈 | 역할 및 선택 이유 |
|---|---|---|---|
| **월드모델 1 (주력)** | **STORM** *(Stochastic Transformer World Model)* | `care_emotion` (고수준 돌봄 · 능동 낙상 확인) | Causal Transformer + 이산 범주형 잠재변수(`stoch_dims x stoch_classes`) + 30차원 벡터 / `64x64` Depth CNN 멀티모달 인코더. RNN보다 **장기 에피소드 기억(대화 경과시간, 시야 이탈 시간)**에 강하며, 배포 시 **Decoder를 제거**해 Orin에서 `< 10ms`로 추론. |
| **월드모델 2 (연속 제어)** | **TD-MPC2** *(SimNorm + Constraint-Aware Safe-MPPI)* | `care_navigation` (소셜 접근), `care_hardware` (서보 제어) | 픽셀 복원(Decoder)이 없는 암묵적 잠재 동역학 모델. 추론 시 MPPI로 미래 경로를 샘플링하면서 **충돌·최소거리 위반 비용**을 직접 차감하여 안전한 연속 제어 수행. |
| **강화학습 1 (주력)** | **Imagination Actor-Critic** *(STORM 내장)* | `care_emotion` | 월드모델이 상상한 미래 잠재 궤적(`imagination_horizon=10~15`) 위에서 Symlog/Lambda-Return으로 Actor와 Critic을 동시 학습. |
| **강화학습 2 (기준선)** | **PPO** *(Stable-Baselines3)* | `envs/CareSimEnv` | 보상함수와 관측/행동 공간 검증용 고속 기준선 및 Privileged Teacher 검증용. |
| **강화학습 3 (실기 개선)** | **RLPD-ready 익명 전이 로깅** | `ros2_bridge` → RTX 4060 | Orin 운용 중 얼굴·음성 원본을 제외한 수치 전이 `(obs, depth_grid, action, reward_proxy, next_obs, done)`만 `.npz`로 저장해 추후 오프라인-온라인 혼합 미세조정 지원. |

---

## 2. 하드웨어 · ROS 2 노드 통합 계약 매트릭스

모비의 모든 비동기 센서/액추에이터는 **10 Hz 고정 틱 화이트보드(`StateAggregator`)** 로 수렴하고, **ONNX/TensorRT 정책**의 출력은 반드시 **4단계 우선순위 `SafetyShield`** 를 거쳐 하달됩니다.

| 하드웨어 / 보드 | 담당 ROS 2 패키지 | 주고받는 데이터 | 주기 / QoS | 통합 및 안전 규칙 |
|---|---|---|---|---|
| **D435 카메라** (`YOLO11n-pose`, `YuNet/SFace`, `HSEmotion`) | `care_perception` | `/perception/person` (거리, 방위각, 신뢰도, 표정)<br>`/perception/fall` (`fall_prob`, `torso_angle`, `fall_hold_sec`)<br>`/perception/depth_grid` (`1x64x64` 로컬 깊이 격자) | 10~15 Hz<br>Person/Grid: `BEST_EFFORT(1)`<br>Fall: `RELIABLE + TRANSIENT_LOCAL` | 카메라 일시 드롭 시에도 대기하지 않고 `obs_age_sec` / `fall_age_sec`를 증가시켜 모델이 시야 이탈을 인지 |
| **STM32 (Nucleo-F411RE)** (`MPR121`, `MPU-6050`) | `care_hardware` | `/hardware/touch` (`body_touch`)<br>`/hardware/imu` (`tilt_deg`, `is_lifted`) | IMU 50 Hz / 터치 이벤트<br>`RELIABLE(10)` | **Priority 0 (최상위 안전)**: 들어 올림(`is_lifted`) 또는 기울기 `>= 35°` 시 바퀴 즉시 정지 + 서보 토크 해제 |
| **ESP32-S3** (LVGL 화면, 머리 터치) | `care_hardware` | 수신: `head_touch`<br>송신: `/emotion/state` (표정 번호) | 이벤트 / 상태 변화 시<br>`RELIABLE + TRANSIENT_LOCAL` | STM32/낙상 경보 발생 시 표정을 `ALERT` 또는 `WORRIED`로 강제 전환 |
| **Raspberry Pi** (TurtleBot3 Waffle Pi + LiDAR) | `care_navigation` + `Nav2` | `/odom` (`lin_vel`, `ang_vel`)<br>`/scan` (`min_lidar_dist`, 좌/전/우 3섹터)<br>액션: `NavigateToPose` | 10~20 Hz<br>센서: `BEST_EFFORT(1)` | **Priority 2**: 전방/최소 LiDAR 거리 `< 0.50m`일 때 전진 접근 차단 및 바퀴 정지 |
| **USB 마이크 & 스피커** (`Whisper/Moonshine`, `Kanana`, `Typecast`) | `care_interaction` | `/interaction/context` (`is_speaking`, `is_listening`, `since_last_chat_min`)<br>수신: `/emotion/action` (선제 발화 트리거) | 상태 변화 / 1~2 Hz<br>`RELIABLE(5)` | **Priority 3**: 말하기/듣기 중이거나 대화 쿨다운(`< 2.0분`) 동안은 선제 발화 억제 (단, 어르신 발화 응답은 비차단) |
| **STS3215 서보 6축** (목 2축, 양팔 각 2축) | `care_hardware` | 목표각(`neck_yaw`, `neck_pitch`), 팔 제스처 표현 강도 | 20~30 Hz | 목 각도 하드 클램핑(`yaw ±1.22 rad`, `pitch -0.44~0.61 rad`) + 틱당 최대 변화량(`0.18 rad`) Slew-rate 제한 |
