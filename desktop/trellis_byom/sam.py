"""Prompted models: SAM (Segment Anything) and the models with its interface (MobileSAM, SAM-HQ...).

A SAM model folder holds two ONNX files in place of model.onnx::

    encoder.onnx    the picture -> its embedding (run once per picture, the slow part)
    decoder.onnx    the embedding + points or a box -> masks (fast: run on every click)
    model.json      "reader": "sam", "task": "prompted-segmentation" (docs/BRING_YOUR_OWN_MODEL.md, "SAM")

The API::

    model, rep = open_folder(folder)                  # (SamModel or None, runtime.Report)
    emb = embed(model, bgr)                           # or embed_file(model, path): cached per file + date
    out = segment(model, emb, points=[(x, y, 1)], box=None)
    out["polygon"], out["area_px"], out["score"], out["mask"]   # in the picture's own pixels

The encoder is given the picture as the official segment-anything code prepares it: RGB, longest
side scaled to ``input.size`` (1024), normalised with ``mean``/``std``, padded at the right and the
bottom to a square. Points and boxes are scaled the same way. The decoder is fed by the names of
its inputs (the official export's ``image_embeddings``, ``point_coords``, ``point_labels``,
``mask_input``, ``has_mask_input``, ``orig_im_size``); any other decoder input named like an
encoder output (SAM-HQ's ``interm_embeddings``) is passed through. Nothing but the two ONNX files is
ever run, each checked as model.onnx is (onnxfile.problems) before onnxruntime sees it.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from . import onnxfile, readers, runtime, schema

ENCODER_FILE = "encoder.onnx"
DECODER_FILE = "decoder.onnx"
READER = "sam"
TASK = "prompted-segmentation"
SAM2_NAMES = ("sam2", "sam-2", "sam2.1", "sam-2.1", "sam2-hiera")
SAM_MEAN_255 = [123.675, 116.28, 103.53]          # segment-anything's pixel_mean / pixel_std (0-255)
SAM_STD_255 = [58.395, 57.12, 57.375]
IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]
MAX_POINTS = 32
MAX_CACHED = 4
KNOWN = {"schema", "id", "name", "version", "task", "reader", "format", "input", "classes", "thresholds", "run_on",
         "point_space", "description", "authors", "trained_on", "licence", "license", "link", "colours"}
INPUT_KNOWN = {"name", "size", "channels", "scale", "mean", "std", "layout", "resize"}
ALIASES = {
    "embeddings": ("image_embeddings", "image_embedding", "embeddings", "image_embeds"),
    "coords": ("point_coords", "batched_point_coords", "points", "input_points"),
    "labels": ("point_labels", "batched_point_labels", "labels", "input_labels"),
    "mask_input": ("mask_input", "mask_inputs", "input_mask"),
    "has_mask": ("has_mask_input", "has_mask"),
    "orig_size": ("orig_im_size", "orig_size", "original_size", "image_size"),
    "masks": ("masks", "output_masks", "pred_masks"),
    "scores": ("iou_predictions", "iou_preds", "iou_scores", "scores", "iou_prediction"),
    "low_res": ("low_res_masks", "low_res_logits"),
}
NP_TYPES = {"float32": np.float32, "float16": np.float16, "float64": np.float64, "int64": np.int64,
            "int32": np.int32, "uint8": np.uint8, "bool": np.bool_}


def is_sam_folder(folder: Path) -> bool:
    """A folder with encoder.onnx or decoder.onnx (and no model.onnx), or whose model.json says SAM."""
    folder = Path(folder)
    if (folder / runtime.MODEL_FILE).exists():
        return False
    if (folder / ENCODER_FILE).exists() or (folder / DECODER_FILE).exists():
        return True
    mj = folder / runtime.META_FILE
    try:
        if mj.is_file() and mj.stat().st_size <= runtime.MAX_JSON_BYTES:
            raw, _ = schema.load_json(mj.read_text(encoding="utf-8", errors="replace"))
            r = str((raw or {}).get("reader") or "").lower()
            return r == READER or r in SAM2_NAMES
    except OSError:
        pass
    return False


# -- model.json --------------------------------------------------------------------------------

def _find(names: Sequence[str], role: str) -> Optional[str]:
    low = {n.lower(): n for n in names}
    for a in ALIASES[role]:
        if a in low:
            return low[a]
    return None


def _looks_like_sam2(enc: Optional[onnxfile.OnnxInfo], dec: Optional[onnxfile.OnnxInfo]) -> bool:
    names = [t.name.lower() for i in (enc, dec) if i for t in (i.inputs + i.outputs)]
    return any("high_res_feat" in n for n in names) or (dec is not None and any(t.name == "image_embed" for t in dec.inputs))


def roles_of(enc: onnxfile.OnnxInfo, dec: onnxfile.OnnxInfo) -> Tuple[dict, List[str]]:
    """Which decoder input and output is which ({role: name}), and why the pair cannot be used."""
    P: List[str] = []
    enc_out = [t.name for t in enc.outputs]
    dec_in = [t.name for t in dec.inputs]
    dec_out = [t.name for t in dec.outputs]
    r: dict = {"passthrough": [n for n in dec_in if n in enc_out]}
    emb_out = _find(enc_out, "embeddings") or next((t.name for t in enc.outputs if len(t.shape) == 4), None)
    emb_in = _find(dec_in, "embeddings") or (emb_out if emb_out in dec_in else None)
    if emb_out is None:
        P.append("encoder.onnx gives no image embedding (an output such as image_embeddings [1, 256, 64, 64]).")
    if emb_in is None:
        P.append("decoder.onnx takes no image embedding (an input such as image_embeddings).")
    r["emb_out"], r["emb_in"] = emb_out, emb_in
    if emb_in in r["passthrough"]:
        r["passthrough"].remove(emb_in)
    for role, what in (("coords", "the points (point_coords)"), ("labels", "the kind of each point (point_labels)")):
        r[role] = _find(dec_in, role)
        if r[role] is None:
            P.append(f"decoder.onnx takes no input for {what}; the app knows the official segment-anything "
                     "export's inputs (image_embeddings, point_coords, point_labels, mask_input, has_mask_input, orig_im_size).")
    for role in ("mask_input", "has_mask", "orig_size"):
        r[role] = _find(dec_in, role)
    known = {r[k] for k in ("emb_in", "coords", "labels", "mask_input", "has_mask", "orig_size")} | set(r["passthrough"])
    for n in dec_in:
        if n not in known:
            P.append(f"decoder.onnx has an input the app does not know how to fill, '{n}'.")
    r["masks"] = _find(dec_out, "masks") or _find(dec_out, "low_res") or next(
        (t.name for t in dec.outputs if len(t.shape) == 4), None)
    if r["masks"] is None:
        P.append("decoder.onnx gives no masks (an output such as masks [1, N, H, W]).")
    r["scores"] = _find(dec_out, "scores")
    r["low_res"] = _find(dec_out, "low_res")
    return r, P


def validate(raw: dict, enc: Optional[onnxfile.OnnxInfo], dec: Optional[onnxfile.OnnxInfo]) -> Tuple[dict, List[str], List[str], List[str]]:
    """(meta, problems, warnings, guessed) for a SAM folder's model.json and its two ONNX files."""
    P: List[str] = []
    W: List[str] = []
    G: List[str] = []
    m: Dict = {"schema": schema.SCHEMA, "format": "onnx"}
    if raw.get("schema") is None:
        P.append('model.json needs "schema": 1 (the version of this format).')
    elif raw.get("schema") != schema.SCHEMA:
        P.append(f'model.json says "schema": {json.dumps(raw.get("schema"))}; this app reads schema {schema.SCHEMA}. '
                 "A newer app may be needed.")
    for k in sorted(set(raw) - KNOWN):
        W.append(f"model.json has a field the app does not know, '{k}'; it is left out.")
    mid = raw.get("id")
    if not isinstance(mid, str) or not schema.ID_RE.match(mid):
        P.append('"id" must be a short name in lower case letters, digits, "-", "_" or "." '
                 '(for example "mobile-sam"), starting with a letter or digit.')
    m["id"] = mid if isinstance(mid, str) else ""
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        P.append('"name" is missing: give the model a name people will recognise, e.g. "MobileSAM".')
    m["name"] = name.strip()[:80] if isinstance(name, str) else ""
    ver = raw.get("version")
    if isinstance(ver, (int, float)) and not isinstance(ver, bool):
        ver = str(ver)
    if not isinstance(ver, str) or not schema.VERSION_RE.match(ver):
        P.append('"version" must be a version like "1.0" or "2024-06" (letters, digits, ".", "-", "_").')
    m["version"] = ver if isinstance(ver, str) else ""
    if raw.get("format", "onnx") != "onnx":
        P.append(f'"format" is {json.dumps(raw.get("format"))}; the app reads ONNX models only ("format": "onnx").')

    reader = str(raw.get("reader") or "").lower()
    if reader in SAM2_NAMES or _looks_like_sam2(enc, dec):
        P.append("This is a SAM 2 model. SAM 2 has another interface (memory of earlier frames, high-resolution "
                 "features) and the app does not support it yet: export SAM, MobileSAM or SAM-HQ instead.")
    elif not reader:
        G.append('reader "sam": the folder has encoder.onnx and decoder.onnx.')
    elif reader != READER:
        P.append(f'"reader" is {json.dumps(raw.get("reader"))}, but a folder with encoder.onnx and decoder.onnx is a '
                 'SAM model: "reader": "sam".')
    m["reader"] = READER
    task = raw.get("task", TASK)
    if task != TASK:
        P.append(f'"task" is {json.dumps(task)}; a SAM model does "{TASK}".')
    m["task"] = TASK

    inp = raw.get("input") or {}
    if not isinstance(inp, dict):
        P.append('"input" must be an object, e.g. {"size": 1024}.')
        inp = {}
    for k in sorted(set(inp) - INPUT_KNOWN):
        W.append(f"\"input\" has a field the app does not know, '{k}'; it is left out.")
    tin = None
    if enc is not None and enc.inputs:
        want = inp.get("name") or enc.inputs[0].name
        tin = next((t for t in enc.inputs if t.name == want), None)
        if tin is None:
            P.append(f'"input.name" is "{want}" but the encoder\'s input is called "{enc.inputs[0].name}".')
        if len(enc.inputs) > 1:
            P.append("encoder.onnx has more than one input (" + ", ".join(t.name for t in enc.inputs) +
                     "); the app gives the encoder one picture only.")
    I: Dict = {"name": tin.name if tin else inp.get("name")}
    shape = list(tin.shape) if tin else []
    graph_layout = ("HWC" if len(shape) == 3 and shape[-1] == 3 else
                    "NHWC" if len(shape) == 4 and shape[-1] == 3 and shape[1] != 3 else "NCHW")
    I["layout"] = inp.get("layout") or graph_layout
    if I["layout"] not in ("NCHW", "NHWC", "HWC"):
        P.append('"input.layout" must be "NCHW" (as PyTorch exports), "NHWC" or "HWC" (no batch).')
    if tin and I["layout"] != graph_layout:
        P.append(f'"input.layout" is "{I["layout"]}" but the encoder takes {shape} ({graph_layout}).')
    hw = (shape[1:3] if I["layout"] == "NHWC" else shape[0:2] if I["layout"] == "HWC" else shape[2:4]) if len(shape) >= 3 else []
    graph_size = hw[0] if len(hw) == 2 and isinstance(hw[0], int) and hw[0] == hw[1] and hw[0] > 0 else None
    size = inp.get("size")
    if isinstance(size, list) and len(size) == 2 and size[0] == size[1]:
        size = size[0]
    if size is None:
        size = graph_size or 1024
        G.append(f"input size {size} (longest side) " + ("from encoder.onnx." if graph_size else "as SAM's."))
    if not (isinstance(size, int) and not isinstance(size, bool) and 64 <= size <= 4096):
        P.append('"input.size" must be the longest side the encoder is given, in pixels (SAM: 1024).')
        size = 1024
    if graph_size and size != graph_size:
        P.append(f'"input.size" is {size} but the encoder takes {graph_size}×{graph_size}.')
    I["size"] = [size, size]              # [width, height], as for the other models: the square it is padded to
    if inp.get("resize", "pad") not in ("pad", "longest-side"):
        P.append('"input.resize" of a SAM model is "pad" (the longest side scaled to the size, padded at the right and bottom).')
    I["resize"] = "pad"
    I["channels"] = inp.get("channels", "RGB")
    if I["channels"] not in ("RGB", "BGR"):
        P.append('"input.channels" must be "RGB" or "BGR".')
    elem = tin.elem if tin else "float32"
    I["scale"] = inp.get("scale", "0-255")
    if I["scale"] not in ("0-1", "0-255"):
        P.append('"input.scale" must be "0-1" (pixel values divided by 255) or "0-255".')
    for k, d255, d1 in (("mean", SAM_MEAN_255, IMAGENET_MEAN), ("std", SAM_STD_255, IMAGENET_STD)):
        if k in inp:
            v = inp[k]
        else:
            v = None if elem == "uint8" else (d1 if I["scale"] == "0-1" else d255)
        if v is not None and not (isinstance(v, list) and len(v) == 3 and all(
                isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in v)):
            P.append(f'"input.{k}" must be three numbers (one per channel, in the units of "scale"), or null.')
            v = None
        if k == "std" and v and any(x == 0 for x in v):
            P.append('"input.std" must not contain 0.')
            v = None
        I[k] = v
    I["elem"] = elem
    m["input"] = I

    ps = raw.get("point_space", "input")
    if ps not in ("input", "picture"):
        P.append('"point_space" must be "input" (points in the pixels of the resized picture, as SAM) or "picture".')
        ps = "input"
    m["point_space"] = ps
    th_in = raw.get("thresholds") or {}
    th = {"mask": 0.0, "min_area_px": 0}
    if not isinstance(th_in, dict):
        P.append('"thresholds" must be an object, e.g. {"mask": 0.0}.')
        th_in = {}
    for k in sorted(set(th_in) - {"mask", "min_area_px"}):
        W.append(f"\"thresholds\" has a field the app does not know, '{k}'; it is left out.")
    if "mask" in th_in:
        v = th_in["mask"]
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and -50 <= v <= 50):
            P.append('"thresholds.mask" must be a number: the mask value above which a pixel is inside (SAM: 0.0, its masks are logits).')
        else:
            th["mask"] = float(v)
    if "min_area_px" in th_in:
        v = th_in["min_area_px"]
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0):
            P.append('"thresholds.min_area_px" must be a number of pixels, 0 or more.')
        else:
            th["min_area_px"] = v
    m["thresholds"] = th
    classes = raw.get("classes", ["object"])
    if not (isinstance(classes, list) and len(classes) == 1 and isinstance(classes[0], str) and classes[0].strip()):
        P.append('"classes" of a SAM model is one name for what it outlines, e.g. ["leaf"] (or leave it out: "object").')
        classes = ["object"]
    m["classes"] = [classes[0].strip()[:60]]
    run_on = raw.get("run_on", "crops")
    if run_on not in schema.RUN_ON:
        P.append('"run_on" must be "photos" (whole photos) or "crops" (crops or single plants).')
        run_on = "crops"
    m["run_on"] = run_on
    cols = raw.get("colours")
    m["colours"] = cols if isinstance(cols, list) and all(isinstance(c, str) and re.match(r"^#[0-9a-fA-F]{6}$", c) for c in cols) else None
    for k in ("description", "trained_on", "link"):
        v = raw.get(k)
        m[k] = v.strip()[:2000] if isinstance(v, str) else ""
    if m["link"] and not re.match(r"^https?://", m["link"]):
        W.append('"link" should be a web address starting with https://.')
        m["link"] = ""
    authors = raw.get("authors")
    authors = [authors] if isinstance(authors, str) else authors
    m["authors"] = [a.strip()[:120] for a in authors if isinstance(a, str) and a.strip()] if isinstance(authors, list) else []
    lic = raw.get("licence", raw.get("license"))
    m["licence"] = lic.strip()[:200] if isinstance(lic, str) else ""
    if not m["licence"]:
        W.append('model.json does not say under which licence the model may be used ("licence"). '
                 "Ask its makers before you publish results made with it (SAM and MobileSAM are Apache-2.0).")
    if not m["authors"]:
        W.append('model.json does not say who made the model ("authors").')
    m["outputs"] = []
    if enc is not None and dec is not None and not any("SAM 2" in p for p in P):
        roles, rp = roles_of(enc, dec)
        P += rp
        m["roles"] = roles
        if roles.get("passthrough"):
            G.append("passed from the encoder to the decoder as they are: " + ", ".join(roles["passthrough"]) + ".")
    return m, P, W, G


