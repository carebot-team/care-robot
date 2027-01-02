# MCU 시리얼 프로토콜

> 상태: v0.1 초안 (2026-12-17) · 팀 합의 전
> Orin(`care_hardware`)과 MCU 2개(ESP32-S3 화면, Nucleo 바디)가 USB 시리얼로 주고받는 메시지 규칙이다. 펌웨어와 `care_hardware`는 이 문서만 따른다. 바꿀 때는 팀에 알리고 합의한 뒤 바꾼다.
> **[합의]** 표시가 붙은 곳은 팀이 정해야 하는 선택이다. 초안의 값은 추천안이다.

## 0. 범위

| 연결 | 이 문서에서 다루나 |
|---|---|
| Orin ↔ ESP32-S3 (얼굴 표정, 머리 터치) | 다룬다 |
| Orin ↔ Nucleo-F411RE (MPR121 몸통 터치, MPU-6050 기울기·들어 올림) | 다룬다 |
| Orin ↔ STS3215 서보 (서보 어댑터 경유) | 다루지 않는다. 서보 제조사 프로토콜을 `care_hardware/servo_node.py`가 직접 쓴다 |

두 MCU는 같은 프레임 형식과 같은 공통 명령을 쓴다 (Notion 시스템 구성 확정본: "메시지 형식은 하나로 통일").

## 1. 연결 설정

| 항목 | 값 |
|---|---|
| 속도 | 115200 bps **[합의]** (아래 계산상 충분하다. 부족하면 921600으로 올린다) |
| 형식 | 8N1, 흐름 제어 없음 |
| 바이트 순서 | 여러 바이트 숫자는 리틀 엔디언 (STM32, ESP32 모두 기본값) |
| 포트 열기 | `care_hardware`는 포트를 열 때 DTR·RTS를 끈 상태로 연다 (pyserial: `Serial()`로 만들고 `dtr=False`, `rts=False`를 정한 뒤 `open()`). ESP32 보드의 USB-시리얼 칩은 DTR·RTS로 보드를 리셋하거나 다운로드 모드로 넣을 수 있어서, 그냥 열면 포트를 열 때마다 ESP32가 재부팅될 수 있다 |
| 로그 출력 | 명령표 포트에는 프레임만 보낸다. ESP-IDF 로그(`ESP_LOGx`)와 Nucleo `printf`는 이 포트로 내보내지 않는다 (끄거나 다른 포트로). 섞이면 파서가 매번 다시 동기를 맞춰야 하고, 우연히 프레임처럼 보이는 바이트가 생길 수 있다. 부팅할 때 ROM이 찍는 글자는 파서가 버린다 |
| 장치 이름 | 리눅스에서 `/dev/ttyACM*`·`/dev/ttyUSB*`로 잡히고 꽂는 순서에 따라 바뀐다. 시작할 때 `HELLO`(3.1장)로 어느 보드인지 확인한다. udev 규칙으로 `/dev/mobi_face`, `/dev/mobi_body` 고정 이름도 만든다 **[합의]** |

115200 bps는 초당 약 11,500바이트다. 가장 많은 경우(IMU 50Hz 스트리밍, 프레임당 22바이트 + 터치·상태 몇 개)도 초당 1,500바이트 아래라 여유가 크다.

## 2. 프레임 형식

```
┌──────┬──────┬─────┬─────┬─────┬───────────────┬──────┐
│ 0xAA │ 0x55 │ LEN │ SEQ │ CMD │ PAYLOAD (LEN) │ CRC8 │
└──────┴──────┴─────┴─────┴─────┴───────────────┴──────┘
   1      1      1     1     1      0~32 바이트     1
```

| 순서 | 필드 | 크기 | 내용 |
|---|---|---|---|
| 1 | 시작 바이트 | 2 | `0xAA 0x55`. 두 바이트라 데이터 속 우연한 `0xAA`에 덜 속는다 |
| 2 | LEN | 1 | PAYLOAD 바이트 수 (0~32). 32보다 크면 깨진 프레임으로 본다 |
| 3 | SEQ | 1 | 보내는 쪽이 프레임마다 1씩 올리는 번호 (255 다음 0). 방향마다 따로 센다. ACK 짝 맞추기와 빠진 프레임 세기에 쓴다 |
| 4 | CMD | 1 | 3장의 명령 번호 |
| 5 | PAYLOAD | LEN | 명령별 데이터 |
| 6 | CRC8 | 1 | LEN부터 PAYLOAD 끝까지의 CRC-8 |

