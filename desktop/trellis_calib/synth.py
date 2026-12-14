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
        out = cv2.fisheye.undistortPoints(pts, K, np.asarray(D, np.float64).reshape(4, 1), R=np.eye(3),
                                          P=np.eye(3), criteria=UNDIST_CRIT)
    else:
        out = cv2.undistortPoints(pts, K, np.asarray(D, np.float64), R=np.eye(3), P=np.eye(3),
                                  criteria=UNDIST_CRIT)
    return out.reshape(-1, 2)


_RAY_CACHE: dict = {}


def _ray_grid(K, D, model: str, size, ss: int, step: int = 8) -> np.ndarray:
    """Normalised undistorted coords of every supersampled pixel. The inverse distortion is solved
    exactly on a coarse grid (every ``step`` px) and interpolated bicubically (it is smooth)."""
    key = (np.asarray(K, np.float64).tobytes(), np.asarray(D, np.float64).tobytes(), model, tuple(size), ss, step)
    if key in _RAY_CACHE:
        return _RAY_CACHE[key]
    w, h = size
    gx = np.arange(-step, w + 2 * step, step, dtype=np.float64)
    gy = np.arange(-step, h + 2 * step, step, dtype=np.float64)
    GX, GY = np.meshgrid(gx, gy)
    n = _undistort_normalized(np.stack([GX, GY], -1).reshape(-1, 2), model, K, D).reshape(len(gy), len(gx), 2)
    xs = (np.arange(w * ss) + 0.5) / ss - 0.5
    ys = (np.arange(h * ss) + 0.5) / ss - 0.5
    from scipy.ndimage import map_coordinates  # exact (float) cubic spline interpolation
    MX, MY = np.meshgrid((xs - gx[0]) / step, (ys - gy[0]) / step)
    out = np.stack([map_coordinates(n[..., c], [MY, MX], order=3, mode="nearest") for c in range(2)], -1)
    out = out.reshape(-1, 2).astype(np.float64)
    _RAY_CACHE.clear()
    _RAY_CACHE[key] = out
    return out


def render_checkerboard(K, D, model: str, rvec, tvec, size: Tuple[int, int], pattern=PATTERN,
                        square_mm: float = SQUARE_MM, ss: int = 2, noise: float = 2.0,
                        rng: Optional[np.random.Generator] = None) -> np.ndarray:
    """BGR uint8 image of the A4 checkerboard (pattern = inner corners) seen through the lens."""
    w, h = size
    n = _ray_grid(K, D, model, size, ss)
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


# ---------------------------------------------------------------------------------------------
# a whole synthetic /calibrate session (as written by the camera)


def distort_image(pinhole: np.ndarray, K, D, model: str) -> np.ndarray:
    """Resample an ideal pinhole image (camera matrix K) as seen through the distorting lens."""
    import cv2 as _cv2
    h, w = pinhole.shape[:2]
    n = _ray_grid(K, D, model, (w, h), 1).reshape(h, w, 2)
    K = np.asarray(K, np.float64)
    mx = (n[..., 0] * K[0, 0] + K[0, 2]).astype(np.float32)
    my = (n[..., 1] * K[1, 1] + K[1, 2]).astype(np.float32)
    return _cv2.remap(pinhole, mx, my, _cv2.INTER_LINEAR, borderMode=_cv2.BORDER_REFLECT)


WIDE_K = np.array([[560.0, 0, 646.0], [0, 560.0, 358.0], [0, 0, 1]])   # ~ CM3 Wide at 1280x720
WIDE_D = np.array([0.06, -0.03, 0.01, -0.002])


def make_session(root, size=(1280, 720), K=WIDE_K, D=WIDE_D, model: str = "fisheye", n_boards: int = 12,
                 scale_ppm=(2.6, 3.1), heights=(0.0, 60.0), camera_id: str = "simcam",
                 session_id: str = "20261201T090000Z", steps=("scale", "distortion", "colour", "flat", "dark")):
    """Write <root>/_calibration/<session_id>/ with sidecars; returns (session_dir, truth dict)."""
    import json as _json
    from pathlib import Path as _P
    from .common import write_image
    d = _P(root) / "_calibration" / session_id
    d.mkdir(parents=True, exist_ok=True)
    from datetime import datetime as _dt, timezone as _tz
    t0 = _dt.strptime(session_id[:16], "%Y%m%dT%H%M%SZ").replace(tzinfo=_tz.utc).timestamp()
    settings = {"resolution": list(size), "focus": {"mode": "manual", "lens_position": 2.5},
                "exposure": {"mode": "manual"}, "white_balance": {"mode": "manual"}}
    meta = {"session_id": session_id, "camera_id": camera_id,
            "created_utc": _dt.fromtimestamp(t0, _tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sensor_model": "imx708_wide (synthetic)", "resolution": list(size), "settings": settings, "params": {},
            "format": "trellis_calibration_session"}
    (d / "session.json").write_text(_json.dumps(meta), encoding="utf-8")
    k = [0]

    def save(step, idx, img, params):
        k[0] += 1
        ts = t0 + 10 * k[0]
        stamp = _dt.fromtimestamp(ts, _tz.utc).strftime("%Y%m%dT%H%M%SZ")
        name = f"{step}_{idx:02d}_{camera_id}_{stamp}"
        write_image(d / f"{name}.jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        side = {"camera_id": camera_id, "file": f"{name}.jpg", "trigger": "calibration", "calib_step": step,
                "calib_session": session_id, "calib_index": idx, "calib_params": params,
                "timestamp_utc": _dt.fromtimestamp(ts, _tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "resolution": list(size), "settings": settings, "metadata": {"LensPosition": 2.5},
                "raw_file": None}
        (d / f"{name}.json").write_text(_json.dumps(side), encoding="utf-8")

    truth = {"K": K, "D": D, "model": model}
    if "scale" in steps:
        for i, (ppm, hgt) in enumerate(zip(scale_ppm, heights)):
            img, tr = render_scale_scene(ppm, size=size, angle_deg=8 + 20 * i, centre=(0.5, 0.5), seed=11 + i)
            save("scale", i + 1, distort_image(img, K, D, model),
                 {"height_mm": hgt, "label": "canopy" if i == len(scale_ppm) - 1 else "soil"})
        truth["scale_ppm_pinhole"] = scale_ppm
    if "distortion" in steps:
        for i, img in enumerate(checker_views(K, D, model, size, n=n_boards, distance_mm=330, spread=0.9)):
            save("distortion", i + 1, img, {"square_measured_mm": 25.0})
    if "colour" in steps:
        img, _ = render_colour_chart(size=size, patch=44, gap=8, centre=(0.5, 0.5))
        save("colour", 1, distort_image(img, K, D, model), {})
    if "flat" in steps:
        for i in range(2):
            img, S = render_flat(size=size, seed=21 + i)
            save("flat", i + 1, img, {})
        truth["shading"] = S
    if "dark" in steps:
        rng = np.random.default_rng(4)
        dark = np.clip(rng.normal(2, 1, (size[1], size[0], 3)), 0, 255).astype(np.uint8)
        save("dark", 1, dark, {})
    return d, truth
