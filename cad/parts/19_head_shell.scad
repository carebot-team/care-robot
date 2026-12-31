// 19 머리 껍데기 (PLA) + 19b 귀 덮개 2개 + 19c 검은 얼굴 판 (시트, 전개도)
// 12 머리 뒤 시트 대신 쓰는 둥근 출력 커버 (params의 head_cover = "shell").
// - 19: 06 앞판 뒤에서 앞으로 씌운다. 옆 아래 2곳, 위 2곳을 06 둘레 리브에 M2x8 + 너트로 고정.
//   바닥과 아래 뒤는 비운다 (고개 숙일 때 좌우 서보가 지나고 케이블이 나감). 06 아래 리브 높이에서 끝남.
// - 옆 창: 화면 USB-C(유리 끝 |y| 53, 로봇 왼쪽)는 플러그가 옆으로 나와서, 옆면이 막혀 있으면 꽂을 수 없다.
//   D435 USB-C(로봇 오른쪽)는 ㄱ자 플러그라 껍데기 안에 들어간다. 케이블을 먼저 꽂고 껍데기를 씌운다.
//   창으로 플러그를 꽂은 뒤 귀 덮개(19b)로 가린다. R은 L의 거울상. 아래쪽 M2x8 2개로 조인다 (껍데기 기둥에 자가 탭).
// - 19c: 앞 테두리 안에 붙이는 1mm 검은 시트. 화면·카메라 자리는 뚫는다 (터치와 깊이 측정을 가리지 않게).
// 좌표: 끄덕임 축 = 원점 (06과 같음).
// 출력: 19는 뒤판을 바닥에, 19b는 껍데기에 닿는 면을 바닥에. 둘 다 받침 없음.
include <../params.scad>
use <../lib/common.scad>
use <06_head_frame.scad>

part = "print";      // "print" = 출력 배치(껍데기 + 귀 덮개 2개), "asm" = 조립 자세, "face" = 얼굴 판 전개도 (2D)

c     = fit_clear;
x_fr  = head_x_front() + face_t + face_rim;   // 앞 테두리
x_bi  = head_x_back() - hsh_back;             // 뒤판 안쪽 면
x_bo  = x_bi - hsh_t;                         // 뒤판 바깥 면
y_out = head_half_w() + c + hsh_t;            // 옆면 바깥 |y|
z_r   = head_z_range();
ear_cx = (ear_x[0] + ear_x[1]) / 2;
ear_r  = (ear_x[1] - ear_x[0]) / 2;
scr    = [for (x = ear_scr_x) [ear_cx + x, ear_scr_z]];   // 귀 덮개 나사 [x, z]

// 볼록한 껍데기 덩어리: d = 앞판 외곽에서 바깥으로, x0 = 뒤 끝, r = 뒤 모서리 호 반지름(45° → 90°)
module shell_solid(d, x0, r, x1) {
    hull() {
        for (a = [45 : 5 : 90])   // a = 90: 옆면과 나란함
            yz_extrude(x0 + r * (sin(45) - cos(a)), 0.01) head_outline(d - r * (1 - sin(a)));
        yz_extrude(x1 - 0.01, 0.01) head_outline(d);
    }
}
module shell_outer() {
    shell_solid(c + hsh_t, x_bo, hsh_round, x_fr);
    // 위 모서리가 많이 둥글면 귀 덮개 위쪽이 뜨므로 덮개가 닿는 자리를 평평하게 채움
    for (s = [-1, 1]) mirror([0, s > 0 ? 0 : 1, 0]) xz_extrude(y_out - 6, 6) ear_pill(ear_rim, ear_foot);
}

