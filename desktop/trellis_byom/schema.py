"""``model.json``: what a model folder says about its model, and the checks on it.

    validate(raw, info=None) -> (meta, problems, warnings, guessed)

``meta`` is the description with every default filled in; ``problems`` are sentences saying why
the model cannot be used as it is; ``warnings`` are things worth knowing that do not stop it;
``guessed`` says what the app worked out by itself (from the ONNX file's inputs, outputs and
metadata) because model.json left it out. docs/BRING_YOUR_OWN_MODEL.md describes every field.
"""
from __future__ import annotations

import ast
import json
import math
import re
from typing import Dict, List, Optional, Tuple

from .onnxfile import OnnxInfo

SCHEMA = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,31}$")

# reader -> task it does
READERS = {
    "yolo-detect": "detection",
    "yolo-segment": "instance-segmentation",
    "maskrcnn": "instance-segmentation",
    "segmentation": "semantic-segmentation",
    "classify": "classification",
}
TASKS = sorted(set(READERS.values()))
FUTURE_READERS = {"sam": "prompted-segmentation"}   # a model that is given points or boxes: sam.py reads it
RESIZE = ("letterbox", "resize", "pad", "keep")
RUN_ON = ("photos", "crops")
RUN_ON_WORDS = {"photos": "whole photos", "crops": "crops or single plants"}
KNOWN = {"schema", "id", "name", "version", "task", "reader", "format", "input", "outputs", "classes", "thresholds",
         "run_on", "description", "authors", "trained_on", "licence", "license", "link", "first_label",
         "background_class", "objectness", "boxes", "multi_label", "colours"}
INPUT_KNOWN = {"name", "size", "resize", "channels", "scale", "mean", "std", "layout", "max_side", "multiple_of",
               "pad_value"}
THRESH_KNOWN = {"score", "mask", "nms_iou", "max_detections", "min_area_px"}
DEFAULT_THRESH = {
    "yolo-detect": {"score": 0.25, "nms_iou": 0.7, "max_detections": 300},
    "yolo-segment": {"score": 0.25, "mask": 0.5, "nms_iou": 0.7, "max_detections": 300},
    "maskrcnn": {"score": 0.5, "mask": 0.5, "nms_iou": None, "max_detections": 300},
    "segmentation": {"mask": 0.5},
    "classify": {},
}
DEFAULT_RESIZE = {"yolo-detect": "letterbox", "yolo-segment": "letterbox", "maskrcnn": "keep",
                  "segmentation": "resize", "classify": "resize"}
BACKGROUND_NAMES = {"background", "bg", "_background_", "__background__"}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def ultralytics_names(info: Optional[OnnxInfo]) -> Optional[List[str]]:
    """Class names an Ultralytics export wrote into the ONNX metadata ("{0: 'leaf', 1: 'flower'}")."""
    raw = (info.metadata.get("names") if info else None) or ""
    if not raw:
        return None
    try:
        d = ast.literal_eval(raw)              # a literal only: never evaluated as code
    except (ValueError, SyntaxError):
        return None
    if isinstance(d, dict) and all(isinstance(k, int) for k in d):
        return [str(d[k]) for k in sorted(d)]
    if isinstance(d, (list, tuple)):
        return [str(x) for x in d]
    return None


def ultralytics_size(info: Optional[OnnxInfo]) -> Optional[List[int]]:
    raw = (info.metadata.get("imgsz") if info else None) or ""
    try:
        v = ast.literal_eval(raw) if raw else None
    except (ValueError, SyntaxError):
        return None
    if isinstance(v, int):
        return [v, v]
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, int) for x in v):
        return [int(v[1]), int(v[0])]          # Ultralytics writes [height, width]
    return None


