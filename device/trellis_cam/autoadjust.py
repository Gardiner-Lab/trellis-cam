"""Automatic, research-safe camera-setting adjustment (white balance, exposure, focus).

Everything here is pure logic plus one small controller class (:class:`AutoAdjuster`); it never
talks to the camera itself. The capture service feeds it each frame (image + metadata + the
current camera config) and applies the *decisions* it returns through its normal, logged config
path, so every change ends up in events.csv and in the next photo's sidecar.

Design rules (comparability first):

* Settings never drift silently. A change is only made when the measurement is off by more than
  a deadband for several consecutive frames (hysteresis), is limited per step, is clamped to
  configured bounds, and is reported as an explicit ``{part, mode, old, new, reason}`` change.
* Changes happen *between* captures, never inside one, so all frames of an averaging burst use
  the same exposure / gains.
* Modes (config ``camera.auto_adjust``):

  white_balance  locked    - DEFAULT. Gains fixed once by the one-tap "Set colour & lock" setup
                             step (see one_tap_white_balance), then never touched
                 daily     - AWB measured once after lights-on each day, then locked
                             (recommended when the light changes: daylight, mixed light)
                 reference - ADVANCED, "for colour measurement under changing light": fixed
                             ColourGains steered so a permanent grey card / PTFE tab in a fixed
                             ROI stays neutral
                 auto      - libcamera AWB on every frame (hurts comparability; UI warns)
  exposure       locked (DEFAULT, set by the same one-tap step) | daily | bounded (stepwise
                 toward a target luma, exposure time first, then gain, with clipping limit and
                 min/max bounds)
  focus          daily (DEFAULT: AF cycle once after lights-on, then locked; ignored on sensors
                 without autofocus such as the HQ camera) | locked

RAW (DNG) is saved with every photo, so white balance can always be redone losslessly later;
the sidecar records the as-shot neutral to make that easy.

The patch measurement works on the processed (sRGB) frame: values are linearised with the sRGB
curve first. The colour matrix maps neutral to neutral, so "patch neutral after gains" is the
same condition before and after it; the remaining tone-curve mismatch only affects the step
size, which the closed loop absorbs.

Python 3.9 compatible.
"""

from __future__ import annotations

import copy
import math
import time
from datetime import datetime

WB_MODES = ("locked", "reference", "daily", "auto")
EXPOSURE_MODES = ("locked", "daily", "bounded")
FOCUS_MODES = ("locked", "daily")
EXPOSURE_METRICS = ("mean", "median", "p95", "p99")
CALIBRATE_PARTS = ("exposure", "white_balance", "focus")

# Defaults for camera.auto_adjust: simplest first. WB and exposure are locked (set once by the
# one-tap setup step); focus re-runs AF once a day after lights-on (CM3; no-op without AF).
DEFAULTS = {
    "white_balance": "locked",
    "exposure": "locked",
    "focus": "daily",
    # Grey/white reference patch: [x0, y0, x1, y1] as fractions (0-1) of the frame, as seen in
    # the live view / saved photos (after hflip/vflip). null = no patch.
    "reference_roi": None,
    "daily": {
        "settle_minutes": 5.0,  # lights must have been on this long before the daily run
        "min_dark_minutes": 60.0,  # darkness shorter than this (a blip) does not end the light period
        "min_gap_hours": 12.0,  # never two daily runs closer than this (except 'Recalibrate now')
    },
    "wb_reference": {
        "deadband_pct": 2.0,  # start correcting when the patch is off neutral by more than this
        "persist_frames": 3,  # ... for this many consecutive frames
        "max_step_pct": 10.0,  # largest gain change per adjustment
        # fraction of the measured correction applied per step (< 1: no overshoot when the ISP's
        # tone curve is steeper than sRGB); halved automatically if a correction reverses
        "damping": 0.7,
        "min_gain": 0.5,
        "max_gain": 8.0,
    },
    "bounded_exposure": {
        "metric": "mean",  # mean | median | p95 | p99 of frame luma (0-255)
        "target": 110.0,
        "deadband_ev": 0.15,  # +-0.15 EV (~11%) counts as on target
        "persist_frames": 2,
        "max_step_ev": 0.5,  # largest change per adjustment
        "min_exposure_us": 100,
        "max_exposure_us": 100000,
        "max_gain": 8.0,
        "max_clipped_high_pct": 1.0,  # never brighten above this; darken when exceeded
        # Exposure times >= this are rounded down to multiples of it (light flicker: 10000 for
        # 50 Hz mains, 8333 for 60 Hz); the rest is made up with gain. 0 = off.
        "flicker_period_us": 0,
    },
    "focus_drift": {
        "drop_pct": 30.0,  # warn when sharpness falls this far below the reference
        "persist_frames": 3,
    },
}

# Extra captures.csv columns (appended at the END of CSV_FIELDS by the service).
CSV_FIELDS = [
    "wb_mode",
    "exposure_mode",
    "focus_mode",
    "patch_r",
    "patch_g",
    "patch_b",
    "patch_error_pct",
    "asshot_neutral_r",
    "asshot_neutral_b",
    "sharpness_drop_pct",
    "wb_referenced",
    "auto_adjust_changes",
]

PATCH_MIN_PIXELS = 16
PATCH_MIN_LEVEL = 20.0  # sRGB 0-255: darker patches are too noisy to judge colour
PATCH_MAX_LEVEL = 245.0
PATCH_MAX_CLIPPED_PCT = 1.0
PATCH_INSET = 0.1  # ignore this fraction of the ROI at each edge (bad drawing, card edges)
CLIP_LEVEL = 250


# ---------------------------------------------------------------------------
# validation (self-contained: capture.py imports this module, not the other way round)


def _num(path, value, *, integer=False, minimum=None, maximum=None):
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{path} must be a number, got {value!r}")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError(f"{path} must be a number, got {value!r}") from None
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{path} must be a number, got {value!r}")
    if integer:
        if float(value) != int(value):
            raise ValueError(f"{path} must be a whole number, got {value!r}")
        value = int(value)
    if minimum is not None and value < minimum:
        raise ValueError(f"{path} must be >= {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{path} must be <= {maximum}, got {value}")
    return value


def _choice(path, value, allowed):
    if value not in allowed:
        raise ValueError(f"{path} must be one of {', '.join(allowed)}; got {value!r}")
    return value


def _section(path, value):
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be a mapping")
    return value


def validate_roi(roi, path="camera.auto_adjust.reference_roi"):
    """Normalise a patch ROI to [x0, y0, x1, y1] fractions (or None). Accepts the corners in
    any order; rejects boxes smaller than 0.5% of the frame width/height."""
    if roi in (None, "", [], ()):
        return None
    if not isinstance(roi, (list, tuple)) or len(roi) != 4:
        raise ValueError(f"{path} must be null or [x0, y0, x1, y1] fractions of the frame (0-1)")
    v = [float(_num(f"{path}[{i}]", x, minimum=0.0, maximum=1.0)) for i, x in enumerate(roi)]
    x0, x1 = sorted((v[0], v[2]))
    y0, y1 = sorted((v[1], v[3]))
    if x1 - x0 < 0.005 or y1 - y0 < 0.005:
        raise ValueError(f"{path} is too small: draw a box of at least 0.5% of the frame each way")
    return [round(x0, 5), round(y0, 5), round(x1, 5), round(y1, 5)]


