// 13 배터리 클립 (PLA) 4개: 1층 배터리 2개(MT-65, LB-012)를 좌우에서 잡고 벨크로 끈을 건다.
// 1층은 앞뒤로 빈틈이 2mm뿐이고(MT-65 뒤 → LB-012 → 퓨즈함 → 앞 끝), MT-65 위는 2층 판까지 3mm라 바닥판·칸막이를 둘 수 없다.
// 그래서 배터리는 판 위에 바로 놓고, 판 옆 끝(|y| 64)에 C자로 끼우는 클립이 좌우 턱이 된다. 판에는 구멍·접착 없음.
//   (12/28 고침) 옆 끝에는 귀가 가운데에서 7~29에 있고 43부터 모서리가 잘려 있어, 클립은 그 사이(29~43)에만 문다.
// - 끈: 12mm 벨크로 끈이 배터리 윗면을 가로질러 양쪽 클립의 창을 지나 바깥에서 되접혀 붙는다.
//   끈이 당기면 클립이 안쪽 위로 돌려 하는데, C자 위턱(판 윗면)과 아래턱(판 아랫면)이 판을 물어 버틴다.
// - 앞뒤(x): MT-65 뒤는 09 허브 거치대 날개, 배터리끼리·퓨즈함은 2mm 틈, 앞은 10b 받침이 막는다. 나머지는 끈 마찰.
// - MT용(턱 안쪽 |y| 53)과 LB용(|y| 44.5, LB-012가 좁아서 턱이 두꺼움) 두 가지, 각각 L·R(거울).
// 좌표: 원점 = 클립 x 가운데 · 로봇 가운데(y 0) · 1층 윗면, x 앞, y 왼쪽(+y 쪽 클립), z 위
include <../params.scad>

part = "print";      // "print" = 출력 배치 4개, "asm" = 1층에 놓은 자세
show_dummy = false;

pe     = layer_w / 2;          // 판 옆 끝 |y| [공식 모델 64, 실측 63.85]
pt     = layer_t + fit_clear;  // 판 두께 + 여유 (C 입 높이)
back_t = 2.4;                  // C 등 두께
jaw_t  = 3;                    // 아래턱 두께 (라이다 윗면 141까지 8mm 남음)
jaw_in = 8;                    // 아래턱이 판 아래로 들어가는 길이
wall_h = 12;                   // 턱 높이 (판 윗면 위)
strap_w = 13;  strap_t = 3;  strap_z = 3;   // 끈 창 (12mm 끈)
clip_cx = 36;                  // 클립 가운데 (층 가운데에서 앞뒤로). 귀와 잘린 모서리 사이
clip_l = 13;                   // 판을 무는 길이 (29.5~42.5)
wall_l = strap_w + 2 * 2.5;    // 판 위 턱 길이. 바깥(모서리) 쪽으로 더 나감
wall_x0 = -clip_l / 2;
yo     = pe + back_t;          // 클립 바깥 면

mt_yin = mt65_size[1] / 2 + 0.5;    // MT-65 옆면 + 0.5
lb_yin = lb012_size[0] / 2 + 0.5;   // LB-012(눕힘, 긴 변 = y) 옆면 + 0.5

// 조립용: 클립 x 가운데. MT용은 뒤쪽, LB용은 앞쪽
function bclip_x(xb) = [xb + layer_l / 2 - clip_cx, xb + layer_l / 2 + clip_cx];
function bclip_dir() = [-1, 1];   // 턱이 더 나가는 쪽
function bclip_yin() = [mt_yin, lb_yin];
// 조립 겹침 검사용 상자 3개 (+y 쪽, 클립 좌표): 턱(판 위), C 등, 아래턱
function bclip_boxes(yin) = [
    [[wall_x0, yin, 0], [wall_l, yo - yin, wall_h]],
    [[-clip_l / 2, pe, -pt], [clip_l, back_t, pt]],
    [[-clip_l / 2, pe - jaw_in, -pt - jaw_t], [clip_l, jaw_in + back_t, jaw_t]]];

// +y 쪽 클립 하나 (yin = 턱 안쪽 면 |y|)
module battery_clip(yin) {
    difference() {
        union() {
            translate([-clip_l / 2, 0, 0]) rotate([90, 0, 90]) linear_extrude(clip_l)
                polygon([
                    [yin, 0], [yin, wall_h - 1], [yin + 1, wall_h],          // 턱 안쪽 위 모서리 살짝 깎음
                    [yo, wall_h], [yo, -pt - jaw_t],
                    [pe - jaw_in, -pt - jaw_t], [pe - jaw_in, -pt - 1], [pe - jaw_in + 1, -pt],   // 아래턱
                    [pe, -pt], [pe, 0]]);
            translate([wall_x0, 0, 0]) rotate([90, 0, 90]) linear_extrude(wall_l)
                polygon([[yin, 0], [yin, wall_h - 1], [yin + 1, wall_h], [yo, wall_h], [yo, 0]]);
        }
        // 끈 창 (y로 관통)
        translate([wall_x0 + (wall_l - strap_w) / 2, yin - 1, strap_z]) cube([strap_w, yo - yin + 2, strap_t]);
        // LB용 두꺼운 턱은 속을 비움 (안쪽 벽 2.4만 남기고 위에서 판 홈)
        if (pe - yin > 12) translate([wall_x0 + 2.4, yin + 2.4, strap_z + strap_t + 2]) cube([wall_l - 4.8, pe - yin - 4.8, wall_h]);
    }
}

module battery_clips_assembled(xb) {
    for (i = [0, 1], s = [-1, 1]) translate([bclip_x(xb)[i], 0, 0]) mirror([bclip_dir()[i] > 0 ? 0 : 1, 0, 0]) mirror([0, s > 0 ? 0 : 1, 0]) battery_clip(bclip_yin()[i]);
}

assert(layer_gaps[1] - mt65_size[2] >= 2.5, "13 MT-65 위에 끈 지날 틈이 없습니다");
assert(mt_yin + 3 < pe - jaw_in + 8, "13 MT용 턱이 판 끝보다 바깥입니다");

// 출력: -x 면이 바닥 (C 단면이 그대로 서서 오버행 없음, 끈 창은 세로 굴)
module clips_print() {
    for (i = [0, 1], k = [0, 1]) let(yin = bclip_yin()[i])
        translate([i * 34, k * 32, clip_l / 2]) rotate([0, -90, 0]) mirror([0, k, 0]) translate([0, -(yin + yo) / 2, 0])
            battery_clip(yin);
}

if (part == "print") clips_print();
else {
    battery_clips_assembled(0);
    if (show_dummy) {
        color("lightsteelblue", 0.5) translate([0, -layer_w / 2, -layer_t]) cube([128, layer_w, layer_t]);
        color("royalblue", 0.5) translate([2, -mt65_size[1] / 2, 0]) cube(mt65_size);
        color("purple", 0.5) translate([4 + mt65_size[0], -lb012_size[0] / 2, 0]) cube([lb012_size[1], lb012_size[0], lb012_size[2]]);
    }
}
echo(str("13 배터리 클립: ", clip_l, " x ", yo - lb_yin, " x ", pt + jaw_t + wall_h, "mm (LB용), MT용 2개 + LB용 2개, 12mm 벨크로 끈 2개"));
