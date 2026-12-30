#!/usr/bin/env bash
# PC에서 빌드한 화면 펌웨어를 Orin으로 보내, Orin에 꽂힌 보드에 올린다.
#   tools/flash_on_orin.sh <사용자@Orin주소> [빌드 폴더]
# 처음 한 번 할 준비는 README의 "Orin에 꽂힌 채로 올리기"를 본다.
set -euo pipefail

host=${1:?"사용법: $0 <사용자@Orin주소> [빌드 폴더]"}
build=${2:-$(dirname "$0")/../build}
files=(flash_args mobi_face.bin bootloader/bootloader.bin partition_table/partition-table.bin)

cd "$build"
for f in "${files[@]}"; do
    [ -f "$f" ] || { echo "$build/$f 이 없다. idf.py build를 먼저 한다." >&2; exit 1; }
done

tar -cf - "${files[@]}" | ssh "$host" '
set -eu
port=/dev/mobi_face
esptool=$HOME/esptool-venv/bin/esptool.py
dir=$(mktemp -d)
trap "rm -rf \"$dir\"" EXIT
tar -xf - -C "$dir"

[ -x "$esptool" ] || { echo "Orin에 esptool이 없다. README의 준비 단계를 먼저 한다." >&2; exit 1; }
[ -e "$port" ] || { echo "$port 가 없다. 보드의 UART 포트가 Orin에 꽂혀 있는지 본다." >&2; exit 1; }
if fuser -s "$port"; then
    echo "$port 를 다른 프로그램이 쓰고 있다. 시리얼 브리지를 끄고 다시 한다." >&2
    fuser -v "$port" >&2 || true
    exit 1
fi

cd "$dir"
"$esptool" --chip esp32s3 -p "$port" -b 460800 --before default_reset --after hard_reset write_flash @flash_args
'
echo "올리기 끝"
