// config/servo.yaml(배선)과 config/tuning.yaml(속도, 토크, 감정)을 읽는다. ROS 없이 쓸 수 있다.
#pragma once

#include "arm_servos.hpp"

struct Settings {
    std::string port;
    std::array<JointSetting, JOINT_COUNT> joints;
    TorqueShare::Settings torque;
    std::map<std::string, std::string> emotions;    // 표정 이름 -> 몸짓 이름
    bool emotion_when_none = false;

    Pose speeds() const;
    // 표정과 몸짓을 받아 실제로 할 몸짓을 정한다
    std::string gesture_for(const std::string& face, const std::string& gesture) const;
};

// 빠진 값, 모르는 이름, 범위를 벗어난 값이 있으면 ServoError.
Settings load_settings(const std::string& folder);
// 빌드한 소스 폴더의 config. 고치면 다시 빌드하지 않아도 적용된다.
std::string default_config_folder();
int find_joint(const std::string& name);    // "neck_pan" -> NECK_PAN. 없으면 -1
