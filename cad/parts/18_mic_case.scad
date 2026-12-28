// 18 XVF3800 케이스 아랫판 (PETG) + 18b 스페이서 4개: 마이크를 4층에 바로 고정하고 스피커 선을 뺀다.
// 산 케이스(위·아래 두 쪽, 끼워 맞춤)에는 스피커 JST 선이 나갈 구멍이 없어서, 아랫판만 Seeed 공식 3D 파일로 다시 출력한다.
//   위 케이스(마이크 구멍, LED 링, 뮤트 버튼, USB-C·3.5mm 잭 창)는 산 것을 그대로 쓴다.
// 바꾼 점 (Seeed 아랫판 대비):
//   - 바닥에 스피커 JST 플러그가 지나가는 구멍 (JST 바로 아래). 플러그를 밖에서 넣어 보드에 꽂고 닫는다.
//   - 고무발 자리 대신 M3 고정 4곳: 바닥 x 긴 홈 + 안쪽 너트 칸. 4층 판 아래에서 M3x20, 판과 바닥 사이에 18b 스페이서.
//   - 위 케이스와 끼우는 턱: Seeed 턱은 틈이 0.1mm, 걸쇠 두께가 0.5mm라 FDM으로는 안 들어가거나 부러짐.
//     턱 바깥을 fit_clear만큼 줄이고 안쪽으로 두껍게, 걸쇠 6개는 바닥에서 세운 0.8mm 판으로 다시 그림 (여유 두 벌이 여기에 적용됨).
//   - 바닥과 보드 아랫면 부품(가장 낮은 JST −6.7) 사이가 4.4mm라 너트(2.4)를 바닥 위에 그냥 둔다.
// 방향: USB-C·잭 창이 뒤(−x), 뮤트 버튼이 왼쪽(+y). JST 선은 바닥 구멍에서 스페이서 틈(6mm)으로 나와 옆으로.
// 이 파일은 cad/vendor/xvf3800_case_down.stl이 있어야 한다: python cad/tools/fetch_xvf_case.py (Seeed 파일은 저장소에 넣지 않음)
// 좌표 둘: STEP 좌표(x, y 위, z = 포트 쪽)로 고친 뒤, 조립은 "케이스 가운데 · 4층 윗면" 원점(x 앞, y 왼쪽, z 위)으로 옮긴다.
include <../params.scad>
use <../lib/common.scad>

part = "print";      // "print" = 아랫판 + 스페이서 4개, "asm" = 조립 자세 (위 케이스 포함), "down" = 아랫판만 STEP 좌표로 (끼움 검사용)

c = fit_clear;
V = "../vendor/";
floor_y0 = -13.2;            // 아랫판 바깥 바닥 (STEP y). 그 아래 −14.6까지는 고무발
floor_t  = 2.0;              // 바닥 두께 [STEP 단면]
comp_y   = -6.74;            // 보드 아랫면 부품 가장 낮은 곳 (JST) [보드 STEP, 보드 윗면 y≈0]
jst_hole = [9, 9];           // PH 2핀 플러그(6 x 4.5)가 어느 방향이든 지나가게
// 고정 4곳 (조립 좌표 [x, y], 케이스 가운데 기준). 4층 큰 구멍 [-21, ±42], [-49, ±6] (케이스 가운데는 층 가운데에서 22.2 뒤)
mount_pts = [[1.2, 42], [1.2, -42], [-26.8, 6], [-26.8, -6]];
slot_l   = 2;               // 긴 홈 (오차용)
boss_wall = 1.6;
nut_w    = (m3_nut_af + c) / cos(30);   // 너트 꼭짓점 지름
boss_h   = m3_nut_h + 0.8;  // 너트 칸 높이 (바닥 윗면 위)
sp_d     = 10;              // 18b 스페이서 지름
// 위 케이스와 끼우는 자리 [STEP 1-up/1-down 단면, 반지름과 y]
seam_y   = -9.2;            // 위·아래가 만나는 면
up_lip_r = 53.0;            // 위 케이스 아래 끝 안쪽 (아랫판 턱이 들어감)
up_in_r  = 52.0;            // 그 위 안쪽 (걸쇠가 지나감)
up_ledge = -5.6;            // 걸쇠가 걸리는 턱 높이
lip_top  = -7.9;            // 턱 윗끝 (위 케이스 −7.6보다 0.3 아래)
port_gaps = [[90, 12], [270, 14]];   // 턱을 끊는 곳 [각도, 폭] (Seeed 턱이 끊긴 폭 8~9°보다 넓게)
lip_ri   = 51.2;            // 턱 안쪽 (보드 반지름 50 바깥)
snap_as  = [45 : 60 : 345]; // 걸쇠 각도 (STEP x → z)
snap_a   = 6.5;             // 걸쇠 폭 (각도, 약 6mm)
snap_t   = 0.8;             // 걸쇠 두께 (노즐 2줄)
snap_h   = 0.7 - fit_clear; // 턱에 걸리는 깊이

