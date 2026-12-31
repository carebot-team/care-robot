// 11 몸통 시트 (옆·뒤). 출력 부품 없음
// 옆·뒤는 PP 시트 한 장을 U자로 접어 두른다 (뒤 모서리 2곳 굽힘). 앞은 10 앞면 커버.
// 시트 앞 끝은 커버 옆판 바깥에 겹친다 (커버는 앞으로 빼면 빠짐). 위아래는 커버와 같은 높이.
// 시트는 층 서포트에 케이블 타이로 묶는다 (12/29, 11b 클립을 없앰): 서포트마다 시트에 구멍 2개. 서포트와 시트 사이(약 3mm)에는 3mm 폼 양면테이프를 시트 쪽에만 붙인다.
//   1→2층 틈 4곳과 2→3층 틈 뒤쪽 2곳. 2→3층 틈 앞쪽은 어깨가 돌아 쓰지 않음. 뗄 때는 타이를 자른다. 판·서포트에는 아무것도 하지 않는다.
// 옆면에는 어깨가 앞뒤로 돌 때 05b가 지나는 자리를 위가 열린 U자 홈으로 뚫는다. 1층 오린 옆에는 통풍 홈, 뒤에는 전원 스위치 구멍.
//
// part: "sheet" = 시트 전개도 (2D, DXF로 내보냄), "asm" = 조립 자세 (3D)
// 좌표: 로봇 좌표 그대로 (base_link). 전개도: u = 왼쪽 앞 끝에서 시트를 따라 잰 길이, v = 높이 z
include <../params.scad>
use <../lib/common.scad>
use <05_shoulder.scad>
use <10_front_cover.scad>

part = "sheet";
c = fit_clear;
function l_bot(i) = i == 1 ? tb_top_z + layer_gaps[0] : l_bot(i - 1) + layer_t + layer_gaps[i - 1];
function l_top(i) = l_bot(i) + layer_t;
xf = layer_cx + layer_l / 2;
xb = layer_cx - layer_l / 2;

// ---------- 시트 ----------
sht_t   = 1.0;                       // PP 시트 두께 [가정]
sht_yin = 70.2;                      // 옆 시트 안쪽 면 |y| (커버 옆판 바깥 70 + 0.2)
sht_xfr = xf + 10;                   // 앞 끝: 커버 옆판 위에 10mm 겹침
sht_xbk = xb - 38;                   // 뒤 시트 안쪽 면 (16 서보 어댑터 커넥터 뒤 여유)
sht_r   = 30;                        // 뒤 모서리 굽힘 안쪽 반지름
sht_z0  = l_bot(1) - 2.8;            // 커버와 같음
sht_z1  = l_top(3);
// 어깨 (조립 모델과 같은 식)
sh_ax_x = xb + 2 + nucleo_size[1] + 2 + sts_l / 2 - sts_shaft_x;
sh_ax_z = l_top(2) + sh_base_t + sts_w / 2;
lb = shoulder_lift_box();            // 05b 상자 (1축 축 기준): 시트 면(|y| 70~71)을 지나는 부분이 돌며 쓰는 반지름
notch_r = max([for (x = [lb[0][0], lb[0][0] + lb[1][0]], z = [lb[0][2], lb[0][2] + lb[1][2]]) norm([x, z])]) + 1.5;
// 스위치 (뒤, 어댑터 아래) [가정] 토글 스위치 Ø12 구멍
sw_d = 12;  sw_y = 0;  sw_z = l_bot(2) - 10;
// 통풍 홈 (1층 오린 옆)
vent_x = [for (x = [xb + 46 : 8 : xb + 120]) if (min([for (p = support_xy[1], d = [-1, 1]) abs(layer_cx + p[0] + d * (support_d / 2 + 2.6) - x)]) > 5.2) x];   // 팬 옆. 타이 구멍 자리는 비움
  vent_z = [l_top(1) + 3, l_top(1) + layer_gaps[1] - 11];  vent_w = 4;

// 전개도 길이 (판 가운데 면 기준)
arc   = (sht_r + sht_t / 2) * PI / 2;
L_s   = sht_xfr - (sht_xbk + sht_r);          // 옆 곧은 부분
L_b   = 2 * (sht_yin - sht_r);                // 뒤 곧은 부분
L_all = 2 * L_s + 2 * arc + L_b;
function u_left(x) = sht_xfr - x;
function u_back(y) = L_s + arc + (sht_yin - sht_r - y);
function u_right(x) = L_s + 2 * arc + L_b + (x - (sht_xbk + sht_r));
bends = [L_s, L_s + arc, L_s + arc + L_b, L_s + 2 * arc + L_b];

// ---------- 타이 자리 ----------
tie_d  = 3.6;                         // 타이 구멍 (폭 2.5 타이)
tie_dx = support_d / 2 + 2.6;         // 서포트 가운데 → 구멍 앞뒤
// [서포트 x, |y| 부호, 높이 z]. 아래 줄은 통풍 홈 높이 가운데, 위 줄은 뒤쪽 2곳만 (팔 2축 서보가 도는 반지름 34 밖)
ties = [for (g = [1, 2], p = support_xy[g]) if (g == 1 || p[0] < 0) [layer_cx + p[0], sign(p[1]), g == 1 ? l_top(1) + 32 : l_top(2) + layer_gaps[2] / 2]];
function tie_list() = ties;
function tie_hole_d() = tie_d;
function tie_dx() = tie_dx;
function sheet_in_y() = sht_yin;
// 타이 하나 (그림용): 서포트 가운데 원점, 바깥 +y, 시트 바깥 면 yo
module tie_loop(yo) {
    translate([0, 0, -1.25]) linear_extrude(2.5) difference() {
        offset(delta = 1.2) tie_in(yo);
        tie_in(yo);
    }
}
module tie_in(yo) { hull() { circle(d = support_d, $fn = 24); translate([-tie_dx + 0.6, yo - 0.01]) square([2 * tie_dx - 1.2, 0.01]); } }
module sheet_ties() { for (t = ties) translate([t[0], t[1] * support_y, t[2]]) mirror([0, t[1] > 0 ? 0 : 1, 0]) tie_loop(sht_yin + sht_t - support_y); }

