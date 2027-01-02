#!/usr/bin/env bash
# PC의 Gemma와 끊겼을 때 대신 대답할 작은 모델(카나나 1.3B)을 Orin에 켜 둔다. start-mobi-ros.sh가 부른다.
#   backup-model.sh <모비의 프로세스 번호>    모비가 끝나면 함께 꺼진다
# 메모리가 모자라면 켜지 않고, 도는 중에 모자라지면 이 모델만 끈다 (낙상 감지가 먼저다). MOBI_BACKUP=0이면 쓰지 않는다.
set -uo pipefail

owner="${1:?모비의 프로세스 번호가 필요합니다}"
port=18099                   # robot_runtime.py의 BACKUP_URL과 같게
server="${MOBI_BACKUP_SERVER:-$HOME/llama.cpp/build/bin/llama-server}"
model="${MOBI_BACKUP_MODEL:-$HOME/mobi/archive/legacy-models/kanana/kanana-care-v8-B-q4km.gguf}"
need=2600                    # 켤 때 있어야 하는 메모리(MB). 12/31 실측 사용량 1.6GB + 여유 1GB
low=300                      # 이보다(MB) 적게 남으면 끈다
available() { awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo; }

if [[ ! -x "$server" || ! -r "$model" ]]; then
    echo "[백업 모델] 파일이 없어 쓰지 않음: $server, $model"
    exit 0
fi
sleep "${MOBI_BACKUP_DELAY:-20}"           # 카메라와 낙상 감지가 메모리를 먼저 쓰게 한다
kill -0 "$owner" 2>/dev/null || exit 0
if (( $(available) < need )); then
    echo "[백업 모델] 남은 메모리 $(available)MB라 켜지 않음 (${need}MB 필요)"
    exit 0
fi
(
    echo 1000 >/proc/self/oom_score_adj     # 메모리가 갑자기 바닥나면 리눅스가 낙상 감지 말고 이 모델부터 끄게 한다
    exec "$server" -m "$model" -c 2048 -np 1 -ngl 99 -b 256 -ub 128 --cache-ram 0 --jinja --host 127.0.0.1 --port "$port"
) >"$HOME/mobi_backup.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null' EXIT
trap 'exit 0' INT TERM HUP
echo "[백업 모델] 켜는 중 · PC와 끊기면 대신 대답함"
while kill -0 "$owner" 2>/dev/null; do
    if ! kill -0 "$pid" 2>/dev/null; then
        echo "[백업 모델] 꺼짐 · 기록: $HOME/mobi_backup.log"
        exit 0
    fi
    if (( $(available) < low )); then
        kill -9 "$pid"                      # 바로 비워야 하니 정리를 기다리지 않는다
        echo "[백업 모델] 메모리가 ${low}MB 아래라 끔"
        exit 0
    fi
    sleep 0.2
done
