#!/usr/bin/env bash
# 인터넷이 끊겼을 때 쓸 목소리(Supertonic 3 Sarah)를 Orin에 설치한다. 한 번만 하면 된다. 소리는 재생하지 않는다.
#   bash AI/orin/setup-backup-voice.sh
# ~/pyvenv는 건드리지 않고 ~/voicevenv에 따로 설치한다. 모델 139MB와 프로그램을 합쳐 약 0.4GB를 쓴다.
set -euo pipefail

name=sherpa-onnx-supertonic-3-tts-int8-2026-05-11
url="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/$name.tar.bz2"
sha=82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427
folder="$HOME/models/voice"
here="$(cd "$(dirname "$0")" && pwd)"

free_mb="$(df -Pm "$HOME" | awk 'NR == 2 {print $4}')"
echo "남은 저장 공간: $((free_mb / 1024))GB"
if (( free_mb < 2000 )); then
    echo "저장 공간이 2GB보다 적어 설치하지 않습니다." >&2
    exit 1
fi

[[ -x "$HOME/voicevenv/bin/python" ]] || python3 -m venv "$HOME/voicevenv"
"$HOME/voicevenv/bin/python" -m pip install -q "sherpa-onnx==2.0.4" numpy

if [[ ! -r "$folder/$name/voice.bin" ]]; then
    mkdir -p "$folder"
    work="$(mktemp -d "$folder/.받는중.XXXXXX")"
    echo "목소리 모델을 받는 중 (123MB)..."
    curl -fL --retry 3 -o "$work/model.tar.bz2" "$url"
    echo "$sha  $work/model.tar.bz2" | sha256sum -c --quiet
    tar -xf "$work/model.tar.bz2" -C "$work"
    mv "$work/$name" "$folder/$name"
    rm -f "$work/model.tar.bz2"
    rmdir "$work"
fi

echo "소리 만들어 보기 (재생하지 않음)"
"$HOME/voicevenv/bin/python" "$here/backup_voice.py" --test "$HOME/sarah.wav" \
    "네, 말씀하세요." "괜찮으세요? 다치거나 아픈 곳이 있나요?" "시장에서 장사하셨다니, 정말 정겹네요. 어떤 물건을 파셨어요?"
du -sh "$folder/$name" "$HOME/voicevenv"
echo "설치 끝. 들어 보려면: pw-play ~/sarah.wav"
