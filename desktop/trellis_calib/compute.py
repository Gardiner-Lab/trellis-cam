"""Turn a calibration session into a profile: distortion -> flat field -> scale -> colour ->
reference, then write calibration_profile.json + .npz (+ report.html)."""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Optional

import numpy as np

from . import __version__
from . import colour as colour_mod
from . import distortion as dist_mod
from . import flatfield as flat_mod
from . import scale as scale_mod
from .common import linear_to_u8, read_image, u8_to_linear
from .profile import FORMAT, Profile, check_validity, read_events
from .session import PROFILE_JSON, REPORT_HTML, Session, load_session, utc_iso

Log = Callable[[str], None]


def _median(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return float(np.median(xs)) if xs else None


def _flat_apply(img: np.ndarray, flat: Optional[dict]) -> np.ndarray:
    if not flat or flat.get("status") not in ("pass", "warn"):
        return img
    lin = u8_to_linear(img)
    if flat.get("dark_level_linear"):
        lin = np.clip(lin - np.asarray(flat["dark_level_linear"], np.float32), 0, None)
    h, w = img.shape[:2]
    return linear_to_u8(lin * flat_mod.gain_full(flat["gain"], (w, h)))


def run_distortion(sess: Session, square_mm: float, alpha: float, model: Optional[str], log: Log, workers: int):
    shots = sess.by_step("distortion")
    if not shots:
        return {"status": "skipped", "reason": "no checkerboard shots"}, {}
    params_sq = [s.params.get("square_measured_mm") for s in shots] + [sess.meta.get("params", {}).get("square_measured_mm")]
    sq = square_mm or _median(params_sq) or dist_mod.SQUARE_MM

    def detect(s):
        img = read_image(s.path, 0)
        if img is None:
            return s, None, None
        return s, dist_mod.detect_corners(img), (img.shape[1], img.shape[0])

    views, sizes, failed = [], set(), []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for s, c, size in ex.map(detect, shots):
            if c is None:
                failed.append(s.name)
                log(f"  distortion: no 9x6 board in {s.name}")
                continue
            views.append((s.name, c))
            sizes.add(size)
    if len(sizes) > 1:
        return {"status": "fail", "error": f"checkerboard shots have different sizes {sorted(sizes)}"}, {}
    if not views:
        return {"status": "fail", "error": "the 9x6 checkerboard was not found in any shot", "not_detected": failed}, {}
    size = sizes.pop()
    log(f"  distortion: board found in {len(views)}/{len(shots)} shots, calibrating "
        f"({'all models' if not model else model})...")
    res = dist_mod.calibrate(views, size, sq, alpha=alpha, force_model=model)
    res["not_detected"] = failed
    res["square_mm_used"] = sq
    if res.get("status") == "fail":
        return res, {}
    corners = {n: c for n, c in views}
    return res, {"corners": corners}


def run_flat(sess: Session, log: Log) -> dict:
    flats = [read_image(s.path) for s in sess.by_step("flat")]
    flats = [f for f in flats if f is not None]
    darks = [read_image(s.path) for s in sess.by_step("dark")]
    darks = [d for d in darks if d is not None]
    dark = None
    dstats = None
    if darks:
        dark = np.mean(np.stack(darks).astype(np.float32), axis=0).round().astype(np.uint8)
        dstats = flat_mod.dark_stats(dark)
    if not flats:
        out = {"status": "skipped", "reason": "no flat-field shots"}
        if dstats:
            out["dark"] = dstats
        return out
    log(f"  flat field: {len(flats)} sheet shot(s){', dark frame' if dark is not None else ''}")
    out = flat_mod.compute_flat(flats, dark)
    if dstats:
        out["dark"] = dstats
    return out


def _undist(pts, dist: dict):
    if dist.get("status") not in ("pass", "warn"):
        return np.asarray(pts, np.float64).reshape(-1, 2)
    return dist_mod.undistort_points(pts, dist["model"], np.array(dist["camera_matrix"]),
                                     np.array(dist["dist_coeffs"]), np.array(dist["new_camera_matrix"]))


def run_scale(sess: Session, dist: dict, bar_mm: Optional[float], log: Log) -> dict:
    shots = sess.by_step("scale")
    manual = (sess.manual.get("scale") or {}) if isinstance(sess.manual.get("scale"), dict) else {}
    if not shots:
        return {"status": "skipped", "reason": "no scale shots"}
    meas, failed = [], []
    sess_bar = sess.meta.get("params", {}).get("bar_measured_mm")
    for s in shots:
        m = manual.get(s.name)
        rec = {"shot": s.name, "height_mm": s.params.get("height_mm"), "label": s.params.get("label")}
        if isinstance(m, dict) and m.get("points") and m.get("length_mm"):
            p = _undist(m["points"], dist)
            L = float(m["length_mm"])
            px = float(np.hypot(*(p[1] - p[0])))
            rec.update(method="manual", px_per_mm=px / L, length_mm=L, points=m["points"], length_px=round(px, 3))
        else:
            img = read_image(s.path)
            det = scale_mod.detect_scale_bar(img) if img is not None else None
            if det is None:
                failed.append(s.name)
                log(f"  scale: bar not found in {s.name} (click its ends on the dashboard calibration page)")
                continue
            measured = s.params.get("bar_measured_mm") or sess_bar or bar_mm or scale_mod.BAR_MM
            k = float(measured) / scale_mod.BAR_MM  # printer scaling
            cen = _undist(det["centres"], dist)
            t = np.arange(len(cen))
            coef, *_ = np.linalg.lstsq(np.stack([t, np.ones_like(t)], 1).astype(float), cen, rcond=None)
            step = float(np.hypot(*coef[0]))
            rec.update(method="auto", px_per_mm=step / (scale_mod.BLOCK_PITCH_MM * k),
                       px_per_mm_original=det["px_per_mm"] / k, points=det["points"], n_blocks=det["n_blocks"],
                       residual_px=det["residual_px"], bar_measured_mm=float(measured),
                       square_px_per_mm=None if det.get("square_px_per_mm") is None
                       else round(det["square_px_per_mm"] / k, 4))  # an enlarged print has a k x bigger square
        rec["px_per_mm"] = round(rec["px_per_mm"], 5)
        meas.append(rec)
    if not meas:
        return {"status": "fail", "error": "scale bar not found in any shot", "not_detected": failed}
    canopy = [m for m in meas if m.get("label") == "canopy"]
    if not canopy:
        hs = [m for m in meas if m.get("height_mm") is not None]
        canopy = [max(hs, key=lambda m: m["height_mm"])] if hs else meas
        h0 = canopy[0].get("height_mm")
        canopy = [m for m in meas if m.get("height_mm") == h0] if h0 is not None else meas
    vals = [m["px_per_mm"] for m in canopy]
    ppm = float(np.mean(vals))
    spread = (max(vals) - min(vals)) / ppm if len(vals) > 1 else 0.0
    hm = scale_mod.height_model(meas)
    warnings = []
    status = "pass"
    if spread > 0.01:
        warnings.append(f"scale shots at the same height disagree by {spread:.1%}: tray tilted or bar not flat?")
        status = "warn"
    if hm is not None and not hm.get("valid"):
        warnings.append(hm.get("error"))
        status = "warn"
    elif hm is not None and hm.get("warning"):
        warnings.append(hm["warning"])  # informational: px/mm between the heights is still fine
    if dist.get("status") not in ("pass", "warn"):
        warnings.append("no lens calibration: px/mm is only valid near where the bar was (distortion not removed)")
        status = "warn"
    return {"status": status, "px_per_mm": round(ppm, 5), "mm_per_px": round(1 / ppm, 6),
            "space": "undistorted" if dist.get("status") in ("pass", "warn") else "original",
            "height_mm": canopy[0].get("height_mm"), "n_shots": len(meas), "spread": round(spread, 4),
            "measurements": meas, "height_model": hm, "not_detected": failed, "warnings": warnings}


def run_colour(sess: Session, flat: dict, log: Log) -> dict:
    shots = sess.by_step("colour")
    if not shots:
        return {"status": "skipped", "reason": "no colour chart shots"}
    manual = sess.manual.get("chart") if isinstance(sess.manual.get("chart"), dict) else {}
    best = None
    for s in shots:
        img = read_image(s.path)
        if img is None:
            continue
        img = _flat_apply(img, flat)  # the CCM is applied after the flat field, so fit it there
        corners = (manual or {}).get(s.name)
        r = colour_mod.analyse_chart(img, corners=corners if isinstance(corners, list) and len(corners) == 4 else None)
        r["shot"] = s.name
        log(f"  colour: {s.name}: " + (r.get("error") or
                                       f"dE2000 {r['delta_e_before']['mean']:.1f} -> {r['delta_e_after']['mean']:.1f} ({r['model']})"))
        if r.get("status") == "fail":
            best = best or r
            continue
        if best is None or best.get("status") == "fail" or r["delta_e_after"]["mean"] < best["delta_e_after"]["mean"]:
            best = r
    if best is None:
        return {"status": "fail", "error": "no readable colour chart shot"}
    best["flat_field_applied"] = flat.get("status") in ("pass", "warn")
    return best


def run_reference(sess: Session, flat: dict) -> dict:
    shots = sess.by_step("reference")
    if not shots:
        return {"status": "skipped", "reason": "no reference shot"}
    out = []
    for s in shots:
        roi = s.params.get("roi")
        img = read_image(s.path)
        if img is None or not roi:
            out.append({"shot": s.name, "roi": roi, "error": "no ROI marked" if not roi else "unreadable"})
            continue
        img = _flat_apply(img, flat)
        h, w = img.shape[:2]
        x0, y0, x1, y1 = int(roi[0] * w), int(roi[1] * h), max(int(roi[2] * w), int(roi[0] * w) + 1), \
            max(int(roi[3] * h), int(roi[1] * h) + 1)
        patch = img[y0:y1, x0:x1].reshape(-1, 3).astype(np.float64)
        mean = patch.mean(axis=0)[::-1]
        out.append({"shot": s.name, "roi": roi, "mean_rgb": [round(float(v), 2) for v in mean],
                    "std_rgb": [round(float(v), 2) for v in patch.std(axis=0)[::-1]],
                    "clipped_frac": round(float(((patch >= 250).any(axis=1)).mean()), 4)})
    ok = [o for o in out if "mean_rgb" in o]
    if not ok:
        return {"status": "warn", "shots": out, "warnings": ["reference shot without a marked patch (ROI)"]}
    m = ok[-1]
    return {"status": "pass" if m["clipped_frac"] < 0.01 else "warn", "roi": m["roi"], "mean_rgb": m["mean_rgb"],
            "shots": out, "flat_field_applied": flat.get("status") in ("pass", "warn"),
            "note": "Later frames: compare this patch's RGB to mean_rgb to detect drift (lamps, card ageing)."}


def compute_session(path, out: Optional[Path] = None, square_mm: Optional[float] = None,
                    bar_mm: Optional[float] = None, alpha: float = 0.5, model: Optional[str] = None,
                    report: bool = True, events_path: Optional[Path] = None, log: Log = print,
                    workers: int = 4) -> dict:
    """Compute and write the profile. Returns {"profile": data, "json", "npz", "report"}."""
    t0 = time.time()
    sess = load_session(Path(path).resolve())
    log(f"session {sess.id}: {len(sess.shots)} shots " + ", ".join(f"{k} {v}" for k, v in sess.counts().items() if v))
    out = Path(out).resolve() if out else sess.dir / PROFILE_JSON
    dist, dist_arrays = run_distortion(sess, square_mm, alpha, model, log, workers)
    flat = run_flat(sess, log)
    sc = run_scale(sess, dist, bar_mm, log)
    col = run_colour(sess, flat, log)
    ref = run_reference(sess, flat)

    res = sess.resolution
    if res is None and dist.get("image_size"):
        res = dist["image_size"]
    side0 = sess.shots[0].sidecar if sess.shots else {}
    lens = _median([((s.sidecar.get("metadata") or {}).get("LensPosition")) for s in sess.shots])
    flat_json = {k: v for k, v in flat.items() if k != "gain"}
    if "gain" in flat:
        flat_json["array"] = "flat_gain"
    dist_json = {k: v for k, v in dist.items() if not k.startswith("_")}
    steps = {"distortion": dist.get("status", "skipped"), "scale": sc.get("status", "skipped"),
             "colour": col.get("status", "skipped"), "flat_field": flat.get("status", "skipped"),
             "reference": ref.get("status", "skipped")}
    warnings = []
    for name, block in (("distortion", dist), ("scale", sc), ("colour", col), ("flat_field", flat),
                        ("reference", ref)):
        if block.get("error"):
            warnings.append(f"{name}: {block['error']}")
        warnings += [f"{name}: {w}" for w in block.get("warnings", []) or []]
    if sess.meta.get("settings", {}).get("focus", {}).get("mode") not in (None, "manual"):
        warnings.append("focus was not locked (manual) during the session: the calibration is only valid if the "
                        "lens position never changes")
    data = {
        "format": FORMAT, "version": 1, "software": f"trellis_calib {__version__}",
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "camera_id": sess.camera_id, "sensor_model": sess.meta.get("sensor_model") or side0.get("sensor_model"),
        "resolution": res, "lens_position": lens,
        "camera_settings": sess.meta.get("settings") or side0.get("settings"),
        "session": {"id": sess.id, "dir": str(sess.dir), "started_utc": utc_iso(sess.started),
                    "finished_utc": utc_iso(sess.finished), "n_shots": len(sess.shots), "counts": sess.counts(),
                    "note": sess.meta.get("note")},
        "valid_from_utc": utc_iso(sess.started),
        "validity": {"rule": "valid until the camera is moved, refocused or its resolution / flips change "
                             "(events.csv); colour also until exposure / white balance change", "max_age_days": 90},
        "apply_order": ["flat_field", "colour", "undistort"],
        "steps": steps,
        "distortion": dist_json, "scale": sc, "colour": col, "flat_field": flat_json, "reference": ref,
        "npz": out.with_suffix(".npz").name, "warnings": warnings,
        "colour_source_note": "CCM fitted on JPEG (sRGB) values linearised with the sRGB curve; the DNGs are kept "
                              "for a future RAW pipeline (no DNG reader in the main environment).",
    }
    arrays: Dict[str, np.ndarray] = {}
    if "gain" in flat:
        arrays["flat_gain"] = flat["gain"].astype(np.float16)
    if dist.get("status") in ("pass", "warn"):
        arrays["camera_matrix"] = np.array(dist["camera_matrix"])
        arrays["dist_coeffs"] = np.array(dist["dist_coeffs"])
        arrays["new_camera_matrix"] = np.array(dist["new_camera_matrix"])
    if col.get("status") in ("pass", "warn"):
        arrays["ccm"] = np.array(col["matrix"])
    events = read_events(events_path or sess.events_path())
    prof = Profile(data, arrays, out)
    data["validity_check"] = check_validity(prof, events)
    if any(e["t"] >= (sess.started or 0) and e["t"] <= (sess.finished or 0) for e in events
           if e["event"] in ("calibrate", "config_change", "auto_adjust")):
        warnings.append("camera settings changed during the calibration session (see events.csv)")

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name("." + out.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=_json_default), encoding="utf-8")
    os.replace(tmp, out)
    npz = out.with_suffix(".npz")
    np.savez_compressed(npz, **arrays)
    rep = None
    if report:
        from .report import write_report
        rep = write_report(sess, prof, dist_arrays, flat, out.with_name(REPORT_HTML))
    log(f"profile -> {out}" + (f"\nreport  -> {rep}" if rep else "") + f"  ({time.time() - t0:.1f} s)")
    return {"profile": data, "json": out, "npz": npz, "report": rep, "profile_obj": prof}


def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    raise TypeError(type(o).__name__)


__all__ = ["compute_session"]