# -- the folder --------------------------------------------------------------------------------

class SamModel:
    """A checked SAM folder. ``run(bgr)`` outlines what lies under a click in the middle of the
    picture (the check of the "My models" page); ``embed`` and ``segment`` are the real use."""

    kind = "sam"

    def __init__(self, folder: Path, meta: dict, enc: onnxfile.OnnxInfo, dec: onnxfile.OnnxInfo, sha: str = ""):
        self.folder = Path(folder)
        self.meta = meta
        self.info = enc
        self.dec_info = dec
        self.sha256 = sha
        self.encoder_path = self.folder / ENCODER_FILE
        self.decoder_path = self.folder / DECODER_FILE
        self.path = self.encoder_path

    @property
    def key(self) -> str:
        return f"{self.meta['id']}@{self.meta['version']}"

    def files_to_copy(self) -> List[Path]:
        picks = [self.encoder_path, self.decoder_path, self.folder / runtime.META_FILE]
        s = runtime.find_sample(self.folder)
        if s:
            picks.append(s)
        from .registry import EXTRA_FILES
        picks += [self.folder / n for n in EXTRA_FILES if (self.folder / n).is_file() and not (self.folder / n).is_symlink()]
        picks += onnxfile.external_files(self.info, self.folder) + onnxfile.external_files(self.dec_info, self.folder)
        return list(dict.fromkeys(picks))

    def load_sessions(self, rep: runtime.Report) -> bool:
        for p in (self.encoder_path, self.decoder_path):
            try:
                runtime.session_for(p)
            except Exception as e:  # noqa: BLE001 - onnxruntime's own words, as a sentence
                rep.problems.append(f"onnxruntime could not load {p.name}: " + str(e).strip().splitlines()[0][:400])
                rep.ok = False
                return False
        return True

    def run(self, bgr: np.ndarray) -> readers.Result:
        t0 = time.perf_counter()
        bgr = _bgr(bgr)
        h, w = bgr.shape[:2]
        emb = embed(self, bgr)
        out = segment(self, emb, points=[(w / 2, h / 2, 1)])
        name = self.meta["classes"][0]
        res = readers.Result(kind="instances", width=w, height=h, classes=[name])
        if out["polygon"] and out["area_px"] >= self.meta["thresholds"].get("min_area_px", 0):
            res.instances.append(readers.Instance(0, name, out["score"], out["box"], out["polygon"], out["area_px"]))
        readers.finish_instances(res, [name], 0)
        res.notes.append("A SAM model outlines what it is pointed at: this is what a click in the middle of the picture gives.")
        res.ms = (time.perf_counter() - t0) * 1000
        return res

    def describe(self) -> dict:
        m = self.meta
        return {"key": self.key, "id": m["id"], "version": m["version"], "name": m["name"], "task": m["task"],
                "reader": m["reader"], "classes": m["classes"], "run_on": m["run_on"], "licence": m["licence"],
                "authors": m["authors"], "link": m["link"], "trained_on": m["trained_on"],
                "description": m["description"], "sha256": self.sha256}


