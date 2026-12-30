/*
 * robot_fx.c — 로봇 눈 주변 효과
 *
 * kawaii_face(github.com/0015/lvgl_kawaii_face)의 효과 아이디어를
 * 이 프로젝트 원칙(작은 도형 + lv_anim, 캔버스 통째로 다시 그리기 없음)으로 다시 만든 것.
 *
 *   통통   : 세로 이동값 하나를 lv_anim 으로 흔들고, 눈·효과 위치에 더한다
 *   반짝이 : 작은 노란 원의 배경 투명도를 깜빡깜빡
 *   볼터치 : 분홍 타원을 서서히 나타나게
 *   눈물   : 하늘색 물방울이 진행값 0→100 에 따라 아래로 떨어지며 흐려짐
 *   땀     : 눈물보다 큰 물방울이 오른쪽 눈 바깥 위에서 조금만 흘러내리다 끝에서 흐려짐
 *   하트   : 원 2개 + 삼각형으로 그린 하트가 위로 떠오르며 흐려짐
 *   zzz    : 선 3개로 그린 Z 가 오른쪽 위로 떠오르며 커지고, 나타났다 사라짐 (3개가 차례로)
 *   펄쩍   : 통통과 같은 세로 이동값을 한 번만 위로 튀겼다 제자리로
 *   떨림   : 가로 이동값을 가끔 좌우로 짧게 흔든다 (눈·땀이 함께 움직임)
 *   느낌표 : 굵은 선 + 점으로 그린 ! 가 오른쪽 눈 바깥 위에 튀어나와 그대로 머문다
 *
 * 투명도는 bg_opa(배경만)로 바꾼다. 오브젝트 전체 opa 를 바꾸면
 * LVGL 9 가 따로 레이어를 만들어 그려서 느려지기 때문.
 *
 * 이 파일에는 LVGL 코드만 둔다. SDL, ESP-IDF 함수는 쓰지 않는다.
 */
#include "robot_fx.h"

#define BLUSH_COLOR   lv_color_hex(0xFF5C9E)
#define SPARKLE_COLOR lv_color_hex(0xFFE45C)
#define WATER_COLOR   lv_color_hex(0x7FD4FF)
#define HEART_COLOR   lv_color_hex(0xFF4F8B)
#define ZZZ_COLOR     lv_color_hex(0xBFE9FF)
#define BANG_COLOR    lv_color_hex(0xFFE45C)

#define ZZZ_COUNT 3     /* 동시에 떠 있는 Z 개수 */
#define ZZZ_TIME  2400  /* Z 하나가 떠올라 사라지기까지 (ms) */
#define ZZZ_MIN   18    /* 처음 Z 크기 (px) */
#define ZZZ_MAX   50    /* 마지막 Z 크기 (px) */

#define BOUNCE_PX 10    /* 통통 튀는 높이 (위아래 각각) */
#define BLUSH_OPA LV_OPA_80

#define JUMP_PX      36  /* 놀랄 때 펄쩍 뛰는 높이 */
#define JUMP_UP_MS   110 /* 올라가는 시간 */
#define JUMP_DOWN_MS 260 /* 내려오는 시간 */

#define TREMBLE_PX        4    /* 떨 때 좌우로 움직이는 폭 (각각) */
#define TREMBLE_STEP_MS   66   /* 한쪽에 머무는 시간 — 화면 갱신 30ms 두 번 정도 */
#define TREMBLE_ON_MS     700  /* 한 주기에서 떠는 시간 */
#define TREMBLE_PERIOD_MS 1800 /* 떨림 한 주기 */

#define BANG_W       84  /* 느낌표가 들어가는 상자 (px) */
#define BANG_H       184
#define BANG_MS      260 /* 느낌표가 튀어나오는 시간 */

/* ---------------------------------------------------------------
 * 상태
 * --------------------------------------------------------------- */
static uint32_t s_fx;                     /* 지금 켜진 효과 묶음 */
static void (*s_on_bounce)(void);         /* 통통 값이 바뀌면 부를 함수 (robot_eyes.c 의 눈 다시 배치) */
static robot_eye_geom_t s_geom[2];        /* 마지막으로 받은 눈 위치 */

