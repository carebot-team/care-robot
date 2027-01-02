#include "servo.hpp"

#include <algorithm>
#include <cmath>
#include <csignal>
#include <cstdarg>
#include <cstdio>
#include <fstream>
#include <thread>

std::atomic<int> g_stop{0};
static_assert(std::atomic<int>::is_always_lock_free, "신호 처리기에서 쓰려면 lock-free여야 한다");

void check_stop() {
    if (g_stop) throw Stopped();
}

void catch_stop_signals() {
    struct sigaction sa {};
    sa.sa_handler = [](int) { g_stop = 1; };
    sigemptyset(&sa.sa_mask);
    for (int s : {SIGINT, SIGTERM, SIGHUP, SIGQUIT}) sigaction(s, &sa, nullptr);
    std::signal(SIGPIPE, SIG_IGN);      // 출력 창이 먼저 닫혀도 토크는 꺼야 한다
    std::signal(SIGTSTP, SIG_IGN);      // Ctrl+Z로 토크가 켜진 채 멈추지 않게 한다
}

double now_s() {
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}

void sleep_s(double seconds) {
    if (seconds > 0) std::this_thread::sleep_for(std::chrono::duration<double>(seconds));
}

std::string fmt(const char* format, ...) {
    va_list a, b;
    va_start(a, format);
    va_copy(b, a);
    int n = std::vsnprintf(nullptr, 0, format, a);
    va_end(a);
    std::string s(n > 0 ? n : 0, '\0');
    if (n > 0) std::vsnprintf(s.data(), s.size() + 1, format, b);
    va_end(b);
    return s;
}

int le16(const Bytes& d, size_t i) { return d.at(i) | d.at(i + 1) << 8; }

int signed_mag(int v, int bit) { return v >> bit & 1 ? -(v & ((1 << bit) - 1)) : v; }

std::string error_names(int err) {
    static const std::pair<int, const char*> bits[] = {
        {1, "전압"}, {2, "각도 센서"}, {4, "과열"}, {8, "과전류"}, {32, "과부하"}};
    std::string s;
    for (auto& [bit, name] : bits)
        if (err & bit) s += (s.empty() ? "" : ", ") + std::string(name);
    if (const int rest = err & ~(1 | 2 | 4 | 8 | 32)) s += (s.empty() ? "" : ", ") + fmt("모르는 오류 %d", rest);
    return s;
}

bool Recorder::save(const std::string& path) const {
    std::ofstream f(path, std::ios::binary);
    f << "\xEF\xBB\xBF시간(s),ID,각도,목표,내부전류(A),전압(V),온도(C)\r\n";   // 엑셀용 BOM
    for (const Row& r : rows)
        f << fmt("%.3f,%d,%.2f,%s,%.3f,%.1f,%d\r\n", r.t, r.id, r.deg,
                 r.goal ? fmt("%.2f", *r.goal).c_str() : "", r.amp, r.volt, r.temp);
    f.close();
    return !f.fail();
}

// ---------- 통신 ----------
static uint8_t checksum(const Bytes& b, size_t from, size_t to) {
    unsigned sum = 0;
    for (size_t i = from; i < to; ++i) sum += b[i];
    return static_cast<uint8_t>(~sum);
}

void Bus::send(int id, int inst, const Bytes& params) {
    Bytes p{0xFF, 0xFF, uint8_t(id), uint8_t(params.size() + 2), uint8_t(inst)};
    p.insert(p.end(), params.begin(), params.end());
    p.push_back(checksum(p, 2, p.size()));
    port.flush_input();
    port.write(p);
}

std::optional<Bytes> Bus::reply(int id, size_t n) {
    Bytes r = port.read(6 + n);
    if (r.size() != 6 + n || r[0] != 0xFF || r[1] != 0xFF || r[2] != id || r[3] != n + 2) return {};
    if (checksum(r, 2, r.size() - 1) != r.back()) return {};
    return Bytes(r.begin() + 5, r.end() - 1);
}

bool Bus::ping(int id) {
    send(id, 1);
    return reply(id, 0).has_value();
}

