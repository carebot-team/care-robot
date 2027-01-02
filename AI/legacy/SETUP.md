# Windows PC와 Orin 연결

예전 카나나·Qwen 구성의 SSH 터널과 방화벽 설정입니다. 지금 쓰는 실행 순서는 [Orin 안내](../orin/README.md#2-서버-실행-순서)에 있습니다. [Gemma 독립 시험](../gemma/README.md)은 별도의 실행 절차를 사용합니다.

## PC 서버 연결 확인

[Windows 설치 안내](kanana/README.md)에 따라 서버를 준비한 뒤 PowerShell에서 확인합니다.

```powershell
curl.exe --max-time 5 http://127.0.0.1:8081/health
```

Orin에서는 `start-mobi-pc.cmd`의 SSH 터널로 `127.0.0.1:18081`에 접속합니다. 카나나 서버는 PC의 `127.0.0.1`에서만 열려 있어 Wi-Fi에서는 접속할 수 없습니다. 벤치마크를 PC에서 돌리면 `config.json`에 `127.0.0.1:8081`, Orin에서 돌리면 `127.0.0.1:18081`을 지정합니다.

### Whisper와 통합 실행 파일 준비

[Windows 음성 인식 설정](kanana/README.md#4-외부-whisper와-통합-실행-파일-준비)을 완료한 뒤 아래 순서대로 연결합니다.

## 1. Orin 연결 설정

[Orin 설치 안내](../orin/README.md)를 확인하세요. 아래 파일 경로는 AI 폴더 기준입니다.

`orin/robot_runtime.py` 위쪽에서 마이크 장치와 카나나·Qwen 서버 주소를 설치 환경에 맞춥니다.

| 설정 | 바꿀 때 |
| --- | --- |
| `SLM_URL` | 기본값 `http://127.0.0.1:18081/v1/chat/completions` (SSH 터널). `start-mobi-pc.cmd`가 켜져 있어야 합니다. |
| `MIC_DEVICE` | 다른 마이크를 쓸 때 `arecord -l`에 표시된 ALSA 카드 이름·장치 번호 확인 |
| `VLM_URL` | 지금 기본값은 PC Gemma(`18081`)입니다. 같은 Orin의 Qwen(`8080`)을 쓰려면 단독 앱은 `MOBI_VLM_URL`, ROS 2 실행은 `vlm_url:=`로 `http://127.0.0.1:8080/v1/chat/completions`를 지정 |
| `USE_FALL_POSE` | TensorRT 엔진 준비 전에는 `False`로 두면 카메라·대화 기능만 시험 가능 |

### 2. 서버 실행 순서

각 터미널에서 먼저 `cd`로 저장소의 최상위 폴더에 들어갑니다. 설치 위치나 폴더 이름이 아래 예시와 다르면 `cd` 뒤의 경로를 실제 위치로 바꿉니다.

1. **Windows PowerShell**에서 카나나, 외부 Whisper STT, SSH 터널을 한 번에 시작합니다. SSH 비밀번호를 입력한 뒤 터널 창을 열어 둡니다.

   ```powershell
   cd "$HOME\Documents\GitHub\care-robot"
   .\AI\legacy\kanana\start-mobi-pc.cmd
   ```

   Windows에서 카나나는 `8081`, Whisper는 `8082`를 사용합니다. Orin은 SSH 터널을 통해 `127.0.0.1:18083`에서 Windows의 Whisper에 연결합니다.

   Orin 주소의 기본값은 `10.10.16.202`입니다. Orin의 Wi-Fi IP는 DHCP로 바뀔 수 있으므로 Orin에서 `ip -br addr`로 확인하고, 다르면 실행 전에 PowerShell에서 `$env:MOBI_ORIN_HOST = "<Orin IP>"`를 지정합니다.

2. **Orin SSH 창 1**에서 Qwen을 시작합니다. 최초 설치 확인이 필요하면 같은 명령 뒤에 `--check`를 붙입니다.

   ```bash
   cd ~/care-robot-ai-readme
   bash AI/legacy/qwen/start-qwen.sh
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

ROS 2는 기본 설정에서 같은 네트워크의 기기끼리 인증 없이 토픽을 주고받습니다. 그래서 방화벽이 없으면 같은 Wi-Fi의 다른 컴퓨터가 D435 카메라 토픽을 볼 수 있습니다. [아키텍처 문서](../../docs/architecture.md) 3장대로 ROS 토픽은 Orin 안과 터틀봇 파이(이더넷선) 사이에서만 오가고, 외부 PC와는 HTTP와 SSH 터널로만 연결합니다. 이를 위해 Orin에 아래 방화벽을 적용했습니다(2026-12-17).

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

[Orin 코드별 역할](../orin/README.md#3-코드별-역할) · [Windows 실행 파일](kanana/README.md)
