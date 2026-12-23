#include "test_pattern.h"

#include <stdint.h>
#include "board.h"
#include "esp_check.h"
#include "esp_lcd_panel_ops.h"

#define RED   0xF800
#define GREEN 0x07E0
#define BLUE  0x001F
#define WHITE 0xFFFF
#define BLACK 0x0000

static const char *TAG = "test_pattern";

static uint16_t color_bars(int x)
{
    static const uint16_t bars[] = {RED, GREEN, BLUE, WHITE, BLACK};
    const int count = sizeof(bars) / sizeof(bars[0]);
    return bars[x * count / LCD_H_RES];
}

/* 왼쪽부터 B3~B7, G2~G7, R3~R7. 색마다 오른쪽으로 갈수록 밝아야 배선 순서가 맞다. */
static uint16_t data_lines(int x)
{
    return (uint16_t)(1u << (x * 16 / LCD_H_RES));
}

static uint16_t gradient(int x, int y)
{
    if (y < LCD_V_RES / 3) {
        return (uint16_t)((x * 32 / LCD_H_RES) << 11);
    }
    if (y < LCD_V_RES * 2 / 3) {
        return (uint16_t)((x * 64 / LCD_H_RES) << 5);
    }
    return (uint16_t)(x * 32 / LCD_H_RES);
}

static uint16_t border(int x, int y)
{
    const bool edge = x == 0 || x == LCD_H_RES - 1 || y == 0 || y == LCD_V_RES - 1;
    const bool cross = x == LCD_H_RES / 2 || y == LCD_V_RES / 2;
    return edge ? WHITE : cross ? RED : BLACK;
}

static uint16_t pixel(test_pattern_t pattern, int x, int y)
{
    switch (pattern) {
    case TEST_PATTERN_COLOR_BARS: return color_bars(x);
    case TEST_PATTERN_DATA_LINES: return data_lines(x);
    case TEST_PATTERN_GRADIENT:   return gradient(x, y);
    case TEST_PATTERN_BORDER:     return border(x, y);
    default:                      return BLACK;
    }
}

const char *test_pattern_name(test_pattern_t pattern)
{
    static const char *const names[TEST_PATTERN_COUNT] = {"color bars", "data lines", "gradient", "border"};
    return pattern < TEST_PATTERN_COUNT ? names[pattern] : "?";
}

esp_err_t test_pattern_draw(esp_lcd_panel_handle_t panel, test_pattern_t pattern)
{
    static uint16_t line[LCD_H_RES];
    for (int y = 0; y < LCD_V_RES; y++) {
        for (int x = 0; x < LCD_H_RES; x++) {
            line[x] = pixel(pattern, x, y);
        }
        ESP_RETURN_ON_ERROR(esp_lcd_panel_draw_bitmap(panel, 0, y, LCD_H_RES, y + 1, line), TAG, "draw");
    }
    return ESP_OK;
}