def guess_reader(info: Optional[OnnxInfo]) -> Tuple[Optional[str], str]:
    """(reader, why) from the outputs' shapes and the exporter's metadata; (None, why not) if unclear."""
    if info is None or not info.outputs:
        return None, "the model's outputs could not be read"
    task = (info.metadata.get("task") or "").lower()
    if task in ("detect", "segment", "classify") and "ultralytics" in (info.metadata.get("author", "") +
                                                                      info.producer + info.metadata.get("description", "")).lower():
        reader = {"detect": "yolo-detect", "segment": "yolo-segment", "classify": "classify"}[task]
        return reader, f"the file says it is an Ultralytics '{task}' model"
    outs = info.outputs
    ranks = [len(o.shape) for o in outs]
    names = " ".join(o.name.lower() for o in outs)
    if ("boxes" in names and "labels" in names) or (len(outs) in (3, 4) and ranks[:3] == [2, 1, 1]):
        return "maskrcnn", "it gives boxes, labels and scores (torchvision style)"
    if len(outs) == 2 and ranks == [3, 4]:
        return "yolo-segment", "it gives detections and mask prototypes (Ultralytics YOLO segment layout)"
    if ranks[0] == 3:
        return "yolo-detect", "it gives one table of detections (Ultralytics YOLO detect layout)"
    if ranks[0] == 2:
        return "classify", "it gives one score per class"
    if ranks[0] == 4:
        return "segmentation", "it gives a score per class for every pixel"
    return None, "the shape of its output is not one the app knows"


def _graph_size(info: Optional[OnnxInfo]) -> Optional[List[int]]:
    if not info or not info.inputs:
        return None
    s = info.inputs[0].shape

    def ok(*v):
        return all(isinstance(x, int) and x > 0 for x in v)
    if len(s) == 4 and s[1] in (1, 3) and ok(s[2], s[3]):
        return [s[3], s[2]]                                  # NCHW: [width, height]
    if len(s) == 4 and s[3] in (1, 3) and ok(s[1], s[2]):
        return [s[2], s[1]]                                  # NHWC
    if len(s) == 3 and s[0] == 3 and ok(s[1], s[2]):
        return [s[2], s[1]]                                  # CHW, no batch (torchvision detection models)
    return None


def _graph_layout(info: Optional[OnnxInfo]) -> str:
    if info and info.inputs:
        s = info.inputs[0].shape
        if len(s) == 4 and s[-1] in (1, 3) and s[1] not in (1, 3):
            return "NHWC"
    return "NCHW"


def load_json(text: str) -> Tuple[Optional[dict], Optional[str]]:
    try:
        raw = json.loads(text)
    except ValueError as e:
        return None, f"model.json is not valid JSON ({e.msg} on line {e.lineno})."
    if not isinstance(raw, dict):
        return None, "model.json must hold one JSON object ({ ... })."
    return raw, None


