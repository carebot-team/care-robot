/* 800x480 RGB 패널 켜기 */
#pragma once

#include <stdint.h>
#include "esp_err.h"
#include "esp_lcd_types.h"

/* I2C, IO 확장 칩, RGB 패널을 차례로 켠다. 백라이트는 꺼진 채로 돌아온다. */
esp_err_t lcd_panel_init(esp_lcd_panel_handle_t *panel);

/* 패널 표시와 백라이트를 켠다. 첫 그림을 그린 다음 부른다. */
esp_err_t lcd_panel_display_on(void);

/* 켠 뒤로 화면에 나간 프레임 수 */
uint32_t lcd_panel_frame_count(void);
