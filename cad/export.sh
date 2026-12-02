#!/usr/bin/env bash
# 모든 부품을 stl/ 폴더로 내보낸다. 사용: bash cad/export.sh  (Windows는 Git Bash)
# 위험 부품을 여유 두 벌로 뽑을 때: CLEARS="0.3 0.5" bash cad/export.sh
set -euo pipefail
cd "$(dirname "$0")"
OPENSCAD="${OPENSCAD:-openscad}"
command -v "$OPENSCAD" >/dev/null 2>&1 || OPENSCAD="/c/Program Files/OpenSCAD/openscad.com"
mkdir -p stl
for f in parts/*.scad test/*.scad; do
  name="$(basename "$f" .scad)"
  for c in ${CLEARS:-0.3}; do
    suffix=""; [ -n "${CLEARS:-}" ] && suffix="_c${c/./}"
    echo "== $name$suffix"
    "$OPENSCAD" -q -D "fit_clear=$c" -o "stl/${name}${suffix}.stl" "$f"
  done
done
