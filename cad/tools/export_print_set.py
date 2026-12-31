"""출력할 STL을 한 벌로 내보낸다 (출력 방향으로 놓은 상태, 부품마다 파일 하나).

실행: python cad/tools/export_print_set.py <내보낼 폴더>
SET의 앞 글자가 폴더: 1 = 지금 뽑기, 2 = 05a가 맞으면 뽑기, 3 = 아직 뽑지 말기(실측 대기). 상태가 바뀌면 여기만 고친다.
"""
import os
import subprocess
import sys
from pathlib import Path

CAD = Path(__file__).resolve().parent.parent
GROUPS = {1: "1_지금 뽑기", 2: "2_05a 맞으면 뽑기", 3: "3_아직 뽑지 말기 (실측 대기)"}
SHOULDER_A = "translate([0,0,sts_w/2+sh_base_t]) shoulder_cradle();"
SHOULDER_B = "rotate([-90,0,0]) shoulder_lift_bracket();"
# (폴더, 파일 이름, 부품 파일, 모듈 호출). 바닥(z=0)은 아래에서 맞춘다
SET = [
    (1, "05a_왼쪽_어깨1축받침_1개", "05_shoulder", SHOULDER_A),
    (1, "01_오린스페이서_1개", "01_orin_spacer", None),
    (1, "16_서보어댑터거치판_1개", "16_adapter_mount", None),
    (1, "15_Nucleo받침_1개", "15_nucleo_tray", None),
    (1, "10b_왼쪽_커버고정받침_2개", "10_front_cover", "cover_anchor();"),
    (1, "10b_오른쪽_커버고정받침_2개", "10_front_cover", "mirror([0,1,0]) cover_anchor();"),
    (1, "06b_화면누름막대_2개", "06_head_frame", "rotate([0,-90,0]) clamp_bar();"),
    (2, "06_머리프레임_1개", "06_head_frame", "rotate([0,90,0]) head_frame();"),
    (2, "19_머리껍데기_1개", "19_head_shell", "rotate([0,-90,0]) head_shell();"),
    (2, "04_목끄덕임브래킷_1개", "04_neck_tilt_bracket", None),
    (2, "05b_왼쪽_어깨2축브래킷_1개", "05_shoulder", SHOULDER_B),
    (2, "05b_오른쪽_어깨2축브래킷_1개", "05_shoulder", f"mirror([1,0,0]) {SHOULDER_B}"),
    (2, "03_목좌우받침_1개", "03_neck_pan_base", None),
    (2, "05a_오른쪽_어깨1축받침_1개", "05_shoulder", f"mirror([0,1,0]) {SHOULDER_A}"),
    (2, "22_혼틈링_한판9개", "22_horn_shim", None),
    (3, "10_앞면커버_1개", "10_front_cover", "rotate([0,90,0]) front_cover();"),
    (3, "07_왼쪽_팔_1개", "07_arm", "rotate([-90,0,0]) arm();"),
    (3, "07_오른쪽_팔_1개", "07_arm", "rotate([-90,0,0]) mirror([1,0,0]) arm();"),
    (3, "19b_왼쪽_귀덮개_1개", "19_head_shell", "rotate([90,0,0]) ear_cap();"),
    (3, "19b_오른쪽_귀덮개_1개", "19_head_shell", "mirror([1,0,0]) rotate([90,0,0]) ear_cap();"),
]


def export(out: Path):
    import numpy as np
    import trimesh

    tmp = CAD / "_export_tmp.scad"
    try:
        for group, name, part, call in SET:
            head = f"include <params.scad>\nuse <parts/{part}.scad>\n{call}" if call else f"include <parts/{part}.scad>"
            tmp.write_text(head, encoding="utf-8")
            folder = out / GROUPS[group]
            folder.mkdir(parents=True, exist_ok=True)
            raw = folder / "_tmp.stl"
            subprocess.run([os.environ.get("OPENSCAD", "openscad"), "-q", "-o", str(raw), str(tmp)], check=True)
            mesh = trimesh.load(raw)
            raw.unlink()
            low, high = mesh.bounds
            mesh.apply_translation(-np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]))
            assert mesh.is_watertight, name
            assert (mesh.extents < 178).all(), f"{name}: 학원 프린터보다 큼"
            mesh.export(folder / f"{name}.stl")
            print(group, name, mesh.extents.round(1).tolist())
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    export(Path(sys.argv[1]))
