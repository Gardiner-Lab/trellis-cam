"""Distance and resolution: the camera may hang 0.35-2 m above the tray (CM3 Wide prototype, HQ +
8/12/16 mm production), so everything that used to be a fixed pixel count is derived from mm/px.

* :func:`resolve_scale` -- the base (soil-level) mm/px of a frame: the trellis_calib profile, else
  the dashboard's ``scale.json``, else the optics (camera height + focal length / CM3 field of view).
* :func:`tray_roi` -- the tray outline stored by the camera's setup wizard (fractions of the frame).
* thresholds in mm / mm^2 converted to pixels (minimum plant area, morphology, tracking gate).
* :func:`plan_tiles` -- how to tile a region so a 1 cm seedling keeps >= 40 px at SAM's input.
* :func:`resolution_flag` / :func:`low_resolution_warning` -- the low-resolution guard.

See docs/research/MOUNTING_DISTANCE.md for the numbers behind the defaults.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np

# -- defaults (justified in README "Distance and resolution") -----------------------------------
SEEDLING_MM = 10.0          # the reference seedling: 1 cm across
PX_RELIABLE = 40            # px across a plant: reliable outlines (SAM rule of thumb)
PX_BLOCKY = 20              # 20-40 px: found, blocky outlines
PX_COUNT = 10               # 10-20 px: count only; < 10 px: too small
# Smallest plant kept. A 1 mm^2 speck must be out, a 3 mm seedling (two cotyledons, 2.5-4 mm^2) in.
# Tight masks (SAM): a 1 mm^2 speck is <= ~1.3 mm^2 after pixelisation -> 2.0 mm^2.
# Colour masks carry a ~1 px JPEG chroma halo: a 1 mm^2 speck measures up to ~2.0 mm^2 at 0.19 mm/px
# (35 cm Wide / HQ + 12 mm at 1.5 m) while a 3 mm seedling measures >= 4 mm^2 -> 2.5 mm^2.
MIN_AREA_MM2 = 2.0
MIN_AREA_MM2_COLOR = 2.5
MIN_AREA_PX_FLOOR = 4       # never fewer pixels than this, whatever the scale (noise)
OPEN_MM = 0.4               # colour backend opening radius (= the old 2 px at 0.19-0.2 mm/px)
CLOSE_MM = 0.6              # colour backend closing radius (= the old 3 px)
GATE_MM = 11.0              # tracking gate without a layout (= the old 60 px at 35 cm with the Wide)
GATE_PITCH_FRAC = 0.4       # tracking gate as a fraction of the cell pitch when a layout is known
LEGACY_GATE_PX = 60.0
TRAY_MM = (530.0, 270.0)    # a standard seedling tray (expected size for tray detection)
TRAY_MIN_FRAC = 0.15        # detect_tray's old minimum (fraction of the frame)
TRAY_MIN_FRAC_FLOOR = 0.005  # absolute floor (the setup wizard's MIN_TRAY_AREA)
ROI_MARGIN = 0.05           # crop margin around the tray outline (fraction of its size)
ROI_MARGIN_PX = 16
MAX_TILES = 16              # SAM tiles per frame at most (time: ~2 s each on a GTX 1650)

# optics (same numbers as the setup wizard, device/trellis_cam/setup_wizard.py)
CM3_FOV_DEG = {"wide": (102.0, 67.0), "standard": (66.0, 41.0)}
SENSOR_WIDTH_MM = {"cm3": 6.451, "hq": 6.287}
HQ_LENS_BANDS = ((700, 6), (1150, 8), (1700, 12), (3000, 16))  # (up to D mm, HQ lens mm)


# ---------------------------------------------------------------------------------------------
# scale


def variant_for(size) -> str:
    """Camera family from the frame's aspect ratio: 4:3 = HQ (4056 x 3040), else CM3 (16:9)."""
    w, h = size
    return "hq" if abs(w / float(h) - 4 / 3.0) < 0.05 else "cm3"


