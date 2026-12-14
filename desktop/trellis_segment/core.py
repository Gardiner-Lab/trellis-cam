"""Shared data types and mask helpers (numpy + OpenCV only; no torch)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np


@dataclass
class Detection:
    """One segmented region. ``mask`` is a boolean crop whose top-left corner is (x0, y0) in
    full-resolution frame pixels (crops keep 12 MP frames with ~20 plants cheap)."""
    x0: int
    y0: int
    mask: np.ndarray
    score: float = 1.0
    label: str = ""
    flags: List[str] = field(default_factory=list)

    @property
    def w(self) -> int:
        return int(self.mask.shape[1])

    @property
    def h(self) -> int:
        return int(self.mask.shape[0])

    @property
    def x1(self) -> int:
        return self.x0 + self.w

    @property
    def y1(self) -> int:
        return self.y0 + self.h

    @property
    def area(self) -> int:
        return int(np.count_nonzero(self.mask))

    def centroid(self) -> Tuple[float, float]:
        ys, xs = np.nonzero(self.mask)
        if not len(xs):
            return (self.x0 + self.w / 2.0, self.y0 + self.h / 2.0)
        return (float(xs.mean()) + self.x0, float(ys.mean()) + self.y0)

    def tight(self) -> "Detection":
        """Shrink the crop to the mask's bounding box (returns self if already tight/empty)."""
        ys = np.flatnonzero(self.mask.any(axis=1))
        xs = np.flatnonzero(self.mask.any(axis=0))
        if not len(xs):
            return self
        if ys[0] == 0 and xs[0] == 0 and ys[-1] == self.h - 1 and xs[-1] == self.w - 1:
            return self
        return Detection(self.x0 + int(xs[0]), self.y0 + int(ys[0]),
                         self.mask[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1].copy(), self.score, self.label,
                         list(self.flags))


def from_full_mask(mask: np.ndarray, score: float = 1.0, label: str = "") -> Optional[Detection]:
    """Full-frame boolean mask -> tight Detection (None if empty)."""
    ys = np.flatnonzero(mask.any(axis=1))
    xs = np.flatnonzero(mask.any(axis=0))
    if not len(xs):
        return None
    return Detection(int(xs[0]), int(ys[0]), mask[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1].astype(bool).copy(),
                     float(score), label)


def overlap(a: Detection, b: Detection) -> int:
    """Number of pixels shared by two detections."""
    x0, y0 = max(a.x0, b.x0), max(a.y0, b.y0)
    x1, y1 = min(a.x1, b.x1), min(a.y1, b.y1)
    if x1 <= x0 or y1 <= y0:
        return 0
    ma = a.mask[y0 - a.y0:y1 - a.y0, x0 - a.x0:x1 - a.x0]
    mb = b.mask[y0 - b.y0:y1 - b.y0, x0 - b.x0:x1 - b.x0]
    return int(np.count_nonzero(ma & mb))


def iou(a: Detection, b: Detection, area_a: Optional[int] = None, area_b: Optional[int] = None) -> float:
    inter = overlap(a, b)
    if not inter:
        return 0.0
    aa = a.area if area_a is None else area_a
    ab = b.area if area_b is None else area_b
    return inter / float(aa + ab - inter)


def union(dets: Sequence[Detection], score: Optional[float] = None, label: Optional[str] = None) -> Detection:
    """Pixel union of several detections (score = area-weighted mean unless given)."""
    if len(dets) == 1:
        d = dets[0]
        return Detection(d.x0, d.y0, d.mask.copy(), d.score if score is None else score,
                         d.label if label is None else label, list(d.flags))
    x0, y0 = min(d.x0 for d in dets), min(d.y0 for d in dets)
    x1, y1 = max(d.x1 for d in dets), max(d.y1 for d in dets)
    m = np.zeros((y1 - y0, x1 - x0), bool)
    for d in dets:
        m[d.y0 - y0:d.y1 - y0, d.x0 - x0:d.x1 - x0] |= d.mask
    if score is None:
        areas = np.array([max(1, d.area) for d in dets], float)
        score = float(np.dot(areas, [d.score for d in dets]) / areas.sum())
    flags = sorted({f for d in dets for f in d.flags})
    return Detection(x0, y0, m, score, label if label is not None else dets[0].label, flags)


def subtract(a: Detection, b: Detection) -> Detection:
    """a minus b (copy)."""
    m = a.mask.copy()
    x0, y0 = max(a.x0, b.x0), max(a.y0, b.y0)
    x1, y1 = min(a.x1, b.x1), min(a.y1, b.y1)
    if x1 > x0 and y1 > y0:
        m[y0 - a.y0:y1 - a.y0, x0 - a.x0:x1 - a.x0] &= ~b.mask[y0 - b.y0:y1 - b.y0, x0 - b.x0:x1 - b.x0]
    return Detection(a.x0, a.y0, m, a.score, a.label, list(a.flags))


