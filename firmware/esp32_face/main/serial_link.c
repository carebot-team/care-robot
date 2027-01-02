#include "serial_link.h"

#include <stdatomic.h>
#include <string.h>

#include "board.h"
#include "driver/uart.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "serial_frame.h"

/* 3장 명령표 */
#define CMD_HEARTBEAT      0x01
#define CMD_HELLO          0x02
#define CMD_SET_EXPRESSION 0x10
#define CMD_SET_EYE_GAZE   0x11
#define CMD_SET_BATTERY_LOW 0x12
#define CMD_ACK            0x80
#define CMD_STATUS         0x81
#define CMD_HELLO_REPLY    0x82
#define CMD_HEAD_TOUCH     0x90

/* SET_BATTERY_LOW에서 쓰는 비트: 0=바퀴(와플 파이), 1=서보와 허브 */
#define LOW_BATTERY_MASK 0x03

#define RESULT_OK          0
#define RESULT_UNKNOWN_CMD 1
#define RESULT_RANGE       2
#define RESULT_BAD_LEN     3

#define DEVICE_FACE 1
#define PROTO_MAJOR 0
#define PROTO_MINOR 1
#define FW_VERSION  0x0001

#define ERR_RX_OVERFLOW    (1u << 2)
#define ERR_TX_FULL        (1u << 3)
#define ERR_HEARTBEAT_LOST (1u << 5)

#define LINK_UART        UART_NUM_0
#define LINK_BAUD        115200
#define RX_BUF_BYTES     1024
#define TX_BUF_BYTES     512
#define TX_QUEUE_LEN     16
#define UART_QUEUE_LEN   16
#define RX_WAIT_MS       10
#define STATUS_PERIOD_MS 1000
#define HEARTBEAT_LOST_MS 2000

#define LINK_TASK_STACK 3072
#define LINK_TASK_PRIO  6
#define LINK_TASK_CORE  1

static const char *TAG = "serial_link";

/* 3.2.1 표정 번호 → face_expr_t. face_expr_t 순서가 바뀌어도 번호는 그대로다. */
static const face_expr_t s_expressions[] = {
    [0] = FACE_EXPR_NEUTRAL,   [1] = FACE_EXPR_HAPPY,     [2] = FACE_EXPR_WORRIED, [3] = FACE_EXPR_SAD,
    [4] = FACE_EXPR_SURPRISED, [5] = FACE_EXPR_ANGRY,     [6] = FACE_EXPR_SLEEPY,  [7] = FACE_EXPR_WINK,
    [8] = FACE_EXPR_LOVE,      [9] = FACE_EXPR_PLAYFUL,   [10] = FACE_EXPR_SILLY,  [11] = FACE_EXPR_SMIRK,
    [12] = FACE_EXPR_CRY,      [13] = FACE_EXPR_WORKING_HARD, [14] = FACE_EXPR_EXCITED,
    [15] = FACE_EXPR_CONFUSED, [16] = FACE_EXPR_COOL,
};

static QueueHandle_t s_tx_queue;
static QueueHandle_t s_uart_events;

static atomic_int s_received = FACE_EXPR_NEUTRAL; /* 마지막으로 받은 표정 */
static atomic_uint s_low_batteries;              /* 마지막으로 받은 부족한 배터리 비트 */
static atomic_bool s_heartbeat_lost;
static atomic_uint s_sticky_errors; /* 다음 STATUS에 한 번 싣고 지우는 비트 */
static atomic_uint s_tx_dropped;

static uint32_t now_ms(void)
{
    return (uint32_t)(esp_timer_get_time() / 1000);
}

static void put_u16(uint8_t *out, uint16_t v)
{
    out[0] = v & 0xFF;
    out[1] = v >> 8;
}

static void put_u32(uint8_t *out, uint32_t v)
{
    put_u16(out, v & 0xFFFF);
    put_u16(out + 2, v >> 16);
}

/* 여러 태스크가 부른다. 실제로 쓰는 건 tx_task 하나라 프레임이 섞이지 않는다. */
static void send(uint8_t cmd, const uint8_t *payload, uint8_t len)
{
    frame_t frame = {.cmd = cmd, .len = len};
    memcpy(frame.payload, payload, len);
    if (xQueueSend(s_tx_queue, &frame, 0) != pdTRUE) {
        atomic_fetch_add(&s_tx_dropped, 1);
        atomic_fetch_or(&s_sticky_errors, ERR_TX_FULL);
    }
}

static void send_ack(uint8_t seq, uint8_t result)
{
    send(CMD_ACK, (const uint8_t[]){seq, result}, 2);
}

static void send_hello_reply(void)
{
    uint8_t p[5] = {DEVICE_FACE, PROTO_MAJOR, PROTO_MINOR};
    put_u16(&p[3], FW_VERSION);
    send(CMD_HELLO_REPLY, p, sizeof(p));
}

static void send_status(uint16_t bad_frames)
{
    uint16_t errors = atomic_exchange(&s_sticky_errors, 0);
    if (atomic_load(&s_heartbeat_lost)) {
        errors |= ERR_HEARTBEAT_LOST;
    }
    uint8_t p[11] = {DEVICE_FACE};
    put_u32(&p[1], now_ms());
    put_u16(&p[5], errors);
    put_u16(&p[7], bad_frames);
    put_u16(&p[9], (uint16_t)atomic_load(&s_tx_dropped));
    send(CMD_STATUS, p, sizeof(p));
}

void serial_link_send_touch(const touch_event_t *event)
{
    uint8_t p[9] = {event->type};
    put_u16(&p[1], event->x);
    put_u16(&p[3], event->y);
    put_u32(&p[5], event->t_ms);
    send(CMD_HEAD_TOUCH, p, sizeof(p));
}

