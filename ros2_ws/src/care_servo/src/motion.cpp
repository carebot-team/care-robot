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

static constexpr double PI = 3.14159265358979323846;
static constexpr double SEARCH_PAN = 50.0;      // 사람 찾기: 좌우로 훑는 폭
static constexpr double SEARCH_PERIOD = 8.0;    // 한 번 왕복하는 시간 (초)
static constexpr double SEARCH_TILT = 15.0;     // 찾을 때는 조금 아래를 봄 (쓰러진 사람)
static constexpr double FOLLOW_GAIN = 0.5;      // 쳐다보기: 한 번에 오차의 몇 배만큼 따라갈지
static constexpr double FOLLOW_DEADBAND = 2.0;  // 이보다 작은 오차는 무시 (도)
static constexpr double NECK_TARGET_KEEP = 0.5;     // 월드모델의 목 각도가 이만큼(초) 끊기면 원래 hold, search로 돌아간다
static constexpr double NECK_TARGET_DEADBAND = 0.5; // 이보다 작은 차이는 무시 (도). 읽은 각도의 떨림 때문에 목이 쉬지 못하는 것을 막는다
static constexpr double SWAY_SETTLE = 0.5;      // 몸짓이 목을 움직인 뒤 실제 머리가 따라와 멈출 때까지 기다리는 시간 (초)
static constexpr double MAX_DT = 0.1;           // 한 번에 계산하는 시간 상한 (초)

static constexpr double START_SPEED = 30.0;     // 켤 때 처음 자세를 잡거나, 밀렸다가 돌아오는 속도 (도/초)
static constexpr double GOAL_STILL = 0.5;       // 목표가 이보다 느리게 바뀌면(도/초) 멈춘 것으로 본다
static constexpr double REST_AFTER = 0.5;       // 목표에 닿고 이만큼(초) 지나면 쉬는 것으로 본다
static constexpr double SETTLED = 2.0;          // 목이 시선과 이만큼(도) 안이면 몸짓에서 다 돌아온 것으로 본다
static constexpr double CATCH_UP_ERR = 5.0;     // 쉬는 관절이 이만큼(도) 넘게 밀린 채 깨어나면 천천히 따라간다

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

Motion::Motion(const Pose& max_speed, Gestures gestures, const Rate& rate) : max_speed_(max_speed), gestures_(std::move(gestures)) {
    for (double speed : max_speed)
        if (!(speed > 0)) throw std::invalid_argument("최고 속도는 0보다 커야 합니다");
    for (auto& [_, gesture] : gestures_) {
        const Frames from = gesture.frames;
        double late = 0;            // 앞 구간들이 늘어난 시간
        for (size_t i = 1; i < from.size(); ++i) {
            const double span = from[i].first - from[i - 1].first;
            Pose speeds{};
            for (auto& [joint, angle] : from[i].second)
                speeds[joint] = std::fabs(angle - get(from[i - 1].second, joint, angle)) / span;
            double r = 1;
            for (int joint = 0; joint < JOINT_COUNT; ++joint)
                if (speeds[joint] > max_speed[joint]) r = std::min(r, max_speed[joint] / speeds[joint]);
            if (rate) r = std::min(r, rate(speeds, gesture.torque));
            late += span / r - span;
            gesture.frames[i].first = from[i].first + late;
        }
    }
}

double Motion::torque() const {
    const auto it = gestures_.find(gesture_);
    return it == gestures_.end() ? 0 : it->second.torque;
}

void Motion::start(const Partial& pose) {
    for (auto& [joint, angle] : pose) {
        current[joint] = actual_[joint] = angle;
        has_actual_[joint] = true;
    }
    starting_ = true;
    has_stepped_ = false;
    resting_.fill(false);
    catching_up_.fill(false);
    for (int joint : {NECK_PAN, NECK_TILT}) sway_low_[joint] = sway_high_[joint] = 0;
}

bool Motion::set_gesture(const std::string& name, double now) {
    const auto it = gestures_.find(name);
    if (it == gestures_.end() && name != "none") return false;
    // 같은 유지 몸짓(droop)이 진행 중이거나 이미 유지 중이면 처음부터 다시 하지 않는다
    if (it != gestures_.end() && it->second.hold && (name == gesture_ || name == held_name_)) return true;
    release_ = name == "none" ? pose_ : Partial{};
    gesture_ = name;
    gesture_start_ = now;
    held_.clear();
    held_name_ = "none";
    if (it != gestures_.end())
        for (auto& [_, frame] : it->second.frames)
            for (auto& [joint, angle] : frame)
                if (joint <= NECK_TILT) {
                    sway_low_[joint] = std::min(sway_low_[joint], angle);
                    sway_high_[joint] = std::max(sway_high_[joint], angle);
                }
    return true;
}

