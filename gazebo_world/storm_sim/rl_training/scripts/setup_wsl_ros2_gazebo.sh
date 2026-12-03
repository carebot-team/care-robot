#!/usr/bin/env bash
set -euo pipefail

# One-command ROS 2 Jazzy + Gazebo Harmonic + WSL CUDA PyTorch setup for Ubuntu 24.04

if [[ ! -f /etc/os-release ]] || ! grep -q 'VERSION_CODENAME=noble' /etc/os-release; then
    echo "Error: Ubuntu 24.04 (noble) is required." >&2
    exit 1
fi

echo "[1/4] Updating apt and adding ROS 2 Jazzy repository..."
sudo apt-get update
sudo apt-get install -y software-properties-common curl gnupg lsb-release python3-venv python3-pip
sudo add-apt-repository -y universe

sudo curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
    -o /usr/share/keyrings/ros-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu $(. /etc/os-release && echo "$UBUNTU_CODENAME") main" \
    | sudo tee /etc/apt/sources.list.d/ros2.list > /dev/null

echo "[2/4] Installing ROS 2 Jazzy + Gazebo Harmonic + Nav2 + TurtleBot3..."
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

echo "[3/4] Creating unified WSL Python venv (rclpy + CUDA PyTorch + Gymnasium)..."
VENV_DIR="$HOME/mobi_wsl_venv"
if [[ ! -d "$VENV_DIR" ]]; then
    python3 -m venv --system-site-packages "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install torch torchvision --index-url https://download.pytorch.org/whl/cu124
"$VENV_DIR/bin/pip" install "numpy>=1.26,<2.0" gymnasium pyyaml einops tqdm tensorboard onnx onnxruntime

echo "[4/4] Adding ROS 2 Jazzy & venv helpers to ~/.bashrc..."
if ! grep -q "source /opt/ros/jazzy/setup.bash" "$HOME/.bashrc"; then
    {
        echo ""
        echo "# ROS 2 Jazzy & Mobi defaults"
        echo "source /opt/ros/jazzy/setup.bash"
        echo "export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST"
        echo "export TURTLEBOT3_MODEL=waffle_pi"
        echo "alias mobi-venv='source \$HOME/mobi_wsl_venv/bin/activate'"
    } >> "$HOME/.bashrc"
fi

echo ""
echo "Setup complete! Open a new WSL2 Ubuntu-24.04 shell or run: source ~/.bashrc"
echo "  1) Build ROS 2 Gazebo pkg: bash <care-robot>/gazebo_world/build_gazebo_ws.sh"
echo "  2) 40-min STORM Training:  bash <care-robot>/gazebo_world/run_train4060_gazebo.sh --mode train-only --minutes 40"
echo "  3) 3D Gazebo Evaluation:   bash <care-robot>/gazebo_world/run_train4060_gazebo.sh --mode eval"
