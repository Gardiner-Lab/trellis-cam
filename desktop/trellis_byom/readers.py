"""Readers: turn a picture into the model's input, and the model's outputs into one common result.

Pure numpy and OpenCV. Every reader gives a ``Result`` for one picture, in the picture's own pixels:

- instances (yolo-detect, yolo-segment, maskrcnn): class, score, box, outline (polygon) and area
  of every object found; counts and areas per class.
- class masks (segmentation): a class for every pixel; area per class, outlines of the patches,
  and how many separate patches there are.
- class probabilities (classify): one probability per class, and the most likely class.

The preparation of the picture (``prepare``) remembers how the picture was scaled and padded
(``Transform``), so that what the model finds is put back on the picture where it belongs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np


# -- the common result --------------------------------------------------------------------------

@dataclass
class Instance:
    class_id: int
    class_name: str
    score: float
    box: List[float]                       # x0, y0, x1, y1 in picture pixels
    polygon: List[List[int]] = field(default_factory=list)
    area_px: int = 0
    mask: Optional[Tuple[int, int, np.ndarray]] = None   # (x0, y0, bool array) inside the box: not saved in JSON

    def to_dict(self) -> dict:
        return {"class": self.class_name, "class_id": self.class_id, "score": round(float(self.score), 4),
                "box": [round(float(v), 1) for v in self.box], "polygon": self.polygon, "area_px": int(self.area_px)}


@dataclass
class Result:
    kind: str                              # "instances", "segmentation" or "classification"
    width: int
    height: int
    classes: List[str]
    instances: List[Instance] = field(default_factory=list)
    class_areas: Dict[str, int] = field(default_factory=dict)
    counts: Dict[str, int] = field(default_factory=dict)
    probabilities: Dict[str, float] = field(default_factory=dict)
    class_polygons: Dict[str, List[List[List[int]]]] = field(default_factory=dict)
    label_map: Optional[np.ndarray] = None  # segmentation: class number per pixel (not saved in JSON)
    ms: float = 0.0
    notes: List[str] = field(default_factory=list)

    @property
    def top(self) -> Optional[dict]:
        if not self.probabilities:
            return None
        k = max(self.probabilities, key=self.probabilities.get)
        return {"class": k, "score": round(self.probabilities[k], 4)}

    def to_dict(self) -> dict:
        d = {"kind": self.kind, "width": self.width, "height": self.height, "classes": self.classes,
             "counts": self.counts, "class_areas": self.class_areas, "ms": round(self.ms, 1)}
        if self.kind == "instances":
            d["instances"] = [i.to_dict() for i in self.instances]
        if self.kind == "segmentation":
            d["class_polygons"] = self.class_polygons
        if self.kind == "classification":
            d["probabilities"] = {k: round(v, 4) for k, v in self.probabilities.items()}
            d["top"] = self.top
        if self.notes:
            d["notes"] = self.notes
        return d


# -- preparing the picture ----------------------------------------------------------------------

@dataclass
class Transform:
    """Picture pixel (x, y) -> model input pixel (x * sx + px, y * sy + py)."""
    img_w: int
    img_h: int
    in_w: int
    in_h: int
    sx: float
    sy: float
    px: float = 0.0
    py: float = 0.0

    def to_image(self, x, y):
        return (np.asarray(x, dtype=np.float64) - self.px) / self.sx, (np.asarray(y, dtype=np.float64) - self.py) / self.sy

    def boxes_to_image(self, b: np.ndarray) -> np.ndarray:
        b = np.asarray(b, dtype=np.float64).reshape(-1, 4).copy()
        b[:, [0, 2]] = (b[:, [0, 2]] - self.px) / self.sx
        b[:, [1, 3]] = (b[:, [1, 3]] - self.py) / self.sy
        b[:, [0, 2]] = b[:, [0, 2]].clip(0, self.img_w)
        b[:, [1, 3]] = b[:, [1, 3]].clip(0, self.img_h)
        return b


def letterbox_geometry(w: int, h: int, in_w: int, in_h: int) -> Tuple[int, int, int, int, float]:
    """(new width, new height, left pad, top pad, scale) as Ultralytics' LetterBox does it."""
    r = min(in_w / w, in_h / h)
    nw, nh = int(round(w * r)), int(round(h * r))
    dw, dh = (in_w - nw) / 2, (in_h - nh) / 2
    left, top = int(round(dw - 0.1)), int(round(dh - 0.1))
    return nw, nh, left, top, r


