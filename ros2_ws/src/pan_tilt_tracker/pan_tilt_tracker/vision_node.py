#!/usr/bin/env python3
"""Kamera goruntusunden hedefi bulup piksel hatasini yayinlayan ROS 2 dugumu.

Abone:
    /camera/image_raw          (sensor_msgs/Image)   - Gazebo kamerasi
    /tracking/state            (std_msgs/String)     - denetleyici modu (bilgi amacli)
    /joint_states              (sensor_msgs/JointState) - eklem acilari (bilgi amacli)

Yayin:
    /tracking/error            (geometry_msgs/Vector3Stamped)
                               x = yatay normalize hata [-1, 1] (+ saga)
                               y = dikey  normalize hata [-1, 1] (+ asagi)
                               z = 1.0 tespit var, 0.0 yok
    /tracking/image_annotated  (sensor_msgs/Image)   - cizimli goruntu
"""

from __future__ import annotations

import math

import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Vector3Stamped
from rclpy.node import Node
from rclpy.qos import QoSDurabilityPolicy, QoSHistoryPolicy, QoSProfile, QoSReliabilityPolicy
from sensor_msgs.msg import Image, JointState
from std_msgs.msg import String

from pan_tilt_tracker.detector import (
    BullseyeDetector,
    ColorDetector,
    Detection,
    YoloDetector,
    annotate,
)

SENSOR_QOS = QoSProfile(
    reliability=QoSReliabilityPolicy.BEST_EFFORT,
    durability=QoSDurabilityPolicy.VOLATILE,
    history=QoSHistoryPolicy.KEEP_LAST,
    depth=1,
)


