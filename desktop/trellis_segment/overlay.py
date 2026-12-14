"""QC overlays (masks + IDs on a downscaled frame) and an optional overlay timelapse."""
from __future__ import annotations

import colorsys
from pathlib import Path
from typing import List, Optional, Sequence

import cv2
import numpy as np


def label_color(label: int) -> tuple:
    """Stable, well-spread BGR colour for a numeric label (same formula as the dashboard)."""
    hue = (label * 0.6180339887) % 1.0
    r, g, b = colorsys.hsv_to_rgb(hue, 0.85, 1.0)
    return (int(b * 255), int(g * 255), int(r * 255))


def render_overlay(image_bgr: np.ndarray, lab: np.ndarray, plants: Sequence[dict], layout=None,
                   width: int = 1600, alpha: float = 0.45, title: str = "") -> np.ndarray:
    H, W = image_bgr.shape[:2]
    f = min(1.0, width / float(W))
    size = (max(1, round(W * f)), max(1, round(H * f)))
    img = cv2.resize(image_bgr, size, interpolation=cv2.INTER_AREA) if f < 1 else image_bgr.copy()
    small = cv2.resize(lab, size, interpolation=cv2.INTER_NEAREST) if f < 1 else lab
    lut = np.zeros((int(small.max()) + 1 if small.size else 1, 3), np.uint8)
    for p in plants:
        if p["label"] < len(lut):
            lut[p["label"]] = label_color(p["label"])
    col = lut[small]
    m = small > 0
    img[m] = (img[m] * (1 - alpha) + col[m] * alpha).astype(np.uint8)
    lw = max(1, round(size[0] / 800))
    if layout is not None and getattr(layout, "H", None) is not None:
        for a, b in layout.grid_lines():
            cv2.line(img, (int(a[0] * f), int(a[1] * f)), (int(b[0] * f), int(b[1] * f)), (255, 255, 255), lw,
                     cv2.LINE_AA)
    fs = max(0.4, size[0] / 2400)
    for p in plants:
        lv = p["label"]
        mm = (small == lv).astype(np.uint8)
        cnts, _h = cv2.findContours(mm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        flagged = any(x.startswith(("merged", "touching")) for x in p.get("flags") or [])
        cv2.drawContours(img, cnts, -1, (0, 0, 255) if flagged else label_color(lv), lw + (1 if flagged else 0),
                         cv2.LINE_AA)
        cx, cy = p["centroid"]
        txt = p["plant_id"]
        org = (int(cx * f) - int(len(txt) * 5 * fs), int(cy * f) + int(5 * fs))
        cv2.putText(img, txt, org, cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 0, 0), lw + 2, cv2.LINE_AA)
        cv2.putText(img, txt, org, cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 255), lw, cv2.LINE_AA)
    if title:
        cv2.putText(img, title, (10, int(30 * fs) + 10), cv2.FONT_HERSHEY_SIMPLEX, fs * 1.1, (0, 0, 0), lw + 2,
                    cv2.LINE_AA)
        cv2.putText(img, title, (10, int(30 * fs) + 10), cv2.FONT_HERSHEY_SIMPLEX, fs * 1.1, (255, 255, 255), lw,
                    cv2.LINE_AA)
    return img


def encode_timelapse(paths: List[Path], out: Path, fps: float = 12.0, codec: str = "h264", crf: int = 23) -> int:
    """Encode overlay JPEGs (time order) to MP4 with the renderer's ffmpeg (imageio-ffmpeg)."""
    from trellis_render.encode import PipeEncoder
    paths = [p for p in paths if p.is_file()]
    if not paths:
        return 0
    first = cv2.imdecode(np.fromfile(str(paths[0]), np.uint8), cv2.IMREAD_COLOR)
    h, w = first.shape[:2]
    w2, h2 = w - w % 2, h - h % 2
    out.parent.mkdir(parents=True, exist_ok=True)
    enc = PipeEncoder(out, (w2, h2), fps, fps, codec, crf, comment="trellis_segment overlay timelapse")
    try:
        for p in paths:
            img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            if img.shape[:2] != (h2, w2):
                img = cv2.resize(img, (w2, h2), interpolation=cv2.INTER_AREA)
            enc.write(img)
    finally:
        enc.close()
    return enc.count
