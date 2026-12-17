"""Shared "too dark to check" guard for the picture-quality checks (image_checks.py, focus_tools.py).

With the grow lights off (mean luma ~0.2-0.5 of 255 measured on the Pi) every check still
computes *something* from sensor noise and gives confident, wrong advice: "sharpness even",
"right side gets 21% less light", "your grow lights flicker" (row noise), "grain 0.4 ok", focus
peaking painting noise, a focus sweep locking a random lens position. Every check therefore
looks at the frame first and answers ``status: "dark"`` instead of a verdict.

Thresholds (0-255 luma, BT.601):

* ``DARK_MEAN_LUMA = 12`` (~5 % of full scale). A lit chamber under auto exposure sits around
  90-130 (AE aims at ~18 % grey); a locked exposure with the lights dimmed to a quarter still
  gives ~25-30. Below 12 the picture is a few digital numbers above black, where noise and
  quantisation are as large as the scene detail the checks measure.
* ``DARK_P95_LUMA = 40``. The brightest 5 % of a usable picture (tray rim, labels, leaves)
  is typically 150-230. If even that 5 % stays below 40 there is no usable light, and the
  percentile ignores a few bright specks (a status LED, a gap in a door: < 5 % of the frame)
  that would otherwise lift the mean.

Dark = mean < 12 OR p95 < 40. A dim but usable chamber (mean >= ~25 with some highlights)
passes both.
"""

from __future__ import annotations

import numpy as np

DARK_MEAN_LUMA = 12.0
DARK_P95_LUMA = 40.0
DARK_MESSAGE = "Too dark to check — turn the grow lights on first."
DARK_ACTION = "Turn the lights on, then tap Re-check."
_STATS_WIDTH = 320  # luma statistics on a subsample at most this wide (fast, same result)


def _luma(a) -> np.ndarray:
    if not isinstance(a, np.ndarray):
        a = np.asarray(a.convert("RGB") if hasattr(a, "convert") else a)
    if a.ndim == 3:
        f = a[..., :3].astype(np.float32)
        return f[..., 0] * 0.299 + f[..., 1] * 0.587 + f[..., 2] * 0.114
    return a.astype(np.float32, copy=False)


def luma_stats(image) -> tuple:
    """(mean luma, 95th-percentile luma) on the 0-255 scale of a PIL image, an (H, W[, 3]) array
    or a (nested) list of 2-D luma patches (e.g. the focus tools' zone crops)."""
    if isinstance(image, (list, tuple)):
        flat = []

        def walk(v):
            if isinstance(v, (list, tuple)):
                for x in v:
                    walk(x)
            else:
                flat.append(_luma(v).ravel())

        walk(image)
        vals = np.concatenate(flat) if flat else np.zeros(1, np.float32)
    else:
        g = _luma(image)
        if g.ndim == 2 and g.shape[1] > _STATS_WIDTH:
            step = -(-g.shape[1] // _STATS_WIDTH)
            g = g[::step, ::step]
        vals = g.ravel()
    if vals.size == 0:
        return 0.0, 0.0
    return float(vals.mean()), float(np.percentile(vals, 95))


def is_dark(mean: float, p95: float) -> bool:
    return mean < DARK_MEAN_LUMA or p95 < DARK_P95_LUMA


def dark_result(mean: float, p95: float, **extra) -> dict:
    """The common JSON body of a check that refused to judge a dark picture."""
    d = {"status": "dark", "dark": True, "message": DARK_MESSAGE, "action": DARK_ACTION,
         "mean_luma": round(float(mean), 2), "p95_luma": round(float(p95), 1),
         "dark_thresholds": {"mean_luma": DARK_MEAN_LUMA, "p95_luma": DARK_P95_LUMA}}
    d.update(extra)
    return d


def darkness(image, **extra):
    """dark_result(...) if ``image`` is too dark to judge, else None."""
    mean, p95 = luma_stats(image)
    return dark_result(mean, p95, **extra) if is_dark(mean, p95) else None


__all__ = ["DARK_MEAN_LUMA", "DARK_P95_LUMA", "DARK_MESSAGE", "DARK_ACTION", "luma_stats", "is_dark",
           "dark_result", "darkness"]
