// 관절 각도로 여러 서보를 함께 움직인다. 토크는 움직이는 관절에 몰아준다(torque_share.hpp). 토크 제한 쓰기, 막힘 감지, 토크 끄기는 servo.hpp의 것을 쓴다.
#pragma once

#include "motion.hpp"
#include "servo.hpp"
#include "torque_share.hpp"

struct ServoConfig {
    int id;
    double zero_deg;    // 관절 0°일 때 서보가 읽는 각도 (0~360)
    int sign;           // 관절 + 방향과 서보 각도 증가 방향이 같으면 1, 반대면 -1
    double limit;       // 움직일 때 줄 수 있는 최대 토크 제한 (%)
    std::string line;   // 어댑터 커넥터 이름 (한 줄 토크 합 계산용)

    double to_servo(double joint_deg) const { return zero_deg + sign * joint_deg; }
    double to_joint(double servo_deg) const { return sign * (servo_deg - zero_deg); }
};
using Configs = std::map<int, ServoConfig>;     // 관절 번호 -> 설정

// JOINTS 순서의 목록들을 확인하고 묶는다. ID 0은 연결하지 않은 관절이라 뺀다. 잘못되면 ServoError.
Configs make_configs(const std::vector<int64_t>& ids, const std::vector<double>& zero_deg,
                     const std::vector<int64_t>& signs, const std::vector<double>& limits,
                     const std::vector<std::string>& lines);

// 설정을 확인하고 토크를 나눌 준비를 한다. 값이 이상하면 ServoError.
TorqueShare make_share(const Configs& configs, const TorqueShare::Settings& settings);

class ArmServos {
public:
    // 모든 서보를 먼저 읽어 보고, 이상이 없을 때만 토크를 켠다.
    ArmServos(Transport& port, std::ostream& out, Configs configs, TorqueShare share, double hold);

    // 목표 각도(도)와 그 속도(도/초)를 보내고 실제 각도를 돌려준다. 막히면 모두 멈추고 ServoError.
    // 이 객체가 사라질 때 토크를 끈다.
    const Partial& write(const Pose& targets, const Pose& velocity);
    const Partial& positions() const { return positions_; }

private:
    void set_joint(int joint, double angle);
    void share_torque(const Pose& targets, const Pose& velocity);

    Bus bus_;
    Configs configs_;
    TorqueShare share_;
    Partial positions_;
    std::map<int, JamDetector> jam_;
    std::map<int, int> goal_step_;
    std::optional<TorqueGuard> guard_;      // bus_보다 먼저 사라져야 한다
};
