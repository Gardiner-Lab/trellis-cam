"""Run segmentation + tracking over a dataset and write ``<data_dir>/_analysis/segment/``.

Layout of the output directory::

    run.json                 model, prompts, version, parameters, timings (updated every run)
    layout_resolved.json     tray layout actually used (auto-detected corners are frozen here)
    frames/<rel>.json        per-frame results (one entry per plant, measurements, flags)
    masks/<rel>.png          per-frame 16-bit label image, full resolution (value = plant label)
    overlays/<rel>.jpg       optional QC overlays (every Nth frame)
    tracks.json              plant registry (label, plant_id, cell, first/last seen, status)
    plants.csv               one row per plant per frame
    summary.csv              one row per plant per day (median area, RGR, emergence)
    overlays.mp4             optional overlay timelapse

Idempotent and resumable: frames whose ``frames/<rel>.json`` exists are not re-segmented (their
stored results are replayed into the tracker) unless ``force``; ``force`` clears previous results
first so IDs stay consistent. The CSVs are always regenerated from all per-frame results.
"""
from __future__ import annotations

import gc
import json
import shutil
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, List, Optional

import cv2
import numpy as np

from trellis_render.frames import apply_filters, discover, parse_hours, parse_triggers

from . import __version__
from .core import detections_from_labels, paint_labels, read_label_png, write_label_png
from .layout import TrayLayout
from .measure import load_scale, measure, write_plants_csv, write_summary_csv
from .overlay import encode_timelapse, render_overlay
from .tracking import Tracker

ANALYSIS_DIR = "_analysis"
SEGMENT_DIR = "segment"
LAYOUT_NAMES = ("tray.yaml", "tray.yml", "tray.json", "tray.csv")
# parameters that change what the masks/IDs mean: mixing runs with different values is refused
FINGERPRINT_KEYS = ("backend", "tracker", "layout", "min_area_px")


class SegmentError(RuntimeError):
    pass


def segment_dir(data_dir: Path) -> Path:
    return Path(data_dir) / ANALYSIS_DIR / SEGMENT_DIR


def _json_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, default=float), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_image(path: Path) -> Optional[np.ndarray]:
    data = np.fromfile(str(path), np.uint8)  # works with non-ASCII paths on Windows
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def _rel_out(rel: str, sub: str, suffix: str, out: Path) -> Path:
    p = PurePosixPath(rel)
    return out / sub / p.parent / (p.stem + suffix)


def find_layout(data_dir: Path) -> Optional[Path]:
    for name in LAYOUT_NAMES:
        if (Path(data_dir) / name).is_file():
            return Path(data_dir) / name
    return None


def select_frames(data_dir: Path, start=None, end=None, hours=None, every=1, triggers=None, limit=None):
    frames = discover(Path(data_dir))
    frames = [f for f in frames if not f.rel.startswith((ANALYSIS_DIR + "/", "renders/"))]
    kept = apply_filters(frames, date.fromisoformat(start) if start else None,
                         date.fromisoformat(end) if end else None,
                         parse_hours(hours) if hours else None, int(every or 1),
                         parse_triggers(triggers) if triggers else None)
    return kept


def _check_requested(prev_run, backend, backend_name, backend_opts, out) -> None:
    """Cheap settings check without building the backend: refuse if the requested backend or any
    explicitly requested option differs from the stored results."""
    old = ((prev_run or {}).get("config") or {}).get("backend") or {}
    if not old:
        return
    want = backend.describe() if backend is not None else dict(backend_opts or {}, backend=backend_name)
    want = {("score_threshold" if k == "score" else k): v for k, v in want.items()}
    diff = [k for k, v in want.items() if k in old and json.dumps(_norm(v)) != json.dumps(_norm(old[k]))]
    if diff:
        raise SegmentError(f"existing results in {out} were made with different backend settings "
                           f"({', '.join(diff)}); re-run with --force to start over (or keep the old settings)")


