// STS3215 자리 모양. 좌표는 서보 몸체 좌표 (몸체 가운데 = 원점, 길이 x, 출력축 +x 쪽, 출력면 +z)
include <../params.scad>

// 볼 안쪽 면에서 파낼 자리: 두꺼운 부분 면에서 더 튀어나온 판(출력면·아랫면)이 지나간다.
// 서보는 출력축 반대쪽 끝부터 길이 방향으로 밀어 넣으므로 +x 쪽은 끝까지 열어 둔다. 위아래 변은 45°라 받침 없이 출력된다.
module sts_panel_relief(c) {
    for (p = [[sts_panel_top, 1], [sts_panel_bot, -1]]) {
        d = p[0][2] - sts_tk / 2;                  // 면에서 튀어나온 길이
        x0 = p[0][0] - c;  hy = p[0][1] + c;
        translate([x0, 0, 0]) rotate([90, 0, 90]) linear_extrude(60) scale([1, p[1]])
            polygon([[-hy - d - 1, sts_tk / 2 + c - 1], [-hy, sts_tk / 2 + c + d], [hy, sts_tk / 2 + c + d], [hy + d + 1, sts_tk / 2 + c - 1]]);
    }
}
