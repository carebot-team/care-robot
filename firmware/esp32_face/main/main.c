/* 모비 얼굴 보드. Orin이 시리얼로 보낸 표정을 보여 주고 머리 터치를 Orin에 보낸다. */
#include <inttypes.h>

#include "board.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "face_ui.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "lcd_panel.h"
#include "lvgl.h"
#include "lvgl_port.h"
#include "serial_link.h"
#include "test_pattern.h"
#include "touch.h"

#define DEMO_PERIOD_MS 3000

#define LVGL_TASK_STACK 8192
#define LVGL_TASK_PRIO  4
/* 바운스 버퍼 인터럽트(코어 0)와 같은 코어에 둔다. 다른 코어에 두면 둘이 동시에 PSRAM을 써서
 * 버퍼를 제때 못 채우고 화면이 옆으로 튄다. 같은 코어면 채우는 동안 그리기가 멈춘다. */
#define LVGL_TASK_CORE 0

static const char *TAG = "mobi_face";

#if CONFIG_MOBI_TEST_PATTERN

static void show_test_patterns(esp_lcd_panel_handle_t panel)
{
    const float expected_hz = (float)LCD_PCLK_HZ
                              / (LCD_HSYNC_PULSE + LCD_HSYNC_BACK + LCD_H_RES + LCD_HSYNC_FRONT)
                              / (LCD_VSYNC_PULSE + LCD_VSYNC_BACK + LCD_V_RES + LCD_VSYNC_FRONT);

    ESP_ERROR_CHECK(test_pattern_draw(panel, TEST_PATTERN_COLOR_BARS));
    ESP_ERROR_CHECK(lcd_panel_display_on());

    for (int i = 0;; i = (i + 1) % TEST_PATTERN_COUNT) {
        ESP_ERROR_CHECK(test_pattern_draw(panel, (test_pattern_t)i));

        const uint32_t start_frames = lcd_panel_frame_count();
        const int64_t start_us = esp_timer_get_time();
        vTaskDelay(pdMS_TO_TICKS(DEMO_PERIOD_MS));
        const uint32_t frames = lcd_panel_frame_count() - start_frames;
        const float hz = frames * 1e6f / (float)(esp_timer_get_time() - start_us);

        ESP_LOGI(TAG, "%s: %.1f Hz (expected %.1f)", test_pattern_name((test_pattern_t)i), hz, expected_hz);
    }
}

#else

#if CONFIG_MOBI_DEMO

static void demo_next_expression(lv_timer_t *timer)
{
    static face_expr_t expr = FACE_EXPR_NEUTRAL;

    const lvgl_port_stats_t stats = lvgl_port_take_stats();
    ESP_LOGI(TAG, "%s: %.1f fps, draw avg %.1f ms max %.1f ms, free sram %u KB psram %u KB",
             face_ui_expression_name(expr),
             stats.frames * 1000.0f / DEMO_PERIOD_MS,
             stats.frames ? stats.draw_us / 1000.0f / stats.frames : 0.0f,
             stats.max_us / 1000.0f,
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));

    expr = (expr + 1) % FACE_EXPR_COUNT;
    face_ui_set_expression(expr);
}

#elif !CONFIG_MOBI_DEMO_BATTERY

static void follow_serial(lv_timer_t *timer)
{
    static face_expr_t shown = FACE_EXPR_NEUTRAL;
    const face_expr_t expr = serial_link_expression();
    if (expr != shown) {
        shown = expr;
        ESP_LOGI(TAG, "expression: %s", face_ui_expression_name(expr));
        face_ui_set_expression(expr);
    }

    static uint8_t shown_low;
    const uint8_t low = serial_link_low_batteries();
    if (low != shown_low) {
        shown_low = low;
        ESP_LOGI(TAG, "low batteries: 0x%02X", low);
        face_ui_set_battery_low(low != 0);
    }
}

#endif

#if CONFIG_MOBI_SHOW_TOUCH
static QueueHandle_t s_dot_events;

static void show_touch_dot(lv_timer_t *timer)
{
    static lv_obj_t *dot;
    touch_event_t event;
    bool any = false;
    while (xQueueReceive(s_dot_events, &event, 0) == pdTRUE) {
        any = true; /* 가장 새 좌표만 그린다 */
    }
    if (!any) {
        return;
    }
    if (!dot) {
        dot = lv_obj_create(lv_layer_top());
        lv_obj_remove_style_all(dot);
        lv_obj_set_size(dot, 40, 40);
        lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_bg_color(dot, lv_color_hex(0xFFFF00), 0);
        lv_obj_set_style_bg_opa(dot, LV_OPA_COVER, 0);
    }
    lv_obj_set_pos(dot, event.x - 20, event.y - 20);
    lv_obj_set_flag(dot, LV_OBJ_FLAG_HIDDEN, event.type == TOUCH_UP);
}
#endif

/* 터치 태스크에서 불린다 */
static void on_touch(const touch_event_t *event)
{
    serial_link_send_touch(event);
#if CONFIG_MOBI_SHOW_TOUCH
    xQueueSend(s_dot_events, event, 0);
#endif
}

/* LVGL은 이 태스크에서만 부른다 */
static void lvgl_task(void *arg)
{
    ESP_ERROR_CHECK(lvgl_port_init((esp_lcd_panel_handle_t)arg));
    face_ui_init(lv_screen_active());
    lv_refr_now(NULL);
    ESP_ERROR_CHECK(lcd_panel_display_on());

#if CONFIG_MOBI_DEMO
    lv_timer_create(demo_next_expression, DEMO_PERIOD_MS, NULL);
#elif CONFIG_MOBI_DEMO_BATTERY
    face_ui_set_battery_low(true);
#else
    lv_timer_create(follow_serial, 20, NULL);
#endif
#if CONFIG_MOBI_SHOW_TOUCH
    lv_timer_create(show_touch_dot, 20, NULL);
#endif

    for (;;) {
        const uint32_t idle_ms = lv_timer_handler();
        /* 최소 1틱은 쉬어야 우선순위가 낮은 태스크(IDLE)가 돈다 */
        const TickType_t ticks = pdMS_TO_TICKS(LV_MIN(idle_ms, 100));
        vTaskDelay(ticks > 0 ? ticks : 1);
    }
}

#endif

void app_main(void)
{
    ESP_ERROR_CHECK(board_init());

    esp_lcd_panel_handle_t panel;
    ESP_ERROR_CHECK(lcd_panel_init(&panel));

#if CONFIG_MOBI_TEST_PATTERN
    show_test_patterns(panel);
#else
    ESP_ERROR_CHECK(serial_link_init());
#if CONFIG_MOBI_SHOW_TOUCH
    s_dot_events = xQueueCreate(16, sizeof(touch_event_t));
    ESP_ERROR_CHECK(s_dot_events ? ESP_OK : ESP_ERR_NO_MEM);
#endif
    /* 터치가 안 돼도 얼굴은 보여 준다 */
    const esp_err_t err = touch_init(on_touch);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "touch disabled: %s", esp_err_to_name(err));
    }
    const BaseType_t ok = xTaskCreatePinnedToCore(lvgl_task, "lvgl", LVGL_TASK_STACK, panel, LVGL_TASK_PRIO, NULL,
                                                  LVGL_TASK_CORE);
    ESP_ERROR_CHECK(ok == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
#endif
}
