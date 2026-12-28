// 예시: 와플 파이 대신 지금 있는 버거(TurtleBot3 Burger) 위에 같은 상체를 올렸을 때 (출력하지 않음, 비교용)
// 열기: OpenSCAD에서 F5. 넘어가는 각도·무게는 콘솔(ECHO)에 나온다. 와플 파이 모델(assembly.scad)은 바꾸지 않는다.
//
// 상체는 assembly.scad 그대로 두고 버거를 그 아래로 옮겨 그린다. 버거 판과 상체 층 판은 같은 와플 플레이트라
// 귀 구멍이 그대로 맞는다 (상체 가운데 = 버거 판 가운데). 계산은 버거의 base_link 좌표(원점 = 바퀴 축 가운데 바닥)로 한다.
// 버거 치수: ROBOTIS turtlebot3_burger.urdf, burger_base.stl. 무게·적재 한계: ROBOTIS e-Manual.
include <assembly.scad>
show_tb = false;
report  = false;

show_wheels = true;    // 예시 보조 바퀴 그리기 (안 3, 4)
low = false;           // true면 라즈베리파이 층을 뺀 낮은 버거로 그림 (안 2, 4)

// ---------- 버거 ----------
bg_top_z    = 151.5;                    // 맨 윗판 윗면 [공식 모델: URDF 바닥 10 + 메시 141.5]
bg_plates   = [10, 47.5, 95, 142.5];    // 판 4장 아랫면 높이 [공식 모델]
bg_cx       = -32;                      // 판·라이다 가운데 x [공식 모델]
bg_wheel_y  = 80;                       // 바퀴 좌우 [공식 모델]
bg_wheel_r  = 33;  bg_wheel_w = 18;
bg_caster_x = -81;                      // 뒤 볼 캐스터 1개, 가운데 [공식 모델]
bg_mass     = 1000;                     // 보드·배터리·센서 포함 [공식]
bg_com      = [bg_cx, 0, 80];           // 무게중심 [가정: URDF 충돌 상자의 가운데]
bg_payload  = 15000;                    // 최대 적재 무게 g [공식]
bg_lidar_h  = 42;  bg_lidar_d = 70;     // LDS-02 [공식]
bg_drop     = bg_plates[3] - bg_plates[2];   // 라즈베리파이 층을 빼면 낮아지는 높이

// ---------- 보조 바퀴 (예시) ----------
// 맨 아랫판 귀의 기존 구멍에 브래킷으로 다는 볼 캐스터 4개. 아직 설계하지 않은 부품이라 위치만 정한 값이다.
aux_x  = [50, -110];  aux_y = 60;       // 버거 좌표 [제안]
aux_up = 2;                             // 바닥에서 띄우는 높이. 구동 바퀴가 뜨지 않게 [제안]
aux    = [for (x = aux_x, s = [-1, 1]) [x, s * aux_y]];

// ---------- 계산 ----------
base3 = [[0, bg_wheel_y], [0, -bg_wheel_y], [bg_caster_x, 0]];
// 점 p에서 방향 a로 지지점들이 뻗은 거리 (지지 함수). 여러 방향 중 가장 작은 값이 가장 가까운 변까지 거리
function reach(p, pts, a) = max([for (q = pts) (q[0] - p[0]) * cos(a) + (q[1] - p[1]) * sin(a)]);
function near(p, pts, a0, a1) = min([for (a = [a0 : 1 : a1]) reach(p, pts, a)]);
// 앞 = ±45° 안, 옆 = 45~135°, 뒤 = 135~225° 방향으로 넘어가는 변 중 가장 가까운 것
dirs = [["앞", -45, 45], ["옆", 45, 135], ["뒤", 135, 225]];
up_b = [c_up[0] - layer_cx + bg_cx, c_up[1], c_up[2] - tb_top_z + bg_top_z];   // 상체 무게중심 (버거 좌표)
function bg_c(drop) = (m_up * (up_b - [0, 0, drop]) + bg_mass * bg_com) / (m_up + bg_mass);
function bg_tips(drop, wheels) = let(c = bg_c(drop), pts = wheels ? concat(base3, aux) : base3)
    [for (d = dirs) atan(near(c, pts, d[1], d[2]) / c[2]) - (wheels ? aux_lean : 0)];
