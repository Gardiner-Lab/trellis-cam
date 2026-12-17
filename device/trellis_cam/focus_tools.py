"""Focus and picture-quality tools for the setup wizard (numpy only: no OpenCV / scipy on the Pi).

Endpoints (``make_blueprint(service)``; the web app registers the blueprint):

* ``GET /api/quality/zones?grid=3`` - sharpness of a grid of zones, tilt (one side of the tray
  softer than the other) and haze (lens film / condensation) from one frame.
* ``POST /api/quality/focus_sweep`` - steps the lens through a range, scores every zone at every
  position, picks the position whose *worst* zone is sharpest (min-max), shifts focus up toward
  the expected canopy while the soil stays inside the depth of field, then sets and locks it.
  With a known camera height it searches around the expected soil / canopy distance; without
  one (or when that search ends at an edge or finds too little detail) it does a coarse pass
  over the whole usable lens range (COARSE_RANGE_D in COARSE_STEPS steps) and a fine pass around
  the coarse best, and derives the distance from the best focus found.

All three answer ``status: "dark"`` (HTTP 200, ``ok: true``, nothing measured) when the picture
is too dark to judge (darkness.py). A dark focus sweep never moves the lens or changes the
configuration (``locked: false``); neither does a sweep that finds too little detail (fewer than
MIN_RESPONSIVE_FRAC of the zones respond to focus: ``status: "warn"``, ``locked: false``).
* ``GET /api/quality/peaking.png?w=640`` - focus-peaking overlay (transparent PNG, strong edges
  painted Trellis green), cheap enough to poll about once a second.

Measuring
---------
Zones are scored on 1:1 full-resolution crops from the centre of each grid cell
(``camera.zone_crops``: only the crops are copied out of the camera buffer, never the 12 MP
frame); cameras without that helper fall back to a 1280 px preview. A preview is ~4x
down-sampled, which hides a 1-2 px defocus at full resolution, so the crops matter.

Per zone: luma is smoothed with a 3x3 box (denoise), the mean squared 4-neighbour Laplacian is
taken, the expected contribution of sensor noise (Immerkaer's noise estimate x the noise gain of
the box+Laplacian kernel) is subtracted, and the result is divided by (mean luma + 10)^2 so a
brighter or darker zone with the same focus scores the same (lighting cannot fake tilt).

Limits: a single frame cannot tell "out of focus" from "less detail" (bare soil next to a busy
seedling). The zones endpoint therefore compares whole columns/rows with generous thresholds;
the focus sweep gives a content-independent tilt check (the lens position at which each zone is
sharpest).
"""

from __future__ import annotations

import io
import logging
import math
import threading
import time

from flask import Blueprint, Response, jsonify, request

from .darkness import darkness

log = logging.getLogger(__name__)
BILINEAR = 2  # PIL.Image.BILINEAR (kept numeric: no Pillow import at module load)

# --------------------------------------------------------------------------- constants

ZONE_CROP_PX = 384  # side of the full-resolution crop scored per zone (9 x 384^2 luma ~ 5 MB float32)
PREVIEW_FALLBACK_W = 1280  # preview width used when the camera has no zone_crops helper
GRID_RANGE = (2, 5)
BRIGHT_EPS = 10.0  # added to the mean luma before normalising (keeps dark zones from exploding)
SHARP_SCALE = 1000.0  # scores are ~0.1 (very soft) .. ~10-50 (crisp) on a typical tray
INFO_SNR = 3.0  # a zone is informative when its Laplacian energy is > 3x the noise energy ...
MIN_CONTRAST = 0.015  # ... and its RMS contrast (std / mean) is at least 1.5 %
# ... and it has real structure at a coarse scale (gradient energy of the 4x-downsampled patch,
# brightness-normalised; barely changes with a few px of defocus). Measured on a Pi CM3 Wide still:
# blank wall 0.005-0.06, faint monitor/edge content >= 0.57, so a smooth surface whose sensor noise is
# low (high SNR, tiny absolute detail) is no longer mistaken for a blurred zone.
MIN_DETAIL = 0.15
COARSE_FACTOR = 4
# Tilt compares fine detail relative to coarse detail ("focus quality" = sharp / detail), which is
# content-independent, and only zone pairs whose coarse detail is within this factor of each other:
# a monitor next to a bare wall is different content, not different focus.
DETAIL_MATCH = 10.0  # heavy defocus (2.5 px) lowers coarse detail ~5x; different content differs 30-3000x

# Tilt (single frame): summed sharpness of the softer side / the sharper side over matched,
# informative zone pairs (left vs right in the same row, top vs bottom in the same column; >= 2
# pairs on a 3x3 grid). Sharpness halves for ~0.7 px of extra blur at full resolution, and tray content
# alone (bare soil vs seedlings) easily varies by 20-30 %, so the thresholds are generous:
TILT_WARN_RATIO = 0.6  # one side >= 40 % softer: "check the mount is level"
TILT_BAD_RATIO = 0.35  # one side >= 65 % softer: clearly tilted or a smudge on one side of the lens
# Haze: veiling glare (lens film left on, condensation, fingerprint) lowers contrast AND fine
# detail everywhere. A seedling tray in normal light has RMS contrast ~0.15-0.4.
HAZE_CONTRAST = 0.08  # global RMS contrast (std / mean of a small whole frame) below this ...
HAZE_PREVIEW_W = 320  # width of the whole-frame preview used for the global contrast
HAZE_SHARPNESS = 0.5  # ... and the sharpest zone below this score -> "looks hazy"

