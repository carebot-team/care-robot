/*
 * face_ui.c — 얼굴 화면의 '창구'
 *
 * 바깥(시뮬레이터 main.c, ESP32 앱)은 이 파일의 face_ui_* 함수만 부른다.
 * 실제로 그리는 건 robot_eyes.c(눈) + robot_fx.c(주변 효과) + battery_alert.c(배터리 그림).
 *
 * 이 파일에는 LVGL 코드만 둔다. SDL, ESP-IDF 함수는 쓰지 않는다.
 */
#include "face_ui.h"
#include "battery_alert.h"
#include "robot_eyes.h"

/* 배터리 부족 알림 — 가끔 지친 얼굴과 큰 배터리를 보여 주고 원래 표정으로 돌아온다 */
#define ALERT_SHOW_MS   5000  /* 한 번 보여 주는 시간 */
#define ALERT_PERIOD_MS 10000 /* 알림이 끝나고 다음 알림까지 */
#define ALERT_SETTLE_MS 3000  /* 표정이 막 바뀌었으면 이만큼은 그 표정을 보여 준다 */
#define ALERT_TICK_MS   100

static const char *const s_names[FACE_EXPR_COUNT] = {
    "neutral", "happy", "worried", "sad", "surprised", "angry", "sleepy", "wink", "love",
    "playful", "silly", "smirk", "cry", "working_hard", "excited", "confused", "cool",
};

static face_expr_t s_expr = FACE_EXPR_NEUTRAL; /* 바깥에서 정한 표정 (알림이 끝나면 돌아갈 표정) */
static uint32_t s_expr_at;                     /* 그 표정을 받은 시각 */
static lv_timer_t *s_alert_timer;              /* 배터리가 부족한 동안만 돈다 */
static bool s_battery_low;
static bool s_alert_on;                        /* 지금 알림이 보이는 중 */
static bool s_alert_shown;                     /* 부족해진 뒤 한 번이라도 보여 줬다 */
static uint32_t s_alert_at;                    /* 알림을 켠 시각, 꺼졌으면 끈 시각 */

static void alert_start(void)
{
    s_alert_on = true;
    s_alert_shown = true;
    s_alert_at = lv_tick_get();
    robot_eyes_set_expression(FACE_EXPR_SLEEPY);
    battery_alert_show(true);
}

static void alert_stop(void)
{
    s_alert_on = false;
    s_alert_at = lv_tick_get();
    battery_alert_show(false);
    robot_eyes_set_expression(s_expr);
}

static void alert_tick_cb(lv_timer_t *t)
{
    LV_UNUSED(t);
    if(s_alert_on) {
        if(lv_tick_elaps(s_alert_at) >= ALERT_SHOW_MS) alert_stop();
        return;
    }
    if(s_alert_shown && lv_tick_elaps(s_alert_at) < ALERT_PERIOD_MS) return;
    if(s_expr == FACE_EXPR_WORRIED) return; /* 쓰러진 사람을 살필 때 쓰는 표정이라 가리지 않는다 */
    if(lv_tick_elaps(s_expr_at) < ALERT_SETTLE_MS) return;
    alert_start();
}

void face_ui_init(lv_obj_t *parent)
{
    robot_eyes_init(parent);
    battery_alert_init(parent);
    s_expr_at = lv_tick_get();
    s_alert_timer = lv_timer_create(alert_tick_cb, ALERT_TICK_MS, NULL);
    lv_timer_pause(s_alert_timer);
}

void face_ui_set_expression(face_expr_t expr)
{
    if(expr >= FACE_EXPR_COUNT) return;
    s_expr = expr;
    s_expr_at = lv_tick_get();
    if(s_alert_on) alert_stop();         /* 새 표정이 먼저다. 알림은 다음 차례에 다시 나온다 */
    else robot_eyes_set_expression(expr); /* 17가지 모두 robot_eyes.c 의 프리셋 표에 있음 */
}

void face_ui_set_battery_low(bool low)
{
    if(low == s_battery_low) return;
    s_battery_low = low;
    if(low) {
        s_alert_shown = false;           /* 부족해지면 30초를 기다리지 않고 바로 한 번 */
        lv_timer_resume(s_alert_timer);
    } else {
        if(s_alert_on) alert_stop();
        lv_timer_pause(s_alert_timer);
    }
}

const char *face_ui_expression_name(face_expr_t expr)
{
    return (expr < FACE_EXPR_COUNT) ? s_names[expr] : "?";
}
