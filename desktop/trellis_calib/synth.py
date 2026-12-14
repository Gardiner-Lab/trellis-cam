"""Synthetic calibration images with known ground truth (used by the tests and for demos):
checkerboard views through a distorting lens, a colour chart under a colour cast, a vignetted
flat-field sheet and the printed 120 mm scale marker."""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import cv2
import numpy as np

from .colour import CHART_SRGB
from .common import linear_to_u8, srgb_to_linear
from .distortion import PATTERN, SQUARE_MM

UNDIST_CRIT = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 200, 1e-12)


def _undistort_normalized(px: np.ndarray, model: str, K, D) -> np.ndarray:
    pts = px.reshape(-1, 1, 2).astype(np.float64)
    K = np.asarray(K, np.float64)
    if model == "fisheye":
        out = cv2.fisheye.undistortPoints(pts, K, np.asarray(D, np.float64).reshape(4, 1), criteria=UNDIST_CRIT)
    else:
        out = cv2.undistortPointsIter(pts, K, np.asarray(D, np.float64), None, None, UNDIST_CRIT)
    return out.reshape(-1, 2)


def render_checkerboard(K, D, model: str, rvec, tvec, size: Tuple[int, int], pattern=PATTERN,
                        square_mm: float = SQUARE_MM, ss: int = 2, noise: float = 2.0,
                        rng: Optional[np.random.Generator] = None) -> np.ndarray:
    """BGR uint8 image of the A4 checkerboard (pattern = inner corners) seen through the lens."""
    w, h = size
    ys, xs = np.mgrid[0:h * ss, 0:w * ss]
    px = np.stack([(xs + 0.5) / ss - 0.5, (ys + 0.5) / ss - 0.5], axis=-1).reshape(-1, 2)
    n = _undistort_normalized(px, model, K, D)
    R, _ = cv2.Rodrigues(np.asarray(rvec, np.float64))
    t = np.asarray(tvec, np.float64).reshape(3)
    nrm = R[:, 2]
    rays = np.concatenate([n, np.ones((n.shape[0], 1))], axis=1)
    denom = rays @ nrm
    lam = np.where(np.abs(denom) > 1e-9, (nrm @ t) / denom, -1)
    P = rays * lam[:, None]
    uv = (P - t) @ R  # board coordinates (mm) = R^T (P - t)
    u, v = uv[:, 0], uv[:, 1]
    nx, ny = pattern
    sq = square_mm
    i, j = np.floor(u / sq), np.floor(v / sq)
    inside = (i >= -1) & (i <= nx - 1) & (j >= -1) & (j <= ny - 1)
    paper = (u >= -sq - 18) & (u <= nx * sq + 18) & (v >= -sq - 18) & (v <= ny * sq + 18)
    val = np.full(u.shape, 70.0)  # background (tray / soil)
    val[paper] = 215.0
    black = inside & (((i + j) % 2) == 0)
    val[black] = 25.0
    val[lam <= 0] = 70.0
    img = val.reshape(h * ss, w * ss).astype(np.float32)
    if ss > 1:
        img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    img = cv2.GaussianBlur(img, (0, 0), 0.6)
    rng = rng or np.random.default_rng(0)
    img = img + rng.normal(0, noise, img.shape)
    g = np.clip(np.rint(img), 0, 255).astype(np.uint8)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