def validate(aa) -> dict:
    """Validate/normalise a full ``camera.auto_adjust`` section (merged over DEFAULTS by the
    caller or here). Returns a new dict; raises ValueError with the offending key path."""
    p = "camera.auto_adjust"
    if aa is None:
        aa = {}
    _section(p, aa)
    unknown = set(aa) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"unknown setting '{p}.{sorted(unknown)[0]}'")
    c = copy.deepcopy(DEFAULTS)
    for key, value in aa.items():
        if isinstance(DEFAULTS[key], dict):
            _section(f"{p}.{key}", value)
            bad = set(value) - set(DEFAULTS[key])
            if bad:
                raise ValueError(f"unknown setting '{p}.{key}.{sorted(bad)[0]}'")
            c[key].update(copy.deepcopy(value))
        else:
            c[key] = copy.deepcopy(value)

    c["white_balance"] = _choice(f"{p}.white_balance", c["white_balance"], WB_MODES)
    c["exposure"] = _choice(f"{p}.exposure", c["exposure"], EXPOSURE_MODES)
    c["focus"] = _choice(f"{p}.focus", c["focus"], FOCUS_MODES)
    c["reference_roi"] = validate_roi(c["reference_roi"], f"{p}.reference_roi")

    d = c["daily"]
    d["settle_minutes"] = float(_num(f"{p}.daily.settle_minutes", d["settle_minutes"], minimum=0, maximum=240))
    d["min_dark_minutes"] = float(_num(f"{p}.daily.min_dark_minutes", d["min_dark_minutes"], minimum=0,
                                       maximum=720))
    d["min_gap_hours"] = float(_num(f"{p}.daily.min_gap_hours", d["min_gap_hours"], minimum=1, maximum=24))

    w = c["wb_reference"]
    q = f"{p}.wb_reference"
    w["deadband_pct"] = float(_num(f"{q}.deadband_pct", w["deadband_pct"], minimum=0.2, maximum=50))
    w["persist_frames"] = _num(f"{q}.persist_frames", w["persist_frames"], integer=True, minimum=1, maximum=100)
    w["max_step_pct"] = float(_num(f"{q}.max_step_pct", w["max_step_pct"], minimum=0.5, maximum=100))
    w["damping"] = float(_num(f"{q}.damping", w["damping"], minimum=0.1, maximum=1.0))
    w["min_gain"] = float(_num(f"{q}.min_gain", w["min_gain"], minimum=0.1, maximum=32))
    w["max_gain"] = float(_num(f"{q}.max_gain", w["max_gain"], minimum=0.1, maximum=32))
    if w["min_gain"] >= w["max_gain"]:
        raise ValueError(f"{q}.min_gain must be below max_gain")

    e = c["bounded_exposure"]
    q = f"{p}.bounded_exposure"
    e["metric"] = _choice(f"{q}.metric", e["metric"], EXPOSURE_METRICS)
    e["target"] = float(_num(f"{q}.target", e["target"], minimum=5, maximum=250))
    e["deadband_ev"] = float(_num(f"{q}.deadband_ev", e["deadband_ev"], minimum=0.02, maximum=2))
    e["persist_frames"] = _num(f"{q}.persist_frames", e["persist_frames"], integer=True, minimum=1, maximum=100)
    e["max_step_ev"] = float(_num(f"{q}.max_step_ev", e["max_step_ev"], minimum=0.05, maximum=3))
    e["min_exposure_us"] = _num(f"{q}.min_exposure_us", e["min_exposure_us"], integer=True, minimum=1,
                                maximum=120_000_000)
    e["max_exposure_us"] = _num(f"{q}.max_exposure_us", e["max_exposure_us"], integer=True, minimum=1,
                                maximum=120_000_000)
    if e["min_exposure_us"] >= e["max_exposure_us"]:
        raise ValueError(f"{q}.min_exposure_us must be below max_exposure_us")
    e["max_gain"] = float(_num(f"{q}.max_gain", e["max_gain"], minimum=1.0, maximum=64))
    e["max_clipped_high_pct"] = float(_num(f"{q}.max_clipped_high_pct", e["max_clipped_high_pct"],
                                           minimum=0, maximum=100))
    e["flicker_period_us"] = _num(f"{q}.flicker_period_us", e["flicker_period_us"], integer=True, minimum=0,
                                  maximum=1_000_000)

    f = c["focus_drift"]
    q = f"{p}.focus_drift"
    f["drop_pct"] = float(_num(f"{q}.drop_pct", f["drop_pct"], minimum=1, maximum=99))
    f["persist_frames"] = _num(f"{q}.persist_frames", f["persist_frames"], integer=True, minimum=1, maximum=100)
    return c


RAW_NOTE = ("RAW (DNG) is saved with every photo, so white balance can always be corrected "
            "later without loss.")

# Plain-language UI text for the mode selects (Settings tab); order = order shown.
MODE_HINTS = {
    "white_balance": {
        "locked": "Recommended. Colour is set once with 'Set colour & lock' and then stays fixed, "
                  "so every photo is comparable. Tip: hold any grey or white card under the camera "
                  "during that step, then remove it.",
        "daily": "Recommended when the light changes (daylight, mixed light). Colour is re-measured "
                 "once a day after the lights come on, then fixed for the day. Needs nothing in the frame.",
        "reference": "Advanced - for colour measurement under changing light. Needs a grey card or "
                     "white PTFE tab that stays in view; colour is kept neutral on it.",
        "auto": "Not for research: the camera re-guesses the colour on every photo, so colour is not "
                "comparable between photos.",
    },
    "exposure": {
        "locked": "Recommended. Brightness is set once with 'Set colour & lock' and then stays fixed.",
        "daily": "Brightness is re-measured once a day after the lights come on, then fixed for the day.",
        "bounded": "Brightness is nudged toward a target, in small logged steps, within limits. Use "
                   "for daylight; normalise brightness with ExposureTime x AnalogueGain afterwards.",
    },
    "focus": {
        "daily": "Recommended (Camera Module 3). Autofocus once a day after the lights come on, then "
                 "fixed. Hidden on cameras without autofocus.",
        "locked": "Focus stays where it was set.",
    },
    "raw_note": RAW_NOTE,
}


def recommended_modes(af_capable: bool, changing_light: bool = False) -> dict:
    """Simplest-first recommendation: WB and exposure locked by the one-tap setup step (daily
    when the light changes - daylight / mixed light); focus daily on autofocus sensors.
    'reference' (permanent grey card) is an advanced choice, never recommended by default."""
    return {
        "white_balance": "daily" if changing_light else "locked",
        "exposure": "daily" if changing_light else "locked",
        "focus": "daily" if af_capable else "locked",
    }


