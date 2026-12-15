"""Tray layout: tray corners -> grid of cells, and cell -> plant_id / genotype / treatment.

``tray.yaml`` (or ``.json``)::

    corners: [[412, 300], [3610, 296], [3622, 2710], [405, 2718]]  # TL, TR, BR, BL, full-res px
    # corners: auto        # the setup wizard's tray_roi if the dataset has one, else detect the
    #                      # tray on the first frame (best effort); any 4-corner quad works
    #                      # (rotated / perspective): cells are mapped with a homography
    rows: 4
    cols: 5
    row_labels: ABCD       # optional (default A, B, C...); columns are numbered 1..cols
    cells:                 # optional per-cell metadata (missing cells get plant_id = cell name)
      A1: {plant_id: WT-1, genotype: Col-0, treatment: control}
      A2: {genotype: Col-0, treatment: drought}
    cells_csv: tray_cells.csv   # optional alternative: CSV with cell,plant_id,genotype,treatment
    margin: 0.0            # optional: grow the tray outline by this fraction of a cell

A CSV can also be passed as the layout itself if it has the columns ``cell,plant_id,genotype,
treatment`` plus geometry rows ``#corners,x1,y1,x2,y2,x3,y3,x4,y4`` and ``#grid,rows,cols``.
"""
from __future__ import annotations

import csv
import hashlib
import json
import string
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from .core import Detection


class LayoutError(ValueError):
    pass


