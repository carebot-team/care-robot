# ReSpeaker 마이크와 스피커

대상은 **ReSpeaker XVF3800 USB 4-Mic Array**와 보드의 JST 출력에 연결한 **Mono Enclosed Speaker 4Ω·5W**입니다. Orin은 ReSpeaker USB 장치를 녹음과 재생에 사용합니다. 스피커 자체를 별도 USB 장치로 찾지 않습니다.

## 설정과 확인

`orin_peer.py`, `devices.py`, `speaker.py`, `direction.py`, `orin.sh`를 같은 개인 시험 디렉터리에 둡니다. 기존 `voice.local.env`의 Typecast 설정은 유지하고, 예전 USB PnP 마이크나 Bluetooth 스피커를 지정한 값은 새 장치에 맞추세요. 명시한 장치가 없으면 다른 기본 장치로 넘어가지 않습니다.

ReSpeaker 한 대를 사용할 때의 `voice.local.env` 오디오 설정 예시입니다.

```sh
export MOBI_MIC_NAME='reSpeaker'
export MOBI_MIC_CHANNEL=1
export MOBI_SPEAKER_VOLUME=30
unset MOBI_MIC_RATE
unset MOBI_SINK
```

출력 장치를 직접 지정하려면 `pactl list short sinks`에 나온 ReSpeaker의 정확한 이름을 `MOBI_SINK`에 넣습니다. 여러 입력 장치가 일치하면 `MOBI_MIC_NAME`을 고유한 이름 일부로 좁힙니다. 자동 선택은 유일한 장치에만 적용합니다.

```sh
~/mobi-gemma-trial/orin.sh check
```

