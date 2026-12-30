#include "commands.hpp"

#include <csignal>
#include <iostream>

int main(int argc, char** argv) {
    // Ctrl+C, kill, SSH 끊김 모두 토크를 끄고 끝낸다. (kill -9와 전원 차단은 막을 수 없다)
    struct sigaction sa {};
    sa.sa_handler = [](int) { g_stop = 1; };
    sigemptyset(&sa.sa_mask);
    for (int s : {SIGINT, SIGTERM, SIGHUP, SIGQUIT}) sigaction(s, &sa, nullptr);
    std::signal(SIGPIPE, SIG_IGN);      // 출력 창이 먼저 닫혀도 토크는 꺼야 한다
    std::signal(SIGTSTP, SIG_IGN);      // Ctrl+Z로 토크가 켜진 채 멈추지 않게 한다
    return run({argv + 1, argv + argc}, std::cout);
}