def optics_mm_per_px(size, camera_height_mm: float, focal_mm: Optional[float] = None,
                     sensor_width_mm: Optional[float] = None) -> Optional[Tuple[float, str]]:
    """Soil-level mm/px from the optics. With a focal length: pinhole D * sensor_w / (f * W).
    Without one, a 16:9 frame is taken to be the CM3 Wide (the prototype; 102 deg horizontal field of
    view including its barrel distortion, as in the setup wizard). -> (mm/px, model) or None."""
    if not camera_height_mm or camera_height_mm <= 0 or not size or not size[0]:
        return None
    W = float(size[0])
    var = variant_for(size)
    if focal_mm:
        sw = sensor_width_mm or SENSOR_WIDTH_MM[var]
        return camera_height_mm * sw / (focal_mm * W), f"pinhole f={focal_mm:g} mm, sensor {sw:g} mm"
    if var == "cm3":
        fov = CM3_FOV_DEG["wide"][0]
        return 2 * camera_height_mm * math.tan(math.radians(fov / 2)) / W, "CM3 Wide field of view (102 deg)"
    return None  # HQ without a lens focal length: unknown


def profile_mm_per_px(prof, size) -> Optional[float]:
    """Soil-level mm/px of a trellis_calib profile (two-height model at h = 0 when valid, else the
    scale step's own value), rescaled to ``size``. None if the profile has no scale step or another
    aspect ratio."""
    if prof is None or not prof.has("scale"):
        return None
    hm = (prof.step("scale") or {}).get("height_model") or {}
    try:
        return prof.mm_per_px(0.0 if hm.get("valid") else None, size)
    except ValueError:
        return None


def resolve_scale(data_dir, frame_size, profile=None, camera_height_mm=None, focal_mm=None,
                  sensor_width_mm=None, log: Callable[[str], None] = print) -> dict:
    """Base mm/px for a dataset's frames: the calibration profile, else scale.json, else the optics
    (camera height from --camera-height-mm / heights settings / the setup wizard, focal length from
    --focal-mm / heights settings / ``experiment.lens_focal_mm``). Always returns a dict;
    ``mm_per_px`` is None when nothing is known. ``camera_height_mm`` is attached when known (used
    for the lens suggestion of the low-resolution warning)."""
    from . import heights as Hm
    from .measure import load_scale
    settings = Hm.read_settings(data_dir)
    D, d_src = None, None
    if camera_height_mm:
        D, d_src = float(camera_height_mm), "--camera-height-mm"
    elif settings.get("camera_height_mm"):
        D, d_src = float(settings["camera_height_mm"]), "heights settings.json"
    else:
        found = Hm.setup_camera_height(data_dir)
        if found:
            D, d_src = found
    extra = {"camera_height_mm": D} if D else {}
    v = profile_mm_per_px(profile, frame_size)
    if v:
        return dict({"mm_per_px": v, "source": "trellis_calib profile",
                     "profile": str(getattr(profile, "path", "") or "")}, **extra)
    sj = load_scale(data_dir, frame_size)
    if sj:
        return dict(sj, **extra)
    if not D:
        return {"mm_per_px": None, "source": None}
    f = focal_mm or settings.get("focal_mm")
    if not f:
        found = Hm.setup_value(data_dir, ("lens_focal_mm",))
        f = found[0] if found else None
    sw = sensor_width_mm or settings.get("sensor_width_mm")
    got = optics_mm_per_px(frame_size, D, f, sw)
    if got is None:
        log(f"scale: camera height {D:g} mm is known but not the lens focal length (HQ camera): pass "
            "--focal-mm, or measure the scale (dashboard) / calibrate with trellis_calib")
        return {"mm_per_px": None, "source": None, "camera_height_mm": D}
    return {"mm_per_px": got[0], "source": f"optics ({got[1]}; camera height {D:g} mm from {d_src})",
            "camera_height_mm": D, "focal_mm": f}


# ---------------------------------------------------------------------------------------------
# tray outline


def _accept_roi(v):
    if isinstance(v, dict):
        v = v.get("corners")
    try:
        a = np.array(v, np.float64)
    except (TypeError, ValueError):
        return None
    if a.shape != (4, 2) or not np.isfinite(a).all() or a.min() < -0.001 or a.max() > 1.001:
        return None
    return np.clip(a, 0, 1).tolist()


def tray_roi(data_dir) -> Optional[Tuple[List[List[float]], str]]:
    """The tray outline from the setup wizard (``tray_roi``: 4 corners TL, TR, BR, BL as fractions of
    the frame) in events.csv / config.yaml. -> (corners, source) or None."""
    from .heights import setup_value
    return setup_value(data_dir, ("tray_roi",), _accept_roi)


def roi_to_px(roi, size) -> np.ndarray:
    w, h = size
    return np.array(roi, np.float64) * np.array([w, h], np.float64)


