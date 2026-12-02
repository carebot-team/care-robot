#!/usr/bin/env bash
set -euo pipefail

# ROS 2 Jazzy + Gazebo Harmonic + Nav2 + TurtleBot3 setup script for WSL2 Ubuntu 24.04

if [[ ! -f /etc/os-release ]] || ! grep -q 'VERSION_CODENAME=noble' /etc/os-release; then
    echo "Error: Ubuntu 24.04 (noble) is required." >&2
    exit 1
fi

sudo apt-get update
sudo apt-get install -y software-properties-common curl gnupg lsb-release
sudo add-apt-repository -y universe

# Add ROS 2 apt repository
sudo curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
    -o /usr/share/keyrings/ros-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu $(. /etc/os-release && echo "$UBUNTU_CODENAME") main" \
    | sudo tee /etc/apt/sources.list.d/ros2.list > /dev/null

sudo apt-get update
sudo apt-get install -y \
    ros-jazzy-desktop \
    ros-jazzy-ros-gz \
    ros-jazzy-navigation2 \
    ros-jazzy-nav2-bringup \
    ros-jazzy-turtlebot3 \
    ros-jazzy-turtlebot3-simulations \
    ros-jazzy-slam-toolbox \
    python3-colcon-common-extensions \
    python3-rosdep \
    python3-vcstool

if [[ ! -f /etc/ros/rosdep/sources.list.d/20-default.list ]]; then
    sudo rosdep init
fi
rosdep update

if ! grep -q "source /opt/ros/jazzy/setup.bash" "$HOME/.bashrc"; then
    {
        echo ""
        echo "# ROS 2 Jazzy & Mobi defaults"
        echo "source /opt/ros/jazzy/setup.bash"
        echo "export TURTLEBOT3_MODEL=waffle_pi"
    } >> "$HOME/.bashrc"
fi

echo "ROS 2 Jazzy + Gazebo Harmonic + TurtleBot3 setup complete."
echo "Run: source ~/.bashrc"