Bytes Bus::read(int id, int addr, int n) {
    for (int k = 0; k < 3; ++k) {
        send(id, 2, {uint8_t(addr), uint8_t(n)});
        if (auto got = reply(id, n)) return *got;
    }
    throw ServoError(fmt("서보 %d: 응답이 없습니다", id));
}

int Bus::read16(int id, int addr) { return le16(read(id, addr, 2), 0); }

void Bus::write(int id, int addr, const Bytes& data) {
    Bytes p{uint8_t(addr)};
    p.insert(p.end(), data.begin(), data.end());
    for (int k = 0; k < 3; ++k) {
        send(id, 3, p);
        if (reply(id, 0)) return;
    }
    throw ServoError(fmt("서보 %d: 쓰기에 응답이 없습니다 (주소 %d)", id, addr));
}

void Bus::write16(int id, int addr, int value) { write(id, addr, {uint8_t(value & 0xFF), uint8_t(value >> 8)}); }

// ---------- 상태와 안전 ----------
State read_state(Bus& bus, int id) {
    check_stop();
    const Bytes d = bus.read(id, A_TORQUE_ON, 31);  // 40~70: 토크 스위치, 토크 제한, 상태를 한 번에 읽는다
    const size_t p = A_PRESENT - A_TORQUE_ON;
    State s;
    s.torque_on = d[0] == 1;
    s.limit = le16(d, A_LIMIT - A_TORQUE_ON) / 10.0;
    s.deg = signed_mag(le16(d, p), 15) * STEP;
    s.load = signed_mag(le16(d, p + 4), 10) / 10.0;
    s.volt = d[p + 6] / 10.0;
    s.temp = d[p + 7];
    s.err = d[p + 9];
    s.amp = std::abs(signed_mag(le16(d, p + 13), 15)) * AMP_PER_COUNT;
    if (!bus.rec.keep_rows) return s;
    auto g = bus.rec.goal.find(id);
    bus.rec.rows.push_back({now_s() - bus.rec.t0, id, s.deg,
                            g == bus.rec.goal.end() ? std::nullopt : std::optional<double>(g->second),
                            s.amp, s.volt, s.temp});
    return s;
}

void check_state(Bus& bus, int id, const State& s) {
    auto want = bus.rec.limit.find(id);
    if (want != bus.rec.limit.end() && std::fabs(s.limit - want->second) > 0.05)
        throw ServoError(fmt("서보 %d: 토크 제한이 %g%%에서 %g%%로 바뀌었습니다. 12V가 끊겼다 들어온 것 같습니다",
                             id, want->second, s.limit));
    if (bus.rec.engaged.count(id) && !s.torque_on)  // 저장된 제한이 같으면 위 검사로는 전원 끊김을 모른다
        throw ServoError(fmt("서보 %d: 토크가 꺼져 있습니다. 12V가 끊겼다 들어온 것 같습니다", id));
    if (s.err) throw ServoError(fmt("서보 %d: 오류 상태 (%s)", id, error_names(s.err).c_str()));
    auto& temps = bus.rec.temps[id];
    temps.push_back(s.temp);
    if (temps.size() > 5) temps.pop_front();
    if (s.temp >= TEMP_MAX) {                       // 실제 서보에서 한 번씩 튀는 값(92, 126도)이 나왔다
        if (std::count_if(temps.begin(), temps.end(), [](int t) { return t >= TEMP_MAX; }) >= 4)
            throw ServoError(fmt("서보 %d: %d도로 계속 뜨겁습니다. 전원을 끄고 식히세요", id, s.temp));
        if (bus.rec.keep_rows) bus.rec.spikes.push_back(s.temp);
    }
    auto bad = [](double v) { return v < VOLT_MIN || v > VOLT_MAX; };
    auto& volts = bus.rec.volts[id];                // 힘을 쓰는 순간 잠깐 떨어지는 것은 넘어간다
    volts.push_back(s.volt);
    if (volts.size() > 5) volts.pop_front();
    const bool before = !bus.rec.engaged.count(id);  // 토크를 켜기 전에는 한 번만 벗어나도 시작하지 않는다
    if (bad(s.volt) && (before || std::count_if(volts.begin(), volts.end(), bad) >= 4))
        throw ServoError(fmt("서보 %d: 전압 %.1fV가 범위(%.1f~%.1fV) 밖입니다", id, s.volt, VOLT_MIN, VOLT_MAX));
}

