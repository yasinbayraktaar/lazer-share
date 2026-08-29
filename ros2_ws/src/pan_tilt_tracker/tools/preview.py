#!/usr/bin/env python3
"""Gazebo/ROS kurmadan takip dongusunu izlemek icin ofis-ici onizleme.

Ayni cekirdek kodu kullanir (detector + pid + kinematics), sadece Gazebo'nun
yerine basit bir delik-ignesi kamera render'i koyar. Sonucu mp4 olarak yazar:

    python3 tools/preview.py --out /tmp/onizleme.mp4 --seconds 25

Amaci: kazanc ayarlarini ve isaret eslemesini hizlica gozle dogrulamak.
Gercek simulasyon icin: ros2 launch pan_tilt_tracker sim.launch.py
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pan_tilt_tracker.detector import BullseyeDetector, annotate  # noqa: E402
from pan_tilt_tracker.kinematics import (  # noqa: E402
    DEFAULT_PAN_SIGN,
    DEFAULT_TILT_SIGN,
    apply_rate,
    focal_length_px,
    project_to_pixel,
)
from pan_tilt_tracker.pid import PID  # noqa: E402

WIDTH, HEIGHT = 800, 600
HFOV = 0.8727                 # 50 derece - Gazebo modelindekiyle ayni
CAMERA = (0.0, 0.0, 0.32)
TARGET_OUTER_R = 0.09         # 18 cm dis daire
TARGET_PLATE_R = 0.13         # 26 cm beyaz zemin levhasinin yarisi

SKY = (196, 158, 115)     # BGR
GROUND = (92, 112, 96)
POST = (70, 72, 78)


def target_position(t: float, mode: str) -> tuple[float, float, float]:
    """target_mover dugumundeki yorungenin aynisi (y-z duzleminde hareket)."""
    distance, height, omega = 2.5, 1.0, 0.35
    amp_y, amp_z, amp_x = 1.0, 0.45, 0.25

    if mode == "horizontal":
        y, z = amp_y * math.sin(omega * t), 0.0
    elif mode == "vertical":
        y, z = 0.0, amp_z * math.sin(omega * t)
    elif mode == "circle":
        y, z = amp_y * math.sin(omega * t), amp_z * math.cos(omega * t)
    else:  # figure8
        y, z = amp_y * math.sin(omega * t), amp_z * math.sin(2.0 * omega * t)

    return (distance + amp_x * math.sin(0.5 * omega * t), y, height + z)


def draw_bullseye(frame: np.ndarray, u: float, v: float, radius_px: float) -> None:
    """Beyaz zemin + 18/12/6 cm konsantrik halkalari cizer.

    Levha her zaman kameraya dik oldugu icin daireler cember olarak cizilir;
    kule dondugunde olusan kucuk perspektif egimi burada ihmal edilir.
    """
    center = (int(round(u)), int(round(v)))
    plate = int(round(radius_px * TARGET_PLATE_R / TARGET_OUTER_R))
    cv2.rectangle(frame, (center[0] - plate, center[1] - plate),
                  (center[0] + plate, center[1] + plate), (238, 240, 240), -1)
    cv2.circle(frame, center, max(1, int(round(radius_px))), (22, 22, 22), -1)
    cv2.circle(frame, center, max(1, int(round(radius_px * 2.0 / 3.0))), (245, 246, 246), -1)
    cv2.circle(frame, center, max(1, int(round(radius_px / 3.0))), (22, 22, 22), -1)


def render_camera_view(pan: float, tilt: float, target: tuple[float, float, float]) -> np.ndarray:
    """Kule kamerasinin gordugunu kabaca ciz (gokyuzu, zemin, direkler, hedef)."""
    frame = np.empty((HEIGHT, WIDTH, 3), np.uint8)
    focal = focal_length_px(WIDTH, HFOV)
    horizon = int(round(HEIGHT / 2.0 + focal * math.tan(tilt)))
    frame[:, :] = SKY
    if horizon < HEIGHT:
        frame[max(0, horizon):, :] = GROUND

    # arka plandaki direkler: pan hareketini gozle takip edebilmek icin
    for i in range(24):
        angle = i * (2.0 * math.pi / 24.0)
        base = (7.0 * math.cos(angle), 7.0 * math.sin(angle), 0.0)
        top = (base[0], base[1], 2.2)
        u0, v0, _, _ = project_to_pixel(base, CAMERA, pan, tilt, WIDTH, HEIGHT, HFOV)
        u1, v1, _, _ = project_to_pixel(top, CAMERA, pan, tilt, WIDTH, HEIGHT, HFOV)
        if u0 == 0.0 and v0 == 0.0:  # kameranin arkasinda
            continue
        if -200 < u0 < WIDTH + 200:
            cv2.line(frame, (int(u0), int(v0)), (int(u1), int(v1)), POST, 4)

    u, v, dist, _ = project_to_pixel(target, CAMERA, pan, tilt, WIDTH, HEIGHT, HFOV)
    if dist > 0.3 and not (u == 0.0 and v == 0.0):
        draw_bullseye(frame, u, v, TARGET_OUTER_R * focal / dist)
    return frame


def render_map(pan: float, target: tuple[float, float, float], size: int = 220) -> np.ndarray:
    """Ustten gorunum: kule yonu, gorus konisi ve hedef."""
    panel = np.full((size, size, 3), (35, 35, 38), np.uint8)
    center = (size // 2, size // 2)
    scale = (size / 2 - 14) / 4.5  # 4.5 m yariçap sigsin

    cv2.circle(panel, center, int(3.0 * scale), (60, 60, 66), 1)
    for radius_m in (1.0, 2.0):
        cv2.circle(panel, center, int(radius_m * scale), (50, 50, 55), 1)

    def to_px(x: float, y: float) -> tuple[int, int]:
        # dunya +x yukari, +y sola cizilir
        return (int(center[0] - y * scale), int(center[1] - x * scale))

    half = HFOV / 2.0
    for edge in (pan - half, pan + half):
        cv2.line(panel, center, to_px(5.0 * math.cos(edge), 5.0 * math.sin(edge)),
                 (70, 140, 70), 1)
    cv2.line(panel, center, to_px(4.5 * math.cos(pan), 4.5 * math.sin(pan)), (90, 220, 90), 2)
    cv2.circle(panel, center, 5, (220, 220, 220), -1)
    cv2.circle(panel, to_px(target[0], target[1]), 6, (40, 40, 235), -1)
    cv2.putText(panel, "ustten gorunum", (8, size - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                (170, 170, 170), 1, cv2.LINE_AA)
    return panel


def _side_panel(pan: float, tilt: float, target: tuple[float, float, float],
                size: int) -> np.ndarray:
    """Ustten gorunumu tam boy bir sutuna yerlestirir, altina telemetri yazar."""
    column = np.full((HEIGHT, size, 3), (28, 28, 30), np.uint8)
    top = 16
    column[top:top + size, :] = render_map(pan, target, size)

    lines = [
        "TELEMETRI",
        f"pan   {math.degrees(pan):+7.1f} deg",
        f"tilt  {math.degrees(tilt):+7.1f} deg",
        f"hedef x {target[0]:+5.2f} m",
        f"      y {target[1]:+5.2f} m",
        f"      z {target[2]:+5.2f} m",
        f"mesafe  {math.dist(target, CAMERA):5.2f} m",
    ]
    y = top + size + 28
    for i, line in enumerate(lines):
        color = (150, 200, 150) if i == 0 else (215, 215, 215)
        cv2.putText(column, line, (12, y + 22 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.42,
                    color, 1, cv2.LINE_AA)
    return column


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="onizleme.mp4", help="cikti mp4 yolu")
    parser.add_argument("--seconds", type=float, default=25.0)
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--mode", default="figure8",
                        choices=["figure8", "horizontal", "vertical", "circle"])
    parser.add_argument("--pan-kp", type=float, default=2.5)
    parser.add_argument("--pan-ki", type=float, default=2.0)
    parser.add_argument("--pan-kd", type=float, default=0.12)
    parser.add_argument("--tilt-kp", type=float, default=2.0)
    parser.add_argument("--tilt-ki", type=float, default=1.6)
    parser.add_argument("--tilt-kd", type=float, default=0.10)
    parser.add_argument("--servo-tau", type=float, default=0.12,
                        help="servo 1. mertebe gecikmesi [s]")
    args = parser.parse_args()

    detector = BullseyeDetector()
    pan_pid = PID(kp=args.pan_kp, ki=args.pan_ki, kd=args.pan_kd, i_limit=1.0,
                  output_limit=2.0, deadband=0.02)
    tilt_pid = PID(kp=args.tilt_kp, ki=args.tilt_ki, kd=args.tilt_kd, i_limit=1.0,
                   output_limit=2.0, deadband=0.02)

    dt = 1.0 / args.fps
    pan = tilt = pan_cmd = tilt_cmd = 0.0
    frames = int(args.seconds * args.fps)
    map_size = 220

    writer = cv2.VideoWriter(args.out, cv2.VideoWriter_fourcc(*"mp4v"), args.fps,
                             (WIDTH + map_size, HEIGHT))
    if not writer.isOpened():
        print(f"Video acilamadi: {args.out}", file=sys.stderr)
        return 1

    hits = 0
    for i in range(frames):
        t = i * dt
        # servo dinamigi: komutu birinci mertebe gecikmeyle takip eder
        pan += (pan_cmd - pan) * min(1.0, dt / args.servo_tau)
        tilt += (tilt_cmd - tilt) * min(1.0, dt / args.servo_tau)

        target = target_position(t, args.mode)
        view = render_camera_view(pan, tilt, target)
        det = detector.detect(view)
        hits += 1 if det.found else 0

        if det.found:
            pan_cmd = apply_rate(pan_cmd, pan_pid.update(det.err_x, dt) * DEFAULT_PAN_SIGN,
                                 dt, -3.0, 3.0)
            tilt_cmd = apply_rate(tilt_cmd, tilt_pid.update(det.err_y, dt) * DEFAULT_TILT_SIGN,
                                  dt, -1.2, 1.2)

        overlay = annotate(view, det, [
            f"pan {math.degrees(pan):+6.1f}deg   tilt {math.degrees(tilt):+6.1f}deg",
            f"t {t:5.1f}s   kilit %{100.0 * hits / (i + 1):.0f}   "
            f"hedef {det.radius * 2:.0f}px   (onizleme: Gazebo yok)",
        ])
        canvas = np.hstack([overlay, _side_panel(pan, tilt, target, map_size)])
        writer.write(canvas)

    writer.release()
    print(f"Yazildi: {args.out}  ({frames} kare, kilit orani %{100.0 * hits / frames:.0f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
