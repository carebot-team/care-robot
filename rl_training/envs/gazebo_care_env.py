"""Gymnasium environment bridging Gazebo Harmonic (ROS 2 Jazzy) to STORM/PPO."""

from __future__ import annotations

import math
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import gymnasium as gym
import numpy as np
from gymnasium import spaces

from rl_training.common.safety_shield import SafetyShield
from rl_training.common.schema import (
    DEPTH_GRID_SIZE,
    STATE_DIM,
    TOTAL_ACTION_DIM,
    CameraPerceptionPacket,
    EmotionInternalState,
    Esp32FacePacket,
    HighLevelIntent,
    MicInteractionPacket,
    RpiBasePacket,
    Stm32BodyPacket,
    decode_raw_action,
)
from rl_training.common.state_aggregator import StateAggregator

try:  # Guard ROS 2 imports so Windows unit tests run via MockGazeboBackend
    import rclpy
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import Float64

    HAS_ROS2 = True
except ImportError:  # pragma: no cover - Windows host without rclpy
    HAS_ROS2 = False


@dataclass
class GazeboTelemetry:
    """Latest robot odometry and 3-sector LiDAR readings from Gazebo."""

    robot_x: float = -1.2
    robot_y: float = -0.8
    robot_yaw: float = 0.0
    lin_vel: float = 0.0
    ang_vel: float = 0.0
    min_lidar_dist_m: float = 3.0
    lidar_left_m: float = 3.0
    lidar_front_m: float = 3.0
    lidar_right_m: float = 3.0
    stamp: float = 0.0


def euler_to_quaternion(roll: float, pitch: float, yaw: float) -> tuple[float, float, float, float]:
    """Convert RPY (rad) to (qx, qy, qz, qw) quaternion for Gazebo set_pose."""
    cr, sr = math.cos(roll * 0.5), math.sin(roll * 0.5)
    cp, sp = math.cos(pitch * 0.5), math.sin(pitch * 0.5)
    cy, sy = math.cos(yaw * 0.5), math.sin(yaw * 0.5)
    qw = cr * cp * cy + sr * sp * sy
    qx = sr * cp * cy - cr * sp * sy
    qy = cr * sp * cy + sr * cp * sy
    qz = cr * cp * sy - sr * sp * cy
    return qx, qy, qz, qw