프레임 전체 길이 = 6 + LEN (최대 38바이트).

**[합의]** Notion 확정본은 "시작 바이트 + 명령 + 데이터 + 체크섬"이다. 여기에 LEN과 SEQ를 더했다. LEN이 없으면 받는 쪽이 명령마다 데이터 길이를 외워야 하고, 모르는 명령이 오면 다음 프레임 위치를 못 찾는다. SEQ는 ACK와 오류 세기에 필요하다.

### 2.1 체크섬: CRC-8

- 다항식 `0x07`, 초기값 `0x00`, 반전 없음 (CRC-8/SMBUS). 확인값: `"123456789"` → `0xF4`
- 단순 합이나 XOR은 바이트 두 개가 바뀌거나 순서가 바뀐 오류를 못 잡는 경우가 많아서 CRC를 쓴다 **[합의]**

```c
uint8_t crc8(const uint8_t *data, size_t len) {
    uint8_t crc = 0x00;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int b = 0; b < 8; b++)
            crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x07) : (uint8_t)(crc << 1);
    }
    return crc;
}
```

```python
def crc8(data: bytes) -> int:
    crc = 0
    for x in data:
        crc ^= x
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc
```

### 2.2 프레임 예시 (구현 확인용)

| 뜻 | 바이트 (16진수) |
|---|---|
| Orin → MCU 하트비트, SEQ=0x10 | `AA 55 00 10 01 50` |
| Orin → ESP32 표정 = 기쁨(1), SEQ=1 | `AA 55 01 01 10 01 2D` |
| Nucleo → Orin 몸통 터치, 전극 0·2 닿음, 1000ms, SEQ=7 | `AA 55 06 07 A0 05 00 E8 03 00 00 A7` |

## 3. 명령표

번호 규칙: **`0x00~0x7F`는 Orin → MCU, `0x80~0xFF`는 MCU → Orin.** 첫 비트만 보면 방향을 안다.

| 범위 | 쓰임 |
|---|---|
| `0x01~0x0F` / `0x80~0x8F` | 공통 (두 MCU 모두) |
| `0x10~0x1F` / `0x90~0x9F` | ESP32-S3 화면 |
| `0x20~0x2F` / `0xA0~0xAF` | Nucleo 바디 |
| 나머지 | 예비 |

### 3.1 공통 명령

| 번호 | 이름 | 방향 | 데이터 | 언제 | ACK |
|---|---|---|---|---|---|
| `0x01` | HEARTBEAT | Orin → MCU | 없음 | 500ms마다 | 없음 |
| `0x02` | HELLO | Orin → MCU | 없음 | 포트를 연 직후, 다시 연결될 때 | ACK 대신 `0x82`로 답 |
| `0x80` | ACK | MCU → Orin | `seq` u8 (받은 프레임의 SEQ), `result` u8 (3.4장) | ACK가 필요한 명령을 받았을 때 | |
| `0x81` | STATUS | MCU → Orin | 아래 표 | 1초마다 | |
| `0x82` | HELLO_REPLY | MCU → Orin | `device` u8 (1=ESP32 화면, 2=Nucleo 바디), `proto_major` u8, `proto_minor` u8 (이 문서 버전. 초안 동안 0.1, 팀 합의 후 1.0), `fw_version` u16 (상위 바이트 major, 하위 바이트 minor. 예: `0x0102` = 1.2) | HELLO를 받았을 때, 부팅 직후 한 번 | |

STATUS 데이터 (11바이트):

| 필드 | 타입 | 내용 |
|---|---|---|
| `device` | u8 | 1=ESP32, 2=Nucleo |
| `uptime_ms` | u32 | MCU가 켜진 뒤 지난 시간 |
| `error_flags` | u16 | 지금 있는 문제 (아래 비트) |
| `rx_bad_frames` | u16 | 켜진 뒤 버린 프레임 수 (CRC 오류, 길이 오류) |
| `tx_dropped` | u16 | 큐가 가득 차 못 보낸 이벤트 수 |

`error_flags` 비트: 0 = MPR121 응답 없음, 1 = MPU-6050 응답 없음, 2 = 수신 버퍼 넘침, 3 = 송신 큐 가득 참, 4 = 화면 초기화 실패, 5 = 하트비트 끊김 상태, 6~15 예비.

