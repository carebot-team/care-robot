#include "commands.hpp"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <memory>
#include <set>

static const char* USAGE = R"(STS3215 서보 시험: 토크 제한 + 막힘 감지(0.3초)

  servo_test 포트 scan [--max-id 20]             연결된 서보 찾기
  servo_test 포트 status                         상태 읽기 (움직이지 않음)
  servo_test 포트 save-limit 15                  전원 켤 때 적용될 토크 제한 저장
  servo_test 포트 set-id 2 --id 1                ID 바꾸기 (서보를 하나만 연결)
  servo_test 포트 move 20 [--speed 20] [--repeat 1]   지금 위치에서 +20도 갔다가 돌아오기
  servo_test 포트 stall [--sec 4] [--deg 15]     막고 전류 재기 (최대 5초)
  servo_test 포트 watch [--sec 0]                움직이지 않고 값만 보기 (0이면 Ctrl+C까지)

포트: /dev/ttyACM0 같은 이름.
공통: --id 1 2 3 (기본 1)   move·stall: --limit 15   move·stall·watch: --csv 파일이름
)";

struct UsageError : std::runtime_error { using std::runtime_error::runtime_error; };

struct Args {
    std::string port, cmd, csv;
    std::vector<int> id{1};
    int max_id = 20, repeat = 1;
    double limit = LIMIT_DEFAULT, speed = 20, sec = 0, deg = 15;
    double value = 0;       // move 각도, save-limit 퍼센트, set-id 새 ID
};

static double to_num(const std::string& s) {
    char* end = nullptr;
    const double v = std::strtod(s.c_str(), &end);
    if (s.empty() || *end || !std::isfinite(v)) throw UsageError("숫자가 아닙니다: " + s);
    return v;
}

static int to_int(const std::string& s, int lo, int hi) {
    const double v = to_num(s);
    if (v != std::floor(v) || v < lo || v > hi) throw UsageError(fmt("%d~%d 사이 정수여야 합니다: %s", lo, hi, s.c_str()));
    return int(v);
}

static Args parse(const std::vector<std::string>& v) {
    static const std::map<std::string, std::set<std::string>> allowed = {
        {"scan", {"--max-id"}},
        {"status", {"--id"}},
        {"save-limit", {"--id"}},
        {"set-id", {"--id"}},
        {"move", {"--id", "--limit", "--csv", "--speed", "--repeat"}},
        {"stall", {"--id", "--limit", "--csv", "--sec", "--deg"}},
        {"watch", {"--id", "--csv", "--sec"}},
    };
    if (v.size() < 2) throw UsageError("포트와 명령을 적으세요");
    Args a;
    a.port = v[0];
    a.cmd = v[1];
    auto ok = allowed.find(a.cmd);
    if (ok == allowed.end()) throw UsageError("모르는 명령입니다: " + a.cmd);
    if (a.cmd == "stall") a.sec = STALL_DEFAULT_S;
    const bool wants_value = a.cmd == "move" || a.cmd == "save-limit" || a.cmd == "set-id";
    bool has_value = false;
    for (size_t i = 2; i < v.size(); ++i) {
        const std::string& k = v[i];
        if (k.rfind("--", 0) != 0) {
            if (!wants_value || has_value) throw UsageError("알 수 없는 값입니다: " + k);
            a.value = a.cmd == "set-id" ? to_int(k, -100000, 100000) : to_num(k);
            has_value = true;
            continue;
        }
        if (!ok->second.count(k)) throw UsageError(a.cmd + "에는 " + k + "를 쓸 수 없습니다");
        if (i + 1 >= v.size() || v[i + 1].rfind("--", 0) == 0) throw UsageError(k + " 뒤에 값이 필요합니다");
        if (k == "--id") {
            a.id.clear();
            while (i + 1 < v.size() && v[i + 1].rfind("--", 0) != 0) a.id.push_back(to_int(v[++i], 0, 253));
            continue;
        }
        const std::string& x = v[++i];
        if (k == "--csv") a.csv = x;
        else if (k == "--max-id") a.max_id = to_int(x, 0, 253);
        else if (k == "--repeat") a.repeat = to_int(x, 1, 1000);
        else if (k == "--limit") a.limit = to_num(x);
        else if (k == "--speed") a.speed = to_num(x);
        else if (k == "--sec") a.sec = to_num(x);
        else if (k == "--deg") a.deg = to_num(x);
    }
    if (wants_value && !has_value) throw UsageError(a.cmd + " 뒤에 숫자가 필요합니다");
    if (std::set<int>(a.id.begin(), a.id.end()).size() != a.id.size()) throw UsageError("같은 ID를 두 번 적었습니다");
    return a;
}

