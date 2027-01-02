#!/usr/bin/env bash
# Orin 안에서 대답할 Gemma(구글 QAT 4B, 눈 포함)를 켜 둔다. PC의 Gemma와 끊기면 이 모델이 대답한다. start-mobi-ros.sh가 부른다.
#   backup-model.sh <모비의 프로세스 번호>    모비가 끝나면 함께 꺼진다
# 메모리가 모자라면 켜지 않고, 도는 중에 모자라지면 이 모델만 끈다 (낙상 감지가 먼저다). MOBI_BACKUP=0이면 쓰지 않는다.
set -uo pipefail

owner="${1:?모비의 프로세스 번호가 필요합니다}"
port=18099                   # robot_runtime.py의 BACKUP_URL과 같게
server="${MOBI_BACKUP_SERVER:-$HOME/llama.cpp/build/bin/llama-server}"
model="${MOBI_BACKUP_MODEL:-$HOME/mobi/models/gemma-4-E4B-it-qat-q4_0.gguf}"
eyes="${MOBI_BACKUP_EYES:-$HOME/mobi/models/mmproj-qat-vision-Q8.gguf}"      # 소리 듣는 부분을 뺀 눈
need=4000                    # 켤 때 있어야 하는 메모리(MB). 센터 PC 실측 3.3GB(눈 포함) + 여유 0.7GB. Orin에서는 아직 재지 않았다
low=200                      # 이보다(MB) 적게 남으면 끈다
available() { awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo; }

if [[ ! -x "$server" || ! -r "$model" || ! -r "$eyes" ]]; then
    echo "[Orin Gemma] 파일이 없어 쓰지 않음: $server, $model, $eyes"
    exit 0
fi
sleep "${MOBI_BACKUP_DELAY:-20}"           # 카메라와 낙상 감지가 메모리를 먼저 쓰게 한다
kill -0 "$owner" 2>/dev/null || exit 0
if (( $(available) < need )); then
    echo "[Orin Gemma] 남은 메모리 $(available)MB라 켜지 않음 (${need}MB 필요)"
    exit 0
fi
(
    echo 1000 >/proc/self/oom_score_adj     # 메모리가 갑자기 바닥나면 리눅스가 낙상 감지 말고 이 모델부터 끄게 한다
    # lazy-mode: 큰 표(2.2GB)를 메모리에 올리지 않고 저장장치에서 필요한 줄만 읽는다. 기본값은 4GB가 넘는 표에만 켜져서 직접 켠다
    # fit off: 남은 메모리를 보고 설정을 스스로 바꾸지 않게 한다 (Orin Nano에서 메모리가 남아도 켜다가 죽은 사례가 있다)
    # np 2: 자리 0은 대화, 1은 장면과 짧은 질문(robot_runtime.py, people_utils.py). 자리마다 2048토큰이라 c는 두 배
    # swa-full: 앞 대화를 통째로 외워 바뀐 데부터만 읽는다 (센터 PC에서 대답마다 629토큰 → 130토큰). 중간 저장(하나에 20MB)도 쌓지 않는다
    # ctk, ctv: 외운 것을 8비트로 줄여 80MB를 아낀다. 대답은 거의 그대로였다
    exec "$server" -m "$model" --load-mode mmap --lazy-mode on --fit off --mmproj "$eyes" --image-max-tokens 140 -c 4096 -np 2 --swa-full -fa on -ctk q8_0 -ctv q8_0 -ngl 99 -b 256 -ub 128 --cache-ram 0 --jinja --host 127.0.0.1 --port "$port"
) >"$HOME/mobi_backup.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null' EXIT
trap 'exit 0' INT TERM HUP
echo "[Orin Gemma] 켜는 중 · PC와 끊기면 대신 대답함"
while kill -0 "$owner" 2>/dev/null; do
    if ! kill -0 "$pid" 2>/dev/null; then
        echo "[Orin Gemma] 꺼짐 · 기록: $HOME/mobi_backup.log"
        exit 0
    fi
    if (( $(available) < low )); then
        kill -9 "$pid"                      # 바로 비워야 하니 정리를 기다리지 않는다
        echo "[Orin Gemma] 메모리가 ${low}MB 아래라 끔"
        exit 0
    fi
    sleep 0.2
done
