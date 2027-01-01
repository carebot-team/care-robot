// 움직이는 관절에 동작마다 정한 토크를 주고, 한 줄에 달린 서보의 토크 제한 합은 항상 line 이하로 지킨다.
// 여러 서보가 동시에 막혀도 그 줄의 전류가 한도를 넘지 않게 하려는 것이다. ROS와 서보 없이 쓸 수 있다.
#pragma once

#include "motion.hpp"

class TorqueShare {
public:
    struct Servo {
        double max;         // 몸짓 없이 움직일 때 주는 제한 (%)
        std::string line;   // 어댑터 커넥터 이름
    };
    struct Settings {
        double hold = 5;                    // 가만히 있을 때의 제한 (%)
        double line = 60;                   // 한 줄의 합 (%)
        double total = 150;                 // 모든 줄의 합 (%)
        double speed_per_percent = 2.4;     // 토크 제한 1%로 낼 수 있는 속도 (도/초)
    };
    TorqueShare(std::map<int, Servo> servos, const Settings& settings);

    // torque: 지금 몸짓의 토크 제한 (%). 0이면 관절마다 정한 max를 쓴다
    // 관절들이 speeds(도/초)로 움직일 때 한도 안에서 낼 수 있는 재생 속도 (1이면 제 속도)
    double playback_rate(const Pose& speeds, double torque) const;
    // 이번에 쓸 토크 제한 (%). velocity는 명령 속도, lag는 목표와 실제 각도의 차이 (도)
    Partial update(double now, const Pose& velocity, const Partial& lag, double torque);
    // 막힘 복구 뒤 모든 관절의 쉬는 토크를 hold_limit로 되돌린다
    void reset_rest();

private:
    double need(double speed, double max) const;
    // low는 속도에 필요한 만큼, high는 주고 싶은 만큼. 한도 안에서 high까지 준다. low도 못 주면 줄이고 false
    bool fit(const Partial& low, Partial& high) const;

    std::map<int, Servo> servos_;
    Settings set_;
    Partial last_, moved_at_;       // 마지막으로 움직일 때 필요했던 제한과 그 시각
    Partial rest_;                  // 관절마다 가만히 있을 때의 제한. 처지면 올린다
    Partial lagged_at_, dropped_at_;        // 밀린 마지막 시각, 15%에서 hold로 내린 시각
    std::map<int, bool> sag_;               // 내리자마자 다시 처지면 무게 때문으로 보고 15%를 유지한다
};
