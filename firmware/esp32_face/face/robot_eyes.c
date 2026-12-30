/*
 * robot_eyes.c — 로봇 스타일 얼굴(파란 눈 두 개)을 그리는 코드
 *
 * face_ui.c 가 이 파일을 써서 얼굴을 그린다.
 * (바깥에서는 face_ui_* 함수만 부르고, 이 파일 함수를 직접 부르지 않는다)
 *
 * 이 파일에는 LVGL 코드만 둔다. SDL, ESP-IDF 함수는 쓰지 않는다.
 * (나중에 ESP32 프로젝트로 이 폴더를 그대로 복사해서 쓰기 위해서)
 *
 * 함수 이름이 lv_ 로 시작하면 LVGL 라이브러리 함수이고,
 * 그 외 함수(make_eye, blink 등)는 이 파일에서 직접 만든 것이다.
 *
 * [표정 프리셋 구조] — esp32-eyes 프로젝트 방식
 *   표정 하나 = 숫자 몇 개의 묶음(eye_preset_t).
 *   표정을 바꿀 때는 "지금 숫자들"에서 "목표 표정 숫자들"로
 *   lv_anim 이 0→256 값을 흘려주고, 그 비율만큼 모든 숫자를 섞는다(보간).
 *   깜빡임·둘러보기는 그 위에 따로 얹힌다:
 *     실제 눈 높이   = 표정 높이 × 눈마다 뜬 정도(open_l/open_r) × 깜빡임 비율
 *     실제 가로 위치 = 기본 위치(모은 만큼 안쪽) + 둘러보기 이동량 + 떨림 이동량
 *     실제 세로 위치 = 표정 세로 이동 + 통통 이동량
 *   눈 주변 효과(반짝이·눈물·하트 등)는 robot_fx.c 가 맡고,
 *   프리셋의 fx 칸에 어떤 효과를 켤지 적어 둔다.
 */
#include "robot_eyes.h"
#include "robot_fx.h"

/* 얼굴 치수 (px) */
#define EYE_W 200       /* 눈 너비 (기본 표정) */
#define EYE_H 250       /* 눈 높이 (기본 표정, 뜬 눈) — 너비보다 조금 길게 해서 세로 타원 느낌 */
#define EYE_R 100       /* 눈 모서리 둥글기 — 너비의 절반이면 캡슐 모양 (LVGL이 최대값으로 알아서 자름) */
#define X_OFS 180       /* 화면 가운데에서 각 눈까지의 가로 거리 */
#define LOOK_RANGE 80   /* 둘러볼 때 눈이 원래 위치에서 좌우로 움직이는 폭 */
#define EXPR_TIME 300   /* 표정이 바뀌는 데 걸리는 시간 (ms) */

/* 깜빡임 — 사람처럼 빠르게, 간격은 무작위 */
#define BLINK_CLOSE_MS   70     /* 눈 감는 시간 */
#define BLINK_OPEN_MS    110    /* 눈 뜨는 시간 (감을 때보다 조금 느리게) */
#define BLINK_GAP_MIN    2000   /* 다음 깜빡임까지 최소 (ms) */
#define BLINK_GAP_MAX    5000   /* 다음 깜빡임까지 최대 (ms) */
#define BLINK_DOUBLE_PCT 20     /* 두 번 연달아 깜빡일 확률 (%) */

/* 둘러보기 — 가끔 한 곳을 보고 잠깐 머문다 */
#define GLANCE_MOVE_MS   250    /* 시선이 옮겨가는 시간 */
#define GLANCE_HOLD_MIN  3000   /* 한 곳을 보고 머무는 시간 최소 (ms) */
#define GLANCE_HOLD_MAX  6000   /* 한 곳을 보고 머무는 시간 최대 (ms) */

#define EYE_COLOR lv_color_hex(0x00BFFF)

