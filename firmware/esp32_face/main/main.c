/* 모비 얼굴. 시리얼 명령이 들어오기 전까지는 3초마다 다음 표정을 보여 준다. */
#include <inttypes.h>

#include "board.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "face_ui.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lcd_panel.h"
#include "lvgl.h"
#include "lvgl_port.h"
#include "test_pattern.h"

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

/* LVGL은 이 태스크에서만 부른다 */
static void lvgl_task(void *arg)
{
    ESP_ERROR_CHECK(lvgl_port_init((esp_lcd_panel_handle_t)arg));
    face_ui_init(lv_screen_active());
    lv_refr_now(NULL);
    ESP_ERROR_CHECK(lcd_panel_display_on());

    lv_timer_create(demo_next_expression, DEMO_PERIOD_MS, NULL);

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
    esp_lcd_panel_handle_t panel;
    ESP_ERROR_CHECK(lcd_panel_init(&panel));

#if CONFIG_MOBI_TEST_PATTERN
    show_test_patterns(panel);
#else
    const BaseType_t ok = xTaskCreatePinnedToCore(lvgl_task, "lvgl", LVGL_TASK_STACK, panel, LVGL_TASK_PRIO, NULL,
                                                  LVGL_TASK_CORE);
    ESP_ERROR_CHECK(ok == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
#endif
}
