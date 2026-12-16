"""Optional on-device pot identification (off by default: ``pots.enabled: false``).

After a kept capture, a downscaled copy of the frame goes to ONE background worker thread (a
1-slot queue: a capture never waits for it; if the worker is still busy, the older pending frame is
dropped). The worker finds the pots, gives each one a stable id by matching it to the reference
layout saved during setup, and writes the result:

* the photo's JSON sidecar gets a ``pots`` block::

      pots: {model, model_version, backend, n, items: [{id, bbox: [x1, y1, x2, y2], score}],
             missing: [ids], extra: [{bbox, score}], reference: true|false, inference_ms, detect_size}

  bboxes are in full-resolution pixels of the photo. Without a reference layout the ids are
  provisional (row/column order of this frame) and ``reference`` is false.
* ``pots.csv`` next to ``captures.csv`` (same medium): one row per pot per processed photo
  (status ok / missing / extra).
* ``events.csv``: ``pots_missing`` / ``pots_extra`` when the set of missing pots or the number of
  extra detections CHANGES, ``pots_restored`` when all pots are back, ``pots_reference`` when a
  layout is accepted / cleared, ``pots_error`` once per distinct detector problem.

Ids: pots are sorted into rows (by centre y; a new row starts when the centre is more than half a
pot height below the current row) and then by x within a row, and named like tray cells in
desktop/trellis_segment/layout.py: A1, A2, ... B1 ... (row letter, 1-based column).

Detector backends (``pots.backend``), loaded lazily on first use, never at import time:

* ``onnx``: ``onnx_infer.PotDetector(model_path, input_size=640, threads=max_threads)`` with
  ``.detect(image_bgr) -> [{"bbox": [x1, y1, x2, y2], "score": float}, ...]`` (bbox in pixels of
  the image passed in). Needs ``onnxruntime`` and the model file. ``onnx_infer`` is looked up as
  ``trellis_cam.onnx_infer`` and then as a top-level module.
* ``classical``: pure OpenCV, ``trellis_cam.pots_classical.detect_pots(image_bgr) -> [{"bbox",
  "quad", "score"}, ...]`` (a vendored copy of desktop/trellis_pots/classical.py, checked identical
  by tests/test_device_pots.py). Needs ``cv2`` (apt: python3-opencv).
* ``auto``: onnx if onnxruntime, onnx_infer and the model file are all present, else classical.

A detector can also be injected (``PotService(detector=fn)`` / ``set_detector``): any callable
``fn(image_bgr) -> list[{bbox, score}]``; optional attributes ``model`` / ``model_version``.

Memory / CPU on a 1 GB Pi 5: the frame copy handed to the worker is <= DETECT_MAX_SIDE px wide
(~3.5 MB); a YOLO-nano-class ONNX model plus onnxruntime takes ~100-200 MB RSS; inference uses
``max_threads`` cores (default 2: the capture, web server and USB monitor keep the others) at nice
10. Detection on 1 frame / 10 min is ~0.3-2 s of CPU.

Python 3.9 compatible; only the stdlib at import time (numpy / Pillow / cv2 / onnxruntime lazily).
"""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import logging
import math
import os
import queue
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

BACKENDS = ("auto", "onnx", "classical")
CONFIG_DEFAULTS = {
    "enabled": False,
    "backend": "auto",
    # ONNX model; relative paths are relative to the config file's folder.
    "model_path": "~/trellis/models/pots.onnx",
    "every_n_captures": 1,
    "max_threads": 2,
    # Per-pot crops for per-pot timelapses: <data dir>/pots/<pot_id>/<photo stem>.jpg. The window is
    # FIXED per pot id (reference-layout bbox + margin, squared, clamped to the frame), so a
    # timelapse of the crops does not wobble; a pot missing in a frame is still cropped. Made in the
    # worker thread from the full-resolution JPEG; needs a reference layout.
    "crops": {
        "enabled": True,
        "margin": 0.0,  # extra room on every side, as a fraction of the pot's larger bbox side; 0 keeps neighbouring pots out
        "size": 512,  # output square side (px)
        "quality": 90,
    },
}
MAX_THREADS = 4
DETECT_MAX_SIDE = 1280  # long side of the frame copy given to the detector (px)
ONNX_INPUT_SIZE = 640
LAYOUT_NAME = "pots_layout.json"  # in the config folder (state dir)
CSV_NAME = "pots.csv"  # in the data folder, next to captures.csv
CSV_FIELDS = ["timestamp_utc", "file", "pot_id", "status", "x1", "y1", "x2", "y2", "score", "model",
              "model_version"]
MATCH_MIN_IOU = 0.2  # a detection keeps a reference id only if it overlaps it at least this much
ROW_GAP = 0.5  # new row when the centre is > ROW_GAP x median pot height below the current row
LOAD_RETRY_S = 300.0
DETECT_BUSY_TIMEOUT_S = 2.0  # "Detect pots" waits this long for a running per-photo detection  # a backend that failed to load is retried after this long
MAX_DETECTIONS = 500
CROPS_DIR = "pots"  # <medium dir>/pots/<pot_id>/<stem>.jpg (next to the flat photo folder's files)
POT_ID_RE = __import__("re").compile(r"^[A-Z]{1,3}[0-9]{1,3}$")


class PotsUnavailable(RuntimeError):
    """The requested detector backend cannot be used here (missing package / model / module)."""


class PotsBusy(RuntimeError):
    """Another detection is running (the per-photo worker); try again in a moment."""


# --------------------------------------------------------------------------- config


