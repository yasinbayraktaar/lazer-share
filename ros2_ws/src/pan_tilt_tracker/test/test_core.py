"""ROS/Gazebo gerektirmeyen cekirdek testleri.

Calistirmak icin:  cd ros2_ws/src/pan_tilt_tracker && python3 -m pytest test -v
(Gereksinim: numpy, opencv-python, pytest)

Son test, sentetik bir delik-ignesi kamera modeliyle tum kapali dongu
zincirini (render -> OpenCV tespiti -> PID -> servo acisi) simule eder;
boylece isaret esleme ve kazanclar Gazebo'yu acmadan dogrulanabilir.
"""

import math

import cv2
import numpy as np
import pytest

from pan_tilt_tracker.detector import ColorDetector, annotate, normalized_error
from pan_tilt_tracker.kinematics import (
    DEFAULT_PAN_SIGN,
    DEFAULT_TILT_SIGN,
    apply_rate,
    clamp,
    project_to_pixel,
)
from pan_tilt_tracker.pid import PID

WIDTH, HEIGHT = 640, 480
HFOV = 1.0472
CAMERA = (0.0, 0.0, 0.32)


# --------------------------------------------------------------------- PID
def test_pid_zero_error_zero_output():
    assert PID(kp=2.0, kd=0.5).update(0.0, 0.02) == 0.0


def test_pid_respects_output_limit():
    pid = PID(kp=10.0, output_limit=1.5)
    assert pid.update(5.0, 0.02) == pytest.approx(1.5)
    assert pid.update(-5.0, 0.02) == pytest.approx(-1.5)


def test_pid_deadband_ignores_small_error():
    assert PID(kp=1.0, deadband=0.05).update(0.03, 0.02) == 0.0


def test_pid_integral_does_not_wind_up():
    pid = PID(kp=0.0, ki=5.0, i_limit=0.4, output_limit=10.0)
    for _ in range(500):
        pid.update(1.0, 0.02)
    assert abs(pid.update(1.0, 0.02)) <= 5.0 * 0.4 + 1e-6


def test_pid_drives_first_order_plant_to_setpoint():
    pid = PID(kp=0.8, ki=0.2, kd=0.05, output_limit=1.0)
    x = 1.0
    for _ in range(400):
        x += pid.update(-x, 0.02) * 0.02 * 5.0
    assert abs(x) < 0.05


# ----------------------------------------------------------------- dedektor
def _render(u: float, v: float, radius: float) -> np.ndarray:
    frame = np.full((HEIGHT, WIDTH, 3), (120, 95, 70), np.uint8)  # BGR arka plan
    cv2.circle(frame, (int(round(u)), int(round(v))), int(round(radius)), (25, 25, 235), -1)
    return frame


def test_color_detector_finds_red_ball():
    det = ColorDetector().detect(_render(420.0, 180.0, 26.0))
    assert det.found
    assert det.cx == pytest.approx(420.0, abs=2.0)
    assert det.cy == pytest.approx(180.0, abs=2.0)
    assert det.err_x > 0 and det.err_y < 0  # sagda ve yukarida


def test_color_detector_ignores_empty_scene():
    assert not ColorDetector().detect(np.full((HEIGHT, WIDTH, 3), (120, 95, 70), np.uint8)).found


def test_color_detector_ignores_tiny_noise():
    assert not ColorDetector(min_area=200.0).detect(_render(300.0, 240.0, 2.0)).found


def test_normalized_error_bounds():
    assert normalized_error(WIDTH / 2, HEIGHT / 2, WIDTH, HEIGHT) == (0.0, 0.0)
    assert normalized_error(WIDTH, HEIGHT, WIDTH, HEIGHT) == (1.0, 1.0)


def test_annotate_keeps_frame_shape():
    frame = _render(320.0, 240.0, 20.0)
    out = annotate(frame, ColorDetector().detect(frame), ["deneme"])
    assert out.shape == frame.shape
    assert out is not frame  # orijinal goruntu bozulmamali


