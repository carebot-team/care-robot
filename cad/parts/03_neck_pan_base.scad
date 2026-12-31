// 03 목 좌우 받침 (PLA)
// 맨 위층 와플 플레이트에 M3 볼트 2개로 고정하고, 목 좌우(pan) 서보를 출력축이 위로 오게 세워 받친다.
// 서보는 아랫면 케이스 구멍 4개에 동봉 M2 나사를 받침 아래에서 넣어 고정한다 (로봇에 올리기 전에 조립).
// 서보 아랫면의 커넥터·보조축 자리는 뚫어 두고, 케이블은 받침 아래 빈 공간을 지나 뒤쪽 창으로 뺀다.
// 좌표: 출력축 = 원점, 받침 바닥 z=0, 서보 길이 방향 = x (조립 때 좌우 방향으로 돌려 놓음).
include <../params.scad>
use <../lib/common.scad>
use <../lib/dummies.scad>

show_dummy = false;

base_t    = 4;     // 바닥판 두께
gap_under = 13;    // 데크 아래 케이블 공간. 데크 3 + 13 = 서보 아랫면에서 16: 플러그를 꽂고 넉넉히 꺾은 높이 [실측 12/31] (전에는 8)
deck_t    = 3;     // 서보가 앉는 데크 두께. M2 나사 길이 = deck_t + 3 → M2x6
lip_h     = 8;     // 데크 위로 서보를 감싸는 벽 높이
bolts     = [[-42, 0], [30, -6]];  // 와플 플레이트 M3 볼트 [x = 로봇 좌우, y = 로봇 뒤쪽]. 3층 큰 구멍 [49, -42], [55, 30]
end_len   = 6;     // 볼트 구멍 바깥 여유

c  = fit_clear;
z_s = base_t + gap_under + deck_t;          // 서보 아랫면 높이
sx = -sts_shaft_x;                          // 서보 몸체 가운데 x
in_x0 = sx - sts_l / 2 - c;  in_x1 = sx + sts_l / 2 + c;
in_w  = sts_w + 2 * c;
out_w = in_w + 2 * wall;
plate_x0 = bolts[0][0] - end_len;  plate_x1 = bolts[1][0] + end_len;
case_screw_len = deck_t + 3;

// 조립 모델용 값
function neck_pan_servo_z() = z_s;                         // 서보 아랫면 높이
function neck_pan_top() = z_s + sts_tk / 2 + sts_horn_z1;   // 혼 윗면 높이 (끄덕임 브래킷 바닥)
function neck_pan_fix() = [for (b = bolts) [-b[1], b[0]]];   // 볼트 [로봇 앞뒤, 좌우] (축 기준)
function neck_pan_box() = [[plate_x0, -out_w / 2], [plate_x1 - plate_x0, out_w, z_s + lip_h]];

// membrane: 데크 밑면 한 층. 구멍 가장자리가 허공에서 시작하지 않게 막아 두고, 출력한 뒤 칼로 떼어 낸다
membrane = 0.2;

module neck_pan_base(print = false) {
    if (print) translate([in_x0 - 0.5, -in_w / 2 - 0.5, z_s - deck_t]) cube([in_x1 - in_x0 + 1, in_w + 1, membrane]);
    difference() {
        union() {
            // 바닥판
            translate([plate_x0, -out_w / 2, 0]) cube([plate_x1 - plate_x0, out_w, base_t]);
            // 둘레 벽 (바닥판 → 데크 위 lip_h)
            difference() {
                translate([in_x0 - wall, -out_w / 2, 0]) cube([in_x1 - in_x0 + 2 * wall, out_w, z_s + lip_h]);
                translate([in_x0, -in_w / 2, base_t]) cube([in_x1 - in_x0, in_w, 100]);
            }
            // 데크
            translate([in_x0, -in_w / 2, z_s - deck_t]) cube([in_x1 - in_x0, in_w, deck_t]);
        }
        // 데크: 커넥터 자리
        translate([sx + sts_conn_x - sts_conn_w / 2 - 1, -sts_conn_y - 1, z_s - deck_t - 1])
            cube([sts_conn_w + 1.2, 2 * sts_conn_y + 1, deck_t + 2]);
        // 데크: 서보 아랫면 판 자리 (데크보다 1.8 튀어나옴)
        translate([sx + sts_panel_bot[0] - 0.5, -sts_panel_bot[1] - 0.4, z_s - deck_t - 1]) cube([sts_panel_bot[3] - sts_panel_bot[0] + 3, 2 * sts_panel_bot[1] + 0.8, deck_t + 2]);
        // 데크: 축 테두리·보조축 자리
        translate([0, 0, z_s - deck_t - 1]) cylinder(d = sts_collar_d + 0.4, h = deck_t + 2);
        // 데크: 서보 고정 M2 구멍 + 바닥판에 드라이버 구멍
        for (h = sts_case_holes_bot) translate([sx + h[0], h[1], 0]) {
            hole(sts_case_screw_hole);
            translate([0, 0, -1]) cylinder(d = 6, h = base_t + 2);
        }
        // 케이블 창: 데크 아래, 뒤쪽(-x) 끝 벽
        translate([in_x0 - wall - 1, -in_w / 2 + 2, base_t]) cube([wall + 2, in_w - 4, gap_under - 0.5]);
        // 와플 플레이트 볼트 (x 방향 짧은 긴 홈으로 오차 흡수)
        for (b = bolts) translate([b[0], b[1], 0]) slot(m3_hole, 1.5);
        // 케이블 타이 구멍 2개 (뒤쪽 바닥판)
        for (s = [-1, 1]) translate([bolts[0][0] + 1, s * 7.5, 0]) cube([3, 5, 20], center = true);
    }
}

assert(bolts[0][0] + m3_head_d / 2 < in_x0 - wall, "03 볼트 머리가 서보 벽에 닿습니다");
assert(z_s - base_t >= sts_plug_h, "서보 플러그를 꺾을 자리가 모자랍니다");
neck_pan_base(print = !show_dummy);
if (show_dummy) translate([sx, 0, z_s + sts_tk / 2]) dummy_sts3215_full(idler = false);
echo(str("03 목 좌우 받침: 서보 고정 M2 x ", case_screw_len, "mm 4개 (동봉 나사, 실물 길이 확인), 플레이트 고정 M3 x 16mm + 와셔 + 너트 2개"));
