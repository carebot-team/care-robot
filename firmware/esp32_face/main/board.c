#include "board.h"

#include "ch422g.h"
#include "esp_check.h"

static const char *TAG = "board";

static i2c_master_bus_handle_t s_bus;

esp_err_t board_init(void)
{
    const i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = BOARD_I2C_SDA,
        .scl_io_num = BOARD_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
    };
    ESP_RETURN_ON_ERROR(i2c_new_master_bus(&bus_cfg, &s_bus), TAG, "i2c bus");

    /* 화면과 터치는 리셋 상태로 끄고, SD 카드는 선택 해제, USB_SEL은 L(USB) */
    return ch422g_init(s_bus, 1u << EXIO_SD_CS);
}

i2c_master_bus_handle_t board_i2c_bus(void)
{
    return s_bus;
}
