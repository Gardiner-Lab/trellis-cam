"""Plant height from side-view ruler photos, a per-plant height-over-time model, and the
height correction of top-down areas (zero-cost depth baseline, docs/research/DEPTH_SENSING.md).

Why: the top-down camera is a pinhole. A leaf h mm above the soil is closer to the lens, so with
one soil-level px/mm its area is inflated by (D / (D - h))^2, where D is the lens-to-soil
distance: +36 % for a 5 cm plant at D = 35 cm, +10.8 % at 1 m, +5.1 % at 2 m.

Files (all under ``<data_dir>``; the photos are never modified)::

    _sideview/<YYYY-MM-DD>/*.jpg        side-view phone photos with a vertical ruler at the soil line
    _analysis/heights/heights.csv       every height measurement (photo clicks or typed/imported)
    _analysis/heights/settings.json     optional defaults (camera_height_mm, focal_mm, ...)
    _analysis/heights/height_report.*   python -m trellis_segment heights DATA_DIR --report

Click geometry (photo coordinates are full-resolution pixels after EXIF rotation):

* ruler: two points on the ruler a known ``ruler_mm`` apart -> px/mm and the vertical axis u
  (unit vector pointing up along the ruler);
* soil: one point on the soil line at the ruler;
* each plant: the top of the plant; optional base (stem at the soil) used instead of the soil
  line; optional ``depth`` 0..1 between ruler 1 (0) and an optional ruler 2 (1) placed at
  another depth: mm/px is interpolated linearly (pinhole: mm/px is proportional to distance).

height_mm = ((top - soil) . u) * mm_per_px.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from statistics import median
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

SIDEVIEW_DIR = "_sideview"
HEIGHTS_SUBDIR = "_analysis/heights"
HEIGHTS_CSV = "heights.csv"
SETTINGS_JSON = "settings.json"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic"}
LOADABLE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}

COLUMNS = ["id", "date", "time_local", "plant_id", "cell", "height_mm", "source", "image",
           "ruler_x1", "ruler_y1", "ruler_x2", "ruler_y2", "ruler_mm",
           "ruler2_x1", "ruler2_y1", "ruler2_x2", "ruler2_y2", "ruler2_mm", "depth",
           "soil_x", "soil_y", "top_x", "top_y", "base_x", "base_y",
           "px_per_mm", "operator", "note", "warnings", "saved_utc"]
EXPORT_COLUMNS = ["date", "time_local", "plant_id", "cell", "height_mm", "source", "image", "operator", "note"]
SOURCES = ("measured", "interpolated", "extrapolated", "group_median", "none")

# sensor widths (mm) for the --focal-mm fallback: full sensor width, used when the frame shows the
# whole sensor (no crop/zoom). IMX708 (Camera Module 3 / Wide) 4608 x 1.4 um; IMX477 (HQ) 4056 x 1.55 um.
SENSOR_WIDTH_MM = {"cm3": 6.451, "cm3_wide": 6.451, "hq": 6.287}
MIN_CLEARANCE_MM = 20.0      # D must exceed canopy height + this for a correction
TILT_WARN_DEG = 5.0
SIDEWAYS_WARN_MM = 300.0
BASE_OFFSET_WARN_MM = 5.0
MAX_HEIGHT_MM = 3000.0
EPOCH = datetime(2000, 1, 1)


class HeightError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------
# paths & settings


def heights_dir(data_dir) -> Path:
    return Path(data_dir) / HEIGHTS_SUBDIR


def heights_csv(data_dir) -> Path:
    return heights_dir(data_dir) / HEIGHTS_CSV


def sideview_dir(data_dir) -> Path:
    return Path(data_dir) / SIDEVIEW_DIR


def read_settings(data_dir) -> dict:
    p = heights_dir(data_dir) / SETTINGS_JSON
    try:
        d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (OSError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


SETTING_KEYS = {"camera_height_mm": (1.0, None), "scale_height_mm": (0.0, None), "focal_mm": (0.1, None),
                "sensor_width_mm": (0.1, None), "extrapolate_days": (0.0, None)}


def clean_settings(body: dict) -> dict:
    out = {}
    for k, (lo, _hi) in SETTING_KEYS.items():
        if k not in body:
            continue
        v = body[k]
        if v in (None, ""):
            out[k] = None
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise HeightError(f"{k} must be a number")
        if not math.isfinite(v) or v < lo:
            raise HeightError(f"{k} must be >= {lo:g}")
        out[k] = v
    if "method" in body:
        if body["method"] not in ("auto", "linear", "pchip"):
            raise HeightError("method must be auto, linear or pchip")
        out["method"] = body["method"]
    return out


def write_settings(data_dir, body: dict) -> dict:
    cur = read_settings(data_dir)
    for k, v in clean_settings(body).items():
        if v is None:
            cur.pop(k, None)
        else:
            cur[k] = v
    _atomic_text(heights_dir(data_dir) / SETTINGS_JSON, json.dumps(cur, indent=2))
    return cur


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


# ---------------------------------------------------------------------------------------------
# click geometry


def _pt(v, what: str) -> Tuple[float, float]:
    try:
        x, y = float(v[0]), float(v[1])
    except (TypeError, ValueError, IndexError, KeyError):
        raise HeightError(f"{what}: expected a point [x, y]")
    if not (math.isfinite(x) and math.isfinite(y)) or x < -1 or y < -1 or x > 1e5 or y > 1e5:
        raise HeightError(f"{what}: point out of range")
    return x, y


def ruler_scale(p1, p2, length_mm: float) -> float:
    """px/mm from two clicks ``length_mm`` apart on the ruler."""
    (x1, y1), (x2, y2) = _pt(p1, "ruler mark 1"), _pt(p2, "ruler mark 2")
    try:
        length_mm = float(length_mm)
    except (TypeError, ValueError):
        raise HeightError("ruler length (mm) must be a number")
    if not length_mm > 0:
        raise HeightError("ruler length (mm) must be > 0")
    d = math.hypot(x2 - x1, y2 - y1)
    if d < 2:
        raise HeightError("the two ruler marks are the same point")
    return d / length_mm


def ruler_up(p1, p2) -> Tuple[float, float]:
    """Unit vector along the ruler pointing up in the image (towards smaller y)."""
    (x1, y1), (x2, y2) = _pt(p1, "ruler mark 1"), _pt(p2, "ruler mark 2")
    dx, dy = x2 - x1, y2 - y1
    n = math.hypot(dx, dy) or 1.0
    ux, uy = dx / n, dy / n
    if uy > 0 or (uy == 0 and ux < 0):
        ux, uy = -ux, -uy
    return ux, uy


def ruler_tilt_deg(p1, p2) -> float:
    ux, uy = ruler_up(p1, p2)
    return math.degrees(math.atan2(abs(ux), -uy))


def height_from_clicks(soil, top, up: Tuple[float, float], px_per_mm: float) -> float:
    """Height (mm) of ``top`` above the soil line through ``soil`` (perpendicular to the ruler)."""
    (sx, sy), (tx, ty) = _pt(soil, "soil line"), _pt(top, "plant top")
    return ((tx - sx) * up[0] + (ty - sy) * up[1]) / px_per_mm


def measure_photo(clicks: dict) -> dict:
    """Heights from one photo's clicks.

    clicks = {"ruler": {"p1": [x,y], "p2": [x,y], "mm": 100},
              "ruler2": {...} (optional, another depth), "soil": [x,y],
              "plants": [{"plant_id"|"cell": ..., "top": [x,y], "base": [x,y]?, "depth": 0..1?, "note"?}]}
    -> {"px_per_mm", "px_per_mm2", "tilt_deg", "warnings": [...],
        "plants": [{..., "height_mm", "px_per_mm", "warnings": [...]}]}"""
    if not isinstance(clicks, dict):
        raise HeightError("clicks must be an object")
    r = clicks.get("ruler") or {}
    if not isinstance(r, dict):
        raise HeightError("ruler must be an object")
    s1 = ruler_scale(r.get("p1"), r.get("p2"), r.get("mm"))
    up = ruler_up(r["p1"], r["p2"])
    soil = _pt(clicks.get("soil"), "soil line")
    warnings = []
    tilt = ruler_tilt_deg(r["p1"], r["p2"])
    if tilt > TILT_WARN_DEG:
        warnings.append(f"ruler is {tilt:.1f} deg from vertical: hold the phone level and the ruler upright "
                        "(heights are measured along the ruler)")
    span = math.hypot(r["p2"][0] - r["p1"][0], r["p2"][1] - r["p1"][1])
    if span < 150:
        warnings.append(f"ruler marks are only {span:.0f} px apart: click marks further apart (e.g. 0 and 100 mm) "
                        "for a precise scale")
    s2 = None
    r2 = clicks.get("ruler2")
    if isinstance(r2, dict) and r2.get("p1") is not None and r2.get("p2") is not None:
        s2 = ruler_scale(r2.get("p1"), r2.get("p2"), r2.get("mm") or r.get("mm"))
        diff = abs(s2 / s1 - 1)
        if diff > 0.02:
            warnings.append(f"the two rulers differ by {100 * diff:.0f} % in scale: set each plant's depth "
                            "(0 = ruler 1, 1 = ruler 2)")
    out_plants = []
    for k, p in enumerate(clicks.get("plants") or []):
        if not isinstance(p, dict):
            raise HeightError(f"plant {k + 1}: expected an object")
        key = str(p.get("plant_id") or p.get("cell") or "").strip()
        if not key:
            raise HeightError(f"plant {k + 1}: choose a plant ID or cell")
        top = _pt(p.get("top"), f"plant {key} top")
        base = _pt(p["base"], f"plant {key} base") if p.get("base") is not None else None
        try:
            depth = float(p.get("depth") or 0.0)
        except (TypeError, ValueError):
            raise HeightError(f"plant {key}: depth must be a number 0..1")
        if not 0.0 <= depth <= 1.0:
            raise HeightError(f"plant {key}: depth must be between 0 (ruler 1) and 1 (ruler 2)")
        if depth and s2 is None:
            raise HeightError(f"plant {key}: a depth needs a second ruler")
        mmpp = (1 - depth) / s1 + (depth / s2 if s2 else 0.0)
        ref = base if base is not None else soil
        h = height_from_clicks(ref, top, up, 1.0 / mmpp)
        pw = []
        if h <= 0:
            raise HeightError(f"plant {key}: the top is not above the soil line")
        side = abs((top[0] - soil[0]) * -up[1] + (top[1] - soil[1]) * up[0]) * mmpp
        if side > SIDEWAYS_WARN_MM and s2 is None:
            pw.append(f"top is {side:.0f} mm sideways from the ruler: check the phone was square to the row "
                      "(same distance to ruler and plant), or move the ruler closer")
        if base is not None:
            off = height_from_clicks(soil, base, up, 1.0 / mmpp)
            if abs(off) > BASE_OFFSET_WARN_MM:
                pw.append(f"plant base is {off:+.0f} mm from the ruler's soil line: the plant is not in the "
                          "ruler's plane (scale differs); move the ruler or add a second ruler")
        elif depth:
            pw.append("depth set without a base click: the height is measured from ruler 1's soil line")
        out_plants.append({"plant_id": str(p.get("plant_id") or "").strip(), "cell": str(p.get("cell") or "").strip(),
                           "top": list(top), "base": list(base) if base else None, "depth": depth,
                           "height_mm": round(h, 2), "px_per_mm": round(1.0 / mmpp, 5), "warnings": pw,
                           "note": str(p.get("note") or "")[:200]})
    return {"px_per_mm": round(s1, 5), "px_per_mm2": round(s2, 5) if s2 else None, "tilt_deg": round(tilt, 2),
            "up": [round(up[0], 5), round(up[1], 5)], "warnings": warnings, "plants": out_plants}


# ---------------------------------------------------------------------------------------------
# photo dates


def photo_datetime(path) -> Tuple[Optional[datetime], str]:
    """Local (naive) time a photo was taken: EXIF DateTimeOriginal, else the YYYY-MM-DD folder
    name (noon), else the file time. -> (datetime, "exif" | "folder" | "mtime")."""
    path = Path(path)
    try:
        from PIL import Image
        with Image.open(path) as im:
            ex = im.getexif()
            raw = None
            try:
                raw = ex.get_ifd(0x8769).get(36867)
            except Exception:  # noqa: BLE001 - odd EXIF blocks
                raw = None
            raw = raw or ex.get(306)
        if raw:
            return datetime.strptime(str(raw).strip().rstrip("\x00")[:19], "%Y:%m:%d %H:%M:%S"), "exif"
    except Exception:  # noqa: BLE001 - not an image PIL can read (HEIC), corrupt EXIF
        pass
    for part in reversed(path.parent.parts):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", part):
            try:
                return datetime.fromisoformat(part + "T12:00:00"), "folder"
            except ValueError:
                break
    try:
        return datetime.fromtimestamp(path.stat().st_mtime), "mtime"
    except OSError:
        return None, "unknown"


def list_photos(data_dir) -> List[dict]:
    root = sideview_dir(data_dir)
    out = []
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS or p.name.startswith("."):
            continue
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in PurePosixPath(rel).parts):
            continue
        dt, src = photo_datetime(p)
        out.append({"rel": rel, "date": dt.date().isoformat() if dt else "", "time_local":
                    dt.strftime("%H:%M:%S") if dt else "", "date_source": src,
                    "loadable": p.suffix.lower() in LOADABLE_EXTS})
    out.sort(key=lambda d: (d["date"], d["time_local"], d["rel"]))
    return out


def add_photos(data_dir, src_dir) -> List[str]:
    """Copy side-view photos from any folder into _sideview/<date>/ (originals are only read)."""
    import shutil
    src_dir = Path(src_dir)
    if not src_dir.is_dir():
        raise HeightError(f"{src_dir} is not a folder")
    done = []
    for p in sorted(src_dir.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS or p.name.startswith("."):
            continue
        dt, _src = photo_datetime(p)
        day = dt.date().isoformat() if dt else "undated"
        dest = sideview_dir(data_dir) / day / p.name
        if dest.exists() and dest.stat().st_size == p.stat().st_size:
            continue
        if dest.exists():
            dest = dest.with_name(f"{p.stem}_{uuid.uuid4().hex[:6]}{p.suffix}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
        done.append(dest.relative_to(sideview_dir(data_dir)).as_posix())
    return done


# ---------------------------------------------------------------------------------------------
# heights.csv


def read_heights(path) -> List[dict]:
    path = Path(path)
    if not path.is_file():
        return []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = []
        for r in csv.DictReader(fh):
            rows.append({c: (r.get(c) or "") for c in COLUMNS})
    return rows


def write_heights(path, rows: Iterable[dict]) -> int:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    n = 0
    for r in sorted(rows, key=lambda r: (r.get("date", ""), r.get("time_local", ""), r.get("image", ""),
                                         r.get("plant_id", ""), r.get("cell", ""))):
        w.writerow({c: _fmt(r.get(c)) for c in COLUMNS})
        n += 1
    _atomic_text(Path(path), buf.getvalue())
    return n


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.6g}" if abs(v) < 1e6 else str(v)
    return str(v)


def known_plants(data_dir, layout_path=None) -> dict:
    """Plant IDs and cells a measurement may refer to: tray layout cells (+ their plant_ids) and
    the segmenter's tracks.json. -> {"cells": [...], "plant_ids": [...], "meta": {pid: {...}},
    "cell_of": {pid: cell}}"""
    data_dir = Path(data_dir)
    cells, meta = [], {}
    try:
        from .layout import TrayLayout
        from .pipeline import find_layout
        lp = Path(layout_path) if layout_path else find_layout(data_dir)
        if lp is not None:
            lay = TrayLayout.load(lp)
            cells = lay.cell_names()
            for c in cells:
                m = lay.meta(c)
                pid = str(m.get("plant_id") or c)
                meta[pid] = {"cell": c, "genotype": m.get("genotype", "") or "", "treatment": m.get("treatment", "") or ""}
    except Exception:  # noqa: BLE001 - a broken layout must not block height entry
        pass
    tj = data_dir / "_analysis" / "segment" / "tracks.json"
    try:
        tracks = json.loads(tj.read_text(encoding="utf-8")).get("tracks", []) if tj.is_file() else []
    except (OSError, ValueError, AttributeError):
        tracks = []
    for t in tracks:
        pid = str(t.get("plant_id") or "")
        if pid:
            meta.setdefault(pid, {"cell": t.get("cell") or "", "genotype": t.get("genotype") or "",
                                  "treatment": t.get("treatment") or ""})
    return {"cells": cells, "plant_ids": sorted(meta, key=lambda p: (meta[p]["cell"] or "~", p)), "meta": meta,
            "cell_of": {p: m["cell"] for p, m in meta.items()}}


def resolve_key(value: str, known: Optional[dict]) -> Tuple[str, str]:
    """A plant ID or cell name -> (plant_id, cell). Raises HeightError for unknown names when the
    dataset has a layout or tracks."""
    v = str(value or "").strip()
    if not v:
        raise HeightError("missing plant_id / cell")
    if len(v) > 64 or any(ch in v for ch in "\r\n\t,;\"") or v.startswith(("=", "+", "-", "@")):
        raise HeightError(f"invalid plant_id / cell {v!r}")
    if not known or not (known.get("plant_ids") or known.get("cells")):
        return v, ""
    if v in known["meta"]:
        return v, known["meta"][v]["cell"]
    up = v.upper()
    if up in known["cells"]:
        pids = [p for p, c in known["cell_of"].items() if c == up]
        return (pids[0] if len(pids) == 1 else ""), up
    raise HeightError(f"unknown plant_id / cell {v!r} (not in tray.yaml or tracks.json)")


def parse_date(value: str) -> Tuple[str, str]:
    """'2026-12-03', '2026-12-03 14:05', '2026-12-03T14:05:00' -> (date, time or '')."""
    v = str(value or "").strip()
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}(?::\d{2})?))?", v)
    if not m:
        raise HeightError(f"date {v!r} is not YYYY-MM-DD")
    try:
        datetime.fromisoformat(m.group(1))
        tm = m.group(2) or ""
        if tm:
            tm = datetime.strptime(tm if tm.count(":") == 2 else tm + ":00", "%H:%M:%S").strftime("%H:%M:%S")
    except ValueError:
        raise HeightError(f"date {v!r} is not a valid date")
    return m.group(1), tm


def parse_height(value) -> float:
    try:
        h = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        raise HeightError(f"height_mm {value!r} is not a number")
    if not math.isfinite(h) or h < 0 or h > MAX_HEIGHT_MM:
        raise HeightError(f"height_mm {value!r} must be between 0 and {MAX_HEIGHT_MM:g} mm")
    return h


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def manual_row(date_s: str, key: str, height_mm, note: str = "", operator: str = "", known=None,
               source: str = "manual") -> dict:
    d, tm = parse_date(date_s)
    pid, cell = resolve_key(key, known)
    h = parse_height(height_mm)
    return {"id": uuid.uuid4().hex[:12], "date": d, "time_local": tm, "plant_id": pid, "cell": cell,
            "height_mm": round(h, 2), "source": source, "note": _clean_text(note, 200),
            "operator": _clean_text(operator, 16), "saved_utc": _now()}


def _clean_text(v, n: int) -> str:
    s = re.sub(r"[\r\n\t]+", " ", str(v or "")).strip()[:n]
    return ("'" + s) if s.startswith(("=", "+", "-", "@")) else s  # no spreadsheet formulas


def parse_import(text: str, known=None) -> Tuple[List[dict], List[str]]:
    """Plain CSV ``date, plant_id|cell, height_mm[, note]`` (header optional; a heights.csv /
    --export file also works) -> (good rows, error messages for rejected lines)."""
    rows, errors = [], []
    reader = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not reader:
        return rows, ["the file is empty"]
    head = [c.strip().lower() for c in reader[0]]
    start = 0
    idx = {"date": 0, "key": 1, "height": 2, "note": 3, "operator": None, "time": None}
    if head and not re.match(r"^\d{4}-", head[0] if head else ""):
        start = 1
        names = {n: i for i, n in enumerate(head)}
        key_col = next((names[n] for n in ("plant_id", "cell", "plant", "plant_id|cell", "id") if n in names), None)
        if "date" not in names or "height_mm" not in names and "height" not in names or key_col is None:
            return rows, ["header must have date, plant_id (or cell) and height_mm columns"]
        idx = {"date": names["date"], "key": key_col, "height": names.get("height_mm", names.get("height")),
               "note": names.get("note"), "operator": names.get("operator"), "time": names.get("time_local"),
               "cell": names.get("cell") if key_col != names.get("cell") else None}
    for n, rec in enumerate(reader[start:], start=start + 1):
        if not rec or all(not c.strip() for c in rec) or rec[0].lstrip().startswith("#"):
            continue
        get = lambda k: (rec[idx[k]] if idx.get(k) is not None and idx[k] < len(rec) else "")  # noqa: E731
        try:
            key = get("key").strip() or (get("cell").strip() if idx.get("cell") is not None else "")
            ds = get("date").strip() + ((" " + get("time").strip()) if get("time").strip() else "")
            if get("height").strip() == "":
                raise HeightError("height_mm is empty")
            r = manual_row(ds, key, get("height"), note=get("note"), operator=get("operator"), known=known,
                           source="import")
            rows.append(r)
        except HeightError as e:
            errors.append(f"line {n}: {e}")
    return rows, errors


def import_csv(data_dir, src, known=None) -> Tuple[int, List[str]]:
    """Add the good rows of a hand-measured CSV to heights.csv. A row for the same date and plant
    as an earlier imported/typed row replaces it (re-importing a corrected file is safe)."""
    text = Path(src).read_text(encoding="utf-8-sig") if not isinstance(src, str) or "\n" not in src else src
    if known is None:
        known = known_plants(data_dir)
    good, errors = parse_import(text, known)
    if good:
        add_rows(data_dir, good)
    return len(good), errors


def add_rows(data_dir, new: List[dict]) -> int:
    path = heights_csv(data_dir)
    rows = read_heights(path)
    keys = {(r["date"], r["plant_id"] or "", r["cell"] or "") for r in new}
    rows = [r for r in rows if not (r["source"] in ("manual", "import") and
                                    (r["date"], r["plant_id"] or "", r["cell"] or "") in keys)]
    rows.extend(new)
    return write_heights(path, rows)


def delete_row(data_dir, row_id: str) -> bool:
    path = heights_csv(data_dir)
    rows = read_heights(path)
    keep = [r for r in rows if r["id"] != row_id]
    if len(keep) == len(rows):
        return False
    write_heights(path, keep)
    return True


def export_csv(data_dir) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=EXPORT_COLUMNS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in read_heights(heights_csv(data_dir)):
        w.writerow(r)
    return buf.getvalue()


def save_photo(data_dir, image_rel: str, clicks: dict, operator: str = "", known=None) -> dict:
    """Measure one photo's clicks and replace that photo's rows in heights.csv."""
    root = sideview_dir(data_dir)
    p = (root / image_rel)
    if not p.is_file():
        raise HeightError("no such side-view photo")
    res = measure_photo(clicks)
    if known is None:
        known = known_plants(data_dir)
    dt, dsrc = photo_datetime(p)
    if dt is None:
        raise HeightError("cannot tell when this photo was taken (no EXIF date, no YYYY-MM-DD folder)")
    r1 = clicks["ruler"]
    r2 = clicks.get("ruler2") if isinstance(clicks.get("ruler2"), dict) and clicks["ruler2"].get("p1") else None
    image = f"{SIDEVIEW_DIR}/{image_rel}"
    new = []
    for pl in res["plants"]:
        pid, cell = resolve_key(pl["plant_id"] or pl["cell"], known)
        warn = res["warnings"] + pl["warnings"]
        if dsrc != "exif":
            warn = warn + [f"photo date from the {dsrc}, not EXIF"]
        new.append({"id": uuid.uuid4().hex[:12], "date": dt.date().isoformat(), "time_local": dt.strftime("%H:%M:%S"),
                    "plant_id": pid, "cell": cell, "height_mm": pl["height_mm"], "source": "photo", "image": image,
                    "ruler_x1": r1["p1"][0], "ruler_y1": r1["p1"][1], "ruler_x2": r1["p2"][0], "ruler_y2": r1["p2"][1],
                    "ruler_mm": float(r1["mm"]),
                    "ruler2_x1": r2["p1"][0] if r2 else None, "ruler2_y1": r2["p1"][1] if r2 else None,
                    "ruler2_x2": r2["p2"][0] if r2 else None, "ruler2_y2": r2["p2"][1] if r2 else None,
                    "ruler2_mm": float(r2.get("mm") or r1["mm"]) if r2 else None, "depth": pl["depth"] or None,
                    "soil_x": clicks["soil"][0], "soil_y": clicks["soil"][1], "top_x": pl["top"][0], "top_y": pl["top"][1],
                    "base_x": pl["base"][0] if pl["base"] else None, "base_y": pl["base"][1] if pl["base"] else None,
                    "px_per_mm": pl["px_per_mm"], "operator": _clean_text(operator, 16), "note": _clean_text(pl["note"], 200),
                    "warnings": " | ".join(warn), "saved_utc": _now()})
    path = heights_csv(data_dir)
    rows = [r for r in read_heights(path) if r["image"] != image]
    rows.extend(new)
    write_heights(path, rows)
    res.update(rows=new, date=dt.date().isoformat(), date_source=dsrc)
    return res


def photo_clicks(rows: List[dict], image: str) -> Optional[dict]:
    """Rebuild the click set of one photo from its heights.csv rows (for re-editing)."""
    mine = [r for r in rows if r["image"] == image]
    if not mine:
        return None
    r = mine[0]
    f = lambda v: float(v) if v not in ("", None) else None  # noqa: E731
    out = {"ruler": {"p1": [f(r["ruler_x1"]), f(r["ruler_y1"])], "p2": [f(r["ruler_x2"]), f(r["ruler_y2"])],
                     "mm": f(r["ruler_mm"])},
           "soil": [f(r["soil_x"]), f(r["soil_y"])], "operator": r["operator"], "plants": []}
    if r["ruler2_x1"]:
        out["ruler2"] = {"p1": [f(r["ruler2_x1"]), f(r["ruler2_y1"])], "p2": [f(r["ruler2_x2"]), f(r["ruler2_y2"])],
                         "mm": f(r["ruler2_mm"])}
    for m in mine:
        out["plants"].append({"plant_id": m["plant_id"], "cell": m["cell"], "top": [f(m["top_x"]), f(m["top_y"])],
                              "base": [f(m["base_x"]), f(m["base_y"])] if m["base_x"] else None,
                              "depth": f(m["depth"]) or 0, "note": m["note"], "height_mm": f(m["height_mm"])})
    return out


# ---------------------------------------------------------------------------------------------
# time helpers (local wall-clock days; heights are measured by people in local time)


def local_days(dt: datetime) -> float:
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return (dt - EPOCH).total_seconds() / 86400.0


def days_to_local(d: float) -> datetime:
    return EPOCH + timedelta(days=d)


def row_days(r: dict) -> float:
    tm = r.get("time_local") or "12:00:00"
    return local_days(datetime.fromisoformat(f"{r['date']}T{tm}"))


def frame_days(frame: dict) -> Optional[float]:
    s = frame.get("timestamp_local") or frame.get("timestamp_utc") or ""
    try:
        return local_days(datetime.fromisoformat(s.replace("Z", "+00:00")))
    except ValueError:
        return None


# ---------------------------------------------------------------------------------------------
# height model


def pava(ys: Sequence[float], ws: Sequence[float]) -> List[float]:
    """Isotonic (non-decreasing) least-squares fit: pool adjacent violators."""
    blocks: List[list] = []
    for y, w in zip(ys, ws):
        blocks.append([y * w, w, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            b = blocks.pop()
            blocks[-1][0] += b[0]
            blocks[-1][1] += b[1]
            blocks[-1][2] += b[2]
    out: List[float] = []
    for s, w, n in blocks:
        out += [s / w] * n
    return out


def _pchip():
    try:
        from scipy.interpolate import PchipInterpolator
        return PchipInterpolator
    except Exception:  # noqa: BLE001 - scipy missing (e.g. a minimal SAM venv)
        return None


class Curve:
    """Monotone height-over-time curve of one plant (or cell) from its measurements."""

    def __init__(self, pts: Sequence[Tuple[float, float]], t_start: Optional[float] = None,
                 method: str = "auto", extrapolate_days: float = 0.0, window_days: float = 0.5):
        by_t: Dict[float, List[float]] = defaultdict(list)
        for t, h in pts:
            by_t[round(t, 6)].append(h)
        ts = sorted(by_t)
        if not ts:
            raise ValueError("no measurements")
        raw = [float(np.mean(by_t[t])) for t in ts]
        self.ts = np.array(ts, float)
        self.raw = raw
        self.hs = np.array(pava(raw, [len(by_t[t]) for t in ts]), float)
        self.window = float(window_days)
        self.extrap = max(0.0, float(extrapolate_days or 0.0))
        self.t_start = t_start if (t_start is not None and t_start < self.ts[0] - 1e-9) else None
        kt = ([self.t_start] if self.t_start is not None else []) + list(self.ts)
        kh = ([0.0] if self.t_start is not None else []) + list(self.hs)
        self.kt, self.kh = np.array(kt), np.array(kh)
        P = _pchip() if method in ("auto", "pchip") else None
        if method == "pchip" and P is None:
            raise HeightError("pchip interpolation needs scipy")
        self.method = "pchip" if (P is not None and len(kt) >= 3) else "linear"
        self._f = P(self.kt, self.kh) if self.method == "pchip" else None
        if len(self.ts) >= 2:
            self.slope = max(0.0, (self.hs[-1] - self.hs[-2]) / (self.ts[-1] - self.ts[-2]))
        elif self.t_start is not None:
            self.slope = self.hs[-1] / (self.ts[-1] - self.t_start)
        else:
            self.slope = 0.0

    def __call__(self, t: float) -> Tuple[float, str]:
        ts, hs = self.ts, self.hs
        near = float(np.min(np.abs(ts - t))) <= self.window
        if t > ts[-1]:
            h = hs[-1] + (self.slope * min(t - ts[-1], self.extrap) if self.extrap else 0.0)
            return float(h), ("measured" if near else "extrapolated")
        if t < self.kt[0]:
            if self.t_start is not None:
                return 0.0, "interpolated"  # before the run started
            return float(hs[0]), ("measured" if near else "extrapolated")
        h = float(self._f(t)) if self._f is not None else float(np.interp(t, self.kt, self.kh))
        return max(0.0, h), ("measured" if near else "interpolated")


class HeightModel:
    """Per-plant heights over time from heights.csv rows.

    ``plants``: {plant_id: {"cell", "genotype"}} of the segmented plants. A row matches a plant by
    plant_id, or by cell when exactly one plant has that cell. Plants without measurements get
    the median of the curves in their cell, then genotype, then the whole tray
    (``group_median``)."""

    def __init__(self, rows: Iterable[dict], plants: Optional[Dict[str, dict]] = None,
                 t_start: Optional[float] = None, method: str = "auto", extrapolate_days: float = 0.0,
                 window_h: float = 12.0):
        self.plants = {k: dict(v or {}) for k, v in (plants or {}).items()}
        cell_pids: Dict[str, List[str]] = defaultdict(list)
        for pid, m in self.plants.items():
            if m.get("cell"):
                cell_pids[str(m["cell"]).upper()].append(pid)
        own: Dict[str, list] = defaultdict(list)
        cellonly: Dict[str, list] = defaultdict(list)
        self.points: Dict[str, list] = defaultdict(list)
        for r in rows:
            try:
                h = float(r["height_mm"])
                t = row_days(r)
            except (KeyError, TypeError, ValueError):
                continue
            pid, cell = (r.get("plant_id") or "").strip(), (r.get("cell") or "").strip().upper()
            if pid and (pid in self.plants or not cell):
                own[pid].append((t, h))
            elif cell and len(cell_pids.get(cell, [])) == 1:
                own[cell_pids[cell][0]].append((t, h))
            elif cell:
                cellonly[cell].append((t, h))
            elif pid:
                own[pid].append((t, h))
        kw = dict(t_start=t_start, method=method, extrapolate_days=extrapolate_days, window_days=window_h / 24.0)
        self.curves = {pid: Curve(pts, **kw) for pid, pts in own.items() if pts}
        self.cell_curves = {c: Curve(pts, **kw) for c, pts in cellonly.items() if pts}
        for pid, pts in own.items():
            self.points[pid] = sorted(pts)
        for c, pts in cellonly.items():
            self.points["cell:" + c] = sorted(pts)
        self.t_start, self.method, self.extrapolate_days = t_start, method, extrapolate_days
        self._gcache: Dict[tuple, Optional[float]] = {}

    @property
    def empty(self) -> bool:
        return not self.curves and not self.cell_curves

    def measurement_days(self) -> List[str]:
        return sorted({days_to_local(t).date().isoformat() for pts in self.points.values() for t, _h in pts})

    def _group(self, kind: str, value: str) -> List[Curve]:
        if kind == "cell":
            out = [c for pid, c in self.curves.items()
                   if str(self.plants.get(pid, {}).get("cell") or "").upper() == value]
            if value in self.cell_curves:
                out.append(self.cell_curves[value])
            return out
        if kind == "genotype":
            return [c for pid, c in self.curves.items() if (self.plants.get(pid, {}).get("genotype") or "") == value]
        return list(self.curves.values()) + list(self.cell_curves.values())

    def _median(self, kind: str, value: str, t: float) -> Optional[float]:
        key = (kind, value, round(t, 6))
        if key not in self._gcache:
            cs = self._group(kind, value)
            self._gcache[key] = float(median(c(t)[0] for c in cs)) if cs else None
        return self._gcache[key]

    def height(self, plant_id: str, t: float, cell: str = "", genotype: str = "") -> Tuple[Optional[float], str, str]:
        """-> (height_mm or None, source, detail) at local-day time ``t``."""
        c = self.curves.get(plant_id)
        if c is not None:
            h, kind = c(t)
            return h, kind, ""
        m = self.plants.get(plant_id, {})
        cell = str(cell or m.get("cell") or "").upper()
        genotype = genotype or m.get("genotype") or ""
        for kind, value in (("cell", cell), ("genotype", genotype), ("tray", "")):
            if kind != "tray" and not value:
                continue
            v = self._median(kind, value, t)
            if v is not None:
                return v, "group_median", f"{kind}:{value}" if value else "tray"
        return None, "none", ""

    def describe(self) -> dict:
        return {"n_measured_plants": len(self.curves), "n_cell_only": len(self.cell_curves),
                "n_measurements": sum(len(v) for v in self.points.values()),
                "measurement_days": self.measurement_days(),
                "method": sorted({c.method for c in list(self.curves.values()) + list(self.cell_curves.values())}),
                "extrapolate_days": self.extrapolate_days,
                "start_local": days_to_local(self.t_start).isoformat(timespec="minutes") if self.t_start else None}


# ---------------------------------------------------------------------------------------------
# scale vs height and the area correction


class ScaleModel:
    """mm/px as a function of canopy height h (mm above the soil).

    * ``profile``: trellis_calib two-height pinhole model, ``prof.mm_per_px(h, size)``;
    * ``pinhole``: mm/px(h) = mm/px(h_ref) * (D - h) / (D - h_ref), D = lens-to-soil distance.
      The absolute soil px/mm comes from scale.json in the pipeline, or from --focal-mm and the
      sensor width (mm/px(0) = D * sensor_w / (focal * image_w)) when there is no scale.json.
    Heights with D <= h + 20 mm are refused (None)."""

    def __init__(self, kind: str, D: Optional[float] = None, profile=None, focal_mm: Optional[float] = None,
                 sensor_width_mm: Optional[float] = None, source: str = ""):
        self.kind, self.D, self.profile, self.source = kind, D, profile, source
        self.focal_mm, self.sensor_width_mm = focal_mm, sensor_width_mm

    def ok(self, h: float) -> bool:
        return self.D is None or self.D > h + MIN_CLEARANCE_MM

    def mm_per_px(self, h: float, size=None) -> Optional[float]:
        if not self.ok(h):
            return None
        if self.kind == "profile":
            try:
                return self.profile.mm_per_px(h, size)
            except ValueError:  # frame with another aspect ratio than the calibration
                return None
        if self.focal_mm and self.sensor_width_mm and size:
            return self.D * self.sensor_width_mm / (self.focal_mm * float(size[0])) * (self.D - h) / self.D
        return None

    def factor(self, h: float, h_ref: float = 0.0, size=None) -> Optional[float]:
        """Linear scale factor mm/px(h) / mm/px(h_ref)."""
        if not (self.ok(h) and self.ok(h_ref)):
            return None
        if self.kind == "profile":
            a, b = self.mm_per_px(h, size), self.mm_per_px(h_ref, size)
            return a / b if a and b else None
        return (self.D - h) / (self.D - h_ref)

    def describe(self) -> dict:
        return {"kind": self.kind, "lens_to_soil_mm": self.D, "source": self.source, "focal_mm": self.focal_mm,
                "sensor_width_mm": self.sensor_width_mm}


def area_inflation(h: float, D: float) -> float:
    """How much a soil-level scale over-states the area of a canopy h mm above the soil."""
    return (D / (D - h)) ** 2


CAMERA_HEIGHT_KEYS = ("camera_height_mm", "lens_to_soil_mm", "lens_to_tray_mm", "mount_height_mm",
                      "camera_distance_mm")
_CLEARED = object()


def _positive(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def setup_value(data_dir, keys: Sequence[str], accept: Callable = _positive):
    """A value recorded by the camera's setup wizard or config: the latest ``setup`` /
    ``setup_complete`` / ``config_change`` row of events.csv that has one of ``keys`` (nested, or as a
    dotted ``a.b.key: [old, new]`` change), else the dataset's config.yaml. ``accept(v)`` returns the
    cleaned value or None (not usable). -> (value, source description) or None."""
    data_dir = Path(data_dir)

    def find(d, depth=0):
        if not isinstance(d, dict) or depth > 4:
            return None
        for k in keys:
            if k in d:
                v = accept(d[k])
                if v is not None:
                    return v
        for name, v in d.items():  # config_change rows: {"experiment.camera_height_mm": [old, new]}
            if isinstance(name, str) and "." in name and name.rsplit(".", 1)[1] in keys \
                    and isinstance(v, list) and len(v) == 2:
                return _CLEARED if v[1] is None else accept(v[1])
        for v in d.values():
            r = find(v, depth + 1)
            if r is not None:
                return r
        return None

    for p in (data_dir / "events.csv", data_dir / "_meta" / "events.csv"):
        if not p.is_file():
            continue
        try:
            with open(p, newline="", encoding="utf-8") as fh:
                found = None
                for row in csv.DictReader(fh):
                    if (row.get("event") or "").strip() not in ("setup", "setup_complete", "config_change"):
                        continue
                    try:
                        det = json.loads(row.get("details") or "{}")
                    except ValueError:
                        continue
                    v = find(det)
                    if v is not None:
                        found = v  # the latest one wins (also an explicit clear)
                if found is not None and found is not _CLEARED:
                    return found, f"setup wizard ({p.name})"
        except (OSError, csv.Error, UnicodeDecodeError):
            pass
    for p in (data_dir / "config.yaml", data_dir / "_meta" / "config.yaml"):
        if p.is_file():
            try:
                import yaml
                v = find(yaml.safe_load(p.read_text(encoding="utf-8")) or {})
                if v is not None and v is not _CLEARED:
                    return v, f"camera config ({p.name})"
            except Exception:  # noqa: BLE001
                pass
    return None


def setup_camera_height(data_dir) -> Optional[Tuple[float, str]]:
    """Lens-to-soil distance recorded by the camera's setup wizard or config, if any."""
    return setup_value(data_dir, CAMERA_HEIGHT_KEYS)


