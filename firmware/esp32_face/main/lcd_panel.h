/* 800x480 RGB 패널 켜기 */
#pragma once

#include <stdint.h>
#include "esp_err.h"
#include "esp_lcd_types.h"

/* RGB 패널을 켠다. board_init() 다음에 부른다. 백라이트는 꺼진 채로 돌아온다.
 * 바운스 버퍼를 채우는 인터럽트가 이 함수를 부른 코어에서 돈다. */
esp_err_t lcd_panel_init(esp_lcd_panel_handle_t *panel);

/* 패널 표시와 백라이트를 켠다. 첫 그림을 그린 다음 부른다. */
esp_err_t lcd_panel_display_on(void);

/* 프레임 버퍼 2장. 처음에는 fb0이 화면에 나간다. */
esp_err_t lcd_panel_get_buffers(esp_lcd_panel_handle_t panel, void **fb0, void **fb1);

/* 다음 프레임부터 fb를 내보낸다. 이전 버퍼는 lcd_panel_wait_shown() 뒤에 다시 쓴다. */
esp_err_t lcd_panel_show(esp_lcd_panel_handle_t panel, const void *fb);
void lcd_panel_wait_shown(void);

/* 켠 뒤로 화면에 나간 프레임 수 */
uint32_t lcd_panel_frame_count(void);
