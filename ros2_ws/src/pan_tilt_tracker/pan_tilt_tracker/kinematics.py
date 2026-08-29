"""Kamera projeksiyonu ve servo komut yardimcilari (ROS'tan bagimsiz).

Kullanilan cerceve kabulleri (Gazebo ile ayni):
  * Kamera optik ekseni link'in +X yonu, +Y sola, +Z yukari bakar.
  * pan  : Z ekseni etrafinda donus (+ sola)
  * tilt : Y ekseni etrafinda donus (+ asagi bakar)
  * Goruntude +u saga, +v asagi.

Bu kabullerden dogan isaret esleme:
  hedef saginda (err_x > 0)  -> pan komutu AZALMALI  -> PAN_SIGN = -1
  hedef asagida (err_y > 0)  -> tilt komutu ARTMALI  -> TILT_SIGN = +1
"""

from __future__ import annotations

import math

#: Denetleyici varsayilanlari; test/test_core.py ayni sabitlerle dogrular.
DEFAULT_PAN_SIGN = -1.0
DEFAULT_TILT_SIGN = 1.0


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def apply_rate(command: float, rate: float, dt: float, low: float, high: float) -> float:
    """Aci hizini pozisyon komutuna entegre eder ve eklem limitine kirpar."""
    return clamp(command + rate * dt, low, high)


def focal_length_px(width: int, hfov: float) -> float:
    """Yatay gorus acisindan piksel cinsinden odak uzakligi."""
    return (width / 2.0) / math.tan(hfov / 2.0)


def project_to_pixel(
    target: tuple[float, float, float],
    camera: tuple[float, float, float],
    pan: float,
    tilt: float,
    width: int = 640,
    height: int = 480,
    hfov: float = 1.0472,
) -> tuple[float, float, float, bool]:
    """Dunya koordinatindaki hedefi goruntu pikseline dusurur.

    Doner: (u, v, mesafe, gorunur_mu)
    """
    dx = target[0] - camera[0]
    dy = target[1] - camera[1]
    dz = target[2] - camera[2]

    # Dunya -> kamera: R = Rz(pan) * Ry(tilt), p_cam = R^T * d
    cos_p, sin_p = math.cos(pan), math.sin(pan)
    x1 = cos_p * dx + sin_p * dy
    y1 = -sin_p * dx + cos_p * dy
    z1 = dz

    cos_t, sin_t = math.cos(tilt), math.sin(tilt)
    x_cam = cos_t * x1 - sin_t * z1
    y_cam = y1
    z_cam = sin_t * x1 + cos_t * z1

    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    if x_cam <= 1e-6:  # kameranin arkasinda
        return 0.0, 0.0, distance, False

    focal = focal_length_px(width, hfov)
    u = width / 2.0 - focal * (y_cam / x_cam)
    v = height / 2.0 - focal * (z_cam / x_cam)
    visible = 0.0 <= u < width and 0.0 <= v < height
    return u, v, distance, visible
