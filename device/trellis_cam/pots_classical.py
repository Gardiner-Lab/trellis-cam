# VENDORED COPY - do not edit here. Source: desktop/trellis_pots/classical.py (classical,
# OpenCV-only pot detector; detect_pots(image_bgr) -> [{bbox, quad, score}]). The device cannot
# import desktop/, so install/runtime use this copy (trellis_cam.pots, backend "classical").
# Refresh after changing the source (tests/test_device_pots.py checks they are identical):
#   .venv/bin/python -c "from pathlib import Path; import tests.test_device_pots as t; t.vendor_classical()"
# --- end of vendoring header ---
"""Classical (OpenCV-only, no training) pot detector for top-down tray images.

Approach
--------
1. Work on a copy scaled to ``WORK_SIDE`` px on the long side, white-balanced on its brightest
   pixels (shelf / tray), so a colour-cast camera still shows brown soil as brownish.
2. Three "soil" masks on median-filtered HSV: *chroma* (brown / orange: hue 3-35, saturation high;
   vermiculite and moist soil), *dark* (much darker than the bright background; black soil under a
   cold white balance) and their union. Green seedlings are added, holes filled, thin bridges opened.
3. Blobs joined by narrow necks are split (seeds = blob cores at >= 40 % of the max distance to the
   background, every pixel to its nearest seed); a chroma blob that is a whole block of fused pots
   is split by raising that core threshold, else into an even k x m grid of the median pot size.
4. Filters: square-ish (aspect <= 1.35), solid (fill >= 0.7 of its ``minAreaRect``), size within
   0.72-1.35x the median pot side, not touching the frame edge. People, labels, the shelf and the
   side benches fail one of these.
5. Each side is snapped to the pot rim with row / column profiles of soil and light-plastic pixels
   (:func:`_refine`), grown by ``rim``, then NMS (chroma candidates win ties).

:func:`stable_pots` takes several frames (or their detections) and keeps pots seen in most of them,
with median corners, and gives them ids sorted by tray, then row, then column.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence

import cv2
import numpy as np

WORK_SIDE = 1920
RIM = 0.01          # grow each side of the soil quad by this fraction of the pot side
MAX_ASPECT = 1.35
MIN_FILL = 0.70
SIZE_LO, SIZE_HI = 0.72, 1.35
MIN_AREA_FRAC, MAX_AREA_FRAC = 0.0008, 0.04   # of the image area, before the median-size filter


# --- helpers -----------------------------------------------------------------------------------

def order_corners(pts) -> np.ndarray:
    """4 points -> TL, TR, BR, BL."""
    pts = np.asarray(pts, np.float64).reshape(-1, 2)
    c = pts.mean(0)
    ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
    pts = pts[np.argsort(ang)]                      # clockwise in image coords, starting near -pi
    start = int(np.argmin(pts.sum(1)))              # TL = smallest x + y
    return np.roll(pts, -start, axis=0)


def box_iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def nms(dets: List[dict], iou: float = 0.3) -> List[dict]:
    keep: List[dict] = []
    for d in sorted(dets, key=lambda d: -d["score"]):
        if all(box_iou(d["bbox"], k["bbox"]) < iou for k in keep):
            keep.append(d)
    return keep


def _white_balance(img: np.ndarray) -> np.ndarray:
    f = img.astype(np.float32)
    g = f.mean(2)
    sel = g >= np.percentile(g, 85)
    ref = f[sel].mean(0)
    gains = np.clip(ref.mean() / np.maximum(ref, 1.0), 0.5, 2.0)
    return np.clip(f * gains, 0, 255).astype(np.uint8)


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros_like(mask)
    cv2.drawContours(out, cnts, -1, 255, -1)
    return out


def soil_masks(small_bgr: np.ndarray) -> Dict[str, np.ndarray]:
    """Binary masks (uint8 0/255) of soil-like pixels: {'chroma': ..., 'dark': ...}.

    Channels are median-filtered first so the speckled soil texture becomes solid while the thin
    low-saturation pot rims between touching pots survive as gaps (no closing across them)."""
    wb = _white_balance(small_bgr)
    hsv = cv2.cvtColor(wb, cv2.COLOR_BGR2HSV)
    side = max(small_bgr.shape[:2])
    mk = 5 if side >= 1500 else 3
    h = cv2.medianBlur(hsv[..., 0], mk)
    s = cv2.medianBlur(hsv[..., 1], mk).astype(np.int32)
    v = cv2.medianBlur(hsv[..., 2], mk).astype(np.int32)
    green = (h >= 35) & (h <= 90) & (s > 70) & (v > 40)
    chroma = (s > 100) & (h >= 3) & (h <= 35) & (v > 25)
    bright = float(np.percentile(v, 90))
    dark = (v < 0.40 * bright) & (v > 0.10 * bright) & (s < 160) & ~((h > 95) & (h < 135) & (s > 60))
    out = {"rim_px": (((s < 90) & (v > 0.5 * bright)) * 255).astype(np.uint8)}   # light plastic
    k = 3
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    for name, m in (("chroma", chroma), ("dark", dark), ("soil", chroma | dark)):
        m = ((m | green) * 255).astype(np.uint8)
        out[name + "_px"] = m                      # per-pixel, for the edge profiles
        m = cv2.medianBlur(m, mk)
        m = _fill_holes(m)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, ker, iterations=2)   # cut thin bridges between pots
        out[name] = m
    return out


def _split_blobs(mask: np.ndarray, core_frac: float = 0.4) -> List[np.ndarray]:
    """Contours of ``mask``'s blobs, with blobs joined by thin bridges split apart: the cores of
    each blob (distance-to-background >= ``core_frac`` of that blob's maximum) are the seeds, and
    every blob pixel goes to its nearest seed."""
    n, lab, stats, _c = cv2.connectedComponentsWithStats(mask)
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 50:
            continue
        blob = (lab[y:y + h, x:x + w] == i)
        d = dist[y:y + h, x:x + w] * blob
        core = (d >= core_frac * d.max()).astype(np.uint8)
        k, cl = cv2.connectedComponents(core)
        if k <= 2:
            cnts, _ = cv2.findContours(blob.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE,
                                       offset=(int(x), int(y)))
            out.append(max(cnts, key=cv2.contourArea))
            continue
        _dd, near = cv2.distanceTransformWithLabels((1 - core).astype(np.uint8), cv2.DIST_L2, 5,
                                                    labelType=cv2.DIST_LABEL_CCOMP)
        # map the labels of core pixels to their connected component
        lut = np.zeros(int(near.max()) + 1, np.int32)
        lut[near[cl > 0]] = cl[cl > 0]
        part = lut[near]
        for j in range(1, k):
            m = ((part == j) & blob).astype(np.uint8)
            cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE, offset=(int(x), int(y)))
            if cnts:
                out.append(max(cnts, key=cv2.contourArea))
    return out


def _blobs(mask: np.ndarray, source: str) -> List[dict]:
    """Rotated rectangles of the (bridge-split) blobs of a soil mask."""
    H, W = mask.shape
    area_img = float(H * W)
    out = []
    for c in _split_blobs(mask):
        a = cv2.contourArea(c)
        if a < MIN_AREA_FRAC * area_img or a > 8 * MAX_AREA_FRAC * area_img:
            continue
        (cx, cy), (w, h), ang = cv2.minAreaRect(c)
        if w < 2 or h < 2:
            continue
        out.append({"rect": ((cx, cy), (w, h), ang), "fill": a / (w * h), "area": a,
                    "aspect": max(w, h) / min(w, h), "source": source})
    return out


def _single_score(b) -> float:
    sq = 1.0 - (b["aspect"] - 1.0) / (MAX_ASPECT - 1.0) * 0.5
    return b["fill"] * sq


def _resplit(mask: np.ndarray, b: dict, med: float) -> List[dict]:
    """Split a blob of several fused pots by raising the core threshold until it falls apart into
    pot-sized pieces (the necks between pots are narrower than the pots)."""
    want = int(round(b["area"] / (med * med * 0.92)))
    if want < 2 or want > 9 or b["fill"] < MIN_FILL:
        return []
    m = np.zeros_like(mask)
    box = cv2.boxPoints(b["rect"]).astype(np.int32)
    cv2.fillPoly(m, [box], 255)
    m = cv2.bitwise_and(mask, cv2.dilate(m, np.ones((5, 5), np.uint8)))
    for frac in (0.5, 0.6, 0.7, 0.8, 0.88):
        pieces = []
        for c in _split_blobs(m, frac):
            a = cv2.contourArea(c)
            (cx, cy), (w, h), ang = cv2.minAreaRect(c)
            if a < 0.3 * med * med or w < 2 or h < 2:
                continue
            pieces.append({"rect": ((cx, cy), (w, h), ang), "fill": a / (w * h), "area": a,
                           "aspect": max(w, h) / min(w, h), "source": "chroma_split"})
        if len(pieces) >= want:
            ok = [p for p in pieces if p["aspect"] <= MAX_ASPECT and p["fill"] >= MIN_FILL
                  and SIZE_LO * med <= np.sqrt(p["area"] / p["fill"]) <= SIZE_HI * med]
            if len(ok) == len(pieces):
                return [_det(cv2.boxPoints(p["rect"]), _single_score(p) * 0.95, p["source"]) for p in ok]
            return []
    return []


def _grid_split(b, med: float) -> List[dict]:
    """A blob that is a k x m block of fused pots (k, m <= 3) -> k*m square quads, else []."""
    (cx, cy), (w, h), ang = b["rect"]
    k, m = int(round(w / med)), int(round(h / med))
    if b["fill"] < MIN_FILL or k < 1 or m < 1 or k * m < 2 or k > 3 or m > 3:
        return []
    if abs(w / k / med - 1) > 0.25 or abs(h / m / med - 1) > 0.25:
        return []
    bo = cv2.boxPoints(b["rect"])          # corners in order: p0 -> p1 -> p2 -> p3
    # find the edge vectors that correspond to w and h
    e1, e2 = bo[1] - bo[0], bo[3] - bo[0]
    ex, ey = (e1, e2) if abs(np.linalg.norm(e1) - w) <= abs(np.linalg.norm(e2) - w) else (e2, e1)
    out = []
    for i in range(k):
        for j in range(m):
            p0 = bo[0] + ex * i / k + ey * j / m
            q = np.array([p0, p0 + ex / k, p0 + ex / k + ey / m, p0 + ey / m])
            out.append(_det(q, b["fill"] * 0.9, b["source"] + "_split"))
    return out


def _det(quad, score, source) -> dict:
    q = order_corners(quad)
    return {"quad": q, "score": float(np.clip(score, 0, 1)), "source": source}


def _grow(quad: np.ndarray, frac: float) -> np.ndarray:
    c = quad.mean(0)
    return c + (quad - c) * (1.0 + 2.0 * frac)


# --- public API --------------------------------------------------------------------------------

def _edge(soil: np.ndarray, rim: np.ndarray, start: int, step: int, lo: int, limit: int,
          band: int) -> Optional[int]:
    """Walk from ``start`` in direction ``step``. Past ``lo`` samples, the pot edge is either a
    light rim / pot wall band (rim fraction >= 0.2; the edge is the far end of that band, at most
    ``band`` samples on) or the end of the soil (soil fraction < 0.3). None if not within ``limit``."""
    i = start
    n = len(soil)
    while 0 <= i < n and abs(i - start) <= limit:
        if abs(i - start) >= lo:
            if rim[i] >= 0.2:
                j = i
                while (0 <= j + step < n and abs(j + step - i) <= band and abs(j + step - start) <= limit
                       and rim[j + step] >= 0.15):
                    j += step
                return j
            if soil[i] < 0.3:
                return i
        i += step
    return None


def _refine(raw: np.ndarray, rim: np.ndarray, quad, grow: float = 0.08) -> np.ndarray:
    """Snap a candidate's sides to the soil edge: walk out from the centre along row / column
    profiles (central 60 % of the other axis) of soil and light-plastic pixels to the pot rim (see
    :func:`_edge`); this separates touching pots even where spilled soil bridges them in the mask.
    Keeps the candidate's rotation. Returns the refined quad (or the input if implausible)."""
    q = order_corners(quad)
    (cx, cy), (w, h), ang = cv2.minAreaRect(q.astype(np.float32))
    while ang > 45:
        ang -= 90
        w, h = h, w
    while ang < -45:
        ang += 90
        w, h = h, w
    x1, y1 = q.min(0)
    x2, y2 = q.max(0)
    bw, bh = x2 - x1, y2 - y1
    H, W = raw.shape
    m = raw > 0
    pad_x, pad_y = int(0.2 * bw) + 2, int(0.2 * bh) + 2
    X0, X1 = max(0, int(x1) - pad_x), min(W, int(x2) + pad_x + 1)
    Y0, Y1 = max(0, int(y1) - pad_y), min(H, int(y2) + pad_y + 1)
    xa, xb = int(cx - 0.3 * bw), int(cx + 0.3 * bw) + 1
    ya, yb = int(cy - 0.3 * bh), int(cy + 0.3 * bh) + 1
    if xb - xa < 3 or yb - ya < 3 or X1 - X0 < 5 or Y1 - Y0 < 5:
        return q
    sm = lambda a: np.convolve(a, np.ones(3) / 3, "same")  # noqa: E731
    r = rim > 0
    rows = sm(m[Y0:Y1, max(0, xa):min(W, xb)].mean(1))
    cols = sm(m[max(0, ya):min(H, yb), X0:X1].mean(0))
    rrows = sm(r[Y0:Y1, max(0, xa):min(W, xb)].mean(1))
    rcols = sm(r[max(0, ya):min(H, yb), X0:X1].mean(0))
    sy, sx = int(round(cy)) - Y0, int(round(cx)) - X0
    if not (0 <= sy < len(rows) and 0 <= sx < len(cols)):
        return q
    # may shrink, but grow by at most ``grow`` per side (spilled soil can bridge two pots)
    ly, lx = int((0.5 + grow) * bh), int((0.5 + grow) * bw)
    loy, lox = int(0.3 * bh), int(0.3 * bw)
    dy, dx = max(2, int(0.1 * bh)), max(2, int(0.1 * bw))
    e = [_edge(rows, rrows, sy, -1, loy, ly, dy), _edge(rows, rrows, sy, 1, loy, ly, dy),
         _edge(cols, rcols, sx, -1, lox, lx, dx), _edge(cols, rcols, sx, 1, lox, lx, dx)]
    ty = e[0] + Y0 if e[0] is not None else y1
    by = e[1] + Y0 + 1 if e[1] is not None else y2
    lx_ = e[2] + X0 if e[2] is not None else x1
    rx = e[3] + X0 + 1 if e[3] is not None else x2
    nbw, nbh = rx - lx_, by - ty
    if not (0.7 * bw <= nbw <= 1.2 * bw and 0.7 * bh <= nbh <= 1.2 * bh):
        return q
    # rotated rect with the same angle whose bounding box is the refined box
    a = np.deg2rad(abs(ang))
    c, s_ = np.cos(a), np.sin(a)
    det = c * c - s_ * s_
    if det < 0.5:
        return q
    rw, rh = (nbw * c - nbh * s_) / det, (nbh * c - nbw * s_) / det
    if rw <= 1 or rh <= 1:
        return q
    return order_corners(cv2.boxPoints((((lx_ + rx) / 2, (ty + by) / 2), (rw, rh), ang)))


def detect_pots(image_bgr: np.ndarray, rim: float = RIM, work_side: int = WORK_SIDE,
                return_debug: bool = False):
    """Detect square pots in a top-down BGR image.

    Returns a list of ``{"bbox": [x1, y1, x2, y2], "quad": [[x, y] x4 TL TR BR BL], "score": s}``
    in full-resolution pixels, sorted top-to-bottom / left-to-right.
    """
    H, W = image_bgr.shape[:2]
    f = min(1.0, work_side / float(max(H, W)))
    small = image_bgr if f == 1.0 else cv2.resize(image_bgr, (int(round(W * f)), int(round(H * f))),
                                                    interpolation=cv2.INTER_AREA)
    masks = soil_masks(small)
    blobs = (_blobs(masks["chroma"], "chroma") + _blobs(masks["dark"], "dark")
             + _blobs(masks["soil"], "soil"))
    area_img = float(small.shape[0] * small.shape[1])
    singles = [b for b in blobs if b["aspect"] <= MAX_ASPECT and b["fill"] >= MIN_FILL
               and b["area"] <= MAX_AREA_FRAC * area_img]
    # median pot side from the good single chroma blobs (the more reliable source)
    ref = [b for b in singles if b["source"] == "chroma" and _single_score(b) > 0.6]
    if len(ref) < 4:
        ref = [b for b in singles if _single_score(b) > 0.6]
    med = float(np.median([np.sqrt(b["area"] / b["fill"]) for b in ref])) if ref else None
    cands = []
    for b in blobs:
        pen = 1.0 if b["source"] == "chroma" else 0.95
        side = np.sqrt(b["area"] / b["fill"])
        if med is not None and b["aspect"] <= MAX_ASPECT and SIZE_LO * med <= side <= SIZE_HI * med:
            if b["fill"] >= MIN_FILL:
                cands.append(_det(cv2.boxPoints(b["rect"]), _single_score(b) * pen, b["source"]))
        elif med is not None and side > SIZE_HI * med and b["source"] == "chroma":
            parts = _resplit(masks["chroma"], b, med)
            if parts:
                cands += parts
            else:
                cands += [dict(d, score=d["score"] * pen) for d in _grid_split(b, med)]
        elif med is None and b in singles:
            cands.append(_det(cv2.boxPoints(b["rect"]), _single_score(b) * pen, b["source"]))
    # pots cut by the frame edge are not labelled (and that is where people / side benches are)
    sh, sw = small.shape[:2]
    cands = [d for d in cands if d["quad"][:, 0].min() > 2 and d["quad"][:, 1].min() > 2
             and d["quad"][:, 0].max() < sw - 3 and d["quad"][:, 1].max() < sh - 3]
    out = []
    for d in cands:
        raw = masks[d["source"].split("_")[0] + "_px"]
        q = _grow(_refine(raw, masks["rim_px"], d["quad"], grow=0.1), rim) / f
        q[:, 0] = np.clip(q[:, 0], 0, W - 1)
        q[:, 1] = np.clip(q[:, 1], 0, H - 1)
        x1, y1 = q.min(0)
        x2, y2 = q.max(0)
        out.append({"bbox": [float(x1), float(y1), float(x2), float(y2)],
                    "quad": q.round(1).tolist(), "score": round(d["score"], 3),
                    "source": d["source"]})
    out = nms(out, 0.3)
    out.sort(key=lambda d: (round((d["bbox"][1] + d["bbox"][3]) / 2), (d["bbox"][0] + d["bbox"][2]) / 2))
    if return_debug:
        return out, {"masks": masks, "scale": f}
    return out


def _as_dets(frames) -> List[List[dict]]:
    res = []
    for fr in frames:
        if isinstance(fr, np.ndarray):
            res.append(detect_pots(fr))
        else:
            res.append(list(fr))
    return res


def _clusters_1d(vals: Sequence[float], tol: float) -> List[int]:
    """Group sorted-by-value 1-D positions with gaps > tol; returns a group index per value."""
    order = np.argsort(vals)
    idx = [0] * len(vals)
    g, prev = 0, None
    for i in order:
        if prev is not None and vals[i] - prev > tol:
            g += 1
        idx[i] = g
        prev = vals[i]
    return idx


def assign_ids(pots: List[dict], tray_gap: float = 1.25) -> List[dict]:
    """Give pots ``tray``, ``row``, ``col`` (1-based) and ``id`` (1..n) sorted by tray, row, col.

    Rows are clusters of centre-y; a new tray starts where consecutive rows are more than
    ``tray_gap`` pot sides and 1.3x the median row pitch apart (trays stacked top to bottom in the
    image). Columns are clusters of
    centre-x within each tray, so a missing pot keeps its column index.
    """
    if not pots:
        return []
    side = float(np.median([np.sqrt((p["bbox"][2] - p["bbox"][0]) * (p["bbox"][3] - p["bbox"][1]))
                            for p in pots]))
    cx = [(p["bbox"][0] + p["bbox"][2]) / 2 for p in pots]
    cy = [(p["bbox"][1] + p["bbox"][3]) / 2 for p in pots]
    rows = _clusters_1d(cy, 0.5 * side)
    row_y = {r: np.mean([cy[i] for i in range(len(pots)) if rows[i] == r]) for r in set(rows)}
    ys = sorted(row_y.values())
    gaps = np.diff(ys)
    thr = tray_gap * side
    if len(gaps) >= 2:   # a tray break is clearly wider than the usual row pitch
        thr = max(thr, 1.3 * float(np.median(gaps)))
    tray_of_row, t = {}, 0
    prev = None
    for r in sorted(row_y, key=row_y.get):
        if prev is not None and row_y[r] - prev > thr:
            t += 1
        tray_of_row[r] = t
        prev = row_y[r]
    out = []
    for t in sorted(set(tray_of_row.values())):
        members = [i for i in range(len(pots)) if tray_of_row[rows[i]] == t]
        rlist = sorted({rows[i] for i in members}, key=row_y.get)
        cols = _clusters_1d([cx[i] for i in members], 0.5 * side)
        for j, i in enumerate(members):
            p = dict(pots[i])
            p.update(tray=t + 1, row=rlist.index(rows[i]) + 1, col=cols[j] + 1)
            out.append(p)
    out.sort(key=lambda p: (p["tray"], p["row"], p["col"]))
    for k, p in enumerate(out, 1):
        p["id"] = k
    return out


def stable_pots(frames: Iterable, min_frac: float = 0.5, iou: float = 0.5) -> List[dict]:
    """Consensus pot layout over several frames of a fixed camera.

    ``frames``: BGR images and/or per-frame detection lists (from :func:`detect_pots`). A pot is
    kept if it is detected in at least ``min_frac`` of the frames; its quad is the per-corner
    median. Returns dicts with bbox, quad, score (= fraction of frames it was seen in), n_seen,
    tray, row, col, id.
    """
    per = _as_dets(frames)
    n = len(per)
    if n == 0:
        return []
    clusters: List[dict] = []   # {"ref": bbox, "members": [quad...], "frames": set}
    for fi, dets in enumerate(per):
        for d in sorted(dets, key=lambda d: -d["score"]):
            best, bi = None, iou
            for c in clusters:
                if fi in c["frames"]:
                    continue
                v = box_iou(d["bbox"], c["ref"])
                if v >= bi:
                    best, bi = c, v
            if best is None:
                clusters.append({"ref": list(d["bbox"]), "quads": [np.asarray(d["quad"], float)],
                                 "frames": {fi}})
            else:
                best["quads"].append(np.asarray(d["quad"], float))
                best["frames"].add(fi)
                q = np.median(np.stack(best["quads"]), 0)
                best["ref"] = [*q.min(0), *q.max(0)]
    pots = []
    for c in clusters:
        frac = len(c["frames"]) / n
        if frac < min_frac:
            continue
        q = np.median(np.stack(c["quads"]), 0)
        pots.append({"bbox": [float(v) for v in (*q.min(0), *q.max(0))], "quad": q.round(1).tolist(),
                     "score": round(frac, 3), "n_seen": len(c["frames"])})
    pots = nms(pots, 0.3)
    return assign_ids(pots)
