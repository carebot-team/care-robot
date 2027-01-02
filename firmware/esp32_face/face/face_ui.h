#ifndef FACE_UI_H
#define FACE_UI_H

/* 모비 얼굴 화면 — 바깥에서는 이 헤더의 함수만 부른다.
 * LVGL 9 코드만 쓴다 (ESP-IDF·SDL 함수 없음). PC 시뮬레이터와 ESP32에서 같은 코드를 쓴다. */

#include "lvgl.h"

/* 표정 종류
 * 주의: 이 순서(enum 값)는 시리얼 명령표의 "표정 번호"가 아니다.
 * 명령표 번호 → face_expr_t 변환은 시리얼을 처리하는 쪽에서 표로 한다.
 * 그래서 여기 순서를 바꾸거나 표정을 추가해도 Orin 쪽과 어긋나지 않는다. */
typedef enum {
    FACE_EXPR_NEUTRAL,      /* 기본 */
    FACE_EXPR_HAPPY,        /* 기쁨 */
    FACE_EXPR_WORRIED,      /* 걱정 */
    FACE_EXPR_SAD,          /* 슬픔 */
    FACE_EXPR_SURPRISED,    /* 놀람 */
    FACE_EXPR_ANGRY,        /* 화남 */
    FACE_EXPR_SLEEPY,       /* 졸림 */
    FACE_EXPR_WINK,         /* 윙크 */
    FACE_EXPR_LOVE,         /* 사랑 (하트) */
    FACE_EXPR_PLAYFUL,      /* 장난 */
    FACE_EXPR_SILLY,        /* 엉뚱 (짝짝이 눈) */
    FACE_EXPR_SMIRK,        /* 능글 */
    FACE_EXPR_CRY,          /* 울음 */
    FACE_EXPR_WORKING_HARD, /* 열일 (땀) */
    FACE_EXPR_EXCITED,      /* 신남 */
    FACE_EXPR_CONFUSED,     /* 갸우뚱 */
    FACE_EXPR_COOL,         /* 쿨함 */
    FACE_EXPR_COUNT         /* 표정 개수 (표정 아님) */
} face_expr_t;

/* 얼굴 화면을 처음 한 번 만든다 (처음 표정은 FACE_EXPR_NEUTRAL) */
void face_ui_init(lv_obj_t *parent);

/* 표정을 바꾼다 — 지금 모양에서 새 표정으로 부드럽게 변한다 */
void face_ui_set_expression(face_expr_t expr);

/* 배터리가 부족한지 알려 준다 — 부족한 동안 30초마다 4초씩 지친 얼굴과 큰 배터리를 보여 준다.
 * 그 사이 새 표정이 오면 알림을 바로 끝낸다. 걱정 표정일 때는 미룬다. */
void face_ui_set_battery_low(bool low);

/* 표정 이름 문자열 (디버그 출력용) */
const char *face_ui_expression_name(face_expr_t expr);

#endif