def load_calib_profile(data_dir):
    """The dataset's newest trellis_calib profile, or None (no profile / trellis_calib missing)."""
    try:
        from trellis_calib import load_profile
    except ImportError:
        return None
    try:
        return load_profile(data_dir)
    except (FileNotFoundError, ValueError, OSError):
        return None


def _load_profile_model(data_dir, log):
    prof = load_calib_profile(data_dir)
    if prof is None:
        return None, None
    hm = (prof.step("scale") or {}).get("height_model") or {}
    D = hm.get("lens_to_soil_mm") if hm.get("valid") else None
    if prof.has("scale") and hm.get("valid"):
        return prof, float(D) if D else None
    log("heights: calibration profile has no two-height scale model; using the pinhole model instead")
    return None, None


def build_scale_model(data_dir, camera_height_mm=None, focal_mm=None, sensor_width_mm=None,
                      log: Callable[[str], None] = print) -> Optional[ScaleModel]:
    settings = read_settings(data_dir)
    focal_mm = focal_mm or settings.get("focal_mm")
    sensor_width_mm = sensor_width_mm or settings.get("sensor_width_mm") or (SENSOR_WIDTH_MM["cm3"] if focal_mm else None)
    prof, D = _load_profile_model(data_dir, log)
    if prof is not None:
        return ScaleModel("profile", D=D, profile=prof, source=f"trellis_calib profile ({prof.path})")
    src = None
    if camera_height_mm:
        D, src = float(camera_height_mm), "--camera-height-mm"
    elif settings.get("camera_height_mm"):
        D, src = float(settings["camera_height_mm"]), "heights settings.json"
    else:
        found = setup_camera_height(data_dir)
        if found:
            D, src = found
    if not D:
        return None
    if D <= MIN_CLEARANCE_MM:
        raise HeightError(f"camera-to-soil distance {D:g} mm is too small")
    return ScaleModel("pinhole", D=D, focal_mm=focal_mm, sensor_width_mm=sensor_width_mm, source=src)