def validate_config(p) -> dict:
    """Validate + normalize the ``pots`` config section (missing keys get defaults)."""
    if p is None:
        p = {}
    if not isinstance(p, dict):
        raise ValueError("pots must be a mapping like {enabled: false, backend: auto}")
    unknown = set(p) - set(CONFIG_DEFAULTS)
    if unknown:
        raise ValueError(f"pots: unknown key(s) {', '.join(sorted(unknown))}")
    out = dict(copy.deepcopy(CONFIG_DEFAULTS), **{k: v for k, v in p.items() if k != "crops"})
    out["crops"] = _validate_crops(p.get("crops"))
    if not isinstance(out["enabled"], bool):
        raise ValueError("pots.enabled must be true or false")
    if out["backend"] not in BACKENDS:
        raise ValueError(f"pots.backend must be one of {', '.join(BACKENDS)}; got {out['backend']!r}")
    mp = out["model_path"]
    if mp is None:
        mp = ""
    if not isinstance(mp, str) or len(mp) > 1024:
        raise ValueError("pots.model_path must be a path (string)")
    out["model_path"] = mp.strip()
    for key, lo, hi in (("every_n_captures", 1, 10000), ("max_threads", 1, MAX_THREADS)):
        v = out[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v) or not lo <= v <= hi:
            raise ValueError(f"pots.{key} must be a whole number from {lo} to {hi}; got {v!r}")
        out[key] = int(v)
    return out


def _validate_crops(c) -> dict:
    if c is None:
        c = {}
    if not isinstance(c, dict):
        raise ValueError("pots.crops must be a mapping like {enabled: true, margin: 0, size: 512}")
    unknown = set(c) - set(CONFIG_DEFAULTS["crops"])
    if unknown:
        raise ValueError(f"pots.crops: unknown key(s) {', '.join(sorted(unknown))}")
    out = dict(CONFIG_DEFAULTS["crops"], **c)
    if not isinstance(out["enabled"], bool):
        raise ValueError("pots.crops.enabled must be true or false")
    m = out["margin"]
    if isinstance(m, bool) or not isinstance(m, (int, float)) or not 0 <= m <= 2:
        raise ValueError(f"pots.crops.margin must be a number from 0 to 2 (fraction of the pot size); got {m!r}")
    out["margin"] = float(m)
    for key, lo, hi in (("size", 64, 2048), ("quality", 50, 100)):
        v = out[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v) or not lo <= v <= hi:
            raise ValueError(f"pots.crops.{key} must be a whole number from {lo} to {hi}; got {v!r}")
        out[key] = int(v)
    return out


def resolve_model_path(model_path: str, base_dir) -> Path:
    p = Path(os.path.expanduser(model_path or CONFIG_DEFAULTS["model_path"]))
    if not p.is_absolute() and base_dir is not None:
        p = Path(base_dir) / p
    return p


# --------------------------------------------------------------------------- geometry


def _box(b):
    x1, y1, x2, y2 = (float(v) for v in b)
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = _box(a)
    bx1, by1, bx2, by2 = _box(b)
    iw = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    ih = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def _center(b):
    x1, y1, x2, y2 = _box(b)
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def _median(vals):
    s = sorted(vals)
    if not s:
        return 0.0
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2.0