def prepare(bgr: np.ndarray, inp: dict, channels_in: int = 3, batch: bool = True,
            dtype: str = "float32") -> Tuple[np.ndarray, Transform]:
    """The picture as the model wants it (``inp`` is model.json's "input", defaults filled in)."""
    h, w = bgr.shape[:2]
    mode = inp.get("resize", "resize")
    pad_value = float(inp.get("pad_value", 0))
    size = inp.get("size")
    if mode == "keep":
        s = 1.0
        ms = inp.get("max_side")
        if ms and max(w, h) > ms:
            s = ms / max(w, h)
        nw, nh = max(1, int(round(w * s))), max(1, int(round(h * s)))
        mult = int(inp.get("multiple_of") or 1)
        in_w, in_h = -(-nw // mult) * mult, -(-nh // mult) * mult
        img = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR) if s != 1 else bgr
        if (in_w, in_h) != (nw, nh):
            img = cv2.copyMakeBorder(img, 0, in_h - nh, 0, in_w - nw, cv2.BORDER_CONSTANT, value=(pad_value,) * 3)
        t = Transform(w, h, in_w, in_h, nw / w, nh / h)
    else:
        in_w, in_h = size
        if mode == "resize":
            img = cv2.resize(bgr, (in_w, in_h), interpolation=cv2.INTER_LINEAR)
            t = Transform(w, h, in_w, in_h, in_w / w, in_h / h)
        elif mode == "letterbox":
            nw, nh, left, top, r = letterbox_geometry(w, h, in_w, in_h)
            img = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR) if (nw, nh) != (w, h) else bgr
            img = cv2.copyMakeBorder(img, top, in_h - nh - top, left, in_w - nw - left, cv2.BORDER_CONSTANT,
                                     value=(pad_value,) * 3)
            t = Transform(w, h, in_w, in_h, nw / w, nh / h, left, top)
        else:  # pad: keep the shape, top-left corner, pad right and bottom
            r = min(in_w / w, in_h / h)
            nw, nh = int(round(w * r)), int(round(h * r))
            img = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
            img = cv2.copyMakeBorder(img, 0, in_h - nh, 0, in_w - nw, cv2.BORDER_CONSTANT, value=(pad_value,) * 3)
            t = Transform(w, h, in_w, in_h, nw / w, nh / h)
    if channels_in == 1:
        x = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[:, :, None].astype(np.float32)
    else:
        x = (img[:, :, ::-1] if inp.get("channels", "RGB") == "RGB" else img).astype(np.float32)
    if inp.get("scale", "0-1") == "0-1":
        x /= 255.0
    if inp.get("mean") is not None and channels_in == 3:
        x -= np.asarray(inp["mean"], np.float32)
    if inp.get("std") is not None and channels_in == 3:
        x /= np.asarray(inp["std"], np.float32)
    if inp.get("layout", "NCHW") == "NCHW":
        x = x.transpose(2, 0, 1)
    if batch:
        x = x[None]
    if dtype == "float16":
        x = x.astype(np.float16)
    elif dtype == "uint8":
        x = np.clip(x, 0, 255).astype(np.uint8)
    elif dtype == "float64":
        x = x.astype(np.float64)
    return np.ascontiguousarray(x), t


# -- helpers ------------------------------------------------------------------------------------

def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -60, 60)))


def softmax(x, axis=-1):
    x = x - np.max(x, axis=axis, keepdims=True)
    e = np.exp(x)
    return e / np.sum(e, axis=axis, keepdims=True)


def looks_like_probabilities(x: np.ndarray, axis: int) -> bool:
    return bool(x.size and x.min() >= -1e-4 and x.max() <= 1 + 1e-4 and
                np.allclose(x.sum(axis=axis), 1.0, atol=1e-2))


