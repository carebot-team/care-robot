// 09 USB 허브 거치대 (PLA)
// 허브(Waveshare USB3.2-Gen1-HUB-4U)는 층 위에 자리가 없어 1층 뒤 끝 바깥에 세워 단다.
// (12/07) 판매처 개요 치수로 다시 설계: 몸체 72.2 x 47.8 x 27.6, 양 끝 귀(전체 86, 폭 44.8, 두께 2.1, 붙이는 면과 같은 평면)에 긴 홈 2개씩.
//   포트는 두 긴 변에 있다 (한쪽 = DC 잭·업스트림 USB·7~36V 나사 단자·PWR LED, 반대쪽 = USB1~4).
//   그래서 긴 변을 위아래로 두면 아래 포트가 와플 파이 윗판(35mm 밑)에 막힌다 → 허브를 세로로 세워(길이 = z) 포트가 좌우(±y)로 나가게.
//   다운스트림 USB1~4는 왼쪽(+y), 업스트림·전원은 오른쪽(−y) [정함, 반대로 달아도 됨].
// 허브 고정 (12/29 고침): 귀 긴 홈에 케이블 타이를 꿰어 묶는다. 위아래 한 줄씩 2개.
//   귀 홈의 정확한 자리는 허브가 와야 알 수 있어서 판 쪽 타이 구멍을 넉넉하게 뚫었다 (홈 자리가 위아래 ±4, 좌우 ±3 달라도 묶임). 그래서 허브를 기다리지 않고 같이 주문한다.
//   허브 무게는 아래 턱이 받친다. 위 구멍은 2층 판 귀보다 위, 아래 구멍은 1층 판 아래.
// 판 고정 (12/28 고침): 날개를 1층 뒤 끝 판 귀(|y| 12, 24) 아랫면에 대고 아래에서 M3 (귀 기존 구멍, 판에는 구멍 안 뚫음).
//   귀 구멍이 판 끝 선 위에 있어 날개가 판 안쪽까지 들어와야 하는데, 윗면은 배터리가 바로 붙어 있어 아랫면으로 옮김.
//   귀는 두께가 판의 절반(4.5)이고 위쪽·아래쪽이 번갈아 있다. 위쪽 귀(왼쪽 24, 오른쪽 12)는 날개의 기둥으로 받치고 M3x14 + 너트(귀 윗면 너트 홈), 아래쪽 귀는 M3x12 + 너트.
// 좌표: 원점 = 1층 판 뒤 끝(몸체) · 1층 윗면 · 가운데, x 앞(로봇 안쪽), y 왼쪽, z 위
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" = 출력 배치, "asm" = 조립 자세
show_dummy = false;

c = fit_clear;
hub_l = hub_size[0];  hub_w = hub_size[1];  hub_d = hub_size[2];
ear_l = hub_ear[0];   ear_t = hub_ear[1];  ear_w = hub_ear[2];
plate_t  = 3;        // 세운 판 두께
flange_t = 4;        // 날개 두께
boss_d   = 9;        // 타이 구멍 높이 (자리 오차용)
tie_y = [8.3, 16.3];  // 타이 구멍 |y| (귀 홈 가운데 12.3 ± 4)
lip_t = 3;  lip_d = 8;   // 허브 아래 끝을 받치는 턱
gus_ys = [20];  gus_h = 10;   // 날개 보강 |y| (볼트 머리 12·24 사이)

x_p1 = -(plate_tab_out + 0.5);    // 판 앞면: 판 귀 끝보다 0.5 뒤
x_p0 = x_p1 - plate_t;
x_h1 = x_p0 - c;                  // 허브 붙이는 면
x_h0 = x_h1 - hub_d;              // 허브 뒷면
l2_tab_top = layer_gaps[1] + layer_t;                // 2층 판(귀) 윗면 (1층 윗면 기준)
z_ls = -layer_t - flange_t - boss_d / 2 - 1.05;      // 아래 귀 홈 가운데: 아래 기둥이 날개 바로 아래 (12/29 고침: 허브를 8 올려 버거 라이다 레이저 높이 위로)
z_h0 = z_ls - hub_slot[1];                           // 허브 아래 끝 (귀 끝)
z_h1 = z_h0 + ear_l;                                 // 허브 위 끝
z_us = z_h1 - hub_slot[1];                           // 위 귀 홈 가운데 (2층 판 귀 위)
z_bot = z_h0 - 0.5 - lip_t;  z_top = z_h1 + 2;                 // 판 위아래 끝
pw   = ear_w / 2 + 2;             // 판 |y| (귀 폭 기준. 몸체보다 0.5만 나와 포트를 막지 않음)
fl_y = max(plate_tab_ys) + 6;     // 날개 |y|
fl_x1 = 5;                        // 날개 앞 끝 (판 아랫면 안쪽으로)
win = [[2, z_us - boss_d / 2 - 3]];   // 무게 줄이기 창 z 범위
win_y = pw - 5;

