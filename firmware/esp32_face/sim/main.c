/**
 * @file main.c
 * 얼굴 화면 PC 시뮬레이터 (LVGL 9 + 내장 SDL 드라이버)
 *
 * 이 파일은 PC 전용이다. ESP32로 가져가는 건 ../face/ 폴더뿐이고,
 * ESP32 쪽에서는 이 파일 대신 보드 BSP가 화면·터치를 초기화한다.
 *
 * 실행하면 3초마다 다음 표정으로 바뀐다 (터미널에 표정 이름 출력).
 * ./build/face_sim battery 로 실행하면 기본 표정에서 배터리 부족 알림을 보여준다.
 */
#define _DEFAULT_SOURCE /* usleep(), clock_gettime() 용 */
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "lvgl.h"
#include "face_ui.h"

#define DISP_HOR_RES 800 /* Waveshare ESP32-S3-Touch-LCD-4.3 과 같은 해상도 */
#define DISP_VER_RES 480

/* LVGL에 "지금 몇 ms인지" 알려주는 함수 (PC 시계 사용) */
static uint32_t tick_get_cb(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}

/* 화면(SDL 창)과 입력장치(마우스·키보드·휠)를 만든다 */
static void hal_init(void)
{
    lv_tick_set_cb(tick_get_cb);

    lv_display_t *disp = lv_sdl_window_create(DISP_HOR_RES, DISP_VER_RES);
    lv_sdl_window_set_title(disp, "Mobi Face Simulator");

    lv_group_t *g = lv_group_create();
    lv_group_set_default(g);

    lv_sdl_mouse_create();
    lv_indev_t *kb = lv_sdl_keyboard_create();
    lv_indev_set_group(kb, g);
    lv_indev_t *wheel = lv_sdl_mousewheel_create();
    lv_indev_set_group(wheel, g);
}

/* 데모: 표정을 순서대로 하나씩 보여준다 */
static void demo_next_expression(lv_timer_t *t)
{
    (void)t;
    static face_expr_t expr = FACE_EXPR_NEUTRAL;
    expr = (expr + 1) % FACE_EXPR_COUNT;
    printf("expression: %s\n", face_ui_expression_name(expr));
    fflush(stdout);
    face_ui_set_expression(expr);
}

int main(int argc, char **argv)
{

    lv_init();
    hal_init();

    face_ui_init(lv_screen_active());
    if(argc > 1 && strcmp(argv[1], "battery") == 0) face_ui_set_battery_low(true);
    else lv_timer_create(demo_next_expression, 3000, NULL); /* 3초마다 표정 바꾸기 (데모) */

    while(1) {
        /* LVGL 할 일(애니메이션·그리기) 처리. 다음 할 일까지 남은 시간(ms)을 돌려준다 */
        uint32_t idle_ms = lv_timer_handler();
        if(idle_ms > 5) idle_ms = 5;
        usleep(idle_ms * 1000);
    }
    return 0;
}
