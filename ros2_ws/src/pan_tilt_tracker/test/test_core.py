"""ROS/Gazebo gerektirmeyen cekirdek testleri.

Calistirmak icin:  cd ros2_ws/src/pan_tilt_tracker && python3 -m pytest test -v
(Gereksinim: numpy, opencv-python, pytest)

Son testler, sentetik bir delik-ignesi kamera modeliyle tum kapali dongu
zincirini (render -> nisan tahtasi tespiti -> PID -> servo acisi) simule eder;
boylece isaret esleme ve kazanclar Gazebo'yu acmadan dogrulanabilir.
"""

import math

import cv2
import numpy as np
import pytest

from pan_tilt_tracker.detector import BullseyeDetector, ColorDetector, annotate, normalized_error
from pan_tilt_tracker.kinematics import (
    DEFAULT_PAN_SIGN,
    DEFAULT_TILT_SIGN,
    apply_rate,
    clamp,
    focal_length_px,
    project_to_pixel,
)
from pan_tilt_tracker.pid import PID

# Gazebo kamerasiyla ayni: 800x600, 50 derece yatay gorus acisi
WIDTH, HEIGHT = 800, 600
HFOV = 0.8727
CAMERA = (0.0, 0.0, 0.32)
TARGET_OUTER_R = 0.09  # 18 cm dis daire

BACKGROUND = (120, 130, 125)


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


# ------------------------------------------------------- sahne olusturuculari
def render_bullseye(u: float, v: float, radius: float, rings: int = 3,
                    background=BACKGROUND) -> np.ndarray:
    """18/12/6 cm nisan tahtasini beyaz zemin levhasi uzerine cizer."""
    frame = np.full((HEIGHT, WIDTH, 3), background, np.uint8)
    center = (int(round(u)), int(round(v)))
    plate = int(round(radius * 0.13 / TARGET_OUTER_R))
    cv2.rectangle(frame, (center[0] - plate, center[1] - plate),
                  (center[0] + plate, center[1] + plate), (238, 240, 240), -1)
    cv2.circle(frame, center, int(round(radius)), (22, 22, 22), -1)
    if rings >= 2:
        cv2.circle(frame, center, int(round(radius * 2 / 3)), (245, 246, 246), -1)
    if rings >= 3:
        cv2.circle(frame, center, int(round(radius / 3)), (22, 22, 22), -1)
    return frame


def render_ball(u: float, v: float, radius: float) -> np.ndarray:
    frame = np.full((HEIGHT, WIDTH, 3), BACKGROUND, np.uint8)
    cv2.circle(frame, (int(round(u)), int(round(v))), int(round(radius)), (25, 25, 235), -1)
    return frame


# --------------------------------------------------- nisan tahtasi dedektoru
@pytest.mark.parametrize("radius", [60.0, 40.0, 25.0, 18.0, 12.0])
def test_bullseye_detected_across_scales(radius):
    det = BullseyeDetector().detect(render_bullseye(500.0, 220.0, radius))
    assert det.found, f"r={radius}px hedefte tespit yok"
    assert det.cx == pytest.approx(500.0, abs=1.5)
    assert det.cy == pytest.approx(220.0, abs=1.5)
    assert det.label == "bullseye"
    assert det.score > 0.5


def test_bullseye_error_signs():
    det = BullseyeDetector().detect(render_bullseye(WIDTH * 0.75, HEIGHT * 0.25, 30.0))
    assert det.found
    assert det.err_x > 0  # goruntude sagda
    assert det.err_y < 0  # goruntude yukarida


def test_bullseye_partial_pattern_accepted_with_lower_score():
    """Uzak hedefte merkez disk kaybolur; iki halka daha dusuk skorla gecerlidir."""
    full = BullseyeDetector().detect(render_bullseye(400.0, 300.0, 30.0, rings=3))
    partial = BullseyeDetector().detect(render_bullseye(400.0, 300.0, 30.0, rings=2))
    assert full.found and partial.found
    assert partial.score < full.score


def test_bullseye_rejects_plain_disc():
    """Halkasiz duz siyah daire nisan tahtasi degildir."""
    assert not BullseyeDetector().detect(render_bullseye(400.0, 300.0, 40.0, rings=1)).found


def test_bullseye_rejects_empty_and_noise():
    empty = np.full((HEIGHT, WIDTH, 3), BACKGROUND, np.uint8)
    noise = np.random.default_rng(0).integers(0, 255, (HEIGHT, WIDTH, 3), dtype=np.uint8)
    assert not BullseyeDetector().detect(empty).found
    assert not BullseyeDetector().detect(noise).found


def test_bullseye_survives_dark_background():
    det = BullseyeDetector().detect(render_bullseye(300.0, 400.0, 35.0, background=(40, 40, 45)))
    assert det.found
    assert det.cx == pytest.approx(300.0, abs=1.5)


# ----------------------------------------------------------- renk dedektoru
def test_color_detector_finds_red_ball():
    det = ColorDetector().detect(render_ball(520.0, 200.0, 26.0))
    assert det.found
    assert det.cx == pytest.approx(520.0, abs=2.0)
    assert det.err_x > 0 and det.err_y < 0


def test_color_detector_ignores_tiny_noise():
    assert not ColorDetector(min_area=200.0).detect(render_ball(400.0, 300.0, 2.0)).found


