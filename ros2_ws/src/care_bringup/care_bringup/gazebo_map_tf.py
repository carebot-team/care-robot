"""Register simulated odometry against the known Gazebo spawn pose."""

import math

from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from tf2_ros import StaticTransformBroadcaster

from care_bringup.house_assets import SPAWN


def map_to_odom(spawn, odom_x, odom_y, odom_yaw):
    spawn_x, spawn_y, spawn_yaw = spawn
    yaw = spawn_yaw - odom_yaw
    c, s = math.cos(yaw), math.sin(yaw)
    return spawn_x - c * odom_x + s * odom_y, spawn_y - s * odom_x - c * odom_y, yaw


class GazeboMapTf(Node):
    def __init__(self):
        super().__init__("gazebo_map_tf")
        self.broadcaster = StaticTransformBroadcaster(self)
        self.subscription = self.create_subscription(
            Odometry, "/odom", self.on_first_odometry, qos_profile_sensor_data
        )
        self.published = False

    def on_first_odometry(self, message):
        if self.published or not message.header.frame_id:
            return
        pose = message.pose.pose
        q = pose.orientation
        if not all(math.isfinite(v) for v in (q.x, q.y, q.z, q.w, pose.position.x, pose.position.y)):
            return
        odom_yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        x, y, yaw = map_to_odom(SPAWN, pose.position.x, pose.position.y, odom_yaw)
        transform = TransformStamped()
        transform.header.stamp = message.header.stamp
        transform.header.frame_id = "map"
        transform.child_frame_id = message.header.frame_id
        transform.transform.translation.x = x
        transform.transform.translation.y = y
        transform.transform.rotation.z = math.sin(yaw / 2)
        transform.transform.rotation.w = math.cos(yaw / 2)
        self.broadcaster.sendTransform(transform)
        self.published = True
        self.get_logger().info(f"Gazebo 지도 좌표 연결 · map → {transform.child_frame_id}")


def main():
    rclpy.init()
    node = GazeboMapTf()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
