"""Guided setup wizard: "camera just powered on above a tray" -> "experiment running, settings locked".

The page is ``templates/setup.html`` + ``static/setup.js``; this module holds the JSON API it
uses (``/api/setup/*``, a Flask blueprint registered by ``web.create_app``) and the pure helper
functions behind it (dark-skip thresholds, storage plan, tray outline, feature detection), which
are unit-tested in ``tests/test_setup_wizard.py``.

Design notes
* Every wizard write goes through the capture service's normal validated, logged config path
  (``service.update_config`` / ``service.calibrate``), so events.csv records it as usual; each
  wizard step additionally logs one ``setup`` event (step, result, values).
* Feature detection: the wizard adapts to what this build has. USB-stick storage (``status.storage``),
  auto-adjust modes (``camera.auto_adjust`` in the config, a one-tap method on the service),
  frame averaging / RAW (``status.averaging_frames`` / ``status.raw_enabled``) and autofocus
  (sensor model) are all optional.
* No secrets: responses are passed through :func:`scrub_secrets`; the wizard never reads the
  hotspot password or the BLE PIN (they are not in this config anyway).

Python 3.9 compatible.
"""

from __future__ import annotations

import copy
import io
import json
import math
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, render_template, request, send_from_directory

from . import __version__

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPORT_NAME = "setup_report.json"

# The label generator (hardware/label) fits SSID "Trellis-<camera_id>" (<= 25 chars) on the
# 58 mm case label, i.e. a camera ID of at most 17 characters.
LABEL_MAX_ID = 17
CAMERA_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
INITIALS_RE = re.compile(r"^[A-Za-z]{1,6}$")
MAX_NAME = 80
MAX_NOTES = 1000
DEFAULT_DAYS = 21
DEFAULT_INTERVAL_S = 600
MAX_DAYS = 3650

STEPS = ("welcome", "experiment", "storage", "framing", "focus", "lights", "colour", "quality",
         "schedule", "start")
RESULTS = ("ok", "warn", "skipped", "info")

# Anything that looks like a secret is never sent to the phone.
SECRET_KEY_RE = re.compile(r"(pass(word|phrase)?|psk|(^|_)pin($|_)|secret|token|wpa|private|api_?key|credential)",
                           re.IGNORECASE)

# One-tap "Set colour & lock" of the auto-adjust feature, if this build has it (first match wins).
ONE_TAP_METHODS = ("set_colour_and_lock", "set_colour_lock", "one_tap_lock", "one_tap_colour", "colour_lock")

# Camera height above the tray, by sensor (lens front to tray surface). range_cm is the *typical*
# height where a ~53 x 27 cm tray fills the frame; any height of 0.2-3 m is accepted (see
# docs/research/MOUNTING_DISTANCE.md for pixels per seedling at each height).
HEIGHTS = {
    "wide": {"label": "Camera Module 3 Wide", "range_cm": [30, 40],
             "text": "30-40 cm typical (works from 0.35 to 2 m; seedlings get fewer pixels above ~50 cm)"},
    "standard": {"label": "Camera Module 3", "range_cm": [55, 60], "text": "55-60 cm typical"},
    "hq": {"label": "HQ Camera", "range_cm": [90, 200],
           "text": "1-2 m, depends on the lens: 8 mm at ~1 m (0.75-1.15), 12 mm at ~1.5 m (1.1-1.7), 16 mm at ~2 m (1.45-2)"},
}

# --------------------------------------------------------------------------- mounting distance optics
# Pinhole estimates for the camera-height field of the framing step and for picking calibration
# target sizes. CM3: the official field of view (includes the Wide's barrel distortion); HQ: the
# sensor size and the lens focal length. Numbers are for the full-resolution photo.
CAMERA_HEIGHT_MM = (200, 3000)  # accepted camera-to-soil distance
LENS_MM = (2.0, 75.0)  # accepted HQ lens focal length
SENSOR_PX = {"wide": (4608, 2592), "standard": (4608, 2592), "hq": (4056, 3040)}
CM3_FOV_DEG = {"wide": (102.0, 67.0), "standard": (66.0, 41.0)}
HQ_SENSOR_MM = (6.287, 4.712)
# (up to this height mm, suggested HQ lens mm): the shortest lens that keeps a 1 cm seedling at
# >= 40 px (10 MP lens) while the tray (with a margin) still fits. Below ~0.7 m use the CM3.
HQ_LENS_BANDS = ((700, 6), (1150, 8), (1700, 12), (3000, 16))
TRAY_MM = (530, 270)  # a standard seedling tray
SEEDLING_PX_GOAL = 40  # pixels across a 1 cm seedling for a clearly resolved outline
MIN_TRAY_AREA = 0.005  # smallest tray outline accepted (fraction of the frame; 2 m Wide = 1.1 %)
SMALL_TRAY_AREA = 0.05  # below this the hand-placed outline is too small to judge the level
# Printable calibration targets (docs/calibration/): name, size, print scale, key size in mm.
CHECKERBOARDS = (("A4", "checkerboard_9x6_25mm_A4.svg", 25.0), ("A3", "checkerboard_9x6_35mm_A3.svg", 35.0),
                 ("A2", "checkerboard_9x6_50mm_A2.svg", 50.0))
SCALE_BARS = (("A4", "scale_bars_120mm_A4.svg", 120.0), ("A3", "scale_bar_300mm_A3.svg", 300.0),
              ("A2", "scale_bar_420mm_A2.svg", 420.0))
MIN_SQUARE_PX = 30  # checkerboard square in the full-resolution photo
MIN_BOARD_FRAC = 0.12  # board width as a fraction of the frame width (lens calibration coverage)
MIN_BAR_BLOCK_PX = 10  # a 10 mm bar block (scaled with the print) in the full-resolution photo
GREY_INNER_PX = 25  # grey card inner region (window inset 12 %), short side, px in the half-size frame
#                    refpatch measures (25 x 25 px = 625 px, above refpatch.SMALL_PIXELS)
MARKER_PX_PER_MODULE = 4.0  # ArUco module size needed in the half-size frame (found down to ~3.5)

# --------------------------------------------------------------------------- picture-quality report card
# The "Test & start" step's report card: one traffic light per check (focus_tools.py and
# image_checks.py measure them; the wizard collects the results). Saved in setup_report.json under
# "quality_report" and logged once to events.csv. Starting the experiment is never blocked by it.
REPORT_CARD_CHECKS = ("focus", "tilt", "haze", "exposure", "glare", "evenness", "flicker", "vibration", "noise")
CARD_STATUS = ("ok", "warn", "bad", "dark", "not_checked")  # dark: too dark to check (lights off) = not checked
# The wizard step where each check is run / fixed ("Fix" link on the card).
CARD_STEP = {"focus": "focus", "tilt": "framing", "haze": "focus", "exposure": "colour", "glare": "framing",
             "evenness": "framing", "flicker": "lights", "vibration": "quality", "noise": "quality"}
CARD_MAX_NUMBERS = 16
# Analogue gain the flicker-safe exposure may raise to before the picture gets darker instead.
FLICKER_MAX_GAIN = 16.0


def suggest_hq_lens(height_mm) -> int:
    """Focal length (mm) of the HQ lens that makes a ~53 x 27 cm tray fill the frame at this height."""
    h = float(height_mm)
    for up_to, lens in HQ_LENS_BANDS:
        if h <= up_to:
            return lens
    return HQ_LENS_BANDS[-1][1]


