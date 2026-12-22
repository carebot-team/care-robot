/* LVGL을 RGB 패널에 잇는다 */
#pragma once

#include <stdint.h>
#include "esp_err.h"
#include "esp_lcd_types.h"

typedef struct {
    uint32_t frames;    /* 새로 그린 프레임 수 */
    uint32_t draw_us;   /* 그리는 데 쓴 시간 합 (화면 교체를 기다린 시간은 뺀다) */
    uint32_t max_us;    /* 가장 오래 걸린 프레임 */
} lvgl_port_stats_t;

/* LVGL과 디스플레이를 만든다. 이 뒤의 LVGL 호출은 모두 한 태스크에서만 한다. */
esp_err_t lvgl_port_init(esp_lcd_panel_handle_t panel);

/* 지난번 부른 뒤로 쌓인 값을 돌려주고 0으로 되돌린다. LVGL 태스크에서 부른다. */
lvgl_port_stats_t lvgl_port_take_stats(void);
