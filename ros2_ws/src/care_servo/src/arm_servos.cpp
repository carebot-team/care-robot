#include "arm_servos.hpp"

#include <algorithm>
#include <cmath>

static constexpr double START_MARGIN = 5.0;     // 시작할 때 관절 범위를 이만큼(도) 넘게 벗어나 있으면 0° 보정이 틀린 것으로 본다

Configs make_configs(const std::array<JointSetting, JOINT_COUNT>& joints) {
    Configs configs;
    for (int joint = 0; joint < JOINT_COUNT; ++joint) {
        const JointSetting& j = joints[joint];
        if (j.id == 0) continue;
        const char* name = JOINTS[joint].name;
        if (j.id < 1 || j.id > 253) throw ServoError(fmt("%s: 서보 ID %d는 1~253 밖입니다", name, j.id));
        for (auto& [_, other] : configs)
            if (other.id == j.id) throw ServoError(fmt("같은 서보 ID를 두 번 적었습니다: %d", j.id));
        if (j.sign != 1 && j.sign != -1) throw ServoError(fmt("%s: sign은 1이나 -1만 됩니다", name));
        if (!(j.torque > 0 && j.torque <= LIMIT_MAX))
            throw ServoError(fmt("%s: torque는 %g%%까지만 됩니다 (받은 값 %g)", name, LIMIT_MAX, j.torque));
        if (!(j.zero_deg >= 0 && j.zero_deg < 360))
            throw ServoError(fmt("%s: 0° 보정값이 없습니다. 관절을 0° 자세로 두고 서보 각도를 읽어 servo.yaml의 zero에 적으세요", name));
        const ServoConfig c{j.id, j.zero_deg, j.sign, j.torque, j.line};
        for (double angle : {JOINTS[joint].low, JOINTS[joint].high})
            if (c.to_servo(angle) < 0 || c.to_servo(angle) > 4095 * STEP)
                throw ServoError(fmt("%s: %+g°가 서보의 0~360도를 넘습니다 (0° 보정값 %g). 혼을 돌려 끼우세요",
                                     name, angle, c.zero_deg));
        configs.emplace(joint, c);
    }
    if (configs.empty()) throw ServoError("연결한 서보가 없습니다. servo.yaml의 id와 전원을 확인하세요");
    return configs;
}

TorqueShare make_share(const Configs& configs, const TorqueShare::Settings& settings) {
    const auto [hold, line, total, speed_per_percent] = settings;
    if (!(hold >= 1 && hold <= HOLD_LIMIT))
        throw ServoError(fmt("hold_limit는 1~%g%%여야 합니다 (받은 값 %g)", HOLD_LIMIT, hold));
    if (!(line >= 30 && line <= LINE_MAX))
        throw ServoError(fmt("line_limit는 30~%g%%여야 합니다 (받은 값 %g)", LINE_MAX, line));
    if (!(total >= 60 && total <= TOTAL_MAX))
        throw ServoError(fmt("total_limit는 60~%g%%여야 합니다 (받은 값 %g)", TOTAL_MAX, total));
    if (!(speed_per_percent > 0 && std::isfinite(speed_per_percent)))
        throw ServoError(fmt("speed_per_percent는 0보다 커야 합니다 (받은 값 %g)", speed_per_percent));
    std::map<int, TorqueShare::Servo> servos;
    for (auto& [joint, c] : configs) {
        if (c.limit < hold)
            throw ServoError(fmt("%s: torque %g%%가 hold_limit %g%%보다 낮습니다", JOINTS[joint].name, c.limit, hold));
        servos[joint] = {c.limit, c.line};
    }
    // 모두 쉬고 있을 때의 합도 한도 안이어야 나눠 줄 몫이 생긴다
    std::map<std::string, int> count;
    for (auto& [_, s] : servos) ++count[s.line];
    for (auto& [name, n] : count)
        if (n * hold > line)
            throw ServoError(fmt("%s: 서보 %d대가 쉴 때 쓰는 합 %g%%가 line_limit %g%%를 넘습니다. hold_limit를 낮추세요", name.c_str(), n, n * hold, line));
    if (servos.size() * hold > total)
        throw ServoError(fmt("서보가 모두 쉴 때 쓰는 합 %g%%가 total_limit %g%%를 넘습니다. hold_limit를 낮추세요", servos.size() * hold, total));
    return TorqueShare(servos, settings);
}

