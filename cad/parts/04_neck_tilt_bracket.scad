// 04 목 끄덕임 브래킷 (PLA)
// 목 좌우 서보의 출력 혼 위에 M3 나사 4개로 붙고, 끄덕임(tilt) 서보를 출력축이 옆(y)을 보게 눕혀 잡는다.
// 끄덕임 서보는 뒤쪽 양 옆 볼(cheek)에서 케이스 구멍 4개(양쪽 2개씩)에 동봉 M2 나사로 고정한다.
// 머리 프레임은 끄덕임 서보의 출력 혼과 보조 혼 양쪽에 붙는다 (머리 프레임 부품에서).
// 조립 순서: 이 브래킷을 좌우 서보 혼에 먼저 고정 → 끄덕임 서보를 올려 옆 나사 고정.
// 좌표: 좌우 서보 출력축 = 원점, 브래킷 바닥(혼 윗면) z=0, x 앞.
include <../params.scad>
use <../lib/common.scad>
use <../lib/dummies.scad>
use <../lib/servo.scad>

show_dummy = false;

floor_t  = 5;      // 바닥 두께. 혼 나사 M3: 머리 자리 2mm 파고 아래 3mm + 혼 2mm 물림 → M3x5
cb_depth = 2;
cheek_t  = 3;      // 옆 볼 두께. 서보 고정 M2 길이 = cheek_t + 3 → M2x6
cheek_front = -11; // 옆 볼 앞 끝 (서보 몸체 좌표). 커넥터(x -1.6)와 혼 쪽은 비움
pad_t    = 1;      // 아랫면(+y) 쪽 볼을 판 자리에서 더 두껍게 (판 자리를 1.8 파내므로)
back_t   = 3;
tab_len  = 12;     // 뒤쪽 케이블 타이 날개

c   = fit_clear;
sx  = -sts_shaft_x;                 // 끄덕임 서보 몸체 가운데 x (출력축이 좌우 축 바로 위)
shelf_t = 3;                        // 끄덕임 서보를 받치는 선반 (뒤쪽 볼 사이)
z_sv = floor_t + neck_lift;         // 끄덕임 서보 아랫면 높이. neck_lift만큼 띄워 고개를 돌려 숙여도 좌우 서보 몸체에 안 닿음
zc  = z_sv + sts_w / 2 + c;      // 끄덕임 서보 몸체 가운데 높이 = 끄덕임 축 높이
in_t = sts_tk + 2 * c;              // 서보 두께 방향(y) 안쪽 폭
x_back = sx - sts_l / 2 - c;        // 서보 뒤 끝
x_front = sts_horn_sq / 2 + 5;      // 바닥 앞 끝 (혼 나사 자리까지)
top_z = z_sv + sts_w + 2 * c;
horn_screw_len = floor_t - cb_depth + 2;
case_screw_len = cheek_t + 3;

// 서보 몸체 좌표 (x, y) → 브래킷 좌표. 출력면(+z)은 -y 쪽, 아랫면은 +y 쪽
function face_pt(h, out) = [sx + h[0], out ? -in_t / 2 : in_t / 2, zc + h[1]];

// 조립 모델용 값
function neck_tilt_axis_z() = zc;
function neck_tilt_cheek_x() = sx + cheek_front;   // 볼 앞 끝
function neck_tilt_box() = [[x_back - back_t - tab_len, -in_t / 2 - cheek_t], [x_front - (x_back - back_t - tab_len), in_t + 2 * cheek_t + pad_t, top_z]];

module neck_tilt_bracket() {
    difference() {
        union() {
            // 바닥
            translate([x_back - back_t, -in_t / 2 - cheek_t, 0]) cube([x_front - x_back + back_t, in_t + 2 * cheek_t, floor_t]);
            // 옆 볼 2개
            for (s = [-1, 1]) translate([x_back - back_t, s > 0 ? in_t / 2 : -in_t / 2 - cheek_t, 0])
                cube([sx + cheek_front - (x_back - back_t), cheek_t, top_z]);
            translate([sx + sts_panel_bot[0] - 0.8, in_t / 2 + cheek_t - 1, 0]) cube([cheek_front - sts_panel_bot[0] + 0.8, pad_t + 1, top_z]);
            // 서보 받침 선반 (볼 사이 다리. 앞쪽은 비워 혼 나사를 위에서 조임)
            if (neck_lift > shelf_t) translate([x_back - back_t, -in_t / 2 - cheek_t, z_sv - shelf_t])
                cube([sx + cheek_front - (x_back - back_t), in_t + 2 * cheek_t, shelf_t]);
            // 볼 앞 보강: 바닥 앞 끝에서 서보 아래까지 비스듬히
            if (neck_lift > 0) for (s = [-1, 1]) translate([0, s > 0 ? in_t / 2 + cheek_t : -in_t / 2, 0]) rotate([90, 0, 0]) linear_extrude(cheek_t)
                polygon([[sx + cheek_front - 1, 0], [x_front, 0], [x_front, floor_t], [sx + cheek_front, z_sv], [sx + cheek_front - 1, z_sv]]);
            // 뒷벽
            translate([x_back - back_t, -in_t / 2 - cheek_t, 0]) cube([back_t, in_t + 2 * cheek_t, top_z]);
            // 케이블 타이 날개
            translate([x_back - back_t - tab_len, -in_t / 2 - cheek_t, 0]) cube([tab_len, in_t + 2 * cheek_t, 3]);
        }
        // 좌우 서보 혼 나사 4개 + 머리 자리 + 가운데 나사 머리 자리
        for (i = [-1, 1], j = [-1, 1]) translate([i * sts_horn_sq / 2, j * sts_horn_sq / 2, 0]) {
            hole(sts_horn_screw_hole);
            translate([0, 0, floor_t - cb_depth]) cylinder(d = m3_head_d + 0.4, h = 10);
        }
        hole(sts_horn_center_d);
        // 끄덕임 서보 고정 M2 (옆 볼, 가로 구멍 → 눈물방울)
        for (h = sts_case_holes_top) if (h[0] < cheek_front) translate(face_pt(h, true)) rotate([90, 0, 0]) teardrop_hole(sts_case_screw_hole, 20);
        for (h = sts_case_holes_bot) if (h[0] < cheek_front) translate(face_pt(h, false)) rotate([90, 0, 0]) teardrop_hole(sts_case_screw_hole, 20);
        // 서보 판이 지나갈 자리
        translate([sx, 0, zc]) rotate([90, 0, 0]) sts_panel_relief(c);
        // 케이블 타이 구멍
        for (s = [-1, 1]) translate([x_back - back_t - tab_len / 2, s * 9, 0]) cube([3, 5, 20], center = true);
    }
}

neck_tilt_bracket();
// 끄덕임 서보: 몸체 x → x, 몸체 y → z, 출력축(몸체 +z) → -y
if (show_dummy) translate([sx, 0, zc]) rotate([90, 0, 0]) dummy_sts3215_full();
echo(str("04 목 끄덕임 브래킷: 혼 고정 M3 x ", horn_screw_len, "mm 4개, 서보 고정 M2 x ", case_screw_len, "mm 4개. 끄덕임 축 높이 = 브래킷 바닥 + ", zc, "mm"));
