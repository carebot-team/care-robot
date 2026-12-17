#!/usr/bin/env python3
"""Fall Event Simulator CLI for Gazebo + ROS 2 TurtleBot3 Waffle.

Examples:
  ros2 run lidar_wander trigger_fall --room bedroom1
  ros2 run lidar_wander trigger_fall --room behind_wall
  ros2 run lidar_wander trigger_fall --random
  ros2 run lidar_wander trigger_fall --x 4.45 --y 5.10
  ros2 run lidar_wander trigger_fall --reset
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
import time
from typing import Dict, Tuple

import rclpy
from geometry_msgs.msg import Point
from rclpy.node import Node

# Verified collision-free room coordinates in expanded plan_home.world (15m x 15m)
PLAN_HOME_ROOMS: Dict[str, Tuple[float, float, str]] = {
    "hall": (0.30, 1.20, "중앙 통로"),
    "living": (-3.15, -4.05, "거실 (소파·커피테이블 사이)"),
    "kitchen": (-5.20, 5.20, "주방 (벽 너머)"),
    "study": (-5.00, 1.00, "서재 (벽 너머)"),
    "dining": (1.60, 4.95, "식당"),
    "bedroom1": (4.45, 5.10, "안방 (침대·옷장 사이, 문 우회 필요)"),
    "bedroom2": (4.45, -5.15, "침실 2 (침대·수납장 사이, 문 우회 필요)"),
    "bath1": (5.90, 1.30, "욕실 1 (안방 안쪽 이중 문 너머)"),
    "bath2": (5.80, -1.10, "욕실 2 (복도 문 너머)"),
    "behind_wall": (3.70, -4.20, "현관 벽 바로 너머 침실 2 (벽 관통 금지 테스트)"),
}

CUSTOM_HOME_ROOMS: Dict[str, Tuple[float, float, str]] = {
    "living": (-5.05, -2.70, "거실"),
    "dining": (5.20, -2.70, "주방/식당"),
    "bedroom": (-3.50, 3.80, "침실"),
    "study": (5.20, 2.75, "서재"),
}


def set_gazebo_person_pose(
    world_name: str, x: float, y: float, fallen: bool
) -> bool:
    if fallen:
        z = 0.14
        qx, qy, qz, qw = 0.7071068, 0.0, 0.0, 0.7071068  # 90-deg roll -> lying flat on floor
    else:
        z = 0.0
        qx, qy, qz, qw = 0.0, 0.0, 0.0, 1.0

    req = (
        f'name: "elderly_person", '
        f"position: {{x: {x:.3f}, y: {y:.3f}, z: {z:.3f}}}, "
        f"orientation: {{x: {qx:.6f}, y: {qy:.6f}, z: {qz:.6f}, w: {qw:.6f}}}"
    )
    cmd = [
        "gz",
        "service",
        "-s",
        f"/world/{world_name}/set_pose",
        "--reqtype",
        "gz.msgs.Pose",
        "--reptype",
        "gz.msgs.Boolean",
        "--timeout",
        "2500",
        "--req",
        req,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if res.returncode == 0:
            return True
        print(f"[경고] Gazebo set_pose 응답 실패: {res.stderr.strip() or res.stdout.strip()}", file=sys.stderr)
        return False
    except FileNotFoundError:
        print("[경고] 'gz' 명령을 찾을 수 없어 Gazebo 모델 이동은 건너뛰고 /fall_alert만 발행합니다.", file=sys.stderr)
        return False
    except Exception as e:
        print(f"[경고] Gazebo set_pose 호출 오류: {e}", file=sys.stderr)
        return False


def publish_fall_alert(x: float, y: float, z: float) -> None:
    rclpy.init()
    node = Node("fall_trigger_cli")
    pub = node.create_publisher(Point, "/fall_alert", 10)
    # Give DDS discovery a brief moment so subscribers reliably receive the message
    for _ in range(5):
        rclpy.spin_once(node, timeout_sec=0.05)
        time.sleep(0.05)
    msg = Point(x=float(x), y=float(y), z=float(z))
    for _ in range(3):
        pub.publish(msg)
        rclpy.spin_once(node, timeout_sec=0.05)
        time.sleep(0.05)
    node.destroy_node()
    rclpy.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Gazebo 어르신 낙상 시뮬레이션 트리거 및 /fall_alert 발행 도구"
    )
    parser.add_argument(
        "--world",
        default="default",
        help="Gazebo 월드 이름 (plan_home.world='default', custom_home.world='custom_home')",
    )
    parser.add_argument(
        "--room",
        type=str,
        default="",
        help=f"낙상 발생 방 프리셋 ({', '.join(PLAN_HOME_ROOMS.keys())})",
    )
    parser.add_argument("--x", type=float, default=None, help="직접 지정할 낙상 X 좌표")
    parser.add_argument("--y", type=float, default=None, help="직접 지정할 낙상 Y 좌표")
    parser.add_argument("--random", action="store_true", help="임의의 방에서 낙상 발생")
    parser.add_argument("--reset", action="store_true", help="어르신을 기립 복귀시키고 낙상 해제")
    parser.add_argument("--list", action="store_true", help="사용 가능한 방 프리셋 목록 출력")
    parser.add_argument("--no-gz", action="store_true", help="Gazebo set_pose 호출 없이 /fall_alert만 발행")
    args = parser.parse_args()

    rooms = CUSTOM_HOME_ROOMS if args.world == "custom_home" else PLAN_HOME_ROOMS

    if args.list:
        print(f"사용 가능한 방 프리셋 (world={args.world}):")
        for k, (rx, ry, desc) in rooms.items():
            print(f"  - {k:12s} ({rx:6.2f}, {ry:6.2f}) : {desc}")
        return

    if args.reset:
        rx, ry = (2.20, 2.70) if args.world == "custom_home" else (0.30, 1.20)
        if not args.no_gz:
            set_gazebo_person_pose(args.world, rx, ry, fallen=False)
        publish_fall_alert(0.0, 0.0, -1.0)
        print(f"[해제] 어르신을 ({rx:.2f}, {ry:.2f})에 기립 복귀시키고 /fall_alert 해제(z=-1)를 발행했습니다.")
        return

    desc = "사용자 지정 위치"
    if args.x is not None and args.y is not None:
        fx, fy = args.x, args.y
    elif args.random:
        rkey = random.choice(list(rooms.keys()))
        fx, fy, desc = rooms[rkey]
        desc = f"{rkey} ({desc})"
    elif args.room:
        if args.room not in rooms:
            print(f"[오류] 알 수 없는 방 이름 '{args.room}'. --list 로 목록을 확인하세요.", file=sys.stderr)
            sys.exit(1)
        fx, fy, desc = rooms[args.room]
        desc = f"{args.room} ({desc})"
    else:
        # Default demo: bedroom1 (behind wall -> demonstrates going around through doorways!)
        fx, fy, desc = rooms["bedroom1"] if "bedroom1" in rooms else next(iter(rooms.values()))
        desc = f"bedroom1 ({desc})"

    if not args.no_gz:
        set_gazebo_person_pose(args.world, fx, fy, fallen=True)
    publish_fall_alert(fx, fy, 0.0)
    print(f"[낙상 발생] 위치: {desc} -> ({fx:.2f}, {fy:.2f}) | Gazebo 낙상 적용 및 /fall_alert 발행 완료!")


if __name__ == "__main__":
    main()
