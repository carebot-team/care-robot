// 감정마다 실제 모터가 어떻게 움직이는지 본다. ROS 없이 돈다. 설정과 움직임은 servo_node와 같은 것을 쓴다.
#include "settings.hpp"

#include <algorithm>
#include <cmath>
#include <iostream>

static const char* USAGE = R"(감정별 모터 시험 (실제 서보가 바로 움직입니다)

  emotion_test list                    감정과 동작 보기 (움직이지 않음)
  emotion_test happy                   감정 하나. 여러 개도 됨: emotion_test happy sad
  emotion_test all                     동작이 있는 감정을 차례로 모두
  emotion_test fear                    동작 이름으로도 됨: fear, nod, shake, wave, flap, droop

  --port 이름       포트 (없으면 config/servo.yaml의 port)
  --config 폴더     servo.yaml, tuning.yaml, motions.yaml이 있는 폴더
  --here            지금 자세를 모든 관절의 0°로 본다 (servo.yaml의 zero를 아직 안 적었을 때)
  --joint 이름 --id 번호   서보 하나를 그 관절로 삼아 시험한다. 예: --joint right_arm_roll --id 1 --here

연결되지 않은 서보는 빼고 움직입니다. 동작마다 토크, 빠르기, 각도, 횟수는 config/motions.yaml에서 바꾸고 다시 실행하면 됩니다.
종료 코드: 0 정상, 1 문제나 막힘으로 멈춤, 2 잘못된 인수, 130 사용자가 멈춤
)";

static constexpr double TICK = 1.0 / 30;

struct Options {
    std::vector<std::string> names;
    std::string port, config = default_config_folder();
    bool here = false;
    int joint = -1, id = 1;
};

struct UsageError : std::runtime_error { using std::runtime_error::runtime_error; };

static Options parse(const std::vector<std::string>& v) {
    Options o;
    bool has_id = false;
    for (size_t i = 0; i < v.size(); ++i) {
        const std::string& k = v[i];
        if (k == "--here") { o.here = true; continue; }
        if (k.rfind("--", 0) != 0) { o.names.push_back(k); continue; }
        if (i + 1 >= v.size()) throw UsageError(k + " 뒤에 값이 필요합니다");
        const std::string& x = v[++i];
        if (k == "--port") o.port = x;
        else if (k == "--config") o.config = x;
        else if (k == "--joint") {
            if ((o.joint = find_joint(x)) < 0) throw UsageError("모르는 관절입니다: " + x);
        } else if (k == "--id") {
            char* end = nullptr;
            const long id = std::strtol(x.c_str(), &end, 10);
            if (*end || id < 1 || id > 253) throw UsageError("ID는 1~253입니다: " + x);
            o.id = int(id);
            has_id = true;
        } else throw UsageError("모르는 옵션입니다: " + k);
    }
    if (o.names.empty()) throw UsageError("감정 이름을 적으세요");
    if (has_id && o.joint < 0) throw UsageError("--id는 --joint와 함께 씁니다");
    return o;
}

static std::vector<std::pair<std::string, std::string>> choose(const Settings& s, const std::vector<std::string>& names) {
    std::vector<std::pair<std::string, std::string>> out;
    for (auto& name : names) {
        if (name == "all") {
            for (auto& [face, emotion] : s.emotions)
                if (emotion.motion != "none") out.emplace_back(face, emotion.motion);
        } else if (auto it = s.emotions.find(name); it != s.emotions.end()) {
            out.emplace_back(name, it->second.motion);
        } else if (s.gestures.count(name)) {
            out.emplace_back(name, name);
        } else {
            throw UsageError("모르는 감정이나 동작입니다: " + name);
        }
    }
    return out;
}

