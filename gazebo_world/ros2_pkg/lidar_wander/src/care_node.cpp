#include <algorithm>
#include <cmath>
#include <fstream>
#include <functional>
#include <limits>
#include <memory>
#include <queue>
#include <random>
#include <regex>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

#include "ament_index_cpp/get_package_share_directory.hpp"
#include "geometry_msgs/msg/point.hpp"
#include "geometry_msgs/msg/point_stamped.hpp"
#include "geometry_msgs/msg/pose_stamped.hpp"
#include "geometry_msgs/msg/twist_stamped.hpp"
#include "nav_msgs/msg/odometry.hpp"
#include "nav_msgs/msg/path.hpp"
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/laser_scan.hpp"
#include "std_msgs/msg/string.hpp"

namespace {
constexpr double kPi = 3.14159265358979323846;
constexpr double kRes = 0.10;          // 10cm occupancy grid resolution
constexpr double kHardInflate = 0.28;  // Waffle radius (~0.22m) + safety margin
constexpr double kSoftInflate = 0.55;  // Soft cost radius to center robot through doorways
constexpr double kWallRayPad = 0.04;   // Small padding for strict wall-occlusion check

double normalize_angle(double a) {
  while (a > kPi) a -= 2.0 * kPi;
  while (a < -kPi) a += 2.0 * kPi;
  return a;
}

struct RectObs {
  double cx, cy, sx, sy;
  bool is_wall;
};

struct CircleObs {
  double cx, cy, r;
};

// Parse 2D (x, y) from an SDF <pose> string ("x y z r p y")
bool parse_pose_xy(const std::string &text, double &x, double &y) {
  std::istringstream iss(text);
  return static_cast<bool>(iss >> x >> y);
}

// Parse 2D (sx, sy) from an SDF <size> string ("sx sy sz")
bool parse_size_xy(const std::string &text, double &sx, double &sy) {
  std::istringstream iss(text);
  return static_cast<bool>(iss >> sx >> sy);
}

// Extract text inside first <tag>...</tag> within a block
std::string extract_tag_text(const std::string &block, const std::string &tag) {
  std::string open = "<" + tag + ">";
  std::string close = "</" + tag + ">";
  size_t s = block.find(open);
  if (s == std::string::npos) return "";
  s += open.size();
  size_t e = block.find(close, s);
  if (e == std::string::npos) return "";
  return block.substr(s, e - s);
}

// Lightweight SDF 1.8 parser extracting static wall/furniture box & cylinder collisions
bool load_sdf_obstacles(const std::string &world_path,
                        std::vector<RectObs> &rects,
                        std::vector<CircleObs> &circles) {
  std::ifstream ifs(world_path);
  if (!ifs.is_open()) return false;
  std::ostringstream oss;
  oss << ifs.rdbuf();
  std::string xml = oss.str();

  // Strip XML comments
  xml = std::regex_replace(xml, std::regex("<!--[\\s\\S]*?-->"), "");

  size_t pos = 0;
  while (true) {
    size_t m_start = xml.find("<model", pos);
    if (m_start == std::string::npos) break;
    size_t m_tag_end = xml.find('>', m_start);
    if (m_tag_end == std::string::npos) break;
    size_t m_end = xml.find("</model>", m_tag_end);
    if (m_end == std::string::npos) break;

    std::string header = xml.substr(m_start, m_tag_end - m_start + 1);
    std::string m_body = xml.substr(m_tag_end + 1, m_end - m_tag_end - 1);
    pos = m_end + 8;

    // Extract model name
    std::string m_name;
    size_t npos = header.find("name=");
    if (npos != std::string::npos) {
      char quote = header[npos + 5];
      size_t nend = header.find(quote, npos + 6);
      if (nend != std::string::npos) {
        m_name = header.substr(npos + 6, nend - (npos + 6));
      }
    }

    if (m_name == "ground_plane" || m_name == "elderly_person" || m_name == "elder" ||
        m_name.rfind("visitor", 0) == 0) continue;

    bool is_wall = (m_name.find("wall") != std::string::npos ||
                    m_name.find("fence") != std::string::npos);

    // Model-level pose appears before first <link>
    double mx = 0.0, my = 0.0;
    size_t first_link = m_body.find("<link");
    std::string m_head = (first_link != std::string::npos) ? m_body.substr(0, first_link) : m_body;
    std::string m_pose = extract_tag_text(m_head, "pose");
    if (!m_pose.empty()) parse_pose_xy(m_pose, mx, my);

    // Iterate over <collision ...>...</collision> blocks
    size_t cpos = 0;
    while (true) {
      size_t c_start = m_body.find("<collision", cpos);
      if (c_start == std::string::npos) break;
      size_t c_tag_end = m_body.find('>', c_start);
      if (c_tag_end == std::string::npos) break;
      size_t c_end = m_body.find("</collision>", c_tag_end);
      if (c_end == std::string::npos) break;

      std::string c_body = m_body.substr(c_tag_end + 1, c_end - c_tag_end - 1);
      cpos = c_end + 12;

      double cx = mx, cy = my;
      std::string c_pose = extract_tag_text(c_body, "pose");
      if (!c_pose.empty()) {
        double lx = 0.0, ly = 0.0;
        if (parse_pose_xy(c_pose, lx, ly)) {
          cx += lx;
          cy += ly;
        }
      }

      if (c_body.find("<box>") != std::string::npos) {
        std::string sz_str = extract_tag_text(c_body, "size");
        double sx = 0.0, sy = 0.0;
        if (parse_size_xy(sz_str, sx, sy) && sx > 0.0 && sy > 0.0) {
          rects.push_back({cx, cy, sx, sy, is_wall});
        }
      } else if (c_body.find("<cylinder>") != std::string::npos) {
        std::string r_str = extract_tag_text(c_body, "radius");
        if (!r_str.empty()) {
          double r = std::stod(r_str);
          if (r > 0.0) circles.push_back({cx, cy, r});
        }
      }
    }
  }
  return !rects.empty();
}
}  // namespace

