# firmware/esp32_face

Waveshare ESP32-S3 4.3" 터치 화면 펌웨어. 얼굴 표정(LVGL), 머리 터치.

> Orin과는 USB 시리얼로 통신합니다. 명령 번호와 데이터 형식은 [docs/serial_protocol.md](../../docs/serial_protocol.md)를 따릅니다.
> 빌드 결과물(.bin, .elf, build 폴더 등)은 git에 넣지 않습니다.

## 지금 있는 것

| 폴더 | 내용 |
|---|---|
| `face/` | 얼굴 화면 코드. LVGL 9 코드만 있어서 PC 시뮬레이터와 ESP32에서 그대로 같이 쓴다 |
| `sim/` | PC 시뮬레이터 (보드 없이 표정 확인용). `sim/lvgl`은 LVGL v9.5.0 서브모듈 |
| `main/` | 보드용 ESP-IDF 코드. Orin이 시리얼로 보낸 표정을 `face/`로 보여 주고, 머리 터치를 Orin에 보낸다 |

## 화면 켜기 (`main/`)

> 상태 (2026-12-22): 실물 보드에서 부팅, PSRAM 8MB, 화면 신호 주사율(처음 타이밍에서 58.5Hz)을 로그로, 시험 그림이 잘 보이는 것을 눈으로 확인했다. 얼굴도 표정 17개가 화면에 잘 나오는 것을 확인했다.

### 빌드하고 올리기

ESP-IDF v5.5 터미널에서 실행한다. 보드는 **UART**라고 적힌 USB-C 포트에 꽂는다.

```bash
git submodule update --init firmware/esp32_face/sim/lvgl  # 처음 한 번 (LVGL v9.5.0)
cd firmware/esp32_face
idf.py build
idf.py -p COM번호 flash
```

#### Orin에 꽂힌 채로 올리기

보드를 빼지 않고, PC에서 빌드한 펌웨어를 Orin에서 올린다. 리눅스, WSL, Windows의 Git Bash에서 실행한다.

```bash
idf.py build
tools/flash_on_orin.sh 사용자@Orin주소
```

- 시리얼 브리지가 켜져 있으면 포트를 쓰는 중이라 올리지 않고 멈춘다. 브리지를 끄고 다시 한다.
- 올리는 동안 화면이 꺼지고, 끝나면 보드가 저절로 다시 켜진다.

처음 한 번 Orin에서 준비한다.

```bash
python3 -m venv ~/esptool-venv
~/esptool-venv/bin/pip install esptool==4.12.0   # ESP-IDF v5.5에 든 것과 같은 버전
```