def fingerprint(folder: Path) -> str:
    """sha256 of the two files' own sha256 (encoder, then decoder): one fingerprint for the model."""
    return hashlib.sha256((runtime.sha256(folder / ENCODER_FILE) + runtime.sha256(folder / DECODER_FILE)).encode()).hexdigest()


def open_folder(folder: Path, hash_file: bool = True, max_bytes: Optional[int] = None) -> Tuple[Optional[SamModel], runtime.Report]:
    """Check a SAM folder: the files, model.json and both ONNX files. Nothing is run yet."""
    folder = Path(folder)
    rep = runtime.Report()
    if not folder.is_dir():
        rep.problems.append("The folder was not found.")
        return None, rep
    enc_p, dec_p, mj = folder / ENCODER_FILE, folder / DECODER_FILE, folder / runtime.META_FILE
    for p, what in ((enc_p, "encoder.onnx (the SAM image encoder)"), (dec_p, "decoder.onnx (the SAM mask decoder)"),
                    (mj, "model.json (what the model is)")):
        if p.is_symlink():
            rep.problems.append(f"{p.name} is a link to another file; put the file itself in the folder.")
        elif not p.is_file():
            rep.problems.append(f"The folder has no {what}.")
    for p in sorted(folder.iterdir()):
        if p.is_file() and not p.is_symlink() and not p.name.startswith("."):
            rep.files.append({"name": p.name, "size": p.stat().st_size})
    cap = max_bytes or onnxfile.env_max_bytes()
    infos: Dict[str, Optional[onnxfile.OnnxInfo]] = {}
    total = 0
    for p in (enc_p, dec_p):
        info = None
        if p.is_file() and not p.is_symlink():
            try:
                info = onnxfile.read(p)
            except (onnxfile.OnnxFormatError, OSError, ValueError) as e:
                rep.problems.append(f"{p.name} is not an ONNX model the app can read ({e}).")
            if info is not None:
                found = onnxfile.problems(info, folder, cap)
                rep.problems += [f"{p.name}: {s}" for s in found]
                total += onnxfile.total_size(info, folder) if not found else info.size
        infos[p.name] = info
    enc, dec = infos.get(ENCODER_FILE), infos.get(DECODER_FILE)
    rep.onnx = {"encoder": enc.summary() if enc else None, "decoder": dec.summary() if dec else None}
    rep.size = total
    if total > cap:
        rep.problems.append(f"The two model files are {total / 1024 ** 3:.1f} GB together; the app takes models up to "
                            f"{cap / 1024 ** 3:.0f} GB.")
    raw = None
    if mj.is_file() and not mj.is_symlink():
        if mj.stat().st_size > runtime.MAX_JSON_BYTES:
            rep.problems.append("model.json is too big (over 1 MB).")
        else:
            raw, err = schema.load_json(mj.read_text(encoding="utf-8", errors="replace"))
            if err:
                rep.problems.append(err)
    if raw is not None:
        meta, P, W, G = validate(raw, enc, dec)
        rep.meta, rep.guessed = meta, G
        rep.problems += P
        rep.warnings += W
    sample = runtime.find_sample(folder)
    rep.sample = sample.name if sample else None
    ex = folder / runtime.EXPECTED_FILE
    if ex.is_file() and not ex.is_symlink() and ex.stat().st_size <= runtime.MAX_JSON_BYTES:
        d, err = schema.load_json(ex.read_text(encoding="utf-8", errors="replace"))
        if err:
            rep.warnings.append(err.replace("model.json", runtime.EXPECTED_FILE))
        else:
            rep.expected = d
    for n in runtime.LICENCE_NAMES:
        p = folder / n
        if p.is_file() and not p.is_symlink():
            rep.licence_text = p.read_text(encoding="utf-8", errors="replace")[:20000]
            break
    if not runtime.onnxruntime_available():
        rep.problems.append("This copy of the app cannot run models: onnxruntime is not installed "
                            "(pip install onnxruntime).")
    if rep.problems or enc is None or dec is None:
        return None, rep
    if hash_file:
        rep.sha256 = fingerprint(folder)
    rep.ok = True
    return SamModel(folder, rep.meta, enc, dec, rep.sha256), rep