- 비트 0·1·4·5는 지금 상태다. 문제가 풀리면 다음 STATUS에서 0이 된다.
- 비트 2·3은 잠깐 생기는 오류라 생기면 켜 두었다가, 다음 STATUS에 한 번 실어 보낸 뒤 지운다.
- `rx_bad_frames`, `tx_dropped`는 MCU가 켜진 뒤로 계속 누적한다 (65535 다음 0).

### 3.2 ESP32-S3 화면

| 번호 | 이름 | 방향 | 데이터 | 언제 | ACK |
|---|---|---|---|---|---|
| `0x10` | SET_EXPRESSION | Orin → ESP32 | `expr` u8 (3.2.1 표) | `/robot/expression`의 `face`가 바뀔 때 | 있음 |
| `0x11` | SET_EYE_GAZE | Orin → ESP32 | `x` i8, `y` i8 (-100~100, 화면 기준 눈동자 방향), `mode` u8 (0=자동 둘러보기, 1=지정 방향) | 쳐다보기 중 최대 10Hz | 없음 |
| `0x12` | SET_BATTERY_LOW **[합의]** | Orin → ESP32 | `low` u8 (부족한 배터리 비트: 0=바퀴(와플 파이), 1=서보와 USB 허브. 나머지 비트가 켜져 있으면 ACK `result=2`) | 부족 여부가 바뀔 때 | 있음 |
| `0x90` | HEAD_TOUCH | ESP32 → Orin | `event` u8 (0=닿음, 1=움직임, 2=뗌), `x` u16, `y` u16 (화면 좌표, 800×480, 첫 손가락 하나만), `t_ms` u32 (ESP32 uptime) | 닿음·뗌은 바로. 닿아 있는 동안은 움직이지 않아도 `움직임`을 10~20Hz로 보낸다 | |

**[합의]** `0x11 SET_EYE_GAZE`는 선택 기능이다. 지금 얼굴 코드는 3~6초마다 스스로 둘러본다. 목 서보로 사람을 쳐다볼 때 눈도 같은 방향을 보게 할지 정한다. 안 하면 이 명령은 빼도 된다.

`0x12 SET_BATTERY_LOW`의 비트가 하나라도 켜져 있으면 화면은 10초마다 5초씩 졸린 얼굴과 큰 배터리를 보여 준다. 그 사이 새 표정이 오면 바로 그 표정으로 바꾸고, 걱정 표정인 동안에는 알림을 미룬다. 어느 배터리인지는 화면에 보이지 않는다. 비트 1은 아직 보내는 쪽이 없다.

#### 3.2.1 표정 번호

`face_expr_t`의 순서와 상관없이 **이 표의 번호가 기준**이다 (`firmware/esp32_face/README.md`). 지금은 `face_expr_t` 순서와 같게 시작했지만, 표정이 늘면 이 표의 끝에만 붙이고 기존 번호는 바꾸지 않는다. `Expression.face` 문자열 → 번호 변환은 `care_hardware`가, 번호 → `face_expr_t` 변환은 ESP32 시리얼 처리 코드가 한다.

| 번호 | `Expression.face` | `face_expr_t` |
|---|---|---|
| 0 | `neutral` | `FACE_EXPR_NEUTRAL` |
| 1 | `happy` | `FACE_EXPR_HAPPY` |
| 2 | `worried` | `FACE_EXPR_WORRIED` |
| 3 | `sad` | `FACE_EXPR_SAD` |
| 4 | `surprised` | `FACE_EXPR_SURPRISED` |
| 5 | `angry` | `FACE_EXPR_ANGRY` |
| 6 | `sleepy` | `FACE_EXPR_SLEEPY` |
| 7 | `wink` | `FACE_EXPR_WINK` |
| 8 | `love` | `FACE_EXPR_LOVE` |
| 9 | `playful` | `FACE_EXPR_PLAYFUL` |
| 10 | `silly` | `FACE_EXPR_SILLY` |
| 11 | `smirk` | `FACE_EXPR_SMIRK` |
| 12 | `cry` | `FACE_EXPR_CRY` |
| 13 | `working_hard` | `FACE_EXPR_WORKING_HARD` |
| 14 | `excited` | `FACE_EXPR_EXCITED` |
| 15 | `confused` | `FACE_EXPR_CONFUSED` |
| 16 | `cool` | `FACE_EXPR_COOL` |

모르는 번호가 오면 ESP32는 표정을 바꾸지 않고 ACK `result=2`(데이터 범위 오류)를 보낸다.

### 3.3 Nucleo 바디