static int32_t s_bounce;                  /* 통통 세로 이동량 (px) */
static int32_t s_tremble;                 /* 떨림 가로 이동량 (px) */
static int32_t s_tear_p[2];               /* 눈물 진행값 0~100 (눈마다) */
static int32_t s_sweat_p;                 /* 땀 진행값 0~100 */
static int32_t s_heart_p[2];              /* 하트 진행값 0~100 (2개) */
static int32_t s_zzz_p[ZZZ_COUNT];        /* Z 진행값 0~100 */
static int32_t s_bang_p;                  /* 느낌표 크기 0~100 (튀어나올 때 잠깐 100을 넘는다) */

static lv_obj_t *s_blush[2];
static lv_obj_t *s_sparkle[2][2];         /* [눈][몇 번째] */
static lv_obj_t *s_tear[2];
static lv_obj_t *s_sweat;
static lv_obj_t *s_heart[2];
static lv_obj_t *s_zzz[ZZZ_COUNT];
static lv_obj_t *s_bang;

/* 왼쪽 눈(0)은 바깥이 왼쪽(-1), 오른쪽 눈(1)은 바깥이 오른쪽(+1) */
static int32_t outward(int side)
{
    return side ? 1 : -1;
}

/* 효과 도형 하나를 만든다 (둥근 모서리, 처음엔 숨김) */
static lv_obj_t *make_dot(lv_obj_t *parent, int32_t w, int32_t h, lv_color_t color)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_radius(o, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(o, color, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_TRANSP, 0);
    lv_obj_align(o, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

/* ---------------------------------------------------------------
 * 하트 그리기: 오브젝트 영역 안에 원 2개(위) + 삼각형(아래)
 * 투명도는 진행값에서 계산한다 (user_data = 하트 번호)
 * --------------------------------------------------------------- */
static void heart_draw_cb(lv_event_t *e)
{
    lv_obj_t *o = lv_event_get_target_obj(e);
    lv_layer_t *layer = lv_event_get_layer(e);
    int i = (int)(intptr_t)lv_event_get_user_data(e);

    lv_area_t a;
    lv_obj_get_coords(o, &a);
    int32_t w = lv_area_get_width(&a);
    int32_t r = w / 4;                          /* 위쪽 원 반지름 */
    int32_t xc = a.x1 + w / 2;
    lv_opa_t opa = (lv_opa_t)(255 - s_heart_p[i] * 255 / 100);

    lv_draw_rect_dsc_t c;
    lv_draw_rect_dsc_init(&c);
    c.bg_color = HEART_COLOR;
    c.bg_opa = opa;
    c.radius = LV_RADIUS_CIRCLE;
    lv_area_t left  = { a.x1, a.y1, xc, a.y1 + 2 * r };
    lv_area_t right = { xc, a.y1, a.x2, a.y1 + 2 * r };
    lv_draw_rect(layer, &c, &left);
    lv_draw_rect(layer, &c, &right);

    lv_draw_triangle_dsc_t t;
    lv_draw_triangle_dsc_init(&t);
    t.color = HEART_COLOR;
    t.opa = opa;
    t.p[0].x = a.x1; t.p[0].y = a.y1 + r;       /* 왼쪽 원의 가장 왼쪽 점 */
    t.p[1].x = a.x2; t.p[1].y = a.y1 + r;       /* 오른쪽 원의 가장 오른쪽 점 */
    t.p[2].x = xc;   t.p[2].y = a.y2;           /* 아래 뾰족한 끝 */
    lv_draw_triangle(layer, &t);
}

/* Z 의 투명도: 처음 15% 동안 나타나고, 마지막 40% 동안 사라진다 */
static lv_opa_t zzz_opa(int32_t p)
{
    if(p < 15) return (lv_opa_t)(p * 255 / 15);
    if(p > 60) return (lv_opa_t)((100 - p) * 255 / 40);
    return LV_OPA_COVER;
}

/* ---------------------------------------------------------------
 * Z 그리기: 오브젝트 영역 안에 선 3개 (윗줄 → 대각선 → 아랫줄)
 * (user_data = Z 번호)
 * --------------------------------------------------------------- */
static void zzz_draw_cb(lv_event_t *e)
{
    lv_obj_t *o = lv_event_get_target_obj(e);
    lv_layer_t *layer = lv_event_get_layer(e);
    int k = (int)(intptr_t)lv_event_get_user_data(e);

    lv_area_t a;
    lv_obj_get_coords(o, &a);
    int32_t w = lv_area_get_width(&a);
    int32_t lw = LV_MAX(w / 6, 3);              /* 선 굵기: 크기에 비례 */
    int32_t m = lw / 2;                         /* 선 끝이 영역 밖으로 안 나가게 안쪽 여백 */
    int32_t l = a.x1 + m, r = a.x2 - m, t = a.y1 + m, b = a.y2 - m;

    lv_draw_line_dsc_t d;
    lv_draw_line_dsc_init(&d);
    d.color = ZZZ_COLOR;
    d.opa = zzz_opa(s_zzz_p[k]);
    d.width = lw;
    d.round_start = 1;
    d.round_end = 1;

    d.p1.x = l; d.p1.y = t; d.p2.x = r; d.p2.y = t;    /* ─ 윗줄 */
    lv_draw_line(layer, &d);
    d.p1.x = r; d.p1.y = t; d.p2.x = l; d.p2.y = b;    /* ╱ 대각선 */
    lv_draw_line(layer, &d);
    d.p1.x = l; d.p1.y = b; d.p2.x = r; d.p2.y = b;    /* ─ 아랫줄 */
    lv_draw_line(layer, &d);
}

/* ---------------------------------------------------------------
 * 느낌표 그리기: 끝이 둥근 굵은 선 + 점
 * 오른쪽으로 살짝 기울었고, 점을 기준으로 s_bang_p 만큼 커진다
 * --------------------------------------------------------------- */
static void bang_draw_cb(lv_event_t *e)
{
    lv_area_t a;
    lv_obj_get_coords(lv_event_get_target_obj(e), &a);
    lv_layer_t *layer = lv_event_get_layer(e);
    int32_t p = s_bang_p;
    if(p < 10) return;                                  /* 너무 작을 때는 그리지 않는다 */

    int32_t x = a.x1 + 31, y = a.y2 - 20;               /* 점의 중심 = 커지는 기준점 */
    int32_t r = 18 * p / 100;

    lv_draw_rect_dsc_t c;
    lv_draw_rect_dsc_init(&c);
    c.bg_color = BANG_COLOR;
    c.bg_opa = LV_OPA_COVER;
    c.radius = LV_RADIUS_CIRCLE;
    lv_area_t dot = { x - r, y - r, x + r, y + r };
    lv_draw_rect(layer, &c, &dot);

    lv_draw_line_dsc_t d;
    lv_draw_line_dsc_init(&d);
    d.color = BANG_COLOR;
    d.width = 32 * p / 100;
    d.round_start = 1;
    d.round_end = 1;
    d.p1.x = x + 11 * p / 100; d.p1.y = y - 52 * p / 100;
    d.p2.x = x + 28 * p / 100; d.p2.y = y - 130 * p / 100;
    lv_draw_line(layer, &d);
}

/* ---------------------------------------------------------------
 * 위치 다시 계산 — 눈 위치(s_geom)와 각 효과 진행값으로
 * --------------------------------------------------------------- */
static void relayout(void)
{
    for(int s = 0; s < 2; s++) {
        const robot_eye_geom_t *g = &s_geom[s];
        int32_t dir = outward(s);

        /* 볼터치: 눈 아래, 살짝 바깥쪽 */
        lv_obj_set_pos(s_blush[s], g->x + dir * g->w / 5, g->y + g->h / 2 + 30);

        /* 반짝이: 눈 바깥 위 모서리 근처에 두 개 */
        lv_obj_set_pos(s_sparkle[s][0], g->x + dir * (g->w / 2 + 22), g->y - g->h / 2 + 10);
        lv_obj_set_pos(s_sparkle[s][1], g->x + dir * (g->w / 2 + 45), g->y - g->h / 2 + 55);

        /* 눈물: 눈 아래 바깥쪽에서 시작해 160px 떨어지며 흐려짐 */
        lv_obj_set_pos(s_tear[s], g->x + dir * g->w / 4, g->y + g->h / 2 + 15 + s_tear_p[s] * 160 / 100);
        lv_obj_set_style_bg_opa(s_tear[s], (lv_opa_t)(255 - s_tear_p[s] * 255 / 100), 0);

        /* 하트: 눈 바깥 위에서 120px 떠오름 */
        lv_obj_set_pos(s_heart[s], g->x + dir * g->w / 2, g->y - g->h / 2 - 10 - s_heart_p[s] * 120 / 100);
        lv_obj_invalidate(s_heart[s]);          /* 투명도가 그리기 함수 안에서 바뀌므로 */
    }

    /* 느낌표: 오른쪽 눈 바깥 위. 펄쩍 뛸 때 화면 위로 잘리지 않게 세로 이동은 따라가지 않는다 */
    lv_obj_set_pos(s_bang, s_geom[1].x + s_geom[1].w / 2 + 34,
                   s_geom[1].y - s_bounce - s_geom[1].h / 2 - 15);

    /* 땀: 오른쪽 눈 바깥 위에서 60px 흘러내림 */
    const robot_eye_geom_t *g = &s_geom[1];
    lv_obj_set_pos(s_sweat, g->x + g->w / 2 + 30, g->y - g->h / 2 + 20 + s_sweat_p * 60 / 100);
    /* 앞 60% 동안은 또렷하게, 나머지 동안 흐려짐 */
    lv_opa_t sweat_opa = s_sweat_p < 60 ? LV_OPA_COVER : (lv_opa_t)((100 - s_sweat_p) * 255 / 40);
    lv_obj_set_style_bg_opa(s_sweat, sweat_opa, 0);

    /* zzz: 오른쪽 눈 바깥 위 모서리에서 오른쪽 위로 떠오르며 커짐 */
    for(int k = 0; k < ZZZ_COUNT; k++) {
        int32_t p = s_zzz_p[k];
        int32_t sz = ZZZ_MIN + (ZZZ_MAX - ZZZ_MIN) * p / 100;
        lv_obj_set_size(s_zzz[k], sz, sz);
        /* 위로 90px 까지만: 졸린 눈 위치에서 더 올라가면 큰 Z 가 화면 위로 잘린다 */
        lv_obj_set_pos(s_zzz[k], g->x + g->w / 2 + p * 100 / 100, g->y - g->h / 2 - 10 - p * 90 / 100);
        lv_obj_invalidate(s_zzz[k]);            /* 투명도가 그리기 함수 안에서 바뀌므로 */
    }
}

/* ---------------------------------------------------------------
 * 애니메이션 콜백
 * --------------------------------------------------------------- */
static void bounce_anim_cb(void *var, int32_t v)
{
    *(int32_t *)var = v;
    if(s_on_bounce) s_on_bounce();              /* 눈 위치 다시 계산 → robot_fx_layout 도 다시 불림 */
}

static void progress_anim_cb(void *var, int32_t v)
{
    *(int32_t *)var = v;                         /* s_tear_p / s_sweat_p / s_heart_p / s_zzz_p 중 하나 */
    relayout();
}

static void bg_opa_anim_cb(void *var, int32_t v)
{
    lv_obj_set_style_bg_opa((lv_obj_t *)var, (lv_opa_t)v, 0);
}

/* 0→100 진행값을 무한 반복하는 애니메이션 (눈물·땀·하트·zzz 공용)
 *   path : 속도 변화 — lv_anim_path_ease_in(점점 빨리, 떨어지는 느낌) / lv_anim_path_linear(일정하게) */
static void start_progress(int32_t *var, uint32_t duration, uint32_t delay, lv_anim_path_cb_t path)
{
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, var);
    lv_anim_set_exec_cb(&a, progress_anim_cb);
    lv_anim_set_values(&a, 0, 100);
    lv_anim_set_duration(&a, duration);
    lv_anim_set_delay(&a, delay);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_anim_set_path_cb(&a, path);
    lv_anim_start(&a);
}

/* 배경 투명도 애니메이션 (볼터치 나타나기, 반짝이 깜빡이기) */
static void start_bg_opa(lv_obj_t *o, int32_t from, int32_t to, uint32_t duration,
                         uint32_t delay, bool twinkle)
{
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, o);
    lv_anim_set_exec_cb(&a, bg_opa_anim_cb);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_duration(&a, duration);
    lv_anim_set_delay(&a, delay);
    if(twinkle) {                                    /* 켜졌다 꺼졌다 반복 */
        lv_anim_set_reverse_duration(&a, duration);
        lv_anim_set_repeat_delay(&a, 500);
        lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    }
    lv_anim_start(&a);
}

