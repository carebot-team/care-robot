# Windows 대화·음성 서버

저장소 루트에서 `.\AI\pc\start-mobi-pc.cmd`를 실행합니다. [설치와 설정](../SETUP.md)을 먼저 확인하세요.

| 파일 | 역할 |
| --- | --- |
| [start-mobi-pc.cmd](start-mobi-pc.cmd) | 대화 및 음성 인식 서버 확인, Orin SSH 터널 연결 |
| [start-kanana.cmd](start-kanana.cmd) | Kanana와 v9e LoRA 실행. `--check`로 파일과 서버 버전 확인 |
| [stt_server.py](stt_server.py) | Whisper 음성 인식. [Orin 공통 모듈](../orin/voice_vision_chat_whisper.py) 사용 |

이 저장소의 Kanana 실행기를 사용할 때는 `start-mobi-pc.cmd`의 `MOBI_KANANA`를 `%~dp0start-kanana.cmd`로 지정하세요. 모델은 `AI/models/`, 실행 환경은 `AI/runtime/`에 둡니다.

[Gemma 독립 시험](../gemma/README.md)은 대기 메뉴에서 `q`로 종료합니다. 기존 서비스를 중단하거나 복원할 필요가 없습니다.
