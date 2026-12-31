// 06 머리 프레임 (PLA) + 06b 화면 누름 막대 2개
// 끄덕임 서보의 출력 혼과 보조 혼 양쪽에 팔(arm)로 붙고, 앞판에 화면(ESP32-S3 4.3")과 D435를 단다.
// - 화면: 앞판 창 뒤에 유리를 대고, 뒤에서 누름 막대 2개(06b)로 누른다. 막대는 화면 뒷면의 고정 기둥 4개 끝에 닿고 M2.5 나사로 기둥에도 묶인다 (12/28 공식 STEP 반영. 막대 자리의 부품은 유리 앞면에서 11.0까지라 1.5 남음).
// - D435: 02 D435 마운트의 바닥 날개를 선반 위에 M3 2개(50mm 간격)로 고정. 렌즈 앞은 앞판 창.
// - 겉은 출력 껍데기(19) 또는 PP 시트(12)로 덮는다 (params의 head_cover. 둘레 리브에 M2 4개). 화면 USB-C, D435 케이블은 리브 홈을 지나 뒤로 돌아 시트 아래 트인 곳으로 나간다.
// 좌표: 끄덕임 축 = 원점, x 앞, y 왼쪽, z 위 (고개를 들지도 숙이지도 않은 상태).
// 출력: 앞판을 바닥에 눕혀서 (앞면 표면이 깨끗하게). 팔의 혼 구멍은 눈물방울.
include <../params.scad>
use <../lib/common.scad>
use <../lib/dummies.scad>

part = "print";      // "print" = 출력 배치(프레임 + 막대 2개), "frame" = 조립 위치의 프레임만
show_dummy = false;

// ---------- 치수 ----------
x_f      = 44;     // 앞판 앞면 x. 줄이면 고개 숙일 때 아래 누름 막대가 좌우 서보 몸체에 닿음 (40 → 30°, 44 → 35°. assembly 콘솔 "끄덕임")
plate_t  = 3;      // 앞판 두께
half_w   = 64;     // 앞판 좌우 반폭. 12/31에 61 → 64: 껍데기(19) 안에 D435 플러그가 들어가게
rib_d    = 12;     // 양옆 리브 깊이 (시트 붙이는 면)
glass_z0 = -18;    // 화면 유리 아래 끝 높이
c        = fit_clear;
arm_t    = 4;      // 혼에 붙는 팔 두께. 혼 나사 M3 = arm_t + 2 → M3x6 (혼 2.5mm 안에서 끝남)
arm_r    = 10;     // 축 둘레 팔 반지름 (= 혼 반지름. 더 크면 보조 혼 쪽 커넥터에 닿음)
shelf_t  = 4;
cam_gap  = 8;      // 유리 위 끝 → 카메라 바닥
bar_t    = 3;      // 누름 막대 두께
bar_relief = 1;    // 기둥 사이에서 막대 앞면을 파낸 깊이
bar_h    = 6;      // 누름 막대 높이
post_y   = 57;     // 누름 막대 나사 기둥 y (유리 끝 53.05 바깥)
nod_down = 30;     // 고개 숙임 최대 (assembly에서 확인)
nod_up   = 20;

// ---------- 계산 ----------
glass_w   = screen_size[0];  glass_h = screen_size[1];
glass_top = glass_z0 + glass_h;
glass_x   = x_f - plate_t;                           // 유리 앞면
bar_x     = glass_x - screen_size[2];                 // 누름 막대 앞면 = 화면 고정 기둥 끝
post_gap  = 0.3;                                      // 나사 기둥은 막대보다 이만큼 짧음 (막대가 화면을 먼저 누르게)
hole_rows = [glass_z0 + (glass_h - screen_holes[1]) / 2, glass_z0 + (glass_h + screen_holes[1]) / 2];
cam_z0    = glass_top + cam_gap;                      // D435 바닥
cam_x     = glass_x - 1;                              // D435 앞면
shelf_z1  = cam_z0 - 3;                               // 선반 윗면 = 마운트 날개 바닥 (02의 shelf_t 3mm)
shelf_x0  = cam_x - d435_d - 4 - 18 - 4;              // 선반 뒤 끝 (마운트 날개 뒤 + 여유)
wing_hole_x = cam_x - d435_d - 14;                    // 02 마운트 날개 구멍 (카메라 뒷면에서 14mm 뒤)
z_bot     = glass_z0 - 5;
z_top     = cam_z0 + d435_h + 5;
horn_yo   = sts_horn_z1 + horn_slack / 2;             // 출력 혼 쪽(-y) 팔 안쪽 면 |y|. 남는 틈은 22 링으로 채움
horn_yi   = sts_idler_z1 + horn_slack / 2;            // 보조 혼 쪽(+y) 팔 안쪽 면
horn_y    = horn_yi;                                  // 고개 움직임 확인용 (안쪽 값)

