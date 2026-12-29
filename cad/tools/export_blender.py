"""버거에 상체를 올린 조립 모델을 부품별 이름·색을 나눠 Blender 파일(.blend, .glb)로 만든다. 보기용이고 설계 원본은 OpenSCAD다.

준비: pip install trimesh numpy scipy networkx bpy==5.2.6   (bpy는 Python 3.13)
실행: python cad/tools/export_blender.py [결과 폴더, 기본 cad/stl]
버거 모양은 ROBOTIS 공식 메시(Apache 2.0)를 받아서 쓰고 저장소에는 넣지 않는다.
"""
import os
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import bpy
import numpy as np
import trimesh

HERE = Path(__file__).resolve().parent
OPENSCAD = os.environ.get("OPENSCAD", "openscad")
LOOK = os.environ.get("LOOK")           # 겉모습 비교용: params.scad의 look을 덮어씀 (0, 1, 2)
ROBOTIS = "https://raw.githubusercontent.com/ROBOTIS-GIT/turtlebot3/main/turtlebot3_description/meshes/"
MESHES = {"base": "bases/burger_base.stl", "tire_L": "wheels/left_tire.stl", "tire_R": "wheels/right_tire.stl", "lds": "sensors/lds.stl"}
PLATE_X = -32                          # 버거 판 가운데 x (params.scad bg_cx)
LAYERS = [197.5, 245, 300, 347.5]      # 상체 층 판 아랫면 높이 (view_parts.scad가 내보내는 값과 다르면 멈춘다)

P1, P2, SHEET, DEV, DECK, BURGER = "1 출력 부품 (1차 주문)", "2 출력 부품 (2차 주문)", "3 시트 (직접 자름)", "4 산 부품과 장비", "5 층 판과 서포트", "6 버거"
C = {"body": (0.80, 0.62, 0.36), "arm": (0.90, 0.45, 0.20), "neck": (0.55, 0.40, 0.75), "head": (0.92, 0.92, 0.90), "mount": (0.35, 0.65, 0.60),
     "foot": (0.70, 0.12, 0.10), "late": (0.95, 0.75, 0.10), "sheet": (0.75, 0.85, 0.95, 0.25), "black": (0.03, 0.03, 0.035), "servo": (0.10, 0.10, 0.12),
     "pcb": (0.05, 0.35, 0.15), "blue": (0.10, 0.25, 0.70), "purple": (0.40, 0.12, 0.55), "orange": (0.95, 0.40, 0.05), "red": (0.75, 0.08, 0.05),
     "silver": (0.65, 0.67, 0.70), "gold": (0.80, 0.60, 0.15), "plate": (0.45, 0.50, 0.58), "burger": (0.16, 0.16, 0.17), "screen": (0.02, 0.05, 0.25)}
