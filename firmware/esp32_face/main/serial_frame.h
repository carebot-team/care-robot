/* MCU 시리얼 프레임 (docs/serial_protocol.md 2장, 5.1장). 하드웨어에 기대지 않는다. */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define FRAME_MAX_PAYLOAD 32
#define FRAME_OVERHEAD    6
#define FRAME_MAX_SIZE    (FRAME_OVERHEAD + FRAME_MAX_PAYLOAD)

typedef struct {
    uint8_t seq;
    uint8_t cmd;
    uint8_t len;
    uint8_t payload[FRAME_MAX_PAYLOAD];
} frame_t;

typedef struct {
    uint8_t buf[FRAME_MAX_SIZE];
    size_t len;
    uint32_t last_byte_ms;
    uint16_t bad_frames; /* 켜진 뒤로 누적, 65535 다음 0 */
} frame_parser_t;

/* out에 FRAME_MAX_SIZE만큼 자리가 있어야 한다. 쓴 바이트 수를 돌려준다. */
size_t frame_encode(const frame_t *frame, uint8_t *out);

/* 바이트 하나를 넣는다. 넣은 뒤에는 frame_parser_next()가 false를 줄 때까지 꺼낸다. */
void frame_parser_push(frame_parser_t *parser, uint8_t byte, uint32_t now_ms);

/* 프레임 중간에 50ms 넘게 끊겼으면 버린다. 바이트를 넣기 전과 쉬는 동안 부르고, 부른 뒤에도 next로 꺼낸다. */
void frame_parser_check_timeout(frame_parser_t *parser, uint32_t now_ms);

bool frame_parser_next(frame_parser_t *parser, frame_t *out);