def optics(variant, height_mm, lens_mm=None) -> dict | None:
    """What the camera sees at ``height_mm`` (lens to soil): frame size on the tray, mm per pixel,
    pixels across a 1 cm seedling, how much of the frame the tray fills, and which calibration
    targets / grey card are big enough. None for an unknown sensor or a bad height."""
    try:
        h = float(height_mm)
    except (TypeError, ValueError):
        return None
    if variant not in SENSOR_PX or not math.isfinite(h) or h <= 0:
        return None
    W, H = SENSOR_PX[variant]
    lens = None
    if variant == "hq":
        try:
            lens = float(lens_mm) if lens_mm not in (None, "") else float(suggest_hq_lens(h))
        except (TypeError, ValueError):
            lens = float(suggest_hq_lens(h))
        if not math.isfinite(lens) or lens <= 0:
            lens = float(suggest_hq_lens(h))
        fw, fh = HQ_SENSOR_MM[0] / lens * h, HQ_SENSOR_MM[1] / lens * h
    else:
        ah, av = CM3_FOV_DEG[variant]
        fw, fh = 2 * h * math.tan(math.radians(ah / 2)), 2 * h * math.tan(math.radians(av / 2))
    mmpx = fw / W
    tray_area = TRAY_MM[0] * TRAY_MM[1] / (fw * fh)
    fits = fw >= TRAY_MM[0] and fh >= TRAY_MM[1]
    px_1cm = 10.0 / mmpx

    def pick(presets, ok):
        for p in presets:
            if ok(p[2]):
                return p
        return presets[-1]

    board = pick(CHECKERBOARDS, lambda sq: sq / mmpx >= MIN_SQUARE_PX and 10 * sq >= MIN_BOARD_FRAC * fw)
    bar = pick(SCALE_BARS, lambda L: (L / 12.0) / mmpx >= MIN_BAR_BLOCK_PX)
    half = 2 * mmpx  # refpatch measures the half-size frame of each photo
    cards = (("card85", 53.0), ("mini109", 61.5), ("card4x6", 98.0))
    card = next((c for c, short in cards if 0.76 * short / half >= GREY_INNER_PX), None)
    markers_ok = (refpatch_marker_mm() / 6.0) / half >= MARKER_PX_PER_MODULE
    hints = []
    if not fits:
        hints.append("The tray does not fit in the picture at this height: raise the camera"
                     + (" or use a shorter lens." if variant == "hq" else "."))
    if px_1cm < SEEDLING_PX_GOAL:
        hints.append(f"A 1 cm seedling is only ~{px_1cm:.0f} px across (goal {SEEDLING_PX_GOAL} px for a clear outline): "
                     f"plants are clearly resolved from ~{SEEDLING_PX_GOAL * mmpx / 10:.1f} cm. "
                     + ("Lower the camera, or use a longer lens." if variant == "hq" else
                        "Lower the camera, or use the HQ Camera with a longer lens."))
    if not markers_ok:
        hints.append("The 30 mm grey-card holder markers are too small at this height: draw the "
                     "reference area by hand (Expert mode) instead of relying on the markers.")
    out = {
        "variant": variant, "height_mm": round(h), "lens_mm": lens,
        "frame_mm": [round(fw), round(fh)], "mm_per_px": round(mmpx, 4), "px_per_mm": round(1 / mmpx, 3),
        "px_1cm": round(px_1cm, 1), "px_2cm": round(2 * px_1cm, 1),
        "min_plant_mm_for_goal": round(SEEDLING_PX_GOAL * mmpx, 1),
        "tray_fits": fits, "tray_area_pct": round(100 * tray_area, 1),
        "tray_width_pct": round(100 * min(1.0, TRAY_MM[0] / fw), 1),
        "checkerboard": {"paper": board[0], "file": board[1], "square_mm": board[2],
                         "square_px": round(board[2] / mmpx, 1)},
        "scale_bar": {"paper": bar[0], "file": bar[1], "bar_mm": bar[2],
                      "block_px": round(bar[2] / 12.0 / mmpx, 1)},
        "grey_card": card, "markers_ok": markers_ok,
        "hints": hints,
    }
    if variant == "hq":
        out["suggested_lens_mm"] = suggest_hq_lens(h)
    return out


def refpatch_marker_mm() -> float:
    try:
        from . import refpatch
        return float(refpatch.MARKER_MM)
    except Exception:  # pragma: no cover - numpy missing
        return 30.0


def default_height_mm(variant) -> int:
    """Middle of the typical height range of this sensor (mm)."""
    r = (HEIGHTS.get(variant) or HEIGHTS["wide"])["range_cm"]
    return int(round(5 * (r[0] + r[1]))) if variant != "hq" else 1000


def _frame_aspect(cfg) -> float:
    try:
        w, h = (cfg.get("camera") or {}).get("resolution") or (16, 9)
        return float(w) / float(h) if w and h else 16 / 9
    except (TypeError, ValueError):
        return 16 / 9


def validate_camera_height(doc) -> dict:
    """{"camera_height_mm": int, "lens_focal_mm": float|None} from the framing step. Raises ValueError."""
    if not isinstance(doc, dict):
        raise ValueError("camera height must be an object")
    out = {}
    v = doc.get("camera_height_mm")
    if v in (None, ""):
        out["camera_height_mm"] = None
    else:
        if isinstance(v, bool):
            raise ValueError("Camera height: a number of mm is required")
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError("Camera height: a number of mm is required") from None
        lo, hi = CAMERA_HEIGHT_MM
        if not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError(f"Camera height must be {lo / 10:.0f}-{hi / 10:.0f} cm (lens to soil)")
        out["camera_height_mm"] = int(round(v))
    f = doc.get("lens_focal_mm")
    if f in (None, ""):
        out["lens_focal_mm"] = None
    else:
        try:
            f = float(f)
        except (TypeError, ValueError):
            raise ValueError("Lens focal length: a number of mm is required") from None
        if isinstance(doc.get("lens_focal_mm"), bool) or not math.isfinite(f) or not LENS_MM[0] <= f <= LENS_MM[1]:
            raise ValueError(f"Lens focal length must be {LENS_MM[0]:g}-{LENS_MM[1]:g} mm")
        out["lens_focal_mm"] = round(f, 1)
    return out

# JPEG size (bytes per pixel) at a given quality, for a plant scene at 12 MP (rough; the
# real size of the last photo is used when there is one).
_JPEG_BPP = ((70, 0.16), (80, 0.2), (85, 0.25), (90, 0.33), (93, 0.4), (95, 0.5), (98, 0.75), (100, 1.0))


# --------------------------------------------------------------------------- pure helpers


def scrub_secrets(obj):
    """Copy of ``obj`` without any mapping key that looks like a secret (recursive)."""
    if isinstance(obj, dict):
        return {k: scrub_secrets(v) for k, v in obj.items() if not SECRET_KEY_RE.search(str(k))}
    if isinstance(obj, (list, tuple)):
        return [scrub_secrets(v) for v in obj]
    return obj


def validate_camera_id(cid) -> str:
    """The camera ID as used in file names, short enough for the case label. Raises ValueError."""
    if not isinstance(cid, str) or not cid.strip():
        raise ValueError("Camera ID is required")
    cid = cid.strip()
    if not CAMERA_ID_RE.match(cid):
        raise ValueError("Camera ID: use letters, digits, '.', '_' or '-' only (it goes into every file name), "
                         "starting with a letter or digit")
    if len(cid) > LABEL_MAX_ID:
        raise ValueError(f"Camera ID is {len(cid)} characters; at most {LABEL_MAX_ID} fit on the camera label "
                         "(Wi-Fi name 'Trellis-<ID>' must stay <= 25 characters)")
    return cid


def validate_experiment(doc) -> dict:
    """{name, notes, operator, planned_days} from the wizard form (all optional except types)."""
    if not isinstance(doc, dict):
        raise ValueError("experiment must be an object")
    name = str(doc.get("name") or "").strip()
    notes = str(doc.get("notes") or "").strip()
    operator = str(doc.get("operator") or "").strip()
    if len(name) > MAX_NAME:
        raise ValueError(f"Experiment name: at most {MAX_NAME} characters")
    if len(notes) > MAX_NOTES:
        raise ValueError(f"Notes: at most {MAX_NOTES} characters")
    if operator and not INITIALS_RE.match(operator):
        raise ValueError("Operator: initials only (1-6 letters, e.g. 'AB'); no names needed")
    if any(ord(c) < 32 and c not in "\n\t" for c in name + notes):
        raise ValueError("Experiment name / notes contain control characters")
    days = doc.get("planned_days", DEFAULT_DAYS)
    try:
        days = float(days)
    except (TypeError, ValueError):
        raise ValueError("Planned duration must be a number of days") from None
    if not (0 < days <= MAX_DAYS) or not math.isfinite(days):
        raise ValueError(f"Planned duration must be 1-{MAX_DAYS} days")
    days = int(days) if float(days).is_integer() else round(days, 1)
    return {"name": name, "notes": notes, "operator": operator.upper(), "planned_days": days}


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _threshold_between(on: float, off: float, floor: float):
    """(threshold, separated): geometric mean of the lights-on and lights-off readings, kept at
    least 2x above the dark reading and at most half the lit one (margin both ways)."""
    off_eff = max(float(off), floor)
    separated = on >= 4.0 * off_eff
    t = math.sqrt(on * off_eff)
    t = _clamp(t, 2.0 * off_eff, 0.5 * on)
    return t, separated