# 이름표: (Blender 이름, 묶음, 색)
PARTS = {
    "01": ("01 오린 스페이서", P1, "mount"), "02": ("02 D435 마운트", P1, "neck"), "03": ("03 목 좌우 받침", P1, "neck"),
    "04": ("04 목 끄덕임 브래킷", P1, "neck"), "05a_L": ("05a 어깨 받침 왼쪽", P1, "arm"), "05a_R": ("05a 어깨 받침 오른쪽", P1, "arm"),
    "05b_L": ("05b 어깨 브래킷 왼쪽", P1, "arm"), "05b_R": ("05b 어깨 브래킷 오른쪽", P1, "arm"), "06": ("06 머리 프레임", P1, "neck"),
    "06b": ("06b 화면 누름 막대", P1, "mount"), "07_L": ("07 팔 왼쪽", P1, "arm"), "07_R": ("07 팔 오른쪽", P1, "arm"),
    "08a": ("08a 스피커 받침", P1, "mount"), "10": ("10 앞면 커버", P1, "head"), "10b": ("10b 커버 받침", P1, "mount"),
    "11b": ("11b 시트 클립", P1, "mount"), "13": ("13 배터리 클립", P1, "mount"), "15": ("15 Nucleo 받침", P1, "mount"),
    "16": ("16 서보 어댑터 거치판", P1, "mount"), "17": ("17 전원 분기 홀더", P1, "mount"), "18b": ("18b 마이크 스페이서", P1, "mount"),
    "19": ("19 머리 껍데기", P1, "head"), "19b_L": ("19b 귀 덮개 왼쪽", P1, "head"), "19b_R": ("19b 귀 덮개 오른쪽", P1, "head"),
    "20_front": ("20 버거 보조 받침 앞", P1, "foot"), "20_back": ("20 버거 보조 받침 뒤", P1, "foot"),
    "09": ("09 USB 허브 거치대", P2, "late"), "14": ("14 MPR121 받침", P2, "late"),
    "11": ("11 몸통 시트", SHEET, "sheet"), "19c": ("19c 검은 얼굴 판", SHEET, "black"),
    "mt65": ("보조배터리 MT-65", DEV, "blue"), "lb012": ("서보 배터리 LB-012", DEV, "purple"), "wago": ("WAGO 221-413", DEV, "orange"),
    "fuse": ("퓨즈 홀더", DEV, "red"), "hub": ("USB 허브 (아직 안 옴)", DEV, "silver"), "orin": ("오린 (크기 실측 전)", DEV, "pcb"),
    "mpr121": ("MPR121 (아직 안 옴)", DEV, "red"), "adapter": ("서보 어댑터", DEV, "pcb"), "speaker": ("스피커", DEV, "black"),
    "nucleo": ("Nucleo + MPU-6050", DEV, "silver"), "mic": ("XVF3800 마이크 (18 아랫판 포함)", DEV, "black"), "screen": ("ESP32 화면", DEV, "screen"),
    "d435": ("D435 카메라", DEV, "silver"), "sts1_L": ("서보 어깨 1축 왼쪽", DEV, "servo"), "sts1_R": ("서보 어깨 1축 오른쪽", DEV, "servo"),
    "sts2_L": ("서보 어깨 2축 왼쪽", DEV, "servo"), "sts2_R": ("서보 어깨 2축 오른쪽", DEV, "servo"), "sts_pan": ("서보 목 좌우", DEV, "servo"),
    "sts_tilt": ("서보 목 끄덕임", DEV, "servo"), "supports": ("층 서포트", DECK, "gold"),
}

if LOOK == "2":
    PARTS |= {"19d": ("19d 머리 위 귀", P1, "head"), "skirt": ("버거 치마 시트", SHEET, "sheet")}


def scad_part(key, folder):
    out = Path(folder) / f"{key}.stl"
    r = subprocess.run([OPENSCAD, *(["-D", f"look={LOOK}"] if LOOK else []), "-D", f'g="{key}"', "-o", str(out), str(HERE / "view_parts.scad")], capture_output=True, text=True)
    if r.returncode or not out.exists():
        raise SystemExit(f"{key}: OpenSCAD 실패\n{r.stderr}")
    want = "layers = " + str([int(v) if v == int(v) else v for v in LAYERS])
    if want not in r.stderr:
        raise SystemExit(f"층 높이가 바뀌었습니다. LAYERS를 고치세요 ({want})")
    return trimesh.load(out)