static std::string join(const std::vector<int>& ids) {
    std::string s;
    for (int i : ids) s += (s.empty() ? "" : ", ") + std::to_string(i);
    return "[" + s + "]";
}

// ---------- 명령 ----------
static std::vector<int> ping_range(Bus& bus, int from, int to) {
    std::vector<int> found;
    for (int i = from; i <= to; ++i) {
        check_stop();
        if (bus.ping(i)) found.push_back(i);
    }
    return found;
}

static std::vector<int> cmd_scan(Bus& bus, int max_id) {
    auto found = ping_range(bus, 0, max_id);
    if (found.empty()) {
        bus.out << fmt("ID 0~%d에 응답이 없습니다. 나머지 ID와 통신 속도를 확인합니다 (약 15초)", max_id) << std::endl;
        found = ping_range(bus, max_id + 1, 253);
    }
    if (!found.empty()) {
        bus.out << "찾은 서보 ID: " << join(found) << std::endl;
        return found;
    }
    size_t heard = 0;
    struct Restore {
        Transport& p;
        ~Restore() { try { p.set_baud(DEFAULT_BAUD); } catch (...) {} }
    } restore{bus.port};
    for (int baud : {500000, 250000, 128000, 115200, 76800, 57600, 38400}) {
        bus.port.set_baud(baud);
        for (int i = 0; i <= 10; ++i) {
            check_stop();
            bus.send(i, 1);
            const Bytes g = bus.port.read(6);
            heard += g.size();
            if (g.size() == 6 && g[0] == 0xFF && g[1] == 0xFF && g[2] == i && uint8_t(~(g[2] + g[3] + g[4])) == g[5]) {
                bus.out << fmt("ID %d 서보가 통신 속도 %d로 설정되어 있습니다. 이 프로그램은 %d만 씁니다", i, baud, DEFAULT_BAUD)
                        << std::endl;
                return {};
            }
        }
    }
    bus.out << "찾은 서보 없음. USB와 보드는 연결됐지만 서보가 대답하지 않습니다\n";
    if (heard) bus.out << fmt("  알 수 없는 신호 %zu바이트를 받았습니다. 같은 ID가 둘인지, 선이 헐거운지 보세요\n", heard);
    bus.out << "  1) 12V가 켜져 있나요? (USB만으로는 서보가 켜지지 않습니다)\n"
               "  2) 점퍼 캡이 두 개 모두 B에 있나요?\n"
               "  3) 3핀 선이 보드의 H3/H5와 서보 양쪽에 끝까지 꽂혔나요?" << std::endl;
    return {};
}

static int cmd_status(Bus& bus, const Args& a) {
    for (int id : a.id) {
        const State s = read_state(bus, id);
        std::string err = "정상";
        if (s.err) {
            const std::string names = error_names(s.err);
            err = "오류(" + names + ")";
        }
        const Bytes m = bus.read(id, A_MODE, 4);            // 33~36
        const Bytes b = bus.read(id, A_MIN, 4);
        const Bytes c = bus.read(id, A_TORQUE_ON, 8);       // 40~47
        const int curr = bus.read16(id, A_PROT_CURR), mn = le16(b, 0), mx = le16(b, 2);
        bus.out << fmt("서보 %d: %.1f도  %.1fV  %dC  내부 전류 %.2fA  상태 %s\n", id, s.deg, s.volt, s.temp, s.amp, err.c_str())
                << fmt("   토크 제한: 지금(주소 48) %.1f%%, 전원 켤 때(주소 16) %.1f%%\n",
                       bus.read16(id, A_LIMIT) / 10.0, bus.read16(id, A_MAX_TORQUE) / 10.0)
                << fmt("   모드(33)=%d(%s)  토크스위치(40)=%d  각도제한(9~11)=%d~%d (%.0f~%.0f도)  "
                       "가속도(41)=%d 시간(44)=%d 속도(46)=%d\n",
                       m[0], m[0] == 0 ? "위치" : "비위치", c[0], mn, mx, mn * STEP, mx * STEP, c[1], le16(c, 4), le16(c, 6))
                << fmt("   내장 보호: 과부하 기준(36)=%d%%  지속시간(35)=%.2f초  보호후 토크(34)=%d%%  과전류(28)=%.2fA(%d)",
                       m[3], m[2] * 0.01, m[1], curr * AMP_PER_COUNT, curr) << std::endl;
    }
    return 0;
}