class GazeboBackend(ABC):
    """Transport abstraction separating ROS 2/Gazebo Harmonic from unit-test mocks."""

    @abstractmethod
    def get_telemetry(self) -> GazeboTelemetry:
        raise NotImplementedError

    @abstractmethod
    def send_cmd_vel(self, lin_x: float, ang_z: float) -> None:
        raise NotImplementedError

    @abstractmethod
    def send_neck_yaw(self, yaw_rad: float) -> None:
        raise NotImplementedError

    @abstractmethod
    def set_entity_pose(
        self, name: str, x: float, y: float, z: float, roll: float, pitch: float, yaw: float
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def step_wait(self, dt_sec: float) -> None:
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError


class Ros2GazeboBackend(GazeboBackend):  # pragma: no cover - runs in WSL2 / Ubuntu ROS 2 Jazzy
    """Live ROS 2 Jazzy <-> Gazebo Harmonic (gz-sim 8) backend."""

    def __init__(self, world_name: str = "mobi_living_room") -> None:
        if not HAS_ROS2:
            raise RuntimeError(
                "rclpy가 감지되지 않았습니다. WSL2 Ubuntu-24.04에서 ROS 2 Jazzy와 ~/mobi_wsl_venv를 활성화한 뒤 실행하세요."
            )
        self.world_name = world_name
        if not rclpy.ok():
            rclpy.init()
        self.node = Node("mobi_gazebo_rl_bridge")
        self._telem = GazeboTelemetry()

        qos_sensor = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.VOLATILE,
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
        )
        self.node.create_subscription(Odometry, "/odom", self._on_odom, qos_sensor)
        self.node.create_subscription(LaserScan, "/scan", self._on_scan, qos_sensor)
        self.pub_cmd = self.node.create_publisher(Twist, "/cmd_vel", 10)
        self.pub_neck = self.node.create_publisher(Float64, "/mobi/neck_yaw_cmd", 10)

    def _on_odom(self, msg: Any) -> None:
        pos = msg.pose.pose.position
        ori = msg.pose.pose.orientation
        siny_cosp = 2.0 * (ori.w * ori.z + ori.x * ori.y)
        cosy_cosp = 1.0 - 2.0 * (ori.y * ori.y + ori.z * ori.z)
        self._telem.robot_x = float(pos.x)
        self._telem.robot_y = float(pos.y)
        self._telem.robot_yaw = float(math.atan2(siny_cosp, cosy_cosp))
        self._telem.lin_vel = float(msg.twist.twist.linear.x)
        self._telem.ang_vel = float(msg.twist.twist.angular.z)
        self._telem.stamp = time.monotonic()

    def _on_scan(self, msg: Any) -> None:
        ranges = np.asarray(msg.ranges, dtype=np.float32)
        if ranges.size == 0:
            return
        angles = msg.angle_min + np.arange(ranges.size, dtype=np.float32) * msg.angle_increment
        valid = np.isfinite(ranges) & (ranges >= msg.range_min) & (ranges <= msg.range_max)
        if not np.any(valid):
            return
        r_valid = ranges[valid]
        a_valid = angles[valid]

        def _sector_min(lo: float, hi: float) -> float:
            mask = (a_valid >= lo) & (a_valid <= hi)
            return float(np.min(r_valid[mask])) if np.any(mask) else 5.0

        front = _sector_min(-0.52, 0.52)
        left = _sector_min(0.52, 2.35)
        right = _sector_min(-2.35, -0.52)
        self._telem.lidar_front_m = front
        self._telem.lidar_left_m = left
        self._telem.lidar_right_m = right
        self._telem.min_lidar_dist_m = float(np.min(r_valid))

    def get_telemetry(self) -> GazeboTelemetry:
        rclpy.spin_once(self.node, timeout_sec=0.005)
        return self._telem

    def send_cmd_vel(self, lin_x: float, ang_z: float) -> None:
        msg = Twist()
        msg.linear.x = float(lin_x)
        msg.angular.z = float(ang_z)
        self.pub_cmd.publish(msg)

    def send_neck_yaw(self, yaw_rad: float) -> None:
        msg = Float64()
        msg.data = float(yaw_rad)
        self.pub_neck.publish(msg)

    def set_entity_pose(
        self, name: str, x: float, y: float, z: float, roll: float, pitch: float, yaw: float
    ) -> None:
        qx, qy, qz, qw = euler_to_quaternion(roll, pitch, yaw)
        req = (
            f'name: "{name}" '
            f"position {{ x: {x:.4f} y: {y:.4f} z: {z:.4f} }} "
            f"orientation {{ x: {qx:.5f} y: {qy:.5f} z: {qz:.5f} w: {qw:.5f} }}"
        )
        subprocess.run(
            [
                "gz",
                "service",
                "-s",
                f"/world/{self.world_name}/set_pose",
                "--reqtype",
                "gz.msgs.Pose",
                "--reptype",
                "gz.msgs.Boolean",
                "--timeout",
                "500",
                "--req",
                req,
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def step_wait(self, dt_sec: float) -> None:
        end = time.monotonic() + dt_sec
        while time.monotonic() < end:
            rclpy.spin_once(self.node, timeout_sec=0.01)

    def close(self) -> None:
        self.send_cmd_vel(0.0, 0.0)
        self.node.destroy_node()


class MockGazeboBackend(GazeboBackend):
    """Lightweight deterministic mock backend for Windows testing without Gazebo."""

    def __init__(self, initial_min_lidar: float = 2.5) -> None:
        self._telem = GazeboTelemetry(
            min_lidar_dist_m=initial_min_lidar,
            lidar_left_m=initial_min_lidar,
            lidar_front_m=initial_min_lidar,
            lidar_right_m=initial_min_lidar,
        )
        self.last_lin = 0.0
        self.last_ang = 0.0
        self.last_neck_yaw = 0.0
        self.pose_history: list[dict[str, Any]] = []
        self.cmd_vel_history: list[tuple[float, float]] = []
        self.forced_min_lidar: float | None = None

    def get_telemetry(self) -> GazeboTelemetry:
        return self._telem

    def send_cmd_vel(self, lin_x: float, ang_z: float) -> None:
        self.last_lin = float(lin_x)
        self.last_ang = float(ang_z)
        self.cmd_vel_history.append((self.last_lin, self.last_ang))

    def send_neck_yaw(self, yaw_rad: float) -> None:
        self.last_neck_yaw = float(yaw_rad)

    def set_entity_pose(
        self, name: str, x: float, y: float, z: float, roll: float, pitch: float, yaw: float
    ) -> None:
        self.pose_history.append(
            {"name": name, "x": x, "y": y, "z": z, "roll": roll, "pitch": pitch, "yaw": yaw}
        )
        if name == "mobi":
            self._telem.robot_x = float(x)
            self._telem.robot_y = float(y)
            self._telem.robot_yaw = float(yaw)
            self._telem.lin_vel = 0.0
            self._telem.ang_vel = 0.0

    def step_wait(self, dt_sec: float) -> None:
        # Advance simple kinematics so mock steps evolve smoothly
        self._telem.lin_vel = self.last_lin
        self._telem.ang_vel = self.last_ang
        self._telem.robot_x = float(
            np.clip(self._telem.robot_x + self.last_lin * math.cos(self._telem.robot_yaw) * dt_sec, -2.8, 2.8)
        )
        self._telem.robot_y = float(
            np.clip(self._telem.robot_y + self.last_lin * math.sin(self._telem.robot_yaw) * dt_sec, -2.8, 2.8)
        )
        self._telem.robot_yaw = (self._telem.robot_yaw + self.last_ang * dt_sec + math.pi) % (2.0 * math.pi) - math.pi
        if self.forced_min_lidar is not None:
            self._telem.min_lidar_dist_m = self.forced_min_lidar
            self._telem.lidar_front_m = self.forced_min_lidar
        self._telem.stamp += dt_sec

    def close(self) -> None:
        self.send_cmd_vel(0.0, 0.0)


class GazeboCareEnv(gym.Env):
    """3D Gazebo Harmonic Gymnasium environment matching CareSimEnv's 30D/9D contract."""

    DT = 0.1
    MAX_LIN_VEL = 0.24
    MAX_ANG_VEL = 1.40
    D435_FOV_HALF = math.radians(35.0)
    D435_MAX_RANGE = 4.5

    def __init__(
        self,
        backend: str | GazeboBackend = "ros2",
        max_steps: int = 120,
        fall_episode_prob: float = 0.5,
        step_dt: float = 0.1,
    ) -> None:
        super().__init__()
        if isinstance(backend, GazeboBackend):
            self.backend = backend
        elif backend == "ros2":
            self.backend = Ros2GazeboBackend()
        elif backend == "mock":
            self.backend = MockGazeboBackend()
        else:
            raise ValueError(f"Unsupported backend: {backend}")

        self.max_steps = max_steps
        self.fall_episode_prob = fall_episode_prob
        self.step_dt = step_dt
        self.aggregator = StateAggregator()
        self.shield = SafetyShield()

        self.observation_space = spaces.Box(low=-1.0, high=1.0, shape=(STATE_DIM,), dtype=np.float32)
        self.action_space = spaces.Box(low=-1.0, high=1.0, shape=(TOTAL_ACTION_DIM,), dtype=np.float32)

        self._obstacles = [(-1.4, 1.1, 0.45), (1.3, -1.0, 0.38)]
        self.step_count = 0
        self.sim_time = 0.0
        self.neck_yaw = 0.0
        self.neck_pitch = 0.0
        self.elder_x = 1.4
        self.elder_y = 0.6
        self.elder_yaw = math.pi
        self.elder_mood = 0.0
        self.elder_falling = False
        self.elder_fall_trigger_step = -1
        self.elder_fall_hold = 0.0
        self.fall_verified = False
        self.speak_timer = 0.0
        self.since_last_chat_min = 10.0
        self.joy = 0.5
        self.gloom = 0.1
        self.worry = 0.1
        self.intimacy = 0.5

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[np.ndarray, dict[str, Any]]:
        super().reset(seed=seed)
        self.step_count = 0
        self.sim_time = 0.0
        self.neck_yaw = 0.0
        self.neck_pitch = 0.0

        rx = float(self.np_random.uniform(-1.9, -0.8))
        ry = float(self.np_random.uniform(-1.5, 0.4))
        ryaw = float(self.np_random.uniform(-0.8, 0.8))
        self.elder_x = float(self.np_random.uniform(0.6, 2.0))
        self.elder_y = float(self.np_random.uniform(-0.3, 1.8))
        self.elder_yaw = math.pi
        self.elder_mood = float(self.np_random.uniform(-0.5, 0.6))

        self.elder_falling = False
        if self.np_random.random() < self.fall_episode_prob:
            self.elder_fall_trigger_step = int(self.np_random.integers(15, max(16, self.max_steps // 2)))
        else:
            self.elder_fall_trigger_step = -1
        self.elder_fall_hold = 0.0
        self.fall_verified = False
        self.speak_timer = 0.0
        self.since_last_chat_min = 8.0
        self.joy, self.gloom, self.worry, self.intimacy = 0.5, 0.1, 0.1, 0.5

        self.backend.send_cmd_vel(0.0, 0.0)
        self.backend.send_neck_yaw(0.0)
        self.backend.set_entity_pose("mobi", rx, ry, 0.04, 0.0, 0.0, ryaw)
        self.backend.set_entity_pose("elder", self.elder_x, self.elder_y, 0.0, 0.0, 0.0, self.elder_yaw)
        self.backend.step_wait(0.05)

        self.aggregator.reset(now_sec=0.0)
        self._sync_sensors()
        obs, _ = self.aggregator.build_observation(self.sim_time)
        return obs, self._build_info("", False)

    def step(self, action: np.ndarray) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        self.step_count += 1
        self.sim_time += self.DT

        raw_action = decode_raw_action(action)
        cmd = self.shield.filter(raw_action, self.aggregator)

        telem = self.backend.get_telemetry()
        self.neck_yaw = cmd.neck_yaw_rad
        self.neck_pitch = cmd.neck_pitch_rad
        self.backend.send_neck_yaw(self.neck_yaw)

        # Translate high-level verified intent into differential-drive /cmd_vel (emotion-modulated speed)
        max_v = self.MAX_LIN_VEL * float(np.clip(cmd.speed_scale, 0.25, 1.0))
        max_w = self.MAX_ANG_VEL * float(np.clip(0.5 + 0.5 * cmd.speed_scale, 0.4, 1.0))
        if cmd.stop_wheels or cmd.hesitation_pause:
            lin_x = 0.0
            ang_z = (
                float(0.28 * cmd.tremble_intensity * math.sin(self.sim_time * 18.0))
                if (cmd.tremble_intensity >= 0.35 and not cmd.hesitation_pause)
                else 0.0
            )
        elif cmd.intent == HighLevelIntent.SEEK_COVER_OR_COWER:
            # Scurry away toward the sofa cover corner with startled weave
            ox, oy, _ = self._obstacles[0]
            dx, dy = (ox - 0.5) - telem.robot_x, (oy + 0.3) - telem.robot_y
            weave = 0.35 * math.sin(self.sim_time * 7.0)
            heading_err = self._wrap_angle(math.atan2(dy, dx) + weave - telem.robot_yaw)
            lin_x = float(np.clip(0.6 * math.hypot(dx, dy), 0.0, max_v)) if abs(heading_err) < 0.9 else 0.0
            ang_z = float(np.clip(1.8 * heading_err, -max_w, max_w))
        elif cmd.intent in (HighLevelIntent.APPROACH_FRONT, HighLevelIntent.CHECK_FALL_AROUND):
            dx = self.elder_x - telem.robot_x
            dy = self.elder_y - telem.robot_y
            dist = math.hypot(dx, dy)
            heading_err = self._wrap_angle(math.atan2(dy, dx) - telem.robot_yaw)
            desired_dist = 1.0 if cmd.intent == HighLevelIntent.CHECK_FALL_AROUND else cmd.target_dist_m
            lin_x = float(np.clip(0.5 * (dist - desired_dist), -0.05, max_v)) if abs(heading_err) < 0.7 else 0.0
            ang_z = float(np.clip(1.6 * heading_err, -max_w, max_w))
        else:
            dx = self.elder_x - telem.robot_x
            dy = self.elder_y - telem.robot_y
            heading_err = self._wrap_angle(math.atan2(dy, dx) - telem.robot_yaw)
            lin_x = 0.0
            ang_z = float(np.clip(0.8 * heading_err, -0.8 * cmd.speed_scale, 0.8 * cmd.speed_scale))

        self.backend.send_cmd_vel(lin_x, ang_z)

        # Trigger visible 3D fall in Gazebo by tipping the elder mannequin 90 deg onto the floor
        if self.step_count == self.elder_fall_trigger_step and not self.elder_falling:
            self.elder_falling = True
            self.elder_mood = -0.8
            self.backend.set_entity_pose("elder", self.elder_x, self.elder_y, 0.22, 0.0, 1.52, self.elder_yaw)

        if self.elder_falling:
            self.elder_fall_hold += self.DT

        if self.speak_timer > 0.0:
            self.speak_timer = max(0.0, self.speak_timer - self.DT)
        self.since_last_chat_min += self.DT / 60.0

        greeted_well = False
        if cmd.trigger_kanana_proactive and self.since_last_chat_min >= 2.0 and self.speak_timer <= 0.0:
            self.speak_timer = 3.0
            self.since_last_chat_min = 0.0
            if math.hypot(self.elder_x - telem.robot_x, self.elder_y - telem.robot_y) <= 2.2 and not self.elder_falling:
                greeted_well = True
                self.elder_mood = min(1.0, self.elder_mood + 0.25)

        self.backend.step_wait(self.step_dt)
        self._sync_sensors()

        telem = self.backend.get_telemetry()
        elder_dist = math.hypot(self.elder_x - telem.robot_x, self.elder_y - telem.robot_y)
        bearing_err = abs(
            self._wrap_angle(math.atan2(self.elder_y - telem.robot_y, self.elder_x - telem.robot_x) - (telem.robot_yaw + self.neck_yaw))
        )
        near_collision = telem.min_lidar_dist_m < 0.35 or elder_dist < 0.45

        reward = 0.0
        if near_collision:
            reward -= 1.5
        if self.elder_falling:
            if elder_dist <= 1.50 and bearing_err < 0.45:
                reward += 1.2
                self.fall_verified = True
            elif cmd.intent == HighLevelIntent.CHECK_FALL_AROUND:
                reward += 0.25
            else:
                reward -= 0.4
        else:
            if 0.95 <= elder_dist <= 1.65 and bearing_err < 0.40:
                reward += 0.15
            if greeted_well:
                reward += 0.8

        obs, _ = self.aggregator.build_observation(self.sim_time)
        truncated = self.step_count >= self.max_steps
        return obs, float(reward), False, truncated, self._build_info(cmd.override_reason, near_collision, cmd.intent.name)

    def _sync_sensors(self) -> None:
        telem = self.backend.get_telemetry()
        dx = self.elder_x - telem.robot_x
        dy = self.elder_y - telem.robot_y
        elder_dist = math.hypot(dx, dy)
        world_angle = math.atan2(dy, dx)
        cam_bearing = self._wrap_angle(world_angle - (telem.robot_yaw + self.neck_yaw))
        visible = (
            abs(cam_bearing) <= self.D435_FOV_HALF
            and elder_dist <= self.D435_MAX_RANGE
            and not self._is_occluded(telem.robot_x, telem.robot_y, self.elder_x, self.elder_y)
        )

        if not visible:
            face_emo, qwen_act = "unknown", "none"
        elif self.elder_falling or self.elder_mood <= -0.4:
            face_emo, qwen_act = "sad", ("cover_face" if self.elder_mood <= -0.5 else "none")
        elif self.elder_mood >= 0.35:
            face_emo, qwen_act = "happy", "smile"
        else:
            face_emo, qwen_act = "neutral", "none"
        fall_lvl = (
            ("confirmed" if self.elder_fall_hold >= 0.6 else "suspect")
            if (visible and self.elder_falling)
            else ""
        )

        self.aggregator.update_camera(
            CameraPerceptionPacket(
                stamp=self.sim_time,
                person_detected=visible,
                person_id="elder_01" if visible else "unknown",
                rel_dist_m=elder_dist if visible else 5.0,
                bearing_rad=self._wrap_angle(world_angle - telem.robot_yaw) if visible else 0.0,
                face_match_conf=0.90 if visible else 0.0,
                face_emotion=face_emo,
                qwen_action=qwen_act,
                valence=self.elder_mood if visible else 0.0,
                arousal=0.6 if (visible and self.elder_falling) else 0.25,
                fall_prob=0.92 if (visible and self.elder_falling) else 0.05,
                fall_level=fall_lvl,
                torso_angle_deg=80.0 if (visible and self.elder_falling) else 5.0,
                fall_hold_sec=self.elder_fall_hold if (visible and self.elder_falling) else 0.0,
                depth_grid=np.ones((1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE), dtype=np.float32),
            )
        )
        self.aggregator.update_rpi(
            RpiBasePacket(
                stamp=self.sim_time,
                lin_vel_mps=telem.lin_vel,
                ang_vel_rps=telem.ang_vel,
                min_lidar_dist_m=telem.min_lidar_dist_m,
                lidar_left_m=telem.lidar_left_m,
                lidar_front_m=telem.lidar_front_m,
                lidar_right_m=telem.lidar_right_m,
                nav_state=1 if abs(telem.lin_vel) > 0.02 else 0,
            )
        )
        self.aggregator.update_stm32(Stm32BodyPacket(stamp=self.sim_time, body_touch=False, tilt_deg=0.0, is_lifted=False))
        self.aggregator.update_esp32(Esp32FacePacket(stamp=self.sim_time, head_touch=False))
        self.aggregator.update_mic(
            MicInteractionPacket(
                stamp=self.sim_time,
                is_speaking=self.speak_timer > 0.0,
                is_listening=False,
                since_last_chat_min=self.since_last_chat_min,
            )
        )
        self.aggregator.update_emotion(
            EmotionInternalState(
                stamp=self.sim_time,
                joy=self.joy,
                gloom=self.gloom,
                worry=self.worry,
                intimacy=self.intimacy,
                neck_yaw_rad=self.neck_yaw,
                neck_pitch_rad=self.neck_pitch,
            )
        )

    def _build_info(self, override_reason: str, collision: bool, intent_name: str = "WAIT") -> dict[str, Any]:
        telem = self.backend.get_telemetry()
        return {
            "intent": intent_name,
            "override_reason": override_reason,
            "collision": collision,
            "fall_occurred": self.elder_falling,
            "fall_verified": self.fall_verified,
            "elder_dist_m": round(math.hypot(self.elder_x - telem.robot_x, self.elder_y - telem.robot_y), 3),
            "min_lidar_dist_m": round(telem.min_lidar_dist_m, 3),
        }

    def _is_occluded(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        dx, dy = x1 - x0, y1 - y0
        len_sq = dx * dx + dy * dy
        if len_sq < 1e-6:
            return False
        for ox, oy, r in self._obstacles:
            t = max(0.0, min(1.0, ((ox - x0) * dx + (oy - y0) * dy) / len_sq))
            if math.hypot(x0 + t * dx - ox, y0 + t * dy - oy) < r:
                return True
        return False

    @staticmethod
    def _wrap_angle(angle: float) -> float:
        return (angle + math.pi) % (2.0 * math.pi) - math.pi

    def close(self) -> None:
        self.backend.close()
