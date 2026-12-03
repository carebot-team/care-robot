#!/usr/bin/env bash
set -eo pipefail

root=$(cd -- "$(dirname -- "$0")" && pwd)
state=${MOBI_ROS_STATE_DIR:-"$HOME/mobi_fall_ros2_build"}
if [[ ! -r /opt/ros/jazzy/setup.bash ]]; then
    printf '%s\n' 'ROS 2 Jazzy가 설치된 WSL Ubuntu에서 실행해 주세요.' >&2
    exit 1
fi
source /opt/ros/jazzy/setup.bash

missing=()
for pkg in turtlebot3_gazebo nav2_bringup nav2_map_server ros_gz_sim ros_gz_bridge ros_gz_image rviz2; do
    if ! ros2 pkg prefix "$pkg" >/dev/null 2>&1; then
        missing+=("ros-jazzy-${pkg//_/-}")
    fi
done
if (( ${#missing[@]} > 0 )); then
    printf '%s\n' 'Gazebo와 Nav2 실행에 필요한 패키지를 설치해 주세요.' >&2
    printf 'sudo apt install %s ros-jazzy-navigation2\n' "${missing[*]}" >&2
    exit 1
fi
if [[ ! -r "$state/install/care_bringup/share/care_bringup/package.xml" ]]; then
    bash "$root/build.sh"
fi
source "$state/install/local_setup.bash"
export ROS_DOMAIN_ID=${MOBI_SIM_DOMAIN_ID:-63}
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export GZ_PARTITION="mobi_ros2_$(date +%s%N)"
exec ros2 launch care_bringup sim.launch.py "$@"
