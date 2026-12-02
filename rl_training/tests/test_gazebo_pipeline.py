"""Tests validating 3D Gazebo Harmonic SDF, ros_gz_bridge YAML, GazeboCareEnv, and STORM demo."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np
import yaml

from rl_training.common.schema import STATE_DIM, TOTAL_ACTION_DIM, HighLevelIntent
from rl_training.envs.gazebo_care_env import GazeboCareEnv, MockGazeboBackend, euler_to_quaternion
from rl_training.scripts.train_gazebo_demo import run_gazebo_storm_training


RL_ROOT = _REPO_ROOT / "rl_training"


def test_gazebo_sdf_and_bridge_validity() -> None:
    sdf_path = RL_ROOT / "gazebo" / "worlds" / "mobi_living_room.sdf"
    bridge_path = RL_ROOT / "gazebo" / "config" / "ros_gz_bridge.yaml"

    root = ET.fromstring(sdf_path.read_text(encoding="utf-8"))
    assert root.tag == "sdf"
    world = root.find("world")
    assert world is not None and world.attrib["name"] == "mobi_living_room"

    model_names = {m.attrib["name"] for m in world.findall("model")}
    assert {"mobi", "elder", "sofa", "coffee_table", "living_room_floor", "room_walls"}.issubset(model_names)

    sdf_text = sdf_path.read_text(encoding="utf-8")
    for required in (
        "gz-sim-physics-system",
        "gz-sim-user-commands-system",
        "gz-sim-sensors-system",
        "gz-sim-diff-drive-system",
        "gz-sim-joint-position-controller-system",
        "neck_yaw_joint",
        "/cmd_vel",
        "/odom",
        "/scan",
        "/mobi/neck_yaw_cmd",
    ):
        assert required in sdf_text, f"Missing {required} in mobi_living_room.sdf"

    bridge_entries = yaml.safe_load(bridge_path.read_text(encoding="utf-8"))
    topics = {entry["ros_topic_name"] for entry in bridge_entries}
    assert {"/clock", "/cmd_vel", "/odom", "/scan", "/mobi/neck_yaw_cmd"}.issubset(topics)


def test_wsl_shell_scripts_lf_line_endings() -> None:
    for rel in (
        "scripts/setup_wsl_ros2_gazebo.sh",
        "gazebo/launch_mobi_gazebo.sh",
        "gazebo/worlds/mobi_living_room.sdf",
    ):
        raw = (RL_ROOT / rel).read_bytes()
        assert b"\r\n" not in raw, f"CRLF found in {rel}; WSL requires LF."


def test_gazebo_care_env_fall_and_lidar_shield() -> None:
    qx, qy, qz, qw = euler_to_quaternion(0.0, 1.52, 0.0)
    assert np.isclose(qx * qx + qy * qy + qz * qz + qw * qw, 1.0, atol=1e-6)

    mock = MockGazeboBackend(initial_min_lidar=2.5)
    env = GazeboCareEnv(backend=mock, max_steps=40, fall_episode_prob=1.0, step_dt=0.01)
    obs, info = env.reset(seed=7)
    assert obs.shape == (STATE_DIM,)
    assert any(p["name"] == "mobi" for p in mock.pose_history)
    assert any(p["name"] == "elder" and p["pitch"] == 0.0 for p in mock.pose_history)

    # Step until fall triggers and confirm elder 3D pose tips 90 deg (pitch > 1.0)
    approach_action = np.full((TOTAL_ACTION_DIM,), -1.0, dtype=np.float32)
    approach_action[int(HighLevelIntent.APPROACH_FRONT)] = 1.0
    for _ in range(30):
        obs, reward, term, trunc, info = env.step(approach_action)
        assert obs.shape == (STATE_DIM,)
        assert isinstance(reward, float)
    assert any(p["name"] == "elder" and p["pitch"] > 1.0 for p in mock.pose_history)

    # Force LiDAR < 0.50m and confirm SafetyShield stops wheels (/cmd_vel == 0, 0)
    mock.forced_min_lidar = 0.30
    env.step(approach_action)  # sync new LiDAR into aggregator
    _, _, _, _, info_stop = env.step(approach_action)
    assert "RPI_LIDAR_MIN_DIST" in info_stop["override_reason"]
    assert mock.cmd_vel_history[-1] == (0.0, 0.0)
    env.close()


def test_gazebo_storm_training_smoke_cuda(tmp_path: Path) -> None:
    ckpt = run_gazebo_storm_training(
        config_path=RL_ROOT / "configs" / "dev_1660.yaml",
        backend="mock",
        total_steps=96,
        episode_steps=48,
        seed=13,
        log_dir=tmp_path / "runs",
        save_path=tmp_path / "storm_gazebo_smoke.pt",
        print_every=32,
    )
    assert ckpt.exists()
