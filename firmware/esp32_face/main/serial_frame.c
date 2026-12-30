#include "serial_frame.h"

#include <string.h>

#define SYNC0 0xAA
#define SYNC1 0x55

#define INTER_BYTE_TIMEOUT_MS 50

/* CRC-8/SMBUS: 다항식 0x07, 초기값 0x00 */
static uint8_t crc8(const uint8_t *data, size_t len)
{
    uint8_t crc = 0;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x07) : (uint8_t)(crc << 1);
        }
    }
    return crc;
}

size_t frame_encode(const frame_t *frame, uint8_t *out)
{
    out[0] = SYNC0;
    out[1] = SYNC1;
    out[2] = frame->len;
    out[3] = frame->seq;
    out[4] = frame->cmd;
    memcpy(&out[5], frame->payload, frame->len);
    out[5 + frame->len] = crc8(&out[2], 3u + frame->len);
    return FRAME_OVERHEAD + frame->len;
}

static void drop(frame_parser_t *p, size_t count)
{
    p->len -= count;
    memmove(p->buf, p->buf + count, p->len);
}

/* 깨진 프레임은 0xAA 하나만 버리고 그다음 바이트부터 다시 찾는다 */
static void drop_bad(frame_parser_t *p)
{
    p->bad_frames++;
    drop(p, 1);
}

void frame_parser_push(frame_parser_t *p, uint8_t byte, uint32_t now_ms)
{
    p->buf[p->len++] = byte; /* 다 찬 프레임은 next가 꺼내거나 버려서 자리가 늘 남는다 */
    p->last_byte_ms = now_ms;
}

void frame_parser_check_timeout(frame_parser_t *p, uint32_t now_ms)
{
    if (p->len > 0 && now_ms - p->last_byte_ms > INTER_BYTE_TIMEOUT_MS) {
        drop_bad(p);
        p->last_byte_ms = now_ms;
    }
}

bool frame_parser_next(frame_parser_t *p, frame_t *out)
{
    while (p->len > 0) {
        if (p->buf[0] != SYNC0 || (p->len >= 2 && p->buf[1] != SYNC1)) {
            drop(p, 1);
            continue;
        }
        if (p->len < 3) {
            return false;
        }
        const uint8_t payload_len = p->buf[2];
        if (payload_len > FRAME_MAX_PAYLOAD) {
            drop_bad(p);
            continue;
        }
        const size_t total = FRAME_OVERHEAD + payload_len;
        if (p->len < total) {
            return false;
        }
        if (crc8(&p->buf[2], 3u + payload_len) != p->buf[total - 1]) {
            drop_bad(p);
            continue;
        }
        out->len = payload_len;
        out->seq = p->buf[3];
        out->cmd = p->buf[4];
        memcpy(out->payload, &p->buf[5], payload_len);
        drop(p, total);
        return true;
    }
    return false;
}
