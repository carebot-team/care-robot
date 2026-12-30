#pragma once

#include "servo.hpp"

// 인수(프로그램 이름 제외)를 읽고 명령을 실행한다. port를 주면 args[0] 대신 그것을 쓴다.
// 종료 코드: 0 정상, 1 문제로 멈춤, 2 막힘 감지 또는 잘못된 인수, 130 사용자가 멈춤.
int run(const std::vector<std::string>& args, std::ostream& out, Transport* port = nullptr);