// 띄운 보조 바퀴가 바닥에 닿을 때까지 먼저 기우는 각도 (가장 짧은 지지 거리 기준으로 크게 잡음)
aux_lean = atan(aux_up / 50);
cases = [["1. 버거 위에 그대로", 0, false], ["2. 라즈베리파이 층을 뺌", bg_drop, false],
         ["3. 그대로 + 보조 바퀴", 0, true], ["4. 층을 빼고 + 보조 바퀴", bg_drop, true]];

echo("========== 버거 예시 결과 ==========");
echo(str("상체 ", fmt(m_up / 1000), "kg = 버거 적재 한계 ", bg_payload / 1000, "kg의 ", round(m_up / bg_payload * 100), "%. 전체 ", fmt((m_up + bg_mass) / 1000), "kg, 높이 ", fmt(height - tb_top_z + bg_top_z), "mm (와플 파이 ", fmt(height), "mm)"));
for (k = cases) let(c = bg_c(k[1]), t = bg_tips(k[1], k[2]))
    echo(str(k[0], ": 무게중심 x=", fmt(c[0]), " z=", fmt(c[2]), ", 넘어가는 각도 앞 ", fmt(t[0]), "° 옆 ", fmt(t[1]), "° 뒤 ", fmt(t[2]), "°", min(t) < tip_min_deg ? str("  ← 기준 ", tip_min_deg, "° 미달") : ""));
echo(str("보조 바퀴 없이 ", tip_min_deg, "°가 되려면 무게중심 높이가 ", fmt(near(bg_c(0), base3, 0, 359) / tan(tip_min_deg)), "mm 이하여야 함"));
echo(str("1층 서포트와 라이다 틈 ", fmt(min([for (p = support_xy[0]) norm(p)]) - support_d / 2 - bg_lidar_d / 2), "mm, 라이다 위와 1층 판 틈 ", layer_gaps[0] - bg_lidar_h, "mm"));

// ---------- 그리기 ----------
module burger(drop = 0) {
    zs = drop > 0 ? [for (i = [0 : 2]) bg_plates[i]] : bg_plates;
    top = bg_top_z - drop;
    color("dimgray") for (z = zs) translate([bg_cx - layer_l / 2, -layer_w / 2, z]) cube([layer_l, layer_w, layer_t]);
    color("gold") for (x = [-1, 1], y = [-1, 1]) translate([bg_cx + x * 52, y * 52, zs[0]]) cylinder(d = 5, h = top - zs[0]);
    color([0.15, 0.15, 0.15]) for (s = [-1, 1]) translate([0, s * bg_wheel_y, bg_wheel_r]) rotate([90, 0, 0]) cylinder(r = bg_wheel_r, h = bg_wheel_w, center = true, $fn = 60);
    color("silver") translate([bg_caster_x, 0, 6]) sphere(d = 12);
    color("orange") translate([bg_cx, 0, top]) cylinder(d = bg_lidar_d, h = bg_lidar_h);
    if (show_wheels) color("red") for (p = aux) {
        translate([p[0], p[1], aux_up + 6]) sphere(d = 12);
        translate([p[0], p[1], aux_up + 8]) cylinder(d = 14, h = 8);
        hull() for (x = [p[0], bg_cx + sign(p[0] - bg_cx) * (layer_l / 2 - 8)]) translate([x, p[1], zs[0] + layer_t]) cylinder(d = 12, h = 3);
        translate([p[0], p[1], aux_up + 14]) cylinder(d = 8, h = zs[0] + layer_t - aux_up - 13);
    }
}
translate([layer_cx - bg_cx, 0, tb_top_z - (bg_top_z - (low ? bg_drop : 0))]) burger(low ? bg_drop : 0);