/* 효과 하나 켜기/끄기용 도우미 */
static void show(lv_obj_t *o)
{
    lv_obj_set_style_bg_opa(o, LV_OPA_TRANSP, 0);    /* 첫 프레임 번쩍임 방지: 투명에서 시작 */
    lv_obj_remove_flag(o, LV_OBJ_FLAG_HIDDEN);
}

static void hide(lv_obj_t *o)
{
    lv_anim_delete(o, NULL);
    lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
}

/* ---------------------------------------------------------------
 * 효과별 켜기 / 끄기
 * --------------------------------------------------------------- */
static void bounce_on(bool fast)
{
    lv_anim_delete(&s_bounce, NULL);
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, &s_bounce);
    lv_anim_set_exec_cb(&a, bounce_anim_cb);
    lv_anim_set_values(&a, -BOUNCE_PX, BOUNCE_PX);
    lv_anim_set_duration(&a, fast ? 180 : 350);
    lv_anim_set_reverse_duration(&a, fast ? 180 : 350);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_in_out);
    lv_anim_start(&a);
}

static void bounce_off(void)
{
    lv_anim_delete(&s_bounce, NULL);
    s_bounce = 0;
    if(s_on_bounce) s_on_bounce();
}

/* 한 번만 펄쩍: 빠르게 올라갔다가 조금 천천히 제자리로 */
static void jump_on(void)
{
    lv_anim_delete(&s_bounce, NULL);
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, &s_bounce);
    lv_anim_set_exec_cb(&a, bounce_anim_cb);
    lv_anim_set_values(&a, 0, -JUMP_PX);
    lv_anim_set_duration(&a, JUMP_UP_MS);
    lv_anim_set_reverse_duration(&a, JUMP_DOWN_MS);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
    lv_anim_start(&a);
}

