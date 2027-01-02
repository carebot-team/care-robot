#ifndef BATTERY_ALERT_H
#define BATTERY_ALERT_H

/* 배터리 부족 알림에 쓰는 큰 배터리 그림. face_ui.c 안에서만 쓴다. */

#include "lvgl.h"

/* 그림을 미리 만든다 (처음엔 숨김) */
void battery_alert_init(lv_obj_t *parent);

/* 보이기 / 숨기기 — 보이는 동안 남은 한 칸이 깜빡인다 */
void battery_alert_show(bool on);

#endif