class CareCompanionNode : public rclcpp::Node {
public:
  enum class State {
    FREE_WANDER,
    BRIEF_PAUSE,
    FALL_APPROACH,
    FALL_ARRIVED
  };

  CareCompanionNode()
      : Node("care_node"), rng_(std::random_device{}()) {
    std::string default_world;
    try {
      default_world = ament_index_cpp::get_package_share_directory("lidar_wander") +
                      "/worlds/plan_home.world";
    } catch (...) {
      default_world = "";
    }

    world_file_ = declare_parameter<std::string>("world_file", default_world);
    scan_topic_ = declare_parameter<std::string>("scan_topic", "/scan");
    spawn_x_ = declare_parameter<double>("spawn_x", 0.90);
    spawn_y_ = declare_parameter<double>("spawn_y", -4.20);
    safe_dist_ = declare_parameter<double>("safe_dist", 0.36);
    stop_dist_ = declare_parameter<double>("stop_dist", 0.52);
    wander_speed_ = declare_parameter<double>("wander_speed", 0.20);
    emergency_speed_ = declare_parameter<double>("emergency_speed", 0.28);
    max_angular_ = declare_parameter<double>("max_angular", 0.95);
    publish_cmd_vel_ = declare_parameter<bool>("publish_cmd_vel", true);

    build_house_grid();

    cmd_pub_ = create_publisher<geometry_msgs::msg::TwistStamped>("/cmd_vel", 10);
    path_pub_ = create_publisher<nav_msgs::msg::Path>("/emergency_path", 10);
    subgoal_pub_ = create_publisher<geometry_msgs::msg::PointStamped>("/navigation_subgoal", 10);
    state_pub_ = create_publisher<std_msgs::msg::String>("/care_state", 10);

    scan_sub_ = create_subscription<sensor_msgs::msg::LaserScan>(
        scan_topic_, rclcpp::SensorDataQoS(),
        std::bind(&CareCompanionNode::scan_cb, this, std::placeholders::_1));

    odom_sub_ = create_subscription<nav_msgs::msg::Odometry>(
        "/odom", 10,
        std::bind(&CareCompanionNode::odom_cb, this, std::placeholders::_1));

    fall_sub_ = create_subscription<geometry_msgs::msg::Point>(
        "/fall_alert", 10,
        std::bind(&CareCompanionNode::fall_cb, this, std::placeholders::_1));

    last_progress_time_ = now();
    next_pause_time_ = now() + rclcpp::Duration::from_seconds(18.0);
    last_replan_time_ = now();

    timer_ = create_wall_timer(
        std::chrono::milliseconds(100),
        std::bind(&CareCompanionNode::control_loop, this));

    RCLCPP_INFO(get_logger(),
                "자유 배회 + 벽 인식 A* 낙상 대응 노드 시작 (world: %s, grid: %dx%d, /fall_alert 대기 중)",
                world_file_.c_str(), grid_w_, grid_h_);
  }

private:
  bool in_bounds(int gx, int gy) const {
    return gx >= 0 && gx < grid_w_ && gy >= 0 && gy < grid_h_;
  }

  int to_idx(int gx, int gy) const { return gy * grid_w_ + gx; }

  std::pair<int, int> world_to_grid(double wx, double wy) const {
    int gx = static_cast<int>(std::floor((wx - min_x_) / kRes));
    int gy = static_cast<int>(std::floor((wy - min_y_) / kRes));
    gx = std::clamp(gx, 0, grid_w_ - 1);
    gy = std::clamp(gy, 0, grid_h_ - 1);
    return {gx, gy};
  }

