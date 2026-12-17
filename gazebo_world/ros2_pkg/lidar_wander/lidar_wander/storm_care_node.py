#!/usr/bin/env python3
"""ROS 2 Fall-Response & Plug-and-Play STORM World Model Controller Node.

Behavior:
  1. FREE_WANDER: Robot roams freely across all rooms in the house (passing through doorways).
  2. FALL_APPROACH: When /fall_alert arrives, plans a wall/doorway-aware A* path around walls
     to a safe inspection position right next to the fallen person (guaranteed same room,
     unobstructed wall sightline). Executes control via loaded STORM world model (if dropped
     into models/storm/) or smooth built-in fallback controller.
  3. FALL_ARRIVED: Stops right beside the fallen person (only when wall-free sightline is
     verified!), rotates camera toward them, and publishes inspection status.
"""

from __future__ import annotations

import json
import math
import os
import random
from enum import Enum
from typing import List, Optional, Tuple

import numpy as np
import rclpy
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Point, PointStamped, PoseStamped, TwistStamped
from nav_msgs.msg import Odometry, Path
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, LaserScan
from std_msgs.msg import String
from std_srvs.srv import Trigger

from lidar_wander.sdf_planner import SdfHousePlanner
from lidar_wander.storm_adapter import StormModelAdapter


def normalize_angle(a: float) -> float:
    while a > math.pi:
        a -= 2.0 * math.pi
    while a < -math.pi:
        a += 2.0 * math.pi
    return a


class CareState(Enum):
    FREE_WANDER = "FREE_WANDER"
    BRIEF_PAUSE = "BRIEF_PAUSE"
    FALL_APPROACH = "FALL_APPROACH"
    FALL_ARRIVED = "FALL_ARRIVED"


