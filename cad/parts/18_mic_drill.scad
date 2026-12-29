// 18 산 XVF3800 케이스 바닥 구멍 본 (출력 부품 아님. 종이에 1:1로 뽑아 대고 뚫는다)
// 12/29: 아랫판을 새로 출력하던 것을 없애고 산 케이스 바닥(두께 2)에 직접 구멍을 뚫는다.
//   M3 구멍 4개: 드릴 3.2. 4층 판의 기존 큰 구멍 자리와 같다.  선 구멍 1개: 9 (스피커 JST PH 2핀 플러그가 지남).
// 순서: 케이스를 열어 보드를 먼저 꺼냄 → 본을 바닥 바깥에 붙이고 송곳으로 자리 표시 → 2mm로 먼저 뚫고 3.2로 넓힘.
// 조립: 안쪽에서 M3x20을 아래로 꽂고 바깥에서 너트로 조임 → 너트 1 + 와셔 2를 더 끼워 5.8 띄움 → 4층 판 구멍에 넣고 아래에서 와셔 없이 너트.
//   나사 머리는 높이 3 이하 (바닥 윗면에서 보드 아랫면 부품까지 4.4 [보드 STEP], 실물에서 확인).
// 본은 바닥을 바깥(아래)에서 본 모습. 위쪽 = USB 포트가 있는 쪽 = 로봇 뒤.
// part: "sheet" = 1:1 2D 본, "asm" = 3D 확인
include <../params.scad>
use <../lib/fixing.scad>
part = "sheet";
jst_d = 9;
floor_t = 2.0;  comp_gap = 4.4;  head_h = 3;     // [STEP]
// 로봇 좌표 [x 앞, y 왼쪽] → 아래에서 올려다본 종이 [오른쪽, 위]: 위 = 뒤(−x), 오른쪽 = 로봇 오른쪽(−y)
function paper(p) = [-p[1], -p[0]];
function drill_pts() = [for (p = mic_mount_pts()) paper(p)];
module cross(d) { difference() { circle(d = d, $fn = 48); circle(d = d - 0.4, $fn = 48); } for (a = [0, 90]) rotate(a) square([d + 4, 0.2], center = true); }
module template() {
    difference() { circle(d = xvf_case_d, $fn = 180); circle(d = xvf_case_d - 0.5, $fn = 180); }
    for (a = [0, 90]) rotate(a) difference() { square([xvf_case_d, 0.2], center = true); square([xvf_case_d - 12, 1], center = true); }
    for (p = drill_pts()) translate(p) { cross(m3_hole); translate([0, -7]) text("3.2", size = 3, halign = "center"); }
    translate(paper(mic_jst_asm())) { cross(jst_d); translate([0, -11]) text("9", size = 3, halign = "center"); }
    translate([0, xvf_case_d / 2 + 3]) text("USB (rear)", size = 5, halign = "center");
    translate([0, -xvf_case_d / 2 - 14]) { difference() { translate([-25, 0]) square([50, 3]); translate([-24.7, 0.3]) square([49.4, 2.4]); } translate([0, 5]) text("50 mm", size = 4, halign = "center"); }
    translate([0, -10]) text("BOTTOM VIEW", size = 4, halign = "center");
}
assert(head_h < comp_gap - 1, "18 나사 머리가 보드 아랫면 부품에 닿습니다");
assert(min([for (p = mic_mount_pts()) norm(p - mic_jst_asm())]) > 3.2 + jst_d / 2 + 3, "18 너트가 선 구멍에 너무 가깝습니다");
assert(max([for (p = mic_mount_pts()) norm(p)]) + 3.5 < xvf_case_d / 2 - 4, "18 구멍이 케이스 가장자리에 걸립니다");
if (part == "sheet") template();
else mic_case_simple();
echo(str("18 구멍 본: M3 ", drill_pts(), ", 선 구멍 Ø", jst_d, " ", paper(mic_jst_asm()), " (케이스 가운데 기준, 바닥을 아래에서 보고 포트가 위)"));