// 겉면 M2 구멍. 시트(12): 양 리브에 위아래. 껍데기(19): 양 리브 아래쪽 + 위 리브 (옆 위쪽은 귀 창 자리)
rib_holes = head_cover == "sheet" ? [[x_f - rib_d / 2 - 1.5, z_bot + 4], [x_f - rib_d / 2 - 1.5, z_top - 5]]
                                  : [[x_f - rib_d / 2 - 1.5, hole_rows[0] + 8]];   // [x, z]
top_holes = head_cover == "sheet" ? [] : [[x_f - rib_d / 2 - 1.5, 38]];            // [x, |y|]
usb_hi = 12.93 - 23;  usb_lo = 32.90 + 7;               // 화면 USB-C 홈: 유리 위 끝에서 아래로 (포트 12.93 = UART, 32.90 = USB)

// 앞에서 봐서 오른쪽 = 로봇 왼쪽 = +y (12/31 고침. 전에는 반대로 봄). 표시 영역 창
win_y0 = glass_w / 2 - screen_act_off[0] - screen_active[0];
win_z0 = glass_z0 + screen_act_off[1];

// 조립 모델용
function head_x_front() = x_f;
function head_z_range() = [z_bot, z_top];
function head_screen_box() = [[glass_x - screen_size[2], -glass_w / 2, glass_z0], [screen_size[2], glass_w, glass_h]];
function head_cam_box() = [[cam_x - d435_d, -d435_l / 2, cam_z0], [d435_d, d435_l, d435_h]];
function head_x_back() = min(shelf_x0, -arm_r);
function head_half_w() = half_w;
function head_rib_holes() = rib_holes;
function head_top_holes() = top_holes;
// 고개를 움직일 때 확인할 바깥 점들 [x, z, |y| 최소]: 아래쪽 모서리·누름 막대·선반 뒤는 가운데(0)까지, 팔은 혼 바깥(|y| ≥ horn_y)에만
function head_low_pts() = concat([for (p = [[x_f, z_bot], [x_f - rib_d, z_bot], [bar_x - bar_t, hole_rows[0] - bar_h / 2], [bar_x, hole_rows[0] - bar_h / 2],
                                              [shelf_x0, shelf_z1 - shelf_t], [shelf_x0, shelf_z1]]) [p[0], p[1], 0]],
                                 [[-6, shelf_z1 - 12, horn_y]],
                                 [for (a = [0 : 30 : 330]) [arm_r * cos(a), arm_r * sin(a), horn_y]]);
function head_nod() = [nod_up, nod_down];

// 출력 방향에서 위(+z)는 이 좌표의 -x. 가로 구멍 지붕을 그쪽으로
module td_y(d, t = 30) { rotate([0, -90, 0]) rotate([90, 0, 0]) teardrop_hole(d, t); }   // y 방향 구멍
module td_z(d, t = 30) { rotate([0, 0, 90]) teardrop_hole(d, t); }                        // z 방향 구멍

// y-z 평면 그림을 x0부터 앞으로 h만큼 밀어냄
module yz_extrude(x0, h) { translate([x0, 0, 0]) rotate([90, 0, 90]) linear_extrude(h) children(); }
// 앞판 외곽 (2D: y, z). d만큼 키움. 19 껍데기·얼굴 판도 같은 외곽을 씀
module head_outline(d = 0) {
    if (head_r_top == 0) translate([-half_w - d, z_bot - d]) square([2 * (half_w + d), z_top - z_bot + 2 * d]);
    else hull() for (s = [-1, 1]) {
        translate([s * (half_w - head_r_top), z_top - head_r_top]) circle(r = head_r_top + d);
        translate([s * (half_w - head_r_bot), z_bot + head_r_bot]) circle(r = head_r_bot + d);
    }
}

