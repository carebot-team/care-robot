// 16 서보 어댑터 거치판 (PLA): Waveshare Bus Servo Adapter (A)를 몸통 뒤, 2층 뒤 끝 바깥에 세워 단다.
// 2층에 세워 꽂던 14 방식은 커넥터가 막혀서 옮김 (GitHub 이슈 #11).
//   어댑터 커넥터: 긴 변 한쪽 = 서보 포트 2개 + UART, 반대 긴 변 = DC 잭·나사 단자·USB-C. 짧은 변은 없음. [공식 치수도]
//   그래서 긴 변을 위아래로 두고 부품 면을 뒤(시트 쪽)로: 위 = 전원 변(나사 단자 18AWG, USB-C 케이블이 위로), 아래 = 서보 변.
// 판 고정 (12/28 고침): 날개를 2층 뒤 끝 판 귀(|y| 12, 24) 아랫면에 대고 아래에서 M3x14 2개·M3x12 2개 + 너트 4개(귀 기존 구멍).
// 보드 고정: 장착 구멍 4개(37 x 28, Ø2.5)에 M2.5x8 나사를 판의 기둥에 바로 박음 (구멍 2.2, PLA에 나사산을 냄).
// 좌표: 원점 = 2층 판 뒤 끝(몸체) · 로봇 가운데 · 2층 윗면, x 앞(로봇 안쪽), y 왼쪽, z 위
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" = 출력 배치 (옆으로 눕힘), "asm" = 조립 자세
show_dummy = false;

c = fit_clear;
bd = [42, 33];               // 보드 [y 폭, z 높이] [공식]
bd_holes = [37, 28];         // 장착 구멍 간격 [공식]
pcb_t = 1.6;
comp_h = 11;                 // 가장 높은 부품 (기판 윗면에서) [실측 12/31]
plug_h = 18;                 // 서보 포트에 위에서 꽂은 케이블이 꺾이는 높이 (기판 윗면에서) [실측 12/31]
plate_t = 3;
flange_t = 4;                // 날개 두께
boss_l = 4;  boss_d = 6.5;  scr_hole = 2.2;   // 보드 기둥 (PCB 뒷면 납땜이 판에 닿지 않게 4)
gus_ys = [0, 18];  gus_h = 10;

x_p1 = -(plate_tab_out + 0.5);   // 판 앞면: 판 귀 끝보다 0.5 뒤
x_p0 = x_p1 - plate_t;
x_pcb1 = x_p0 - boss_l;          // PCB 앞면(판 쪽)
x_pcb0 = x_pcb1 - pcb_t;
bd_cz = -12;                     // 보드 가운데 높이 (2층 윗면 기준). 위 구멍이 날개 아래로
pw = bd[0] / 2 + 2;              // 판 |y|
fl_y = max(plate_tab_ys) + 6;    // 날개 |y|
fl_x1 = 5;                       // 날개 앞 끝 (판 아랫면 안쪽으로)
z_bot = bd_cz - bd[1] / 2 - 3;   // 판 아래 끝
z_top = bd_cz + bd[1] / 2 + 1;   // 판 위 끝 (보드 위 끝 + 1)

function adapter_box() = [[x_pcb0 - comp_h, -bd[0] / 2, bd_cz - bd[1] / 2], [comp_h + pcb_t, bd[0], bd[1]]];   // 보드 + 부품
function adapter_plug_x() = x_pcb0 - plug_h;   // 꺾은 케이블 바깥 x
function adapter_mount_box() = [[x_p0 - boss_l, -fl_y, z_bot], [x_p1 - (x_p0 - boss_l), fl_y + pw, z_top - z_bot]];
function adapter_flange_box() = [[x_p1, -fl_y, -layer_t - flange_t], [fl_x1 - x_p1, 2 * fl_y, flange_t]];