// 귀 창·덮개 외곽 (2D: x, z)
module ear_pill(d = 0, foot = 0) {
    hull() for (z = [ear_z[0] + ear_r - foot, ear_z[1] - ear_r]) translate([ear_cx, z]) circle(r = ear_r + d);
}
// 창: 앞 아래 모서리만 각지게. 화면의 아래쪽 USB-C 플러그가 지나는 자리
module ear_window() { hull() { ear_pill(); translate([ear_x[1] - 3, ear_z[0] + 3.2]) circle(r = 3); } }
// x-z 그림을 바깥(+y)으로 h만큼
module xz_extrude(y0, h) { translate([0, y0 + h, 0]) rotate([90, 0, 0]) linear_extrude(h) children(); }

module head_shell() {
    difference() {
        union() {
            difference() {
                shell_outer();
                shell_solid(c, x_bi, hsh_round - hsh_t, x_fr + 1);
            }
            // 귀 덮개 나사 기둥 (안쪽). 출력 때 아래(-x)로 45° 지붕
            for (s = [-1, 1], p = scr) intersection() {
                translate([p[0], s * (y_out - hsh_t / 2 - hsh_boss[1] / 2), p[1]]) rotate([0, -90, 0]) rotate([90, 0, 0]) teardrop_hole(hsh_boss[0], hsh_t + hsh_boss[1]);
                shell_outer();
            }
        }
        // 아래 뒤 비스듬히 비움
        xz_extrude(-100, 200) polygon([[hsh_cut[0], -100], [hsh_cut[0], z_r[0]], [x_bo - 0.01, hsh_cut[1]], [x_bo - 50, hsh_cut[1]], [x_bo - 50, -100]]);
        // 바닥 비움: 06 아래 리브와 같은 높이에서 끝남 (고개를 돌려 숙일 때 마이크에 닿지 않게)
        translate([-100, -100, z_r[0] - 50]) cube([200, 200, 50.01]);
        for (s = [-1, 1]) mirror([0, s > 0 ? 0 : 1, 0]) {
            xz_extrude(y_out - 5, 10) ear_window();
            for (p = scr) translate([p[0], y_out, p[1]]) rotate([90, 0, 0]) cylinder(d = hsh_boss[2], h = 2 * (hsh_boss[1] + hsh_t) - 1, center = true, $fn = 16);
            for (h = head_rib_holes()) translate([h[0], y_out, h[1]]) rotate([0, 90, 0]) rotate([90, 0, 0]) teardrop_hole(m2_hole, 8);
            for (h = head_top_holes()) translate([h[0], h[1], z_r[1]]) rotate([0, 0, -90]) teardrop_hole(m2_hole, 10);
        }
    }
}

// 귀 덮개: L (y > 0) 조립 자세
module ear_solid(d, h, r) {
    hull() {
        xz_extrude(y_out, 0.01) ear_pill(d, ear_foot);
        for (a = [0 : 10 : 90]) xz_extrude(y_out + h - r + r * sin(a) - 0.01, 0.01) ear_pill(d - r * (1 - cos(a)), ear_foot);
    }
}
module ear_cap() {
    difference() {
        union() {
            difference() {
                ear_solid(ear_rim, ear_out, 9);
                translate([0, -0.01, 0]) ear_solid(ear_rim - hsh_t, ear_out - hsh_t, 9 - hsh_t);
            }
            // 나사 기둥
            for (p = scr) intersection() {
                translate([p[0], y_out, p[1]]) rotate([-90, 0, 0]) cylinder(d = 7, h = ear_out);
                ear_solid(ear_rim, ear_out, 9);
            }
        }
        // M2x8: 기둥 바닥 3mm만 남기고 나사 머리 자리
        for (p = scr) translate([p[0], y_out, p[1]]) rotate([-90, 0, 0]) { cylinder(d = m2_hole, h = 50, center = true); translate([0, 0, 3]) cylinder(d = 4.6, h = 50); }
    }
}

