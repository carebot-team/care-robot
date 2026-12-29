// 08 스피커 받침 (PLA): 08a 1개
// (12/07) 08b 마이크 받침·08c 누름 고리는 없앰: 실제 XVF3800 케이스가 Ø108 x 17이고 스피커 JST 선 구멍이 없어서,
//   케이스 아랫판을 다시 출력해 4층에 바로 고정한다 (18_mic_case.scad).
//
// 08a 스피커 받침: 스피커가 층 틈(45mm)에 서서 들어가지 않아(몸체 높이 49.6) 2층 앞 끝 바깥에 앞을 보게 세운다.
//   앞판 창에 스피커 몸체를 뒤로 끼우고, 위아래 귀를 앞판 앞면에 M3x10 + 너트로. 양 옆벽이 뒤로 이어져 2층 윗면에 발로 고정 (M3 2개).
//   스피커 몸체 뒤 끝은 층 앞 끝(판 귀 포함)보다 spk_tab_clear 앞. 케이블은 아래로 나와 몸통 안쪽으로.
//
// 08a 좌표: 스피커 앞면 가운데 = 원점, x 앞, y 왼쪽, z 위. 조립에서 2층 앞 끝 앞에
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" = 출력 배치, "spk" = 08a 조립 자세
show_dummy = false;

c = fit_clear;

// ---------- 08a 스피커 받침 ----------
spk_tab_clear = 6;     // 층 앞 끝(판 몸체) → 스피커 뒤 끝. 판 귀 4.75 + 여유
spk_cz_rel    = layer_gaps[2] / 2;   // 스피커 가운데 높이 = 2층 윗면 위 (2·3층 틈 가운데)
sp_w = speaker_size[0];  sp_h = speaker_size[1];  sp_d = speaker_size[2];
plate_t = 3;
wall_t  = 3;
x_pl1 = spk_ear_x[0];                 // 받침 앞판 앞면 = 귀 뒷면
x_pl0 = x_pl1 - plate_t;
x_edge = -sp_d - spk_tab_clear;       // 층 앞 끝 (판 몸체)
z_l2   = -spk_cz_rel;                 // 2층 윗면
foot_len = 24;                        // 층 위로 들어가는 발 길이
foot_y   = 36;                        // 발 M3 긴 홈 |y| (2층 큰 구멍 [55, ±36]) [사진]
wall_h   = 14;                        // 옆벽 높이 (2층 윗면 위)
in_y = sp_w / 2 + c;
pl_z = spk_ear_len / 2 + 2;

// 조립 모델용 상자 4개: 앞쪽(앞판·보강, 층 앞 끝 바깥), 좌우 발(층 위), 가로대
function spk_bracket_boxes() = [
    [[-sp_d, -in_y - wall_t, -pl_z], [x_pl1 + sp_d, 2 * (in_y + wall_t), 2 * pl_z]],
    for (s = [-1, 1]) [[x_edge - foot_len, s > 0 ? in_y : -foot_y - 6, z_l2], [foot_len, foot_y + 6 - in_y, wall_h]],   // 옆벽 + 발
    [[x_edge + mpr_pad_x - 5, -in_y, z_l2], [mpr_pad[0], 2 * in_y, mpr_pad[2]]]];                                       // 가로대 (14 자리)
function spk_front_from_edge() = sp_d + spk_tab_clear;   // 층 앞 끝 → 스피커 앞면
function spk_cz_above_l2() = spk_cz_rel;

// z 방향 긴 홈(x로 len), 출력 위(-x 쪽)를 눈물방울로
module td_slot_x(d, len, t = 20) { hull() for (s = [-1, 1]) translate([s * len / 2, 0, 0]) rotate([0, 0, 90]) teardrop_hole(d, t); }

module spk_bracket() {
    difference() {
        union() {
            // 앞판
            translate([x_pl0, -in_y - wall_t, -pl_z]) cube([plate_t, 2 * (in_y + wall_t), 2 * pl_z]);
            // 양 옆벽: 앞판 → 층 위 발 끝
            for (s = [-1, 1]) translate([x_edge - foot_len, s > 0 ? in_y : -in_y - wall_t, z_l2]) cube([x_pl1 - (x_edge - foot_len), wall_t, wall_h]);
            // 옆벽 아래 → 앞판 사이 보강 (앞판 아래쪽까지). 판 귀(층 앞 끝 ~ +4.75)에 닿지 않게 스피커 뒤 끝부터
            for (s = [-1, 1]) translate([-sp_d, s > 0 ? in_y : -in_y - wall_t, -pl_z]) cube([x_pl1 + sp_d, wall_t, z_l2 + wall_h + pl_z]);
            // 발 (층 윗면)
            for (s = [-1, 1]) translate([x_edge - foot_len, s > 0 ? in_y : -foot_y - 6, z_l2]) cube([foot_len - 2, foot_y + 6 - in_y, 3]);
            // 발 뒤 끝을 잇는 가로대 (두 발이 따로 놀지 않게)
            translate([x_edge - foot_len, -foot_y - 6, z_l2]) cube([6, 2 * (foot_y + 6), 3]);
            // 14 MPR121 받침을 나중에 다는 자리 (12/29): 옆벽 사이 가로대를 두껍게. 출력 때 옆벽 사이를 평평하게 건너가 받침이 필요 없음
            translate([x_edge + mpr_pad_x - 5, -in_y - 1, z_l2]) cube([mpr_pad[0], 2 * in_y + 2, mpr_pad[2]]);
        }
        // 스피커 몸체 창
        translate([x_pl0 - 1, -in_y, -sp_h / 2 - c]) cube([plate_t + 2, 2 * in_y, sp_h + 2 * c]);
        // 귀 M3 (앞판 관통)
        for (s = [-1, 1]) translate([x_pl0 + plate_t / 2, 0, s * spk_ear_pitch / 2]) rotate([0, 90, 0]) hole(m3_hole, plate_t + 2);
        // 14 자리: 위에서 M3, 너트는 밑면 칸 (조립 전에 넣어 둠). 출력 때 가로라 구멍은 눈물방울
        for (y = mpr_pad_ys) translate([x_edge + mpr_pad_x, y, z_l2]) {
            rotate([0, 0, 90]) teardrop_hole(m3_hole, 20);
            translate([0, 0, -1]) rotate([0, 0, 30]) cylinder(d = (m3_nut_af + c) / cos(30), h = m3_nut_h + 0.4 + 1, $fn = 6);
        }
        // 발 M3 긴 홈 (x 방향 2mm, 오차용)
        for (s = [-1, 1]) translate([x_edge - foot_len + 6 + 9, s * foot_y, z_l2]) td_slot_x(m3_hole, 2);
    }
}

module mic_speaker_print() {
    // 08a: 앞판 앞면이 바닥 (x → -z)
    translate([0, 0, x_pl1]) rotate([0, 90, 0]) spk_bracket();
}

if (part == "print") mic_speaker_print();
else spk_bracket();
if (show_dummy) {
    color("black", 0.7) translate([-sp_d, -sp_w / 2, -sp_h / 2]) cube([sp_d, sp_w, sp_h]);
    color("black", 0.7) for (s = [-1, 1]) translate([spk_ear_x[0], -4, s > 0 ? sp_h / 2 : -spk_ear_len / 2]) cube([spk_ear_x[1] - spk_ear_x[0], 8, (spk_ear_len - sp_h) / 2]);
}
echo("08a 스피커 받침: 귀 M3x10 + 너트 2개, 발 M3x16 + 너트 2개, 14 자리에 M3 너트 2개를 미리 넣음");
