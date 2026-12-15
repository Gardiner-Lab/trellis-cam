"""Per-plant measurements, scale handling, plants.csv / summary.csv writers."""
from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Dict, Iterable, List, Optional

import cv2
import numpy as np

from .core import Detection
from .resolution import plant_flag

PLANT_COLUMNS = ["timestamp_utc", "timestamp_local", "t", "frame", "plant_id", "label", "cell", "genotype",
                 "treatment", "area_px", "area_mm2", "bbox_x", "bbox_y", "bbox_w", "bbox_h", "centroid_x",
                 "centroid_y", "mean_r", "mean_g", "mean_b", "exg_mean", "perimeter_px", "perimeter_mm",
                 "hull_area_px", "solidity", "score", "flags",
                 # height correction (heights.py); empty when there are no side-view heights
                 "height_mm", "height_source", "area_mm2_corrected", "area_correction_factor",
                 "perimeter_mm_corrected",
                 # low-resolution guard (resolution.py): ok / blocky / count_only / too_small
                 "resolution_flag"]
HEIGHT_COLUMNS = ["height_mm", "height_source", "area_mm2_corrected", "area_correction_factor",
                  "perimeter_mm_corrected"]
SUMMARY_COLUMNS = ["plant_id", "label", "cell", "genotype", "treatment", "date", "n_frames",
                   "area_px_median", "area_mm2_median", "area_mm2_max", "rgr_per_day", "emergence_utc",
                   "emergence_local", "emerged_before_start", "first_seen_utc", "last_seen_utc",
                   "n_frames_total", "n_flagged_frames", "notes",
                   "area_mm2_corrected_median", "area_mm2_corrected_max", "height_mm_median", "height_source",
                   "genotype_mean_height_mm"]


def load_scale(data_dir: Path, frame_size=None) -> Optional[dict]:
    """The dashboard's scale.json -> {"mm_per_px": ...} adjusted to ``frame_size`` (W, H) if the
    calibration was made on a frame of a different resolution."""
    p = Path(data_dir) / "scale.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("mm_per_px"), (int, float)) or d["mm_per_px"] <= 0:
        return None
    mm = float(d["mm_per_px"])
    size = d.get("image_size")
    if frame_size and isinstance(size, list) and len(size) == 2 and size[0]:
        mm *= float(size[0]) / float(frame_size[0])
    return {"mm_per_px": mm, "source": "scale.json", "calibrated_on": size, "length_mm": d.get("length_mm")}