def mode_warnings(aa: dict, af_capable: bool = True) -> list:
    """Plain-language warnings for the UI / status."""
    out = []
    if aa.get("white_balance") == "auto":
        out.append("White balance is on AUTO: the camera re-guesses the light colour every frame, so "
                   "colour is not comparable between photos (greening/yellowing can be 'corrected' "
                   "away). Prefer 'reference' or 'daily' for research.")
    if aa.get("white_balance") == "reference" and not aa.get("reference_roi"):
        out.append("White balance is set to 'reference' but no reference patch is set: draw a box "
                   "around the grey card / white tile (Set reference patch). Gains stay as they are "
                   "until then.")
    if aa.get("focus") == "daily" and not af_capable:
        out.append("This camera has no autofocus: daily focus is ignored (focus stays locked).")
    if aa.get("white_balance") in ("auto", "daily", "reference"):
        out.append(RAW_NOTE)
    if aa.get("exposure") == "bounded":
        out.append("Exposure is 'bounded': brightness is kept near the target, so raw pixel "
                   "brightness is not comparable between photos - normalise with ExposureTime x "
                   "AnalogueGain from the sidecars.")
    return out


# ---------------------------------------------------------------------------
# image measurements


def srgb_to_linear(v: float) -> float:
    """sRGB value 0-255 -> linear 0-1."""
    c = max(0.0, min(1.0, float(v) / 255.0))
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(v: float) -> float:
    """Linear 0-1 -> sRGB 0-255."""
    c = max(0.0, min(1.0, float(v)))
    s = c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return s * 255.0


def _rgb_array(image):
    import numpy as np

    img = image if getattr(image, "mode", "RGB") == "RGB" else image.convert("RGB")
    return np.asarray(img)


def roi_pixels(roi, width: int, height: int, inset: float = PATCH_INSET) -> tuple:
    """Pixel box (x0, y0, x1, y1) for a fractional ROI, shrunk by ``inset`` at each edge."""
    x0, y0, x1, y1 = roi
    dx, dy = (x1 - x0) * inset, (y1 - y0) * inset
    px0 = int(math.floor((x0 + dx) * width))
    py0 = int(math.floor((y0 + dy) * height))
    px1 = int(math.ceil((x1 - dx) * width))
    py1 = int(math.ceil((y1 - dy) * height))
    px0, py0 = max(0, min(px0, width - 1)), max(0, min(py0, height - 1))
    px1, py1 = max(px0 + 1, min(px1, width)), max(py0 + 1, min(py1, height))
    return px0, py0, px1, py1


def patch_stats(image, roi) -> dict:
    """Measure the reference patch. Returns mean sRGB (0-255), linear means, neutrality error,
    and ``valid`` / ``reason`` (too dark, clipped, too few pixels)."""
    import numpy as np

    a = _rgb_array(image)
    h, w = a.shape[0], a.shape[1]
    x0, y0, x1, y1 = roi_pixels(roi, w, h)
    block = a[y0:y1, x0:x1].reshape(-1, 3)
    n = int(block.shape[0])
    out = {"roi": list(roi), "pixels": n}
    if n == 0:
        return dict(out, valid=False, reason="empty patch")
    clipped = float(np.count_nonzero(block.max(axis=1) >= CLIP_LEVEL)) * 100.0 / n
    mean = block.astype(np.float64).mean(axis=0)
    # linearise per pixel (a mean of sRGB values is not the sRGB of the mean)
    lut = np.array([srgb_to_linear(i) for i in range(256)])
    lin = lut[block].mean(axis=0)
    out.update({
        "mean_rgb": [round(float(x), 2) for x in mean],
        "linear_rgb": [round(float(x), 6) for x in lin],
        "clipped_pct": round(clipped, 3),
    })
    out.update(neutral_error(lin))
    reason = None
    if n < PATCH_MIN_PIXELS:
        reason = f"patch too small ({n} px)"
    elif clipped > PATCH_MAX_CLIPPED_PCT:
        reason = f"patch clipped ({clipped:.1f}% of pixels) - lower the exposure or use a grey card"
    elif float(mean.min()) < PATCH_MIN_LEVEL:
        reason = f"patch too dark (lowest channel {float(mean.min()):.0f}/255)"
    elif float(mean.max()) > PATCH_MAX_LEVEL:
        reason = f"patch too bright (highest channel {float(mean.max()):.0f}/255)"
    out["valid"] = reason is None
    out["reason"] = reason
    return out


def neutral_error(lin_rgb) -> dict:
    """R/G and B/G of a linear patch mean and the error vs neutral in percent (largest of the
    two deviations from 1)."""
    r, g, b = (float(x) for x in lin_rgb)
    if g <= 0 or r <= 0 or b <= 0:
        return {"r_over_g": None, "b_over_g": None, "error_pct": None}
    rg, bg = r / g, b / g
    err = max(abs(rg - 1.0), abs(bg - 1.0)) * 100.0
    return {"r_over_g": round(rg, 4), "b_over_g": round(bg, 4), "error_pct": round(err, 2)}


# -- reference-patch adapter -----------------------------------------------------
# The grey-card target module (refpatch.py: ArUco auto-detection, robust inner-region stats,
# glare/occlusion quality flag) is used when it is installed; patch_stats() above is the
# minimal built-in fallback (user-drawn ROI, plain mean). Field names of refpatch's results are
# read tolerantly (attribute or dict key) so the two modules can evolve independently.

_GOOD_QUALITY = ("ok", "good", "pass", "valid", "true")


def _refpatch_module():
    try:
        from . import refpatch  # type: ignore
    except Exception:  # not installed / import error: use the built-in fallback
        return None
    if not hasattr(refpatch, "measure_patch"):
        return None
    return refpatch


def _field(obj, *names):
    for n in names:
        if isinstance(obj, dict) and n in obj:
            return obj[n]
        if hasattr(obj, n):
            return getattr(obj, n)
    return None


def _roi_fractions(roi, width: int, height: int):
    """refpatch ROI (fractions or pixels, [x0, y0, x1, y1]) -> fractions; None if unusable."""
    if roi is None:
        return None
    try:
        v = [float(x) for x in roi]
    except (TypeError, ValueError):
        return None
    if len(v) != 4:
        return None
    if max(v) > 1.0:
        v = [v[0] / width, v[1] / height, v[2] / width, v[3] / height]
    try:
        return validate_roi(v)
    except ValueError:
        return None


def _quality_ok(q) -> tuple:
    """(ok, text) from a refpatch quality flag (bool, string, or object with ok/flags)."""
    if q is None:
        return True, None
    if isinstance(q, bool):
        return q, None if q else "bad"
    if isinstance(q, str):
        return q.strip().lower() in _GOOD_QUALITY, q
    ok = _field(q, "ok", "good", "valid")
    text = _field(q, "reason", "flags", "label")
    return (bool(ok) if ok is not None else True), (str(text) if text else None)