/* ---------------------------------------------------------------
 * 표정 프리셋
 *   눈꺼풀 값들은 '눈 높이의 %' 로 저장한다.
 *   → 깜빡여서 눈이 납작해져도 표정 모양이 비율대로 유지된다.
 * --------------------------------------------------------------- */
typedef struct {
    int32_t w, h;       /* 눈 너비·높이 (px) */
    int32_t radius;     /* 모서리 둥글기 (px) — 작을수록 각진 눈 */
    int32_t ofs_y;      /* 세로 위치 이동 (px, +면 아래로) */
    int32_t lid_top;    /* 윗눈꺼풀이 덮는 높이 (%) — 졸린 눈 */
    int32_t slope;      /* 윗눈꺼풀 기울기 (%) — +면 안쪽(코 쪽)이 내려감(화남), -면 바깥쪽이 내려감(슬픔) */
    int32_t lid_bottom; /* 아래에서 둥글게 덮는 높이 (%) — 웃는 눈(초승달) */
    int32_t open_l;     /* 왼쪽 눈 뜬 정도 (%) — 100=다 뜸, 작으면 감은 선 (윙크 등 짝짝이 눈) */
    int32_t open_r;     /* 오른쪽 눈 뜬 정도 (%) */
    uint32_t fx;        /* 켤 효과 (robot_fx.h 의 FX_* 를 | 로 묶음) — 보간하지 않고 바로 바뀜 */
    int32_t stare;      /* 정면 응시 (%) — 100이면 둘러보기를 멈추고 앞만 봄. 표에서 안 적으면 0 */
    int32_t gather;     /* 두 눈을 각각 가운데로 모으는 거리 (px) — 걱정. 표에서 안 적으면 0 */
} eye_preset_t;

/* 표정별 숫자 표 — face_expr_t(face_ui.h) 와 같은 순서 */
static const eye_preset_t s_presets[FACE_EXPR_COUNT] = {
    /*                         w     h   radius ofs_y lid_top slope lid_bot open_l open_r  fx */
    [FACE_EXPR_NEUTRAL]      = { EYE_W, EYE_H, EYE_R,  0,   0,    0,   0,   100, 100, FX_NONE },
    [FACE_EXPR_HAPPY]        = { 210,   220,   100,  -10,   0,    0,  45,   100, 100, FX_BOUNCE | FX_SPARKLE | FX_BLUSH },
    [FACE_EXPR_WORRIED]      = { 150,   210,    75,  -10,   0,  -22,   0,   100, 100, FX_SWEAT | FX_TREMBLE, .gather = 45, .stare = 100 },
    [FACE_EXPR_SAD]          = { 220,   190,    85,   55,  38,  -22,   0,   100, 100, FX_TEARS, .stare = 100 },
    [FACE_EXPR_SURPRISED]    = { 280,   360,   140,   45,   0,    0,   0,   100, 100, FX_JUMP | FX_BANG, .stare = 100 },
    [FACE_EXPR_ANGRY]        = { 210,   200,    40,   10,  10,   35,   0,   100, 100, FX_NONE },
    [FACE_EXPR_SLEEPY]       = { 210,   250,   100,   20,  55,    0,   0,   100, 100, FX_ZZZ },
    [FACE_EXPR_WINK]         = { 210,   240,   100,   -5,   0,    0,   0,   100,   6, FX_SPARKLE | FX_BLUSH },
    [FACE_EXPR_LOVE]         = { 210,   220,   100,  -10,   0,    0,  45,   100, 100, FX_HEARTS | FX_BLUSH },
    [FACE_EXPR_PLAYFUL]      = { 220,   210,   100,  -10,   0,    0,  40,   100, 100, FX_BOUNCE },
    [FACE_EXPR_SILLY]        = { 220,   260,   110,    0,   0,    0,   0,   100,  55, FX_BOUNCE },
    [FACE_EXPR_SMIRK]        = { 210,   250,   100,   10,  40,  -10,   0,   100, 100, FX_NONE },
    [FACE_EXPR_CRY]          = { 200,   180,    80,   30,  20,  -35,   0,   100, 100, FX_TEARS | FX_FAST },
    [FACE_EXPR_WORKING_HARD] = { 210,   200,    50,   10,  15,   30,   0,   100, 100, FX_SWEAT },
    [FACE_EXPR_EXCITED]      = { 230,   280,   115,  -15,   0,    0,   0,   100, 100, FX_BOUNCE | FX_FAST | FX_SPARKLE },
    [FACE_EXPR_CONFUSED]     = { 200,   250,   100,    0,  10,    0,   0,   100,  70, FX_NONE },
    [FACE_EXPR_COOL]         = { 220,   200,    60,   15,  45,    0,   0,   100, 100, FX_NONE },
};

