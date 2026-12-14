"""Per-channel brightness/colour deflicker gains and fast LUT application."""
from __future__ import annotations

import cv2
import numpy as np

GAIN_MIN, GAIN_MAX = 0.5, 2.0


def rolling_median(x: np.ndarray, window: int) -> np.ndarray:
    """Centered rolling median along axis 0 (window shrinks at the ends)."""
    h = max(1, window) // 2
    return np.array([np.median(x[max(0, i - h):i + h + 1], axis=0) for i in range(len(x))])


def compute_gains(means: np.ndarray, mode: str = "smooth", window: int = 15) -> np.ndarray:
    """means: (N, 3) BGR channel means -> (N, 3) gains clipped to [0.5, 2]."""
    means = np.asarray(means, np.float64).reshape(-1, 3)
    if mode == "off" or len(means) == 0:
        return np.ones_like(means)
    if mode == "flat":
        target = np.broadcast_to(np.median(means, axis=0), means.shape)
    elif mode == "smooth":
        target = rolling_median(means, window)
    else:
        raise ValueError(f"unknown deflicker mode {mode!r}")
    return np.clip(target / np.maximum(means, 1e-3), GAIN_MIN, GAIN_MAX)


def make_lut(gains) -> np.ndarray:
    ramp = np.arange(256, dtype=np.float64)[:, None] * np.asarray(gains, np.float64)[None, :]
    return np.clip(np.rint(ramp), 0, 255).astype(np.uint8).reshape(1, 256, 3)


def apply_gains(img: np.ndarray, gains) -> np.ndarray:
    if np.allclose(gains, 1.0):
        return img
    return cv2.LUT(img, make_lut(gains))
