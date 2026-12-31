// 10 앞면 커버 (PLA) + 10b 고정 받침 4개 ("print" 배치에 함께, 한 판에 출력)
// 몸통 앞면 하나만 출력 (옆·뒤·머리 뒤는 포맥스/PP 시트). 앞으로 나온 스피커(층 앞 끝 + 28)까지 덮는 얕은 상자 모양.
// 안쪽 면에 동박 테이프를 붙여 MPR121 터치 전극으로 쓴다 (PLA 1.6mm 너머로 감지). 전극 자리는 스피커 그릴 위의 평평한 면과 아래 양옆. MPR121 보드는 스피커 왼쪽 옆에 벨크로로 붙인다.
// 스피커도 커버에 단다 (12/29, 08a 받침을 없앰): 안쪽 기둥 2개의 너트 홈에 M3 너트를 옆에서 밀어 넣고, 뒤에서 귀를 M3x8로 조인다. 커버를 떼면 스피커와 MPR121이 같이 나오니 선을 넉넉히 둔다.
// 떼어 낼 수 있게: 판에는 10b 받침 4개를 고정해 두고, 커버는 앞에서 M3x10 4개로 받침에 조인다.
//   10b 아래 2개: 1층 앞 끝 판 귀(|y| 24) 윗면. 위 2개: 3층 앞 끝 판 귀 아랫면 (같은 부품을 뒤집어 씀)
//   판 귀 기존 구멍에 M3x16 + 너트. 1층 왼쪽과 3층 오른쪽은 귀가 4.7 떨어져 있어 M3 너트 1개 + 와셔 4개(약 4.4)를 끼우고 M3x20. 판에는 구멍을 뚫지 않는다.
// 아래 끝은 라이다 윗면(tb_lidar_top) 위, 위 끝은 3층 윗면. 옆은 몸통 폭 ±70 (팔은 |y| 77 바깥).
// 좌표: x = 층 앞 끝(판 몸체)에서 앞으로, y 왼쪽, z = 로봇 높이 그대로 (base_link)
include <../params.scad>
use <../lib/common.scad>
use <../lib/fixing.scad>

part = "print";      // "print" = 커버 출력 배치, "anchor" = 10b 받침 출력 배치 4개, "asm" = 조립 자세
show_dummy = false;

c = fit_clear;
function l_bot(i) = i == 1 ? tb_top_z + layer_gaps[0] : l_bot(i - 1) + layer_t + layer_gaps[i - 1];
function l_top(i) = l_bot(i) + layer_t;

cov_t   = 1.6;                            // 판 두께 (0.4 노즐 4줄). 동박 터치가 이 두께 너머로 감지됨
cov_hw  = 70;                             // 폭 반
x_ci    = spk_front_from_edge() + 0.5;    // 앞판 안쪽 면: 스피커 앞면 + 0.5
x_co    = x_ci + cov_t;
x_rb    = 0;                              // 옆판 뒤 끝 = 층 앞 끝
z_bot   = l_bot(1) - 2.8;                 // 아랫면 (라이다 윗면 위)
z_top   = l_top(3);
top_x0  = plate_tab_out + 1.5;            // 윗판은 여기부터 앞으로 (3층 판 귀 위 볼트 머리를 비킴)
spk_z   = l_top(1) + spk_cz_above_l1();   // 스피커 가운데 높이
grille_d = 3;  grille_p = 5;

// 10b 받침
a_tab_y = max(plate_tab_ys);              // 쓰는 판 귀 |y|
a_scr_dy = 7;                             // 커버 나사는 판 귀 볼트보다 바깥으로 7 (두 너트 자리 사이 1mm)
a_x0 = -4;  a_x1 = plate_tab_out + 1;     // 받침 앞뒤 (앞면 = 판 귀 끝 + 1, 뒤는 01(-5)을 비킴)
a_y0 = a_tab_y - 5;  a_y1 = a_tab_y + a_scr_dy + 5;
a_h  = 12;
scr_y  = a_tab_y + a_scr_dy;              // 커버 나사 |y|
scr_zs = [l_top(1) + a_h / 2, l_bot(3) - a_h / 2];   // 커버 나사 높이 (아래, 위)
boss_r = 4.5;  boss_floor = 3;
// 스피커 기둥: 앞판 → 귀 앞면. 안에 M3 너트 홈 (옆 −y 쪽에서 밀어 넣음)
sb_x1 = x_ci;  sb_x0 = spk_front_from_edge() + spk_ear_x[1];   // 기둥 앞뒤
sb_w = 10;                                // 기둥 폭
sb_in = 3.6;  sb_out = 5;                 // 기둥 높이: 나사에서 스피커 몸체 쪽, 바깥쪽 (몸체 끝까지 3.95)
sb_nut_t = m3_nut_h + 0.3;                // 너트 홈 두께
sb_nut_x = min(x_ci - sb_nut_t, sb_x0 + 1.6);   // 너트 홈 뒤 면: 귀에서 1.6 벽 (M3x8이 닿게)
sb_blind = 0.6;                           // 나사 끝이 앞판 안으로 들어가는 깊이 (겉면 1.0 남음)
function cover_inner_x() = x_ci;