def test_normalized_error_bounds():
    assert normalized_error(WIDTH / 2, HEIGHT / 2, WIDTH, HEIGHT) == (0.0, 0.0)
    assert normalized_error(WIDTH, HEIGHT, WIDTH, HEIGHT) == (1.0, 1.0)


def test_annotate_keeps_frame_shape():
    frame = render_bullseye(400.0, 300.0, 30.0)
    out = annotate(frame, BullseyeDetector().detect(frame), ["deneme"])
    assert out.shape == frame.shape
    assert out is not frame  # orijinal goruntu bozulmamali


# ------------------------------------------------------------- projeksiyon
def test_projection_center_and_signs():
    u, v, dist, visible = project_to_pixel((2.5, 0.0, CAMERA[2]), CAMERA, 0.0, 0.0, WIDTH, HEIGHT,
                                           HFOV)
    assert visible and (u, v) == pytest.approx((WIDTH / 2, HEIGHT / 2))
    assert dist == pytest.approx(2.5)

    u_right, _, _, _ = project_to_pixel((2.5, -1.0, CAMERA[2]), CAMERA, 0.0, 0.0, WIDTH, HEIGHT,
                                        HFOV)
    assert u_right > WIDTH / 2  # -y dunyada = goruntude sag
    _, v_up, _, _ = project_to_pixel((2.5, 0.0, 2.0), CAMERA, 0.0, 0.0, WIDTH, HEIGHT, HFOV)
    assert v_up < HEIGHT / 2  # daha yuksek hedef = goruntude yukari


def test_positive_tilt_looks_down():
    """+tilt asagi baktirir: yerdeki hedef goruntude merkeze yaklasir."""
    _, v_level, _, _ = project_to_pixel((2.5, 0.0, 0.0), CAMERA, 0.0, 0.0, WIDTH, HEIGHT, HFOV)
    _, v_tilted, _, _ = project_to_pixel((2.5, 0.0, 0.0), CAMERA, 0.0, 0.1, WIDTH, HEIGHT, HFOV)
    assert v_tilted < v_level


def test_target_apparent_size_matches_geometry():
    """18 cm hedef 2.5 m'de yaklasik 60 piksel capinda gorunmeli."""
    diameter = 2.0 * TARGET_OUTER_R * focal_length_px(WIDTH, HFOV) / 2.5
    assert 55.0 < diameter < 70.0


# ------------------------------------------------- kapali dongu (uctan uca)
def _closed_loop(target_fn, steps=600, dt=0.02, pan0=0.0, tilt0=0.0):
    """render -> tespit -> PID -> servo acisi dongusunu calistirir."""
    detector = BullseyeDetector()
    pan_pid = PID(kp=2.5, ki=2.0, kd=0.12, i_limit=1.0, output_limit=2.0, deadband=0.02)
    tilt_pid = PID(kp=2.0, ki=1.6, kd=0.10, i_limit=1.0, output_limit=2.0, deadband=0.02)
    focal = focal_length_px(WIDTH, HFOV)
    pan, tilt = pan0, tilt0
    errors = []

    for i in range(steps):
        target = target_fn(i * dt)
        u, v, dist, visible = project_to_pixel(target, CAMERA, pan, tilt, WIDTH, HEIGHT, HFOV)
        if not visible:
            errors.append(None)
            continue
        det = detector.detect(render_bullseye(u, v, TARGET_OUTER_R * focal / max(0.3, dist)))
        if not det.found:
            errors.append(None)
            continue
        errors.append(math.hypot(det.err_x, det.err_y))
        pan = apply_rate(pan, pan_pid.update(det.err_x, dt) * DEFAULT_PAN_SIGN, dt, -3.0, 3.0)
        tilt = apply_rate(tilt, tilt_pid.update(det.err_y, dt) * DEFAULT_TILT_SIGN, dt, -1.2, 1.2)
    return pan, tilt, errors


def test_closed_loop_centers_static_target():
    target = (2.5, 0.8, 1.1)  # kadraj icinde ama merkezden uzak
    pan, tilt, errors = _closed_loop(lambda _t: target, steps=400)

    assert errors[-1] is not None and errors[-1] < 0.03, "hedef merkeze oturmadi"
    assert errors[-1] < errors[0]
    expected_pan = math.atan2(target[1], target[0])
    expected_tilt = -math.atan2(target[2] - CAMERA[2], math.hypot(target[0], target[1]))
    assert pan == pytest.approx(expected_pan, abs=0.05)
    assert tilt == pytest.approx(expected_tilt, abs=0.05)


def test_closed_loop_follows_moving_target():
    def figure_eight(t: float):
        """target_mover'in varsayilan yorungesi."""
        omega = 0.35
        return (2.5 + 0.25 * math.sin(0.5 * omega * t),
                1.0 * math.sin(omega * t),
                1.0 + 0.45 * math.sin(2.0 * omega * t))

    _, _, errors = _closed_loop(figure_eight, steps=1500)
    tracked = [e for e in errors[200:] if e is not None]
    assert len(tracked) > 1200, "hedef cogu adimda kaybedildi"
    assert max(tracked) < 0.15, "hareketli hedefte takip hatasi cok buyuk"
    assert sum(tracked) / len(tracked) < 0.07


def test_clamp_limits():
    assert clamp(5.0, -1.0, 1.0) == 1.0
    assert clamp(-5.0, -1.0, 1.0) == -1.0
    assert apply_rate(0.0, 10.0, 0.1, -0.5, 0.5) == 0.5
