// 버거(TurtleBot3 Burger) 위에 같은 상체를 올렸을 때 (출력하지 않음). 12/29부터 1차 외주 주문의 기준
// 열기: OpenSCAD에서 F5. 넘어가는 각도·무게는 콘솔(ECHO)에 나온다. 와플 파이 모델(assembly.scad)은 바꾸지 않는다.
//
// 상체는 assembly.scad 그대로 두고 버거를 그 아래로 옮겨 그린다. 버거 판과 상체 층 판은 같은 와플 플레이트라
// 귀 구멍이 그대로 맞는다 (상체 가운데 = 버거 판 가운데). 계산은 버거의 base_link 좌표(원점 = 바퀴 축 가운데 바닥)로 한다.
// 버거 치수: ROBOTIS turtlebot3_burger.urdf, burger_base.stl. 무게·적재 한계: ROBOTIS e-Manual.
include <assembly.scad>
use <parts/20_burger_foot.scad>
show_tb = false;
report  = false;

show_burger = true;    // 버거 그리기 (tools/view_parts.scad는 끔)
show_feet = true;      // 20 보조 받침 그리기 (안 3, 4)
low = false;           // true면 라즈베리파이 층을 뺀 낮은 버거로 그림 (안 2, 4)

// ---------- 버거 ----------
bg_top_z    = 151.5;                    // 맨 윗판 윗면 [공식 모델: URDF 바닥 10 + 메시 141.5]
bg_plates   = [10, 47.5, 95, 142.5];    // 판 4장 아랫면 높이 [공식 모델]
bg_wheel_y  = 80;                       // 바퀴 좌우 [공식 모델]
bg_wheel_r  = 33;  bg_wheel_w = 18;
bg_caster_x = -81;                      // 뒤 볼 캐스터 1개, 가운데 [공식 모델]
bg_mass     = 1000;                     // 보드·배터리·센서 포함 [공식]
bg_com      = [bg_cx, 0, 80];           // 무게중심 [가정: URDF 충돌 상자의 가운데]
bg_payload  = 15000;                    // 최대 적재 무게 g [공식]
bg_lidar_h  = 42;  bg_lidar_d = 70;     // LDS-02 [공식]
bg_drop     = bg_plates[3] - bg_plates[2];   // 라즈베리파이 층을 빼면 낮아지는 높이

// ---------- 20 보조 받침 ----------
feet = [for (p = burger_foot_pts()) [bg_cx + p[0], p[1], bf_up]];   // [뒤 -y, 뒤 +y, 앞 -y, 앞 +y]
m_feet = 76;                            // 2개 무게 g (모델 부피 x PETG)

// ---------- 계산 ----------
W = [0, bg_wheel_y, 0];  Wr = [0, -bg_wheel_y, 0];  K = [bg_caster_x, 0, 0];
// 비탈에서 넘어가기 시작하는 각도: 로봇이 바닥에 닿는 세 점(a, b, q)의 평면에 서 있다가 변 a-b를 넘어감.
// 발이 떠 있어서 먼저 그만큼 기우는 것까지 들어간다 (평면이 기울어 있으므로).
function face_tip(c, a, b, q) = let(n0 = cross(b - a, q - a), n = n0 / norm(n0) * (n0[2] < 0 ? -1 : 1),
    h = (c - a) * n, u = (b - a) / norm(b - a)) atan(abs((c - h * n - a) * cross(n, u)) / h);
up_b = [c_up[0] - layer_cx + bg_cx, 0, c_up[2] - tb_top_z + bg_top_z];   // 상체 무게중심 (버거 좌표, 좌우는 0.3 안이라 0으로)
function bg_c(drop, f) = (m_up * (up_b - [0, 0, drop]) + bg_mass * bg_com + (f ? m_feet : 0) * [bg_cx, 0, 15]) / (m_up + bg_mass + (f ? m_feet : 0));
function bg_tips(drop, f) = let(c = bg_c(drop, f)) f
    ? [face_tip(c, feet[2], feet[3], W), min(face_tip(c, W, feet[1], K), face_tip(c, W, feet[3], Wr)), face_tip(c, feet[0], feet[1], K)]
    : [face_tip(c, W, Wr, K), face_tip(c, W, K, Wr), face_tip(c, W, K, Wr)];
cases = [["1. 버거 위에 그대로", 0, false], ["2. 라즈베리파이 층을 뺌", bg_drop, false],
         ["3. 그대로 + 20 보조 받침", 0, true], ["4. 층을 빼고 + 20 보조 받침", bg_drop, true]];

echo("========== 버거 예시 결과 ==========");
echo(str("상체 ", fmt(m_up / 1000), "kg = 버거 적재 한계 ", bg_payload / 1000, "kg의 ", round(m_up / bg_payload * 100), "%. 전체 ", fmt((m_up + bg_mass) / 1000), "kg, 높이 ", fmt(height - tb_top_z + bg_top_z), "mm (와플 파이 ", fmt(height), "mm)"));
for (k = cases) let(c = bg_c(k[1], k[2]), t = bg_tips(k[1], k[2]))
    echo(str(k[0], ": 무게중심 x=", fmt(c[0]), " z=", fmt(c[2]), ", 넘어가는 각도 앞 ", fmt(t[0]), "° 옆 ", fmt(t[1]), "° 뒤 ", fmt(t[2]), "°", min(t) < tip_min_deg ? str("  ← 기준 ", tip_min_deg, "° 미달") : ""));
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
    if (show_feet) translate([bg_cx, 0, 0]) for (a = [0, 180]) rotate(a) color("firebrick") burger_foot();
}
if (show_burger) translate([layer_cx - bg_cx, 0, tb_top_z - (bg_top_z - (low ? bg_drop : 0))]) burger(low ? bg_drop : 0);