ArmServos::ArmServos(Transport& port, std::ostream& out, Configs configs, TorqueShare share, double hold)
    : bus_(port, out), configs_(std::move(configs)), share_(std::move(share)), hold_(hold) {
    bus_.rec.keep_rows = false;     // 오래 켜 두므로 측정값을 쌓지 않는다
    std::vector<int> ids;
    for (auto& [joint, c] : configs_) {
        const double angle = c.to_joint(inspect(bus_, c.id));
        const JointInfo& info = JOINTS[joint];
        if (angle < info.low - START_MARGIN || angle > info.high + START_MARGIN)
            throw ServoError(fmt("%s(ID %d): 지금 %+.0f°로 범위(%+g~%+g°) 밖입니다. servo.yaml의 zero와 sign을 확인하세요",
                                 info.name, c.id, angle, info.low, info.high));
        positions_[joint] = angle;
        ids.push_back(c.id);
    }
    guard_.emplace(bus_, ids);      // 여기서부터는 어떻게 끝나도 토크를 끈다
    for (auto& [joint, c] : configs_) engage(bus_, c.id, c.to_servo(positions_[joint]), hold);
}

void ArmServos::set_joint(int joint, double angle) {
    const ServoConfig& c = configs_.at(joint);
    const double deg = std::clamp(c.to_servo(angle), 0.0, 4095 * STEP);
    const int step = int(std::nearbyint(deg / STEP));
    if (auto it = goal_step_.find(joint); it != goal_step_.end() && it->second == step) return;    // 가만히 있을 때는 다시 쓰지 않는다
    set_goal(bus_, c.id, deg);
    goal_step_[joint] = step;
}

void ArmServos::share_torque(const Pose& targets, const Pose& velocity, double torque) {
    Partial lag;
    for (auto& [joint, angle] : positions_) lag[joint] = targets[joint] - angle;
    const Partial limits = share_.update(now_s(), velocity, lag, torque);
    // 줄일 것을 먼저 줄여서, 쓰는 도중에도 합이 한도를 넘지 않게 한다. 조금 올리는 것은 통신을 아끼려고 미룬다
    for (bool lower : {true, false})
        for (auto& [joint, percent] : limits) {
            const int id = configs_.at(joint).id;
            const double now = bus_.rec.limit.at(id);
            if (lower ? percent < now : percent >= now + 2) set_limit(bus_, id, percent);
        }
}

const Partial& ArmServos::write(const Pose& targets, const Pose& velocity, double torque, const std::array<bool, JOINT_COUNT>& resting) {
    share_torque(targets, velocity, torque);
    for (auto& [joint, c] : configs_) {
        const State s = read_state(bus_, c.id);
        check_state(bus_, c.id, s);
        const double actual = positions_[joint] = c.to_joint(s.deg);
        amps_[joint] = s.amp;
        if (!std::isfinite(targets[joint])) throw ServoError(fmt("%s: 목표 각도가 숫자가 아닙니다", JOINTS[joint].name));
        const double goal = std::clamp(targets[joint], actual - LEAD_MAX, actual + LEAD_MAX);
        set_joint(joint, goal);
        if (resting[joint]) jam_[joint] = {};
        else if (jam_[joint].update(now_s(), goal, actual)) {
            for (auto& [other, oc] : configs_) freeze(bus_, oc.id, std::clamp(oc.to_servo(positions_[other]), 0.0, 4095 * STEP));
            throw JamError(joint, actual, targets[joint],
                           fmt("막힘 감지: %s, %+.0f°에서 멈춤 (목표 %+.0f°)", JOINTS[joint].name, actual, targets[joint]));
        }
    }
    return positions_;
}

void ArmServos::recover_jam() {
    jam_.clear();
    goal_step_.clear();
    share_.reset_rest();
    for (auto& [joint, c] : configs_) {
        set_joint(joint, positions_[joint]);
        set_limit(bus_, c.id, hold_);
    }
}
