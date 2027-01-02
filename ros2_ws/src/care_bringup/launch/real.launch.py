"""Connect the fall pipeline to D435 and an independently brought-up TurtleBot."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.conditions import IfCondition, UnlessCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def start_camera(context):
    if LaunchConfiguration("start_camera").perform(context).lower() != "true":
        return []
    camera_launch = Path(get_package_share_directory("realsense2_camera")) / "launch/rs_launch.py"
    return [IncludeLaunchDescription(
        PythonLaunchDescriptionSource(str(camera_launch)),
        launch_arguments={
            "enable_color": "true", "enable_depth": "true", "align_depth.enable": "true",
            "enable_sync": "true", "rgb_camera.color_profile": "640x480x15",
            "depth_module.depth_profile": "640x480x15",
        }.items(),
    )]


def generate_launch_description():
    home = Path.home()
    pipeline = Path(get_package_share_directory("care_bringup")) / "launch/fall_pipeline.launch.py"
    perception = {
        key: ParameterValue(LaunchConfiguration(key), value_type=str)
        for key in ("runtime_dir", "python_site_packages", "engine", "color_topic", "depth_topic", "info_topic")
    }
    perception.update({key: ParameterValue(LaunchConfiguration(key), value_type=str)
                       for key in ("lying_check", "lying_photo_dir", "vlm_url")})
    perception.update({key: ParameterValue(LaunchConfiguration(key), value_type=float)
                       for key in ("camera_height_m", "camera_tilt_deg")})
    people = {
        key: ParameterValue(LaunchConfiguration(key), value_type=str)
        for key in ("runtime_dir", "python_site_packages", "color_topic", "depth_topic", "info_topic", "vlm_url")
    }
    people["use_vlm"] = ParameterValue(LaunchConfiguration("use_vlm"), value_type=bool)
    people["multi_person"] = ParameterValue(LaunchConfiguration("multi_person"), value_type=bool)
    talk = {
        key: ParameterValue(LaunchConfiguration(key), value_type=str)
        for key in ("python_site_packages", "whisper_model")
    }
    talk["runtime_dir"] = ParameterValue(LaunchConfiguration("talk_runtime_dir"), value_type=str)
    talk["face_dir"] = ParameterValue(LaunchConfiguration("runtime_dir"), value_type=str)   # people_tracker가 쓰는 얼굴 폴더
    talk["color_topic"] = ParameterValue(LaunchConfiguration("color_topic"), value_type=str)
    talk["vlm_url"] = ParameterValue(LaunchConfiguration("vlm_url"), value_type=str)   # 대시보드가 같은 서버 상태를 표시하게
    talk["dashboard"] = ParameterValue(LaunchConfiguration("dashboard"), value_type=bool)
    talk["wake_word"] = ParameterValue(LaunchConfiguration("wake_word"), value_type=bool)
    talk["sound_watch"] = ParameterValue(LaunchConfiguration("sound_watch"), value_type=bool)
    talk["voice_direction"] = ParameterValue(LaunchConfiguration("voice_direction"), value_type=bool)
    talk["bang_rms"] = ParameterValue(LaunchConfiguration("bang_rms"), value_type=float)
    talk["proactive"] = ParameterValue(LaunchConfiguration("proactive"), value_type=bool)
    return LaunchDescription([
        DeclareLaunchArgument("start_camera", default_value="true"),
        DeclareLaunchArgument("enable_motion", default_value="false"),
        DeclareLaunchArgument("base_frame", default_value="base_footprint"),
        DeclareLaunchArgument("runtime_dir", default_value=str(home / "brain")),
        DeclareLaunchArgument("python_site_packages", default_value=""),
        DeclareLaunchArgument("engine", default_value=str(home / "models/yolo11n-pose-320-mixed-fp16.engine")),
        DeclareLaunchArgument("wav_file", default_value=""),
        DeclareLaunchArgument("color_topic", default_value="/camera/camera/color/image_raw"),
        DeclareLaunchArgument("depth_topic", default_value="/camera/camera/aligned_depth_to_color/image_raw"),
        DeclareLaunchArgument("info_topic", default_value="/camera/camera/color/camera_info"),
        DeclareLaunchArgument("people", default_value="true"),
        DeclareLaunchArgument("use_vlm", default_value="true"),
        # 보이는 사람마다 얼굴·표정을 따로 본다. false면 가장 큰 얼굴 하나만 본다 (낙상은 늘 사람마다 본다)
        DeclareLaunchArgument("multi_person", default_value="true"),
        # 장면 판단: PC의 Gemma 4 E4B (start-mobi-ros-pc.cmd가 Orin 18081 → PC 8081로 터널)
        DeclareLaunchArgument("vlm_url", default_value="http://127.0.0.1:18081/v1/chat/completions"),
        DeclareLaunchArgument("conversation", default_value="true"),
        DeclareLaunchArgument("talk_runtime_dir", default_value=str(home / "brain")),
        DeclareLaunchArgument("whisper_model", default_value="small"),
        DeclareLaunchArgument("dashboard", default_value="true"),
        DeclareLaunchArgument("wake_word", default_value="true"),   # "모비야"라고 불러야 대답
        DeclareLaunchArgument("proactive", default_value="true"),   # 정책 노드가 greet로 말을 걸게 할 때만 false
        DeclareLaunchArgument("sound_watch", default_value="true"),   # 큰 소리와 말한 방향을 /audio/*로 보냄
        DeclareLaunchArgument("voice_direction", default_value="true"),   # 대화 중 정면이나 부른 쪽이 아닌 데서 난 말은 넘어감
        DeclareLaunchArgument("bang_rms", default_value="15000.0"),
        # 천천히 쓰러진 사람 확인. Gemma 판단을 실제 사진으로 확인하기 전에는 log(기록만)로 둔다
        DeclareLaunchArgument("lying_check", default_value="log"),
        DeclareLaunchArgument("camera_height_m", default_value="0.0"),
        DeclareLaunchArgument("camera_tilt_deg", default_value="0.0"),
        DeclareLaunchArgument("lying_photo_dir", default_value=""),
        OpaqueFunction(function=start_camera),
        # 대화 노드를 켜면 "괜찮으세요?"는 대화 노드(은경)가 말하고, 대답은 care_emotion이 판단한다
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(str(pipeline)),
            condition=IfCondition(LaunchConfiguration("conversation")),
            launch_arguments={
                "enable_motion": LaunchConfiguration("enable_motion"),
                "base_frame": LaunchConfiguration("base_frame"),
                "arrival_tolerance_m": "0.25",
                "check_in": "false",
                "check_reply": "true",
            }.items(),
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(str(pipeline)),
            condition=UnlessCondition(LaunchConfiguration("conversation")),
            launch_arguments={
                "enable_motion": LaunchConfiguration("enable_motion"),
                "base_frame": LaunchConfiguration("base_frame"),
                "arrival_tolerance_m": "0.25",
                "wav_file": LaunchConfiguration("wav_file"),
            }.items(),
        ),
        Node(package="care_interaction", executable="conversation",
             output="screen", parameters=[talk], respawn=True, respawn_delay=2.0,
             condition=IfCondition(LaunchConfiguration("conversation"))),
        Node(package="care_navigation", executable="sound_turn", output="screen",   # "도와줘"나 큰 소리 쪽으로 돌기
             parameters=[{"enable_motion": ParameterValue(LaunchConfiguration("enable_motion"), value_type=bool)}],
             condition=IfCondition(LaunchConfiguration("sound_watch"))),
        Node(package="care_perception", executable="realsense_fall",
             output="screen", parameters=[perception]),
        Node(package="care_perception", executable="people_tracker",
             output="screen", parameters=[people],
             condition=IfCondition(LaunchConfiguration("people"))),
    ])
