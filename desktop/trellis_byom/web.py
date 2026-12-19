"""The "My models" page and its API, and the API of the dataset tab "Models".

Paths (kept apart from the private add-on's /models/ and /api/models/):

    GET  /my-models/                          the page: add a model, the models added
    GET  /api/my-models                       the models added, and what this window can do
    GET  /api/my-models/<key>                 one model (with its licence text)
    GET  /api/my-models/<key>/sample          its sample picture
    POST /api/my-models/<key>/check           check it again (files, fingerprint, a run on the sample)
    POST /api/my-models/<key>/remove          take it out (kept a week); gives a token for undo
    POST /api/my-models/undo                  {"undo": token}
    POST /api/my-models/check                 {"path": folder or .zip} or {"choose": "folder"|"zip"}: check a model
    POST /api/my-models/upload?kind=zip       body: the .zip itself: check it
    POST /api/my-models/upload?kind=photo&token=T   body: a JPEG or PNG to try the model on
    POST /api/my-models/check/<token>/run     {"photo": "sample"|"own"}: run the model being checked
    GET  /api/my-models/check/<token>/image   ?which=sample|own: the picture it ran on
    POST /api/my-models/check/<token>/add     {"replace": false}: copy it into the app

    GET  /api/ds/<id>/my-models               the models, the saved runs and the picture folders of an entry
    POST /api/ds/<id>/my-models/run           start a run (the dashboard's one background job)
    GET  /api/ds/<id>/my-models/<key>/results what a run found (results.json)
"""
from __future__ import annotations

import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from flask import abort, jsonify, request, send_file, send_from_directory

from . import analysis, archive, onnxfile, registry, runtime, scale, schema

STATIC = Path(__file__).resolve().parent / "static"
UPLOAD_PATH = "/api/my-models/upload"
TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")
PENDING_TTL_S = 3600
MAX_PHOTO_BYTES = 80 * 1024 ** 2
ZIP_TYPES = {"application/zip", "application/x-zip-compressed", "application/octet-stream"}
PHOTO_TYPES = {"image/jpeg": ".jpg", "image/png": ".png"}


class Pending:
    """A model folder being checked, before it is added."""

    def __init__(self, folder: Path, temp: Path, source: str):
        self.token = secrets.token_hex(8)
        self.folder = folder
        self.temp = temp                  # the app's own working folder for this check (unpacked zip, photo)
        self.source = source
        self.created = time.time()
        self.photo = None
        self.model = None
        self.report = None

    def cleanup(self) -> None:
        shutil.rmtree(self.temp, ignore_errors=True)


