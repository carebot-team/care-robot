// 목·팔 서보 노드 (실제 STS3215). /robot/expression의 몸짓·시선을 받아 서보를 움직이고 /joint_states로 알린다.
//
// 토픽과 움직임은 care_hardware의 servo_node(Python, 가짜 서보)와 같다. 둘 중 하나만 켠다.
// 막힘, 통신 끊김, 과열, 전압 이상이면 토크를 끄고 종료 코드 1로 끝난다. 스스로 다시 시작하지 않는다.
#include "arm_servos.hpp"

#include <algorithm>
#include <cmath>
#include <csignal>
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
        const auto speeds = declare_parameter("max_speeds_deg", std::vector<double>{70, 70, 105, 105, 105, 105});
        log_every_ = declare_parameter("log_every_s", 1.0);
        const auto port = declare_parameter("port", "/dev/mobi_servo");
        using Ints = std::vector<int64_t>;
        using Doubles = std::vector<double>;
        const auto ids = declare_parameter("servo_ids", Ints{1, 2, 3, 4, 5, 6});
        const auto zero = declare_parameter("servo_zero_deg", Doubles(6, -1.0));
        const auto signs = declare_parameter("servo_signs", Ints(6, 1));
        const auto limits = declare_parameter("torque_limits", Doubles{40, 40, 60, 60, 60, 60});
        TorqueShare::Settings torque;
        torque.hold = declare_parameter("hold_limit", torque.hold);
        torque.line = declare_parameter("line_limit", torque.line);
        torque.speed_per_percent = declare_parameter("speed_per_percent", torque.speed_per_percent);
        const auto lines = declare_parameter("servo_lines", std::vector<std::string>{"H5", "H5", "H5", "H5", "H3", "H3"});

        if (!(rate > 0)) throw ServoError(fmt("rate_hz는 0보다 커야 합니다 (받은 값 %g)", rate));
        if (speeds.size() != JOINT_COUNT)
            throw ServoError(fmt("max_speeds_deg는 %d개여야 합니다 (받은 개수 %zu)", int(JOINT_COUNT), speeds.size()));
        Pose max_speed{};
        for (int joint = 0; joint < JOINT_COUNT; ++joint) {
            if (!(speeds[joint] > 0 && speeds[joint] <= SPEED_MAX))
                throw ServoError(fmt("%s: max_speeds_deg는 0보다 크고 %g 이하여야 합니다 (받은 값 %g)",
                                     JOINTS[joint].name, SPEED_MAX, speeds[joint]));
            max_speed[joint] = speeds[joint];
        }
        const Configs configs = make_configs(ids, zero, signs, limits, lines);
        const TorqueShare share = make_share(configs, torque);
        refuse_second_node();

        motion_.emplace(max_speed, [&](const Pose& speeds) { return share.playback_rate(speeds); });
        for (auto& [name, gesture] : motion_->gestures())
            if (const double was = GESTURES.at(name).length(); gesture.length() > was + 0.01)
                RCLCPP_INFO(get_logger(), "몸짓 %s: 토크·속도 한도 때문에 %.1f초 -> %.1f초로 천천히 합니다", name.c_str(), was, gesture.length());
        port_ = std::make_unique<SerialPort>(port);
        servos_ = std::make_unique<ArmServos>(*port_, std::cerr, configs, share, torque.hold);
        for (auto& [joint, angle] : servos_->positions()) motion_->current[joint] = angle;  // 지금 자세에서 출발한다

        // care_emotion이 transient_local로 보내므로 늦게 켜져도 마지막 명령을 받는다
        expression_sub_ = create_subscription<Expression>(
            "/robot/expression", rclcpp::QoS(1).transient_local(), [this](const Expression& m) { on_expression(m); });
        people_sub_ = create_subscription<PersonArray>(
            "/perception/people", 10, [this](const PersonArray& m) { on_people(m); });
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

    void on_expression(const Expression& msg) {
        const double now = now_s();
        std::string gaze = msg.gaze.empty() ? std::string(Expression::GAZE_HOLD) : msg.gaze;
        if (motion_->set_gaze(gaze, now)) {
            target_person_ = msg.target_person_id;      // 시선을 받아들였을 때만 대상도 바꾼다
        } else {
            RCLCPP_WARN(get_logger(), "모르는 시선 '%s'는 무시합니다 (follow, search, hold)", gaze.c_str());
            gaze = "(무시, " + motion_->gaze_mode() + " 유지)";
        }
        std::string gesture = msg.gesture.empty() ? "none" : msg.gesture;
        if (!motion_->set_gesture(gesture, now)) {
            RCLCPP_WARN(get_logger(), "모르는 몸짓 '%s'는 무시합니다 (none, nod, shake, wave, flap, droop)", gesture.c_str());
            gesture = "(무시)";
        }
        RCLCPP_INFO(get_logger(), "표현 받음: 표정 %s, 몸짓 %s, 시선 %s", msg.face.c_str(), gesture.c_str(), gaze.c_str());
    }

    void on_people(const PersonArray& msg) {
        std::vector<std::pair<std::string, Point>> people;
        for (auto& p : msg.people) people.push_back({p.person_id, {p.position.x, p.position.y, p.position.z}});
        if (auto position = pick_person(people, target_person_, msg.header.frame_id))
            motion_->see(look_error(*position, msg.header.frame_id));
    }

    void tick() {
        const double now = now_s(), dt = now - last_tick_;
        last_tick_ = now;
        auto [pose, velocity] = motion_->step(now, dt);
        const Partial& actual = servos_->write(pose, velocity);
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

    std::optional<Motion> motion_;
    std::unique_ptr<SerialPort> port_;
    std::unique_ptr<ArmServos> servos_;     // port_보다 먼저 사라지며 토크를 끈다
    std::string target_person_;
    double log_every_ = 1, last_log_ = 0, last_tick_ = 0;
    bool was_moving_ = false;
    rclcpp::Subscription<Expression>::SharedPtr expression_sub_;
    rclcpp::Subscription<PersonArray>::SharedPtr people_sub_;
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
