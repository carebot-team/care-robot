// 장비 외형 더미 (간섭 확인용, 출력하지 않음)
include <../params.scad>

// Orin 개발 키트: 바닥 z=0, 가운데 정렬
module dummy_orin() {
    color("darkgreen", 0.6) translate([-orin_l / 2, -orin_w / 2, 0]) cube([orin_l, orin_w, orin_h]);
    // 팬 위로 비울 공간
    color("red", 0.15) translate([-orin_l / 2, -orin_w / 2, orin_h]) cube([orin_l, orin_w, orin_fan_clear]);
}

// D435: 뒷면이 y=0, 바닥 z=0, 가로 중심 x=0, 렌즈는 -y 쪽(앞)
module dummy_d435() {
    color("dimgray", 0.8)
        translate([-d435_l / 2, -d435_d, 0])
            hull() {
                r = d435_h / 2;
                translate([r, 0, r]) rotate([-90, 0, 0]) cylinder(r = r, h = d435_d);
                translate([d435_l - r, 0, r]) rotate([-90, 0, 0]) cylinder(r = r, h = d435_d);
            }
    // 왼쪽 끝 USB 커넥터 + 케이블 공간
    color("orange", 0.3)
        translate([-d435_l / 2 - d435_usb_clear, -d435_d / 2 - d435_usb_conn_w / 2, d435_h / 2 - d435_usb_conn_h / 2])
            cube([d435_usb_clear, d435_usb_conn_w, d435_usb_conn_h]);
}

// STS3215 몸체 (혼·귀 제외): 바닥 z=0, 가운데 정렬
module dummy_sts3215() {
    color("black", 0.7) translate([-sts_l / 2, -sts_w / 2, 0]) cube([sts_l, sts_w, sts_h]);
}