// 조립 모델용 상자 (평평한 판만 근사): [최소 모서리, 크기, 무게 비율]
function cover_boxes() = [
    [[x_ci, -cov_hw, z_bot], [cov_t, 2 * cov_hw, z_top - z_bot], 0.55],                         // 앞판
    [[x_rb, cov_hw - cov_t, z_bot], [x_ci - x_rb, cov_t, z_top - z_bot], 0.15],                // 옆 L
    [[x_rb, -cov_hw, z_bot], [x_ci - x_rb, cov_t, z_top - z_bot], 0.15],                       // 옆 R
    [[x_rb, -cov_hw, z_bot], [x_ci - x_rb, 2 * cov_hw, cov_t], 0.07],                          // 아랫판
    [[top_x0, -cov_hw, z_top - cov_t], [x_ci - top_x0, 2 * cov_hw, cov_t], 0.08]];             // 윗판
function cover_anchor_boxes() = [for (z = [l_top(1), l_bot(3) - a_h], s = [-1, 1])
    [[a_x0, s > 0 ? a_y0 : -a_y1, z], [a_x1 - a_x0, a_y1 - a_y0, a_h]]];
function cover_boss_boxes() = [for (z = scr_zs, s = [-1, 1]) [[a_x1 + 0.3, s * scr_y - boss_r, z - boss_r], [x_ci - a_x1 - 0.3, 2 * boss_r, 2 * boss_r]]];
function cover_front_x() = x_co;
function cover_top() = [top_x0, x_co, z_top, cov_hw];   // 윗판 [x0, x1, 윗면 z, |y|] (끄덕임 검사용)

// 둥근 모양: 뒤 10mm는 몸통 시트와 겹치게 그대로 두고, 앞으로 갈수록 옆·위·아래와 네 모서리가 둥글어진다.
// 앞 가장자리 호는 45°에서 시작해서 앞면을 바닥에 놓고 받침 없이 출력
soft_r = 29;  soft_c = 30;
module soft_box(x0, x1, hw, z0, z1, r, cr) {
    dx = r * cos(45);
    hull() for (i = [-1 : 12]) let(a = 90 - 45 * max(i, 0) / 12, d = r * (1 - sin(a)), u = cos(a) / cos(45), q = 3 + (cr - 3) * (1 - pow(1 - u, 2)))
        translate([(i < 0 ? x0 : x1 - dx + dx * u) - (i < 0 ? 0 : 0.01), 0, 0]) rotate([90, 0, 90]) linear_extrude(0.01)
            for (sy = [-1, 1], z = [z0 + d + q, z1 - d - q]) translate([sy * (hw - d - q), z]) circle(r = q);
}
module cover_solid(outer) {
    if (outer) soft_box(x_rb, x_co, cov_hw, z_bot, z_top, soft_r, soft_c);
    else soft_box(x_rb - 1, x_ci, cov_hw - cov_t, z_bot + cov_t, z_top - cov_t, soft_r - cov_t, soft_c - cov_t);
}
// 그릴 구멍을 뚫는 자리: 하트
function grille_in(p) = let(x = abs(p[0]) / 21, y = (p[1] + 3) / 21) pow(x * x + y * y - 0.8, 3) - x * x * y * y * y <= 0;

module front_cover() {
    difference() {
        union() {
            difference() {
                cover_solid(true);
                cover_solid(false);
                // 윗판은 top_x0부터 (뒤쪽은 열림)
                translate([x_rb - 1, -(cov_hw - cov_t), z_top - cov_t - 1]) cube([top_x0 + 1 - x_rb, 2 * (cov_hw - cov_t), cov_t + 2]);
            }
            // 나사 기둥 4개 (앞판 → 10b 받침 앞면 + 0.3)
            for (z = scr_zs, s = [-1, 1]) translate([a_x1 + 0.3, s * scr_y, z]) rotate([0, 90, 0]) cylinder(r = boss_r, h = x_ci - a_x1 - 0.3 + 0.5);
            // 스피커 기둥 2개
            for (s = [-1, 1]) translate([sb_x0, -sb_w / 2, spk_z + s * spk_ear_pitch / 2 - (s > 0 ? sb_in : sb_out)]) cube([sb_x1 - sb_x0 + 0.5, sb_w, sb_in + sb_out]);
        }
        // 스피커 나사 구멍 + 너트 홈
        for (s = [-1, 1]) translate([0, 0, spk_z + s * spk_ear_pitch / 2]) {
            translate([sb_x0 - 1, 0, 0]) rotate([0, 90, 0]) cylinder(d = m3_hole, h = x_ci + sb_blind - sb_x0 + 1, $fn = 24);
            translate([sb_nut_x, 0, 0]) rotate([0, 90, 0]) rotate([0, 0, 90]) cylinder(d = (m3_nut_af + c) / cos(30), h = sb_nut_t, $fn = 6);
            translate([sb_nut_x, -sb_w, -(m3_nut_af + c) / 2]) cube([sb_nut_t, sb_w, m3_nut_af + c]);
        }
        // 나사 구멍 + 앞에서 들어가는 머리 구멍 (기둥 바닥 boss_floor만 남김)
        for (z = scr_zs, s = [-1, 1]) translate([0, s * scr_y, z]) rotate([0, 90, 0]) {
            translate([0, 0, a_x1 - 1]) cylinder(d = m3_hole, h = 10);
            translate([0, 0, a_x1 + 0.3 + boss_floor]) cylinder(d = m3_head_d + 0.5, h = 50);
        }
        // 스피커 그릴 (육각 배열 구멍)
        for (i = [-6 : 6], j = [-6 : 6]) let(p = [i * grille_p + (j % 2) * grille_p / 2, j * grille_p * sqrt(3) / 2])
            if (grille_in(p)) translate([x_ci - 1, p[0], spk_z + p[1]]) rotate([0, 90, 0]) cylinder(d = grille_d, h = cov_t + 2, $fn = 16);
    }
}

