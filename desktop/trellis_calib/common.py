"""Shared helpers: image I/O (unicode-safe), sRGB <-> linear, CIELAB and CIEDE2000."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import cv2
import numpy as np

# ---------------------------------------------------------------------------------------------
# image I/O (cv2.imread cannot open non-ASCII paths on Windows)


def read_image(path, flags: int = cv2.IMREAD_COLOR) -> Optional[np.ndarray]:
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


def write_image(path, img: np.ndarray, params=None) -> None:
    path = Path(path)
    ok, buf = cv2.imencode(path.suffix or ".png", img, params or [])
    if not ok:
        raise RuntimeError(f"cannot encode {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    buf.tofile(str(path))


def image_size(path) -> Optional[tuple]:
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        img = read_image(path)
        return None if img is None else (img.shape[1], img.shape[0])


def to_gray(img: np.ndarray) -> np.ndarray:
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


# ---------------------------------------------------------------------------------------------
# sRGB transfer function


def srgb_to_linear(v):
    """sRGB-encoded values in [0, 1] -> linear light (IEC 61966-2-1)."""
    v = np.asarray(v, dtype=np.float64)
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(v):
    v = np.clip(np.asarray(v, dtype=np.float64), 0.0, None)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.power(v, 1 / 2.4) - 0.055)


_LUT_TO_LIN = srgb_to_linear(np.arange(256) / 255.0).astype(np.float32)
_ENC_N = 16384
_LUT_TO_SRGB = np.clip(np.round(linear_to_srgb(np.arange(_ENC_N + 1) / _ENC_N) * 255), 0, 255).astype(np.uint8)


def u8_to_linear(img: np.ndarray) -> np.ndarray:
    """uint8 sRGB image -> float32 linear (fast LUT)."""
    return _LUT_TO_LIN[img]


def linear_to_u8(lin: np.ndarray) -> np.ndarray:
    """float linear image -> uint8 sRGB (fast LUT, clipped to [0, 1])."""
    idx = np.clip(lin * _ENC_N + 0.5, 0, _ENC_N).astype(np.int32)
    return _LUT_TO_SRGB[idx]


# ---------------------------------------------------------------------------------------------
# CIELAB (D65) and CIEDE2000

_M_RGB2XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                       [0.2126729, 0.7151522, 0.0721750],
                       [0.0193339, 0.1191920, 0.9503041]])
_WHITE_D65 = np.array([0.95047, 1.0, 1.08883])


def srgb_to_lab(rgb_u8) -> np.ndarray:
    """(N, 3) sRGB values in 0-255 (R, G, B order) -> CIELAB (D65 white)."""
    lin = srgb_to_linear(np.asarray(rgb_u8, dtype=np.float64) / 255.0)
    xyz = lin @ _M_RGB2XYZ.T / _WHITE_D65
    eps, kappa = 216 / 24389, 24389 / 27
    f = np.where(xyz > eps, np.cbrt(xyz), (kappa * xyz + 16) / 116)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def delta_e2000(lab1, lab2) -> np.ndarray:
    """CIEDE2000 colour difference (Sharma, Wu & Dalal 2005), vectorised over the last axis."""
    lab1, lab2 = np.asarray(lab1, np.float64), np.asarray(lab2, np.float64)
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cm = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cm ** 7 / (Cm ** 7 + 25.0 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp = L2 - L1
    dCp = C2p - C1p
    dhp = h2p - h1p
    dhp = np.where(dhp > 180, dhp - 360, dhp)
    dhp = np.where(dhp < -180, dhp + 360, dhp)
    dhp = np.where(C1p * C2p == 0, 0.0, dhp)
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp) / 2)
    Lpm = (L1 + L2) / 2
    Cpm = (C1p + C2p) / 2
    hsum = h1p + h2p
    hpm = np.where(np.abs(h1p - h2p) > 180, (hsum + 360) / 2, hsum / 2)
    hpm = np.where(hsum >= 360, np.where(np.abs(h1p - h2p) > 180, (hsum - 360) / 2, hpm), hpm)
    hpm = np.where(C1p * C2p == 0, hsum, hpm)
    T = (1 - 0.17 * np.cos(np.radians(hpm - 30)) + 0.24 * np.cos(np.radians(2 * hpm))
         + 0.32 * np.cos(np.radians(3 * hpm + 6)) - 0.20 * np.cos(np.radians(4 * hpm - 63)))
    dtheta = 30 * np.exp(-(((hpm - 275) / 25) ** 2))
    Rc = 2 * np.sqrt(Cpm ** 7 / (Cpm ** 7 + 25.0 ** 7))
    Sl = 1 + 0.015 * (Lpm - 50) ** 2 / np.sqrt(20 + (Lpm - 50) ** 2)
    Sc = 1 + 0.045 * Cpm
    Sh = 1 + 0.015 * Cpm * T
    Rt = -np.sin(np.radians(2 * dtheta)) * Rc
    return np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def stats(values) -> dict:
    v = np.asarray([x for x in np.ravel(values) if np.isfinite(x)], dtype=np.float64)
    if v.size == 0:
        return {"mean": None, "median": None, "max": None, "n": 0}
    return {"mean": round(float(v.mean()), 3), "median": round(float(np.median(v)), 3),
            "max": round(float(v.max()), 3), "n": int(v.size)}