  std::pair<double, double> grid_to_world(int gx, int gy) const {
    return {min_x_ + (gx + 0.5) * kRes, min_y_ + (gy + 0.5) * kRes};
  }

  // SDF 월드 파일에서 벽과 가구 충돌체를 자동 파싱하여 2D 점유 격자 및 벽 마스크 생성
  void build_house_grid() {
    std::vector<RectObs> rects;
    std::vector<CircleObs> circles;

    bool loaded = (!world_file_.empty()) && load_sdf_obstacles(world_file_, rects, circles);
    if (!loaded) {
      RCLCPP_ERROR(get_logger(),
                   "SDF 월드 파일 로드 실패: '%s' -> 빈 기본 경계(15x15m) 사용",
                   world_file_.c_str());
      rects = {
          {0.0, 7.50, 15.18, 0.18, true}, {0.0, -7.50, 15.18, 0.18, true},
          {-7.50, 0.0, 0.18, 15.18, true}, {7.50, 0.0, 0.18, 15.18, true}
      };
    }

    double minx = std::numeric_limits<double>::infinity();
    double maxx = -std::numeric_limits<double>::infinity();
    double miny = std::numeric_limits<double>::infinity();
    double maxy = -std::numeric_limits<double>::infinity();
    for (const auto &r : rects) {
      minx = std::min(minx, r.cx - r.sx * 0.5);
      maxx = std::max(maxx, r.cx + r.sx * 0.5);
      miny = std::min(miny, r.cy - r.sy * 0.5);
      maxy = std::max(maxy, r.cy + r.sy * 0.5);
    }

    min_x_ = std::floor((minx - 0.1) * 10.0) / 10.0;
    min_y_ = std::floor((miny - 0.1) * 10.0) / 10.0;
    grid_w_ = std::max(20, static_cast<int>(std::ceil((maxx + 0.1 - min_x_) / kRes)));
    grid_h_ = std::max(20, static_cast<int>(std::ceil((maxy + 0.1 - min_y_) / kRes)));

    const size_t total = static_cast<size_t>(grid_w_ * grid_h_);
    blocked_.assign(total, false);
    wall_raw_.assign(total, false);
    soft_cost_.assign(total, 0.0);
    free_cells_.clear();

    for (int gy = 0; gy < grid_h_; ++gy) {
      for (int gx = 0; gx < grid_w_; ++gx) {
        auto [wx, wy] = grid_to_world(gx, gy);
        double min_d = 10.0;
        double min_wall_d = 10.0;
        for (const auto &r : rects) {
          double dx = std::max({(r.cx - r.sx * 0.5) - wx, 0.0, wx - (r.cx + r.sx * 0.5)});
          double dy = std::max({(r.cy - r.sy * 0.5) - wy, 0.0, wy - (r.cy + r.sy * 0.5)});
          double d = std::hypot(dx, dy);
          min_d = std::min(min_d, d);
          if (r.is_wall) min_wall_d = std::min(min_wall_d, d);
        }
        for (const auto &c : circles) {
          double d = std::max(0.0, std::hypot(wx - c.cx, wy - c.cy) - c.r);
          min_d = std::min(min_d, d);
        }

        size_t idx = static_cast<size_t>(to_idx(gx, gy));
        if (min_wall_d <= kWallRayPad) {
          wall_raw_[idx] = true;
        }
        if (min_d <= kHardInflate) {
          blocked_[idx] = true;
        } else {
          if (min_d < kSoftInflate) {
            soft_cost_[idx] = (kSoftInflate - min_d) * 14.0;
          }
          // 실내 내부 자유 공간 후보 수집 (외벽 안쪽)
          if (wx > minx + 0.5 && wx < maxx - 0.5 && wy > miny + 0.5 && wy < maxy - 0.5 &&
              min_d > kHardInflate + 0.15) {
            free_cells_.emplace_back(gx, gy);
          }
        }
      }
    }
    RCLCPP_INFO(get_logger(), "SDF 파싱 완료: 사각 장애물 %zu개, 원형 %zu개, 주행 가능 셀 %zu개",
                rects.size(), circles.size(), free_cells_.size());
  }

  // 두 점 사이에 벽(wall_raw_)이 가로막고 있지 않은지 검사 (벽 너머 도착 오판 방지!)
  bool has_clear_wall_sight(double x1, double y1, double x2, double y2) const {
    double dist = std::hypot(x2 - x1, y2 - y1);
    int steps = std::max(2, static_cast<int>(std::ceil(dist / (kRes * 0.4))));
    for (int i = 0; i <= steps; ++i) {
      double t = static_cast<double>(i) / static_cast<double>(steps);
      double x = x1 + t * (x2 - x1);
      double y = y1 + t * (y2 - y1);
      auto [gx, gy] = world_to_grid(x, y);
      if (wall_raw_[static_cast<size_t>(to_idx(gx, gy))]) return false;
    }
    return true;
  }

