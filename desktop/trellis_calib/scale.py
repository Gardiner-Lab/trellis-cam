"""Spatial scale: find the printed 120 mm scale bar (docs/calibration/scale_bars_120mm_A4.svg),
or use two clicked points, and turn it into px/mm in the undistorted image, plus a pinhole
height model when the bar was photographed at two heights (parallax: closer = bigger)."""
from __future__ import annotations

import math
from typing import List, Optional, Sequence

import cv2
import numpy as np

from .common import to_gray

BAR_MM = 120.0          # nominal bar length
BLOCK_PITCH_MM = 20.0   # black-to-black block spacing (10 mm blocks alternate black / white)
BLOCK_W_MM, BLOCK_H_MM = 10.0, 8.0
SQUARE_MM = 20.0        # the solid 20 x 20 mm square next to the bar
# Two-height model: warn when the heights differ by less than this px/mm ratio (= height gap of
# ~5 % of the camera height: 2 cm at 35 cm, 10 cm at 2 m).
HEIGHT_MODEL_MIN_RATIO = 1.05


def _dark_mask(gray: np.ndarray, block: int) -> np.ndarray:
    block = max(15, block | 1)
    m = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block, 15)
    return m


def _rect_components(mask: np.ndarray) -> List[dict]:
    n, labels, st, cent = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for k in range(1, n):
        x, y, w, h, a = st[k]
        if a < 12:
            continue
        ys, xs = np.nonzero(labels[y:y + h, x:x + w] == k)
        pts = np.stack([xs + x, ys + y], axis=1).astype(np.float32)
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        if rw < 2 or rh < 2:
            continue
        fill = a / (rw * rh)
        if fill < 0.75:
            continue
        long_, short = max(rw, rh), min(rw, rh)
        # direction of the long side
        theta = math.radians(ang) if rw >= rh else math.radians(ang + 90)
        out.append({"c": np.array([float(cent[k][0]), float(cent[k][1])]), "long": long_, "short": short,
                    "aspect": long_ / short, "area": float(a), "theta": theta, "fill": fill})
    return out


def _chains(blocks: List[dict]) -> List[List[dict]]:
    """Sets of >= 4 similar blocks on a line with equal spacing ~2 block lengths."""
    out = []
    for i, a in enumerate(blocks):
        for b in blocks[i + 1:]:
            if not 0.7 < b["area"] / a["area"] < 1.43:
                continue
            d = b["c"] - a["c"]
            dist = float(np.hypot(*d))
            unit = (a["long"] + b["long"]) / 2
            if not 1.6 * unit < dist < 2.5 * unit:
                continue
            u = d / dist
            # blocks' long axis must be along the bar direction
            if abs(abs(math.cos(a["theta"]) * u[0] + math.sin(a["theta"]) * u[1])) < 0.9:
                continue
            members = []
            for c in blocks:
                if not 0.6 < c["area"] / a["area"] < 1.6:
                    continue
                rel = c["c"] - a["c"]
                t = float(rel @ u) / dist
                off = float(abs(rel @ np.array([-u[1], u[0]])))
                if off < 0.25 * a["short"] and abs(t - round(t)) < 0.15:
                    members.append((round(t), c))
            idx = {}
            for t, c in members:
                idx.setdefault(t, c)
            ts = sorted(idx)
            # longest run of consecutive indices containing 0 and 1
            run = [0]
            k = 0
            while k - 1 in idx:
                k -= 1
                run.insert(0, k)
            k = 0
            while k + 1 in idx:
                k += 1
                run.append(k)
            if len(run) >= 4 and ts:
                out.append([idx[t] for t in run])
    return out