def burger_parts(folder):
    """공식 메시를 판·모터·보드로 나눈다. 반환: [(이름, 묶음, 색, 메시)], 와플 플레이트 반쪽 2개"""
    m = {}
    for k, path in MESHES.items():
        f = Path(folder) / f"{k}.stl"
        urllib.request.urlretrieve(ROBOTIS + path, f)
        m[k] = trimesh.load(f)
    comps = m["base"].split(only_watertight=False)
    halves, groups = {}, {}
    for c in comps:
        (x0, _, z0), (x1, _, z1) = c.bounds
        size = c.extents
        if size[1] > 130 and size[2] < 10:
            name = f"버거 판 {round(z0 / 47) + 1}층"
            if z0 < 1:
                halves["front" if x1 > 60 else "back"] = c.copy()
        elif z0 >= 94 and size[0] > 50:
            name = "버거 라즈베리파이"
        elif z0 > 50 and size[0] > 100:
            name = "버거 OpenCR"
        elif size[0] > 80:
            name = "버거 배터리"
        elif len(c.faces) > 5000 and z1 < 40:
            name = "버거 모터"
        else:
            name = "버거 서포트와 나사"
        groups.setdefault(name, []).append(c)
    color = {"버거 라즈베리파이": "pcb", "버거 OpenCR": "pcb", "버거 배터리": "blue", "버거 모터": "servo", "버거 서포트와 나사": "gold"}
    out = []
    for name, cs in sorted(groups.items()):
        g = trimesh.util.concatenate(cs)
        g.apply_translation([PLATE_X, 0, 10])
        out.append((name, BURGER, color.get(name, "burger"), g))
    for k, y, name in (("tire_L", 80, "버거 바퀴 왼쪽"), ("tire_R", -80, "버거 바퀴 오른쪽")):
        m[k].apply_translation([0, y, 33])
        out.append((name, BURGER, "black", m[k]))
    m["lds"].apply_translation([PLATE_X, 0, 182])
    out.append(("버거 라이다", BURGER, "orange", m["lds"]))
    return out, halves


def material(name):
    mat = bpy.data.materials.get(name)
    if mat:
        return mat
    rgba = (*C[name], 1.0)[:4]
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    b = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*rgba[:3], 1)
    b.inputs["Alpha"].default_value = rgba[3]
    b.inputs["Roughness"].default_value = 0.55
    mat.diffuse_color = rgba
    return mat


def add(name, collection, color, mesh):
    mesh.merge_vertices()
    v = np.asarray(mesh.vertices) * 0.001                       # mm → m
    origin = (v.min(0) + v.max(0)) / 2
    me = bpy.data.meshes.new(name)
    me.from_pydata((v - origin).tolist(), [], mesh.faces.tolist())
    me.materials.append(material(color))
    me.shade_smooth()
    me.set_sharp_from_angle(angle=np.radians(30))
    ob = bpy.data.objects.new(name, me)
    ob.location = origin
    col = bpy.data.collections.get(collection)
    if not col:
        col = bpy.data.collections.new(collection)
        bpy.context.scene.collection.children.link(col)
    col.objects.link(ob)


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "stl"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        with ThreadPoolExecutor(os.cpu_count()) as ex:
            meshes = dict(zip(PARTS, ex.map(lambda k: scad_part(k, tmp), PARTS)))
        burger, halves = burger_parts(tmp)
    rows = [(*PARTS[k], meshes[k]) for k in PARTS]
    for i, z in enumerate(LAYERS):
        plate = trimesh.util.concatenate([halves["front"], halves["back"]])
        plate.apply_translation([PLATE_X, 0, z])
        rows.append((f"상체 판 {i + 1}층", DECK, "plate", plate))
    rows += burger

    bpy.ops.wm.read_factory_settings(use_empty=False)
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)
    for r in sorted(rows, key=lambda r: (r[1], r[0])):
        add(*r)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.length_unit = "MILLIMETERS"
    for screen in bpy.data.screens:                             # 열자마자 색이 보이고 로봇이 가운데 오게
        for area in screen.areas:
            for sp in area.spaces:
                if sp.type == "VIEW_3D":
                    sp.shading.type = "SOLID"
                    sp.shading.color_type = "MATERIAL"
                    sp.clip_start = 0.005
                    sp.region_3d.view_location = (-0.03, 0, 0.27)
                    sp.region_3d.view_distance = 1.1
    bpy.ops.export_scene.gltf(filepath=str(out / "mobi_burger.glb"), export_format="GLB")
    bpy.ops.wm.save_as_mainfile(filepath=str((out / "mobi_burger.blend").resolve()), compress=True)
    print(len(rows), "개 물체 →", out)


if __name__ == "__main__":
    main()
