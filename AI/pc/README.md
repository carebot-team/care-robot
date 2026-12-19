# Windows 대화·음성 서버

저장소 루트에서 `.\AI\pc\start-mobi-pc.cmd`를 실행합니다. 처음 설치한다면 아래 절차를 먼저 진행하세요.

| 파일 | 역할 |
| --- | --- |
| [start-mobi-pc.cmd](start-mobi-pc.cmd) | 대화 및 음성 인식 서버 확인, Orin SSH 터널 연결 |
| [start-kanana.cmd](start-kanana.cmd) | Kanana와 v9e LoRA 실행. `--check`로 파일과 서버 버전 확인 |
| [stt_server.py](stt_server.py) | Whisper 음성 인식. [Orin 공통 모듈](../orin/voice_vision_chat_whisper.py) 사용 |

이 저장소의 Kanana 실행기를 사용할 때는 `start-mobi-pc.cmd`의 `MOBI_KANANA`를 `%~dp0start-kanana.cmd`로 지정하세요. 모델은 `AI/models/`, 실행 환경은 `AI/runtime/`에 둡니다.

[Gemma 독립 시험](../gemma/README.md)은 PC에서 `Ctrl+C`로 종료합니다. 기존 서비스를 중단하거나 복원할 필요가 없습니다.

## Windows 카나나 서버

Windows x64와 NVIDIA GPU 환경을 기준으로 합니다. 카나나 1.5 8B Instruct를 `llama-server.exe`로 실행하고, 팀에서 따로 전달한 v9e LoRA를 적용합니다.

### 1. llama.cpp 실행 파일 받기

[llama.cpp 공식 b12431 Release](https://github.com/ggml-org/llama.cpp/releases/tag/b12431)에서 아래 ZIP 두 개를 다운로드합니다. `b12431`은 센터 PC에서 확인한 실행 파일 버전입니다.

- `llama-b12431-bin-win-cuda-13.5-x64.zip`
- `cudart-llama-bin-win-cuda-13.5-x64.zip`

두 ZIP을 `AI/` 폴더 아래 `runtime`에 풉니다. `runtime/llama-server.exe` 옆에 두 ZIP의 DLL이 같이 있어야 합니다.

### 2. 카나나 기본 모델 받기

공식 모델은 [카카오 Kanana 1.5 8B Instruct 2505](https://huggingface.co/kakaocorp/kanana-1.5-8b-instruct-2505)입니다. 공식 저장소의 Safetensors를 받아 `llama.cpp`에서 읽을 수 있는 Q4_K_M GGUF로 변환합니다. 이미 팀과 같은 8B Instruct의 `kanana-1.5-8b-q4km.gguf`를 보유하고 있다면 `AI/models` 폴더에 넣고 3번으로 넘어가세요.

직접 변환하는 경우 [llama.cpp b12431 소스 ZIP](https://github.com/ggml-org/llama.cpp/archive/refs/tags/b12431.zip)을 받아 `AI/` 폴더 아래 `llama.cpp-b12431`에 풉니다. Python 3.12를 설치하고, 원본과 변환 결과를 함께 둘 수 있도록 약 50GB의 여유 공간을 확보합니다.

`AI/` 폴더에서 PowerShell을 열고 차례로 실행합니다. `venv`는 이 변환에 쓰는 Python 패키지를 별도 환경에 설치합니다.

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r .\llama.cpp-b12431\requirements\requirements-convert_hf_to_gguf.txt huggingface_hub
& .\.venv\Scripts\hf.exe download kakaocorp/kanana-1.5-8b-instruct-2505 --local-dir .\models\kanana-hf
```

첫 명령으로 원본을 F16 GGUF 형식으로 변환한 뒤, 두 번째 명령으로 Q4_K_M으로 줄입니다.

```powershell
& $python .\llama.cpp-b12431\convert_hf_to_gguf.py .\models\kanana-hf --outfile .\models\kanana-1.5-8b-f16.gguf --outtype f16
& .\runtime\llama-quantize.exe .\models\kanana-1.5-8b-f16.gguf .\models\kanana-1.5-8b-q4km.gguf Q4_K_M
```

### 3. v9e LoRA를 넣고 서버 켜기

`AI/` 폴더를 기준으로 작업합니다. 팀에서 별도로 받은 `kanana-8b-care-lora-v9e.gguf`를 `models`에 넣습니다. 실행에 쓰이는 경로는 다음과 같습니다.

```text
pc/start-kanana.cmd
runtime/
  llama-server.exe
  … DLL 파일
models/
  kanana-1.5-8b-q4km.gguf
  kanana-8b-care-lora-v9e.gguf
```

```powershell
.\pc\start-kanana.cmd --check
.\pc\start-kanana.cmd
```

`--check`는 파일 위치와 서버 실행 파일 버전을 확인합니다. 서버 창을 켜둔 상태에서 새 PowerShell 창에서 아래 명령을 실행하면 로딩 상태를 확인할 수 있습니다.

```powershell
curl.exe --max-time 5 http://127.0.0.1:8081/health
```

Orin에서는 `start-mobi-pc.cmd`의 SSH 터널로 `127.0.0.1:18081`에 접속합니다. 카나나 서버는 PC의 `127.0.0.1`에서만 열려 있어 Wi-Fi에서는 접속할 수 없습니다. 벤치마크를 PC에서 돌리면 `config.json`에 `127.0.0.1:8081`, Orin에서 돌리면 `127.0.0.1:18081`을 지정합니다.

### 4. 외부 Whisper와 통합 실행 파일 준비

Windows에 Python 3.12가 준비되어 있다면 PowerShell에서 다음 명령으로 외부 STT용 가상환경을 한 번 만듭니다.

```powershell
py -3.12 -m venv "$env:LOCALAPPDATA\MobiStt\venv"
& "$env:LOCALAPPDATA\MobiStt\venv\Scripts\python.exe" -m pip install faster-whisper numpy
```

`AI/pc/start-mobi-pc.cmd` 위쪽의 한글 주석을 보고 다음 값을 설정합니다.

| 항목 | 설정할 값 |
| --- | --- |
| `MOBI_ORIN_HOST` | SSH로 접속할 Orin의 IP 주소 |
| `MOBI_KANANA` | 사용할 `start-kanana.cmd`의 전체 경로. 위 절차로 저장소에 설치했다면 저장소 안의 `AI/pc/start-kanana.cmd` 경로를 사용합니다. |
| `MOBI_STT_PYTHON` | 외부 Whisper를 실행할 Python 경로. 위 명령으로 설치했다면 기본값을 사용합니다. |

Windows와 Orin을 같은 네트워크에 연결합니다. 처음 Whisper를 켤 때는 `small` 모델 다운로드로 시간이 걸릴 수 있습니다.

설치 후 [Orin 서버 실행 순서](../orin/README.md#2-서버-실행-순서)에 따라 두 장비를 연결하세요.

[모비 AI](../README.md)