  bool line_of_sight(const std::pair<double, double> &a,
                     const std::pair<double, double> &b) const {
    double dist = std::hypot(b.first - a.first, b.second - a.second);
    int steps = std::max(2, static_cast<int>(std::ceil(dist / (kRes * 0.5))));
    for (int i = 0; i <= steps; ++i) {
      double t = static_cast<double>(i) / static_cast<double>(steps);
      double x = a.first + t * (b.first - a.first);
      double y = a.second + t * (b.second - a.second);
      auto [gx, gy] = world_to_grid(x, y);
      if (blocked_[static_cast<size_t>(to_idx(gx, gy))]) return false;
    }
    return true;
  }

  // 벽을 절대 넘지 않고 가장 가까운 자유 셀을 찾음
  std::pair<int, int> find_nearest_free_same_side(int sx, int sy, double ref_wx, double ref_wy) const {
    if (!blocked_[static_cast<size_t>(to_idx(sx, sy))]) return {sx, sy};
    std::vector<bool> vis(static_cast<size_t>(grid_w_ * grid_h_), false);
    std::queue<std::pair<int, int>> q;
    q.push({sx, sy});
    vis[static_cast<size_t>(to_idx(sx, sy))] = true;
    const int dx[4] = {1, -1, 0, 0};
    const int dy[4] = {0, 0, 1, -1};
    while (!q.empty()) {
      auto [x, y] = q.front();
      q.pop();
      for (int k = 0; k < 4; ++k) {
        int nx = x + dx[k], ny = y + dy[k];
        if (!in_bounds(nx, ny)) continue;
        size_t ni = static_cast<size_t>(to_idx(nx, ny));
        if (vis[ni]) continue;
        vis[ni] = true;
        // 벽 셀은 확장 금지 (벽 너머 방의 셀이 선택되지 않도록 차단)
        if (wall_raw_[ni]) continue;
        if (!blocked_[ni]) {
          auto [wx, wy] = grid_to_world(nx, ny);
          if (has_clear_wall_sight(wx, wy, ref_wx, ref_wy)) {
            return {nx, ny};
          }
        }
        q.push({nx, ny});
      }
    }
    return {sx, sy};
  }

  // 낙상자 바로 옆 (벽 없는 같은 방, 이상적 정지 거리 ~0.72m) 최적 접근 목표 셀 선정
  std::pair<int, int> find_person_approach_cell(double px, double py) const {
    auto [pgx, pgy] = world_to_grid(px, py);
    int best_gx = -1, best_gy = -1;
    double best_score = std::numeric_limits<double>::infinity();
    const double ideal_r = std::max(0.38, stop_dist_ - 0.08);
    const int search_r = 20;  // 2.0m 반경 내 탐색

    for (int dy = -search_r; dy <= search_r; ++dy) {
      for (int dx = -search_r; dx <= search_r; ++dx) {
        int gx = pgx + dx, gy = pgy + dy;
        if (!in_bounds(gx, gy)) continue;
        size_t idx = static_cast<size_t>(to_idx(gx, gy));
        if (blocked_[idx]) continue;
        auto [wx, wy] = grid_to_world(gx, gy);
        double d_person = std::hypot(wx - px, wy - py);
        if (d_person < 0.34 || d_person > 1.80) continue;
        // 핵심: 낙상자와 벽 없이 같은 공간이어야 함!
        if (!has_clear_wall_sight(wx, wy, px, py)) continue;

        double score = std::abs(d_person - ideal_r) * 3.0 +
                       soft_cost_[idx] * 0.15 +
                       std::hypot(wx - robot_x_, wy - robot_y_) * 0.05;
        if (score < best_score) {
          best_score = score;
          best_gx = gx;
          best_gy = gy;
        }
      }
    }

    if (best_gx >= 0) return {best_gx, best_gy};
    return find_nearest_free_same_side(pgx, pgy, px, py);
  }

