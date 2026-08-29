"""Hedef tespiti: HSV renk esikleme (varsayilan) veya YOLO (istege bagli).

Bu modul ROS'tan bagimsizdir; sadece numpy + OpenCV kullanir. Boylece
sentetik goruntulerle test edilebilir (bkz. test/test_core.py).
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Detection:
    """Tek bir tespit sonucu.

    cx, cy   : piksel merkezi
    err_x/y  : goruntu merkezine gore normalize hata, [-1, 1]
               (+x saga, +y asagi)
    """

    found: bool
    cx: float = 0.0
    cy: float = 0.0
    radius: float = 0.0
    area: float = 0.0
    err_x: float = 0.0
    err_y: float = 0.0
    label: str = ""
    score: float = 0.0

    @staticmethod
    def empty() -> "Detection":
        return Detection(found=False)


def normalized_error(cx: float, cy: float, width: int, height: int) -> tuple[float, float]:
    """Piksel merkezini [-1, 1] araligina normalize edilmis hataya cevirir."""
    half_w = width / 2.0
    half_h = height / 2.0
    return (cx - half_w) / half_w, (cy - half_h) / half_h


class ColorDetector:
    """HSV renk araligiyla en buyuk lekeyi bulur.

    Kirmizi, HSV renk tekerleginde 0 civarinda sarildigi icin iki aralik
    desteklenir (lower1/upper1 ve lower2/upper2).
    """

    def __init__(
        self,
        lower1=(0, 120, 80),
        upper1=(10, 255, 255),
        lower2=(170, 120, 80),
        upper2=(180, 255, 255),
        min_area: float = 40.0,
        blur: int = 5,
    ) -> None:
        self.lower1 = np.array(lower1, dtype=np.uint8)
        self.upper1 = np.array(upper1, dtype=np.uint8)
        self.lower2 = np.array(lower2, dtype=np.uint8)
        self.upper2 = np.array(upper2, dtype=np.uint8)
        self.min_area = float(min_area)
        self.blur = int(blur)

    def mask(self, bgr: np.ndarray) -> np.ndarray:
        img = bgr
        if self.blur >= 3:
            k = self.blur | 1  # tek sayi olmali
            img = cv2.GaussianBlur(img, (k, k), 0)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, self.lower1, self.upper1)
        if self.upper2 is not None:
            mask = cv2.bitwise_or(mask, cv2.inRange(hsv, self.lower2, self.upper2))
        kernel = np.ones((5, 5), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        return mask

    def detect(self, bgr: np.ndarray) -> Detection:
        height, width = bgr.shape[:2]
        mask = self.mask(bgr)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return Detection.empty()

        best = max(contours, key=cv2.contourArea)
        area = float(cv2.contourArea(best))
        if area < self.min_area:
            return Detection.empty()

        moments = cv2.moments(best)
        if moments["m00"] <= 0.0:
            return Detection.empty()
        cx = moments["m10"] / moments["m00"]
        cy = moments["m01"] / moments["m00"]
        _, radius = cv2.minEnclosingCircle(best)

        err_x, err_y = normalized_error(cx, cy, width, height)
        return Detection(
            found=True,
            cx=cx,
            cy=cy,
            radius=float(radius),
            area=area,
            err_x=err_x,
            err_y=err_y,
            label="color",
            score=1.0,
        )


class YoloDetector:
    """Ultralytics YOLO sarmalayici (istege bagli bagimlilik).

    `pip install ultralytics` kurulu degilse yapicida ImportError firlatir;
    vision_node bu durumda otomatik olarak ColorDetector'a doner.
    """

    def __init__(
        self,
        model_path: str = "yolov8n.pt",
        conf: float = 0.35,
        classes: tuple[str, ...] = ("sports ball",),
        device: str = "cpu",
    ) -> None:
        from ultralytics import YOLO  # noqa: PLC0415 - istege bagli bagimlilik

        self.model = YOLO(model_path)
        self.conf = float(conf)
        self.device = device
        self.wanted = {c.lower() for c in classes} if classes else set()

    def detect(self, bgr: np.ndarray) -> Detection:
        height, width = bgr.shape[:2]
        results = self.model.predict(
            source=bgr, conf=self.conf, device=self.device, verbose=False
        )
        best: Detection | None = None
        for result in results:
            names = result.names
            for box in result.boxes:
                label = str(names[int(box.cls)]).lower()
                if self.wanted and label not in self.wanted:
                    continue
                score = float(box.conf)
                x1, y1, x2, y2 = (float(v) for v in box.xyxy[0])
                cx = (x1 + x2) / 2.0
                cy = (y1 + y2) / 2.0
                if best is not None and score <= best.score:
                    continue
                err_x, err_y = normalized_error(cx, cy, width, height)
                best = Detection(
                    found=True,
                    cx=cx,
                    cy=cy,
                    radius=max(x2 - x1, y2 - y1) / 2.0,
                    area=(x2 - x1) * (y2 - y1),
                    err_x=err_x,
                    err_y=err_y,
                    label=label,
                    score=score,
                )
        return best or Detection.empty()


def annotate(bgr: np.ndarray, det: Detection, extra_lines: list[str] | None = None) -> np.ndarray:
    """Goruntu uzerine nisangah, tespit cemberi ve durum yazisi cizer."""
    out = bgr.copy()
    height, width = out.shape[:2]
    cx0, cy0 = width // 2, height // 2

    # nisangah
    cv2.line(out, (cx0 - 18, cy0), (cx0 + 18, cy0), (255, 255, 255), 1)
    cv2.line(out, (cx0, cy0 - 18), (cx0, cy0 + 18), (255, 255, 255), 1)
    cv2.rectangle(out, (cx0 - 60, cy0 - 45), (cx0 + 60, cy0 + 45), (120, 120, 120), 1)

    if det.found:
        center = (int(round(det.cx)), int(round(det.cy)))
        radius = max(6, int(round(det.radius)))
        cv2.circle(out, center, radius, (0, 255, 0), 2)
        cv2.circle(out, center, 3, (0, 255, 0), -1)
        cv2.line(out, (cx0, cy0), center, (0, 200, 255), 1)
        text = f"{det.label} {det.score:.2f}" if det.label else "hedef"
        cv2.putText(out, text, (center[0] + radius + 6, center[1]),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1, cv2.LINE_AA)
        status = f"KILIT  err=({det.err_x:+.2f}, {det.err_y:+.2f})"
        color = (0, 255, 0)
    else:
        status = "HEDEF YOK"
        color = (0, 0, 255)

    cv2.rectangle(out, (0, 0), (width, 26), (0, 0, 0), -1)
    cv2.putText(out, status, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA)

    for i, line in enumerate(extra_lines or []):
        y = height - 8 - 18 * i
        cv2.putText(out, line, (8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (255, 255, 255), 1, cv2.LINE_AA)
    return out
