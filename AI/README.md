# 모비 AI

대화·음성·영상 인식 실행 코드와 모델 실험 기록입니다.

## 실행 방법

처음 설치할 때는 [설치·설정 안내](SETUP.md)를 먼저 확인하세요. 아래 명령은 각 장비의 **저장소 최상위 폴더**에서 실행합니다.

**1. Windows PowerShell — 대화·음성 인식 서버**

```powershell
.\AI\start-mobi-pc.cmd
```

**2. Orin 터미널 1 — 영상 인식 서버**

```bash
bash AI/start-qwen.sh
```

**3. Orin 터미널 2 — ROS 2 실행**

```bash
bash ros2_ws/start-mobi-ros.sh enable_motion:=false conversation:=true
```

**4. Windows 브라우저 — [대시보드 열기](http://127.0.0.1:18090/)**

실행한 터미널은 열어 둡니다. 위 명령은 로봇 이동을 끄고 카메라와 대화를 확인합니다.

## 모델 현황

- **현재 실행:** Windows의 Kanana·Whisper, Orin의 Qwen3-VL·YOLO Pose.
- **전환 검토:** Gemma 멀티모달 모델. 현재 실행 구성에는 아직 반영하지 않았습니다.

## 상세 문서

- [설치·설정·문제 해결](SETUP.md)
- [모델 파일 위치와 공유 상태](../models/README.md)
- [Gemma 학습·평가 현황](reports/gemma-status.md)
- [Gemma VLM ↔ 월드모델 60D 연동 규격 (gemma_scene_v2)](../rl_training/MODEL_SPEC.md)
