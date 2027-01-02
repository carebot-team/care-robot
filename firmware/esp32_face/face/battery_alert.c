/*
 * battery_alert.c — 배터리 부족 알림의 큰 배터리 그림
 *
 * 화면 위쪽 가운데에 빨간 테두리 배터리와 마지막 한 칸을 그린다.
 * 깜빡일 때 한 칸(작은 네모)만 다시 그려지게 해서 화면에 부담을 주지 않는다.
 * 언제 보일지는 face_ui.c 가 정한다.
 *
 * 이 파일에는 LVGL 코드만 둔다. SDL, ESP-IDF 함수는 쓰지 않는다.
 */
#include "battery_alert.h"

#define BATTERY_COLOR lv_color_hex(0xFF5A4F)

#define BODY_W   200 /* 배터리 몸통 (px) */
#define BODY_H   100
#define BODY_Y   60  /* 화면 위에서 떨어진 거리 — 졸린 눈(약 270px 아래)과 zzz(오른쪽 위)에 닿지 않는다 */
#define BORDER   11
#define TIP_W    16  /* 오른쪽 꼭지 */
#define TIP_H    40
#define CELL_W   40  /* 남은 한 칸 */
#define BLINK_MS 700 /* 한 칸이 켜져 있는 시간, 꺼져 있는 시간 */

static lv_obj_t *s_body, *s_tip, *s_cell;
static lv_timer_t *s_blink_timer;

static lv_obj_t *make_box(lv_obj_t *parent, int32_t w, int32_t h, int32_t radius)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_radius(o, radius, 0);
    lv_obj_set_style_bg_color(o, BATTERY_COLOR, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

static void blink_cb(lv_timer_t *t)
{
    LV_UNUSED(t);
    lv_obj_set_flag(s_cell, LV_OBJ_FLAG_HIDDEN, !lv_obj_has_flag(s_cell, LV_OBJ_FLAG_HIDDEN));
}

void battery_alert_init(lv_obj_t *parent)
{
    s_body = make_box(parent, BODY_W, BODY_H, 25);
    lv_obj_set_style_bg_opa(s_body, LV_OPA_TRANSP, 0);      /* 몸통은 테두리만 */
    lv_obj_set_style_border_width(s_body, BORDER, 0);
    lv_obj_set_style_border_color(s_body, BATTERY_COLOR, 0);
    lv_obj_set_style_border_opa(s_body, LV_OPA_COVER, 0);
    lv_obj_align(s_body, LV_ALIGN_TOP_MID, 0, BODY_Y);

    s_tip = make_box(parent, TIP_W, TIP_H, 5);
    lv_obj_align(s_tip, LV_ALIGN_TOP_MID, BODY_W / 2 + TIP_W / 2 + 1, BODY_Y + (BODY_H - TIP_H) / 2);

    s_cell = make_box(parent, CELL_W, BODY_H - 4 * BORDER, 10);
    lv_obj_align(s_cell, LV_ALIGN_TOP_MID, -BODY_W / 2 + 2 * BORDER + CELL_W / 2, BODY_Y + 2 * BORDER);

    s_blink_timer = lv_timer_create(blink_cb, BLINK_MS, NULL);
    lv_timer_pause(s_blink_timer);
}

void battery_alert_show(bool on)
{
    lv_obj_set_flag(s_body, LV_OBJ_FLAG_HIDDEN, !on);
    lv_obj_set_flag(s_tip, LV_OBJ_FLAG_HIDDEN, !on);
    lv_obj_set_flag(s_cell, LV_OBJ_FLAG_HIDDEN, !on);
    if(on) {
        lv_timer_reset(s_blink_timer);
        lv_timer_resume(s_blink_timer);
    } else {
        lv_timer_pause(s_blink_timer);
    }
}
