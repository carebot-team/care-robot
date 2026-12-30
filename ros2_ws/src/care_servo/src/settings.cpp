#include "settings.hpp"

#include <cmath>
#include <cstdlib>
#include <fstream>

namespace {
std::string trim(const std::string& s) {
    const auto a = s.find_first_not_of(" \t\r"), b = s.find_last_not_of(" \t\r");
    return a == std::string::npos ? "" : s.substr(a, b - a + 1);
}

// 이 두 파일에 쓰는 YAML만 읽는다: "이름: 값", "이름:" 아래 들여쓴 줄, "이름: {a: 1, b: 2}", # 설명.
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
    // section 아래 남은 값을 모두 꺼낸다
    std::map<std::string, std::string> take(const std::string& section) {
        std::map<std::string, std::string> out;
        for (auto it = values_.begin(); it != values_.end();)
            if (it->first.rfind(section + ".", 0) == 0) {
                out[it->first.substr(section.size() + 1)] = it->second;
                it = values_.erase(it);
            } else {
                ++it;
            }
        return out;
    }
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
    if (!gesture.empty() && !(gesture == "none" && emotion_when_none)) return gesture;
    const auto it = emotions.find(face);
    return it == emotions.end() ? "none" : it->second;
}

Settings load_settings(const std::string& folder) {
    Settings s;
    File wiring(folder + "/servo.yaml"), tuning(folder + "/tuning.yaml");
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
    s.emotions = tuning.take("emotions");
    for (auto& [face, gesture] : s.emotions)
        if (gesture != "none" && !GESTURES.count(gesture))
            throw ServoError(fmt("emotions의 %s: 모르는 몸짓 '%s'입니다 (none, nod, shake, wave, flap, droop)", face.c_str(), gesture.c_str()));
    const std::string flag = tuning.text("emotion_when_none");
    if (flag != "true" && flag != "false") throw ServoError("emotion_when_none은 true나 false여야 합니다");
    s.emotion_when_none = flag == "true";
    wiring.finish();
    tuning.finish();
    return s;
}