def validate(raw: dict, info: Optional[OnnxInfo] = None) -> Tuple[dict, List[str], List[str], List[str]]:
    P: List[str] = []
    W: List[str] = []
    G: List[str] = []
    m: Dict = {}

    schema = raw.get("schema")
    if schema is None:
        P.append('model.json needs "schema": 1 (the version of this format).')
    elif schema != SCHEMA:
        P.append(f'model.json says "schema": {json.dumps(schema)}; this app reads schema {SCHEMA}. '
                 "A newer app may be needed.")
    for k in sorted(set(raw) - KNOWN):
        W.append(f"model.json has a field the app does not know, '{k}'; it is left out.")

    mid = raw.get("id")
    if not isinstance(mid, str) or not ID_RE.match(mid):
        P.append('"id" must be a short name in lower case letters, digits, "-", "_" or "." '
                 '(for example "leaf-outline"), starting with a letter or digit.')
    m["id"] = mid if isinstance(mid, str) else ""
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        P.append('"name" is missing: give the model a name people will recognise, e.g. "Leaf outlines".')
    m["name"] = (name or "").strip()[:80] if isinstance(name, str) else ""
    ver = raw.get("version")
    if isinstance(ver, (int, float)) and not isinstance(ver, bool):
        ver = str(ver)
    if not isinstance(ver, str) or not VERSION_RE.match(ver):
        P.append('"version" must be a version like "1.0" or "2024-06" (letters, digits, ".", "-", "_").')
    m["version"] = ver if isinstance(ver, str) else ""

    fmt = raw.get("format", "onnx")
    if fmt != "onnx":
        P.append(f'"format" is {json.dumps(fmt)}; the app reads ONNX models only ("format": "onnx").')
    m["format"] = "onnx"

    reader = raw.get("reader")
    task = raw.get("task")
    if reader in FUTURE_READERS:
        P.append(f'The reader "{reader}" ({FUTURE_READERS[reader]}) needs two files in place of model.onnx: '
                 'encoder.onnx and decoder.onnx (docs/BRING_YOUR_OWN_MODEL.md, "SAM").')
        reader = None
    elif reader is None:
        guess, why = guess_reader(info)
        if guess:
            reader = guess
            G.append(f'reader "{guess}": {why}.')
        else:
            P.append(f'"reader" is missing and could not be worked out ({why}). Say which one: '
                     + ", ".join(READERS) + ".")
    elif reader not in READERS:
        P.append(f'"reader" is {json.dumps(reader)}; the app knows ' + ", ".join(f'"{r}"' for r in READERS) + ".")
        reader = None
    m["reader"] = reader
    if task is None and reader:
        task = READERS[reader]
    elif task is not None and task not in TASKS and task not in FUTURE_READERS.values():
        P.append(f'"task" is {json.dumps(task)}; it is one of ' + ", ".join(f'"{t}"' for t in TASKS) + ".")
    elif reader and task != READERS[reader]:
        P.append(f'"task" is "{task}" but the reader "{reader}" does {READERS[reader]}.')
    m["task"] = task

    # classes
    classes = raw.get("classes")
    if classes is None:
        names = ultralytics_names(info) if reader in ("yolo-detect", "yolo-segment", "classify") else None
        if names:
            classes = names
            G.append("class names from the file's metadata: " + ", ".join(names[:12]) + ("…" if len(names) > 12 else "") + ".")
    if not isinstance(classes, list) or not classes or not all(isinstance(c, str) and c.strip() for c in classes):
        P.append('"classes" must list the class names in the order the model numbers them, e.g. ["leaf", "flower"].')
        classes = []
    elif len(set(classes)) != len(classes):
        P.append('"classes" has the same name twice.')
    m["classes"] = [c.strip()[:60] for c in classes]

    # input
    inp = raw.get("input") or {}
    if not isinstance(inp, dict):
        P.append('"input" must be an object, e.g. {"size": [640, 640], "resize": "letterbox"}.')
        inp = {}
    for k in sorted(set(inp) - INPUT_KNOWN):
        W.append(f"\"input\" has a field the app does not know, '{k}'; it is left out.")
    I: Dict = {}
    I["name"] = inp.get("name") or (info.inputs[0].name if info and info.inputs else None)
    if info and info.inputs and I["name"] not in [t.name for t in info.inputs]:
        P.append(f'"input.name" is "{I["name"]}" but the model\'s input is called "{info.inputs[0].name}".')
    if info and len(info.inputs) > 1:
        P.append("The model has more than one input (" + ", ".join(t.name for t in info.inputs) +
                 "); the app gives a model one picture only.")
    I["layout"] = inp.get("layout") or _graph_layout(info)
    if I["layout"] not in ("NCHW", "NHWC"):
        P.append('"input.layout" must be "NCHW" (channels first, as PyTorch exports) or "NHWC".')
    resize = inp.get("resize") or (DEFAULT_RESIZE.get(reader) if reader else "resize")
    if resize not in RESIZE:
        P.append('"input.resize" must be "letterbox" (keep the shape, pad the sides), "resize" (stretch), '
                 '"pad" (keep the shape, pad right and bottom) or "keep" (the picture\'s own size).')
    I["resize"] = resize
    graph_size = _graph_size(info)
    size = inp.get("size")
    if isinstance(size, int) and not isinstance(size, bool):
        size = [size, size]
    if size is None:
        size = graph_size or (ultralytics_size(info) if reader in ("yolo-detect", "yolo-segment", "classify") else None)
        if size and resize != "keep":
            G.append(f"input size {size[0]}×{size[1]} from the model file.")
    if size is not None and not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and not isinstance(v, bool) and 8 <= v <= 8192 for v in size)):
        P.append('"input.size" must be [width, height] in pixels, e.g. [640, 640].')
        size = None
    if size and graph_size and size != graph_size:
        P.append(f"\"input.size\" is {size[0]}×{size[1]} but the model takes {graph_size[0]}×{graph_size[1]}.")
    if resize in ("letterbox", "resize", "pad") and not size:
        P.append('"input.size" is needed: the model takes pictures of any size, so say which size to give it, '
                 'e.g. [640, 640], or use "resize": "keep".')
    if resize == "keep" and graph_size:
        P.append(f'"input.resize" is "keep" but the model takes only {graph_size[0]}×{graph_size[1]}: use "letterbox" or "resize".')
    I["size"] = size
    ms = inp.get("max_side", 1333 if resize == "keep" else None)
    if ms is not None and not (isinstance(ms, int) and 32 <= ms <= 8192):
        P.append('"input.max_side" must be a number of pixels between 32 and 8192.')
        ms = None
    I["max_side"] = ms
    mo = inp.get("multiple_of", 1)
    if not (isinstance(mo, int) and 1 <= mo <= 256):
        P.append('"input.multiple_of" must be a whole number between 1 and 256.')
        mo = 1
    I["multiple_of"] = mo
    ch = inp.get("channels", "RGB")
    if ch not in ("RGB", "BGR"):
        P.append('"input.channels" must be "RGB" or "BGR".')
    I["channels"] = ch
    sc = inp.get("scale", "0-1")
    if sc not in ("0-1", "0-255"):
        P.append('"input.scale" must be "0-1" (pixel values divided by 255) or "0-255".')
    I["scale"] = sc
    for k in ("mean", "std"):
        v = inp.get(k)
        if v is not None and not (isinstance(v, list) and len(v) == 3 and all(_num(x) for x in v)):
            P.append(f'"input.{k}" must be three numbers (one per channel, in the units of "scale"), or left out.')
            v = None
        if k == "std" and v and any(x == 0 for x in v):
            P.append('"input.std" must not contain 0.')
            v = None
        I[k] = v
    pv = inp.get("pad_value", 114 if resize == "letterbox" else 0)
    I["pad_value"] = pv if _num(pv) and 0 <= pv <= 255 else 0
    m["input"] = I

    # outputs
    outs = raw.get("outputs")
    if outs is not None:
        if not isinstance(outs, list) or not all(isinstance(o, str) for o in outs):
            P.append('"outputs" must list output names, e.g. ["output0", "output1"].')
            outs = None
        elif info:
            have = [o.name for o in info.outputs]
            for o in outs:
                if o not in have:
                    P.append(f'"outputs" names "{o}", but the model has no such output (it has ' + ", ".join(have) + ").")
    m["outputs"] = outs or ([o.name for o in info.outputs] if info else [])

    # thresholds
    th_in = raw.get("thresholds") or {}
    if not isinstance(th_in, dict):
        P.append('"thresholds" must be an object, e.g. {"score": 0.25}.')
        th_in = {}
    for k in sorted(set(th_in) - THRESH_KNOWN):
        W.append(f"\"thresholds\" has a field the app does not know, '{k}'; it is left out.")
    th = dict(DEFAULT_THRESH.get(reader or "", {}))
    th.setdefault("min_area_px", 0)
    for k in ("score", "mask", "nms_iou"):
        if k in th_in:
            v = th_in[k]
            if v is None and k == "nms_iou":
                th[k] = None
            elif not (_num(v) and 0 <= v <= 1):
                P.append(f'"thresholds.{k}" must be a number between 0 and 1.')
            else:
                th[k] = float(v)
    if "max_detections" in th_in:
        v = th_in["max_detections"]
        if not (isinstance(v, int) and 1 <= v <= 10000):
            P.append('"thresholds.max_detections" must be a whole number between 1 and 10000.')
        else:
            th["max_detections"] = v
    if "min_area_px" in th_in:
        v = th_in["min_area_px"]
        if not (_num(v) and v >= 0):
            P.append('"thresholds.min_area_px" must be a number of pixels, 0 or more.')
        else:
            th["min_area_px"] = v
    m["thresholds"] = th

    run_on = raw.get("run_on", "photos")
    if run_on in ("whole photos", "whole"):
        run_on = "photos"
    if run_on in ("crops / single plants", "single plants", "crop"):
        run_on = "crops"
    if run_on not in RUN_ON:
        P.append('"run_on" must be "photos" (whole photos) or "crops" (crops or single plants).')
        run_on = "photos"
    m["run_on"] = run_on

    # reader options
    if reader == "maskrcnn":
        fl = raw.get("first_label", 1)
        if not isinstance(fl, int) or fl not in (0, 1):
            P.append('"first_label" must be 1 (label 0 is the background, as in torchvision) or 0.')
            fl = 1
        m["first_label"] = fl
    if reader == "segmentation":
        bg = raw.get("background_class", "auto")
        if bg == "auto":
            bg = 0 if m["classes"] and m["classes"][0].lower() in BACKGROUND_NAMES else None
        elif bg is not None and not (isinstance(bg, int) and 0 <= bg < max(1, len(m["classes"]))):
            P.append('"background_class" must be the number of the background class (usually 0), or null.')
            bg = None
        m["background_class"] = bg
    if reader in ("yolo-detect", "yolo-segment"):
        m["objectness"] = bool(raw.get("objectness", False))
        bx = raw.get("boxes", "cxcywh")
        if bx not in ("cxcywh", "xyxy-score-class"):
            P.append('"boxes" must be "cxcywh" (the usual Ultralytics output) or "xyxy-score-class" '
                     "(an export with the selection of boxes done inside the model).")
            bx = "cxcywh"
        m["boxes"] = bx
    if reader == "classify":
        m["multi_label"] = bool(raw.get("multi_label", False))

    cols = raw.get("colours")
    if cols is not None:
        if not (isinstance(cols, list) and all(isinstance(c, str) and re.match(r"^#[0-9a-fA-F]{6}$", c) for c in cols)):
            W.append('"colours" must list colours like "#2a9d8f"; the app\'s own colours are used.')
            cols = None
    m["colours"] = cols

    # about
    for k in ("description", "trained_on", "link"):
        v = raw.get(k)
        m[k] = v.strip()[:2000] if isinstance(v, str) else ""
    if m["link"] and not re.match(r"^https?://", m["link"]):
        W.append('"link" should be a web address starting with https://.')
        m["link"] = ""
    authors = raw.get("authors")
    if isinstance(authors, str):
        authors = [authors]
    m["authors"] = [a.strip()[:120] for a in authors if isinstance(a, str) and a.strip()] if isinstance(authors, list) else []
    lic = raw.get("licence", raw.get("license"))
    m["licence"] = lic.strip()[:200] if isinstance(lic, str) else ""
    if not m["licence"]:
        W.append('model.json does not say under which licence the model may be used ("licence"). '
                 "Ask its makers before you publish results made with it.")
    if not m["authors"]:
        W.append('model.json does not say who made the model ("authors").')
    m["schema"] = SCHEMA
    return m, P, W, G


