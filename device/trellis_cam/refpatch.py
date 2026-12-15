"""Find and measure a neutral (grey or white) white-balance reference patch in a frame.

Self-contained: numpy only, plus OpenCV's ``cv2.aruco`` when it is installed (optional; on the Pi
``sudo apt install python3-opencv``). Python 3.9 compatible. Nothing here talks to the camera or
changes settings: callers (``autoadjust``) decide what to do with the numbers.

Three ways to find the patch (``find_reference`` tries them in this order with ``mode="auto"``):

``markers``  The 3D-printed holder (``hardware/grey_card_holder``) carries two ArUco 4x4 markers
             (``DICT_4X4_50``, 30 mm black square) left and right of the card window. The marker ID
             says which insert it is and where the window lies, so the patch is found even if the
             tray moved or rotated. Needs ``cv2.aruco``. One visible marker is enough.
``roi``      A user-drawn region (``hint_roi``, fractions ``[x0, y0, x1, y1]`` like
             ``camera.auto_adjust.reference_roi``): the largest uniform, bright, fairly neutral
             area inside it. Pure numpy. If nothing stands out, the inset ROI itself is measured.
``centre``   No markers, no ROI: a card held in view for one shot (the one-tap "Set colour &
             lock"). The largest uniform, bright, fairly neutral area near the image centre.

Patch statistics (``measure_patch``) are computed on a robust inner region: the quad is inset,
clipped pixels are excluded per pixel, glare (much brighter), shadows (much darker) and foreign
colours (a leaf, soil splash) are rejected as outliers, and the rest is averaged with a 10 % trimmed
mean in linear light. The result carries a ``quality`` (``good`` | ``marginal`` | ``bad``) and
``usable`` flag; skip readings that are not usable.

White references (white PTFE tape, a white card) are supported: clipped pixels are dropped, and a
channel that is clipped in most of the patch is reported in ``clipped_channels``; the gains that
depend on it come back as ``None`` and the reading is not usable (lower the exposure, or angle /
shade the white reference).

API
---
``find_reference(img_rgb, hint_roi=None, *, mode="auto", full_res=None, ...) -> PatchResult``
    ``img_rgb``: HxWx3 RGB array (uint8 sRGB as from the lores/thumbnail stream, uint16, or float
    0-1) or a PIL image. Designed for the 1280x720 live-view frame (well under 50 ms on a Pi 5 for
    the numpy paths; marker detection adds OpenCV's ArUco time). Pass the full-resolution frame as
    ``full_res`` to measure the patch there (geometry is found on ``img_rgb`` and scaled).
``measure_patch(img_rgb, roi, *, inset=0.12, ...) -> PatchStats``
    ``roi``: fractional box ``[x0, y0, x1, y1]`` (all values <= 1), pixel box, or a 4x2 quad of
    pixel corners (any rotation).
``neutral_gains(stats, current_gains=None) -> (r_gain, b_gain)``
    Linear-light correction factors G/R and G/B that make the patch neutral. With
    ``current_gains=(red, blue)`` (the ColourGains the frame was taken with) the new absolute
    ColourGains are returned instead. ``None`` for a gain that cannot be computed.
``PatchStats.to_dict()`` has the keys ``autoadjust.patch_stats`` produces (``valid``, ``reason``,
``mean_rgb``, ``linear_rgb``, ``clipped_pct``, ``r_over_g``, ``b_over_g``, ``error_pct``,
``pixels``), so it can be fed to ``autoadjust.WhiteBalanceController.update`` unchanged.

Marker IDs: ``id = 10 * holder + 2 * insert_type + side`` (side 0 = left, 1 = right of the window;
insert types: 0 ``card85`` credit-card size 85.6 x 54-55, 1 ``tile50`` 50 x 50 tile, 2 ``card4x6``
4 x 6 in, 3 ``ptfe_tab`` printed tab wrapped in PTFE tape (white), 4 ``mini109`` 109 x 63.5
"mini" card such as the Calibrite ColorChecker Gray Balance Mini). Geometry is in ``LAYOUTS`` and
must match ``hardware/grey_card_holder/holder.scad`` (``build.py`` writes ``layout.json`` from its
echo output and a test compares them).

Command line (debugging): ``python -m trellis_cam.refpatch photo.jpg [--roi x0 y0 x1 y1]``.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import asdict, dataclass, field

import numpy as np

try:  # optional
    import cv2  # type: ignore

    _HAVE_ARUCO = hasattr(cv2, "aruco")
except Exception:  # pragma: no cover - depends on the machine
    cv2 = None
    _HAVE_ARUCO = False

# ---------------------------------------------------------------------------
# holder geometry (mm). Layout coordinates: origin = centre of the visible card window, x to the
# right, y DOWN (towards the holder's open front edge), viewed from above with the mount tongue
# at the top. Each marker is drawn upright with its top edge towards the tongue.

ARUCO_DICT = "DICT_4X4_50"
MARKER_MM = 30.0  # black square incl. the 1-module black border (6 x 5 mm modules)
STICKER_MM = 40.0  # with a 5 mm white quiet zone

LAYOUTS = {
    # name: type index, visible window w x h, marker centre (+-x, y), white reference?
    # (window = card - 3.6 mm wide, card - 2 mm deep; marker x = card_w / 2 + 25.2; see holder.scad)
    "card85": {"type": 0, "window": (82.0, 53.0), "marker_xy": (68.0, 1.7), "white": False},
    "tile50": {"type": 1, "window": (46.4, 48.0), "marker_xy": (50.2, 1.7), "white": False},
    "card4x6": {"type": 2, "window": (98.0, 150.4), "marker_xy": (76.0, 1.7), "white": False},
    "ptfe_tab": {"type": 3, "window": (82.0, 53.0), "marker_xy": (68.0, 1.7), "white": True},
    "mini109": {"type": 4, "window": (105.4, 61.5), "marker_xy": (79.7, 1.7), "white": False},
}
IDS_PER_HOLDER = 10  # marker id = 10 * holder + 2 * type + side  (DICT_4X4_50: holders 0-4)
_TYPE_NAMES = {v["type"]: k for k, v in LAYOUTS.items()}

# ---------------------------------------------------------------------------
# thresholds

MIN_PIXELS = 64  # fewer measured pixels than this -> bad
SMALL_PIXELS = 400  # fewer -> marginal ("small")
MIN_LEVEL = 20.0  # lowest channel mean (sRGB 0-255) below this -> too dark
CLIP_LEVEL_8BIT = 250  # same as autoadjust.CLIP_LEVEL
CLIPPED_MARGINAL_PCT = 1.0
CHANNEL_CLIPPED_BAD_PCT = 50.0  # a channel clipped in more of the patch than this is unusable
GLARE_FACTOR = 1.25  # linear luma above median x this = glare / specular
SHADOW_FACTOR = 0.75  # linear luma below median x this = shadow / dark occluder
CHROMA_MIN_DEV = 0.06  # log-chroma distance always tolerated
GLARE_MARGINAL_PCT, GLARE_BAD_PCT = 2.0, 25.0
OCCLUDED_MARGINAL_PCT, OCCLUDED_BAD_PCT = 5.0, 35.0
MIN_INLIER_PCT = 50.0
UNIFORMITY_MARGINAL_PCT, UNIFORMITY_BAD_PCT = 10.0, 20.0
CHROMA_SPREAD_MARGINAL_PCT, CHROMA_SPREAD_BAD_PCT = 3.0, 8.0
NOISE_MARGINAL = 0.08  # luma std / mean (linear)
PAPER_CHROMA_BAD = 0.4  # log-chroma distance patch vs sticker paper: beyond this the "patch" is
#                         not the card (fully covered by a leaf). Paper is only roughly neutral.
TRIM = 0.10
DEFAULT_INSET = 0.12

# region search (roi / centre modes)
WORK_WIDTH = 640  # the frame is subsampled to <= this width for the search
CELL = 4  # cell size in subsampled pixels
MIN_CELLS = 12
GREEN_LOG = 0.35  # G above both R and B by > ~40 % (linear) = plant, not a reference
HALF_RES_MIN_SIDE = 20  # px: trust half-size marker detection only for markers this big there
MIN_MARKER_SIDE_PX = 16  # smallest marker side searched for (~2.7 px per module; camera far away)


# ---------------------------------------------------------------------------
# results


@dataclass
class PatchStats:
    usable: bool = False
    quality: str = "bad"  # good | marginal | bad
    reason: str | None = None  # why bad (or the first warning when marginal)
    flags: list = field(default_factory=list)
    pixels: int = 0  # pixels inside the inset region
    inlier_pct: float = 0.0  # used for the mean after outlier rejection
    mean_rgb: list | None = None  # trimmed mean of the input values, scaled to 0-255
    std_rgb: list | None = None
    linear_rgb: list | None = None  # trimmed mean in linear light, 0-1
    r_over_g: float | None = None
    b_over_g: float | None = None
    error_pct: float | None = None  # max(|R/G-1|, |B/G-1|) x 100, as autoadjust.neutral_error
    level: float | None = None  # mean luma, sRGB 0-255
    headroom_ev: float | None = None  # stops until the brightest channel mean reaches clipping
    white: bool = False  # looks like a white reference (bright, little headroom)
    clipped_pct: float = 0.0  # pixels with any channel clipped
    channel_clipped_pct: list | None = None  # per channel R, G, B
    clipped_channels: list = field(default_factory=list)  # channels unusable because of clipping
    glare_pct: float = 0.0
    shadow_pct: float = 0.0
    occluded_pct: float = 0.0  # shadow + foreign colour (leaf, soil)
    uniformity_pct: float = 0.0  # luma range over a 3 x 3 block grid / median
    chroma_spread_pct: float = 0.0  # largest block chroma deviation (mixed light)
    noise_pct: float = 0.0

    @property
    def valid(self) -> bool:
        return self.usable

    def to_dict(self) -> dict:
        d = asdict(self)
        d["valid"] = self.usable
        return d


@dataclass
class PatchResult:
    found: bool = False
    method: str | None = None  # markers | roi | roi_direct | centre
    reason: str | None = None
    quad: list | None = None  # 4 x [x, y] pixel corners in img_rgb (TL, TR, BR, BL)
    roi: list | None = None  # fractional bounding box [x0, y0, x1, y1] (reference_roi format)
    image_size: list | None = None  # [w, h] of img_rgb
    marker_ids: list = field(default_factory=list)
    insert: str | None = None  # layout name when found by markers
    holder: int | None = None
    px_per_mm: float | None = None  # at the card, when found by markers
    measured_on: str = "input"  # input | full_res
    full_res_quad: list | None = None
    paper_chroma_dev: float | None = None  # patch vs marker-paper chroma (markers only)
    stats: PatchStats | None = None
    elapsed_ms: float = 0.0

    @property
    def usable(self) -> bool:
        return bool(self.found and self.stats is not None and self.stats.usable)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["stats"] = self.stats.to_dict() if self.stats is not None else None
        d["usable"] = self.usable
        return d


# ---------------------------------------------------------------------------
# helpers


def aruco_available() -> bool:
    """True when cv2.aruco can be used for marker detection."""
    return bool(_HAVE_ARUCO)


def _as_array(img):
    if isinstance(img, np.ndarray):
        a = img
    else:  # PIL
        if getattr(img, "mode", "RGB") != "RGB":
            img = img.convert("RGB")
        a = np.asarray(img)
    if a.ndim != 3 or a.shape[2] < 3:
        raise ValueError("expected an HxWx3 RGB image")
    return a[..., :3]


def _max_value(a) -> float:
    if a.dtype == np.uint8:
        return 255.0
    if a.dtype == np.uint16:
        return 65535.0
    return 1.0


_SRGB_LUT = None


def _srgb_to_linear_arr(x):
    """sRGB 0-1 -> linear 0-1 (vectorised)."""
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(v: float) -> float:
    v = min(max(float(v), 0.0), 1.0)
    s = v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
    return s * 255.0


def _to_linear(pix, max_value: float, encoding: str):
    """N x 3 raw values -> linear 0-1 float64."""
    global _SRGB_LUT
    if encoding == "linear":
        return pix.astype(np.float64) / max_value
    if pix.dtype == np.uint8:
        if _SRGB_LUT is None:
            _SRGB_LUT = _srgb_to_linear_arr(np.arange(256) / 255.0)
        return _SRGB_LUT[pix]
    return _srgb_to_linear_arr(pix.astype(np.float64) / max_value)


def _quad_from_roi(roi, w: int, h: int):
    """Fraction box / pixel box / 4x2 quad -> 4x2 float quad (TL, TR, BR, BL) in pixels."""
    r = np.asarray(roi, dtype=np.float64)
    if r.shape == (4, 2):
        return r
    if r.shape != (4,):
        raise ValueError("roi must be [x0, y0, x1, y1] or 4 x [x, y] corners")
    x0, y0, x1, y1 = (float(v) for v in r)
    if max(abs(x0), abs(y0), abs(x1), abs(y1)) <= 1.0:
        x0, x1, y0, y1 = x0 * w, x1 * w, y0 * h, y1 * h
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float64)


def _order_quad(q):
    """Order 4 points TL, TR, BR, BL (clockwise in image coordinates, starting top-left)."""
    q = np.asarray(q, dtype=np.float64)
    c = q.mean(axis=0)
    ang = np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0])
    q = q[np.argsort(ang)]  # -pi..pi: starts roughly at the left/top
    start = int(np.argmin(q[:, 0] + q[:, 1]))
    return np.roll(q, -start, axis=0)


def _inset_quad(q, inset: float):
    """Shrink a quad towards its centre in its own (bilinear) coordinates."""
    if inset <= 0:
        return q
    i = float(min(max(inset, 0.0), 0.45))

    def bil(u, v):
        return ((1 - u) * (1 - v)) * q[0] + (u * (1 - v)) * q[1] + (u * v) * q[2] + ((1 - u) * v) * q[3]

    return np.array([bil(i, i), bil(1 - i, i), bil(1 - i, 1 - i), bil(i, 1 - i)])


def _quad_mask(q, x0: int, y0: int, w: int, h: int, step: int = 1):
    """Boolean mask (on a grid of the box sampled every ``step`` px) of points inside a convex quad,
    plus the grid's (u, v) quad coordinates (affine approximation)."""
    ys = y0 + np.arange(0, h, step) + 0.5
    xs = x0 + np.arange(0, w, step) + 0.5
    X, Y = np.meshgrid(xs, ys)
    inside = None
    sign = None
    for k in range(4):
        a, b = q[k], q[(k + 1) % 4]
        cr = (b[0] - a[0]) * (Y - a[1]) - (b[1] - a[1]) * (X - a[0])
        if sign is None:
            # orientation of the quad
            area2 = sum(q[j][0] * q[(j + 1) % 4][1] - q[(j + 1) % 4][0] * q[j][1] for j in range(4))
            sign = 1.0 if area2 > 0 else -1.0
        m = (cr * sign) >= 0
        inside = m if inside is None else (inside & m)
    e1, e2 = q[1] - q[0], q[3] - q[0]
    det = e1[0] * e2[1] - e1[1] * e2[0]
    if abs(det) < 1e-9:
        return inside, None, None
    dx, dy = X - q[0][0], Y - q[0][1]
    u = (dx * e2[1] - dy * e2[0]) / det
    v = (e1[0] * dy - e1[1] * dx) / det
    return inside, u, v