def nms(boxes: np.ndarray, scores: np.ndarray, iou: float, classes: Optional[np.ndarray] = None,
        max_det: int = 300) -> np.ndarray:
    """Indices of the boxes kept, best first. Boxes of different classes never suppress each other."""
    if len(boxes) == 0:
        return np.zeros(0, dtype=np.int64)
    b = np.asarray(boxes, dtype=np.float64).copy()
    if classes is not None:
        off = (np.asarray(classes, dtype=np.float64) * (float(np.abs(b).max()) + 1.0))[:, None]
        b = b + off
    area = (b[:, 2] - b[:, 0]).clip(0) * (b[:, 3] - b[:, 1]).clip(0)
    order = np.argsort(-np.asarray(scores), kind="stable")
    keep = []
    while order.size and len(keep) < max_det:
        i = order[0]
        keep.append(i)
        rest = order[1:]
        xx0 = np.maximum(b[i, 0], b[rest, 0])
        yy0 = np.maximum(b[i, 1], b[rest, 1])
        xx1 = np.minimum(b[i, 2], b[rest, 2])
        yy1 = np.minimum(b[i, 3], b[rest, 3])
        inter = (xx1 - xx0).clip(0) * (yy1 - yy0).clip(0)
        union = area[i] + area[rest] - inter
        ov = np.where(union > 0, inter / np.maximum(union, 1e-12), 0.0)
        order = rest[ov <= iou]
    return np.asarray(keep, dtype=np.int64)


def outline(mask: np.ndarray, x0: int = 0, y0: int = 0, eps: float = 1.0, scale: float = 1.0) -> List[List[int]]:
    """The outline of the largest patch of a mask, as [[x, y], ...] in picture pixels."""
    if mask is None or not mask.any():
        return []
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return []
    c = max(cs, key=cv2.contourArea)
    c = cv2.approxPolyDP(c, eps, True)
    return [[int(round(p[0][0] * scale)) + x0, int(round(p[0][1] * scale)) + y0] for p in c]