def _from_refpatch(stats, roi, source: str) -> dict:
    mean = _field(stats, "mean_rgb", "mean", "rgb_mean", "rgb")
    if mean is None:
        raise ValueError("refpatch result has no mean RGB")
    mean = [float(x) for x in mean][:3]
    lin = _field(stats, "linear_rgb", "mean_linear", "linear_mean")
    lin = [float(x) for x in lin][:3] if lin is not None else [srgb_to_linear(x) for x in mean]
    out = {"roi": roi, "source": source, "mean_rgb": [round(x, 2) for x in mean],
           "linear_rgb": [round(x, 6) for x in lin]}
    n = _field(stats, "pixels", "n", "count", "n_pixels")
    if isinstance(n, (int, float)):
        out["pixels"] = int(n)
    clipped = _field(stats, "clipped_pct", "clipped_high_pct", "clipped")
    if isinstance(clipped, (int, float)) and not isinstance(clipped, bool):
        out["clipped_pct"] = round(float(clipped), 3)
    out.update(neutral_error(lin))
    for k in ("headroom_ev", "white", "flags", "glare_pct", "occluded_pct", "clipped_channels"):
        v = _field(stats, k)  # refpatch extras (white references need ~1 EV headroom)
        if v is not None and v != []:
            out[k] = round(v, 3) if isinstance(v, float) else v
    usable = _field(stats, "usable")
    ok, text = _quality_ok(_field(stats, "quality", "quality_flag", "flag", "ok"))
    if isinstance(usable, bool):  # refpatch: usable covers good and marginal readings
        ok = usable
    out["quality"] = text if text is not None else ("ok" if ok else "bad")
    rp_reason = _field(stats, "reason")
    reason = None
    if not ok:
        reason = (f"patch quality flagged ({text or 'bad'}"
                  f"{': ' + str(rp_reason) if rp_reason else ''}) - reading skipped")
    elif out["error_pct"] is None:
        reason = "patch has a zero channel"
    elif min(mean) < PATCH_MIN_LEVEL:
        reason = f"patch too dark (lowest channel {min(mean):.0f}/255)"
    elif max(mean) > PATCH_MAX_LEVEL:
        reason = f"patch too bright (highest channel {max(mean):.0f}/255)"
    out["valid"] = reason is None
    out["reason"] = reason
    return out


def _find(rp, arr, roi, mode):
    """refpatch.find_reference with a mode, tolerating implementations without ``mode``."""
    try:
        return rp.find_reference(arr, hint_roi=roi, mode=mode)
    except TypeError:
        return rp.find_reference(arr, hint_roi=roi)


def _refpatch_result(rp, arr, found, fallback_roi):
    """(stats, roi fractions, source) from a find_reference result; re-measures fallback_roi when
    nothing was found. (None, None, None) when there is nothing to measure."""
    h, w = arr.shape[:2]
    if found is not None and _field(found, "found") is not False:
        froi = _roi_fractions(_field(found, "roi", "box", "bbox"), w, h)
        if froi is not None:
            method = _field(found, "method", "source")
            stats = _field(found, "stats")
            if stats is None:
                stats = rp.measure_patch(arr, froi)
            return stats, froi, f"refpatch_{method}" if method else "refpatch_detected"
    if fallback_roi is None:
        return None, None, None
    return rp.measure_patch(arr, fallback_roi), fallback_roi, "refpatch_roi"


def measure_reference(image, roi, refpatch=None) -> dict | None:
    """Measure the grey reference patch: via refpatch (auto-detected card, else the drawn ROI)
    when available, otherwise the built-in ROI mean. None when there is neither a drawn ROI nor
    an auto-detected card. ``refpatch``: None = use refpatch.py if installed, False = built-in
    only, or a module-like object (tests)."""
    import numpy as np

    rp = _refpatch_module() if refpatch is None else (refpatch or None)
    if rp is not None and image is not None:
        try:
            img = image if getattr(image, "mode", "RGB") == "RGB" else image.convert("RGB")
            arr = np.asarray(img)
            # per frame: markers, then the drawn ROI - never refpatch's "centre" search, which
            # would happily measure the plants when no card is in view
            found = _find(rp, arr, roi, "auto" if roi is not None else "markers") \
                if hasattr(rp, "find_reference") else None
            stats, use_roi, source = _refpatch_result(rp, arr, found, roi)
            if stats is None:
                return None
            return _from_refpatch(stats, use_roi, source)
        except Exception as e:  # never lose a frame over the measurement: fall back
            if roi is None:
                return None
            fb = patch_stats(image, roi)
            fb["source"] = "builtin_roi"
            fb["refpatch_error"] = str(e)[:200]
            return fb
    if roi is None or image is None:
        return None
    st = patch_stats(image, roi)
    st["source"] = "builtin_roi"
    return st


def ideal_gains(current_gains, lin_rgb) -> list:
    """Colour gains [red, blue] that would make the patch neutral (G gain is fixed at 1)."""
    r, g, b = (float(x) for x in lin_rgb)
    return [float(current_gains[0]) * g / r, float(current_gains[1]) * g / b]


def as_shot_neutral(gains) -> list:
    """DNG AsShotNeutral [R, G, B] (camera-native neutral) for white-balance gains [red, blue].
    With the patch-derived ideal gains this is the neutral a RAW processor should use."""
    return [round(1.0 / float(gains[0]), 6), 1.0, round(1.0 / float(gains[1]), 6)]