/* 떨림: v 는 한 주기 안에서 지난 시간(ms). 앞부분에서만 좌우로 떨고 나머지는 가만히 있는다 */
static void tremble_anim_cb(void *var, int32_t v)
{
    int32_t x = 0;
    if(v < TREMBLE_ON_MS) x = (v / TREMBLE_STEP_MS) % 2 ? TREMBLE_PX : -TREMBLE_PX;
    if(x == *(int32_t *)var) return;                 /* 가만히 있는 동안 눈을 다시 그리지 않게 */
    *(int32_t *)var = x;
    if(s_on_bounce) s_on_bounce();
}

static void tremble_on(void)
{
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, &s_tremble);
    lv_anim_set_exec_cb(&a, tremble_anim_cb);
    lv_anim_set_values(&a, 0, TREMBLE_PERIOD_MS);
    lv_anim_set_duration(&a, TREMBLE_PERIOD_MS);
    lv_anim_set_repeat_count(&a, LV_ANIM_REPEAT_INFINITE);
    lv_anim_start(&a);
}

static void tremble_off(void)
{
    lv_anim_delete(&s_tremble, NULL);
    s_tremble = 0;
    if(s_on_bounce) s_on_bounce();
}

static void bang_anim_cb(void *var, int32_t v)
{
    *(int32_t *)var = v;
    lv_obj_invalidate(s_bang);                       /* 그리기 함수 안에서 크기가 바뀌므로 */
}

