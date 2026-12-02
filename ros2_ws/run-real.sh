#!/usr/bin/env bash
set -eo pipefail

root=$(cd -- "$(dirname -- "$0")" && pwd)
state=${MOBI_ROS_STATE_DIR:-"$HOME/mobi_fall_ros2_build"}
if [[ ! -r /opt/ros/jazzy/setup.bash ]]; then
    printf '%s\n' 'ROS 2 Jazzy가 설치된 Orin에서 실행해 주세요.' >&2
    exit 1
fi
source /opt/ros/jazzy/setup.bash
if [[ ! -r "$state/install/care_bringup/share/care_bringup/package.xml" ]]; then
    bash "$root/build.sh"
fi
source "$state/install/local_setup.bash"
exec ros2 launch care_bringup real.launch.py "$@"