class Corrector:
    """Adds height_mm, height_source, area_mm2_corrected, area_correction_factor and
    perimeter_mm_corrected to a plant record of a frame."""

    def __init__(self, model: HeightModel, scale: Optional[ScaleModel], scale_height_mm: float = 0.0):
        self.model, self.scale, self.h_ref = model, scale, float(scale_height_mm or 0.0)
        self.n_refused = 0

    def apply(self, frame: dict, p: dict) -> dict:
        t = frame_days(frame)
        out = {"height_mm": None, "height_source": "none", "area_mm2_corrected": None,
               "area_correction_factor": None, "perimeter_mm_corrected": None}
        if t is None:
            return out
        h, src, detail = self.model.height(p.get("plant_id", ""), t, p.get("cell") or "", p.get("genotype") or "")
        out["height_source"] = src
        if h is None:
            return out
        out["height_mm"] = round(h, 2)
        if detail:
            out["height_group"] = detail
        if self.scale is None:
            return out
        size = frame.get("size")
        raw = p.get("area_mm2")
        if raw is not None:
            k = self.scale.factor(h, self.h_ref, size)
            if k is None:
                self.n_refused += 1
                return out
            out["area_mm2_corrected"] = round(raw * k * k, 4)
            if p.get("perimeter_mm") is not None:
                out["perimeter_mm_corrected"] = round(p["perimeter_mm"] * k, 3)
        else:
            m, k = self.scale.mm_per_px(h, size), self.scale.factor(h, 0.0, size)
            if m is None or k is None:
                if not self.scale.ok(h):
                    self.n_refused += 1
                return out
            out["area_mm2_corrected"] = round(p["area_px"] * m * m, 4)
            if p.get("perimeter_px") is not None:
                out["perimeter_mm_corrected"] = round(p["perimeter_px"] * m, 3)
        out["area_correction_factor"] = round(k * k, 6)
        return out

    def apply_all(self, recs: List[dict]) -> None:
        for f in recs:
            if f.get("skipped"):
                continue
            for p in f.get("plants", []):
                p.update(self.apply(f, p))


