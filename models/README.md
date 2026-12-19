# 모비 모델 파일

모비의 대화와 저장 이미지 분석에는 **Gemma 4 E4B IT**를 사용합니다. 이 저장소에는 실행 코드와 [파일별 SHA-256](../AI/gemma/configs/weights.json)을 보관합니다. 가중치는 별도로 준비하세요.

## Gemma 실행에 필요한 파일

Windows PC에서 `MOBI_WEIGHTS`가 가리키는 폴더에 아래 세 파일을 함께 둡니다. 저장소의 `models/`에 자동으로 연결되지는 않습니다.

```text
MOBI_WEIGHTS/
├── gemma-4-E4B-it-Q4_K_M.gguf  # 4비트 기본 모델
├── mmproj-F16.gguf             # 이미지 입력용 프로젝터
└── Q.gguf                      # 모비 대화·시각 이해용 LoRA
```

[PC 실행기](../AI/gemma/inference/server.py)는 시작할 때 세 파일의 해시를 확인하고 Q 어댑터 한 개가 배율 1로 로드됐는지 검사합니다. 파일 이름이 같아도 해시가 다르면 실행을 중단합니다.

음성 대화에는 PC의 로컬 Whisper small 모델과 Orin의 마이크·스피커, Typecast 설정도 필요합니다. [Gemma 설치와 음성 대화](../AI/gemma/README.md)에서 경로 설정과 실행 방법을 확인하세요.

## 기존 운영 환경과 장치별 모델

아래 목록은 기존 환경을 유지·복구할 때 참고하세요. Gemma 독립 실행에는 아래 서버를 따로 켤 필요가 없습니다. 기존 Windows 서버는 `AI/models/`, Orin 비전 서버는 `~/models/`를 사용합니다.

| 용도 | 모델·파일 | 배치 위치 또는 확인할 코드 |
|---|---|---|
| 대화 기본 모델 | Kanana 1.5 8B Instruct 2505, `kanana-1.5-8b-q4km.gguf` | Windows의 `AI/models/`. [공식 원본](https://huggingface.co/kakaocorp/kanana-1.5-8b-instruct-2505)을 받아 [PC 설치 안내](../AI/pc/README.md)에 따라 Q4_K_M GGUF로 변환 |
| 대화 LoRA | `kanana-8b-care-lora-v9e.gguf` | 팀에서 별도로 전달받아 Windows의 `AI/models/`에 배치. [start-kanana.cmd](../AI/pc/start-kanana.cmd)의 파일명과 일치시킴 |
| 장면 이해 | `qwen3vl-4b.gguf`, `qwen3vl-4b-mmproj.gguf` | Orin의 `~/models/`. [start-qwen.sh](../AI/orin/start-qwen.sh)에서 기본 모델과 이미지 프로젝터를 함께 확인 |
| 음성 인식 | Whisper small | Windows의 [stt_server.py](../AI/pc/stt_server.py)에서 로드. [기존 PC 설정](../AI/pc/README.md) 참고 |
| 자세·낙상 | `yolo11n-pose-320-mixed-fp16.engine` | [pose_tensorrt_test.py](../AI/orin/pose_tensorrt_test.py)의 `DEFAULT_ENGINE` 경로. 파일명만으로 엔진 내부 정밀도나 장비 호환성을 확정하지 않음 |
| 얼굴 검출·식별 | YuNet, SFace ONNX | `AI/orin/face_detection_yunet_2023mar.onnx`, `AI/orin/face_recognition_sface_2021dec.onnx`. [face_identity.py](../AI/orin/face_identity.py)의 공식 다운로드 경로 사용 |
| 표정 | HSEmotion `enet_b0_8_va_mtl` | [face_emotion.py](../AI/orin/face_emotion.py)의 `MODEL`과 `hsemotion_onnx` 실행 환경 확인 |

## 파일 관리

- v9e LoRA는 팀에서 별도로 전달합니다. 공통 다운로드 위치와 파일 해시는 아직 이 저장소에 기록되어 있지 않습니다.
- Qwen GGUF·프로젝터와 YOLO Pose 엔진의 배포 파일 출처·해시는 별도 확인이 필요합니다. 위 표는 현재 실행 코드가 찾는 파일명과 위치를 기록합니다.
- 모델·체크포인트·데이터셋·rosbag은 Git에 넣지 않고, 공개 가능한 설정과 평가 요약을 남깁니다. 얼굴 등록 데이터, 대화 기억 DB, API 키는 각 장비에서 관리합니다.

[전환 계획](../AI/reports/model-migration.md) · [학습 이력](../AI/reports/gemma-training.md) · [평가 결과](../AI/reports/gemma-benchmark.md)
