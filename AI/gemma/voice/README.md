# ReSpeaker 마이크와 스피커

대상은 **ReSpeaker XVF3800 USB 4-Mic Array**와 보드의 JST 출력에 연결한 **Mono Enclosed Speaker 4Ω·5W**입니다. Orin은 ReSpeaker USB 장치를 녹음과 재생에 사용합니다. 스피커 자체를 별도 USB 장치로 찾지 않습니다.

## 설정과 확인

`orin_peer.py`, `devices.py`, `speaker.py`, `orin.sh`를 같은 개인 시험 디렉터리에 둡니다. 기존 `voice.local.env`의 Typecast 설정은 유지하고, 예전 USB PnP 마이크나 Bluetooth 스피커를 지정한 값은 새 장치에 맞추세요. 명시한 장치가 없으면 다른 기본 장치로 넘어가지 않습니다.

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

이 명령은 녹음·재생·Typecast 호출 없이 선택된 입력/출력 정보를 JSON으로 출력합니다. 입력의 `rate`, `channels`, `channel`과 출력의 `name`, `bluetooth: false`, `volume_percent: 30`을 확인합니다. 이후 [PC 음성 실행](../README.md#orin-음성-시험-준비)으로 짧은 발화와 답변 재생을 시험합니다. `~/mobi/mobi`를 쓰는 기존 개인 시험 환경은 해당 수신기와 위 두 보조 모듈도 함께 업데이트해야 합니다.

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

ReSpeaker를 통해 스피커로 내보낸 오디오는 온보드 에코 제거의 재생 참조 경로를 사용할 수 있습니다. 실제 에코 제거 품질과 스피커 음량은 실기기에서 확인해야 합니다. 음성 방향(DoA) 조회와 로봇의 회전·이동은 이번 입력/출력 변경에 포함하지 않습니다.

공식 자료: [XVF3800 하드웨어·연결](https://wiki.seeedstudio.com/respeaker_xvf3800_introduction/), [USB 채널·음성인식 FAQ](https://wiki.seeedstudio.com/respeaker_xvf3800_faq/), [현재 채널 라우팅 설명](https://github.com/respeaker/reSpeaker_XVF3800_USB_4MIC_ARRAY/blob/master/python_control/readme.md).