def quad_area(c) -> float:
    c = np.asarray(c, np.float64).reshape(4, 2)
    x, y = c[:, 0], c[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def crop_box(corners, size, margin: float = ROI_MARGIN, margin_px: int = ROI_MARGIN_PX):
    """Axis-aligned crop (x0, y0, x1, y1) around a quad, grown by ``margin`` of its size."""
    W, H = size
    c = np.asarray(corners, np.float64).reshape(4, 2)
    x0, y0 = c.min(axis=0)
    x1, y1 = c.max(axis=0)
    mx = max(margin_px, margin * (x1 - x0))
    my = max(margin_px, margin * (y1 - y0))
    box = (int(max(0, math.floor(x0 - mx))), int(max(0, math.floor(y0 - my))),
           int(min(W, math.ceil(x1 + mx))), int(min(H, math.ceil(y1 + my))))
    if box[2] - box[0] < 8 or box[3] - box[1] < 8:
        return (0, 0, W, H)
    return box


def tray_min_frac(size, mm_per_px: Optional[float], tray_mm=TRAY_MM) -> Optional[float]:
    """Minimum tray area (fraction of the frame) for detect_tray, scaled with the expected tray size:
    a quarter of a standard tray's area (half its size each way), between 0.5 % and the old 15 %.
    None when the scale is unknown."""
    if not mm_per_px:
        return None
    W, H = size
    expected = (tray_mm[0] / mm_per_px) * (tray_mm[1] / mm_per_px) / float(W * H)
    return float(min(TRAY_MIN_FRAC, max(TRAY_MIN_FRAC_FLOOR, 0.25 * expected)))


# ---------------------------------------------------------------------------------------------
# thresholds


def mm2_to_px(area_mm2: float, mm_per_px: float) -> int:
    return max(MIN_AREA_PX_FLOOR, int(round(area_mm2 / (mm_per_px * mm_per_px))))


def mm_to_px(length_mm: float, mm_per_px: float) -> int:
    return int(round(length_mm / mm_per_px))


def px_per_seedling(mm_per_px: Optional[float], seedling_mm: float = SEEDLING_MM) -> Optional[float]:
    return seedling_mm / mm_per_px if mm_per_px else None


def resolution_flag(px_across: Optional[float]) -> str:
    """ok (>= 40 px across), blocky (20-40), count_only (10-20), too_small (< 10); '' if unknown."""
    if px_across is None or not math.isfinite(px_across):
        return ""
    if px_across >= PX_RELIABLE:
        return "ok"
    if px_across >= PX_BLOCKY:
        return "blocky"
    if px_across >= PX_COUNT:
        return "count_only"
    return "too_small"


def plant_flag(p: dict, input_scale: Optional[float] = None) -> str:
    """resolution_flag of one plant record: its own size in pixels (longest side of its rotated
    bounding box, ``span_px``; else the larger bbox side) at the segmenter's input scale."""
    if p.get("resolution_flag"):
        return p["resolution_flag"]
    span = p.get("span_px")
    if span is None:
        bb = p.get("bbox") or []
        span = max(bb[2], bb[3]) if len(bb) == 4 else None
    if span is None:
        return ""
    return resolution_flag(float(span) * (input_scale if input_scale else 1.0))


# ---------------------------------------------------------------------------------------------
# SAM tiling


def plan_tiles(w: int, h: int, mm_per_px: Optional[float], input_px: int, overlap: float = 0.15,
               goal_px: float = PX_RELIABLE, seedling_mm: float = SEEDLING_MM,
               max_tiles: int = MAX_TILES) -> dict:
    """Tiles (rows, cols) for a w x h region so that a ``seedling_mm`` seedling keeps ``goal_px``
    at the model's ``input_px`` input (or full resolution when the photo itself has fewer).
    Without a scale: the old heuristic (~2048 px tiles). -> {"rows", "cols", "reason", ...}."""
    if not mm_per_px:
        rows, cols = max(1, round(h / 2048)), max(1, round(w / 2048))
        return {"rows": rows, "cols": cols, "reason": "no scale: ~2048 px tiles"}
    full = seedling_mm / mm_per_px
    need = min(1.0, goal_px / full)  # the input scale we need (1 = full resolution)

    def n(side):
        if side * need <= input_px:
            return 1
        return int(math.ceil(side * (1 + 2 * overlap) * need / input_px))
    rows, cols = n(h), n(w)
    capped = False
    while rows * cols > max_tiles:
        capped = True
        if rows >= cols and rows > 1:
            rows -= 1
        else:
            cols -= 1
    reason = ("one pass is enough" if rows * cols == 1 else
              f"{full:.0f} px per {seedling_mm:g} mm at full resolution; goal {goal_px:g} px at the model input")
    if capped:
        reason += f" (capped at {max_tiles} tiles)"
    return {"rows": rows, "cols": cols, "reason": reason, "need_scale": round(need, 4), "capped": capped}


def input_scale(boxes: Sequence[Tuple[int, int, int, int]], input_px: int) -> float:
    """Smallest model-input / region scale over the regions (the model sees each region resized
    so its long side is ``input_px``)."""
    s = 1.0
    for x0, y0, x1, y1 in boxes:
        s = min(s, input_px / float(max(1, x1 - x0, y1 - y0)))
    return s


# ---------------------------------------------------------------------------------------------
# low-resolution guard


def suggest_hq_lens(camera_height_mm: float) -> int:
    for up_to, lens in HQ_LENS_BANDS:
        if camera_height_mm <= up_to:
            return lens
    return HQ_LENS_BANDS[-1][1]


def summarize(scale: dict, px_cm_effective: Optional[float], input_scale_: Optional[float] = None,
              backend: str = "", tiles=None) -> dict:
    """The ``resolution`` block of run.json, with a warning when < 20 px per 1 cm seedling."""
    mmpx = scale.get("mm_per_px")
    full = px_per_seedling(mmpx)
    out = {"mm_per_px": round(mmpx, 5) if mmpx else None, "scale_source": scale.get("source"),
           "px_per_cm_full": round(full, 1) if full else None,
           "px_per_cm_effective": round(px_cm_effective, 1) if px_cm_effective else None,
           "input_scale": round(input_scale_, 4) if input_scale_ else None,
           "flag_1cm": resolution_flag(px_cm_effective) if px_cm_effective else "",
           "reliable_from_cm": round(PX_RELIABLE * (SEEDLING_MM / px_cm_effective) / 10.0, 1)
           if px_cm_effective else None,
           "warning": None}
    if tiles is not None:
        out["tiles"] = tiles
    if not mmpx:
        out["warning"] = ("scale unknown: minimum areas and the tracking gate are in pixels and the "
                          "low-resolution check is off (measure the scale, calibrate, or pass --camera-height-mm)")
        return out
    if px_cm_effective and px_cm_effective < PX_BLOCKY:
        x_cm = out["reliable_from_cm"]
        if full and full >= PX_BLOCKY:
            hint = ("the photo has enough pixels but the model input is downscaled: use --tile auto "
                    "(and keep the tray crop on)")
        else:
            D = scale.get("camera_height_mm")
            if D:
                lens = suggest_hq_lens(D)
                lower = D * (full or px_cm_effective) / PX_RELIABLE
                hint = (f"consider the HQ camera + {lens} mm lens, or a lower mount "
                        f"(about {lower / 1000:.2f} m or less with this camera)")
            else:
                hint = "consider the HQ camera with a longer lens (8/12/16 mm by height), or a lower mount"
        out["warning"] = (f"seedlings below {x_cm:g} cm can't be measured reliably at this height/lens "
                          f"({px_cm_effective:.0f} px per 1 cm seedling at the segmenter's input); {hint}")
    return out


# ---------------------------------------------------------------------------------------------
# undistorted masks -> the original photo (dashboard display)


def labels_to_original(lab: np.ndarray, prof, full_size) -> np.ndarray:
    """A label image made on undistorted frames (``full_size`` = (W, H) of those frames; ``lab`` may
    be a downscaled copy) -> the same labels in the original photo's geometry, at ``lab``'s size,
    so they line up with the photo the dashboard shows. Nearest-neighbour (labels stay labels)."""
    import cv2
    h, w = lab.shape[:2]
    W, H = full_size
    sx, sy = W / float(w), H / float(h)
    xx, yy = np.meshgrid(np.arange(w, dtype=np.float64), np.arange(h, dtype=np.float64))
    pts = np.stack([(xx + 0.5) * sx - 0.5, (yy + 0.5) * sy - 0.5], axis=-1).reshape(-1, 2)
    und = np.asarray(prof.undistort_points(pts, (W, H)), np.float64).reshape(h, w, 2)
    mx = ((und[..., 0] + 0.5) / sx - 0.5).astype(np.float32)
    my = ((und[..., 1] + 0.5) / sy - 0.5).astype(np.float32)
    return cv2.remap(lab, mx, my, interpolation=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
