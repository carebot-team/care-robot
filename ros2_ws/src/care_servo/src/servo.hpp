// STS3215 서보 통신과 안전 규칙: 토크 제한 + 막힘 감지(0.3초).
//
// 순서는 항상: 토크 제한 쓰기 -> 다시 읽어 확인 -> 목표를 현재 각도로 -> 움직이기.
// 이 서보는 목표 위치를 쓰는 순간 토크가 켜지므로 순서를 바꾸면 안 된다.
// 주소: https://ftservo.github.io/ftservo-wiki/reference/parameter/memory-sts/
#pragma once

#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <map>
#include <optional>
#include <ostream>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

// ---------- 안전 값 ----------
constexpr double LIMIT_DEFAULT = 15;  // 기본 토크 제한 (%)
constexpr double LIMIT_MAX = 80;      // 한 서보에 허용하는 최대 (%)
constexpr double SAVE_MAX = 40;       // 전원 켤 때의 제한으로 저장할 수 있는 최대 (%)
constexpr double SUM_MAX = 80;        // servo_test에서 함께 움직이는 서보의 합 (%)
// 막힘 전류를 2.7A x 비율 x 1.15로 보면 80%가 2.5A, 100%가 3.1A, 160%가 5.0A다. [계산값, 미실측]
constexpr double LINE_MAX = 100;      // tuning.yaml의 line_limit에 적을 수 있는 최대 (%)
constexpr double TOTAL_MAX = 160;     // tuning.yaml의 total_limit에 적을 수 있는 최대 (%)
constexpr double HOLD_LIMIT = 10;     // 막힌 뒤 버티는 힘 (%)
constexpr double JAM_TIME = 0.3;      // 이 시간(초) 동안
constexpr double JAM_ERROR = 5.0;     // 목표와 이만큼(도) 넘게 차이 나는데
constexpr double JAM_MOVE = 1.5;      // 이만큼(도)도 못 움직였으면 막힘
constexpr double LEAD_MAX = 8.0;      // 목표가 실제보다 앞서갈 수 있는 최대 각도. 풀렸을 때 튀지 않게 한다
constexpr double SPEED_MAX = 120.0;   // 도/초
constexpr int TEMP_MAX = 55;          // 도(C). 최근 5번 중 4번 이상 넘으면 멈춘다
constexpr double VOLT_MIN = 10.5, VOLT_MAX = 12.9;    // V. 움직이는 중에는 최근 5번 중 4번 이상 벗어나면 멈춘다
constexpr double STALL_MAX_S = 5.0;
constexpr double STALL_DEFAULT_S = 4.0;
constexpr double PERIOD = 0.02;       // 50Hz

// ---------- STS 주소 ----------
enum Addr : uint8_t {
    A_ID = 5, A_MIN = 9, A_MAX = 11, A_MAX_TORQUE = 16, A_PROT_CURR = 28, A_MODE = 33,
    A_TORQUE_ON = 40, A_ACC = 41, A_GOAL = 42, A_GOAL_TIME = 44, A_GOAL_SPEED = 46,
    A_LIMIT = 48, A_LOCK = 55, A_PRESENT = 56,
};
constexpr double STEP = 360.0 / 4096;
constexpr double AMP_PER_COUNT = 0.0065;
constexpr int DEFAULT_BAUD = 1'000'000;

using Bytes = std::vector<uint8_t>;

// 시험을 멈춰야 하는 문제. 통신 장치 오류도 이것으로 알린다.
struct ServoError : std::runtime_error { using std::runtime_error::runtime_error; };
// 움직이는 중 관절이 막힘. ServoError를 상속하므로 기존 catch(ServoError)에도 걸린다.
struct JamError : ServoError {
    int joint;
    double actual, target;
    JamError(int joint, double actual, double target, const std::string& msg)
        : ServoError(msg), joint(joint), actual(actual), target(target) {}
};
// Ctrl+C, 종료 신호, SSH 끊김.
struct Stopped : std::runtime_error { Stopped() : std::runtime_error("사용자가 멈췄습니다") {} };

// 신호 처리기가 1로 바꾼다. 토크를 끄는 동작(release)은 이 값을 보지 않는다.
extern std::atomic<int> g_stop;
void check_stop();
void catch_stop_signals();      // Ctrl+C, kill, SSH 끊김을 g_stop으로 바꾼다
double now_s();                 // 뒤로 가지 않는 시계(초)
void sleep_s(double seconds);

std::string fmt(const char* format, ...) __attribute__((format(printf, 1, 2)));