| 번호 | 이름 | 방향 | 데이터 | 언제 | ACK |
|---|---|---|---|---|---|
| `0x20` | SET_IMU_STREAM | Orin → Nucleo | `rate_hz` u8 (0=끔, 최대 50. 50보다 크면 적용하지 않고 ACK `result=2`) | 판단 기준을 맞출 때만 켠다. 부팅 시 기본은 끔 | 있음 |
| `0xA0` | BODY_TOUCH | Nucleo → Orin | `electrodes` u16 (지금 닿아 있는 전극 비트, MPR121 전극 0~11), `t_ms` u32 | 닿은 전극 조합이 바뀔 때마다. 하나라도 닿아 있는 동안은 바뀌지 않아도 200ms마다 다시 보낸다 | |
| `0xA1` | BODY_EVENT | Nucleo → Orin | `kind` u8 (1=들어 올림, 2=내려놓음, 3=기울어짐), `value` i16 (기울어짐: 각도 ×10 도, 들어 올림: 세로 가속도 mg, 내려놓음: 0 고정), `t_ms` u32 | 일이 생긴 순간 한 번 | |
| `0xA2` | IMU_SAMPLE | Nucleo → Orin | `ax ay az` i16 (mg), `gx gy gz` i16 (0.1 도/초), `t_ms` u32 | `SET_IMU_STREAM`으로 켰을 때 그 주기로 | |

- 전극 번호가 몸통 어디에 붙는지(위·아래, 좌·우)는 앞면 커버의 동박 테이프 배치를 정한 뒤 이 문서에 표로 적는다.
- 모든 전극에서 손을 떼면 `electrodes=0x0000`을 한 번 보낸다. 이 프레임은 다시 보내지 않는다 (아무것도 안 닿았으면 200ms 반복도 멈춘다).
- 닿아 있는 동안 다시 보내는 이유: 이벤트는 ACK를 받지 않으므로 "뗌" 프레임 하나가 깨지면 Orin은 계속 닿아 있다고 착각한다. Orin은 BODY_TOUCH가 500ms, HEAD_TOUCH가 300ms 동안 안 오면 손을 뗀 것으로 본다.
- **Nucleo에서 시리얼 송신은 한 태스크만 한다.** 터치 이벤트, 몸 사건, ACK, STATUS 모두 송신 큐에 넣고, 송신 태스크 하나가 꺼내 보낸다. 여러 태스크가 동시에 쓰면 프레임 바이트가 섞인다. (태스크 이름 `TouchTask`, `ImuTask`, `SerialTxTask`, `SerialRxTask`, `txQueue`와 연결은 [firmware/nucleo_body/README.md](../firmware/nucleo_body/README.md)의 FreeRTOS 설계를 따른다.)
- `BODY_EVENT`의 `kind` 번호는 `BodyEvent.msg`의 `LIFTED`, `PUT_DOWN`, `TILTED`와 1:1이다.

**[합의] 판정을 어디서 하나.** 초안은 이렇게 나눴다.

| 무엇 | 판정 위치 | 이유 |
|---|---|---|
| 몸통 터치 톡·쓰다듬기·손 대기 | Orin (`care_hardware`) | 쓰다듬기는 여러 전극이 순서대로 닿는 패턴이라, 기준을 ROS 파라미터로 바꿔 가며 맞추기 쉽다. 펌웨어를 다시 굽지 않아도 된다. Nucleo는 "어느 전극이 닿아 있는지"만 보낸다 |
| 머리 터치 톡·쓰다듬기·손 대기 | Orin (`care_hardware`) | 몸통과 같은 판정 코드를 쓴다. ESP32는 좌표만 보낸다 |
| 들어 올림·내려놓음·기울어짐 | Nucleo (예: `ImuTask`) | 100Hz로 읽어야 정확한데 그걸 다 보내면 낭비다. 기준을 맞출 때만 `IMU_SAMPLE`을 켜서 Orin에서 값을 본다 |

반대로 MCU가 톡·쓰다듬기까지 판정해서 보내도 된다. 그러면 시리얼은 더 단순해지지만, 기준을 바꿀 때마다 펌웨어를 다시 올려야 한다.

### 3.4 ACK 결과 코드

| `result` | 뜻 |
|---|---|
| 0 | 성공 |
| 1 | 모르는 명령 |
| 2 | 데이터 범위 오류 (모르는 표정 번호 등) |
| 3 | LEN이 명령과 안 맞음 |
| 4 | 지금 처리할 수 없음 (초기화 중 등) |

