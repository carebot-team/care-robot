// 공차 시험 조각 (학원 프린터용)
// 1줄: 나사 관통 구멍  M2(2.2/2.4/2.6)  M2.5(2.7/2.9/3.1)  M3(3.2/3.3/3.5)
// 2줄: 끼움 여유 시험  10mm 사각 핀이 들어갈 구멍, 여유 0.2/0.3/0.4/0.5 (서보 끼움 여유 판단용)
// 핀은 따로 출력되는 같은 파일의 오른쪽 조각.
// 결과는 params.scad의 m2_hole, m25_hole, m3_hole, fit_clear에 적는다.
include <../params.scad>
use <../lib/common.scad>

t = 4;
holes = [2.2, 2.4, 2.6, 2.7, 2.9, 3.1, 3.2, 3.3, 3.5];
clears = [0.2, 0.3, 0.4, 0.5];
pin = 10;

module label(s) {
    linear_extrude(0.6) text(s, size = 3, halign = "center", valign = "center");
}

difference() {
    translate([0, 0, 0]) cube([92, 44, t]);
    // 1줄 구멍
    for (i = [0 : len(holes) - 1]) {
        translate([6 + i * 10, 34, 0]) hole(holes[i]);
        translate([6 + i * 10, 41, t - 0.6]) label(str(holes[i] * 10));  // 22 = 2.2mm
    }
    // 2줄 사각 구멍
    for (i = [0 : len(clears) - 1]) {
        c = pin + 2 * clears[i];
        translate([14 + i * 21 - c / 2, 12 - c / 2, -1]) cube([c, c, t + 2]);
        translate([14 + i * 21, 3, t - 0.6]) label(str(clears[i] * 10));  // 2 = 0.2mm
    }
}
// 끼움 핀 4개 (조각 오른쪽에 따로 놓인다)
for (i = [0 : 3]) translate([100, 4 + i * 12, 0]) cube([pin, pin, t + 4]);
