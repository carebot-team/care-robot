// export_blender.py가 버거 조립 모델을 부품별 STL로 뽑을 때 쓰는 파일 (출력 안 함).
// g = 부품 이름표. 좌표는 버거 base_link (원점 = 바퀴 축 가운데 바닥, x 앞, y 왼쪽, z 위), 단위 mm.
include <../burger_example.scad>
use <../parts/02_d435_mount.scad>
use <../parts/20_burger_foot.scad>
show_items = false;  show_tb = false;  show_parts = false;  report = false;  show_burger = false;
g = "";

module at_side(s) { mirror([0, s > 0 ? 0 : 1, 0]) children(); }
module sh1(s) { at_side(s) translate([shoulder_x, sh_pitch_y, shoulder_z]) children(); }
module sh2(s) { at_side(s) translate([shoulder_ax, 0, shoulder_z]) children(); }
module head() { translate(head_o) children(); }
module box_of(n) { for (it = items) if (it[0] == n) translate(it[1]) cube(it[2]); }
module neck_pan() { translate([neck_x, 0, neck_z0]) rotate([0, 0, 90]) children(); }
s = search("R", g) == [] ? 1 : -1;       // 이름표에 R이 있으면 오른쪽

module view() {
    // 출력 부품
    if (g == "01") translate([xb + gap + osp[1] / 2, 0, layer_top(2)]) rotate([0, 0, -90]) orin_spacer();
    if (g == "02") head() translate([head_cam_box()[0][0], 0, head_cam_box()[0][2]]) rotate([0, 0, -90]) d435_mount();
    if (g == "03") neck_pan() neck_pan_base();
    if (g == "04") translate([neck_x, 0, tilt_z0]) neck_tilt_bracket();
    if (g == "05a_L" || g == "05a_R") sh1(s) shoulder_cradle();
    if (g == "05b_L" || g == "05b_R") sh2(s) shoulder_lift_bracket();
    if (g == "06") head() head_frame();
    if (g == "06b") head() clamp_bars_assembled();
    if (g == "07_L" || g == "07_R") sh2(s) translate([0, lift_y, shoulder_lift_axis()[0]]) arm();
    if (g == "08a") translate([spk_front, 0, spk_cz]) spk_bracket();
    if (g == "09") translate(hub_o) hub_holder();
    if (g == "10") translate([xf, 0, 0]) front_cover();
    if (g == "10b") translate([xf, 0, 0]) cover_anchors_assembled();
    if (g == "11") sheet_3d();
    if (g == "11b") for (cl = clips_list()) clip_placed(cl);
    if (g == "13") translate([0, 0, layer_top(1)]) battery_clips_assembled(xb);
    if (g == "14") translate([xf, 0, layer_top(2)]) board_stand();
    if (g == "15") translate([xb, 0, layer_top(3)]) nucleo_tray();
    if (g == "16") translate([xb, 0, layer_top(3)]) adapter_mount();
    if (g == "17") translate([xf, 0, layer_top(1)]) power_holder();
    if (g == "18b") translate([mic_cx, 0, layer_top(4)]) for (p = mic_mount_pts()) translate([p[0], p[1], 0]) mic_spacer();
    if (g == "19") head() head_shell_assembled(caps = false);
    if (g == "19b_L" || g == "19b_R") head() at_side(s) ear_cap();
    if (g == "19d") head() for (q = [-1, 1]) at_side(q) top_ear();
    // 버거 치마 시트 (look 2, 모양만): 바퀴 위에서 버거 윗판까지 두르는 1mm 시트
    if (g == "skirt") translate([layer_cx, 0, tb_top_z - bg_top_z + 72]) linear_extrude(bg_top_z - 72) difference() { offset(30) square([88, 81], center = true); offset(29) square([88, 81], center = true); }
    if (g == "19c") head() face_assembled();
    if (g == "20_front" || g == "20_back") translate([layer_cx, 0, tb_top_z - bg_top_z]) rotate(g == "20_front" ? 0 : 180) burger_foot();
    // 산 부품·장비 (바깥 크기만 맞춘 모양)
    if (g == "supports") for (it = supports) translate([it[1][0] + support_d / 2, it[1][1] + support_d / 2, it[1][2]]) cylinder(d = support_d, h = it[2][2], $fn = 6);
    if (g == "mt65") box_of("보조배터리 MT-65");
    if (g == "lb012") box_of("서보 배터리 LB-012");
    if (g == "wago") box_of("WAGO 221-413 x2");
    if (g == "fuse") box_of("인라인 퓨즈 홀더");
    if (g == "hub") box_of("USB 허브 HUB-4U");
    if (g == "orin") translate([xb + gap + osp[1] / 2 - orin_w / 2, -orin_l / 2, layer_top(2) + osp[2]]) cube([orin_w, orin_l, orin_h]);
    if (g == "mpr121") box_of("MPR121 (세움)");
    if (g == "adapter") box_of("서보 어댑터");
    if (g == "speaker") box_of("스피커");
    if (g == "nucleo") box_of("Nucleo + MPU-6050");
    if (g == "mic") translate([mic_cx, 0, layer_top(4) + mic_case_z0()]) cylinder(d = xvf_case_d, h = xvf_case_h, $fn = 90);
    if (g == "screen") head() translate(head_screen_box()[0]) cube(head_screen_box()[1]);
    if (g == "d435") head() translate([head_cam_box()[0][0], 0, head_cam_box()[0][2]]) hull() for (y = [-1, 1])
        translate([0, y * (d435_l - d435_h) / 2, d435_h / 2]) rotate([0, 90, 0]) cylinder(d = d435_h, h = d435_d);
    if (g == "sts1_L" || g == "sts1_R") sh1(s) rotate([0, 0, 180]) rotate([90, 0, 0]) dummy_sts3215_full();
    if (g == "sts2_L" || g == "sts2_R") sh2(s) translate([0, lift_y, shoulder_lift_axis()[0] + sts_shaft_x]) rotate([0, 90, 0]) dummy_sts3215_full();
    if (g == "sts_pan") neck_pan() translate([-sts_shaft_x, 0, neck_pan_servo_z() + sts_t / 2]) dummy_sts3215_full(idler = false);
    if (g == "sts_tilt") translate([neck_x, 0, tilt_z0]) translate([-sts_shaft_x, 0, neck_tilt_axis_z()]) rotate([90, 0, 0]) dummy_sts3215_full();
}
// 상체는 assembly 좌표라 버거 좌표로 옮긴다
translate([bg_cx - layer_cx, 0, bg_top_z - tb_top_z]) view();
echo(layers = [for (i = [1 : n_layers]) layer_bot(i) + bg_top_z - tb_top_z], top = bg_top_z);
