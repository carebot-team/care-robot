// 리눅스 시리얼 포트. 표준이 아닌 속도(250000, 128000 등)도 쓰려고 termios2를 쓴다.
#include "servo.hpp"

#include <asm/ioctls.h>
#include <asm/termbits.h>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <unistd.h>

static constexpr double READ_TIMEOUT = 0.03, WRITE_TIMEOUT = 1.0;

[[noreturn]] static void fail(const std::string& what) {
    throw ServoError("포트 오류: " + what + " (" + std::strerror(errno) + ")");
}

SerialPort::SerialPort(const std::string& path, int baud) {
    fd_ = ::open(path.c_str(), O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (fd_ < 0) {
        std::string msg = path + ": " + std::strerror(errno);
        if (errno == EACCES)
            msg += "\n권한이 없습니다. sudo usermod -aG dialout $USER 를 실행하고 다시 로그인하세요";
        else if (errno == ENOENT)
            msg += "\nUSB를 확인하고 ls /dev/ttyACM* /dev/ttyUSB* 로 이름을 보세요";
        else if (errno == EBUSY)
            msg += "\n다른 프로그램이 이 포트를 쓰고 있습니다";
        throw ServoError(msg);
    }
    try {
        if (::ioctl(fd_, TIOCEXCL) < 0) fail("시리얼 포트가 아닙니다");   // 두 프로그램이 함께 쓰지 못하게 한다
        set_baud(baud);
    } catch (...) {
        ::close(fd_);
        throw;
    }
}

SerialPort::~SerialPort() {
    ::ioctl(fd_, TIOCNXCL);
    ::close(fd_);
}

void SerialPort::set_baud(int baud) {
    termios2 t{};
    if (::ioctl(fd_, TCGETS2, &t) < 0) fail("설정을 읽지 못했습니다");
    t.c_iflag = t.c_oflag = t.c_lflag = 0;                       // 8N1, 바이트 그대로
    t.c_cflag = CS8 | CREAD | CLOCAL | BOTHER | (BOTHER << IBSHIFT);
    t.c_ispeed = t.c_ospeed = baud;
    t.c_cc[VMIN] = t.c_cc[VTIME] = 0;
    if (::ioctl(fd_, TCSETSF2, &t) < 0) fail("통신 속도 " + std::to_string(baud) + "를 설정하지 못했습니다");
}

void SerialPort::flush_input() {
    if (::ioctl(fd_, TCFLSH, TCIFLUSH) < 0) fail("USB가 빠졌을 수 있습니다");
}

// 준비되면 true, 시간이 지나면 false.
static bool wait_fd(int fd, short events, double deadline) {
    while (true) {
        const double left = deadline - now_s();
        if (left <= 0) return false;
        pollfd p{fd, events, 0};
        const int r = ::poll(&p, 1, int(left * 1000) + 1);
        if (r < 0 && errno != EINTR) fail("기다리는 중 오류");
        if (r > 0) {
            if (p.revents & events) return true;
            errno = EIO;
            fail("연결이 끊겼습니다");
        }
    }
}

void SerialPort::write(const Bytes& data) {
    const double deadline = now_s() + WRITE_TIMEOUT;
    for (size_t done = 0; done < data.size();) {
        if (!wait_fd(fd_, POLLOUT, deadline)) {
            errno = ETIMEDOUT;
            fail("보내지 못했습니다");
        }
        const ssize_t n = ::write(fd_, data.data() + done, data.size() - done);
        if (n > 0) done += n;
        else if (n < 0 && errno != EINTR && errno != EAGAIN) fail("보내지 못했습니다");
    }
}

Bytes SerialPort::read(size_t n) {
    Bytes out(n);
    size_t have = 0;
    const double deadline = now_s() + READ_TIMEOUT;
    while (have < n && wait_fd(fd_, POLLIN, deadline)) {
        const ssize_t r = ::read(fd_, out.data() + have, n - have);
        if (r > 0) have += r;
        else if (r == 0) { errno = EIO; fail("연결이 끊겼습니다"); }
        else if (errno != EINTR && errno != EAGAIN) fail("읽지 못했습니다");
    }
    out.resize(have);
    return out;
}