static int run(const Options& o) {
    Settings s = load_settings(o.config);
    if (o.names[0] == "list") {
        std::cout << "감정 -> 동작\n";
        for (auto& [face, emotion] : s.emotions) std::cout << fmt("  %-14s %s\n", face.c_str(), emotion.motion.c_str());
        std::cout << "동작\n";
        for (auto& [name, g] : s.gestures) std::cout << fmt("  %-14s 토크 %g%%, %.1f초%s\n", name.c_str(), g.torque, g.length(), g.hold ? ", 자세 유지" : "");
        return 0;
    }
    const auto plan = choose(s, o.names);
    if (o.joint >= 0)
        for (int joint = 0; joint < JOINT_COUNT; ++joint) s.joints[joint].id = joint == o.joint ? o.id : 0;

    SerialPort port(o.port.empty() ? s.port : o.port);
    Bus bus(port, std::cout);
    for (int joint = 0; joint < JOINT_COUNT; ++joint) {
        JointSetting& j = s.joints[joint];
        if (j.id == 0) continue;
        check_stop();
        if (!bus.ping(j.id)) {
            std::cout << fmt("서보 %d(%s)는 응답이 없어 빼고 합니다\n", j.id, JOINTS[joint].name);
            j.id = 0;
        } else if (o.here) {
            j.zero_deg = std::clamp(signed_mag(bus.read16(j.id, A_PRESENT), 15) * STEP, 0.0, 4095 * STEP);
        }
    }
    const Configs configs = make_configs(s.joints);
    const TorqueShare share = make_share(configs, s.torque);
    Motion motion(s.speeds(), s.gestures, [&](const Pose& speeds, double torque) { return share.playback_rate(speeds, torque); });
    ArmServos servos(port, std::cout, configs, share, s.torque.hold);
    motion.start(servos.positions());

    double last = now_s();
    std::map<int, double> low, high, fastest, amp;
    std::map<int, std::pair<double, double>> mark;      // 0.1초마다 속도를 잰다
    int ticks = 0;
    double busy = 0, worst = 0;                         // 서보 통신에 걸린 시간 (초)
    auto tick = [&] {
        const double now = now_s();
        const auto [pose, velocity] = motion.step(now, now - last);
        last = now;
        const Partial actual = servos.write(pose, velocity, motion.torque(), motion.resting());
        motion.sync(actual, LEAD_MAX);
        for (auto& [joint, angle] : actual) {
            low[joint] = std::min(low.count(joint) ? low[joint] : angle, angle);
            high[joint] = std::max(high.count(joint) ? high[joint] : angle, angle);
            amp[joint] = std::max(amp[joint], servos.amps().at(joint));
            if (!mark.count(joint)) mark[joint] = {now, angle};
            if (const double span = now - mark[joint].first; span >= 0.1) {
                fastest[joint] = std::max(fastest[joint], std::fabs(angle - mark[joint].second) / span);
                mark[joint] = {now, angle};
            }
        }
        const double took = now_s() - now;
        ++ticks, busy += took, worst = std::max(worst, took);
        sleep_s(TICK - took);
    };
    std::cout << "0° 자세로 천천히 갑니다" << std::endl;
    while (motion.starting()) tick();

    for (auto& [name, gesture] : plan) {
        if (gesture == "none") {
            std::cout << name << ": 정해진 동작이 없습니다" << std::endl;
            continue;
        }
        const double seconds = motion.gestures().at(gesture).length();
        std::cout << fmt("%s -> %s (토크 %g%%, %.1f초)", name.c_str(), gesture.c_str(), motion.gestures().at(gesture).torque, seconds) << std::endl;
        low.clear(), high.clear(), fastest.clear(), amp.clear(), mark.clear();
        motion.set_gesture(gesture, now_s());
        for (const double end = now_s() + seconds + 1; now_s() < end;) tick();
        for (auto& [joint, _] : configs)
            if (high[joint] - low[joint] > 2)
                std::cout << fmt("   %-22s %+.0f~%+.0f°, 최고 %.0f도/초, 서보 내부 전류 최대 %.2fA\n", JOINTS[joint].name,
                                 low[joint], high[joint], fastest[joint], amp[joint]);
        motion.set_gesture("none", now_s());            // droop처럼 유지하는 자세에서 돌아온다
        for (const double end = now_s() + 1.5; now_s() < end;) tick();
    }
    std::cout << fmt("서보 통신: 한 번에 평균 %.1fms, 최대 %.1fms (%.1fms보다 짧아야 초당 30번을 지킵니다)\n",
                     busy / ticks * 1000, worst * 1000, TICK * 1000);
    return 0;
}

int main(int argc, char** argv) {
    catch_stop_signals();
    const std::vector<std::string> args(argv + 1, argv + argc);
    for (auto& a : args)
        if (a == "-h" || a == "--help") return std::cout << USAGE, 0;
    try {
        return run(parse(args));
    } catch (const UsageError& e) {
        std::cout << e.what() << "\n\n" << USAGE;
        return 2;
    } catch (const Stopped& e) {
        std::cout << e.what() << std::endl;
        return 130;
    } catch (const std::exception& e) {
        std::cout << "멈춤: " << e.what() << std::endl;
        return 1;
    }
}