void set_limit(Bus& bus, int id, double percent) {
    if (!(percent >= 1 && percent <= LIMIT_MAX))     // 0.05 이하는 반올림되어 0%로 써진다
        throw ServoError(fmt("토크 제한은 1~%g%%만 됩니다 (받은 값 %g)", LIMIT_MAX, percent));
    const int want = int(std::nearbyint(percent * 10));
    bus.write16(id, A_LIMIT, want);
    const int got = bus.read16(id, A_LIMIT);
    if (got != want)
        throw ServoError(fmt("서보 %d: 토크 제한이 안 들어갔습니다 (%g%%를 썼는데 %g%%, 주소 16 저장값 %g%%)",
                             id, percent, got / 10.0, bus.read16(id, A_MAX_TORQUE) / 10.0));
    bus.rec.limit[id] = got / 10.0;
}

void set_goal(Bus& bus, int id, double deg) {
    const double step = std::nearbyint(deg / STEP);
    if (!(step >= 0 && step <= 4095)) throw ServoError(fmt("서보 %d: 목표 %.1f도가 0~360도 밖입니다", id, deg));
    bus.write16(id, A_GOAL, int(step));
    bus.rec.goal[id] = deg;
}

double inspect(Bus& bus, int id) {
    if (bus.read(id, A_MODE, 1)[0] != 0) throw ServoError(fmt("서보 %d: 위치 모드가 아닙니다 (주소 33)", id));
    const Bytes b = bus.read(id, A_MIN, 4);
    const int mn = le16(b, 0), mx = le16(b, 2);
    if (mn == 0 && mx == 0) throw ServoError(fmt("서보 %d: 여러 바퀴 모드입니다 (주소 9, 11이 모두 0)", id));
    if (mn >= mx)
        throw ServoError(fmt("서보 %d: 각도 제한(주소 9=%d, 11=%d)이 잘못되어 움직일 수 없습니다", id, mn, mx));
    State s{};
    for (int k = 0; k < 5; ++k) {                   // 온도가 정말 높은지 여러 번 본다
        s = read_state(bus, id);
        check_state(bus, id, s);
        sleep_s(0.005);
    }
    const double deg = std::clamp(s.deg, 0.0, 4095 * STEP);
    if (std::fabs(s.deg - deg) > 1.0)
        throw ServoError(fmt("서보 %d: 현재 각도(%.1f도)가 0~360도 밖입니다", id, s.deg));
    return deg;
}

void engage(Bus& bus, int id, double deg, double percent) {
    set_limit(bus, id, percent);                    // 반드시 목표·토크보다 먼저
    bus.write(id, A_ACC, {0});                      // 잔여 가속도 제한 해제
    bus.write(id, A_GOAL_TIME, {0, 0, 0, 0});       // 잔여 목표 시간(44)·목표 속도(46) 초기화
    set_goal(bus, id, deg);                         // 현재 각도를 목표로 설정
    bus.write(id, A_TORQUE_ON, {1});                // 토크 스위치 명시적으로 켜기
    if (bus.read(id, A_TORQUE_ON, 1)[0] != 1)
        throw ServoError(fmt("서보 %d: 토크 스위치(주소 40)가 켜지지 않았습니다. 전원/오류 상태를 확인하세요", id));
    bus.rec.engaged.insert(id);
}

double prepare(Bus& bus, int id, double percent) {
    const double deg = inspect(bus, id);
    engage(bus, id, deg, percent);
    return deg;
}

double freeze(Bus& bus, int id, double deg) {
    const double hold = std::min(HOLD_LIMIT, bus.rec.limit.at(id));     // 더 약하게 시험하던 중이면 올리지 않는다
    set_goal(bus, id, deg);
    set_limit(bus, id, hold);
    return hold;
}