def board_poses(n: int, distance_mm: float, size: Tuple[int, int], K, pattern=PATTERN,
                square_mm: float = SQUARE_MM, seed: int = 1, spread: float = 0.75):
    """n (rvec, tvec) poses that place the board centre on a grid across the frame with tilts."""
    rng = np.random.default_rng(seed)
    w, h = size
    K = np.asarray(K, np.float64)
    bw, bh = (pattern[0] - 1) * square_mm, (pattern[1] - 1) * square_mm
    poses = []
    cols = int(np.ceil(np.sqrt(n * w / h)))
    rows = int(np.ceil(n / cols))
    for k in range(n):
        gx = (k % cols + 0.5) / cols
        gy = (k // cols % rows + 0.5) / rows
        cx = (0.5 + (gx - 0.5) * spread) * w
        cy = (0.5 + (gy - 0.5) * spread) * h
        z = distance_mm * rng.uniform(0.85, 1.15)
        X = (cx - K[0, 2]) / K[0, 0] * z
        Y = (cy - K[1, 2]) / K[1, 1] * z
        ang = np.radians(rng.uniform(-30, 30, 3) * np.array([1, 1, 0.5]))
        R, _ = cv2.Rodrigues(ang)
        centre = np.array([bw / 2, bh / 2, 0.0])
        t = np.array([X, Y, z]) - R @ centre
        poses.append((cv2.Rodrigues(R)[0].reshape(3), t))
    return poses


# ---------------------------------------------------------------------------------------------
# colour chart


def render_colour_chart(size=(1280, 720), patch: int = 52, gap: int = 10, cast=None, exposure: float = 0.9,
                        angle_deg: float = 8.0, centre=(0.55, 0.5), noise: float = 1.5, seed: int = 3,
                        orientation: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    """BGR image of a 24-patch ColorChecker on a soil-coloured background under a colour cast
    (3x3 matrix in linear RGB). Returns (image, patch centres (24, 2) in reference order).
    orientation: 0/1/2/3 = chart rotated by 0/90/180/270 degrees before the small tilt."""
    if cast is None:
        cast = np.array([[1.25, 0.08, 0.00], [0.05, 0.95, 0.03], [0.00, 0.10, 0.68]])
    pitch = patch + gap
    cw, ch = 6 * pitch + gap, 4 * pitch + gap
    chart = np.full((ch, cw, 3), 0.03, np.float64)  # black frame (linear)
    centres = np.zeros((24, 2))
    lin_ref = srgb_to_linear(CHART_SRGB / 255.0)
    for k in range(24):
        r, c = divmod(k, 6)
        x0, y0 = gap + c * pitch, gap + r * pitch
        chart[y0:y0 + patch, x0:x0 + patch] = lin_ref[k]
        centres[k] = (x0 + patch / 2 - 0.5, y0 + patch / 2 - 0.5)
    chart = np.ascontiguousarray(np.rot90(chart, k=-orientation))  # clockwise
    for _ in range(orientation % 4):
        centres = np.stack([ch - 1 - centres[:, 1], centres[:, 0]], axis=1)
        cw, ch = ch, cw
    w, h = size
    bg = np.empty((h, w, 3))
    yy, xx = np.mgrid[0:h, 0:w]
    bg[...] = np.array([0.05, 0.035, 0.025])  # dark soil, linear RGB
    bg *= (1 + 0.15 * np.sin(xx / 37.0)[..., None] * np.cos(yy / 23.0)[..., None])
    M = cv2.getRotationMatrix2D((cw / 2, ch / 2), angle_deg, 1.0)
    M[0, 2] += centre[0] * w - cw / 2
    M[1, 2] += centre[1] * h - ch / 2
    warped = cv2.warpAffine(chart.astype(np.float32), M, (w, h), flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=(-1, -1, -1))
    mask = warped[..., 0] >= 0
    scene = np.where(mask[..., None], warped, bg)
    scene = np.clip(scene @ np.asarray(cast).T * exposure, 0, 1)
    rng = np.random.default_rng(seed)
    out = linear_to_u8(scene).astype(np.float64) + rng.normal(0, noise, scene.shape)
    rgb = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    pts = np.hstack([centres, np.ones((24, 1))]) @ M.T
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), pts


# ---------------------------------------------------------------------------------------------
# flat field


def shading(size=(1280, 720), fx: Optional[float] = None, tilt=(0.18, -0.08), colour=(1.0, 0.97, 0.9)) -> np.ndarray:
    """True relative illumination x vignetting (H, W, 3), max ~1 (cos^4 falloff + a light gradient)."""
    w, h = size
    fx = fx or w * 0.75
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    r2 = ((xx - w / 2) ** 2 + (yy - h / 2) ** 2) / fx ** 2
    cos4 = 1.0 / (1 + r2) ** 2
    grad = 1 + tilt[0] * (xx / w - 0.5) * 2 + tilt[1] * (yy / h - 0.5) * 2
    s = cos4 * grad
    out = np.stack([s * c for c in colour], axis=-1)
    return out / out.max()


def render_flat(size=(1280, 720), albedo: float = 0.55, seed: int = 5, noise: float = 2.0, **kw):
    """BGR flat-field shot of a uniform matte sheet; returns (image, true shading (H, W, 3) RGB)."""
    S = shading(size, **kw)
    lin = np.clip(S * albedo, 0, 1)
    rng = np.random.default_rng(seed)
    out = linear_to_u8(lin).astype(np.float64) + rng.normal(0, noise, lin.shape)
    rgb = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), S


