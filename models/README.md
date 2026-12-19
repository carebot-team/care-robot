# 모비가 사용하는 모델

한국어 대화와 저장 이미지 분석은 Windows PC에서 **Gemma 4 E4B IT + Q LoRA**로 처리합니다.

| 역할 | 모델·구성 | 파일 또는 실행 위치 |
| --- | --- | --- |
| 대화·장면 이해 | Gemma 4 E4B IT · 4비트 Q4_K_M | `gemma-4-E4B-it-Q4_K_M.gguf` |
| 모비용 어댑터 | Q LoRA · 배율 1 | `Q.gguf` |
| 이미지 입력 | F16 멀티모달 프로젝터 | `mmproj-F16.gguf` |
| 음성 인식 | faster-whisper · Whisper small | PC에서 Orin 마이크 입력 처리 |
| 음성 합성 | Typecast | Orin에서 합성 요청 후 스피커 재생 |

가중치는 Git에 포함하지 않습니다. PC의 `MOBI_WEIGHTS` 폴더에 위 GGUF 파일 세 개를 함께 두세요. 실행기가 [SHA-256 목록](../AI/gemma/configs/weights.json)과 대조하고 어댑터 적용 상태를 확인합니다.

[설치 및 실행 방법](../AI/gemma/README.md) · [학습 기록](../AI/reports/gemma-training.md) · [평가 결과](../AI/reports/gemma-benchmark.md)