// 조립 모델용
function hub_holder_box() = [[x_p0, -pw, z_bot], [plate_t, 2 * pw, z_top - z_bot]];
function hub_flange_box() = [[x_p1, -fl_y, -layer_t - flange_t], [fl_x1 - x_p1, 2 * fl_y, flange_t]];
function hub_box() = [[x_h0, -hub_w / 2, z_h0], [hub_d, hub_w, ear_l]];   // 귀 포함 길이

module hub_holder() {
    difference() {
        union() {
            // 세운 판
            translate([x_p0, -pw, z_bot]) cube([plate_t, 2 * pw, z_top - z_bot]);
            // 날개 (판 아랫면). 위쪽 귀는 아랫면이 4.5 높아서 기둥으로 받친다
            translate([x_p0, -fl_y, -layer_t - flange_t]) cube([fl_x1 - x_p0, 2 * fl_y, flange_t]);
            for (y = plate_tab_ys, s = [-1, 1]) if (tab_up_rear(s * y)) translate([0, s * y, -layer_t - 0.01]) cylinder(d = 8, h = plate_tab_t + 0.01, $fn = 32);
            // 날개 보강 (판 앞면 → 날개 아래)
            for (y = gus_ys, s = [-1, 1])
                translate([0, s * y + 1.5, -layer_t - flange_t]) rotate([90, 0, 0]) linear_extrude(3)
                    polygon([[x_p1 - 0.01, 0], [fl_x1 - 1, 0], [x_p1 - 0.01, -gus_h]]);
            // 허브 아래 끝 받침 턱 (뒤로)
            translate([x_p0 - lip_d, -pw, z_bot]) cube([lip_d + 0.01, 2 * pw, lip_t]);
        }
        // 날개 M3 (판 귀 구멍). 출력 때 가로 → 눈물방울
        for (y = plate_tab_ys, s = [-1, 1]) translate([-plate_tab_hole_x, s * y, -layer_t]) hull() for (dx = [-1, 1] * plate_tab_slot / 2) translate([dx, 0, 0]) teardrop_hole(m3_hole, 2 * (flange_t + plate_tab_t) + 1);
        // 케이블 타이 구멍 (x 관통, 위아래 한 쌍씩)
        for (z = [z_ls, z_us], s = [-1, 1]) translate([x_p0 - 1, s > 0 ? tie_y[0] : -tie_y[1], z - boss_d / 2]) cube([plate_t + 2, tie_y[1] - tie_y[0], boss_d]);
        // 무게 줄이기 창 (허브 몸체 뒤)
        for (zr = win) translate([x_p0 - 1, -win_y, zr[0]]) cube([plate_t + 2, 2 * win_y, zr[1] - zr[0]]);
    }
}

module hub_holder_print() {
    // 옆으로 눕혀 출력: -y 끝면이 바닥. 판·날개·기둥이 모두 세로로 섬
    translate([0, 0, fl_y]) rotate([-90, 0, 0]) hub_holder();
}

assert(x_p1 < -plate_tab_out, "09 판이 판 귀에 닿습니다");
assert(z_us - boss_d / 2 > l2_tab_top + 0.5, "09 위 타이 구멍이 2층 판 귀에 닿습니다");
assert(z_ls + boss_d / 2 < -layer_t - flange_t - 1, "09 아래 타이 구멍이 1층 판에 닿습니다");
assert(z_h0 > -(layer_gaps[0] + layer_t) + 15, "09 허브가 와플 파이 윗판에 너무 가깝습니다");
for (zr = win) assert(zr[1] - zr[0] > 8, "09 무게 줄이기 창이 너무 작습니다");

if (part == "print") hub_holder_print();
else hub_holder();
if (show_dummy && part != "print") {
    color("silver", 0.6) translate([x_h0, -hub_w / 2, z_h0 + (ear_l - hub_l) / 2]) cube([hub_d, hub_w, hub_l]);
    color("silver", 0.6) for (z = [z_h0, z_h1 - (ear_l - hub_l) / 2]) translate([x_h1 - ear_t, -ear_w / 2, z]) cube([ear_t, ear_w, (ear_l - hub_l) / 2]);
    color("lightsteelblue", 0.6) translate([0, -layer_out / 2, -layer_t]) cube([30, layer_out, layer_t]);
    color("lightsteelblue", 0.6) translate([0, -layer_out / 2, layer_gaps[1]]) cube([30, layer_out, layer_t]);
}
echo(str("09 USB 허브 거치대: ", fl_x1 - x_p0 + lip_d, " x ", 2 * fl_y, " x ", z_top - z_bot, "mm, 판 귀에 M3x14 2개 + M3x12 2개 + 너트 4개, 허브 귀에 케이블 타이 2개. 허브 아래 끝 1층 윗면 ", z_h0, "mm"));
