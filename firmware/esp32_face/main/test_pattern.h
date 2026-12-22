/* 화면 배선과 타이밍을 눈으로 확인하는 그림 */
#pragma once

#include "esp_err.h"
#include "esp_lcd_types.h"

typedef enum {
    TEST_PATTERN_COLOR_BARS, /* 빨강 초록 파랑 흰색 검정 */
    TEST_PATTERN_DATA_LINES, /* 데이터 선 16개를 하나씩 켠 세로 줄 */
    TEST_PATTERN_GRADIENT,   /* 빨강 초록 파랑 단계 */
    TEST_PATTERN_BORDER,     /* 가장자리 1픽셀 테두리와 가운데 십자 */
    TEST_PATTERN_COUNT,
} test_pattern_t;

const char *test_pattern_name(test_pattern_t pattern);

esp_err_t test_pattern_draw(esp_lcd_panel_handle_t panel, test_pattern_t pattern);
