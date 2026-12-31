// 출력물 없이 다는 부품의 자리 (12/29: 출력 부품을 줄이면서 08a, 13, 14, 17, 18, 11b, 21b를 없앰)
//   스피커: 10 앞면 커버 안쪽 기둥에 M3x8 2개.          MPR121: 커버 안쪽에 양면 벨크로.
//   배터리·WAGO·퓨즈·허브: 12/31부터 와플 파이 안쪽 칸에 벨크로·케이블 타이로 묶음 (판의 기존 구멍을 씀, 출력물 없음).
//   마이크: 산 XVF3800 케이스 바닥에 구멍을 뚫어 M3x20 4개 (18_mic_drill.scad = 1:1 구멍 본).
// use로 불러 쓴다. 치수는 params.scad
include <../params.scad>
c = fit_clear;

// ---------- 스피커·MPR121 (원점: 층 앞 끝) ----------
spk_tab_clear = 6;                                          // 층 앞 끝(판 몸체) → 스피커 뒤 끝. 판 귀 4.75 + 여유
function spk_front_from_edge() = speaker_size[2] + spk_tab_clear;   // 층 앞 끝 → 스피커 앞면
function spk_cz_above_l1() = layer_gaps[1] / 2;             // 스피커 가운데 높이 = 1·2층 틈 가운데 (1층 윗면 기준)
mpr_velcro = 5;                                             // 벨크로 한 쌍 두께
mpr_z = 45;                                                 // 보드 가운데 높이 (1층 윗면 기준)
mpr_y = 30;                                                 // 보드 안쪽 끝 |y|. 스피커(반폭 22.3) 왼쪽 옆, 커버 나사 기둥 사이
function mpr_box(x_ci) = [[x_ci - mpr_velcro - mpr121_size[2], mpr_y, mpr_z - mpr121_size[1] / 2], [mpr121_size[2], mpr121_size[0], mpr121_size[1]]];

// ---------- 마이크 케이스 (원점: 케이스 가운데 · 맨 위층 윗면, x 앞, y 왼쪽) ----------
// 맨 위층 큰 구멍 [-21, ±42], [-49, ±6] 자리 (케이스 가운데는 층 가운데에서 22.2 뒤)
function mic_mount_pts() = [[1.2, 42], [1.2, -42], [-26.8, 6], [-26.8, -6]];
function mic_jst_asm() = [-xvf_jst[1], -xvf_jst[0]];        // 스피커 선 구멍
function mic_case_r() = xvf_case_d / 2;
function mic_case_z0() = xvf_mount_h;
function mic_case_top() = xvf_mount_h + xvf_case_h;
module mic_case_simple() {
    color("dimgray") translate([0, 0, xvf_mount_h]) cylinder(d = xvf_case_d, h = xvf_case_h, $fn = 90);
    color("silver") for (p = mic_mount_pts()) translate([p[0], p[1], 0]) cylinder(d = 6.4, h = xvf_mount_h, $fn = 6);   // M3 너트 2 + 와셔 2
}