# -- the picture -------------------------------------------------------------------------------

def _bgr(bgr: np.ndarray) -> np.ndarray:
    if bgr is None or bgr.ndim < 2:
        raise ValueError("the picture could not be read")
    if bgr.ndim == 2:
        return cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
    if bgr.shape[2] == 4:
        return cv2.cvtColor(bgr, cv2.COLOR_BGRA2BGR)
    return bgr


def resized_shape(w: int, h: int, size: int) -> Tuple[int, int]:
    """(width, height) with the longest side ``size``, as segment-anything's ResizeLongestSide."""
    s = size / max(w, h)
    return int(w * s + 0.5), int(h * s + 0.5)


def side(inp: dict) -> int:
    s = inp["size"]
    return int(s[0] if isinstance(s, (list, tuple)) else s)


def prepare(bgr: np.ndarray, inp: dict) -> Tuple[np.ndarray, int, int]:
    """The encoder's input for a picture, and the (width, height) the picture has inside it."""
    bgr = _bgr(bgr)
    h, w = bgr.shape[:2]
    size = side(inp)
    rw, rh = resized_shape(w, h, size)
    img = bgr[:, :, ::-1] if inp.get("channels", "RGB") == "RGB" else bgr
    img = cv2.resize(np.ascontiguousarray(img), (rw, rh), interpolation=cv2.INTER_LINEAR)
    elem = inp.get("elem", "float32")
    if elem == "uint8":
        x = np.zeros((size, size, 3), np.uint8)
        x[:rh, :rw] = img
    else:
        f = img.astype(np.float32)
        if inp.get("scale", "0-255") == "0-1":
            f /= 255.0
        if inp.get("mean") is not None:
            f -= np.asarray(inp["mean"], np.float32)
        if inp.get("std") is not None:
            f /= np.asarray(inp["std"], np.float32)
        x = np.zeros((size, size, 3), np.float32)
        x[:rh, :rw] = f                                       # padded after normalising: zeros, as SAM
        x = x.astype(NP_TYPES.get(elem, np.float32))
    layout = inp.get("layout", "NCHW")
    if layout == "NCHW":
        x = x.transpose(2, 0, 1)[None]
    elif layout == "NHWC":
        x = x[None]
    return np.ascontiguousarray(x), rw, rh