# ------------------------------------------------------------- projeksiyon
def test_projection_center_and_signs():
    u, v, dist, visible = project_to_pixel((3.0, 0.0, CAMERA[2]), CAMERA, 0.0, 0.0)
    assert visible and (u, v) == pytest.approx((WIDTH / 2, HEIGHT / 2))
    assert dist == pytest.approx(3.0)

    # -y dunyada = goruntude sag
    u_right, _, _, _ = project_to_pixel((3.0, -1.0, CAMERA[2]), CAMERA, 0.0, 0.0)
    assert u_right > WIDTH / 2
    # daha yuksek hedef = goruntude yukari
    _, v_up, _, _ = project_to_pixel((3.0, 0.0, 2.0), CAMERA, 0.0, 0.0)
    assert v_up < HEIGHT / 2


def test_positive_tilt_looks_down():
    """+tilt asagi baktirir: yerdeki hedef goruntude merkeze yaklasir."""
    _, v_level, _, _ = project_to_pixel((3.0, 0.0, 0.0), CAMERA, 0.0, 0.0)
    _, v_tilted, _, _ = project_to_pixel((3.0, 0.0, 0.0), CAMERA, 0.0, 0.1)
    assert v_tilted < v_level


# ------------------------------------------------- kapali dongu (uctan uca)
def _closed_loop(target_fn, steps=600, dt=0.02, pan0=0.0, tilt0=0.0):
    """render -> tespit -> PID -> servo acisi dongusunu calistirir."""
    detector = ColorDetector()
    pan_pid = PID(kp=2.5, ki=2.0, kd=0.12, i_limit=1.0, output_limit=2.0, deadband=0.02)
    tilt_pid = PID(kp=2.0, ki=1.6, kd=0.10, i_limit=1.0, output_limit=2.0, deadband=0.02)
    pan, tilt = pan0, tilt0
    errors = []

    for i in range(steps):
        target = target_fn(i * dt)
        u, v, dist, visible = project_to_pixel(target, CAMERA, pan, tilt)
        if not visible:
            errors.append(None)
            continue
        radius = max(3.0, 0.15 * (WIDTH / 2.0) / math.tan(HFOV / 2.0) / max(0.3, dist))
        det = detector.detect(_render(u, v, radius))
        if not det.found:
            errors.append(None)
            continue
        errors.append(math.hypot(det.err_x, det.err_y))
        pan = apply_rate(pan, pan_pid.update(det.err_x, dt) * DEFAULT_PAN_SIGN, dt, -3.0, 3.0)
        tilt = apply_rate(tilt, tilt_pid.update(det.err_y, dt) * DEFAULT_TILT_SIGN, dt, -1.2, 1.2)
    return pan, tilt, errors


def test_closed_loop_centers_static_target():
    target = (3.0, 1.0, 1.5)  # baslangicta merkezden hayli uzak, ama kadraj icinde
    pan, tilt, errors = _closed_loop(lambda _t: target, steps=400)

    assert errors[-1] is not None and errors[-1] < 0.03, "hedef merkeze oturmadi"
    assert errors[-1] < errors[0]
    # Aci komutlari hedefin gercek yonune yakinsamali
    expected_pan = math.atan2(target[1], target[0])
    expected_tilt = -math.atan2(target[2] - CAMERA[2],
                                math.hypot(target[0], target[1]))
    assert pan == pytest.approx(expected_pan, abs=0.05)
    assert tilt == pytest.approx(expected_tilt, abs=0.05)


def test_closed_loop_follows_moving_target():
    def moving(t: float):
        theta = 1.0 * math.sin(0.35 * t)
        return (3.0 * math.cos(theta), 3.0 * math.sin(theta), 1.0 + 0.45 * math.sin(0.7 * t))

    _, _, errors = _closed_loop(moving, steps=1500)
    tracked = [e for e in errors[200:] if e is not None]
    assert len(tracked) > 1200, "hedef cogu adimda kaybedildi"
    assert max(tracked) < 0.12, "hareketli hedefte takip hatasi cok buyuk"
    assert sum(tracked) / len(tracked) < 0.06


def test_clamp_limits():
    assert clamp(5.0, -1.0, 1.0) == 1.0
    assert clamp(-5.0, -1.0, 1.0) == -1.0
    assert apply_rate(0.0, 10.0, 0.1, -0.5, 0.5) == 0.5