def build_corrector(data_dir, recs: List[dict], heights="auto", camera_height_mm=None, scale_height_mm=None,
                    focal_mm=None, sensor_width_mm=None, extrapolate_days=None, method=None,
                    log: Callable[[str], None] = print) -> Tuple[Optional[Corrector], dict]:
    """-> (corrector or None, info for run.json)."""
    mode = str(heights or "auto")
    if mode == "off":
        return None, {"mode": "off"}
    path = heights_csv(data_dir) if mode == "auto" else Path(mode)
    if not path.is_file():
        if mode != "auto":
            raise HeightError(f"heights file not found: {path}")
        return None, {"mode": "auto", "status": "no heights.csv"}
    settings = read_settings(data_dir)
    rows = read_heights(path)
    plants: Dict[str, dict] = {}
    t_start = None
    for f in recs:
        t = frame_days(f)
        if t is not None:
            t_start = t if t_start is None else min(t_start, t)
        for p in f.get("plants", []):
            plants.setdefault(p["plant_id"], {"cell": p.get("cell") or "", "genotype": p.get("genotype") or ""})
    ex = extrapolate_days if extrapolate_days is not None else settings.get("extrapolate_days", 0.0)
    model = HeightModel(rows, plants, t_start=t_start, method=method or settings.get("method", "auto"),
                        extrapolate_days=ex)
    info = {"mode": mode, "file": str(path), **model.describe()}
    if model.empty:
        log(f"heights: {path} has no usable measurements; no height correction")
        return None, dict(info, status="empty")
    scale = build_scale_model(data_dir, camera_height_mm, focal_mm, sensor_width_mm, log)
    h_ref = scale_height_mm if scale_height_mm is not None else settings.get("scale_height_mm", 0.0)
    if scale is None:
        log("heights: warning: the camera-to-soil distance is unknown, so areas are NOT height-corrected "
            "(height_mm is still written). Pass --camera-height-mm, or calibrate at two heights with trellis_calib.")
        info["scale"] = None
    else:
        info["scale"] = scale.describe()
        log(f"heights: {info['n_measurements']} measurement(s) of {info['n_measured_plants']} plant(s); "
            f"scale model {scale.kind}" + (f", D = {scale.D:g} mm" if scale.D else "") + f" ({scale.source})")
    info["scale_height_mm"] = h_ref
    return Corrector(model, scale, h_ref), dict(info, status="ok")


