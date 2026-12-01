// 02 D435 머리 마운트 (PLA)
// D435 뒷면 M3 구멍 2개로만 고정한다 (학원 장비라 다른 고정 금지).
// 구멍 위치가 확인 전이라 좌우 긴 홈으로 만들어 ±d435_slot/2 만큼 흡수한다.
// 아래 받침턱이 카메라 무게를 받고, 뒤쪽 바닥 날개(M3 구멍 2개)로 머리 프레임에 볼트로 붙인다.
// 왼쪽 끝(USB-C 나사 잠금 커넥터 쪽)은 막지 않는다.
// 좌표: 카메라 뒷면 y=0, 카메라 바닥 z=0, 가로 중심 x=0, 렌즈는 -y 쪽.
include <../params.scad>
use <../lib/common.scad>
use <../lib/dummies.scad>

show_dummy = false;

back_t   = 4;               // 뒷판 두께 (M3 나사 3mm 물림 + 머리 카운터보어)
shelf_t  = 3;               // 받침턱 두께
shelf_d  = 12;              // 받침턱이 카메라 밑으로 들어가는 길이 (렌즈 시야 밖)
plate_l  = d435_l - 10;     // 뒷판 가로 (양 끝 둥근 부분 피함)
plate_h  = d435_h;          // 뒷판 높이 (받침턱 아래 포함하지 않음)
wing_d   = 18;              // 바닥 날개 깊이 (뒤로)
wing_hole_dx = 50;          // 날개 M3 구멍 간격 (머리 프레임과 맞춘다)
screw_len_note = "M3 x 6mm (뒷판 4mm 통과 후 D435 나사산 2mm 물림, 나사산 깊이 3mm를 넘지 않게)";

module d435_mount() {
    difference() {
        union() {
            // 뒷판
            translate([-plate_l / 2, 0, -shelf_t]) cube([plate_l, back_t, plate_h + shelf_t]);
            // 받침턱 (카메라 밑)
            translate([-plate_l / 2, -shelf_d, -shelf_t]) cube([plate_l, shelf_d + back_t, shelf_t]);
            // 바닥 날개 (뒤로)
            translate([-plate_l / 2, back_t, -shelf_t]) cube([plate_l, wing_d, shelf_t + 1]);
            // 보강 삼각 리브 2개
            for (x = [-plate_l / 2 + 2, plate_l / 2 - 2 - 3])
                translate([x, back_t, -shelf_t])
                    rotate([90, 0, 90]) linear_extrude(3)
                        polygon([[0, 0], [wing_d - 2, 0], [0, plate_h * 0.7]]);
        }
        // 카메라 M3 긴 홈 (뒷면 관통)
        for (s = [-1, 1])
            translate([d435_m3_offset_x + s * d435_m3_spacing / 2, 0, d435_m3_z])
                rotate([-90, 0, 0]) slot(m3_hole, d435_slot);
        // 날개 M3 구멍
        for (s = [-1, 1])
            translate([s * wing_hole_dx / 2, back_t + wing_d / 2 + 1, 0]) hole(m3_hole);
    }
}

d435_mount();
if (show_dummy) dummy_d435();
echo(str("D435 고정 나사: ", screw_len_note));
