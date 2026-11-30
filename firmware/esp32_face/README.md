# firmware/esp32_face

Waveshare ESP32-S3 4.3" 터치 화면 펌웨어. 얼굴 표정(LVGL), 머리 터치.

> Orin과는 USB 시리얼로 통신합니다. 명령 번호와 데이터 형식은 [docs/serial_protocol.md](../../docs/serial_protocol.md)를 따릅니다.
> 빌드 결과물(.bin, .elf, build 폴더 등)은 git에 넣지 않습니다.

## 지금 있는 것

| 폴더 | 내용 |
|---|---|
| `face/` | 얼굴 화면 코드. LVGL 9 코드만 있어서 PC 시뮬레이터와 ESP32에서 그대로 같이 쓴다 |
| `sim/` | PC 시뮬레이터 (보드 없이 표정 확인용). `sim/lvgl`은 LVGL v9.5.0 서브모듈 |

ESP-IDF 프로젝트(보드에 올리는 부분)와 시리얼·머리 터치는 아직 없다. 다음 작업에서 추가한다.

## 얼굴 (`face/`)

눈동자 없는 파란 로봇 눈 두 개. 표정마다 눈 모양이 바뀌고, 주변 효과(볼터치·눈물 등)가 붙는다.
평소에는 2~5초마다 깜빡이고, 3~6초마다 다른 곳을 본다.

```c
#include "face_ui.h"

face_ui_init(lv_screen_active());          /* 처음 한 번 */
face_ui_set_expression(FACE_EXPR_HAPPY);   /* 표정 바꾸기 (부드럽게 변함) */
```

바깥에서는 `face_ui.h`의 함수만 쓴다. 표정 변경은 `face_ui_set_expression()` 하나로만 한다.

| 파일 | 역할 |
|---|---|
| `face_ui.c/.h` | 바깥에서 부르는 창구, 표정 목록(`face_expr_t`) |
| `robot_eyes.c/.h` | 눈 그리기, 표정 프리셋 표 `s_presets[]`, 깜빡임·둘러보기 |
| `robot_fx.c/.h` | 주변 효과: 통통·반짝이·볼터치·눈물·땀·하트·zzz |

### 표정 목록

| `face_expr_t` | 표정 | 효과 |
|---|---|---|
| `FACE_EXPR_NEUTRAL` | 기본 | |
| `FACE_EXPR_HAPPY` | 기쁨 (초승달 눈) | 통통, 반짝이, 볼터치 |
| `FACE_EXPR_WORRIED` | 걱정 | 땀 |
| `FACE_EXPR_SAD` | 슬픔 (눈꼬리 처짐) | 눈물 |
| `FACE_EXPR_SURPRISED` | 놀람 (큰 눈) | |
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

`robot_eyes.c`의 `s_presets[]`에서 표정마다 한 줄이다: 눈 크기, 모서리 둥글기, 세로 위치, 윗눈꺼풀·기울기, 아래 초승달, 눈마다 뜬 정도, 켤 효과(`FX_*`).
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
```

- LVGL은 **v9.5.0** 고정이다. ESP32 프로젝트도 같은 버전을 쓴다 (v8 API는 쓰지 않는다).
- `lv_conf.h`는 시뮬레이터용 설정이다 (800×480, 16비트 색, SDL, 성능 표시).