/* ---------------------------------------------------------------
 * 얼굴 상태 (이 파일 안에서만 쓰는 변수들)
 * --------------------------------------------------------------- */
static lv_obj_t *s_eyes[2];                /* [0]=왼쪽 눈, [1]=오른쪽 눈 */
static const int32_t s_base_x[2] = { -X_OFS, X_OFS }; /* 각 눈의 기본 가로 위치 */

static eye_preset_t s_cur;                 /* 지금 화면에 보이는 표정 숫자 (보간 중이면 중간값) */
static eye_preset_t s_from, s_to;          /* 표정 전환: 출발 숫자 → 도착 숫자 */
static int32_t s_blink = 100;              /* 깜빡임 비율 (%) — 100=뜬 눈, 작을수록 감김 (두 눈 함께) */
static int32_t s_look_x;                   /* 둘러보기로 움직인 가로 거리 (px) */

/* a 와 b 를 t/256 비율로 섞는다 (t=0 이면 a, t=256 이면 b) */
static int32_t lerp(int32_t a, int32_t b, int32_t t)
{
    return a + (b - a) * t / 256;
}

/* 지금 상태(s_cur, s_blink, s_look_x, 통통)를 눈 오브젝트에 반영한다.
 * 애니메이션 콜백들이 값을 바꾼 뒤 항상 이 함수를 부른다. */
static void apply_eyes(void)
{
    robot_eye_geom_t geom[2];
    int32_t y = s_cur.ofs_y + robot_fx_bounce_y();
    int32_t look = s_look_x * (100 - s_cur.stare) / 100 + robot_fx_tremble_x();    /* 놀람·걱정·슬픔은 정면만 본다 */
    for(int i = 0; i < 2; i++) {
        int32_t bx = s_base_x[i] + (i ? -s_cur.gather : s_cur.gather);   /* 가운데로 모은 만큼 옮긴 기본 위치 */
        lv_obj_t *eye = s_eyes[i];
        int32_t open_h = s_cur.h * (i ? s_cur.open_r : s_cur.open_l) / 100; /* 이 눈의 뜬 높이 */
        int32_t h = open_h * s_blink / 100;
        if(h < 8) h = 8;                                    /* 완전히 0이 되면 사라지므로 최소 두께 */
        lv_obj_set_size(eye, s_cur.w, h);
        lv_obj_set_style_radius(eye, s_cur.radius, 0);
        lv_obj_set_pos(eye, bx + look, y);                  /* 정렬(가운데) 기준점에서 떨어진 거리 */
        lv_obj_invalidate(eye);                             /* 눈꺼풀 모양이 바뀌었을 수 있으니 다시 그리게 함 */

        /* 효과 위치용: 깜빡임·한쪽 눈 감기는 빼고 표정의 눈 높이 기준
         * (깜빡이거나 윙크할 때 볼터치 등이 눈 따라 출렁이지 않게) */
        geom[i].x = bx + look;
        geom[i].y = y;
        geom[i].w = s_cur.w;
        geom[i].h = s_cur.h;
    }
    robot_fx_layout(geom);                                  /* 반짝이·눈물 등을 눈 옆으로 따라 옮김 */
}

