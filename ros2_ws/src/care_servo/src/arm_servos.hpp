// 관절 각도로 여러 서보를 함께 움직인다. 토크는 움직이는 관절에 몰아준다(torque_share.hpp). 토크 제한 쓰기, 막힘 감지, 토크 끄기는 servo.hpp의 것을 쓴다.
#pragma once

#include "motion.hpp"
#include "servo.hpp"
#include "torque_share.hpp"

struct ServoConfig {
    int id;
    double zero_deg;    // 관절 0°일 때 서보가 읽는 각도 (0~360)
    int sign;           // 관절 + 방향과 서보 각도 증가 방향이 같으면 1, 반대면 -1
    double limit;       // 몸짓 없이 움직일 때의 토크 제한 (%)
    std::string line;   // 어댑터 커넥터 이름 (한 줄 토크 합 계산용)

    double to_servo(double joint_deg) const { return zero_deg + sign * joint_deg; }
    double to_joint(double servo_deg) const { return sign * (servo_deg - zero_deg); }
};
using Configs = std::map<int, ServoConfig>;     // 관절 번호 -> 설정

// 설정 파일에 적는 관절 하나의 값
struct JointSetting {
    int id = 0;                 // 0이면 연결하지 않은 관절
    double zero_deg = -1;       // -1이면 아직 안 정함
    int sign = 1;
    std::string line;
    double speed = 0;           // 최고 속도 (도/초)
    double torque = 0;          // 몸짓 없이 움직일 때의 토크 제한 (%)
};

// 연결한 관절의 값을 확인하고 모은다. 잘못되면 ServoError.
Configs make_configs(const std::array<JointSetting, JOINT_COUNT>& joints);
// 설정을 확인하고 토크를 나눌 준비를 한다. 값이 이상하면 ServoError.
TorqueShare make_share(const Configs& configs, const TorqueShare::Settings& settings);

class ArmServos {
public:
    // 모든 서보를 먼저 읽어 보고, 이상이 없을 때만 토크를 켠다.
    ArmServos(Transport& port, std::ostream& out, Configs configs, TorqueShare share, double hold);

    // 목표 각도(도), 그 속도(도/초), 몸짓의 토크 제한(%, 없으면 0)을 보내고 실제 각도를 돌려준다. 막히면 모두 멈추고 JamError.
    // resting인 관절은 밀려도 막힌 것으로 보지 않는다(Motion::resting). 이 객체가 사라질 때 토크를 끈다.
    const Partial& write(const Pose& targets, const Pose& velocity, double torque, const std::array<bool, JOINT_COUNT>& resting);
    // 막힘 뒤 모든 관절을 현재 각도·hold_limit로 풀고 막힘 기록을 비운다
    void recover_jam();
    const Partial& positions() const { return positions_; }
    const Partial& amps() const { return amps_; }       // 서보가 알려 준 내부 전류 (A)

private:
    void set_joint(int joint, double angle);
    void share_torque(const Pose& targets, const Pose& velocity, double torque);

    Bus bus_;
    Configs configs_;
    TorqueShare share_;
    double hold_;
    Partial positions_, amps_;
    std::map<int, JamDetector> jam_;
    std::map<int, int> goal_step_;
    std::optional<TorqueGuard> guard_;      // bus_보다 먼저 사라져야 한다
};