void release(Bus& bus, const std::vector<int>& ids) noexcept {
    std::string failed;
    for (int id : ids) {
        try {
            bus.write(id, A_TORQUE_ON, {0});
        } catch (...) {
            failed += (failed.empty() ? "" : ", ") + std::to_string(id);
        }
    }
    try {
        if (!failed.empty())
            bus.out << "!! 서보 [" << failed << "]의 토크를 끄지 못했습니다. 지금 전원을 끄세요 !!" << std::endl;
        else
            bus.out << "토크를 껐습니다" << std::endl;
        if (auto& sp = bus.rec.spikes; !sp.empty())
            bus.out << fmt("참고: 온도값이 %zu번 순간적으로 튀었습니다 (최대 %d도). 측정 %zu번 중. 이어지지 않아 무시했습니다",
                           sp.size(), *std::max_element(sp.begin(), sp.end()), bus.rec.rows.size()) << std::endl;
    } catch (...) {
    }
}

bool JamDetector::update(double now, double goal, double deg) {
    if (std::fabs(goal - deg) <= JAM_ERROR) {
        hist_.clear();
        return false;
    }
    hist_.emplace_back(now, deg);
    while (hist_.size() > 1 && now - hist_[1].first >= JAM_TIME) hist_.pop_front();
    if (now - hist_.front().first < JAM_TIME) return false;
    auto [lo, hi] = std::minmax_element(hist_.begin(), hist_.end(),
                                        [](auto& a, auto& b) { return a.second < b.second; });
    return hi->second - lo->second < JAM_MOVE;
}

std::optional<int> move_to(Bus& bus, const std::map<int, double>& targets, double speed) {
    double now = now_s();
    std::map<int, JamDetector> jam;
    std::map<int, double> pos, ramp, peak, fastest;
    std::map<int, std::deque<std::pair<double, double>>> trail;     // 실제 속도를 재려고 최근 (시각, 각도)를 둔다
    for (auto& [id, _] : targets) ramp[id] = pos[id] = read_state(bus, id).deg;
    std::optional<double> settled;
    while (true) {
        const double t = now_s(), dt = std::min(t - now, 0.1);
        now = t;
        for (auto& [id, target] : targets) {
            const State s = read_state(bus, id);
            check_state(bus, id, s);
            pos[id] = s.deg;
            peak[id] = std::max(peak[id], s.amp);
            auto& tr = trail[id];
            tr.emplace_back(now_s(), s.deg);
            while (tr.size() > 2 && tr.back().first - tr[1].first >= 0.1) tr.pop_front();
            if (const double span = tr.back().first - tr.front().first; span >= 0.1)
                fastest[id] = std::max(fastest[id], std::fabs(tr.back().second - tr.front().second) / span);
            double& r = ramp[id];
            r += std::clamp(target - r, -speed * dt, speed * dt);
            r = std::clamp(r, s.deg - LEAD_MAX, s.deg + LEAD_MAX);
            set_goal(bus, id, r);
            if (jam[id].update(now, r, s.deg)) {
                double hold = 0;
                for (auto& [other, _] : targets) hold = freeze(bus, other, pos[other]);
                bus.rec.jams.emplace_back(now_s() - bus.rec.t0, id);
                bus.out << fmt("  막힘 감지: 서보 %d, %.1f도에서 멈춤 (목표 %.1f도). 힘은 %g%%입니다",
                               id, s.deg, target, hold) << std::endl;
                return id;
            }
        }
        bool arrived = true;
        double worst = 0;
        for (auto& [id, target] : targets) {
            arrived = arrived && std::fabs(target - ramp[id]) < 0.1;
            worst = std::max(worst, std::fabs(target - pos[id]));
        }
        if (arrived) {
            if (!settled) settled = now;
            if (worst < 1.0 || now - *settled > 1.0) {
                for (auto& [id, target] : targets) {
                    const double e = std::fabs(target - pos[id]);
                    bus.out << fmt("  서보 %d: %.1f도 도착, 오차 %.1f도, 실제 최고 속도 %.0f도/초, 내부 전류 최대 %.2fA%s",
                                   id, pos[id], e, fastest[id], peak[id],
                                   e < 3 ? "" : "  <- 목표에 못 갔습니다. 걸렸거나 힘이 모자랍니다") << std::endl;
                }
                return std::nullopt;
            }
        } else {
            settled.reset();        // 밀려서 벗어났으면 다시 닿은 때부터 기다린다
        }
        sleep_s(PERIOD - (now_s() - now));
    }
}
