/* Orin과의 USB 시리얼 연결 (docs/serial_protocol.md).
 * UART0(보드의 UART USB-C 포트)에는 이 프레임만 내보낸다. 로그는 USB 포트로 나간다. */
#pragma once

#include "esp_err.h"
#include "face_ui.h"
#include "touch.h"

/* 수신과 송신 태스크를 시작한다. HELLO_REPLY를 한 번 보낸다. */
esp_err_t serial_link_init(void);

/* 지금 보여 줘야 할 표정. 하트비트가 끊기면 SLEEPY, 돌아오면 마지막으로 받은 표정이다. */
face_expr_t serial_link_expression(void);

/* 부족한 배터리 비트 (SET_BATTERY_LOW). 하트비트가 끊기면 알 수 없으므로 0이다. */
uint8_t serial_link_low_batteries(void);

/* HEAD_TOUCH를 보낸다. 큐가 차 있으면 기다리지 않고 버린다. */
void serial_link_send_touch(const touch_event_t *event);
