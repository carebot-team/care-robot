#include "touch.h"

#include <stdbool.h>
#include <string.h>
#include <sys/param.h>

#include "board.h"
#include "ch422g.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_attr.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/* 레지스터는 데이터시트에 없어서 Espressif esp_lcd_touch_gt911 드라이버와 맞췄다 */
#define GT911_ADDR           0x5D   /* 리셋할 때 INT가 L이면 이 주소 (8비트로 0xBA) */
#define GT911_REG_RESOLUTION 0x8048 /* X 최대 u16, Y 최대 u16 */
#define GT911_REG_PRODUCT_ID 0x8140 /* "911" */
#define GT911_REG_STATUS     0x814E /* 비트 7 = 새 좌표 있음, 비트 0~3 = 손가락 수 */
#define GT911_REG_POINT1     0x8150 /* x u16, y u16 (리틀 엔디언) */

#define GT911_STATUS_READY 0x80
#define GT911_STATUS_COUNT 0x0F

#define I2C_SPEED_HZ   (400 * 1000)
#define I2C_TIMEOUT_MS 20

#define MOVE_PERIOD_MS 66  /* 규격의 10~20Hz 안에서 약 15Hz */
#define POLL_MS        50  /* 인터럽트를 놓쳤을 때를 대비해 닿아 있는 동안 다시 읽는 간격 */
#define LOST_MS        200 /* 이만큼 새 좌표가 없으면 뗀 것으로 본다 */

#define TOUCH_TASK_STACK 3072
#define TOUCH_TASK_PRIO  5
#define TOUCH_TASK_CORE  1

static const char *TAG = "touch";

static i2c_master_dev_handle_t s_dev;
static TaskHandle_t s_task;
static touch_callback_t s_on_event;

static esp_err_t read_reg(uint16_t reg, void *data, size_t len)
{
    const uint8_t addr[2] = {reg >> 8, reg & 0xFF};
    return i2c_master_transmit_receive(s_dev, addr, sizeof(addr), data, len, I2C_TIMEOUT_MS);
}

static esp_err_t clear_status(void)
{
    const uint8_t msg[3] = {GT911_REG_STATUS >> 8, GT911_REG_STATUS & 0xFF, 0};
    return i2c_master_transmit(s_dev, msg, sizeof(msg), I2C_TIMEOUT_MS);
}

static void IRAM_ATTR on_int(void *arg)
{
    BaseType_t woken = pdFALSE;
    vTaskNotifyGiveFromISR(s_task, &woken);
    portYIELD_FROM_ISR(woken);
}

static void emit(touch_event_type_t type, uint16_t x, uint16_t y, uint32_t now)
{
    const touch_event_t event = {.type = type, .x = x, .y = y, .t_ms = now};
    s_on_event(&event);
}

/* 새 좌표가 있으면 true. count는 닿은 손가락 수, x와 y는 첫 손가락 */
static bool read_point(uint8_t *count, uint16_t *x, uint16_t *y)
{
    uint8_t status;
    if (read_reg(GT911_REG_STATUS, &status, 1) != ESP_OK || !(status & GT911_STATUS_READY)) {
        return false;
    }
    uint8_t p[4] = {0};
    const uint8_t n = status & GT911_STATUS_COUNT;
    const esp_err_t err = n ? read_reg(GT911_REG_POINT1, p, sizeof(p)) : ESP_OK;
    clear_status(); /* 지워야 칩이 다음 좌표를 채운다 */
    if (err != ESP_OK) {
        return false;
    }
    *count = n;
    *x = MIN(p[0] | (p[1] << 8), LCD_H_RES - 1);
    *y = MIN(p[2] | (p[3] << 8), LCD_V_RES - 1);
    return true;
}