@dataclass
class Embedding:
    outputs: Dict[str, np.ndarray]
    width: int
    height: int
    rw: int
    rh: int
    size: int
    ms: float = 0.0
    cached: bool = False
    key: tuple = field(default_factory=tuple)

    def to_input(self, x: float, y: float) -> Tuple[float, float]:
        """A picture pixel -> the encoder's input (as segment-anything's apply_coords)."""
        return x * self.rw / self.width, y * self.rh / self.height

    def to_picture(self, x: float, y: float) -> Tuple[float, float]:
        return x * self.width / self.rw, y * self.height / self.rh


_CACHE: "OrderedDict[tuple, Embedding]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_ENCODE_LOCK = threading.Lock()       # one encoder run at a time: it is the heavy part


def _model_stamp(model: SamModel) -> tuple:
    st = model.encoder_path.stat()
    return (str(model.encoder_path.resolve()), st.st_size, st.st_mtime_ns)


def forget(model: Optional[SamModel] = None) -> None:
    with _CACHE_LOCK:
        for k in list(_CACHE):
            if model is None or k[0] == _model_stamp(model):
                del _CACHE[k]


def _cached(key: tuple) -> Optional[Embedding]:
    with _CACHE_LOCK:
        e = _CACHE.get(key)
        if e is not None:
            _CACHE.move_to_end(key)
        return e