  // A* 최단경로 계산 + 직선 평활화 (for_fall=true면 낙상자 바로 옆 안전 정지 지점을 목표로 설정)
  bool plan_shortest_path(double sx, double sy, double gx_w, double gy_w, bool for_fall) {
    auto [sgx0, sgy0] = world_to_grid(sx, sy);
    auto [sgx, sgy] = find_nearest_free_same_side(sgx0, sgy0, sx, sy);

    std::pair<int, int> goal_cell;
    if (for_fall) {
      goal_cell = find_person_approach_cell(gx_w, gy_w);
    } else {
      auto [ggx0, ggy0] = world_to_grid(gx_w, gy_w);
      goal_cell = find_nearest_free_same_side(ggx0, ggy0, gx_w, gy_w);
    }
    int ggx = goal_cell.first, ggy = goal_cell.second;

    const int n = grid_w_ * grid_h_;
    const int start = to_idx(sgx, sgy);
    const int goal = to_idx(ggx, ggy);

    std::vector<double> g_score(static_cast<size_t>(n), std::numeric_limits<double>::infinity());
    std::vector<int> parent(static_cast<size_t>(n), -1);
    std::vector<bool> closed(static_cast<size_t>(n), false);

    struct QNode {
      double f;
      int idx;
      bool operator>(const QNode &o) const { return f > o.f; }
    };
    std::priority_queue<QNode, std::vector<QNode>, std::greater<QNode>> pq;

    g_score[static_cast<size_t>(start)] = 0.0;
    pq.push({std::hypot(ggx - sgx, ggy - sgy), start});

    const int dx[8] = {1, -1, 0, 0, 1, 1, -1, -1};
    const int dy[8] = {0, 0, 1, -1, 1, -1, 1, -1};
    const double step_c[8] = {1.0, 1.0, 1.0, 1.0, 1.4142, 1.4142, 1.4142, 1.4142};

    bool found = false;
    while (!pq.empty()) {
      int cur = pq.top().idx;
      pq.pop();
      if (closed[static_cast<size_t>(cur)]) continue;
      closed[static_cast<size_t>(cur)] = true;
      if (cur == goal) {
        found = true;
        break;
      }
      int cx = cur % grid_w_;
      int cy = cur / grid_w_;
      for (int k = 0; k < 8; ++k) {
        int nx = cx + dx[k];
        int ny = cy + dy[k];
        if (!in_bounds(nx, ny)) continue;
        size_t ni = static_cast<size_t>(to_idx(nx, ny));
        if (blocked_[ni] || closed[ni]) continue;
        if (k >= 4) {
          if (blocked_[static_cast<size_t>(to_idx(cx + dx[k], cy))] ||
              blocked_[static_cast<size_t>(to_idx(cx, cy + dy[k]))]) {
            continue;
          }
        }
        double ng = g_score[static_cast<size_t>(cur)] + step_c[k] + soft_cost_[ni];
        if (ng < g_score[ni]) {
          g_score[ni] = ng;
          parent[ni] = cur;
          double h = std::hypot(ggx - nx, ggy - ny);
          pq.push({ng + h, static_cast<int>(ni)});
        }
      }
    }

    if (!found) return false;

    std::vector<std::pair<double, double>> raw;
    for (int cur = goal; cur != -1; cur = parent[static_cast<size_t>(cur)]) {
      raw.push_back(grid_to_world(cur % grid_w_, cur / grid_w_));
    }
    std::reverse(raw.begin(), raw.end());

    // Line-of-Sight 단축으로 문틀을 부드럽게 통과하는 경유지 생성
    waypoints_.clear();
    if (!raw.empty()) {
      size_t i = 0;
      waypoints_.push_back(raw[0]);
      while (i + 1 < raw.size()) {
        size_t next_i = i + 1;
        for (size_t j = raw.size() - 1; j > i + 1; --j) {
          if (line_of_sight(raw[i], raw[j])) {
            next_i = j;
            break;
          }
        }
        waypoints_.push_back(raw[next_i]);
        i = next_i;
      }
    }
    wp_idx_ = (waypoints_.size() > 1) ? 1 : 0;
    publish_emergency_path();
    return true;
  }

  double remaining_path_length() const {
    if (waypoints_.empty() || wp_idx_ >= waypoints_.size()) return 0.0;
    double len = std::hypot(waypoints_[wp_idx_].first - robot_x_,
                            waypoints_[wp_idx_].second - robot_y_);
    for (size_t i = wp_idx_; i + 1 < waypoints_.size(); ++i) {
      len += std::hypot(waypoints_[i + 1].first - waypoints_[i].first,
                        waypoints_[i + 1].second - waypoints_[i].second);
    }
    return len;
  }

  void pick_new_wander_goal() {
    if (free_cells_.empty() || !odom_ready_) return;
    std::uniform_int_distribution<size_t> dist(0, free_cells_.size() - 1);
    for (int attempt = 0; attempt < 25; ++attempt) {
      auto [gx, gy] = free_cells_[dist(rng_)];
      auto [wx, wy] = grid_to_world(gx, gy);
      if (std::hypot(wx - robot_x_, wy - robot_y_) < 2.2) continue;
      if (plan_shortest_path(robot_x_, robot_y_, wx, wy, false)) {
        wander_goal_x_ = wx;
        wander_goal_y_ = wy;
        return;
      }
    }
    waypoints_.clear();
  }