def split_by_seeds(det: Detection, seeds: Sequence[Detection]) -> List[Detection]:
    """Split ``det`` among ``seeds`` (e.g. the previous-frame masks of merged plants): every pixel
    goes to the nearest seed pixel. Returns one (possibly empty) Detection per seed."""
    H, W = det.h, det.w
    best_d = np.full((H, W), np.inf, np.float32)
    best_k = np.zeros((H, W), np.int32)
    for k, s in enumerate(seeds):
        # seed pixels in det's crop coordinates; seeds outside the crop still pull via distance
        canvas = np.ones((H, W), np.uint8)
        x0, y0 = max(det.x0, s.x0), max(det.y0, s.y0)
        x1, y1 = min(det.x1, s.x1), min(det.y1, s.y1)
        inside = x1 > x0 and y1 > y0 and s.mask[y0 - s.y0:y1 - s.y0, x0 - s.x0:x1 - s.x0].any()
        if inside:
            canvas[y0 - det.y0:y1 - det.y0, x0 - det.x0:x1 - det.x0][
                s.mask[y0 - s.y0:y1 - s.y0, x0 - s.x0:x1 - s.x0]] = 0
            dist = cv2.distanceTransform(canvas, cv2.DIST_L2, 3)
        else:  # fall back to distance from the seed centroid
            cx, cy = s.centroid()
            yy, xx = np.mgrid[0:H, 0:W]
            dist = np.hypot(xx + det.x0 - cx, yy + det.y0 - cy).astype(np.float32)
        better = dist < best_d
        best_d[better] = dist[better]
        best_k[better] = k
    out = []
    for k in range(len(seeds)):
        out.append(Detection(det.x0, det.y0, det.mask & (best_k == k), det.score, det.label,
                             list(det.flags)).tight())
    return out


# ---------------------------------------------------------------------------------------------
# label images

def paint_labels(shape: Tuple[int, int], items: Sequence[Tuple[int, Detection]]) -> np.ndarray:
    """uint16 label image; later items win where masks overlap (stored as 8-bit PNG when labels <= 255)."""
    lab = np.zeros(shape, np.uint16)
    H, W = shape
    for value, d in items:
        x0, y0, x1, y1 = max(0, d.x0), max(0, d.y0), min(W, d.x1), min(H, d.y1)
        if x1 <= x0 or y1 <= y0:
            continue
        sub = d.mask[y0 - d.y0:y1 - d.y0, x0 - d.x0:x1 - d.x0]
        lab[y0:y1, x0:x1][sub] = value
    return lab


def detections_from_labels(lab: np.ndarray) -> dict:
    """label image -> {value: Detection} (value 0 = background)."""
    out = {}
    if not lab.any():
        return out
    n = int(lab.max())
    if n <= 0:
        return out
    # bounding boxes via per-label row/col extents (fast enough for tens of labels)
    for v in np.unique(lab):
        v = int(v)
        if v == 0:
            continue
        m = lab == v
        d = from_full_mask(m)
        if d is not None:
            out[v] = d
    return out


def write_label_png(path, lab: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.png")
    if lab.size and int(lab.max()) <= 255:  # 8-bit + RLE strategy: ~2x faster, ~4x smaller at 12 MP
        lab = lab.astype(np.uint8)
    if not cv2.imwrite(str(tmp), lab, [cv2.IMWRITE_PNG_COMPRESSION, 1,
                                       cv2.IMWRITE_PNG_STRATEGY, cv2.IMWRITE_PNG_STRATEGY_RLE]):
        raise OSError(f"cannot write {path}")
    tmp.replace(path)


def read_label_png(path) -> Optional[np.ndarray]:
    data = np.fromfile(str(path), np.uint8) if path.is_file() else None
    if data is None or not len(data):
        return None
    lab = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if lab is None:
        return None
    if lab.ndim == 3:
        lab = lab[..., 0]
    return lab.astype(np.uint16)


# ---------------------------------------------------------------------------------------------
# COCO-style RLE (uncompressed counts, column-major) -- readable by pycocotools.frPyObjects

def rle_encode(mask: np.ndarray) -> dict:
    flat = np.asarray(mask, bool).ravel(order="F")
    if not flat.size:
        return {"size": list(mask.shape), "counts": [0]}
    change = np.flatnonzero(flat[1:] != flat[:-1]) + 1
    bounds = np.concatenate([[0], change, [flat.size]])
    runs = np.diff(bounds).tolist()
    if flat[0]:
        runs = [0] + runs
    return {"size": [int(mask.shape[0]), int(mask.shape[1])], "counts": runs}


def rle_decode(rle: dict) -> np.ndarray:
    h, w = rle["size"]
    flat = np.zeros(h * w, bool)
    pos, val = 0, False
    for c in rle["counts"]:
        if val:
            flat[pos:pos + c] = True
        pos += c
        val = not val
    return flat.reshape((h, w), order="F")
