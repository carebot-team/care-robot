#include "arm_servos.hpp"

#include <algorithm>
#include <cmath>

static constexpr double START_MARGIN = 5.0;     // 시작할 때 관절 범위를 이만큼(도) 넘게 벗어나 있으면 0° 보정이 틀린 것으로 본다

Configs make_configs(const std::vector<int64_t>& ids, const std::vector<double>& zero_deg,
                     const std::vector<int64_t>& signs, const std::vector<double>& limits,
                     const std::vector<std::string>& lines) {
    for (auto& [name, size] : {std::pair{"servo_ids", ids.size()}, {"servo_zero_deg", zero_deg.size()},
                               {"servo_signs", signs.size()}, {"torque_limits", limits.size()},
                               {"servo_lines", lines.size()}})
        if (size != JOINT_COUNT)
            throw ServoError(fmt("%s는 %d개여야 합니다 (받은 개수 %zu)", name, int(JOINT_COUNT), size));
    Configs configs;
    std::map<std::string, double> total;
    for (int joint = 0; joint < JOINT_COUNT; ++joint) {
        if (ids[joint] == 0) continue;
        const char* name = JOINTS[joint].name;
        if (ids[joint] < 1 || ids[joint] > 253)
            throw ServoError(fmt("%s: 서보 ID %lld는 1~253 밖입니다", name, static_cast<long long>(ids[joint])));
        for (auto& [_, other] : configs)
            if (other.id == ids[joint]) throw ServoError(fmt("servo_ids에 같은 번호가 있습니다: %d", other.id));
        if (signs[joint] != 1 && signs[joint] != -1) throw ServoError(fmt("%s: servo_signs는 1이나 -1만 됩니다", name));
        if (!(limits[joint] > 0 && limits[joint] <= LIMIT_MAX))
            throw ServoError(fmt("%s: 토크 제한은 %g%%까지만 됩니다 (받은 값 %g)", name, LIMIT_MAX, limits[joint]));
        if (!(zero_deg[joint] >= 0 && zero_deg[joint] < 360))
            throw ServoError(fmt("%s: 0° 보정값이 없습니다. 관절을 0° 자세로 두고 서보 각도를 읽어 servo_zero_deg에 적으세요", name));
        const ServoConfig c{int(ids[joint]), zero_deg[joint], int(signs[joint]), limits[joint], lines[joint]};
        for (double angle : {JOINTS[joint].low, JOINTS[joint].high})
            if (c.to_servo(angle) < 0 || c.to_servo(angle) > 4095 * STEP)
                throw ServoError(fmt("%s: %+g°가 서보의 0~360도를 넘습니다 (0° 보정값 %g). 혼을 돌려 끼우세요",
                                     name, angle, c.zero_deg));
        total[c.line] += c.limit;
        configs.emplace(joint, c);
    }
    if (configs.empty()) throw ServoError("연결한 서보가 없습니다. servo_ids를 정하세요");
    for (auto& [line, percent] : total)
        if (percent > SUM_MAX)
            throw ServoError(fmt("%s 줄의 토크 합 %g%%가 한도 %g%%를 넘습니다", line.c_str(), percent, SUM_MAX));
    return configs;
}

ArmServos::ArmServos(Transport& port, std::ostream& out, Configs configs) : bus_(port, out), configs_(std::move(configs)) {
    bus_.rec.keep_rows = false;     // 오래 켜 두므로 측정값을 쌓지 않는다
    std::vector<int> ids;
    for (auto& [joint, c] : configs_) {
        const double angle = c.to_joint(inspect(bus_, c.id));
        const JointInfo& info = JOINTS[joint];
        if (angle < info.low - START_MARGIN || angle > info.high + START_MARGIN)
            throw ServoError(fmt("%s(ID %d): 지금 %+.0f°로 범위(%+g~%+g°) 밖입니다. 0° 보정값과 방향(servo_signs)을 확인하세요",
                                 info.name, c.id, angle, info.low, info.high));
        positions_[joint] = angle;
        ids.push_back(c.id);
    }
    guard_.emplace(bus_, ids);      // 여기서부터는 어떻게 끝나도 토크를 끈다
    for (auto& [joint, c] : configs_) engage(bus_, c.id, c.to_servo(positions_[joint]), c.limit);
}

void ArmServos::set_joint(int joint, double angle) {
    const ServoConfig& c = configs_.at(joint);
    const double deg = std::clamp(c.to_servo(angle), 0.0, 4095 * STEP);
    const int step = int(std::nearbyint(deg / STEP));
    if (auto it = goal_step_.find(joint); it != goal_step_.end() && it->second == step) return;    // 가만히 있을 때는 다시 쓰지 않는다
    set_goal(bus_, c.id, deg);
    goal_step_[joint] = step;
}

const Partial& ArmServos::write(const Pose& targets) {
    for (auto& [joint, c] : configs_) {
        const State s = read_state(bus_, c.id);
        check_state(bus_, c.id, s);
        const double actual = positions_[joint] = c.to_joint(s.deg);
        if (!std::isfinite(targets[joint])) throw ServoError(fmt("%s: 목표 각도가 숫자가 아닙니다", JOINTS[joint].name));
        const double goal = std::clamp(targets[joint], actual - LEAD_MAX, actual + LEAD_MAX);
        set_joint(joint, goal);
        if (jam_[joint].update(now_s(), goal, actual)) {
            for (auto& [other, oc] : configs_) freeze(bus_, oc.id, std::clamp(oc.to_servo(positions_[other]), 0.0, 4095 * STEP));
            throw ServoError(fmt("막힘 감지: %s, %+.0f°에서 멈춤 (목표 %+.0f°). 자동으로 다시 시도하지 않습니다. "
                                 "걸린 것을 치우고 다시 실행하세요", JOINTS[joint].name, actual, targets[joint]));
        }
    }
    return positions_;
}