# ---------------------------------------------------------------------------------------------
# scale marker (docs/calibration/scale_bars_120mm_A4.svg)


def marker_mm_drawing(ppm: float) -> np.ndarray:
    """One cut-out scale marker (158 x 56 mm) rendered at ``ppm`` pixels per mm (gray uint8)."""
    W, H = int(round(158 * ppm)), int(round(56 * ppm))
    img = np.full((H, W), 245, np.uint8)

    def rect(x, y, w, h, val):
        x0, y0 = int(round((x - 26) * ppm)), int(round((y - 16) * ppm))
        x1, y1 = int(round((x - 26 + w) * ppm)), int(round((y - 16 + h) * ppm))
        img[y0:y1, x0:x1] = val

    lw = max(1, int(round(0.15 * ppm)))
    for k in range(12):
        x = 30 + 10 * k
        if k % 2 == 0:
            rect(x, 20, 10, 8, 10)
        else:  # white block with a thin black outline
            x0, y0 = int(round((x - 26) * ppm)), int(round(4 * ppm))
            x1, y1 = int(round((x - 16) * ppm)), int(round(12 * ppm))
            cv2.rectangle(img, (x0, y0), (x1, y1), 10, lw)
    for mm in range(0, 121):
        length = 4 if mm % 10 == 0 else (2.5 if mm % 5 == 0 else 1.5)
        x = int(round((30 + mm - 26) * ppm))
        cv2.line(img, (x, int(round(12 * ppm))), (x, int(round((12 + length) * ppm))), 10, lw)
    rect(158, 20, 20, 20, 10)
    for k in range(13):  # numbers under the bar (small text blobs)
        cv2.putText(img, str(10 * k), (int(round((30 + 10 * k - 27) * ppm)), int(round(20.5 * ppm))),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.09 * ppm, 10, max(1, int(ppm * 0.25)))
    cv2.putText(img, "Camera ID: ____  Exp: ____", (int(4 * ppm), int(36 * ppm)), cv2.FONT_HERSHEY_SIMPLEX,
                0.1 * ppm, 10, max(1, int(ppm * 0.25)))
    return img


def render_scale_scene(px_per_mm: float, size=(1280, 720), angle_deg: float = 12.0, centre=(0.45, 0.55),
                       blur: float = 0.8, noise: float = 3.0, seed: int = 7) -> Tuple[np.ndarray, dict]:
    """BGR scene with the marker at ``px_per_mm`` (in this image), rotated; returns (img, truth)."""
    ss = 4
    hi = marker_mm_drawing(px_per_mm * ss)
    mk = cv2.resize(hi, (round(hi.shape[1] / ss), round(hi.shape[0] / ss)), interpolation=cv2.INTER_AREA)
    w, h = size
    mh, mw = mk.shape
    M = cv2.getRotationMatrix2D((mw / 2, mh / 2), angle_deg, 1.0)
    M[0, 2] += centre[0] * w - mw / 2
    M[1, 2] += centre[1] * h - mh / 2
    warped = cv2.warpAffine(mk.astype(np.float32), M, (w, h), flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=-1)
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    bg = 75 + 20 * np.sin(xx / 13.0) * np.cos(yy / 17.0) + rng.normal(0, 6, (h, w))  # textured soil
    scene = np.where(warped >= 0, warped, bg)
    if blur > 0:
        scene = cv2.GaussianBlur(scene.astype(np.float32), (0, 0), blur)
    scene = scene + rng.normal(0, noise, scene.shape)
    g = np.clip(np.rint(scene), 0, 255).astype(np.uint8)
    # bar ends (0 and 120 mm on the upper edge centre line) in image coordinates
    ends = np.array([[(30 - 26) * px_per_mm, 8 * px_per_mm, 1], [(150 - 26) * px_per_mm, 8 * px_per_mm, 1]])
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR), {"px_per_mm": px_per_mm, "ends": ends @ M.T}


def checker_views(K, D, model: str, size, n: int = 15, distance_mm: float = 350.0, seed: int = 1,
                  spread: float = 0.75) -> Sequence[np.ndarray]:
    return [render_checkerboard(K, D, model, r, t, size, rng=np.random.default_rng(seed + i))
            for i, (r, t) in enumerate(board_poses(n, distance_mm, size, K, seed=seed, spread=spread))]