# ---------------------------------------------------------------------------
# measurement


def measure_patch(img_rgb, roi, *, inset: float = DEFAULT_INSET, encoding: str = "srgb",
                  clip_level: float | None = None, max_pixels: int = 60000) -> PatchStats:
    """Robust statistics of the reference patch inside ``roi`` (see the module docstring)."""
    a = _as_array(img_rgb)
    H, W = a.shape[:2]
    maxv = _max_value(a)
    if clip_level is None:
        clip_level = CLIP_LEVEL_8BIT / 255.0 * maxv if encoding == "srgb" else 0.98 * maxv
    q = _inset_quad(_quad_from_roi(roi, W, H), inset)
    st = PatchStats()
    bx0 = int(max(0, math.floor(q[:, 0].min())))
    by0 = int(max(0, math.floor(q[:, 1].min())))
    bx1 = int(min(W, math.ceil(q[:, 0].max())))
    by1 = int(min(H, math.ceil(q[:, 1].max())))
    if bx1 <= bx0 or by1 <= by0:
        st.reason = "patch outside the image"
        return st
    area = (bx1 - bx0) * (by1 - by0)
    step = max(1, int(math.ceil(math.sqrt(area / float(max_pixels)))))
    inside, u, v = _quad_mask(q, bx0, by0, bx1 - bx0, by1 - by0, step)
    crop = a[by0:by1:step, bx0:bx1:step]
    inside = inside[: crop.shape[0], : crop.shape[1]]
    pix = crop[inside]
    n = int(pix.shape[0])
    st.pixels = n
    if n < MIN_PIXELS:
        st.reason = f"patch too small ({n} px)"
        return st
    if u is not None:
        u = u[: crop.shape[0], : crop.shape[1]][inside]
        v = v[: crop.shape[0], : crop.shape[1]][inside]

    clipped_px = pix >= clip_level
    ch_clip = clipped_px.mean(axis=0) * 100.0
    any_clip = clipped_px.any(axis=1)
    st.clipped_pct = round(float(any_clip.mean() * 100.0), 3)
    st.channel_clipped_pct = [round(float(x), 3) for x in ch_clip]
    st.clipped_channels = [nm for nm, p in zip("rgb", ch_clip) if p > CHANNEL_CLIPPED_BAD_PCT]

    lin = _to_linear(pix, maxv, encoding)
    eps = 1e-6
    Y = lin @ np.array([0.2126, 0.7152, 0.0722])
    lr = np.log((lin[:, 0] + eps) / (lin[:, 1] + eps))
    lb = np.log((lin[:, 2] + eps) / (lin[:, 1] + eps))

    ref = ~any_clip if (~any_clip).sum() >= MIN_PIXELS else np.ones(n, bool)
    medY = float(np.median(Y[ref]))
    mr, mb = float(np.median(lr[ref])), float(np.median(lb[ref]))
    dc = np.hypot(lr - mr, lb - mb)
    mad = float(np.median(dc[ref])) * 1.4826
    chroma_lim = max(CHROMA_MIN_DEV, 5.0 * mad)
    if medY <= 0:
        st.reason = "patch is black"
        return st
    # Clipped pixels count as glare only when most of the patch is not clipped (a specular spot);
    # a mostly clipped white patch is reported as clipping instead.
    glare = (Y > medY * GLARE_FACTOR) & ~any_clip
    if any_clip.mean() < 0.5:
        glare |= any_clip
    shadow = (Y < medY * SHADOW_FACTOR)
    foreign = (dc > chroma_lim) & ~glare
    occl = shadow | foreign
    inl = ~(glare | occl | any_clip)
    st.glare_pct = round(float(glare.mean() * 100.0), 2)
    st.shadow_pct = round(float(shadow.mean() * 100.0), 2)
    st.occluded_pct = round(float(occl.mean() * 100.0), 2)
    st.inlier_pct = round(float(inl.mean() * 100.0), 2)
    ni = int(inl.sum())

    use = inl if ni >= MIN_PIXELS else (~any_clip if (~any_clip).sum() >= MIN_PIXELS else np.ones(n, bool))
    Yi = Y[use]
    if Yi.size >= 10 and TRIM > 0:
        lo, hi = np.quantile(Yi, [TRIM, 1.0 - TRIM])
        keep = (Yi >= lo) & (Yi <= hi)
        if keep.sum() >= max(8, MIN_PIXELS // 2):
            sel = np.flatnonzero(use)[keep]
        else:
            sel = np.flatnonzero(use)
    else:
        sel = np.flatnonzero(use)
    lin_m = lin[sel].mean(axis=0)
    raw_m = pix[sel].astype(np.float64).mean(axis=0) * (255.0 / maxv)
    raw_s = pix[sel].astype(np.float64).std(axis=0) * (255.0 / maxv)
    st.linear_rgb = [round(float(x), 6) for x in lin_m]
    st.mean_rgb = [round(float(x), 2) for x in raw_m]
    st.std_rgb = [round(float(x), 2) for x in raw_s]
    ym = float(lin_m @ np.array([0.2126, 0.7152, 0.0722]))
    st.level = round(_linear_to_srgb(ym), 1)
    st.noise_pct = round(float(Y[sel].std() / max(ym, 1e-9) * 100.0), 2)
    clip_lin = (clip_level / maxv if encoding == "linear"
                else float(_srgb_to_linear_arr(np.array(clip_level / maxv))))
    st.headroom_ev = round(math.log2(clip_lin / max(float(lin_m.max()), 1e-9)), 2)
    st.white = bool(st.level > 200 or st.headroom_ev < 0.5)
    r, g, b = (float(x) for x in lin_m)
    if r > 0 and g > 0 and b > 0:
        st.r_over_g, st.b_over_g = round(r / g, 4), round(b / g, 4)
        st.error_pct = round(max(abs(r / g - 1.0), abs(b / g - 1.0)) * 100.0, 2)

    # spatial uniformity on a 3 x 3 grid in the quad's own coordinates
    if u is not None:
        bi = np.clip((u * 3).astype(int), 0, 2) * 3 + np.clip((v * 3).astype(int), 0, 2)
        okp = ~any_clip & ~(glare & ~shadow) & ~foreign
        ys, crs, cbs = [], [], []
        for k in range(9):
            m = okp & (bi == k)
            if m.sum() >= 5:
                ys.append(float(np.mean(Y[m])))
                crs.append(float(np.mean(lr[m])))
                cbs.append(float(np.mean(lb[m])))
        if len(ys) >= 3:
            st.uniformity_pct = round((max(ys) - min(ys)) / max(float(np.median(ys)), 1e-9) * 100.0, 2)
            mr2, mb2 = float(np.median(crs)), float(np.median(cbs))
            st.chroma_spread_pct = round(max(math.hypot(c1 - mr2, c2 - mb2) for c1, c2 in zip(crs, cbs)) * 100.0, 2)

    # quality
    bad, warn = [], []
    if st.clipped_channels:
        bad.append(f"channel(s) {','.join(st.clipped_channels).upper()} clipped in most of the patch"
                   " - lower the exposure, or angle/shade the white reference")
    if raw_m.min() < MIN_LEVEL:
        bad.append(f"patch too dark (lowest channel {raw_m.min():.0f}/255)")
    if ni < MIN_PIXELS or st.inlier_pct < MIN_INLIER_PCT:
        bad.append(f"only {st.inlier_pct:.0f}% of the patch is clean (glare {st.glare_pct:.0f}%, "
                   f"occluded {st.occluded_pct:.0f}%, clipped {st.clipped_pct:.0f}%)")
    if st.occluded_pct > OCCLUDED_BAD_PCT:
        bad.append(f"patch {st.occluded_pct:.0f}% occluded (leaf, shadow or dirt)")
    elif st.occluded_pct > OCCLUDED_MARGINAL_PCT:
        warn.append("occluded")
    if st.glare_pct > GLARE_BAD_PCT:
        bad.append(f"glare on {st.glare_pct:.0f}% of the patch")
    elif st.glare_pct > GLARE_MARGINAL_PCT:
        warn.append("glare")
    if st.uniformity_pct > UNIFORMITY_BAD_PCT:
        bad.append(f"patch unevenly lit ({st.uniformity_pct:.0f}% across it)")
    elif st.uniformity_pct > UNIFORMITY_MARGINAL_PCT:
        warn.append("nonuniform")
    if st.chroma_spread_pct > CHROMA_SPREAD_BAD_PCT:
        bad.append(f"light colour varies across the patch ({st.chroma_spread_pct:.0f}%): mixed light")
    elif st.chroma_spread_pct > CHROMA_SPREAD_MARGINAL_PCT:
        warn.append("mixed_light")
    if st.clipped_pct > CLIPPED_MARGINAL_PCT and not st.clipped_channels:
        warn.append("clipping")
    if st.noise_pct > NOISE_MARGINAL * 100:
        warn.append("noisy")
    if n < SMALL_PIXELS:
        warn.append("small")
    if st.white:
        warn.append("white_reference")  # informational: watch the headroom
    st.flags = (["bad"] if bad else []) + warn
    if bad:
        st.quality, st.usable, st.reason = "bad", False, bad[0]
    elif [w for w in warn if w != "white_reference"]:
        st.quality, st.usable = "marginal", True
        st.reason = ", ".join(w for w in warn if w != "white_reference")
    else:
        st.quality, st.usable, st.reason = "good", True, None
    return st


def neutral_gains(stats, current_gains=None):
    """(r_gain, b_gain) that make the patch neutral: G/R and G/B in linear light.

    Without ``current_gains`` these are relative correction factors (1.0 = already neutral).
    With ``current_gains=(red, blue)`` (the ColourGains the measured frame was taken with) the
    absolute new ColourGains are returned. A gain is ``None`` when its channels are clipped or
    the patch has no measurement. Accepts a PatchStats or its ``to_dict()``."""
    if stats is None:
        return None, None
    d = stats.to_dict() if hasattr(stats, "to_dict") else dict(stats)
    lin = d.get("linear_rgb")
    if not lin:
        return None, None
    r, g, b = (float(x) for x in lin)
    clipped = set(d.get("clipped_channels") or [])
    rg = None if ("r" in clipped or "g" in clipped or r <= 0 or g <= 0) else g / r
    bg = None if ("b" in clipped or "g" in clipped or b <= 0 or g <= 0) else g / b
    if current_gains is not None:
        rg = None if rg is None else float(current_gains[0]) * rg
        bg = None if bg is None else float(current_gains[1]) * bg
    return (None if rg is None else round(rg, 5)), (None if bg is None else round(bg, 5))


# ---------------------------------------------------------------------------
# markers


def _aruco_dictionary():
    ar = cv2.aruco
    did = getattr(ar, ARUCO_DICT)
    if hasattr(ar, "getPredefinedDictionary"):
        return ar.getPredefinedDictionary(did)
    return ar.Dictionary_get(did)  # OpenCV < 4.7 (Debian Bookworm ships 4.6)


def detect_markers(img_rgb, search_box=None, half: bool = True) -> list:
    """ArUco 4x4 markers -> list of (id, 4x2 corners TL, TR, BR, BL in pixels). [] without cv2.
    ``half``: on frames wider than 800 px try a half-size copy first (faster; falls back)."""
    if not _HAVE_ARUCO:
        return []
    a = _as_array(img_rgb)
    if a.dtype != np.uint8:
        a = (np.clip(a.astype(np.float64) / _max_value(a), 0, 1) * 255).astype(np.uint8)
    H, W = a.shape[:2]
    ox = oy = 0
    if search_box is not None:
        x0, y0, x1, y1 = (int(round(v)) for v in search_box)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 - x0 < 16 or y1 - y0 < 16:
            return []
        a = a[y0:y1, x0:x1]
        ox, oy = x0, y0
    gray = cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_RGB2GRAY)
    out = []
    if half and gray.shape[1] > 800:
        # speed: try a half-size copy first (4x fewer pixels), then refine the corners at full size
        small = cv2.resize(gray, (gray.shape[1] // 2, gray.shape[0] // 2), interpolation=cv2.INTER_AREA)
        found = _aruco_raw(small)
        if found and min(np.linalg.norm(p[1] - p[0]) for _, p in found) >= HALF_RES_MIN_SIDE:
            crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.05)
            for i, pts in found:
                c = (pts * 2.0 + 0.5).astype(np.float32).reshape(-1, 1, 2)
                c = cv2.cornerSubPix(gray, c, (3, 3), (-1, -1), crit)
                out.append((i, c.reshape(4, 2).astype(np.float64) + [ox, oy]))
            return out
    for i, pts in _aruco_raw(gray):
        out.append((i, pts + [ox, oy]))
    return out


def _aruco_raw(gray) -> list:
    ar = cv2.aruco
    d = _aruco_dictionary()
    # OpenCV ignores markers whose perimeter is below 3 % of the larger image side (35 px wide in a
    # 4608 px frame). With the camera 1-2 m above the tray a 30 mm marker is smaller than that:
    # accept markers down to MIN_MARKER_SIDE_PX instead (never stricter than OpenCV's default).
    rate = min(0.03, 4.0 * MIN_MARKER_SIDE_PX / max(1, max(gray.shape[:2])))
    if hasattr(ar, "ArucoDetector"):
        p = ar.DetectorParameters()
        p.cornerRefinementMethod = ar.CORNER_REFINE_SUBPIX
        p.minMarkerPerimeterRate = rate
        corners, ids, _ = ar.ArucoDetector(d, p).detectMarkers(gray)
    else:  # pragma: no cover - old OpenCV (Debian Bookworm: 4.6)
        p = ar.DetectorParameters_create()
        p.cornerRefinementMethod = ar.CORNER_REFINE_SUBPIX
        p.minMarkerPerimeterRate = rate
        corners, ids, _ = ar.detectMarkers(gray, d, parameters=p)
    if ids is None:
        return []
    return [(int(i), np.asarray(c, dtype=np.float64).reshape(4, 2))
            for c, i in zip(corners, np.asarray(ids).ravel())]


def _marker_layout_corners(layout: dict, side: int):
    mx, my = layout["marker_xy"]
    cx = -mx if side == 0 else mx
    s = MARKER_MM / 2.0
    return np.array([[cx - s, my - s], [cx + s, my - s], [cx + s, my + s], [cx - s, my + s]])


def _fit_affine(src, dst):
    """Least-squares 2x3 affine mapping src (N x 2) -> dst (N x 2)."""
    A = np.hstack([src, np.ones((len(src), 1))])
    M, *_ = np.linalg.lstsq(A, dst, rcond=None)
    return M.T  # 2 x 3


def _apply_affine(M, pts):
    pts = np.asarray(pts, dtype=np.float64)
    return pts @ M[:, :2].T + M[:, 2]


def _quad_from_markers(markers: list):
    """Pick the best holder among detected markers -> (quad, info) or (None, reason)."""
    groups = {}
    for mid, pts in markers:
        t = (mid % IDS_PER_HOLDER) // 2
        if t not in _TYPE_NAMES:
            continue
        groups.setdefault((mid // IDS_PER_HOLDER, t), []).append((mid % 2, mid, pts))
    best = None
    for (holder, t), items in groups.items():
        sides = {}
        for side, mid, pts in items:
            sides.setdefault(side, (mid, pts))  # one marker per side
        if best is None or len(sides) > len(best[2]):
            best = (holder, t, sides)
    if best is None:
        return None, "no Trellis holder markers"
    holder, t, sides = best
    lay = LAYOUTS[_TYPE_NAMES[t]]
    src, dst = [], []
    for side, (mid, pts) in sides.items():
        src.append(_marker_layout_corners(lay, side))
        dst.append(pts)
    src, dst = np.vstack(src), np.vstack(dst)
    M = _fit_affine(src, dst)
    if len(sides) == 2:  # consistency: residual of the fit vs marker size
        res = np.abs(_apply_affine(M, src) - dst).max()
        msize = float(np.mean([np.linalg.norm(p[1] - p[0]) for _, p in sides.values()]))
        if res > 0.25 * msize:
            # inconsistent pair (two holders with the same ids?): fall back to the left marker
            side, (mid, pts) = sorted(sides.items())[0]
            sides = {side: (mid, pts)}
            M = _fit_affine(_marker_layout_corners(lay, side), pts)
    ww, wh = lay["window"]
    quad = _apply_affine(M, [[-ww / 2, -wh / 2], [ww / 2, -wh / 2], [ww / 2, wh / 2], [-ww / 2, wh / 2]])
    px_per_mm = math.sqrt(abs(np.linalg.det(M[:, :2])))
    info = {"insert": _TYPE_NAMES[t], "holder": holder,
            "marker_ids": sorted(mid for mid, _ in sides.values()), "px_per_mm": round(px_per_mm, 4),
            "affine": M, "sides": sorted(sides), "layout": lay}
    return quad, info


def _paper_chroma(a, M, lay, sides, encoding: str):
    """Median log-chroma (R/G, B/G) of the white quiet zone around the detected markers, or None."""
    g = np.arange(-19.0, 19.01, 0.75)
    X, Y = np.meshgrid(g, g)
    ring = (np.maximum(np.abs(X), np.abs(Y)) >= 16.5) & (np.maximum(np.abs(X), np.abs(Y)) <= 19.0)
    pts = []
    mx, my = lay["marker_xy"]
    for side in sides:
        cx = -mx if side == 0 else mx
        pts.append(np.stack([X[ring] + cx, Y[ring] + my], axis=1))
    px = _apply_affine(M, np.vstack(pts))
    H, W = a.shape[:2]
    xi, yi = np.floor(px[:, 0]).astype(int), np.floor(px[:, 1]).astype(int)
    ok = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
    if ok.sum() < 20:
        return None
    lin = _to_linear(a[yi[ok], xi[ok]], _max_value(a), encoding)
    lin = lin[(lin.max(axis=1) < 0.97) & (lin.min(axis=1) > 0.002)]
    if lin.shape[0] < 20:
        return None
    return (float(np.median(np.log(lin[:, 0] / lin[:, 1]))), float(np.median(np.log(lin[:, 2] / lin[:, 1]))))


# ---------------------------------------------------------------------------
# region search (numpy)


def _label(mask):
    """4-connected component labels of a 2-D bool mask (run-length union-find; numpy + a short
    Python loop over runs, fast for the ~160 x 90 cell grid). Background = mask.size."""
    h, w = mask.shape
    m8 = np.zeros((h, w + 2), np.int8)
    m8[:, 1:-1] = mask
    d = np.diff(m8, axis=1)
    rs, cs = np.nonzero(d == 1)
    re_, ce = np.nonzero(d == -1)
    parent = list(range(len(rs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    rows = {}
    for k, (r, c0, c1) in enumerate(zip(rs.tolist(), cs.tolist(), ce.tolist())):
        rows.setdefault(r, []).append((c0, c1, k))
    for r, runs in rows.items():
        prev = rows.get(r - 1)
        if not prev:
            continue
        j = 0
        for c0, c1, k in runs:
            while j < len(prev) and prev[j][1] <= c0:
                j += 1
            jj = j
            while jj < len(prev) and prev[jj][0] < c1:
                a_, b_ = find(k), find(prev[jj][2])
                if a_ != b_:
                    parent[max(a_, b_)] = min(a_, b_)
                jj += 1
    lab = np.full((h, w), h * w, dtype=np.int64)
    for k, (r, c0, c1) in enumerate(zip(rs.tolist(), cs.tolist(), ce.tolist())):
        lab[r, c0:c1] = find(k)
    return lab


def _cell_means(x, gh: int, gw: int):
    """Mean over CELL x CELL blocks (x: (gh*CELL) x (gw*CELL) [x C] float32)."""
    if cv2 is not None:
        return cv2.resize(x, (gw, gh), interpolation=cv2.INTER_AREA)
    if x.ndim == 2:
        return x.reshape(gh, CELL, gw, CELL).sum(axis=1).sum(axis=2) / np.float32(CELL * CELL)
    return x.reshape(gh, CELL, gw, CELL, x.shape[2]).sum(axis=1).sum(axis=2) / np.float32(CELL * CELL)


def _search_region(a, box, centre_weight: float, min_level_rel: float = 0.0):
    """Largest uniform, bright, fairly neutral connected region inside ``box`` (pixel x0,y0,x1,y1)
    of image ``a``. -> quad (4 x 2, image pixels) or None."""
    H, W = a.shape[:2]
    x0, y0, x1, y1 = box
    s = max(1, int(math.ceil((x1 - x0) / float(WORK_WIDTH))))
    sub = a[y0:y1:s, x0:x1:s]
    maxv = _max_value(a)
    gh, gw = sub.shape[0] // CELL, sub.shape[1] // CELL
    if gh < 3 or gw < 3:
        return None
    sub = sub[: gh * CELL, : gw * CELL].astype(np.float32)
    if maxv != 255.0:
        sub *= np.float32(255.0 / maxv)
    luma = sub @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    mean, lmean, lsq = _cell_means(sub, gh, gw), None, None
    lmean = _cell_means(luma, gh, gw)
    lsq = _cell_means(luma * luma, gh, gw)
    lstd = np.sqrt(np.maximum(lsq - lmean * lmean, 0.0))
    L = lmean
    valid = (lstd <= 2.5 + 0.035 * L) & (L >= 35.0)
    if valid.sum() < MIN_CELLS:
        return None
    tol = 4.0 + 0.05 * L
    # cells next to a clearly different (but also uniform) cell are boundary: drop them so regions
    # of different colour that touch are not merged
    dr = np.abs(mean[:, :-1] - mean[:, 1:]).max(axis=2) > np.minimum(tol[:, :-1], tol[:, 1:])
    dd = np.abs(mean[:-1, :] - mean[1:, :]).max(axis=2) > np.minimum(tol[:-1, :], tol[1:, :])
    cut = np.zeros_like(valid)
    er, ed = dr & valid[:, :-1] & valid[:, 1:], dd & valid[:-1, :] & valid[1:, :]
    cut[:, :-1] |= er
    cut[:, 1:] |= er
    cut[:-1, :] |= ed
    cut[1:, :] |= ed
    valid = valid & ~cut
    big = gh * gw
    lab = _label(valid)
    # per-region moments (vectorised; there can be many tiny regions)
    yy, xx = np.nonzero(valid)
    ids, inv, counts = np.unique(lab[yy, xx], return_inverse=True, return_counts=True)
    inv = inv.ravel()
    keep = (counts >= MIN_CELLS) & (counts <= 0.6 * big)  # very large = background, not a patch
    if not keep.any():
        return None
    n = counts.astype(np.float64)
    xf, yf = xx.astype(np.float64), yy.astype(np.float64)
    mx, my = np.bincount(inv, xf) / n, np.bincount(inv, yf) / n
    cxx = np.bincount(inv, xf * xf) / n - mx * mx
    cyy = np.bincount(inv, yf * yf) / n - my * my
    cxy = np.bincount(inv, xf * yf) / n - mx * my
    tr, det = cxx + cyy, cxx * cyy - cxy * cxy
    disc = np.sqrt(np.maximum(tr * tr / 4 - det, 0))
    l1, l2 = tr / 2 + disc, np.maximum(tr / 2 - disc, 0)
    # a filled rectangle of L cells has variance (L^2 - 1) / 12 along its side
    e1, e2 = np.sqrt(12 * l1 + 1), np.sqrt(12 * l2 + 1)
    fill = n / (e1 * e2)
    aspect = e1 / e2
    cols = np.stack([np.bincount(inv, mean[yy, xx, k].astype(np.float64)) / n for k in range(3)], axis=1)
    lev = cols @ np.array([0.299, 0.587, 0.114])
    lin = _srgb_to_linear_arr(np.clip(cols / 255.0, 1e-4, 1.0))
    chroma = np.hypot(np.log(lin[:, 0] / lin[:, 1]), np.log(lin[:, 2] / lin[:, 1]))
    cy0, cx0 = (gh - 1) / 2.0, (gw - 1) / 2.0
    d = np.hypot(mx - cx0, my - cy0) / math.hypot(gh / 2.0, gw / 2.0)
    # green-dominant regions are plants: no grow light makes a grey card look green
    green = np.maximum(np.log(lin[:, 0] / lin[:, 1]), np.log(lin[:, 2] / lin[:, 1])) < -GREEN_LOG
    keep &= (fill >= 0.55) & (aspect <= 6.0) & ~green
    keep &= lev >= max(45.0, min_level_rel * float(np.median(L)))
    if not keep.any():
        return None
    score = (np.sqrt(n) * np.minimum(fill, 1.0) ** 2 * np.exp(-centre_weight * d * d)
             * np.minimum(lev, 200.0) / 200.0 * np.exp(-chroma / 0.6))
    score[~keep] = -1.0
    k = int(np.argmax(score))
    m = inv == k
    pts = np.stack([xf[m], yf[m]], axis=1)
    c = pts.mean(axis=0)
    _, evecs = np.linalg.eigh(np.cov((pts - c).T))
    proj = (pts - c) @ evecs
    lo, hi = proj.min(axis=0) - 0.5, proj.max(axis=0) + 0.5
    corners = np.array([[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]]) @ evecs.T + c
    best = (float(score[k]), corners)
    q = (best[1] + 0.5) * (CELL * s) + [x0, y0]
    q[:, 0] = np.clip(q[:, 0], 0, W)
    q[:, 1] = np.clip(q[:, 1], 0, H)
    return _order_quad(q)


# ---------------------------------------------------------------------------
# main entry point


def _frac_bbox(q, w: int, h: int) -> list:
    return [round(float(np.clip(q[:, 0].min() / w, 0, 1)), 5), round(float(np.clip(q[:, 1].min() / h, 0, 1)), 5),
            round(float(np.clip(q[:, 0].max() / w, 0, 1)), 5), round(float(np.clip(q[:, 1].max() / h, 0, 1)), 5)]


def find_reference(img_rgb, hint_roi=None, *, mode: str = "auto", full_res=None,
                   encoding: str = "srgb", clip_level: float | None = None,
                   inset: float | None = None, use_markers: bool = True) -> PatchResult:
    """Locate the reference patch and measure it. See the module docstring.

    mode: ``auto`` (markers, then hint ROI, then centre), ``markers``, ``roi`` or ``centre``.
    hint_roi: fractional ``[x0, y0, x1, y1]`` (or pixel box) where the patch is expected; also
    narrows the marker search (with a fallback to the whole frame).
    full_res: optional full-resolution frame of the same shot; the patch is then measured there.
    """
    t0 = time.perf_counter()
    a = _as_array(img_rgb)
    H, W = a.shape[:2]
    res = PatchResult(image_size=[W, H])
    quad = None
    paper = None
    hint_q = _quad_from_roi(hint_roi, W, H) if hint_roi is not None else None
    reasons = []

    if mode in ("auto", "markers") and use_markers:
        if not _HAVE_ARUCO:
            reasons.append("markers: OpenCV aruco not installed")
        else:
            marks = []
            if hint_q is not None:
                bw = hint_q[:, 0].max() - hint_q[:, 0].min()
                bh = hint_q[:, 1].max() - hint_q[:, 1].min()
                m = 1.0 * max(bw, bh)  # markers sit beside the window: widen the box generously
                marks = detect_markers(a, (hint_q[:, 0].min() - m, hint_q[:, 1].min() - m,
                                           hint_q[:, 0].max() + m, hint_q[:, 1].max() + m))
            if not marks:
                marks = detect_markers(a)
            if marks:
                q, info = _quad_from_markers(marks)
                if q is not None:
                    quad = q
                    res.method = "markers"
                    paper = _paper_chroma(a, info["affine"], info["layout"], info["sides"], encoding)
                    res.insert, res.holder = info["insert"], info["holder"]
                    res.marker_ids, res.px_per_mm = info["marker_ids"], info["px_per_mm"]
                else:
                    reasons.append(f"markers: {info}")
            else:
                reasons.append("markers: none found")

    if quad is None and mode in ("auto", "roi") and hint_q is not None:
        box = (int(max(0, hint_q[:, 0].min())), int(max(0, hint_q[:, 1].min())),
               int(min(W, hint_q[:, 0].max())), int(min(H, hint_q[:, 1].max())))
        q = _search_region(a, box, centre_weight=1.0) if box[2] > box[0] and box[3] > box[1] else None
        if q is not None:
            quad, res.method = q, "roi"
        else:
            quad, res.method = hint_q, "roi_direct"

    if quad is None and mode in ("auto", "centre") and hint_q is None:
        q = _search_region(a, (0, 0, W, H), centre_weight=4.0, min_level_rel=1.25)
        if q is not None:
            quad, res.method = q, "centre"
        else:
            reasons.append("centre: no uniform patch")

    if quad is None:
        res.reason = "; ".join(reasons) or "no reference patch found"
        res.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return res

    quad = _order_quad(quad)
    res.found = True
    res.quad = [[round(float(x), 2), round(float(y), 2)] for x, y in quad]
    res.roi = _frac_bbox(quad, W, H)
    if inset is None:
        inset = DEFAULT_INSET if res.method in ("markers", "roi_direct") else 0.08
    if full_res is not None:
        f = _as_array(full_res)
        sx, sy = f.shape[1] / float(W), f.shape[0] / float(H)
        fq = quad * [sx, sy]
        res.full_res_quad = [[round(float(x), 2), round(float(y), 2)] for x, y in fq]
        res.stats = measure_patch(f, fq, inset=inset, encoding=encoding, clip_level=clip_level)
        res.measured_on = "full_res"
    else:
        res.stats = measure_patch(a, quad, inset=inset, encoding=encoding, clip_level=clip_level)
    if paper is not None and res.stats.linear_rgb and min(res.stats.linear_rgb) > 0:
        r, g, b = res.stats.linear_rgb
        dev = math.hypot(math.log(r / g) - paper[0], math.log(b / g) - paper[1])
        res.paper_chroma_dev = round(dev, 3)
        if dev > PAPER_CHROMA_BAD and res.stats.usable:
            st = res.stats
            st.usable, st.quality = False, "bad"
            st.reason = (f"patch colour is far from the marker paper (chroma {dev:.2f}): "
                         "a leaf, soil or dirt covering the card?")
            st.flags = ["bad", "paper_mismatch"] + [f for f in st.flags if f != "bad"]
    res.reason = res.stats.reason
    res.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return res


def main(argv=None) -> int:  # pragma: no cover - debugging helper
    import argparse

    from PIL import Image

    ap = argparse.ArgumentParser(description="Find and measure the grey/white reference patch")
    ap.add_argument("image")
    ap.add_argument("--roi", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"))
    ap.add_argument("--mode", default="auto", choices=["auto", "markers", "roi", "centre"])
    ap.add_argument("--work-width", type=int, default=1280,
                    help="find on a copy this wide (like the lores stream), measure at full size")
    args = ap.parse_args(argv)
    full = Image.open(args.image).convert("RGB")
    small = full
    if full.width > args.work_width:
        small = full.resize((args.work_width, round(full.height * args.work_width / full.width)))
    r = find_reference(np.asarray(small), args.roi, mode=args.mode,
                       full_res=np.asarray(full) if small is not full else None)
    print(json.dumps(r.to_dict(), indent=2))
    print("gains (relative):", neutral_gains(r.stats))
    return 0 if r.usable else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
