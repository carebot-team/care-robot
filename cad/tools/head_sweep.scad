include <../params.scad>
use <../lib/dummies.scad>
use <../parts/03_neck_pan_base.scad>
use <../parts/04_neck_tilt_bracket.scad>
use <../parts/06_head_frame.scad>
use <../parts/12_head_sheet.scad>
use <../parts/19_head_shell.scad>
use <../parts/18_mic_case.scad>
use <../parts/10_front_cover.scad>
// check_head_sweep.py가 부품별 STL을 뽑을 때 쓰는 파일 (출력 안 함). 원점 = 끄덕임 축, x 앞
g = "";
dz = neck_pan_top()+neck_tilt_axis_z();
pb=neck_pan_box();
xf=pb[1][1]/2;
// 4층 윗면 z = -dz
if(g=="base") translate([0,0,-dz]) rotate([0,0,90]) neck_pan_base();
if(g=="pservo") translate([0,0,-dz]) rotate([0,0,90]) translate([-sts_shaft_x,0,neck_pan_servo_z()+sts_t/2]) dummy_sts3215_full(idler=false);
if(g=="deck") translate([xf-layer_l,-layer_out/2,-dz-9]) cube([layer_l,layer_out,9]);
if(g=="mic") translate([-pb[1][1]/2-2-mic_case_r(),0,-dz]) mic_case_simple();
if(g=="cover") translate([xf,0,-dz - cover_top()[2]]) front_cover();
if(g=="bracket") translate([0,0,-neck_tilt_axis_z()]) neck_tilt_bracket();
if(g=="tservo") translate([-sts_shaft_x,0,0]) rotate([90,0,0]) dummy_sts3215_full();
if(g=="frame") head_frame_assembled();
if(g=="shell") { head_shell_assembled(); if (look == 2) for (q = [0, 1]) mirror([0, q, 0]) top_ear(); }
if(g=="sheet") head_sheet_3d();
if(g=="face") face_assembled();
if(g=="dev"){ translate(head_screen_box()[0]) cube(head_screen_box()[1]); translate(head_cam_box()[0]) cube(head_cam_box()[1]);}
