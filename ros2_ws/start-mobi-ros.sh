#!/usr/bin/env bash
set -eo pipefail

workspace_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

export STT_URL="${STT_URL:-http://127.0.0.1:18083}"
export MOBI_ROS_STATE_DIR="${MOBI_ROS_STATE_DIR:-$HOME/mobi_ai_readme_build}"

exec bash "$workspace_dir/run-real.sh" "$@"
