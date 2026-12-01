// 캘리퍼스 시험 조각 (나사·인서트 없이 캘리퍼스와 손만으로 확인)
// 학원 Bambu Lab A1 mini, 흰색 PLA+, 층 0.2mm, 벽 3줄, 채움 20%, 서포트 없음. 약 30분.
//
// 재는 것 (기호는 윗면에 새겨져 있음)
//  A. 바깥 크기      판 가로 80.0 / 세로 50.0 / 두께 3.0 → XY 배율, 첫 층 퍼짐
//  B. 계단 높이      5.0 / 10.0 / 15.0 (판 바닥부터)     → Z 정확도
//  C. 구멍 지름      4 / 6 / 10 / 20 (안쪽 턱으로)      → 구멍이 작게 나오는 양 (hole_shrink)
//  D. 기둥 지름      4 / 6 / 10 (바깥 턱으로)           → 바깥면이 크게 나오는 양
//  E. 얇은 벽 두께   0.8 / 1.2 / 1.6 / 2.4             → 얇은 벽이 제대로 나오는지
//  F. 끼움 시험      6mm 핀 4개를 오른쪽 구멍 4개에 손으로 끼움 (여유 0.1 / 0.2 / 0.3 / 0.4)
//                    "힘주면 들어감" = 꽉 끼움, "손으로 쑥 들어가고 안 흔들림" = 미끄럼 끼움
//
// 계산 (결과는 params.scad에 적는다)
//  hole_shrink = 설계 지름 - 잰 지름 (C의 평균, 보통 0.1~0.3mm)
//  m3_hole    = 3.0 + 0.2(나사 여유) + hole_shrink
//  m25_hole   = 2.5 + 0.2 + hole_shrink,  m2_hole = 2.0 + 0.2 + hole_shrink
//  fit_clear  = F에서 "미끄럼 끼움"이 된 칸의 여유 값 (서보·장비 끼움에 사용)
include <../params.scad>
use <../lib/common.scad>

L = 80; W = 50; T = 3;
label_d = 0.6;

module label(s, size = 3.2) {
    linear_extrude(label_d + 0.01) text(s, size = size, halign = "center", valign = "center",
                                        font = "Liberation Sans:style=Bold");
}

module coupon() {
    difference() {
        union() {
            cube([L, W, T]);
            // B. 계단 (왼쪽 위 모서리)
            for (i = [0 : 2]) translate([2 + i * 8, W - 12, 0]) cube([8, 10, 5 * (i + 1)]);
            // D. 기둥
            for (p = [[4, 34], [6, 44], [10, 56]]) translate([p[1], W - 7, 0]) cylinder(d = p[0], h = T + 8, $fn = 96);
            // E. 얇은 벽 (높이 8)
            for (i = [0 : 3]) translate([64 + i * 4, W - 12, 0]) cube([[0.8, 1.2, 1.6, 2.4][i], 10, T + 8]);
        }
        // C. 구멍 (아래쪽 줄)
        for (p = [[4, 7], [6, 15], [10, 27], [20, 47]])
            translate([p[1], 14, 0]) hole(p[0], 20, $fn = 96);
        // F. 끼움 구멍 6mm + 여유
        for (i = [0 : 3]) translate([65 + (i % 2) * 9, 9 + floor(i / 2) * 10, 0])
            hole(6 + 2 * [0.1, 0.2, 0.3, 0.4][i], 20, $fn = 96);
        // 새김 글자
        translate([0, 0, T - label_d]) {
            for (p = [[4, 7], [6, 15], [10, 27], [20, 47]]) translate([p[1], 28, 0]) label(str(p[0]));
            for (i = [0 : 3]) translate([65 + (i % 2) * 9, 9 + floor(i / 2) * 10 + 5, 0])
                label(str(i + 1), 2.2);
        }
    }
}

coupon();
// F. 끼움 핀 4개 (지름 6.0, 높이 10)
for (i = [0 : 3]) translate([90, 6 + i * 11, 0])
    cylinder(d = 6, h = 10, $fn = 96);