def dark_thresholds(on: dict, off=None, current=None) -> dict:
    """Dark-skip thresholds from a lights-ON reading and (optionally) a lights-OFF reading.

    ``on`` / ``off``: {"brightness": mean luma 0-255, "lux": camera lux estimate or None}.
    ``current``: the config's schedule.skip_dark (fallback values). A frame is skipped as dark
    if brightness < min_brightness OR lux < min_lux, so each threshold must sit safely between
    the two readings. Returns {"min_brightness", "min_lux", "ok", "warnings", "method"}."""
    cur = current or {}
    cur_b = float(cur.get("min_brightness", 10.0))
    cur_l = float(cur.get("min_lux", 5.0))
    warnings = []
    b_on = on.get("brightness") if isinstance(on, dict) else None
    l_on = on.get("lux") if isinstance(on, dict) else None
    if not isinstance(b_on, (int, float)):
        raise ValueError("a lights-ON brightness reading is required")
    b_off = off.get("brightness") if isinstance(off, dict) else None
    l_off = off.get("lux") if isinstance(off, dict) else None
    has_lux_on = isinstance(l_on, (int, float)) and l_on > 0
    if b_on < 20:
        warnings.append(f"The lights-ON picture is very dark (brightness {b_on:.0f} of 255): are the lights on?")

    if not isinstance(b_off, (int, float)):
        # Only lights-on known: keep the current thresholds unless they would skip lit frames.
        mb = min(cur_b, round(b_on * 0.25, 1))
        ml = min(cur_l, round(l_on * 0.1, 2)) if has_lux_on else 0.0
        warnings.append("Lights-OFF was not measured: thresholds are only checked against the lights-ON value.")
        return {"min_brightness": round(mb, 1), "min_lux": round(ml, 2), "ok": False, "warnings": warnings,
                "method": "on_only"}

    ok = True
    tb, sep_b = _threshold_between(float(b_on), float(b_off), 1.0)
    if has_lux_on and isinstance(l_off, (int, float)):
        tl, sep_l = _threshold_between(float(l_on), max(0.0, float(l_off)), 0.5)
    else:
        tl, sep_l = 0.0, None  # no lux from this sensor: brightness test only (0 disables lux)
    if not sep_b and not sep_l:
        ok = False
        warnings.append("Lights ON and OFF look almost the same to the camera. Were the lights really off? "
                        "Daylight or a lamp nearby? Thresholds left unchanged.")
        return {"min_brightness": cur_b, "min_lux": cur_l, "ok": False, "warnings": warnings,
                "method": "unchanged"}
    if not sep_b:
        # brightness can't tell them apart (e.g. auto exposure brightened the dark frame): rely on lux.
        tb = min(cur_b, b_on * 0.25)
        warnings.append("Brightness alone does not separate ON from OFF; the lux test does the work.")
    if sep_l is False:
        tl = 0.0
        warnings.append("The lux estimate does not separate ON from OFF; lux test switched off (0).")
    return {"min_brightness": round(tb, 1), "min_lux": round(tl, 2), "ok": ok, "warnings": warnings,
            "method": "between"}


def jpeg_mb_for(resolution, quality) -> float:
    """Rough JPEG size (MB) of one photo at ``resolution`` [w, h] and JPEG ``quality``."""
    try:
        w, h = int(resolution[0]), int(resolution[1])
    except (TypeError, ValueError, IndexError):
        w, h = 4608, 2592
    q = _clamp(float(quality), _JPEG_BPP[0][0], 100.0)
    bpp = _JPEG_BPP[-1][1]
    for (q0, b0), (q1, b1) in zip(_JPEG_BPP, _JPEG_BPP[1:]):
        if q0 <= q <= q1:
            bpp = b0 + (b1 - b0) * (q - q0) / (q1 - q0)
            break
    return round(w * h * bpp / 1e6, 2)


def active_fraction(active_hours) -> float:
    """Fraction of the day inside ["HH:MM", "HH:MM"] (wraps midnight; null/equal = always)."""
    if not active_hours:
        return 1.0
    try:
        (h0, m0), (h1, m1) = (map(int, str(t).split(":")) for t in active_hours)
    except (ValueError, TypeError):
        return 1.0
    minutes = (h1 * 60 + m1 - h0 * 60 - m0) % 1440
    return 1.0 if minutes == 0 else minutes / 1440.0


def storage_plan(free_mb, floor_mb=500.0, days=DEFAULT_DAYS, interval_s=DEFAULT_INTERVAL_S, active_hours=None,
                 jpeg_mb=4.0, raw_enabled=False, raw_mb=0.0, raw_every_n=1) -> dict:
    """Will the planned experiment fit? Upper bound: every slot in the active hours is kept (no
    dark skips), RAW (DNG) included when on. ``free_mb`` None = unknown."""
    interval_s = max(10.0, float(interval_s))
    days = max(0.0, float(days))
    shots = 86400.0 * active_fraction(active_hours) / interval_s
    per_shot = float(jpeg_mb) + 0.05  # + thumbnail and sidecar
    raw_day = shots * float(raw_mb) / max(1, int(raw_every_n)) if raw_enabled and raw_mb else 0.0
    per_day = shots * per_shot + raw_day
    needed = per_day * days
    out = {
        "photos_per_day": round(shots, 1),
        "photos_total": int(round(shots * days)),
        "jpeg_mb": round(float(jpeg_mb), 2),
        "raw_mb": round(float(raw_mb), 1) if raw_enabled else 0.0,
        "mb_per_day": round(per_day, 1),
        "raw_mb_per_day": round(raw_day, 1),
        "jpeg_mb_per_day": round(per_day - raw_day, 1),
        "mb_needed": round(needed, 1),
        "free_mb": free_mb,
        "floor_mb": floor_mb,
        "usable_mb": None,
        "days_fit": None,
        "fits": None,
        "margin_pct": None,
    }
    if isinstance(free_mb, (int, float)):
        usable = max(0.0, float(free_mb) - float(floor_mb or 0))
        out["usable_mb"] = round(usable, 1)
        out["days_fit"] = round(usable / per_day, 1) if per_day > 0 else None
        out["fits"] = usable >= needed
        out["margin_pct"] = round((usable - needed) * 100.0 / needed, 0) if needed > 0 else None
        if raw_enabled and raw_day > 0:
            out["days_fit_without_raw"] = round(usable / max(1e-9, per_day - raw_day), 1)
    return out


def validate_tray_roi(roi):
    """Normalise a tray outline: 4 corners [[x, y], ...] as fractions (0-1) of the frame as shown
    in the live view (after the flips), in order top-left, top-right, bottom-right, bottom-left.
    Also accepts {"corners": [...]}. None/[] clears it. Raises ValueError."""
    if roi in (None, [], {}):
        return None
    if isinstance(roi, dict):
        roi = roi.get("corners")
    if not isinstance(roi, (list, tuple)) or len(roi) != 4:
        raise ValueError("tray_roi must be 4 corners [[x, y], ...]")
    pts = []
    for i, p in enumerate(roi):
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise ValueError(f"tray_roi corner {i} must be [x, y]")
        xy = []
        for v in p:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ValueError(f"tray_roi corner {i}: numbers required")
            if not (-0.001 <= v <= 1.001):
                raise ValueError(f"tray_roi corner {i}: values must be fractions of the frame (0-1)")
            xy.append(round(_clamp(float(v), 0.0, 1.0), 4))
        pts.append(xy)
    # Convex, consistently clockwise (y down) and not self-intersecting: all cross products > 0.
    signs = []
    for i in range(4):
        a, b, c = pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]
        signs.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    if not all(s > 0 for s in signs):
        raise ValueError("tray_roi: the corners must form a convex outline in the order top-left, top-right, "
                         "bottom-right, bottom-left")
    if _area(pts) < MIN_TRAY_AREA:
        raise ValueError(f"tray_roi: the outline is too small (less than {MIN_TRAY_AREA * 100:g}% of the frame)")
    return pts


def _area(pts) -> float:
    s = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def tray_geometry(pts, aspect: float = 16 / 9) -> dict:
    """Level / squareness hints from a validated tray outline (frame aspect = width / height).

    keystone: ratio of opposite edge lengths (1.0 = camera straight above). A tray edge that looks
    longer is closer to the camera. rotation_deg: tilt of the top edge in the picture."""
    def length(a, b):
        return math.hypot((b[0] - a[0]) * aspect, b[1] - a[1])

    tl, tr, br, bl = pts
    top, bottom, left, right = length(tl, tr), length(bl, br), length(tl, bl), length(tr, br)
    k_tb = top / bottom if bottom else 1.0
    k_lr = left / right if right else 1.0
    rot = math.degrees(math.atan2(tr[1] - tl[1], (tr[0] - tl[0]) * aspect))
    area = _area(pts)
    hints = []
    notes = []
    # A small outline (camera high above the tray, or a wide lens) cannot show a tilt: one
    # corner placed a few pixels off changes the edge ratio by more than the 8 % threshold.
    small = area < SMALL_TRAY_AREA
    if small:
        notes.append(f"The tray fills only {area * 100:.1f}% of the picture: the outline is too small to judge "
                     "the level, so check it with a spirit level on the camera. Seedlings get few pixels: see "
                     "docs/research/MOUNTING_DISTANCE.md.")
        k_tb_c, k_lr_c = 1.0, 1.0
    else:
        k_tb_c, k_lr_c = k_tb, k_lr
    if k_tb_c > 1.08:
        hints.append("The top edge of the tray looks longer: the camera leans toward the top of the picture.")
    elif k_tb_c < 1 / 1.08:
        hints.append("The bottom edge of the tray looks longer: the camera leans toward the bottom of the picture.")
    if k_lr_c > 1.08:
        hints.append("The left edge looks longer: the camera leans toward the left.")
    elif k_lr_c < 1 / 1.08:
        hints.append("The right edge looks longer: the camera leans toward the right.")
    if abs(rot) > 3:
        hints.append(f"The tray is rotated {rot:+.0f} degrees in the picture: turn the camera (or the tray).")
    return {"keystone_top_bottom": round(k_tb, 3), "keystone_left_right": round(k_lr, 3),
            "rotation_deg": round(rot, 1), "area_pct": round(area * 100, 1), "level_ok": not hints,
            "hints": hints, "small": small, "notes": notes}


def rotate_roi_180(pts):
    """The same outline after the picture is turned 180 degrees (both flips toggled)."""
    if not pts:
        return pts
    tl, tr, br, bl = ([round(1 - x, 4), round(1 - y, 4)] for x, y in pts)
    return [br, bl, tl, tr]