bool Motion::set_gaze(const std::string& mode, double now) {
    if (mode != "follow" && mode != "search" && mode != "hold") return false;
    if (mode != gaze_mode_)         // 이전 목표가 아니라 지금 고개 방향(몸짓 차이값을 뺀 것)에서 시작한다
        for (int joint : {NECK_PAN, NECK_TILT}) gaze_[joint] = limit(joint, current[joint] - get(pose_, joint));
    if (mode == "search" && gaze_mode_ != "search") sweep_from_here(now);
    if (mode == "follow") aim_until_ = now;      // follow에서는 안 쓰므로, 곧바로 search로 바뀌면 바로 훑는다
    gaze_mode_ = mode;
    return true;
}

// 지금 시선 방향에서 훑기를 시작해 갑자기 꺾이지 않게 한다
void Motion::sweep_from_here(double now) {
    search_start_ = now - std::asin(std::clamp(gaze_[NECK_PAN] / SEARCH_PAN, -1.0, 1.0)) * SEARCH_PERIOD / (2 * PI);
}

void Motion::see(const std::optional<Look>& error) {
    if (gaze_mode_ != "follow" || !error) return;
    const double values[] = {error->first, error->second};
    for (int joint : {NECK_PAN, NECK_TILT}) {
        // 카메라가 머리에 있어 오차는 지금 실제 머리 각도(몸짓 포함) 기준이다.
        // current를 쓰면 머리가 손에 밀렸을 때 시선이 계속 어긋나 폭주한다
        const double head = has_actual_[joint] ? actual_[joint] : current[joint];
        const double diff = head + values[joint] - gaze_[joint];
        if (std::fabs(diff) > FOLLOW_DEADBAND) gaze_[joint] = limit(joint, gaze_[joint] + FOLLOW_GAIN * diff);
    }
}

void Motion::aim(double pan, double tilt, double now) {
    if (gaze_mode_ == "follow" || !std::isfinite(pan) || !std::isfinite(tilt)) return;
    aim_until_ = now + NECK_TARGET_KEEP;
    const double values[] = {pan, tilt};
    for (int joint : {NECK_PAN, NECK_TILT}) {
        // hold에서 막혀 몸짓 쪽에 남은 각도는 시선으로 옮긴다. 두면 그만큼 범위가 잘리고 다음 표현에서 튄다
        if (gesture_ == "none" && held_name_ == "none" && held_.count(joint)) {
            gaze_[joint] = limit(joint, gaze_[joint] + held_[joint]);
            held_.erase(joint);
            pose_.erase(joint);
        }
        // 목표는 보낼 때의 실제 머리 각도(몸짓 포함)에서 조금 옮긴 값이다. 머리가 계산보다 늦게 따라와 몸짓의 차이값을 빼도
        // 오차가 쌓이고, 기울인 채 멈춘 몸짓(sad)은 정책이 되돌려 버린다. 몸짓이 0°로 돌아올 때까지 시선을 그대로 둔다
        if (now - sway_moved_[joint] < SWAY_SETTLE) continue;
        // 다 온 머리가 무게로 처지거나 밀렸을 때 "그대로 있어라"를 새 목표로 받으면 조금씩 흘러내린다
        const bool arrived = std::fabs(goal_[joint] - current[joint]) <= NECK_TARGET_DEADBAND;
        if (arrived && has_actual_[joint] && std::fabs(values[joint] - actual_[joint]) <= NECK_TARGET_DEADBAND) continue;
        const double gaze = limit(joint, values[joint] - get(pose_, joint));
        if (std::fabs(gaze - gaze_[joint]) > NECK_TARGET_DEADBAND) gaze_[joint] = gaze;
    }
}

Pose Motion::target(double now) {
    if (gaze_mode_ == "search" && aiming(now)) {
        sweep_from_here(now);       // 끊기면 보던 방향에서 이어서 훑는다
    } else if (gaze_mode_ == "search") {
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
    } else if (!release_.empty()) {
        double far = 0;
        for (auto& [_, angle] : release_) far = std::max(far, std::fabs(angle));
        const double left = far - RETURN_SPEED * (now - gesture_start_);
        if (left <= 0) release_.clear();
        for (auto& [joint, angle] : release_) pose[joint] = angle * std::min(1.0, left / far);
    }
    for (int joint : {NECK_PAN, NECK_TILT})
        if (get(pose, joint) != 0 || get(pose_, joint) != 0) sway_moved_[joint] = now;
    pose_ = pose;
    Pose goal{};
    for (int joint = 0; joint < JOINT_COUNT; ++joint)
        goal[joint] = limit(joint, get(pose, joint) + (joint <= NECK_TILT ? gaze_[joint] : 0));
    return goal;
}