static void bang_on(void)
{
    s_bang_p = 0;
    lv_obj_remove_flag(s_bang, LV_OBJ_FLAG_HIDDEN);
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, &s_bang_p);
    lv_anim_set_exec_cb(&a, bang_anim_cb);
    lv_anim_set_values(&a, 0, 100);
    lv_anim_set_duration(&a, BANG_MS);
    lv_anim_set_path_cb(&a, lv_anim_path_overshoot); /* 살짝 커졌다가 제 크기로 */
    lv_anim_start(&a);
}

static void bang_off(void)
{
    lv_anim_delete(&s_bang_p, NULL);
    lv_obj_add_flag(s_bang, LV_OBJ_FLAG_HIDDEN);
}

static void tears_on(bool fast)
{
    for(int s = 0; s < 2; s++) {
        lv_anim_delete(&s_tear_p[s], NULL);
        s_tear_p[s] = 0;
        show(s_tear[s]);
        start_progress(&s_tear_p[s], fast ? 700 : 1400, s ? (fast ? 300 : 600) : 0, lv_anim_path_ease_in);
    }
}

static void tears_off(void)
{
    for(int s = 0; s < 2; s++) {
        lv_anim_delete(&s_tear_p[s], NULL);
        hide(s_tear[s]);
    }
}