def register(app) -> None:
    pending = {}
    lock = threading.Lock()
    app.config.setdefault("RAW_BODY_PATHS", set()).add(UPLOAD_PATH)

    def incoming() -> Path:
        return registry.root() / ".incoming"

    def tidy() -> None:
        now = time.time()
        with lock:
            for t, p in list(pending.items()):
                if now - p.created > PENDING_TTL_S:
                    p.cleanup()
                    del pending[t]
        with lock:
            alive = {p.temp.name for p in pending.values()}
        try:
            for d in incoming().iterdir():      # left over from an earlier start of the app
                if d.name not in alive and now - d.stat().st_mtime > PENDING_TTL_S:
                    shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass

    def body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def shell():
        return app.config.get("APP_SHELL")

    def new_pending(folder: Path, temp: Path, source: str) -> dict:
        p = Pending(folder, temp, source)
        model, rep = runtime.open_folder(folder)
        if model is not None:
            runtime.load_session(model, rep)
        p.model = model if rep.ok else None
        p.report = rep
        with lock:
            pending[p.token] = p
            for t in sorted(pending, key=lambda k: pending[k].created)[:-6]:   # keep the last few
                pending.pop(t).cleanup()
        return check_reply(p)

    def check_reply(p: Pending) -> dict:
        rep = p.report
        exists = False
        if rep.meta.get("id") and rep.meta.get("version"):
            exists = (registry.root() / f"{rep.meta['id']}@{rep.meta['version']}").is_dir()
        return {"token": p.token, "source": p.source, "report": rep.to_dict(), "exists": exists,
                "sample_url": f"/api/my-models/check/{p.token}/image?which=sample" if rep.sample else None}

    def pending_or_404(token: str) -> Pending:
        with lock:
            p = pending.get(token) if TOKEN_RE.match(token or "") else None
        if p is None:
            abort(404, "that check has expired: choose the model again")
        return p

    def temp_dir() -> Path:
        d = incoming() / secrets.token_hex(6)
        d.mkdir(parents=True, exist_ok=False)
        return d

    def from_zip(zip_path: Path, temp: Path, source: str) -> dict:
        try:
            folder = archive.extract(zip_path, temp / "model")
        except archive.ArchiveError as e:
            shutil.rmtree(temp, ignore_errors=True)
            abort(400, str(e)[:1].upper() + str(e)[1:] + ".")
        return new_pending(folder, temp, source)

    # -- pages ---------------------------------------------------------------------------------

    @app.get("/my-models/")
    def my_models_page():
        return send_file(STATIC / "page.html", max_age=0)

    @app.get("/my-models/static/<path:name>")
    def my_models_static(name):
        return send_from_directory(STATIC, name, max_age=0)

    # -- the models added ----------------------------------------------------------------------

    @app.get("/api/my-models")
    def api_list():
        tidy()
        registry.purge_removed()
        sh = shell()
        task = request.args.get("task") or None
        run_on = request.args.get("run_on") or None
        return jsonify(models=registry.list(task=task, run_on=run_on), folder=str(registry.root()),
                       can_choose=bool(sh and getattr(sh, "choose_folder", None)),
                       can_choose_file=bool(sh and getattr(sh, "choose_file", None)),
                       onnxruntime=runtime.onnxruntime_available(), max_gb=onnxfile.env_max_bytes() / 1024 ** 3,
                       readers=schema.READERS)

    def key_or_404(key: str) -> Path:
        try:
            folder = registry.folder_of(key)
        except KeyError:
            abort(404, "no such model")
        if not folder.is_dir():
            abort(404, "no such model")
        return folder

    @app.get("/api/my-models/<key>")
    def api_one(key):
        folder = key_or_404(key)
        e = registry._entry(folder)
        _model, rep = runtime.open_folder(folder, hash_file=False)
        e["licence_text"] = rep.licence_text
        e["meta"] = rep.meta
        return jsonify(e)

    @app.get("/api/my-models/<key>/sample")
    def api_sample(key):
        folder = key_or_404(key)
        s = runtime.find_sample(folder)
        if s is None:
            abort(404, "this model has no sample picture")
        return send_file(s, max_age=0)

    @app.post("/api/my-models/<key>/check")
    def api_recheck(key):
        key_or_404(key)
        return jsonify(registry.check(key))

    @app.post("/api/my-models/<key>/remove")
    def api_remove(key):
        key_or_404(key)
        try:
            return jsonify(undo=registry.remove(key), key=key)
        except OSError as e:
            abort(409, f"the model could not be removed: {e.strerror or e}")

    @app.post("/api/my-models/undo")
    def api_undo():
        try:
            return jsonify(key=registry.undo(str(body().get("undo", ""))))
        except KeyError:
            abort(404, "there is nothing to undo any more")
        except FileExistsError as e:
            abort(409, str(e))

    # -- checking a model before it is added ---------------------------------------------------

    @app.post("/api/my-models/check")
    def api_check():
        tidy()
        data = body()
        path = data.get("path")
        sh = shell()
        if not path:
            want = data.get("choose", "folder")
            if want == "zip" and sh and getattr(sh, "choose_file", None):
                path = sh.choose_file("Choose the model's .zip file")
            elif want == "folder" and sh and getattr(sh, "choose_folder", None):
                path = sh.choose_folder("Choose the model's folder (with model.onnx or, for SAM, encoder.onnx and decoder.onnx, and model.json)")
            else:
                abort(400, "type the folder's path: this window cannot show a folder chooser")
            if not path:
                return jsonify(cancelled=True)
        src = Path(str(path).strip()).expanduser()
        if not src.is_absolute():
            abort(400, "give the whole path of the folder, starting from the top (for example /Users/me/models/leaf)")
        if src.is_file() and src.suffix.lower() == ".zip":
            return jsonify(from_zip(src, temp_dir(), src.name))
        if not src.is_dir():
            abort(400, "that folder was not found")
        return jsonify(new_pending(src, temp_dir(), str(src)))

    def read_body_to(path: Path, cap: int) -> int:
        n = 0
        with open(path, "wb") as fh:
            while True:
                block = request.stream.read(1 << 20)
                if not block:
                    break
                n += len(block)
                if n > cap:
                    raise ValueError("too big")
                fh.write(block)
        return n

    @app.post(UPLOAD_PATH)
    def api_upload():
        tidy()
        kind = request.args.get("kind")
        ctype = (request.mimetype or "").lower()
        if kind == "zip":
            if ctype not in ZIP_TYPES:
                abort(415, "send the .zip file itself (Content-Type application/zip)")
            temp = temp_dir()
            try:
                read_body_to(temp / "upload.zip", onnxfile.env_max_bytes() + 64 * 1024 ** 2)
            except ValueError:
                shutil.rmtree(temp, ignore_errors=True)
                abort(413, "the .zip is bigger than the app takes")
            name = re.sub(r"[^\w.\- ]+", "_", request.args.get("name", "upload.zip"))[:120]
            reply = from_zip(temp / "upload.zip", temp, name)
            (temp / "upload.zip").unlink(missing_ok=True)
            return jsonify(reply)
        if kind == "photo":
            p = pending_or_404(request.args.get("token", ""))
            if ctype not in PHOTO_TYPES:
                abort(415, "send a JPEG or PNG picture")
            dest = p.temp / f"own{PHOTO_TYPES[ctype]}"
            try:
                read_body_to(dest, MAX_PHOTO_BYTES)
            except ValueError:
                dest.unlink(missing_ok=True)
                abort(413, "the picture is too big (over 80 MB)")
            if runtime.read_image(dest) is None:
                dest.unlink(missing_ok=True)
                abort(400, "that file could not be read as a picture")
            p.photo = dest
            return jsonify(ok=True)
        abort(400, "kind must be zip or photo")

    @app.get("/api/my-models/check/<token>/image")
    def api_check_image(token):
        p = pending_or_404(token)
        if request.args.get("which") == "own":
            if not p.photo:
                abort(404, "no picture chosen")
            return send_file(p.photo, max_age=0)
        s = runtime.find_sample(p.folder)
        if s is None:
            abort(404, "the model has no sample picture")
        return send_file(s, max_age=0)

    @app.post("/api/my-models/check/<token>/run")
    def api_check_run(token):
        p = pending_or_404(token)
        if p.model is None:
            abort(400, "the model cannot run until the problems listed are fixed")
        which = body().get("photo", "sample")
        if which == "own":
            if not p.photo:
                abort(400, "choose a picture first")
            img_path = p.photo
        else:
            img_path = runtime.find_sample(p.folder)
            if img_path is None:
                abort(400, "the model has no sample picture: choose one of your own")
        img = runtime.read_image(img_path)
        if img is None:
            abort(400, "the picture could not be read")
        try:
            first = p.model.run(img)       # the first run loads the model and warms it up
            res = p.model.run(img)         # the second shows the real time per picture
        except Exception as e:  # noqa: BLE001 - the model's own failure, in a sentence
            abort(400, f"the model did not run on the picture: {e}")
        diffs = runtime.compare_expected(res, p.report.expected) if (p.report.expected and which != "own") else []
        return jsonify(result=res.to_dict(), first_ms=round(first.ms, 1), ms=round(res.ms, 1), differences=diffs,
                       expected=bool(p.report.expected) and which != "own",
                       image=f"/api/my-models/check/{p.token}/image?which={'own' if which == 'own' else 'sample'}")

    @app.post("/api/my-models/check/<token>/add")
    def api_check_add(token):
        p = pending_or_404(token)
        if p.model is None:
            abort(400, "the model cannot be added until the problems listed are fixed")
        try:
            entry = registry.add(p.folder, replace=bool(body().get("replace")), source=p.source, sha=p.report.sha256)
        except FileExistsError as e:
            abort(409, str(e) + ": add it again to replace it, or give the new one another version")
        except ValueError as e:
            abort(400, str(e))
        with lock:
            pending.pop(p.token, None)
        p.cleanup()
        return jsonify(model=entry)

    # -- the dataset tab -----------------------------------------------------------------------

    def ds_or_404(ds_id: str):
        if not re.fullmatch(r"[0-9a-f]{10}", ds_id or ""):
            abort(404, "unknown dataset")
        ds = app.config["LIBRARY"].get(ds_id)
        if ds is None:
            abort(404, "unknown dataset")
        return ds.load()

    @app.get("/api/ds/<ds_id>/my-models")
    def api_ds_models(ds_id):
        ds = ds_or_404(ds_id)
        jobs = app.config["JOBS"]
        runs = analysis.runs(ds.root)
        for r in runs:            # made with an older scale? (a few of its pictures, asked again)
            r["scale_check"] = scale.check_sample(ds.root, (r.get("scale") or {}).get("sample"))
        return jsonify(models=[m for m in registry.list() if m["ok"] and m.get("task") != "prompted-segmentation"], runs=runs,
                       scale=ds.get_scale(),
                       folders=analysis.picture_folders(ds.root), photos=len(ds.records),
                       first=ds.records[0]["local"][:10] if ds.records else None,
                       last=ds.records[-1]["local"][:10] if ds.records else None,
                       job=jobs.current.to_dict() if jobs.current else None,
                       onnxruntime=runtime.onnxruntime_available())

    @app.post("/api/ds/<ds_id>/my-models/run")
    def api_ds_run(ds_id):
        ds = ds_or_404(ds_id)
        data = body()
        try:
            model = registry.load(str(data.get("model", "")))
        except KeyError:
            abort(404, "that model is not added to the app")
        except ValueError as e:
            abort(400, str(e))
        opts = {"source": data.get("source", "photos"), "folder": str(data.get("folder") or ""),
                "skip_dark": bool(data.get("skip_dark", True)), "masks": bool(data.get("masks", False)),
                "start": str(data.get("start") or ""), "end": str(data.get("end") or "")}
        for k, lo, hi, cast in (("every_n", 1, 100000, int), ("every_hours", 0, 24 * 30, float)):
            v = data.get(k) or (1 if k == "every_n" else 0)
            try:
                v = cast(v)
            except (TypeError, ValueError):
                abort(400, f"{k} must be a number")
            if not lo <= v <= hi:
                abort(400, f"{k} must be between {lo} and {hi}")
            opts[k] = v
        for k in ("start", "end"):
            if opts[k] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", opts[k]):
                abort(400, f"{k} must be a date, YYYY-MM-DD")
        try:
            items = analysis.plan(ds, opts["source"], opts["folder"], opts["every_n"], opts["every_hours"],
                                  opts["start"], opts["end"])
        except ValueError as e:
            abort(400, str(e))
        except Exception as e:  # noqa: BLE001 - a bad folder path, in a sentence
            abort(400, f"that folder cannot be used: {e}")
        if not items:
            abort(400, "there are no pictures to run on with these settings")
        rep = runtime.Report()
        if not runtime.load_session(model, rep):
            abort(400, " ".join(rep.problems))

        def task(job):
            def progress(i, n, rel):
                job.progress = 0.99 * i / max(1, n)
                job.phase = f"picture {i} of {n}" if i < n else "writing the tables"
            job.log.append(f"{model.meta['name']} {model.meta['version']} on {len(items)} picture(s)")
            out = analysis.run(ds, model, opts, progress, lambda: job.cancelled, job.id)
            job.log.append(f"results in {out.relative_to(ds.root).as_posix()}/")

        try:
            job = app.config["JOBS"].start_task(ds, model.meta["name"], "model", task,
                                                dict(opts, model=model.key, pictures=len(items)),
                                                analysis.out_dir(ds.root, model.key))
        except RuntimeError as e:
            abort(409, str(e))
        return jsonify(job.to_dict()), 202

    @app.get("/api/ds/<ds_id>/my-models/<key>/results")
    def api_ds_results(ds_id, key):
        ds = ds_or_404(ds_id)
        if not registry.KEY_RE.match(key or ""):
            abort(404, "no such run")
        p = analysis.out_dir(ds.root, key) / "results.json"
        if not p.is_file():
            abort(404, "this model has not been run on this entry")
        return send_file(p, mimetype="application/json", max_age=0)
