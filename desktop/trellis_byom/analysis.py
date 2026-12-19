"""Run an added model on the pictures of a library entry, and write what it found.

    <entry>/_analysis/models/<id>@<version>/
        run.json         which model (id, version, sha256, reader), the settings, start and end, app version
        results.json     what was found on each picture
        results.csv      one row per picture: time, count and area (px, and mm² when a scale is known) per class
        instances.csv    one row per object found (instance models), area in px and mm²
        masks/           optional: one PNG per picture (class number, or object number, per pixel)

Each model has a folder of its own, so two models' results are never mixed. A new run of the
same model is written next to the old one and replaces it only when it has finished: a run that is
stopped or fails leaves the earlier results as they were.

Areas are in the pixels of each picture as it is on disk; mm² come from the scale of that picture
(scale.py: the entry's Review-tab scale for its photos, or an add-on's provider).
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

import cv2
import numpy as np

from . import __version__, readers, runtime, scale

ANALYSIS = "_analysis"
OUT_DIR = "models"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
TS_RE = re.compile(r"(\d{8})[T_-]?(\d{6})")
DARK_LUMA = 10.0
MAX_FOLDER_PICTURES = 20000


def out_dir(ds_root: Path, key: str) -> Path:
    return Path(ds_root) / ANALYSIS / OUT_DIR / key


def _excluded(rel: str) -> bool:
    return rel == f"{ANALYSIS}/{OUT_DIR}" or rel.startswith(f"{ANALYSIS}/{OUT_DIR}/")


def picture_folders(ds_root: Path, limit: int = 60) -> List[dict]:
    """Folders of pictures inside an entry that are not its timelapse photos: crops and the like,
    in _analysis/ (where analysis tools write) or in a folder of their own at the top of the entry
    (not a day folder YYYY-MM-DD)."""
    root = Path(ds_root)
    out = []
    skip = {".dashboard_cache", "renders", "__pycache__", "_meta"}
    try:
        tops = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name not in skip
                      and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name))
    except OSError:
        return out
    direct, kids = {}, {}
    for top in tops:
        for dirpath, dirnames, filenames in os.walk(top):
            d = Path(dirpath)
            rel = d.relative_to(root).as_posix()
            dirnames[:] = sorted(x for x in dirnames if not x.startswith(".") and not _excluded(f"{rel}/{x}"))
            if rel.count("/") >= 5:
                dirnames[:] = []
            direct[rel] = sum(1 for f in filenames if not f.startswith(".") and Path(f).suffix.lower() in IMAGE_EXTS)
            kids[rel] = [f"{rel}/{x}" for x in dirnames]
            if len(direct) > 5000:
                break

    def total(rel):
        return direct.get(rel, 0) + sum(total(k) for k in kids.get(rel, []))
    # a folder with pictures in it, or holding several folders of pictures (crops/<pot>/...)
    for rel in sorted(direct):
        if direct[rel] or sum(1 for k in kids.get(rel, []) if direct.get(k)) >= 2:
            out.append({"rel": rel, "pictures": total(rel)})
            if len(out) >= limit:
                break
    return out


def _walk_images(folder: Path, nested_only: bool = False):
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        if nested_only and Path(dirpath) == folder:
            continue
        for f in sorted(filenames):
            if not f.startswith(".") and Path(f).suffix.lower() in IMAGE_EXTS:
                yield Path(dirpath) / f


def time_of(name: str) -> Optional[datetime]:
    m = TS_RE.search(name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


FRAME_RE = re.compile(r"^(?:frame|frm|f|img|image|photo|pic)?[ _-]?(\d{1,6})$", re.I)
PHOTO_TS_RE = re.compile(r"\d{8}T\d{6}Z?")


class PhotoTimes:
    """The time of a picture in a folder (such as a crop), from the entry's photos where it can:

    - a picture with the same file name as a photo (without the extension; or that name followed
      by more, ``<photo>_A1.png``) takes that photo's time (its local time, as the Review tab shows it);
    - else a time in its own name (``..._20261201T080000...``) is used as it is;
    - else one named by a frame number (``12.png``, ``frame_0012.jpg``) takes the time of that
      photo, counted as the Review tab counts them: from 1 (from 0 if a picture is numbered 0);
    - else it has no time: "picture N"."""

    def __init__(self, ds, stems: List[str]):
        self.ds = ds
        self._by_stem = None
        nums = [int(m.group(1)) for m in (FRAME_RE.match(s) for s in stems) if m]
        self.first = 0 if 0 in nums else 1

    def _records(self):
        if self._by_stem is None:
            self.ds.load()
            self._by_stem = {}
            for r in self.ds.records:
                self._by_stem.setdefault(Path(r["rel"]).stem, r)
        return self._by_stem

    def of(self, stem: str) -> dict:
        recs = self._records()
        r = recs.get(stem)
        if r is None:
            m = PHOTO_TS_RE.search(stem)
            if m and m.end() < len(stem):
                r = recs.get(stem[:m.end()])
        if r is not None:
            return {"time": r["local"], "t": r["t"], "time_from": "photo"}
        ts = time_of(stem)
        if ts:
            return {"time": ts.isoformat(timespec="seconds"), "t": ts.timestamp(), "time_from": "name"}
        m = FRAME_RE.match(stem)
        if m:
            i = int(m.group(1)) - self.first
            if 0 <= i < len(self.ds.records):
                r = self.ds.records[i]
                return {"time": r["local"], "t": r["t"], "time_from": f"frame {i + 1}"}
        return {}


def select_photos(records: List[dict], every_n: int = 1, every_hours: float = 0, start: str = "",
                  end: str = "") -> List[int]:
    """Indices of the photos to run on: every Nth, or one per ``every_hours`` (by local time)."""
    picked = []
    last_bucket = None
    for i, r in enumerate(records):
        day = (r.get("local") or "")[:10]
        if start and day < start or end and day > end:
            continue
        if every_hours and every_hours > 0:
            bucket = int((r["t"] + r.get("off", 0) * 60) // (every_hours * 3600))
            if bucket == last_bucket:
                continue
            last_bucket = bucket
        picked.append(i)
    if every_n and every_n > 1:
        picked = picked[::every_n]
    return picked


def plan(ds, source: str, folder: str = "", every_n: int = 1, every_hours: float = 0, start: str = "",
         end: str = "") -> List[dict]:
    """The pictures a run will look at: [{rel, path, time, t, group}] (rel: inside the entry)."""
    from trellis_dashboard.library import safe_join
    items = []
    if source == "photos":
        ds.load()
        for i in select_photos(ds.records, every_n, every_hours, start, end):
            r = ds.records[i]
            items.append({"rel": r["rel"], "path": ds.frames[i].path, "time": r["local"], "t": r["t"], "group": ""})
    elif source == "folder":
        base = safe_join(ds.root, folder)
        rel_base = base.relative_to(Path(ds.root).resolve()).as_posix() if base != Path(ds.root).resolve() else ""
        if not base.is_dir() or not rel_base or _excluded(rel_base):
            raise ValueError("choose a folder of pictures inside the entry, such as its crops")
        paths = []
        for k, p in enumerate(_walk_images(base)):
            if k >= MAX_FOLDER_PICTURES:
                break
            paths.append(p)
        times = PhotoTimes(ds, [p.stem for p in paths])
        for p in paths:
            rel = p.resolve().relative_to(Path(ds.root).resolve()).as_posix()
            group = p.parent.relative_to(base).as_posix()
            item = {"rel": rel, "path": p, "time": "", "t": None, "group": "" if group == "." else group}
            item.update(times.of(p.stem))
            items.append(item)
        if every_n and every_n > 1:
            items = items[::every_n]
    else:
        raise ValueError("choose what to run on: the entry's photos or a folder of pictures")
    return items


def _safe_stem(rel: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", rel.rsplit(".", 1)[0])[-150:]


def _mask_png(res: readers.Result) -> Optional[np.ndarray]:
    if res.kind == "segmentation" and res.label_map is not None:
        return (res.label_map + 1).astype(np.uint8 if len(res.classes) < 255 else np.uint16)
    if res.kind == "instances" and any(i.mask is not None for i in res.instances):
        m = np.zeros((res.height, res.width), np.uint16)
        for k, inst in enumerate(res.instances, start=1):
            if inst.mask is None:
                continue
            x0, y0, local = inst.mask
            h, w = local.shape
            xa, ya = max(0, x0), max(0, y0)
            xb, yb = min(res.width, x0 + w), min(res.height, y0 + h)
            if xb <= xa or yb <= ya:
                continue
            sub = local[ya - y0:yb - y0, xa - x0:xb - x0]
            m[ya:yb, xa:xb][sub] = k
        return m
    return None


def run(ds, model: runtime.Model, opts: dict, progress: Callable[[int, int, str], None] = lambda *a: None,
        cancelled: Callable[[], bool] = lambda: False, job_id: str = "") -> Path:
    """Run ``model`` on the pictures ``opts`` choose; returns the results folder."""
    from trellis_dashboard.library import write_json_atomic
    source = opts.get("source", "photos")
    items = plan(ds, source, opts.get("folder", ""), int(opts.get("every_n") or 1), float(opts.get("every_hours") or 0),
                 opts.get("start", ""), opts.get("end", ""))
    if not items:
        raise ValueError("there are no pictures to run on with these settings")
    skip_dark = bool(opts.get("skip_dark", True))
    masks = bool(opts.get("masks", False))
    final = out_dir(ds.root, model.key)
    work = final.parent / f".{model.key}.partial-{job_id or int(time.time())}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    started = datetime.now().astimezone()
    classes = model.meta["classes"]
    bg = model.meta.get("background_class")
    shown = [c for k, c in enumerate(classes) if not (model.meta["reader"] == "segmentation" and k == bg)]
    pictures = []
    scales = []
    n_inst = 0
    t_run = 0.0
    try:
        inst_fh = open(work / "instances.csv", "w", newline="", encoding="utf-8-sig") \
            if model.meta["task"] in ("detection", "instance-segmentation") else None
        inst_w = csv.writer(inst_fh) if inst_fh else None
        if inst_w:
            inst_w.writerow(["picture", "time", "group", "object", "class", "score", "x0", "y0", "x1", "y1", "area_px",
                             "area_mm2"])
        for k, it in enumerate(items):
            if cancelled():
                raise InterruptedError("stopped")
            progress(k, len(items), it["rel"])
            entry = {"rel": it["rel"], "time": it["time"], "t": it["t"], "group": it["group"]}
            if it.get("time_from"):
                entry["time_from"] = it["time_from"]
            img = runtime.read_image(it["path"])
            if img is None:
                entry["skipped"] = "could not be read"
                pictures.append(entry)
                continue
            if skip_dark and source == "photos":
                small = cv2.resize(img, (64, max(1, int(64 * img.shape[0] / img.shape[1]))), interpolation=cv2.INTER_AREA)
                luma = float(np.array(cv2.mean(small)[:3]) @ np.array([0.114, 0.587, 0.299]))
                if luma < DARK_LUMA:
                    entry["skipped"] = "dark"
                    pictures.append(entry)
                    continue
            res = model.run(img)
            t_run += res.ms
            entry["result"] = res.to_dict()
            sc = scale.scale_for(ds.root, it["path"]) if res.kind != "classification" else None
            mm2 = None
            if sc:
                mm2 = sc["mm_per_px"] ** 2
                entry.update(mm_per_px=sc["mm_per_px"], scale_source=sc["source"], scale_validity=sc["validity"])
                entry["class_areas_mm2"] = {c: round(v * mm2, 6) for c, v in res.class_areas.items()}
                scales.append(sc)
            if inst_w:
                for j, inst in enumerate(res.instances, start=1):
                    b = inst.box
                    inst_w.writerow([it["rel"], it["time"], it["group"], j, inst.class_name, f"{inst.score:.4f}",
                                     f"{b[0]:.1f}", f"{b[1]:.1f}", f"{b[2]:.1f}", f"{b[3]:.1f}", inst.area_px,
                                     _mm2(inst.area_px * mm2) if mm2 else ""])
                    n_inst += 1
            if masks:
                m = _mask_png(res)
                if m is not None:
                    (work / "masks").mkdir(exist_ok=True)
                    name = _safe_stem(it["rel"]) + ".png"
                    ok, buf = cv2.imencode(".png", m)
                    if ok:
                        (work / "masks" / name).write_bytes(buf.tobytes())
                        entry["mask"] = f"masks/{name}"
            pictures.append(entry)
        if inst_fh:
            inst_fh.close()
            inst_fh = None
        progress(len(items), len(items), "writing the tables")
        # results.csv
        buf = io.StringIO()
        w = csv.writer(buf)
        head = ["picture", "time", "group", "width", "height", "skipped"]
        head += [f"count {c}" for c in shown] + [f"area px {c}" for c in shown]
        if model.meta["task"] != "classification":
            head += [f"area mm² {c}" for c in shown] + ["mm_per_px", "scale_source"]
        if model.meta["task"] == "classification":
            head += ["class", "score"] + [f"p {c}" for c in classes]
        w.writerow(head)
        for p in pictures:
            r = p.get("result") or {}
            row = [p["rel"], p["time"], p["group"], r.get("width", ""), r.get("height", ""), p.get("skipped", "")]
            row += [(r.get("counts") or {}).get(c, "") for c in shown]
            row += [(r.get("class_areas") or {}).get(c, "") for c in shown]
            if model.meta["task"] != "classification":
                mm = p.get("class_areas_mm2") or {}
                row += [_mm2(mm[c]) if c in mm else "" for c in shown]
                row += [f"{p['mm_per_px']:.8g}" if p.get("mm_per_px") else "", p.get("scale_source", "")]
            if model.meta["task"] == "classification":
                top = r.get("top") or {}
                row += [top.get("class", ""), top.get("score", "")]
                row += [(r.get("probabilities") or {}).get(c, "") for c in classes]
            w.writerow(row)
        (work / "results.csv").write_text("\ufeff" + buf.getvalue(), encoding="utf-8")
        done = [p for p in pictures if "result" in p]
        info = {"model": {"id": model.meta["id"], "version": model.meta["version"], "name": model.meta["name"],
                          "sha256": model.sha256, "reader": model.meta["reader"], "task": model.meta["task"],
                          "classes": classes, "shown_classes": shown, "licence": model.meta["licence"],
                          "authors": model.meta["authors"], "link": model.meta["link"]},
                "settings": {"source": source, "folder": opts.get("folder", "") if source == "folder" else "",
                             "every_n": int(opts.get("every_n") or 1), "every_hours": float(opts.get("every_hours") or 0),
                             "start": opts.get("start", ""), "end": opts.get("end", ""), "skip_dark": skip_dark,
                             "masks": masks, "thresholds": model.meta["thresholds"], "input": model.meta["input"]},
                "entry": ds.name, "started": started.isoformat(timespec="seconds"),
                "finished": datetime.now().astimezone().isoformat(timespec="seconds"),
                "pictures": len(pictures), "analysed": len(done), "skipped": len(pictures) - len(done),
                "objects": n_inst, "ms_per_picture": round(t_run / max(1, len(done)), 1),
                "scale": _scale_info(scales, pictures, done, source, model.meta["task"]),
                "app_version": _app_version(), "trellis_byom_version": __version__,
                "files": ["results.json", "results.csv"] + (["instances.csv"] if inst_w else []) + (["masks/"] if masks else [])}
        if not inst_w and (work / "instances.csv").exists():
            (work / "instances.csv").unlink()
        write_json_atomic(work / "results.json", {"run": info, "pictures": pictures})
        write_json_atomic(work / "run.json", info)
        old = None
        if final.exists():
            old = final.parent / f".{model.key}.old-{int(time.time())}"
            os.replace(final, old)
        os.replace(work, final)
        if old:
            shutil.rmtree(old, ignore_errors=True)
        return final
    except BaseException:
        try:
            if inst_fh:
                inst_fh.close()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(work, ignore_errors=True)
        raise


def _mm2(v: float) -> str:
    return f"{v:.6g}"


def _scale_info(scales: List[dict], pictures: List[dict], done: List[dict], source: str, task: str) -> dict:
    """What run.json says about the scale: which, from where, and a sample to see later whether it changed."""
    if task == "classification":
        return {"used": False, "reason": "a classifier gives no areas"}
    info = {"used": bool(scales), "pictures": len(scales), "of": len(done), "sample": scale.sample_of(pictures),
            "providers": scale.providers()}
    if not scales:
        info["reason"] = scale.no_scale_reason(source)
        return info
    vals = [s["mm_per_px"] for s in scales]
    info.update(mm_per_px=vals[0] if max(vals) - min(vals) <= 1e-12 * max(vals) else None,
                mm_per_px_range=[min(vals), max(vals)],
                sources=sorted({s["source"] for s in scales}),
                validity=sorted({s["validity"] for s in scales if s["validity"] != "valid"}))
    if len(scales) < len(done):
        info["reason"] = f"{len(done) - len(scales)} of {len(done)} pictures have no scale: their mm² are left empty."
    return info


def _app_version() -> str:
    try:
        from trellis_app import __version__ as v
        return v
    except ImportError:
        try:
            from trellis_dashboard import __version__ as v
            return v
        except ImportError:
            return ""


def runs(ds_root: Path) -> List[dict]:
    """The model runs saved in an entry: run.json of each, newest first."""
    base = Path(ds_root) / ANALYSIS / OUT_DIR
    out = []
    try:
        folders = [p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")]
    except OSError:
        return out
    for f in folders:
        try:
            info = json.loads((f / "run.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(info, dict):
            info["key"] = f.name
            out.append(info)
    out.sort(key=lambda r: r.get("finished") or "", reverse=True)
    return out
