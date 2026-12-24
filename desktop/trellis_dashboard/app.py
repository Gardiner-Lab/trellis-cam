"""Flask application: JSON API + static single-page UI."""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Iterable, Optional

from flask import Flask, Response, abort, jsonify, request, send_file
from werkzeug.exceptions import InternalServerError

from . import __version__
from .jobs import JobError, JobManager
from .library import (DARK_LUMA, META_SERIES, Dataset, Library, PathError, _read_json, safe_join)

STATIC = Path(__file__).resolve().parent / "static"
VIDEO_NAME_RE = re.compile(r"^[^/\\:]+\.mp4$", re.I)
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


def _split_host(host: str, scheme: str) -> tuple:
    """'127.0.0.1:8765' -> ('127.0.0.1', 8765); '[::1]' -> ('::1', 80); the port from the scheme if none."""
    host = (host or "").strip().lower()
    port = None
    if host.startswith("["):
        name, _, rest = host[1:].partition("]")
        if rest.startswith(":") and rest[1:].isdigit():
            port = int(rest[1:])
    elif host.count(":") == 1:
        name, _, p = host.partition(":")
        port = int(p) if p.isdigit() else -1
    else:
        name = host
    return name, port if port is not None else (443 if scheme == "https" else 80)


def _same_origin(origin: str, scheme: str, host: str, hosts) -> bool:
    """Is ``origin`` (an Origin header) this server: same scheme, an allowed host name, same port?"""
    m = re.fullmatch(r"(https?)://([^/]+)", (origin or "").strip().lower())
    if not m:
        return False  # "null" (a sandboxed page or a file) and anything odd
    o_name, o_port = _split_host(m.group(2), m.group(1))
    s_name, s_port = _split_host(host, scheme)
    allowed = {h.strip("[]").lower() for h in hosts} | {s_name}
    return m.group(1) == scheme and o_name in allowed and o_port == s_port


def create_app(library_dir, allowed_hosts: Optional[Iterable[str]] = None, warm: bool = True,
               addons: Optional[Iterable[str]] = None) -> Flask:
    lib = Library(Path(library_dir))
    jobs = JobManager()
    app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
    app.config["LIBRARY"] = lib
    app.config["JOBS"] = jobs
    # Measurement calibration (trellis_calib): /calib/ page + /api/ds/<id>/calibration*.
    from trellis_calib.dashboard import register as _register_calibration
    _register_calibration(app)
    app.config.setdefault("RAW_BODY_PATHS", set())
    # Bring your own model (trellis_byom): /my-models/ page, /api/my-models*, /api/ds/<id>/my-models*.
    from trellis_byom.web import register as _register_my_models
    _register_my_models(app)
    from trellis_byom.web_sam import register as _register_sam   # SAM: outline what is pointed at
    _register_sam(app)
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
            # A page of another server on this computer (another port) is another origin: refused.
            # No Origin header at all (curl, scripts) is allowed; browsers send one with every POST.
            if origin and "*" not in hosts and not _same_origin(origin, request.scheme, request.host, hosts):
                abort(403, "cross-origin request rejected")
            # JSON only, except where a route takes a file as it is (RAW_BODY_PATHS: a model's .zip)
            if request.content_length and not request.is_json and request.path not in app.config["RAW_BODY_PATHS"]:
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
    @app.errorhandler(413)
    @app.errorhandler(415)
    def _err(e):
        if request.path.startswith("/api/"):
            return jsonify(error=getattr(e, "description", str(e))), e.code
        return e

    @app.errorhandler(500)
    def _err500(e):
        if request.path.startswith("/api/"):
            # an unexpected error: say what it was in a sentence, not as an HTML page
            cause = getattr(e, "original_exception", None)
            if cause is not None:  # an exception nobody caught
                text = f"something went wrong: {getattr(cause, 'strerror', None) or cause}"
            elif getattr(e, "description", None) and e.description != InternalServerError.description:
                text = e.description  # abort(500, "a sentence"): add-on routes rely on it reaching the page
            else:
                text = "something went wrong in the dashboard"
            return jsonify(error=text), 500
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
        removed = [{"rel": r, "name": r.rsplit("/", 1)[-1], "exists": (lib.root / r).is_dir()} for r in lib.removed()]
        return jsonify(root=lib.root.name, root_path=str(lib.root), version=__version__, datasets=out, removed=removed,
                       unreachable=lib.unreachable(),   # folders used where they are that are not there now (a drive not connected)
                       job=jobs.current.to_dict() if jobs.current else None)

    @app.post("/api/ds/<ds_id>/remove")
    def api_ds_remove(ds_id):
        """Take a dataset out of the library's list. Its photos, videos and results stay on disk."""
        ds = ds_or_404(ds_id)
        if jobs.busy():
            abort(409, "wait for the running render to finish first")
        try:
            return jsonify(removed=lib.remove(ds), name=ds.name)
        except ValueError as e:
            abort(400, str(e))

    @app.post("/api/library/put-back")
    def api_library_put_back():
        data = request.get_json(silent=True) or {}
        folder = data.get("rel") or data.get("path")
        if not isinstance(folder, str) or not folder:
            abort(400, "rel or path required")
        try:
            back = lib.put_back(folder)
        except ValueError as e:
            abort(400, str(e))
        return jsonify(back=back)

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
            off=[x["off"] for x in r], series=series, gaps=ds.gaps, report=report, reports=reports,
            skipped=[{"t": k["t"], "reason": k["reason"], "brightness": k["brightness"], "lux": k["lux"]}
                     for k in ds.skipped],
            trigger=[x.get("trigger") for x in r], events=ds.events,
            luma_pending=sum(v is None for v in lumas), warm=ds.warm_state)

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

    # Optional add-ons (extra pages and routes kept outside this package): see addons.py.
    from .addons import load as _load_addons
    _load_addons(app, addons)

    return app
