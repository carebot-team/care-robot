#ifndef ROBOT_EYES_H
#define ROBOT_EYES_H

/* 로봇 스타일 얼굴 (눈동자 없는 파란 눈 두 개 + 주변 효과)
 * face_ui.c 안에서만 쓴다. 바깥 코드는 face_ui.h 의 함수만 부른다. */

#include "face_ui.h"

void robot_eyes_init(lv_obj_t *parent);
void robot_eyes_set_expression(face_expr_t expr);

#endif