  void publish_emergency_path() {
    nav_msgs::msg::Path path_msg;
    path_msg.header.stamp = now();
    path_msg.header.frame_id = "odom";
    for (const auto &pt : waypoints_) {
      geometry_msgs::msg::PoseStamped ps;
      ps.header = path_msg.header;
      ps.pose.position.x = pt.first - odom_offset_x_;
      ps.pose.position.y = pt.second - odom_offset_y_;
      ps.pose.orientation.w = 1.0;
      path_msg.poses.push_back(ps);
    }
    path_pub_->publish(path_msg);
  }

  void publish_subgoal(double wx, double wy) {
    geometry_msgs::msg::PointStamped msg;
    msg.header.stamp = now();
    msg.header.frame_id = "map";
    msg.point.x = wx;
    msg.point.y = wy;
    msg.point.z = (state_ == State::FALL_APPROACH) ? 1.0 : 0.0;
    subgoal_pub_->publish(msg);
  }

  void publish_state() {
    std_msgs::msg::String msg;
    switch (state_) {
      case State::FREE_WANDER: msg.data = "FREE_WANDER"; break;
      case State::BRIEF_PAUSE: msg.data = "BRIEF_PAUSE"; break;
      case State::FALL_APPROACH: msg.data = "FALL_APPROACH"; break;
      case State::FALL_ARRIVED: msg.data = "FALL_ARRIVED"; break;
    }
    state_pub_->publish(msg);
  }

  void scan_cb(const sensor_msgs::msg::LaserScan::SharedPtr msg) {
    auto sector_min = [&](double min_a, double max_a) {
      std::vector<double> vals;
      for (size_t i = 0; i < msg->ranges.size(); ++i) {
        float r = msg->ranges[i];
        if (std::isnan(r) || std::isinf(r) || r < msg->range_min || r > msg->range_max) {
          continue;
        }
        double a = normalize_angle(msg->angle_min + static_cast<double>(i) * msg->angle_increment);
        if (a >= min_a && a <= max_a) {
          vals.push_back(static_cast<double>(r));
        }
      }
      if (vals.empty()) return 3.5;
      std::sort(vals.begin(), vals.end());
      size_t k = std::min<size_t>(3, vals.size());
      double sum = 0.0;
      for (size_t i = 0; i < k; ++i) sum += vals[i];
      return sum / static_cast<double>(k);
    };

    front_dist_ = sector_min(-0.48, 0.48);
    left_dist_ = sector_min(0.48, 1.57);
    right_dist_ = sector_min(-1.57, -0.48);
  }

  void odom_cb(const nav_msgs::msg::Odometry::SharedPtr msg) {
    double ox = msg->pose.pose.position.x;
    double oy = msg->pose.pose.position.y;
    if (!odom_ready_) {
      if (std::hypot(ox - spawn_x_, oy - spawn_y_) < 0.35) {
        odom_offset_x_ = 0.0;
        odom_offset_y_ = 0.0;
      } else {
        odom_offset_x_ = spawn_x_ - ox;
        odom_offset_y_ = spawn_y_ - oy;
      }
      odom_ready_ = true;
      last_progress_x_ = ox + odom_offset_x_;
      last_progress_y_ = oy + odom_offset_y_;
      last_progress_time_ = now();
    }
    robot_x_ = ox + odom_offset_x_;
    robot_y_ = oy + odom_offset_y_;
    const auto &q = msg->pose.pose.orientation;
    robot_yaw_ = std::atan2(2.0 * (q.w * q.z + q.x * q.y),
                            1.0 - 2.0 * (q.y * q.y + q.z * q.z));
  }

  void fall_cb(const geometry_msgs::msg::Point::SharedPtr msg) {
    if (msg->z < 0.0) {
      state_ = State::FREE_WANDER;
      waypoints_.clear();
      next_pause_time_ = now() + rclcpp::Duration::from_seconds(15.0);
      RCLCPP_INFO(get_logger(), "낙상 상황 해제 -> 집 전체 자유 배회 모드로 전환합니다.");
      return;
    }
    target_x_ = msg->x;
    target_y_ = msg->y;
    state_ = State::FALL_APPROACH;
    last_replan_time_ = now();
    if (odom_ready_ && plan_shortest_path(robot_x_, robot_y_, target_x_, target_y_, true)) {
      bool behind_wall = !has_clear_wall_sight(robot_x_, robot_y_, target_x_, target_y_);
      RCLCPP_WARN(get_logger(),
                  "[긴급] 낙상 감지! 현재(%.2f, %.2f) -> 낙상자(%.2f, %.2f) %s A* 우회경로(%zu개 경유지, 총 %.2fm) 이동 시작",
                  robot_x_, robot_y_, target_x_, target_y_,
                  behind_wall ? "[벽 너머 감지 -> 문으로 우회]" : "[동일 공간]",
                  waypoints_.size(), remaining_path_length());
    } else {
      RCLCPP_WARN(get_logger(), "[긴급] 낙상 감지! 목표(%.2f, %.2f) 접근 시작", target_x_, target_y_);
    }
  }