# ---------------------------------------------------------------------------------------------
# report


def _plant_meta_from_csv(data_dir) -> Tuple[Dict[str, dict], Optional[float], Optional[float]]:
    pc = Path(data_dir) / "_analysis" / "segment" / "plants.csv"
    meta, t0, t1 = {}, None, None
    if pc.is_file():
        with open(pc, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                meta.setdefault(r["plant_id"], {"cell": r.get("cell", ""), "genotype": r.get("genotype", ""),
                                                "label": r.get("label", "")})
                t = frame_days({"timestamp_local": r.get("timestamp_local") or r.get("timestamp_utc")})
                if t is not None:
                    t0 = t if t0 is None else min(t0, t)
                    t1 = t if t1 is None else max(t1, t)
    return meta, t0, t1


def _color(label, k) -> Tuple[int, int, int]:
    import colorsys
    try:
        lab = int(label)
    except (TypeError, ValueError):
        lab = k + 1
    r, g, b = colorsys.hls_to_rgb(((lab * 0.6180339887) % 1), 0.46, 1.0)
    return int(r * 255), int(g * 255), int(b * 255)


def write_report(data_dir, out_dir=None, extrapolate_days=None, method=None) -> Dict[str, Path]:
    """Height curves per plant: height_report.html (inline SVG + table) and height_report.png."""
    from PIL import Image, ImageDraw
    data_dir = Path(data_dir)
    out_dir = Path(out_dir) if out_dir else heights_dir(data_dir)
    rows = read_heights(heights_csv(data_dir))
    if not rows:
        raise HeightError(f"no measurements in {heights_csv(data_dir)}")
    meta, t0, t1 = _plant_meta_from_csv(data_dir)
    if not meta:
        for pid, m in known_plants(data_dir)["meta"].items():
            meta[pid] = dict(m, label="")
    settings = read_settings(data_dir)
    model = HeightModel(rows, meta, t_start=t0, method=method or settings.get("method", "auto"),
                        extrapolate_days=extrapolate_days if extrapolate_days is not None else settings.get("extrapolate_days", 0.0))
    pts_t = [t for v in model.points.values() for t, _h in v]
    lo = min([t for t in (t0, *pts_t) if t is not None])
    hi = max([t for t in (t1, *pts_t) if t is not None])
    if hi - lo < 1:
        hi = lo + 1
    grid = np.linspace(lo, hi, 160)
    series = []
    ids = sorted(set(meta) | {k for k in model.curves}, key=lambda p: (meta.get(p, {}).get("cell") or "~", p))
    for k, pid in enumerate(ids):
        vals = [model.height(pid, t) for t in grid]
        if all(v[0] is None for v in vals):
            continue
        series.append({"pid": pid, "color": _color(meta.get(pid, {}).get("label"), k), "vals": vals,
                       "pts": model.points.get(pid, []), "src": "measured" if pid in model.curves else "group_median"})
    vmax = max([v[0] or 0 for s in series for v in s["vals"]] + [h for s in series for _t, h in s["pts"]] + [1.0]) * 1.08
    W, H, L, R, T, B = 1200, 520, 64, 20, 24, 48
    X = lambda t: L + (t - lo) / (hi - lo) * (W - L - R)  # noqa: E731
    Y = lambda v: H - B - v / vmax * (H - T - B)  # noqa: E731
    yt = _nice(vmax)
    days = [lo + d for d in range(int(math.ceil(hi - lo)) + 1)]
    step = max(1, len(days) // 12)
    mdays = [local_days(datetime.fromisoformat(d + "T12:00:00")) for d in model.measurement_days()]
    # -- SVG
    s = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Plant height over time" '
         f'style="font:12px system-ui,sans-serif;background:#fff">']
    for v in yt:
        s.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#e6e6e6"/>'
                 f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end" fill="#555">{v:g}</text>')
    for d in days[::step]:
        lab = days_to_local(d).strftime("%m-%d")
        s.append(f'<text x="{X(d):.1f}" y="{H - B + 18}" text-anchor="middle" fill="#555">{lab}</text>')
    for d in mdays:
        s.append(f'<line x1="{X(d):.1f}" x2="{X(d):.1f}" y1="{T}" y2="{H - B}" stroke="#999" stroke-dasharray="3 4"/>')
    s.append(f'<text x="{L}" y="{T - 8}" fill="#333">height above soil (mm); dashed lines = measurement days; '
             f'dots = measurements; thin lines = group median (no own measurement)</text>')
    for se in series:
        col = "#%02x%02x%02x" % se["color"]
        d = " ".join(f"{'M' if i == 0 else 'L'}{X(t):.1f},{Y(v[0] or 0):.1f}" for i, (t, v) in enumerate(zip(grid, se["vals"])))
        wdt = 2 if se["src"] == "measured" else 1
        dash = "" if se["src"] == "measured" else ' stroke-dasharray="5 3"'
        s.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{wdt}"{dash}><title>{_esc(se["pid"])}</title></path>')
        for t, h in se["pts"]:
            s.append(f'<circle cx="{X(t):.1f}" cy="{Y(h):.1f}" r="4" fill="{col}" stroke="#fff" stroke-width="2">'
                     f'<title>{_esc(se["pid"])}: {h:g} mm, {days_to_local(t):%Y-%m-%d %H:%M}</title></circle>')
    s.append("</svg>")
    trs = []
    for se in series:
        last = se["vals"][-1]
        trs.append(f"<tr><td><span style='display:inline-block;width:10px;height:10px;background:#%02x%02x%02x'></span> "
                   % se["color"] + f"{_esc(se['pid'])}</td><td>{_esc(meta.get(se['pid'], {}).get('cell', ''))}</td>"
                   f"<td>{_esc(meta.get(se['pid'], {}).get('genotype', ''))}</td><td>{len(se['pts'])}</td>"
                   f"<td>{'' if last[0] is None else f'{last[0]:.1f}'}</td><td>{last[1]}</td></tr>")
    html = ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Plant height report</title>"
            "<style>body{font:14px system-ui,sans-serif;max-width:1240px;margin:1rem auto;padding:0 1rem;color:#222}"
            "table{border-collapse:collapse}td,th{border-bottom:1px solid #ddd;padding:3px 8px;text-align:left}</style>"
            f"</head><body><h1>Plant height over time</h1><p>{_esc(str(data_dir))}<br>"
            f"{model.describe()['n_measurements']} measurements of {len(model.curves)} plants on "
            f"{len(mdays)} days; interpolation {', '.join(model.describe()['method']) or '-'}; after the last "
            f"measurement: {'extrapolate up to %g days' % model.extrapolate_days if model.extrapolate_days else 'hold'}."
            f"</p>{''.join(s)}<h2>Plants</h2><table><tr><th>Plant</th><th>Cell</th><th>Genotype</th>"
            f"<th>Measurements</th><th>Height at end (mm)</th><th>Source at end</th></tr>{''.join(trs)}</table>"
            f"<p>Generated {_now()} by trellis_segment heights --report.</p></body></html>")
    out_dir.mkdir(parents=True, exist_ok=True)
    _atomic_text(out_dir / "height_report.html", html)
    # -- PNG (same chart, PIL only)
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    for v in yt:
        dr.line([(L, Y(v)), (W - R, Y(v))], fill=(230, 230, 230))
        dr.text((L - 8, Y(v) - 6), f"{v:g}", fill=(85, 85, 85), anchor="ra" if hasattr(dr, "textbbox") else None)
    for d in days[::step]:
        dr.text((X(d) - 14, H - B + 8), days_to_local(d).strftime("%m-%d"), fill=(85, 85, 85))
    for d in mdays:
        for y in range(T, H - B, 8):
            dr.line([(X(d), y), (X(d), y + 3)], fill=(150, 150, 150))
    dr.text((L, 6), "Plant height above soil (mm); dots = measurements; dashed verticals = measurement days",
            fill=(50, 50, 50))
    for se in series:
        xy = [(X(t), Y(v[0] or 0)) for t, v in zip(grid, se["vals"])]
        dr.line(xy, fill=se["color"], width=2 if se["src"] == "measured" else 1)
        for t, h in se["pts"]:
            dr.ellipse([X(t) - 5, Y(h) - 5, X(t) + 5, Y(h) + 5], fill=se["color"], outline="white", width=2)
    tmp = out_dir / ".height_report.png.tmp"
    im.save(tmp, "PNG")
    os.replace(tmp, out_dir / "height_report.png")
    return {"html": out_dir / "height_report.html", "png": out_dir / "height_report.png"}