// 전원을 꺼도 남는 값을 쓴다. 무슨 일이 있어도 다시 잠근다.
static void eeprom(Bus& bus, int id, int addr, const Bytes& data, std::optional<int> new_id = {}) {
    bus.write(id, A_TORQUE_ON, {0});
    auto relock = [&] { bus.write(new_id && bus.ping(*new_id) ? *new_id : id, A_LOCK, {1}); };
    try {
        bus.write(id, A_LOCK, {0});
        if (!new_id) {
            bus.write(id, addr, data);
        } else {                    // ID를 바꾸면 답이 새 ID로 올 수 있어 답을 기다리지 않는다
            Bytes p{uint8_t(addr)};
            p.insert(p.end(), data.begin(), data.end());
            bus.send(id, 3, p);
            sleep_s(0.05);
        }
    } catch (...) {
        try { relock(); } catch (...) {}
        throw;
    }
    relock();
}

static int cmd_save_limit(Bus& bus, const Args& a) {
    if (!(a.value >= 1 && a.value <= SAVE_MAX)) throw ServoError(fmt("1~%g%%만 저장할 수 있습니다", SAVE_MAX));
    const int v = int(std::nearbyint(a.value * 10));
    for (int id : a.id) {
        eeprom(bus, id, A_MAX_TORQUE, {uint8_t(v & 0xFF), uint8_t(v >> 8)});
        if (bus.read16(id, A_MAX_TORQUE) != v) throw ServoError(fmt("서보 %d: 저장 확인에 실패했습니다", id));
        bus.out << fmt("서보 %d: 주소 16에 %g%% 저장. 전원을 껐다 켠 뒤 status로 주소 48도 %g%%인지 보세요", id, a.value, a.value)
                << std::endl;
    }
    return 0;
}

static int cmd_set_id(Bus& bus, const Args& a) {
    const int next = int(a.value);
    if (next < 1 || next > 250) throw ServoError("ID는 1~250으로 정하세요");
    if (a.id.size() != 1) throw ServoError("ID는 서보 하나씩만 바꿉니다");
    if (cmd_scan(bus, 253) != a.id) throw ServoError("ID를 바꿀 때는 그 서보 하나만 연결하세요");
    eeprom(bus, a.id[0], A_ID, {uint8_t(next)}, next);
    if (!bus.ping(next)) throw ServoError("새 ID로 응답이 없습니다. scan으로 확인하세요");
    bus.out << fmt("ID %d -> %d. 서보에 번호를 적어 두세요", a.id[0], next) << std::endl;
    return 0;
}

// 0~360도를 넘지 않는 방향을 고른다. 그대로 갈 수 있으면 deg, 아니면 -deg.
static double pick_direction(Bus& bus, const std::vector<int>& ids, double deg) {
    std::map<int, double> pos;
    for (int i : ids) pos[i] = signed_mag(bus.read16(i, A_PRESENT), 15) * STEP;
    for (double d : {deg, -deg}) {
        bool fits = true;
        for (auto& [_, p] : pos) fits = fits && p + d >= 1 && p + d <= 359;
        if (fits) return d;
    }
    std::string where;
    for (auto& [i, p] : pos) where += (where.empty() ? "" : ", ") + fmt("서보 %d: %.0f도", i, p);
    throw ServoError(fmt("%g도를 움직일 자리가 없습니다 (%s). 각도를 줄이거나 하나씩 움직이세요", std::fabs(deg), where.c_str()));
}

static int cmd_move(Bus& bus, const Args& a) {
    if (!(a.speed > 0 && a.speed <= SPEED_MAX)) throw ServoError(fmt("속도는 %.0f도/초까지만 됩니다", SPEED_MAX));
    const double total = a.limit * a.id.size();
    if (total > SUM_MAX)
        throw ServoError(fmt("토크 합 %g%%가 한 줄 한도 %g%%를 넘습니다. --limit을 낮추세요", total, SUM_MAX));
    const double deg = pick_direction(bus, a.id, a.value);
    if (deg != a.value)
        bus.out << fmt("%+g도로 가면 0~360도를 벗어나서 %+g도로 움직입니다", a.value, deg) << std::endl;

    TorqueGuard guard(bus, a.id);
    std::map<int, double> start, there;
    for (int id : a.id) {
        start[id] = prepare(bus, id, a.limit);
        there[id] = start[id] + deg;
    }
    for (int n = 1; n <= a.repeat; ++n) {
        for (bool going : {true, false}) {
            bus.out << fmt("[%d/%d] %s", n, a.repeat, going ? "가기" : "돌아오기") << std::endl;
            if (!move_to(bus, going ? there : start, a.speed)) continue;
            bus.out << "  자동으로 다시 시도하지 않습니다. 걸린 것을 치우고 다시 실행하세요" << std::endl;
            for (int k = 0; k < 50; ++k) {          // 1초 동안 낮은 힘으로 버틴 모습을 기록
                for (int id : a.id) read_state(bus, id);
                sleep_s(PERIOD);
            }
            return 2;
        }
    }
    return 0;
}

