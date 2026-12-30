/* Waveshare ESP32-S3-Touch-LCD-4.3 핀과 화면 타이밍.
 * 핀: 회로도 ESP32-S3-Touch-LCD-4.3-Sch.pdf
 * 타이밍: ST7262 데이터시트 V0.3, 7.3.4 표 (52쪽)
 * 값을 고른 이유는 ../README.md "화면 켜기" 참고. */
#pragma once

#include "driver/i2c_master.h"
#include "esp_err.h"

/* I2C: CH422G(IO 확장)와 터치 칩이 같이 쓴다. 보드에 4.7K 풀업이 있다. */
#define BOARD_I2C_SDA 8
#define BOARD_I2C_SCL 9

/* CH422G IO 번호 (회로도의 EXIO 번호와 같다) */
#define EXIO_CTP_RST 1 /* 터치 칩 리셋, L = 리셋 */
#define EXIO_DISP    2 /* 패널 DISP와 백라이트 전원 EN이 한 선에 묶여 있다, H = 켜짐 */
#define EXIO_LCD_RST 3 /* 패널 커넥터 35번, L = 리셋 */
#define EXIO_SD_CS   4 /* SD 카드 선택, L = 선택 */
#define EXIO_USB_SEL 5 /* L = USB, H = CAN */

/* 터치 칩 (GT911) */
#define TOUCH_GPIO_INT 4

/* USB-시리얼 칩(CH343P)에 이어진 UART0 */
#define LINK_GPIO_TX 43
#define LINK_GPIO_RX 44

/* RGB 패널 */
#define LCD_H_RES 800
#define LCD_V_RES 480

#define LCD_GPIO_HSYNC 46
#define LCD_GPIO_VSYNC 3
#define LCD_GPIO_DE    5
#define LCD_GPIO_PCLK  7

/* RGB565의 비트 0부터: B3~B7, G2~G7, R3~R7 */
#define LCD_GPIO_DATA                \
    {                                \
        14, 38, 18, 17, 10,          \
        39, 0,  45, 48, 47, 21,      \
        1,  2,  42, 41, 40,          \
    }

/*                      고른 값    데이터시트 최소 / 표준 / 최대 */
#define LCD_PCLK_HZ (24 * 1000 * 1000) /* 23 / 25 / 27 MHz */
#define LCD_HSYNC_PULSE 4              /*  2 /  4 /  8 PCLK */
#define LCD_HSYNC_BACK  44             /*  4 /  8 / 48 PCLK */
#define LCD_HSYNC_FRONT 44             /*  4 /  8 / 48 PCLK */
#define LCD_VSYNC_PULSE 4              /*  2 /  4 /  8 줄 */
#define LCD_VSYNC_BACK  8              /*  4 /  8 / 12 줄 */
#define LCD_VSYNC_FRONT 8              /*  4 /  8 / 12 줄 */

/* 가로 여백을 표준값보다 넓혀 줄마다 바운스 버퍼를 채울 시간을 더 준다 (한 줄 892 PCLK, 최대 896) */

/* 바운스 버퍼 한 개의 줄 수. 480을 나눠떨어지게 해야 한다. 내부 SRAM 32KB(2개)를 쓴다. */
#define LCD_BOUNCE_LINES 10

/* I2C와 IO 확장 칩을 켠다. 다른 장치보다 먼저 부른다. */
esp_err_t board_init(void);
i2c_master_bus_handle_t board_i2c_bus(void);
