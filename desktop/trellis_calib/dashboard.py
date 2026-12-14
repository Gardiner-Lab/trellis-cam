"""Dashboard integration (Flask Blueprint): calibration status per dataset, a page to click scale
points / chart corners on calibration shots (written to the session's manual.json), compute a
profile in the background and open its report.

Registered by trellis_dashboard.app.create_app::

    from trellis_calib.dashboard import register as register_calibration
    register_calibration(app)

It uses the dashboard's Library (``app.config["LIBRARY"]``) for dataset ids and path safety.
"""
from __future__ import annotations

import io
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Dict

from flask import Blueprint, abort, current_app, jsonify, request, send_file

from .profile import _load_file, check_validity, frame_covered, lens_check, read_events
from .session import MANUAL_JSON, PROFILE_JSON, REPORT_HTML, SESSION_RE, SHOT_RE, list_sessions, load_session

STATIC = Path(__file__).resolve().parent / "static"
_jobs: Dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _events_for(root: Path):
    for p in (root / "events.csv", root / "_meta" / "events.csv"):
        if p.is_file():
            return read_events(p)
    return []


def dataset_status(root: Path, frame_times=None, frame_lens=None) -> dict:
    """Calibration sessions + profiles of one dataset folder, newest first, with validity.
    frame_times: unix times of the dataset's frames (-> frames_covered); frame_lens: matching
    (rel, lens_position) pairs (-> lens_check: frames taken at another focus are flagged)."""
    root = Path(root)
    events = _events_for(root)
    out = []
    for sdir in list_sessions(root):
        try:
            s = load_session(sdir)
        except (OSError, ValueError):
            continue
        item = {"session_id": s.id, "n_shots": len(s.shots), "counts": s.counts(),
                "started_utc": s.meta.get("created_utc"), "finished_utc": s.meta.get("finished_utc"),
                "note": s.meta.get("note"), "has_profile": False, "has_report": (sdir / REPORT_HTML).is_file(),
                "manual": s.manual}
        pj = sdir / PROFILE_JSON
        if pj.is_file():
            try:
                prof = _load_file(pj)
                v = check_validity(prof, events)
                item.update(has_profile=True, profile=prof.summary(), validity=v)
                if frame_times is not None:
                    item["frames_covered"] = sum(1 for t in frame_times if frame_covered(v, t))
                if frame_lens is not None:
                    lc = lens_check(prof, frame_lens)
                    lc["flagged"] = lc["flagged"][:50]
                    item["lens_check"] = lc
                    if lc["n_flagged"]:
                        v["warnings"].append(
                            f"{lc['n_flagged']} of {lc['checked']} frames were taken at a lens position more than "
                            f"{lc['tolerance_dpt']} dpt from the calibration's {lc['profile_lens_position']} "
                            "(refocused, e.g. daily autofocus): they are flagged; set auto-adjust focus to "
                            "'locked' on the camera")
                        if v["status"] == "valid":
                            v["status"] = "warn"
            except (OSError, ValueError, KeyError) as e:
                item["profile_error"] = str(e)
        out.append(item)
    active = next((x for x in out if x.get("has_profile") and x["validity"]["status"] != "invalid"), None)
    if active:
        state = "calibrated" if active["validity"]["status"] == "valid" else "warn"
    elif any(x.get("has_profile") for x in out):
        state = "invalid"
    elif out:
        state = "not_computed"
    else:
        state = "none"
    return {"state": state, "sessions": out, "active": active["session_id"] if active else None}


def register(app) -> None:
    app.register_blueprint(make_blueprint())