static uint8_t set_expression(const frame_t *frame)
{
    if (frame->len != 1) {
        return RESULT_BAD_LEN;
    }
    const uint8_t number = frame->payload[0];
    if (number >= sizeof(s_expressions) / sizeof(s_expressions[0])) {
        return RESULT_RANGE;
    }
    atomic_store(&s_received, s_expressions[number]);
    return RESULT_OK;
}

static uint8_t set_battery_low(const frame_t *frame)
{
    if (frame->len != 1) {
        return RESULT_BAD_LEN;
    }
    if (frame->payload[0] & ~LOW_BATTERY_MASK) {
        return RESULT_RANGE;
    }
    atomic_store(&s_low_batteries, frame->payload[0]);
    return RESULT_OK;
}

static void handle_frame(const frame_t *frame, uint32_t *last_heartbeat)
{
    switch (frame->cmd) {
    case CMD_HEARTBEAT:
        *last_heartbeat = now_ms();
        atomic_store(&s_heartbeat_lost, false);
        break;
    case CMD_HELLO:
        send_hello_reply();
        break;
    case CMD_SET_EXPRESSION:
        send_ack(frame->seq, set_expression(frame));
        break;
    case CMD_SET_BATTERY_LOW:
        send_ack(frame->seq, set_battery_low(frame));
        break;
    case CMD_SET_EYE_GAZE:
        break; /* 팀 합의 전인 선택 기능. ACK가 없는 명령이라 조용히 버린다. */
    default:
        send_ack(frame->seq, RESULT_UNKNOWN_CMD);
        break;
    }
}

static void check_overflow(void)
{
    uart_event_t event;
    while (xQueueReceive(s_uart_events, &event, 0) == pdTRUE) {
        if (event.type == UART_FIFO_OVF || event.type == UART_BUFFER_FULL) {
            atomic_fetch_or(&s_sticky_errors, ERR_RX_OVERFLOW);
        }
    }
}

static void rx_task(void *arg)
{
    static frame_parser_t parser;
    uint32_t last_heartbeat = now_ms();
    uint32_t last_status = now_ms();
    frame_t frame;

    send_hello_reply();

    for (;;) {
        uint8_t data[64];
        size_t ready = 0;
        uart_get_buffered_data_len(LINK_UART, &ready);
        /* 온 만큼만 읽는다. 없으면 한 바이트를 기다린다. */
        const size_t want = ready == 0 ? 1 : ready < sizeof(data) ? ready : sizeof(data);
        const int n = uart_read_bytes(LINK_UART, data, want, pdMS_TO_TICKS(RX_WAIT_MS));
        uint32_t now = now_ms();

        frame_parser_check_timeout(&parser, now);
        while (frame_parser_next(&parser, &frame)) {
            handle_frame(&frame, &last_heartbeat);
        }
        for (int i = 0; i < n; i++) {
            frame_parser_push(&parser, data[i], now);
            while (frame_parser_next(&parser, &frame)) {
                handle_frame(&frame, &last_heartbeat);
            }
        }
        check_overflow();

        now = now_ms();
        if (now - last_heartbeat >= HEARTBEAT_LOST_MS) {
            atomic_store(&s_heartbeat_lost, true);
        }
        if (now - last_status >= STATUS_PERIOD_MS) {
            last_status += STATUS_PERIOD_MS;
            send_status(parser.bad_frames);
        }
    }
}

static void tx_task(void *arg)
{
    uint8_t seq = 0;
    frame_t frame;
    uint8_t out[FRAME_MAX_SIZE];

    for (;;) {
        xQueueReceive(s_tx_queue, &frame, portMAX_DELAY);
        frame.seq = seq++;
        uart_write_bytes(LINK_UART, out, frame_encode(&frame, out));
    }
}

esp_err_t serial_link_init(void)
{
    const uart_config_t cfg = {
        .baud_rate = LINK_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_RETURN_ON_ERROR(uart_driver_install(LINK_UART, RX_BUF_BYTES, TX_BUF_BYTES, UART_QUEUE_LEN, &s_uart_events, 0),
                        TAG, "driver");
    ESP_RETURN_ON_ERROR(uart_param_config(LINK_UART, &cfg), TAG, "config");
    ESP_RETURN_ON_ERROR(uart_set_pin(LINK_UART, LINK_GPIO_TX, LINK_GPIO_RX, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE),
                        TAG, "pins");

    s_tx_queue = xQueueCreate(TX_QUEUE_LEN, sizeof(frame_t));
    ESP_RETURN_ON_FALSE(s_tx_queue, ESP_ERR_NO_MEM, TAG, "queue");
    ESP_RETURN_ON_FALSE(xTaskCreatePinnedToCore(tx_task, "serial_tx", LINK_TASK_STACK, NULL, LINK_TASK_PRIO, NULL,
                                                LINK_TASK_CORE) == pdPASS,
                        ESP_ERR_NO_MEM, TAG, "tx task");
    ESP_RETURN_ON_FALSE(xTaskCreatePinnedToCore(rx_task, "serial_rx", LINK_TASK_STACK, NULL, LINK_TASK_PRIO, NULL,
                                                LINK_TASK_CORE) == pdPASS,
                        ESP_ERR_NO_MEM, TAG, "rx task");
    return ESP_OK;
}

face_expr_t serial_link_expression(void)
{
    return atomic_load(&s_heartbeat_lost) ? FACE_EXPR_SLEEPY : (face_expr_t)atomic_load(&s_received);
}

uint8_t serial_link_low_batteries(void)
{
    return atomic_load(&s_heartbeat_lost) ? 0 : (uint8_t)atomic_load(&s_low_batteries);
}
