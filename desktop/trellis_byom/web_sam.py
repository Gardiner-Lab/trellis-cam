"""The API of prompted models (SAM, sam.py): outline what a person points at on a picture.

    POST /api/my-models/sam/embed     {"model": key, "ds": entry id, "picture": path in the entry}
                                      -> {"width", "height", "ms", "cached", "model": {...}}
    POST /api/my-models/sam/segment   {"model", "ds", "picture", "points": [[x, y, 1|0], ...], "box": [x0, y0, x1, y1]}
                                      -> {"polygon": [[x, y], ...], "area_px", "score", "box", "ms", "width", "height", "model"}

The models themselves are listed by ``GET /api/my-models?task=prompted-segmentation`` (web.py).
A picture is named by a library entry and a path inside it: an image file in that entry's folder
(after following links), never a hidden one. Nothing else on the computer can be read this way.
Coordinates are pixels of the picture as it is stored. The same-origin and JSON-only rules of the
dashboard's other POST routes apply (trellis_dashboard/app.py).
"""
from __future__ import annotations

import re
from pathlib import Path

from flask import abort, jsonify, request

from . import registry, sam

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
MAX_PICTURE_BYTES = 80 * 1024 ** 2


def register(app) -> None:
    def body() -> dict:
        if (request.content_length or 0) > 256 * 1024:
            abort(413, "too much data for one prompt")
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def model_of(data: dict) -> sam.SamModel:
        key = data.get("model")
        if not isinstance(key, str) or not key:
            abort(400, "say which SAM model to use (model)")
        try:
            model = registry.load(key)
        except KeyError:
            abort(404, "that model is not added to the app: add it on the My models page")
        except ValueError as e:
            abort(400, str(e))
        if not isinstance(model, sam.SamModel):
            abort(400, "that model is not a SAM model (it does not outline what it is pointed at)")
        return model

    def picture_of(data: dict) -> Path:
        from trellis_dashboard.library import PathError, safe_join
        ds_id = data.get("ds")
        if isinstance(ds_id, str) and ds_id.startswith("ds:"):
            ds_id = ds_id[3:]
        if not isinstance(ds_id, str) or not re.fullmatch(r"[0-9a-f]{10}", ds_id):
            abort(400, "a picture must be one of a library entry (ds)")
        ds = app.config["LIBRARY"].get(ds_id)
        if ds is None:
            abort(404, "unknown dataset")
        rel = data.get("picture")
        if not isinstance(rel, str) or len(rel) > 1000:
            abort(400, "picture must be the path of a picture inside the entry")
        try:
            p = safe_join(ds.root, rel)
        except PathError:
            abort(400, "that picture is not inside the entry")
        inside = p.relative_to(Path(ds.root).resolve())
        if any(part.startswith(".") for part in inside.parts) or p.suffix.lower() not in IMAGE_EXTS:
            abort(400, "that is not a picture of the entry")
        if not p.is_file():
            abort(404, "that picture is not there")
        if p.stat().st_size > MAX_PICTURE_BYTES:
            abort(413, "the picture is too big (over 80 MB)")
        return p

    def about(model: sam.SamModel) -> dict:
        return {"key": model.key, "name": model.meta["name"], "version": model.meta["version"]}

    def embedding(model: sam.SamModel, path: Path) -> sam.Embedding:
        try:
            return sam.embed_file(model, path)
        except ValueError as e:
            abort(400, str(e))
        except Exception as e:  # noqa: BLE001 - onnxruntime's own failure, in a sentence
            abort(400, f"the model could not read the picture: {str(e).strip().splitlines()[0][:300] if str(e).strip() else e}")

    @app.post("/api/my-models/sam/embed")
    def sam_embed():
        data = body()
        model = model_of(data)
        emb = embedding(model, picture_of(data))
        return jsonify(width=emb.width, height=emb.height, ms=round(emb.ms, 1), cached=emb.cached, model=about(model))

    @app.post("/api/my-models/sam/segment")
    def sam_segment():
        data = body()
        model = model_of(data)
        emb = embedding(model, picture_of(data))
        try:
            out = sam.segment(model, emb, points=data.get("points"), box=data.get("box"))
        except ValueError as e:
            abort(400, str(e))
        except Exception as e:  # noqa: BLE001
            abort(400, f"the model could not outline that: {str(e).strip().splitlines()[0][:300] if str(e).strip() else e}")
        out.pop("mask", None)
        return jsonify(dict(out, width=emb.width, height=emb.height, embed_ms=0 if emb.cached else round(emb.ms, 1),
                            model=about(model)))