/* ===============================================================
 * robot_eyes.c 에서 부르는 함수
 * =============================================================== */

void robot_fx_init(lv_obj_t *parent, void (*on_bounce)(void))
{
    s_on_bounce = on_bounce;
    for(int s = 0; s < 2; s++) {
        s_blush[s] = make_dot(parent, 80, 30, BLUSH_COLOR);
        s_sparkle[s][0] = make_dot(parent, 18, 18, SPARKLE_COLOR);
        s_sparkle[s][1] = make_dot(parent, 12, 12, SPARKLE_COLOR);
        s_tear[s] = make_dot(parent, 18, 28, WATER_COLOR);

        s_heart[s] = lv_obj_create(parent);         /* 하트는 배경 없이 그리기 함수로만 그린다 */
        lv_obj_remove_style_all(s_heart[s]);
        lv_obj_set_size(s_heart[s], 44, 40);
        lv_obj_align(s_heart[s], LV_ALIGN_CENTER, 0, 0);
        lv_obj_add_flag(s_heart[s], LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_event_cb(s_heart[s], heart_draw_cb, LV_EVENT_DRAW_MAIN, (void *)(intptr_t)s);
    }
    s_sweat = make_dot(parent, 36, 54, WATER_COLOR);

    s_bang = lv_obj_create(parent);                 /* 느낌표도 그리기 함수로만 그린다 */
    lv_obj_remove_style_all(s_bang);
    lv_obj_set_size(s_bang, BANG_W, BANG_H);
    lv_obj_align(s_bang, LV_ALIGN_CENTER, 0, 0);
    lv_obj_add_flag(s_bang, LV_OBJ_FLAG_HIDDEN);
    lv_obj_remove_flag(s_bang, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(s_bang, bang_draw_cb, LV_EVENT_DRAW_MAIN, NULL);

    for(int k = 0; k < ZZZ_COUNT; k++) {            /* Z 도 배경 없이 그리기 함수로만 그린다 */
        s_zzz[k] = lv_obj_create(parent);
        lv_obj_remove_style_all(s_zzz[k]);
        lv_obj_set_size(s_zzz[k], ZZZ_MIN, ZZZ_MIN);
        lv_obj_align(s_zzz[k], LV_ALIGN_CENTER, 0, 0);
        lv_obj_add_flag(s_zzz[k], LV_OBJ_FLAG_HIDDEN);
        lv_obj_remove_flag(s_zzz[k], LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_event_cb(s_zzz[k], zzz_draw_cb, LV_EVENT_DRAW_MAIN, (void *)(intptr_t)k);
    }
}

void robot_fx_set(uint32_t fx)
{
    uint32_t on  = fx & ~s_fx;                       /* 새로 켜진 효과 */
    uint32_t off = s_fx & ~fx;                       /* 새로 꺼진 효과 */
    bool fast = (fx & FX_FAST) != 0;
    bool speed_changed = ((fx ^ s_fx) & FX_FAST) != 0;
    s_fx = fx;

    /* 통통·펄쩍: 세로 이동값 하나를 같이 쓰므로 끄기를 먼저 한다 */
    if(off & (FX_BOUNCE | FX_JUMP)) bounce_off();
    if(on & FX_JUMP) jump_on();
    else if((on & FX_BOUNCE) || ((fx & FX_BOUNCE) && speed_changed)) bounce_on(fast);

    /* 떨림 */
    if(on & FX_TREMBLE) tremble_on();
    if(off & FX_TREMBLE) tremble_off();

    /* 느낌표 */
    if(on & FX_BANG) bang_on();
    if(off & FX_BANG) bang_off();

    /* 볼터치: 서서히 나타남 */
    for(int s = 0; s < 2; s++) {
        if(on & FX_BLUSH) { show(s_blush[s]); start_bg_opa(s_blush[s], LV_OPA_TRANSP, BLUSH_OPA, 300, 0, false); }
        if(off & FX_BLUSH) hide(s_blush[s]);
    }

    /* 반짝이: 4개가 서로 다른 때에 깜빡 */
    for(int s = 0; s < 2; s++) {
        for(int k = 0; k < 2; k++) {
            lv_obj_t *o = s_sparkle[s][k];
            if(on & FX_SPARKLE) { show(o); start_bg_opa(o, LV_OPA_TRANSP, LV_OPA_COVER, 350, (uint32_t)(s * 250 + k * 450), true); }
            if(off & FX_SPARKLE) hide(o);
        }
    }

    /* 눈물 */
    if(off & FX_TEARS) tears_off();
    else if((on & FX_TEARS) || ((fx & FX_TEARS) && speed_changed)) tears_on(fast);

    /* 땀 */
    if(on & FX_SWEAT) { s_sweat_p = 0; show(s_sweat); start_progress(&s_sweat_p, 1600, 0, lv_anim_path_ease_in); }
    if(off & FX_SWEAT) { lv_anim_delete(&s_sweat_p, NULL); hide(s_sweat); }

    /* 하트: 2개가 번갈아 떠오름 */
    for(int s = 0; s < 2; s++) {
        if(on & FX_HEARTS) {
            s_heart_p[s] = 0;
            lv_obj_remove_flag(s_heart[s], LV_OBJ_FLAG_HIDDEN);
            start_progress(&s_heart_p[s], 1500, s ? 750 : 0, lv_anim_path_ease_in);
        }
        if(off & FX_HEARTS) { lv_anim_delete(&s_heart_p[s], NULL); lv_obj_add_flag(s_heart[s], LV_OBJ_FLAG_HIDDEN); }
    }

    /* zzz: 3개가 ZZZ_TIME/3 간격으로 차례로 떠오름 (끊김 없이 이어지게) */
    for(int k = 0; k < ZZZ_COUNT; k++) {
        if(on & FX_ZZZ) {
            s_zzz_p[k] = 0;                          /* 0 이면 투명 → 기다리는 동안 안 보임 */
            lv_obj_remove_flag(s_zzz[k], LV_OBJ_FLAG_HIDDEN);
            start_progress(&s_zzz_p[k], ZZZ_TIME, (uint32_t)k * ZZZ_TIME / ZZZ_COUNT, lv_anim_path_linear);
        }
        if(off & FX_ZZZ) { lv_anim_delete(&s_zzz_p[k], NULL); lv_obj_add_flag(s_zzz[k], LV_OBJ_FLAG_HIDDEN); }
    }

    relayout();
}

int32_t robot_fx_bounce_y(void)
{
    return s_bounce;
}

void robot_fx_layout(const robot_eye_geom_t eyes[2])
{
    s_geom[0] = eyes[0];
    s_geom[1] = eyes[1];
    relayout();
}

int32_t robot_fx_tremble_x(void)
{
    return s_tremble;
}