/* ---------------------------------------------------------------
 * 눈꺼풀 그리기
 * 눈(파란 둥근 사각형)을 LVGL이 그린 직후에 불리고,
 * 그 위에 '배경색' 도형을 덮어서 눈의 일부를 가린다.
 * 그림은 눈 오브젝트 영역 밖으로 나가지 않게 LVGL이 잘라준다.
 * --------------------------------------------------------------- */
static void eye_draw_cb(lv_event_t *e)
{
    lv_obj_t *eye = lv_event_get_target_obj(e);
    lv_layer_t *layer = lv_event_get_layer(e);              /* 그림을 그릴 도화지 (LVGL 9) */
    int side = (int)(intptr_t)lv_event_get_user_data(e);    /* 0=왼쪽 눈, 1=오른쪽 눈 */

    lv_area_t a;
    lv_obj_get_coords(eye, &a);                             /* 눈의 화면상 영역 (x1,y1)~(x2,y2) */
    int32_t h = lv_area_get_height(&a);
    int32_t w = lv_area_get_width(&a);
    lv_color_t bg = lv_obj_get_style_bg_color(lv_obj_get_parent(eye), 0); /* 화면 배경색으로 칠해서 '가린 것처럼' */

    /* 1) 윗눈꺼풀: 기울어진 사각형 = (네모) + (기울어진 부분 삼각형)
     *    안쪽(코 쪽) 모서리 = 왼쪽 눈은 오른쪽 끝, 오른쪽 눈은 왼쪽 끝
     *    삼각형 2개를 맞붙이면 맞닿은 선이 흐릿하게 보이므로,
     *    삼각형 윗변을 네모 안쪽으로 겹치게(LID_OVERLAP) 그려서 이음매를 숨긴다 */
    int32_t inner = h * (s_cur.lid_top + (s_cur.slope > 0 ? s_cur.slope : 0)) / 100;
    int32_t outer = h * (s_cur.lid_top + (s_cur.slope < 0 ? -s_cur.slope : 0)) / 100;
    if(inner > 0 || outer > 0) {
        const int32_t LID_OVERLAP = 4;
        int32_t y_left  = a.y1 + ((side == 0) ? outer : inner);
        int32_t y_right = a.y1 + ((side == 0) ? inner : outer);
        int32_t xl = a.x1 - 1, xr = a.x2 + 1;
        int32_t y_hi = LV_MIN(y_left, y_right);             /* 눈꺼풀이 얕은 쪽 */
        int32_t y_lo = LV_MAX(y_left, y_right);             /* 눈꺼풀이 깊은 쪽 */

        /* 네모: 눈 맨 위 ~ 얕은 쪽 높이까지 */
        lv_area_t top = { .x1 = xl, .y1 = a.y1 - 1, .x2 = xr, .y2 = y_hi };
        lv_draw_rect_dsc_t rdsc;
        lv_draw_rect_dsc_init(&rdsc);
        rdsc.bg_color = bg;
        rdsc.bg_opa = LV_OPA_COVER;
        lv_draw_rect(layer, &rdsc, &top);

        /* 삼각형: 얕은 쪽에서 깊은 쪽으로 내려가는 기울어진 부분 */
        if(y_lo > y_hi) {
            int32_t x_lo = (y_left > y_right) ? xl : xr;    /* 깊은 쪽 x */
            int32_t x_hi = (y_left > y_right) ? xr : xl;    /* 얕은 쪽 x */
            /* 기울어진 선을 얕은 쪽 너머로 연장해서 LID_OVERLAP 만큼 위에서 끝나게 함 */
            int32_t x_ext = x_lo + (x_hi - x_lo) * (y_lo - y_hi + LID_OVERLAP) / (y_lo - y_hi);

            lv_draw_triangle_dsc_t tri;
            lv_draw_triangle_dsc_init(&tri);
            tri.color = bg;
            tri.opa = LV_OPA_COVER;
            tri.p[0].x = x_lo;  tri.p[0].y = y_lo;                 /* 깊은 쪽 눈꺼풀 끝 */
            tri.p[1].x = x_ext; tri.p[1].y = y_hi - LID_OVERLAP;   /* 선을 연장한 끝 */
            tri.p[2].x = x_lo;  tri.p[2].y = y_hi - LID_OVERLAP;   /* 깊은 쪽 위 (네모와 겹침) */
            lv_draw_triangle(layer, &tri);
        }
    }

    /* 2) 아래쪽 둥근 가림: 눈보다 넓은 둥근 사각형의 '윗부분 곡선'이
     *    눈 아래를 아치 모양으로 파내서 웃는 초승달 눈이 된다 */
    if(s_cur.lid_bottom > 0) {
        lv_area_t lid = {
            .x1 = a.x1 - w / 4,
            .y1 = a.y2 - h * s_cur.lid_bottom / 100,
            .x2 = a.x2 + w / 4,
            .y2 = a.y2 + h,
        };
        lv_draw_rect_dsc_t dsc;
        lv_draw_rect_dsc_init(&dsc);
        dsc.bg_color = bg;
        dsc.bg_opa = LV_OPA_COVER;
        dsc.radius = LV_RADIUS_CIRCLE;
        lv_draw_rect(layer, &dsc, &lid);
    }
}

