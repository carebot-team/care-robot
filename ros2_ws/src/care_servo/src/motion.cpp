#include "motion.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

const std::array<JointInfo, JOINT_COUNT> JOINTS = {{
    {"neck_pan_joint", -60, 60},            // + = 로봇 왼쪽
    {"neck_tilt_joint", -20, 30},           // + = 아래로 숙임. rl_training과 Gazebo는 + 가 위라서 반대다
    {"left_arm_pitch_joint", -30, 90},      // + = 앞으로 듦
    {"left_arm_roll_joint", 0, 60},         // + = 바깥으로
    {"right_arm_pitch_joint", -30, 90},
    {"right_arm_roll_joint", 0, 60},
}};

// 목 관절 값은 시선 방향에 더하는 차이값이고, 팔 관절 값은 그대로 쓰는 각도다.
const std::map<std::string, Gesture> GESTURES = {
    {"nod", {{{0.0, {{NECK_TILT, 0}}}, {0.3, {{NECK_TILT, 15}}}, {0.6, {{NECK_TILT, 0}}},
              {0.9, {{NECK_TILT, 15}}}, {1.2, {{NECK_TILT, 0}}}}}},
    {"shake", {{{0.0, {{NECK_PAN, 0}}}, {0.3, {{NECK_PAN, 20}}}, {0.7, {{NECK_PAN, -20}}},
                {1.1, {{NECK_PAN, 20}}}, {1.5, {{NECK_PAN, 0}}}}}},
    {"wave", {{{0.0, {{R_ARM_PITCH, 0}, {R_ARM_ROLL, 0}}},
               {0.5, {{R_ARM_PITCH, 60}, {R_ARM_ROLL, 45}}},
               {0.8, {{R_ARM_PITCH, 60}, {R_ARM_ROLL, 20}}},
               {1.1, {{R_ARM_PITCH, 60}, {R_ARM_ROLL, 45}}},
               {1.4, {{R_ARM_PITCH, 60}, {R_ARM_ROLL, 20}}},
               {1.7, {{R_ARM_PITCH, 60}, {R_ARM_ROLL, 45}}},
               {2.2, {{R_ARM_PITCH, 0}, {R_ARM_ROLL, 0}}}}}},
    {"flap", {{{0.0, {{L_ARM_ROLL, 0}, {R_ARM_ROLL, 0}}},
               {0.35, {{L_ARM_ROLL, 35}, {R_ARM_ROLL, 35}}}, {0.7, {{L_ARM_ROLL, 5}, {R_ARM_ROLL, 5}}},
               {1.05, {{L_ARM_ROLL, 35}, {R_ARM_ROLL, 35}}}, {1.4, {{L_ARM_ROLL, 5}, {R_ARM_ROLL, 5}}},
               {1.75, {{L_ARM_ROLL, 35}, {R_ARM_ROLL, 35}}}, {2.1, {{L_ARM_ROLL, 0}, {R_ARM_ROLL, 0}}}}}},
    {"droop", {{{0.0, {{L_ARM_PITCH, 0}, {R_ARM_PITCH, 0}, {NECK_TILT, 0}}},
                {1.5, {{L_ARM_PITCH, -20}, {R_ARM_PITCH, -20}, {NECK_TILT, 15}}}},
               true}},
};

static constexpr double PI = 3.14159265358979323846;
static constexpr double SEARCH_PAN = 50.0;      // 사람 찾기: 좌우로 훑는 폭
static constexpr double SEARCH_PERIOD = 8.0;    // 한 번 왕복하는 시간 (초)
static constexpr double SEARCH_TILT = 15.0;     // 찾을 때는 조금 아래를 봄 (쓰러진 사람)
static constexpr double FOLLOW_GAIN = 0.5;      // 쳐다보기: 한 번에 오차의 몇 배만큼 따라갈지
static constexpr double FOLLOW_DEADBAND = 2.0;  // 이보다 작은 오차는 무시 (도)
static constexpr double MAX_DT = 0.1;           // 한 번에 계산하는 시간 상한 (초)

static constexpr double START_SPEED = 30.0;     // 켤 때 처음 자세를 잡는 속도 (도/초)

static double degrees(double rad) { return rad * 180.0 / PI; }
static double limit(int joint, double value) { return std::clamp(value, JOINTS[joint].low, JOINTS[joint].high); }
static double get(const Partial& p, int joint, double fallback = 0) {
    auto it = p.find(joint);
    return it == p.end() ? fallback : it->second;
}

// 키프레임을 t초 시점에서 읽는다. 관절별로 그 관절이 나오는 키프레임끼리만 잇는다.
static Partial sample(const Frames& frames, double t) {
    std::map<int, std::vector<std::pair<double, double>>> points;
    for (auto& [time, angles] : frames)
        for (auto& [joint, angle] : angles) points[joint].emplace_back(time, angle);
    Partial pose;
    for (auto& [joint, p] : points) {
        double value = t <= p.front().first ? p.front().second : p.back().second;
        for (size_t i = 1; i < p.size(); ++i) {
            const auto [t0, v0] = p[i - 1];
            const auto [t1, v1] = p[i];
            if (t > t0 && t <= t1) {
                value = v0 + (v1 - v0) * (t - t0) / (t1 - t0);
                break;
            }
        }
        pose[joint] = value;
    }
    return pose;
}

std::optional<Look> look_error(const Point& position, const std::string& frame_id) {
    const auto [x, y, z] = position;
    if (!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(z)) return {};
    // *_optical_frame이면 x 오른쪽, y 아래, z 앞 (D435 color). 아니면 ROS 기본 x 앞, y 왼쪽, z 위
    const bool optical = frame_id.find("optical") != std::string::npos;
    const double forward = optical ? z : x, left = optical ? -x : y, up = optical ? -y : z;
    if (forward <= 0.05) return {};
    return Look{degrees(std::atan2(left, forward)), degrees(std::atan2(-up, std::hypot(forward, left)))};
}

