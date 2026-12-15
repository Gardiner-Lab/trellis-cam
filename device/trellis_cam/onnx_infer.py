# VENDORED COPY - do not edit here. Source: desktop/trellis_pots/onnx_infer.py (ONNX pot detector;
# PotDetector(model_path, input_size=640, threads=N).detect(image_bgr) -> [{bbox, score}]; numpy +
# Pillow + onnxruntime only). The device cannot import desktop/, so trellis_cam.pots (backend
# "onnx") uses this copy. Refresh after changing the source (tests/test_device_pots_onnx.py checks
# they are identical):
#   .venv/bin/python -c "import tests.test_device_pots_onnx as t; t.vendor_onnx_infer()"
# --- end of vendoring header ---
"""Standalone ONNX pot detector: letterbox pre-processing, model run, numpy NMS.

Imports only numpy, Pillow and (lazily) onnxruntime -- no PyTorch, no OpenCV -- so this single file
runs on the Raspberry Pi (vendored as device/trellis_cam/onnx_infer.py):

    from onnx_infer import PotDetector
    det = PotDetector("pots.onnx", input_size=640, threads=4)
    pots = det.detect(image_bgr)   # HxWx3 uint8 BGR ndarray (OpenCV order), a PIL image or a path
    # -> [{"bbox": [x1, y1, x2, y2], "score": 0.97}, ...] in pixels of the image passed in, best first
    det.model_version              # e.g. "pots-classical-v1" (from the ONNX metadata) or None
    boxes, scores = det.detect_arrays(image_bgr)   # same, as (N, 4) / (N,) float32 arrays

Numpy arrays are always taken as BGR (like cv2.imread / the device's frames); PIL images and
paths are read as RGB. The model itself is fed RGB.

Model contract (written by trellis_pots.export):
    input  "images": float32 (1, 3, S, S), RGB, values 0..1, letterboxed (S = 640 by default;
                     the image is scaled so its long side is S, centred, padded with grey 114)
    output "dets":   float32 (1, N, 5) = x1, y1, x2, y2, score, in letterboxed input pixels
                     (N = (S/8)^2 + (S/16)^2 + (S/32)^2 = 8400 at 640). No NMS in the graph.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

PAD_VALUE = 114


def load_rgb(image) -> Image.Image:
    """Path / PIL image / HxWx3 BGR uint8 array (OpenCV order) -> PIL RGB image."""
    if isinstance(image, (str, Path)):
        image = Image.open(image)
    elif isinstance(image, np.ndarray):
        if image.ndim == 2:
            image = Image.fromarray(image)
        else:
            image = Image.fromarray(np.ascontiguousarray(image[..., 2::-1]))  # BGR(A) -> RGB
    return image.convert("RGB")


def letterbox(image, size: int = 640):
    """Scale so the long side is `size`, centre on a size x size grey canvas.

    Returns (chw float32 0..1 array, scale, (pad_x, pad_y)). Original coords = (box - pad) / scale.
    """
    im = load_rgb(image)
    w, h = im.size
    scale = size / max(w, h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    if (nw, nh) != (w, h):
        im = im.resize((nw, nh), Image.BILINEAR)
    pad_x, pad_y = (size - nw) // 2, (size - nh) // 2
    canvas = np.full((size, size, 3), PAD_VALUE, np.uint8)
    canvas[pad_y:pad_y + nh, pad_x:pad_x + nw] = np.asarray(im)
    chw = canvas.transpose(2, 0, 1).astype(np.float32) / 255.0
    return chw, scale, (pad_x, pad_y)


def nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float) -> np.ndarray:
    """Greedy NMS. boxes (N, 4) xyxy, scores (N,). Returns kept indices, best first."""
    order = scores.argsort()[::-1]
    areas = (boxes[:, 2] - boxes[:, 0]).clip(0) * (boxes[:, 3] - boxes[:, 1]).clip(0)
    keep = []
    while order.size:
        i = order[0]
        keep.append(i)
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = (xx2 - xx1).clip(0) * (yy2 - yy1).clip(0)
        iou = inter / (areas[i] + areas[rest] - inter + 1e-9)
        order = rest[iou <= iou_thr]
    return np.asarray(keep, dtype=np.int64)


def postprocess(dets: np.ndarray, scale: float, pad, orig_wh, conf: float = 0.5,
                iou: float = 0.5, max_det: int = 300):
    """Raw (N, 5) model output -> (boxes in original pixels, scores) after threshold + NMS."""
    dets = dets[dets[:, 4] >= conf]
    if not len(dets):
        return np.zeros((0, 4), np.float32), np.zeros((0,), np.float32)
    if len(dets) > 1000:  # pre-NMS top-k keeps NMS cheap at very low thresholds
        dets = dets[np.argpartition(-dets[:, 4], 1000)[:1000]]
    keep = nms(dets[:, :4], dets[:, 4], iou)[:max_det]
    dets = dets[keep]
    boxes = dets[:, :4].copy()
    boxes[:, [0, 2]] = (boxes[:, [0, 2]] - pad[0]) / scale
    boxes[:, [1, 3]] = (boxes[:, [1, 3]] - pad[1]) / scale
    w, h = orig_wh
    boxes[:, [0, 2]] = boxes[:, [0, 2]].clip(0, w)
    boxes[:, [1, 3]] = boxes[:, [1, 3]].clip(0, h)
    return boxes.astype(np.float32), dets[:, 4].astype(np.float32)


class PotDetector:
    """ONNX pot detector. ``detect(image)`` -> list of {"bbox": [x1, y1, x2, y2], "score": float}."""

    def __init__(self, model_path, input_size: int = 640, threads: int = 4, conf: float = 0.5,
                 iou: float = 0.5):
        import onnxruntime as ort  # lazy: importing this module must not need onnxruntime

        so = ort.SessionOptions()
        so.intra_op_num_threads = int(threads)
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # No arena / memory pattern: ~30-40 MB lower peak RSS on the 1 GB Pi, negligible slowdown.
        so.enable_cpu_mem_arena = False
        so.enable_mem_pattern = False
        self.session = ort.InferenceSession(str(model_path), so, providers=["CPUExecutionProvider"])
        inp = self.session.get_inputs()[0]
        self.input_name = inp.name
        fixed = inp.shape[-1]
        self.imgsz = int(fixed) if isinstance(fixed, int) else int(input_size)
        if self.imgsz != int(input_size):
            raise ValueError(f"{model_path} expects {self.imgsz} px input, not input_size={input_size}")
        props = self.session.get_modelmeta().custom_metadata_map
        self.meta = {k: _maybe_json(v) for k, v in props.items()}
        self.meta.setdefault("model_file", Path(model_path).name)
        v = self.meta.get("version")
        self.model_version = str(v) if v else None
        self.conf, self.iou = conf, iou

    def run_raw(self, chw: np.ndarray) -> np.ndarray:
        """(3, S, S) float32 -> raw (N, 5) model output (letterboxed pixels, no NMS)."""
        return self.session.run(None, {self.input_name: chw[None]})[0][0]

    def detect_arrays(self, image, conf: float | None = None, iou: float | None = None):
        """-> (boxes (N, 4) float32 x1, y1, x2, y2 in image pixels, scores (N,) float32), best first."""
        im = load_rgb(image)
        chw, scale, pad = letterbox(im, self.imgsz)
        raw = self.run_raw(chw)
        return postprocess(raw, scale, pad, im.size, self.conf if conf is None else conf,
                           self.iou if iou is None else iou)

    def detect(self, image, conf: float | None = None, iou: float | None = None):
        """-> [{"bbox": [x1, y1, x2, y2], "score": float}, ...] in pixels of ``image``, best first."""
        boxes, scores = self.detect_arrays(image, conf, iou)
        return [{"bbox": [float(v) for v in b], "score": float(s)} for b, s in zip(boxes, scores)]

    __call__ = detect


def _maybe_json(v: str):
    try:
        return json.loads(v)
    except (ValueError, TypeError):
        return v


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Detect pots in images with an exported ONNX model.")
    ap.add_argument("model")
    ap.add_argument("images", nargs="+")
    ap.add_argument("--conf", type=float, default=0.5)
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()
    det = PotDetector(a.model, threads=a.threads, conf=a.conf)
    for p in a.images:
        b, s = det.detect_arrays(p)
        print(json.dumps({"image": p, "n": len(b),
                          "boxes": [[round(float(x), 1) for x in bb] + [round(float(sc), 3)]
                                    for bb, sc in zip(b, s)]}))
