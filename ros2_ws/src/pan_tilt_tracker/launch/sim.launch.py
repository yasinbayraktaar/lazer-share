#!/usr/bin/env python3
"""Tum sistemi tek komutla baslatir: Gazebo + kopru + gorus + PID + hedef.

Ornekler:
    ros2 launch pan_tilt_tracker sim.launch.py
    ros2 launch pan_tilt_tracker sim.launch.py detector:=yolo
    ros2 launch pan_tilt_tracker sim.launch.py headless:=true record_path:=/tmp/takip.mp4
    ros2 launch pan_tilt_tracker sim.launch.py target_mode:=circle image_view:=true
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    AppendEnvironmentVariable,
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    OpaqueFunction,
)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

PKG = "pan_tilt_tracker"


def _launch_setup(context, *args, **kwargs):
    share = get_package_share_directory(PKG)
    world = LaunchConfiguration("world").perform(context)
    headless = LaunchConfiguration("headless").perform(context).lower() in ("true", "1")
    verbose = LaunchConfiguration("verbose").perform(context)

    gz_args = f"-r -v {verbose} {world}"
    if headless:
        # sunucu-only + ekransiz kamera render'i (kamera topic'i yine calisir)
        gz_args = f"-s --headless-rendering {gz_args}"

    gz_sim = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(get_package_share_directory("ros_gz_sim"), "launch", "gz_sim.launch.py")
        ),
        launch_arguments={"gz_args": gz_args}.items(),
    )

    params_file = os.path.join(share, "config", "tracker.yaml")

    bridge = Node(
        package="ros_gz_bridge",
        executable="parameter_bridge",
        name="ros_gz_bridge",
        output="screen",
        parameters=[
            {
                "config_file": os.path.join(share, "config", "bridge.yaml"),
                "use_sim_time": True,
            }
        ],
    )

    vision = Node(
        package=PKG,
        executable="vision_node",
        name="vision_node",
        output="screen",
        parameters=[
            params_file,
            {
                "use_sim_time": True,
                "detector": LaunchConfiguration("detector"),
                "record_path": LaunchConfiguration("record_path"),
            },
        ],
    )

    controller = Node(
        package=PKG,
        executable="controller_node",
        name="controller_node",
        output="screen",
        parameters=[params_file, {"use_sim_time": True}],
    )

    mover = Node(
        package=PKG,
        executable="target_mover",
        name="target_mover",
        output="screen",
        parameters=[
            params_file,
            {"use_sim_time": True, "mode": LaunchConfiguration("target_mode")},
        ],
    )

    image_view = Node(
        package="rqt_image_view",
        executable="rqt_image_view",
        name="rqt_image_view",
        arguments=["/tracking/image_annotated"],
        condition=IfCondition(LaunchConfiguration("image_view")),
    )

    return [gz_sim, bridge, vision, controller, mover, image_view]


def generate_launch_description() -> LaunchDescription:
    share = get_package_share_directory(PKG)
    default_world = os.path.join(share, "worlds", "pan_tilt_world.sdf")
    models_dir = os.path.join(share, "models")

    return LaunchDescription(
        [
            DeclareLaunchArgument("world", default_value=default_world,
                                  description="Yuklenecek SDF dunya dosyasi"),
            DeclareLaunchArgument("headless", default_value="false",
                                  description="GUI'siz calistir (sunucu + ekransiz render)"),
            DeclareLaunchArgument(
                "detector", default_value="bullseye",
                description="'bullseye' (nisan tahtasi), 'color' (HSV) veya 'yolo'"),
            DeclareLaunchArgument("record_path", default_value="",
                                  description="Dolu ise cizimli goruntu mp4 olarak kaydedilir"),
            DeclareLaunchArgument(
                "target_mode", default_value="figure8",
                description="Hedef yorungesi: figure8 | horizontal | vertical | circle"),
            DeclareLaunchArgument("image_view", default_value="false",
                                  description="rqt_image_view penceresini de ac"),
            DeclareLaunchArgument("verbose", default_value="3",
                                  description="Gazebo log seviyesi (0-4)"),
            # SDF icindeki model://... yollarinin cozulmesi icin
            AppendEnvironmentVariable("GZ_SIM_RESOURCE_PATH", models_dir),
            AppendEnvironmentVariable("IGN_GAZEBO_RESOURCE_PATH", models_dir),
            OpaqueFunction(function=_launch_setup),
        ]
    )