def measure(det: Detection, image_bgr: np.ndarray, mm_per_px: Optional[float]) -> dict:
    H, W = image_bgr.shape[:2]
    m = det.mask
    area = int(np.count_nonzero(m))
    x0, y0 = max(0, det.x0), max(0, det.y0)
    x1, y1 = min(W, det.x1), min(H, det.y1)
    crop = image_bgr[y0:y1, x0:x1]
    sub = m[y0 - det.y0:y1 - det.y0, x0 - det.x0:x1 - det.x0]
    px = crop[sub].astype(np.float64)
    if len(px):
        b, g, r = px.mean(axis=0)
        s = px.sum(axis=1) + 1e-6
        exg = float(np.mean((2 * px[:, 1] - px[:, 2] - px[:, 0]) / s))
    else:
        b = g = r = exg = float("nan")
    padded = np.pad(m.astype(np.uint8), 1)
    cnts, _h = cv2.findContours(padded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    perim = float(sum(cv2.arcLength(c, True) for c in cnts))
    if cnts:
        hull = cv2.convexHull(np.concatenate(cnts))
        hull_area = float(cv2.contourArea(hull))
        (_c, (rw, rh), _a) = cv2.minAreaRect(hull)
        span = float(max(rw, rh)) + 1.0  # pixel centres -> pixel edges
    else:
        hull_area = 0.0
        span = 0.0
    hull_area = max(hull_area, float(area)) if area < 50 else hull_area  # tiny blobs: polygon < pixel count
    ys, xs = np.nonzero(m)
    cx = float(xs.mean()) + det.x0 if len(xs) else float("nan")
    cy = float(ys.mean()) + det.y0 if len(ys) else float("nan")
    out = {"area_px": area,
           "area_mm2": round(area * mm_per_px ** 2, 4) if mm_per_px else None,
           "bbox": [det.x0, det.y0, det.w, det.h],
           "centroid": [round(cx, 2), round(cy, 2)],
           "mean_rgb": [round(r, 2), round(g, 2), round(b, 2)],
           "exg_mean": round(exg, 4),
           "perimeter_px": round(perim, 2),
           "perimeter_mm": round(perim * mm_per_px, 3) if mm_per_px else None,
           "hull_area_px": round(hull_area, 1),
           "solidity": round(area / hull_area, 4) if hull_area > 0 else None,
           "score": round(float(det.score), 4),
           "span_px": round(span, 1)}
    return out


def plant_row(frame: dict, p: dict) -> dict:
    bx, by, bw, bh = p["bbox"]
    return {"timestamp_utc": frame["timestamp_utc"], "timestamp_local": frame.get("timestamp_local", ""),
            "t": frame["t"], "frame": frame["frame"], "plant_id": p["plant_id"], "label": p["label"],
            "cell": p.get("cell", ""), "genotype": p.get("genotype", ""), "treatment": p.get("treatment", ""),
            "area_px": p["area_px"], "area_mm2": "" if p.get("area_mm2") is None else p["area_mm2"],
            "bbox_x": bx, "bbox_y": by, "bbox_w": bw, "bbox_h": bh,
            "centroid_x": p["centroid"][0], "centroid_y": p["centroid"][1],
            "mean_r": p["mean_rgb"][0], "mean_g": p["mean_rgb"][1], "mean_b": p["mean_rgb"][2],
            "exg_mean": p["exg_mean"], "perimeter_px": p["perimeter_px"],
            "perimeter_mm": "" if p.get("perimeter_mm") is None else p["perimeter_mm"],
            "hull_area_px": p["hull_area_px"], "solidity": "" if p.get("solidity") is None else p["solidity"],
            "score": p["score"], "flags": ";".join(p.get("flags") or []),
            **{k: ("" if p.get(k) is None else p[k]) for k in HEIGHT_COLUMNS},
            "resolution_flag": plant_flag(p, frame.get("input_scale"))}


def _write_csv(path: Path, columns: List[str], rows: Iterable[dict]) -> int:
    tmp = path.with_suffix(path.suffix + ".tmp")
    n = 0
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
            n += 1
    tmp.replace(path)
    return n


def write_plants_csv(path: Path, frames: List[dict]) -> int:
    return _write_csv(path, PLANT_COLUMNS, (plant_row(f, p) for f in frames for p in f.get("plants", [])))


def summarize(frames: List[dict], emerge_frames: int = 3, min_frames: int = 3) -> List[dict]:
    """Per plant per local day: median area, daily relative growth rate and emergence time.

    ``frames`` are the processed frame records in time order (dark/skipped frames excluded).
    Emergence = first frame of the first run of ``emerge_frames`` consecutive processed frames in
    which the plant is detected; plants already present in the first processed frame are flagged
    ``emerged_before_start`` (their true emergence is unknown)."""
    frames = [f for f in frames if not f.get("skipped")]
    if not frames:
        return []
    seq = {f["frame"]: k for k, f in enumerate(frames)}
    per: Dict[str, dict] = {}
    for f in frames:
        for p in f.get("plants", []):
            rec = per.setdefault(p["plant_id"], {"meta": p, "obs": []})
            rec["obs"].append((seq[f["frame"]], f, p))
    rows = []
    for pid in sorted(per, key=lambda k: (per[k]["meta"].get("cell") or "~", per[k]["meta"]["label"])):
        meta, obs = per[pid]["meta"], per[pid]["obs"]
        emergence = None
        run = 0
        prev_k = None
        for k, f, _p in obs:
            run = run + 1 if prev_k is not None and k == prev_k + 1 else 1
            if run == 1:
                start = f
            if run >= emerge_frames:
                emergence = start
                break
            prev_k = k
        if emergence is None and len(frames) < emerge_frames and obs:
            emergence = obs[0][1]
        before = bool(emergence is not None and seq[emergence["frame"]] == 0)
        notes = []
        if len(obs) < min_frames:
            notes.append("short_lived")
        n_flag = sum(1 for _k, _f, p in obs if any(not x.startswith("new") for x in (p.get("flags") or [])))
        days: Dict[str, list] = defaultdict(list)
        for _k, f, p in obs:
            days[(f.get("timestamp_local") or f["timestamp_utc"])[:10]].append(p)
        prev = None
        for day in sorted(days):
            ps = days[day]
            a_px = median(p["area_px"] for p in ps)
            mm = [p["area_mm2"] for p in ps if p.get("area_mm2") is not None]
            a_mm = median(mm) if mm else None
            corr = [p["area_mm2_corrected"] for p in ps if p.get("area_mm2_corrected") is not None]
            hts = [p["height_mm"] for p in ps if p.get("height_mm") is not None]
            srcs = Counter(p.get("height_source") for p in ps if p.get("height_source"))
            rgr = ""
            if prev is not None and prev[1] > 0 and a_px > 0:
                dd = (datetime.fromisoformat(day) - datetime.fromisoformat(prev[0])).days
                if dd > 0:
                    rgr = round(math.log(a_px / prev[1]) / dd, 5)
            rows.append({"plant_id": pid, "label": meta["label"], "cell": meta.get("cell", ""),
                         "genotype": meta.get("genotype", ""), "treatment": meta.get("treatment", ""),
                         "date": day, "n_frames": len(ps), "area_px_median": round(a_px, 1),
                         "area_mm2_median": "" if a_mm is None else round(a_mm, 3),
                         "area_mm2_max": "" if not mm else round(max(mm), 3), "rgr_per_day": rgr,
                         "emergence_utc": emergence["timestamp_utc"] if emergence else "",
                         "emergence_local": (emergence.get("timestamp_local") or "") if emergence else "",
                         "emerged_before_start": int(before), "first_seen_utc": obs[0][1]["timestamp_utc"],
                         "last_seen_utc": obs[-1][1]["timestamp_utc"], "n_frames_total": len(obs),
                         "n_flagged_frames": n_flag, "notes": ";".join(notes),
                         "area_mm2_corrected_median": round(median(corr), 3) if corr else "",
                         "area_mm2_corrected_max": round(max(corr), 3) if corr else "",
                         "height_mm_median": round(median(hts), 2) if hts else "",
                         "height_source": srcs.most_common(1)[0][0] if srcs else "",
                         "genotype_mean_height_mm": ""})
            prev = (day, a_px)
    # mean canopy height per genotype per day (plants without a genotype form one group)
    by_g: Dict[tuple, list] = defaultdict(list)
    for r in rows:
        if r["height_mm_median"] != "":
            by_g[(r["genotype"] or "", r["date"])].append(r["height_mm_median"])
    for r in rows:
        v = by_g.get((r["genotype"] or "", r["date"]))
        if v:
            r["genotype_mean_height_mm"] = round(sum(v) / len(v), 2)
    return rows


def write_summary_csv(path: Path, frames: List[dict], **kw) -> int:
    return _write_csv(path, SUMMARY_COLUMNS, summarize(frames, **kw))


def utc_iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