// 조립 좌표 [x, y] → STEP [x, z]: 포트(STEP +z)가 뒤(−x), STEP −x(뮤트)가 왼쪽(+y)
function to_step(p) = [-p[1], -p[0]];
module step_to_asm() { translate([0, 0, xvf_mount_h - floor_y0]) rotate([0, 0, -90]) rotate([90, 0, 0]) children(); }
module up_y() { rotate([-90, 0, 0]) children(); }   // 부품 z → STEP y

function mic_case_r() = xvf_case_d / 2;
function mic_case_z0() = xvf_mount_h;              // 케이스 바닥 (4층 윗면 위)
function mic_case_top() = xvf_mount_h + xvf_case_h;
function mic_jst_asm() = [-xvf_jst[1], -xvf_jst[0]];   // JST 구멍 (조립 좌표)
function mic_mount_pts() = mount_pts;

// 단면 [반지름, y]을 케이스 축 둘레로 각도 a0 ± w/2만큼 돌림 (STEP 좌표)
module ring_y(a0, w) { rotate([0, -a0 + w / 2, 0]) rotate([-90, 0, 0]) mirror([0, 1, 0]) rotate_extrude(angle = w, $fn = 180) children(); }
module snap_profile() {
    ro = up_in_r - fit_clear;
    polygon([[ro - snap_t, floor_y0 + floor_t - 0.1], [ro, floor_y0 + floor_t - 0.1], [ro, up_ledge - 0.2],
             [up_in_r + snap_h, up_ledge + fit_clear + snap_h - 0.1], [up_in_r + snap_h, up_ledge + 0.8], [ro - 0.2, -4.2], [ro - snap_t, -4.2]]);
}
module foot_ring(h) { difference() { cylinder(r = 48, h = h, $fn = 90); translate([0, 0, -1]) cylinder(r = 40, h = h + 2, $fn = 90); } }
// Seeed 아랫판 (고무발 빼고) + 끼우는 자리 다시 그림
module seeed_down() {
    difference() {
        intersection() {
            import(str(V, "xvf3800_case_down.stl"), convexity = 6);
            translate([-70, floor_y0, -70]) cube([140, 20, 140]);
        }
        // 턱 바깥을 줄이고, 턱 위(원래 걸쇠)는 없앰
        translate([0, seam_y, 0]) up_y() difference() { cylinder(r = 60, h = 20); translate([0, 0, -1]) cylinder(r = up_lip_r - fit_clear, h = 22, $fn = 180); }
        translate([0, lip_top, 0]) up_y() difference() { cylinder(r = 60, h = 20); translate([0, 0, -1]) cylinder(r = 50.5, h = 22, $fn = 180); }
        // 걸쇠가 안쪽으로 휠 자리
        for (a = snap_as) ring_y(a, snap_a + 5) translate([50.2, floor_y0 + floor_t]) square([2.1, 10]);
        for (a = snap_as) ring_y(a, snap_a + 5) translate([50.2, seam_y]) square([4, 10]);
        for (a = port_gaps) ring_y(a[0], a[1]) translate([50.2, seam_y]) square([4, 10]);
    }
    translate([0, floor_y0, 0]) up_y() foot_ring(0.8);   // 고무발 자리를 메움 (원본에서 따로 떨어진 조각)
    // 턱 안쪽 보강 (걸쇠 사이 40°. 걸쇠 양옆 ±7°에는 위 케이스 안내 리브가 있어 비움. 포트 창 쪽 턱이 끊긴 곳은 그대로 비움)
    intersection() {
        difference() {
            for (a = snap_as) ring_y(a + 30, 40) translate([lip_ri, seam_y - 1.5]) square([up_lip_r - fit_clear - lip_ri, lip_top - seam_y + 1.5]);
            for (a = port_gaps) ring_y(a[0], a[1]) translate([lip_ri - 1, seam_y]) square([4, 10]);
        }
        translate([-70, floor_y0, -70]) cube([140, 20, 140]);
    }
    for (a = snap_as) ring_y(a, snap_a) snap_profile();
}