/* ---------------------------------------------------------------
 * 애니메이션 콜백 함수
 * lv_anim 이 값을 조금씩 바꿀 때마다 이 함수를 불러준다.
 *   var : lv_anim_set_var 로 넘긴 것 (여기서는 바꿀 변수의 주소)
 *   v   : 이번 순간의 값
 * --------------------------------------------------------------- */
static void blink_anim_cb(void *var, int32_t v)
{
    *(int32_t *)var = v;        /* s_blink 에 저장 */
    apply_eyes();
}

static void look_anim_cb(void *var, int32_t v)
{
    *(int32_t *)var = v;        /* s_look_x 에 저장 */
    apply_eyes();
}

static void expr_anim_cb(void *var, int32_t t)
{
    LV_UNUSED(var);
    /* 출발 표정과 도착 표정을 t/256 만큼 섞는다 */
    s_cur.w          = lerp(s_from.w,          s_to.w,          t);
    s_cur.h          = lerp(s_from.h,          s_to.h,          t);
    s_cur.radius     = lerp(s_from.radius,     s_to.radius,     t);
    s_cur.ofs_y      = lerp(s_from.ofs_y,      s_to.ofs_y,      t);
    s_cur.lid_top    = lerp(s_from.lid_top,    s_to.lid_top,    t);
    s_cur.slope      = lerp(s_from.slope,      s_to.slope,      t);
    s_cur.lid_bottom = lerp(s_from.lid_bottom, s_to.lid_bottom, t);
    s_cur.open_l     = lerp(s_from.open_l,     s_to.open_l,     t);
    s_cur.open_r     = lerp(s_from.open_r,     s_to.open_r,     t);
    s_cur.gather     = lerp(s_from.gather,     s_to.gather,     t);
    s_cur.stare      = lerp(s_from.stare,      s_to.stare,      t);
    apply_eyes();
}

/* 눈 하나를 만들어서 돌려준다.
 *   parent : 눈을 올려놓을 부모 (보통 화면 전체)
 *   side   : 0=왼쪽 눈, 1=오른쪽 눈 */
