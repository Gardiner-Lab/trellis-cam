"""Picture-quality checks for the setup wizard: glare, light evenness, grow-light flicker,
vibration and sensor noise (-> frame-averaging advice).

Everything is numpy-only (the Pi has no OpenCV / scipy) and runs on small preview-size frames
(<= 1280 px wide, bursts of <= 12 frames), never on 12 MP arrays. The analysis is read-only: it
never changes the configuration. Burst checks (flicker, vibration) add one ``image_check`` row to
events.csv.

Pure functions (unit tested with synthetic scenes, reusable elsewhere):
    glare_blobs, zone_evenness, row_banding_score, frame_variation, flicker_safe_exposure,
    phase_shift, estimate_noise, recommend_frames

HTTP API (``make_blueprint(service)``; every check returns ``status`` ok|warn|bad, a plain
``message`` and the one ``action`` to take, plus the numbers; ``status`` "dark" (with
``mean_luma``) when the picture is too dark to judge - lights off - see darkness.py):
    GET  /api/quality/glare        bright reflections (blobs of clipped pixels)
    GET  /api/quality/evenness     light falloff over a grid (?grid=3)
    POST /api/quality/flicker      grow-light flicker (burst; row banding + frame-to-frame jumps)
    POST /api/quality/vibration    frame-to-frame movement (burst; phase correlation)
    GET  /api/quality/noise        sensor noise -> how many frames to average
    GET  /api/quality/quick        glare + evenness + noise from one 2-frame grab
Only one check runs at a time (409 ``busy`` otherwise).
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time

import numpy as np

from .darkness import darkness

log = logging.getLogger(__name__)

# Mains frequency: lamps flicker at twice this (50 Hz -> 100 Hz, period 10 ms). The Netherlands
# and Europe use 50 Hz; 60 Hz (Americas) is allowed via TRELLIS_MAINS_HZ or ?mains_hz=60.
MAINS_HZ = 50
ALLOWED_MAINS_HZ = (50, 60)
MAX_EXPOSURE_US = 100000  # = autoadjust exposure.max_exposure_us: longer risks motion blur

ANALYSIS_WIDTH = 640  # glare / evenness / noise / flicker frames
VIBRATION_WIDTH = 1280  # vibration needs finer detail: shifts are scaled up to the full photo
VIBRATION_CROP = 384  # centre crop (px) for the shift estimate (FFT size; ~0.1 s per pair on a Pi 5)
FLICKER_FRAMES = 10
VIBRATION_FRAMES = 12
VIBRATION_EVERY = 2  # every 2nd camera frame: ~12 x 2 x 70 ms = ~1.7 s at full resolution

# Glare: same "clipped" definition as capture.exposure_stats (any channel >= 250); blobs are
# grown from "near clipped" pixels (>= 245) so a reflection's soft rim belongs to it.
NEAR_CLIP = 245
GLARE_MASK_WIDTH = 320  # blobs are labelled on a 2x-reduced mask (speed; speck suppression)
GLARE_MIN_BLOB_PCT = 0.02  # smaller blobs are specks (wet-leaf sparkle), ignored
GLARE_SIG_BLOB_PCT = 0.05  # a blob this big counts as a reflection to fix
GLARE_BAD_PCT = 1.0  # clipped % / largest blob % above this = bad (capture.CLIP_WARN_HIGH_PCT)
GLARE_OVEREXPOSED_PCT = 10.0  # this much clipped: the whole picture is too bright
GLARE_MAX_BLOBS = 8

# Evenness: relative median brightness of the darkest zone vs the brightest.
EVEN_OK = 0.80  # <= 20 % falloff: flat-field calibration corrects it with little noise cost
EVEN_WARN = 0.60  # 20-40 %: correctable but the dark side is noisier; > 40 %: fix the lights
EVEN_SIDE_MIN = 0.05  # a side / corner must be this much darker to be named

# Flicker.
BANDING_PROMINENCE = 6.0  # spectral peak / median power in the band: a real periodic pattern
BANDING_WARN_PCT = 1.0  # band amplitude, % of mean brightness (just visible in flat areas)
BANDING_BAD_PCT = 3.0  # clearly visible bands / measurable colour-area errors
FRAME_VAR_WARN_PCT = 2.0  # frame-to-frame brightness range (max-min)/mean
FRAME_VAR_BAD_PCT = 5.0

# Vibration (in full-resolution photo pixels).
VIB_OK_PX = 1.5  # below ~1.5 px: invisible even in an 8-frame average
VIB_BAD_PX = 4.0  # several px: averaged photos smear; measurements of small seedlings suffer
VIB_MIN_PEAK = 0.3  # aligned-frame correlation below this = frame not comparable (ignored)

# Noise: residual grain target after averaging (sigma on 0-255 luma). 2.0 is about the JPEG's own
# quantisation noise and far below the ~10+ level colour differences that separate plants from soil.
NOISE_TARGET = 2.0
NOISE_BAD = 8.0  # even 8 frames leave > 2.8: add light rather than average
FRAME_CHOICES = (1, 2, 4, 8)


def mains_hz_default() -> int:
    try:
        v = int(os.environ.get("TRELLIS_MAINS_HZ", MAINS_HZ))
    except ValueError:
        v = MAINS_HZ
    return v if v in ALLOWED_MAINS_HZ else MAINS_HZ


# --------------------------------------------------------------------------- array helpers


def to_luma(a) -> np.ndarray:
    """float32 luma (H, W) of a uint8/float RGB (H, W, 3) array or PIL image; 2-D passes through."""
    if not isinstance(a, np.ndarray):
        a = np.asarray(a.convert("RGB") if hasattr(a, "convert") else a)
    if a.ndim == 2:
        return a.astype(np.float32)
    a = a[..., :3].astype(np.float32)
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def _as_rgb(a) -> np.ndarray:
    if not isinstance(a, np.ndarray):
        a = np.asarray(a.convert("RGB"))
    if a.ndim == 2:
        a = np.repeat(a[..., None], 3, axis=2)
    return a[..., :3]


def _shrink(a: np.ndarray, width: int) -> np.ndarray:
    """Nearest-neighbour subsample so the result is <= width px wide (keeps real pixel values)."""
    step = max(1, -(-a.shape[1] // int(width)))
    return a[::step, ::step]


def _box3(a: np.ndarray) -> np.ndarray:
    """3x3 box mean with edge padding."""
    p = np.pad(a, 1, mode="edge")
    out = np.zeros_like(a, dtype=np.float32)
    for dy in range(3):
        for dx in range(3):
            out += p[dy:dy + a.shape[0], dx:dx + a.shape[1]]
    return out / 9.0


def _result(status: str, message: str, action: str, **numbers) -> dict:
    d = {"status": status, "message": message, "action": action}
    d.update(numbers)
    return d


# --------------------------------------------------------------------------- glare


def _label_runs(mask: np.ndarray) -> list:
    """8-connected components of a boolean mask via run-length union-find.
    Returns [{"area", "x0", "y0", "x1", "y1" (exclusive), "sx", "sy"}] (unsorted)."""
    parent = []
    stats = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    prev = []  # (start, end, run id) of the previous row
    for y in range(mask.shape[0]):
        row = mask[y]
        if not row.any():
            prev = []
            continue
        d = np.diff(np.concatenate(([0], row.view(np.int8), [0])))
        starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        cur = []
        j = 0
        for s, e in zip(starts.tolist(), ends.tolist()):
            rid = len(parent)
            parent.append(rid)
            n = e - s
            stats.append([n, s, y, e, y + 1, (s + e - 1) * n / 2.0, y * n])
            # previous-row runs touching [s, e) incl. diagonals: ps <= e and pe >= s
            while j < len(prev) and prev[j][1] < s:
                j += 1
            k = j
            while k < len(prev) and prev[k][0] <= e:
                ra, rb = find(rid), find(prev[k][2])
                if ra != rb:
                    parent[rb] = ra
                k += 1
            cur.append((s, e, rid))
        prev = cur
    comps = {}
    for i, st in enumerate(stats):
        r = find(i)
        c = comps.get(r)
        if c is None:
            comps[r] = list(st)
        else:
            c[0] += st[0]
            c[1] = min(c[1], st[1])
            c[2] = min(c[2], st[2])
            c[3] = max(c[3], st[3])
            c[4] = max(c[4], st[4])
            c[5] += st[5]
            c[6] += st[6]
    return [{"area": c[0], "x0": c[1], "y0": c[2], "x1": c[3], "y1": c[4], "sx": c[5], "sy": c[6]}
            for c in comps.values()]


def glare_blobs(image, near_clip: int = NEAR_CLIP, clip_high: int = None, mask_width: int = GLARE_MASK_WIDTH,
                min_blob_pct: float = GLARE_MIN_BLOB_PCT, max_blobs: int = GLARE_MAX_BLOBS) -> dict:
    """Bright reflections: connected blobs of (near-)clipped pixels.

    Returns {"clipped_pct" (any channel >= clip_high, % of frame), "near_clipped_pct",
    "blobs": [{"x", "y", "w", "h" (bounding box, 0-1 of the frame, x/y = top-left), "cx", "cy"
    (centroid), "pct" (area % of frame)}] largest first, at most ``max_blobs``}."""
    if clip_high is None:
        from .capture import CLIP_HIGH as clip_high
    a = _as_rgb(image)
    mx = a.max(axis=2)
    n = max(1, mx.size)
    clipped_pct = float(np.count_nonzero(mx >= clip_high)) * 100.0 / n
    near = mx >= near_clip
    near_pct = float(np.count_nonzero(near)) * 100.0 / n
    # 2x2 (or larger) block reduce: a mask pixel is set if >= half of its block is near-clipped
    f = max(1, -(-near.shape[1] // int(mask_width)))
    hh, ww = (near.shape[0] // f) * f, (near.shape[1] // f) * f
    if f > 1 and hh and ww:
        small = near[:hh, :ww].reshape(hh // f, f, ww // f, f).mean(axis=(1, 3)) >= 0.5
    else:
        small = near
    sh, sw = small.shape
    total = max(1, sh * sw)
    min_area = max(2, int(math.ceil(min_blob_pct / 100.0 * total)))
    blobs = []
    for c in _label_runs(small):
        if c["area"] < min_area:
            continue
        blobs.append({
            "x": round(c["x0"] / sw, 4), "y": round(c["y0"] / sh, 4),
            "w": round((c["x1"] - c["x0"]) / sw, 4), "h": round((c["y1"] - c["y0"]) / sh, 4),
            "cx": round((c["sx"] / c["area"] + 0.5) / sw, 4), "cy": round((c["sy"] / c["area"] + 0.5) / sh, 4),
            "pct": round(c["area"] * 100.0 / total, 3),
        })
    blobs.sort(key=lambda b: -b["pct"])
    return {"clipped_pct": round(clipped_pct, 3), "near_clipped_pct": round(near_pct, 3),
            "blobs": blobs[:max_blobs], "blob_count": len(blobs)}


def glare_check(image) -> dict:
    g = glare_blobs(image)
    sig = [b for b in g["blobs"] if b["pct"] >= GLARE_SIG_BLOB_PCT]
    largest = g["blobs"][0]["pct"] if g["blobs"] else 0.0
    n = len(sig)
    places = "1 place" if n == 1 else f"{n} places"
    if g["clipped_pct"] >= GLARE_OVEREXPOSED_PCT:
        return _result("bad", f"Much of the picture is too bright ({g['clipped_pct']:.0f}% washed out).",
                       "Lower the exposure (lock colour again) or dim the lights.", **g)
    if n == 0:
        if g["blob_count"]:
            return _result("ok", "Only tiny bright specks - fine.", "Nothing to do.", **g)
        return _result("ok", "No bright reflections.", "Nothing to do.", **g)
    status = "bad" if (g["clipped_pct"] >= GLARE_BAD_PCT or largest >= GLARE_BAD_PCT) else "warn"
    return _result(status, f"Bright reflections in {places} (humidity dome, wet soil or a lamp in view).",
                   "Move the light, remove the lid, or water after the photo.", **g)


# --------------------------------------------------------------------------- evenness

_SIDE_WORDS = {"left": "Left side", "right": "Right side", "top": "Top", "bottom": "Bottom"}


def zone_evenness(image, grid: int = 3, width: int = 320) -> dict:
    """Light evenness over a ``grid`` x ``grid`` raster.

    Per zone: median luma of the soil / background (green plant pixels, clipped and black pixels
    left out when enough others remain). Returns {"zones" (relative to the brightest zone, rows
    top to bottom), "zones_luma", "min_rel", "darkest" (none|left|right|top|bottom|corner-top-left
    |corner-top-right|corner-bottom-left|corner-bottom-right|edges|centre), "gradient_pct"}."""
    grid = max(2, min(int(grid), 6))
    rgb = _shrink(_as_rgb(image), width).astype(np.float32)
    luma = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    exg = 2 * rgb[..., 1] - rgb[..., 0] - rgb[..., 2]
    plant = (exg > 30) & (rgb[..., 1] > 40)
    valid = (rgb.max(axis=2) < 250) & (luma > 5)
    h, w = luma.shape
    ys = np.linspace(0, h, grid + 1).astype(int)
    xs = np.linspace(0, w, grid + 1).astype(int)
    med = np.zeros((grid, grid))
    for j in range(grid):
        for i in range(grid):
            zl = luma[ys[j]:ys[j + 1], xs[i]:xs[i + 1]]
            keep = (valid & ~plant)[ys[j]:ys[j + 1], xs[i]:xs[i + 1]]
            if np.count_nonzero(keep) < 0.25 * zl.size:
                keep = valid[ys[j]:ys[j + 1], xs[i]:xs[i + 1]]
            vals = zl[keep] if np.count_nonzero(keep) >= 0.05 * zl.size else zl
            med[j, i] = float(np.median(vals)) if vals.size else 0.0
    top = med.max()
    rel = med / top if top > 0 else np.ones_like(med)
    min_rel = float(rel.min())

    cols, rows = rel.mean(axis=0), rel.mean(axis=1)
    dx = (cols[0] - cols[-1]) / max(cols[0], cols[-1], 1e-6)  # > 0: right darker
    dy = (rows[0] - rows[-1]) / max(rows[0], rows[-1], 1e-6)  # > 0: bottom darker
    gh, gv = abs(dx), abs(dy)
    darkest = "none"
    gradient = 1.0 - min_rel
    if 1.0 - min_rel >= EVEN_SIDE_MIN:
        if gh >= EVEN_SIDE_MIN and gv >= EVEN_SIDE_MIN and min(gh, gv) >= 0.5 * max(gh, gv):
            v = "bottom" if dy > 0 else "top"
            hz = "right" if dx > 0 else "left"
            darkest = f"corner-{v}-{hz}"
            gradient = 1.0 - rel[-1 if dy > 0 else 0, -1 if dx > 0 else 0]
        elif max(gh, gv) >= EVEN_SIDE_MIN:
            if gh >= gv:
                darkest, gradient = ("right" if dx > 0 else "left"), gh
            else:
                darkest, gradient = ("bottom" if dy > 0 else "top"), gv
        else:
            centre = rel[1:-1, 1:-1] if grid >= 3 else None
            ring = np.concatenate([rel[0], rel[-1], rel[1:-1, 0], rel[1:-1, -1]])
            if centre is not None and centre.size and centre.mean() > ring.mean():
                darkest = "edges"
                gradient = 1.0 - ring.mean() / max(centre.mean(), 1e-6)
            else:
                darkest = "centre"
    return {"grid": grid, "zones": [[round(float(v), 3) for v in r] for r in rel],
            "zones_luma": [[round(float(v), 1) for v in r] for r in med],
            "min_rel": round(min_rel, 3), "darkest": darkest,
            "gradient_pct": int(round(max(0.0, float(gradient)) * 100))}


def evenness_check(image, grid: int = 3) -> dict:
    e = zone_evenness(image, grid)
    pct, where = e["gradient_pct"], e["darkest"]
    if where in _SIDE_WORDS:
        place = f"{_SIDE_WORDS[where]} gets"
    elif where.startswith("corner-"):
        place = where[len("corner-"):].capitalize() + " corner gets"
    elif where == "edges":
        place = "The edges get"
    elif where == "centre":
        place = "The middle gets"
    else:
        place = None
    if e["min_rel"] >= EVEN_OK:
        msg = "Light is even across the picture." if place is None or pct < 10 else \
            f"Light is even enough (at most {pct}% difference)."
        return _result("ok", msg, "Nothing to do; flat-field calibration corrects small differences.", **e)
    status = "warn" if e["min_rel"] >= EVEN_WARN else "bad"
    msg = f"{place} {pct}% less light." if place else f"Some parts get {pct}% less light."
    return _result(status, msg, "Move or add lights; flat-field calibration will correct the rest.", **e)


# --------------------------------------------------------------------------- flicker


def _row_profile(a) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    if a.ndim == 3:
        a = to_luma(a).astype(np.float64)
    return a.mean(axis=1) if a.ndim == 2 else a


def row_banding_score(frame, reference=None, min_period: int = 6, prominence_min: float = BANDING_PROMINENCE) -> dict:
    """Periodic horizontal bands (rolling-shutter flicker) in a frame.

    ``frame``: luma / RGB frame or a 1-D row-mean profile. With ``reference`` (another frame of
    the same scene) the ratio of the two row profiles is analysed instead, which cancels the
    scene's own row structure (seedling-tray rows, shelf edges) and leaves only light that changed
    between the frames - flicker bands drift between frames, the scene does not.

    Returns {"score" (band amplitude in % of mean brightness; 0 unless the peak is a clear
    periodic component), "peak_pct" (amplitude of the strongest component anyway),
    "period_rows" (in rows of the analysed frame), "prominence"}."""
    rows = _row_profile(frame)
    if reference is not None:
        ref = _row_profile(reference)
        rel = rows / np.maximum(ref, 1e-6) - 1.0
    else:
        rel = rows / max(float(rows.mean()), 1e-6) - 1.0
    n = rel.size
    if n < 4 * min_period:
        return {"score": 0.0, "peak_pct": 0.0, "period_rows": None, "prominence": 0.0}
    x = np.arange(n, dtype=np.float64)
    rel = rel - np.polyval(np.polyfit(x, rel, 2), x)  # light gradients are not banding
    win = np.hanning(n)
    spec = np.abs(np.fft.rfft(rel * win))
    kmin, kmax = 2, n // min_period  # at least 2 bands per frame, at least min_period rows each
    band = spec[kmin:kmax + 1]
    if band.size < 3:
        return {"score": 0.0, "peak_pct": 0.0, "period_rows": None, "prominence": 0.0}
    k = int(np.argmax(band)) + kmin
    amp = 2.0 * spec[k] / win.sum() * 100.0
    power = band ** 2
    prom = float(power.max() / max(float(np.median(power)), 1e-18))
    return {"score": round(float(amp), 3) if prom >= prominence_min else 0.0, "peak_pct": round(float(amp), 3),
            "period_rows": round(n / k, 1), "prominence": round(min(prom, 1e6), 1)}


def frame_variation(frames) -> dict:
    """Frame-to-frame brightness change of a burst (frames or per-frame mean values).
    Returns {"pct" ((max - min) / mean, %), "std_pct", "means"}."""
    means = np.array([float(np.mean(f)) if np.ndim(f) else float(f) for f in frames], dtype=np.float64)
    if means.size < 2 or means.mean() <= 0:
        return {"pct": 0.0, "std_pct": 0.0, "means": [round(float(m), 2) for m in means]}
    mu = means.mean()
    return {"pct": round(float((means.max() - means.min()) / mu * 100.0), 3),
            "std_pct": round(float(means.std() / mu * 100.0), 3),
            "means": [round(float(m), 2) for m in means]}


def flicker_safe_exposure(current_us, mains_hz: int = MAINS_HZ, max_us: int = MAX_EXPOSURE_US) -> int:
    """Exposure time (us) that is a whole number of light-flicker periods (lamps on 50 Hz mains
    flicker at 100 Hz: multiples of 10000 us; 60 Hz: 8333 us), closest to ``current_us``; ties go
    to the shorter one (less risk of clipping). At least one period, at most ``max_us``."""
    if mains_hz not in ALLOWED_MAINS_HZ:
        raise ValueError(f"mains_hz must be one of {ALLOWED_MAINS_HZ}")
    period = 1e6 / (2.0 * mains_hz)
    cur = max(0.0, float(current_us or 0))
    lo = math.floor(cur / period)
    k = lo if (lo >= 1 and cur - lo * period <= (lo + 1) * period - cur) else lo + 1
    k = max(1, min(k, max(1, int(max_us // period))))
    return int(round(k * period))


def flicker_analysis(lumas, exposure_us=None, gain=None, mains_hz: int = MAINS_HZ) -> dict:
    """Flicker verdict from a burst of luma frames (pure; used by POST /api/quality/flicker)."""
    lumas = [np.asarray(f, dtype=np.float32) for f in lumas]
    pair_scores = []
    if len(lumas) >= 2:
        # frame 0 against each other frame: static scene cancels, drifting bands remain; the
        # pair with the largest phase difference shows ~2x the band amplitude -> halve it.
        # A shaking camera would also change the row profile: undo each frame's vertical shift
        # first (phase correlation is blind to the few Fourier terms of a smooth band pattern).
        ref_rows = _row_profile(lumas[0])
        y = np.arange(ref_rows.size, dtype=np.float64)
        for f in lumas[1:]:
            rows = _row_profile(f)
            try:
                _dx, dy, peak = phase_shift(_centre_crop(lumas[0], 256), _centre_crop(f, 256))
            except Exception:
                dy, peak = 0.0, 0.0
            if peak >= VIB_MIN_PEAK and abs(dy) >= 0.25:
                rows = np.interp(y + dy, y, rows)
                m = max(2, int(math.ceil(abs(dy))) + 1)  # rows shifted in from outside: drop
                pair_scores.append(row_banding_score(rows[m:-m], reference=ref_rows[m:-m]))
            else:
                pair_scores.append(row_banding_score(rows, reference=ref_rows))
    best = max(pair_scores, key=lambda r: r["score"]) if pair_scores else {"score": 0.0, "period_rows": None,
                                                                             "prominence": 0.0}
    banding = round(best["score"] / 2.0, 3)
    var = frame_variation(lumas)
    period_us = int(round(1e6 / (2.0 * mains_hz)))
    rec = flicker_safe_exposure(exposure_us, mains_hz) if exposure_us else period_us
    safe_now = bool(exposure_us) and abs(float(exposure_us) - rec) <= 0.03 * period_us
    detected = banding >= BANDING_WARN_PCT or var["pct"] >= FRAME_VAR_WARN_PCT
    rec_gain = None
    if exposure_us and gain:
        rec_gain = round(max(1.0, float(gain) * float(exposure_us) / rec), 3)
    out = {
        "detected": bool(detected), "banding_score": banding, "band_period_rows": best.get("period_rows"),
        "frame_variation_pct": var["pct"],
        "frame_means": var["means"], "frames": len(lumas),
        "exposure_us": int(exposure_us) if exposure_us else None, "gain": gain,
        "recommended_exposure_us": rec, "recommended_gain": rec_gain, "flicker_period_us": period_us,
        "mains_hz": mains_hz, "exposure_flicker_safe": safe_now,
    }
    ms = f"{rec / 1000:g}"
    if not detected:
        msg = "No flicker seen." if safe_now or not exposure_us else \
            "No flicker seen at the moment."
        act = "Nothing to do." if safe_now else \
            f"Optional: use exposure {ms} ms so dimmed grow lights can never cause bands."
        return _result("ok", msg, act, **out)
    bad = banding >= BANDING_BAD_PCT or var["pct"] >= FRAME_VAR_BAD_PCT
    if safe_now:
        # Already a whole number of 50 Hz periods and still flickering: another mains frequency or
        # a PWM driver that is not mains-locked.
        other = 60 if mains_hz == 50 else 50
        return _result("bad" if bad else "warn",
                       "Your grow lights flicker even at a flicker-safe exposure.",
                       f"Check the lamp dimmer (set it to 100% or a non-PWM driver), or try the {other} Hz setting.",
                       **out)
    return _result("bad" if bad else "warn",
                   "Your grow lights flicker. Photos may show dark bands and jump in brightness.",
                   f"Use exposure {ms} ms (set automatically when you lock colour).", **out)


# --------------------------------------------------------------------------- vibration


def _fourier_shift(a: np.ndarray, dx: float, dy: float, fa=None) -> np.ndarray:
    """``a`` moved right by dx and down by dy (sub-pixel; wraps around at the edges).
    ``fa``: precomputed np.fft.fft2(a)."""
    h, w = a.shape
    ex = np.exp(-2j * np.pi * np.fft.fftfreq(w) * dx)
    ey = np.exp(-2j * np.pi * np.fft.fftfreq(h) * dy)
    if fa is None:
        fa = np.fft.fft2(a)
    return np.fft.ifft2(fa * ey[:, None] * ex[None, :]).real


def phase_shift(a, b, refine: int = 4) -> tuple:
    """Translation of ``b`` relative to ``a``: (dx, dy, quality).

    ``b`` ~= ``a`` moved right by dx and down by dy. Coarse step: phase correlation (windowed,
    whitened cross-power spectrum, gently low-passed so sensor noise in the high frequencies does
    not drown the peak). Fine step: a few Lucas-Kanade (least-squares gradient) iterations on the
    aligned frames, accurate to ~0.1 px even on smooth, noisy scenes. ``quality`` is the
    correlation coefficient of the aligned frames (0-1): below ~0.3 the frames are not comparable
    (lights switched, something covered the lens)."""
    a = to_luma(a).astype(np.float64)
    b = to_luma(b).astype(np.float64)
    h, w = a.shape
    # brightness / contrast changes (flicker, auto exposure) are not movement
    a = (a - a.mean()) / max(float(a.std()), 1e-6)
    b = (b - b.mean()) / max(float(b.std()), 1e-6)
    win = np.outer(np.hanning(h), np.hanning(w))
    fa = np.fft.fft2((a - (a * win).sum() / win.sum()) * win)
    fb = np.fft.fft2((b - (b * win).sum() / win.sum()) * win)
    r = fb * np.conj(fa)
    mag = np.abs(r)
    r /= mag + 0.3 * mag.mean() + 1e-12
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    r *= np.exp(-(fx ** 2 + fy ** 2) / (2 * 0.15 ** 2))
    c = np.fft.ifft2(r).real
    iy, ix = np.unravel_index(int(np.argmax(c)), c.shape)
    dx = float(ix if ix <= w // 2 else ix - w)
    dy = float(iy if iy <= h // 2 else iy - h)

    def inner(m):
        return m[mg:h - mg, mg:w - mg]

    fa_plain = np.fft.fft2(a)
    quality = 0.0
    for _ in range(max(1, int(refine))):
        mg = int(math.ceil(max(abs(dx), abs(dy)))) + 3
        if 2 * mg >= min(h, w) - 8:
            break
        s = _fourier_shift(a, dx, dy, fa_plain)
        sb, si = inner(b).ravel(), inner(s).ravel()
        quality = float(np.corrcoef(si, sb)[0, 1]) if si.std() > 0 and sb.std() > 0 else 0.0
        if not refine:
            break
        e = sb - si
        gy, gx = np.gradient(s)
        g = np.stack([inner(gx).ravel(), inner(gy).ravel()], axis=1)
        ata = g.T @ g
        if abs(np.linalg.det(ata)) < 1e-9:
            break
        step = np.clip(-np.linalg.solve(ata, g.T @ e), -1.0, 1.0)
        dx, dy = dx + float(step[0]), dy + float(step[1])
        if abs(step[0]) < 0.02 and abs(step[1]) < 0.02:
            break
    return dx, dy, quality


def _centre_crop(a: np.ndarray, size: int) -> np.ndarray:
    h, w = a.shape[:2]
    s = min(size, h, w)
    y0, x0 = (h - s) // 2, (w - s) // 2
    return a[y0:y0 + s, x0:x0 + s]


def vibration_analysis(lumas, full_width: int = None, crop: int = VIBRATION_CROP) -> dict:
    """Movement between burst frames (pure; used by POST /api/quality/vibration)."""
    # divide out each frame's row profile: flicker bands (constant along a row) must not look
    # like vertical movement; the scene's 2-D texture carries the shift
    lumas = [np.asarray(f, dtype=np.float32) for f in lumas]
    lumas = [f / np.maximum(f.mean(axis=1, keepdims=True), 1.0) for f in lumas]
    if not lumas:
        raise ValueError("no frames")
    width = lumas[0].shape[1]
    ref = _centre_crop(lumas[0], crop)
    pos = [(0.0, 0.0)]
    skipped = 0
    for f in lumas[1:]:
        dx, dy, peak = phase_shift(ref, _centre_crop(f, crop))
        if peak < VIB_MIN_PEAK:
            skipped += 1
            continue
        pos.append((dx, dy))
    p = np.array(pos)
    if len(p) >= 2:
        diff = p[:, None, :] - p[None, :, :]
        smax = float(np.sqrt((diff ** 2).sum(axis=2)).max())
        srms = float(np.sqrt(((p - p.mean(axis=0)) ** 2).sum(axis=1).mean()))
    else:
        smax = srms = 0.0
    scale = (float(full_width) / width) if full_width else 1.0
    return {"shift_px_max": round(smax, 2), "shift_px_rms": round(srms, 2), "in_full_res_px": round(smax * scale, 1),
            "full_res_scale": round(scale, 3), "analysis_width": width, "frames": len(lumas),
            "frames_used": len(p), "positions": [[round(x, 2), round(y, 2)] for x, y in p.tolist()]}


def vibration_check(lumas, full_width: int = None) -> dict:
    v = vibration_analysis(lumas, full_width)
    px = v["in_full_res_px"]
    if v["frames_used"] < 2:
        return _result("warn", "Could not compare the frames (too dark or the view changed).",
                       "Turn the lights on and try again.", **v)
    if px < VIB_OK_PX:
        return _result("ok", "Picture is steady.", "Nothing to do.", **v)
    status = "warn" if px < VIB_BAD_PX else "bad"
    return _result(status, f"Picture moves {px:.0f} px between frames.",
                   "Tighten the mount or add a tether; switch fans to low during photos if possible.", **v)


# --------------------------------------------------------------------------- noise


def _flat_mask(m: np.ndarray, keep_pct: float = 50.0) -> np.ndarray:
    """Pixels in the flattest ``keep_pct`` % (local gradient), not clipped, not black."""
    gx = np.zeros_like(m)
    gy = np.zeros_like(m)
    gx[:, 1:-1] = np.abs(m[:, 2:] - m[:, :-2])
    gy[1:-1, :] = np.abs(m[2:, :] - m[:-2, :])
    g = _box3(gx + gy)
    ok = (m > 8) & (m < 245)
    if np.count_nonzero(ok) < 100:
        ok = np.ones_like(ok)
    thr = np.percentile(g[ok], keep_pct)
    return ok & (g <= thr)


def _robust_sigma(v: np.ndarray) -> float:
    """Standard deviation with outliers (moving leaves, edges) clipped at 4 sigma. Unlike a plain
    MAD it stays unbiased on integer-valued (uint8) differences when sigma is ~1-2."""
    v = np.asarray(v, dtype=np.float64).ravel()
    if v.size < 10:
        return 0.0
    v = v - np.median(v)
    s = max(1.4826 * float(np.median(np.abs(v))), 0.5)
    for _ in range(3):
        kept = v[np.abs(v) <= 4.0 * s + 0.5]
        if kept.size < 10:
            break
        s = float(kept.std())
    return s


def estimate_noise(a, b=None) -> float:
    """Sensor noise sigma (0-255 luma units) of a frame.

    With two consecutive frames of the same scene: robust (MAD) spread of their difference in
    flat regions / sqrt(2) - scene texture cancels exactly. With one frame: Immerkaer's Laplacian
    estimator on flat pixels (biased up by fine texture)."""
    fa = to_luma(a).astype(np.float64)
    if b is not None:
        fb = to_luma(b).astype(np.float64)
        flat = _flat_mask((fa + fb) / 2.0)
        d = fa - fb
        # brightness changes between the frames (auto exposure; rolling-shutter flicker bands,
        # which are constant along a row) are not noise: remove each row's median difference
        d = d - np.median(d, axis=1, keepdims=True)
        return _robust_sigma(d[flat]) / math.sqrt(2.0)
    k = (fa[:-2, :-2] - 2 * fa[:-2, 1:-1] + fa[:-2, 2:]
         - 2 * fa[1:-1, :-2] + 4 * fa[1:-1, 1:-1] - 2 * fa[1:-1, 2:]
         + fa[2:, :-2] - 2 * fa[2:, 1:-1] + fa[2:, 2:])
    flat = _flat_mask(fa)[1:-1, 1:-1]
    return _robust_sigma(k[flat]) / 6.0  # kernel L2 norm = 6


def recommend_frames(noise_sigma: float, target: float = NOISE_TARGET, choices=FRAME_CHOICES) -> int:
    """Fewest frames to average (1|2|4|8) so the residual grain sigma / sqrt(N) <= target."""
    for n in choices:
        if noise_sigma / math.sqrt(n) <= target:
            return n
    return choices[-1]


def noise_check(lumas, metadata: dict = None, current_frames: int = 1, mem_mb=None) -> dict:
    from .capture import effective_frames

    md = metadata or {}
    sigma = estimate_noise(lumas[0], lumas[1]) if len(lumas) >= 2 else estimate_noise(lumas[0])
    rec = recommend_frames(sigma)
    allowed, cap_warning = effective_frames(rec, mem_mb)
    gain = None
    try:
        gain = round(float(md.get("AnalogueGain") or 1.0) * float(md.get("DigitalGain") or 1.0), 3)
    except (TypeError, ValueError):
        pass
    out = {"noise_sigma": round(sigma, 2), "gain": gain, "exposure_us": md.get("ExposureTime"),
           "recommended_frames": rec, "current_frames": int(current_frames), "memory_ok": allowed >= rec,
           "memory_note": cap_warning, "residual_sigma": round(sigma / math.sqrt(rec), 2),
           "target_sigma": NOISE_TARGET, "method": "two-frame" if len(lumas) >= 2 else "single-frame"}
    if not out["memory_ok"]:
        out["recommended_frames"] = allowed
    rec = out["recommended_frames"]
    frames_txt = "1 frame" if rec == 1 else f"{rec} frames"
    if sigma > NOISE_BAD:
        return _result("bad", "Very grainy picture - the scene is too dark for clean photos.",
                       "Add light or raise the exposure; then set noise reduction to 8 frames.", **out)
    if rec == 1:
        grain = "Very little grain - no averaging needed."
    elif rec == 2:
        grain = "Low grain - averaging 2 frames is enough."
    else:
        grain = f"Some grain - averaging {rec} frames removes it."
    if current_frames >= rec:
        return _result("ok", grain, f"Keep noise reduction at {current_frames} frame"
                       f"{'' if current_frames == 1 else 's'}.", **out)
    status = "warn" if rec >= 4 else "ok"
    return _result(status, grain, f"Set noise reduction to {frames_txt}.", **out)


# --------------------------------------------------------------------------- HTTP


def make_blueprint(service):
    from flask import Blueprint, jsonify, request

    bp = Blueprint("image_checks", __name__)
    busy = threading.Lock()
    bp.busy_lock = busy  # tests

    def reply(payload, status=200):
        resp = jsonify(payload)
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def err(msg, status):
        return reply({"ok": False, "error": str(msg), "busy": status == 409}, status)

    def mains() -> int:
        body = request.get_json(silent=True) if request.method == "POST" else None
        v = (body or {}).get("mains_hz") if isinstance(body, dict) else None
        v = v if v is not None else request.args.get("mains_hz")
        try:
            v = int(v) if v is not None else mains_hz_default()
        except (TypeError, ValueError):
            v = mains_hz_default()
        return v if v in ALLOWED_MAINS_HZ else mains_hz_default()

    def grab(n, width=ANALYSIS_WIDTH, luma=True, every=1):
        cam = service.camera
        fn = getattr(cam, "burst", None)
        if callable(fn):
            return fn(n, width=width, luma=luma, every=every)
        out = []  # duck-typed fake cameras: repeated preview frames
        for _ in range(n):
            img, md = cam.preview_image(width)
            a = np.asarray(img.convert("RGB"))
            out.append((to_luma(a) if luma else a, md))
        return out

    def full_width() -> int:
        try:
            return int(service.cfg["camera"]["resolution"][0])
        except Exception:
            return 4608

    def run(fn):
        if not busy.acquire(blocking=False):
            return err("busy: another picture check is running", 409)
        t0 = time.monotonic()
        try:
            out = fn()
        except Exception as e:  # camera not configured / libcamera error / camera timeout
            log.warning("picture check failed: %s", e, exc_info=not isinstance(e, RuntimeError))
            from .camera import camera_http_error

            known = camera_http_error(e)
            if known is not None:
                return reply(dict(known[1], ok=False, error=known[0]), 503)
            return err(f"camera error: {e}", 503)
        finally:
            busy.release()
        out["ok"] = True
        out["elapsed_s"] = round(time.monotonic() - t0, 3)
        return reply(out)

    def log_check(name, res, keys):
        try:
            details = {"check": name, "status": res.get("status")}
            details.update({k: res.get(k) for k in keys})
            service.log_event("image_check", details)
        except Exception:
            log.exception("logging image_check failed")

    def averaging_frames():
        try:
            return int(service.cfg["camera"]["averaging"]["frames"])
        except Exception:
            return 1

    def mem_mb():
        try:
            from .capture import mem_total_mb

            return mem_total_mb()
        except Exception:
            return None

    @bp.get("/api/quality/glare")
    def api_glare():
        def do():
            rgb = grab(1, luma=False)[0][0]
            return darkness(rgb) or glare_check(rgb)
        return run(do)

    @bp.get("/api/quality/evenness")
    def api_evenness():
        try:
            grid = int(request.args.get("grid", 3))
        except ValueError:
            grid = 3

        def do():
            rgb = grab(1, luma=False)[0][0]
            return darkness(rgb) or evenness_check(rgb, grid)
        return run(do)

    @bp.get("/api/quality/noise")
    def api_noise():
        def do():
            frames = grab(2)
            return darkness(frames[0][0]) or noise_check([f for f, _ in frames], frames[0][1], averaging_frames(),
                                                          mem_mb())
        return run(do)

    @bp.get("/api/quality/quick")
    def api_quick():
        def do():
            frames = grab(2, luma=False)
            rgb0 = frames[0][0]
            dark = darkness(rgb0)
            if dark:  # every check would judge sensor noise: none of them runs
                return dict(dark, checks={k: dict(dark) for k in ("glare", "evenness", "noise")})
            lumas = [to_luma(f) for f, _ in frames]
            checks = {}
            for name, fn in (("glare", lambda: glare_check(rgb0)),
                             ("evenness", lambda: evenness_check(rgb0, 3)),
                             ("noise", lambda: noise_check(lumas, frames[0][1], averaging_frames(), mem_mb()))):
                try:
                    checks[name] = fn()
                except Exception as e:
                    log.exception("quick check %s failed", name)
                    checks[name] = _result("warn", "This check could not run.", "Try again.", error=str(e))
            order = {"ok": 0, "dark": 0, "warn": 1, "bad": 2}
            worst = max((c["status"] for c in checks.values()), key=lambda s: order.get(s, 1))
            return {"status": worst, "checks": checks}
        return run(do)

    @bp.post("/api/quality/flicker")
    def api_flicker():
        hz = mains()

        def do():
            frames = grab(FLICKER_FRAMES)
            dark = darkness(frames[0][0], mains_hz=hz, detected=False)
            if dark:  # row noise in a black frame looks like banding: no verdict
                log_check("flicker", dark, ("mean_luma", "p95_luma"))
                return dark
            ets = [f[1].get("ExposureTime") for f in frames if isinstance(f[1].get("ExposureTime"), (int, float))]
            gains = [f[1].get("AnalogueGain") for f in frames if isinstance(f[1].get("AnalogueGain"), (int, float))]
            et = float(np.median(ets)) if ets else None
            gain = round(float(np.median(gains)), 3) if gains else None
            res = flicker_analysis([f for f, _ in frames], et, gain, hz)
            ts = [f[1].get("SensorTimestamp") for f in frames if isinstance(f[1].get("SensorTimestamp"), (int, float))]
            res["burst_s"] = round((ts[-1] - ts[0]) / 1e9, 3) if len(ts) >= 2 else None
            log_check("flicker", res, ("detected", "banding_score", "frame_variation_pct", "exposure_us",
                                       "recommended_exposure_us", "mains_hz"))
            return res
        return run(do)

    @bp.post("/api/quality/vibration")
    def api_vibration():
        def do():
            frames = grab(VIBRATION_FRAMES, width=VIBRATION_WIDTH, every=VIBRATION_EVERY)
            dark = darkness(frames[0][0])
            if dark:
                log_check("vibration", dark, ("mean_luma", "p95_luma"))
                return dark
            res = vibration_check([f for f, _ in frames], full_width())
            ts = [f[1].get("SensorTimestamp") for f in frames if isinstance(f[1].get("SensorTimestamp"), (int, float))]
            res["burst_s"] = round((ts[-1] - ts[0]) / 1e9, 3) if len(ts) >= 2 else None
            log_check("vibration", res, ("shift_px_max", "shift_px_rms", "in_full_res_px"))
            return res
        return run(do)

    return bp


__all__ = ["glare_blobs", "zone_evenness", "row_banding_score", "frame_variation", "flicker_safe_exposure",
           "phase_shift", "estimate_noise", "recommend_frames", "glare_check", "evenness_check",
           "flicker_analysis", "vibration_analysis", "vibration_check", "noise_check", "make_blueprint",
           "MAINS_HZ", "to_luma"]
