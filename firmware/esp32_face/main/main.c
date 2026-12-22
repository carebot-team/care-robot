/* 1단계: 화면 켜기. 시험 그림을 3초마다 바꾸고 실제 화면 주사율을 로그로 찍는다. */
#include <inttypes.h>

#include "board.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lcd_panel.h"
#include "test_pattern.h"

#define PATTERN_MS 3000

static const char *TAG = "mobi_face";

void app_main(void)
{
    const float expected_hz = (float)LCD_PCLK_HZ
                              / (LCD_HSYNC_PULSE + LCD_HSYNC_BACK + LCD_H_RES + LCD_HSYNC_FRONT)
                              / (LCD_VSYNC_PULSE + LCD_VSYNC_BACK + LCD_V_RES + LCD_VSYNC_FRONT);

    esp_lcd_panel_handle_t panel;
    ESP_ERROR_CHECK(lcd_panel_init(&panel));
    ESP_ERROR_CHECK(test_pattern_draw(panel, TEST_PATTERN_COLOR_BARS));
    ESP_ERROR_CHECK(lcd_panel_display_on());
    ESP_LOGI(TAG, "display on");

    for (int i = 0;; i = (i + 1) % TEST_PATTERN_COUNT) {
        ESP_ERROR_CHECK(test_pattern_draw(panel, (test_pattern_t)i));

        const uint32_t start_frames = lcd_panel_frame_count();
        const int64_t start_us = esp_timer_get_time();
        vTaskDelay(pdMS_TO_TICKS(PATTERN_MS));
        const uint32_t frames = lcd_panel_frame_count() - start_frames;
        const float hz = frames * 1e6f / (float)(esp_timer_get_time() - start_us);

        ESP_LOGI(TAG, "%s: %.1f Hz (expected %.1f)", test_pattern_name((test_pattern_t)i), hz, expected_hz);
    }
}