  void follow_waypoints(double max_v, double goal_dist, bool is_fall,
                        double &target_v, double &target_w) {
    // 도달한 경유지 전진
    while (wp_idx_ + 1 < waypoints_.size()) {
      double d_wp = std::hypot(waypoints_[wp_idx_].first - robot_x_,
                               waypoints_[wp_idx_].second - robot_y_);
      if (d_wp < 0.32) {
        ++wp_idx_;
      } else {
        break;
      }
    }

    double wx = waypoints_.empty() ? target_x_ : waypoints_[wp_idx_].first;
    double wy = waypoints_.empty() ? target_y_ : waypoints_[wp_idx_].second;
    publish_subgoal(wx, wy);

    double desired_yaw = std::atan2(wy - robot_y_, wx - robot_x_);
    double angle_err = normalize_angle(desired_yaw - robot_yaw_);

    double obstacle_stop = is_fall ? 0.34 : 0.40;
    if (front_dist_ < obstacle_stop) {
      target_v = (front_dist_ < 0.24) ? -0.06 : 0.0;
      target_w = (left_dist_ >= right_dist_) ? max_angular_ : -max_angular_;
    } else if (std::abs(angle_err) > 0.55) {
      target_v = 0.0;
      target_w = std::clamp(1.45 * angle_err, -max_angular_, max_angular_);
    } else {
      double speed_scale = std::max(0.25, std::cos(angle_err));
      double slow_down = is_fall ? std::clamp((goal_dist - stop_dist_ + 0.40), 0.18, 1.0) : 1.0;
      target_v = std::min(max_v, max_v * speed_scale * slow_down);
      double repel = 0.0;
      if (left_dist_ < 0.42) repel -= 0.42;
      if (right_dist_ < 0.42) repel += 0.42;
      target_w = std::clamp(1.55 * angle_err + repel, -max_angular_, max_angular_);
    }
  }

  void control_loop() {
    publish_state();
    double target_v = 0.0;
    double target_w = 0.0;

    if (!odom_ready_) {
      if (publish_cmd_vel_) publish_cmd(0.0, 0.0);
      return;
    }

    // 이동 정체 감지 (3.5초 이상 제자리에 갇힌 경우 자동 재탐색)
    if (std::hypot(robot_x_ - last_progress_x_, robot_y_ - last_progress_y_) > 0.12) {
      last_progress_x_ = robot_x_;
      last_progress_y_ = robot_y_;
      last_progress_time_ = now();
    }
    bool is_stuck = (now() - last_progress_time_).seconds() > 3.5;

    if (state_ == State::FALL_APPROACH) {
      double goal_dist = std::hypot(target_x_ - robot_x_, target_y_ - robot_y_);
      bool clear_sight = has_clear_wall_sight(robot_x_, robot_y_, target_x_, target_y_);
      bool near_final_wp = waypoints_.empty() ||
                           (wp_idx_ + 1 >= waypoints_.size() &&
                            std::hypot(waypoints_.back().first - robot_x_,
                                       waypoints_.back().second - robot_y_) < 0.35);

      // 핵심: 벽 없는 같은 공간(clear_sight)에서 사람 바로 옆(stop_dist_) 도달 시에만 도착 판정!
      if (clear_sight && (goal_dist <= stop_dist_ || (near_final_wp && goal_dist <= stop_dist_ + 0.35))) {
        state_ = State::FALL_ARRIVED;
        RCLCPP_WARN(get_logger(),
                    "[도착] 낙상자 바로 옆 %.2fm 도착 (시야 확보 완료)! 낙상자를 바라보며 현장 확인 중...",
                    goal_dist);
      } else {
        if (waypoints_.empty() ||
            ((front_dist_ < 0.34 || is_stuck) && (now() - last_replan_time_).seconds() > 2.0)) {
          plan_shortest_path(robot_x_, robot_y_, target_x_, target_y_, true);
          last_replan_time_ = now();
          if (is_stuck) {
            last_progress_time_ = now();
          }
        }
        follow_waypoints(emergency_speed_, goal_dist, true, target_v, target_w);
      }
    } else if (state_ == State::FALL_ARRIVED) {
      double angle_err = normalize_angle(std::atan2(target_y_ - robot_y_, target_x_ - robot_x_) - robot_yaw_);
      target_v = 0.0;
      target_w = (std::abs(angle_err) > 0.10) ? std::clamp(0.9 * angle_err, -0.50, 0.50) : 0.0;
    } else if (state_ == State::BRIEF_PAUSE) {
      target_v = 0.0;
      target_w = 0.30 * pause_dir_;
      if (now() >= pause_end_time_) {
        std::uniform_real_distribution<double> roam_dur(14.0, 24.0);
        state_ = State::FREE_WANDER;
        next_pause_time_ = now() + rclcpp::Duration::from_seconds(roam_dur(rng_));
      }
    } else {
      // FREE_WANDER: 집 안 여러 방을 자유롭게 순찰 배회 (문 통과 포함)
      if (now() >= next_pause_time_) {
        std::uniform_real_distribution<double> p_dur(1.5, 2.5);
        std::uniform_real_distribution<double> dir(-1.0, 1.0);
        state_ = State::BRIEF_PAUSE;
        pause_dir_ = (dir(rng_) >= 0.0) ? 1.0 : -1.0;
        pause_end_time_ = now() + rclcpp::Duration::from_seconds(p_dur(rng_));
      } else {
        double dist_to_wgoal = std::hypot(wander_goal_x_ - robot_x_, wander_goal_y_ - robot_y_);
        if (waypoints_.empty() || dist_to_wgoal < 0.45 || is_stuck) {
          pick_new_wander_goal();
          last_progress_time_ = now();
        }
        if (!waypoints_.empty()) {
          follow_waypoints(wander_speed_, dist_to_wgoal, false, target_v, target_w);
        } else {
          // Fallback reactive wander
          if (front_dist_ < safe_dist_) {
            target_v = 0.0;
            target_w = (left_dist_ >= right_dist_) ? 0.65 : -0.65;
          } else {
            target_v = wander_speed_;
            target_w = 0.0;
          }
        }
      }
    }

    const double alpha = 0.25;
    curr_v_ += alpha * (target_v - curr_v_);
    curr_w_ += alpha * (target_w - curr_w_);
    if (publish_cmd_vel_) {
      publish_cmd(curr_v_, curr_w_);
    }
  }

