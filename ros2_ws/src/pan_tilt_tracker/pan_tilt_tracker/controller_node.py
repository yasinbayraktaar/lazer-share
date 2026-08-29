#!/usr/bin/env python3
"""Piksel hatasindan servo aci komutu ureten PID denetleyici dugumu.

Abone:
    /tracking/error        (geometry_msgs/Vector3Stamped)  - vision_node ciktisi

Yayin:
    /pan_position_cmd      (std_msgs/Float64)  - pan eklemi hedef acisi [rad]
    /tilt_position_cmd     (std_msgs/Float64)  - tilt eklemi hedef acisi [rad]
    /tracking/state        (std_msgs/String)   - TAKIP / BEKLE / TARAMA

Calisma mantigi (hiz tabanli, pozisyona entegre edilen kontrol):
    hata (normalize piksel) --PID--> aci hizi [rad/s] --entegral--> aci komutu

Sadece P ile hareketli hedefte kalici bir gecikme (lag) kalir: denge, hata
hedefin acisal hizini karsilayacak kadar buyudugunde kurulur. I terimi bu
gecikmeyi kapatir, D terimi asmayi (overshoot) sonumler. Varsayilan kazanclar
30 Hz kamera + servo gecikmesi modellenerek ayarlandi (bkz. test/test_core.py).
"""

from __future__ import annotations

import math

import rclpy
from geometry_msgs.msg import Vector3Stamped
from rclpy.node import Node
from std_msgs.msg import Float64, String

from pan_tilt_tracker.kinematics import (
    DEFAULT_PAN_SIGN,
    DEFAULT_TILT_SIGN,
    apply_rate,
    clamp,
)
from pan_tilt_tracker.pid import PID

TRACK = "TAKIP"
HOLD = "BEKLE"
SEARCH = "TARAMA"