def row_label(r: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA (spreadsheet style)."""
    s = ""
    r += 1
    while r > 0:
        r, rem = divmod(r - 1, 26)
        s = chr(65 + rem) + s
    return s


def grid_order(boxes) -> list:
    """[(index, row, col)] sorted by row then column. Rows: by centre y, a new row when a centre is
    more than ROW_GAP x the median box height below the running mean of the current row."""
    if not boxes:
        return []
    cs = [_center(b) for b in boxes]
    med_h = _median([_box(b)[3] - _box(b)[1] for b in boxes]) or 1.0
    rows = []  # [[idx...], mean_cy]
    for i in sorted(range(len(boxes)), key=lambda k: (cs[k][1], cs[k][0])):
        if rows and cs[i][1] - rows[-1][1] <= ROW_GAP * med_h:
            rows[-1][0].append(i)
            rows[-1][1] = sum(cs[k][1] for k in rows[-1][0]) / len(rows[-1][0])
        else:
            rows.append([[i], cs[i][1]])
    out = []
    for r, (idxs, _cy) in enumerate(rows):
        for c, i in enumerate(sorted(idxs, key=lambda k: cs[k][0])):
            out.append((i, r, c))
    return out


def assign_grid_ids(dets: list) -> list:
    """Detections -> items [{id, bbox, score, row, col}] in row/column order (fresh ids)."""
    out = []
    for i, r, c in grid_order([d["bbox"] for d in dets]):
        out.append({"id": f"{row_label(r)}{c + 1}", "bbox": list(dets[i]["bbox"]), "score": dets[i]["score"],
                    "row": r, "col": c})
    return out


def match_to_reference(ref_items: list, dets: list, min_iou: float = MATCH_MIN_IOU):
    """Greedy IoU matching of detections to the reference pots, after removing a global shift
    (camera nudged / tray moved a little): the median offset between each detection and its
    nearest reference pot (pairs closer than one pot size).

    Returns (pairs {ref index: det index}, missing ref indices, extra det indices, (dx, dy))."""
    if not ref_items or not dets:
        return {}, list(range(len(ref_items))), list(range(len(dets))), (0.0, 0.0)
    rc = [_center(r["bbox"]) for r in ref_items]
    size = _median([max(_box(r["bbox"])[2] - _box(r["bbox"])[0], _box(r["bbox"])[3] - _box(r["bbox"])[1])
                    for r in ref_items]) or 1.0
    dxs, dys = [], []
    for d in dets:
        cx, cy = _center(d["bbox"])
        j = min(range(len(rc)), key=lambda k: (rc[k][0] - cx) ** 2 + (rc[k][1] - cy) ** 2)
        if math.hypot(rc[j][0] - cx, rc[j][1] - cy) < size:
            dxs.append(cx - rc[j][0])
            dys.append(cy - rc[j][1])
    dx, dy = (_median(dxs), _median(dys)) if dxs else (0.0, 0.0)

    def shifted(b):
        x1, y1, x2, y2 = _box(b)
        return x1 + dx, y1 + dy, x2 + dx, y2 + dy

    cand = []
    for i, r in enumerate(ref_items):
        rb = shifted(r["bbox"])
        for j, d in enumerate(dets):
            v = iou(rb, d["bbox"])
            if v >= min_iou:
                cand.append((v, d.get("score") or 0.0, i, j))
    cand.sort(key=lambda t: (-t[0], -t[1], t[2], t[3]))
    pairs, used_d = {}, set()
    for _v, _s, i, j in cand:
        if i in pairs or j in used_d:
            continue
        pairs[i] = j
        used_d.add(j)
    missing = [i for i in range(len(ref_items)) if i not in pairs]
    extra = [j for j in range(len(dets)) if j not in used_d]
    return pairs, missing, extra, (round(dx, 1), round(dy, 1))


def normalize_detections(raw, scale=(1.0, 1.0), size=None) -> list:
    """Detector output -> [{bbox: [x1, y1, x2, y2] (ints, full-res px), score}] scaled by ``scale``
    and clipped to ``size`` (w, h). Malformed / empty boxes are dropped."""
    out = []
    sx, sy = scale
    for d in list(raw or [])[:MAX_DETECTIONS]:
        try:
            x1, y1, x2, y2 = _box(d["bbox"])
            score = float(d.get("score", 1.0))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        x1, x2, y1, y2 = x1 * sx, x2 * sx, y1 * sy, y2 * sy
        if size is not None:
            w, h = size
            x1, x2 = max(0.0, min(w, x1)), max(0.0, min(w, x2))
            y1, y2 = max(0.0, min(h, y1)), max(0.0, min(h, y2))
        if not all(math.isfinite(v) for v in (x1, y1, x2, y2, score)) or x2 - x1 < 1 or y2 - y1 < 1:
            continue
        out.append({"bbox": [int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))],
                    "score": round(score, 4)})
    return out


def identify(dets: list, reference=None, size=None) -> dict:
    """Give detections ids. With a reference layout: matched pots keep their reference id (in
    reference order), unmatched reference pots are ``missing``, unmatched detections ``extra``.
    Without one: provisional row/column ids."""
    if not reference or not reference.get("items"):
        items = [{k: it[k] for k in ("id", "bbox", "score")} for it in assign_grid_ids(dets)]
        return {"items": items, "missing": [], "extra": [], "reference": False}
    ref_items = reference["items"]
    rsize = reference.get("image_size")
    if size and rsize and list(size) != list(rsize) and rsize[0] and rsize[1]:
        fx, fy = size[0] / float(rsize[0]), size[1] / float(rsize[1])
        ref_items = [dict(r, bbox=[r["bbox"][0] * fx, r["bbox"][1] * fy, r["bbox"][2] * fx, r["bbox"][3] * fy])
                     for r in ref_items]
    pairs, missing, extra, shift = match_to_reference(ref_items, dets)
    items = [{"id": ref_items[i]["id"], "bbox": dets[pairs[i]]["bbox"], "score": dets[pairs[i]]["score"]}
             for i in range(len(ref_items)) if i in pairs]
    return {"items": items, "missing": [ref_items[i]["id"] for i in missing],
            "extra": [dets[j] for j in extra], "reference": True, "shift_px": list(shift)}


def crop_window(bbox, img_size, margin: float = 0.0, ref_size=None) -> list:
    """Fixed square crop window [x1, y1, x2, y2] (ints, px of an img_size image) around a
    reference bbox (given in ref_size px; default img_size): side = larger bbox side x (1 + 2 x
    margin), centred on the bbox, shifted (not shrunk) to stay inside the frame; capped at the
    frame's shorter side."""
    W, H = int(img_size[0]), int(img_size[1])
    x1, y1, x2, y2 = _box(bbox)
    if ref_size and ref_size[0] and ref_size[1] and (ref_size[0], ref_size[1]) != (W, H):
        fx, fy = W / float(ref_size[0]), H / float(ref_size[1])
        x1, x2, y1, y2 = x1 * fx, x2 * fx, y1 * fy, y2 * fy
    side = max(x2 - x1, y2 - y1) * (1.0 + 2.0 * float(margin))
    side = int(round(min(max(side, 2.0), W, H)))
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    left = int(round(cx - side / 2.0))
    top = int(round(cy - side / 2.0))
    left = max(0, min(W - side, left))
    top = max(0, min(H - side, top))
    return [left, top, left + side, top + side]


def crop_windows(reference, img_size, margin: float = 0.0) -> dict:
    """{pot id: window} for every pot of the reference layout (present or not in this frame)."""
    if not reference or not reference.get("items"):
        return {}
    rs = reference.get("image_size")
    return {it["id"]: crop_window(it["bbox"], img_size, margin, rs) for it in reference["items"]
            if POT_ID_RE.match(str(it.get("id", "")))}


def crop_paths(medium_dir, stem: str) -> list:
    """Existing crop files of one photo: <medium_dir>/pots/<id>/<stem>.jpg."""
    out = []
    base = Path(medium_dir) / CROPS_DIR
    try:
        ids = [e.name for e in os.scandir(base) if e.is_dir() and POT_ID_RE.match(e.name)]
    except OSError:
        return out
    for pid in sorted(ids):
        p = base / pid / f"{stem}.jpg"
        if p.is_file():
            out.append(p)
    return out


def save_crops(photo: Path, reference: dict, margin: float = 0.0, size: int = 512, quality: int = 90,
               out_root=None) -> int:
    """Crop every reference pot's fixed window from the full-resolution photo and save
    <out_root>/pots/<id>/<stem>.jpg (atomic; out_root defaults to the photo's folder). The windows
    are computed for the size of THIS JPEG (reference boxes are scaled from the layout's
    image_size), so they always match the pixels they are cut from. Returns the number written."""
    from PIL import Image

    photo = Path(photo)
    n = 0
    with Image.open(photo) as im:
        windows = crop_windows(reference, im.size, margin)
        if not windows:
            return 0
        im = im.convert("RGB") if im.mode != "RGB" else im
        im.load()
        for pid, win in windows.items():
            out = Path(out_root or photo.parent) / CROPS_DIR / pid / (photo.stem + ".jpg")
            out.parent.mkdir(parents=True, exist_ok=True)
            tile = im.crop(tuple(win))
            if tile.size != (size, size):
                tile = tile.resize((size, size), Image.LANCZOS)
            tmp = out.with_name(out.name + ".part")
            tile.save(tmp, format="JPEG", quality=quality)
            os.replace(tmp, out)
            n += 1
    return n


# --------------------------------------------------------------------------- images


def downscale(image, max_side: int = DETECT_MAX_SIDE):
    """PIL image -> (RGB copy with long side <= max_side, (sx, sy) factors back to full res).
    Uses Image.reduce (integer box filter): fast, and allocation is only the small copy."""
    w, h = image.size
    k = max(1, int(math.ceil(max(w, h) / float(max_side))))
    small = image.reduce(k) if k > 1 else image.copy()
    if small.mode != "RGB":
        small = small.convert("RGB")
    return small, (w / float(small.width), h / float(small.height))


def open_downscaled(path, max_side: int = DETECT_MAX_SIDE):
    """Open a JPEG at reduced size (DCT scaling: cheap) -> (small RGB image, scale, full size)."""
    from PIL import Image

    with Image.open(path) as im:
        full = im.size
        k = max(1, int(max(full) // max_side))
        if k > 1:
            im.draft("RGB", (full[0] // k, full[1] // k))
        im = im.convert("RGB")
        im.load()
        small, _ = downscale(im, max_side)
    return small, (full[0] / float(small.width), full[1] / float(small.height)), full


def to_bgr(image):
    import numpy as np

    arr = np.asarray(image.convert("RGB") if image.mode != "RGB" else image)
    return np.ascontiguousarray(arr[:, :, ::-1])


def overlay_jpeg(path, items, extra=(), missing_items=(), max_side: int = 1280, quality: int = 80) -> bytes:
    """The photo (downscaled) with numbered boxes: green = pot with id, orange = extra
    detection, red dashed outline = missing reference pot (where it was)."""
    from PIL import ImageDraw

    small, (sx, sy), _full = open_downscaled(path, max_side)
    d = ImageDraw.Draw(small)
    lw = max(2, small.width // 400)

    def sb(b):
        return [b[0] / sx, b[1] / sy, b[2] / sx, b[3] / sy]

    for it in missing_items:
        d.rectangle(sb(it["bbox"]), outline=(230, 40, 40), width=lw)
        d.text((it["bbox"][0] / sx + 3, it["bbox"][1] / sy + 2), f"{it['id']}?", fill=(230, 40, 40))
    for it in extra:
        d.rectangle(sb(it["bbox"]), outline=(255, 150, 0), width=lw)
    for it in items:
        b = sb(it["bbox"])
        d.rectangle(b, outline=(60, 220, 90), width=lw)
        tx, ty = b[0] + 3, b[1] + 2
        d.rectangle([tx - 2, ty - 1, tx + 8 * len(str(it["id"])) + 2, ty + 12], fill=(0, 0, 0))
        d.text((tx, ty), str(it["id"]), fill=(255, 255, 255))
    buf = io.BytesIO()
    small.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


# --------------------------------------------------------------------------- backends


class Backend:
    """A loaded detector: ``backend(image_bgr) -> raw detections`` plus provenance."""

    def __init__(self, fn, name: str, model: str, model_version: str):
        self.fn, self.name, self.model, self.model_version = fn, name, model, model_version

    def __call__(self, image_bgr):
        return self.fn(image_bgr)


def wrap_detector(fn) -> Backend:
    if isinstance(fn, Backend):
        return fn
    call = fn.detect if hasattr(fn, "detect") and callable(fn.detect) else fn
    return Backend(call, "injected", str(getattr(fn, "model", None) or getattr(fn, "__name__", "injected")),
                   str(getattr(fn, "model_version", None) or "unknown"))


def _file_sha(path: Path, n: int = 12) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:n]


def _import_optional(name: str):
    """trellis_cam.<name>, then a top-level <name> module. Raises ImportError."""
    import importlib

    try:
        return importlib.import_module(f"{__package__}.{name}")
    except ImportError as e:
        if getattr(e, "name", None) not in (f"{__package__}.{name}", name):
            raise  # the module exists but one of ITS imports is missing: report that
    return importlib.import_module(name)


def load_onnx(model: Path, threads: int) -> Backend:
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        raise PotsUnavailable("onnxruntime is not installed (install.sh --pots)") from None
    if not model.is_file():
        raise PotsUnavailable(f"model file not found: {model}")
    try:
        mod = _import_optional("onnx_infer")
    except ImportError as e:
        raise PotsUnavailable(f"onnx_infer module not available: {e}") from None
    det = mod.PotDetector(str(model), input_size=ONNX_INPUT_SIZE, threads=threads)
    version = getattr(det, "model_version", None) or getattr(mod, "MODEL_VERSION", None) or f"sha256:{_file_sha(model)}"
    return Backend(det.detect, "onnx", model.name, str(version))


def load_classical(threads: int) -> Backend:
    try:
        import cv2
    except ImportError:
        raise PotsUnavailable("OpenCV (cv2) is not installed (apt: python3-opencv)") from None
    try:
        cv2.setNumThreads(int(threads))
    except Exception:  # pragma: no cover
        pass
    try:
        mod = _import_optional("pots_classical")
    except ImportError as e:
        raise PotsUnavailable(f"classical detector module not available: {e}") from None
    version = getattr(mod, "__version__", None) or getattr(mod, "VERSION", None) or "classical"
    return Backend(mod.detect_pots, "classical", "classical-opencv", str(version))


def load_backend(pcfg: dict, base_dir=None) -> Backend:
    """Load the configured backend (``auto`` tries onnx, then classical). Raises PotsUnavailable."""
    threads = int(pcfg.get("max_threads") or CONFIG_DEFAULTS["max_threads"])
    want = pcfg.get("backend") or "auto"
    model = resolve_model_path(pcfg.get("model_path"), base_dir)
    if want == "onnx":
        return load_onnx(model, threads)
    if want == "classical":
        return load_classical(threads)
    try:
        return load_onnx(model, threads)
    except PotsUnavailable as e_onnx:
        try:
            return load_classical(threads)
        except PotsUnavailable as e_cls:
            raise PotsUnavailable(f"no pot detector: onnx: {e_onnx}; classical: {e_cls}") from None


# --------------------------------------------------------------------------- service


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _lower_priority() -> None:
    try:
        from .capture import _lower_thread_priority  # lazy: capture imports this module

        _lower_thread_priority()
    except Exception:  # pragma: no cover
        pass


def _jpeg_size(record: dict, ddir):
    """(w, h) of the stored photo: the sidecar's "resolution" (read from the JPEG when it was
    saved), else the JPEG header; None if unknown."""
    res = record.get("resolution")
    if isinstance(res, (list, tuple)) and len(res) == 2 and all(isinstance(v, int) and v > 0 for v in res):
        return int(res[0]), int(res[1])
    try:
        from PIL import Image

        for rel in (record.get("path"), record.get("file")):
            if rel and (Path(ddir) / str(rel)).is_file():
                with Image.open(Path(ddir) / str(rel)) as im:
                    return im.size
    except Exception:
        pass
    return None


class PotService:
    """Per-camera pot identification. Owned by CaptureService (``service.pots``).

    ``get_cfg()`` returns the full validated config; ``state_dir`` holds the reference layout;
    ``log_event(event, details)`` appends to events.csv; ``roots()`` returns [(medium, data dir)]
    so a sidecar that moved (SD -> USB) is still found; ``csv_lock`` serializes CSV/sidecar writes
    with the capture service. ``detector``: an injected callable (tests)."""

    def __init__(self, get_cfg, state_dir, log_event=None, roots=None, csv_lock=None, detector=None):
        self._get_cfg = get_cfg
        self.state_dir = Path(state_dir)
        self._log_event = log_event or (lambda event, details=None: None)
        self._roots = roots or (lambda: [])
        self._csv_lock = csv_lock if csv_lock is not None else threading.RLock()
        self._lock = threading.Lock()  # state below
        self._infer_lock = threading.Lock()  # one inference at a time (worker vs. web "Detect pots")
        self._load_lock = threading.Lock()
        self._queue = queue.Queue(maxsize=1)
        self._stop = threading.Event()
        self._thread = None
        self._injected = wrap_detector(detector) if detector is not None else None
        self._backend = None
        self._backend_key = None
        self._load_error = None
        self._load_failed_at = None
        self._seen = 0  # kept captures offered (every_n_captures)
        self._processed = 0
        self._dropped = 0
        self._failed = 0
        self._last = None  # brief of the last processed capture
        self._prev = None  # (missing tuple, n_extra) of the previous processed capture
        self._errors_logged = set()
        self._candidate = None  # last "Detect pots" result (web), until accepted / replaced
        self._reference = self._load_reference()

    # -- config / backend -----------------------------------------------------
    def config(self) -> dict:
        try:
            return validate_config((self._get_cfg() or {}).get("pots"))
        except ValueError:
            return dict(CONFIG_DEFAULTS)

    def set_detector(self, detector) -> None:
        with self._load_lock:
            self._injected = wrap_detector(detector) if detector is not None else None
            self._backend, self._backend_key, self._load_error, self._load_failed_at = None, None, None, None

    def backend(self, pcfg=None):
        """The loaded backend, loading it on first use. None if unavailable (reason in status)."""
        pcfg = pcfg or self.config()
        if self._injected is not None:
            return self._injected
        key = (pcfg["backend"], pcfg["model_path"], pcfg["max_threads"])
        with self._load_lock:
            if self._backend is not None and self._backend_key == key:
                return self._backend
            if (self._backend_key == key and self._load_failed_at is not None
                    and time.monotonic() - self._load_failed_at < LOAD_RETRY_S):
                return None
            self._backend, self._backend_key = None, key
            try:
                self._backend = load_backend(pcfg, self.state_dir)
                self._load_error, self._load_failed_at = None, None
                log.info("pot detector loaded: %s (%s %s)", self._backend.name, self._backend.model,
                         self._backend.model_version)
            except Exception as e:  # PotsUnavailable, or a broken model / module
                self._load_error = str(e) if isinstance(e, PotsUnavailable) else f"loading the detector failed: {e}"
                self._load_failed_at = time.monotonic()
                log.warning("pot detection unavailable: %s", self._load_error)
            return self._backend

    # -- reference layout -----------------------------------------------------
    @property
    def layout_path(self) -> Path:
        return self.state_dir / LAYOUT_NAME

    def _load_reference(self):
        try:
            with open(self.layout_path, "r", encoding="utf-8") as f:
                ref = json.load(f)
            if isinstance(ref, dict) and isinstance(ref.get("items"), list):
                return ref
        except (OSError, ValueError):
            pass
        return None

    def reference(self):
        with self._lock:
            return copy.deepcopy(self._reference)

    def set_reference(self, items, image_size, source_file=None, model=None, model_version=None) -> dict:
        """Save detections as the reference layout (fresh row/column ids)."""
        dets = normalize_detections(items, size=image_size)
        if not dets:
            raise ValueError("no pots to save as the reference layout")
        ref = {"version": 1, "created_utc": _utc_iso(time.time()), "source_file": source_file,
               "image_size": list(image_size) if image_size else None, "model": model,
               "model_version": model_version, "items": assign_grid_ids(dets)}
        self.state_dir.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(self.layout_path, ref)
        with self._lock:
            replaced = self._reference is not None
            self._reference = ref
            self._prev = None
        self._log_event("pots_reference", {"action": "set", "n": len(ref["items"]), "file": source_file,
                                           "replaced": replaced, "model": model, "model_version": model_version})
        return copy.deepcopy(ref)

    def clear_reference(self) -> bool:
        with self._lock:
            had = self._reference is not None
            self._reference = None
            self._prev = None
        try:
            self.layout_path.unlink()
        except OSError:
            pass
        if had:
            self._log_event("pots_reference", {"action": "cleared"})
        return had

    # -- detection --------------------------------------------------------------
    def detect(self, small, scale, full_size, pcfg=None, lock_timeout=None) -> dict:
        """Run the detector on a downscaled RGB image; boxes are scaled by ``scale`` to full-res
        pixels of a ``full_size`` photo; ids from the reference layout. ``lock_timeout``: seconds to
        wait for another running detection (None = wait), then PotsBusy.
        Raises PotsUnavailable / PotsBusy / detector errors."""
        pcfg = pcfg or self.config()
        be = self.backend(pcfg)
        if be is None:
            raise PotsUnavailable(self._load_error or "no pot detector")
        img = to_bgr(small)
        if not self._infer_lock.acquire(timeout=-1 if lock_timeout is None else max(0.0, lock_timeout)):
            raise PotsBusy("pot detection is busy with the last photo; try again in a few seconds")
        try:
            t0 = time.monotonic()
            raw = be(img)
            ms = int(round((time.monotonic() - t0) * 1000))
        finally:
            self._infer_lock.release()
        dets = normalize_detections(raw, scale, full_size)
        res = identify(dets, self.reference(), full_size)
        res.update({"dets": dets, "model": be.model, "model_version": be.model_version, "backend": be.name,
                    "inference_ms": ms, "detect_size": [small.width, small.height],
                    "image_size": list(full_size)})
        return res

    @staticmethod
    def block(res: dict) -> dict:
        """The sidecar ``pots`` block of a detection result."""
        out = {"model": res["model"], "model_version": res["model_version"], "backend": res["backend"],
               "n": len(res["items"]), "items": res["items"], "missing": res["missing"], "extra": res["extra"],
               "reference": res["reference"], "inference_ms": res["inference_ms"],
               "detect_size": res["detect_size"]}
        if res.get("shift_px") is not None:
            out["shift_px"] = res["shift_px"]
        return out

    # -- async per-capture path ---------------------------------------------------
    def submit(self, image, record: dict, ddir) -> bool:
        """Queue a kept capture for detection. Never blocks, never raises. Returns True if queued."""
        try:
            pcfg = self.config()
            if not pcfg["enabled"] or image is None or not isinstance(record, dict):
                return False
            with self._lock:
                n = self._seen
                self._seen += 1
            if n % pcfg["every_n_captures"]:
                return False
            # The camera may hand over a smaller copy than the stored JPEG (e.g. a half-size preview):
            # boxes must be in pixels of the stored photo, so scale to the JPEG's own size.
            full = _jpeg_size(record, ddir) or tuple(image.size)
            small, _ = downscale(image)
            scale = (full[0] / float(small.width), full[1] / float(small.height))
            job = {"small": small, "scale": scale, "full_size": [int(full[0]), int(full[1])], "ddir": str(ddir),
                   "day": record.get("day"), "file": record.get("file"), "path": record.get("path"),
                   "timestamp_utc": record.get("timestamp_utc")}
            while True:
                try:
                    self._queue.put_nowait(job)
                    break
                except queue.Full:
                    try:
                        old = self._queue.get_nowait()
                        self._queue.task_done()  # dropped, never processed
                        with self._lock:
                            self._dropped += 1
                        log.info("pot detection still busy: skipping %s", (old or {}).get("file"))
                    except queue.Empty:
                        pass
            self._ensure_worker()
            return True
        except Exception:
            log.exception("queueing pot detection failed")
            return False

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._worker, name="pots-worker", daemon=True)
            self._thread.start()

    def _worker(self) -> None:
        _lower_priority()
        while not self._stop.is_set():
            try:
                job = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            if job is None:
                break
            try:
                self._process(job)
            except Exception:
                log.exception("pot detection failed for %s", job.get("file"))
            finally:
                self._queue.task_done()

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """Wait until the queue is drained (tests / shutdown). True if idle."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self._queue.unfinished_tasks == 0:
                return True
            time.sleep(0.01)
        return False

    def _process(self, job: dict) -> None:
        pcfg = self.config()
        try:
            res = self.detect(job["small"], job["scale"], job["full_size"], pcfg)
        except Exception as e:
            reason = str(e) if isinstance(e, PotsUnavailable) else f"{type(e).__name__}: {e}"
            with self._lock:
                self._failed += 1
                self._last = {"file": job.get("file"), "timestamp_utc": job.get("timestamp_utc"), "error": reason}
                first = reason not in self._errors_logged
                self._errors_logged.add(reason)
            if first:
                self._log_event("pots_error", {"error": reason, "file": job.get("file")})
            err_block = {"error": reason}
            crops = self._save_crops(job, pcfg)
            if crops is not None:
                err_block["crops"] = crops
            self._update_sidecar(job, err_block)
            return
        block = self.block(res)
        crops = self._save_crops(job, pcfg)
        if crops is not None:
            block["crops"] = crops
        self._update_sidecar(job, block)
        self._append_csv(job, res)
        self._log_changes(job, res)
        with self._lock:
            self._processed += 1
            self._last = {"file": job.get("file"), "timestamp_utc": job.get("timestamp_utc"), "n": block["n"],
                          "missing": block["missing"], "extra": len(block["extra"]), "reference": block["reference"],
                          "inference_ms": block["inference_ms"]}

    def _save_crops(self, job: dict, pcfg: dict):
        """Fixed-window crops of every reference pot from the full-res photo (worker thread).
        None if crops are off / there is no reference layout; never raises."""
        cc = pcfg.get("crops") or {}
        ref = self.reference()
        if not cc.get("enabled") or not ref:
            return None
        try:
            photo = self._find(job, ".jpg")
            if photo is None:
                return 0
            return save_crops(photo, ref, cc["margin"], cc["size"], cc["quality"], out_root=job["ddir"])
        except Exception:
            log.exception("saving pot crops of %s failed", job.get("file"))
            return 0

    def _sidecar_path(self, job: dict):
        return self._find(job, ".json")

    def _find(self, job: dict, suffix: str):
        """The photo's file with ``suffix`` (.jpg / .json): flat in the medium dir first, then a
        legacy YYYY-MM-DD/ day folder; on the capture's medium first, then every other one (the
        photo may have been moved SD -> USB meanwhile)."""
        name = Path(str(job.get("file") or "")).name
        if not name:
            return None
        fname = Path(name).stem + suffix
        rels = [Path(fname)]
        rel_path = Path(str(job.get("path") or ""))
        if len(rel_path.parts) == 2:
            rels.append(rel_path.parent / fname)
        if job.get("day"):
            rels.append(Path(str(job["day"])) / fname)
        dirs = [Path(job["ddir"])] + [Path(r) for _m, r in (self._roots() or [])]
        for d in dirs:
            for rel in rels:
                p = d / rel
                if p.is_file():
                    return p
        return None

    def _update_sidecar(self, job: dict, block: dict) -> None:
        try:
            with self._csv_lock:
                path = self._sidecar_path(job)
                if path is None:
                    log.warning("sidecar of %s not found; pot result not stored there", job.get("file"))
                    return
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                data["pots"] = block
                _write_json_atomic(path, data)
        except Exception:
            log.exception("writing pots to the sidecar of %s failed", job.get("file"))

    def _append_csv(self, job: dict, res: dict) -> None:
        base = {"timestamp_utc": job.get("timestamp_utc") or "", "file": job.get("path") or job.get("file") or "",
                "model": res["model"], "model_version": res["model_version"]}
        rows = []
        for it in res["items"]:
            rows.append(dict(base, pot_id=it["id"], status="ok", score=it["score"],
                             **dict(zip(("x1", "y1", "x2", "y2"), it["bbox"]))))
        for pid in res["missing"]:
            rows.append(dict(base, pot_id=pid, status="missing"))
        for it in res["extra"]:
            rows.append(dict(base, pot_id="", status="extra", score=it["score"],
                             **dict(zip(("x1", "y1", "x2", "y2"), it["bbox"]))))
        if not rows:
            rows.append(dict(base, pot_id="", status="none"))
        path = Path(job["ddir"]) / CSV_NAME
        try:
            with self._csv_lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                write_header = not path.exists() or path.stat().st_size == 0
                with open(path, "a", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
                    if write_header:
                        w.writeheader()
                    w.writerows(rows)
                    f.flush()
                    os.fsync(f.fileno())
        except Exception:
            log.exception("writing %s failed", path)

    def _log_changes(self, job: dict, res: dict) -> None:
        if not res["reference"]:
            return
        missing, n_extra = tuple(res["missing"]), len(res["extra"])
        with self._lock:
            prev = self._prev
            self._prev = (missing, n_extra)
        pm, pe = prev if prev is not None else ((), 0)
        f = job.get("path") or job.get("file")
        if missing != pm and missing:
            self._log_event("pots_missing", {"missing": list(missing), "newly_missing": [m for m in missing if m not in pm],
                                             "returned": [m for m in pm if m not in missing], "file": f})
        if n_extra != pe and n_extra:
            self._log_event("pots_extra", {"n": n_extra, "previous": pe, "file": f,
                                           "bboxes": [e["bbox"] for e in res["extra"]][:20]})
        if (pm or pe) and not missing and not n_extra:
            self._log_event("pots_restored", {"returned": list(pm), "file": f})

    # -- web "Detect pots" ------------------------------------------------------------
    def detect_file(self, path, source_file=None, lock_timeout=None) -> dict:
        """Synchronous detection on a stored photo (setup "Detect pots"). Keeps the result as the
        candidate reference layout: ids are FRESH row/column ids (what accept_candidate saves);
        ``compare`` reports missing / extra against the current reference, if there is one."""
        small, scale, full = open_downscaled(path)
        res = self.detect(small, scale, full, lock_timeout=lock_timeout)
        items = assign_grid_ids(res["dets"])
        token = secrets.token_hex(8)
        cand = {"token": token, "file": source_file, "path": str(path), "image_size": list(full),
                "items": [{k: it[k] for k in ("id", "bbox", "score")} for it in items],
                "model": res["model"], "model_version": res["model_version"], "backend": res["backend"],
                "inference_ms": res["inference_ms"], "n": len(items)}
        if res["reference"]:
            cand["compare"] = {"missing": res["missing"], "extra": len(res["extra"]), "matched": len(res["items"])}
        with self._lock:
            self._candidate = cand
        return copy.deepcopy(cand)

    def candidate(self):
        with self._lock:
            return copy.deepcopy(self._candidate)

    def accept_candidate(self, token=None) -> dict:
        with self._lock:
            cand = copy.deepcopy(self._candidate)
        if cand is None:
            raise ValueError("run Detect pots first")
        if token is not None and token != cand["token"]:
            raise ValueError("the detection changed since it was shown; run Detect pots again")
        return self.set_reference(cand["items"], cand["image_size"], cand.get("file"), cand.get("model"),
                                  cand.get("model_version"))

    # -- status / lifecycle ---------------------------------------------------------
    def status(self) -> dict:
        pcfg = self.config()
        with self._lock:
            ref = self._reference
            st = {"enabled": pcfg["enabled"], "backend": pcfg["backend"], "every_n_captures": pcfg["every_n_captures"],
                  "max_threads": pcfg["max_threads"],
                  "reference": ({"n": len(ref["items"]), "created_utc": ref.get("created_utc"),
                                 "source_file": ref.get("source_file"), "ids": [i["id"] for i in ref["items"]]}
                                if ref else None),
                  "last": copy.deepcopy(self._last), "processed": self._processed, "dropped": self._dropped,
                  "failed": self._failed, "queued": self._queue.qsize()}
        be = self._injected or self._backend
        st["loaded"] = ({"backend": be.name, "model": be.model, "model_version": be.model_version} if be else None)
        st["error"] = None if be else self._load_error
        return st

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass
            t.join(timeout=timeout)
        self._thread = None


# --------------------------------------------------------------------------- web API


def make_blueprint(service):
    """/api/pots (status), POST /api/pots/detect (last capture), GET /api/pots/overlay.jpg,
    POST /api/pots/reference ({token} = accept the shown detection; {clear: true} = remove),
    /pots/pots.js (the small UI used by the setup wizard)."""
    from flask import Blueprint, Response, jsonify, request, send_from_directory

    bp = Blueprint("pots", __name__)
    static_dir = Path(__file__).resolve().parent / "static"

    def pots():
        return getattr(service, "pots", None)

    def reply(payload, status=200):
        resp = jsonify(payload)
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def err(msg, status=400):
        return reply({"ok": False, "error": str(msg)}, status)

    def last_photo():
        """(Path of the last capture's JPEG, its path relative to the medium dir) or (None, reason).
        Flat layout (<dir>/<stem>.jpg) and legacy day folders (<dir>/YYYY-MM-DD/<stem>.jpg)."""
        try:
            last = (service.status() or {}).get("last_capture")
        except Exception as e:  # pragma: no cover
            return None, f"status failed: {e}"
        if not isinstance(last, dict) or not last.get("file"):
            return None, "no photo yet: take a test photo first"
        name = Path(str(last["file"])).name
        rels = []
        if last.get("path") and ".." not in str(last["path"]):
            rels.append(Path(str(last["path"])))
        rels.append(Path(name))
        if last.get("day"):
            rels.append(Path(str(last["day"])) / name)
        for _m, root in (service.storage_roots() if hasattr(service, "storage_roots") else []):
            for rel in rels:
                p = Path(root) / rel
                if p.is_file():
                    return p, rel.as_posix()
        return None, "the last photo was not found on any storage medium"

    @bp.get("/api/pots")
    def pots_status():
        ps = pots()
        if ps is None:
            return err("pot detection is not available in this build", 404)
        return reply(dict(ps.status(), ok=True, candidate=ps.candidate()))

    @bp.post("/api/pots/detect")
    def pots_detect():
        ps = pots()
        if ps is None:
            return err("pot detection is not available in this build", 404)
        path, rel = last_photo()
        if path is None:
            return err(rel, 409)
        try:
            cand = ps.detect_file(path, rel, lock_timeout=DETECT_BUSY_TIMEOUT_S)
        except PotsBusy as e:
            return err(e, 409)
        except PotsUnavailable as e:
            return err(e, 503)
        except Exception as e:
            log.exception("Detect pots failed")
            return err(f"pot detection failed: {e}", 500)
        cand.pop("path", None)
        cand["overlay_url"] = f"/api/pots/overlay.jpg?t={cand['token']}"
        cand["has_reference"] = ps.reference() is not None
        return reply(dict(cand, ok=True))

    @bp.get("/api/pots/overlay.jpg")
    def pots_overlay():
        ps = pots()
        cand = ps.candidate() if ps is not None else None
        if not cand or not Path(cand["path"]).is_file():
            return err("no detection to show: run Detect pots", 404)
        try:
            data = overlay_jpeg(cand["path"], cand["items"])
        except Exception as e:
            log.exception("pot overlay failed")
            return err(f"overlay failed: {e}", 500)
        resp = Response(data, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @bp.post("/api/pots/reference")
    def pots_reference():
        ps = pots()
        if ps is None:
            return err("pot detection is not available in this build", 404)
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        if body.get("clear"):
            return reply({"ok": True, "cleared": ps.clear_reference()})
        try:
            ref = ps.accept_candidate(body.get("token"))
        except ValueError as e:
            return err(e, 409)
        except OSError as e:
            return err(f"saving the layout failed: {e}", 500)
        return reply({"ok": True, "reference": {"n": len(ref["items"]), "ids": [i["id"] for i in ref["items"]],
                                                "created_utc": ref["created_utc"], "source_file": ref["source_file"]}})

    @bp.get("/pots/pots.js")
    def pots_js():
        resp = send_from_directory(static_dir, "pots.js", mimetype="application/javascript", max_age=0)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    return bp