def embed(model: SamModel, bgr: np.ndarray, key: Optional[tuple] = None) -> Embedding:
    """The picture's embedding (the encoder's outputs). With ``key``, kept: the last few are cached."""
    if key is not None:
        hit = _cached(key)
        if hit is not None:
            return Embedding(**dict(hit.__dict__, cached=True))
    with _ENCODE_LOCK:
        if key is not None:
            hit = _cached(key)
            if hit is not None:
                return Embedding(**dict(hit.__dict__, cached=True))
        t0 = time.perf_counter()
        bgr = _bgr(bgr)
        h, w = bgr.shape[:2]
        inp = model.meta["input"]
        x, rw, rh = prepare(bgr, inp)
        sess = runtime.session_for(model.encoder_path)
        names = [o.name for o in sess.get_outputs()]
        outs = sess.run(names, {inp["name"] or sess.get_inputs()[0].name: x})
        e = Embedding({n: np.asarray(o) for n, o in zip(names, outs)}, w, h, rw, rh, side(inp),
                      (time.perf_counter() - t0) * 1000, False, key or ())
    if key is not None:
        with _CACHE_LOCK:
            _CACHE[key] = e
            while len(_CACHE) > MAX_CACHED:
                _CACHE.popitem(last=False)
    return e


def embed_file(model: SamModel, path: Path) -> Embedding:
    """The embedding of a picture file, from the cache while the file (path, size, date) is unchanged."""
    path = Path(path)
    st = path.stat()
    key = (_model_stamp(model), str(path.resolve()), st.st_size, st.st_mtime_ns)
    hit = _cached(key)
    if hit is not None:
        return Embedding(**dict(hit.__dict__, cached=True))
    img = runtime.read_image(path)
    if img is None:
        raise ValueError("the picture could not be read")
    return embed(model, img, key)


