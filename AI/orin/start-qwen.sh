#!/usr/bin/env bash
set -euo pipefail

server="$HOME/llama.cpp/build/bin/llama-server"
model="$HOME/models/qwen3vl-4b.gguf"
projector="$HOME/models/qwen3vl-4b-mmproj.gguf"

if [[ ! -x "$server" ]]; then
    printf 'llama-server를 실행할 수 없습니다: %s\n' "$server" >&2
    exit 1
fi
for file in "$model" "$projector"; do
    if [[ ! -f "$file" || ! -r "$file" ]]; then
        printf '모델 파일을 읽을 수 없습니다: %s\n' "$file" >&2
        exit 1
    fi
done

if [[ "${1:-}" == "--check" ]]; then
    printf 'Qwen 서버와 모델 파일 확인 완료.\n'
    exit 0
fi

if command -v ss >/dev/null 2>&1 && [[ -n "$(ss -H -ltn 'sport = :8080')" ]]; then
    printf '8080 포트가 이미 사용 중입니다. 실행 중인 Qwen 서버를 확인해 주세요.\n' >&2
    exit 1
fi

exec "$server" -m "$model" --mmproj "$projector" \
    -c 2048 -np 1 -ngl 99 -fa on -ctk q8_0 -ctv q8_0 \
    --image-min-tokens 256 --host 127.0.0.1 --port 8080
