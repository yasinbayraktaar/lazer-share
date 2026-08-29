#!/usr/bin/env python3
"""Nisan tahtasini Gazebo icinde gezdiren dugum.

Yayin:
    /target/cmd_vel   (geometry_msgs/Twist)  - ros_gz_bridge ile Gazebo'daki
                      VelocityControl eklentisine gider.

Abone (istege bagli, kapali dongu duzeltmesi icin):
    /model_poses      (tf2_msgs/TFMessage)   - Gazebo dinamik poz yayini

Hedef, kuleden sabit uzaklikta duran dusey bir duzlemde (y-z) hareket eder:
boylece levha her zaman kameraya dik kalir ve model hic donmedigi icin hiz
komutunun govde/dunya cercevesi ayrimi ortadan kalkar.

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

        # "figure8" | "horizontal" | "vertical" | "circle"
        self.declare_parameter("mode", "figure8")
        self.declare_parameter("distance", 2.5)     # m - kuleye uzaklik (x)
        self.declare_parameter("height", 1.0)       # m - ortalama yukseklik (z)
        self.declare_parameter("omega", 0.35)       # rad/s - salinim hizi
        self.declare_parameter("lateral_amplitude", 1.0)   # m - yatay genlik (y)
        self.declare_parameter("vertical_amplitude", 0.45)  # m - dikey genlik (z)
        self.declare_parameter("depth_amplitude", 0.25)     # m - yavas mesafe degisimi
        self.declare_parameter("rate", 50.0)        # Hz
        self.declare_parameter("model_name", "bullseye_target")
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
        """t aninda istenen (pozisyon, hiz) ikilisini dondurur.

        Hareket y-z duzlemindedir; x ekseninde sadece yavas bir mesafe
        degisimi vardir (hedefin goruntudeki boyutu degissin diye).
        """
        distance = float(self.get_parameter("distance").value)
        height = float(self.get_parameter("height").value)
        omega = float(self.get_parameter("omega").value)
        amp_y = float(self.get_parameter("lateral_amplitude").value)
        amp_z = float(self.get_parameter("vertical_amplitude").value)
        amp_x = float(self.get_parameter("depth_amplitude").value)
        mode = str(self.get_parameter("mode").value).lower()

        if mode == "horizontal":
            y, vy = amp_y * math.sin(omega * t), amp_y * omega * math.cos(omega * t)
            z, vz = 0.0, 0.0
        elif mode == "vertical":
            y, vy = 0.0, 0.0
            z, vz = amp_z * math.sin(omega * t), amp_z * omega * math.cos(omega * t)
        elif mode == "circle":
            y, vy = amp_y * math.sin(omega * t), amp_y * omega * math.cos(omega * t)
            z, vz = amp_z * math.cos(omega * t), -amp_z * omega * math.sin(omega * t)
        else:  # "figure8": yatayin iki kati frekansta dikey salinim
            y, vy = amp_y * math.sin(omega * t), amp_y * omega * math.cos(omega * t)
            z = amp_z * math.sin(2.0 * omega * t)
            vz = 2.0 * amp_z * omega * math.cos(2.0 * omega * t)

        # mesafe: cok yavas (yatay salinimin yarisi kadar) nefes alma hareketi
        x = distance + amp_x * math.sin(0.5 * omega * t)
        vx = 0.5 * amp_x * omega * math.cos(0.5 * omega * t)

        return (x, y, height + z), (vx, vy, vz)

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
