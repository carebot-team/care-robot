# rl_training — 모비(Mobi) 월드모델 · 강화학습 학습 환경

**RTX 4060 (8GB VRAM, 팀 주력 학습 PC)** 에서 최고 성능의 월드모델·강화학습 모델을 학습하고, **Jetson Orin Nano 8GB** 배포용 **경량 ONNX/TensorRT 정책**으로 내보내는 학습 전용 폴더입니다.  
로컬 개발 PC(**GTX 1660 6GB**)에서도 동일한 코드베이스로 디버깅·스모크 테스트를 실행할 수 있도록 설정 프로파일(`configs/`)을 분리했습니다. `ros2_ws/` 바깥에 위치해 Orin 측 `colcon build`에 영향을 주지 않습니다.

## 폴더 구조

```text
rl_training/
├─ configs/
│  ├─ dev_1660.yaml     # 로컬 개발/디버그용 (GTX 1660 6GB, FP16, 소형 모델)
│  └─ train_4060.yaml   # 본 학습/증류용 (RTX 4060 8GB, BF16, STORM/DreamerV3-25M/TD-MPC2-19M)
├─ envs/                # Gymnasium / GPU 병렬 돌봄 POMDP · 소셜 내비게이션 환경
├─ world_model/         # STORM (Causal Transformer WM), DreamerV3 (RSSM), TD-MPC2 (Safe-MPPI)
├─ algorithms/          # PPO, Privileged Teacher-Student (RMA), RLPD / Cal-QL
├─ export/              # Decoder 제거 + Student ONNX 내보내기 (Orin TensorRT FP16 배포용)
└─ scripts/
   ├─ check_env.py              # CUDA / RL / ONNX 파이프라인 검증
   └─ setup_wsl_ros2_gazebo.sh  # WSL2 Ubuntu-24.04 ROS 2 Jazzy + Gazebo Harmonic 설치
```

## 1. 2-Tier GPU 학습 워크플로우 (1660 개발 ↔ 4060 풀스케일 학습)

| 구분 | 로컬 개발 (`configs/dev_1660.yaml`) | 팀 주력 학습 (`configs/train_4060.yaml`) |
|---|---|---|
| **대상 GPU** | GTX 1660 (6GB, Turing `sm_75`) | **RTX 4060 (8GB, Ada `sm_89`)** |
| **정밀도 / 최적화** | `float16` (`torch_compile: false`) | **`bfloat16` 네이티브 + `torch.compile: true`** |
| **병렬 환경** | `num_envs: 8` | `num_envs: 64` (벡터/MJX/Isaac Lab Headless) |
| **주력 모델 스펙** | 소형 STORM(`d_model=256`, `2L`) / TD-MPC2(`128`), Depth CNN off | **멀티모달 STORM(`d_model=512`, `4L`, `64x64 Depth CNN`)**, **DreamerV3-25M**, **TD-MPC2-19M (Safe-MPPI)** |
| **고급 기법** | 단위 검증 및 ONNX export 테스트 | **Privileged Teacher-Student (RMA) 증류 + RLPD(실기 로그 50% 혼합)** |

> **정밀도 자동 폴백 원칙**: 학습 스크립트는 `torch.cuda.is_bf16_supported()`를 확인하여, `train_4060.yaml`에서 `bfloat16`이 요청되더라도 `sm_75`(GTX 1660) 같은 미지원 GPU에서는 자동으로 `float16` 또는 `dev_1660.yaml`로 안전하게 폴백하도록 구현합니다.

## 2. Windows Python GPU 환경 활성화 및 검증

```powershell
cd d:\robotics\care-robot\rl_training
.\.venv\Scripts\Activate.ps1
python .\scripts\check_env.py
```

## 3. WSL2 (Ubuntu-24.04) ROS 2 Jazzy + Gazebo Harmonic 설치

Windows PowerShell 또는 WSL Ubuntu-24.04 터미널에서 실행합니다(`sudo` 비밀번호 입력 필요):

```bash
wsl -d Ubuntu-24.04 -- bash /mnt/d/robotics/care-robot/rl_training/scripts/setup_wsl_ros2_gazebo.sh
```
