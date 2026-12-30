#!/usr/bin/env bash
# 모든 부품을 stl/ 폴더로 내보낸다. 사용: bash cad/export.sh  (Windows는 Git Bash)
# 일부 부품을 뺄 때: SKIP="01 15" bash cad/export.sh
# 버거용 예비 부품(20, 21)까지 뽑을 때: BURGER=1 bash cad/export.sh
# 위험 부품을 여유 두 벌로 뽑을 때: CLEARS="0.3 0.5" bash cad/export.sh
set -euo pipefail
cd "$(dirname "$0")"
OPENSCAD="${OPENSCAD:-openscad}"
command -v "$OPENSCAD" >/dev/null 2>&1 || OPENSCAD="/c/Program Files/OpenSCAD/openscad.com"
mkdir -p stl
for f in $(ls parts/*.scad test/*.scad | grep -vE '11_body|12_head_sheet|18_mic|21_burger_skirt'); do   # 11·12·18·21은 2D라 아래에서 DXF로
  name="$(basename "$f" .scad)"
  [ "$name" = 20_burger_foot ] && [ -z "${BURGER:-}" ] && continue
  case " ${SKIP:-} " in *" ${name%%_*} "*) echo "== $name 건너뜀 (SKIP)"; continue;; esac
  for c in ${CLEARS:-0.3}; do
    suffix=""; [ -n "${CLEARS:-}" ] && suffix="_c${c/./}"
    echo "== $name$suffix"
    "$OPENSCAD" -q -D "fit_clear=$c" -o "stl/${name}${suffix}.stl" "$f"
  done
done
# 시트 전개도 (2D): 칼로 자를 때 1:1로 출력하거나 레이저 업체에 보냄
"$OPENSCAD" -q -D 'part="sheet"' -o stl/11_body_sheet_flat.dxf parts/11_body_sheet.scad
"$OPENSCAD" -q -D 'part="sheet"' -o stl/11_body_sheet_flat.svg parts/11_body_sheet.scad
if [ -n "${BURGER:-}" ]; then
  "$OPENSCAD" -q -D 'part="sheet"' -o stl/21_burger_skirt_flat.dxf parts/21_burger_skirt.scad
  "$OPENSCAD" -q -D 'part="sheet"' -o stl/21_burger_skirt_flat.svg parts/21_burger_skirt.scad
fi
# 18 산 마이크 케이스에 구멍 뚫을 자리 본 (1:1 = 100%로 인쇄)
"$OPENSCAD" -q -o stl/18_mic_drill_1to1.svg parts/18_mic_drill.scad
"$OPENSCAD" -q -o stl/18_mic_drill_1to1.dxf parts/18_mic_drill.scad
# 머리 겉면은 19 껍데기가 기본 (params의 head_cover). 12 시트를 쓰려면 06도 head_cover="sheet"로 뽑아야 구멍이 맞음
"$OPENSCAD" -q -D 'head_cover="sheet"' -o stl/12_head_sheet_flat.dxf parts/12_head_sheet.scad
"$OPENSCAD" -q -D 'head_cover="sheet"' -o stl/12_head_sheet_flat.svg parts/12_head_sheet.scad
# 19c 검은 얼굴 판 (1mm 시트)
"$OPENSCAD" -q -D 'part="face"' -o stl/19c_face_panel.dxf parts/19_head_shell.scad
"$OPENSCAD" -q -D 'part="face"' -o stl/19c_face_panel.svg parts/19_head_shell.scad
