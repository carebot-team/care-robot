// 목·팔 서보 노드 (실제 STS3215). /robot/expression의 몸짓·시선을 받아 서보를 움직이고 /joint_states로 알린다.
//
// 토픽과 움직임은 care_hardware의 servo_node(Python, 가짜 서보)와 같다. 둘 중 하나만 켠다.
// 통신 끊김, 과열, 전압 이상, 서보 오류면 토크를 끄고 종료 코드 1로 끝난다. 스스로 다시 시작하지 않는다.
// 막히면 그 동작을 버리고 3초 쉰 뒤 보던 쪽을 다시 본다. 1분 안에 따로 3번 막히면 위와 같이 끝난다.
// 쉰 뒤 10초 안에 또 막히면(다른 관절이라도) 같은 막힘으로 보고 6초, 12초로 더 쉬되, 5번을 넘어 계속 풀리지 않으면 끝난다.
#include "settings.hpp"

#include <algorithm>
#include <cmath>
#include <csignal>
#include <deque>
#include <iostream>

#include <care_interfaces/msg/expression.hpp>
#include <care_interfaces/msg/person_array.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/joint_state.hpp>

using care_interfaces::msg::Expression;
using care_interfaces::msg::PersonArray;
using sensor_msgs::msg::JointState;

class ServoNode : public rclcpp::Node {
public:
    ServoNode() : Node("servo_node") {
        const double rate = declare_parameter("rate_hz", 30.0);
        log_every_ = declare_parameter("log_every_s", 1.0);
        const auto folder = declare_parameter("config_dir", default_config_folder());
        const auto port = declare_parameter("port", "");        // 비우면 servo.yaml의 port
        if (!(rate > 0)) throw ServoError(fmt("rate_hz는 0보다 커야 합니다 (받은 값 %g)", rate));

        settings_ = load_settings(folder);
        RCLCPP_INFO(get_logger(), "설정: %s", folder.c_str());
        const Configs configs = make_configs(settings_.joints);
        const TorqueShare share = make_share(configs, settings_.torque);
        refuse_second_node();

        motion_.emplace(settings_.speeds(), settings_.gestures,
                        [&](const Pose& speeds, double torque) { return share.playback_rate(speeds, torque); });
        for (auto& [name, gesture] : motion_->gestures())
            if (const double was = settings_.gestures.at(name).length(); gesture.length() > was + 0.01)
                RCLCPP_INFO(get_logger(), "몸짓 %s: 토크·속도 한도 때문에 %.1f초 -> %.1f초로 천천히 합니다", name.c_str(), was, gesture.length());
        port_ = std::make_unique<SerialPort>(port.empty() ? settings_.port : port);
        servos_ = std::make_unique<ArmServos>(*port_, std::cerr, configs, share, settings_.torque.hold);
        motion_->start(servos_->positions());

        // care_emotion이 transient_local로 보내므로 늦게 켜져도 마지막 명령을 받는다
        expression_sub_ = create_subscription<Expression>(
            "/robot/expression", rclcpp::QoS(1).transient_local(), [this](const Expression& m) { on_expression(m); });
        people_sub_ = create_subscription<PersonArray>(
            "/perception/people", 10, [this](const PersonArray& m) { on_people(m); });
        neck_sub_ = create_subscription<JointState>(
            "/robot/neck_target", 1, [this](const JointState& m) { on_neck_target(m); });
        joint_pub_ = create_publisher<JointState>("/joint_states", 10);
        last_tick_ = now_s();
        timer_ = create_wall_timer(std::chrono::duration<double>(1.0 / rate), [this] { tick(); });
        RCLCPP_INFO(get_logger(), "서보 노드 시작 (실제 서보 %zu개, %.0fHz)", configs.size(), rate);
    }

private:
    // Python servo_node나 이 노드가 이미 켜져 있으면 /joint_states가 두 곳에서 나오므로 시작하지 않는다.
    // 두 프로그램이 같은 서보를 움직이는 것은 SerialPort가 포트를 혼자 쓰게 잠가 한 번 더 막는다.
    void refuse_second_node() {
        const double end = now_s() + 2.0;       // 다른 노드를 찾을 시간
        while (now_s() < end) {
            check_stop();
            const auto names = get_node_names();
            if (std::count(names.begin(), names.end(), get_fully_qualified_name()) > 1)
                throw ServoError("servo_node가 이미 켜져 있습니다. 하나만 켜세요");
            sleep_s(0.1);
        }
    }

    static bool known_gaze(const std::string& gaze) {
        return gaze.empty() || gaze == Expression::GAZE_FOLLOW || gaze == Expression::GAZE_SEARCH || gaze == Expression::GAZE_HOLD;
    }