## 4. 주기 한눈에 보기

| 무엇 | 방향 | 주기 |
|---|---|---|
| HEARTBEAT | Orin → 각 MCU | 500ms |
| STATUS | 각 MCU → Orin | 1초 |
| SET_EXPRESSION | Orin → ESP32 | 바뀔 때만 |
| SET_EYE_GAZE | Orin → ESP32 | 최대 10Hz (선택 기능) |
| SET_BATTERY_LOW | Orin → ESP32 | 바뀔 때만 |
| HEAD_TOUCH | ESP32 → Orin | 닿음·뗌 즉시, 닿아 있는 동안 10~20Hz |
| BODY_TOUCH | Nucleo → Orin | 바뀔 때 (MPR121 IRQ) + 닿아 있는 동안 200ms마다 |
| BODY_EVENT | Nucleo → Orin | 사건 때만 |
| IMU_SAMPLE | Nucleo → Orin | 켰을 때만, 최대 50Hz |
| Nucleo 내부 IMU 읽기 | (보내지 않음) | 100Hz |

## 5. 오류 처리

### 5.1 받는 쪽 파서 (양쪽 공통)

1. `0xAA`를 찾고, 다음 바이트가 `0x55`인지 본다. 아니면 계속 찾는다.
2. LEN이 32보다 크면 버린다.
3. 나머지(SEQ, CMD, PAYLOAD, CRC)를 다 받는다. 한 프레임 안에서 바이트 사이가 50ms 넘게 비면 버린다.
4. CRC가 틀리면 버린다.
   - 2~4번에서 버릴 때는 `rx_bad_frames`를 1 올리고, 방금 쓴 `0xAA` **다음 바이트부터** 다시 찾는다 (그 사이에 진짜 프레임 시작이 있을 수 있다).
5. 맞으면 CMD별로 처리한다. 모르는 CMD는 ACK가 필요한 방향(Orin → MCU)이면 `result=1`로 답하고, MCU → Orin이면 경고 로그만 남긴다.

Nucleo와 ESP32 모두 시리얼 수신 태스크(예: `SerialRxTask`)에서 이 순서로 처리한다. 인터럽트에서는 바이트를 링 버퍼에 넣기만 한다.

### 5.2 ACK와 다시 보내기

- ACK가 필요한 명령(`SET_EXPRESSION`, `SET_BATTERY_LOW`, `SET_IMU_STREAM`)은 Orin이 100ms 안에 ACK를 못 받으면 **같은 SEQ로** 최대 2번 다시 보낸다. 그래도 없으면 경고 로그를 남기고 포기한다. `HELLO`도 같은 방법으로 다시 보내되, ACK 대신 `HELLO_REPLY`를 기다린다.
- **ACK가 필요한 명령은 모두 몇 번 받아도 결과가 같게 만든다** ("표정을 기쁨으로"는 두 번 받아도 기쁨이다). 그래서 MCU는 같은 SEQ가 다시 와도 걸러내지 않고 그냥 다시 처리하고 ACK를 보낸다. SEQ로 중복을 거르면 Orin 노드가 재시작해 SEQ가 처음부터 다시 셀 때 첫 명령을 잘못 버릴 수 있다. 나중에 "한 번만 실행"해야 하는 명령(예: 소리 한 번 내기)을 추가하면 이 규칙을 다시 정한다.
- Orin은 ACK의 `seq`가 지금 기다리는 SEQ와 다르면 (늦게 온 예전 ACK) 무시한다.
- MCU → Orin 이벤트(터치, 몸 움직임)는 ACK를 받지 않는다 **[합의]**. USB 시리얼은 거의 깨지지 않고, 놓친 터치 하나보다 늦게 오는 터치가 더 어색하다. 빠진 개수는 Orin이 SEQ 건너뜀으로 세서 로그에 남긴다.

### 5.3 연결 끊김