포트 이름 `/dev/mobi_face`도 있어야 한다 ([Orin 포트 설정](../../ros2_ws/src/care_hardware/serial_bridge.md#orin-포트-설정-처음-한-번)).

#### 포트와 확인용 설정

UART 포트로는 Orin과 주고받는 프레임만 나간다. **로그는 `USB`라고 적힌 다른 USB-C 포트**로 나가므로, 보려면 그 포트도 꽂고 그쪽 COM 번호로 `idf.py -p COM번호 monitor`를 쓴다.

Orin이 없으면 2초 뒤 졸린 표정이 된다 (하트비트 끊김). `idf.py menuconfig` → `Mobi face`에서 확인용 기능을 켤 수 있다.

| 설정 | 하는 일 |
|---|---|
| `MOBI_DEMO` | Orin 없이 3초마다 다음 표정, 로그에 fps |
| `MOBI_DEMO_BATTERY` | Orin 없이 기본 표정에서 배터리 부족 알림 |
| `MOBI_SHOW_TOUCH` | 만진 곳에 노란 점 |
| `MOBI_TEST_PATTERN` | 얼굴 대신 화면 시험 그림 |

### 켜지는 순서

1. I2C로 CH422G(IO 확장 칩)를 켠다. 패널 리셋, 백라이트가 ESP32가 아니라 이 칩에 달려 있어서 가장 먼저 해야 한다.
2. 패널 리셋을 풀고 20ms 기다린다 (ST7262는 리셋 해제에서 DISP=H까지 10ms 이상, 11.1장).
3. RGB 신호를 내보내기 시작한다.
4. 첫 그림을 그린 다음 DISP를 올린다. DISP는 패널 표시와 백라이트 전원에 같이 묶여 있어서, 먼저 올리면 켜질 때 쓰레기 화면이 보인다.

### 설정과 이유

| 설정 | 값 | 이유와 근거 |
|---|---|---|
| 핀 | `board.h` | 회로도의 핀 표와 Waveshare 문서의 핀 표가 같다 |
| 색 | RGB565, 데이터 선 16개 | 패널은 24비트지만 보드에 R3~R7, G2~G7, B3~B7만 연결돼 있다 (회로도 PORT1) |
| PCLK | 24MHz | ST7262 범위가 23~27MHz(52쪽). 240MHz ÷ 10으로 나눠떨어져 클록이 고르다 |
| 가로 | 펄스 4, 앞뒤 여백 44 / 44 | 52쪽 범위(4~48) 안에서 넓게 잡았다. 한 줄 4 + 44 + 800 + 44 = 892 PCLK (범위 808~896). 바운스 버퍼를 채울 시간이 10줄에 342us에서 372us로 는다 |
| 세로 | 펄스 4, 앞뒤 여백 8 / 8 | 52쪽 표준값. 전체 4 + 8 + 480 + 8 = 500줄 (범위 488~504). 24MHz ÷ (892 × 500) = 약 53.8Hz |
| PCLK 에지 | 하강에서 데이터 변경 | 패널이 상승 에지에 읽는다고 본 **가정**. 극성 핀(DCLKPOL) 상태가 회로도에 없어 실물로 확인한다 |
| 프레임 버퍼 | PSRAM 2장 (750KB × 2) | 내부 SRAM(512KB)에 안 들어간다. 한 장을 내보내는 동안 다른 장에 그린다 |
| 바운스 버퍼 | 내부 SRAM 10줄 × 2 | 화면은 표시 구간에 초당 약 48MB를 쉬지 않고 읽는다. PSRAM을 CPU와 나눠 쓰다 늦으면 화면이 밀리므로, 내부 SRAM에 미리 옮겨 두고 내보낸다 |
| PSRAM | 8선 80MHz | 모듈이 N16R8이다. 120MHz는 ESP-IDF에서 실험 기능이라 쓰지 않는다 |

자료: [회로도](https://files.waveshare.com/wiki/ESP32-S3-Touch-LCD-4.3/ESP32-S3-Touch-LCD-4.3-Sch.pdf), [ST7262](https://files.waveshare.com/wiki/common/ST7262.pdf), [CH422G](https://files.waveshare.com/wiki/common/CH422DS1_EN.pdf)

### 시험 그림 보는 법

`idf.py menuconfig` → `Mobi face` → `Show LCD test patterns`를 켜고 올리면 얼굴 대신 나온다.
3초마다 바뀐다. 로그의 Hz가 expected와 비슷해야 한다.

| 그림 | 정상 | 이상하면 |
|---|---|---|
| color bars | 왼쪽부터 빨강, 초록, 파랑, 흰색, 검정 | 색이 바뀌면 데이터 핀 순서 |
| data lines | 파랑 5줄, 초록 6줄, 빨강 5줄. 색마다 오른쪽으로 갈수록 밝다 | 순서가 튀는 줄의 데이터 핀 |
| gradient | 세 색이 고르게 밝아진다 | 점이 튀면 PCLK 에지 |
| border | 네 가장자리에 1픽셀 흰 선이 모두 보인다 | 한쪽이 잘리면 앞뒤 여백. 계속 밀리면 PSRAM 속도 부족 |

### 얼굴 그리기 (`lvgl_port.c`)

- LVGL은 DIRECT 모드로 프레임 버퍼에 바로 그리고, 다 그리면 보여줄 버퍼만 바꾼다. 이전 버퍼가 화면에 다 나갔다는 신호(`on_frame_buf_complete`)를 받은 다음에 다시 그려서, 그리는 중인 그림이 보이지 않는다.
- LVGL 태스크와 바운스 버퍼를 채우는 인터럽트는 **둘 다 코어 0**에서 돈다 (이유는 아래). LVGL 함수는 LVGL 태스크에서만 부른다.

#### 화면이 옆으로 지지직거린 문제 (2026-12-22)

- **증상:** 표정이 바뀌거나 눈이 움직일 때만 그림이 옆으로 튀었다.
- **원인:** LVGL을 코어 1에 뒀더니 LVGL과 바운스 버퍼 인터럽트가 동시에 PSRAM을 썼다. 버퍼 하나(10줄)를 342us 안에 채워야 하는데 그리는 동안 최대 0.8ms까지 걸렸다.
- **고침:** LVGL을 인터럽트와 같은 코어 0으로 옮겼다. 인터럽트가 채우는 동안 그리기가 멈추므로 PSRAM을 나눠 쓰지 않는다. 가로 여백도 넓혀 시간을 더 줬다.

같은 표정(신남)으로 버퍼 채우는 시간을 잰 값:

| 설정 | 평균 / 최대 | 허용 | 늦은 횟수 | fps |
|---|---|---|---|---|
| LVGL 코어 1 (처음) | 212 / 799us | 342us | 5784번 중 1999번 | 20.5 |
| 내부 SRAM에 그린 뒤 PSRAM으로 복사, 코어 1 | 229 / 728us | 342us | 5986번 중 2043번 | 15.0 |
| LVGL 코어 0 | 85 / 318us | 342us | 0 | 24.1 |
| LVGL 코어 0 + 가로 여백 48 / 44 | 76 / 328us | 373us | 0 | 26.4 |

시험용 펌웨어에서 버퍼 채우기를 직접 하면서 쟀다. 코어 0이어도 가로 여백이 좁으면 다른 표정에서 드물게 346us로 넘친 적이 있어 여백을 넓혔다.

### 머리 터치 (`touch.c`)

- 터치 칩은 GT911이다. INT를 L로 잡고 리셋을 풀면 I2C 주소가 0x5D로 정해진다.
- 안 닿아 있으면 인터럽트만 기다리고 I2C를 쓰지 않는다. 닿아 있는 동안은 66ms마다(약 15Hz) `움직임`을 보낸다.
- 톡, 쓰다듬기, 손 대기 구분은 Orin의 `touch_gesture.py`가 한다. 보드는 좌표만 보낸다.

### 시리얼 (`serial_link.c`, `serial_frame.c`)

[시리얼 규격](../../docs/serial_protocol.md) v0.1을 따른다.

- 태스크 두 개가 코어 1에서 돈다. `serial_rx`는 받은 프레임 처리, 1초마다 STATUS, 하트비트 확인을 하고, `serial_tx`만 UART에 쓴다. 여러 태스크가 보내도 큐를 거쳐서 프레임이 섞이지 않는다.
- `SET_EYE_GAZE`는 팀 합의 전이라 받아도 아무것도 하지 않는다.
- 표정 번호는 `s_expressions[]` 표로 바꾼다. `face_expr_t` 순서와 상관없다.

### 조심할 것

- GPIO0, 3, 45, 46은 부팅 방식을 정하는 핀인데 이 보드는 화면 신호(G3, VSYNC, G4, HSYNC)로도 쓴다. GPIO0은 BOOT 버튼이기도 해서, 화면이 켜진 동안 BOOT를 누르지 않는다.
- CH422G는 I2C 주소가 곧 명령이다. 0x24(설정)와 0x38(출력)을 쓰니 같은 버스에 이 주소의 장치를 달지 않는다.
- UART로 `printf`를 하지 않는다. Orin 파서가 프레임 사이에 섞인 글자를 매번 걸러야 한다. 부팅할 때 ROM이 찍는 글자는 막을 수 없어서 Orin이 버린다.

## 얼굴 (`face/`)

눈동자 없는 파란 로봇 눈 두 개. 표정마다 눈 모양이 바뀌고, 주변 효과(볼터치·눈물 등)가 붙는다.
평소에는 2~5초마다 깜빡이고, 3~6초마다 다른 곳을 본다.

```c
#include "face_ui.h"

face_ui_init(lv_screen_active());          /* 처음 한 번 */
face_ui_set_expression(FACE_EXPR_HAPPY);   /* 표정 바꾸기 (부드럽게 변함) */
face_ui_set_battery_low(true);             /* 배터리 부족 알림 켜기 */
```

바깥에서는 `face_ui.h`의 함수만 쓴다. 표정 변경은 `face_ui_set_expression()` 하나로만 한다.

| 파일 | 역할 |
|---|---|
| `face_ui.c/.h` | 바깥에서 부르는 창구, 표정 목록(`face_expr_t`) |
| `robot_eyes.c/.h` | 눈 그리기, 표정 프리셋 표 `s_presets[]`, 깜빡임·둘러보기 |
| `battery_alert.c/.h` | 배터리 부족 알림의 큰 배터리 그림 |
| `robot_fx.c/.h` | 주변 효과: 통통·반짝이·볼터치·눈물·땀·하트·zzz·펄쩍·느낌표·떨림 |

### 배터리 부족 알림

`face_ui_set_battery_low(true)`이면 10초마다 5초씩 졸린 얼굴과 큰 배터리를 보여 주고 원래 표정으로 돌아온다. 시간은 `face_ui.c`의 `ALERT_*`에서 바꾼다.

- 부족해지면 10초를 기다리지 않고 한 번 보여 준다. 표정이 막 바뀌었으면 3초 뒤에 나온다.
- 알림 중에 새 표정이 오면 바로 그 표정으로 바뀐다.
- 걱정 표정일 때는 미룬다. 쓰러진 사람을 살필 때 쓰는 표정이다.
- Orin 연결이 끊기면 배터리 상태를 알 수 없으므로 알림을 끈다.
- 실제 보드에서 `MOBI_DEMO_BATTERY`로 봤을 때 화면은 튀지 않았다 (2027-01-02). 버퍼 채우는 시간은 아직 재지 않았다.

### 표정 목록

| `face_expr_t` | 표정 | 효과 |
|---|---|---|
| `FACE_EXPR_NEUTRAL` | 기본 | |
| `FACE_EXPR_HAPPY` | 기쁨 (초승달 눈) | 통통, 반짝이, 볼터치 |
| `FACE_EXPR_WORRIED` | 걱정 (작고 가운데로 모인 눈, 정면만 봄) | 가끔 떨림 |
| `FACE_EXPR_SAD` | 슬픔 (낮게 처져 반쯤 감긴 눈, 정면만 봄) | 눈물 |
| `FACE_EXPR_SURPRISED` | 놀람 (가장 큰 눈, 둘러보지 않고 정면만 봄) | 펄쩍 한 번, 느낌표 |
| `FACE_EXPR_ANGRY` | 화남 (눈꼬리 올라감) | |
| `FACE_EXPR_SLEEPY` | 졸림 (반쯤 감은 눈) | zzz |
| `FACE_EXPR_WINK` | 윙크 | 반짝이, 볼터치 |
| `FACE_EXPR_LOVE` | 사랑 | 하트, 볼터치 |
| `FACE_EXPR_PLAYFUL` | 장난 | 통통 |
| `FACE_EXPR_SILLY` | 엉뚱 (짝짝이 눈) | 통통 |
| `FACE_EXPR_SMIRK` | 능글 | |
| `FACE_EXPR_CRY` | 울음 | 눈물 (빠르게) |
| `FACE_EXPR_WORKING_HARD` | 열일 | 땀 |
| `FACE_EXPR_EXCITED` | 신남 | 통통 (빠르게), 반짝이 |
| `FACE_EXPR_CONFUSED` | 갸우뚱 (짝짝이 눈) | |
| `FACE_EXPR_COOL` | 쿨함 | |

> `face_expr_t`의 순서는 시리얼 명령표의 "표정 번호"가 아니다. 명령표 번호 → `face_expr_t` 변환은 시리얼 처리 쪽에서 표로 한다.
> 감정 엔진의 감정(기쁨·시무룩함·걱정 등)을 어느 표정으로 보여줄지는 팀에서 정한다.

### 표정 추가·수정

`robot_eyes.c`의 `s_presets[]`에서 표정마다 한 줄이다: 눈 크기, 모서리 둥글기, 세로 위치, 윗눈꺼풀·기울기, 아래 초승달, 눈마다 뜬 정도, 켤 효과(`FX_*`), 정면 응시(`.stare`, 안 적으면 0), 두 눈 모으기(`.gather`, 안 적으면 0).
새 표정은 `face_ui.h`의 `face_expr_t`와 `face_ui.c`의 이름 표에도 한 줄씩 추가한다.

### 규칙

- `face/`에는 LVGL 9 코드만 둔다. SDL·ESP-IDF·pthread 함수는 쓰지 않는다 (ESP32로 그대로 가져가기 위해).
- 애니메이션은 작은 도형 + `lv_anim` 위주. 큰 이미지 확대·회전이나 화면 전체 캔버스 다시 그리기는 피한다.
- 화면 800×480, 16비트 색, 화면 갱신 30ms(약 33fps). 실제 패널은 60fps를 못 낸다.

## PC 시뮬레이터 (`sim/`)

Ubuntu/WSL에서 보드 없이 표정을 본다. 실행하면 3초마다 다음 표정으로 바뀐다.

```bash
sudo apt install build-essential libsdl2-dev pkg-config   # 처음 한 번
git submodule update --init firmware/esp32_face/sim/lvgl  # 처음 한 번 (LVGL v9.5.0)
cd firmware/esp32_face/sim
make -j$(nproc)
make run
./build/face_sim battery                                   # 배터리 부족 알림 보기
```

- LVGL은 **v9.5.0** 고정이다. ESP32 프로젝트도 같은 버전을 쓴다 (v8 API는 쓰지 않는다).
- `lv_conf.h`는 시뮬레이터용 설정이다 (800×480, 16비트 색, SDL, 성능 표시).