def _nice(vmax: float) -> List[float]:
    raw = vmax / 5
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    return [k * step for k in range(int(vmax / step) + 1)]


def _esc(s) -> str:
    import html as _h
    return _h.escape(str(s), quote=True)


# ---------------------------------------------------------------------------------------------
# CLI: python -m trellis_segment heights DATA_DIR ...


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    import sys
    p = argparse.ArgumentParser(prog="python -m trellis_segment heights",
                                description="Side-view plant heights: import / export / report / apply.")
    p.add_argument("data_dir", type=Path)
    p.add_argument("--import", dest="import_csv", type=Path, metavar="CSV",
                   help="add hand measurements: date, plant_id|cell, height_mm[, note]")
    p.add_argument("--export", nargs="?", const="-", metavar="CSV", help="write all measurements (default stdout)")
    p.add_argument("--report", action="store_true", help="write _analysis/heights/height_report.html + .png")
    p.add_argument("--photos", type=Path, metavar="DIR", help="copy side-view photos from DIR into _sideview/<date>/")
    p.add_argument("--list", action="store_true", help="list side-view photos and their dates")
    p.add_argument("--apply", action="store_true",
                   help="rebuild plants.csv / summary.csv with the current heights (no re-segmentation)")
    p.add_argument("--camera-height-mm", type=float, help="lens-to-soil distance D (mm), any distance > canopy + 20 mm")
    p.add_argument("--scale-height-mm", type=float, help="height above the soil of the scale.json bar (default 0)")
    p.add_argument("--focal-mm", type=float, help="lens focal length, for mm without scale.json or profile")
    p.add_argument("--sensor-width-mm", type=float,
                   help=f"sensor width for --focal-mm (default Camera Module 3 {SENSOR_WIDTH_MM['cm3']}; HQ {SENSOR_WIDTH_MM['hq']})")
    p.add_argument("--extrapolate-days", type=float, help="after the last measurement extrapolate up to N days (default 0 = hold)")
    p.add_argument("--interp", choices=("auto", "linear", "pchip"), help="interpolation (auto = PCHIP if scipy)")
    p.add_argument("--save-settings", action="store_true", help="store the options above as this dataset's defaults")
    a = p.parse_args(argv)
    d = a.data_dir.resolve()
    if not d.is_dir():
        print(f"error: {d} is not a folder", file=sys.stderr)
        return 2
    rc = 0
    did = False
    try:
        if a.save_settings:
            s = write_settings(d, {k: v for k, v in {"camera_height_mm": a.camera_height_mm,
                                                     "scale_height_mm": a.scale_height_mm, "focal_mm": a.focal_mm,
                                                     "sensor_width_mm": a.sensor_width_mm,
                                                     "extrapolate_days": a.extrapolate_days,
                                                     "method": a.interp}.items() if v is not None})
            print(f"settings: {json.dumps(s)}")
            did = True
        if a.photos:
            added = add_photos(d, a.photos)
            print(f"copied {len(added)} photo(s) into {sideview_dir(d)}")
            did = True
        if a.list:
            for ph in list_photos(d):
                print(f"{ph['date']} {ph['time_local']}  ({ph['date_source']})  {ph['rel']}")
            did = True
        if a.import_csv:
            n, errors = import_csv(d, a.import_csv)
            for e in errors:
                print(f"rejected: {e}", file=sys.stderr)
            print(f"imported {n} measurement(s) into {heights_csv(d)}" + (f"; {len(errors)} row(s) rejected" if errors else ""))
            rc = 1 if errors else rc
            did = True
        if a.export:
            text = export_csv(d)
            if a.export == "-":
                sys.stdout.write(text)
            else:
                _atomic_text(Path(a.export), text)
                print(f"exported to {a.export}", file=sys.stderr)
            did = True
        if a.report:
            out = write_report(d, extrapolate_days=a.extrapolate_days, method=a.interp)
            print(f"report: {out['html']}\n        {out['png']}")
            did = True
        if a.apply:
            from .pipeline import rebuild_tables
            info = rebuild_tables(d, camera_height_mm=a.camera_height_mm, scale_height_mm=a.scale_height_mm,
                                  focal_mm=a.focal_mm, sensor_width_mm=a.sensor_width_mm,
                                  extrapolate_days=a.extrapolate_days, method=a.interp)
            print(f"plants.csv rebuilt: {info['n_plant_rows']} rows; heights {info['heights'].get('status')}")
            did = True
    except (HeightError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not did:
        p.print_help()
    return rc


__all__ = ["measure_photo", "ruler_scale", "height_from_clicks", "HeightModel", "Curve", "ScaleModel",
           "Corrector", "build_corrector", "import_csv", "export_csv", "parse_import", "read_heights",
           "write_heights", "save_photo", "list_photos", "photo_datetime", "area_inflation", "write_report",
           "HeightError", "known_plants"]
