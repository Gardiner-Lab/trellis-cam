"""Plant identity over time.

* With a tray layout, identity is the cell: every mask is assigned to the cell it overlaps most;
  a mask that covers two or more cells substantially (touching canopies) is split at the cell
  boundaries and flagged ``touching``; several masks in one cell are united (``multi_part``).
* Without a layout, tracks are matched frame to frame with the Hungarian algorithm on a cost that
  mixes mask IoU and centroid distance, with a distance gate. A detection that covers two or more
  previous plants is split between them by nearest previous-mask pixel and flagged
  ``merged:<other ids>`` -- IDs are never silently merged. Fragments of one previous plant are
  united (``multi_part``). Unmatched detections become new plants (``new``); plants that are not
  found are kept for ``max_missed`` frames so they can be re-acquired, then marked lost.

Distances and areas are physical (the camera may be 0.35-2 m away): :meth:`Tracker.set_scale`
converts the gate (``gate_mm``, else 40 % of the layout's cell pitch, else 11 mm) and the minimum
new-plant area (``min_new_area_mm2``) to pixels. ``gate_px`` / ``min_new_area`` are used as given
when ``fixed_gate`` / a pixel area is requested, and as the fallback when the scale is unknown.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import linear_sum_assignment

from .core import Detection, iou, overlap, split_by_seeds, union
from .layout import TrayLayout

INF = 1e9


@dataclass
class Track:
    label: int
    plant_id: str
    cell: str = ""
    genotype: str = ""
    treatment: str = ""
    centroid: Tuple[float, float] = (0.0, 0.0)
    area: int = 0
    first_t: Optional[float] = None
    last_t: Optional[float] = None
    hits: int = 0
    misses: int = 0
    _det: Optional[Detection] = None
    _loader: Optional[Callable[[], Optional[Detection]]] = field(default=None, repr=False)

    @property
    def det(self) -> Optional[Detection]:
        if self._det is None and self._loader is not None:
            self._det = self._loader()
            self._loader = None
        return self._det

    def observe(self, det: Optional[Detection], t: float, centroid=None, area=None, loader=None) -> None:
        self._det, self._loader = det, loader
        self.centroid = centroid if centroid is not None else det.centroid()
        self.area = int(area if area is not None else det.area)
        self.first_t = t if self.first_t is None else self.first_t
        self.last_t = t
        self.hits += 1
        self.misses = 0

    def to_dict(self) -> dict:
        return {"label": self.label, "plant_id": self.plant_id, "cell": self.cell, "genotype": self.genotype,
                "treatment": self.treatment, "first_t": self.first_t, "last_t": self.last_t,
                "n_frames": self.hits, "missed_since_last": self.misses,
                "last_centroid": [round(self.centroid[0], 1), round(self.centroid[1], 1)],
                "last_area_px": self.area}


@dataclass
class Observation:
    track: Track
    det: Detection
    flags: List[str]


class Tracker:
    def __init__(self, layout: Optional[TrayLayout] = None, gate_px: float = 60.0, gate_factor: float = 1.5,
                 max_missed: int = 12, merge_frac: float = 0.25, fragment_frac: float = 0.3,
                 span_frac: float = 0.2, min_new_area: int = 0, gate_mm: Optional[float] = None,
                 fixed_gate: bool = False, min_new_area_mm2: Optional[float] = None,
                 gate_pitch_frac: float = 0.4):
        self.layout = layout
        self.gate_px = float(gate_px)
        self.gate_mm = None if gate_mm is None else float(gate_mm)
        self.fixed_gate = bool(fixed_gate)
        self.min_new_area_mm2 = None if min_new_area_mm2 is None else float(min_new_area_mm2)
        self.gate_pitch_frac = float(gate_pitch_frac)
        self.gate_eff = self.gate_px  # effective values (set_scale)
        self.gate_source = "px (no scale)"
        self.gate_factor = float(gate_factor)
        self.max_missed = int(max_missed)
        self.merge_frac = float(merge_frac)
        self.fragment_frac = float(fragment_frac)
        self.span_frac = float(span_frac)
        self.min_new_area = int(min_new_area)
        self.min_new_eff = self.min_new_area
        self.tracks: Dict[int, Track] = {}
        self.n_outside = 0

    def describe(self) -> dict:
        """Requested parameters (fingerprinted in run.json); effective pixels: :meth:`effective`."""
        d = {"mode": "layout" if self.layout else "hungarian", "gate_px": self.gate_px,
             "gate_factor": self.gate_factor, "max_missed": self.max_missed, "merge_frac": self.merge_frac,
             "fragment_frac": self.fragment_frac, "span_frac": self.span_frac,
             "min_new_area": self.min_new_area}
        if self.fixed_gate:
            d["fixed_gate"] = True
        if self.gate_mm is not None:
            d["gate_mm"] = self.gate_mm
        if self.min_new_area_mm2 is not None:
            d["min_new_area_mm2"] = self.min_new_area_mm2
        return d

    def set_scale(self, mm_per_px: Optional[float], pitch_px: Optional[float] = None) -> dict:
        """Convert the mm-based gate and minimum new-plant area to pixels for this frame scale.
        Gate: --gate px (fixed) > --gate-mm > gate_pitch_frac x the layout's cell pitch > 11 mm >
        gate_px when the scale is unknown."""
        from .resolution import GATE_MM, mm2_to_px
        if self.fixed_gate:
            self.gate_eff, self.gate_source = self.gate_px, "px (--gate)"
        elif self.gate_mm is not None and mm_per_px:
            self.gate_eff, self.gate_source = self.gate_mm / mm_per_px, f"{self.gate_mm:g} mm"
        elif pitch_px:
            self.gate_eff = self.gate_pitch_frac * pitch_px
            self.gate_source = f"{self.gate_pitch_frac:g} x cell pitch ({pitch_px:.0f} px)"
        elif mm_per_px:
            self.gate_eff, self.gate_source = GATE_MM / mm_per_px, f"{GATE_MM:g} mm (default)"
        else:
            self.gate_eff, self.gate_source = self.gate_px, "px (no scale)"
        if self.min_new_area > 0:
            self.min_new_eff = self.min_new_area
        elif self.min_new_area_mm2 and mm_per_px:
            self.min_new_eff = mm2_to_px(self.min_new_area_mm2, mm_per_px)
        else:
            self.min_new_eff = self.min_new_area
        return self.effective()

    def effective(self) -> dict:
        return {"gate_px": round(self.gate_eff, 2), "gate_source": self.gate_source,
                "min_new_area_px": self.min_new_eff}

    # -- identity helpers ------------------------------------------------------------------

    def _new_track(self, label: Optional[int] = None, cell_flat: Optional[int] = None) -> Track:
        if self.layout is not None and cell_flat is not None:
            label = cell_flat + 1
            cell = self.layout.flat_name(cell_flat)
            meta = self.layout.meta(cell)
            tr = Track(label, meta["plant_id"], cell, meta["genotype"], meta["treatment"])
        else:
            label = label if label is not None else (max(self.tracks) + 1 if self.tracks else 1)
            tr = Track(label, f"P{label:03d}")
        self.tracks[label] = tr
        return tr

    def _miss_others(self, seen: set) -> None:
        for lab, tr in self.tracks.items():
            if lab not in seen:
                tr.misses += 1

    # -- replay (resume) -------------------------------------------------------------------

    def replay(self, plants: Sequence[dict], t: float, load_masks: Callable[[], Dict[int, Detection]]) -> None:
        """Restore state from an already-processed frame's stored results."""
        cache: dict = {}

        def loader_for(label):
            def _load():
                if "m" not in cache:
                    cache["m"] = load_masks() or {}
                return cache["m"].get(label)
            return _load
        seen = set()
        for p in plants:
            lab = int(p["label"])
            tr = self.tracks.get(lab)
            if tr is None:
                tr = Track(lab, p.get("plant_id") or f"P{lab:03d}", p.get("cell", ""), p.get("genotype", ""),
                           p.get("treatment", ""))
                self.tracks[lab] = tr
            tr.observe(None, t, tuple(p.get("centroid") or (0, 0)), p.get("area_px", 0), loader_for(lab))
            seen.add(lab)
        self._miss_others(seen)

    # -- update ----------------------------------------------------------------------------

    def update(self, dets: List[Detection], t: float) -> List[Observation]:
        obs = self._update_layout(dets) if self.layout is not None else self._update_free(dets)
        seen = set()
        for o in obs:
            if o.track.hits == 0:
                o.flags.append("new")
            o.track.observe(o.det, t)
            seen.add(o.track.label)
        self._miss_others(seen)
        for o in obs:
            o.flags[:] = sorted(set(o.flags), key=o.flags.index)
        return obs

    def _update_layout(self, dets: List[Detection]) -> List[Observation]:
        lay = self.layout
        parts: Dict[int, List[Tuple[Detection, List[str]]]] = {}
        for d in dets:
            ov = lay.cell_overlaps(d)
            total = sum(ov.values())
            if not total:
                continue
            if ov.get(-1, 0) > 0.5 * total:
                self.n_outside += 1
                continue
            cells = sorted(((c, n) for c, n in ov.items() if c >= 0), key=lambda x: -x[1])
            big = [c for c, n in cells if n >= self.span_frac * total and n >= max(1, self.min_new_eff)]
            if len(big) >= 2:  # one mask over several cells: split at the cell boundaries
                for c in big:
                    sub = Detection(d.x0, d.y0, lay.cell_mask(d, c), d.score, d.label).tight()
                    if sub.area:
                        others = "+".join(lay.flat_name(o) for o in big if o != c)
                        parts.setdefault(c, []).append((sub, ["touching:" + others]))
            else:
                parts.setdefault(cells[0][0], []).append((d, []))
        out = []
        for c, items in sorted(parts.items()):
            tr = self.tracks.get(c + 1) or self._new_track(cell_flat=c)
            det = union([d for d, _f in items])
            flags = [f for _d, fl in items for f in fl]
            if len(items) > 1:
                flags.append("multi_part")
            if det.area < self.min_new_eff and tr.hits == 0:
                continue
            out.append(Observation(tr, det, flags))
        return out

    def _gate(self, tr: Track) -> float:
        diam = 2.0 * math.sqrt(max(tr.area, 1) / math.pi)
        return max(self.gate_eff, self.gate_factor * diam) * (1.0 + 0.25 * min(tr.misses, 8))

    def _update_free(self, dets: List[Detection]) -> List[Observation]:
        active = [tr for tr in self.tracks.values() if tr.misses <= self.max_missed and tr.det is not None]
        nd, nt = len(dets), len(active)
        O = np.zeros((nd, nt), np.int64)
        areas = [d.area for d in dets]
        for i, d in enumerate(dets):
            for j, tr in enumerate(active):
                O[i, j] = overlap(d, tr.det)
        out: List[Observation] = []
        used_d, used_t = set(), set()

        # 1) merges: a detection covering >= 2 previous plants is split between them
        for i, d in enumerate(dets):
            cover = [j for j in range(nt) if O[i, j] >= self.merge_frac * max(1, active[j].area)]
            if len(cover) < 2:
                continue
            cover = [j for j in cover if j not in used_t]
            if len(cover) < 2:
                continue
            parts = split_by_seeds(d, [active[j].det for j in cover])
            ids = [active[j].plant_id for j in cover]
            for j, part in zip(cover, parts):
                if part.area:
                    others = "+".join(x for x in ids if x != active[j].plant_id)
                    out.append(Observation(active[j], part, ["merged:" + others]))
                    used_t.add(j)
            used_d.add(i)

        # 2) fragments: several detections lying mostly on one previous plant are united
        groups: Dict[int, List[int]] = {}
        for i in range(nd):
            if i in used_d:
                continue
            owners = [j for j in range(nt) if j not in used_t and O[i, j] >= self.fragment_frac * max(1, areas[i])]
            if len(owners) == 1:
                groups.setdefault(owners[0], []).append(i)
        for j, members in groups.items():
            if len(members) >= 2:
                out.append(Observation(active[j], union([dets[i] for i in members]), ["multi_part"]))
                used_t.add(j)
                used_d.update(members)

        # 3) Hungarian on IoU + centroid distance, gated
        rd = [i for i in range(nd) if i not in used_d]
        rt = [j for j in range(nt) if j not in used_t]
        if rd and rt:
            C = np.full((len(rd), len(rt)), INF)
            cents = {i: dets[i].centroid() for i in rd}
            for a, i in enumerate(rd):
                for b, j in enumerate(rt):
                    tr = active[j]
                    dist = math.hypot(cents[i][0] - tr.centroid[0], cents[i][1] - tr.centroid[1])
                    gate = self._gate(tr)
                    v = 0.0
                    if O[i, j]:
                        v = O[i, j] / float(areas[i] + tr.area - O[i, j])
                    if dist > gate and v == 0.0:
                        continue
                    C[a, b] = 0.5 * (1.0 - v) + 0.5 * min(dist / gate, 1.0)
            ra, cb = linear_sum_assignment(C)
            for a, b in zip(ra, cb):
                if C[a, b] >= INF:
                    continue
                i, j = rd[a], rt[b]
                out.append(Observation(active[j], dets[i], []))
                used_d.add(i)
                used_t.add(j)

        # 4) leftovers are new plants (emergence) -- or re-acquired lost ones (handled by gating above)
        for i in range(nd):
            if i in used_d or areas[i] < self.min_new_eff:
                continue
            out.append(Observation(self._new_track(), dets[i], []))
        return out

    def summary(self) -> List[dict]:
        out = []
        for lab in sorted(self.tracks):
            d = self.tracks[lab].to_dict()
            d["status"] = "active" if self.tracks[lab].misses == 0 else (
                "missing" if self.tracks[lab].misses <= self.max_missed else "lost")
            out.append(d)
        return out