// 화면·카메라 창 (2D: y, z)
module head_windows(d = 0) {
    translate([win_y0 - 0.3 - d, win_z0 - 0.3 - d]) square([screen_active[0] + 0.6 + 2 * d, screen_active[1] + 0.6 + 2 * d]);
    translate([0, cam_z0 + d435_h / 2]) hull() for (s = [-1, 1]) translate([s * 36, 0]) circle(d = 18 + 2 * d);
}

module head_frame() {
    difference() {
        union() {
            // 앞판 + 둘레 리브 (옆·아래는 휨 방지와 겉면 고정, 껍데기(19)일 때는 위까지 두름)
            yz_extrude(x_f - plate_t, plate_t) head_outline();
            difference() {
                yz_extrude(x_f - rib_d, rib_d) head_outline();
                yz_extrude(x_f - rib_d - 1, rib_d + 2) head_outline(-head_rib_t);
                if (head_cover == "sheet") translate([x_f - rib_d - 1, -half_w + head_rib_t, z_top - head_rib_t - 1]) cube([rib_d + 2, 2 * (half_w - head_rib_t), head_rib_t + 2]);
            }
            // 유리 모서리 가이드 (L자 4개)
            for (sy = [-1, 1], sz = [0, 1]) {
                gy = sy * (glass_w / 2 + c);  gz = sz ? glass_top + c : glass_z0 - c;
                translate([glass_x - screen_glass_t, sy > 0 ? gy : gy - 2, sz ? gz : gz - 2]) cube([screen_glass_t, 2, 2]);
                translate([glass_x - screen_glass_t, sy > 0 ? gy - 8 : gy, sz ? gz : gz - 2]) cube([screen_glass_t, 8, 2]);
                translate([glass_x - screen_glass_t, sy > 0 ? gy : gy - 2, sz ? gz - 8 : gz - 2]) cube([screen_glass_t, 2, 10]);
            }
            // 누름 막대 나사 기둥 4개
            for (sy = [-1, 1], zr = hole_rows) translate([bar_x + post_gap, sy * post_y - 3, zr - 3]) cube([glass_x - bar_x - post_gap, 6, 6]);
            // 선반 (D435 마운트)
            translate([shelf_x0, -42, shelf_z1 - shelf_t]) cube([x_f - plate_t - shelf_x0, 84, shelf_t]);
            // 혼에 붙는 팔 2개: 축 둘레 원판 + 선반까지
            for (s = [-1, 1]) translate([0, s > 0 ? horn_yi : -horn_yo - arm_t, 0]) rotate([-90, 0, 0])
                linear_extrude(arm_t) hull() {
                    circle(r = arm_r);
                    translate([-6, -shelf_z1, 0]) square([bar_x - bar_t - 1 - (-6), 12]);
                }
            // 팔 앞 끝을 화면 위로 앞판까지 이음 (팔-선반-앞판이 한 덩어리로 버팀)
            for (s = [-1, 1]) translate([bar_x - bar_t - 2, s > 0 ? horn_yi : -horn_yo - arm_t, glass_top + 0.8]) cube([glass_x - (bar_x - bar_t - 2), arm_t, shelf_z1 - glass_top - 0.8]);
        }
        // 리브 홈: 화면 USB-C 2개는 +y(로봇 왼쪽)로 나온다. 꺾인 플러그의 다리(위나 아래로 약 21)까지 지나게 위로 늘림.
        // -y의 D435 플러그는 리브보다 뒤(x 24까지)라 홈이 필요 없다
        translate([x_f - rib_d - 1, half_w - 3, glass_top - usb_lo]) cube([rib_d - plate_t + 1, 6, usb_lo - usb_hi]);
        // 위 왼쪽(+y) 나사 기둥의 바깥을 0.7 깎음: 꺾인 플러그의 다리가 바로 옆을 지난다
        translate([bar_x - 1, post_y + 2.3, hole_rows[1] - 4]) cube([7.6, 3, 8]);
        // 머리 뒤 시트(12) M2 구멍 (리브 관통, 안쪽에 너트)
        for (h = rib_holes, s = [-1, 1]) translate([h[0], s * (half_w - 1), h[1]]) td_y(m2_hole, 6);   // 리브만 (안쪽 누름 막대 기둥은 피함)
        for (h = top_holes, s = [-1, 1]) translate([h[0], s * h[1], z_top - 1]) td_z(m2_hole, 6);
        // 화면 창 (표시 영역 + 0.3), D435 창 (렌즈 줄, 둥근 긴 구멍)
        yz_extrude(x_f - plate_t - 1, plate_t + 2) head_windows();
        // 누름 막대 나사: 기둥에 M3 자가 탭 구멍 (Ø2.8, 깊이 8)
        for (sy = [-1, 1], zr = hole_rows) translate([bar_x - 1, sy * post_y, zr]) rotate([0, 90, 0]) cylinder(d = 2.8, h = 9);
        // 선반: 02 마운트 날개 M3 2개
        for (s = [-1, 1]) translate([wing_hole_x, s * 25, shelf_z1]) td_z(m3_hole);
        // 팔: 혼 나사 4개 + 가운데 나사 머리 자리
        for (i = [-1, 1], j = [-1, 1]) translate([i * sts_horn_sq / 2, 0, j * sts_horn_sq / 2]) td_y(sts_horn_screw_hole, 2 * (horn_yo + arm_t) + 2);
        td_y(sts_horn_center_d, 2 * (horn_yo + arm_t) + 2);
    }
}

