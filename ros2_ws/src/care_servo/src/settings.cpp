#include "settings.hpp"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <sstream>

namespace {
constexpr double RETURN_SPEED = 60;    // 동작이 끝나고 0°로 돌아오는 속도 (도/초)

std::string trim(const std::string& s) {
    const auto a = s.find_first_not_of(" \t\r"), b = s.find_last_not_of(" \t\r");
    return a == std::string::npos ? "" : s.substr(a, b - a + 1);
}

// 설정 파일에 쓰는 YAML만 읽는다: "이름: 값", "이름:" 아래 들여쓴 줄, "이름: {a: 1, b: 2}", # 설명.
// "joints.neck_pan.speed" -> "70"처럼 한 줄로 편다.
class File {
public:
    explicit File(const std::string& path) : path_(path) {
        std::ifstream in(path);
        if (!in) throw ServoError("설정 파일을 열 수 없습니다: " + path);
        std::string line, section;
        for (int n = 1; std::getline(in, line); ++n) {
            line = line.substr(0, line.find('#'));
            const bool indented = !line.empty() && (line[0] == ' ' || line[0] == '\t');
            line = trim(line);
            if (line.empty()) continue;
            auto [key, value] = split(line, n);
            if (!indented) section.clear();
            else if (section.empty()) fail(n, "들여쓰기가 잘못되었습니다");
            if (value.empty()) {
                if (indented) fail(n, key + "의 값이 없습니다");
                section = key + ".";
            } else if (value.front() == '{') {
                if (value.back() != '}') fail(n, "}가 없습니다");
                std::string rest = value.substr(1, value.size() - 2);
                while (!trim(rest).empty()) {
                    const auto comma = rest.find(',');
                    auto [k, v] = split(trim(rest.substr(0, comma)), n);
                    put(section + key + "." + k, v, n);
                    rest = comma == std::string::npos ? "" : rest.substr(comma + 1);
                }
            } else {
                put(section + key, value, n);
            }
        }
    }

    std::string text(const std::string& key) {
        const auto it = values_.find(key);
        if (it == values_.end()) throw ServoError(path_ + ": " + key + " 값이 없습니다");
        const std::string v = it->second;
        values_.erase(it);
        return v;
    }
    double number(const std::string& key) {
        const std::string v = text(key);
        char* end = nullptr;
        const double x = std::strtod(v.c_str(), &end);
        if (*end || !std::isfinite(x)) throw ServoError(path_ + ": " + key + "가 숫자가 아닙니다 (" + v + ")");
        return x;
    }
    int integer(const std::string& key) {
        const double x = number(key);
        if (x != std::floor(x) || std::fabs(x) > 1e6) throw ServoError(path_ + ": " + key + "는 정수여야 합니다");
        return int(x);
    }
    double number(const std::string& key, double low, double high) {
        const double x = number(key);
        if (x < low || x > high) throw ServoError(path_ + ": " + key + fmt("는 %g~%g이어야 합니다 (받은 값 %g)", low, high, x));
        return x;
    }
    bool flag(const std::string& key) {
        const std::string v = text(key);
        if (v != "true" && v != "false") throw ServoError(path_ + ": " + key + "는 true나 false여야 합니다");
        return v == "true";
    }
    // prefix 바로 아래에 있는 이름들. "a.b.c"에서 prefix가 "a."이면 "b"
    std::vector<std::string> names(const std::string& prefix) const {
        std::vector<std::string> out;
        for (auto& [key, _] : values_) {
            if (key.rfind(prefix, 0) != 0) continue;
            const std::string name = key.substr(prefix.size(), key.find('.', prefix.size()) - prefix.size());
            if (std::find(out.begin(), out.end(), name) == out.end()) out.push_back(name);
        }
        return out;
    }
    const std::string& path() const { return path_; }
    // 읽지 않은 값이 남았으면 이름을 잘못 적은 것이다
    void finish() const {
        if (!values_.empty()) throw ServoError(path_ + ": 모르는 이름입니다: " + values_.begin()->first);
    }

private:
    [[noreturn]] void fail(int n, const std::string& why) const { throw ServoError(fmt("%s %d번째 줄: %s", path_.c_str(), n, why.c_str())); }
    std::pair<std::string, std::string> split(const std::string& s, int n) const {
        const auto colon = s.find(':');
        if (colon == std::string::npos || colon == 0) fail(n, "\"이름: 값\"이 아닙니다 (" + s + ")");
        return {trim(s.substr(0, colon)), trim(s.substr(colon + 1))};
    }
    void put(const std::string& key, const std::string& value, int n) {
        if (value.empty()) fail(n, key + "의 값이 없습니다");
        if (!values_.emplace(key, value).second) fail(n, key + "를 두 번 적었습니다");
    }