// 막힘 감지를 끄고 정한 시간만 막아서 전류를 잰다. 서보 하나만.
static int cmd_stall(Bus& bus, const Args& a) {
    if (a.id.size() != 1) throw ServoError("막힘 전류는 서보 하나씩만 잽니다");
    if (!(a.sec > 0 && a.sec <= STALL_MAX_S)) throw ServoError(fmt("막는 시간은 %.0f초까지만 됩니다", STALL_MAX_S));
    if (!(std::fabs(a.deg) >= 5)) throw ServoError("미는 각도는 5도 이상이어야 합니다");
    const int id = a.id[0];
    const double push = pick_direction(bus, a.id, a.deg);
    bus.out << fmt("%+g도 방향으로 밉니다", push) << std::endl;

    TorqueGuard guard(bus, a.id);
    const double deg = prepare(bus, id, a.limit);
    set_goal(bus, id, deg + push);
    std::vector<double> amps;
    const double end = now_s() + a.sec;
    do {
        const State s = read_state(bus, id);
        check_state(bus, id, s);
        if (std::fabs(s.deg - deg) > std::fabs(a.deg) * 0.6)
            throw ServoError("서보가 움직였습니다. 혼이 고정되지 않아 막힘 측정이 아닙니다");
        amps.push_back(s.amp);
        sleep_s(PERIOD / 2);
    } while (now_s() < end);
    double sum = 0, peak = 0;
    const size_t half = amps.size() / 2;
    for (size_t i = 0; i < amps.size(); ++i) {
        if (i >= half) sum += amps[i];
        peak = std::max(peak, amps[i]);
    }
    bus.out << fmt("토크 %g%%: 서보 내부 전류 평균 %.2fA, 최대 %.2fA\n", a.limit, sum / (amps.size() - half), peak)
            << "이 값은 모터 쪽 전류입니다. 전선에 흐르는 전류는 멀티미터 값으로 판단하세요" << std::endl;
    return 0;
}

// 토크와 목표는 건드리지 않고 읽기만 한다.
static int cmd_watch(Bus& bus, const Args& a) {
    bus.out << "Ctrl+C로 끝냅니다" << std::endl;
    const double begin = now_s();
    double shown = -1;
    while (a.sec <= 0 || now_s() < begin + a.sec) {
        const double now = now_s();
        std::string line;
        for (int id : a.id) {
            const State s = read_state(bus, id);
            line += (line.empty() ? "" : "  ") + fmt("[%d] %.1f도 %.2fA %.1fV %dC", id, s.deg, s.amp, s.volt, s.temp);
        }
        if (shown < 0 || now - shown > 0.5) {
            shown = now;
            bus.out << line << std::endl;
        }
        sleep_s(PERIOD / 2);
    }
    return 0;
}

static int dispatch(Bus& bus, const Args& a) {
    if (a.cmd == "scan") return cmd_scan(bus, a.max_id), 0;
    if (a.cmd == "status") return cmd_status(bus, a);
    if (a.cmd == "save-limit") return cmd_save_limit(bus, a);
    if (a.cmd == "set-id") return cmd_set_id(bus, a);
    if (a.cmd == "move") return cmd_move(bus, a);
    if (a.cmd == "stall") return cmd_stall(bus, a);
    return cmd_watch(bus, a);
}

int run(const std::vector<std::string>& args, std::ostream& out, Transport* port) {
    for (auto& s : args)
        if (s == "-h" || s == "--help") return out << USAGE << std::flush, 0;
    Args a;
    try {
        a = parse(args);
    } catch (const UsageError& e) {
        out << e.what() << "\n\n" << USAGE << std::flush;
        return 2;
    }

    std::unique_ptr<Transport> own;
    if (!port) {
        try {
            own = std::make_unique<SerialPort>(a.port);
        } catch (const std::exception& e) {
            out << "포트를 열 수 없습니다: " << e.what() << std::endl;
            return 1;
        }
        port = own.get();
    }

    Bus bus(*port, out);
    int code;
    try {
        code = dispatch(bus, a);
    } catch (const Stopped& e) {
        out << "\n" << e.what() << std::endl;
        code = 130;
    } catch (const std::exception& e) {
        out << "멈춤: " << e.what() << std::endl;
        code = 1;
    }
    if (!a.csv.empty() && !bus.rec.rows.empty()) {
        if (bus.rec.save(a.csv)) {
            out << fmt("측정값 %zu개를 %s에 저장했습니다", bus.rec.rows.size(), a.csv.c_str()) << std::endl;
        } else {
            out << a.csv << "에 저장하지 못했습니다" << std::endl;
            if (code == 0) code = 1;
        }
    }
    return code;
}
