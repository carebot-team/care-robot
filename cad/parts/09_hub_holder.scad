// 09 USB 허브 거치대 (PLA)
// 허브(Waveshare HUB-4U)는 층 위에 자리가 없어 1층 뒤 끝 바깥에 세워(긴 변 = 좌우, 두께 = 앞뒤) 매단다.
// 허브의 벽걸이 구멍 위치를 모르므로(판매처 도면 확인 못 함) 구멍을 쓰지 않는다:
//   세운 판 뒤에 위아래 갈고리(좌우 2쌍)로 허브를 받치고, 갈고리 한 쌍마다 케이블 타이 1개로 허브와 함께 묶는다.
//   허브 좌우 끝면과 위아래 면 대부분은 비워 포트를 막지 않는다.
// 판 고정: 위쪽 날개를 1층 뒤 끝 판 귀(|y| 12, 24) 윗면에 얹고 M3x16 + 와셔 + 너트 4개 (귀 기존 구멍, 판에는 구멍 안 뚫음).
// 좌표: 원점 = 1층 판 뒤 끝(몸체) · 1층 윗면 · 가운데, x 앞(로봇 안쪽), y 왼쪽, z 위
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" = 출력 배치, "asm" = 조립 자세
show_dummy = false;

c = fit_clear;
hub_l = hub_size[0];  hub_h = hub_size[1];  hub_d = hub_size[2];
plate_t  = 3;        // 세운 판 두께
flange_t = 4;        // 날개 두께. 볼트 = 날개 4 + 판 귀 9 + 와셔·너트 → M3x16
hook_t   = 3;        // 갈고리 받침 두께
lip_h    = 4;        // 갈고리 끝 턱 높이 (허브 뒷면을 잡음)
pad_w    = 12;       // 갈고리 폭 (y)
pad_y    = 35;       // 갈고리 가운데 |y|. 케이블 타이가 판 앞면을 지나는 자리 → 판 귀(|y| ≤ 27)를 피함
hub_drop = layer_t + 10;   // 허브 아래 끝: 1층 윗면 아래로 (1층 판 아래 끝보다 10 아래)
tie_w    = 5;        // 케이블 타이 홈 폭 (4.8mm 타이)
tie_d    = 1;        // 홈 깊이

x_p1 = -(plate_tab_out + 0.5);    // 판 앞면: 판 귀 끝보다 0.5 뒤
x_p0 = x_p1 - plate_t;
x_h1 = x_p0 - c;                  // 허브 앞면
x_h0 = x_h1 - hub_d - c;          // 허브 뒷면
x_lip0 = x_h0 - hook_t;           // 갈고리 턱 뒷면
z_h0 = -hub_drop;                 // 허브 아랫면
z_h1 = z_h0 + hub_h + c;          // 허브 윗면
z_bot = z_h0 - hook_t;
z_top = z_h1 + hook_t;
pw   = pad_y + pad_w / 2;         // 판 |y|
fl_y = max(plate_tab_ys) + 6;     // 날개 |y|
fl_x1 = -0.5;                     // 날개 앞 끝 (판 몸체 끝 앞으로 나가지 않음: 1층 장비가 gap 2 뒤에 있음)
gus_ys = [0, 18];                 // 날개 보강 |y| (볼트 머리 12·24 사이)
gus_h  = 10;
win_y  = pad_y - pad_w / 2 - 5;
win_z  = [[z_bot + 5, -3], [flange_t + gus_h + 2, z_top - 5]];

// 조립 모델용
function hub_holder_box() = [[x_lip0, -pw, z_bot], [x_p1 - x_lip0, 2 * pw, z_top - z_bot]];
function hub_box() = [[x_h0, -hub_l / 2, z_h0], [hub_d, hub_l, hub_h]];

