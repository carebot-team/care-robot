#include "torque_share.hpp"

#include "servo.hpp"

#include <algorithm>
#include <cmath>

static constexpr double MOVE_MIN = 15;      // 천천히 움직일 때도 이만큼(%)은 준다 (마찰과 부품 무게)
static constexpr double STILL = 0.5;        // 명령 속도가 이보다 느리면(도/초) 가만히 있는 것으로 본다
static constexpr double LAG = 2.0;          // 멈춘 뒤 목표와 이만큼(도) 넘게 차이 나면 아직 따라가는 중이거나 처진 것이다
static constexpr double SETTLE = 0.5;       // 멈춘 뒤 따라잡기를 기다리는 시간 (초)
static constexpr double RECOVER_LAG = 1.0;  // 쉬는 관절이 이 안으로 돌아와
static constexpr double RECOVER_TIME = 1.0; // 이 시간(초) 버티면 15%에서 hold_limit로 다시 내린다
static constexpr double SAG_WINDOW = 1.5;   // 내린 뒤 이 안에 작게(<5°) 다시 처지면 무게 때문으로 보고 15% 유지

TorqueShare::TorqueShare(std::map<int, Servo> servos, const Settings& settings)
    : servos_(std::move(servos)), set_(settings) {
    reset_rest();
}

void TorqueShare::reset_rest() {
    for (auto& [joint, _] : servos_) rest_[joint] = set_.hold;
    moved_at_.clear();
    lagged_at_.clear();
    dropped_at_.clear();
    sag_.clear();
}

double TorqueShare::need(double speed, double max) const {
    return std::min(max, std::max(MOVE_MIN, std::fabs(speed) / set_.speed_per_percent));
}

bool TorqueShare::fit(const Partial& low, Partial& high) const {
    std::map<std::string, std::vector<int>> groups;
    for (auto& [joint, s] : servos_) groups[s.line].push_back(joint);
    bool enough = true;
    auto share = [&](const std::vector<int>& joints, double budget) {
        double base = 0, need = 0, want = 0;        // 버티는 몫, 필요한 만큼, 주고 싶은 만큼의 합
        for (int j : joints) {
            base += std::min(high[j], set_.hold);
            need += std::min(high[j], low.at(j));
            want += high[j];
        }
        if (want <= budget + 1e-9) return;
        const bool fits = need <= budget + 1e-9;
        enough = enough && fits;
        for (int j : joints) {
            const double lo = std::min(high[j], low.at(j)), hold = std::min(high[j], set_.hold);
            high[j] = fits ? lo + (high[j] - lo) * (budget - need) / (want - need)
                           : need > base ? hold + (lo - hold) * std::max(0.0, budget - base) / (need - base)
                                        : hold * budget / base;
        }
    };
    std::vector<int> all;
    for (auto& [_, joints] : groups) {
        share(joints, set_.line);
        all.insert(all.end(), joints.begin(), joints.end());
    }
    share(all, set_.total);
    return enough;
}

double TorqueShare::playback_rate(const Pose& speeds, double torque) const {
    for (double rate = 1.0; rate > 0.1; rate -= 0.01) {
        Partial low, high;
        bool ok = true;
        for (auto& [joint, s] : servos_) {
            const double speed = speeds[joint] * rate;
            const bool moving = speed > STILL;
            const double max = torque > 0 ? torque : s.max;
            low[joint] = moving ? need(speed, max) : set_.hold;
            high[joint] = moving ? max : set_.hold;
            ok = ok && speed <= max * set_.speed_per_percent;
        }
        if (ok && fit(low, high)) return rate;
    }
    return 0.1;
}

Partial TorqueShare::update(double now, const Pose& velocity, const Partial& lag, double torque) {
    Partial low, high;
    for (auto& [joint, s] : servos_) {
        const double max = torque > 0 ? torque : s.max;
        const bool behind = std::fabs(lag.at(joint)) > LAG;
        if (std::fabs(velocity[joint]) > STILL) {
            low[joint] = last_[joint] = need(velocity[joint], max);
            high[joint] = max;
            moved_at_[joint] = now;
            rest_[joint] = set_.hold;
            sag_[joint] = false;
            lagged_at_.erase(joint);
            dropped_at_.erase(joint);
        } else if (auto it = moved_at_.find(joint); behind && it != moved_at_.end() && now - it->second < SETTLE) {
            low[joint] = last_[joint];              // 아직 목표로 가는 중
            high[joint] = std::max(max, last_[joint]);
        } else {
            const double err = std::fabs(lag.at(joint));
            const double raised = std::min(max, MOVE_MIN);
            if (behind) {
                if (rest_[joint] < raised) {
                    if (auto d = dropped_at_.find(joint); d != dropped_at_.end() && now - d->second < SAG_WINDOW && err < 5.0)
                        sag_[joint] = true;         // hold_limit로 내리자마자 무게로 다시 처졌다
                }
                rest_[joint] = raised;              // 무게로 처졌거나 밀렸다
                lagged_at_[joint] = now;
            } else if (err > RECOVER_LAG) {
                lagged_at_[joint] = now;
            } else if (!sag_[joint] && rest_[joint] > set_.hold) {
                if (auto l = lagged_at_.find(joint); l != lagged_at_.end() && now - l->second >= RECOVER_TIME) {
                    rest_[joint] = set_.hold;       // 손에서 풀려 제자리에 자리 잡았으면 다시 hold_limit로 내린다
                    dropped_at_[joint] = now;
                }
            }
            low[joint] = high[joint] = rest_[joint];
        }
    }
    fit(low, high);
    for (auto& [_, percent] : high) percent = std::floor(percent * 10 + 1e-6) / 10;     // 서보는 0.1% 단위. 합이 넘지 않게 내린다
    return high;
}
