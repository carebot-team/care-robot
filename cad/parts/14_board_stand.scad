// 14 MPR121 세움 받침 (PLA): 2층 앞, 08a 스피커 받침의 두 옆벽 사이에 MPR121 터치 보드를 세워 잡는다.
// (12/29 다시 설계) MPR121이 늦게 오므로 2차로 따로 출력해 조립이 끝난 로봇에 붙인다.
//   붙이는 순서: 10 앞면 커버를 앞으로 빼고 → 스피커 나사 2개를 풀어 스피커를 앞으로 빼고 → 08a 창으로 받침을 넣어
//   08a 가로대의 자리 2개에 위에서 M3x8 2개 (너트는 08a 밑면에 미리 들어 있음) → 스피커·커버를 다시 단다.
// MPR121은 핀 헤더 없이 선을 패드에 바로 납땜한다 (긴 변 한쪽 = 전극 0~11, 반대 = 3.3V·IRQ·SCL·SDA·ADD·GND).
//   아래 패드 줄 높이는 홈 기둥을 넓혀 납땜 자리를 비움. 위 줄은 기둥 끝보다 위 (보드 위 끝에서 5mm를 비움).
// 보드 양 옆 끝을 홈 기둥(카드 가이드)에 위에서 꽂는다. 보드에는 아무것도 붙이지 않는다.
// 보드 치수 [임시]: MPR121 30.48 x 20.32 (SparkFun 원본), 부품 두께 3. PCB 1.6, 부품은 앞(+x)을 봄. 실물 오면 확인하고 출력한다.
// 좌표: 원점 = 2층 앞 끝(판 몸체) · 로봇 가운데 · 2층 윗면, x 앞, y 왼쪽, z 위
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" / "asm"
show_dummy = false;

c = fit_clear;
pcb_t = 1.6;
base_t = 2.4;                        // 바닥판 (2층 윗면 위에 놓임)
br_t   = 3;                          // 08a 자리 위에 얹는 판
px0 = mpr_pad_x - 5;  px1 = px0 + mpr_pad[0];   // 08a 자리 앞뒤
x_b0 = px1 + 0.5;                    // 바닥판 뒤 끝 (자리 앞면 바로 앞)
x_pcb = x_b0 + 5;                    // PCB 뒷면 (뒷면 납땜 자리 5)
post_w = 3;  groove_d = 1.5;
post_x1 = x_pcb + pcb_t + 2;         // 기둥 앞면
x_b1 = post_x1;                      // 바닥판 앞 끝
post_h = mpr121_size[1] - 5;         // 보드 아래 끝에서 기둥 끝까지
pad_z = 5;                           // 아래 패드 줄 납땜 자리 높이
hy = mpr121_size[0] / 2 + c;         // 홈 바닥 |y|
by = hy + post_w;                    // 받침 |y|
rib_t = 3;                           // 바닥판과 윗판을 잇는 벽 (앞뒤)

function stand_fix() = [];           // 판에 직접 박는 볼트 없음 (08a에 고정)
function board_boxes() = [[[x_pcb, -mpr121_size[0] / 2, base_t], [mpr121_size[2], mpr121_size[0], mpr121_size[1]]]];
function stand_boxes() = concat(
    [[[x_b0, -by, 0], [x_b1 - x_b0, 2 * by, base_t]]],
    [for (s = [-1, 1]) [[x_b0, s > 0 ? hy : -by, base_t], [post_x1 - x_b0, post_w, post_h]]],
    [[[px0, mpr_pad_ys[0] - mpr_pad[1] / 2, mpr_pad[2]], [x_b0 - px0 + 0.01, mpr_pad_ys[1] - mpr_pad_ys[0] + mpr_pad[1], br_t]]]);

module board_stand() {
    y0 = mpr_pad_ys[0] - mpr_pad[1] / 2;  yl = mpr_pad_ys[1] - mpr_pad_ys[0] + mpr_pad[1];
    difference() {
        union() {
            translate([x_b0, -by, 0]) cube([x_b1 - x_b0, 2 * by, base_t]);
            // 홈 기둥 (보드 양 끝)
            for (s = [-1, 1]) translate([x_b0, s > 0 ? hy - groove_d : -by, 0]) cube([post_x1 - x_b0, post_w + groove_d, base_t + post_h]);
            // 08a 자리 위로 넘어가는 판 + 바닥판까지 내려오는 벽
            translate([px0, y0, mpr_pad[2]]) cube([x_b0 + rib_t - px0, yl, br_t]);
            translate([x_b0, y0, 0]) cube([rib_t, yl, mpr_pad[2] + br_t]);
        }
        // PCB 홈 (위에서 꽂음)
        for (s = [-1, 1]) translate([x_pcb - 0.2, s > 0 ? hy - groove_d - 1 : -hy, base_t]) cube([pcb_t + 0.4, groove_d + 1, post_h + 1]);
        // 아래 패드 줄: 홈을 앞뒤로 넓혀 양 끝 패드 납땜 자리를 비움
        for (s = [-1, 1]) translate([x_pcb - 1.2, s > 0 ? hy - groove_d - 1 : -hy, base_t - 0.01]) cube([pcb_t + 2.4, groove_d + 1, pad_z]);
        // 08a 자리 나사 (x 1.5mm 긴 홈, 오차용)
        for (y = mpr_pad_ys) translate([mpr_pad_x, y, 0]) slot(m3_hole, 1.5);
    }
}

assert(by + 0.5 < speaker_size[0] / 2 + c, "14 받침이 08a 옆벽에 닿습니다");
assert(x_b1 < 6 - 5, "14 받침이 스피커 뒤 납땜·선 자리(5mm)를 막습니다");
assert(x_pcb - (x_b0 + rib_t) >= 1.5, "14 보드 뒤 납땜 자리가 모자랍니다");

if (part == "print") board_stand();
else {
    color("khaki") board_stand();
    if (show_dummy) for (b = board_boxes()) color("teal", 0.6) translate(b[0]) cube(b[1]);
}
echo(str("14 MPR121 세움 받침: ", x_b1 - px0, " x ", 2 * by, " x ", base_t + post_h, "mm, 08a 자리에 M3x8 2개 (너트는 08a에 미리 넣음)"));