static lv_obj_t *make_eye(lv_obj_t *parent, int side)
{
    lv_obj_t *eye = lv_obj_create(parent);                     /* 빈 사각형 오브젝트 생성 */
    lv_obj_remove_style_all(eye);                              /* 기본 테두리·그림자·여백 등 꾸밈 모두 제거 */
    lv_obj_set_style_bg_color(eye, EYE_COLOR, 0);              /* 배경색 */
    lv_obj_set_style_bg_opa(eye, LV_OPA_COVER, 0);             /* 배경 불투명 (remove_style_all로 투명해졌으므로) */
    lv_obj_align(eye, LV_ALIGN_CENTER, s_base_x[side], 0);     /* 화면 가운데 기준으로 배치 (크기·위치는 apply_eyes가 정함) */
    lv_obj_add_event_cb(eye, eye_draw_cb, LV_EVENT_DRAW_MAIN_END, (void *)(intptr_t)side); /* 눈을 그린 뒤 눈꺼풀 덧그리기 */
    return eye;
}
/* 참고: set_style_* 함수의 마지막 인자 0 은 "기본 상태(눌림·포커스 등이 아닐 때)에 적용"이라는 뜻 */

/* ---------------------------------------------------------------
 * 깜빡임·둘러보기 — "한 번 하고, 끝나면 무작위 시간 뒤에 또 예약" 방식
 *   lv_anim 을 무한 반복(LV_ANIM_REPEAT_INFINITE)하면 간격이 늘 똑같아서 기계처럼 보인다.
 *   그래서 한 번만 재생하고, 끝났을 때 불리는 completed_cb 에서
 *   lv_rand() 로 고른 시간만큼 기다렸다가 다시 시작하게 한다.
 * --------------------------------------------------------------- */
static void blink(uint32_t delay);
static void look_around(uint32_t delay);

static void blink_done_cb(lv_anim_t *a)
{
    LV_UNUSED(a);
    blink(lv_rand(BLINK_GAP_MIN, BLINK_GAP_MAX));          /* 2~5초 뒤에 다음 깜빡임 */
}

static void look_done_cb(lv_anim_t *a)
{
    LV_UNUSED(a);
    look_around(lv_rand(GLANCE_HOLD_MIN, GLANCE_HOLD_MAX)); /* 3~6초 머문 뒤 다른 곳 보기 */
}

/* 눈을 한 번 깜빡인다 (끝나면 blink_done_cb 가 다음 깜빡임을 예약)
 *   delay : 시작을 늦추는 시간 (ms) */
static void blink(uint32_t delay)
{
    lv_anim_t a;                                           /* 애니메이션 설정을 담을 변수 */
    lv_anim_init(&a);                                      /* 설정을 기본값으로 초기화 */
    lv_anim_set_var(&a, &s_blink);                         /* 바꿀 대상 = 깜빡임 비율 (두 눈 함께) */
    lv_anim_set_exec_cb(&a, blink_anim_cb);
    lv_anim_set_values(&a, 100, 5);                        /* 뜬 눈 100% → 감은 눈 5% */
    lv_anim_set_duration(&a, BLINK_CLOSE_MS);              /* 눈을 감는 시간 (ms) */
    lv_anim_set_reverse_duration(&a, BLINK_OPEN_MS);       /* 거꾸로 되돌아오며 눈을 뜨는 시간 (ms) */
    if(lv_rand(1, 100) <= BLINK_DOUBLE_PCT) {              /* 가끔은 두 번 연달아 "깜빡깜빡" */
        lv_anim_set_repeat_count(&a, 2);
        lv_anim_set_repeat_delay(&a, 80);
    }
    lv_anim_set_path_cb(&a, lv_anim_path_ease_in_out);     /* 천천히-빠르게-천천히 (자연스러운 움직임) */
    lv_anim_set_delay(&a, delay);
    lv_anim_set_completed_cb(&a, blink_done_cb);           /* 다 끝나면 다음 깜빡임 예약 */
    lv_anim_start(&a);                                     /* 시작! (설정이 LVGL 내부로 복사됨) */
}

/* 다른 곳으로 시선을 옮긴다 (끝나면 look_done_cb 가 다음 둘러보기를 예약)
 * 두 눈이 같은 s_look_x 를 쓰므로 함께 움직인다
 *   delay : 지금 보는 곳에 머무는 시간 (ms) — 이 시간이 지난 뒤에 움직이기 시작 */
