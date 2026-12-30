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

# AI/orin/robot-start.sh와 같은 설정 파일 (TYPECAST_API_KEY, DASHBOARD_ADMIN_PIN 등)
config="${XDG_CONFIG_HOME:-$HOME/.config}/care-robot/env"
if [[ -r "$config" ]]; then
    source "$config"
fi

# AI 코드가 쓰는 파이썬 패키지(OpenCV, faster-whisper 등)가 pyvenv에만 있으면 자동으로 지정
args=("$@")
runtime=$(cd -- "$root/../AI/orin" && pwd)
for name in runtime_dir talk_runtime_dir; do
    if [[ " $* " != *" $name:="* ]]; then
        args+=("$name:=$runtime")
    fi
done
venv_site="${ROBOT_VENV:-$HOME/pyvenv}/lib/python3.12/site-packages"
if [[ " $* " != *" python_site_packages:="* && -d "$venv_site" ]]; then
    args+=("python_site_packages:=$venv_site")
fi
# 카메라 영상이 프로그램 사이에서 빠지지 않게 공유 메모리를 늘린다
export FASTRTPS_DEFAULT_PROFILES_FILE="${FASTRTPS_DEFAULT_PROFILES_FILE:-$root/fastdds.xml}"
exec ros2 launch care_bringup real.launch.py "${args[@]}"
