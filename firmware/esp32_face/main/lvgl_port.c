#include "lvgl_port.h"

#include "board.h"
#include "esp_check.h"
#include "esp_timer.h"
#include "lcd_panel.h"
#include "lvgl.h"

#define FB_BYTES (LCD_H_RES * LCD_V_RES * sizeof(uint16_t))

static const char *TAG = "lvgl_port";

static esp_lcd_panel_handle_t s_panel;
static lvgl_port_stats_t s_stats;
static int64_t s_refr_start_us;
static int64_t s_wait_us;

static uint32_t tick_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

/* DIRECT 모드에서는 LVGL이 프레임 버퍼에 바로 그리므로 복사 없이 보여줄 버퍼만 바꾼다 */
static void flush_cb(lv_display_t *disp, const lv_area_t *area, uint8_t *px_map)
{
    if (!lv_display_flush_is_last(disp)) {
        lv_display_flush_ready(disp);
        return;
    }
    ESP_ERROR_CHECK(lcd_panel_show(s_panel, px_map));
}

/* 이전 버퍼가 화면에 다 나갈 때까지 기다린다. 나가는 중인 버퍼에 그리면 화면이 찢어진다. */
static void flush_wait_cb(lv_display_t *disp)
{
    const int64_t start = esp_timer_get_time();
    lcd_panel_wait_shown();
    s_wait_us += esp_timer_get_time() - start;
}

static void refr_event_cb(lv_event_t *e)
{
    switch (lv_event_get_code(e)) {
    case LV_EVENT_RENDER_START:
        s_refr_start_us = esp_timer_get_time();
        s_wait_us = 0;
        break;
    case LV_EVENT_RENDER_READY: {
        const uint32_t us = (uint32_t)(esp_timer_get_time() - s_refr_start_us - s_wait_us);
        s_stats.frames++;
        s_stats.draw_us += us;
        s_stats.max_us = LV_MAX(s_stats.max_us, us);
        break;
    }
    default:
        break;
    }
}

esp_err_t lvgl_port_init(esp_lcd_panel_handle_t panel)
{
    s_panel = panel;

    void *fb[2];
    ESP_RETURN_ON_ERROR(lcd_panel_get_buffers(panel, &fb[0], &fb[1]), TAG, "frame buffers");

    lv_init();
    lv_tick_set_cb(tick_ms);

    lv_display_t *disp = lv_display_create(LCD_H_RES, LCD_V_RES);
    ESP_RETURN_ON_FALSE(disp, ESP_ERR_NO_MEM, TAG, "display");
    lv_display_set_color_format(disp, LV_COLOR_FORMAT_RGB565);
    /* 지금 화면에 나가는 건 fb[0]이라 fb[1]부터 그린다 */
    lv_display_set_buffers(disp, fb[1], fb[0], FB_BYTES, LV_DISPLAY_RENDER_MODE_DIRECT);
    lv_display_set_flush_cb(disp, flush_cb);
    lv_display_set_flush_wait_cb(disp, flush_wait_cb);
    lv_display_add_event_cb(disp, refr_event_cb, LV_EVENT_RENDER_START, NULL);
    lv_display_add_event_cb(disp, refr_event_cb, LV_EVENT_RENDER_READY, NULL);
    return ESP_OK;
}

lvgl_port_stats_t lvgl_port_take_stats(void)
{
    const lvgl_port_stats_t stats = s_stats;
    s_stats = (lvgl_port_stats_t){0};
    return stats;
}
