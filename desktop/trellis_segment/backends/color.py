"""Fast colour segmentation: Excess-Green (or HSV) threshold + morphology + connected components.

No torch. Good for test data, uniform soil/tray backgrounds and as a quick fallback; it cannot
separate touching plants (the tracker splits those using previous-frame masks) and confuses
algae / green labels / green trays with plants.

Sizes are physical when the pipeline knows the scale (:meth:`ColorBackend.set_scale`): the minimum
area is ``min_area_mm2`` and the opening / closing radii are ``open_mm`` / ``close_mm``, converted
at the working image's mm/px. Without a scale the old pixel values are used (``min_area_px``, else
``max(20, 2e-5 x the full frame's pixels)``; ``open_px`` / ``close_px``).
"""
from __future__ import annotations

import time
from typing import List, Optional

import cv2
import numpy as np

from ..core import Detection
from . import Backend


def excess_green(image_bgr: np.ndarray) -> np.ndarray:
    """Chromatic ExG = 2g - r - b with r,g,b = channel / (R+G+B). Range [-1, 2]; plants > ~0.1."""
    b, g, r = cv2.split(image_bgr.astype(np.float32))
    s = cv2.add(cv2.add(b, g), r)
    s += 1e-6
    num = cv2.subtract(cv2.subtract(g * 2.0, r), b)
    return cv2.divide(num, s)


class ColorBackend(Backend):
    name = "color"
    OPTIONS = ("method", "exg_threshold", "hue", "min_saturation", "min_value", "min_area_px",
               "work_max_side", "open_px", "close_px", "min_area_mm2", "open_mm", "close_mm")

    def __init__(self, method: str = "exg", exg_threshold: Optional[float] = 0.10,
                 hue=(30, 90), min_saturation: int = 50, min_value: int = 35,
                 min_area_px: Optional[int] = None, work_max_side: int = 2048,
                 open_px: int = 2, close_px: int = 3, min_area_mm2: Optional[float] = None,
                 open_mm: Optional[float] = None, close_mm: Optional[float] = None):
        from ..resolution import CLOSE_MM, MIN_AREA_MM2_COLOR, OPEN_MM
        if method not in ("exg", "hsv"):
            raise ValueError("color method must be exg or hsv")
        self.method = method
        self.exg_threshold = exg_threshold  # None = Otsu (only sensible when plants are present)
        self.hue = tuple(hue)
        self.min_saturation = int(min_saturation)
        self.min_value = int(min_value)
        self.min_area_px = min_area_px
        self.work_max_side = int(work_max_side)
        self.open_px = int(open_px)
        self.close_px = int(close_px)
        self.min_area_mm2 = float(MIN_AREA_MM2_COLOR if min_area_mm2 is None else min_area_mm2)
        self.open_mm = float(OPEN_MM if open_mm is None else open_mm)
        self.close_mm = float(CLOSE_MM if close_mm is None else close_mm)
        self.mm_per_px: Optional[float] = None  # full-resolution scale (set_scale)
        self.frame_size = None
        self.last_info = {}

    def describe(self) -> dict:
        return {"backend": self.name, "method": self.method, "exg_threshold": self.exg_threshold,
                "hue": list(self.hue), "min_saturation": self.min_saturation, "min_value": self.min_value,
                "min_area_px": self.min_area_px, "work_max_side": self.work_max_side,
                "open_px": self.open_px, "close_px": self.close_px, "min_area_mm2": self.min_area_mm2,
                "open_mm": self.open_mm, "close_mm": self.close_mm}

    def set_scale(self, mm_per_px: Optional[float], frame_size=None) -> None:
        """Full-resolution mm/px of the frames (None = unknown: pixel defaults) and the full frame
        size (the pixel default of the minimum area depends on it, not on a tray crop)."""
        self.mm_per_px = float(mm_per_px) if mm_per_px else None
        self.frame_size = tuple(frame_size) if frame_size else None

    def min_area(self, H: int, W: int) -> int:
        from ..resolution import mm2_to_px
        if self.min_area_px is not None:
            return int(self.min_area_px)
        if self.mm_per_px:
            return mm2_to_px(self.min_area_mm2, self.mm_per_px)
        fw, fh = self.frame_size or (W, H)
        return max(20, int(fh * fw * 2e-5))

    def morph_px(self, work_scale: float):
        """(open, close) radii in working-image pixels."""
        if not self.mm_per_px:
            return self.open_px, self.close_px
        wmm = self.mm_per_px / work_scale
        return int(round(self.open_mm / wmm)), int(round(self.close_mm / wmm))

    def plant_mask(self, image_bgr: np.ndarray) -> np.ndarray:
        """Binary uint8 (0/255) plant mask at the image's own resolution."""
        if self.method == "exg":
            exg = excess_green(image_bgr)
            ch = cv2.split(image_bgr)
            v = cv2.max(cv2.max(ch[0], ch[1]), ch[2])
            if self.exg_threshold is None:
                e8 = np.clip((exg + 1) * 85, 0, 255).astype(np.uint8)
                thr, m = cv2.threshold(e8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                m = m.astype(bool)
            else:
                m = exg > self.exg_threshold
            m &= v >= self.min_value
        else:
            hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
            lo = np.array([self.hue[0] / 2, self.min_saturation, self.min_value], np.uint8)  # OpenCV H is 0-179
            hi = np.array([self.hue[1] / 2, 255, 255], np.uint8)
            m = cv2.inRange(hsv, lo, hi).astype(bool)
        return m.astype(np.uint8) * 255

    def segment(self, image_bgr: np.ndarray) -> List[Detection]:
        t0 = time.perf_counter()
        H, W = image_bgr.shape[:2]
        f = min(1.0, self.work_max_side / float(max(H, W))) if self.work_max_side else 1.0
        work = cv2.resize(image_bgr, (max(1, round(W * f)), max(1, round(H * f))),
                          interpolation=cv2.INTER_AREA) if f < 1 else image_bgr
        m = self.plant_mask(work)
        open_px, close_px = self.morph_px(f)
        if open_px > 0:
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * open_px + 1,) * 2)
            m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
        if close_px > 0:
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * close_px + 1,) * 2)
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
        if f < 1:  # back to full resolution so areas are in full-res pixels (as scale.json)
            m = cv2.resize(m, (W, H), interpolation=cv2.INTER_LINEAR)
            m = np.where(m >= 128, 255, 0).astype(np.uint8)
        n, lab, stats, _c = cv2.connectedComponentsWithStats(m, connectivity=8)
        min_area = self.min_area(H, W)
        dets = []
        for k in range(1, n):
            x, y, w, h, a = (int(v) for v in stats[k])
            if a < min_area:
                continue
            crop = lab[y:y + h, x:x + w] == k
            dets.append(Detection(x, y, crop, 1.0, "green"))
        self.last_info = {"device": "cpu", "elapsed_s": round(time.perf_counter() - t0, 4),
                          "n_components": n - 1, "work_scale": round(f, 4), "input_scale": round(f, 4),
                          "min_area_px": min_area, "open_px": open_px, "close_px": close_px}
        if self.mm_per_px:
            self.last_info["px_per_cm_effective"] = round(10.0 / self.mm_per_px * f, 2)
        return dets
