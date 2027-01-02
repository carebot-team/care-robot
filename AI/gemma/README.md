# Gemma 독립 시험

Windows PC에서 Gemma 4 E4B IT Q4_K_M과 외부 Q LoRA를 실행합니다. 저장 이미지 분석, 텍스트 회귀 평가, Orin 음성 대화는 각각 별도 모드입니다. 음성 모드로 실시간 장면을 볼 수 없습니다. 이 모드들은 ROS와 운영 제어를 사용하지 않습니다. Orin ROS 2용 서버는 [아래](#ros-2-실행용-서버)를 보세요. [Orin 월드모델 입력 시험](integration/README.md)에서는 저장 사진으로 상태 집계와 대상별 조회까지 확인할 수 있습니다. 학습된 월드모델 추론은 실행하지 않습니다.

[모비 AI](../README.md) · [예전 Windows 서버](../legacy/kanana/README.md) · [Orin 앱](../orin/README.md)

## PC 준비

Python 3.11 이상, OpenSSH 클라이언트, Gemma 4와 멀티모달 프로젝터를 지원하는 CUDA용 llama-server가 필요합니다. 권한이 있는 세 파일을 [이름과 체크섬](configs/weights.json)에 맞춰 같은 폴더에 둡니다. 학습에서 내보낸 `Q.gguf`만 있는 폴더로는 실행할 수 없고, 기본 모델과 이미지 프로젝터(`mmproj-F16.gguf`)도 함께 있어야 합니다. 시작 시 파일 해시와 로드된 LoRA 하나의 경로 및 배율 1을 확인합니다. 서버는 루프백 임시 포트만 사용합니다(ROS 2용 서버만 `127.0.0.1:8081` 고정).

저장소 루트에서 PowerShell로 실행합니다. 예시 경로는 실제 경로로 바꾸세요.

```powershell
$env:MOBI_WEIGHTS = 'C:\models\mobi'
$env:MOBI_SERVER = 'C:\llama\llama-server.exe'
cd AI
python -B -m unittest discover -s gemma/tests
python -Bu -m gemma eval
python -Bu -m gemma image --image 'C:\samples\room.jpg' --target '오른쪽 사람'
cd ..
```

평가 결과는 AI/gemma/runs 아래에 저장합니다. 8개 고정 사례의 문맥 유무를 비교하고 이어서 새 약속을 정정하는 3턴 대화를 실행합니다. 문자열 일치는 보조 지표입니다. 원문을 함께 검토하세요. 이미지 모드는 관측 결과를 출력합니다. 모델이 지어낸 설명이 포함될 수 있으므로 독립 센서 증거로 사용하지 않습니다.

## PC 마이크로 바로 시험 (Orin 불필요)

Orin 없이 PC에 연결한 마이크와 스피커로 음성 대화를 시험합니다. 호출어, Whisper, Gemma, 대화 규칙은 Orin 음성 시험과 같습니다. 카메라, ROS 2, 로봇 제어는 포함하지 않습니다. 위 [PC 준비](#pc-준비)를 마친 뒤 저장소 루트에서 실행합니다.

```powershell
python -m pip install -r AI/gemma/requirements.txt
$env:MOBI_WEIGHTS = 'C:\models\mobi'
$env:MOBI_SERVER = 'C:\llama\llama-server.exe'
$env:MOBI_WHISPER = 'C:\models\faster-whisper-small'
.\AI\gemma\start-mobi-gemma-pc.cmd
```

“대기 중 · 모비야로 시작”이 나오면 “모비야”라고 부릅니다. 끝낼 때는 “그만”이라고 말하거나 `Ctrl+C`를 누릅니다. 시작할 때 주변 소음을 1초 재서 말소리 기준을 정하므로 그동안은 조용히 해 주세요.

| 항목 | 설정 |
| --- | --- |
| MOBI_PC_MIC, MOBI_PC_SPEAKER | 장치 번호 또는 이름 일부. 생략하면 Windows 기본 장치. 맞는 장치가 없으면 목록을 보여 줍니다 |
| TYPECAST_API_KEY, MOBI_TYPECAST_VOICE | 둘 다 있으면 Typecast로 답합니다(답변 텍스트가 외부로 전송됨). 없으면 Windows 한국어 음성을 씁니다 |

## Orin 음성 시험 준비

이미 개인 시험용 `~/mobi/mobi`와 연속 대화용 음성 수신기를 설치한 경우 PC에서 `$env:MOBI_ORIN_LAYOUT = 'mobi'`를 설정해 사용합니다. 이때 아래 새 수신기 설치는 건너뜁니다. 경로가 달라도 자동으로 다른 서비스를 실행하지 않습니다.

새 장치에서는 빈 `~/mobi-gemma-trial/`에 [orin_peer.py](voice/orin_peer.py), [devices.py](voice/devices.py), [speaker.py](voice/speaker.py), [direction.py](voice/direction.py), [orin.sh](voice/orin.sh)를 함께 복사합니다. 기존 서비스나 기존 시험 실행기를 덮어쓰지 않습니다. `chmod 700 ~/mobi-gemma-trial/orin.sh`를 적용합니다. Orin에는 NumPy가 있는 `~/pyvenv/bin/python`과 arecord, sox, pactl, paplay, pacat이 필요합니다. [ReSpeaker 마이크·4Ω 5W 스피커 설정](voice/README.md)을 참고하세요.

Orin의 비대화형 SSH 환경에 다음 값을 준비하세요. 이 디렉터리의 권한 600인 로컬 파일 `voice.local.env`에서 export할 수 있습니다. 키는 장치의 비밀 관리 경로에서만 읽으세요.

| 항목 | 설정 |
| --- | --- |
| MOBI_SINK | 정확한 출력 장치 이름. 생략하면 유일한 ReSpeaker XVF3800 USB 출력 선택 |
| MOBI_MIC_NAME | ALSA USB 마이크 이름 일부. 생략하면 XVF3800 우선, 없으면 기존 USB PnP 선택 |
| MOBI_MIC_CHANNEL | 0부터 시작하는 입력 채널. ReSpeaker 기본 1, 기존 마이크 기본 0 |
| MOBI_MIC_RATE | 선택 사항. 실제 Capture 프로필의 16000 또는 48000; 생략 시 자동 선택 |
| MOBI_SPEAKER_VOLUME | 재생 스트림 음량 0~100%. 유선 기본 30, 블루투스 기본 100 |
| MOBI_TYPECAST_VOICE | 승인된 Typecast 음성 ID |
| TYPECAST_API_KEY | 승인된 장치 인증 정보 |

PC에는 전용 가상환경에 `python -m pip install -r AI/gemma/requirements.txt`로 음성 의존성을 설치합니다. Whisper small 모델은 로컬 파일만 읽습니다. 필요하면 MOBI_CUDA_DIRS에 CUDA DLL 폴더를 세미콜론으로 구분해 지정합니다.

```powershell
$env:MOBI_SSH = 'my-orin'
$env:MOBI_WHISPER = 'C:\models\faster-whisper-small'
.\AI\gemma\start-mobi-gemma.cmd
```

MOBI_SSH는 호스트 키를 사전 확인한 본인 장치의 SSH 별칭입니다. 시작 시 Typecast에 안내문을 합성 요청합니다. “모비야”라고 부르면 안내 후 질문을 듣습니다. “모비야, 오늘 뭐 할까?”처럼 한 번에 말해도 됩니다. 대화 중에는 호출 없이 이어서 말할 수 있고 15초간 발화가 없으면 호출 대기로 돌아갑니다. 대기 중에도 오린 마이크와 PC Whisper가 작동합니다. 호출어가 없는 대기 발화는 Gemma에 전달하지 않습니다. 대화 횟수 제한은 없습니다. 대화 중 “그만” 또는 “종료”라고 말하거나 대기 중 “모비야, 종료”라고 말하세요. 또는 PC에서 `Ctrl+C`를 누르면 종료합니다. 한 번에 최대 15초까지 듣습니다. 기존 시험 장치에서는 [수신기와 보조 모듈](voice/README.md)을 함께 업데이트해야 방향을 받을 수 있습니다. 마이크 음성은 SSH로 PC에 전달되고 답변 텍스트는 외부 Typecast로 전송되므로 동의한 시험에서만 사용합니다. 화면에는 질문과 답변이 보입니다. 최근 문답 3쌍, 총 550자까지 유지하며 180초가 지나거나 대화를 초기화하면 비웁니다.

## ROS 2 실행용 서버

Orin의 ROS 2(`ros2_ws/start-mobi-ros.sh`)는 장면 판단과 대화를 PC의 Gemma에 요청합니다. 이때는 음성 시험 대신 아래를 실행합니다. 위 `MOBI_WEIGHTS`, `MOBI_SERVER`, `MOBI_SSH`를 그대로 씁니다.

```powershell
.\AI\gemma\start-mobi-ros-pc.cmd
```

`python -m gemma.inference.serve`가 음성 시험과 같은 모델, 해시 확인, LoRA 확인, 서버 옵션(`-c 2048`, `-np 1`)으로 llama-server를 켜되 포트만 `127.0.0.1:8081`로 고정합니다. `--probe`는 포트 상태만 종료 코드로 알려 줍니다(0 Gemma, 10 비어 있음, 11 다른 서버, 12 로딩 중). 실행 파일은 Whisper(`AI/pc/stt_server.py`, 8082)도 켜서(Whisper Python에 `pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12>=9,<10"`을 해 두고 GPU 메모리가 1.2GB 이상 남으면 GPU, 아니면 CPU. `MOBI_STT_DEVICE=cpu`로 끔) `/health`가 답할 때(모델 로딩 끝)까지 최대 약 2분 기다리고, Orin 18081→PC 8081, Orin 18083→PC 8082, PC 18090→Orin 8090 SSH 터널을 엽니다. 18090이 이미 열려 있으면 SSH로 Orin에서 18081·18083의 `/health`를 확인하고, 닿지 않으면 예전 터널을 닫으라고 알리고 멈춥니다(Orin에 `python3` 필요). 음성 시험(`start-mobi-gemma.cmd`)과 동시에 실행하지 마세요. GPU 메모리를 나눠 쓰게 됩니다.

사진 인코더는 남은 GPU 메모리가 가중치 전체보다 1GB 이상 많으면 GPU, 아니면 CPU에서 돌립니다. 시작할 때 `Image encoder: GPU` 또는 `CPU`로 표시합니다. `MOBI_VISION=gpu` 또는 `cpu`로 직접 정할 수 있습니다. 어느 쪽이 빠른지는 Gemma 창을 닫고 `AI` 폴더에서 아래로 잽니다.

```powershell
python -X utf8 -m gemma.inference.speed 사진.jpg
```

[전환 기록](../reports/model-migration.md) · [벤치마크](../reports/gemma-benchmark.md)
