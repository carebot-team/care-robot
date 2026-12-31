// 01 오린 스페이서 (PLA. 열에 휘면 이것만 PETG로)
// 와플 플레이트 위에 놓고, 오린 개발 키트를 구멍 뚫기·접착 없이 모서리 턱으로 잡는다.
// 방향 (12/31 사진): 단자가 몰린 긴 변이 뒤(부품 −y = 로봇 뒤), DC 잭 쪽이 로봇 왼쪽(부품 −x), 40핀 쪽이 오른쪽.
// 12mm 벨크로 끈 하나를 앞뒤로 두른다. 팬 날개를 피해 덮개의 평평한 띠(DC 잭 쪽 끝에서 14~26mm)를 지나고, 막는 단자는 안 쓰는 DP뿐이다. 키트에는 아무것도 붙이지 않는다.
// 바닥은 와플 플레이트에 M3 볼트로 고정: 볼트는 플레이트 아래에서 올라오고, 너트는 바닥판 윗면 긴 홈 모양 자리에 묻힌다.
include <../params.scad>
use <../lib/common.scad>
use <../lib/dummies.scad>

show_dummy = false;  // true로 바꾸면 오린 더미를 함께 보여 준다 (출력 전 false)

floor_t   = 4;       // 바닥 두께 (너트 홈 2.6mm 뒤 1.4mm 남음)
lip_h     = 8;       // 모서리 턱 높이 (키트 바닥판만 잡는다)
lip_len   = 12;      // 모서리 턱 한쪽 길이. 단자가 있는 뒤쪽은 낮은 턱(port_lip_h)만 둔다
port_lip_h = 2.5;    // 뒤쪽 턱 높이: 단자 아래 6.5 − 플러그 처짐 3.5보다 낮게
strap_w   = 14;      // 벨크로 끈 자리 폭 (12mm 끈 기준)
strap_x   = -(orin_l / 2 - 20);   // 끈 가운데: DC 잭 쪽 끝에서 20mm [사진 12/31]
strap_t   = 3;       // 끈 구멍 높이
margin    = 3;       // 키트 외곽에서 바닥판 끝까지 (조립에서 좌우): 턱 벽 2.4 + 0.6
margin_w  = 6;       // 짧은 쪽(조립에서 앞뒤) 여유: 끈 고리 자리

in_l  = orin_l + 2 * loose_clear;   // 키트가 들어갈 안쪽 크기
in_w  = orin_w + 2 * loose_clear;
out_l = in_l + 2 * margin;
out_w = in_w + 2 * margin_w;

// 와플 플레이트 고정: 키트 아래 4곳. 조립에서 스페이서 x(긴 쪽) = 로봇 y, 스페이서 y = 로봇 x.
// (12/28) 큰 구멍 [±21, ±42]에 맞춤 (층 가운데 기준). 스페이서는 층 앞쪽으로 붙여, 뒤로 나가는 플러그가 꺾일 자리를 남긴다 (12/31). 긴 홈 2mm는 오차용.
// 볼트는 판 아래에서 올라오고, 너트는 바닥판 윗면의 긴 홈 모양 자리에 들어가 돌지 않는다. 머리 쪽에 와셔 2장 + M3x14면 끝이 바닥판 윗면과 같다 (M3x16은 2.5 넘게 나와 키트 바닥에 닿을 수 있음).
sp_cx = layer_l / 2 - 5 - out_w / 2;    // 스페이서 가운데 (층 가운데 기준 앞뒤, 앞 끝에서 5 띄움: 10b 받침 뒤 끝 −4를 비킴)
fslot = 2;                              // 긴 홈 길이
fasteners = [for (x = [-21, 21], s = [-1, 1]) [s * 42, x - sp_cx]];
function orin_spacer_fix() = [for (x = [-21, 21], s = [-1, 1]) [x, s * 42]];
function orin_spacer_cx() = sp_cx;
function orin_spacer_size() = [out_l, out_w, floor_t];   // 조립용 (스페이서 좌표)

module corner_lip() {
    // 안쪽 모서리가 원점, 바깥으로 L자
    translate([-wall, -wall, 0]) cube([lip_len + wall, wall, lip_h]);
    translate([-wall, -wall, 0]) cube([wall, lip_len + wall, lip_h]);
}

module orin_spacer() {
    difference() {
        union() {
            rounded_box([out_l, out_w, floor_t], r = 4);
            // 앞쪽 모서리 턱 2개 (L자)
            for (sx = [-1, 1]) translate([sx * in_l / 2, in_w / 2, floor_t])
                mirror([sx > 0 ? 1 : 0, 0, 0]) mirror([0, 1, 0]) corner_lip();
            // 뒤쪽 (단자 쪽): 옆 턱은 좌우만 막고, 뒤는 플러그 아래로 지나는 낮은 턱
            for (sx = [-1, 1]) translate([sx * (in_l / 2 + wall / 2) - wall / 2, -in_w / 2, floor_t]) cube([wall, lip_len, lip_h]);
            for (e = [[-in_l / 2 - wall, strap_x - strap_w / 2 - wall], [strap_x + strap_w / 2 + wall, in_l / 2 + wall]])
                translate([e[0], -in_w / 2 - wall, floor_t]) cube([e[1] - e[0], wall, port_lip_h]);
            // 끈 고리: 앞뒤에 다리 두 개 + 윗판 (끈은 앞뒤로 지남)
            for (sy = [-1, 1])
                translate([strap_x, sy * (in_w / 2 + margin_w / 2), floor_t])
                    difference() {
                        translate([-(strap_w + 2 * wall) / 2, -margin_w / 2, 0])
                            cube([strap_w + 2 * wall, margin_w, strap_t + 2]);
                        translate([-strap_w / 2, -margin_w, 0]) cube([strap_w, 2 * margin_w, strap_t]);
                    }
        }
        // 와플 플레이트 볼트 구멍 + 윗면 너트 홈
        for (p = fasteners) translate([p[0], p[1], 0]) rotate([0, 0, 90]) {
            slot(m3_hole, fslot);
            translate([0, 0, floor_t - m3_nut_h - 0.2]) linear_extrude(10)
                hull() for (s = [-1, 1]) translate([s * fslot / 2, 0]) circle(d = (m3_nut_af + fit_clear) / cos(30), $fn = 6);
        }
        // 통풍·무게 줄이기 창 (키트 아래 가운데)
        for (i = [-1 : 1])  // 너트 자리와 겹치지 않게 가운데 3줄만
            translate([i * 14, 0, 0]) hull() {
                translate([0, -in_w / 2 + 18, 0]) hole(8);
                translate([0,  in_w / 2 - 18, 0]) hole(8);
            }
    }
}

assert(max([for (p = fasteners) abs(p[1])]) + fslot / 2 + m3_nut_af < in_w / 2, "01 긴 홈이 키트 밖으로 나갑니다");
assert(margin >= wall + 0.5, "01 긴 쪽 여유가 턱 벽보다 작습니다");
assert(port_lip_h <= orin_port_z - orin_plug_drop, "01 뒤쪽 턱이 오린 플러그를 막습니다");
assert(strap_x - strap_w / 2 > -in_l / 2 + lip_len, "01 끈 자리가 모서리 턱과 겹칩니다");

orin_spacer();
echo(str("01 오린 스페이서: ", out_l, " x ", out_w, "mm, 판 고정 M3x14 + 와셔 2장씩 + 너트 4개 (끈 고리가 치우친 쪽이 로봇 왼쪽, 볼트가 치우친 쪽이 뒤)"));
if (show_dummy) translate([0, 0, floor_t]) dummy_orin();
