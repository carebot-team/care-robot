#include <algorithm>
#include <cmath>
#include <limits>
#include <memory>

#include "geometry_msgs/msg/twist_stamped.hpp"
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/laser_scan.hpp"

class LidarWanderNode : public rclcpp::Node {
public:
  LidarWanderNode() : Node("lidar_wander_node") {
    safe_dist_ = this->declare_parameter<double>("safe_dist", 0.55);
    linear_speed_ = this->declare_parameter<double>("linear_speed", 0.18);
    angular_speed_ = this->declare_parameter<double>("angular_speed", 0.65);

    cmd_pub_ = this->create_publisher<geometry_msgs::msg::TwistStamped>("/cmd_vel", 10);
    scan_sub_ = this->create_subscription<sensor_msgs::msg::LaserScan>(
        "/scan", rclcpp::SensorDataQoS(),
        std::bind(&LidarWanderNode::scanCallback, this, std::placeholders::_1));

    RCLCPP_INFO(this->get_logger(), "LiDAR 자율 주행 회피 노드 시작 (안전거리: %.2fm)", safe_dist_);
  }

  ~LidarWanderNode() override {
    publishVelocity(0.0, 0.0);
  }

private:
  void scanCallback(const sensor_msgs::msg::LaserScan::SharedPtr msg) {
    double front_min = std::numeric_limits<double>::infinity();
    double left_min = std::numeric_limits<double>::infinity();
    double right_min = std::numeric_limits<double>::infinity();

    constexpr double kPi = 3.14159265358979323846;
    constexpr double kDeg30 = kPi / 6.0;
    constexpr double kDeg90 = kPi / 2.0;

    for (size_t i = 0; i < msg->ranges.size(); ++i) {
      const float r = msg->ranges[i];
      if (!std::isfinite(r) || r < msg->range_min || r > msg->range_max) {
        continue;
      }

      const double raw_angle = msg->angle_min + static_cast<double>(i) * msg->angle_increment;
      const double angle = std::atan2(std::sin(raw_angle), std::cos(raw_angle));

      if (std::abs(angle) <= kDeg30) {
        front_min = std::min(front_min, static_cast<double>(r));
      } else if (angle > kDeg30 && angle <= kDeg90) {
        left_min = std::min(left_min, static_cast<double>(r));
      } else if (angle < -kDeg30 && angle >= -kDeg90) {
        right_min = std::min(right_min, static_cast<double>(r));
      }
    }

    if (front_min < safe_dist_) {
      if (turn_dir_ == 0) {
        turn_dir_ = (left_min >= right_min) ? 1 : -1;
      }
      publishVelocity(0.0, turn_dir_ * angular_speed_);
    } else if (turn_dir_ != 0 && front_min < safe_dist_ + 0.10) {
      publishVelocity(0.0, turn_dir_ * angular_speed_);
    } else {
      turn_dir_ = 0;
      publishVelocity(linear_speed_, 0.0);
    }
  }

  void publishVelocity(double linear_x, double angular_z) {
    geometry_msgs::msg::TwistStamped cmd;
    cmd.header.stamp = this->now();
    cmd.header.frame_id = "base_link";
    cmd.twist.linear.x = linear_x;
    cmd.twist.angular.z = angular_z;
    cmd_pub_->publish(cmd);
  }

  rclcpp::Publisher<geometry_msgs::msg::TwistStamped>::SharedPtr cmd_pub_;
  rclcpp::Subscription<sensor_msgs::msg::LaserScan>::SharedPtr scan_sub_;

  double safe_dist_;
  double linear_speed_;
  double angular_speed_;
  int turn_dir_{0};
};

int main(int argc, char *argv[]) {
  rclcpp::init(argc, argv);
  auto node = std::make_shared<LidarWanderNode>();
  rclcpp::spin(node);
  rclcpp::shutdown();
  return 0;
}