// 19d 머리 위 귀 (params의 top_ears): 껍데기 위 M2 구멍(06 위 리브 너트)에 같이 조인다. 뒷면을 바닥에 놓고 출력
top_r = 18;  top_t = 14;
module top_ear() {
    h = head_top_holes()[0];
    difference() {
        translate([0, h[1] - 5, z_r[1] + 5]) hull() for (a = [45 : 15 : 90]) for (s = [-1, 1])
            translate([h[0] + s * (top_t / 2 - 4 * (sin(a) - sin(45))) - 0.05, 0, 0]) rotate([0, 90, 0]) cylinder(r = top_r - 6 * (1 - sin(a)), h = 0.1, $fn = 72);
        shell_solid(c + hsh_t + 0.1, x_bo, hsh_round, x_fr);
        translate([h[0], h[1], z_r[1]]) { cylinder(d = m2_hole, h = 50); translate([0, 0, c + hsh_t + 4]) cylinder(d = 4.6, h = 50); }
    }
}

// 얼굴 판 (2D: y, z)
module face_panel() { difference() { head_outline(-0.2); head_windows(0.5); } }

module head_shell_assembled(caps = true) {
    head_shell();
    if (caps) for (s = [-1, 1]) mirror([0, s > 0 ? 0 : 1, 0]) { ear_cap(); if (top_ears) top_ear(); }
}
module face_assembled() { yz_extrude(head_x_front(), face_t) face_panel(); }

// 조립·끄덕임 검사용 상자와 점
function head_shell_box() = [[x_bo, -y_out, z_r[0]], [x_fr - x_bo, 2 * y_out, z_r[1] - z_r[0] + c + hsh_t]];
function ear_box() = [[ear_x[0] - ear_rim, y_out, ear_z[0] - ear_foot - ear_rim], [ear_x[1] - ear_x[0] + 2 * ear_rim, ear_out, ear_z[1] - ear_z[0] + ear_foot + 2 * ear_rim]];
function face_box() = [[head_x_front(), -head_half_w(), z_r[0]], [face_t, 2 * head_half_w(), z_r[1] - z_r[0]]];
// 아래 끝선 [x, z, |y| 최소]
function head_shell_pts() = concat([[x_fr, z_r[0], 0], [hsh_cut[0], z_r[0], 0]],
    [for (t = [0 : 0.1 : 1]) [hsh_cut[0] + t * (x_bo - hsh_cut[0]), z_r[0] + t * (hsh_cut[1] - z_r[0]), t < 1 ? head_half_w() - head_r_bot : 0]]);

assert(ear_z[0] - ear_foot - ear_rim > z_r[0] + head_r_bot, "귀 덮개 아래 끝이 옆면의 곧은 부분을 벗어납니다");

if (part == "print") {
    translate([0, 0, -x_bo]) rotate([0, -90, 0]) head_shell();
    for (i = [0, 1]) translate([48 + i * 36, -40, 0]) mirror([i, 0, 0]) translate([-ear_cx, 0, -y_out]) rotate([90, 0, 0]) ear_cap();   // L, R
} else if (part == "shell") head_shell();
else if (part == "ear") ear_cap();
else if (part == "top_ear") for (i = [0, 1]) translate([i * 45, 0, 0]) mirror([0, i, 0]) translate([-z_r[1], 0, -(head_top_holes()[0][0] - top_t / 2 - 0.05)]) rotate([0, -90, 0]) mirror([1, 0, 0]) translate([-2 * head_top_holes()[0][0], 0, 0]) top_ear();
else if (part == "face") face_panel();
else { color("white") head_shell_assembled(); color([0.07, 0.07, 0.09]) face_assembled(); }
echo(str("19 머리 껍데기: ", round(head_shell_box()[1][0] * 10) / 10, " x ", 2 * y_out, " x ", round(head_shell_box()[1][2] * 10) / 10, "mm (귀 덮개 포함 폭 ", 2 * (y_out + ear_out),
         "). 06에 M2x8 + 너트 4개, 귀 덮개 M2x8 2개씩(자가 탭). 플러그 자리: 화면 유리 끝에서 ", round((y_out + ear_out - hsh_t - screen_size[0] / 2) * 10) / 10,
         "mm, D435 끝에서 ", round((y_out + ear_out - hsh_t - d435_l / 2) * 10) / 10, "mm"));
