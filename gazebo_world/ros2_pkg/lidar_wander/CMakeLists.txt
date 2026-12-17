cmake_minimum_required(VERSION 3.8)
project(lidar_wander)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)
find_package(ament_index_cpp REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(nav_msgs REQUIRED)
find_package(std_msgs REQUIRED)

add_executable(wander_node src/wander_node.cpp)
ament_target_dependencies(wander_node rclcpp sensor_msgs geometry_msgs)

add_executable(care_node src/care_node.cpp)
ament_target_dependencies(care_node
  rclcpp
  ament_index_cpp
  sensor_msgs
  geometry_msgs
  nav_msgs
  std_msgs
)

install(TARGETS
  wander_node
  care_node
  DESTINATION lib/${PROJECT_NAME}
)

# Install Python module (lidar_wander) and CLI executables
ament_python_install_package(${PROJECT_NAME})

install(PROGRAMS
  scripts/storm_care_node
  scripts/trigger_fall
  scripts/camera_viewer
  DESTINATION lib/${PROJECT_NAME}
)

install(DIRECTORY
  worlds
  launch
  config
  models
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
