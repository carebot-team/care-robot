#!/usr/bin/env bash
set -eo pipefail

root=$(cd -- "$(dirname -- "$0")" && pwd)
state=${MOBI_ROS_STATE_DIR:-"$HOME/mobi_fall_ros2_build"}

if [[ ! -r /opt/ros/jazzy/setup.bash ]]; then
    printf '%s\n' 'ROS 2 Jazzy 환경이 필요합니다. WSL Ubuntu 또는 Orin에서 실행해 주세요.' >&2
    exit 1
fi
source /opt/ros/jazzy/setup.bash
if ! command -v colcon >/dev/null; then
    printf '%s\n' 'colcon이 없습니다. sudo apt install python3-colcon-common-extensions' >&2
    exit 1
fi

mkdir -p -- "$state"
cd -- "$state"
colcon --log-base "$state/log" build --base-paths "$root/src" \
    --build-base "$state/build" --install-base "$state/install"
