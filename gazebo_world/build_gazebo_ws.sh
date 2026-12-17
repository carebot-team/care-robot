#!/usr/bin/env bash
set -eo pipefail

# gazebo_world/ros2_pkg (lidar_wander) 단독 colcon 빌드 스크립트
# 빌드 산출물은 저장소 외부(기본: ~/mobi_gazebo_world_build)에 생성해 git을 깨끗하게 유지합니다.

root=$(cd -- "$(dirname -- "$0")" && pwd)
state=${MOBI_GAZEBO_STATE_DIR:-"$HOME/mobi_gazebo_world_build"}

if [[ ! -r /opt/ros/jazzy/setup.bash ]]; then
    printf '%s\n' 'ROS 2 Jazzy 환경이 필요합니다. WSL Ubuntu 24.04에서 실행해 주세요.' >&2
    exit 1
fi
source /opt/ros/jazzy/setup.bash

if ! command -v colcon >/dev/null; then
    printf '%s\n' 'colcon이 없습니다: sudo apt install python3-colcon-common-extensions' >&2
    exit 1
fi

mkdir -p -- "$state"
cd -- "$state"
colcon --log-base "$state/log" build \
    --base-paths "$root/ros2_pkg" \
    --build-base "$state/build" \
    --install-base "$state/install"

printf '\n[완료] lidar_wander 빌드 완료: %s/install\n' "$state"
printf '환경 적용: source %s/install/local_setup.bash\n' "$state"
