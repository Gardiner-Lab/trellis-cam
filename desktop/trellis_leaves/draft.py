"""Draft leaf outlines with SAM 3.1, to correct in CVAT instead of tracing from scratch.

Run in the ``act3d-sam3`` conda env (as trellis_pots/sam_label.py):

    ~/miniconda3/envs/act3d-sam3/bin/python -W ignore desktop/trellis_leaves/draft.py OUT

OUT is the dataset folder of batches.py. Each crop is enlarged to SAM's input size and prompted
with "leaf"; every mask above --thr becomes one polygon. Writes OUT/drafts.json:
    {"<crop file>": [{"points": [x, y, ...], "score": s}, ...]}   (px of the crop)
Load the drafts with:  cvat_tasks.py OUT --drafts
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "trellis_pots"))

WORK = 1008  # SAM 3 input side


def dedupe(dets: list, iou_thr: float = 0.5, contain_thr: float = 0.8) -> list:
    """Keep the higher-scoring of two masks that overlap or where one mostly covers the other."""
    kept = []
    for s, m in sorted(dets, key=lambda d: -d[0]):
        a = m.sum()
        for _, k in kept:
            inter = (m & k).sum()
            if inter / max(a + k.sum() - inter, 1) >= iou_thr or inter / max(min(a, k.sum()), 1) >= contain_thr:
                break
        else:
            kept.append((s, m))
    return kept


def polygon(mask: np.ndarray, scale: float, eps: float = 0.35) -> list:
    """Largest outline of a mask as a flat [x, y, ...] list in crop px (mask is at WORK px)."""
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return []
    c = max(cs, key=cv2.contourArea)
    c = cv2.approxPolyDP(c, eps / scale, True).reshape(-1, 2) * scale
    return [round(float(v), 2) for v in c.reshape(-1)] if len(c) >= 3 else []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--prompt", default="leaf")
    ap.add_argument("--thr", type=float, default=0.4)
    ap.add_argument("--min-area", type=float, default=12.0, help="smallest leaf, px^2 of the crop")
    ap.add_argument("--device", default="mps")
    a = ap.parse_args(argv)
    import sam_label as SL
    files = sorted(a.out.glob("*/batch_*/*.jpg"))
    if not files:
        raise SystemExit(f"no crops under {a.out}")
    proc = SL.load_processor(a.device, a.thr)
    drafts, n = {}, 0
    for i, f in enumerate(files, 1):
        bgr = cv2.imread(str(f))
        scale = bgr.shape[1] / WORK
        rgb = cv2.cvtColor(cv2.resize(bgr, (WORK, WORK), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB)
        dets, _ = SL.run_batch(proc, [rgb], [a.prompt], 1.0, tray_prompt="")[0]
        dets = [(s, m.astype(bool)) for _, s, m in dets if s >= a.thr and m.sum() * scale * scale >= a.min_area]
        shapes = []
        for s, m in dedupe(dets):
            pts = polygon(m, scale)
            if pts:
                shapes.append({"points": pts, "score": round(s, 3)})
        drafts[f.name] = shapes
        n += len(shapes)
        if i % 40 == 0 or i == len(files):
            print(f"{i}/{len(files)} crops, {n} leaves", flush=True)
    (a.out / "drafts.json").write_text(json.dumps(drafts))
    empty = sum(not v for v in drafts.values())
    print(f"wrote {a.out / 'drafts.json'}: {n} leaves on {len(files) - empty} crops, {empty} crops without a draft")


if __name__ == "__main__":
    main()
