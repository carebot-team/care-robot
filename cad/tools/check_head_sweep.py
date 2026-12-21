"""고개를 좌우(pan)로 돌린 상태에서 어디까지 숙이고(nod +) 들 수(-) 있는지 실제 모양으로 검사한다.

assembly.scad 콘솔의 "끄덕임"은 정면(pan 0)만 옆모습으로 보므로, 머리나 목을 고치면 이것도 돌린다.
준비: pip install trimesh numpy scipy python-fcl   실행: python cad/tools/check_head_sweep.py [shell|sheet]
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh
from trimesh.transformations import rotation_matrix

SCAD = Path(__file__).with_name("head_sweep.scad")
OPENSCAD = os.environ.get("OPENSCAD", "openscad")
FIXED = ["base", "pservo", "deck", "mic", "cover"]   # 몸통에 고정
PAN = ["bracket", "tservo"]                          # 좌우로만 도는 것
TARGET_DOWN, TARGET_UP = 30, 20


def load(name, cover, folder):
    out = Path(folder) / f"{name}.stl"
    subprocess.run([OPENSCAD, "-q", "-D", f'g="{name}"', "-D", f'head_cover="{cover}"', "-o", str(out), str(SCAD)],
                   check=True, stderr=subprocess.DEVNULL)
    return trimesh.load(out)


def main():
    cover = sys.argv[1] if len(sys.argv) > 1 else "shell"
    head = ["frame", "dev"] + (["shell", "face"] if cover == "shell" else ["sheet"])
    with tempfile.TemporaryDirectory() as tmp:
        groups = []
        for names in (FIXED, PAN, head):
            manager = trimesh.collision.CollisionManager()
            for name in names:
                manager.add_object(name, load(name, cover, tmp))
            groups.append(manager)
    fixed, panned, moving = groups
    ok = True
    for pan in range(-90, 91, 15):
        t_pan = rotation_matrix(np.radians(pan), [0, 0, 1])
        for name in PAN:
            panned.set_transform(name, t_pan)
        limit = {}
        for label, sign in (("아래", 1), ("위", -1)):
            limit[label] = (60, "")
            for angle in range(61):
                t = t_pan @ rotation_matrix(np.radians(sign * angle), [0, 1, 0])
                for name in head:
                    moving.set_transform(name, t)
                _, hits = moving.in_collision_other(fixed, return_names=True)
                _, more = moving.in_collision_other(panned, return_names=True)
                hits |= {h for h in more if h != ("frame", "tservo")}   # 혼에 붙어 있어 늘 닿음
                if hits:
                    limit[label] = (angle - 1, ", ".join("↔".join(h) for h in sorted(hits)))
                    break
        bad = limit["아래"][0] < TARGET_DOWN or limit["위"][0] < TARGET_UP
        ok &= not bad
        print(f"좌우 {pan:4d}°: 아래 {limit['아래'][0]}° ({limit['아래'][1]}), 위 {limit['위'][0]}° ({limit['위'][1]})" + ("  ← 목표 미달" if bad else ""))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
