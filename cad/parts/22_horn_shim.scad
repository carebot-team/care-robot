// 22 혼 틈 링 (PLA): 06 머리 프레임과 07 팔의 두 팔 안쪽 폭(36.8)과 실물 혼 바깥 폭 사이의 틈을 채운다.
// 혼 폭은 STEP 36.4, 실측 35.2라 틈이 0.4 ~ 1.6. 두께 0.4, 0.6, 1.0을 겹쳐 0.4, 0.6, 1.0, 1.4, 1.6을 만든다.
// 출력 혼 쪽에만 끼운다. 그쪽 나사: 링 합 0.6까지 M3x6, 1.4부터 M3x8, 1.0이면 M3x8에 와셔 (혼 두께 2.5보다 깊이 들어가지 않게)
include <../params.scad>
use <../lib/common.scad>

thick = [0.4, 0.6, 1.0];   // 0.2 층 배수
sets  = 3;                 // 머리 1, 팔 2

module horn_shim(t) {
    difference() {
        cylinder(d = sts_horn_d - 0.4, h = t);
        translate([0, 0, -1]) cylinder(d = sts_horn_center_d, h = t + 2);
        for (i = [-1, 1], j = [-1, 1]) translate([i * sts_horn_sq / 2, j * sts_horn_sq / 2, 0]) hole(sts_horn_screw_hole);
    }
}
for (i = [0 : len(thick) - 1], j = [0 : sets - 1]) translate([i * 24, j * 24, 0]) horn_shim(thick[i]);
echo(str("22 혼 틈 링: 두께 ", thick, "mm 각 ", sets, "개"));
