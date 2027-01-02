#!/usr/bin/env bash
# PC와 끊겼을 때 Orin이 대신 대답할 수 있는지: Orin에서 모델을 켜고 talk_check를 돌려 대답, 속도, 메모리를 본다.
#   bash AI/gemma/experiments/backup_check.sh qat4b     # 구글 QAT 4B (Orin에 넣을 모델)
#   bash AI/gemma/experiments/backup_check.sh 2b        # 구글 QAT 2B (4B가 안 들어갈 때)
# mobi.sh를 끄고 실행한다. 끝나면 여기서 켠 서버만 끄고, 평소 설정은 바꾸지 않는다.
set -euo pipefail

name="${1:-}"
port=18098          # 평소 쓰는 8081, 18081, 18099와 겹치지 않게
server="${MOBI_BACKUP_SERVER:-$HOME/llama.cpp/build/bin/llama-server}"
case "$name" in
    qat4b) model="$HOME/mobi/models/gemma-4-E4B-it-qat-q4_0.gguf"; extra=(--mmproj "$HOME/mobi/models/mmproj-qat-vision-Q8.gguf") ;;
    2b)    model="$HOME/mobi/models/gemma-4-E2B-it-qat-q4_0.gguf"; extra=() ;;
    *) echo "사용법: bash $0 qat4b|2b" >&2; exit 2 ;;
esac
for file in "$server" "$model" "${extra[@]:1}"; do
    [[ -r "$file" ]] || { echo "파일이 없습니다: $file" >&2; exit 1; }
done
low=200             # 남은 메모리가 이보다(MB) 적어지면 Orin이 멈추기 전에 모델을 끈다
available() { awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo; }

here="$(cd "$(dirname "$0")" && pwd)"
log="$HOME/mobi_backup_$name.log"
result="$HOME/mobi_talk_check_$name.txt"
if [[ -e "$result" ]]; then mv "$result" "$result.old"; fi      # 켜지 못했는데 옛 결과를 새것으로 보지 않게
before="$(available)"
need=$([[ $name == 2b ]] && echo 2100 || echo 4000)      # 파일의 절반쯤은 저장장치에 둔 채로 쓴다
if (( before < need )); then
    echo "남은 메모리가 ${before}MB라 켜지 않습니다 (${need}MB쯤 필요). mobi.sh나 브라우저를 끄고 다시 하세요." >&2
    exit 1
fi
echo "켜기 전 남은 메모리 ${before}MB · $name 켜는 중..."
"$server" -m "$model" "${extra[@]}" --load-mode mmap --lazy-mode on --fit off -c 2048 -np 1 -ngl 99 -b 256 -ub 128 --cache-ram 0 --jinja --host 127.0.0.1 --port "$port" >"$log" 2>&1 &
pid=$!
( while kill -0 "$pid" 2>/dev/null; do
      if (( $(available) < low )); then
          echo "메모리가 ${low}MB 아래로 떨어져 모델을 껐습니다." | tee -a "$log" >&2
          kill -9 "$pid"
      fi
      sleep 0.3
  done ) &
guard=$!
trap 'kill "$pid" "$guard" 2>/dev/null || true; wait "$pid" "$guard" 2>/dev/null || true' EXIT
started=$SECONDS
until curl --noproxy '*' -fs -m 2 "http://127.0.0.1:$port/health" >/dev/null 2>&1; do
    if ! kill -0 "$pid" 2>/dev/null || (( SECONDS - started > 180 )); then
        echo "켜지 못했습니다. 기록의 끝부분:" >&2
        tail -15 "$log" >&2
        exit 1
    fi
    sleep 1
done
echo "$((SECONDS - started))초 만에 켜짐 · 남은 메모리 $(available)MB"
MOBI_SLM_URL="http://127.0.0.1:$port/v1/chat/completions" no_proxy=127.0.0.1 python3 "$here/talk_check.py" --backup --out "$result"
after="$(available)"
echo "대화가 끝난 뒤 남은 메모리 ${after}MB (켜기 전보다 $((before - after))MB 줄어듦)" | tee -a "$result"