class StormCareNode(Node):
    def __init__(self) -> None:
        super().__init__("storm_care_node")

        pkg_share = get_package_share_directory("lidar_wander")
        default_world = os.path.join(pkg_share, "worlds", "plan_home.world")
        default_model_dir = os.environ.get("STORM_MODEL_DIR") or os.path.join(pkg_share, "models", "storm")
        default_venv_site = os.environ.get("MOBI_VENV_SITE") or os.path.expanduser(
            "~/mobi_wsl_venv/lib/python3.12/site-packages"
        )

        # Parameters
        self.world_file = self.declare_parameter("world_file", "").value or default_world
        self.scan_topic = str(self.declare_parameter("scan_topic", "/scan").value)
        self.spawn_x = float(self.declare_parameter("spawn_x", 0.90).value)
        self.spawn_y = float(self.declare_parameter("spawn_y", -4.20).value)
        self.safe_dist = float(self.declare_parameter("safe_dist", 0.36).value)
        self.stop_dist = float(self.declare_parameter("stop_dist", 0.52).value)
        self.wander_speed = float(self.declare_parameter("wander_speed", 0.20).value)
        self.emergency_speed = float(self.declare_parameter("emergency_speed", 0.28).value)
        self.max_angular = float(self.declare_parameter("max_angular", 0.95).value)
        self.control_hz = float(self.declare_parameter("control_hz", 10.0).value)

        self.control_mode = str(self.declare_parameter("control_mode", "auto").value).lower()
        self.obs_image_size = int(self.declare_parameter("obs_image_size", 64).value)
        self.obs_lidar_bins = int(self.declare_parameter("obs_lidar_bins", 36).value)
        self.obs_max_lidar_range = float(self.declare_parameter("obs_max_lidar_range", 3.5).value)
        self.enable_safety_shield = bool(self.declare_parameter("enable_safety_shield", True).value)
        self.safety_stop_dist = float(self.declare_parameter("safety_stop_dist", 0.30).value)

        req_model_dir = str(self.declare_parameter("model_dir", default_model_dir).value)
        req_venv_site = str(self.declare_parameter("venv_site_packages", default_venv_site).value)
        storm_cfg = {
            "model_dir": req_model_dir or default_model_dir,
            "world_model_file": str(self.declare_parameter("world_model_file", "auto").value),
            "agent_file": str(self.declare_parameter("agent_file", "auto").value),
            "device": str(self.declare_parameter("device", "auto").value),
            "venv_site_packages": req_venv_site or default_venv_site,
            "storm_context_length": int(self.declare_parameter("storm_context_length", 16).value),
            "action_type": str(self.declare_parameter("action_type", "continuous").value),
            "action_scale_normalized": bool(
                self.declare_parameter("action_scale_normalized", True).value
            ),
            "discrete_actions": list(
                self.declare_parameter(
                    "discrete_actions",
                    [0.24, 0.0, 0.04, 0.75, 0.04, -0.75, 0.18, 0.45, 0.18, -0.45],
                ).value
            ),
            "storm_stoch_dim": int(self.declare_parameter("storm_stoch_dim", 32).value),
            "storm_stoch_classes": int(self.declare_parameter("storm_stoch_classes", 32).value),
            "storm_hidden_dim": int(self.declare_parameter("storm_hidden_dim", 512).value),
            "storm_num_layers": int(self.declare_parameter("storm_num_layers", 2).value),
            "storm_num_heads": int(self.declare_parameter("storm_num_heads", 8).value),
            "storm_num_actions": int(self.declare_parameter("storm_num_actions", 5).value),
        }

        # Build SDF Wall-Aware Planner
        self.planner = SdfHousePlanner(self.world_file)
        self.get_logger().info(
            f"SDF 맵 파싱 완료: {self.world_file} "
            f"(grid={self.planner.grid_w}x{self.planner.grid_h}, "
            f"free_cells={len(self.planner.free_cells)})"
        )

        # Load plug-and-play STORM adapter
        self.storm = StormModelAdapter(storm_cfg, logger=self.get_logger())
        self.active_policy_mode = self._resolve_policy_mode()

        # Publishers & Subscribers
        self.cmd_pub = self.create_publisher(TwistStamped, "/cmd_vel", 10)
        self.path_pub = self.create_publisher(Path, "/emergency_path", 10)
        self.subgoal_pub = self.create_publisher(PointStamped, "/navigation_subgoal", 10)
        self.state_pub = self.create_publisher(String, "/care_state", 10)
        self.storm_status_pub = self.create_publisher(String, "/storm_status", 10)

        self.create_subscription(LaserScan, self.scan_topic, self._scan_cb, qos_profile_sensor_data)
        self.create_subscription(Odometry, "/odom", self._odom_cb, 10)
        self.create_subscription(Image, "/camera/image_raw", self._image_cb, qos_profile_sensor_data)
        self.create_subscription(Point, "/fall_alert", self._fall_cb, 10)

        # Hot-reload service so user can drop a STORM file and reload without restarting Gazebo
        self.create_service(Trigger, "/reload_storm_model", self._reload_storm_cb)

        # State variables
        self.state = CareState.FREE_WANDER
        self.odom_ready = False
        self.odom_offset_x = 0.0
        self.odom_offset_y = 0.0
        self.robot_x = self.spawn_x
        self.robot_y = self.spawn_y
        self.robot_yaw = 0.0

        self.front_dist = 3.5
        self.left_dist = 3.5
        self.right_dist = 3.5
        self.lidar_bins = np.ones(self.obs_lidar_bins, dtype=np.float32)
        self.latest_rgb = np.zeros((3, self.obs_image_size, self.obs_image_size), dtype=np.float32)
        self.has_camera = False

        self.waypoints: List[Tuple[float, float]] = []
        self.wp_idx = 0
        self.target_x = 0.30
        self.target_y = 1.20
        self.wander_goal_x = self.spawn_x
        self.wander_goal_y = self.spawn_y

        now_s = self._now_sec()
        self.last_replan_s = now_s
        self.last_progress_s = now_s
        self.last_progress_x = self.spawn_x
        self.last_progress_y = self.spawn_y
        self.next_pause_s = now_s + 18.0
        self.pause_end_s = now_s
        self.pause_dir = 1.0
        self.curr_v = 0.0
        self.curr_w = 0.0
        self.tick_count = 0

        self.timer = self.create_timer(1.0 / max(1.0, self.control_hz), self._control_loop)
        self.get_logger().info(
            f"STORM 통합 낙상 대응 노드 시작! [활성 제어 모드: {self.active_policy_mode}] "
            "(/fall_alert 대기 중, /reload_storm_model 핫리로드 지원)"
        )

    def _now_sec(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    def _resolve_policy_mode(self) -> str:
        if self.control_mode == "classical":
            return "classical"
        if self.control_mode == "auto":
            return "storm_hybrid" if self.storm.info.loaded else "classical"
        if self.control_mode in ("storm_hybrid", "storm_e2e"):
            if self.storm.info.loaded:
                return self.control_mode
            self.get_logger().warn(
                f"control_mode='{self.control_mode}' 요청되었으나 모델이 없어 'classical' 폴백 실행 중"
            )
            return "classical"
        return "classical"

    def _reload_storm_cb(self, _req: Trigger.Request, res: Trigger.Response) -> Trigger.Response:
        info = self.storm.load()
        self.active_policy_mode = self._resolve_policy_mode()
        res.success = info.loaded
        res.message = f"[{self.active_policy_mode}] {info.message}"
        return res

    def _image_cb(self, msg: Image) -> None:
        if msg.height <= 0 or msg.width <= 0:
            return
        channels = 3 if msg.encoding in ("rgb8", "bgr8") else 1
        arr = np.frombuffer(msg.data, dtype=np.uint8)
        expected = msg.height * msg.width * channels
        if arr.size < expected:
            return
        img = arr[:expected].reshape(msg.height, msg.width, channels)
        if msg.encoding == "bgr8":
            img = img[:, :, ::-1]
        elif channels == 1:
            img = np.repeat(img, 3, axis=2)

        # Fast nearest-neighbor resize to (obs_image_size, obs_image_size) with pure NumPy
        ys = np.linspace(0, msg.height - 1, self.obs_image_size).astype(np.int32)
        xs = np.linspace(0, msg.width - 1, self.obs_image_size).astype(np.int32)
        resized = img[np.ix_(ys, xs)]  # (H, W, 3)
        self.latest_rgb = np.transpose(resized, (2, 0, 1)).astype(np.float32) / 255.0
        self.has_camera = True

    def _scan_cb(self, msg: LaserScan) -> None:
        ranges = np.asarray(msg.ranges, dtype=np.float32)
        valid = np.isfinite(ranges) & (ranges >= msg.range_min) & (ranges <= msg.range_max)
        angles = msg.angle_min + np.arange(ranges.size, dtype=np.float32) * msg.angle_increment
        angles = np.arctan2(np.sin(angles), np.cos(angles))

        def sector_min(min_a: float, max_a: float) -> float:
            mask = valid & (angles >= min_a) & (angles <= max_a)
            vals = ranges[mask]
            if vals.size == 0:
                return 3.5
            k = min(3, vals.size)
            return float(np.mean(np.partition(vals, k - 1)[:k]))

        self.front_dist = sector_min(-0.48, 0.48)
        self.left_dist = sector_min(0.48, 1.57)
        self.right_dist = sector_min(-1.57, -0.48)

        # Angle-canonical 360-deg LiDAR binning [-pi, +pi] -> works identically for [0, 2pi] Waffle and [-pi, pi] Mobi!
        bins = np.ones(self.obs_lidar_bins, dtype=np.float32)
        if np.any(valid):
            r_v = np.clip(ranges[valid], 0.0, self.obs_max_lidar_range) / self.obs_max_lidar_range
            a_v = angles[valid]
            bin_idx = np.clip(
                ((a_v + math.pi) / (2.0 * math.pi) * self.obs_lidar_bins).astype(np.int32),
                0,
                self.obs_lidar_bins - 1,
            )
            np.minimum.at(bins, bin_idx, r_v)
        self.lidar_bins = bins

    def _odom_cb(self, msg: Odometry) -> None:
        ox = msg.pose.pose.position.x
        oy = msg.pose.pose.position.y
        if not self.odom_ready:
            if math.hypot(ox - self.spawn_x, oy - self.spawn_y) < 0.35:
                self.odom_offset_x = 0.0
                self.odom_offset_y = 0.0
            else:
                self.odom_offset_x = self.spawn_x - ox
                self.odom_offset_y = self.spawn_y - oy
            self.odom_ready = True
            self.last_progress_x = ox + self.odom_offset_x
            self.last_progress_y = oy + self.odom_offset_y
            self.last_progress_s = self._now_sec()

        self.robot_x = ox + self.odom_offset_x
        self.robot_y = oy + self.odom_offset_y
        q = msg.pose.pose.orientation
        self.robot_yaw = math.atan2(
            2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z)
        )

    def _fall_cb(self, msg: Point) -> None:
        if msg.z < 0.0:
            self.state = CareState.FREE_WANDER
            self.waypoints = []
            self.storm.reset_context()
            self.next_pause_s = self._now_sec() + 15.0
            self.get_logger().info("낙상 상황 해제 -> 집 전체 자유 배회 모드로 복귀합니다.")
            return

        self.target_x = float(msg.x)
        self.target_y = float(msg.y)
        self.state = CareState.FALL_APPROACH
        self.last_replan_s = self._now_sec()
        self.storm.reset_context()

        if self.odom_ready:
            self._plan_and_publish(self.target_x, self.target_y, for_fall=True)
            behind_wall = not self.planner.has_clear_wall_sight(
                self.robot_x, self.robot_y, self.target_x, self.target_y
            )
            tag = "[벽 너머 감지 -> 문으로 우회]" if behind_wall else "[동일 공간]"
            self.get_logger().warn(
                f"[긴급] 낙상 감지! 현재({self.robot_x:.2f}, {self.robot_y:.2f}) -> "
                f"낙상자({self.target_x:.2f}, {self.target_y:.2f}) {tag} "
                f"경유지 {len(self.waypoints)}개, 제어={self.active_policy_mode}"
            )

    def _plan_and_publish(self, gx: float, gy: float, for_fall: bool) -> bool:
        wps = self.planner.plan_path(
            self.robot_x, self.robot_y, gx, gy, for_fall=for_fall, stop_dist=self.stop_dist
        )
        if not wps:
            return False
        self.waypoints = wps
        self.wp_idx = 1 if len(wps) > 1 else 0
        self._publish_path()
        return True

    def _publish_path(self) -> None:
        path_msg = Path()
        path_msg.header.stamp = self.get_clock().now().to_msg()
        path_msg.header.frame_id = "odom"
        for wx, wy in self.waypoints:
            ps = PoseStamped()
            ps.header = path_msg.header
            ps.pose.position.x = wx - self.odom_offset_x
            ps.pose.position.y = wy - self.odom_offset_y
            ps.pose.orientation.w = 1.0
            path_msg.poses.append(ps)
        self.path_pub.publish(path_msg)

    def _pick_wander_goal(self) -> None:
        if not self.planner.free_cells or not self.odom_ready:
            return
        for _ in range(25):
            gx, gy = random.choice(self.planner.free_cells)
            wx, wy = self.planner.grid_to_world(gx, gy)
            if math.hypot(wx - self.robot_x, wy - self.robot_y) < 2.2:
                continue
            if self._plan_and_publish(wx, wy, for_fall=False):
                self.wander_goal_x = wx
                self.wander_goal_y = wy
                return
        self.waypoints = []

    def _classical_follow(
        self, wx: float, wy: float, max_v: float, goal_dist: float, is_fall: bool
    ) -> Tuple[float, float]:
        desired_yaw = math.atan2(wy - self.robot_y, wx - self.robot_x)
        angle_err = normalize_angle(desired_yaw - self.robot_yaw)
        obstacle_stop = 0.34 if is_fall else 0.40

        if self.front_dist < obstacle_stop:
            tv = -0.06 if self.front_dist < 0.24 else 0.0
            tw = self.max_angular if self.left_dist >= self.right_dist else -self.max_angular
        elif abs(angle_err) > 0.55:
            tv = 0.0
            tw = float(np.clip(1.45 * angle_err, -self.max_angular, self.max_angular))
        else:
            speed_scale = max(0.25, math.cos(angle_err))
            slow_down = float(np.clip(goal_dist - self.stop_dist + 0.40, 0.18, 1.0)) if is_fall else 1.0
            tv = min(max_v, max_v * speed_scale * slow_down)
            repel = 0.0
            if self.left_dist < 0.42:
                repel -= 0.42
            if self.right_dist < 0.42:
                repel += 0.42
            tw = float(np.clip(1.55 * angle_err + repel, -self.max_angular, self.max_angular))
        return tv, tw

    def _apply_safety_shield(self, v: float, w: float) -> Tuple[float, float]:
        if not self.enable_safety_shield:
            return v, w
        if self.front_dist < self.safety_stop_dist and v > 0.0:
            v = -0.05 if self.front_dist < 0.22 else 0.0
            w = self.max_angular if self.left_dist >= self.right_dist else -self.max_angular
        return v, w

    def _compute_nav_cmd(
        self, wx: float, wy: float, max_v: float, goal_dist: float, is_fall: bool
    ) -> Tuple[float, float]:
        # Publish current subgoal
        sg = PointStamped()
        sg.header.stamp = self.get_clock().now().to_msg()
        sg.header.frame_id = "map"
        sg.point.x = wx
        sg.point.y = wy
        sg.point.z = 1.0 if is_fall else 0.0
        self.subgoal_pub.publish(sg)

        if self.active_policy_mode in ("storm_hybrid", "storm_e2e") and self.storm.info.loaded:
            gx = self.target_x if (self.active_policy_mode == "storm_e2e" and is_fall) else wx
            gy = self.target_y if (self.active_policy_mode == "storm_e2e" and is_fall) else wy
            d_sub = math.hypot(gx - self.robot_x, gy - self.robot_y)
            ang_err = normalize_angle(math.atan2(gy - self.robot_y, gx - self.robot_x) - self.robot_yaw)
            goal_vec = np.array(
                [min(d_sub / 5.0, 1.0), math.sin(ang_err), math.cos(ang_err), 1.0 if is_fall else 0.0],
                dtype=np.float32,
            )
            pred = self.storm.predict(
                self.latest_rgb,
                self.lidar_bins,
                goal_vec,
                max_v,
                self.max_angular,
                robot_pose=(self.robot_x, self.robot_y),
            )
            if pred is not None:
                return self._apply_safety_shield(pred[0], pred[1])

        return self._classical_follow(wx, wy, max_v, goal_dist, is_fall)

    def _control_loop(self) -> None:
        self.tick_count += 1
        st_msg = String()
        st_msg.data = self.state.value
        self.state_pub.publish(st_msg)

        if self.tick_count % 30 == 0 and not self.storm.info.loaded and self.control_mode != "classical":
            # Auto-watch models/storm/ so newly saved training checkpoints activate live!
            info = self.storm.load()
            if info.loaded:
                self.active_policy_mode = self._resolve_policy_mode()
                self.get_logger().info(
                    f"[자동 핫리로드] 새 STORM 모델 감지 및 활성화 -> mode={self.active_policy_mode}"
                )

        if self.tick_count % 10 == 0:
            custom = self.storm.custom_runner
            status_msg = String()
            status_msg.data = json.dumps(
                {
                    "state": self.state.value,
                    "policy_mode": self.active_policy_mode,
                    "storm_loaded": self.storm.info.loaded,
                    "storm_backend": self.storm.info.backend,
                    "storm_device": self.storm.info.device,
                    "storm_intent": getattr(custom, "last_intent", ""),
                    "storm_mood": getattr(custom, "last_mood", ""),
                    "storm_motion_style": getattr(custom, "last_motion_style", ""),
                    "storm_activity_confidence": round(float(getattr(custom, "last_activity_confidence", 0.0)), 2),
                    "storm_env_familiarity": round(float(getattr(custom, "last_env_familiarity", 0.0)), 2),
                    "storm_ckpt_step": getattr(custom, "loaded_step", 0),
                    "inference_ms": round(self.storm.last_inference_ms, 2),
                    "has_camera": self.has_camera,
                    "robot_pose": [round(self.robot_x, 2), round(self.robot_y, 2)],
                },
                ensure_ascii=False,
            )
            self.storm_status_pub.publish(status_msg)

        if not self.odom_ready:
            self._publish_cmd(0.0, 0.0)
            return

        now_s = self._now_sec()
        if math.hypot(self.robot_x - self.last_progress_x, self.robot_y - self.last_progress_y) > 0.12:
            self.last_progress_x = self.robot_x
            self.last_progress_y = self.robot_y
            self.last_progress_s = now_s
        is_stuck = (now_s - self.last_progress_s) > 3.5

        target_v = 0.0
        target_w = 0.0

        if self.state == CareState.FALL_APPROACH:
            goal_dist = math.hypot(self.target_x - self.robot_x, self.target_y - self.robot_y)
            clear_sight = self.planner.has_clear_wall_sight(
                self.robot_x, self.robot_y, self.target_x, self.target_y
            )
            near_final_wp = (not self.waypoints) or (
                self.wp_idx + 1 >= len(self.waypoints)
                and math.hypot(
                    self.waypoints[-1][0] - self.robot_x, self.waypoints[-1][1] - self.robot_y
                )
                < 0.35
            )

            # Wall-verified arrival: NEVER stop behind a wall!
            if clear_sight and (
                goal_dist <= self.stop_dist
                or (near_final_wp and goal_dist <= self.stop_dist + 0.35)
            ):
                self.state = CareState.FALL_ARRIVED
                self.get_logger().warn(
                    f"[도착] 낙상자 바로 옆 {goal_dist:.2f}m 도착 (벽 없음/시야 확보)! 현장 확인 중..."
                )
            else:
                if not self.waypoints or (
                    (self.front_dist < 0.34 or is_stuck) and (now_s - self.last_replan_s) > 2.0
                ):
                    self._plan_and_publish(self.target_x, self.target_y, for_fall=True)
                    self.last_replan_s = now_s
                    if is_stuck:
                        self.last_progress_s = now_s

                while self.wp_idx + 1 < len(self.waypoints):
                    wx, wy = self.waypoints[self.wp_idx]
                    if math.hypot(wx - self.robot_x, wy - self.robot_y) < 0.32:
                        self.wp_idx += 1
                    else:
                        break

                wx, wy = (
                    self.waypoints[self.wp_idx]
                    if self.waypoints
                    else (self.target_x, self.target_y)
                )
                target_v, target_w = self._compute_nav_cmd(
                    wx, wy, self.emergency_speed, goal_dist, is_fall=True
                )

        elif self.state == CareState.FALL_ARRIVED:
            ang_err = normalize_angle(
                math.atan2(self.target_y - self.robot_y, self.target_x - self.robot_x)
                - self.robot_yaw
            )
            target_v = 0.0
            target_w = (
                float(np.clip(0.9 * ang_err, -0.50, 0.50)) if abs(ang_err) > 0.10 else 0.0
            )

        elif self.state == CareState.BRIEF_PAUSE:
            target_v = 0.0
            target_w = 0.30 * self.pause_dir
            if now_s >= self.pause_end_s:
                self.state = CareState.FREE_WANDER
                self.next_pause_s = now_s + random.uniform(14.0, 24.0)

        else:  # FREE_WANDER
            if now_s >= self.next_pause_s:
                self.state = CareState.BRIEF_PAUSE
                self.pause_dir = random.choice([-1.0, 1.0])
                self.pause_end_s = now_s + random.uniform(1.5, 2.5)
            else:
                d_wgoal = math.hypot(
                    self.wander_goal_x - self.robot_x, self.wander_goal_y - self.robot_y
                )
                if not self.waypoints or d_wgoal < 0.45 or is_stuck:
                    self._pick_wander_goal()
                    self.last_progress_s = now_s

                if self.waypoints:
                    while self.wp_idx + 1 < len(self.waypoints):
                        wx, wy = self.waypoints[self.wp_idx]
                        if math.hypot(wx - self.robot_x, wy - self.robot_y) < 0.35:
                            self.wp_idx += 1
                        else:
                            break
                    wx, wy = self.waypoints[self.wp_idx]
                    target_v, target_w = self._compute_nav_cmd(
                        wx, wy, self.wander_speed, d_wgoal, is_fall=False
                    )
                else:
                    if self.front_dist < self.safe_dist:
                        target_v = 0.0
                        target_w = 0.65 if self.left_dist >= self.right_dist else -0.65
                    else:
                        target_v = self.wander_speed
                        target_w = 0.0

        alpha = 0.25
        self.curr_v += alpha * (target_v - self.curr_v)
        self.curr_w += alpha * (target_w - self.curr_w)
        self._publish_cmd(self.curr_v, self.curr_w)

    def _publish_cmd(self, v: float, w: float) -> None:
        msg = TwistStamped()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "base_link"
        msg.twist.linear.x = float(v)
        msg.twist.angular.z = float(w)
        self.cmd_pub.publish(msg)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = StormCareNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        if rclpy.ok():
            node._publish_cmd(0.0, 0.0)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
