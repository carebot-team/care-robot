import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    tb3_launch_dir = os.path.join(get_package_share_directory("turtlebot3_gazebo"), "launch")
    ros_gz_sim_dir = os.path.join(get_package_share_directory("ros_gz_sim"), "launch")
    world_path = os.path.join(get_package_share_directory("lidar_wander"), "worlds", "custom_home.world")

    use_sim_time = LaunchConfiguration("use_sim_time", default="true")
    x_pose = LaunchConfiguration("x_pose", default="-2.00")
    y_pose = LaunchConfiguration("y_pose", default="-2.70")

    gz_sim = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(ros_gz_sim_dir, "gz_sim.launch.py")),
        launch_arguments={"gz_args": f"-r {world_path}", "on_exit_shutdown": "true"}.items(),
    )
    robot_state_pub = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(tb3_launch_dir, "robot_state_publisher.launch.py")),
        launch_arguments={"use_sim_time": use_sim_time}.items(),
    )
    spawn_tb3 = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(tb3_launch_dir, "spawn_turtlebot3.launch.py")),
        launch_arguments={"x_pose": x_pose, "y_pose": y_pose}.items(),
    )

    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="true"),
        DeclareLaunchArgument("x_pose", default_value="-2.00"),
        DeclareLaunchArgument("y_pose", default_value="-2.70"),
        gz_sim,
        robot_state_pub,
        spawn_tb3,
    ])