def detect_scale_bar(img: np.ndarray) -> Optional[dict]:
    """Find the bar's black blocks; px/mm from the regression of block centres (20 mm pitch).
    Returns {"px_per_mm", "points" [[x,y],[x,y]] (centres of the first and last black block),
    "length_mm" between them, "n_blocks", "square_px_per_mm", "residual_px"} or None."""
    gray = to_gray(img)
    h, w = gray.shape
    best = None
    for block in (max(15, w // 40), max(15, w // 15), max(15, w // 80)):
        mask = _dark_mask(gray, block)
        for k in (1, 3, 5):
            m = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((k, k), np.uint8)) if k > 1 else mask
            comps = _rect_components(m)
            blocks = [c for c in comps if 1.05 < c["aspect"] < 1.6]
            for ch in _chains(blocks):
                if best is None or len(ch) > len(best[0]) or (len(ch) == len(best[0]) and
                                                             _chain_res(ch) < _chain_res(best[0])):
                    best = (ch, comps)
        if best is not None and len(best[0]) >= 6:
            break
    if best is None:
        return None
    ch, comps = best
    ch = ch[:6]
    pts = np.array([c["c"] for c in ch])
    t = np.arange(len(pts))
    # least-squares line through the centres, parameterised by block index
    A = np.stack([t, np.ones_like(t)], axis=1).astype(np.float64)
    coef, *_ = np.linalg.lstsq(A, pts, rcond=None)
    step = float(np.hypot(*coef[0]))
    fitted = A @ coef
    resid = float(np.sqrt(np.mean(np.sum((pts - fitted) ** 2, axis=1))))
    px_per_mm = step / BLOCK_PITCH_MM
    p0, p1 = fitted[0], fitted[-1]
    # cross-check: the 20 mm square should sit just past the last (or first) block
    sq = None
    exp_side = SQUARE_MM * px_per_mm
    big = _dark_mask(gray, int(4 * exp_side))  # a block size that fits the whole square
    for c in _rect_components(cv2.morphologyEx(big, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))):
        if c["aspect"] < 1.15 and 0.7 < c["long"] / exp_side < 1.3 and c["fill"] > 0.85:
            # square centre: 33 mm past the last black block's centre along the bar, 6 mm below
            for end in (p1, p0):
                if abs(np.linalg.norm(c["c"] - end) - math.hypot(33, 6) * px_per_mm) < 0.3 * exp_side:
                    sq = math.sqrt(c["area"]) / SQUARE_MM
    return {"px_per_mm": px_per_mm, "points": [p0.tolist(), p1.tolist()], "centres": pts.tolist(),
            "length_mm": BLOCK_PITCH_MM * (len(pts) - 1), "n_blocks": len(pts), "residual_px": round(resid, 3),
            "square_px_per_mm": None if sq is None else round(sq, 4), "method": "auto"}


def _chain_res(ch) -> float:
    pts = np.array([c["c"] for c in ch])
    t = np.arange(len(pts))
    A = np.stack([t, np.ones_like(t)], axis=1).astype(np.float64)
    coef, *_ = np.linalg.lstsq(A, pts, rcond=None)
    return float(np.mean(np.sum((pts - A @ coef) ** 2, axis=1)))


def height_model(measurements: Sequence[dict]) -> Optional[dict]:
    """Pinhole model px/mm(h) = f / (D - h) from measurements at >= 2 heights (mm above the soil).
    1/s is linear in h: 1/s = a + b*h with a = D/f, b = -1/f."""
    by_h = {}
    for m in measurements:
        if m.get("height_mm") is None or not m.get("px_per_mm"):
            continue
        by_h.setdefault(float(m["height_mm"]), []).append(float(m["px_per_mm"]))
    if len(by_h) < 2:
        return None
    hs = np.array(sorted(by_h))
    inv = np.array([1.0 / np.mean(by_h[h]) for h in hs])
    b, a = np.polyfit(hs, inv, 1)
    if b >= 0:
        return {"type": "pinhole_height", "valid": False,
                "error": "px/mm did not grow with height: check the heights entered for the scale shots"}
    f = -1.0 / b
    D = a * f
    out = {"type": "pinhole_height", "valid": True, "a": float(a), "b": float(b), "focal_px": round(f, 3),
           "lens_to_soil_mm": round(D, 2), "heights_mm": hs.tolist(),
           "px_per_mm": [round(1 / x, 5) for x in inv],
           "formula": "px_per_mm(h) = 1 / (a + b * h), h = mm above the soil"}
    # With the camera far above the tray (1-2 m) two bar heights a few cm apart differ by only a
    # few % in px/mm, so a 0.3 % measuring error moves lens_to_soil_mm a lot. Interpolating px/mm
    # between the measured heights stays accurate; extrapolating above them does not.
    ratio = float(inv.max() / inv.min())
    out["px_per_mm_ratio"] = round(ratio, 4)
    if ratio < HEIGHT_MODEL_MIN_RATIO:
        out["warning"] = (f"the bar heights change px/mm by only {100 * (ratio - 1):.1f}% (camera far above the "
                          "tray?): lens_to_soil_mm is uncertain. Put the higher bar at least "
                          f"{100 * (HEIGHT_MODEL_MIN_RATIO - 1):.0f}% of the camera height above the soil, e.g. "
                          "on a box, or check it against the measured camera height")
    return out


def px_per_mm_at(model: Optional[dict], height_mm: float, default: Optional[float] = None) -> Optional[float]:
    if not model or not model.get("valid"):
        return default
    v = model["a"] + model["b"] * float(height_mm)
    return 1.0 / v if v > 0 else default
