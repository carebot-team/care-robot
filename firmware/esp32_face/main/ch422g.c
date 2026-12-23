#include "ch422g.h"

#include "esp_check.h"

/* CH422G는 레지스터 주소 대신 I2C 주소가 명령을 뜻한다.
 * 데이터시트의 첫 바이트(8비트)를 7비트 주소로 바꾸면 오른쪽으로 한 칸 민 값이다. */
#define CH422G_ADDR_SYSTEM (0x48 >> 1) /* 6.1 시스템 설정 */
#define CH422G_ADDR_IO_OUT (0x70 >> 1) /* 6.3 IO7~IO0 출력 값 */

#define CH422G_SYSTEM_IO_OE 0x01 /* IO7~IO0을 출력으로 */

#define I2C_SPEED_HZ   (400 * 1000)
#define I2C_TIMEOUT_MS 100

static const char *TAG = "ch422g";

static i2c_master_dev_handle_t s_system;
static i2c_master_dev_handle_t s_io_out;
static uint8_t s_levels;

static esp_err_t write_byte(i2c_master_dev_handle_t dev, uint8_t value)
{
    return i2c_master_transmit(dev, &value, 1, I2C_TIMEOUT_MS);
}

static esp_err_t add_device(i2c_master_bus_handle_t bus, uint16_t addr, i2c_master_dev_handle_t *dev)
{
    const i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = addr,
        .scl_speed_hz = I2C_SPEED_HZ,
    };
    return i2c_master_bus_add_device(bus, &cfg, dev);
}

esp_err_t ch422g_init(i2c_master_bus_handle_t bus, uint8_t initial_levels)
{
    ESP_RETURN_ON_ERROR(add_device(bus, CH422G_ADDR_SYSTEM, &s_system), TAG, "add system");
    ESP_RETURN_ON_ERROR(add_device(bus, CH422G_ADDR_IO_OUT, &s_io_out), TAG, "add io");

    /* 출력을 먼저 켜면 값을 쓰기 전까지 모든 핀이 잠깐 L이 된다 */
    ESP_RETURN_ON_ERROR(write_byte(s_io_out, initial_levels), TAG, "write io");
    s_levels = initial_levels;
    return write_byte(s_system, CH422G_SYSTEM_IO_OE);
}

esp_err_t ch422g_set(unsigned io, bool high)
{
    const uint8_t mask = (uint8_t)(1u << io);
    const uint8_t levels = high ? (s_levels | mask) : (s_levels & (uint8_t)~mask);
    ESP_RETURN_ON_ERROR(write_byte(s_io_out, levels), TAG, "write io");
    s_levels = levels;
    return ESP_OK;
}