// 10b 받침 하나 (L 아래 자세: 1층 판 귀 윗면에 얹힘, z 0 = 판 귀 윗면). R은 거울, 위쪽은 이것을 x축으로 180° 돌린 것
module cover_anchor() {
    difference() {
        translate([a_x0, a_y0, 0]) cube([a_x1 - a_x0, a_y1 - a_y0, a_h]);
        // 판 귀 볼트 (세로, x 긴 홈) + 윗면 너트 자리
        translate([plate_tab_hole_x, a_tab_y, 0]) {
            slot(m3_hole, plate_tab_slot);
            translate([0, 0, a_h - m3_nut_h - 0.2]) hull() for (dx = [-1, 1] * plate_tab_slot / 2) translate([dx, 0, 0]) cylinder(d = (m3_nut_af + c) / cos(30), h = 10, $fn = 6);
        }
        // 커버 나사 (가로, x) + 위에서 넣는 너트 홈
        translate([0, scr_y, a_h / 2]) {
            rotate([0, 90, 0]) rotate([0, 0, 90]) teardrop_hole(m3_hole, 30);
            translate([0, -(m3_nut_af + c) / 2, -(m3_nut_af + c) / 2]) cube([m3_nut_h + c, m3_nut_af + c, a_h]);
        }
    }
}

module cover_anchors_assembled() {
    for (s = [-1, 1]) mirror([0, s > 0 ? 0 : 1, 0]) {
        translate([0, 0, l_top(1)]) cover_anchor();
        translate([0, 0, l_bot(3)]) mirror([0, 0, 1]) cover_anchor();
    }
}

assert(sb_nut_x - sb_x0 >= 0.8, "10 스피커 기둥의 너트 턱이 너무 얇습니다");
assert(x_ci > spk_front_from_edge(), "10 커버가 스피커 앞면에 닿습니다");
assert(a_y0 > a_tab_y - 6 && scr_y - (m3_nut_af + c) / 2 > a_tab_y + (m3_nut_af + c) / 2 + 0.8, "10b 너트 홈이 판 귀 볼트에 닿습니다");
assert(z_bot > tb_lidar_top + 3, "10 커버가 라이다 높이까지 내려옵니다");

module anchors_print() { for (i = [0 : 3]) translate([0, (i - 1.5) * 26, 0]) mirror([0, i % 2, 0]) translate([0, -a_y0 - (a_y1 - a_y0) / 2, 0]) cover_anchor(); }
if (part == "print") {
    translate([0, 0, x_co]) rotate([0, 90, 0]) translate([0, 0, -(z_bot + z_top) / 2]) front_cover();   // 앞면이 바닥
    translate([0, cov_hw + 6, 0]) rotate([0, 0, 90]) anchors_print();   // 10b 4개를 짧은 쪽 옆에 (A1 mini 180mm 판 안)
}
else if (part == "anchor") anchors_print();
else { front_cover(); color("khaki") cover_anchors_assembled(); }
if (show_dummy && part == "asm") color("black", 0.6)
    translate([spk_front_from_edge() - speaker_size[2], -speaker_size[0] / 2, spk_z - speaker_size[1] / 2]) cube([speaker_size[2], speaker_size[0], speaker_size[1]]);
echo(str("10 앞면 커버: ", 2 * cov_hw, " x ", z_top - z_bot, " x ", x_co - x_rb, "mm (앞면 바닥 출력), 커버 나사 M3x10 4개 / 10b 받침 4개 (L 2, R 2): 판 귀에 M3x16 2개·M3x20 2개(너트 1 + 와셔 4 자리) + 너트, 스피커 M3x8 2개 + 너트"));