// ---------- 시트 전개도 ----------
module sheet_flat() {
    difference() {
        translate([0, sht_z0]) square([L_all, sht_z1 - sht_z0]);
        // 어깨 홈 (위가 열린 U자), 양 옆
        for (u = [u_left(sh_ax_x), u_right(sh_ax_x)]) hull() {
            translate([u, sh_ax_z]) circle(r = notch_r, $fn = 64);
            translate([u - notch_r, sht_z1]) square([2 * notch_r, 1]);
        }
        // 타이 구멍
        for (t = ties, d = [-1, 1]) translate([t[1] > 0 ? u_left(t[0] + d * tie_dx) : u_right(t[0] + d * tie_dx), t[2]]) circle(d = tie_d, $fn = 24);
        // 통풍 홈 (양 옆)
        for (x = vent_x, u = [u_left(x), u_right(x)]) hull() for (z = vent_z) translate([u, z]) circle(d = vent_w, $fn = 16);
        // 전원 스위치
        translate([u_back(sw_y), sw_z]) circle(d = sw_d, $fn = 48);
        // 굽힘 자리 표시: 위아래 끝의 작은 홈
        for (u = bends, z = [sht_z0, sht_z1]) translate([u, z]) circle(d = 2, $fn = 12);
    }
}

// ---------- 조립 자세 (3D) ----------
module sheet_piece(u0, u1) { linear_extrude(sht_t) intersection() { sheet_flat(); translate([u0, -1]) square([u1 - u0, 1000]); } }
module sheet_3d() {
    // 전개도 (u, z, 두께 w)를 옆·뒤 곧은 부분 자리로 옮김. 굽힘 부분은 따로 원호로
    multmatrix([[-1, 0, 0, sht_xfr], [0, 0, 1, sht_yin], [0, 1, 0, 0]]) sheet_piece(0, L_s);                                   // 왼쪽
    multmatrix([[0, 0, -1, sht_xbk], [-1, 0, 0, L_s + arc + sht_yin - sht_r], [0, 1, 0, 0]]) sheet_piece(L_s + arc, L_s + arc + L_b);   // 뒤
    multmatrix([[1, 0, 0, sht_xbk + sht_r - (L_s + 2 * arc + L_b)], [0, 0, -1, -sht_yin], [0, 1, 0, 0]]) sheet_piece(L_s + 2 * arc + L_b, L_all);   // 오른쪽
    for (s = [-1, 1]) mirror([0, s > 0 ? 0 : 1, 0])
        translate([sht_xbk + sht_r, sht_yin - sht_r, sht_z0]) rotate([0, 0, 90]) rotate_extrude(angle = 90, $fn = 24)
            translate([sht_r, 0]) square([sht_t, sht_z1 - sht_z0]);
}

// 조립 모델용 상자: 옆 3개(어깨 홈 앞·뒤·아래) x 2, 뒤 1개
function sheet_boxes() = concat(
    [for (s = [-1, 1]) each [
        [[sh_ax_x + notch_r, s > 0 ? sht_yin : -sht_yin - sht_t, sht_z0], [sht_xfr - sh_ax_x - notch_r, sht_t, sht_z1 - sht_z0]],
        [[sht_xbk + sht_r, s > 0 ? sht_yin : -sht_yin - sht_t, sht_z0], [sh_ax_x - notch_r - sht_xbk - sht_r, sht_t, sht_z1 - sht_z0]],
        [[sh_ax_x - notch_r, s > 0 ? sht_yin : -sht_yin - sht_t, sht_z0], [2 * notch_r, sht_t, sh_ax_z - notch_r - sht_z0]]]],
    [[[sht_xbk - sht_t, -(sht_yin - sht_r), sht_z0], [sht_t, 2 * (sht_yin - sht_r), sht_z1 - sht_z0]]]);
function sheet_outer_y() = sht_yin + sht_t;
function sheet_z() = [sht_z0, sht_z1];
function sheet_notch() = [sh_ax_x, sh_ax_z, notch_r];
function sheet_size() = [L_all, sht_z1 - sht_z0];

assert(sh_ax_z + notch_r < sht_z1 + notch_r, "11 어깨 홈 계산 오류");
for (t = ties, d = [-1, 1]) let(x = t[0] + d * tie_dx) {
    assert(norm([x - sh_ax_x, t[2] - sh_ax_z]) > notch_r + 4, "11 타이 구멍이 어깨 홈에 너무 가깝습니다");
    for (v = vent_x) assert(abs(x - v) > 5 || t[2] < vent_z[0] - 6 || t[2] > vent_z[1] + 4, "11 타이 구멍이 통풍 홈에 닿습니다");
}

if (part == "sheet") translate([0, -sht_z0]) sheet_flat();
else { color("white", 0.5) sheet_3d(); color("silver") sheet_ties(); }
echo(str("11 몸통 시트: 전개 ", round(L_all), " x ", sht_z1 - sht_z0, "mm, PP ", sht_t, "mm. 굽힘 자리 u = ", [for (b = bends) round(b * 10) / 10],
         " / 어깨 홈 반지름 ", round(notch_r * 10) / 10, " / 케이블 타이 ", len(ties), "개 + 3mm 폼 테이프"));
