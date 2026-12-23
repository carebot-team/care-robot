/* CH422G I2C IO 확장 칩. IO0~IO7을 모두 출력으로 쓴다. */
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "driver/i2c_master.h"
#include "esp_err.h"

/* initial_levels를 먼저 써 넣은 다음 출력을 켠다 (비트 n = IOn) */
esp_err_t ch422g_init(i2c_master_bus_handle_t bus, uint8_t initial_levels);

/* 핀 하나만 바꾼다. 한 태스크에서만 부른다. */
esp_err_t ch422g_set(unsigned io, bool high);