def camera_variant(model) -> str:
    """'wide' | 'standard' | 'hq' | 'unknown' from the libcamera sensor model name."""
    m = str(model or "").lower()
    if "imx708" in m:
        return "wide" if "wide" in m else "standard"
    if "imx477" in m or "imx577" in m or "hq" in m:
        return "hq"
    return "unknown"


def detect_features(status: dict, cfg: dict, service=None, url_rules=()) -> dict:
    """What this camera / software build offers; the wizard hides or adapts steps accordingly."""
    status = status or {}
    cfg = cfg or {}
    cam = cfg.get("camera") or {}
    storage = status.get("storage") if isinstance(status.get("storage"), dict) else None
    usb_cfg = ((cfg.get("storage") or {}).get("usb") or {}) if isinstance(cfg.get("storage"), dict) else {}
    usb_block = storage.get("usb") if storage else None
    rules = [r for r, _m in _rule_methods(url_rules)]
    model = status.get("sensor_model") or getattr(getattr(service, "camera", None), "model", None)
    if not model and status.get("mock"):
        model = os.environ.get("TRELLIS_MOCK_MODEL", "mock")
    variant = camera_variant(model)
    af = variant in ("wide", "standard") or (variant == "unknown" and bool(status.get("mock")))
    aa_cfg = cam.get("auto_adjust") if isinstance(cam.get("auto_adjust"), dict) else None
    aa_modes = None
    if aa_cfg is not None:
        try:
            from . import autoadjust  # optional module

            aa_modes = {"white_balance": list(autoadjust.WB_MODES), "exposure": list(autoadjust.EXPOSURE_MODES)}
        except Exception:
            aa_modes = {"white_balance": ["locked"], "exposure": ["locked"]}
    one_tap = None
    for name in ONE_TAP_METHODS:
        if callable(getattr(service, name, None)):
            one_tap = name
            break
    # HTTP API of the auto-adjust feature (/api/auto_adjust...): a POST route whose path names
    # the one-tap action ("set colour & lock") is used when there is no service method.
    aa_routes = [r for r in rules if r.startswith("/api/auto_adjust")]
    one_tap_route = None
    for r, methods in _rule_methods(url_rules):
        low = r.lower()
        if (low.startswith("/api/auto_adjust") and "POST" in methods and "<" not in r
                and any(k in low for k in ("colour", "color", "lock", "one_tap"))):
            one_tap_route = r
            break
    return {
        "usb": storage is not None and "usb" in storage,
        "usb_enabled": bool(usb_block) or bool(usb_cfg.get("enabled")),
        "usb_api": any(r.startswith("/api/usb") for r in rules),
        "auto_adjust": aa_cfg is not None or bool(aa_routes),
        "auto_adjust_api": aa_routes,
        "one_tap_route": one_tap_route,
        "auto_adjust_modes": aa_modes,
        "one_tap": one_tap,
        "reference_roi": aa_cfg is not None and "reference_roi" in aa_cfg,
        "averaging": "averaging_frames" in status or isinstance(cam.get("averaging"), dict),
        "raw": "raw_enabled" in status or isinstance(cam.get("raw"), dict),
        "raw_allowed": _raw_allowed(),
        "af": af,
        "sensor_model": model or None,
        "variant": variant,
        "height": HEIGHTS.get(variant),
        "heights": HEIGHTS,
        "mock": bool(status.get("mock")),
        "rtc": status.get("rtc_present"),
        # picture-quality checks (focus_tools.py / image_checks.py): the routes this build serves
        "quality_api": sorted(r for r in rules if r.startswith("/api/quality/")),
    }


def _rule_methods(url_rules):
    """[(path, {methods})] from Flask Rule objects, (path, methods) pairs or plain strings."""
    out = []
    for r in url_rules or ():
        if isinstance(r, (tuple, list)) and len(r) == 2:
            out.append((str(r[0]), set(r[1] or ())))
        elif hasattr(r, "rule"):
            out.append((str(r.rule), set(getattr(r, "methods", None) or ())))
        else:
            out.append((str(r), {"GET", "POST"}))
    return out


def _raw_allowed() -> bool:
    try:
        from . import capture

        mem = capture.mem_total_mb()
        return mem is None or mem >= capture.SMALL_BOARD_MEM_MB
    except Exception:
        return True


def rtc_info(status: dict) -> dict:
    """RTC + backup battery state (Pi 5: battery charging is set by dtparam rtc_bbat_vchg)."""
    out = {"present": status.get("rtc_present"), "charging_uv": None, "battery": "unknown"}
    base = Path("/sys/class/rtc/rtc0")
    for name in ("charging_voltage", "device/charging_voltage"):
        p = base / name
        try:
            out["charging_uv"] = int(p.read_text().strip())
            break
        except (OSError, ValueError):
            continue
    if out["present"] is False:
        out["battery"] = "none"
    elif out["charging_uv"] is not None:
        out["battery"] = "charging enabled" if out["charging_uv"] > 0 else "charging off (normal for a non-rechargeable cell)"
    return out


def sharpness_of_jpeg(jpeg: bytes):
    """Variance of the Laplacian of a JPEG (higher = sharper; compare only for the same scene)."""
    try:
        import numpy as np
        from PIL import Image

        with Image.open(io.BytesIO(jpeg)) as im:
            g = np.asarray(im.convert("L"), dtype=np.float32)
        if g.shape[0] < 3 or g.shape[1] < 3:
            return None
        lap = (g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4.0 * g[1:-1, 1:-1])
        return round(float(lap.var()), 1)
    except Exception:
        return None


def checklist(record: dict, cfg: dict, status: dict, features: dict, clock_drift_s=None) -> list:
    """The "everything OK?" list shown after the test capture: [{id, ok, text}]."""
    md = (record or {}).get("metadata") or {}
    cam = cfg.get("camera") or {}
    out = []

    def add(cid, ok, text, warn=None):
        out.append({"id": cid, "ok": bool(ok), "text": text if ok or not warn else warn})

    hi, lo = md.get("ClippedHighPct"), md.get("ClippedLowPct")
    clip_ok = not ((isinstance(hi, (int, float)) and hi > 1.0) or (isinstance(lo, (int, float)) and lo > 5.0))
    add("exposure_clip", clip_ok, "Exposure OK: no clipped highlights or crushed shadows",
        f"Clipping: {hi or 0:.1f}% highlights, {lo or 0:.1f}% shadows")
    add("exposure_locked", (cam.get("exposure") or {}).get("mode") == "manual",
        "Exposure is locked", "Exposure is on AUTO: brightness can drift between photos")
    add("wb_locked", (cam.get("white_balance") or {}).get("mode") == "manual",
        "White balance (colour) is locked", "White balance is on AUTO: colours can drift between photos")
    focus_mode = (cam.get("focus") or {}).get("mode")
    if features.get("af"):
        add("focus_locked", focus_mode == "manual", "Focus is locked", f"Focus mode is '{focus_mode}', not locked")
    sd = (cfg.get("schedule") or {}).get("skip_dark") or {}
    b = (status.get("last_light") or {}).get("brightness")
    if sd.get("enabled") and isinstance(b, (int, float)):
        add("not_dark", b >= float(sd.get("min_brightness", 0)),
            "The test photo is brighter than the dark-skip threshold",
            "The test photo would count as DARK and be skipped: check the lights / thresholds")
    if (cam.get("raw") or {}).get("enabled"):
        add("raw_saved", bool(record.get("raw_file")), "RAW (DNG) file saved", "RAW is on but no DNG was saved")
    st = status.get("storage") if isinstance(status.get("storage"), dict) else {}
    medium = (record or {}).get("stored_on") or (record or {}).get("storage") or st.get("active") or "sd"
    usb_st = st.get("usb") if isinstance(st.get("usb"), dict) else {}
    usb_req = bool((((cfg.get("storage") or {}).get("usb") or {}).get("required")))
    # USB storage is on by default (plug-and-play): only check it when a stick is plugged in or required.
    if features.get("usb_enabled") and (usb_st.get("sticks") or usb_st.get("mounted") or usb_req):
        add("usb", medium == "usb", "Saved to the USB stick", "Saved to the SD card, NOT the USB stick")
    if status.get("time_synced"):
        add("clock", True, "Clock synchronised (NTP)")
    elif isinstance(clock_drift_s, (int, float)):
        add("clock", abs(clock_drift_s) <= 5, "Clock agrees with this phone",
            f"Camera clock differs from this phone by {clock_drift_s:+.0f} s: go back to step 1 and sync it")
    return out