def _load_mapping(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    try:
        import yaml
    except ImportError:  # pragma: no cover - pyyaml ships with both venvs
        raise LayoutError("pyyaml is needed to read YAML layouts (or use a .json layout)")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise LayoutError(f"{path.name}: expected a mapping")
    return data


def _read_cells_csv(path: Path) -> Tuple[dict, dict]:
    cells, geom = {}, {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    header = None
    for row in rows:
        if not row or not any(c.strip() for c in row):
            continue
        key = row[0].strip()
        if key.lower() == "#corners":
            v = [float(x) for x in row[1:9]]
            geom["corners"] = [v[0:2], v[2:4], v[4:6], v[6:8]]
            continue
        if key.lower() == "#grid":
            geom["rows"], geom["cols"] = int(row[1]), int(row[2])
            continue
        if key.startswith("#"):
            continue
        if header is None:
            header = [c.strip().lower() for c in row]
            if "cell" not in header:
                raise LayoutError(f"{path.name}: needs a 'cell' column")
            continue
        rec = {header[i]: row[i].strip() for i in range(min(len(header), len(row)))}
        cell = rec.pop("cell").upper()
        if cell:
            cells[cell] = {k: v for k, v in rec.items() if v}
    return cells, geom


class TrayLayout:
    def __init__(self, rows: int, cols: int, corners=None, row_labels: Optional[str] = None,
                 cells: Optional[Dict[str, dict]] = None, margin: float = 0.0, source: str = ""):
        if not (1 <= int(rows) <= 64 and 1 <= int(cols) <= 64):
            raise LayoutError("rows and cols must be between 1 and 64")
        self.rows, self.cols = int(rows), int(cols)
        labels = row_labels or string.ascii_uppercase
        if isinstance(labels, (list, tuple)):
            labels = [str(x) for x in labels]
        if len(labels) < self.rows:
            raise LayoutError("not enough row_labels for rows")
        self.row_labels = [str(labels[i]) for i in range(self.rows)]
        self.cells_meta = {str(k).upper(): dict(v or {}) for k, v in (cells or {}).items()}
        unknown = set(self.cells_meta) - set(self.cell_names())
        if unknown:
            raise LayoutError(f"cells not in the {self.rows}x{self.cols} grid: {', '.join(sorted(unknown))}")
        self.margin = float(margin or 0.0)
        self.source = source
        self.auto = corners in (None, "auto")
        self.H = self.Hinv = None
        self.corners_source = "" if self.auto else "tray.yaml"
        if not self.auto:
            self.set_corners(corners)

    # -- construction -----------------------------------------------------------------------

    @classmethod
    def load(cls, path) -> "TrayLayout":
        path = Path(path)
        if not path.is_file():
            raise LayoutError(f"layout file not found: {path}")
        if path.suffix.lower() == ".csv":
            cells, geom = _read_cells_csv(path)
            if "rows" not in geom:
                raise LayoutError(f"{path.name}: CSV layouts need a '#grid,rows,cols' row")
            return cls(geom["rows"], geom["cols"], geom.get("corners", "auto"), cells=cells, source=str(path))
        d = _load_mapping(path)
        cells = dict(d.get("cells") or {})
        if d.get("cells_csv"):
            p = Path(d["cells_csv"])
            p = p if p.is_absolute() else path.parent / p
            extra, _g = _read_cells_csv(p)
            for k, v in extra.items():
                cells.setdefault(k, v)
        try:
            return cls(d["rows"], d["cols"], d.get("corners", "auto"), d.get("row_labels"), cells,
                       d.get("margin", 0.0), source=str(path))
        except KeyError as e:
            raise LayoutError(f"{path.name}: missing {e.args[0]!r}")

    def set_corners(self, corners) -> None:
        try:
            c = np.array(corners, np.float64).reshape(4, 2)
        except (TypeError, ValueError):
            raise LayoutError("corners must be four [x, y] points (TL, TR, BR, BL)")
        if not np.isfinite(c).all():
            raise LayoutError("corners must be finite")
        if abs(cv2.contourArea(c.astype(np.float32))) < 100:
            raise LayoutError("corners enclose (almost) no area")
        self.corners = c
        grid = np.array([[0, 0], [self.cols, 0], [self.cols, self.rows], [0, self.rows]], np.float64)
        self.H = cv2.getPerspectiveTransform(grid.astype(np.float32), c.astype(np.float32))
        self.Hinv = np.linalg.inv(self.H)
        self.auto = False

    def ensure_corners(self, image_bgr: np.ndarray, min_frac: Optional[float] = None,
                       log=None) -> None:
        if self.auto or self.H is None:
            c, how = detect_tray_fallback(image_bgr, min_frac, log)
            self.set_corners(c)
            self.corners_source = how

    def pitch_px(self) -> Optional[float]:
        """Mean cell pitch in pixels (the smaller of the two directions), None without corners."""
        if self.H is None:
            return None
        c = self.corners
        top, bottom = np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[3])
        left, right = np.linalg.norm(c[3] - c[0]), np.linalg.norm(c[2] - c[1])
        return float(min(0.5 * (top + bottom) / self.cols, 0.5 * (left + right) / self.rows))

    def to_dict(self) -> dict:
        return {"rows": self.rows, "cols": self.cols,
                "corners": None if self.H is None else [[round(float(v), 2) for v in p] for p in self.corners],
                "row_labels": self.row_labels, "cells": self.cells_meta, "margin": self.margin,
                "source": self.source, "corners_source": self.corners_source}

    def fingerprint(self) -> str:
        return hashlib.sha1(json.dumps({k: v for k, v in self.to_dict().items()
                                        if k not in ("source", "corners_source")},
                                       sort_keys=True).encode()).hexdigest()[:12]

    # -- cells ------------------------------------------------------------------------------

    def cell_names(self) -> List[str]:
        return [f"{r}{c + 1}" for r in self.row_labels for c in range(self.cols)]

    def cell_name(self, r: int, c: int) -> str:
        return f"{self.row_labels[r]}{c + 1}"

    def meta(self, cell: str) -> dict:
        m = self.cells_meta.get(cell, {})
        return {"plant_id": str(m.get("plant_id") or cell), "genotype": str(m.get("genotype") or ""),
                "treatment": str(m.get("treatment") or "")}

    def to_grid(self, xs: np.ndarray, ys: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        pts = np.stack([xs, ys, np.ones_like(xs)], axis=0).astype(np.float64)
        g = self.Hinv @ pts
        return g[0] / g[2], g[1] / g[2]

    def cell_index(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        """Flat cell index (r * cols + c) per point; -1 outside the tray."""
        u, v = self.to_grid(np.asarray(xs, np.float64), np.asarray(ys, np.float64))
        m = self.margin
        ok = (u >= -m) & (u < self.cols + m) & (v >= -m) & (v < self.rows + m)
        c = np.clip(np.floor(u), 0, self.cols - 1).astype(int)
        r = np.clip(np.floor(v), 0, self.rows - 1).astype(int)
        return np.where(ok, r * self.cols + c, -1)

    def cell_overlaps(self, det: Detection, max_samples: int = 200000) -> Dict[int, int]:
        """{flat cell index (or -1 outside): pixel count} for a detection (subsampled if huge)."""
        ys, xs = np.nonzero(det.mask)
        if not len(xs):
            return {}
        step = max(1, int(np.ceil(len(xs) / max_samples)))
        idx = self.cell_index(xs[::step] + det.x0 + 0.5, ys[::step] + det.y0 + 0.5)
        vals, counts = np.unique(idx, return_counts=True)
        return {int(v): int(c) * step for v, c in zip(vals, counts)}

    def cell_mask(self, det: Detection, flat: int) -> np.ndarray:
        """Boolean mask (det's crop coordinates) of the pixels that fall in cell ``flat``."""
        ys, xs = np.nonzero(det.mask)
        out = np.zeros_like(det.mask)
        idx = self.cell_index(xs + det.x0 + 0.5, ys + det.y0 + 0.5)
        sel = idx == flat
        out[ys[sel], xs[sel]] = True
        return out

    def flat_name(self, flat: int) -> str:
        return "" if flat < 0 else self.cell_name(flat // self.cols, flat % self.cols)

    def grid_lines(self) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
        """Pixel segments of the cell grid (for overlays)."""
        segs = []

        def P(u, v):
            p = self.H @ np.array([u, v, 1.0])
            return (p[0] / p[2], p[1] / p[2])
        for c in range(self.cols + 1):
            segs.append((P(c, 0), P(c, self.rows)))
        for r in range(self.rows + 1):
            segs.append((P(0, r), P(self.cols, r)))
        return segs

    def cell_center(self, flat: int) -> Tuple[float, float]:
        r, c = divmod(flat, self.cols)
        p = self.H @ np.array([c + 0.5, r + 0.5, 1.0])
        return (p[0] / p[2], p[1] / p[2])


def _order_corners(pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, np.float64).reshape(-1, 2)
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]])


def detect_tray(image_bgr: np.ndarray, min_frac: float = 0.15) -> np.ndarray:
    """Best-effort tray rectangle: the largest quadrilateral-ish region that contrasts with its
    surroundings and covers at least ``min_frac`` of the frame. Works for a dark tray on a light
    bench (or vice versa). Returns ordered corners (TL, TR, BR, BL). Raises LayoutError if nothing
    plausible. See :func:`detect_tray_fallback` for small (far) trays."""
    H, W = image_bgr.shape[:2]
    f = 1000.0 / max(H, W)
    small = cv2.resize(image_bgr, (max(1, int(W * f)), max(1, int(H * f))), interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (7, 7), 0)
    best, best_area = None, 0.0
    area_img = gray.shape[0] * gray.shape[1]
    for inv in (False, True):
        _t, th = cv2.threshold(gray, 0, 255, (cv2.THRESH_BINARY_INV if inv else cv2.THRESH_BINARY) + cv2.THRESH_OTSU)
        th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
        cnts, _h = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            a = cv2.contourArea(c)
            if a < min_frac * area_img or a > 0.98 * area_img or a <= best_area:
                continue
            hull = cv2.convexHull(c)
            approx = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
            if len(approx) == 4:
                quad = approx.reshape(4, 2)
            else:
                quad = cv2.boxPoints(cv2.minAreaRect(c))
            # the region must look rectangular: fill ratio vs its quad
            if a / max(1.0, cv2.contourArea(quad.astype(np.float32))) < 0.8:
                continue
            best, best_area = quad, a
    if best is None:
        raise LayoutError("could not auto-detect the tray rectangle; give 'corners' in the layout "
                          "(or set the tray outline in the camera's setup wizard)")
    return _order_corners(np.asarray(best, np.float64) / f)


def detect_tray_fallback(image_bgr: np.ndarray, min_frac: Optional[float] = None, log=None):
    """detect_tray with a minimum scaled to the expected tray size (``min_frac``, from mm/px; see
    resolution.tray_min_frac), else the old 15 %; if that finds nothing, retry with the 0.5 % floor
    and warn (a far camera: the tray is ~1 % of the frame with the CM3 Wide at 2 m).
    -> (corners, how) with how = "detected" or "detected_floor"."""
    from .resolution import TRAY_MIN_FRAC, TRAY_MIN_FRAC_FLOOR
    first = TRAY_MIN_FRAC if min_frac is None else float(min_frac)
    try:
        return detect_tray(image_bgr, first), "detected"
    except LayoutError:
        if first <= TRAY_MIN_FRAC_FLOOR:
            raise
    c = detect_tray(image_bgr, TRAY_MIN_FRAC_FLOOR)
    if log:
        log(f"layout: warning: no tray of >= {first * 100:g} % of the frame; used the "
            f"{TRAY_MIN_FRAC_FLOOR * 100:g} % floor (found {cv2.contourArea(c.astype(np.float32)) / (image_bgr.shape[0] * image_bgr.shape[1]) * 100:.2f} %). "
            "Check layout_resolved.json / the overlays, or set the tray outline in the setup wizard")
    return c, "detected_floor"
