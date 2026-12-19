# AI 설치·설정 안내

[간단한 실행 방법으로 돌아가기](README.md)

Windows PC에서 카나나 대화 서버와 Whisper 음성 인식 서버를 실행합니다. Jetson Orin은 Qwen 비전 서버와 ROS 2를 실행하며, 마이크로 녹음한 음성을 SSH 터널을 통해 Windows의 Whisper로 보냅니다.

- [Windows 카나나 서버](#windows-카나나-서버)
- [Jetson Orin 앱](#jetson-orin-앱)
- [모델과 학습 현황](#모델과-학습-현황)

## Windows 카나나 서버

Windows x64와 NVIDIA GPU 환경을 기준으로 합니다. 카나나 1.5 8B Instruct를 `llama-server.exe`로 실행하고, 팀에서 따로 전달한 v9e LoRA를 적용합니다.

### 1. llama.cpp 실행 파일 받기

[llama.cpp 공식 b12431 Release](https://github.com/ggml-org/llama.cpp/releases/tag/b12431)에서 아래 ZIP 두 개를 다운로드합니다. `b12431`은 센터 PC에서 확인한 실행 파일 버전입니다.

- `llama-b12431-bin-win-cuda-13.5-x64.zip`
- `cudart-llama-bin-win-cuda-13.5-x64.zip`

두 ZIP을 `AI/` 폴더 아래 `runtime`에 풉니다. `runtime/llama-server.exe` 옆에 두 ZIP의 DLL이 같이 있어야 합니다.

### 2. 카나나 기본 모델 받기

공식 모델은 [카카오 Kanana 1.5 8B Instruct 2505](https://huggingface.co/kakaocorp/kanana-1.5-8b-instruct-2505)입니다. 공식 저장소의 Safetensors를 받아 `llama.cpp`에서 읽을 수 있는 Q4_K_M GGUF로 변환합니다. 이미 팀과 같은 8B Instruct의 `kanana-1.5-8b-q4km.gguf`를 보유하고 있다면 `models` 폴더에 넣고 3번으로 넘어가세요.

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

팀에서 별도로 받은 `kanana-8b-care-lora-v9e.gguf`를 `models`에 넣습니다. 실행에 쓰이는 경로는 다음과 같습니다.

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

## Jetson Orin 앱

Jetson Orin의 ROS 2가 마이크와 RealSense 카메라를 읽습니다. **Windows의 Whisper로 받아쓰기 → Windows의 카나나로 답변 생성 → Orin에서 Typecast로 음성 재생** 순서로 대화합니다. Orin의 Qwen3-VL은 카메라 장면을 해석하고, ROS 2 대화 노드가 웹 대시보드를 제공합니다.

### 1. 설치 전에 준비할 것

| 준비할 항목 | 어디에 두는지 또는 어떻게 연결하는지 |
| --- | --- |
| ROS 2 Jazzy | Orin에 설치. `colcon`으로 이 저장소의 ROS 2 워크스페이스를 빌드합니다. |
| Orin용 `llama-server` | `~/llama.cpp/build/bin/llama-server` |
| Qwen3-VL 모델과 이미지 프로젝터 | `~/models/qwen3vl-4b.gguf`, `~/models/qwen3vl-4b-mmproj.gguf` |
| 카나나 1.5 8B Instruct + v9e LoRA | **Windows 서버 PC**에 설치. 별도로 전달받은 v9e를 적용한 카나나 서버의 LAN 주소와 포트 `8081`을 확인 |
| RealSense와 USB 마이크 | Orin에 연결. RealSense Python 모듈 `pyrealsense2`를 Orin 가상환경에서 불러올 수 있어야 함 |
| Typecast와 스피커 | Typecast API 키를 Orin 설정에 넣고, 스피커를 PipeWire 출력 장치로 선택. 앱은 `pw-play`로 재생 |

`AI/` 폴더에 Python 가상환경, 모델 파일, 얼굴 특징 파일, 기억 DB, 녹음, API 키를 넣을 필요는 없습니다. 낙상용 TensorRT 엔진과 패키지는 아래 선택 기능을 참고하세요.

#### Python 가상환경

이미 동작하는 `~/pyvenv`가 있으면 그 환경을 사용합니다. 새 Orin이라면 가상환경을 만들고 `AI/` 폴더에서 Python 패키지를 설치합니다.

```bash
python3 -m venv ~/pyvenv
source ~/pyvenv/bin/activate
python -m pip install -r orin/requirements.txt
```

RealSense는 Orin 환경에 맞게 설치된 Python 바인딩을 사용합니다. 아래 명령은 같은 가상환경에서 바인딩을 불러오고 현재 연결된 장치 수를 확인합니다.

```bash
python -c 'import pyrealsense2 as rs; print(len(rs.context().query_devices()))'
arecord -l
wpctl status
```

`arecord -l`은 녹음 장치, `wpctl status`는 기본 오디오 출력 장치를 보여줍니다. 마이크 이름이 기본값과 다르면 아래 앱 설정을 바꿉니다.

#### 로컬 설정

`orin/robot_runtime.py` 위쪽에서 마이크 장치와 카나나·Qwen 서버 주소를 설치 환경에 맞춥니다.

| 설정 | 바꿀 때 |
| --- | --- |
| `SLM_URL` | 기본값 `http://127.0.0.1:18081/v1/chat/completions` (SSH 터널). `start-mobi-pc.cmd`가 켜져 있어야 합니다. |
| `MIC_DEVICE` | 다른 마이크를 쓸 때 `arecord -l`에 표시된 ALSA 카드 이름·장치 번호 확인 |
| `VLM_URL` | Qwen이 같은 Orin에서 포트 `8080`으로 실행되면 기본값 사용 |
| `USE_FALL_POSE` | TensorRT 엔진 준비 전에는 `False`로 두면 카메라·대화 기능만 시험 가능 |

Typecast를 사용할 때 API 키를 현재 터미널에 입력할 수 있습니다. 아래 방식은 키 입력을 화면에 표시하지 않습니다.

```bash
read -rsp 'Typecast API key: ' TYPECAST_API_KEY
echo
export TYPECAST_API_KEY
```

항상 불러오게 하려면 GitHub 폴더 바깥의 `~/.config/care-robot/env`에 값을 `export TYPECAST_API_KEY=...` 형식으로 저장합니다. `start-mobi-ros.sh`가 실행하는 `run-real.sh`에서 해당 파일을 읽습니다. 관리자 PIN은 대시보드의 관리자 화면에서 설정할 수 있고, 저장 파일도 GitHub 폴더 바깥에 생성됩니다.

### 2. 서버 실행 순서

각 터미널에서 먼저 `cd`로 저장소의 최상위 폴더에 들어갑니다. 설치 위치나 폴더 이름이 아래 예시와 다르면 `cd` 뒤의 경로를 실제 위치로 바꿉니다.

1. **Windows PowerShell**에서 카나나, 외부 Whisper STT, SSH 터널을 한 번에 시작합니다. SSH 비밀번호를 입력한 뒤 터널 창을 열어 둡니다.

   ```powershell
   cd "$HOME\Documents\GitHub\care-robot"
   .\AI\pc\start-mobi-pc.cmd
   ```

   Windows에서 카나나는 `8081`, Whisper는 `8082`를 사용합니다. Orin은 SSH 터널을 통해 `127.0.0.1:18083`에서 Windows의 Whisper에 연결합니다.

   Orin 주소의 기본값은 `10.10.16.202`입니다. Orin의 Wi-Fi IP는 DHCP로 바뀔 수 있으므로 Orin에서 `ip -br addr`로 확인하고, 다르면 실행 전에 PowerShell에서 `$env:MOBI_ORIN_HOST = "<Orin IP>"`를 지정합니다.

2. **Orin SSH 창 1**에서 Qwen을 시작합니다. 최초 설치 확인이 필요하면 같은 명령 뒤에 `--check`를 붙입니다.

   ```bash
   cd ~/care-robot-ai-readme
   bash AI/orin/start-qwen.sh
   ```

3. **Orin SSH 창 2**에서 ROS 2를 시작합니다. 아래는 로봇 움직임을 끄고 카메라와 대화를 확인하는 실행 방법입니다.

   ```bash
   cd ~/care-robot-ai-readme
   bash ros2_ws/start-mobi-ros.sh enable_motion:=false conversation:=true
   ```

   처음 실행하면 필요한 ROS 2 패키지를 빌드합니다. 코드 업데이트 후 직접 다시 빌드할 때는 Orin에서 `MOBI_ROS_STATE_DIR="$HOME/mobi_ai_readme_build" bash ros2_ws/build.sh`를 실행한 뒤 ROS 2를 다시 시작합니다.

4. **Windows 브라우저**에서 [모비 대시보드](http://127.0.0.1:18090/)를 엽니다. SSH 터널이 Windows의 `18090`을 Orin의 대시보드 `8090`으로 연결합니다.

연결을 확인할 때는 새 터미널에서 아래 명령을 실행합니다. 각 서버가 준비되면 `status`가 `ok`인 응답을 반환합니다.

```powershell
# Windows PowerShell에서 카나나와 Whisper 확인
curl.exe -fsS --max-time 5 http://127.0.0.1:8081/health
curl.exe -fsS --max-time 5 http://127.0.0.1:8082/health
```

```bash
# Orin SSH에서 Qwen과 외부 Whisper 터널 확인
curl -fsS --max-time 5 http://127.0.0.1:8080/health
curl -fsS --max-time 5 http://127.0.0.1:18083/health
```

#### Orin 네트워크 보안 (방화벽)

ROS 2는 기본 설정에서 같은 네트워크의 기기끼리 인증 없이 토픽을 주고받습니다. 그래서 방화벽이 없으면 같은 Wi-Fi의 다른 컴퓨터가 D435 카메라 토픽을 볼 수 있습니다. [아키텍처 문서](../docs/architecture.md) 3장대로 ROS 토픽은 Orin 안과 터틀봇 파이(이더넷선) 사이에서만 오가고, 외부 PC와는 HTTP와 SSH 터널로만 연결합니다. 이를 위해 Orin에 아래 방화벽을 적용했습니다(2026-12-17).

| 경로 | 허용 |
| --- | --- |
| Wi-Fi(`wlP1p1s0`)로 들어오는 연결 | SSH `22/tcp`만 |
| USB 케이블(`l4tbr0`, `192.168.55.1`) | SSH `22/tcp`만 (복구용) |
| 그 밖에 들어오는 연결 | 모두 차단 (ROS 2 DDS, 대시보드 `8090` 포함) |
| Orin에서 나가는 연결 | 모두 허용 (Kanana, Typecast, 인터넷) |

Orin 내부 노드 통신, USB 장치, SSH 터널로 여는 대시보드와 Whisper는 영향이 없습니다. 팀원 노트북의 `rviz2`·`rqt`처럼 Wi-Fi로 Orin 토픽에 붙는 연결은 막히므로, Orin에 SSH로 접속해 실행합니다.

JetPack 7 커널(`6.8.12-1021-tegra`)에는 nftables의 `ct`·`log`·`limit` 모듈이 없어 기본 설정의 ufw가 `Problem running '/etc/ufw/before.rules'`로 실패합니다. 그래서 iptables를 legacy 방식으로 바꿔 적용합니다. 다른 Orin에 같은 설정을 할 때는 원격 접속이 끊기지 않도록 3분 뒤 자동 해제를 예약한 상태에서 켭니다.

```bash
sudo apt install -y ufw
sudo update-alternatives --set iptables /usr/sbin/iptables-legacy
sudo update-alternatives --set ip6tables /usr/sbin/ip6tables-legacy
sudo systemctl restart docker
sudo ufw allow in on wlP1p1s0 to any port 22 proto tcp
sudo ufw allow in on l4tbr0 to any port 22 proto tcp
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo systemd-run --on-active=3min --unit=ufw-safety /usr/sbin/ufw disable   # 3분 뒤 자동 해제 예약
sudo ufw --force enable
# 새 창에서 SSH 접속을 확인한 뒤 자동 해제를 취소
sudo systemctl stop ufw-safety.timer
```

- 확인: `sudo ufw status verbose`가 `active`이고, Orin에서 `ros2 node list`에 다른 팀 노드가 보이지 않으면 적용된 상태입니다.
- 터틀봇 파이를 이더넷선으로 연결할 때: `sudo ufw allow in on enP8p1s0 from <파이 IP>`를 추가합니다.
- PC의 VLM(예: Gemma)을 연결할 때: Wi-Fi로 ROS 토픽을 보내지 말고, Orin 노드가 PC 서버를 HTTP 또는 SSH 터널로 부른 뒤 Orin 안에서 토픽을 발행합니다.
- Orin에서 Docker를 쓸 때: `docker run -p`로 연 포트는 ufw를 거치지 않으므로 `-p 127.0.0.1:<포트>:<포트>`처럼 로컬 주소로만 엽니다.
- 되돌리기: `sudo ufw disable` 후 `update-alternatives`를 `iptables-nft`, `ip6tables-nft`로 다시 지정합니다.

### 3. 코드별 역할

Python 코드, 설치 목록, 대시보드 웹 파일은 `orin/` 폴더에 있습니다.

일반 실행에서는 Windows의 `start-mobi-pc.cmd`가 카나나, Whisper, SSH 터널을 켜고, Orin의 `start-mobi-ros.sh`가 외부 Whisper 주소를 설정한 뒤 ROS 2를 실행합니다.

| 파일 | 역할과 연결 관계 |
| --- | --- |
| `pc/start-mobi-pc.cmd` | Windows에서 카나나와 Whisper 서버를 켜고 Orin과 SSH 터널을 연결합니다. |
| `pc/stt_server.py` | Windows에서 Whisper `small`을 CPU INT8로 실행하고 `127.0.0.1:8082`에서 음성 인식 요청을 받습니다. |
| `../ros2_ws/start-mobi-ros.sh` | Orin에서 외부 STT 주소로 `http://127.0.0.1:18083`을 설정하고 ROS 2를 시작합니다. |
| `orin/robot-start.sh` | 단독 앱의 점검과 WAV 시험에 사용합니다. `~/pyvenv`와 로컬 설정을 불러오고 `--check`, `--model`, `--wav` 인자를 Whisper 실행 코드에 전달합니다. |
| `pc/start-kanana.cmd` | Windows에서 카나나 기본 모델과 v9e LoRA를 확인하고 `8081`에서 대화 서버를 실행합니다. `--check`로 모델 경로와 서버 실행 파일 버전을 확인합니다. |
| `orin/start-qwen.sh` | Orin의 `llama-server`, Qwen GGUF, 이미지 프로젝터 경로를 확인하고 `8080`에서 비전 서버를 실행합니다. 이미 포트를 쓰는 서버가 있으면 중복 실행을 막습니다. |
| `orin/requirements.txt` | 공유 코드에서 직접 사용하는 Whisper, OpenCV, HSEmotion, ONNX Runtime 등 Python 패키지 목록입니다. RealSense와 TensorRT는 Orin 환경에서 준비합니다. |
| `orin/voice_vision_chat_whisper.py` | `STT_URL`이 설정되면 녹음한 음성을 외부 Whisper에 보내고 전사 결과를 받습니다. 복약이나 가족 연락처럼 문맥이 중요한 경우에는 필요에 따라 다시 인식하거나 확인 질문으로 연결합니다. |
| `orin/robot_runtime.py` | 마이크 녹음의 시작·종료, 카메라 관찰, Qwen·카나나 호출, 대화 이력과 사용자별 기억, Typecast 음성 생성, 스피커 재생, 대시보드를 관리합니다. 마이크 장치와 서버 주소는 이 파일에서 설정합니다. |
| `orin/stt_command_preview.py` | Whisper가 읽은 텍스트에서 복약·가족 연락·기기 조작과 관련된 표현을 정리하고, 인식 보완 또는 확인 질문이 필요한지 판단하는 규칙을 제공합니다. |
| `orin/dashboard_server.py` | 포트 `8090`에서 웹 화면, 영상, 상태 응답을 제공합니다. `/api/state`에서 현재 상태를 제공하고 `/api/control`에서 관리자 화면의 동작을 처리합니다. 관리자 PIN은 Orin의 로컬 설정에 저장합니다. |
| `orin/dashboard/index.html` | 사용자 정보, 카메라, 감정 그래프, 관리자 화면의 구조를 정의합니다. |
| `orin/dashboard/app.js` | 상태 조회 결과를 화면에 반영하고 카메라·그래프와 관리자 버튼을 연결합니다. |
| `orin/dashboard/style.css` | 대시보드의 색상, 화면 배치, 메뉴와 그래프의 스타일을 정의합니다. |
| `orin/face_identity.py` | YuNet으로 얼굴을 찾고 SFace로 특징을 만들어 등록 프로필과 비교합니다. 필요한 ONNX 모델이 없으면 코드에 지정된 출처에서 받습니다. 사용자별 얼굴 특징은 설치된 Orin에 보관합니다. |
| `orin/face_emotion.py` | 얼굴 검출과 HSEmotion 분류를 통해 표정과 변화 점수를 계산합니다. 대시보드의 현재 표정과 감정 그래프에 사용됩니다. |
| `orin/memory_store.py` | SQLite에 사용자별 기억을 저장·조회합니다. 같은 기억의 중복 방지와 선제 대화에 사용할 기억 요약도 처리합니다. |
| `orin/weather.py` | 날씨 질문을 해석하고 Open-Meteo 결과를 로봇이 읽을 수 있는 문장으로 정리합니다. |
| `orin/pose_fall_runtime.py` | YOLO 관절 결과의 위치·각도·변화 속도로 자세와 낙상 의심 상태를 판단합니다. 공통 앱은 RGB 영상을 이 모듈에 전달해 관리자 화면에 상태를 표시합니다. |
| `orin/pose_tensorrt_test.py` | TensorRT 엔진을 로드하고 이미지 전처리, 관절 결과 해석, 화면 그리기를 제공합니다. 파일 이름에 `test`가 있지만 `orin/pose_fall_runtime.py`가 직접 가져다 쓰므로 낙상 기능에 필요합니다. |

#### 선택 기능과 문제 확인

- **얼굴 등록**은 대시보드 관리자 화면에서 시작합니다. 얼굴 모델이 처음 필요한 경우 Orin에서 다운로드할 수 있어야 합니다.
- **낙상 표시**는 선택 기능입니다. Orin에서 TensorRT Python 바인딩과 `yolo11n-pose-320-mixed-fp16.engine`을 준비합니다. 엔진 위치는 `orin/pose_tensorrt_test.py`의 `DEFAULT_ENGINE`에서 확인하며, 계정 이름이나 설치 위치가 다르면 그 경로를 바꿉니다. 대시보드 연결은 RGB 관절 판단을 사용합니다.
- **단독 앱의 Whisper WAV 시험**은 `AI/` 폴더에서 `bash orin/robot-start.sh --wav /경로/테스트.wav`로 진행합니다. 한 개의 녹음을 인식해 스피커로 답하는 시험이며 Typecast를 사용합니다.
- **카메라가 사용 중**이라는 오류가 나면 이미 실행된 로봇 앱이나 별도 카메라 테스트가 RealSense를 사용 중인지 확인합니다.
- **대화가 늦으면** Windows의 Whisper 준비 상태, Orin의 `[외부 STT 기본 인식 …s]` 로그, `AI:` 응답과 스피커 첫 소리 시점을 차례로 확인합니다.

## 모델과 학습 현황

2026-12-10에 확인한 `AI` 브랜치의 실행 설정입니다. 실제 장비의 실행 버전과 전체 통합 검증 결과는 별도로 확인합니다.

| 역할 | 현재 실행 설정 | 관련 파일 |
| --- | --- | --- |
| 대화 | Windows의 Kanana 1.5 8B Instruct + v9e LoRA | [start-kanana.cmd](pc/start-kanana.cmd) |
| 음성 인식 | Windows의 Whisper small (CPU INT8), Orin에서 SSH 터널로 호출 | [stt_server.py](pc/stt_server.py), [ROS 실행 파일](../ros2_ws/start-mobi-ros.sh) |
| 장면 이해 | Orin의 Qwen3-VL 4B | [start-qwen.sh](orin/start-qwen.sh) |
| 자세·낙상 | Orin의 YOLO Pose TensorRT 경로 | [pose_fall_runtime.py](orin/pose_fall_runtime.py) |
| 젬마 연구 | 순정 Gemma 4 E4B IT를 실험 기준으로 유지. 8에포크 후보는 연구용 보존 | [학습·평가 현황](reports/gemma-status.md) |

젬마 후보는 개발 영상에서 개선됐지만 일반 이미지 퇴행과 질문 형식에 따른 오류가 남아 있습니다. 현재 실행 코드에 젬마를 통합한 상태로 표시하지 않습니다. 학습 설정·평가 조건·후속 계획은 위 보고서에서 함께 관리합니다.

모델 파일의 배치 경로와 공유 상태는 [models/README.md](../models/README.md)를 참고합니다.

## 별도로 관리하는 파일

v9e LoRA는 별도로 전달합니다. API 키, 얼굴 등록 데이터와 기억 DB는 각 장비에서 관리합니다.

typecast API키는 별로 발급 필요.
