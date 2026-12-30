cmake_minimum_required(VERSION 3.16)
project(care_servo LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
add_compile_options(-Wall -Wextra)

add_library(servo STATIC src/servo.cpp src/serial_port.cpp src/commands.cpp src/motion.cpp
            src/torque_share.cpp src/arm_servos.cpp)
target_include_directories(servo PUBLIC src)

add_executable(servo_test src/main.cpp)
target_link_libraries(servo_test PRIVATE servo)

# ROS 2 환경이 아니면 여기까지만 빌드한다 (servo_test만 쓸 때)
find_package(ament_cmake QUIET)
if(NOT ament_cmake_FOUND)
  return()
endif()

find_package(care_interfaces REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)

add_executable(servo_node src/servo_node.cpp)
target_link_libraries(servo_node PRIVATE servo rclcpp::rclcpp ${care_interfaces_TARGETS} ${sensor_msgs_TARGETS})

install(TARGETS servo_test servo_node DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY config DESTINATION share/${PROJECT_NAME})
ament_package()