이 명령은 녹음·재생·Typecast 호출 없이 선택된 입력/출력 정보를 JSON으로 출력합니다. 입력의 `rate`, `channels`, `channel`과 출력의 `name`, `bluetooth: false`, `volume_percent: 30`을 확인합니다. 이후 [PC 음성 실행](../README.md#orin-음성-시험-준비)으로 짧은 발화와 답변 재생을 시험합니다. `~/mobi/mobi`를 쓰는 기존 개인 시험 환경은 해당 수신기와 위 세 보조 모듈도 함께 업데이트해야 합니다.

## 처리 방식

| 항목 | 동작 |
| --- | --- |
| 마이크 선택 | 실제 `/proc/asound/card*/stream*`의 Capture 프로필 확인 |
| ReSpeaker 입력 | 지원이 확인된 16kHz 2/6채널 또는 48kHz 2채널로 수집 |
| STT 채널 | 선택한 한 채널만 사용. 처리음과 원시 마이크들을 평균내지 않음 |
| 48kHz 입력 | 선택 후 SoX로 실제 16kHz mono PCM 변환 |
| 스피커 출력 | ReSpeaker USB sink에 명시적으로 재생; 유선은 같은 음성을 L/R 양쪽에 전달 |
| 유선 스피커 | Bluetooth 무음 유지 스트림과 1.5초 연결 대기 없음; 긴 Bluetooth 패딩 대신 짧은 시작/끝 여유 사용 |
| 기존 Bluetooth | 명시적으로 선택하면 기존 연결 유지·패딩 사용 |
| 녹음 시점 | 기존처럼 답변 재생 완료 후 `listen` 요청에만 녹음 |

물리 마이크 4개가 USB 입력 4채널을 뜻하지는 않습니다. 공식 기본 구성의 처리 출력은 인덱스 0(Conference), 1(ASR)이지만 펌웨어 및 저장된 라우팅 설정에 따라 달라질 수 있습니다. 코드의 기본 1은 초기 선택이며 실제 장치에서 0/1의 음성인식 품질을 확인해야 합니다. 이 코드는 펌웨어나 ALSA 믹서 설정을 변경하지 않습니다.

ReSpeaker를 통해 스피커로 내보낸 오디오는 온보드 에코 제거의 재생 참조 경로를 사용할 수 있습니다. 실제 에코 제거 품질과 스피커 음량은 실기기에서 확인해야 합니다. 로봇을 회전하거나 이동시키지 않습니다.

## 호출어와 음원 방향

대기 중에는 문장 첫머리의 “모비야”로 대화를 시작합니다. “모 비야.”처럼 띄어쓰기와 뒤따르는 문장부호도 허용합니다. 호출어만 말하면 안내 뒤에 질문하고, “모비야, 오늘 뭐 할까?”처럼 한 번에 질문해도 됩니다. 후속 질문은 호출 없이 가능합니다. 15초 무음 후에는 다시 불러 주세요.

**대기 중 음성 처리** — Orin이 감지한 발화의 음성 데이터를 SSH로 PC에 보내고 PC의 로컬 Whisper가 받아씁니다. 호출어가 없으면 앱은 해당 음성과 인식문을 파일이나 로그에 저장하지 않고, 인식문을 화면에 표시하거나 장면 조회·Gemma·TTS로 전달하지 않습니다. 대화가 시작된 뒤에는 질문과 답변이 PC 화면에 표시됩니다.

**호출 인식 점검** — “모비아”, “무비야”, “보비야”처럼 발음이 흘러 받아쓴 말도 호출로 봅니다. 규칙은 `wake.py`의 `CALL_PATTERN`이며 ROS 대화 노드의 `wake_gate.py`와 같게 유지합니다. 변형을 더 추가하기 전에 동의한 시험 발화로 호출 누락과 일반 대화 중 잘못 깨어난 횟수를 각각 확인하세요. 대기 중 주변 대화를 수집하지 마세요.

### 대화 중 위급 요청과 낙상 호소

호출 후 “숨을 못 쉬겠어요”, “살려줘”, “119 불러줘”라고 말하면 낙상을 먼저 언급하지 않아도 정해진 119 연락 안내를 재생하도록 요청합니다. “119 번호가 뭐예요” 같은 단순 문의와 번역 요청은 구분합니다. 모비가 직접 전화를 걸지는 않습니다.

“할머니가 넘어지셨어요”처럼 다른 사람의 낙상을 높임말로 알리는 경우에도 안부를 확인합니다. 직후 “안 아파요”, “아니요 괜찮아요”처럼 상태를 확인해 주면 안심 답변을 하고, 일어날 수 없다는 호소가 함께 있으면 긴급 안내를 우선합니다.

호출 후 “넘어졌는데 못 일어나요”처럼 말하면 장면 조회와 자유 답변 생성보다 먼저 기존 낙상 안내를 스피커로 요청합니다. “넘어졌어요”처럼 상태가 분명하지 않으면 안부를 묻고 다음 발화 한 번을 확인합니다. 대기 상태로 돌아가면 이 문맥을 지웁니다.

낙상과 통증을 함께 말한 직후에도 다음 한 발화까지 연결합니다. 예를 들어 “넘어졌는데 무릎이 아파요” 다음에 “못 일어나요”라고 말하면 119 연락 안내를 재생하도록 요청합니다.

이 경로는 인식된 한국어 문장에 규칙을 적용합니다. 센서 기반 낙상 판정, 무응답 감시, 자동 신고나 보호자 통보를 수행하지 않습니다. 호출어 누락이나 음성 인식 오류가 있으면 안내가 나오지 않을 수 있습니다.

### 말한 방향은 어떻게 알까요?

1. **감지** — ReSpeaker가 마이크 4개로 소리가 온 방향을 추정합니다. Orin은 USB로 [DOA_VALUE](https://github.com/respeaker/reSpeaker_XVF3800_USB_4MIC_ARRAY/blob/master/python_control/xvf_host.py)를 읽어 음성이 감지된 각도(0~359°)만 모읍니다.
2. **계산** — 한 번의 발화에서 얻은 각도를 원형으로 평균냅니다. 예를 들어 359°와 1°의 평균은 0°입니다. 측정값이 2개 미만이거나 방향이 크게 흩어지면 미확인으로 둡니다.
3. **표시** — 보정 전에는 보드 기준 각도만, 보정 후에는 모비 기준 **앞·오른쪽·뒤·왼쪽**도 표시합니다. 화자 식별이나 로봇 회전에는 사용하지 않습니다.

**최초 보정** — 모비 정면과 오른쪽에서 각각 “모비야”라고 부릅니다. PC에 표시된 각도를 Orin의 `voice.local.env`에 `MOBI_DOA_FRONT`, `MOBI_DOA_RIGHT`로 각각 export하고 재시작하세요. 두 방향의 각도 차가 60~120°여야 합니다.

이 음성 모드에서 방향은 **화면 표시 전용**입니다. 목 서보나 주행 제어에 전달하지 않습니다. ROS 실행에서 소리 난 쪽으로 도는 기능은 [대화 노드 설명](../../../ros2_ws/src/care_bringup/README.md#소리-난-쪽으로-돌아보기)에 있습니다.

### Orin에서 방향 조회 권한 확인

방향 조회에는 Orin 실행 환경의 PyUSB(`python -m pip install pyusb`), libusb, USB 장치 접근 권한이 필요합니다. `usb_read_failed`가 나오면 먼저 아래 명령으로 장치 ID와 그룹을 확인하세요. 이 오류는 USB 통신 실패로도 발생할 수 있습니다.

```sh
lsusb -d 2886:001a
getent group plugdev
id -nG
```

장치 ID가 `direction.py`와 같은 `2886:001a`이고 `plugdev` 그룹이 있는 경우에만 다음 예시를 사용하세요. 장치가 표시되지 않으면 먼저 연결과 실제 ID를 확인하세요.

접근 권한이 부족하면 관리자가 기존 규칙과 중복되지 않는지 확인한 뒤 `/etc/udev/rules.d/99-respeaker-xvf3800.rules`에 다음 한 줄을 추가합니다.

```udev
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="2886", ATTR{idProduct}=="001a", MODE="0660", GROUP="plugdev"
```

실행 계정이 그룹에 없을 때만 해당 계정에서 `sudo usermod -aG plugdev "$USER"`를 실행하고 다시 로그인하세요. `sudo udevadm control --reload-rules` 실행 후 장치를 사용 중인 작업이 없을 때 ReSpeaker만 다시 연결하세요. 일반 사용자로 `lsusb`에 표시된 버스와 장치 번호에 해당하는 `/dev/bus/usb/BBB/DDD`의 권한을 확인하고 발화 시 방향 표시를 점검하세요.

공식 자료: [XVF3800 하드웨어·연결](https://wiki.seeedstudio.com/respeaker_xvf3800_introduction/), [USB 채널·음성인식 FAQ](https://wiki.seeedstudio.com/respeaker_xvf3800_faq/), [현재 채널 라우팅 설명](https://github.com/respeaker/reSpeaker_XVF3800_USB_4MIC_ARRAY/blob/master/python_control/readme.md).
