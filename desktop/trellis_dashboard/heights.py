"""Dashboard page for side-view plant heights (``/heights/``): list the photos in
``<dataset>/_sideview/``, click ruler marks / soil line / plant tops, type or import hand
measurements, and rebuild the height-corrected plants.csv. Storage and maths live in
``trellis_segment.heights``; this module only does HTTP and path safety. The photos are only read.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

from flask import Blueprint, Response, abort, current_app, jsonify, request, send_file

from .library import PathError, safe_join

STATIC = Path(__file__).resolve().parent / "static"


def register(app) -> None:
    app.register_blueprint(make_blueprint())


def make_blueprint() -> Blueprint:
    from trellis_segment import heights as H

    bp = Blueprint("trellis_heights", __name__)

    def lib():
        return current_app.config["LIBRARY"]

    def ds_or_404(ds_id: str):
        if not re.fullmatch(r"[0-9a-f]{10}", ds_id or ""):
            abort(404, "unknown dataset")
        ds = lib().get(ds_id)
        if ds is None:
            abort(404, "unknown dataset")
        return ds

    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            abort(400, "JSON object body required")
        return data

    def photo_path(ds, rel) -> Path:
        root = H.sideview_dir(ds.root)
        if not isinstance(rel, str) or Path(rel).suffix.lower() not in H.IMAGE_EXTS:
            abort(400, "not a side-view photo")
        try:
            p = safe_join(root, rel)
        except PathError as e:
            abort(400, str(e))
        if not root.is_dir() or not p.is_file():
            abort(404, "no such side-view photo")
        return p

    @bp.get("/heights/")
    def page():
        return send_file(STATIC / "heights.html", max_age=0)

    @bp.get("/api/heights/library")
    def library():
        out = []
        for ds in lib().scan(force=request.args.get("refresh") == "1"):
            sv = H.sideview_dir(ds.root)
            n_photos = sum(1 for p in sv.rglob("*") if p.suffix.lower() in H.IMAGE_EXTS) if sv.is_dir() else 0
            out.append({"id": ds.id, "name": ds.name, "n_photos": n_photos,
                        "n_measurements": len(H.read_heights(H.heights_csv(ds.root))),
                        "has_segment": (ds.root / "_analysis" / "segment" / "plants.csv").is_file()})
        return jsonify(datasets=out)

    @bp.get("/api/ds/<ds_id>/heights")
    def overview(ds_id):
        ds = ds_or_404(ds_id)
        rows = H.read_heights(H.heights_csv(ds.root))
        photos = H.list_photos(ds.root)
        marked = {}
        for r in rows:
            if r["image"]:
                marked[r["image"]] = marked.get(r["image"], 0) + 1
        for ph in photos:
            ph["n_marked"] = marked.get(f"{H.SIDEVIEW_DIR}/{ph['rel']}", 0)
        known = H.known_plants(ds.root)
        return jsonify(name=ds.name, folder=str(H.sideview_dir(ds.root)), csv=str(H.heights_csv(ds.root)),
                       photos=photos, rows=rows, settings=H.read_settings(ds.root),
                       plants={"cells": known["cells"], "plant_ids": known["plant_ids"], "meta": known["meta"]},
                       has_segment=(ds.root / "_analysis" / "segment" / "plants.csv").is_file())

    @bp.get("/api/ds/<ds_id>/heights/photo")
    def photo(ds_id):
        ds = ds_or_404(ds_id)
        p = photo_path(ds, request.args.get("path", ""))
        try:
            w = max(64, min(int(request.args.get("w", 1600)), 8000))
        except ValueError:
            abort(400, "w must be an integer")
        from PIL import Image, ImageOps
        try:
            with Image.open(p) as im:
                im.draft("RGB", (w, w))
                im = ImageOps.exif_transpose(im).convert("RGB")
                full = _full_size(p)
                if im.width > w:
                    im = im.resize((w, max(1, round(im.height * w / im.width))), Image.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=88)
        except OSError:
            abort(415, "cannot read this image (convert HEIC photos to JPEG)")
        buf.seek(0)
        resp = send_file(buf, mimetype="image/jpeg", max_age=60)
        resp.headers["X-Full-Size"] = f"{full[0]}x{full[1]}"
        return resp

    @bp.get("/api/ds/<ds_id>/heights/clicks")
    def clicks(ds_id):
        ds = ds_or_404(ds_id)
        rel = request.args.get("path", "")
        photo_path(ds, rel)
        rows = H.read_heights(H.heights_csv(ds.root))
        dt, src = H.photo_datetime(photo_path(ds, rel))
        return jsonify(clicks=H.photo_clicks(rows, f"{H.SIDEVIEW_DIR}/{rel}"), size=_full_size(photo_path(ds, rel)),
                       date=dt.date().isoformat() if dt else None, date_source=src)

    @bp.put("/api/ds/<ds_id>/heights/photo")
    def save(ds_id):
        ds = ds_or_404(ds_id)
        b = body()
        rel = b.get("path", "")
        photo_path(ds, rel)
        try:
            res = H.save_photo(ds.root, rel, b.get("clicks") or {}, operator=b.get("operator") or "")
        except H.HeightError as e:
            abort(400, str(e))
        return jsonify(res)

    @bp.post("/api/ds/<ds_id>/heights/preview")
    def preview(ds_id):
        ds_or_404(ds_id)
        try:
            return jsonify(H.measure_photo(body().get("clicks") or {}))
        except H.HeightError as e:
            abort(400, str(e))

    @bp.post("/api/ds/<ds_id>/heights/manual")
    def manual(ds_id):
        ds = ds_or_404(ds_id)
        b = body()
        try:
            row = H.manual_row(str(b.get("date", "")), str(b.get("key", "")), b.get("height_mm"),
                               note=b.get("note") or "", operator=b.get("operator") or "", known=H.known_plants(ds.root))
        except H.HeightError as e:
            abort(400, str(e))
        H.add_rows(ds.root, [row])
        return jsonify(row=row), 201

    @bp.post("/api/ds/<ds_id>/heights/import")
    def import_(ds_id):
        ds = ds_or_404(ds_id)
        text = body().get("csv")
        if not isinstance(text, str) or not text.strip():
            abort(400, "csv text required")
        if len(text) > 2_000_000:
            abort(400, "csv too large")
        rows, errors = H.parse_import(text, H.known_plants(ds.root))
        if rows:
            H.add_rows(ds.root, rows)
        return jsonify(imported=len(rows), errors=errors)

    @bp.delete("/api/ds/<ds_id>/heights/row/<rid>")
    def delete(ds_id, rid):
        ds = ds_or_404(ds_id)
        if not re.fullmatch(r"[0-9a-f]{6,32}", rid or ""):
            abort(404, "no such measurement")
        if not H.delete_row(ds.root, rid):
            abort(404, "no such measurement")
        return jsonify(ok=True)

    @bp.put("/api/ds/<ds_id>/heights/settings")
    def settings(ds_id):
        ds = ds_or_404(ds_id)
        try:
            return jsonify(settings=H.write_settings(ds.root, body()))
        except H.HeightError as e:
            abort(400, str(e))

    @bp.get("/api/ds/<ds_id>/heights/export.csv")
    def export(ds_id):
        ds = ds_or_404(ds_id)
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", ds.name) + "_heights.csv"
        return Response(H.export_csv(ds.root), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @bp.post("/api/ds/<ds_id>/heights/apply")
    def apply(ds_id):
        ds = ds_or_404(ds_id)
        job = current_app.config["JOBS"].current
        if job is not None and job.status in ("queued", "running") and getattr(job, "kind", "") == "segment":
            abort(409, "a segmentation job is running; apply the heights when it has finished")
        from trellis_segment.pipeline import SegmentError, rebuild_tables
        log = []
        try:
            info = rebuild_tables(ds.root, log=log.append)
        except (SegmentError, H.HeightError, ValueError) as e:
            abort(400, str(e))
        return jsonify(dict(info, log=log))

    return bp


def _full_size(p: Path):
    from PIL import Image
    with Image.open(p) as im:
        w, h = im.size
        try:
            o = im.getexif().get(0x0112, 1)
        except Exception:  # noqa: BLE001
            o = 1
    return [h, w] if o in (5, 6, 7, 8) else [w, h]
