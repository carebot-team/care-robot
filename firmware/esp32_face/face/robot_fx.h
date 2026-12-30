#ifndef ROBOT_FX_H
#define ROBOT_FX_H

/* 로봇 눈 주변 효과 (통통 튀기·반짝이·볼터치·눈물·땀·하트·zzz·느낌표·떨림)
 * kawaii_face 의 효과 아이디어를 작은 도형 + lv_anim 으로 다시 만든 것.
 * robot_eyes.c 안에서만 쓴다. */

#include "lvgl.h"

/* 효과 묶음 — 표정 프리셋의 fx 칸에 | 로 여러 개를 함께 적는다 */
enum {
    FX_NONE    = 0,
    FX_BOUNCE  = 1 << 0, /* 얼굴 전체가 위아래로 통통 */
    FX_FAST    = 1 << 1, /* 통통·눈물을 빠르게 (신남·울음) */
    FX_SPARKLE = 1 << 2, /* 눈 바깥 위쪽에 노란 반짝이 */
    FX_BLUSH   = 1 << 3, /* 눈 아래 분홍 볼터치 */
    FX_TEARS   = 1 << 4, /* 눈 아래로 떨어지는 눈물 */
    FX_SWEAT   = 1 << 5, /* 오른쪽 눈 옆으로 흐르는 땀방울 */
    FX_HEARTS  = 1 << 6, /* 눈 위로 떠오르는 하트 */
    FX_ZZZ     = 1 << 7, /* 오른쪽 눈 위로 떠오르는 Z Z Z (졸림) */
    FX_JUMP    = 1 << 8, /* 켜질 때 얼굴이 한 번 펄쩍 (놀람). FX_BOUNCE 와 같이 쓰지 않는다 */
    FX_BANG    = 1 << 9, /* 오른쪽 눈 바깥 위에 튀어나오는 느낌표 (놀람) */
    FX_TREMBLE = 1 << 10, /* 눈이 가끔 좌우로 짧게 떨림 (걱정) */
};

/* 눈 하나의 지금 위치·크기 (화면 가운데 기준, 눈 중심) — 효과 위치 계산용 */
typedef struct {
    int32_t x, y, w, h;
} robot_eye_geom_t;

/* 효과용 도형을 미리 만든다 (처음엔 모두 숨김)
 *   on_bounce : 통통 값이 바뀔 때 부를 함수 (눈 위치를 다시 계산하게) */
void robot_fx_init(lv_obj_t *parent, void (*on_bounce)(void));

/* 켤 효과 묶음을 정한다 — 새로 켜진 것은 시작, 꺼진 것은 멈추고 숨긴다 */
void robot_fx_set(uint32_t fx);

/* 지금 통통 튀는 만큼의 세로 이동량 (px) */
int32_t robot_fx_bounce_y(void);

/* 지금 떨리는 만큼의 가로 이동량 (px) */
int32_t robot_fx_tremble_x(void);

/* 눈 위치가 바뀔 때마다 불러서 효과들을 눈 옆으로 따라 옮긴다 */
void robot_fx_layout(const robot_eye_geom_t eyes[2]);

#endif