  void publish_cmd(double v, double w) {
    geometry_msgs::msg::TwistStamped msg;
    msg.header.stamp = now();
    msg.header.frame_id = "base_link";
    msg.twist.linear.x = v;
    msg.twist.angular.z = w;
    cmd_pub_->publish(msg);
  }

  rclcpp::Publisher<geometry_msgs::msg::TwistStamped>::SharedPtr cmd_pub_;
  rclcpp::Publisher<nav_msgs::msg::Path>::SharedPtr path_pub_;
  rclcpp::Publisher<geometry_msgs::msg::PointStamped>::SharedPtr subgoal_pub_;
  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr state_pub_;
  rclcpp::Subscription<sensor_msgs::msg::LaserScan>::SharedPtr scan_sub_;
  rclcpp::Subscription<nav_msgs::msg::Odometry>::SharedPtr odom_sub_;
  rclcpp::Subscription<geometry_msgs::msg::Point>::SharedPtr fall_sub_;
  rclcpp::TimerBase::SharedPtr timer_;

  std::mt19937 rng_;
  State state_ = State::FREE_WANDER;
  rclcpp::Time next_pause_time_;
  rclcpp::Time pause_end_time_;
  rclcpp::Time last_replan_time_;
  rclcpp::Time last_progress_time_;

  std::string world_file_;
  std::string scan_topic_;
  double min_x_ = -7.6, min_y_ = -7.6;
  int grid_w_ = 152, grid_h_ = 152;
  std::vector<bool> blocked_;
  std::vector<bool> wall_raw_;
  std::vector<double> soft_cost_;
  std::vector<std::pair<int, int>> free_cells_;
  std::vector<std::pair<double, double>> waypoints_;
  size_t wp_idx_ = 0;

  double spawn_x_ = 0.90, spawn_y_ = -4.20;
  double odom_offset_x_ = 0.0, odom_offset_y_ = 0.0;
  double safe_dist_ = 0.42, stop_dist_ = 0.72;
  double wander_speed_ = 0.20, emergency_speed_ = 0.28, max_angular_ = 0.95;
  bool publish_cmd_vel_ = true;

  double robot_x_ = 0.90, robot_y_ = -4.20, robot_yaw_ = 0.0;
  double last_progress_x_ = 0.90, last_progress_y_ = -4.20;
  bool odom_ready_ = false;

  double front_dist_ = 3.5, left_dist_ = 3.5, right_dist_ = 3.5;
  double target_x_ = 0.30, target_y_ = 1.20;
  double wander_goal_x_ = 0.30, wander_goal_y_ = 1.20;
  double pause_dir_ = 1.0;
  double curr_v_ = 0.0, curr_w_ = 0.0;
};

int main(int argc, char **argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<CareCompanionNode>());
  rclcpp::shutdown();
  return 0;
}
