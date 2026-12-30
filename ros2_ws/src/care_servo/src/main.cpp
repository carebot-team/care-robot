#include "commands.hpp"

#include <iostream>

int main(int argc, char** argv) {
    catch_stop_signals();       // (kill -9와 전원 차단은 막을 수 없다)
    return run({argv + 1, argv + argc}, std::cout);
}
