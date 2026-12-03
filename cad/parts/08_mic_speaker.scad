// 08 마이크·스피커 거치대 (PLA): 08a 스피커 받침 1개 + 08b 마이크 받침 1개 + 08c 마이크 누름 고리 1개
//
// 08a 스피커 받침: 스피커가 층 틈(45mm)에 서서 들어가지 않아(몸체 높이 49.6) 2층 앞 끝 바깥에 앞을 보게 세운다.
//   앞판 창에 스피커 몸체를 뒤로 끼우고, 위아래 귀를 앞판 앞면에 M3x10 + 너트로. 양 옆벽이 뒤로 이어져 2층 윗면에 발로 고정 (M3 2개).
//   스피커 몸체 뒤 끝은 층 앞 끝(판 귀 포함)보다 spk_tab_clear 앞. 케이블은 아래로 나와 몸통 안쪽으로.
// 08b 마이크 받침: XVF3800 케이스(원형)를 맨 위층에 수평으로. 가장자리 턱에 얹고 아래는 비움 (마이크 구멍이 로고 면이라 어느 면이 위든 가리지 않게).
//   위에서는 08c 누름 고리가 케이스 가장자리를 누른다 (케이스 윗면은 바깥으로 드러남). 포트 쪽 벽은 터서 케이블이 나감.
//
// 08a 좌표: 스피커 앞면 가운데 = 원점, x 앞, y 왼쪽, z 위. 조립에서 2층 앞 끝 앞에
// 08b 좌표: 케이스 가운데 아래 = 원점 (판 윗면), z 위. 포트는 -x 쪽 (뒤)
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" = 출력 배치, "spk" = 08a 조립 자세, "mic" = 08b + 08c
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
foot_y   = 36;                        // 발 M3 긴 홈 |y| (와플 격자 y = 12의 배수, 가운데 큰 구멍 기준) [도면 근사]
wall_h   = 14;                        // 옆벽 높이 (2층 윗면 위)
in_y = sp_w / 2 + c;
pl_z = spk_ear_len / 2 + 2;

// 조립 모델용 상자 2개: 앞쪽(앞판·보강, 층 앞 끝 바깥), 발(층 위)
function spk_bracket_boxes() = [
    [[-sp_d, -in_y - wall_t, -pl_z], [x_pl1 + sp_d, 2 * (in_y + wall_t), 2 * pl_z]],
    [[x_edge - foot_len, -(foot_y + 6), z_l2], [foot_len, 2 * (foot_y + 6), wall_h]]];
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
        }
        // 스피커 몸체 창
        translate([x_pl0 - 1, -in_y, -sp_h / 2 - c]) cube([plate_t + 2, 2 * in_y, sp_h + 2 * c]);
        // 귀 M3 (앞판 관통)
        for (s = [-1, 1]) translate([x_pl0 + plate_t / 2, 0, s * spk_ear_pitch / 2]) rotate([0, 90, 0]) hole(m3_hole, plate_t + 2);
        // 발 M3 긴 홈 (x 방향, 와플 격자 x 위상 모름)
        for (s = [-1, 1]) translate([x_edge - foot_len + 6 + 9, s * foot_y, z_l2]) td_slot_x(m3_hole, 10);
    }
}

// ---------- 08b 마이크 받침 ----------
mic_r_in  = xvf_case_d / 2 + c;
mic_wall  = 2.4;
mic_gap   = 5;        // 케이스 아래 빈 공간 (마이크 구멍이 아래를 봐도 막히지 않게)
mic_ledge = 3;        // 케이스 가장자리를 받치는 턱 폭
mic_wall_up = 6;      // 턱 위 벽 높이 (케이스 10 중 6을 감쌈)
mic_port_ang = 80;    // 포트 쪽 벽 트임 각도 (가운데 = -x)
mic_tab_pts = [[42, 48], [42, -48], [-42, 48], [-42, -48]];   // 판 고정 M3 (마이크 가운데 기준) — 와플 격자 y 12의 배수

function mic_holder_h() = mic_gap + mic_wall_up;
function mic_case_z0() = mic_gap;   // 케이스 아랫면 높이 (판 윗면 위)
function mic_holder_r() = mic_r_in + mic_wall;

module mic_holder() {
    difference() {
        union() {
            // 바깥 벽
            cylinder(r = mic_r_in + mic_wall, h = mic_gap + mic_wall_up, $fn = 120);
            // 판 고정 날개 4개
            for (p = mic_tab_pts) hull() {
                translate([p[0], p[1], 0]) cylinder(r = 5, h = 3);
                translate(p * (mic_r_in - 4) / norm(p)) cylinder(r = 6, h = 3);
            }
        }
        // 턱 위 케이스 자리
        translate([0, 0, mic_gap]) cylinder(r = mic_r_in, h = 50, $fn = 120);
        // 턱 안쪽 (아래로 비스듬히, 받침 없이 출력)
        translate([0, 0, -0.01]) cylinder(r1 = mic_r_in, r2 = mic_r_in - mic_ledge, h = mic_gap + 0.02, $fn = 120);
        // 포트 쪽 벽 트임 (턱 위만)
        translate([0, 0, mic_gap]) rotate([0, 0, 180 - mic_port_ang / 2]) rotate_extrude(angle = mic_port_ang, $fn = 120) translate([mic_r_in - 1, 0]) square([mic_wall + 2, 50]);
        // 판 고정 M3 (x 방향 긴 홈)
        for (p = mic_tab_pts) translate([p[0], p[1], 0]) slot(m3_hole, 6);
    }
}

