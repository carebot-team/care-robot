/* 머리 터치: GT911 터치 칩을 읽어 닿음, 움직임, 뗌 이벤트를 만든다.
 * 톡과 쓰다듬기 구분은 Orin이 한다 (docs/serial_protocol.md 3.3장). */
#pragma once

#include <stdint.h>
#include "esp_err.h"

/* 값은 HEAD_TOUCH(0x90)의 event 번호와 같다 */
typedef enum {
    TOUCH_DOWN = 0,
    TOUCH_MOVE = 1, /* 닿아 있는 동안은 안 움직여도 보낸다 */
    TOUCH_UP = 2,   /* 좌표는 마지막으로 닿은 곳 */
} touch_event_type_t;

typedef struct {
    touch_event_type_t type;
    uint16_t x; /* 화면 좌표 0~799 */
    uint16_t y; /* 화면 좌표 0~479 */
    uint32_t t_ms;
} touch_event_t;

typedef void (*touch_callback_t)(const touch_event_t *event);

/* 터치 칩을 켜고 읽는 태스크를 시작한다. board_init() 다음에 부른다.
 * on_event는 터치 태스크에서 불리므로 오래 붙잡지 않는다. */
esp_err_t touch_init(touch_callback_t on_event);