def _card_number(v):
    """A report-card number: finite int/float/bool or a short string; anything else is dropped."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), 4) if math.isfinite(float(v)) else None
    if isinstance(v, str):
        return v[:40]
    if isinstance(v, (list, tuple)) and len(v) <= 16 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                                for x in v):
        return [round(float(x), 4) for x in v if math.isfinite(float(x))]
    return None


def validate_report_card(doc):
    """The wizard's picture-quality report card -> a clean dict for setup_report.json, or None.

    In: {"checks": {name: {status, message?, action?, numbers?: {k: v}}}}. Unknown checks are
    dropped, a missing check is "not_checked", statuses outside ok/warn/bad/dark/not_checked become
    "not_checked", texts are cut to 200 characters and only small scalar numbers are kept. "dark"
    (the check refused to judge a picture taken with the lights off) counts as not checked.
    Out: {"checks": {...every REPORT_CARD_CHECKS name...}, "counts": {status: n}, "to_look_at": n,
    "summary": "All good" | "1 thing to look at" | "N things to look at" (+ not checked)}."""
    if not isinstance(doc, dict):
        return None
    raw = doc.get("checks") if isinstance(doc.get("checks"), dict) else {}
    checks, counts = {}, {s: 0 for s in CARD_STATUS}
    for name in REPORT_CARD_CHECKS:
        c = raw.get(name)
        item = {"status": "not_checked", "step": CARD_STEP[name]}
        if isinstance(c, dict):
            st = c.get("status")
            item["status"] = st if st in CARD_STATUS else "not_checked"
            for key in ("message", "action"):
                if isinstance(c.get(key), str) and c[key].strip():
                    item[key] = c[key].strip()[:200]
            nums = c.get("numbers")
            if isinstance(nums, dict):
                clean = {}
                for k, v in list(nums.items())[:CARD_MAX_NUMBERS]:
                    v = _card_number(v)
                    if v is not None and isinstance(k, str) and len(k) <= 40:
                        clean[k] = v
                if clean:
                    item["numbers"] = clean
        checks[name] = item
        counts[item["status"]] += 1
    look = counts["warn"] + counts["bad"]
    summary = "All good" if not look else f"{look} thing{'s' if look != 1 else ''} to look at"
    unchecked = counts["not_checked"] + counts["dark"]
    if unchecked:
        summary += f" ({unchecked} not checked" + (f", {counts['dark']} too dark" if counts["dark"] else "") + ")"
    return {"checks": checks, "counts": counts, "to_look_at": look, "summary": summary}


def lock_exposure_time(cur_us, cur_gain, target_us, max_gain: float = FLICKER_MAX_GAIN) -> dict:
    """Lock the exposure time at ``target_us`` (a whole number of light-flicker periods) and keep
    the picture as bright as it is now at ``cur_us`` / ``cur_gain`` by scaling the analogue gain
    (brightness ~ exposure time x gain). The gain stays within 1-max_gain; ``brightness_ratio``
    < 1 / > 1 says the picture gets darker / brighter because the gain hit a limit."""
    target = int(round(float(target_us)))
    if not (100 <= target <= 1_000_000):
        raise ValueError("exposure_time_us must be 100-1000000 µs")
    try:
        cur_us = float(cur_us)
        cur_gain = float(cur_gain)
    except (TypeError, ValueError):
        cur_us, cur_gain = float(target), 1.0
    if not (cur_us > 0 and math.isfinite(cur_us)):
        cur_us = float(target)
    if not (cur_gain >= 1.0 and math.isfinite(cur_gain)):
        cur_gain = 1.0
    want = cur_us * cur_gain / target
    gain = min(float(max_gain), max(1.0, want))
    return {"exposure_time_us": target, "analogue_gain": round(gain, 4),
            "brightness_ratio": round(gain / want, 3) if want > 0 else 1.0,
            "from": {"exposure_time_us": int(round(cur_us)), "analogue_gain": round(cur_gain, 4)}}


def flicker_period_patch(cam: dict, period):
    """camera.auto_adjust.bounded_exposure.flicker_period_us to set (int), or None when not given
    or this build has no auto-adjust exposure block. Raises ValueError for a bad value."""
    aa = (cam or {}).get("auto_adjust")
    if period in (None, "") or not isinstance(aa, dict) or not isinstance(aa.get("bounded_exposure"), dict):
        return None
    period = int(round(float(period)))
    if not (0 <= period <= 1_000_000):
        raise ValueError("flicker_period_us must be 0-1000000")
    return period


def build_report(cfg: dict, status: dict, features: dict, results: dict, extra=None) -> dict:
    """The setup_report.json document (no secrets)."""
    cam = cfg.get("camera") or {}
    doc = {
        "trellis_setup_report": 1,
        "software_version": __version__,
        "written_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "written_local": datetime.now().astimezone().isoformat(timespec="seconds"),
        "camera_id": cfg.get("camera_id"),
        "experiment": cfg.get("experiment"),
        "tray_roi": cfg.get("tray_roi"),
        "features": {k: v for k, v in features.items() if k != "heights"},
        "steps": results or {},
        "settings": {
            "camera": cam,
            "schedule": cfg.get("schedule"),
            "storage": cfg.get("storage"),
        },
        "status": {k: status.get(k) for k in ("timezone", "utc_offset", "time_synced", "rtc_present", "mock",
                                              "storage_medium", "disk_free_mb", "capture_count")},
    }
    if extra:
        doc.update(extra)
    return scrub_secrets(doc)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(s):
    """'2026-12-14T08:00:00Z' / with offset -> epoch seconds (None if empty). Raises ValueError."""
    if s in (None, ""):
        return None
    txt = str(s).strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(txt)
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive = Pi local time
    return dt.timestamp()


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# --------------------------------------------------------------------------- delayed start


class StartTimer:
    """Enables the schedule at a set time ("start at" in the wizard). Re-armed at service start
    from experiment.start_utc while the schedule is still off."""

    def __init__(self, service):
        self.service = service
        self._timer = None
        self._lock = threading.Lock()
        self.when = None

    def arm(self, when: float) -> None:
        self.cancel()
        delay = max(0.0, when - time.time())
        with self._lock:
            self.when = when
            self._timer = threading.Timer(delay, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def cancel(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer, self.when = None, None

    def _fire(self) -> None:
        with self._lock:
            self._timer, self.when = None, None
        try:
            self.service.update_config({"schedule": {"enabled": True}})
            _log(self.service, {"step": "start", "action": "scheduled_start", "result": "ok"})
        except Exception:  # pragma: no cover - the service logs the reason
            _log(self.service, {"step": "start", "action": "scheduled_start", "result": "warn",
                                "summary": "could not enable the schedule at the planned start"})


def _log(service, details: dict) -> None:
    fn = getattr(service, "log_event", None)
    if callable(fn):
        try:
            fn("setup", scrub_secrets(details))
        except Exception:
            pass


# --------------------------------------------------------------------------- blueprint


def make_blueprint(service) -> Blueprint:
    bp = Blueprint("setup_wizard", __name__)
    timer = StartTimer(service)
    bp.start_timer = timer  # for tests / shutdown

    # Re-arm a pending "start at" after a restart.
    try:
        cfg0 = service.cfg
        exp0 = cfg0.get("experiment") or {}
        when0 = parse_iso_utc(exp0.get("start_utc"))
        if (cfg0.get("setup_completed") and when0 and when0 > time.time()
                and not cfg0["schedule"]["enabled"]):
            timer.arm(when0)
    except Exception:
        pass

    def ok(payload=None, status=200):
        resp = jsonify(scrub_secrets(dict(payload or {}, ok=True)))
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def err(msg, status=400):
        resp = jsonify({"ok": False, "error": str(msg)})
        resp.status_code = status
        return resp

    def body() -> dict:
        b = request.get_json(silent=True)
        return b if isinstance(b, dict) else {}

    def status() -> dict:
        try:
            return dict(service.status())
        except Exception as e:  # pragma: no cover
            return {"error": str(e)}

    def features(st=None, cfg=None):
        rules = list(current_app.url_map.iter_rules())
        return detect_features(st if st is not None else status(), cfg if cfg is not None else service.cfg,
                               service, rules)

    def has_key(cfg, key) -> bool:
        return key in cfg

    def apply(patch: dict) -> dict:
        return service.update_config(patch)

    def target_medium(st: dict, cfg: dict) -> dict:
        """Free space + floor of where photos will go (USB stick if usable, else SD)."""
        sto = st.get("storage") if isinstance(st.get("storage"), dict) else None
        if sto:
            active = sto.get("active")
            usb = sto.get("usb") or {}
            if active == "usb" or (usb and usb.get("mounted") and usb.get("free_mb") is not None):
                return {"medium": "usb", "free_mb": usb.get("free_mb"), "floor_mb": usb.get("min_free_mb",
                        cfg["storage"]["min_free_mb"]), "label": usb.get("label"), "size_mb": usb.get("size_mb")}
            sd = sto.get("sd") or {}
            return {"medium": "sd", "free_mb": sd.get("free_mb", st.get("disk_free_mb")),
                    "floor_mb": sd.get("min_free_mb", cfg["storage"]["min_free_mb"])}
        return {"medium": "sd", "free_mb": st.get("disk_free_mb"), "floor_mb": cfg["storage"]["min_free_mb"]}

    def last_jpeg_mb(st: dict):
        se = st.get("storage_estimate") or {}
        lc = st.get("last_capture")
        # storage_estimate.jpeg_mb is the real size when there is a last capture, else a guess.
        if lc and isinstance(se.get("jpeg_mb"), (int, float)):
            return float(se["jpeg_mb"]), (cfg_quality(service.cfg))
        return None, None

    def cfg_quality(cfg):
        return cfg["camera"]["jpeg_quality"]

    def plan_from(doc: dict, st: dict, cfg: dict) -> dict:
        cam = cfg["camera"]
        q = int(doc.get("jpeg_quality", cam["jpeg_quality"]))
        res = cam["resolution"]
        real, real_q = last_jpeg_mb(st)
        jpeg = jpeg_mb_for(res, q)
        if real and real_q:
            jpeg = round(real * jpeg_mb_for(res, q) / jpeg_mb_for(res, real_q), 2)
        raw = cam.get("raw") or {}
        raw_on = bool(doc.get("raw_enabled", raw.get("enabled", False)))
        try:
            from .capture import raw_size_mb

            raw_mb = raw_size_mb(res)
        except Exception:
            raw_mb = round(res[0] * res[1] * 2.0 / 1e6, 1)
        tgt = target_medium(st, cfg)
        sched = cfg["schedule"]
        plan = storage_plan(
            tgt.get("free_mb"), tgt.get("floor_mb") or 0,
            days=doc.get("days", (cfg.get("experiment") or {}).get("planned_days", DEFAULT_DAYS)),
            interval_s=doc.get("interval_seconds", sched["interval_seconds"]),
            active_hours=doc.get("active_hours", sched.get("active_hours")),
            jpeg_mb=jpeg, raw_enabled=raw_on, raw_mb=raw_mb,
            raw_every_n=doc.get("raw_every_n", raw.get("every_n", 1)))
        plan["medium"] = tgt
        return plan

    # ------------------------------------------------------------------ page

    @bp.get("/setup")
    def setup_page():
        resp = Response(render_template("setup.html", version=__version__))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @bp.get("/setup/setup.js")
    def setup_js():
        resp = send_from_directory(STATIC_DIR, "setup.js", mimetype="application/javascript", max_age=0)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ------------------------------------------------------------------ state

    @bp.get("/api/setup/state")
    def state():
        st = status()
        cfg = service.cfg
        feats = features(st, cfg)
        report = None
        try:
            p = _report_dir(service) / REPORT_NAME
            if p.is_file():
                report = json.loads(p.read_text(encoding="utf-8"))
                report = {"written_utc": report.get("written_utc"), "camera_id": report.get("camera_id"),
                          "experiment": report.get("experiment")}
        except (OSError, ValueError):
            report = None
        return ok({
            "features": feats,
            "status": st,
            "config": {k: cfg.get(k) for k in ("camera_id", "schedule", "camera", "storage", "experiment",
                                               "tray_roi", "setup_completed")},
            "config_keys": {"experiment": has_key(cfg, "experiment"), "tray_roi": has_key(cfg, "tray_roi"),
                            "setup_completed": has_key(cfg, "setup_completed")},
            "rtc": rtc_info(st),
            "limits": {"camera_id_max": LABEL_MAX_ID, "name_max": MAX_NAME, "notes_max": MAX_NOTES},
            "previous_report": report,
            "start_pending_utc": _iso(timer.when) if timer.when else None,
            "steps": list(STEPS),
        })

    @bp.post("/api/setup/step")
    def step():
        """Log one wizard step result: {step, result: ok|warn|skipped|info, summary, values}."""
        b = body()
        name = b.get("step")
        result = b.get("result", "info")
        if name not in STEPS:
            return err(f"unknown step {name!r}")
        if result not in RESULTS:
            return err(f"result must be one of {', '.join(RESULTS)}")
        details = {"step": name, "result": result, "summary": str(b.get("summary") or "")[:300]}
        if isinstance(b.get("values"), dict):
            details["values"] = b["values"]
        _log(service, details)
        return ok({"logged": details})

    # ------------------------------------------------------------------ step 2: experiment

    @bp.post("/api/setup/experiment")
    def experiment():
        b = body()
        try:
            cid = validate_camera_id(b.get("camera_id"))
            exp = validate_experiment(b)
        except ValueError as e:
            return err(e)
        cfg = service.cfg
        patch = {"camera_id": cid}
        if has_key(cfg, "experiment"):
            patch["experiment"] = exp
        try:
            new = apply(patch)
        except ValueError as e:
            return err(e)
        _log(service, {"step": "experiment", "result": "ok", "values": dict(exp, camera_id=cid)})
        return ok({"camera_id": new.get("camera_id"), "experiment": new.get("experiment", exp),
                   "stored": "config" if has_key(cfg, "experiment") else "report_only"})

    # ------------------------------------------------------------------ step 3/8/9: storage plan

    @bp.post("/api/setup/estimate")
    def estimate():
        b = body()
        try:
            plan = plan_from(b, status(), service.cfg)
        except (TypeError, ValueError, KeyError) as e:
            return err(f"cannot estimate: {e}")
        return ok({"plan": plan})

    # ------------------------------------------------------------------ step 4: framing

    @bp.post("/api/setup/tray_roi")
    def tray_roi():
        b = body()
        try:
            pts = validate_tray_roi(b.get("roi"))
        except ValueError as e:
            return err(e)
        cfg = service.cfg
        geo = tray_geometry(pts, _frame_aspect(cfg)) if pts else None
        stored = "report_only"
        if has_key(cfg, "tray_roi"):
            try:
                apply({"tray_roi": pts})
                stored = "config"
            except ValueError as e:
                return err(e)
        _log(service, {"step": "framing", "action": "tray_roi", "result": "ok" if (geo or {}).get("level_ok", True) else "warn",
                       "values": {"tray_roi": pts, "geometry": geo}})
        return ok({"tray_roi": pts, "geometry": geo, "stored": stored})

    @bp.get("/api/setup/optics")
    def optics_get():
        """Frame size, mm/px, pixels per seedling and target sizes at a camera height
        (?height_mm=&lens_mm=; defaults: the stored height, else the sensor's typical height)."""
        cfg = service.cfg
        exp = cfg.get("experiment") or {}
        variant = features(cfg=cfg).get("variant")
        if variant not in SENSOR_PX:
            variant = "wide"  # unknown / mock sensor: the prototype camera
        h = request.args.get("height_mm") or exp.get("camera_height_mm") or default_height_mm(variant)
        lens = request.args.get("lens_mm") or exp.get("lens_focal_mm")
        try:
            v = validate_camera_height({"camera_height_mm": h, "lens_focal_mm": lens if variant == "hq" else None})
        except ValueError as e:
            return err(e)
        return ok({"optics": optics(variant, v["camera_height_mm"], v["lens_focal_mm"]),
                   "stored": {"camera_height_mm": exp.get("camera_height_mm"),
                              "lens_focal_mm": exp.get("lens_focal_mm")}})

    @bp.post("/api/setup/camera_height")
    def camera_height():
        """Store the camera-to-soil distance (and the HQ lens focal length) as
        experiment.camera_height_mm / experiment.lens_focal_mm for the desktop analysis."""
        try:
            v = validate_camera_height(body())
        except ValueError as e:
            return err(e)
        cfg = service.cfg
        variant = features(cfg=cfg).get("variant")
        if variant != "hq":
            v["lens_focal_mm"] = None  # the Camera Module 3 lens is fixed
        stored = "report_only"
        if has_key(cfg, "experiment"):
            try:
                apply({"experiment": v})
                stored = "config"
            except ValueError as e:
                return err(e)
        opt = optics(variant if variant in SENSOR_PX else "wide", v["camera_height_mm"], v["lens_focal_mm"]) \
            if v["camera_height_mm"] else None
        _log(service, {"step": "framing", "action": "camera_height", "result": "ok",
                       "values": dict(v, mm_per_px=(opt or {}).get("mm_per_px"))})
        return ok(dict(v, optics=opt, stored=stored))

    @bp.post("/api/setup/orientation")
    def orientation():
        """{"rotate180": true|false}: both flips on/off together (never one), outline rotated with it."""
        b = body()
        if not isinstance(b.get("rotate180"), bool):
            return err("rotate180 (true/false) required")
        cfg = service.cfg
        want = b["rotate180"]
        cur = bool(cfg["camera"]["hflip"]) and bool(cfg["camera"]["vflip"])
        patch = {"camera": {"hflip": want, "vflip": want}}
        if has_key(cfg, "tray_roi") and cfg.get("tray_roi") and want != cur:
            patch["tray_roi"] = rotate_roi_180(cfg["tray_roi"])
        try:
            new = apply(patch)
        except ValueError as e:
            return err(e)
        _log(service, {"step": "framing", "action": "orientation", "result": "ok",
                       "values": {"hflip": want, "vflip": want}})
        return ok({"hflip": new["camera"]["hflip"], "vflip": new["camera"]["vflip"], "tray_roi": new.get("tray_roi")})

    # ------------------------------------------------------------------ step 5: focus

    @bp.get("/api/setup/sharpness")
    def sharpness():
        try:
            jpeg, md = service.camera.focus_crop(640, 360)
        except Exception as e:
            return err(f"Focus crop failed: {e}", 503)
        md = md or {}
        return ok({"sharpness": sharpness_of_jpeg(jpeg), "fom": md.get("FocusFoM"),
                   "lens_position": md.get("LensPosition")})

    @bp.post("/api/setup/focus")
    def focus():
        """{"action": "auto"} = one autofocus cycle, then lock (AF cameras).
        {"action": "lens", "lens_position": d} = manual lens position (dioptres), locked."""
        b = body()
        action = b.get("action")
        try:
            if action == "auto":
                cfg = service.calibrate(parts=["focus"])
                cal = cfg.get("calibration") or {}
                res = "ok" if cal.get("af_success") is not False else "warn"
                _log(service, {"step": "focus", "action": "autofocus", "result": res,
                               "values": {"lens_position": cfg["camera"]["focus"]["lens_position"],
                                          "af_success": cal.get("af_success"), "focus_fom": cal.get("focus_fom")}})
                return ok({"focus": cfg["camera"]["focus"], "calibration": cal})
            if action == "lens":
                lp = float(b.get("lens_position"))
                if not (0.0 <= lp <= 15.0) or not math.isfinite(lp):
                    return err("lens_position must be 0-15 dioptres")
                cfg = apply({"camera": {"focus": {"mode": "manual", "lens_position": round(lp, 3)}}})
                return ok({"focus": cfg["camera"]["focus"]})
        except (TypeError, ValueError) as e:
            return err(e)
        except Exception as e:
            return err(f"Focus failed: {e}", 500)
        return err("action must be 'auto' or 'lens'")

    # ------------------------------------------------------------------ step 6: lights / dark-skip

    @bp.post("/api/setup/light")
    def light():
        """Measure the light now (no photo saved): {"phase": "on"|"off"}."""
        phase = body().get("phase")
        if phase not in ("on", "off"):
            return err("phase must be 'on' or 'off'")
        try:
            st = service.preview_stats()
        except Exception as e:
            return err(f"Light measurement failed: {e}", 503)
        md = st.get("metadata") or {}
        reading = {"phase": phase, "brightness": st.get("MeanBrightness"), "lux": md.get("Lux"),
                   "exposure_time_us": md.get("ExposureTime"), "analogue_gain": md.get("AnalogueGain"),
                   "exposure_mode": service.cfg["camera"]["exposure"]["mode"],
                   "timestamp_utc": st.get("timestamp_utc")}
        _log(service, {"step": "lights", "action": f"measure_{phase}", "result": "info", "values": reading})
        return ok({"reading": reading})

    @bp.post("/api/setup/dark_skip")
    def dark_skip():
        """{"on": reading, "off": reading|null, "apply": bool, "active_hours": [..]|null|absent}."""
        b = body()
        cfg = service.cfg
        try:
            res = dark_thresholds(b.get("on") or {}, b.get("off"), cfg["schedule"]["skip_dark"])
        except ValueError as e:
            return err(e)
        patch = {}
        if b.get("apply"):
            patch["schedule"] = {"skip_dark": {"enabled": True, "min_brightness": res["min_brightness"],
                                               "min_lux": res["min_lux"]}}
        if "active_hours" in b:
            patch.setdefault("schedule", {})["active_hours"] = b.get("active_hours") or None
        if patch:
            try:
                apply(patch)
            except ValueError as e:
                return err(e)
        _log(service, {"step": "lights", "action": "dark_skip", "result": "ok" if res["ok"] else "warn",
                       "values": {"on": b.get("on"), "off": b.get("off"), "thresholds": res,
                                  "applied": bool(b.get("apply")), "active_hours": b.get("active_hours")}})
        return ok({"thresholds": res, "applied": bool(b.get("apply")),
                   "skip_dark": service.cfg["schedule"]["skip_dark"],
                   "active_hours": service.cfg["schedule"]["active_hours"]})

    # ------------------------------------------------------------------ step 7: colour & exposure

    @bp.post("/api/setup/colour")
    def colour():
        """One tap: set colour (white balance) + exposure and lock them, then check clipping."""
        b = body()
        feats = features()
        method = feats.get("one_tap")
        route = feats.get("one_tap_route")
        try:
            if not method and route:
                # the auto-adjust HTTP API, called in-process
                with current_app.test_client() as c:
                    r = c.post(route, json={"card": bool(b.get("card"))})
                    result = r.get_json(silent=True) or {}
                if r.status_code >= 400:
                    return err(result.get("error") or f"Set colour & lock failed (HTTP {r.status_code})", r.status_code)
                how = f"auto_adjust:{route}"
            elif method:
                fn = getattr(service, method)
                try:
                    result = fn(card=bool(b.get("card")))
                except TypeError:
                    result = fn()
                how = f"auto_adjust:{method}"
            else:
                result = service.calibrate(parts=["exposure", "white_balance"])
                how = "calibrate"
        except ValueError as e:
            return err(e)
        except Exception as e:
            return err(f"Setting colour failed: {e}", 500)
        cal = (result or {}).get("calibration") if isinstance(result, dict) else None
        # A flicker-safe exposure time from the lights step wins over the one auto-exposure just
        # picked: keep the time, scale the gain so the brightness stays the same.
        safe = None
        if b.get("exposure_time_us") not in (None, ""):
            try:
                cam0 = service.cfg["camera"]
                e0 = cam0["exposure"]
                safe = lock_exposure_time(e0.get("exposure_time_us"), e0.get("analogue_gain"),
                                          b.get("exposure_time_us"))
                patch = {"camera": {"exposure": {"mode": "manual", "exposure_time_us": safe["exposure_time_us"],
                                                 "analogue_gain": safe["analogue_gain"]}}}
                period = flicker_period_patch(cam0, b.get("flicker_period_us"))
                if period is not None:
                    patch["camera"]["auto_adjust"] = {"bounded_exposure": {"flicker_period_us": period}}
                    safe["flicker_period_us"] = period
                apply(patch)
            except (TypeError, ValueError) as e:
                return err(e)
        check = None
        try:
            stats = service.preview_stats()
            check = {"warning": stats.get("warning"), "ClippedHighPct": stats.get("ClippedHighPct"),
                     "ClippedLowPct": stats.get("ClippedLowPct"), "Histogram": stats.get("Histogram"),
                     "MeanBrightness": stats.get("MeanBrightness"), "metadata": stats.get("metadata")}
        except Exception as e:
            check = {"warning": f"Exposure check failed: {e}"}
        cam = service.cfg["camera"]
        settled = (cal or {}).get("settled")
        good = not check.get("warning") and settled is not False and not (cal or {}).get("warning")
        _log(service, {"step": "colour", "action": "set_colour_lock", "result": "ok" if good else "warn",
                       "values": {"method": how, "card": bool(b.get("card")), "settled": settled,
                                  "referenced": (cal or {}).get("referenced"),
                                  "exposure": cam["exposure"], "white_balance": cam["white_balance"],
                                  "clipped_high_pct": check.get("ClippedHighPct"),
                                  "clipped_low_pct": check.get("ClippedLowPct"), "flicker_safe": safe}})
        return ok({"method": how, "calibration": cal, "check": check, "exposure": cam["exposure"],
                   "white_balance": cam["white_balance"], "good": good, "flicker_safe": safe})

    @bp.post("/api/setup/exposure")
    def exposure_lock():
        """{"exposure_time_us": n}: lock the exposure at a flicker-safe time (lights step), the gain
        scaled from the current exposure so the picture stays as bright. Step 7's "Set colour &
        lock" keeps this time (the page sends it again)."""
        b = body()
        cam = service.cfg["camera"]
        cur_us, cur_gain = cam["exposure"]["exposure_time_us"], cam["exposure"]["analogue_gain"]
        if cam["exposure"]["mode"] != "manual":
            try:  # auto exposure: what the camera uses right now
                md = (service.preview_stats() or {}).get("metadata") or {}
                cur_us = md.get("ExposureTime") or cur_us
                cur_gain = md.get("AnalogueGain") or cur_gain
            except Exception:
                pass
        try:
            safe = lock_exposure_time(cur_us, cur_gain, b.get("exposure_time_us"))
            patch = {"camera": {"exposure": {"mode": "manual", "exposure_time_us": safe["exposure_time_us"],
                                             "analogue_gain": safe["analogue_gain"]}}}
            # Later automatic exposure changes (daily / bounded auto-adjust) keep whole flicker
            # periods too: autoadjust rounds exposure times down to multiples of this.
            period = flicker_period_patch(cam, b.get("flicker_period_us"))
            if period is not None:
                patch["camera"]["auto_adjust"] = {"bounded_exposure": {"flicker_period_us": period}}
                safe["flicker_period_us"] = period
            apply(patch)
        except (TypeError, ValueError) as e:
            return err(e)
        _log(service, {"step": "lights", "action": "flicker_safe_exposure", "result": "ok", "values": safe})
        return ok({"exposure": service.cfg["camera"]["exposure"], "flicker_safe": safe})

    @bp.post("/api/setup/colour_mode")
    def colour_mode():
        """{"mode": "locked" | "daily" | "reference"} for changing light (needs auto-adjust except 'locked')."""
        mode = body().get("mode")
        if mode not in ("locked", "daily", "reference"):
            return err("mode must be locked, daily or reference")
        cfg = service.cfg
        aa = cfg["camera"].get("auto_adjust")
        if not isinstance(aa, dict):
            if mode != "locked":
                return err("This camera's software has no auto-adjust modes yet; only 'locked' is available")
            _log(service, {"step": "colour", "action": "mode", "result": "ok", "values": {"mode": "locked"}})
            return ok({"mode": "locked", "stored": "implicit"})
        if mode == "reference" and not aa.get("reference_roi"):
            return err("Reference mode needs a grey-card area (reference ROI): set it in Settings first")
        patch = {"locked": {"white_balance": "locked", "exposure": "locked"},
                 "daily": {"white_balance": "daily", "exposure": "daily"},
                 "reference": {"white_balance": "reference", "exposure": "locked"}}[mode]
        try:
            apply({"camera": {"auto_adjust": patch}})
        except ValueError as e:
            return err(e)
        _log(service, {"step": "colour", "action": "mode", "result": "ok", "values": dict(patch, mode=mode)})
        return ok({"mode": mode, "auto_adjust": service.cfg["camera"].get("auto_adjust"), "stored": "config"})

    # ------------------------------------------------------------------ steps 8/9: plain settings

    ALLOWED = {
        "camera": {"averaging": {"frames"}, "raw": {"enabled", "every_n"}, "jpeg_quality": None},
        "schedule": {"interval_seconds": None, "active_hours": None},
    }

    def _allowed(patch, spec, path=""):
        for k, v in patch.items():
            if k not in spec:
                raise ValueError(f"setting '{path}{k}' cannot be changed from the wizard")
            sub = spec[k]
            if isinstance(sub, dict):
                if not isinstance(v, dict):
                    raise ValueError(f"'{path}{k}' must be an object")
                _allowed(v, sub, f"{path}{k}.")
            elif isinstance(sub, set):
                if not isinstance(v, dict) or not set(v) <= sub:
                    raise ValueError(f"'{path}{k}': only {', '.join(sorted(sub))}")

    @bp.post("/api/setup/apply")
    def apply_settings():
        """{"step": "quality"|"schedule", "patch": {...}} - limited to image-quality and schedule keys."""
        b = body()
        name, patch = b.get("step"), b.get("patch")
        if name not in STEPS or not isinstance(patch, dict):
            return err("step and patch required")
        try:
            _allowed(patch, ALLOWED)
            new = apply(patch)
        except ValueError as e:
            return err(e)
        _log(service, {"step": name, "action": "apply", "result": "ok", "values": patch})
        return ok({"config": {k: new.get(k) for k in ("camera", "schedule")}})

    # ------------------------------------------------------------------ step 10: test + start

    @bp.post("/api/setup/test_capture")
    def test_capture():
        t_arrival = time.time()  # compare the phone clock before the (possibly slow) capture
        phone_ms = body().get("phone_epoch_ms")
        try:
            rec = service.capture_now(trigger="manual")
        except Exception as e:
            return err(f"Test capture failed: {e}", 500)
        try:
            from .web import _decorate_record

            rec = _decorate_record(rec)
        except Exception:
            pass
        st = status()
        cfg = service.cfg
        feats = features(st, cfg)
        drift = None
        try:
            if phone_ms is not None:
                drift = float(phone_ms) / 1000.0 - t_arrival
        except (TypeError, ValueError):
            drift = None
        items = checklist(rec or {}, cfg, st, feats, drift)
        all_ok = all(i["ok"] for i in items)
        md = (rec or {}).get("metadata") or {}
        _log(service, {"step": "start", "action": "test_capture", "result": "ok" if all_ok else "warn",
                       "values": {"file": (rec or {}).get("file"), "checks": {i["id"]: i["ok"] for i in items},
                                  "exposure_time_us": md.get("ExposureTime"), "analogue_gain": md.get("AnalogueGain"),
                                  "lens_position": md.get("LensPosition")}})
        return ok({"record": rec, "checklist": items, "all_ok": all_ok,
                   "brightness": (st.get("last_light") or {}).get("brightness"),
                   "storage_medium": (rec or {}).get("stored_on") or st.get("storage_medium") or "sd"})

    @bp.post("/api/setup/finish")
    def finish():
        """{"start": "now"|"at"|"later", "start_at": ISO, "results": {step: {...}}} -> schedule on,
        setup_completed true, setup_report.json written."""
        b = body()
        start = b.get("start", "now")
        if start not in ("now", "at", "later"):
            return err("start must be now, at or later")
        when = None
        if start == "at":
            try:
                when = parse_iso_utc(b.get("start_at"))
            except (TypeError, ValueError):
                return err("start_at: invalid date/time")
            if when is None or when <= time.time():
                return err("start_at must be in the future")
            if when > time.time() + 30 * 86400:
                return err("start_at: at most 30 days ahead")
        cfg = service.cfg
        patch = {"schedule": {"enabled": start == "now"}}
        if has_key(cfg, "setup_completed"):
            patch["setup_completed"] = True
        if has_key(cfg, "experiment"):
            exp = dict(cfg.get("experiment") or {})
            exp["setup_utc"] = _iso(time.time())
            exp["start_utc"] = _iso(when) if when else (_iso(time.time()) if start == "now" else None)
            patch["experiment"] = exp
        try:
            apply(patch)
        except ValueError as e:
            return err(e)
        if when:
            timer.arm(when)
        else:
            timer.cancel()
        st = status()
        cfg = service.cfg
        feats = features(st, cfg)
        results = b.get("results") if isinstance(b.get("results"), dict) else {}
        extra = {"start": {"mode": start, "start_utc": _iso(when) if when else (_iso(time.time()) if start == "now" else None)}}
        card = validate_report_card(b.get("report_card"))
        if card is not None:
            extra["quality_report"] = card
        baseline = _sharpness_baseline(service)
        if baseline is not None:
            extra["sharpness_baseline"] = baseline
        report = build_report(cfg, st, feats, results, extra=extra)
        paths = []
        for d in _report_dirs(service):
            try:
                _write_json_atomic(d / REPORT_NAME, report)
                paths.append(str(d / REPORT_NAME))
            except OSError as e:
                current_app.logger.error("writing %s failed: %s", d / REPORT_NAME, e)
        counts = {}
        for r in results.values():
            if isinstance(r, dict):
                counts[r.get("result", "info")] = counts.get(r.get("result", "info"), 0) + 1
        if card is not None:
            _log(service, {"step": "start", "action": "report_card", "result": "ok" if not card["to_look_at"] else "warn",
                           "summary": card["summary"],
                           "values": {k: v["status"] for k, v in card["checks"].items()}})
        set_base = getattr(service, "set_sharpness_baseline", None)
        if callable(set_base):
            try:  # the drift alert compares the run's photos with this (and re-anchors on them)
                set_base(baseline)
            except Exception:
                current_app.logger.exception("storing the sharpness baseline failed")
        _log(service, {"step": "start", "action": "finish", "result": "ok", "values": {
            "start": start, "start_utc": report["start"]["start_utc"], "report": paths, "results": counts}})
        return ok({"report_paths": paths, "start": report["start"], "schedule_enabled": cfg["schedule"]["enabled"],
                   "setup_completed": cfg.get("setup_completed", True), "report": report,
                   "quality_report": card})

    @bp.get("/api/setup/report")
    def report():
        p = _report_dir(service) / REPORT_NAME
        if not p.is_file():
            return err("no setup report yet", 404)
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return err(f"cannot read report: {e}", 500)
        return ok({"report": doc})

    return bp


def _sharpness_baseline(service):
    """Zone sharpness of a preview frame at the photos' thumbnail width (what the drift alert in
    capture.py measures on each saved photo's thumbnail), or None if the camera can't give one."""
    try:
        from .capture import frame_sharpness

        tw = int(service.cfg["storage"]["thumbnail_width"])
        img, _md = service.camera.preview_image(tw)
        res = frame_sharpness(img, width=tw)
        if res is None:
            return None
        return dict(res, source="preview", width=tw, timestamp_utc=_iso(time.time()))
    except Exception:
        return None


def _report_dir(service) -> Path:
    try:
        d = getattr(service, "active_dir", None)
        if d:
            return Path(d)
    except Exception:
        pass
    return Path(service.data_dir)


def _report_dirs(service) -> list:
    """Where setup_report.json goes: next to events.csv (USB stick or SD), plus the SD data dir."""
    out = [_report_dir(service)]
    sd = Path(service.data_dir)
    if sd not in out:
        out.append(sd)
    return out


def experiment_running(cfg: dict, status: dict, now: float | None = None) -> bool:
    """An experiment is running when the wizard has been completed ("Start experiment") AND the
    schedule is on, or a "start at" time is still pending. Photos taken by the default install
    schedule before the wizard was ever completed don't count as an experiment."""
    if not cfg.get("setup_completed"):
        return False
    if status.get("enabled"):
        return True
    when = parse_iso_utc((cfg.get("experiment") or {}).get("start_utc"))
    return bool(when and when > (time.time() if now is None else now))


def should_redirect(cfg: dict, status: dict, now: float | None = None) -> bool:
    """Redirect a browser from / to /setup whenever no experiment is running (never set up, or
    the schedule is paused / the experiment ended). /?nosetup=1 (the wizard's "Expert mode"
    link) always opens the camera page."""
    if "setup_completed" not in cfg:  # older software without the wizard keys
        return False
    return not experiment_running(cfg, status, now)
