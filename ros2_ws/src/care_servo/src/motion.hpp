// 목·팔 서보 6개의 움직임 계산. ROS와 서보 없이 쓸 수 있다. 각도는 모두 도(°).
//
// 관절 이름, 범위, 시선 계산은 care_hardware/care_hardware/servo_motion.py를 옮긴 것이다 (aim은 여기에만 있다).
// 한쪽을 바꾸면 다른 쪽도 고친다. 몸짓의 각도와 시간은 config/motions.yaml에 있다.
#pragma once

#include <array>
#include <functional>
#include <map>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

enum Joint { NECK_PAN, NECK_TILT, L_ARM_PITCH, L_ARM_ROLL, R_ARM_PITCH, R_ARM_ROLL, JOINT_COUNT };

struct JointInfo {
    const char* name;
    double low, high;       // [가정] 움직일 수 있는 범위
};
extern const std::array<JointInfo, JOINT_COUNT> JOINTS;

using Pose = std::array<double, JOINT_COUNT>;
using Partial = std::map<int, double>;                          // 일부 관절의 각도
using Frames = std::vector<std::pair<double, Partial>>;         // (시각 초, 각도). 사이는 직선으로 잇는다

struct Gesture {
    Frames frames;
    double torque = 60;     // 움직이는 관절의 토크 제한 (%)
    bool hold = false;      // 끝난 뒤에도 다음 몸짓이 올 때까지 마지막 자세를 유지한다
    double length() const { return frames.back().first; }
};
using Gestures = std::map<std::string, Gesture>;
constexpr double RETURN_SPEED = 60;     // 동작이 끝나거나 none이 왔을 때 0°로 돌아오는 속도 (도/초)

using Point = std::array<double, 3>;
using Look = std::pair<double, double>;     // (좌우, 위아래) 오차

// 카메라 기준 사람 위치 -> 고개를 더 돌릴 각도. 위치를 모르면(NaN, inf, 뒤쪽) 빈 값.
std::optional<Look> look_error(const Point& position, const std::string& frame_id);
// 쳐다볼 사람의 위치. target_id가 있으면 그 사람만, 비었으면 가장 가까운 사람. 없으면 빈 값.
std::optional<Point> pick_person(const std::vector<std::pair<std::string, Point>>& people,
                                 const std::string& target_id, const std::string& frame_id);

// 목표 자세를 정하고, 속도 제한을 지키며 현재 자세를 목표 쪽으로 옮긴다.
class Motion {
public:
    // 관절별 속도(도/초)와 토크 제한(%)을 받아, 그 구간을 몇 배 속도로 재생할 수 있는지(0~1) 돌려주는 함수
    using Rate = std::function<double(const Pose&, double)>;
    // max_speed: 관절마다 최고 속도 (도/초)
    Motion(const Pose& max_speed, Gestures gestures, const Rate& rate = {});
    // 속도 한도에 맞춰 구간별로 늘린 몸짓. 각도는 그대로다
    const Gestures& gestures() const { return gestures_; }

    // 지금 자세에서 시작한다. 첫 목표에 닿을 때까지는 START_SPEED로 천천히 간다
    void start(const Partial& pose);
    bool starting() const { return starting_; }
    bool set_gesture(const std::string& name, double now);      // 모르는 이름이면 false
    bool set_gaze(const std::string& mode, double now);         // follow, search, hold
    void see(const std::optional<Look>& error);
    // 월드모델이 정한 목 각도(도, 몸짓 포함). hold, search일 때만 따르고, NECK_TARGET_KEEP초 끊기면 원래대로 움직인다
    void aim(double pan, double tilt, double now);
    bool aiming(double now) const { return now < aim_until_; }      // 그 각도가 끊기지 않고 오는 중인지
    // dt초 동안 움직인 뒤의 자세와 속도(도/초)
    std::pair<Pose, Pose> step(double now, double dt);
    // 실제 서보 각도를 받아, 계산한 자세가 실제보다 lead도 넘게 앞서가지 않게 한다
    void sync(const Partial& actual, double lead);
    // 자세를 잡고 쉬는 관절인지. 이때 벌어지는 것은 막힌 것이 아니라 사람이 밀거나 무게로 처진 것이다
    const std::array<bool, JOINT_COUNT>& resting() const { return resting_; }
    // 막힘 뒤 하던 동작을 버리고 현재 실제 자세에서 그대로 멈춘다 (억지로 0°로 돌아가지 않는다)
    void abort_to(const Partial& actual, double now);

    // 지금 하는 몸짓의 토크 제한 (%). 몸짓이 없으면 0
    double torque() const;

    Pose current{};
    const std::string& gaze_mode() const { return gaze_mode_; }

private:
    Pose target(double now);
    void sweep_from_here(double now);

    Pose max_speed_;
    Gestures gestures_;
    std::string gaze_mode_ = "hold", gesture_ = "none", held_name_ = "none";
    bool starting_ = false, has_stepped_ = false;
    std::array<bool, JOINT_COUNT> resting_{}, catching_up_{}, has_actual_{};
    Pose actual_{}, goal_{}, rest_goal_{}, busy_at_{};  // 실제 각도, 직전 목표, 쉬기 시작한 목표, 마지막 움직임 시각
    double gaze_[2] = {0, 0};       // 시선이 정한 목 방향 (몸짓 전)
    double gesture_start_ = 0, search_start_ = 0;
    double aim_until_ = -1e9;               // 월드모델의 목 각도가 살아 있다고 보는 끝 시각
    double sway_moved_[2] = {-1e9, -1e9};   // 몸짓이 목을 마지막으로 움직이거나 기울여 둔 시각
    double sway_low_[2] = {0, 0}, sway_high_[2] = {0, 0};   // 몸짓이 목을 움직인 범위. 몸짓이 끝나도 목이 제자리에 닿을 때까지 남긴다
    Partial release_;               // none이 왔을 때의 자세. 여기서 0°로 천천히 돌아간다
    Partial held_, pose_;           // hold 몸짓이 남긴 자세, 지금 몸짓이 정한 자세 (목은 차이값)
};
