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

back_t   = 4;               // 뒷판 두께 (나사 자리만 seat_t로 얇게 판다)
screw_len = 5;              // 카메라 고정 나사 M3 x 5mm
engage    = 2.5;            // D435 나사산에 들어가는 깊이. 나사산 깊이 3mm보다 작아야 함
seat_t    = screw_len - engage;   // 나사 머리 아래 남는 판 두께 = 2.5mm
head_clear = m3_head_d + 0.8;     // 나사 머리 자리 폭 (머리 5.5mm + 여유)
shelf_t  = 3;               // 받침턱 두께
shelf_d  = 12;              // 받침턱이 카메라 밑으로 들어가는 길이 (렌즈 시야 밖)
plate_l  = d435_l - 10;     // 뒷판 가로 (양 끝 둥근 부분 피함)
plate_h  = d435_h;          // 뒷판 높이 (받침턱 아래 포함하지 않음)
wing_d   = 18;              // 바닥 날개 깊이 (뒤로)
wing_hole_dx = 50;          // 날개 M3 구멍 간격 (머리 프레임과 맞춘다)
screw_len_note = str("M3 x ", screw_len, "mm 전용. 더 긴 나사 금지 (D435 나사산 깊이 ", d435_m3_depth, "mm)");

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
        // 나사 머리 자리: 뒤쪽(+y)에서 파서 나사 자리 두께를 seat_t로 맞춘다
        for (s = [-1, 1])
            translate([d435_m3_offset_x + s * d435_m3_spacing / 2, seat_t, d435_m3_z])
                rotate([-90, 0, 0]) hull() {
                    translate([-d435_slot / 2, 0, 0]) cylinder(d = head_clear, h = 10);
                    translate([ d435_slot / 2, 0, 0]) cylinder(d = head_clear, h = 10);
                }
        // 날개 M3 구멍
        for (s = [-1, 1])
            translate([s * wing_hole_dx / 2, back_t + wing_d / 2 + 1, 0]) hole(m3_hole);
    }
}

assert(engage < d435_m3_depth, "나사가 D435 나사산 바닥에 닿습니다");
assert(seat_t < back_t, "나사 자리가 뒷판보다 두껍습니다");
d435_mount();
if (show_dummy) dummy_d435();
echo(str("D435 고정 나사: ", screw_len_note));