    std::string path_;
    std::map<std::string, std::string> values_;
};

std::string short_name(int joint) {
    const std::string name = JOINTS[joint].name;
    return name.substr(0, name.rfind("_joint"));
}

std::vector<int> joints_of(const std::string& name) {
    if (name == "arms_pitch") return {L_ARM_PITCH, R_ARM_PITCH};
    if (name == "arms_roll") return {L_ARM_ROLL, R_ARM_ROLL};
    const int joint = find_joint(name);
    return joint < 0 ? std::vector<int>{} : std::vector<int>{joint};
}

// 동작 하나를 읽어 0초부터의 자세 목록으로 편다
Gesture read_motion(File& file, const std::string& name) {
    const std::string tune = name + ".tune.";
    Gesture g;
    g.torque = file.number(tune + "torque", 15, LIMIT_MAX);
    const double faster = file.number(tune + "speed", 10, 300) / 100, size = file.number(tune + "size", 5, 200) / 100;
    const double repeat = file.number(tune + "repeat", 1, 50);
    if (repeat != std::floor(repeat)) throw ServoError(file.path() + ": " + tune + "repeat는 정수여야 합니다");
    g.hold = file.flag(tune + "hold");

    std::vector<std::pair<double, Partial>> parts[3];       // start, loop, end. (걸리는 시간, 각도)
    Partial pose;                                           // 이 동작이 쓰는 관절. 0°에서 시작한다
    const char* kinds[] = {"start", "loop", "end"};
    for (int kind = 0; kind < 3; ++kind)
        for (int n = 1; n <= 9; ++n) {
            const std::string step = name + "." + kinds[kind] + std::to_string(n);
            const auto keys = file.names(step + ".");
            if (keys.empty()) break;                        // 번호를 건너뛰면 남은 줄은 finish()가 잡는다
            auto& [seconds, angles] = parts[kind].emplace_back();
            seconds = file.number(step + ".time", 0.05, 10) / faster;
            for (auto& key : keys) {
                if (key == "time") continue;
                const auto joints = joints_of(key);
                if (joints.empty()) throw ServoError(file.path() + ": 모르는 관절입니다: " + step + "." + key);
                const double angle = file.number(step + "." + key) * size;
                for (int joint : joints) {
                    if (angle < JOINTS[joint].low || angle > JOINTS[joint].high)
                        throw ServoError(fmt("%s: %s.%s: %+g°는 관절 범위(%+g~%+g°) 밖입니다", file.path().c_str(), step.c_str(), key.c_str(),
                                             angle, JOINTS[joint].low, JOINTS[joint].high));
                    if (!angles.emplace(joint, angle).second) throw ServoError(file.path() + ": " + step + ": 같은 관절을 두 번 적었습니다: " + key);
                    pose[joint] = 0;
                }
            }
        }
    if (pose.empty()) throw ServoError(file.path() + ": " + name + "에 움직이는 줄이 없습니다. start1, loop1, end1처럼 1번부터 적으세요");

    double now = 0;
    g.frames.emplace_back(now, pose);
    for (int kind = 0; kind < 3; ++kind)
        for (int k = 0; k < (kind == 1 ? int(repeat) : 1); ++k)
            for (auto& [seconds, angles] : parts[kind]) {
                for (auto& [joint, angle] : angles) pose[joint] = angle;
                g.frames.emplace_back(now += seconds, pose);
            }
    double far = 0;
    for (auto& [joint, angle] : pose) far = std::max(far, std::fabs(angle)), pose[joint] = 0;
    if (!g.hold && far > 0) g.frames.emplace_back(now + std::max(0.3, far / RETURN_SPEED), pose);
    return g;
}
}  // namespace

int find_joint(const std::string& name) {
    for (int joint = 0; joint < JOINT_COUNT; ++joint)
        if (short_name(joint) == name) return joint;
    return -1;
}

std::string default_config_folder() { return CARE_SERVO_CONFIG; }

Pose Settings::speeds() const {
    Pose p{};
    for (int joint = 0; joint < JOINT_COUNT; ++joint) p[joint] = joints[joint].speed;
    return p;
}

std::string Settings::gesture_for(const std::string& face, const std::string& gesture) const {
    const auto it = emotions.find(face);
    if (it == emotions.end()) return gesture.empty() ? "none" : gesture;
    const auto& [motion, instead_of] = it->second;
    const bool swap = gesture.empty() || std::find(instead_of.begin(), instead_of.end(), gesture) != instead_of.end();
    return swap ? motion : gesture;
}

Settings load_settings(const std::string& folder) {
    Settings s;
    File wiring(folder + "/servo.yaml"), tuning(folder + "/tuning.yaml"), motions(folder + "/motions.yaml");
    s.port = wiring.text("port");
    for (int joint = 0; joint < JOINT_COUNT; ++joint) {
        const std::string key = "joints." + short_name(joint) + ".";
        JointSetting& j = s.joints[joint];
        j.id = wiring.integer(key + "id");
        j.zero_deg = wiring.number(key + "zero");
        j.sign = wiring.integer(key + "sign");
        j.line = wiring.text(key + "line");
        j.speed = tuning.number(key + "speed");
        j.torque = tuning.number(key + "torque");
        if (!(j.speed > 0 && j.speed <= SPEED_MAX))
            throw ServoError(fmt("%s: speed는 0보다 크고 %g 이하여야 합니다 (받은 값 %g)", short_name(joint).c_str(), SPEED_MAX, j.speed));
    }
    s.torque.hold = tuning.number("hold_limit");
    s.torque.line = tuning.number("line_limit");
    s.torque.total = tuning.number("total_limit");
    s.torque.speed_per_percent = tuning.number("speed_per_percent");
    for (auto& name : motions.names("")) {
        if (name == "none") throw ServoError(motions.path() + ": none은 움직이지 않는다는 뜻이라 동작 이름으로 쓸 수 없습니다");
        s.gestures[name] = read_motion(motions, name);
    }
    auto known = [&](const std::string& face, const std::string& name) {
        if (name != "none" && !s.gestures.count(name))
            throw ServoError(fmt("emotions의 %s: motions.yaml에 없는 동작 '%s'입니다", face.c_str(), name.c_str()));
    };
    for (auto& face : tuning.names("emotions.")) {
        Emotion& e = s.emotions[face];
        known(face, e.motion = tuning.text("emotions." + face + ".motion"));
        std::istringstream words(tuning.text("emotions." + face + ".instead_of"));
        for (std::string word; words >> word;) known(face, word), e.instead_of.push_back(word);
    }
    wiring.finish();
    tuning.finish();
    motions.finish();
    return s;
}