# Focus sweep
SWEEP_STEPS = (5, 20)
SWEEP_DEFAULT_STEPS = 10
SWEEP_MIN_SPAN_D = 1.6  # total sweep span (dioptres): the CM3 Wide depth of field is ~1.6 D wide
SWEEP_MARGIN_D = 0.4  # beyond soil / canopy top
SWEEP_EDGE_EXTRA = 3  # extra steps when the optimum is at the end of the range
SWEEP_LOCK_TIMEOUT_S = 20.0  # waiting for a running capture before giving up
SWEEP_RESPONSIVE = 1.15  # a zone takes part in min-max only if its best/worst score >= this ...
SWEEP_MIN_SCORE = 0.05  # ... and its best score is above the noise (featureless zones score ~0)
SWEEP_TILT_WARN_D = 0.5  # left/right (or top/bottom) best-focus positions differ by more: warn
SWEEP_WORST_WARN = 0.6  # at the chosen position the worst zone is < 60 % of its own best: warn
LENS_LIMITS = (0.0, 15.0)  # dioptres accepted for a locked lens (as /api/setup/focus)
# Full search (no camera height, or the narrow search failed): 0 D (infinity) to 4 D (25 cm)
# covers the 0.35-2 m mounting range (0.5-2.9 D) with margin. 8 steps are 0.57 D apart - well
# inside the ~1.6 D wide depth of field, so no sharpness peak falls between two steps. A best at
# the near end extends the coarse pass toward the lens's limit.
COARSE_RANGE_D = (0.0, 4.0)
COARSE_STEPS = 8
SAME_POSITION_D = 0.03  # positions closer than this are measured once
MIN_RESPONSIVE_FRAC = 0.4  # >= 4 of 9 zones must respond to focus, else "too little detail"
MIN_RESPONSIVE_ZONES = 2
DEFAULT_PLANT_MM = 50.0
PLANT_RANGE_MM = (0.0, 1000.0)
CAMERA_HEIGHT_RANGE_MM = (150.0, 3000.0)

# Focus peaking
PEAK_COLOUR = (0x2B, 0x80, 0x40, 200)  # Trellis green, alpha ~200
PEAK_LAP_REL = 0.06  # |Laplacian| of the smoothed luma above 6 % of the mean luma ...
PEAK_MAX_FRACTION = 0.05  # ... and among the strongest 5 % of pixels (never paints everything)
PEAK_CACHE_S = 0.5
PEAK_W_RANGE = (160, 1280)

# Optics for depth of field: focal length (mm), f-number, pixel pitch (mm). The circle of
# confusion is COC_PX pixels at full resolution (what the analysis sees in the 12 MP photo).
SENSORS = {
    "wide": {"model": "imx708_wide", "focal_mm": 2.75, "f_number": 2.2, "pixel_mm": 0.0014},
    "standard": {"model": "imx708", "focal_mm": 4.74, "f_number": 1.8, "pixel_mm": 0.0014},
    "hq": {"model": "imx477", "focal_mm": 6.0, "f_number": 1.2, "pixel_mm": 0.00155},  # lens-dependent
}
COC_PX = 2.0


# --------------------------------------------------------------------------- image maths


def _np():
    import numpy as np

    return np


def to_luma(img):
    """float32 luma (H, W) from a PIL image or an (H, W[, 3]) array. Weights 1/4, 1/2, 1/4 are
    symmetric in R/B, so a BGR buffer (Picamera2 'RGB888') gives the same result."""
    np = _np()
    if hasattr(img, "convert") and not isinstance(img, np.ndarray):
        img = np.asarray(img.convert("RGB"))
    a = np.asarray(img)
    if a.ndim == 2:
        return a.astype(np.float32, copy=False)
    a = a[..., :3].astype(np.float32)
    return 0.25 * a[..., 0] + 0.5 * a[..., 1] + 0.25 * a[..., 2]