// ---------- 08c 마이크 누름 고리 ----------
// 08b에 얹은 케이스를 위에서 누른다 (윗면 외피 없이). 케이스 윗면 가장자리 ret_lip만 덮고 가운데는 비움.
// 치마가 08b 벽 위에 얹혀 높이가 정해지고, 다리 4개가 08b 날개 위로 내려와 같은 M3 볼트로 함께 조인다 (M3x20).
ret_t    = 2;                  // 윗판 두께
ret_lip  = 2.5;                // 케이스 위를 덮는 폭 (마이크 구멍 위치 [실측], 가장자리에 있으면 줄임)
case_top = mic_gap + xvf_case_h;            // 케이스 윗면 (판 윗면 위)
ret_r_out = mic_r_in + mic_wall;
function mic_retainer_top() = case_top + 0.2 + ret_t;   // 고리 윗면 높이 (판 윗면 위)

module mic_retainer() {
    zw = mic_gap + mic_wall_up;             // 08b 벽 윗면
    difference() {
        union() {
            // 윗판 고리 + 치마 (08b 벽 위 → 케이스 윗면 위)
            translate([0, 0, zw]) difference() {
                cylinder(r = ret_r_out, h = case_top + 0.2 + ret_t - zw, $fn = 120);
                translate([0, 0, -1]) cylinder(r = mic_r_in, h = case_top + 0.2 - zw + 1, $fn = 120);
                translate([0, 0, -1]) cylinder(r = xvf_case_d / 2 - ret_lip, h = 50, $fn = 120);
            }
            // 다리: 고리 → 08b 날개 위 (날개 윗면 z 3)
            for (p = mic_tab_pts) hull() {
                translate([p[0], p[1], 3]) cylinder(r = 5, h = 3);
                translate(concat(p * (ret_r_out - 3) / norm(p), [3])) cylinder(r = 4, h = case_top + 0.2 + ret_t - 3);
            }
        }
        // 케이스·08b 벽 자리 (다리 안쪽)
        translate([0, 0, -1]) cylinder(r = ret_r_out + 0.3, h = mic_gap + mic_wall_up + 1, $fn = 120);
        translate([0, 0, mic_gap]) cylinder(r = mic_r_in, h = case_top + 0.2 - mic_gap, $fn = 120);
        // 포트 쪽 트임 (08b와 같은 각도)
        translate([0, 0, mic_gap]) rotate([0, 0, 180 - mic_port_ang / 2]) rotate_extrude(angle = mic_port_ang, $fn = 120) translate([mic_r_in - 1, 0]) square([mic_wall + 2, 50]);
        // 날개 M3 (08b와 같은 긴 홈)
        for (p = mic_tab_pts) translate([p[0], p[1], 0]) slot(m3_hole, 6);
    }
}

module mic_speaker_print() {
    // 08a: 앞판 앞면이 바닥 (x → -z)
    translate([0, 0, x_pl1]) rotate([0, 90, 0]) spk_bracket();
    // 08b
    translate([140, 0, 0]) mic_holder();
    // 08c: 윗판이 바닥 (뒤집어서)
    translate([140, 130, mic_retainer_top()]) rotate([180, 0, 0]) mic_retainer();
}

if (part == "print") mic_speaker_print();
else if (part == "spk") spk_bracket();
else { mic_holder(); color("khaki") mic_retainer(); }
if (show_dummy && part == "spk") {
    color("black", 0.7) translate([-sp_d, -sp_w / 2, -sp_h / 2]) cube([sp_d, sp_w, sp_h]);
    color("black", 0.7) for (s = [-1, 1]) translate([spk_ear_x[0], -4, s > 0 ? sp_h / 2 : -spk_ear_len / 2]) cube([spk_ear_x[1] - spk_ear_x[0], 8, (spk_ear_len - sp_h) / 2]);
}
if (show_dummy && part == "mic") color("dimgray", 0.7) translate([0, 0, mic_gap]) cylinder(d = xvf_case_d, h = xvf_case_h);
echo(str("08a 스피커 받침: 귀 M3x10 + 너트 2개, 발 M3x16 + 너트 2개 / 08b 마이크 받침: 지름 ", 2 * (mic_r_in + mic_wall), ", 높이 ", mic_gap + mic_wall_up, "mm / 08c 누름 고리와 함께 M3x20 + 너트 4개"));