static void look_around(uint32_t delay)
{
    /* 어디를 볼지 고르기: 옆을 보고 있으면 대개(60%) 가운데로 돌아오고,
     * 가운데를 보고 있으면 왼쪽이나 오른쪽 중 하나로 */
    int32_t target;
    if(s_look_x != 0 && lv_rand(1, 100) <= 60) target = 0;
    else if(s_look_x > 0)                       target = -LOOK_RANGE;
    else if(s_look_x < 0)                       target = LOOK_RANGE;
    else                                        target = lv_rand(0, 1) ? LOOK_RANGE : -LOOK_RANGE;

    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, &s_look_x);                        /* 바꿀 대상 = 둘러보기 이동량 */
    lv_anim_set_exec_cb(&a, look_anim_cb);
    lv_anim_set_values(&a, s_look_x, target);              /* 지금 보는 곳 → 새로 볼 곳 */
    lv_anim_set_duration(&a, GLANCE_MOVE_MS);              /* 시선이 옮겨가는 시간 (ms) */
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);        /* 빠르게 출발해서 부드럽게 멈춤 (눈동자 움직임처럼) */
    lv_anim_set_delay(&a, delay);
    lv_anim_set_completed_cb(&a, look_done_cb);            /* 다 끝나면 다음 둘러보기 예약 */
    lv_anim_start(&a);                                     /* 시작! (설정이 LVGL 내부로 복사됨) */
}

/* ===============================================================
 * face_ui.c 에서 부르는 함수 — robot_eyes.h 에 선언되어 있음
 * =============================================================== */

/* 얼굴 화면을 처음 한 번 만든다.
 *   parent : 얼굴을 그릴 화면 (보통 lv_screen_active() = 현재 화면) */
void robot_eyes_init(lv_obj_t *parent)
{
    lv_obj_set_style_bg_color(parent, lv_color_black(), 0); /* 화면 배경을 검정으로 */
    lv_obj_remove_flag(parent, LV_OBJ_FLAG_SCROLLABLE);     /* 눈물·하트가 화면 밖으로 나가도 스크롤바가 생기지 않게 */
    s_eyes[0] = make_eye(parent, 0);                        /* 왼쪽 눈 */
    s_eyes[1] = make_eye(parent, 1);                        /* 오른쪽 눈 */
    robot_fx_init(parent, apply_eyes);                      /* 효과 도형 준비 (눈보다 나중에 만들어서 위에 그려짐) */
    s_cur = s_presets[FACE_EXPR_NEUTRAL];                   /* 처음 표정 = 기본 */
    apply_eyes();
    blink(lv_rand(BLINK_GAP_MIN, BLINK_GAP_MAX));           /* 첫 깜빡임 예약 (그 뒤로는 알아서 이어짐) */
    look_around(lv_rand(GLANCE_HOLD_MIN, GLANCE_HOLD_MAX)); /* 첫 둘러보기 예약 */
}

/* 표정을 바꾼다 — 지금 보이는 모양(s_cur)에서 목표 표정으로 EXPR_TIME 동안 보간 */
void robot_eyes_set_expression(face_expr_t expr)
{
    if(expr >= FACE_EXPR_COUNT) return;
    lv_anim_delete(&s_to, NULL);                /* 이전 전환이 진행 중이면 멈춤 (그 자리 s_cur 에서 새로 출발) */
    s_from = s_cur;
    s_to = s_presets[expr];

    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, &s_to);                 /* 전환 애니메이션을 구별하는 표시로 s_to 주소를 씀 */
    lv_anim_set_exec_cb(&a, expr_anim_cb);
    lv_anim_set_values(&a, 0, 256);             /* 0=출발 표정, 256=도착 표정 */
    lv_anim_set_duration(&a, EXPR_TIME);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
    lv_anim_start(&a);

    robot_fx_set(s_to.fx);                      /* 효과는 보간 없이 바로 켜고 끔 */
}