def skeleton(reader: str, classes: List[str], info: Optional[OnnxInfo] = None, **about) -> dict:
    """A model.json for ``reader``, filled in from the ONNX file where it can be (``init``)."""
    size = _graph_size(info) or ultralytics_size(info)
    resize = DEFAULT_RESIZE[reader]
    inp = {"name": info.inputs[0].name if info and info.inputs else "images", "size": size, "resize": resize,
           "channels": "RGB", "scale": "0-1", "mean": None, "std": None, "layout": _graph_layout(info)}
    if reader in ("segmentation", "classify"):
        inp["mean"], inp["std"] = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]   # ImageNet, the usual for these
    if resize != "keep" and not size and reader in ("segmentation", "classify"):
        resize = inp["resize"] = "keep"          # takes any size: give it the picture's own shape
        inp["max_side"], inp["multiple_of"] = 1024, 32
    if resize == "keep":
        inp["size"] = None
        inp.setdefault("max_side", 1333)
    th = {k: v for k, v in DEFAULT_THRESH[reader].items()}
    out = {"schema": SCHEMA, "id": about.get("id") or "my-model", "name": about.get("name") or "My model",
           "version": about.get("version") or "1.0", "task": READERS[reader], "reader": reader, "format": "onnx",
           "input": inp, "outputs": [o.name for o in info.outputs] if info else [],
           "classes": classes or ultralytics_names(info) or ["object"], "thresholds": th,
           "run_on": about.get("run_on") or "photos", "description": "", "authors": [], "trained_on": "",
           "licence": "", "link": ""}
    if reader == "maskrcnn":
        out["first_label"] = 1
    if reader == "segmentation":
        out["background_class"] = 0
    return out
