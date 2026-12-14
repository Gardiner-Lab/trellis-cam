"""Fast colour segmentation: Excess-Green (or HSV) threshold + morphology + connected components.

No torch. Good for test data, uniform soil/tray backgrounds and as a quick fallback; it cannot
separate touching plants (the tracker splits those using previous-frame masks) and confuses
algae / green labels / green trays with plants.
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
               "work_max_side", "open_px", "close_px")

    def __init__(self, method: str = "exg", exg_threshold: Optional[float] = 0.10,
                 hue=(30, 90), min_saturation: int = 50, min_value: int = 35,
                 min_area_px: Optional[int] = None, work_max_side: int = 2048,
                 open_px: int = 2, close_px: int = 3):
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
        self.last_info = {}

    def describe(self) -> dict:
        return {"backend": self.name, "method": self.method, "exg_threshold": self.exg_threshold,
                "hue": list(self.hue), "min_saturation": self.min_saturation, "min_value": self.min_value,
                "min_area_px": self.min_area_px, "work_max_side": self.work_max_side,
                "open_px": self.open_px, "close_px": self.close_px}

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
        if self.open_px > 0:
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * self.open_px + 1,) * 2)
            m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
        if self.close_px > 0:
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * self.close_px + 1,) * 2)
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
        if f < 1:  # back to full resolution so areas are in full-res pixels (as scale.json)
            m = cv2.resize(m, (W, H), interpolation=cv2.INTER_LINEAR)
            m = np.where(m >= 128, 255, 0).astype(np.uint8)
        n, lab, stats, _c = cv2.connectedComponentsWithStats(m, connectivity=8)
        min_area = self.min_area_px if self.min_area_px is not None else max(20, int(H * W * 2e-5))
        dets = []
        for k in range(1, n):
            x, y, w, h, a = (int(v) for v in stats[k])
            if a < min_area:
                continue
            crop = lab[y:y + h, x:x + w] == k
            dets.append(Detection(x, y, crop, 1.0, "green"))
        self.last_info = {"device": "cpu", "elapsed_s": round(time.perf_counter() - t0, 4),
                          "n_components": n - 1, "work_scale": round(f, 4)}
        return dets