    void on_expression(const Expression& msg) {
        const double now = now_s();
        if (now < cooldown_until_) {
            RCLCPP_WARN(get_logger(), "막힘 뒤 쉬는 중(%.1f초 남음)이라 표현(%s/%s)의 몸짓은 하지 않습니다",
                        cooldown_until_ - now, msg.face.c_str(), msg.gesture.c_str());
            if (known_gaze(msg.gaze)) resume_ = msg;    // 모르는 시선이면 보던 쪽을 그대로 둔다
            return;
        }
        if (resume_) after_cooldown(now);   // 이번 시선이 모르는 값이어도 보던 쪽은 되살린다
        std::string gaze = msg.gaze.empty() ? std::string(Expression::GAZE_HOLD) : msg.gaze;
        if (motion_->set_gaze(gaze, now)) {
            target_person_ = msg.target_person_id;      // 시선을 받아들였을 때만 대상도 바꾼다
        } else {
            RCLCPP_WARN(get_logger(), "모르는 시선 '%s'는 무시합니다 (follow, search, hold)", gaze.c_str());
            gaze = "(무시, " + motion_->gaze_mode() + " 유지)";
        }
        std::string gesture = settings_.gesture_for(msg.face, msg.gesture);
        if (!motion_->set_gesture(gesture, now)) {
            RCLCPP_WARN(get_logger(), "모르는 몸짓 '%s'는 무시합니다 (motions.yaml에 없음)", gesture.c_str());
            gesture = "(무시)";
        }
        RCLCPP_INFO(get_logger(), "표현 받음: 표정 %s, 몸짓 %s, 시선 %s", msg.face.c_str(), gesture.c_str(), gaze.c_str());
    }

    // 막히면 그 자리에 멈춰 쉰다. 1분 안에 따로 3번 막히거나, 같은 막힘이 계속 풀리지 않으면 ServoError
    void rest_after_jam(const JamError& e, double now) {
        while (!jam_times_.empty() && now - jam_times_.front() > JAM_WINDOW_S) jam_times_.pop_front();

        // 안고 있으면 쉬고 나서 곧 또 막히고, 만지는 곳에 따라 막히는 관절도 바뀐다. 새로 세지 않고 더 오래 쉰다
        const bool same = cooldown_until_ > 0 && now - cooldown_until_ < JAM_SAME_S;
        if (same && same_streak_ >= JAM_SAME_MAX)
            throw ServoError(fmt("같은 막힘이 %d번 넘게 풀리지 않아 멈춥니다 (%s). 걸린 것을 치우고 다시 실행하세요", JAM_SAME_MAX, e.what()));
        if (same) ++same_streak_;
        const double rest_s = same ? std::min(rest_s_ * 2, JAM_COOLDOWN_MAX_S) : JAM_COOLDOWN_S;
        if (!same) {
            same_streak_ = 0;
            jam_times_.push_back(now);
            if (int(jam_times_.size()) >= JAM_LIMIT)
                throw ServoError(fmt("%d초 안에 %d번 막혀 멈춥니다 (%s). 걸린 것을 치우고 다시 실행하세요",
                                     int(JAM_WINDOW_S), JAM_LIMIT, e.what()));
        }
        rest_s_ = rest_s;

        resume_.reset();
        // 보던 쪽은 쉰 뒤에 다시 본다. hold라도 월드모델의 목 각도를 따르던 중이면 막힌 몸짓을 풀고 계속 따른다
        if (motion_->gaze_mode() != Expression::GAZE_HOLD || motion_->aiming(now)) {
            resume_.emplace();
            resume_->gaze = motion_->gaze_mode();
            resume_->target_person_id = target_person_;
        }
        servos_->recover_jam();
        motion_->abort_to(servos_->positions(), now);
        cooldown_until_ = now + rest_s;
        const std::string detail = same
            ? fmt("이어서 막힘 %d/%d", same_streak_, JAM_SAME_MAX)
            : fmt("%zu/%d회", jam_times_.size(), JAM_LIMIT);
        RCLCPP_WARN(get_logger(), "%s -> 동작을 버리고 %.0f초 쉽니다 (%s)", e.what(), rest_s, detail.c_str());
    }

    // 막히기 전이나 쉬는 동안 온 마지막 시선을 따른다. 몸짓은 늦었으니 하지 않고 0°로 돌아온다
    void after_cooldown(double now) {
        const std::string gaze = resume_->gaze.empty() ? std::string(Expression::GAZE_HOLD) : resume_->gaze;
        motion_->set_gaze(gaze, now);
        target_person_ = resume_->target_person_id;
        motion_->set_gesture("none", now);
        resume_.reset();
    }

    void on_people(const PersonArray& msg) {
        const double now = now_s();
        if (now < cooldown_until_) return;
        if (resume_) after_cooldown(now);
        std::vector<std::pair<std::string, Point>> people;
        for (auto& p : msg.people) people.push_back({p.person_id, {p.position.x, p.position.y, p.position.z}});
        if (auto position = pick_person(people, target_person_, msg.header.frame_id))
            motion_->see(look_error(*position, msg.header.frame_id));
    }