// 바이트를 주고받는 통로. SerialPort가 구현한다.
class Transport {
public:
    virtual ~Transport() = default;
    virtual void flush_input() = 0;
    virtual void write(const Bytes& data) = 0;
    virtual Bytes read(size_t n) = 0;      // 30ms 안에 온 만큼만 돌려준다
    virtual void set_baud(int) {}
};

class SerialPort : public Transport {
public:
    explicit SerialPort(const std::string& path, int baud = DEFAULT_BAUD);
    ~SerialPort() override;
    SerialPort(const SerialPort&) = delete;
    SerialPort& operator=(const SerialPort&) = delete;
    void flush_input() override;
    void write(const Bytes& data) override;
    Bytes read(size_t n) override;
    void set_baud(int baud) override;

private:
    int fd_ = -1;
};

struct State {
    double deg, load, volt, amp, limit;
    int temp, err;
    bool torque_on;
};

struct Row {
    double t;
    int id;
    double deg;
    std::optional<double> goal;
    double amp, volt;
    int temp;
};

// 서보에서 읽은 값을 모은다. CSV로 저장할 수 있다.
struct Recorder {
    double t0 = now_s();
    bool keep_rows = true;                  // false면 rows와 spikes를 쌓지 않는다
    std::vector<Row> rows;
    std::map<int, double> goal, limit;
    std::set<int> engaged;                  // 토크를 켠 서보
    std::map<int, std::deque<int>> temps;   // 서보마다 최근 온도 5개
    std::map<int, std::deque<double>> volts;    // 서보마다 최근 전압 5개
    std::vector<int> spikes;                // 순간적으로 튄 온도
    std::vector<std::pair<double, int>> jams;
    bool save(const std::string& path) const;
};

class Bus {
public:
    Bus(Transport& port, std::ostream& out) : port(port), out(out) {}

    bool ping(int id);
    Bytes read(int id, int addr, int n);
    int read16(int id, int addr);
    void write(int id, int addr, const Bytes& data);
    void write16(int id, int addr, int value);
    void send(int id, int inst, const Bytes& params = {});

    Transport& port;
    std::ostream& out;
    Recorder rec;

private:
    // 상태 패킷의 데이터 n바이트. 이상하면 빈 값.
    std::optional<Bytes> reply(int id, size_t n);
};

int le16(const Bytes& d, size_t i);
int signed_mag(int v, int bit);             // bit 자리가 부호인 값
std::string error_names(int err);

State read_state(Bus& bus, int id);
void check_state(Bus& bus, int id, const State& s);
void set_limit(Bus& bus, int id, double percent);
void set_goal(Bus& bus, int id, double deg);
// 토크를 건드리지 않고 움직여도 되는 상태인지 본다. 현재 각도를 돌려준다.
double inspect(Bus& bus, int id);
// 토크 제한을 쓰고 확인한 뒤, deg를 목표로 토크를 켠다.
void engage(Bus& bus, int id, double deg, double percent);
// inspect와 engage를 이어서 한다. 끝나면 현재 자세를 낮은 힘으로 버티고 있다. 현재 각도를 돌려준다.
double prepare(Bus& bus, int id, double percent);
// 더 밀지 않게 한다: 목표를 현재 각도로, 힘은 HOLD_LIMIT 이하로. 쓴 토크 제한(%)을 돌려준다.
double freeze(Bus& bus, int id, double deg);
// 토크를 끈다. 예외를 던지지 않는다.
void release(Bus& bus, const std::vector<int>& ids) noexcept;

// 이 객체가 사라질 때(정상 종료, 오류, 중지 모두) 토크를 끈다.
class TorqueGuard {
public:
    TorqueGuard(Bus& bus, std::vector<int> ids) : bus_(bus), ids_(std::move(ids)) {}
    ~TorqueGuard() { release(bus_, ids_); }
    TorqueGuard(const TorqueGuard&) = delete;
    TorqueGuard& operator=(const TorqueGuard&) = delete;

private:
    Bus& bus_;
    std::vector<int> ids_;
};

// 목표와 JAM_ERROR 넘게 차이 난 채 JAM_TIME 동안 JAM_MOVE도 못 움직이면 막힘.
class JamDetector {
public:
    bool update(double now, double goal, double deg);

private:
    std::deque<std::pair<double, double>> hist_;
};

// {ID: 목표 각도}로 함께 움직인다. 막히면 모두 멈추고 막힌 ID를 돌려준다.
std::optional<int> move_to(Bus& bus, const std::map<int, double>& targets, double speed);
