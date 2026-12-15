"""Flask application: JSON API + static single-page UI."""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Iterable, Optional

from flask import Flask, Response, abort, jsonify, request, send_file

from . import __version__
from .jobs import JobError, JobManager, sam_python
from .library import (DARK_LUMA, META_SERIES, Dataset, Library, PathError, _read_json, safe_join)

STATIC = Path(__file__).resolve().parent / "static"
VIDEO_NAME_RE = re.compile(r"^[^/\\:]+\.mp4$", re.I)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


def create_app(library_dir, allowed_hosts: Optional[Iterable[str]] = None, warm: bool = True) -> Flask:
    lib = Library(Path(library_dir))
    jobs = JobManager()
    app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
    app.config["LIBRARY"] = lib
    app.config["JOBS"] = jobs
    # Measurement calibration (trellis_calib): /calib/ page + /api/ds/<id>/calibration*.
    from trellis_calib.dashboard import register as _register_calibration
    _register_calibration(app)
    # Side-view plant heights (trellis_segment.heights): /heights/ page + /api/ds/<id>/heights*.
    from .heights import register as _register_heights
    _register_heights(app)
    app.config["JSON_SORT_KEYS"] = False
    hosts = set(LOCAL_HOSTS) | set(allowed_hosts or ())

    # -- request guards ---------------------------------------------------------------------

    @app.before_request
    def _guard():
        host = (request.host or "").rsplit(":", 1)[0] if not (request.host or "").startswith("[") \
            else request.host.split("]")[0] + "]"
        if hosts and "*" not in hosts and host not in hosts:
            abort(403, "host not allowed")  # DNS-rebinding protection
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            origin = request.headers.get("Origin")
            if origin and re.sub(r"^https?://", "", origin).rsplit(":", 1)[0].strip("[]") not in \
                    {h.strip("[]") for h in hosts} and "*" not in hosts:
                abort(403, "cross-origin request rejected")
            if request.content_length and not request.is_json:
                abort(415, "JSON body required")

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; img-src 'self' data: blob:; media-src 'self'; "
                                "style-src 'self' 'unsafe-inline'; script-src 'self'")
        return resp

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    @app.errorhandler(415)
    def _err(e):
        if request.path.startswith("/api/"):
            return jsonify(error=getattr(e, "description", str(e))), e.code
        return e

    def ds_or_404(ds_id: str) -> Dataset:
        if not re.fullmatch(r"[0-9a-f]{10}", ds_id or ""):
            abort(404, "unknown dataset")
        ds = lib.get(ds_id)
        if ds is None:
            abort(404, "unknown dataset")
        return ds.load()

    def frame_or_404(ds: Dataset, i: int):
        try:
            return ds.frame(i)
        except IndexError:
            abort(404, "frame index out of range")

    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            abort(400, "JSON object body required")
        return data

    # -- pages ------------------------------------------------------------------------------

    @app.get("/")
    def index():
        return send_file(STATIC / "index.html", max_age=0)

    @app.get("/api/library")
    def api_library():
        sets = lib.scan(force=request.args.get("refresh") == "1")
        out = []
        for ds in sets:
            try:
                out.append(ds.summary())
                if warm and ds.luma_pending():
                    lib.request_warm(ds)  # background thumbnails + brightness for dark/gap stats
            except Exception as e:  # unreadable dataset shouldn't break the overview
                out.append({"id": ds.id, "name": ds.name, "error": str(e), "count": 0})
        return jsonify(root=lib.root.name, root_path=str(lib.root), version=__version__, datasets=out,
                       job=jobs.current.to_dict() if jobs.current else None)

    @app.get("/api/ds/<ds_id>")
    def api_dataset(ds_id):
        ds = ds_or_404(ds_id)
        if request.args.get("refresh") == "1":
            ds.load(force=True)
        s = ds.summary()
        s.update(gaps=ds.gaps.get("gaps", []), reports=ds.reports(), warm=ds.warm_state,
                 path=str(ds.root), scale=ds.get_scale(),
                 logs={name: ds.log_path(name).relative_to(ds.root).as_posix()
                       for name in ("captures.csv", "skipped.csv", "events.csv") if ds.log_path(name).is_file()})
        return jsonify(s)

    @app.get("/api/ds/<ds_id>/frames")
    def api_frames(ds_id):
        ds = ds_or_404(ds_id)
        if warm and ds.luma_pending():
            lib.request_warm(ds)
        r = ds.records
        lumas = [ds.luma_of(f) for f in ds.frames]
        series = [{"key": "luma", "label": "Brightness (luma)", "unit": "0-255", "values": lumas}]
        for key, label, unit, *_ in META_SERIES:
            vals = [rec.get(key) for rec in r]
            if any(v is not None for v in vals):
                series.append({"key": key, "label": label, "unit": unit, "values": vals})
        report = None
        reports = ds.reports()
        want = request.args.get("report")
        name = want if want in reports else (reports[0] if reports and want != "none" else None)
        if name:
            try:
                report = ds.read_report(name)
            except (PathError, OSError):
                report = None
        return jsonify(
            id=ds.id, n=len(r), camera_id=ds.camera_id, dark_threshold=DARK_LUMA,
            rel=[x["rel"] for x in r], t=[x["t"] for x in r], local=[x["local"] for x in r],
            off=[x["off"] for x in r], date=[x["date"] for x in r], days=ds.days(), series=series, gaps=ds.gaps, report=report, reports=reports,
            skipped=[{"t": k["t"], "reason": k["reason"], "brightness": k["brightness"], "lux": k["lux"]}
                     for k in ds.skipped],
            trigger=[x.get("trigger") for x in r], events=ds.events,
            luma_pending=sum(v is None for v in lumas), warm=ds.warm_state)

    @app.get("/api/ds/<ds_id>/days")
    def api_days(ds_id):
        """Local days with frames, optionally limited to ?date=D or ?start=D1&end=D2 (inclusive);
        ``frames`` lists the matching frame indices."""
        ds = ds_or_404(ds_id)
        a = request.args
        try:
            idx = ds.select(a.get("start") or None, a.get("end") or None, a.get("date") or None)
        except ValueError:
            abort(400, description="dates must be YYYY-MM-DD and start <= end")
        keep = {ds.records[i]["date"] for i in idx}
        return jsonify(days=[d for d in ds.days() if d["date"] in keep], frames=idx, n=len(idx))

    @app.get("/api/ds/<ds_id>/frame/<int:i>")
    def api_frame(ds_id, i):
        ds = ds_or_404(ds_id)
        f = frame_or_404(ds, i)
        rec = dict(ds.records[i])
        side = _read_json(f.path.with_suffix(".json"))
        if "w" not in rec:
            try:
                from PIL import Image
                with Image.open(f.path) as im:
                    rec["w"], rec["h"] = im.size
            except OSError:
                pass
        rec["luma"] = ds.luma_of(f)
        rec["sidecar"] = side
        rec["size_bytes"] = f.path.stat().st_size if f.path.exists() else None
        md = (side or {}).get("metadata") if isinstance((side or {}).get("metadata"), dict) else {}
        rec["averaged_frames"] = md.get("AveragedFrames")
        rec["raw_size_bytes"] = None
        if rec.get("raw"):
            try:
                rec["raw_size_bytes"] = safe_join(ds.root, rec["raw"]).stat().st_size
            except (PathError, OSError):
                rec["raw"] = None
        return jsonify(rec)

    @app.get("/api/ds/<ds_id>/thumb/<int:i>")
    def api_thumb(ds_id, i):
        ds = ds_or_404(ds_id)
        frame_or_404(ds, i)
        path, data = ds.ensure_thumb(i)
        if path is not None:
            return send_file(path, mimetype="image/jpeg", max_age=3600)
        if data is not None:
            return send_file(io.BytesIO(data), mimetype="image/jpeg", max_age=3600)
        abort(404, "cannot read image")

    @app.get("/api/ds/<ds_id>/image/<int:i>")
    def api_image(ds_id, i):
        ds = ds_or_404(ds_id)
        f = frame_or_404(ds, i)
        return send_file(f.path, max_age=3600, conditional=True)

    @app.get("/api/ds/<ds_id>/file")
    def api_file(ds_id):
        """Download any file inside the dataset (captures.csv, render reports...), strictly confined."""
        ds = ds_or_404(ds_id)
        try:
            p = safe_join(ds.root, request.args.get("path", ""))
        except PathError as e:
            abort(400, str(e))
        if not p.is_file():
            abort(404, "not found")
        return send_file(p, as_attachment=request.args.get("download") == "1", conditional=True, max_age=0)

    # -- videos -----------------------------------------------------------------------------

    @app.get("/api/ds/<ds_id>/videos")
    def api_videos(ds_id):
        return jsonify(videos=ds_or_404(ds_id).videos())

    @app.get("/api/ds/<ds_id>/video/<path:name>")
    def api_video(ds_id, name):
        ds = ds_or_404(ds_id)
        if not VIDEO_NAME_RE.match(name):
            abort(400, "invalid video name")
        try:
            p = safe_join(ds.renders_dir, name)
        except PathError as e:
            abort(400, str(e))
        if not p.is_file():
            abort(404, "not found")
        return send_file(p, mimetype="video/mp4", conditional=True, max_age=0)

    # -- device events & scale ---------------------------------------------------------------

    @app.get("/api/ds/<ds_id>/events")
    def api_events(ds_id):
        return jsonify(events=ds_or_404(ds_id).events)

    @app.get("/api/ds/<ds_id>/scale")
    def api_scale_get(ds_id):
        return jsonify(scale=ds_or_404(ds_id).get_scale())

    @app.put("/api/ds/<ds_id>/scale")
    def api_scale_put(ds_id):
        ds = ds_or_404(ds_id)
        try:
            return jsonify(scale=ds.set_scale(body()))
        except ValueError as e:
            abort(400, str(e))

    @app.delete("/api/ds/<ds_id>/scale")
    def api_scale_delete(ds_id):
        if not ds_or_404(ds_id).delete_scale():
            abort(404, "no scale stored")
        return jsonify(ok=True)

    # -- annotations ------------------------------------------------------------------------

    @app.get("/api/ds/<ds_id>/annotations")
    def api_ann_list(ds_id):
        return jsonify(annotations=ds_or_404(ds_id).annotations())

    @app.post("/api/ds/<ds_id>/annotations")
    def api_ann_add(ds_id):
        ds = ds_or_404(ds_id)
        try:
            return jsonify(ds.add_annotation(body())), 201
        except ValueError as e:
            abort(400, str(e))

    @app.put("/api/ds/<ds_id>/annotations/<aid>")
    def api_ann_update(ds_id, aid):
        ds = ds_or_404(ds_id)
        try:
            a = ds.update_annotation(aid, body())
        except ValueError as e:
            abort(400, str(e))
        if a is None:
            abort(404, "annotation not found")
        return jsonify(a)

    @app.delete("/api/ds/<ds_id>/annotations/<aid>")
    def api_ann_delete(ds_id, aid):
        if not ds_or_404(ds_id).delete_annotation(aid):
            abort(404, "annotation not found")
        return jsonify(ok=True)

    @app.get("/api/ds/<ds_id>/annotations.csv")
    def api_ann_csv(ds_id):
        ds = ds_or_404(ds_id)
        fname = re.sub(r"[^A-Za-z0-9_.-]+", "_", ds.name) + "_annotations.csv"
        return Response("﻿" + ds.annotations_csv(), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    # -- plants (trellis_segment results) ---------------------------------------------------

    @app.get("/api/ds/<ds_id>/plants")
    def api_plants(ds_id):
        ds = ds_or_404(ds_id)
        try:
            res = ds.segment_results()
        except (OSError, ValueError) as e:
            res = {"available": False, "error": str(e)}
        return jsonify(dict(res, sam3_available=sam_python() is not None))

    @app.get("/api/ds/<ds_id>/plants/mask/<int:i>")
    def api_plant_mask(ds_id, i):
        ds = ds_or_404(ds_id)
        frame_or_404(ds, i)
        try:
            w = int(request.args.get("w", 1280))
        except ValueError:
            abort(400, "w must be an integer")
        data = ds.segment_mask_png(i, w)
        if data is None:
            abort(404, "no plant masks for this frame")
        return send_file(io.BytesIO(data), mimetype="image/png", max_age=60)

    @app.post("/api/ds/<ds_id>/segment")
    def api_segment(ds_id):
        ds = ds_or_404(ds_id)
        try:
            job = jobs.start_segment(ds, body())
        except JobError as e:
            abort(400, str(e))
        except RuntimeError as e:
            abort(409, str(e))
        return jsonify(job.to_dict()), 202

    # -- render jobs ------------------------------------------------------------------------

    @app.post("/api/ds/<ds_id>/render")
    def api_render(ds_id):
        ds = ds_or_404(ds_id)
        try:
            job = jobs.start(ds, body())
        except JobError as e:
            abort(400, str(e))
        except FileExistsError as e:
            abort(409, str(e))
        except RuntimeError as e:
            abort(409, str(e))
        return jsonify(job.to_dict()), 202

    @app.get("/api/job")
    def api_job():
        return jsonify(job=jobs.current.to_dict() if jobs.current else None)

    @app.post("/api/job/cancel")
    def api_job_cancel():
        return jsonify(cancelled=jobs.cancel())

    return app
