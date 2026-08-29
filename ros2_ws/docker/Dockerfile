# ROS 2 Jazzy + Gazebo Harmonic - pan-tilt takip simulasyonu
FROM ros:jazzy-ros-base

ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-jazzy-ros-gz \
      ros-jazzy-ros-gz-bridge \
      ros-jazzy-ros-gz-sim \
      ros-jazzy-cv-bridge \
      ros-jazzy-rqt-image-view \
      ros-jazzy-image-transport \
      python3-opencv \
      python3-numpy \
      python3-colcon-common-extensions \
      python3-pytest \
      mesa-utils \
      libgl1-mesa-dri \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /ws
COPY src /ws/src

RUN . /opt/ros/jazzy/setup.sh && colcon build --symlink-install

COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
CMD ["ros2", "launch", "pan_tilt_tracker", "sim.launch.py"]
