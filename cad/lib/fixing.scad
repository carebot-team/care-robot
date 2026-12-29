// 출력물 없이 다는 부품의 자리 (12/29: 출력 부품을 줄이면서 08a, 13, 14, 17, 18, 11b, 21b를 없앰)
//   스피커: 10 앞면 커버 안쪽 기둥에 M3x8 2개.          MPR121: 커버 안쪽에 양면 벨크로.
//   배터리: 층 판을 통째로 감는 벨크로 끈 2개 + 미끄럼 방지 패드.  WAGO·퓨즈: 층 판의 기존 구멍을 지나는 케이블 타이.
//   마이크: 산 XVF3800 케이스 바닥에 구멍을 뚫어 M3x20 4개 (18_mic_drill.scad = 1:1 구멍 본).
// use로 불러 쓴다. 치수는 params.scad
include <../params.scad>
c = fit_clear;

// ---------- 스피커·MPR121 (원점: 층 앞 끝) ----------
spk_tab_clear = 6;                                          // 층 앞 끝(판 몸체) → 스피커 뒤 끝. 판 귀 4.75 + 여유
function spk_front_from_edge() = speaker_size[2] + spk_tab_clear;   // 층 앞 끝 → 스피커 앞면
function spk_cz_above_l2() = layer_gaps[2] / 2;             // 스피커 가운데 높이 = 2·3층 틈 가운데 (2층 윗면 기준)
mpr_velcro = 5;                                             // 벨크로 한 쌍 두께
mpr_z = 20;                                                 // 보드 가운데 높이 (1층 윗면 기준). 스피커 귀 아래
function mpr_box(x_ci) = [[x_ci - mpr_velcro - mpr121_size[2], -mpr121_size[0] / 2, mpr_z - mpr121_size[1] / 2], [mpr121_size[2], mpr121_size[0], mpr121_size[1]]];

// ---------- 배터리 끈 (원점: 층 가운데 · 1층 윗면) ----------
strap_w = 12;  strap_t = 2;                                 // 끈 폭, 겹친 두께
strap_x = [-36, 36];                                        // 층 가운데에서 앞뒤 (판 귀 24와 잘린 모서리 사이). 뒤 MT-65, 앞 LB-012
strap_hw = layer_w / 2;                                     // 판 옆 끝
function strap_h() = [mt65_size[2], lb012_size[2]];
// 겹침 검사용 상자: 판 밑, 양 옆, 배터리 위
function strap_boxes() = [for (i = [0, 1]) let(x = strap_x[i] - strap_w / 2, h = strap_h()[i]) each [
    [[x, -strap_hw, -layer_t - strap_t], [strap_w, 2 * strap_hw, strap_t]],
    [[x, (i == 0 ? -mt65_size[1] : -lb012_size[0]) / 2, h], [strap_w, i == 0 ? mt65_size[1] : lb012_size[0], strap_t]]]];
module battery_straps() {
    for (i = [0, 1]) let(h = strap_h()[i], w = (i == 0 ? mt65_size[1] : lb012_size[0]) / 2)
        translate([strap_x[i] - strap_w / 2, 0, 0]) rotate([90, 0, 90]) linear_extrude(strap_w) difference() {
            offset(delta = strap_t) hull() { translate([-strap_hw, -layer_t]) square([2 * strap_hw, layer_t]); translate([-w, 0]) square([2 * w, h]); }
            hull() { translate([-strap_hw, -layer_t]) square([2 * strap_hw, layer_t]); translate([-w, 0]) square([2 * w, h]); }
        }
}
function strap_len(i) = let(h = strap_h()[i], w = (i == 0 ? mt65_size[1] : lb012_size[0]) / 2) 2 * strap_hw + 2 * layer_t + 2 * w + 2 * norm([strap_hw - w, h]);

// ---------- WAGO·퓨즈 (원점: 층 앞 끝 · 1층 윗면) ----------
wago = [18.8, 8.4, 18.6];                                   // WAGO 221-413 [폭(입구 줄), 높이(레버 면까지), 길이(입구 방향)] [데이터시트]
fuse = [40, 15, 12];                                        // 인라인 퓨즈 홀더 몸체 [길이, 폭, 높이] [가정]
pw_x0 = -15.5;                                              // 뒷면 (LB-012 앞면 −18)
tie_hole = [-9, 30];                                        // 타이가 지나는 기존 큰 구멍 [층 가운데 55, 좌우 ±30]
function wago_box() = [[pw_x0, -wago[2] - 0.5, 0], [wago[1], 2 * wago[2] + 1, wago[0]]];      // 2개를 세워 나란히
function fuse_box() = [[pw_x0, -fuse[0] / 2, wago[0]], [fuse[1], fuse[0], fuse[2]]];          // WAGO 위
function power_tie_pts() = [for (s = [-1, 1]) [layer_l / 2 + tie_hole[0], s * tie_hole[1]]];  // 층 가운데 기준
module power_tie() {   // 4.8 이하 타이. 구멍 하나 → 위로 → 구멍 하나, 판 아래로 돌아옴
    t = 1.2;  w = 3.6;  h = wago[0] + fuse[2];
    translate([tie_hole[0] - w / 2, 0, 0]) rotate([90, 0, 90]) linear_extrude(w) difference() {
        offset(delta = t) tie_shape(h);
        tie_shape(h);
    }
}
module tie_shape(h) { hull() { translate([-tie_hole[1], -layer_t]) square([2 * tie_hole[1], layer_t]); translate([-fuse[0] / 2, 0]) square([fuse[0], h]); } }

// ---------- 마이크 케이스 (원점: 케이스 가운데 · 4층 윗면, x 앞, y 왼쪽) ----------
// 4층 큰 구멍 [-21, ±42], [-49, ±6] 자리 (케이스 가운데는 층 가운데에서 22.2 뒤)
function mic_mount_pts() = [[1.2, 42], [1.2, -42], [-26.8, 6], [-26.8, -6]];
function mic_jst_asm() = [-xvf_jst[1], -xvf_jst[0]];        // 스피커 선 구멍
function mic_case_r() = xvf_case_d / 2;
function mic_case_z0() = xvf_mount_h;
function mic_case_top() = xvf_mount_h + xvf_case_h;
module mic_case_simple() {
    color("dimgray") translate([0, 0, xvf_mount_h]) cylinder(d = xvf_case_d, h = xvf_case_h, $fn = 90);
    color("silver") for (p = mic_mount_pts()) translate([p[0], p[1], 0]) cylinder(d = 6.4, h = xvf_mount_h, $fn = 6);   // M3 너트 2 + 와셔 2
}

assert(layer_gaps[1] - mt65_size[2] >= strap_t + 1, "MT-65 위에 끈 지날 틈이 없습니다");
assert(wago[0] + fuse[2] + 2 < layer_gaps[1], "퓨즈 홀더가 2층 판에 닿습니다");