module case_down() {
    difference() {
        union() {
            seeed_down();
            // 너트 칸 벽 (바닥 윗면 위, x 긴 홈을 따라)
            for (p = mount_pts) let(q = to_step(p)) translate([q[0], floor_y0 + floor_t - 0.01, q[1]]) up_y()
                hull() for (d = [-1, 1] * slot_l / 2) translate([0, d, 0]) cylinder(d = nut_w + 2 * boss_wall, h = boss_h, $fn = 6);
        }
        for (p = mount_pts) let(q = to_step(p)) translate([q[0], floor_y0, q[1]]) up_y() {
            // M3 긴 홈 (조립 x = STEP −z = 부품 +y)
            hull() for (d = [-1, 1] * slot_l / 2) translate([0, d, -1]) cylinder(d = m3_hole, h = floor_t + 2, $fn = 20);
            // 너트 칸 (바닥 위)
            hull() for (d = [-1, 1] * slot_l / 2) translate([0, d, floor_t]) cylinder(d = nut_w, h = 10, $fn = 6);
        }
        // JST 플러그 구멍
        translate([xvf_jst[0], floor_y0 - 1, xvf_jst[1]]) up_y()
            linear_extrude(12) offset(r = 1.5) square(jst_hole - [3, 3], center = true);
    }
}

module case_up() { import(str(V, "xvf3800_case_up.stl"), convexity = 6); }

module mic_spacer() { difference() { cylinder(d = sp_d, h = xvf_mount_h, $fn = 32); translate([0, 0, -1]) cylinder(d = m3_hole, h = xvf_mount_h + 2, $fn = 20); } }

// 조립: 케이스 가운데 · 4층 윗면 원점
module mic_case_assembled(up = true) {
    color("khaki") step_to_asm() case_down();
    if (up) color("dimgray") step_to_asm() case_up();
    color("khaki") for (p = mount_pts) translate([p[0], p[1], 0]) mic_spacer();
}
// vendor 파일 없이 볼 때 (assembly 기본): 원통 + 스페이서
module mic_case_simple() {
    color("dimgray") translate([0, 0, xvf_mount_h]) cylinder(d = xvf_case_d, h = xvf_case_h, $fn = 90);
    color("khaki") for (p = mount_pts) translate([p[0], p[1], 0]) mic_spacer();
}

assert(floor_y0 + floor_t + boss_h < comp_y - 1, "18 너트 칸이 보드 아랫면 부품에 닿습니다");
assert(min([for (p = mount_pts) norm(p - mic_jst_asm())]) > sp_d / 2 + jst_hole[0] / 2 + 4, "18 스페이서가 JST 구멍에 너무 가깝습니다");
assert(max([for (p = mount_pts) norm(p) + slot_l / 2 + nut_w / 2 + boss_wall]) < xvf_case_d / 2 - 4, "18 고정 자리가 케이스 가장자리에 걸립니다");

if (part == "print") {
    // 아랫판: 바깥 바닥이 아래 (Seeed와 같은 방향)
    translate([0, 0, -floor_y0]) rotate([90, 0, 0]) case_down();
    for (i = [0 : 3]) translate([75, (i - 1.5) * 14, 0]) mic_spacer();
} else if (part == "down") case_down();
else mic_case_assembled();

echo(str("18 XVF3800 케이스 아랫판: Ø", xvf_case_d, " (Seeed 아랫판 + JST 구멍 + M3 고정 4곳), 18b 스페이서 Ø", sp_d, " x ", xvf_mount_h, " 4개, M3x20 + 너트 4개 (4층 판 아래에서)"));