def _norm(v):
    return list(v) if isinstance(v, tuple) else v


def run(data_dir, backend=None, backend_name: str = "color", backend_opts: Optional[dict] = None,
        start=None, end=None, hours=None, every: int = 1, triggers=None, limit: Optional[int] = None,
        layout_path=None, overlays: int = 0, overlay_width: int = 1600, force: bool = False,
        dry_run: bool = False, video: bool = False, min_brightness: float = 10.0,
        min_area_px: Optional[int] = None, tracker_opts: Optional[dict] = None,
        log: Callable[[str], None] = print) -> dict:
    data_dir = Path(data_dir).resolve()
    if not data_dir.is_dir():
        raise SegmentError(f"{data_dir} is not a directory")
    out = segment_dir(data_dir)
    frames = select_frames(data_dir, start, end, hours, every, triggers)
    if not frames:
        raise SegmentError("no frames selected")

    # -- layout & scale -------------------------------------------------------------------------
    layout = None
    lp = Path(layout_path) if layout_path else find_layout(data_dir)
    if lp is not None:
        layout = TrayLayout.load(lp)
        frozen = _read_json(out / "layout_resolved.json") if not force else None
        if layout.auto and frozen and frozen.get("corners") and frozen.get("source") == layout.source \
                and frozen.get("rows") == layout.rows and frozen.get("cols") == layout.cols:
            layout.set_corners(frozen["corners"])  # keep auto-detected corners stable across runs

    to_do = [f for f in frames if force or not _rel_out(f.rel, "frames", ".json", out).is_file()]
    if limit:
        keep = set(id(f) for f in to_do[:int(limit)])
        last = to_do[int(limit) - 1] if len(to_do) >= int(limit) else None
        # process in time order; frames after the limit are left for the next run
        frames = [f for f in frames if last is None or f.ts_utc <= last.ts_utc]
        to_do = [f for f in to_do if id(f) in keep]
    log(f"{len(frames)} frame(s) selected, {len(to_do)} to segment"
        f"{' (dry run)' if dry_run else ''}; output {out}")
    if dry_run:
        return {"selected": len(frames), "to_do": len(to_do), "out": str(out), "dry_run": True,
                "layout": str(lp) if lp else None}
    if not to_do and (out / "plants.csv").is_file() and not force:
        _check_requested(_read_json(out / "run.json"), backend, backend_name, backend_opts, out)
        # nothing new: don't load the model (minutes for SAM); results and run.json stay as they are
        log("nothing to segment: all selected frames are already done (use --force to redo)")
        return {"status": "up_to_date", "selected": len(frames), "n_processed": 0, "n_replayed": len(frames),
                "n_dark": 0, "out": str(out)}

    # -- backend & config check ----------------------------------------------------------------
    if backend is None:
        from .backends import get_backend
        opts = dict(backend_opts or {})
        if min_area_px is not None:
            opts.setdefault("min_area_px", min_area_px)
        backend = get_backend(backend_name, **opts)
    tracker_opts = dict(tracker_opts or {})
    if min_area_px is not None:
        tracker_opts.setdefault("min_new_area", min_area_px)
    tracker = Tracker(layout, **tracker_opts)
    desc = backend.describe()
    prev_run = _read_json(out / "run.json")
    history_src = prev_run
    if force and out.is_dir():
        for sub in ("frames", "masks", "overlays"):
            shutil.rmtree(out / sub, ignore_errors=True)
        for name in ("plants.csv", "summary.csv", "tracks.json", "overlays.mp4", "layout_resolved.json"):
            try:
                (out / name).unlink()
            except FileNotFoundError:
                pass
        prev_run = None
    config = {"backend": {k: v for k, v in desc.items() if k not in ("device", "weights_path")},
              "tracker": tracker.describe(), "layout": layout.source if layout else None,
              "min_area_px": min_area_px}
    has_results = (out / "frames").is_dir() and any((out / "frames").rglob("*.json"))
    if prev_run and has_results:
        old = prev_run.get("config", {})
        diff = [k for k in FINGERPRINT_KEYS if json.dumps(old.get(k), sort_keys=True) != json.dumps(config.get(k), sort_keys=True)]
        if diff:
            raise SegmentError(f"existing results in {out} were made with different {', '.join(diff)} "
                               f"settings; re-run with --force to start over (or keep the old settings)")
    out.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_info = {"tool": "trellis_segment", "version": __version__, "data_dir": str(data_dir),
                "started": started, "status": "running", "config": config, "model": desc,
                "filters": {"start": start, "end": end, "hours": hours, "every": every, "triggers": triggers,
                            "limit": limit, "min_brightness": min_brightness},
                "overlays_every": overlays, "python": sys.version.split()[0]}
    if history_src:
        run_info["history"] = (history_src.get("history") or [])[-20:] + [
            {k: history_src.get(k) for k in ("started", "finished", "status", "n_processed", "version")}]
    _json_atomic(out / "run.json", run_info)

    # -- main loop --------------------------------------------------------------------------------
    scale = None
    stats = {"n_processed": 0, "n_replayed": 0, "n_dark": 0, "n_failed": 0, "seconds": [], "devices": {},
             "max_vram_mb": 0}
    todo_ids = set(id(f) for f in to_do)
    n_todo = len(to_do)
    k_done = 0
    try:
        for idx, f in enumerate(frames):
            jpath = _rel_out(f.rel, "frames", ".json", out)
            mpath = _rel_out(f.rel, "masks", ".png", out)
            if id(f) not in todo_ids:
                rec = _read_json(jpath)
                if rec and not rec.get("skipped"):
                    tracker.replay(rec.get("plants", []), rec["t"],
                                   lambda mp=mpath: detections_from_labels(read_label_png(mp))
                                   if mp.is_file() else {})
                    stats["n_replayed"] += 1
                continue
            k_done += 1
            t0 = time.perf_counter()
            base = {"frame": f.rel, "t": f.ts_utc.timestamp(),
                    "timestamp_utc": f.ts_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "timestamp_local": f.ts_local.isoformat(timespec="seconds"), "version": __version__}
            img = read_image(f.path)
            if img is None:
                stats["n_failed"] += 1
                log(f"warning: cannot read {f.rel}")
                continue
            H, W = img.shape[:2]
            base["size"] = [W, H]
            small = cv2.resize(img, (max(1, W // 16), max(1, H // 16)), interpolation=cv2.INTER_AREA)
            luma = float(np.array(cv2.mean(small)[:3]) @ np.array([0.114, 0.587, 0.299]))
            if luma < min_brightness:
                _json_atomic(jpath, dict(base, skipped="dark", luma=round(luma, 2), plants=[]))
                stats["n_dark"] += 1
                log(f"segment: {k_done}/{n_todo} {f.rel} dark (luma {luma:.1f}), skipped")
                continue
            if scale is None:
                scale = load_scale(data_dir, (W, H)) or {"mm_per_px": None}
            if layout is not None and (layout.auto or layout.H is None):
                layout.ensure_corners(img)
                _json_atomic(out / "layout_resolved.json", layout.to_dict())
            elif layout is not None and not (out / "layout_resolved.json").is_file():
                _json_atomic(out / "layout_resolved.json", layout.to_dict())
            dets = backend.segment(img)
            info = dict(getattr(backend, "last_info", {}) or {})
            if min_area_px:
                dets = [d for d in dets if d.area >= min_area_px]
            obs = tracker.update(dets, base["t"])
            plants = []
            for o in sorted(obs, key=lambda o: o.track.label):
                p = {"plant_id": o.track.plant_id, "label": o.track.label, "cell": o.track.cell,
                     "genotype": o.track.genotype, "treatment": o.track.treatment}
                p.update(measure(o.det, img, scale.get("mm_per_px")))
                p["flags"] = o.flags + [x for x in o.det.flags if x not in o.flags]
                p["source_label"] = o.det.label
                plants.append(p)
            lab = paint_labels((H, W), [(o.track.label, o.det) for o in sorted(obs, key=lambda o: -o.det.area)])
            write_label_png(mpath, lab)
            elapsed = time.perf_counter() - t0
            rec = dict(base, luma=round(luma, 2), n_detections=len(dets), backend=desc.get("backend"),
                       device=info.get("device"), segment_s=info.get("elapsed_s"), elapsed_s=round(elapsed, 3),
                       mm_per_px=scale.get("mm_per_px"), plants=plants, info=info)
            _json_atomic(jpath, rec)
            if overlays and (k_done - 1) % int(overlays) == 0:
                ov = render_overlay(img, lab, plants, layout, overlay_width,
                                    title=f"{base['timestamp_local'][:16].replace('T', ' ')}  n={len(plants)}")
                opath = _rel_out(f.rel, "overlays", ".jpg", out)
                opath.parent.mkdir(parents=True, exist_ok=True)
                ok, buf = cv2.imencode(".jpg", ov, [cv2.IMWRITE_JPEG_QUALITY, 88])
                if ok:
                    buf.tofile(str(opath))
            stats["n_processed"] += 1
            stats["seconds"].append(elapsed)
            dev = info.get("device") or "cpu"
            stats["devices"][dev] = stats["devices"].get(dev, 0) + 1
            stats["max_vram_mb"] = max(stats["max_vram_mb"], info.get("max_vram_mb") or 0)
            log(f"segment: {k_done}/{n_todo} {f.rel} plants={len(plants)} dets={len(dets)} "
                f"{elapsed:.2f}s{' [' + dev + ']' if dev != 'cpu' else ''}")
            del img, lab, small, dets, obs
            if k_done % 10 == 0:
                gc.collect()
        status = "done"
    except KeyboardInterrupt:
        status = "interrupted"
        log("interrupted: results so far are kept; run again to resume")
    finally:
        backend.close()

    # -- tables ------------------------------------------------------------------------------------
    recs = []
    for p in sorted((out / "frames").rglob("*.json")) if (out / "frames").is_dir() else []:
        r = _read_json(p)
        if r and "t" in r:
            recs.append(r)
    recs.sort(key=lambda r: (r["t"], r["frame"]))
    n_rows = write_plants_csv(out / "plants.csv", recs)
    write_summary_csv(out / "summary.csv", recs)
    _json_atomic(out / "tracks.json", {"mode": tracker.describe()["mode"], "tracks": tracker.summary(),
                                       "n_outside_tray": tracker.n_outside})
    video_path = None
    if video and status == "done":
        ovs = sorted((out / "overlays").rglob("*.jpg"), key=lambda p: p.stem) if (out / "overlays").is_dir() else []
        if ovs:
            n = encode_timelapse(ovs, out / "overlays.mp4")
            video_path = str(out / "overlays.mp4")
            log(f"overlay timelapse: {n} frames -> {video_path}")
    secs = stats.pop("seconds")
    run_info.update(status=status, finished=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    n_frames_total=len(recs), n_plant_rows=n_rows, scale=scale, video=video_path,
                    timing={"mean_s": round(float(np.mean(secs)), 3) if secs else None,
                            "median_s": round(float(np.median(secs)), 3) if secs else None,
                            "total_s": round(float(np.sum(secs)), 1)}, **stats)
    _json_atomic(out / "run.json", run_info)
    log(f"done: {stats['n_processed']} segmented, {stats['n_replayed']} already done, {stats['n_dark']} dark; "
        f"{len(tracker.tracks)} plant(s); plants.csv {n_rows} rows")
    return run_info
