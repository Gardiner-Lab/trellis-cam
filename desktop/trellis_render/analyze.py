"""Pass 1: per-frame brightness statistics and stabilisation on reduced-size images."""
from __future__ import annotations

import math
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, Iterator, List, Optional, Tuple, TypeVar

import cv2
import numpy as np
from PIL import Image

from .frames import Frame

T = TypeVar("T")
R = TypeVar("R")
LUMA_W = np.array([0.114, 0.587, 0.299])  # BGR (Rec.601)
ECC_CRITERIA = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5)


def bounded_map(fn: Callable[[T], R], items: Iterable[T], workers: int) -> Iterator[R]:
    """Ordered thread-pool map that keeps at most 2*workers results in flight."""
    with ThreadPoolExecutor(max_workers=workers) as ex:
        pending: deque = deque()
        for it in items:
            pending.append(ex.submit(fn, it))
            if len(pending) >= 2 * workers:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()


# Optional per-image correction (trellis_calib profile: flat field / colour / undistort) applied
# to the reduced image before statistics and registration, so the stabilisation warps match the
# corrected frames that render_frame produces. Set by trellis_render.cli (None = off).
PREPROCESS: Optional[Callable[[np.ndarray], np.ndarray]] = None


def _load_small(f: Frame):
    small = cv2.imread(str(f.path), cv2.IMREAD_REDUCED_COLOR_4)
    if small is None:
        return f, None, None, None
    if PREPROCESS is not None:
        small = PREPROCESS(small)
    with Image.open(f.path) as im:
        full_size = im.size  # header only
    means = np.array(cv2.mean(small)[:3])
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    # Mask out strongly green pixels (the growing plant) so registration locks onto the static scene.
    b, g, r = [c.astype(np.int16) for c in cv2.split(small)]
    green = ((2 * g - r - b) > 40).astype(np.uint8)
    green = cv2.dilate(green, np.ones((7, 7), np.uint8))
    mask = None if green.mean() > 0.7 else (1 - green) * 255
    return f, means, (gray, mask), full_size


def _ecc(template: np.ndarray, img: np.ndarray, mask: Optional[np.ndarray]) -> Tuple[np.ndarray, float]:
    """Euclidean warp W (3x3) with img(W x) ~ template(x); phase correlation seeds the translation."""
    t32, i32 = template.astype(np.float32), img.astype(np.float32)
    win = cv2.createHanningWindow(t32.shape[::-1], cv2.CV_32F)
    (sx, sy), _ = cv2.phaseCorrelate(t32, i32, win)
    warp = np.array([[1, 0, sx], [0, 1, sy]], np.float32)
    cc, warp = cv2.findTransformECC(t32, i32, warp, cv2.MOTION_EUCLIDEAN, ECC_CRITERIA, mask, 5)
    return np.vstack([warp, [0, 0, 1]]).astype(np.float64), float(cc)


class Aligner:
    """Register each frame to a keyframe (initially the first frame).

    When correlation with the keyframe drops below ``min_cc`` (scene changed, plant grew), the frame is
    registered to the previous frame instead, the warps are composed, and it becomes the new keyframe.
    If both fail the previous warp is reused.
    """

    def __init__(self, min_cc: float = 0.85):
        self.min_cc = min_cc
        self.key = self.prev = None
        self.key_warp = self.prev_warp = np.eye(3)

    def register(self, gray: np.ndarray, mask: Optional[np.ndarray]) -> Tuple[np.ndarray, float, str]:
        if self.key is None:
            self.key = self.prev = gray
            return np.eye(3), 1.0, "reference"
        warp, cc, note = None, float("nan"), "key"
        try:
            rel, cc = _ecc(self.key, gray, mask)
            if cc >= self.min_cc:
                warp = rel @ self.key_warp
        except cv2.error:
            pass
        if warp is None and self.prev is not self.key:
            try:
                rel, cc = _ecc(self.prev, gray, mask)
                if cc >= 0.5:
                    warp, note = rel @ self.prev_warp, "rekey"
                    self.key, self.key_warp = gray, warp
            except cv2.error:
                pass
        if warp is None:
            warp, note = self.prev_warp.copy(), "failed"
        self.prev, self.prev_warp = gray, warp
        return warp, cc, note


def analyze(frames: List[Frame], min_brightness: float, stabilize: bool, workers: int = 4,
            progress: Callable[[int, int], None] = lambda i, n: None) -> List[Frame]:
    """Fill ``f.stats`` for each frame; mark unreadable/dark frames dropped. Returns kept frames."""
    aligner = Aligner()
    kept = []
    for i, (f, means, gm, full_size) in enumerate(bounded_map(_load_small, frames, workers)):
        progress(i + 1, len(frames))
        if means is None:
            f.status = "dropped:unreadable"
            continue
        luma = float(means @ LUMA_W)
        f.stats.update(means=means, luma=luma, size=full_size)
        if luma < min_brightness:
            f.status = "dropped:dark"
            continue
        warp, cc, note = np.eye(3), float("nan"), "off"
        if stabilize:
            warp, cc, note = aligner.register(*gm)
        scale = full_size[0] / gm[0].shape[1]
        full = warp[:2].copy()
        full[:, 2] *= scale  # translation to full-res pixels; rotation is scale invariant
        f.stats.update(warp=full, ecc=cc, align=note, dx=full[0, 2], dy=full[1, 2],
                       angle=math.degrees(math.atan2(full[1, 0], full[0, 0])))
        kept.append(f)
    return kept