# -- the prompt and the masks ------------------------------------------------------------------

def clean_points(points, w: int, h: int) -> List[Tuple[float, float, int]]:
    """[(x, y, 1 = inside | 0 = outside)], checked; ValueError (a sentence) on anything else."""
    if points is None:
        return []
    if not isinstance(points, (list, tuple)) or len(points) > MAX_POINTS:
        raise ValueError(f"points must be a list of at most {MAX_POINTS} [x, y, label]")
    out = []
    for p in points:
        if isinstance(p, dict):
            p = [p.get("x"), p.get("y"), p.get("label", 1)]
        if not isinstance(p, (list, tuple)) or len(p) not in (2, 3):
            raise ValueError("each point is [x, y, label] (label 1: inside, 0: outside)")
        x, y = p[0], p[1]
        lab = p[2] if len(p) == 3 else 1
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (x, y)):
            raise ValueError("a point's x and y must be numbers")
        if lab not in (0, 1) or isinstance(lab, bool):
            raise ValueError("a point's label is 1 (inside) or 0 (outside)")
        out.append((min(max(float(x), 0.0), float(w)), min(max(float(y), 0.0), float(h)), int(lab)))
    return out


def clean_box(box, w: int, h: int) -> Optional[Tuple[float, float, float, float]]:
    if box is None:
        return None
    if not (isinstance(box, (list, tuple)) and len(box) == 4 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box)):
        raise ValueError("box must be [x0, y0, x1, y1] in pixels of the picture")
    x0, x1 = sorted((min(max(float(box[0]), 0.0), w), min(max(float(box[2]), 0.0), w)))
    y0, y1 = sorted((min(max(float(box[1]), 0.0), h), min(max(float(box[3]), 0.0), h)))
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise ValueError("the box is too small")
    return x0, y0, x1, y1


def prompt(model: SamModel, emb: Embedding, points, box) -> Tuple[np.ndarray, np.ndarray]:
    """(coords [N, 2] in the decoder's space, labels [N]) as segment-anything's ONNX example builds them:
    the points, then the box as two corners (labels 2 and 3), or a padding point (label -1) without a box."""
    coords, labels = [], []
    tr = emb.to_input if model.meta.get("point_space", "input") == "input" else (lambda x, y: (x, y))
    for x, y, lab in points:
        coords.append(tr(x, y))
        labels.append(lab)
    if box is not None:
        coords += [tr(box[0], box[1]), tr(box[2], box[3])]
        labels += [2, 3]
    else:
        coords.append((0.0, 0.0))
        labels.append(-1)
    return np.asarray(coords, np.float32), np.asarray(labels, np.float32)


def _shape_for(info: onnxfile.OnnxInfo, name: str) -> Tuple[List, str]:
    t = next((t for t in info.inputs if t.name == name), None)
    return (list(t.shape), t.elem) if t else ([], "float32")


def _typed(a: np.ndarray, elem: str) -> np.ndarray:
    return np.ascontiguousarray(a.astype(NP_TYPES.get(elem, np.float32)))


def decoder_feed(model: SamModel, emb: Embedding, coords: np.ndarray, labels: np.ndarray) -> Dict[str, np.ndarray]:
    r = model.meta["roles"]
    info = model.dec_info
    feed = {r["emb_in"]: emb.outputs[r["emb_out"]]}
    for n in r.get("passthrough", []):
        feed[n] = emb.outputs[n]
    shp, el = _shape_for(info, r["coords"])
    c = coords[None] if len(shp) != 4 else coords[None, None]
    feed[r["coords"]] = _typed(c, el)
    shp, el = _shape_for(info, r["labels"])
    lab = labels[None] if len(shp) != 3 else labels[None, None]
    feed[r["labels"]] = _typed(lab, el)
    if r.get("mask_input"):
        shp, el = _shape_for(info, r["mask_input"])
        dims = [d if isinstance(d, int) and d > 0 else 1 for d in shp[:2]] + \
               [d if isinstance(d, int) and d > 0 else 256 for d in shp[2:]] if len(shp) == 4 else [1, 1, 256, 256]
        feed[r["mask_input"]] = np.zeros(dims, NP_TYPES.get(el, np.float32))
    if r.get("has_mask"):
        shp, el = _shape_for(info, r["has_mask"])
        feed[r["has_mask"]] = np.zeros([1] * max(1, len(shp)) if shp else [1], NP_TYPES.get(el, np.float32))
    if r.get("orig_size"):
        _shp, el = _shape_for(info, r["orig_size"])
        feed[r["orig_size"]] = _typed(np.asarray([emb.height, emb.width], np.float64), el)
    return feed


