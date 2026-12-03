# STORM 월드모델 학습 파일 드롭인 폴더

AI 담당자가 STORM 월드모델 학습 파일을 넘겨주면 **이 폴더에 파일을 넣기만 하면** 바로 시뮬레이션에 연동됩니다. (`colcon build` 재빌드 불필요!)

## 1. 파일 넣는 방법 (자동 인식)

아래 중 해당하는 형식의 파일을 이 폴더(`gazebo_world/ros2_pkg/lidar_wander/models/storm/` 또는 `STORM_MODEL_DIR`로 지정한 폴더)에 복사하세요:

| 파일 형식 | 파일명 예시 | 동작 방식 |
|---|---|---|
| **TorchScript** (가장 권장) | `storm_model.ts` 또는 `storm.pt` | 모델 구조 의존성 없이 즉시 GPU/CPU 추론 |
| **ONNX** | `storm_model.onnx` | `onnxruntime` 기반 즉시 추론 |
| **PyTorch STORM 체크포인트** | `world_model.pth` + `agent.pth` (또는 단일 `storm_checkpoint.pt`) | 표준 STORM (`32x32` categorical latent + Causal Transformer + Actor) 자동 로드 |
| **커스텀 아키텍처 플러그인** | `custom_adapter.py` + 체크포인트 파일 | AI 담당자가 STORM 레이어를 커스텀한 경우 `STORMInference` 클래스로 100% 호환 |

## 2. 바로 실행하기

```bash
# 1) Gazebo + TurtleBot3 Waffle + STORM 낙상 대응 제어기 통합 실행
ros2 launch lidar_wander fall_sim.launch.py

# 2) 다른 터미널에서 사람 낙상 시뮬레이션 발생 (예: 벽 너머 안방에서 쓰러짐!)
ros2 run lidar_wander trigger_fall --room bedroom1

# 3) 시뮬레이션 도중 새 STORM 파일을 넣었을 때 재시작 없이 핫리로드
ros2 service call /reload_storm_model std_srvs/srv/Trigger "{}"
```

## 3. AI 담당자 커스텀 모델용 `custom_adapter.py` 템플릿 (필요 시)

AI 담당자가 표준과 다른 입력/출력 구조로 STORM을 학습했다면, 이 폴더에 `custom_adapter.py`를 만들고 아래 인터페이스만 맞추면 됩니다:

```python
import os, torch

class STORMInference:
    def __init__(self, model_dir: str, config: dict):
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        # 예: self.model = MyStormModel(...).to(self.device)
        # self.model.load_state_dict(torch.load(os.path.join(model_dir, "world_model.pth")))
        # self.model.eval()

    def reset(self):
        # 에피소드/낙상 이벤트 변경 시 KV 캐시나 hidden state 초기화
        pass

    def act(self, obs: dict) -> tuple[float, float]:
        # obs["image"]    : np.ndarray float32 (3, 64, 64), [0, 1] RGB
        # obs["lidar"]    : np.ndarray float32 (36,), [0, 1] 정규화 360도 LiDAR
        # obs["goal_vec"] : np.ndarray float32 (4,) = [dist_norm, sin(err), cos(err), is_fall]
        # 반환: (linear_x [m/s], angular_z [rad/s])
        return 0.20, 0.0
```
