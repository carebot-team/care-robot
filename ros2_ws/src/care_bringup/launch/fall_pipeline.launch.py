"""Start the same emotion, navigation and interaction nodes in both profiles."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    sim_time = ParameterValue(LaunchConfiguration("use_sim_time"), value_type=bool)
    enable_motion = ParameterValue(LaunchConfiguration("enable_motion"), value_type=bool)
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        DeclareLaunchArgument("enable_motion", default_value="false"),
        DeclareLaunchArgument("base_frame", default_value="base_footprint"),
        DeclareLaunchArgument("arrival_tolerance_m", default_value="0.2"),
        DeclareLaunchArgument("wav_file", default_value=""),
        DeclareLaunchArgument("sim_reply", default_value=""),
        # 실물: 대화 노드가 "괜찮으세요?"를 말하면 check_in:=false, check_reply:=true
        DeclareLaunchArgument("check_in", default_value="true"),
        DeclareLaunchArgument("check_reply", default_value="false"),
        Node(package="care_emotion", executable="fall_response", output="screen",
             parameters=[{"use_sim_time": sim_time,
                          "check_reply": ParameterValue(LaunchConfiguration("check_reply"), value_type=bool)}]),
        Node(package="care_navigation", executable="person_approach", output="screen",
             parameters=[{"use_sim_time": sim_time, "enable_motion": enable_motion,
                          "arrival_tolerance_m": ParameterValue(
                              LaunchConfiguration("arrival_tolerance_m"), value_type=float),
                          "base_frame": LaunchConfiguration("base_frame")}]),
        Node(package="care_interaction", executable="fall_check_in", output="screen",
             condition=IfCondition(LaunchConfiguration("check_in")),
             parameters=[{"use_sim_time": sim_time,
                          "wav_file": ParameterValue(LaunchConfiguration("wav_file"), value_type=str),
                          "sim_reply": ParameterValue(LaunchConfiguration("sim_reply"), value_type=str)}]),
    ])