def luma_stats(image) -> dict:
    """Luma (0-255) mean / median / p95 / p99 and % of pixels clipped high on a subsample."""
    import numpy as np

    a = _rgb_array(image)
    step = max(1, a.shape[1] // 320)
    a = a[::step, ::step]
    luma = a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
    n = max(1, luma.size)
    p50, p95, p99 = np.percentile(luma, [50, 95, 99])
    return {
        "mean": round(float(luma.mean()), 2),
        "median": round(float(p50), 2),
        "p95": round(float(p95), 2),
        "p99": round(float(p99), 2),
        "clipped_high_pct": round(float(np.count_nonzero(a.max(axis=2) >= CLIP_LEVEL)) * 100.0 / n, 3),
    }


def sharpness(image) -> float:
    """Image-based focus metric (mean squared gradient of luma on a <= 640 px subsample), for
    sensors/frames without the ISP's FocusFoM."""
    import numpy as np

    a = _rgb_array(image).astype(np.float32)
    step = max(1, a.shape[1] // 640)
    a = a[::step, ::step]
    luma = a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
    gx = np.diff(luma, axis=1)
    gy = np.diff(luma, axis=0)
    return round(float((gx ** 2).mean() + (gy ** 2).mean()), 3)


# ---------------------------------------------------------------------------
# one-tap "Set colour & lock"

CARD_CENTRE = [0.3, 0.3, 0.7, 0.7]  # where a hand-held card is looked for without refpatch
CARD_MIN_LEVEL = 70.0  # a white/grey card under the lights is bright...
CARD_MAX_SPREAD = 0.12  # ...uniform (pixel std / mean)...
CARD_MAX_ERROR_PCT = 30.0  # ...and roughly neutral already under AWB (plants/soil are not)


def detect_card(image, refpatch=None) -> dict | None:
    """Look for a grey/white card held in the frame during the one-tap setup step.

    Uses refpatch.find_reference when installed (holder markers, else a card near the centre;
    ``refpatch`` as in measure_reference); otherwise the built-in
    check: the centre of the frame must be a bright, uniform, nearly neutral area. Returns the
    patch measurement (with ``roi`` and ``source``) or None when no usable card is seen."""
    import numpy as np

    rp = _refpatch_module() if refpatch is None else (refpatch or None)
    if rp is not None and hasattr(rp, "find_reference"):
        try:
            img = image if getattr(image, "mode", "RGB") == "RGB" else image.convert("RGB")
            arr = np.asarray(img)
            found = _find(rp, arr, None, "auto")  # markers, then a card near the centre
            stats, roi, source = _refpatch_result(rp, arr, found, None)
            if stats is not None:
                st = _from_refpatch(stats, roi, source)
                if st.get("valid"):
                    return st
                if _field(found, "method") == "markers":
                    return None  # the holder's card is in view but unusable (glare...): no guessing
        except Exception:
            pass
        # nothing usable from refpatch: fall through to the (strict) built-in centre check
    st = patch_stats(image, CARD_CENTRE)
    if not st.get("valid") or st.get("error_pct") is None:
        return None
    a = _rgb_array(image)
    x0, y0, x1, y1 = roi_pixels(CARD_CENTRE, a.shape[1], a.shape[0])
    block = a[y0:y1, x0:x1].reshape(-1, 3).astype(np.float64)
    spread = float(block.std(axis=0).mean()) / max(1.0, float(block.mean()))
    if min(st["mean_rgb"]) < CARD_MIN_LEVEL or spread > CARD_MAX_SPREAD or st["error_pct"] > CARD_MAX_ERROR_PCT:
        return None
    st["source"] = "builtin_centre"
    st["spread"] = round(spread, 4)
    return st


def one_tap_white_balance(awb_gains, image, refpatch=None, min_gain: float = 0.5,
                          max_gain: float = 8.0) -> dict:
    """Decide the gains to lock in the one-tap "Set colour & lock" step.

    ``awb_gains``: ColourGains [red, blue] after AWB settled; ``image``: a frame taken with those
    gains. If a grey/white card is detected in the frame the gains are corrected so the card is
    neutral ("card-referenced"); otherwise the AWB gains are locked as they are
    ("awb-referenced"). Returns {"colour_gains", "referenced": "card"|"awb", "awb_gains",
    "card": measurement or None, "as_shot_neutral", "note"} for the events row / sidecars."""
    awb = [round(float(awb_gains[0]), 4), round(float(awb_gains[1]), 4)]
    card = detect_card(image, refpatch=refpatch) if image is not None else None
    if card is not None:
        ideal = ideal_gains(awb, card["linear_rgb"])
        gains = [round(min(max(g, min_gain), max_gain), 4) for g in ideal]
        note = (f"card-referenced: grey/white card found ({card['source']}), it was "
                f"{card['error_pct']:.1f}% off neutral under AWB")
        ref = "card"
    else:
        gains = awb
        note = "awb-referenced: no card in view, camera AWB gains locked"
        ref = "awb"
    return {"colour_gains": gains, "referenced": ref, "awb_gains": awb, "card": card,
            "as_shot_neutral": as_shot_neutral(gains), "note": note}


# ---------------------------------------------------------------------------
# controllers


class WhiteBalanceController:
    """Steers fixed ColourGains so the reference patch is neutral.

    Hysteresis: a correction starts only after the error exceeded ``deadband_pct`` for
    ``persist_frames`` consecutive valid frames; once correcting it continues every frame until
    the error is below half the deadband. Each step applies ``damping`` of the measured
    correction (in log space), is limited to ``max_step_pct``, and the gains are clamped to
    [min_gain, max_gain]. If a channel's correction reverses direction (overshoot: the real
    tone curve is steeper than modelled) its damping is halved for the rest of the run."""

    def __init__(self, params: dict):
        self.p = dict(params)
        self.reset()

    def reset(self):
        self.count = 0
        self.active = False
        self.damp = [self.p.get("damping", 0.7)] * 2
        self.last_dir = [0, 0]

    def update(self, gains, patch: dict) -> dict:
        """-> {"action": "hold"|"adjust", "gains": new gains or None, "reason", "ideal_gains"}."""
        if not patch or not patch.get("valid"):
            self.count = 0  # an unusable frame breaks the run of consecutive frames
            return {"action": "hold", "gains": None,
                    "reason": (patch or {}).get("reason") or "no patch measurement"}
        gains = [float(gains[0]), float(gains[1])]
        ideal = ideal_gains(gains, patch["linear_rgb"])
        err = float(patch["error_pct"])
        dead = self.p["deadband_pct"]
        if self.active and err < dead / 2.0:
            self.reset()
        if not self.active:
            if err <= dead:
                self.count = 0
                return {"action": "hold", "gains": None, "ideal_gains": ideal,
                        "reason": f"patch within {dead:g}% of neutral ({err:.2f}%)"}
            self.count += 1
            if self.count < self.p["persist_frames"]:
                return {"action": "hold", "gains": None, "ideal_gains": ideal,
                        "reason": f"patch off neutral by {err:.2f}% ({self.count}/{self.p['persist_frames']} frames)"}
            self.active = True
        step = self.p["max_step_pct"] / 100.0
        new, notes = [], []
        for i, (cur, full, name) in enumerate(((gains[0], ideal[0], "red"), (gains[1], ideal[1], "blue"))):
            d = 1 if full > cur * 1.0005 else (-1 if full < cur * 0.9995 else 0)
            if d and self.last_dir[i] and d != self.last_dir[i]:
                self.damp[i] = max(0.1, self.damp[i] / 2.0)
                notes.append(f"{name} reversed, damping {self.damp[i]:.2f}")
            if d:
                self.last_dir[i] = d
            want = cur * (full / cur) ** self.damp[i]
            v = min(max(want, cur * (1 - step)), cur * (1 + step))
            if v != want:
                notes.append(f"{name} step limited")
            lo, hi = self.p["min_gain"], self.p["max_gain"]
            if v < lo or v > hi:
                v = min(max(v, lo), hi)
                notes.append(f"{name} clamped to [{lo:g}, {hi:g}]")
            new.append(round(v, 4))
        if [round(g, 4) for g in gains] == new:
            self.reset()
            return {"action": "hold", "gains": None, "ideal_gains": ideal,
                    "reason": f"patch off neutral by {err:.2f}% but gains are at their limits"}
        reason = f"reference patch off neutral by {err:.2f}% (R/G {patch['r_over_g']}, B/G {patch['b_over_g']})"
        if notes:
            reason += "; " + ", ".join(notes)
        return {"action": "adjust", "gains": new, "ideal_gains": ideal, "reason": reason}


def _quantize_exposure(et: float, period: int) -> float:
    if period and et >= period:
        return float(math.floor(et / period) * period)
    return et


def allocate_exposure(total: float, p: dict) -> tuple:
    """Split a total exposure (exposure_us x gain) into (exposure_time_us, analogue_gain):
    exposure time first (gain stays 1.0 as long as possible), then gain, within bounds.
    Decreasing therefore lowers the gain before shortening the exposure."""
    et = min(max(total, p["min_exposure_us"]), p["max_exposure_us"])
    et = _quantize_exposure(et, p.get("flicker_period_us") or 0)
    et = max(et, p["min_exposure_us"])
    gain = min(max(total / et, 1.0), p["max_gain"])
    return int(round(et)), round(gain, 4)


class ExposureController:
    """Bounded exposure: steps exposure x gain toward a target luma statistic.

    The step is computed in linear light (sRGB-decoded), limited to ``max_step_ev`` per
    adjustment, with the same start/stop hysteresis as the WB controller (deadband in EV). It
    never brightens while highlights clip above ``max_clipped_high_pct`` and darkens when they do."""

    def __init__(self, params: dict):
        self.p = dict(params)
        self.reset()

    def reset(self):
        self.count = 0
        self.active = False
        self.step_scale = 1.0  # halved when a step reverses direction (overshoot)
        self.last_dir = 0

    def desired_ev(self, stats: dict) -> tuple:
        """(EV change wanted, reason). Positive = brighter."""
        p = self.p
        value = float(stats[p["metric"]])
        clipped = float(stats.get("clipped_high_pct") or 0.0)
        lin_v = max(srgb_to_linear(value), 1e-4)
        ev = math.log2(srgb_to_linear(p["target"]) / lin_v)
        reason = f"{p['metric']} luma {value:.1f} vs target {p['target']:g}"
        if clipped > p["max_clipped_high_pct"]:
            ev = min(ev, -max(self.p["deadband_ev"] * 1.5, 0.25))
            reason = f"highlights clipped ({clipped:.2f}% > {p['max_clipped_high_pct']:g}%)"
        elif ev > 0 and clipped > p["max_clipped_high_pct"] / 2.0:
            ev = 0.0  # would push highlights over the limit
            reason += "; not brightening (highlights near the clipping limit)"
        return ev, reason

    def update(self, exposure_us, gain, stats: dict) -> dict:
        """-> {"action", "exposure_time_us", "analogue_gain", "reason", "ev"}."""
        p = self.p
        ev, reason = self.desired_ev(stats)
        dead = p["deadband_ev"]
        if self.active and abs(ev) < dead / 2.0:
            self.reset()
        if not self.active:
            if abs(ev) <= dead:
                self.count = 0
                return {"action": "hold", "ev": round(ev, 3), "reason": reason + " (on target)"}
            self.count += 1
            if self.count < p["persist_frames"]:
                return {"action": "hold", "ev": round(ev, 3),
                        "reason": f"{reason} ({self.count}/{p['persist_frames']} frames)"}
            self.active = True
        d = 1 if ev > 0 else -1
        if self.last_dir and d != self.last_dir:
            self.step_scale = max(0.125, self.step_scale / 2.0)
            reason += f"; reversed, step x{self.step_scale:g}"
        self.last_dir = d
        lim = p["max_step_ev"] * self.step_scale
        step = max(-lim, min(lim, ev * self.step_scale))
        total = float(exposure_us) * float(gain) * (2.0 ** step)
        et, ag = allocate_exposure(total, p)
        if et == int(round(float(exposure_us))) and ag == round(float(gain), 4):
            self.reset()
            return {"action": "hold", "ev": round(ev, 3), "reason": reason + " (at exposure/gain bounds)"}
        if abs(step) < abs(ev):
            reason += f"; step limited to {step:+.2f} EV"
        return {"action": "adjust", "exposure_time_us": et, "analogue_gain": ag, "ev": round(ev, 3),
                "reason": reason}


CLOCK_SLACK_S = 60.0  # timestamps further than this in the future are treated as clock steps


class DailyTrigger:
    """Lights-on detection for the 'daily' modes.

    ``observe(ts, is_light)`` is fed every frame (kept or skipped as dark). A light period starts
    at the first lit frame after at least ``min_dark_minutes`` of darkness (shorter dark spells -
    someone switching the lamp off briefly, a cloud - do not end it). The daily run is due once
    the current light period has lasted ``settle_minutes``, if the last run was before this light
    period and at least ``min_gap_hours`` ago. Under lights that never go off it is due again
    24 h after the last run. Never due while the latest frame was dark."""

    def __init__(self, params: dict, last_done=None):
        self.p = dict(params)
        self.light_since = None
        self.dark_since = None
        self.last_done = last_done
        self.forced = False

    def _clamp(self, now: float) -> None:
        """Pull timestamps that lie in the future back to ``now``: after the wall clock is stepped
        backwards (phone / NTP correction of a clock that was ahead, or an RTC that was wrong at
        boot) a stored ``last_done`` in the future would block the daily run until the clock caught
        up with it again (possibly weeks), and a future ``light_since`` would never "settle"."""
        if self.last_done is not None and self.last_done > now + CLOCK_SLACK_S:
            self.last_done = float(now)
        if self.light_since is not None and self.light_since > now:
            self.light_since = float(now)
        if self.dark_since is not None and self.dark_since > now:
            self.dark_since = float(now)

    def observe(self, ts: float, is_light: bool) -> None:
        ts = float(ts)
        self._clamp(ts)
        if is_light:
            self.dark_since = None
            if self.light_since is None:
                self.light_since = ts
        else:
            if self.dark_since is None:
                self.dark_since = ts
            if ts - self.dark_since >= self.p.get("min_dark_minutes", 0.0) * 60.0:
                self.light_since = None

    def force(self) -> None:
        """Make the next check due (mode just switched to daily / 'Recalibrate now')."""
        self.forced = True

    def due(self, now: float) -> bool:
        self._clamp(now)
        if self.light_since is None or self.dark_since is not None:
            return False
        if now - self.light_since < self.p["settle_minutes"] * 60.0:
            return False
        if self.forced or self.last_done is None:
            return True
        since = now - self.last_done
        if since >= 24 * 3600.0:
            return True
        return self.light_since > self.last_done and since >= self.p["min_gap_hours"] * 3600.0

    def mark_done(self, ts: float) -> None:
        self.last_done = float(ts)
        self.forced = False


class FocusDriftMonitor:
    """Warns (once per episode) when sharpness stays ``drop_pct`` below the reference for
    ``persist_frames`` frames; re-arms once it recovers to within half that drop."""

    def __init__(self, params: dict, reference=None):
        self.p = dict(params)
        self.reference = reference
        self.count = 0
        self.warned = False

    def set_reference(self, value) -> None:
        self.reference = float(value) if isinstance(value, (int, float)) and value > 0 else None
        self.count = 0
        self.warned = False

    def update(self, value) -> dict:
        if not isinstance(value, (int, float)) or not self.reference:
            return {"drop_pct": None, "warn": False}
        drop = (1.0 - float(value) / self.reference) * 100.0
        warn = False
        if drop > self.p["drop_pct"]:
            self.count += 1
            if self.count >= self.p["persist_frames"] and not self.warned:
                self.warned = True
                warn = True
        else:
            self.count = 0
            if drop < self.p["drop_pct"] / 2.0:
                self.warned = False
        return {"drop_pct": round(drop, 1), "warn": warn}


# ---------------------------------------------------------------------------
# orchestration


def _first_number(md: dict, key: str, index=None):
    v = (md or {}).get(key)
    if index is not None:
        if isinstance(v, (list, tuple)) and len(v) > index:
            v = v[index]
        else:
            return None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _local_day(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d")


class AutoAdjuster:
    """Per-frame decisions for camera.auto_adjust. Not thread-safe; the service calls it under
    its capture lock.

    Typical use by the capture service::

        parts = aa.due_daily(now)              # before a scheduled capture
        if parts: run calibrate(parts) and aa.daily_done(now, result)
        ... capture ...
        aa.observe_light(ts, is_light)         # every frame, including dark skips
        res = aa.process_frame(ts, image, metadata, cam_cfg)
        sidecar["auto_adjust"] = res["sidecar"]; extra CSV columns = csv_row(res["sidecar"])
        if res["camera_patch"]: apply it (logged) -> takes effect from the NEXT capture
        for ev in res["events"]: log_event(ev["event"], ev["details"])
    """

    def __init__(self, aa_cfg: dict, af_capable: bool = True, state=None, refpatch=None):
        self.af_capable = bool(af_capable)
        self.refpatch = refpatch  # None = refpatch.py if installed, False = built-in only, or a module
        self.cfg = validate(aa_cfg)
        self.wb = WhiteBalanceController(self.cfg["wb_reference"])
        self.exposure = ExposureController(self.cfg["bounded_exposure"])
        self.daily = DailyTrigger(self.cfg["daily"])
        self.focus = FocusDriftMonitor(self.cfg["focus_drift"])
        self.last_patch = None
        self.last_sidecar = None
        self.wb_lock = None  # provenance of the current locked WB (one-tap / daily), see set_wb_lock
        if state:
            self.load_state(state)

    # -- configuration -------------------------------------------------------
    def update_config(self, aa_cfg: dict) -> None:
        new = validate(aa_cfg)
        old = self.cfg
        self.cfg = new
        self.wb.p = dict(new["wb_reference"])
        self.exposure.p = dict(new["bounded_exposure"])
        self.daily.p = dict(new["daily"])
        self.focus.p = dict(new["focus_drift"])
        if new["reference_roi"] != old["reference_roi"] or new["white_balance"] != old["white_balance"]:
            self.wb.reset()
            self.last_patch = None
        if new["exposure"] != old["exposure"]:
            self.exposure.reset()
        switched_to_daily = any(new[k] == "daily" and old[k] != "daily" for k in ("white_balance", "exposure", "focus"))
        if switched_to_daily:
            self.daily.force()

    def daily_parts(self) -> tuple:
        parts = []
        if self.cfg["exposure"] == "daily":
            parts.append("exposure")
        if self.cfg["white_balance"] == "daily":
            parts.append("white_balance")
        if self.cfg["focus"] == "daily" and self.af_capable:
            parts.append("focus")
        return tuple(p for p in CALIBRATE_PARTS if p in parts)

    def camera_overrides(self, cam_cfg: dict) -> dict:
        """Camera-config patch the modes require right now (e.g. WB 'auto' -> libcamera AWB on;
        'reference'/'bounded' -> fixed gains / exposure starting from the current values).
        Empty dict if nothing needs to change. ``cam_cfg`` is the full camera section."""
        patch = {}
        wb = cam_cfg.get("white_balance", {})
        exp = cam_cfg.get("exposure", {})
        if self.cfg["white_balance"] == "auto" and wb.get("mode") != "auto":
            patch["white_balance"] = {"mode": "auto"}
        elif self.cfg["white_balance"] == "reference" and wb.get("mode") != "manual":
            patch["white_balance"] = {"mode": "manual"}
        if self.cfg["exposure"] == "bounded" and exp.get("mode") != "manual":
            patch["exposure"] = {"mode": "manual"}
        return patch

    # -- daily ---------------------------------------------------------------
    def observe_light(self, ts: float, is_light: bool) -> None:
        self.daily.observe(ts, is_light)

    def due_daily(self, now: float) -> tuple:
        parts = self.daily_parts()
        if not parts or not self.daily.due(now):
            return ()
        return parts

    def recalibrate_now(self) -> None:
        self.daily.force()
        self.wb.reset()
        self.exposure.reset()

    def daily_done(self, ts: float, result=None) -> None:
        """Record a finished daily run (``result`` = CaptureService.calibrate() report; its
        focus_fom becomes the new focus-drift reference)."""
        self.daily.mark_done(ts)
        self.wb.reset()
        self.exposure.reset()
        fom = (result or {}).get("focus_fom") if isinstance(result, dict) else None
        if fom is None and isinstance(result, dict):
            fom = (result.get("calibration") or {}).get("focus_fom")
        if isinstance(fom, (int, float)) and fom > 0:
            self.focus.set_reference(fom)

    def set_wb_lock(self, ts: float, how: str, info=None) -> dict:
        """Remember how the current fixed white balance was obtained, for every later sidecar:
        ``how`` = "card" | "awb" (one-tap Set colour & lock) or "daily" | "manual"."""
        self.wb_lock = {"timestamp": round(float(ts), 3), "referenced": str(how)}
        if isinstance(info, dict):
            for k in ("colour_gains", "awb_gains", "as_shot_neutral", "note"):
                if info.get(k) is not None:
                    self.wb_lock[k] = info[k]
        return dict(self.wb_lock)

    # -- per-frame -------------------------------------------------------------
    def measure_patch(self, image, gains=None) -> dict | None:
        """Reference-patch measurement (refpatch when installed, else the built-in ROI mean);
        None when there is no drawn ROI and no auto-detected card. Also used for the live readout."""
        if image is None:
            return None
        st = measure_reference(image, self.cfg["reference_roi"], refpatch=self.refpatch)
        if st is None:
            return None
        if gains is not None and st.get("linear_rgb") and st.get("error_pct") is not None:
            ideal = ideal_gains(gains, st["linear_rgb"])
            st["ideal_gains"] = [round(g, 4) for g in ideal]
            st["as_shot_neutral"] = as_shot_neutral(ideal)
        return st

    def process_frame(self, ts: float, image, metadata: dict, cam_cfg: dict) -> dict:
        """Measure one kept frame and decide changes for the next one.

        Returns {"sidecar": block for the photo's sidecar, "camera_patch": camera-config patch
        or {}, "changes": [{part, mode, old, new, reason}], "events": [{event, details}]}."""
        md = metadata or {}
        wb_cfg = cam_cfg.get("white_balance", {})
        exp_cfg = cam_cfg.get("exposure", {})
        foc_cfg = cam_cfg.get("focus", {})
        # the values actually used for this frame (metadata), falling back to the config
        gains = [_first_number(md, "ColourGains", 0), _first_number(md, "ColourGains", 1)]
        if None in gains:
            gains = [float(g) for g in wb_cfg.get("colour_gains", [2.0, 1.6])]
        et = _first_number(md, "ExposureTime") or float(exp_cfg.get("exposure_time_us", 20000))
        ag = _first_number(md, "AnalogueGain") or float(exp_cfg.get("analogue_gain", 1.0))
        lens = _first_number(md, "LensPosition")

        changes, events, patch = [], [], {}
        modes = {k: self.cfg[k] for k in ("white_balance", "exposure", "focus")}
        block = {"modes": dict(modes),
                 "applied": {"colour_gains": [round(g, 4) for g in gains], "exposure_time_us": int(round(et)),
                             "analogue_gain": round(ag, 4), "lens_position": lens,
                             "white_balance_mode": wb_cfg.get("mode"), "exposure_mode": exp_cfg.get("mode"),
                             "focus_mode": foc_cfg.get("mode")}}
        if self.wb_lock:
            block["wb_lock"] = dict(self.wb_lock)

        # white balance: reference patch
        pst = self.measure_patch(image, gains)
        self.last_patch = pst
        if pst is not None:
            block["reference_patch"] = pst
        if modes["white_balance"] == "reference" and pst is not None:
            d = self.wb.update(gains, pst)
            block["wb_decision"] = {"action": d["action"], "reason": d["reason"]}
            if d["action"] == "adjust":
                old = [round(float(g), 4) for g in wb_cfg.get("colour_gains", gains)]
                patch["white_balance"] = {"mode": "manual", "colour_gains": d["gains"]}
                changes.append({"part": "white_balance", "mode": "reference", "old": old, "new": d["gains"],
                                "reason": d["reason"],
                                "measurement": {k: pst.get(k) for k in ("mean_rgb", "error_pct", "r_over_g",
                                                                        "b_over_g")}})

        # exposure: bounded
        if image is not None and modes["exposure"] in ("bounded",):
            st = luma_stats(image)
            d = self.exposure.update(et, ag, st)
            block["exposure_decision"] = {"action": d["action"], "reason": d["reason"], "ev": d["ev"],
                                          "metric": self.cfg["bounded_exposure"]["metric"],
                                          "value": st[self.cfg["bounded_exposure"]["metric"]],
                                          "target": self.cfg["bounded_exposure"]["target"],
                                          "clipped_high_pct": st["clipped_high_pct"]}
            if d["action"] == "adjust":
                old = {"exposure_time_us": exp_cfg.get("exposure_time_us"),
                       "analogue_gain": exp_cfg.get("analogue_gain")}
                new = {"exposure_time_us": d["exposure_time_us"], "analogue_gain": d["analogue_gain"]}
                patch["exposure"] = dict(new, mode="manual")
                changes.append({"part": "exposure", "mode": "bounded", "old": old, "new": new,
                                "reason": d["reason"]})

        # focus drift (any mode: it only warns)
        # ISP FocusFoM when available, else an image gradient metric (keep one source per run)
        fom, source = _first_number(md, "FocusFoM"), "FocusFoM"
        if fom is None and image is not None:
            fom, source = sharpness(image), "image_gradient"
        if fom is not None:
            if self.focus.reference is None:
                self.focus.set_reference(fom)  # first frame after start/lock becomes the reference
            fd = self.focus.update(fom)
            block["focus"] = {"fom": fom, "source": source, "reference_fom": self.focus.reference,
                              "drop_pct": fd["drop_pct"]}
            if fd["warn"]:
                events.append({"event": "focus_drift", "details": {
                    "fom": fom, "reference_fom": self.focus.reference, "drop_pct": fd["drop_pct"],
                    "threshold_pct": self.focus.p["drop_pct"], "mode": modes["focus"],
                    "lens_position": lens,
                    "hint": "sharpness fell well below the reference: check focus / lens / condensation"}})

        for ch in changes:
            events.append({"event": "auto_adjust", "details": dict(ch, timestamp_frame=round(float(ts), 3))})
        block["changes_after_this_frame"] = changes
        self.last_sidecar = block
        return {"sidecar": block, "camera_patch": patch, "changes": changes, "events": events}

    # -- status / persistence ----------------------------------------------------
    def status(self, now=None) -> dict:
        p = self.last_patch or {}
        return {
            "modes": {k: self.cfg[k] for k in ("white_balance", "exposure", "focus")},
            "reference_roi": self.cfg["reference_roi"],
            "af_capable": self.af_capable,
            "daily_parts": list(self.daily_parts()),
            "daily_last_done": self.daily.last_done,
            "lights_on_since": self.daily.light_since,
            "daily_due": bool(self.daily_parts()) and now is not None and self.daily.due(now),
            "patch_error_pct": p.get("error_pct"),
            "patch_valid": p.get("valid"),
            "patch_reason": p.get("reason"),
            "focus_reference_fom": self.focus.reference,
            "wb_lock": self.wb_lock,
            "warnings": mode_warnings(self.cfg, self.af_capable),
        }

    def state(self) -> dict:
        """Small JSON-able state worth keeping across restarts."""
        return {"daily_last_done": self.daily.last_done, "focus_reference_fom": self.focus.reference,
                "wb_lock": self.wb_lock}

    def load_state(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        ld = state.get("daily_last_done")
        if isinstance(ld, (int, float)):
            # A run stamped in the future (clock stepped back since) counts as "just now".
            self.daily.last_done = min(float(ld), time.time())
        if isinstance(state.get("wb_lock"), dict):
            self.wb_lock = dict(state["wb_lock"])
        ref = state.get("focus_reference_fom")
        if isinstance(ref, (int, float)) and ref > 0:
            self.focus.set_reference(ref)


def csv_row(block) -> dict:
    """Extra captures.csv columns (CSV_FIELDS) from a sidecar ``auto_adjust`` block."""
    row = {k: "" for k in CSV_FIELDS}
    if not isinstance(block, dict):
        return row
    modes = block.get("modes") or {}
    row["wb_mode"] = modes.get("white_balance", "")
    row["exposure_mode"] = modes.get("exposure", "")
    row["focus_mode"] = modes.get("focus", "")
    p = block.get("reference_patch") or {}
    if p.get("mean_rgb"):
        row["patch_r"], row["patch_g"], row["patch_b"] = p["mean_rgb"]
    if p.get("error_pct") is not None:
        row["patch_error_pct"] = p["error_pct"]
    if p.get("as_shot_neutral"):
        row["asshot_neutral_r"] = p["as_shot_neutral"][0]
        row["asshot_neutral_b"] = p["as_shot_neutral"][2]
    f = block.get("focus") or {}
    if f.get("drop_pct") is not None:
        row["sharpness_drop_pct"] = f["drop_pct"]
    row["wb_referenced"] = (block.get("wb_lock") or {}).get("referenced", "")
    row["auto_adjust_changes"] = ";".join(c.get("part", "") for c in block.get("changes_after_this_frame") or [])
    return row