class ControllerNode(Node):
    def __init__(self) -> None:
        super().__init__("controller_node")

        self.declare_parameter("control_rate", 50.0)
        # PID: normalize hata -> aci hizi (rad/s)
        self.declare_parameter("pan_kp", 2.5)
        self.declare_parameter("pan_ki", 2.0)
        self.declare_parameter("pan_kd", 0.12)
        self.declare_parameter("tilt_kp", 2.0)
        self.declare_parameter("tilt_ki", 1.6)
        self.declare_parameter("tilt_kd", 0.10)
        self.declare_parameter("max_rate", 2.0)          # rad/s
        self.declare_parameter("deadband", 0.02)         # normalize hata
        # Isaret esleme: +x hatasi (hedef sagda) icin pan acisi azalmali (saga don)
        self.declare_parameter("pan_sign", DEFAULT_PAN_SIGN)
        # +y hatasi (hedef asagida) icin tilt acisi artmali (asagi bak)
        self.declare_parameter("tilt_sign", DEFAULT_TILT_SIGN)
        self.declare_parameter("pan_limit", 3.0)         # rad
        self.declare_parameter("tilt_min", -1.2)         # rad
        self.declare_parameter("tilt_max", 1.2)          # rad
        self.declare_parameter("lost_timeout", 0.4)      # s - bu sureden sonra BEKLE
        self.declare_parameter("search_delay", 2.0)      # s - bu sureden sonra TARAMA
        self.declare_parameter("search_enabled", True)
        self.declare_parameter("search_speed", 0.35)     # rad/s
        self.declare_parameter("search_amplitude", 1.2)  # rad
        self.declare_parameter("search_tilt", 0.0)       # rad

        self.pan_pid = PID(
            kp=self._f("pan_kp"), ki=self._f("pan_ki"), kd=self._f("pan_kd"),
            i_limit=1.0, output_limit=self._f("max_rate"), deadband=self._f("deadband"),
        )
        self.tilt_pid = PID(
            kp=self._f("tilt_kp"), ki=self._f("tilt_ki"), kd=self._f("tilt_kd"),
            i_limit=1.0, output_limit=self._f("max_rate"), deadband=self._f("deadband"),
        )

        self.pan_cmd = 0.0
        self.tilt_cmd = 0.0
        self.err_x = 0.0
        self.err_y = 0.0
        self.detected = False
        self.last_seen: float | None = None
        self.mode = HOLD
        self._search_phase = 0.0

        self.pan_pub = self.create_publisher(Float64, "/pan_position_cmd", 10)
        self.tilt_pub = self.create_publisher(Float64, "/tilt_position_cmd", 10)
        self.state_pub = self.create_publisher(String, "/tracking/state", 10)
        self.create_subscription(Vector3Stamped, "/tracking/error", self.on_error, 10)

        rate = self._f("control_rate")
        self._dt = 1.0 / rate
        self._last_time = self._now()
        self.create_timer(self._dt, self.on_timer)
        self.get_logger().info(f"controller_node hazir | {rate:.0f} Hz PID")

    def _f(self, name: str) -> float:
        return float(self.get_parameter(name).value)

    def _now(self) -> float:
        return self.get_clock().now().nanoseconds * 1e-9

    # --------------------------------------------------------------- abonelik
    def on_error(self, msg: Vector3Stamped) -> None:
        self.err_x = msg.vector.x
        self.err_y = msg.vector.y
        self.detected = msg.vector.z > 0.5
        if self.detected:
            self.last_seen = self._now()

    # ----------------------------------------------------------- denetim dongusu
    def on_timer(self) -> None:
        now = self._now()
        dt = now - self._last_time
        if dt <= 0.0 or dt > 1.0:  # ilk adim veya saat sicramasi
            dt = self._dt
        self._last_time = now

        lost_for = math.inf if self.last_seen is None else now - self.last_seen
        fresh = self.detected and lost_for <= self._f("lost_timeout")

        if fresh:
            self._track(dt)
        elif self._f("search_delay") <= lost_for and bool(
            self.get_parameter("search_enabled").value
        ):
            self._search(dt)
        else:
            self._hold()

        self._publish()

    def _track(self, dt: float) -> None:
        if self.mode != TRACK:
            self.pan_pid.reset()
            self.tilt_pid.reset()
            self.mode = TRACK

        pan_rate = self.pan_pid.update(self.err_x, dt) * self._f("pan_sign")
        tilt_rate = self.tilt_pid.update(self.err_y, dt) * self._f("tilt_sign")

        self.pan_cmd = apply_rate(self.pan_cmd, pan_rate, dt,
                                  -self._f("pan_limit"), self._f("pan_limit"))
        self.tilt_cmd = apply_rate(self.tilt_cmd, tilt_rate, dt,
                                   self._f("tilt_min"), self._f("tilt_max"))

    def _hold(self) -> None:
        if self.mode != HOLD:
            self.pan_pid.reset()
            self.tilt_pid.reset()
            self.mode = HOLD
        # komutlar oldugu gibi korunur: kule son gorulen yone bakmaya devam eder

    def _search(self, dt: float) -> None:
        if self.mode != SEARCH:
            self.pan_pid.reset()
            self.tilt_pid.reset()
            self._search_phase = math.asin(
                clamp(self.pan_cmd / max(1e-6, self._f("search_amplitude")), -1.0, 1.0)
            )
            self.mode = SEARCH
        # yumusak sinusoidal tarama: mevcut acidan devam eder, sicrama olmaz
        self._search_phase += self._f("search_speed") * dt
        self.pan_cmd = clamp(
            self._f("search_amplitude") * math.sin(self._search_phase),
            -self._f("pan_limit"), self._f("pan_limit"),
        )
        target_tilt = self._f("search_tilt")
        self.tilt_cmd += clamp(target_tilt - self.tilt_cmd, -self._f("max_rate") * dt,
                               self._f("max_rate") * dt)

    def _publish(self) -> None:
        self.pan_pub.publish(Float64(data=float(self.pan_cmd)))
        self.tilt_pub.publish(Float64(data=float(self.tilt_cmd)))
        self.state_pub.publish(String(data=self.mode))


def main(args=None) -> None:
    rclpy.init(args=args)
    node = ControllerNode()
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
