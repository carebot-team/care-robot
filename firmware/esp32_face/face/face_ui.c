/*
 * face_ui.c — 얼굴 화면의 '창구'
 *
 * 바깥(시뮬레이터 main.c, ESP32 앱)은 이 파일의 face_ui_* 함수만 부른다.
 * 실제로 그리는 건 robot_eyes.c(눈) + robot_fx.c(주변 효과).
 *
 * 이 파일에는 LVGL 코드만 둔다. SDL, ESP-IDF 함수는 쓰지 않는다.
 */
#include "face_ui.h"
#include "robot_eyes.h"

static const char *const s_names[FACE_EXPR_COUNT] = {
    "neutral", "happy", "worried", "sad", "surprised", "angry", "sleepy", "wink", "love",
    "playful", "silly", "smirk", "cry", "working_hard", "excited", "confused", "cool",
};

void face_ui_init(lv_obj_t *parent)
{
    robot_eyes_init(parent);
}

void face_ui_set_expression(face_expr_t expr)
{
    robot_eyes_set_expression(expr); /* 17가지 모두 robot_eyes.c 의 프리셋 표에 있음 */
}

const char *face_ui_expression_name(face_expr_t expr)
{
    return (expr < FACE_EXPR_COUNT) ? s_names[expr] : "?";
}