class VisionNode(Node):
    def __init__(self) -> None:
        super().__init__("vision_node")

        self.declare_parameter("image_topic", "/camera/image_raw")
        # "bullseye" (konsantrik nisan tahtasi) | "color" (HSV) | "yolo"
        self.declare_parameter("detector", "bullseye")
        self.declare_parameter("hsv_lower1", [0, 120, 80])
        self.declare_parameter("hsv_upper1", [10, 255, 255])
        self.declare_parameter("hsv_lower2", [170, 120, 80])
        self.declare_parameter("hsv_upper2", [180, 255, 255])
        self.declare_parameter("min_area", 60.0)
        self.declare_parameter("blur", 5)
        # bullseye dedektoru
        self.declare_parameter("center_tolerance", 0.25)
        self.declare_parameter("ratio_tolerance", 0.25)
        self.declare_parameter("min_circularity", 0.65)
        self.declare_parameter("dark_threshold", 90)
        self.declare_parameter("min_contrast", 35.0)
        self.declare_parameter("yolo_model", "yolov8n.pt")
        self.declare_parameter("yolo_conf", 0.35)
        self.declare_parameter("yolo_classes", ["sports ball"])
        self.declare_parameter("publish_annotated", True)
        self.declare_parameter("record_path", "")  # dolu ise mp4 kaydi al
        self.declare_parameter("record_fps", 30.0)

        self.bridge = CvBridge()
        self.detector = self._build_detector()

        self.pan_angle = 0.0
        self.tilt_angle = 0.0
        self.mode = "-"
        self.frames = 0
        self.hits = 0
        self._writer = None
        self._last_stamp: float | None = None
        self._fps = 0.0

        self.error_pub = self.create_publisher(Vector3Stamped, "/tracking/error", 10)
        self.image_pub = self.create_publisher(Image, "/tracking/image_annotated", 1)

        image_topic = self.get_parameter("image_topic").value
        self.create_subscription(Image, image_topic, self.on_image, SENSOR_QOS)
        self.create_subscription(JointState, "/joint_states", self.on_joints, 10)
        self.create_subscription(String, "/tracking/state", self.on_state, 10)

        self.get_logger().info(
            f"vision_node hazir | goruntu: {image_topic} | dedektor: {self.detector_name}"
        )

    # ---------------------------------------------------------------- kurulum
    def _build_detector(self):
        requested = str(self.get_parameter("detector").value).lower()
        if requested == "yolo":
            try:
                detector = YoloDetector(
                    model_path=str(self.get_parameter("yolo_model").value),
                    conf=float(self.get_parameter("yolo_conf").value),
                    classes=tuple(self.get_parameter("yolo_classes").value),
                )
                self.detector_name = "yolo"
                return detector
            except Exception as exc:  # ultralytics yok / model indirilemedi
                self.get_logger().warn(
                    f"YOLO baslatilamadi ({exc}); bullseye dedektorune donuluyor."
                )
        if requested == "color":
            self.detector_name = "color"
            return ColorDetector(
                lower1=tuple(int(v) for v in self.get_parameter("hsv_lower1").value),
                upper1=tuple(int(v) for v in self.get_parameter("hsv_upper1").value),
                lower2=tuple(int(v) for v in self.get_parameter("hsv_lower2").value),
                upper2=tuple(int(v) for v in self.get_parameter("hsv_upper2").value),
                min_area=float(self.get_parameter("min_area").value),
                blur=int(self.get_parameter("blur").value),
            )

        self.detector_name = "bullseye"
        return BullseyeDetector(
            min_area=float(self.get_parameter("min_area").value),
            center_tolerance=float(self.get_parameter("center_tolerance").value),
            ratio_tolerance=float(self.get_parameter("ratio_tolerance").value),
            min_circularity=float(self.get_parameter("min_circularity").value),
            dark_threshold=int(self.get_parameter("dark_threshold").value),
            min_contrast=float(self.get_parameter("min_contrast").value),
        )

    # --------------------------------------------------------------- abonelik
    def on_joints(self, msg: JointState) -> None:
        for name, position in zip(msg.name, msg.position):
            if name == "pan_joint":
                self.pan_angle = position
            elif name == "tilt_joint":
                self.tilt_angle = position

    def on_state(self, msg: String) -> None:
        self.mode = msg.data

    def on_image(self, msg: Image) -> None:
        try:
            frame = self.bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
        except Exception as exc:
            self.get_logger().error(f"Goruntu donusturulemedi: {exc}")
            return

        det: Detection = self.detector.detect(frame)
        self.frames += 1
        self.hits += 1 if det.found else 0
        self._update_fps(msg)

        out = Vector3Stamped()
        out.header = msg.header
        out.vector.x = float(det.err_x)
        out.vector.y = float(det.err_y)
        out.vector.z = 1.0 if det.found else 0.0
        self.error_pub.publish(out)

        if self.get_parameter("publish_annotated").value or self._recording_wanted():
            lines = [
                f"pan {math.degrees(self.pan_angle):+6.1f}deg   "
                f"tilt {math.degrees(self.tilt_angle):+6.1f}deg",
                f"mod {self.mode}   dedektor {self.detector_name}   "
                f"{self._fps:4.1f} fps   kilit %{100.0 * self.hits / max(1, self.frames):.0f}",
            ]
            annotated = annotate(frame, det, lines)
            if self.get_parameter("publish_annotated").value:
                out_msg = self.bridge.cv2_to_imgmsg(annotated, encoding="bgr8")
                out_msg.header = msg.header
                self.image_pub.publish(out_msg)
            self._record(annotated)

    # ------------------------------------------------------------------ kayit
    def _recording_wanted(self) -> bool:
        return bool(str(self.get_parameter("record_path").value))

    def _record(self, frame) -> None:
        if not self._recording_wanted():
            return
        if self._writer is None:
            import cv2

            path = str(self.get_parameter("record_path").value)
            fps = float(self.get_parameter("record_fps").value)
            height, width = frame.shape[:2]
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            self._writer = cv2.VideoWriter(path, fourcc, fps, (width, height))
            if not self._writer.isOpened():
                self.get_logger().error(f"Video kaydi acilamadi: {path}")
                self._writer = None
                return
            self.get_logger().info(f"Video kaydi basladi: {path}")
        self._writer.write(frame)

    def _update_fps(self, msg: Image) -> None:
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        if self._last_stamp is not None:
            dt = stamp - self._last_stamp
            if dt > 0.0:
                self._fps = 0.9 * self._fps + 0.1 * (1.0 / dt) if self._fps else 1.0 / dt
        self._last_stamp = stamp

    def destroy_node(self) -> bool:
        if self._writer is not None:
            self._writer.release()
            self.get_logger().info("Video kaydi kapatildi.")
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = VisionNode()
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