module hook(up) {
    // up = 1: 아래 갈고리(허브를 받침), -1: 위 갈고리(허브 위를 덮음)
    // 받침 안쪽(가운데 쪽)은 45° 경사: 옆으로 눕혀 출력할 때 받침이 공중에 뜨지 않게
    zb = up > 0 ? z_bot : z_h1;
    zl = up > 0 ? z_h0 : z_h1 - lip_h;
    run = x_p0 - x_lip0;
    for (s = [-1, 1]) mirror([0, s > 0 ? 0 : 1, 0]) {
        translate([0, 0, zb]) linear_extrude(hook_t)
            polygon([[x_lip0, pad_y - pad_w / 2], [x_lip0, pad_y + pad_w / 2], [x_p0 + 0.01, pad_y + pad_w / 2], [x_p0 + 0.01, pad_y - pad_w / 2 - run]]);
        translate([x_lip0, pad_y - pad_w / 2, zl]) cube([hook_t, pad_w, lip_h]);
    }
}

module hub_holder() {
    difference() {
        union() {
            // 세운 판
            translate([x_p0, -pw, z_bot]) cube([plate_t, 2 * pw, z_top - z_bot]);
            hook(1);
            hook(-1);
            // 날개 (판 귀 윗면)
            translate([x_p0, -fl_y, 0]) cube([fl_x1 - x_p0, 2 * fl_y, flange_t]);
            // 날개 보강 (판 앞면 → 날개 위)
            for (y = gus_ys, s = [-1, 1]) if (y > 0 || s > 0)
                translate([0, s * y + 1.5, 0]) rotate([90, 0, 0]) linear_extrude(3)
                    polygon([[x_p1 - 0.01, flange_t], [fl_x1 - 1, flange_t], [x_p1 - 0.01, flange_t + gus_h]]);
        }
        // 날개 M3 (판 귀 구멍, x 방향 긴 홈: 구멍 위치 [가정])
        for (y = plate_tab_ys, s = [-1, 1]) translate([-plate_tab_hole_x, s * y, flange_t / 2]) hull() for (dx = [-1, 1]) translate([dx, 0, 0]) teardrop_hole(m3_hole, flange_t + 2);   // 출력 때 가로 구멍 → 위(+y) 눈물방울
        // 케이블 타이 홈: 판 앞면 + 갈고리 바깥 면 (타이가 미끄러지지 않게)
        for (s = [-1, 1]) translate([0, s * pad_y - tie_w / 2, 0]) {
            translate([x_p1 - tie_d, 0, z_bot - 1]) cube([tie_d + 1, tie_w, z_top - z_bot + 2]);
            translate([x_lip0 - 1, 0, z_bot - 1]) cube([x_p1 - x_lip0 + 2, tie_w, tie_d + 1]);
            translate([x_lip0 - 1, 0, z_top - tie_d]) cube([x_p1 - x_lip0 + 2, tie_w, tie_d + 1]);
            translate([x_lip0 - 1, 0, z_bot - 1]) cube([tie_d + 1, tie_w, z_top - z_bot + 2]);
        }
        // 무게 줄이기 창 2개 (출력 때 위 끝은 짧은 다리) (판 가운데, 날개 위아래)
        for (zr = win_z) translate([x_p0 - 1, -win_y, zr[0]]) cube([plate_t + 2, 2 * win_y, zr[1] - zr[0]]);
    }
}

module hub_holder_print() {
    // 옆으로 눕혀 출력: -y 끝면이 바닥. 판·갈고리·날개가 모두 세로로 섬
    translate([0, 0, pw]) rotate([-90, 0, 0]) hub_holder();
}

assert(x_p1 < -plate_tab_out, "09 판이 판 귀에 닿습니다");
assert(pad_y - tie_w / 2 > max(plate_tab_ys) + 3, "09 케이블 타이가 판 귀를 지납니다");
for (zr = win_z) assert(zr[1] - zr[0] > 8, "09 무게 줄이기 창이 너무 작습니다");

if (part == "print") hub_holder_print();
else hub_holder();
if (show_dummy && part != "print") {
    color("silver", 0.6) translate(hub_box()[0]) cube(hub_box()[1]);
    color("lightsteelblue", 0.6) translate([0, -layer_out / 2, -layer_t]) cube([30, layer_out, layer_t]);
}
echo(str("09 USB 허브 거치대: ", x_p1 - x_lip0, " x ", 2 * pw, " x ", z_top - z_bot, "mm, 판 귀에 M3x16 + 와셔 + 너트 4개, 케이블 타이 2개 (폭 4.8 이하)"));