    // 정책 노드(월드모델)가 정한 목 각도. 이름은 JOINTS와 같고 단위는 rad
    void on_neck_target(const JointState& msg) {
        const double now = now_s();
        if (now < cooldown_until_) return;
        if (resume_) after_cooldown(now);
        std::optional<double> pan, tilt;
        for (size_t i = 0; i < std::min(msg.name.size(), msg.position.size()); ++i) {
            if (msg.name[i] == JOINTS[NECK_PAN].name) pan = msg.position[i] * 180 / M_PI;
            if (msg.name[i] == JOINTS[NECK_TILT].name) tilt = msg.position[i] * 180 / M_PI;
        }
        if (pan && tilt) motion_->aim(*pan, *tilt, now);
    }

    void tick() {
        const double now = now_s(), dt = now - last_tick_;
        last_tick_ = now;
        if (resume_ && now >= cooldown_until_) after_cooldown(now);
        auto [pose, velocity] = motion_->step(now, dt);
        Partial actual;
        try {
            actual = servos_->write(pose, velocity, motion_->torque(), motion_->resting());
        } catch (const JamError& e) {
            rest_after_jam(e, now);
            return;
        }
        motion_->sync(actual, LEAD_MAX);
        for (auto& [joint, angle] : actual) pose[joint] = angle;    // 계산값 대신 읽은 각도를 알린다

        JointState state;
        state.header.stamp = get_clock()->now();
        bool moving = false;
        std::string angles;
        for (int joint = 0; joint < JOINT_COUNT; ++joint) {
            state.name.push_back(JOINTS[joint].name);
            state.position.push_back(pose[joint] * M_PI / 180);
            state.velocity.push_back(velocity[joint] * M_PI / 180);
            moving = moving || std::fabs(velocity[joint]) > 0.5;
            angles += fmt("%s%s %+.0f", joint ? ", " : "", JOINTS[joint].name, pose[joint]);
        }
        joint_pub_->publish(state);
        if ((moving && now - last_log_ >= log_every_) || (was_moving_ && !moving)) {
            last_log_ = now;
            RCLCPP_INFO(get_logger(), "%s (도): %s", moving ? "움직임" : "멈춤", angles.c_str());
        }
        was_moving_ = moving;
    }

    static constexpr double JAM_COOLDOWN_S = 3.0;       // 막힌 뒤 새 명령을 받지 않고 쉬는 시간 (초)
    static constexpr double JAM_COOLDOWN_MAX_S = 12.0;  // 이어서 막히면 두 배씩 늘려 여기까지 쉰다
    static constexpr double JAM_SAME_S = 10.0;          // 쉰 뒤 이 안에 또 막히면 같은 막힘으로 본다
    static constexpr int JAM_SAME_MAX = 5;              // 같은 막힘도 이 횟수를 넘어 계속 풀리지 않으면 끝낸다 (약 1분)
    static constexpr double JAM_WINDOW_S = 60.0;        // 이 시간 안에
    static constexpr int JAM_LIMIT = 3;                 // 이 횟수만큼 따로 막히면 끝낸다

    Settings settings_;
    std::optional<Motion> motion_;
    std::unique_ptr<SerialPort> port_;
    std::unique_ptr<ArmServos> servos_;     // port_보다 먼저 사라지며 토크를 끈다
    std::string target_person_;
    std::deque<double> jam_times_;
    double rest_s_ = 0;                     // 마지막으로 쉰 시간 (초)
    std::optional<Expression> resume_;      // 막힌 뒤 쉬고 나서 따를 시선 (막히기 전 것이나 쉬는 동안 온 마지막 것)
    int same_streak_ = 0;                   // 이어서 막혀 쉰 연속 횟수
    double log_every_ = 1, last_log_ = 0, last_tick_ = 0, cooldown_until_ = 0;
    bool was_moving_ = false;
    rclcpp::Subscription<Expression>::SharedPtr expression_sub_;
    rclcpp::Subscription<PersonArray>::SharedPtr people_sub_;
    rclcpp::Subscription<JointState>::SharedPtr neck_sub_;
    rclcpp::Publisher<JointState>::SharedPtr joint_pub_;
    rclcpp::TimerBase::SharedPtr timer_;
};

int main(int argc, char** argv) {
    // rclcpp는 SIGHUP을 처리하지 않으므로 신호를 직접 받는다. SSH가 끊겨도 토크를 끄고 끝낸다
    rclcpp::init(argc, argv, rclcpp::InitOptions(), rclcpp::SignalHandlerOptions::None);
    catch_stop_signals();
    int code = 0;
    try {
        auto node = std::make_shared<ServoNode>();
        rclcpp::executors::SingleThreadedExecutor executor;
        executor.add_node(node);
        while (!g_stop) executor.spin_once(std::chrono::milliseconds(100));
    } catch (const Stopped&) {
    } catch (const std::exception& e) {
        RCLCPP_FATAL(rclcpp::get_logger("servo_node"), "%s", e.what());
        code = 1;
    }
    rclcpp::shutdown();
    return code;
}