std::pair<Pose, Pose> Motion::step(double now, double dt) {
    dt = std::clamp(dt, 0.0, MAX_DT);
    if (starting_) gesture_start_ = now;        // 처음 자세를 잡은 다음에 몸짓을 시작한다. 안 그러면 앞부분이 잘린다
    const Pose goal = target(now);
    for (int joint : {NECK_PAN, NECK_TILT})     // 몸짓이 끝나고 목이 시선 자리에 닿았으면 다음 막힘은 몸짓 때문이 아니다
        if (gesture_ == "none" && get(pose_, joint) == 0 && has_actual_[joint] && std::fabs(goal[joint] - actual_[joint]) <= SETTLED)
            sway_low_[joint] = sway_high_[joint] = 0;
    if (!has_stepped_) {
        has_stepped_ = true;
        busy_at_.fill(now);
        goal_ = rest_goal_ = goal;
    }
    Pose velocity{};
    double left = 0;
    for (int joint = 0; joint < JOINT_COUNT; ++joint) {
        const bool was_resting = resting_[joint];
        const bool still = std::fabs(goal[joint] - goal_[joint]) <= GOAL_STILL * dt
                        && (!was_resting || std::fabs(goal[joint] - rest_goal_[joint]) <= 0.5);
        if (!still || (!was_resting && std::fabs(goal[joint] - current[joint]) > 0.5)) busy_at_[joint] = now;
        resting_[joint] = now - busy_at_[joint] >= REST_AFTER;
        if (!was_resting && resting_[joint]) rest_goal_[joint] = goal[joint];
        if (was_resting && !resting_[joint]) {
            const double from = has_actual_[joint] ? actual_[joint] : current[joint];
            if (std::fabs(rest_goal_[joint] - from) > CATCH_UP_ERR) {
                current[joint] = from;          // 밀려 있던 자리에서 바로 출발해 갑자기 튀지 않게 한다
                catching_up_[joint] = true;
            }
        }
        goal_[joint] = goal[joint];
        const bool slow = starting_ || resting_[joint] || catching_up_[joint];
        const double most = (slow ? std::min(START_SPEED, max_speed_[joint]) : max_speed_[joint]) * dt;
        const double delta = std::clamp(goal[joint] - current[joint], -most, most);
        current[joint] += delta;
        if (catching_up_[joint] && std::fabs(goal[joint] - current[joint]) < 1.0) catching_up_[joint] = false;
        velocity[joint] = dt > 0 && !resting_[joint] ? delta / dt : 0;     // 쉬는 관절은 쉴 때의 약한 토크로만 돌아온다
        left = std::max(left, std::fabs(goal[joint] - current[joint]));
    }
    if (left < 0.5) starting_ = false;
    return {current, velocity};
}

void Motion::sync(const Partial& actual, double lead) {
    for (auto& [joint, angle] : actual) {
        actual_[joint] = angle;
        has_actual_[joint] = true;
        current[joint] = std::clamp(current[joint], angle - lead, angle + lead);
    }
}

void Motion::abort_to(const Partial& actual, double now) {
    gesture_ = "none";
    held_name_ = "none";
    release_.clear();
    held_.clear();
    starting_ = false;
    has_stepped_ = true;
    catching_up_.fill(false);
    for (int joint = 0; joint < JOINT_COUNT; ++joint) {
        const auto it = actual.find(joint);     // 연결하지 않은 관절(id 0)은 계산하던 자세에서 멈춘다
        const double clamped = limit(joint, it == actual.end() ? current[joint] : it->second);
        current[joint] = clamped;
        if (it != actual.end()) {
            actual_[joint] = clamped;
            has_actual_[joint] = true;
        }
        // 목은 시선과 몸짓을 나눠 둔다. 몸짓이 막힌 오차를 시선에 떠넘기지 않는다.
        // shake처럼 방향이 바뀌거나 막 끝난 몸짓도 알 수 있게 지금 각도가 아니라 움직인 범위로 본다
        if (joint <= NECK_TILT && (gaze_mode_ != "hold" || aiming(now))) {
            const double p = get(pose_, joint);
            const double h = std::clamp(clamped - gaze_[joint], std::min(sway_low_[joint], p), std::max(sway_high_[joint], p));
            gaze_[joint] = limit(joint, clamped - h);
        }
        held_[joint] = clamped - (joint <= NECK_TILT ? gaze_[joint] : 0);
    }
    // 쉬고 나서도 계속 잡혀 또 막히면 그 자리를 시선으로 받아들여 더 밀지 않는다
    for (int joint : {NECK_PAN, NECK_TILT}) sway_low_[joint] = sway_high_[joint] = 0;
    gaze_mode_ = "hold";
    aim_until_ = now;       // 막히기 전에 받은 목 각도는 버린다
    pose_ = held_;
    goal_ = rest_goal_ = current;
    busy_at_.fill(now - REST_AFTER);
    resting_.fill(true);
}