// 06b 화면 누름 막대: 앞면이 화면 고정 기둥 끝을 누름. 안쪽 M2.5 2개 → 화면 기둥, 양 끝 M3 → 06 나사 기둥
module clamp_bar() {
    difference() {
        translate([-bar_t, -post_y - 2.3, -bar_h / 2]) cube([bar_t, 2 * post_y + 4.6, bar_h]);   // 12/31에 양 끝 0.7씩 줄임 (화면 케이블의 꺾인 플러그). 더 길면 19 껍데기 아래 모서리에 닿음
        translate([-bar_relief, -44, -bar_h]) cube([bar_relief + 1, 88, 2 * bar_h]);   // 기둥 사이는 앞면을 파서 가장자리 점퍼(CAN, RS-485)와 버튼을 피함 (12/31 사진)
        for (s = [-1, 1]) translate([0, s * screen_holes[0] / 2, 0]) rotate([0, 90, 0]) hole(m25_hole, 20);
        for (s = [-1, 1]) translate([0, s * post_y, 0]) rotate([0, 90, 0]) hole(m3_hole, 20);
    }
}

module head_frame_print() {
    // 앞판이 바닥: 이 좌표의 +x → 출력 -z
    translate([0, 0, x_f]) rotate([0, 90, 0]) head_frame();
    // 막대 2개: 뒷면을 바닥에
    for (i = [0, 1]) translate([z_top + 15 + i * 12, 0, bar_t]) rotate([0, 0, 0]) rotate([0, -90, 0]) clamp_bar();
}

assert(screen_size[2] - screen_pcb_back > 2.6, "누름 막대가 PCB 뒷면 부품에 닿습니다");   // 막대 자리 부품 높이 2.6 [공식 STEP]
assert(bar_x - bar_t - 1 > arm_r, "팔 앞 끝이 화면 뒤 막대와 겹칩니다");
assert(z_top - z_bot <= max_part_len_school, "머리 프레임이 학원 프린터보다 큽니다");

// 조립 상태 (프레임 + 누름 막대)
module clamp_bars_assembled() {
    for (zr = hole_rows) translate([bar_x, 0, zr]) clamp_bar();
}
module head_frame_assembled() { head_frame(); clamp_bars_assembled(); }

if (part == "print") head_frame_print();
else head_frame_assembled();
if (show_dummy && part != "print") {
    translate([glass_x - screen_size[2], -glass_w / 2, glass_z0]) color("navy", 0.6) cube([screen_size[2], glass_w, glass_h]);
    translate([cam_x, 0, cam_z0]) rotate([0, 0, -90]) dummy_d435();
    translate([-sts_shaft_x, 0, 0]) rotate([90, 0, 0]) dummy_sts3215_full();
}
echo(str("06 머리 프레임: ", 2 * half_w, " x ", z_top - z_bot, "mm, 혼 고정 M3 x ", arm_t + 2, "mm 8개(양쪽 4개씩), 누름 막대 M3 x 10 4개(기둥에 자가 탭), 막대-화면 M2.5 x 6 4개, D435 마운트 M3 x 12 + 너트 2개"));