| 상황 | 감지 | 처리 |
|---|---|---|
| Orin이 멈춤, 케이블 빠짐 (MCU 쪽에서) | HEARTBEAT가 2초 동안 안 옴 | ESP32: `sleepy` 표정으로 바꾸고 기다림 **[합의]**. HEARTBEAT가 다시 오면 마지막으로 받은 표정으로 스스로 돌아간다 (Orin은 끊긴 줄 모를 수 있으므로). Nucleo: 이벤트는 계속 보내되 `error_flags` 비트 5를 켬 |
| MCU가 멈춤, 케이블 빠짐 (Orin 쪽에서) | STATUS가 3초 동안 안 옴, 또는 포트 읽기 오류 | `care_hardware`가 ROS 경고 로그를 남기고 1초마다 포트를 다시 연다. 다시 열리면 HELLO를 보내고, ESP32에는 마지막 표정을 다시 보낸다 |
| MCU가 재부팅됨 | HELLO_REPLY가 예고 없이 오거나 `uptime_ms`가 줄어듦 | 마지막 표정과 IMU 스트리밍 설정을 다시 보낸다 |
| 버전이 다름 | HELLO_REPLY의 `proto_major`가 Orin과 다름 | 에러 로그를 남기고 그 장치 명령은 보내지 않는다. `proto_minor`만 다르면 경고만 남기고 쓴다 |

## 6. ROS 토픽과의 연결 (`care_hardware`)

| 시리얼 | ROS |
|---|---|
| `0x10 SET_EXPRESSION` | `/robot/expression`의 `face` 구독 → 3.2.1 표로 번호 변환. `gesture`, `gaze`는 서보 쪽이라 시리얼과 상관없음 |
| `0x11 SET_EYE_GAZE` | (선택) `/perception/people` + `Expression.gaze`로 방향 계산 |
| `0x12 SET_BATTERY_LOW` | 터틀봇의 `/battery_state` 구독 → `care_hardware`가 전압으로 판정 (기준은 `serial_bridge.md`) |
| `0x90 HEAD_TOUCH` | 판정 후 `/hardware/touch` 발행 (`part=head`) |
| `0xA0 BODY_TOUCH` | 판정 후 `/hardware/touch` 발행 (`part=body`) |
| `0xA1 BODY_EVENT` | `/hardware/body` 발행 (`kind` 그대로) |
| `0xA2 IMU_SAMPLE` | (기준 맞출 때만) `/hardware/imu_raw`로 내보내 `rqt_plot`으로 보기 **[합의]** (토픽 약속 v1에 없는 새 토픽) |
| `0x81 STATUS` | `/diagnostics`로 내보내기 (선택) |

ROS 메시지의 `header.stamp`는 Orin이 프레임을 받은 시각으로 한다. 예외로 `Touch`는 `Touch.msg` 정의("터치가 시작된 시각")에 맞춰, 그 터치의 첫 프레임(머리: `닿음`, 몸통: 0이 아닌 첫 `electrodes`)을 받은 시각을 쓴다. `t_ms`는 MCU 안의 시간이라 Orin 시계와 맞추지 않고, 같은 MCU의 이벤트 사이 간격(터치가 닿아 있던 시간 등)을 잴 때만 쓴다.

## 7. 정해야 할 것 모음

- [ ] LEN·SEQ 추가 (Notion 확정본 형식에서 늘어남)
- [ ] 속도 115200 bps, CRC-8/SMBUS
- [ ] udev 고정 이름 `/dev/mobi_face`, `/dev/mobi_body`
- [ ] 터치 판정 위치: Orin(초안) / MCU
- [ ] `SET_EYE_GAZE` 넣을지
- [ ] `SET_BATTERY_LOW` 추가
- [ ] 하트비트 끊김 때 ESP32 표정 (`sleepy` 초안)
- [ ] MCU → Orin 이벤트에 ACK 안 받기
- [ ] `/hardware/imu_raw` 디버그 토픽 추가 (`architecture.md` 4.8 변경 절차 필요)
- [ ] 부품 도착 후: MPR121 전극 배치표, 기울어짐·들어 올림 기준값

## 변경 기록

| 버전 | 날짜 | 내용 |
|---|---|---|
| v0.1 | 2026-12-17 | 첫 초안. 프레임 형식, 명령표, 주기, 오류 처리. 재검토 반영: 포트 열 때 DTR·RTS, 로그 분리, 터치 재전송·뗌 판정, SEQ 중복 거르기 삭제, 하트비트 복구. PR 리뷰 반영: 장 번호, README 인용 삭제, Touch stamp, 내려놓음 value, rate_hz 범위, 전체 뗌, error_flags 지우기 규칙, fw_version 형식 |
| v0.1 | 2027-01-02 | `0x12 SET_BATTERY_LOW` 추가 (합의 전). 이 명령을 모르는 예전 화면 펌웨어는 ACK `result=1`로 답하고 나머지는 그대로 동작한다 |
