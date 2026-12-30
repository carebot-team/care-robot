cmake_minimum_required(VERSION 3.16)
project(servo_test_cpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
add_compile_options(-Wall -Wextra)

add_library(servo STATIC src/servo.cpp src/serial_port.cpp src/commands.cpp)
target_include_directories(servo PUBLIC src)

add_executable(servo_test src/main.cpp)
target_link_libraries(servo_test PRIVATE servo)
