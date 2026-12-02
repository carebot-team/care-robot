cmake_minimum_required(VERSION 3.8)
project(care_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(std_msgs REQUIRED)
find_package(geometry_msgs REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/Person.msg"
  "msg/PersonArray.msg"
  "msg/FallEvent.msg"
  "msg/Touch.msg"
  "msg/BodyEvent.msg"
  "msg/EmotionState.msg"
  "msg/Expression.msg"
  "msg/RobotAction.msg"
  "msg/NavigationResult.msg"
  "msg/InteractionState.msg"
  "msg/Utterance.msg"
  "action/RegisterFace.action"
  DEPENDENCIES std_msgs geometry_msgs
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()
