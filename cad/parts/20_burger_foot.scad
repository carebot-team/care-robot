// [예비: 하체가 와플 파이라 출력하지 않음, 12/30]
// 20 버거 보조 받침 (PLA, 벽 6줄·채움 100%) 2개: 버거 맨 아랫판 앞 끝과 뒤 끝에 하나씩 물려, 네 모서리 바깥에 발을 내린다.
// 버거는 바퀴 2개와 뒤 가운데 캐스터 1개로만 서서 상체를 올리면 약 6~9°에서 넘어간다. 발은 평소 바닥에서 3mm 떠 있고, 기울 때만 닿는다.
// - 맨 아랫판에만 달려서 라즈베리파이 층을 빼든 두든 같은 부품을 쓴다. 앞뒤도 같은 부품 (뒤는 180° 돌려 끼움).
// - 힘: 발이 위로 밀리면 손가락(판 위, 안쪽)과 턱(판 아래, 끝)이 판을 위아래로 문다. 나사는 빠지지 않게만 잡는다.
// - 판 고정: 맨 아랫판의 기존 큰 구멍 [±55, ±36]에 위에서 M3x16, 너트는 턱 밑면 칸. 버거에 구멍을 뚫지 않는다.
//   판 앞뒤 변의 귀는 쓰지 않는다: |y| 24는 버거 서포트가, |y| 12는 앞쪽 배터리 받침이 위를 덮고 있음 (공식 모델에서 확인).
// - 3mm보다 높은 턱에서는 발이 먼저 걸린다. 문턱이 있는 곳은 다니지 않는다.
// 출력: 윗면을 바닥에 (뒤집어서). 턱 아래에만 받침 필요.
// 좌표: 원점 = 버거 판 가운데의 바닥, x 앞, y 왼쪽, z 위
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" = 2개 출력 배치, "asm" = 앞뒤 조립 자세
gapz  = 0.2;                         // 판과 위아래 틈
xe    = layer_l / 2;                 // 판 끝
z0    = bg_plate_z0;  z1 = z0 + layer_t;   // 판 아래·윗면
top_t = 4;   lip_t = 4;
zt    = z1 + gapz + top_t;           // 윗면
zl    = z0 - gapz - lip_t;           // 턱 아랫면
xw    = xe + plate_tab_out + 1.2;    // 가로보 안쪽 면 (귀 바깥)
web_t = 8;
xs    = xe + 0.6;                    // 무는 자리의 벽 안쪽 면. 이 |y|에는 판 귀가 없어 판 끝까지 채운다 (PLA에서 벽·턱 모서리 응력을 줄임)
cl_y  = [30.5, 43.5];                // 무는 자리 |y| (24 귀 바깥 ~ 판 모서리 깎인 곳 안쪽)
fin_x = 47;                          // 손가락 안쪽 끝 (다이나믹셀 앞면 45.5 앞)
lip_x = 49;                          // 턱 안쪽 끝
bolt  = [55, 36];                    // 판의 기존 큰 구멍 (버거 사진에서 읽은 자리) [실측 필요]
head_dp = 1.5;                       // 나사 머리 묻는 깊이 → M3x16
arm_z = 11;                          // 팔 높이 (윗면에서)
foot_d = 14;

function burger_foot_pts() = [for (sx = [-1, 1], sy = [-1, 1]) [sx * bf_x, sy * bf_y]];

module burger_foot() {
    difference() {
        union() {
            // 가로보
            translate([xw, -cl_y[1] - 2, zt - arm_z]) cube([web_t, 2 * cl_y[1] + 4, arm_z]);
            for (s = [-1, 1]) {
                ya = s > 0 ? cl_y[0] : -cl_y[1];  yl = cl_y[1] - cl_y[0];
                translate([fin_x, ya, z1 + gapz]) cube([xw - fin_x + 1, yl, top_t]);      // 손가락 (판 위)
                translate([lip_x, ya, zl]) cube([xw - lip_x + 1, yl, lip_t]);             // 턱 (판 아래)
                translate([xs, ya, zl]) cube([xw - xs + web_t, yl, zt - zl]);             // 둘을 잇는 벽
                // 팔
                hull() {
                    translate([xw, s > 0 ? cl_y[0] : -cl_y[1] - 2, zt - arm_z]) cube([web_t, yl + 2, arm_z]);
                    translate([bf_x, s * bf_y, zt - arm_z]) cylinder(d = foot_d, h = arm_z);
                }
                // 발: 아래 끝을 둥글게 좁혀 카펫·작은 턱을 타고 넘게
                translate([bf_x, s * bf_y, 0]) {
                    translate([0, 0, bf_up + 4]) cylinder(d = foot_d, h = zt - bf_up - 4);
                    hull() { translate([0, 0, bf_up + 4]) cylinder(d = foot_d, h = 0.01); translate([0, 0, bf_up]) cylinder(d = foot_d - 8, h = 0.01); }
                }
            }
        }
        for (s = [-1, 1]) translate([bolt[0], s * bolt[1], 0]) {
            translate([0, 0, z0]) slot(m3_hole, 1.5, 60);
            translate([0, 0, zt - head_dp]) hull() for (dx = [-0.75, 0.75]) translate([dx, 0, 0]) cylinder(d = m3_head_d + 0.4, h = 5);
            translate([0, 0, zl - 1]) hull() for (dx = [-0.75, 0.75]) translate([dx, 0, 0]) cylinder(d = (m3_nut_af + fit_clear) / cos(30), h = m3_nut_h + 0.2 + 1, $fn = 6);
        }
    }
}

assert(bf_y + foot_d / 2 < 89, "20 발이 바퀴보다 바깥으로 나갑니다");
assert(zl > bf_up, "20 턱이 발보다 낮습니다");
assert(min([for (h = waffle_big_holes) norm([h[0] - bolt[0], h[1] - bolt[1]])]) < 0.6, "20 나사 자리에 판 구멍이 없습니다");

if (part == "print") for (i = [0, 1]) translate([0, 0, zt]) rotate([180, 0, 0]) translate([i * 62, 0, 0]) burger_foot();
else for (a = [0, 180]) rotate(a) color("firebrick") burger_foot();
echo(str("20 버거 보조 받침 2개: ", bf_x + foot_d / 2 - fin_x, " x ", 2 * bf_y + foot_d, " x ", zt - bf_up, "mm, M3x16 + 너트 4개"));