std::optional<Point> pick_person(const std::vector<std::pair<std::string, Point>>& people,
                                 const std::string& target_id, const std::string& frame_id) {
    std::optional<Point> best;
    double nearest = 0;
    for (auto& [id, position] : people) {
        if (!look_error(position, frame_id)) continue;
        if (!target_id.empty()) {
            if (id == target_id) return position;
            continue;
        }
        const double distance = std::hypot(position[0], position[1], position[2]);
        if (!best || distance < nearest) {
            best = position;
            nearest = distance;
        }
    }
    return best;
}

Motion::Motion(const Pose& max_speed, const Rate& rate) : max_speed_(max_speed), gestures_(GESTURES) {
    for (double speed : max_speed)
        if (!(speed > 0)) throw std::invalid_argument("최고 속도는 0보다 커야 합니다");
    for (auto& [name, gesture] : gestures_) {
        const Frames& from = GESTURES.at(name).frames;
        double late = 0;            // 앞 구간들이 늘어난 시간
        for (size_t i = 1; i < from.size(); ++i) {
            const double span = from[i].first - from[i - 1].first;
            Pose speeds{};
            for (auto& [joint, angle] : from[i].second)
                speeds[joint] = std::fabs(angle - get(from[i - 1].second, joint, angle)) / span;
            double r = 1;
            for (int joint = 0; joint < JOINT_COUNT; ++joint)
                if (speeds[joint] > max_speed[joint]) r = std::min(r, max_speed[joint] / speeds[joint]);
            if (rate) r = std::min(r, rate(speeds));
            late += span / r - span;
            gesture.frames[i].first = from[i].first + late;
        }
    }
}

void Motion::start(const Partial& pose) {
    for (auto& [joint, angle] : pose) current[joint] = angle;
    starting_ = true;
}

bool Motion::set_gesture(const std::string& name, double now) {
    const auto it = GESTURES.find(name);
    if (it == GESTURES.end() && name != "none") return false;
    // 같은 유지 몸짓(droop)이 진행 중이거나 이미 유지 중이면 처음부터 다시 하지 않는다
    if (it != GESTURES.end() && it->second.hold && (name == gesture_ || name == held_name_)) return true;
    gesture_ = name;
    gesture_start_ = now;
    held_.clear();
    held_name_ = "none";
    return true;
}

bool Motion::set_gaze(const std::string& mode, double now) {
    if (mode != "follow" && mode != "search" && mode != "hold") return false;
    if (mode != gaze_mode_)         // 이전 목표가 아니라 지금 고개 방향(몸짓 차이값을 뺀 것)에서 시작한다
        for (int joint : {NECK_PAN, NECK_TILT}) gaze_[joint] = limit(joint, current[joint] - get(pose_, joint));
    if (mode == "search" && gaze_mode_ != "search")
        search_start_ = now - std::asin(std::clamp(gaze_[NECK_PAN] / SEARCH_PAN, -1.0, 1.0)) * SEARCH_PERIOD / (2 * PI);
    gaze_mode_ = mode;
    return true;
}

void Motion::see(const std::optional<Look>& error) {
    if (gaze_mode_ != "follow" || !error) return;
    const double values[] = {error->first, error->second};
    for (int joint : {NECK_PAN, NECK_TILT}) {
        // 카메라가 머리에 있어 오차는 지금 머리 각도(몸짓 포함) 기준이다
        const double diff = current[joint] + values[joint] - gaze_[joint];
        if (std::fabs(diff) > FOLLOW_DEADBAND) gaze_[joint] = limit(joint, gaze_[joint] + FOLLOW_GAIN * diff);
    }
}

Pose Motion::target(double now) {
    if (gaze_mode_ == "search") {
        gaze_[NECK_PAN] = SEARCH_PAN * std::sin(2 * PI * (now - search_start_) / SEARCH_PERIOD);
        gaze_[NECK_TILT] = SEARCH_TILT;
    }
    Partial pose = held_;
    if (const auto it = gestures_.find(gesture_); it != gestures_.end()) {
        const Gesture& g = it->second;
        const double t = now - gesture_start_;
        for (auto& [joint, angle] : sample(g.frames, t)) pose[joint] = angle;
        if (t >= g.length()) {
            if (g.hold) {
                held_ = pose;
                held_name_ = gesture_;
            }
            gesture_ = "none";
        }
    }
    pose_ = pose;
    Pose goal{};
    for (int joint = 0; joint < JOINT_COUNT; ++joint)
        goal[joint] = limit(joint, get(pose, joint) + (joint <= NECK_TILT ? gaze_[joint] : 0));
    return goal;
}

std::pair<Pose, Pose> Motion::step(double now, double dt) {
    dt = std::clamp(dt, 0.0, MAX_DT);
    const Pose goal = target(now);
    Pose velocity{};
    double left = 0;
    for (int joint = 0; joint < JOINT_COUNT; ++joint) {
        const double most = (starting_ ? std::min(START_SPEED, max_speed_[joint]) : max_speed_[joint]) * dt;
        const double delta = std::clamp(goal[joint] - current[joint], -most, most);
        current[joint] += delta;
        velocity[joint] = dt > 0 ? delta / dt : 0;
        left = std::max(left, std::fabs(goal[joint] - current[joint]));
    }
    if (left < 0.5) starting_ = false;
    return {current, velocity};
}

void Motion::sync(const Partial& actual, double lead) {
    for (auto& [joint, angle] : actual) current[joint] = std::clamp(current[joint], angle - lead, angle + lead);
}
