"""Hedef tespiti: konsantrik nisan tahtasi (varsayilan), HSV renk esikleme veya YOLO.

Bu modul ROS'tan bagimsizdir; sadece numpy + OpenCV kullanir. Boylece
sentetik goruntulerle test edilebilir (bkz. test/test_core.py).
"""

from __future__ import annotations

import math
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


class BullseyeDetector:
    """Konsantrik nisan tahtasi (siyah-beyaz halkalar) dedektoru.

    Hedef: dista siyah halka (18 cm), ortada beyaz halka (12 cm), merkezde
    siyah disk (6 cm). Renk bilgisi yok, o yuzden renk esikleme calismaz;
    bunun yerine ikili goruntudeki **ic ice kontur zinciri** aranir.

    Goruntu ters ikili hale getirilince (siyah = on plan) desen sudur:

        A  : dis siyah halkanin dis siniri        (seviye 0)
        └─ B : halkanin ic siniri = beyaz halka   (A'nin deligi)
           └─ C : merkezdeki siyah disk           (B'nin cocugu)

    Bu zincir, ayni merkezi paylasan ve yaricap oranlari 3 : 2 : 1 olan uc
    kontur demektir. Tek basina siyah bir daire (veya rastgele bir golge) bu
    zinciri olusturamaz; dedektoru gurultuye karsi saglam yapan da budur.

    Hedef uzaktayken merkez disk birkac piksele duser ve C bulunamayabilir;
    bu durumda A + B ikilisi (oran 3 : 2) daha dusuk skorla kabul edilir.
    """

    def __init__(
        self,
        min_area: float = 60.0,
        center_tolerance: float = 0.25,
        ratio_tolerance: float = 0.25,
        min_circularity: float = 0.65,
        dark_threshold: int = 90,
        min_contrast: float = 35.0,
        blur: int = 3,
    ) -> None:
        #: en kucuk kabul edilebilir dis kontur alani [piksel^2]
        self.min_area = float(min_area)
        #: merkezlerin ust uste binme toleransi (dis yaricapin katı olarak)
        self.center_tolerance = float(center_tolerance)
        #: yaricap orani sapma toleransi (0.35 = %35)
        self.ratio_tolerance = float(ratio_tolerance)
        self.min_circularity = float(min_circularity)
        #: sabit esik denemesi icin gri seviye (Otsu ile birlikte denenir)
        self.dark_threshold = int(dark_threshold)
        #: siyah halka ile beyaz halka arasinda beklenen en az gri fark
        self.min_contrast = float(min_contrast)
        self.blur = int(blur)

    # ------------------------------------------------------------ yardimcilar
    def _binaries(self, gray: np.ndarray) -> list[np.ndarray]:
        """Farkli isik kosullari icin birkac ikili goruntu adayi uretir."""
        candidates = []
        _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        candidates.append(otsu)
        _, fixed = cv2.threshold(gray, self.dark_threshold, 255, cv2.THRESH_BINARY_INV)
        candidates.append(fixed)
        candidates.append(
            cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                  cv2.THRESH_BINARY_INV, 31, 5)
        )
        return candidates

    @staticmethod
    def _centroid(contour) -> tuple[float, float] | None:
        moments = cv2.moments(contour)
        if moments["m00"] <= 0.0:
            return None
        return moments["m10"] / moments["m00"], moments["m01"] / moments["m00"]

    @staticmethod
    def _circularity(contour) -> float:
        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0.0:
            return 0.0
        return float(4.0 * np.pi * cv2.contourArea(contour) / (perimeter * perimeter))

    @staticmethod
    def _ring_mean(gray: np.ndarray, cx: float, cy: float, radius: float,
                   samples: int = 24) -> float | None:
        """Verilen yaricaptaki cember uzerinde ortalama gri deger."""
        height, width = gray.shape[:2]
        values = []
        for i in range(samples):
            angle = 2.0 * np.pi * i / samples
            x = int(round(cx + radius * np.cos(angle)))
            y = int(round(cy + radius * np.sin(angle)))
            if 0 <= x < width and 0 <= y < height:
                values.append(float(gray[y, x]))
        if len(values) < samples // 2:
            return None
        return sum(values) / len(values)

    def _contrast(self, gray: np.ndarray, cx: float, cy: float,
                  r_outer: float, r_middle: float) -> float | None:
        """Siyah halka / beyaz halka kontrastini olcer.

        Kontur zinciri dogru orandaysa bile desen gercekten siyah-beyaz-siyah
        olmayabilir (esikleme artefaktlari boyle sahte zincirler uretir).
        Bu kontrol dogrudan gri degerlere bakarak onu eler.
        """
        dark = self._ring_mean(gray, cx, cy, (r_outer + r_middle) / 2.0)
        bright = self._ring_mean(gray, cx, cy, r_middle * 0.82)
        if dark is None or bright is None:
            return None
        return bright - dark

    def _score_chain(self, outer, middle, inner, gray) -> tuple[float, float, float, float] | None:
        """Aday zinciri dogrular; (skor, cx, cy, yaricap) dondurur."""
        outer_center = self._centroid(outer)
        middle_center = self._centroid(middle)
        if outer_center is None or middle_center is None:
            return None

        (ox, oy), r_outer = cv2.minEnclosingCircle(outer)
        _, r_middle = cv2.minEnclosingCircle(middle)
        if r_outer <= 0.0 or r_middle <= 0.0:
            return None
        if cv2.contourArea(outer) < self.min_area:
            return None
        if self._circularity(outer) < self.min_circularity:
            return None

        tolerance_px = self.center_tolerance * r_outer
        if math.dist(outer_center, middle_center) > tolerance_px:
            return None

        # yaricap oranlari: dis/orta = 18/12 = 1.5, dis/ic = 18/6 = 3.0
        errors = [abs(r_outer / r_middle - 1.5) / 1.5]
        centers = [outer_center, middle_center]
        radii = [r_outer, r_middle]

        if inner is not None:
            inner_center = self._centroid(inner)
            _, r_inner = cv2.minEnclosingCircle(inner)
            if inner_center is not None and r_inner > 0.0:
                if math.dist(outer_center, inner_center) <= tolerance_px:
                    errors.append(abs(r_outer / r_inner - 3.0) / 3.0)
                    centers.append(inner_center)
                    radii.append(r_inner)

        if max(errors) > self.ratio_tolerance:
            return None

        # Merkez tahmini: bulunan tum halkalarin ortalamasi (gurultuyu bastirir)
        cx = sum(c[0] for c in centers) / len(centers)
        cy = sum(c[1] for c in centers) / len(centers)

        contrast = self._contrast(gray, cx, cy, r_outer, radii[1])
        if contrast is None or contrast < self.min_contrast:
            return None

        ratio_score = 1.0 - (sum(errors) / len(errors)) / max(1e-6, self.ratio_tolerance)
        level_bonus = 1.0 if len(centers) == 3 else 0.65  # 3 halka = tam desen
        score = max(0.0, min(1.0, 0.35 + 0.65 * ratio_score)) * level_bonus
        return score, cx, cy, r_outer

    # ------------------------------------------------------------------ ana
    def detect(self, bgr: np.ndarray) -> Detection:
        height, width = bgr.shape[:2]
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        if self.blur >= 3:
            gray = cv2.GaussianBlur(gray, (self.blur | 1, self.blur | 1), 0)

        best: Detection = Detection.empty()
        for binary in self._binaries(gray):
            contours, hierarchy = cv2.findContours(binary, cv2.RETR_TREE,
                                                   cv2.CHAIN_APPROX_SIMPLE)
            if hierarchy is None:
                continue
            hierarchy = hierarchy[0]  # [next, prev, first_child, parent]

            for index, contour in enumerate(contours):
                child = hierarchy[index][2]
                if child < 0:
                    continue  # deligi yok -> halka degil
                # Halkanin ic siniri (B) ve varsa merkez disk (C)
                while child >= 0:
                    grandchild = hierarchy[child][2]
                    result = self._score_chain(
                        contour, contours[child],
                        contours[grandchild] if grandchild >= 0 else None,
                        gray,
                    )
                    if result is not None and result[0] > best.score:
                        score, cx, cy, radius = result
                        err_x, err_y = normalized_error(cx, cy, width, height)
                        best = Detection(
                            found=True,
                            cx=cx,
                            cy=cy,
                            radius=radius,
                            area=float(cv2.contourArea(contour)),
                            err_x=err_x,
                            err_y=err_y,
                            label="bullseye",
                            score=score,
                        )
                    child = hierarchy[child][0]  # ayni seviyedeki sonraki delik
        return best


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
