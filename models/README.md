# models

AI 모델 파일을 두는 폴더입니다. 모델 파일은 git에 넣지 않습니다(`.gitignore`).

## 받는 방법

2026-12-10 기준 `AI` 브랜치에서 사용하는 경로입니다. 저장소 루트의 `models/`와 Windows 실행 파일 옆의 `AI/models/`는 서로 다른 폴더입니다. 설치·변환·실행 순서는 [AI 실행 안내](../AI/README.md)를 따릅니다.

| 용도 | 모델·파일 | 배치 위치 또는 확인할 코드 |
|---|---|---|
| 대화 기본 모델 | Kanana 1.5 8B Instruct 2505, `kanana-1.5-8b-q4km.gguf` | Windows의 `AI/models/`. [공식 원본](https://huggingface.co/kakaocorp/kanana-1.5-8b-instruct-2505)을 받아 실행 안내에 따라 Q4_K_M GGUF로 변환 |
| 대화 LoRA | `kanana-8b-care-lora-v9e.gguf` | 팀에서 별도로 전달받아 Windows의 `AI/models/`에 배치. [start-kanana.cmd](../AI/start-kanana.cmd)의 파일명과 일치시킴 |
| 장면 이해 | `qwen3vl-4b.gguf`, `qwen3vl-4b-mmproj.gguf` | Orin의 `~/models/`. [start-qwen.sh](../AI/start-qwen.sh)에서 기본 모델과 이미지 프로젝터를 함께 확인 |
| 음성 인식 | Whisper small | Windows의 [stt_server.py](../AI/stt_server.py)에서 로드. 준비·실행 방법은 AI 실행 안내 참고 |
| 자세·낙상 | `yolo11n-pose-320-mixed-fp16.engine` | [pose_tensorrt_test.py](../AI/orin/pose_tensorrt_test.py)의 `DEFAULT_ENGINE` 경로. 파일명만으로 엔진 내부 정밀도나 장비 호환성을 확정하지 않음 |
| 얼굴 검출·식별 | YuNet, SFace ONNX | `AI/orin/face_detection_yunet_2023mar.onnx`, `AI/orin/face_recognition_sface_2021dec.onnx`. [face_identity.py](../AI/orin/face_identity.py)의 공식 다운로드 경로 사용 |
| 표정 | HSEmotion `enet_b0_8_va_mtl` | [face_emotion.py](../AI/orin/face_emotion.py)의 `MODEL`과 `hsemotion_onnx` 실행 환경 확인 |

## 공유 상태와 연구 후보

- v9e LoRA는 팀에서 별도로 전달합니다. 공통 다운로드 위치와 파일 해시는 아직 이 저장소에 기록되어 있지 않습니다.
- Qwen GGUF·프로젝터와 YOLO Pose 엔진의 배포 파일 출처·해시는 별도 확인이 필요합니다. 위 표는 현재 실행 코드가 찾는 파일명과 위치를 기록합니다.
- 젬마의 학습 설정·평가 결과·후보 채택 여부는 [젬마 현황](../AI/reports/gemma-status.md)에 정리합니다. 젬마 체크포인트는 이 저장소에 포함하지 않습니다.
- 모델·체크포인트·데이터셋·rosbag은 Git에 넣지 않고, 공개 가능한 설정과 평가 요약을 남깁니다. 얼굴 등록 데이터, 대화 기억 DB, API 키는 각 장비에서 관리합니다.

팀 공통 모델 공유 방법은 [architecture.md 6장](../docs/architecture.md#6-미정-사항)의 미정 항목으로 유지합니다.
