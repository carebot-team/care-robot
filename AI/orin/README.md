# Jetson Orin 앱

[모비 AI](../README.md) · [Gemma 설치](../gemma/README.md) · [예전 Windows 서버](../legacy/kanana/README.md)

Jetson Orin의 ROS 2가 마이크와 RealSense 카메라를 읽습니다. **Windows의 Whisper로 받아쓰기 → Windows의 Gemma 4 E4B로 답변 생성 → Orin에서 Typecast로 음성 재생** 순서로 대화합니다. 카메라 장면 판단도 같은 Windows Gemma 서버가 맡고, ROS 2 대화 노드가 웹 대시보드를 제공합니다. Orin에는 언어·비전 모델을 설치하지 않습니다.

### 1. 설치 전에 준비할 것

| 준비할 항목 | 어디에 두는지 또는 어떻게 연결하는지 |
| --- | --- |
| ROS 2 Jazzy | Orin에 설치. `colcon`으로 이 저장소의 ROS 2 워크스페이스를 빌드합니다. |
| Gemma 4 E4B IT Q4_K_M + 이미지 프로젝터 + Q LoRA | **Windows PC**에 설치. [Gemma PC 준비](../gemma/README.md#pc-준비)의 `MOBI_WEIGHTS`, `MOBI_SERVER`를 설정합니다. PC의 로컬 포트 `8081`이 Orin의 SSH 터널 포트 `18081`로 연결됩니다. |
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

[서버 주소와 로컬 설정](../legacy/SETUP.md#1-orin-연결-설정)을 확인하세요.

Typecast API 키는 별도로 발급받아 장비에서만 관리합니다. API 키를 현재 터미널에 입력할 수 있습니다. 아래 방식은 키 입력을 화면에 표시하지 않습니다.

```bash
read -rsp 'Typecast API key: ' TYPECAST_API_KEY
echo
export TYPECAST_API_KEY
```

항상 불러오게 하려면 GitHub 폴더 바깥의 `~/.config/care-robot/env`에 값을 `export TYPECAST_API_KEY=...` 형식으로 저장합니다. `start-mobi-ros.sh`가 실행하는 `run-real.sh`에서 해당 파일을 읽습니다. 관리자 PIN은 대시보드의 관리자 화면에서 설정할 수 있고, 저장 파일도 GitHub 폴더 바깥에 생성됩니다.

### 2. 서버 실행 순서

1. **PC** (PowerShell, 저장소 최상위 폴더). `MOBI_SSH`는 호스트 키를 미리 확인한 Orin SSH 별칭입니다. 아래 경로는 예시이니 실제 경로로 바꾸세요. `MOBI_WEIGHTS`에는 [세 파일](../gemma/README.md#pc-준비)이 모두 있는 폴더를 넣습니다.

   ```powershell
   $env:MOBI_WEIGHTS = 'C:\models\mobi'
   $env:MOBI_SERVER = 'C:\llama\llama-server.exe'
   $env:MOBI_SSH = 'my-orin'
   .\AI\gemma\start-mobi-ros-pc.cmd
   ```

   Gemma 서버 창(127.0.0.1:8081)과 Whisper 창(127.0.0.1:8082)을 열고, Orin `18081`→PC `8081`, Orin `18083`→PC `8082`, PC `18090`→Orin `8090` 터널을 연결합니다. 8081에 다른 서버가 떠 있으면 Gemma 모델과 Q LoRA인지 확인하고, 아니면 오류로 멈춥니다. 이 창은 켜 둡니다.
2. **Orin**: `bash ~/care-robot/ros2_ws/start-mobi-ros.sh` (저장소 위치에 맞게 바꿉니다)
3. 대시보드: PC 브라우저에서 `http://127.0.0.1:18090`
4. `대화 준비 완료`가 나오면 “모비야”라고 부릅니다. 자세한 규칙은 [대화 노드 설명](../../ros2_ws/src/care_bringup/README.md#대화-노드-conversation-orin-전용)에 있습니다.

Orin 방화벽과 SSH 설정은 [예전 연결 순서](../legacy/SETUP.md#2-서버-실행-순서)와 같습니다. Gemma가 꺼지거나 터널이 끊기면 장면 판단은 `unknown`/`other`, 대화는 고정 문장으로 이어집니다.

#### 짧은 명령으로 켜기

매번 같은 값을 입력하지 않으려면 PC와 Orin에 작은 실행 파일을 한 번만 만들어 둡니다. 주소와 경로가 들어가므로 저장소에는 올리지 않습니다.

**PC** (PowerShell). 경로와 SSH 별칭을 실제 값으로 바꿔 붙여넣습니다. 다음부터는 `~\mobi.cmd`만 입력합니다.

```powershell
@'
@echo off
set "MOBI_WEIGHTS=C:\models\mobi"
set "MOBI_SERVER=C:\llama\llama-server.exe"
set "MOBI_SSH=my-orin"
call "C:\path\to\care-robot\AI\gemma\start-mobi-ros-pc.cmd"
'@ | Set-Content "$HOME\mobi.cmd" -Encoding ascii
```

**Orin**. 저장소 위치에 맞게 바꿔 붙여넣습니다. 다음부터는 `~/mobi.sh`만 입력합니다. 바퀴 주행은 꺼진 채로 시작합니다.

```bash
cat > ~/mobi.sh <<'EOF'
#!/usr/bin/env bash
exec bash "$HOME/care-robot/ros2_ws/start-mobi-ros.sh" enable_motion:=false "$@"
EOF
chmod +x ~/mobi.sh
```

### 3. 코드별 역할

아래 경로는 `AI/` 기준입니다. Python 코드, 설치 목록, 대시보드 웹 파일은 `orin/` 폴더에 있습니다.

일반 실행에서는 Windows의 `gemma/start-mobi-ros-pc.cmd`가 Gemma, Whisper, SSH 터널을 켜고, Orin의 `start-mobi-ros.sh`가 외부 Whisper 주소를 설정한 뒤 ROS 2를 실행합니다.

| 파일 | 역할과 연결 관계 |
| --- | --- |
| `gemma/start-mobi-ros-pc.cmd` | Windows에서 Gemma(`gemma/inference/serve.py`, 고정 포트 8081)와 Whisper 서버를 켜고 Orin과 SSH 터널을 연결합니다. |
| `pc/stt_server.py` | Windows에서 Whisper `small`을 CPU INT8로 실행하고 `127.0.0.1:8082`에서 음성 인식 요청을 받습니다. |
| `../ros2_ws/start-mobi-ros.sh` | Orin에서 외부 STT 주소로 `http://127.0.0.1:18083`을 설정하고 ROS 2를 시작합니다. |
| `orin/robot-start.sh` | 단독 앱의 점검과 WAV 시험에 사용합니다. `~/pyvenv`와 로컬 설정을 불러오고 `--check`, `--model`, `--wav` 인자를 Whisper 실행 코드에 전달합니다. |
| `legacy/` | 예전 카나나(PC)·Qwen(Orin) 실행 파일입니다. 현재 실행 경로에서는 쓰지 않습니다. |
| `orin/requirements.txt` | 공유 코드에서 직접 사용하는 Whisper, OpenCV, HSEmotion, ONNX Runtime 등 Python 패키지 목록입니다. RealSense와 TensorRT는 Orin 환경에서 준비합니다. |
| `orin/voice_vision_chat_whisper.py` | `STT_URL`이 설정되면 녹음한 음성을 외부 Whisper에 보내고 전사 결과를 받습니다. 복약이나 가족 연락처럼 문맥이 중요한 경우에는 필요에 따라 다시 인식하거나 확인 질문으로 연결합니다. |
| `orin/robot_runtime.py` | 마이크 녹음의 시작·종료, 카메라 관찰, Gemma 호출(장면 판단 `VLM_URL`, 대화 `SLM_URL`, 기본 모두 `http://127.0.0.1:18081/v1/chat/completions`), 대화 이력과 사용자별 기억, Typecast 음성 생성, 스피커 재생, 대시보드를 관리합니다. 대화 서버 주소는 `MOBI_SLM_URL` 환경 변수로 바꿉니다. 장면 판단 주소는 ROS 2 실행에서는 `MOBI_VLM_URL`이 아니라 launch 인자로 바꿉니다(예: `start-mobi-ros.sh vlm_url:=http://127.0.0.1:18081/v1/chat/completions`). `MOBI_VLM_URL`은 단독 앱에서만 장면 판단에 쓰입니다. 마이크 장치는 이 파일에서 설정합니다. |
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