def make_blueprint() -> Blueprint:
    bp = Blueprint("trellis_calib", __name__, static_folder=str(STATIC), static_url_path="/calib/static")

    def lib():
        return current_app.config["LIBRARY"]

    def ds_or_404(ds_id: str):
        if not re.fullmatch(r"[0-9a-f]{10}", ds_id or ""):
            abort(404, "unknown dataset")
        ds = lib().get(ds_id)
        if ds is None:
            abort(404, "unknown dataset")
        return ds

    def session_dir(ds, sid: str) -> Path:
        if not SESSION_RE.match(sid or ""):
            abort(404, "unknown calibration session")
        d = (ds.root / "_calibration" / sid)
        try:
            if not d.is_dir() or d.resolve().parent != (ds.root / "_calibration").resolve():
                abort(404, "unknown calibration session")
        except OSError:
            abort(404, "unknown calibration session")
        return d

    def shot_path(d: Path, name: str) -> Path:
        if not SHOT_RE.match(name or "") or "/" in name or "\\" in name or name.startswith("."):
            abort(400, "invalid shot name")
        p = d / name
        if not p.is_file():
            abort(404, "no such shot")
        return p

    @bp.get("/calib/")
    def page():
        return send_file(STATIC / "calib.html", max_age=0)

    @bp.get("/api/calib/library")
    def library():
        out = []
        for ds in lib().scan(force=request.args.get("refresh") == "1"):
            try:
                ds.load()
                st = dataset_status(ds.root, [r["t"] for r in ds.records],
                                 [(r.get("rel"), r.get("lens_position")) for r in ds.records])
            except Exception as e:  # one bad dataset must not break the list
                st = {"state": "error", "error": str(e), "sessions": []}
            out.append({"id": ds.id, "name": ds.name, "count": len(ds.records), **st})
        return jsonify(datasets=out)

    @bp.get("/api/ds/<ds_id>/calibration")
    def status(ds_id):
        ds = ds_or_404(ds_id)
        ds.load()
        return jsonify(dataset_status(ds.root, [r["t"] for r in ds.records],
                                 [(r.get("rel"), r.get("lens_position")) for r in ds.records]))

    @bp.get("/api/ds/<ds_id>/calibration/<sid>")
    def session(ds_id, sid):
        ds = ds_or_404(ds_id)
        d = session_dir(ds, sid)
        s = load_session(d)
        shots = [{"name": x.name, "step": x.step, "index": x.index, "params": x.params,
                  "sanity": x.sidecar.get("sanity"), "resolution": x.sidecar.get("resolution"),
                  "excluded": x.name in (s.manual.get("exclude") or [])} for x in s.shots]
        with _jobs_lock:
            job = dict(_jobs.get(f"{ds_id}/{sid}") or {})
        return jsonify(session_id=sid, meta=s.meta, manual=s.manual, shots=shots, job=job or None,
                       has_profile=(d / PROFILE_JSON).is_file(), has_report=(d / REPORT_HTML).is_file())

    @bp.get("/api/ds/<ds_id>/calibration/<sid>/shot/<name>")
    def shot(ds_id, sid, name):
        ds = ds_or_404(ds_id)
        p = shot_path(session_dir(ds, sid), name)
        try:
            w = max(64, min(int(request.args.get("w", 1600)), 8000))
        except ValueError:
            abort(400, "w must be an integer")
        from PIL import Image
        with Image.open(p) as im:
            full = im.size
            im.draft("RGB", (w, w))
            im = im.convert("RGB")
            if im.width > w:
                im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
        buf.seek(0)
        resp = send_file(buf, mimetype="image/jpeg", max_age=60)
        resp.headers["X-Full-Size"] = f"{full[0]}x{full[1]}"
        return resp

    @bp.get("/api/ds/<ds_id>/calibration/<sid>/report")
    def report(ds_id, sid):
        d = session_dir(ds_or_404(ds_id), sid)
        if not (d / REPORT_HTML).is_file():
            abort(404, "no report yet: compute the profile first")
        return send_file(d / REPORT_HTML, mimetype="text/html", max_age=0)

    @bp.get("/api/ds/<ds_id>/calibration/<sid>/profile")
    def profile(ds_id, sid):
        d = session_dir(ds_or_404(ds_id), sid)
        if not (d / PROFILE_JSON).is_file():
            abort(404, "no profile yet")
        return send_file(d / PROFILE_JSON, mimetype="application/json", max_age=0,
                         as_attachment=request.args.get("download") == "1")

    @bp.put("/api/ds/<ds_id>/calibration/<sid>/manual")
    def manual(ds_id, sid):
        ds = ds_or_404(ds_id)
        d = session_dir(ds, sid)
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            abort(400, "JSON object body required")
        try:
            cur = json.loads((d / MANUAL_JSON).read_text(encoding="utf-8")) if (d / MANUAL_JSON).is_file() else {}
        except (OSError, ValueError):
            cur = {}
        names = {p.name for p in d.iterdir() if p.is_file()}
        try:
            new = _clean_manual(body, names)
        except ValueError as e:
            abort(400, str(e))
        for key in ("scale", "chart"):
            if key in new:
                merged = dict(cur.get(key) or {})
                for k, v in new[key].items():
                    if v is None:
                        merged.pop(k, None)
                    else:
                        merged[k] = v
                cur[key] = merged
        if "exclude" in new:
            cur["exclude"] = new["exclude"]
        cur["updated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        tmp = d / ("." + MANUAL_JSON + ".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        os.replace(tmp, d / MANUAL_JSON)
        return jsonify(manual=cur)

    @bp.post("/api/ds/<ds_id>/calibration/<sid>/compute")
    def compute(ds_id, sid):
        ds = ds_or_404(ds_id)
        d = session_dir(ds, sid)
        body = request.get_json(silent=True) or {}
        alpha = body.get("alpha", 0.5) if isinstance(body, dict) else 0.5
        if not isinstance(alpha, (int, float)) or not 0 <= alpha <= 1:
            abort(400, "alpha must be between 0 and 1")
        key = f"{ds_id}/{sid}"
        with _jobs_lock:
            if any(j.get("running") for j in _jobs.values()):
                abort(409, "a calibration is already being computed")
            job = {"running": True, "log": [], "error": None, "started": time.time(), "finished": None}
            _jobs[key] = job

        def run():
            from .compute import compute_session
            try:
                compute_session(d, alpha=float(alpha), log=lambda s: job["log"].append(str(s)))
            except Exception as e:  # report, never crash the dashboard
                job["error"] = f"{type(e).__name__}: {e}"
            finally:
                job["running"] = False
                job["finished"] = time.time()

        threading.Thread(target=run, name="calib-compute", daemon=True).start()
        return jsonify(job=job), 202

    @bp.get("/api/ds/<ds_id>/calibration/<sid>/compute")
    def compute_status(ds_id, sid):
        ds_or_404(ds_id)
        with _jobs_lock:
            job = _jobs.get(f"{ds_id}/{sid}")
        return jsonify(job=dict(job) if job else None)

    return bp


def _pt(v, what: str):
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ValueError(f"{what}: points must be [x, y]")
    x, y = (float(a) for a in v)
    if not (0 <= x <= 100000 and 0 <= y <= 100000):
        raise ValueError(f"{what}: point outside the image")
    return [round(x, 2), round(y, 2)]


def _clean_manual(body: dict, names) -> dict:
    out = {}
    for key in ("scale", "chart"):
        if key not in body:
            continue
        val = body[key]
        if not isinstance(val, dict):
            raise ValueError(f"{key} must be an object keyed by shot name")
        clean = {}
        for name, v in val.items():
            if name not in names or not SHOT_RE.match(name):
                raise ValueError(f"unknown shot {name!r}")
            if v is None:
                clean[name] = None
            elif key == "scale":
                if not isinstance(v, dict):
                    raise ValueError("scale entries are {points: [[x,y],[x,y]], length_mm}")
                pts = v.get("points")
                if not isinstance(pts, list) or len(pts) != 2:
                    raise ValueError("scale needs exactly 2 points")
                L = v.get("length_mm")
                if not isinstance(L, (int, float)) or not 0 < L <= 10000:
                    raise ValueError("length_mm must be between 0 and 10000")
                p = [_pt(q, "scale") for q in pts]
                if ((p[0][0] - p[1][0]) ** 2 + (p[0][1] - p[1][1]) ** 2) ** 0.5 < 5:
                    raise ValueError("the two points must be at least 5 px apart")
                clean[name] = {"points": p, "length_mm": float(L)}
            else:
                if not isinstance(v, list) or len(v) != 4:
                    raise ValueError("chart needs 4 points: centres of patches 1, 6, 24, 19")
                clean[name] = [_pt(q, "chart") for q in v]
        out[key] = clean
    if "exclude" in body:
        ex = body["exclude"]
        if not isinstance(ex, list) or not all(isinstance(n, str) and n in names for n in ex):
            raise ValueError("exclude must be a list of shot names")
        out["exclude"] = sorted(set(ex))
    return out


__all__ = ["register", "make_blueprint", "dataset_status"]