def pick(scores: Optional[np.ndarray], n_masks: int, n_coords: int) -> int:
    """Which mask: the official export's rule with four masks (the single-mask output when there is more
    than one point, else the best of the three others), else the one with the best predicted IoU."""
    if n_masks <= 1:
        return 0
    if scores is None or len(scores) != n_masks:
        return 0
    s = scores.astype(np.float64).copy()
    if n_masks == 4:
        s[0] += (n_coords - 2.5) * 1000.0
    return int(np.argmax(s))


def to_picture(mask: np.ndarray, emb: Embedding) -> np.ndarray:
    """A mask (float) at the picture's size: as it is, or, when it covers the padded square input
    (low-resolution masks, exports without orig_im_size), scaled up, cut to the picture and scaled down."""
    h, w = mask.shape
    if (h, w) == (emb.height, emb.width):
        return mask.astype(np.float32)
    m = mask.astype(np.float32)
    if (h, w) != (emb.size, emb.size):
        m = cv2.resize(m, (emb.size, emb.size), interpolation=cv2.INTER_LINEAR)
    m = m[:emb.rh, :emb.rw]
    return cv2.resize(m, (emb.width, emb.height), interpolation=cv2.INTER_LINEAR)


def segment(model: SamModel, emb: Embedding, points=None, box=None) -> dict:
    """The outline of what the points (and/or the box) point at, in the picture's own pixels:
    {"polygon": [[x, y], ...], "area_px", "score", "box", "mask" (bool, picture size), "ms"}.

    The best of the decoder's masks is taken; of it, the patch under the first inside point, else
    the largest patch. An empty answer (no polygon) when the mask is empty."""
    t0 = time.perf_counter()
    pts = clean_points(points, emb.width, emb.height)
    bx = clean_box(box, emb.width, emb.height)
    if not pts and bx is None:
        raise ValueError("give at least one point or a box")
    coords, labels = prompt(model, emb, pts, bx)
    r = model.meta["roles"]
    sess = runtime.session_for(model.decoder_path)
    names = [r["masks"]] + ([r["scores"]] if r.get("scores") else [])
    outs = sess.run(names, decoder_feed(model, emb, coords, labels))
    masks = np.asarray(outs[0])
    if masks.ndim < 2:
        raise ValueError("the decoder's masks are not pictures")
    masks = masks.reshape(-1, masks.shape[-2], masks.shape[-1])
    scores = np.asarray(outs[1]).reshape(-1) if len(outs) > 1 else None
    i = pick(scores, len(masks), len(coords))
    raw = masks[i]
    if raw.dtype == np.bool_:
        on = to_picture(raw.astype(np.float32), emb) > 0.5
    elif raw.dtype == np.uint8:
        on = to_picture(raw.astype(np.float32), emb) > 0.5
    else:
        on = to_picture(raw, emb) > model.meta["thresholds"].get("mask", 0.0)
    score = float(scores[i]) if scores is not None and len(scores) > i else 1.0
    out = {"polygon": [], "area_px": 0, "score": round(score, 4), "box": [0, 0, 0, 0], "mask": None,
           "ms": 0.0, "mask_index": i}
    if on.any():
        n, lab, stats, _c = cv2.connectedComponentsWithStats(on.astype(np.uint8), connectivity=8)
        k = 0
        for x, y, l in pts:
            if l == 1:
                k = int(lab[min(int(y), emb.height - 1), min(int(x), emb.width - 1)])
                break
        if k == 0:
            k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        part = lab == k
        x0, y0 = int(stats[k, cv2.CC_STAT_LEFT]), int(stats[k, cv2.CC_STAT_TOP])
        bw, bh = int(stats[k, cv2.CC_STAT_WIDTH]), int(stats[k, cv2.CC_STAT_HEIGHT])
        out.update(polygon=readers.outline(part, eps=max(0.6, 0.001 * max(emb.width, emb.height))),
                   area_px=int(stats[k, cv2.CC_STAT_AREA]), box=[x0, y0, x0 + bw, y0 + bh], mask=part)
    out["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return out