def box_mask(full: np.ndarray, t: Transform, box: Sequence[float], r: float = 1.0) -> Tuple[int, int, np.ndarray]:
    """Cut the part of a model-space mask (probabilities, ``r`` mask pixels per input pixel) that
    lies under ``box`` (picture pixels), at picture resolution. Returns (x0, y0, float array)."""
    x0, y0 = int(np.floor(box[0])), int(np.floor(box[1]))
    x1, y1 = int(np.ceil(box[2])), int(np.ceil(box[3]))
    bw, bh = max(1, x1 - x0), max(1, y1 - y0)
    # destination pixel (u, v) -> picture (x0 + u + .5) -> input (* s + p) -> mask (* r - .5)
    m = np.array([[t.sx * r, 0, ((x0 + 0.5) * t.sx + t.px) * r - 0.5],
                  [0, t.sy * r, ((y0 + 0.5) * t.sy + t.py) * r - 0.5]], dtype=np.float64)
    local = cv2.warpAffine(full.astype(np.float32), m, (bw, bh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return x0, y0, local


def _eps(w: int, h: int) -> float:
    return max(1.0, 0.0015 * max(w, h))


def finish_instances(res: Result, classes: List[str], min_area: float) -> Result:
    res.instances = [i for i in res.instances if i.area_px >= min_area]
    for name in classes:
        res.counts[name] = 0
        res.class_areas[name] = 0
    for i in res.instances:
        res.counts[i.class_name] = res.counts.get(i.class_name, 0) + 1
        res.class_areas[i.class_name] = res.class_areas.get(i.class_name, 0) + int(i.area_px)
    return res


def class_name(classes: List[str], k: int) -> str:
    return classes[k] if 0 <= k < len(classes) else f"class {k}"


# -- yolo-detect / yolo-segment -----------------------------------------------------------------

def yolo_table(out: np.ndarray, nc: int, extra: int = 0, objectness: bool = False) -> np.ndarray:
    """Ultralytics output [1, 4+nc(+nm), N] (or [1, N, 4+nc(+nm)]) -> rows [N, C]."""
    a = np.asarray(out)
    if a.ndim == 3:
        a = a[0]
    if a.ndim != 2:
        raise ValueError(f"expected a table of detections, got shape {list(np.shape(out))}")
    c = 4 + int(objectness) + nc + extra
    if a.shape[0] == c and a.shape[1] != c:
        a = a.T
    elif a.shape[1] == c:
        pass
    elif a.shape[0] == c:
        a = a.T
    else:
        raise ValueError(f"the model's output has shape {list(np.shape(out))}, which does not fit "
                         f"{nc} class{'es' if nc != 1 else ''}" + (f" and {extra} mask coefficients" if extra else "") +
                         ": check \"classes\" in model.json")
    return a


def decode_yolo(outputs: List[np.ndarray], t: Transform, meta: dict, segment: bool = False) -> Result:
    classes = meta["classes"]
    nc = len(classes)
    th = meta["thresholds"]
    protos = None
    nm = 0
    if segment:
        protos = np.asarray(outputs[1])
        if protos.ndim == 4:
            protos = protos[0]
        if protos.ndim != 3:
            raise ValueError(f"the mask prototypes have shape {list(np.shape(outputs[1]))}; expected [1, 32, h, w]")
        nm = protos.shape[0]
    res = Result("instances", t.img_w, t.img_h, classes)
    if meta.get("boxes") == "xyxy-score-class":
        a = np.asarray(outputs[0])
        a = a[0] if a.ndim == 3 else a
        if a.ndim != 2 or a.shape[1] != 6 + nm:
            raise ValueError(f"expected rows of x0, y0, x1, y1, score, class, got shape {list(np.shape(outputs[0]))}")
        boxes, scores, cls = a[:, :4].astype(np.float64), a[:, 4].astype(np.float64), a[:, 5].astype(np.int64)
        coef = a[:, 6:] if nm else None
        sel = scores >= th["score"]
        boxes, scores, cls = boxes[sel], scores[sel], cls[sel]
        coef = coef[sel] if coef is not None else None
        keep = np.argsort(-scores)[: th.get("max_detections", 300)]
    else:
        a = yolo_table(outputs[0], nc, nm, meta.get("objectness", False))
        off = 5 if meta.get("objectness") else 4
        cls_scores = a[:, off:off + nc].astype(np.float64)
        if meta.get("objectness"):
            cls_scores = cls_scores * a[:, 4:5]
        cls = cls_scores.argmax(1) if nc else np.zeros(len(a), np.int64)
        scores = cls_scores[np.arange(len(a)), cls] if nc else np.zeros(len(a))
        sel = scores >= th["score"]
        if sel.sum() > 30000:
            sel = np.zeros_like(sel)
            sel[np.argsort(-scores)[:30000]] = True
        xywh = a[sel, :4].astype(np.float64)
        scores, cls = scores[sel], cls[sel]
        coef = a[sel, off + nc:off + nc + nm] if nm else None
        boxes = np.stack([xywh[:, 0] - xywh[:, 2] / 2, xywh[:, 1] - xywh[:, 3] / 2,
                          xywh[:, 0] + xywh[:, 2] / 2, xywh[:, 1] + xywh[:, 3] / 2], 1) if len(xywh) else np.zeros((0, 4))
        iou = th.get("nms_iou")
        keep = nms(boxes, scores, iou, cls, th.get("max_detections", 300)) if iou is not None else \
            np.argsort(-scores)[: th.get("max_detections", 300)]
    img_boxes = t.boxes_to_image(boxes[keep]) if len(keep) else np.zeros((0, 4))
    eps = _eps(t.img_w, t.img_h)
    if nm and len(keep):
        mh, mw = protos.shape[1:]
        r = mw / t.in_w
        flat = protos.reshape(nm, -1).astype(np.float32)
        masks = sigmoid(coef[keep].astype(np.float32) @ flat).reshape(-1, mh, mw)
    for j, k in enumerate(keep):
        b = img_boxes[j]
        inst = Instance(int(cls[k]), class_name(classes, int(cls[k])), float(scores[k]), b.tolist())
        if b[2] - b[0] < 1 or b[3] - b[1] < 1:
            continue
        if nm:
            x0, y0, local = box_mask(masks[j], t, b, r)
            m = local > th.get("mask", 0.5)
            inst.mask = (x0, y0, m)
            inst.area_px = int(m.sum())
            inst.polygon = outline(m, x0, y0, eps)
            if not inst.area_px:
                continue
        else:
            inst.area_px = int(round((b[2] - b[0]) * (b[3] - b[1])))
            inst.polygon = [[int(round(b[0])), int(round(b[1]))], [int(round(b[2])), int(round(b[1]))],
                            [int(round(b[2])), int(round(b[3]))], [int(round(b[0])), int(round(b[3]))]]
        res.instances.append(inst)
    return finish_instances(res, classes, th.get("min_area_px", 0))


# -- maskrcnn (torchvision) ---------------------------------------------------------------------

def pick_maskrcnn(outputs: List[np.ndarray], names: List[str]) -> Dict[str, np.ndarray]:
    """boxes / labels / scores / masks, by name if the outputs are named so, else by shape."""
    got: Dict[str, np.ndarray] = {}
    for n, o in zip(names, outputs):
        ln = n.lower()
        for k in ("boxes", "labels", "scores", "masks"):
            if k in ln and k not in got:
                got[k] = np.asarray(o)
    if len(got) < 3:
        got = {}
        for o in outputs:
            o = np.asarray(o)
            if o.ndim == 2 and o.shape[-1] == 4 and "boxes" not in got:
                got["boxes"] = o
            elif o.ndim == 1 and np.issubdtype(o.dtype, np.integer) and "labels" not in got:
                got["labels"] = o
            elif o.ndim == 1 and "scores" not in got:
                got["scores"] = o
            elif o.ndim == 4 and "masks" not in got:
                got["masks"] = o
    missing = [k for k in ("boxes", "labels", "scores") if k not in got]
    if missing:
        raise ValueError("the model's outputs do not include " + " and ".join(missing) + " (torchvision Mask R-CNN gives "
                         "boxes, labels, scores and masks)")
    return got


def decode_maskrcnn(outputs: List[np.ndarray], names: List[str], t: Transform, meta: dict) -> Result:
    classes = meta["classes"]
    th = meta["thresholds"]
    g = pick_maskrcnn(outputs, names)
    boxes = g["boxes"].reshape(-1, 4).astype(np.float64)
    scores = g["scores"].reshape(-1).astype(np.float64)
    labels = g["labels"].reshape(-1).astype(np.int64) - int(meta.get("first_label", 1))
    masks = g.get("masks")
    sel = scores >= th["score"]
    idx = np.nonzero(sel)[0]
    if th.get("nms_iou") is not None and len(idx):
        idx = idx[nms(boxes[idx], scores[idx], th["nms_iou"], labels[idx], th.get("max_detections", 300))]
    else:
        idx = idx[np.argsort(-scores[idx], kind="stable")][: th.get("max_detections", 300)]
    res = Result("instances", t.img_w, t.img_h, classes)
    eps = _eps(t.img_w, t.img_h)
    img_boxes = t.boxes_to_image(boxes[idx]) if len(idx) else np.zeros((0, 4))
    for j, k in enumerate(idx):
        b = img_boxes[j]
        if b[2] - b[0] < 1 or b[3] - b[1] < 1:
            continue
        inst = Instance(int(labels[k]), class_name(classes, int(labels[k])), float(scores[k]), b.tolist())
        if masks is not None:
            mk = masks[k]
            mk = mk[0] if mk.ndim == 3 else mk
            r = mk.shape[1] / t.in_w
            x0, y0, local = box_mask(mk, t, b, r)
            m = local > th.get("mask", 0.5)
            inst.mask = (x0, y0, m)
            inst.area_px = int(m.sum())
            inst.polygon = outline(m, x0, y0, eps)
            if not inst.area_px:
                continue
        else:
            inst.area_px = int(round((b[2] - b[0]) * (b[3] - b[1])))
            inst.polygon = [[int(round(b[0])), int(round(b[1]))], [int(round(b[2])), int(round(b[1]))],
                            [int(round(b[2])), int(round(b[3]))], [int(round(b[0])), int(round(b[3]))]]
        res.instances.append(inst)
    return finish_instances(res, classes, th.get("min_area_px", 0))


# -- segmentation -------------------------------------------------------------------------------

def label_map_of(out: np.ndarray, meta: dict) -> np.ndarray:
    """Per-pixel scores [1, C, h, w] (or a ready label map [1, h, w]) -> class number per pixel [h, w]."""
    a = np.asarray(out)
    nhwc = meta["input"].get("layout") == "NHWC"
    if a.ndim == 4:
        a = a[0]
        if nhwc and a.shape[-1] <= 1024 and a.shape[-1] < a.shape[0]:
            a = a.transpose(2, 0, 1)
    elif a.ndim == 3 and np.issubdtype(a.dtype, np.integer):
        return a[0].astype(np.int32)
    elif a.ndim == 2:
        return a.astype(np.int32)
    if a.ndim != 3:
        raise ValueError(f"expected per-pixel scores [1, C, H, W], got shape {list(np.shape(out))}")
    if a.shape[0] == 1:
        p = a[0]
        if p.min() < 0 or p.max() > 1:
            p = sigmoid(p)
        nc = len(meta["classes"])
        fg = 1 if nc >= 2 else 0
        lab = np.full(p.shape, -1 if nc < 2 else 0, np.int32)
        lab[p > meta["thresholds"].get("mask", 0.5)] = fg
        return lab
    return a.argmax(0).astype(np.int32)


def decode_segmentation(outputs: List[np.ndarray], t: Transform, meta: dict) -> Result:
    classes = meta["classes"]
    lab = label_map_of(outputs[0], meta)
    oh, ow = lab.shape
    if lab.max(initial=0) >= max(1, len(classes)) and len(classes) > 1:
        raise ValueError(f"the model gives {int(lab.max()) + 1} or more classes but model.json lists {len(classes)}")
    rx, ry = ow / t.in_w, oh / t.in_h
    x0, y0 = int(round(t.px * rx)), int(round(t.py * ry))
    x1 = int(round((t.px + t.img_w * t.sx) * rx))
    y1 = int(round((t.py + t.img_h * t.sy) * ry))
    crop = lab[max(0, y0):max(y0 + 1, y1), max(0, x0):max(x0 + 1, x1)]
    full = cv2.resize((crop + 1).astype(np.uint8 if len(classes) < 255 else np.uint16), (t.img_w, t.img_h),
                      interpolation=cv2.INTER_NEAREST).astype(np.int32) - 1   # -1: "nothing" (one-class masks)
    res = Result("segmentation", t.img_w, t.img_h, classes)
    bg = meta.get("background_class")
    counts = np.bincount((full + 1).ravel(), minlength=len(classes) + 1)
    small_scale = max(1.0, max(t.img_w, t.img_h) / 1024)
    small = cv2.resize((full + 1).astype(np.uint8 if len(classes) < 255 else np.uint16),
                       (max(1, int(t.img_w / small_scale)), max(1, int(t.img_h / small_scale))),
                       interpolation=cv2.INTER_NEAREST).astype(np.int32) - 1 if small_scale > 1 else full
    min_area = max(16.0, float(meta["thresholds"].get("min_area_px", 0)))
    eps = _eps(t.img_w, t.img_h) / small_scale
    for k, name in enumerate(classes):
        if k == bg:
            continue
        res.class_areas[name] = int(counts[k + 1])
        m = (small == k).astype(np.uint8)
        n, _cc, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        areas = stats[1:, cv2.CC_STAT_AREA] * small_scale * small_scale
        res.counts[name] = int((areas >= min_area).sum())
        polys = []
        if m.any():
            cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cs = sorted(cs, key=cv2.contourArea, reverse=True)[:300]
            for c in cs:
                if cv2.contourArea(c) * small_scale ** 2 < min_area:
                    break
                c = cv2.approxPolyDP(c, eps, True)
                polys.append([[int(round(p[0][0] * small_scale)), int(round(p[0][1] * small_scale))] for p in c])
        res.class_polygons[name] = polys
    res.label_map = full
    return res


# -- classify -----------------------------------------------------------------------------------

def decode_classify(outputs: List[np.ndarray], t: Transform, meta: dict) -> Result:
    classes = meta["classes"]
    a = np.asarray(outputs[0], dtype=np.float64).reshape(-1)
    if len(a) != len(classes):
        raise ValueError(f"the model gives {len(a)} scores but model.json lists {len(classes)} classes")
    if meta.get("multi_label"):
        p = a if (a.min() >= 0 and a.max() <= 1) else sigmoid(a)
    else:
        p = a if looks_like_probabilities(a, 0) else softmax(a)
    res = Result("classification", t.img_w, t.img_h, classes)
    res.probabilities = {c: float(v) for c, v in zip(classes, p)}
    top = res.top
    res.counts = {c: int(c == top["class"]) for c in classes}
    return res


def decode(reader: str, outputs: List[np.ndarray], names: List[str], t: Transform, meta: dict) -> Result:
    if reader == "yolo-detect":
        return decode_yolo(outputs, t, meta, segment=False)
    if reader == "yolo-segment":
        if len(outputs) < 2:
            raise ValueError("a YOLO segment model gives two outputs (detections and mask prototypes)")
        return decode_yolo(outputs, t, meta, segment=True)
    if reader == "maskrcnn":
        return decode_maskrcnn(outputs, names, t, meta)
    if reader == "segmentation":
        return decode_segmentation(outputs, t, meta)
    if reader == "classify":
        return decode_classify(outputs, t, meta)
    raise ValueError(f"unknown reader {reader}")