def _box3(g):
    """3x3 box mean, same size (edge-replicated)."""
    np = _np()
    p = np.pad(g, 1, mode="edge")
    c = np.cumsum(np.cumsum(p, axis=0, dtype=np.float64), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    return ((c[3:, 3:] - c[:-3, 3:] - c[3:, :-3] + c[:-3, :-3]) / 9.0).astype(np.float32)


def _lap(g):
    """4-neighbour Laplacian of the interior (H-2, W-2)."""
    return g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4.0 * g[1:-1, 1:-1]


def _noise_sigma(g) -> float:
    """Immerkaer (1996) fast noise estimate: the [1 -2 1; -2 4 -2; 1 -2 1] mask cancels smooth
    structure, so its mean absolute response measures pixel noise."""
    np = _np()
    if g.shape[0] < 3 or g.shape[1] < 3:
        return 0.0
    r = (g[:-2, :-2] - 2 * g[:-2, 1:-1] + g[:-2, 2:]
         - 2 * g[1:-1, :-2] + 4 * g[1:-1, 1:-1] - 2 * g[1:-1, 2:]
         + g[2:, :-2] - 2 * g[2:, 1:-1] + g[2:, 2:])
    return float(math.sqrt(math.pi / 2.0) * np.mean(np.abs(r)) / 6.0)


def _kernel_noise_gain() -> float:
    """Energy gain of Laplacian(box3(white noise)) per unit noise variance (sum of squared taps)."""
    k = [[0.0] * 5 for _ in range(5)]
    lap = {(0, 1): 1.0, (1, 0): 1.0, (1, 1): -4.0, (1, 2): 1.0, (2, 1): 1.0}
    for (ly, lx), lv in lap.items():
        for by in range(3):
            for bx in range(3):
                k[ly + by][lx + bx] += lv / 9.0
    return sum(v * v for row in k for v in row)


K_NOISE = _kernel_noise_gain()


def _coarse_detail(p, mean: float) -> float:
    """Brightness-normalised gradient energy of the COARSE_FACTOR-downsampled patch (x SHARP_SCALE)."""
    np = _np()
    f = COARSE_FACTOR
    h, w = (p.shape[0] // f) * f, (p.shape[1] // f) * f
    if h < 2 * f or w < 2 * f:
        return 0.0
    q = p[:h, :w].reshape(h // f, f, w // f, f).mean(axis=(1, 3))
    gx = np.diff(q, axis=1)
    gy = np.diff(q, axis=0)
    return float((np.mean(gx * gx) + np.mean(gy * gy)) / (mean + BRIGHT_EPS) ** 2 * SHARP_SCALE)


def patch_metrics(patch) -> dict:
    """Focus metrics of one luma patch: ``sharp`` (noise-corrected, brightness-normalised Laplacian
    energy; higher = sharper), ``contrast`` (RMS std / mean), ``mean`` and ``informative`` (enough
    detail above the noise to judge focus)."""
    np = _np()
    p = np.asarray(patch, dtype=np.float32)
    if p.ndim != 2 or p.shape[0] < 5 or p.shape[1] < 5:
        return {"sharp": 0.0, "contrast": 0.0, "detail": 0.0, "mean": float(p.mean()) if p.size else 0.0,
                "informative": False}
    m = float(p.mean())
    lap = _lap(_box3(p))
    energy = float(np.mean(lap * lap))
    noise = K_NOISE * _noise_sigma(p) ** 2
    norm = (m + BRIGHT_EPS) ** 2
    contrast = float(p.std()) / (m + BRIGHT_EPS)
    detail = _coarse_detail(p, m)
    return {
        "sharp": max(0.0, energy - noise) / norm * SHARP_SCALE,
        "contrast": contrast,
        "detail": detail,
        "mean": m,
        "informative": bool(energy > INFO_SNR * max(noise, 1e-3) and contrast >= MIN_CONTRAST
                            and detail >= MIN_DETAIL),
    }


def split_zones(luma, grid: int):
    """grid x grid list of luma patches (the image cut into equal cells)."""
    np = _np()
    a = np.asarray(luma)
    h, w = a.shape[:2]
    ys = [round(i * h / grid) for i in range(grid + 1)]
    xs = [round(j * w / grid) for j in range(grid + 1)]
    return [[a[ys[i]:ys[i + 1], xs[j]:xs[j + 1]] for j in range(grid)] for i in range(grid)]


def metrics_grid(patches) -> list:
    """patch_metrics for a 2-D list of patches."""
    return [[patch_metrics(p) for p in row] for row in patches]


def zone_sharpness(luma, grid: int = 3) -> list:
    """grid x grid sharpness scores of a whole luma image (see patch_metrics ``sharp``)."""
    return [[m["sharp"] for m in row] for row in metrics_grid(split_zones(luma, grid))]


def _rel(scores) -> list:
    top = max((v for row in scores for v in row), default=0.0)
    return [[(v / top if top > 0 else 0.0) for v in row] for row in scores]


def tilt_from_zones(scores, informative=None, detail=None) -> dict:
    """Left vs right columns and top vs bottom rows of a zone grid -> tilt verdict.

    Only *matched pairs* are compared (row i's left zone with row i's right zone, both
    informative), and each side is the sum over all its pairs, so one noisy zone or a side that
    simply has less detail cannot decide. Grids >= 3 need >= 2 pairs per axis. ``ratio`` = softer
    side / sharper side; the axis with the lowest ratio is reported.

    With ``detail`` (coarse-scale detail per zone, patch_metrics) each zone is scored by
    sharp / detail, which does not depend on how much is in the zone, and a pair is only used when
    both zones hold a similar amount of content (within DETAIL_MATCH)."""
    n = len(scores)
    if n < 2:
        return {"status": "ok", "axis": "none", "ratio": 1.0, "message": "Not enough zones to judge tilt."}
    inf = informative or [[True] * len(r) for r in scores]
    need = 1 if n == 2 else 2
    cands = []
    for axis, pairs, names in (
            ("left-right", [((i, 0), (i, n - 1)) for i in range(n)], ("left", "right")),
            ("top-bottom", [((0, j), (n - 1, j)) for j in range(n)], ("top", "bottom"))):
        used = [(a, b) for a, b in pairs if inf[a[0]][a[1]] and inf[b[0]][b[1]]]
        if detail is not None:
            used = [(a, b) for a, b in used
                    if min(detail[a[0]][a[1]], detail[b[0]][b[1]]) > 0
                    and max(detail[a[0]][a[1]], detail[b[0]][b[1]])
                    <= DETAIL_MATCH * min(detail[a[0]][a[1]], detail[b[0]][b[1]])]
        if len(used) < need:
            continue

        def val(z):
            v = scores[z[0]][z[1]]
            return v / detail[z[0]][z[1]] if detail is not None else v
        sa = sum(val(a) for a, _ in used)
        sb = sum(val(b) for _, b in used)
        if max(sa, sb) <= 0:
            continue
        ratio = min(sa, sb) / max(sa, sb)
        softer, sharper = names if sa < sb else names[::-1]
        cands.append((ratio, axis, softer, sharper))
    if not cands:
        return {"status": "ok", "axis": "none", "ratio": 1.0,
                "message": "Too little detail at the edges to judge tilt (point the camera at the tray)."}
    ratio, axis, softer, sharper = min(cands)
    pct = round(100 * (1 - ratio))
    if ratio < TILT_BAD_RATIO:
        status = "bad"
    elif ratio < TILT_WARN_RATIO:
        status = "warn"
    else:
        return {"status": "ok", "axis": "none", "ratio": round(ratio, 3),
                "message": "Sharpness is even across the picture."}
    msg = (f"{softer.capitalize()} edge is {pct}% softer than the {sharper}. Check the mount is level "
           f"and the lens is clean on that side.")
    return {"status": status, "axis": axis, "ratio": round(ratio, 3), "message": msg}


def global_contrast(luma) -> float:
    """RMS contrast (std / (mean + 10)) of a whole (small) luma frame. Veiling glare from a lens
    film or condensation adds a constant to every pixel, which pulls this down."""
    np = _np()
    g = np.asarray(luma, dtype=np.float32)
    if g.size == 0:
        return 0.0
    return float(g.std()) / (float(g.mean()) + BRIGHT_EPS)


def _flat(v):
    if isinstance(v, (int, float)):
        return [float(v)]
    out = []
    for x in v:
        out.extend(_flat(x))
    return out


def haze_check(contrast, scores) -> dict:
    """Haze verdict: ``contrast`` is the global RMS contrast (a number; a list / grid of zone
    contrasts is reduced to its median) and ``scores`` the zone sharpness scores. Hazy = low
    contrast AND even the sharpest zone has little fine detail."""
    vals = sorted(_flat(contrast)) if contrast is not None else []
    if not vals:
        return {"status": "ok", "contrast": None, "message": "No picture to judge."}
    k = len(vals)
    med = vals[k // 2] if k % 2 else 0.5 * (vals[k // 2 - 1] + vals[k // 2])
    flat_s = _flat(scores)
    top = max(flat_s) if flat_s else 0.0
    hazy = med < HAZE_CONTRAST and top < HAZE_SHARPNESS
    return {"status": "warn" if hazy else "ok", "contrast": round(med, 4),
            "message": ("Picture looks hazy everywhere — lens film still on, or condensation on the window?"
                        if hazy else "Contrast looks normal.")}


def analyse_zones(patches, contrast=None) -> dict:
    """Zones JSON body (without ``ok`` / ``grid``) from a grid of luma patches. ``contrast``: the
    global contrast of the whole frame (global_contrast); default: median of the zone contrasts."""
    mg = metrics_grid(patches)
    scores = [[m["sharp"] for m in row] for row in mg]
    inf = [[m["informative"] for m in row] for row in mg]
    tilt = tilt_from_zones(scores, inf, [[m["detail"] for m in row] for row in mg])
    haze = haze_check(contrast if contrast is not None else [[m["contrast"] for m in row] for row in mg], scores)
    if haze["status"] != "ok":
        status, message = "warn", haze["message"]
    elif tilt["status"] != "ok":
        status, message = tilt["status"], tilt["message"]
    elif not any(v for row in inf for v in row):
        status, message = "warn", "Too little detail to judge focus: point the camera at the tray."
    else:
        status, message = "ok", "Sharpness is even across the picture."
    return {
        "zones": [[round(v, 3) for v in row] for row in scores],
        "rel": [[round(v, 3) for v in row] for row in _rel(scores)],
        "informative": inf,
        "tilt": tilt, "haze": haze, "status": status, "message": message,
    }


def _refine_peak(xs, ys, i) -> float:
    """Parabolic interpolation of the maximum at index i (stays within the neighbours)."""
    if 0 < i < len(xs) - 1:
        y0, y1, y2 = ys[i - 1], ys[i], ys[i + 1]
        den = y0 - 2 * y1 + y2
        if den < 0:
            off = 0.5 * (y0 - y2) / den
            off = max(-0.5, min(0.5, off))
            step = (xs[i + 1] - xs[i - 1]) / 2.0
            return float(xs[i] + off * step)
    return float(xs[i])


def choose_sweep_position(positions, scores) -> dict:
    """Min-max choice over a focus sweep.

    ``positions``: lens positions (dioptres, ascending); ``scores``: per position a flat list of
    zone scores (same zone order each time). Each zone's curve is divided by its own maximum
    (so a busy zone does not outweigh bare soil); zones whose curve barely changes (no detail, or
    noise only) are left out. Returns ``best_index``, ``best_lens_position`` (parabola-refined),
    ``worst`` (per position: the lowest relative score of the responsive zones), ``responsive``
    (bool per zone), ``zone_best`` (refined best position per zone, None if not responsive) and
    ``at_edge`` (the optimum is the first/last position: the true one may lie outside)."""
    n = len(positions)
    if n == 0 or len(scores) != n:
        raise ValueError("positions and scores must have the same, non-zero length")
    nz = len(scores[0])
    curves = [[float(scores[p][z]) for p in range(n)] for z in range(nz)]
    responsive, rel = [], []
    for c in curves:
        hi, lo = max(c), min(c)
        responsive.append(bool(hi >= SWEEP_MIN_SCORE and hi >= SWEEP_RESPONSIVE * max(lo, 1e-9)))
        rel.append([v / hi if hi > 0 else 0.0 for v in c])
    use = [z for z in range(nz) if responsive[z]]
    if use:
        worst = [min(rel[z][p] for z in use) for p in range(n)]
    else:  # nothing responds: fall back to the total score
        tot = [sum(scores[p]) for p in range(n)]
        top = max(tot) or 1.0
        worst = [t / top for t in tot]
    i = max(range(n), key=lambda k: worst[k])
    zone_best = [(_refine_peak(positions, rel[z], max(range(n), key=lambda k: rel[z][k])) if responsive[z] else None)
                 for z in range(nz)]
    return {"best_index": i, "best_lens_position": _refine_peak(positions, worst, i), "worst": worst,
            "responsive": responsive, "zone_best": zone_best, "at_edge": i in (0, n - 1) and n > 2}


def sweep_tilt(zone_best, grid: int) -> dict:
    """Content-independent tilt from the sweep: the best lens position of the left vs right column
    (top vs bottom row). A difference of d dioptres = the two sides are at different distances."""
    def side(cells):
        vals = [zone_best[i * grid + j] for i, j in cells if zone_best[i * grid + j] is not None]
        return sum(vals) / len(vals) if vals else None

    out = {"status": "ok", "axis": "none", "dioptres": 0.0, "message": "Both sides of the tray focus at the same distance."}
    worst = 0.0
    for axis, a, b in (("left-right", side([(i, 0) for i in range(grid)]), side([(i, grid - 1) for i in range(grid)])),
                       ("top-bottom", side([(0, j) for j in range(grid)]), side([(grid - 1, j) for j in range(grid)]))):
        if a is None or b is None:
            continue
        d = abs(a - b)
        if d > worst:
            worst = d
            if d > SWEEP_TILT_WARN_D:
                nearer = ({"left-right": ("left", "right"), "top-bottom": ("top", "bottom")}[axis])[0 if a > b else 1]
                out = {"status": "warn", "axis": axis, "dioptres": round(d, 3),
                       "message": f"The {nearer} side of the tray is noticeably closer to the camera: check the mount is level."}
            else:
                out["dioptres"] = round(d, 3)
    return out


def depth_of_field(focus_mm, focal_mm, f_number, coc_mm) -> dict:
    """Thin-lens depth of field. Returns near / far limits (mm from the lens; far None = infinity)
    and the hyperfocal distance."""
    s, f, N, c = float(focus_mm), float(focal_mm), float(f_number), float(coc_mm)
    if s <= f or f <= 0 or N <= 0 or c <= 0:
        raise ValueError("focus distance must exceed the focal length; optics must be positive")
    H = f * f / (N * c) + f
    near = s * (H - f) / (H + s - 2 * f)
    far = None if s >= H else s * (H - f) / (H - s)
    return {"near_mm": near, "far_mm": far, "hyperfocal_mm": H}


def sensor_key(camera) -> str:
    m = str(getattr(camera, "model", "") or "").lower()
    if "imx708" in m:
        return "wide" if "wide" in m else "standard"
    if "imx477" in m or "imx577" in m:
        return "hq"
    return "wide"  # mock / unknown: the target hardware


def coc_mm(key: str) -> float:
    return SENSORS[key]["pixel_mm"] * COC_PX


def plan_focus(best_lp, plant_mm, camera_height_mm, key="wide", lens_limits=LENS_LIMITS) -> dict:
    """Shift focus from the measured optimum (≈ the soil / small seedlings) toward the canopy.

    The sweep's best position stands for the soil at ``camera_height_mm`` (lens calibration
    errors cancel because only the *difference* in dioptres is applied). Target focus distance =
    height - plant/2, but never so near that the soil leaves the far depth-of-field limit."""
    o = SENSORS[key]
    c = coc_mm(key)
    H = float(camera_height_mm)
    hyper = depth_of_field(max(H, 2 * o["focal_mm"]), o["focal_mm"], o["f_number"], c)["hyperfocal_mm"]
    target = H - plant_mm / 2.0
    # nearest focus whose far limit still reaches the soil: solve s (Hh - f) / (Hh - s) = H for s
    s_min = H * hyper / (hyper - o["focal_mm"] + H) + 0.5
    constrained = target < s_min
    s = max(target, s_min, 2 * o["focal_mm"])
    s = min(s, H)
    chosen = best_lp + (1000.0 / s - 1000.0 / H)
    lo, hi = lens_limits
    chosen = max(lo, min(hi, chosen))
    d = depth_of_field(s, o["focal_mm"], o["f_number"], c)
    far = d["far_mm"]
    sharp_from = 0.0 if far is None or far >= H else H - far
    sharp_to = max(0.0, H - d["near_mm"])
    return {"chosen_lens_position": chosen, "focus_distance_mm": s, "constrained": constrained,
            "dof": {"near_mm": round(d["near_mm"]), "far_mm": None if far is None else round(far),
                    "hyperfocal_mm": round(d["hyperfocal_mm"]),
                    "sharp_from_mm_above_soil": round(sharp_from), "sharp_to_mm_above_soil": round(sharp_to)}}


def peaking_mask(luma, rel_threshold: float = PEAK_LAP_REL, max_fraction: float = PEAK_MAX_FRACTION):
    """Boolean mask of in-focus edges: |Laplacian| of the 3x3-smoothed luma above ``rel_threshold``
    x mean luma and within the strongest ``max_fraction`` of pixels, grown by one pixel (plus shape)."""
    np = _np()
    g = np.asarray(luma, dtype=np.float32)
    h, w = g.shape
    mask = np.zeros((h, w), dtype=bool)
    if h < 5 or w < 5:
        return mask
    lap = np.abs(_lap(_box3(g)))
    thr = rel_threshold * (float(g.mean()) + BRIGHT_EPS)
    if 0 < max_fraction < 1:
        thr = max(thr, float(np.quantile(lap, 1.0 - max_fraction)))
    core = lap > thr
    mask[1:-1, 1:-1] = core
    out = mask.copy()  # 4-neighbour (plus-shaped) dilation for visibility
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    return out


def transparent_png(width: int, height: int) -> bytes:
    """A fully transparent overlay (focus peaking with nothing to paint)."""
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (max(1, int(width)), max(1, int(height))), (0, 0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


def peaking_png(luma) -> bytes:
    from PIL import Image

    np = _np()
    mask = peaking_mask(luma)
    rgba = np.zeros(mask.shape + (4,), dtype=np.uint8)
    rgba[mask] = PEAK_COLOUR
    buf = io.BytesIO()
    Image.fromarray(rgba).save(buf, format="PNG", compress_level=1)
    return buf.getvalue()


# --------------------------------------------------------------------------- camera access


def grab_zone_patches(camera, grid: int):
    """(grid x grid luma patches, metadata, source) - full-resolution crops when the camera has
    ``zone_crops``, else cells of a 1280 px preview."""
    fn = getattr(camera, "zone_crops", None)
    if callable(fn):
        patches, md = fn(grid, ZONE_CROP_PX)
        return patches, md or {}, "crops"
    img, md = camera.preview_image(PREVIEW_FALLBACK_W)
    return split_zones(to_luma(img), grid), md or {}, "preview"


def lens_limits_of(camera):
    """(lo, hi) dioptres the lens can be set to, or None (no lens motor, e.g. the HQ Camera)."""
    fn = getattr(camera, "lens_range", None)
    if callable(fn):
        r = fn()
        if not r:
            return None
        return max(LENS_LIMITS[0], float(r[0])), min(LENS_LIMITS[1], float(r[1]))
    if getattr(camera, "af_supported", None) is False:
        return None
    return LENS_LIMITS


def sweep_positions(center_lo, center_hi, steps, limits) -> list:
    """``steps`` evenly spaced positions covering [center_lo, center_hi] plus margins."""
    lo, hi = min(center_lo, center_hi) - SWEEP_MARGIN_D, max(center_lo, center_hi) + SWEEP_MARGIN_D
    if hi - lo < SWEEP_MIN_SPAN_D:
        mid = (lo + hi) / 2.0
        lo, hi = mid - SWEEP_MIN_SPAN_D / 2.0, mid + SWEEP_MIN_SPAN_D / 2.0
    L0, L1 = limits
    if lo < L0:
        hi, lo = min(L1, hi + (L0 - lo)), L0
    if hi > L1:
        lo, hi = max(L0, lo - (hi - L1)), L1
    if steps < 2:
        return [round((lo + hi) / 2, 4)]
    return [round(lo + (hi - lo) * k / (steps - 1), 4) for k in range(steps)]


def coarse_positions(limits, steps: int = COARSE_STEPS) -> list:
    """Evenly spaced positions over the usable lens range (COARSE_RANGE_D within ``limits``)."""
    lo, hi = max(limits[0], COARSE_RANGE_D[0]), min(limits[1], COARSE_RANGE_D[1])
    if hi <= lo:
        lo, hi = limits
    steps = max(2, int(steps))
    return [round(lo + (hi - lo) * k / (steps - 1), 4) for k in range(steps)]


def min_responsive(n_zones: int) -> int:
    return max(MIN_RESPONSIVE_ZONES, int(math.ceil(MIN_RESPONSIVE_FRAC * n_zones)))


class _Measured:
    """Zone scores per lens position, merged over several sweep passes (sorted by position)."""

    def __init__(self):
        self.data = {}

    def new(self, positions) -> list:
        return [p for p in positions if all(abs(p - q) > SAME_POSITION_D for q in self.data)]

    def add(self, positions, scores, infos) -> None:
        for p, s, i in zip(positions, scores, infos):
            self.data[p] = (s, i)

    def lists(self) -> tuple:
        pos = sorted(self.data)
        return pos, [self.data[p][0] for p in pos], [self.data[p][1] for p in pos]


def run_sweep(camera, positions, grid: int = 3) -> tuple:
    """Move the lens to each position (temporary override), score the zones. Caller holds the
    camera lock. Returns (positions, flat zone scores per position, informative per position)."""
    scores, infos = [], []
    for lp in positions:
        camera.set_lens_override(lp)
        patches, _md, _src = grab_zone_patches(camera, grid)
        mg = metrics_grid(patches)
        scores.append([m["sharp"] for row in mg for m in row])
        infos.append([m["informative"] for row in mg for m in row])
    return list(positions), scores, infos


# --------------------------------------------------------------------------- blueprint


def make_blueprint(service) -> Blueprint:
    bp = Blueprint("focus_tools", __name__)
    sweep_lock = threading.Lock()  # one sweep at a time
    peak_lock = threading.Lock()  # one peaking grab at a time
    peak_cache = {}  # w -> (monotonic t, png)

    def ok(payload, status=200):
        resp = jsonify(dict(payload, ok=True))
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def err(msg, status=400, **extra):
        resp = jsonify(dict(extra, ok=False, error=str(msg)))
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def busy():
        return err("A focus sweep is running; try again in a few seconds.", 409, busy=True)

    def camera_err(e):
        """503 for a failed frame grab (standard text for a camera timeout / busy camera)."""
        from .camera import camera_http_error

        known = camera_http_error(e)
        if known is not None:
            return err(known[0], 503, **known[1])
        return err(f"Could not read a frame: {e}", 503)

    def int_arg(name, default, lo, hi):
        try:
            v = int(request.args.get(name, default))
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be a whole number")
        return max(lo, min(hi, v))

    @bp.get("/api/quality/zones")
    def zones():
        try:
            grid = int_arg("grid", 3, *GRID_RANGE)
        except ValueError as e:
            return err(e)
        if sweep_lock.locked():
            return busy()
        try:
            patches, md, src = grab_zone_patches(service.camera, grid)
        except Exception as e:
            return camera_err(e)
        img = None
        try:
            img, _md = service.camera.preview_image(HAZE_PREVIEW_W)
            contrast = global_contrast(to_luma(img))
        except Exception:
            contrast = None  # fall back to the zone contrasts
        dark = darkness(img if img is not None else patches)
        if dark:  # lights off: noise would pass for detail - no verdict
            return ok(dict(dark, grid=grid, source=src, lens_position=(md or {}).get("LensPosition")))
        out = analyse_zones(patches, contrast)
        out.update(grid=grid, source=src, lens_position=(md or {}).get("LensPosition"))
        return ok(out)

    @bp.get("/api/quality/peaking.png")
    def peaking():
        try:
            w = int_arg("w", 640, *PEAK_W_RANGE)
        except ValueError as e:
            return err(e)
        if sweep_lock.locked():
            return busy()
        if not peak_lock.acquire(timeout=5.0):
            return err("camera busy", 503)
        try:
            hit = peak_cache.get(w)
            if hit is not None and time.monotonic() - hit[0] < PEAK_CACHE_S:
                pass
            else:
                img, _md = service.camera.preview_image(w)
                if img.width != w:  # Picamera2 subsamples by an integer step: make it exactly w wide
                    img = img.resize((w, max(1, round(img.height * w / img.width))), BILINEAR)
                dark = darkness(img)
                png = transparent_png(img.width, img.height) if dark else peaking_png(to_luma(img))
                hit = (time.monotonic(), png, dark)
                peak_cache.clear()
                peak_cache[w] = hit
        except Exception as e:
            return camera_err(e)
        finally:
            peak_lock.release()
        resp = Response(hit[1], mimetype="image/png")
        resp.headers["Cache-Control"] = "no-store"
        dark = hit[2] if len(hit) > 2 else None
        resp.headers["X-Quality-Status"] = "dark" if dark else "ok"
        if dark:  # nothing painted: sensor noise in a dark frame is not an edge
            resp.headers["X-Too-Dark"] = "1"
            resp.headers["X-Mean-Luma"] = str(dark["mean_luma"])
        return resp

    @bp.post("/api/quality/focus_sweep")
    def focus_sweep():
        b = request.get_json(silent=True)
        b = b if isinstance(b, dict) else {}
        camera = service.camera
        limits = lens_limits_of(camera)
        if limits is None:
            return err("This camera has no focus motor (HQ Camera): turn the focus ring on the lens by hand "
                       "while watching the zone sharpness meter (/api/quality/zones) and the focus peaking, "
                       "then tighten the lock screw.", 409, manual_focus=True)
        if not callable(getattr(camera, "set_lens_override", None)):
            return err("This camera driver cannot move the lens step by step.", 501)
        try:
            plant = b.get("plant_height_mm")
            plant = DEFAULT_PLANT_MM if plant in (None, "") else float(plant)
            steps = int(b.get("steps") or SWEEP_DEFAULT_STEPS)
            ch = b.get("camera_height_mm")
            height_source = "request"
            if ch in (None, ""):
                ch = (service.cfg.get("experiment") or {}).get("camera_height_mm")
                height_source = "config"
            ch = float(ch) if ch not in (None, "") else None
            if ch is None:
                height_source = "focus"  # derived from the best focus the full search finds
        except (TypeError, ValueError):
            return err("plant_height_mm, camera_height_mm and steps must be numbers")
        if not (math.isfinite(plant) and PLANT_RANGE_MM[0] <= plant <= PLANT_RANGE_MM[1]):
            return err(f"plant_height_mm must be {PLANT_RANGE_MM[0]:.0f}-{PLANT_RANGE_MM[1]:.0f}")
        if ch is not None and not (math.isfinite(ch) and CAMERA_HEIGHT_RANGE_MM[0] <= ch <= CAMERA_HEIGHT_RANGE_MM[1]):
            return err(f"camera_height_mm must be {CAMERA_HEIGHT_RANGE_MM[0]:.0f}-{CAMERA_HEIGHT_RANGE_MM[1]:.0f}")
        if ch is not None and plant > ch - 100:
            return err("plant_height_mm must be at least 10 cm less than the camera height")
        steps = max(SWEEP_STEPS[0], min(SWEEP_STEPS[1], steps))
        grid = 3
        key = sensor_key(camera)
        from .camera import CameraBusy, CameraTimeout

        if not sweep_lock.acquire(blocking=False):
            return busy()
        t0 = time.monotonic()
        try:
            cam_lock = getattr(camera, "_lock", None)
            if cam_lock is not None and not cam_lock.acquire(timeout=SWEEP_LOCK_TIMEOUT_S):
                return err("The camera is busy (a photo is being taken); try again in a few seconds.", 503, busy=True)
            try:
                # 1. Light check BEFORE the lens moves: in the dark every zone is noise and the
                #    sweep would lock a random position. Nothing is moved or changed then.
                try:
                    img0, md0 = camera.preview_image(160)
                except (CameraTimeout, CameraBusy):
                    raise
                except Exception:
                    img0, md0 = None, {}
                start_lp = (md0 or {}).get("LensPosition")
                start_lp = float(start_lp) if isinstance(start_lp, (int, float)) and math.isfinite(start_lp) else None
                dark = darkness(img0) if img0 is not None else None
                if dark:
                    return ok(dict(dark, locked=False, focus_changed=False, start_lens_position=start_lp,
                                   duration_s=round(time.monotonic() - t0, 2)))

                measured = _Measured()

                def measure(pos):
                    pos = measured.new(pos)
                    if pos:
                        p, sc, inf = run_sweep(camera, pos, grid)
                        measured.add(p, sc, inf)

                def choose():
                    pos, sc, _inf = measured.lists()
                    return pos, sc, choose_sweep_position(pos, sc)

                need = min_responsive(grid * grid)
                search = "full"
                positions = scores = choice = None
                if ch is not None:
                    # 2a. Known camera height: search around the expected soil / canopy distance.
                    search = "narrow"
                    measure(sweep_positions(1000.0 / ch, 1000.0 / max(ch - plant, 50.0), steps, limits))
                    positions, scores, choice = choose()
                    # optimum at the end of the range: look a little further that way, then re-choose
                    if choice["at_edge"] and len(positions) > 1:
                        step = positions[1] - positions[0]
                        if choice["best_index"] == 0:
                            extra = [round(positions[0] - step * k, 4) for k in range(1, SWEEP_EDGE_EXTRA + 1)
                                     if positions[0] - step * k >= limits[0] - 1e-9][::-1]
                        else:
                            extra = [round(positions[-1] + step * k, 4) for k in range(1, SWEEP_EDGE_EXTRA + 1)
                                     if positions[-1] + step * k <= limits[1] + 1e-9]
                        if extra:
                            measure(extra)
                            positions, scores, choice = choose()
                    if choice["at_edge"] or sum(choice["responsive"]) < need:
                        search = "narrow+full"  # wrong height, or nothing sharp in that range
                if search != "narrow":
                    # 2b. Coarse pass over the whole usable lens range, then a fine pass around
                    #     the coarse best (no camera height is guessed from the lens position).
                    coarse = coarse_positions(limits)
                    measure(coarse)
                    positions, scores, choice = choose()
                    best_c = choice["best_lens_position"]
                    if best_c >= coarse[-1] - SAME_POSITION_D and coarse[-1] < limits[1] - SAME_POSITION_D:
                        cstep = coarse[1] - coarse[0]  # sharpest at the near end: look nearer
                        measure([round(coarse[-1] + cstep * k, 4) for k in range(1, SWEEP_EDGE_EXTRA + 1)
                                 if coarse[-1] + cstep * k <= limits[1] + 1e-9])
                        positions, scores, choice = choose()
                        best_c = choice["best_lens_position"]
                    measure(sweep_positions(best_c, best_c, steps, limits))
                    positions, scores, choice = choose()
                if sum(choice["responsive"]) < need:
                    # 3. Too little detail (bare wall, lens cap, very dim): never lock a guess.
                    with_restore(camera)
                    msg = ("Too little detail to set the focus: only "
                           f"{sum(choice['responsive'])} of {grid * grid} parts of the picture change "
                           "with focus. Put the tray (or a printed page) under the camera and run it again.")
                    return ok({"status": "warn", "message": msg, "action": "Put something with detail under the "
                               "camera, then run the focus sweep again.", "locked": False, "focus_changed": False,
                               "too_little_detail": True, "positions": positions,
                               "scores": [[round(v, 3) for v in row] for row in scores],
                               "worst": [round(v, 3) for v in choice["worst"]], "responsive": choice["responsive"],
                               "responsive_needed": need, "search": search, "start_lens_position": start_lp,
                               "duration_s": round(time.monotonic() - t0, 2)})
                best = choice["best_lens_position"]
                soil_h = ch if ch is not None else (1000.0 / best if best > 0.2 else None)
                if soil_h is not None and soil_h > 2 * SENSORS[key]["focal_mm"] + 10:
                    plan = plan_focus(best, plant, soil_h, key, limits)
                else:  # focused at (near) infinity and no height: nothing sensible to shift
                    plan = {"chosen_lens_position": best, "focus_distance_mm": None, "constrained": False,
                            "dof": {"near_mm": None, "far_mm": None, "hyperfocal_mm": None,
                                    "sharp_from_mm_above_soil": 0, "sharp_to_mm_above_soil": None}}
                chosen = round(max(limits[0], min(limits[1], plan["chosen_lens_position"])), 3)
                # park the lens at the result until the config lock below takes over (a capture
                # that sneaks in between uses the new focus, not the last sweep step)
                camera.set_lens_override(chosen)
            except (CameraTimeout, CameraBusy) as e:
                log.error("focus sweep: %s", e)
                with_restore(camera)
                return camera_err(e)
            except Exception as e:
                log.exception("focus sweep failed")
                with_restore(camera)
                return err(f"Focus sweep failed: {e}", 500)
            finally:
                if cam_lock is not None:
                    cam_lock.release()

            # Lock it: the same config path as /api/setup/focus (manual lens position).
            try:
                cfg = service.update_config({"camera": {"focus": {"mode": "manual", "lens_position": chosen}}})
            except Exception as e:
                with_restore(camera)
                return err(f"Could not lock focus: {e}", 500)
            with_restore(camera)  # drop the override: the camera now follows the locked config

            worst_at_best = choice["worst"][choice["best_index"]]
            tilt = sweep_tilt(choice["zone_best"], grid)
            dof = plan["dof"]
            warn = []
            if not any(choice["responsive"]):
                warn.append("Too little detail to measure focus everywhere: put the tray (or a printed page) under the camera and run it again.")
            if choice["at_edge"]:
                warn.append("Best focus is at the end of the lens range: check the camera height.")
            if tilt["status"] != "ok":
                warn.append(tilt["message"])
            elif worst_at_best < SWEEP_WORST_WARN and any(choice["responsive"]):
                warn.append("One part of the tray never gets fully sharp: check the mount is level and the lens is clean.")
            sharp_to = dof.get("sharp_to_mm_above_soil")
            if sharp_to is not None and plant > 0 and sharp_to < plant:
                warn.append(f"Plants taller than {sharp_to / 10:.1f} cm will be slightly soft: raise the camera "
                            "or run the focus sweep again as they grow.")
            if dof.get("sharp_from_mm_above_soil"):
                warn.append("The soil is just outside the sharp range.")
            if warn:
                status, message = "warn", " ".join(warn)
            elif sharp_to is not None:
                status = "ok"
                message = (f"Focus set for the whole tray. Everything from soil to {sharp_to / 10:.1f} cm "
                           "will be sharp.")
            else:
                status, message = "ok", "Focus set for the whole tray."
            result = {
                "positions": positions,
                "scores": [[round(v, 3) for v in row] for row in scores],
                "worst": [round(v, 3) for v in choice["worst"]],
                "responsive": choice["responsive"],
                "zone_best": [None if v is None else round(v, 3) for v in choice["zone_best"]],
                "best_lens_position": round(best, 3),
                "chosen_lens_position": chosen,
                "focus_distance_mm": None if plan["focus_distance_mm"] is None else round(plan["focus_distance_mm"]),
                "camera_height_mm": None if soil_h is None else round(soil_h),
                "camera_height_source": height_source,
                "search": search,
                "start_lens_position": start_lp,
                "locked": True, "focus_changed": True,
                "plant_height_mm": plant,
                "sensor": key,
                "dof": dof,
                "tilt": tilt,
                "focus": cfg["camera"]["focus"],
                "duration_s": round(time.monotonic() - t0, 2),
                "status": status, "message": message,
            }
            try:
                service.log_event("focus_sweep", {
                    "result": status, "best_lens_position": result["best_lens_position"],
                    "chosen_lens_position": chosen, "focus_distance_mm": result["focus_distance_mm"],
                    "camera_height_mm": result["camera_height_mm"], "plant_height_mm": plant,
                    "dof": dof, "tilt": tilt["status"], "steps": len(positions),
                    "duration_s": result["duration_s"]})
            except Exception:
                log.exception("logging focus_sweep failed")
            return ok(result)
        finally:
            sweep_lock.release()

    bp.sweep_lock = sweep_lock  # for tests
    return bp


def with_restore(camera) -> None:
    """Drop the temporary lens override (the camera returns to its configured focus)."""
    try:
        camera.set_lens_override(None)
    except Exception:
        log.exception("restoring the configured focus failed")


__all__ = ["make_blueprint", "zone_sharpness", "tilt_from_zones", "haze_check", "global_contrast", "choose_sweep_position",
           "depth_of_field", "peaking_mask", "patch_metrics", "analyse_zones", "plan_focus", "sweep_tilt",
           "to_luma", "split_zones"]
