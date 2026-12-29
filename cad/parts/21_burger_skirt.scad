// 21 버거 둘레 시트 2장 (검은 PP 1mm, 직접 자름) + 고정 클립 6개 (11b와 같은 부품)
// 버거의 OpenCR 층과 라즈베리파이 층을 가린다. 앞·뒤 두 장으로 나누어 뒤쪽 장만 떼면 보드와 단자에 손이 닿는다.
// - 클립은 버거에 원래 있는 서포트 6개에 옆에서 눌러 끼운다. 버거 판·서포트에는 구멍도 접착도 없다.
//   3층(라즈베리파이 층) 앞 2개, 3층 옆 2개(두 장이 겹치는 자리, 나사 하나로 같이 조임), 2층(OpenCR 층) 옆 2개.
//   뒤 서포트는 라즈베리파이 받침과 붙어 있어 쓰지 않는다. 뒤쪽 장의 나사 4개를 풀면 빠진다.
// - 옆 창: 랜선·전원선이 지나는 자리이자 통풍구. 라즈베리파이 단자가 어느 쪽인지 실물을 본 뒤 필요 없는 쪽은 안 뚫어도 된다.
// - 아래 끝은 바퀴(윗면 66) 위, 위 끝은 버거 윗판 윗면. 라이다는 그 위라 가리지 않는다.
// 좌표: 버거 base_link. part: "clip" = 클립 출력 배치 6개, "sheet" = 전개도 2장 (2D), "asm" = 조립 자세
include <../params.scad>
use <11_body_sheet.scad>

part  = "clip";
sk_t  = 1.0;                                // PP 시트 두께 [가정]
sk_in = clip_pad_y() + 64;                  // 안쪽 면: 판 가운데에서 앞뒤·좌우 같은 거리 (옆·앞 서포트 중심이 모두 64)
sk_r  = 30;                                 // 모서리 안쪽 반지름 (11 시트와 같음)
sk_z  = [2 * bg_wheel_r + 6, bg_top_z];     // 아래·위 끝
s_h   = sk_in - sk_r;                       // 곧은 부분 반 길이
arc   = (sk_r + sk_t / 2) * PI / 2;
cut_f = 10;  cut_b = 21;                    // 앞 장 뒤 끝, 뒤 장 앞 끝 (판 가운데 기준 x). 겹침 = 11
win_x = [-52, -12];  win_z = [109, 135];    // 옆 창 (x는 판 가운데 기준)
g3 = bg_plates[2] + layer_t;                // 3층 아랫면 틈의 바닥 (라즈베리파이 층)
g2 = bg_plates[2];                          // 2층 틈의 천장
// 버거 서포트 [공식 모델, 실물에서 자리 확인]: [바깥 방향 "x"/"y", 부호, 나란한 방향 자리, 블록 방향, 클립 아래 z]
clips = [for (s = [-1, 1]) each [["x", s, 24, 1, g3 + 0.3], ["y", s, 24, -1, g3 + 0.3], ["y", s, -24, -1, g2 - 0.3 - clip_height()]]];
function along(c) = c[2] + c[3] * clip_screw_x();          // 나사 자리 (시트 면을 따라)
function hz(c) = c[4] + clip_height() / 2;

module ring(h) { linear_extrude(h) difference() { offset(sk_r + sk_t) square(2 * s_h, center = true); offset(sk_r) square(2 * s_h, center = true); } }
module sheet_ring() {
    difference() {
        translate([0, 0, sk_z[0]]) ring(sk_z[1] - sk_z[0]);
        for (c = clips) if (c[0] == "x") translate([sk_in, c[1] * along(c), hz(c)]) rotate([0, 90, 0]) cylinder(d = 3.4, h = 10, center = true, $fn = 24);
                        else translate([along(c), c[1] * sk_in, hz(c)]) rotate([90, 0, 0]) cylinder(d = 3.4, h = 10, center = true, $fn = 24);
        hull() for (x = win_x, z = win_z, s = [-1, 1]) let(r = 13) translate([x + (x < -32 ? r : -r), 0, z + (z < 122 ? r : -r)]) rotate([90, 0, 0]) cylinder(r = r, h = 300, center = true, $fn = 48);
    }
}
module skirt_3d() { sheet_ring(); }
module skirt_clip(c) {
    if (c[0] == "x") multmatrix([[0, 1, 0, 64], [c[1] * c[3], 0, 0, c[1] * c[2]], [0, 0, 1, c[4]]]) sheet_clip();
    else multmatrix([[c[3], 0, 0, c[2]], [0, c[1], 0, c[1] * 64], [0, 0, 1, c[4]]]) sheet_clip();
}
module skirt_clips() { for (c = clips) skirt_clip(c); }

// 전개도: u = 앞(뒤) 가운데에서 시트를 따라 잰 길이, v = 높이
function u_side(x, front) = s_h + arc + (front ? s_h - x : s_h + x);
module flat(front) {
    L = u_side(front ? cut_f : cut_b, front);
    difference() {
        translate([-L, sk_z[0]]) square([2 * L, sk_z[1] - sk_z[0]]);
        for (c = clips) if (c[0] == "x") { if (front) translate([c[1] * along(c), hz(c)]) circle(d = 3.4, $fn = 24); }
                        else if (front ? along(c) > cut_f : along(c) < cut_b) translate([c[1] * u_side(along(c), front), hz(c)]) circle(d = 3.4, $fn = 24);
        if (!front) for (s = [-1, 1]) hull() for (x = win_x, z = win_z) translate([s * u_side(x + (x < -32 ? 13 : -13), false), z + (z < 122 ? 13 : -13)]) circle(r = 13, $fn = 48);
        for (s = [-1, 1], u = [s_h, s_h + arc], z = sk_z) translate([s * u, z]) circle(d = 2, $fn = 12);   // 굽힘 자리 표시
    }
}
echo(str("21 버거 둘레 시트: 앞 ", round(2 * u_side(cut_f, true)), " x ", sk_z[1] - sk_z[0], "mm, 뒤 ", round(2 * u_side(cut_b, false)), " x ", sk_z[1] - sk_z[0],
         "mm, PP ", sk_t, "mm (A3 한 장에 두 장). 클립 6개, M3x10 + 너트 6개"));
for (c = clips) if (c[0] == "y" && c[2] > 0) assert(along(c) > cut_f + 4 && along(c) < cut_b - 4, "21 겹침 자리에 나사 구멍이 안 들어갑니다");
if (part == "clip") for (i = [0 : 5]) translate([(i % 3) * 30, floor(i / 3) * 25, 0]) sheet_clip();
else if (part == "sheet") { translate([0, -sk_z[0]]) flat(true); translate([0, 15]) flat(false); }
else translate([bg_cx, 0, 0]) { color([0.1, 0.1, 0.1]) skirt_3d(); color("khaki") skirt_clips(); }