module adapter_mount() {
    difference() {
        union() {
            translate([x_p0, -pw, z_bot]) cube([plate_t, 2 * pw, z_top - z_bot]);
            // 출력 때 바닥이 되는 -y 쪽만 날개 끝까지 늘림: 판 모서리가 바닥에서 7 떠서 처지던 것 (12/31)
            translate([x_p0, -fl_y, z_bot]) cube([plate_t, fl_y, z_top - z_bot]);
            // 날개 (판 아랫면). 위쪽 귀는 아랫면이 (판 - 귀 두께)만큼 높아서 기둥으로 받친다
            translate([x_p0, -fl_y, -layer_t - flange_t]) cube([fl_x1 - x_p0, 2 * fl_y, flange_t]);
            for (y = plate_tab_ys, s = [-1, 1]) if (tab_up_rear(s * y)) translate([0, s * y, -layer_t - 0.01]) cylinder(d = 8, h = layer_t - plate_tab_t + 0.01, $fn = 32);
            for (y = gus_ys, s = [-1, 1]) if (y > 0 || s > 0)
                translate([0, s * y + 1.5, -layer_t - flange_t]) rotate([90, 0, 0]) linear_extrude(3)
                    polygon([[x_p1 - 0.01, 0], [fl_x1 - 1, 0], [x_p1 - 0.01, -gus_h]]);
            // 보드 기둥 4개 (판 뒷면 → 뒤로)
            for (sy = [-1, 1], sz = [-1, 1]) translate([x_p0 + 0.01, sy * bd_holes[0] / 2, bd_cz + sz * bd_holes[1] / 2])
                rotate([0, -90, 0]) cylinder(d = boss_d, h = boss_l + 0.01, $fn = 24);
            // 기둥 아래(-y)를 45도로 받침: 옆으로 떠서 시작하지 않게
            for (sy = [-1, 1], sz = [-1, 1]) translate([x_p0 + 0.01, sy * bd_holes[0] / 2, bd_cz + sz * bd_holes[1] / 2])
                hull() { rotate([0, -90, 0]) cylinder(d = 5, h = boss_l, $fn = 24); translate([-0.01, -boss_d / 2 - boss_l + 0.5, -2.5]) cube([0.01, 1, 5]); }
        }
        // 날개 M3 (판 귀 구멍). 출력 때 가로 → 눈물방울
        for (y = plate_tab_ys, s = [-1, 1]) translate([-plate_tab_hole_x, s * y, -layer_t]) hull() for (dx = [-1, 1] * plate_tab_slot / 2) translate([dx, 0, 0]) teardrop_hole(m3_hole, 2 * (flange_t + plate_tab_t) + 1);
        // 보드 나사 구멍 (M2.5를 PLA에 바로)
        for (sy = [-1, 1], sz = [-1, 1]) translate([x_p1 + 1, sy * bd_holes[0] / 2, bd_cz + sz * bd_holes[1] / 2])
            rotate([0, -90, 0]) cylinder(d = scr_hole, h = plate_t + boss_l + 2, $fn = 16);
        // 무게 줄이기 창 (기둥 사이, 날개 아래)
        translate([x_p0 - 1, -(bd_holes[0] / 2 - 6), bd_cz - bd_holes[1] / 2 + 5]) cube([plate_t + 2, bd_holes[0] - 12, bd_holes[1] - 10]);
    }
}

assert(x_p1 < -plate_tab_out, "16 판이 판 귀에 닿습니다");

module adapter_mount_print() { translate([0, 0, fl_y]) rotate([90, 0, 0]) adapter_mount(); }   // -y 끝면이 바닥

if (part == "print") adapter_mount_print();
else {
    color("khaki") adapter_mount();
    if (show_dummy) {
        color("teal", 0.7) translate(adapter_box()[0]) cube(adapter_box()[1]);
        color("lightsteelblue", 0.5) translate([0, -layer_w / 2, -layer_t]) cube([40, layer_w, layer_t]);
        for (y = plate_tab_ys, s = [-1, 1]) color("lightsteelblue", 0.5) translate([-plate_tab_out, s * y - 3, -layer_t]) cube([plate_tab_out, 6, layer_t]);
    }
}
echo(str("16 서보 어댑터 거치판: ", fl_x1 - (x_p0 - boss_l), " x ", 2 * fl_y, " x ", z_top - z_bot, "mm, 판 귀에 M3x14 2개 + M3x12 2개 + 너트 4개, 보드는 M2.5x8 4개"));
