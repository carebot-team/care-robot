#include "lcd_panel.h"

#include "board.h"
#include "ch422g.h"
#include "driver/i2c_master.h"
#include "esp_attr.h"
#include "esp_check.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_panel_rgb.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "lcd_panel";

static volatile uint32_t s_frames;

static bool IRAM_ATTR on_vsync(esp_lcd_panel_handle_t panel, const esp_lcd_rgb_panel_event_data_t *event, void *ctx)
{
    s_frames = s_frames + 1;
    return false;
}

static esp_err_t init_expander(void)
{
    const i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = BOARD_I2C_SDA,
        .scl_io_num = BOARD_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
    };
    i2c_master_bus_handle_t bus;
    ESP_RETURN_ON_ERROR(i2c_new_master_bus(&bus_cfg, &bus), TAG, "i2c bus");

    /* 화면은 리셋 상태로 끄고, SD 카드는 선택 해제, USB_SEL은 L(USB) */
    return ch422g_init(bus, (1u << EXIO_CTP_RST) | (1u << EXIO_SD_CS));
}

static esp_err_t init_rgb(esp_lcd_panel_handle_t *panel)
{
    const esp_lcd_rgb_panel_config_t cfg = {
        /* 240MHz / 10 = 24MHz로 나눠떨어져서 PCLK가 고르다 (기본 160MHz로는 안 나눠떨어진다) */
        .clk_src = LCD_CLK_SRC_PLL240M,
        .timings = {
            .pclk_hz = LCD_PCLK_HZ,
            .h_res = LCD_H_RES,
            .v_res = LCD_V_RES,
            .hsync_pulse_width = LCD_HSYNC_PULSE,
            .hsync_back_porch = LCD_HSYNC_BACK,
            .hsync_front_porch = LCD_HSYNC_FRONT,
            .vsync_pulse_width = LCD_VSYNC_PULSE,
            .vsync_back_porch = LCD_VSYNC_BACK,
            .vsync_front_porch = LCD_VSYNC_FRONT,
            /* 하강 에지에 데이터를 바꿔 패널이 상승 에지에 읽게 한다.
             * 패널 쪽 극성(DCLKPOL)은 회로도에 없어서 실물로 확인해야 한다. */
            .flags.pclk_active_neg = true,
        },
        .data_width = 16,
        .bits_per_pixel = 16,
        .num_fbs = 1,
        .bounce_buffer_size_px = LCD_H_RES * LCD_BOUNCE_LINES,
        .hsync_gpio_num = LCD_GPIO_HSYNC,
        .vsync_gpio_num = LCD_GPIO_VSYNC,
        .de_gpio_num = LCD_GPIO_DE,
        .pclk_gpio_num = LCD_GPIO_PCLK,
        .disp_gpio_num = -1, /* DISP는 CH422G에 있다 */
        .data_gpio_nums = LCD_GPIO_DATA,
        .flags.fb_in_psram = true,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_rgb_panel(&cfg, panel), TAG, "new panel");

    const esp_lcd_rgb_panel_event_callbacks_t callbacks = {
        .on_vsync = on_vsync,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_rgb_panel_register_event_callbacks(*panel, &callbacks, NULL), TAG, "callbacks");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(*panel), TAG, "reset");
    return esp_lcd_panel_init(*panel);
}

esp_err_t lcd_panel_init(esp_lcd_panel_handle_t *panel)
{
    ESP_RETURN_ON_ERROR(init_expander(), TAG, "expander");

    vTaskDelay(pdMS_TO_TICKS(20));
    ESP_RETURN_ON_ERROR(ch422g_set(EXIO_LCD_RST, true), TAG, "lcd reset");
    /* 리셋 해제에서 DISP=H까지 10ms 이상 (ST7262 11.1 전원 순서) */
    vTaskDelay(pdMS_TO_TICKS(20));

    return init_rgb(panel);
}

esp_err_t lcd_panel_display_on(void)
{
    return ch422g_set(EXIO_DISP, true);
}

uint32_t lcd_panel_frame_count(void)
{
    return s_frames;
}
