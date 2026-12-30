#include "torque_share.hpp"

#include "servo.hpp"

#include <algorithm>
#include <cmath>

static constexpr double MOVE_MIN = 15;      // 천천히 움직일 때도 이만큼(%)은 준다 (마찰과 부품 무게)
static constexpr double STILL = 0.5;        // 명령 속도가 이보다 느리면(도/초) 가만히 있는 것으로 본다
static constexpr double LAG = 2.0;          // 멈춘 뒤 목표와 이만큼(도) 넘게 차이 나면 아직 따라가는 중이거나 처진 것이다
static constexpr double SETTLE = 0.5;       // 멈춘 뒤 따라잡기를 기다리는 시간 (초)

TorqueShare::TorqueShare(std::map<int, Servo> servos, const Settings& settings)
    : servos_(std::move(servos)), set_(settings) {
    for (auto& [joint, _] : servos_) rest_[joint] = set_.hold;
}

double TorqueShare::need(int joint, double speed) const {
    const double max = servos_.at(joint).max;
    return std::min(max, std::max(MOVE_MIN, std::fabs(speed) / set_.speed_per_percent));
}

bool TorqueShare::fit(Partial& limits) const {
    std::map<std::string, std::vector<int>> groups;
    for (auto& [joint, s] : servos_) groups[s.line].push_back(joint);
    bool cut = false;
    auto shrink = [&](const std::vector<int>& joints, double budget) {
        double base = 0, extra = 0;
        for (int j : joints) {
            base += std::min(limits[j], set_.hold);
            extra += std::max(0.0, limits[j] - set_.hold);
        }
        if (base + extra <= budget + 1e-9) return;
        cut = true;
        const double keep = std::max(0.0, budget - base) / extra;
        for (int j : joints) limits[j] = std::min(limits[j], set_.hold) + std::max(0.0, limits[j] - set_.hold) * keep;
    };
    std::vector<int> all;
    for (auto& [_, joints] : groups) {
        shrink(joints, set_.line);
        all.insert(all.end(), joints.begin(), joints.end());
    }
    shrink(all, TOTAL_MAX);
    return cut;
}

double TorqueShare::playback_rate(const Pose& speeds) const {
    for (double rate = 1.0; rate > 0.1; rate -= 0.01) {
        Partial limits;
        bool ok = true;
        for (auto& [joint, s] : servos_) {
            const double speed = speeds[joint] * rate;
            limits[joint] = speed > STILL ? need(joint, speed) : set_.hold;
            ok = ok && speed <= s.max * set_.speed_per_percent;
        }
        if (ok && !fit(limits)) return rate;
    }
    return 0.1;
}

Partial TorqueShare::update(double now, const Pose& velocity, const Partial& lag) {
    Partial limits;
    for (auto& [joint, s] : servos_) {
        const bool behind = std::fabs(lag.at(joint)) > LAG;
        if (std::fabs(velocity[joint]) > STILL) {
            limits[joint] = last_[joint] = need(joint, velocity[joint]);
            moved_at_[joint] = now;
            rest_[joint] = set_.hold;
        } else if (auto it = moved_at_.find(joint); behind && it != moved_at_.end() && now - it->second < SETTLE) {
            limits[joint] = last_[joint];           // 아직 목표로 가는 중
        } else {
            if (behind) rest_[joint] = std::min(s.max, MOVE_MIN);   // 무게로 처졌거나 밀렸다. 다음에 움직일 때까지 더 세게 버틴다
            limits[joint] = rest_[joint];
        }
    }
    fit(limits);
    for (auto& [_, percent] : limits) percent = std::floor(percent * 10 + 1e-6) / 10;     // 서보는 0.1% 단위. 합이 넘지 않게 내린다
    return limits;
}
