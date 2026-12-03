"""Launch the existing Mobi apartment with Nav2 and the Mobi fall nodes."""

from pathlib import Path
import shutil
import tempfile

from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    AppendEnvironmentVariable, DeclareLaunchArgument, IncludeLaunchDescription,
    OpaqueFunction, RegisterEventHandler, SetEnvironmentVariable,
)
from launch.conditions import IfCondition
from launch.event_handlers import OnShutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
import yaml

from care_bringup.house_assets import PERSON, SPAWN, write_rviz, write_waffle, write_world


def include(package, filename, *, condition=None, **arguments):
    path = Path(get_package_share_directory(package)) / "launch" / filename
    return IncludeLaunchDescription(PythonLaunchDescriptionSource(str(path)),
                                    launch_arguments=arguments.items(), condition=condition)


def nav_params(nav2, run_dir):
    params = yaml.safe_load((nav2 / "params/nav2_params.yaml").read_text())
    try:
        turtlebot_nav = Path(get_package_share_directory("turtlebot3_navigation2"))
    except PackageNotFoundError:
        turtlebot_nav = None
    if turtlebot_nav:
        waffle_params = turtlebot_nav / "param/waffle.yaml"
        if waffle_params.is_file():
            params.update(yaml.safe_load(waffle_params.read_text()))

    for name in ("controller_server", "velocity_smoother", "behavior_server",
                 "collision_monitor", "docking_server"):
        params.setdefault(name, {}).setdefault("ros__parameters", {})["enable_stamped_cmd_vel"] = True

    controller = params["controller_server"]["ros__parameters"]
    for name in controller["goal_checker_plugins"]:
        controller[name]["xy_goal_tolerance"] = 0.12

    follow = controller["FollowPath"]
    if follow["plugin"] == "dwb_core::DWBLocalPlanner":
        follow.update({"max_vel_x": 0.24, "max_speed_xy": 0.24, "xy_goal_tolerance": 0.12})
    elif "vx_max" in follow:
        follow["vx_max"] = 0.24

    for name in ("local_costmap", "global_costmap"):
        costmap = params[name][name]["ros__parameters"]
        costmap.update({"robot_base_frame": "base_footprint", "robot_radius": 0.23})
        for layer in ("obstacle_layer", "voxel_layer"):
            scan = costmap.get(layer, {}).get("scan")
            if scan is not None:
                scan["topic"] = "/scan"
    smoother = params["velocity_smoother"]["ros__parameters"]
    smoother["max_velocity"][0] = 0.24

    path = run_dir / "mobi_nav2.yaml"
    path.write_text(yaml.safe_dump(params, sort_keys=False), encoding="utf-8")
    return path


def start_simulation(context):
    case = LaunchConfiguration("scenario").perform(context)
    if case not in {"reach", "blocked"}:
        raise ValueError("scenario에 reach 또는 blocked를 지정해 주세요.")
    tb3 = Path(get_package_share_directory("turtlebot3_gazebo"))
    nav2 = Path(get_package_share_directory("nav2_bringup"))
    run_dir = Path(tempfile.mkdtemp(prefix="mobi-fall-"))
    try:
        world, map_file = write_world(run_dir, case == "blocked")
        model, camera_mount = write_waffle(tb3, run_dir)
        params = nav_params(nav2, run_dir)
        rviz_config = write_rviz(run_dir)
    except Exception:
        shutil.rmtree(run_dir)
        raise

    server = include("ros_gz_sim", "gz_sim.launch.py",
                     gz_args=f"-r -s -v2 {world}", on_exit_shutdown="true")
    gui = include("ros_gz_sim", "gz_sim.launch.py", gz_args="-g -v2", on_exit_shutdown="true",
                  condition=IfCondition(LaunchConfiguration("gui")))
    x, y, yaw = SPAWN
    actions = [
        RegisterEventHandler(OnShutdown(on_shutdown=[
            OpaqueFunction(function=lambda _: shutil.rmtree(run_dir, ignore_errors=True))
        ])),
        SetEnvironmentVariable("TURTLEBOT3_MODEL", "waffle"),
        AppendEnvironmentVariable("GZ_SIM_RESOURCE_PATH", str(tb3 / "models")),
        server, gui,
        include("turtlebot3_gazebo", "robot_state_publisher.launch.py", use_sim_time="true"),
        Node(package="ros_gz_sim", executable="create", output="screen",
             arguments=["-world", "default", "-name", "waffle", "-file", str(model),
                        "-x", str(x), "-y", str(y), "-z", "0.01", "-Y", str(yaw)]),
        Node(package="ros_gz_bridge", executable="parameter_bridge", output="screen",
             parameters=[{"config_file": str(tb3 / "params/turtlebot3_waffle_bridge.yaml")}]),
        Node(package="ros_gz_image", executable="image_bridge", arguments=["/camera/image_raw"],
             output="screen"),
        Node(package="care_bringup", executable="gazebo_map_tf", output="screen",
             parameters=[{"use_sim_time": True}]),
        Node(package="nav2_map_server", executable="map_server", output="screen",
             parameters=[{"use_sim_time": True, "yaml_filename": str(map_file)}]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
             name="lifecycle_manager_map", output="screen",
             parameters=[{"use_sim_time": True, "autostart": True, "node_names": ["map_server"]}]),
        include("nav2_bringup", "navigation_launch.py", use_sim_time="true",
                autostart="true", use_composition="False", params_file=str(params)),
        include("care_bringup", "fall_pipeline.launch.py", use_sim_time="true",
                enable_motion="true", wav_file=LaunchConfiguration("wav_file"),
                sim_reply=LaunchConfiguration("reply")),
        Node(package="care_perception", executable="gazebo_fall", output="screen",
             parameters=[{"use_sim_time": True, "person_x": PERSON[0], "person_y": PERSON[1]}]),
        Node(package="care_hardware", executable="gazebo_led", output="screen",
             parameters=[{"use_sim_time": True}]),
        Node(package="rviz2", executable="rviz2", arguments=["-d", str(rviz_config)],
             parameters=[{"use_sim_time": True}], output="screen",
             condition=IfCondition(LaunchConfiguration("rviz"))),
    ]
    if camera_mount:
        rise, pitch, frame = camera_mount
        actions.append(Node(
            package="tf2_ros", executable="static_transform_publisher",
            name="mobi_demo_camera_mount", output="screen",
            arguments=["--z", rise, "--pitch", pitch, "--frame-id", "camera_rgb_frame",
                       "--child-frame-id", frame],
        ))
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("scenario", default_value="reach", choices=["reach", "blocked"]),
        DeclareLaunchArgument("reply", default_value="help", choices=["ok", "help", "silent"]),
        DeclareLaunchArgument("gui", default_value="true"),
        DeclareLaunchArgument("rviz", default_value="true"),
        DeclareLaunchArgument("wav_file", default_value=""),
        OpaqueFunction(function=start_simulation),
    ])
