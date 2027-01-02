#!/usr/bin/env bash
set -eo pipefail

workspace_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

export STT_URL="${STT_URL:-http://127.0.0.1:18083}"
export MOBI_ROS_STATE_DIR="${MOBI_ROS_STATE_DIR:-$HOME/mobi_ai_readme_build}"

# PC와 끊겼을 때 대신 대답할 작은 모델. 끄려면 MOBI_BACKUP=0
if [[ "${MOBI_BACKUP:-1}" != 0 ]]; then
    bash "$workspace_dir/../AI/orin/backup-model.sh" "$$" &      # exec 뒤에도 번호는 그대로라 모비가 끝나면 함께 꺼진다
fi

exec bash "$workspace_dir/run-real.sh" "$@"
