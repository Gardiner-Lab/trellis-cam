"""Flat field: a smooth gain map that undoes lens vignetting and uneven illumination, fitted to
shots of a uniform matte sheet covering the tray (optionally minus a dark frame)."""
from __future__ import annotations

from typing import List, Optional, Sequence

import cv2
import numpy as np

from .common import u8_to_linear

MAP_W = 128             # stored gain map width (height follows the aspect ratio)
DEGREE = 6              # 2-D polynomial degree fitted to log(shading)
GAIN_MIN, GAIN_MAX = 0.25, 6.0
VALID_FRAC = 0.25       # pixels darker than this fraction of the bright level are not "sheet"
UNIF_PASS = 0.03        # residual non-uniformity after correction (std / mean)


def _poly_terms(x: np.ndarray, y: np.ndarray, degree: int) -> np.ndarray:
    return np.stack([x ** i * y ** j for i in range(degree + 1) for j in range(degree + 1 - i)], axis=-1)


def fit_smooth(img: np.ndarray, valid: np.ndarray, degree: int = DEGREE) -> np.ndarray:
    """Least-squares 2-D polynomial fit of log(img) over ``valid`` pixels -> smooth exp(fit)."""
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w]
    x = (xx + 0.5) / w * 2 - 1
    y = (yy + 0.5) / h * 2 - 1
    T = _poly_terms(x, y, degree)
    v = valid & (img > 1e-6)
    coef, *_ = np.linalg.lstsq(T[v], np.log(img[v]), rcond=None)
    return np.exp(T @ coef)


def compute_flat(flats: Sequence[np.ndarray], dark: Optional[np.ndarray] = None, map_w: int = MAP_W,
                 degree: int = DEGREE, per_channel: bool = True) -> dict:
    """flats: BGR uint8 shots of the sheet (averaged); dark: BGR uint8 lens-capped frame or None.
    Returns {"gain": (h, w, 3) float32 B,G,R gain map, metrics...}."""
    if not flats:
        return {"status": "fail", "error": "no flat-field shots"}
    h0, w0 = flats[0].shape[:2]
    acc = np.zeros((h0, w0, 3), np.float64)
    clipped = np.zeros((h0, w0), bool)
    for f in flats:
        if f.shape[:2] != (h0, w0):
            continue
        acc += u8_to_linear(f)
        clipped |= (f >= 250).any(axis=2)
    lin = acc / len(flats)
    dark_level = None
    if dark is not None and dark.shape[:2] == (h0, w0):
        d = u8_to_linear(dark).reshape(-1, 3)
        dark_level = d.mean(axis=0)
        lin = np.clip(lin - dark_level, 0, None)
    mh = max(8, round(map_w * h0 / w0))
    small = cv2.resize(lin.astype(np.float32), (map_w, mh), interpolation=cv2.INTER_AREA).astype(np.float64)
    clip_s = cv2.resize(clipped.astype(np.float32), (map_w, mh), interpolation=cv2.INTER_AREA) > 0.01
    luma = small @ np.array([0.0722, 0.7152, 0.2126])  # B, G, R order
    bright = np.percentile(luma, 98)
    valid = (luma > VALID_FRAC * bright) & ~clip_s
    # erode so that the sheet's edge / tray rim does not bias the fit
    valid = cv2.erode(valid.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    frac_valid = float(valid.mean())
    if frac_valid < 0.2:
        return {"status": "fail", "error": f"only {frac_valid:.0%} of the frame looks like the sheet "
                "(clipped or too dark); cover the whole tray and lower the exposure if it clips"}
    if per_channel:
        smooth = np.stack([fit_smooth(small[..., c], valid, degree) for c in range(3)], axis=-1)
    else:
        s = fit_smooth(luma, valid, degree)
        smooth = np.stack([s * small[..., c][valid].mean() / luma[valid].mean() for c in range(3)], axis=-1)
    target = np.array([smooth[..., c][valid].mean() for c in range(3)])
    gain = np.clip(target / np.maximum(smooth, 1e-6), GAIN_MIN, GAIN_MAX)
    # metrics
    corr = small * gain
    def nonunif(a):
        lum = a @ np.array([0.0722, 0.7152, 0.2126])
        return float(lum[valid].std() / max(lum[valid].mean(), 1e-9))
    sl = smooth @ np.array([0.0722, 0.7152, 0.2126])
    cy, cx = mh // 2, map_w // 2
    centre = float(sl[cy - 2:cy + 3, cx - 2:cx + 3].mean())
    corners = [float(sl[y, x]) for y in (2, mh - 3) for x in (2, map_w - 3)]
    fit_res = float(np.sqrt(np.mean((np.log(np.maximum(small[valid], 1e-6)) - np.log(smooth[valid])) ** 2)))
    after = nonunif(corr)
    status = "pass" if after <= UNIF_PASS and fit_res < 0.05 else "warn"
    warnings = []
    if fit_res >= 0.05:
        warnings.append(f"the sheet is not smooth (residual {fit_res:.1%}): wrinkles, texture, shadows or glare?")
    if frac_valid < 0.6:
        warnings.append(f"only {frac_valid:.0%} of the frame was usable sheet; the gain map is extrapolated elsewhere")
    if dark is None:
        warnings.append("no dark frame: black level assumed 0 (fine for JPEG; matters for RAW)")
    return {
        "status": status, "gain": gain.astype(np.float32), "map_shape": [mh, map_w, 3], "degree": degree,
        "per_channel": per_channel, "n_flats": len(flats), "valid_fraction": round(frac_valid, 3),
        "nonuniformity_before": round(nonunif(small), 4), "nonuniformity_after": round(after, 4),
        "corner_to_centre": [round(c / centre, 4) for c in corners] if centre > 0 else None,
        "gain_range": [round(float(gain.min()), 3), round(float(gain.max()), 3)],
        "fit_residual": round(fit_res, 4),
        "dark_level_linear": None if dark_level is None else [round(float(v), 6) for v in dark_level],
        "warnings": warnings,
    }


def dark_stats(dark: np.ndarray) -> dict:
    """Noise floor of a lens-capped frame (8-bit units)."""
    d = dark.astype(np.float64)
    mean = d.reshape(-1, 3).mean(axis=0)
    std = d.reshape(-1, 3).std(axis=0)
    hot = int(np.sum((d.max(axis=2) > mean.max() + 10 * max(std.max(), 1))))
    ok = float(mean.max()) < 20
    return {"status": "pass" if ok else "warn", "mean_bgr": [round(float(v), 3) for v in mean],
            "std_bgr": [round(float(v), 3) for v in std], "hot_pixels": hot,
            "warnings": [] if ok else [f"dark frame is not dark (mean {mean.max():.0f}/255): was the lens covered?"]}


def gain_full(gain: np.ndarray, size) -> np.ndarray:
    """Gain map resized to (w, h) (smooth bicubic interpolation)."""
    w, h = size
    return cv2.resize(gain.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)


__all__: List[str] = ["compute_flat", "dark_stats", "gain_full", "fit_smooth"]