static void touch_task(void *arg)
{
    bool down = false;
    uint16_t x = 0, y = 0;
    uint32_t last_data = 0, last_sent = 0;

    for (;;) {
        /* 안 닿아 있으면 인터럽트가 올 때까지 I2C를 쓰지 않는다 */
        ulTaskNotifyTake(pdTRUE, down ? pdMS_TO_TICKS(POLL_MS) : portMAX_DELAY);

        uint8_t count = 0;
        uint16_t nx = 0, ny = 0;
        const bool fresh = read_point(&count, &nx, &ny);
        const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);

        if (fresh) {
            last_data = now;
        }
        if (fresh && count > 0) {
            x = nx;
            y = ny;
            if (!down) {
                down = true;
                last_sent = now;
                emit(TOUCH_DOWN, x, y, now);
                continue;
            }
        } else if (down && (fresh || now - last_data >= LOST_MS)) {
            down = false;
            emit(TOUCH_UP, x, y, now);
            continue;
        }
        if (down && now - last_sent >= MOVE_PERIOD_MS) {
            last_sent = now;
            emit(TOUCH_MOVE, x, y, now);
        }
    }
}

/* INT를 L로 잡은 채 리셋을 풀어 I2C 주소를 0x5D로 정한다 */
static esp_err_t reset_chip(void)
{
    const gpio_config_t out = {.pin_bit_mask = 1ULL << TOUCH_GPIO_INT, .mode = GPIO_MODE_OUTPUT};
    ESP_RETURN_ON_ERROR(gpio_config(&out), TAG, "int output");
    ESP_RETURN_ON_ERROR(gpio_set_level(TOUCH_GPIO_INT, 0), TAG, "int low");
    ESP_RETURN_ON_ERROR(ch422g_set(EXIO_CTP_RST, false), TAG, "reset");
    vTaskDelay(pdMS_TO_TICKS(20));
    ESP_RETURN_ON_ERROR(ch422g_set(EXIO_CTP_RST, true), TAG, "release");
    vTaskDelay(pdMS_TO_TICKS(10));

    const gpio_config_t in = {
        .pin_bit_mask = 1ULL << TOUCH_GPIO_INT,
        .mode = GPIO_MODE_INPUT,
        .intr_type = GPIO_INTR_ANYEDGE, /* 상승과 하강 중 무엇을 쓸지는 칩 설정에 달려 있다 */
    };
    ESP_RETURN_ON_ERROR(gpio_config(&in), TAG, "int input");
    vTaskDelay(pdMS_TO_TICKS(60));
    return ESP_OK;
}

esp_err_t touch_init(touch_callback_t on_event)
{
    s_on_event = on_event;
    ESP_RETURN_ON_ERROR(reset_chip(), TAG, "reset");

    const i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = GT911_ADDR,
        .scl_speed_hz = I2C_SPEED_HZ,
    };
    ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(board_i2c_bus(), &cfg, &s_dev), TAG, "add device");

    char id[4] = {0};
    uint8_t res[4];
    ESP_RETURN_ON_ERROR(read_reg(GT911_REG_PRODUCT_ID, id, 3), TAG, "read id");
    ESP_RETURN_ON_ERROR(read_reg(GT911_REG_RESOLUTION, res, sizeof(res)), TAG, "read resolution");
    const int max_x = res[0] | (res[1] << 8);
    const int max_y = res[2] | (res[3] << 8);
    ESP_LOGI(TAG, "GT%s, %dx%d", id, max_x, max_y);
    ESP_RETURN_ON_FALSE(strcmp(id, "911") == 0, ESP_ERR_NOT_FOUND, TAG, "unexpected chip");
    ESP_RETURN_ON_FALSE(max_x == LCD_H_RES && max_y == LCD_V_RES, ESP_ERR_NOT_SUPPORTED, TAG,
                        "touch resolution differs from the panel");

    ESP_RETURN_ON_FALSE(xTaskCreatePinnedToCore(touch_task, "touch", TOUCH_TASK_STACK, NULL, TOUCH_TASK_PRIO, &s_task,
                                                TOUCH_TASK_CORE) == pdPASS,
                        ESP_ERR_NO_MEM, TAG, "task");
    ESP_RETURN_ON_ERROR(gpio_install_isr_service(0), TAG, "isr service");
    ESP_RETURN_ON_ERROR(gpio_isr_handler_add(TOUCH_GPIO_INT, on_int, NULL), TAG, "isr");
    return clear_status(); /* 켜지는 동안 쌓인 좌표를 비워 다음 터치에 인터럽트가 오게 한다 */
}
