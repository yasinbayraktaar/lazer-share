#!/usr/bin/env python3
"""Hedef kureyi Gazebo icinde gezdiren dugum.

Yayin:
    /target/cmd_vel   (geometry_msgs/Twist)  - ros_gz_bridge ile Gazebo'daki
                      VelocityControl eklentisine gider.

Abone (istege bagli, kapali dongu duzeltmesi icin):
    /model_poses      (tf2_msgs/TFMessage)   - Gazebo dinamik poz yayini

Hiz entegrasyonu zamanla suruklenir; poz geri beslemesi varsa istenen
yorunge uzerinde P duzeltmesi uygulanir, yoksa sadece ileri besleme kullanilir.
"""

from __future__ import annotations

import math

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from tf2_msgs.msg import TFMessage


class TargetMover(Node):
    def __init__(self) -> None:
        super().__init__("target_mover")

        self.declare_parameter("mode", "arc")       # "arc" | "circle"
        self.declare_parameter("radius", 3.0)       # m - kuleye uzaklik
        self.declare_parameter("height", 1.0)       # m - ortalama yukseklik
        self.declare_parameter("omega", 0.35)       # rad/s - yatay salinim hizi
        self.declare_parameter("arc_amplitude", 1.0)  # rad - yay modunda acisal genlik
        self.declare_parameter("vertical_amplitude", 0.45)  # m
        self.declare_parameter("vertical_ratio", 2.0)  # dikey/yatay frekans orani
        self.declare_parameter("rate", 50.0)        # Hz
        self.declare_parameter("model_name", "target_ball")
        self.declare_parameter("position_gain", 1.5)  # kapali dongu P kazanci
        self.declare_parameter("use_pose_feedback", True)

        self.publisher = self.create_publisher(Twist, "/target/cmd_vel", 10)
        self.create_subscription(TFMessage, "/model_poses", self.on_poses, 10)

        self._actual: tuple[float, float, float] | None = None
        self._t0: float | None = None
        rate = float(self.get_parameter("rate").value)
        self.create_timer(1.0 / rate, self.on_timer)
        self.get_logger().info(
            f"target_mover hazir | mod: {self.get_parameter('mode').value}"
        )

    def on_poses(self, msg: TFMessage) -> None:
        wanted = str(self.get_parameter("model_name").value)
        for transform in msg.transforms:
            if transform.child_frame_id.split("/")[-1] == wanted:
                t = transform.transform.translation
                self._actual = (t.x, t.y, t.z)
                return

    # --------------------------------------------------------------- yorunge
    def trajectory(self, t: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """t aninda istenen (pozisyon, hiz) ikilisini dondurur."""
        radius = float(self.get_parameter("radius").value)
        height = float(self.get_parameter("height").value)
        omega = float(self.get_parameter("omega").value)
        amp_z = float(self.get_parameter("vertical_amplitude").value)
        ratio = float(self.get_parameter("vertical_ratio").value)
        mode = str(self.get_parameter("mode").value).lower()

        if mode == "circle":
            theta = omega * t
            theta_dot = omega
        else:  # "arc": kulenin onunde ileri geri suzulur
            amp = float(self.get_parameter("arc_amplitude").value)
            theta = amp * math.sin(omega * t)
            theta_dot = amp * omega * math.cos(omega * t)

        x = radius * math.cos(theta)
        y = radius * math.sin(theta)
        z = height + amp_z * math.sin(ratio * omega * t)

        vx = -radius * math.sin(theta) * theta_dot
        vy = radius * math.cos(theta) * theta_dot
        vz = amp_z * ratio * omega * math.cos(ratio * omega * t)
        return (x, y, z), (vx, vy, vz)

    def on_timer(self) -> None:
        now = self.get_clock().now().nanoseconds * 1e-9
        if self._t0 is None:
            self._t0 = now
        t = now - self._t0

        (px, py, pz), (vx, vy, vz) = self.trajectory(t)

        if self._actual is not None and bool(self.get_parameter("use_pose_feedback").value):
            gain = float(self.get_parameter("position_gain").value)
            ax, ay, az = self._actual
            vx += gain * (px - ax)
            vy += gain * (py - ay)
            vz += gain * (pz - az)

        twist = Twist()
        twist.linear.x = vx
        twist.linear.y = vy
        twist.linear.z = vz
        self.publisher.publish(twist)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = TargetMover()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
