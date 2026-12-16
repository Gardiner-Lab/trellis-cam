"""Pot labels from SAM 3.1 (text-prompted), as a YOLO dataset for the tiny pot detector.

Run in the ``act3d-sam3`` conda env (SAM 3 code + Mac patches, see ACT3d/sam/README.md):

    ~/miniconda3/envs/act3d-sam3/bin/python -W ignore desktop/trellis_pots/sam_label.py \
        /Volumes/Lourdes-1/DCIM/TIMELAPSE/001_0004 ../trellis-cam-data/pots_sam --n 600

SRC is a camera timelapse folder (TIMELAPSE_NNNN.JPG) or any folder of images (searched
recursively, e.g. the images/ of an earlier run; ``--n 0`` = every image).

Frames: ``idx = np.unique(np.linspace(1, last, n).round())`` (same as the classical labeller);
index > 3020 is val, the rest train. Night frames (mean grey < --dark) are skipped: no image or
label is written, they are listed in boxes_sam.json info.skipped_dark.

Per frame: one image encoding, then each text prompt (default "plant pot", "pot with soil") at score >= --thr.
Post-processing (the prompt alone also returns the seed trays on the side shelves, the metal
trays and duplicates):
  * masks are opened and split into connected parts (SAM sometimes joins two neighbouring pots
    through a thin bridge); each part is a candidate;
  * shape, on the part's minimum-area (rotated) rectangle, so pots standing at an angle to the
    frame pass too: aspect 0.65-1.55, mask fill of the rectangle >= 0.6;
  * pot must not touch the frame border (the side-shelf seed trays are cut by the frame edge);
  * pot centre must lie inside a "metal tray" detection (score >= --tray-thr), when any is found
    (skipped when under half of the candidates would pass: then the trays were missed);
  * size, taken from the scene (no camera-height prior): side within --size-tol (0.7-1.4) x the
    score-weighted median side of the candidates left. ``--side-frac 0.045 0.11`` gives the old
    fixed prior (side as a fraction of the frame width) instead;
  * greedy NMS on masks (IoU > 0.5 or 70 % contained -> keep the higher score).
Small pots (``--tile auto``, default): when the pot side is below 4.5 % of the frame's long side
(under ~45 px of SAM's 1008 px input, where its scores and recall drop), the pot prompts are run
again on overlapping tiles and the union is filtered. Frames with bigger pots cost nothing extra.
All pixel constants scale with the frame width, so 1280 px copies give the same result as 4K.

Output (OUT):
  images/{train,val}/fNNNN.jpg   long side 1280
  labels/{train,val}/fNNNN.txt   "0 cx cy w h" (normalised)
  masks/fNNNN.png                full-res instance map (0 bg, k = k-th box in boxes_sam.json)
  preview/                       ~20 overlays
  boxes_sam.json                 frame -> full-res boxes [x0,y0,x1,y1] + scores + run info
  data.yaml
  compare_sam_vs_classical.csv + compare/  when OUT/../pots/boxes_classical.json (or --classical)
                                 exists; ``--compare-only`` redoes just that step. Classical boxes
                                 are scaled to the SAM frame size when the two differ (--classical-width).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import threading
import time
import queue
import warnings
from pathlib import Path

import cv2
import numpy as np

CKPT = Path("/Users/Gardi004/Documents/ACT3d/models/sam3.1/sam3.1_multiplex.pt")
VAL_FROM = 3021
LONG_SIDE = 1280
TRAY_PROMPT = "metal tray"
SIDE_FRAC = (0.045, 0.11)      # pot side length as a fraction of the frame width
ASPECT = (0.65, 1.55)
MIN_FILL = 0.6
BORDER_PX = 8                  # at 3840 px width; scaled with the frame
SIDE_LIMITS = (0.012, 0.35)    # scene-derived size (default): absolute bounds, fraction of the width
SIZE_TOL = (0.7, 1.4)          # ... and allowed side relative to the scene's median pot side
TILE_BELOW = 0.045             # --tile auto: tile when the pot side is below this fraction of the long side
TILE_TARGET = 0.075            # ... so that it becomes about this fraction of a tile
TILE_MAX = 4
TRAY_MIN_INSIDE = 0.5          # tray gate is skipped when fewer than this share of the candidates pass it
TILE_FLOOR = 0.25              # weakest score used to estimate the pot size for --tile auto


def frame_indices(n: int, last: int = 3775) -> np.ndarray:
    return np.unique(np.linspace(1, last, n).round().astype(int))


def split_of(i: int) -> str:
    return "val" if i >= VAL_FROM else "train"


# ----------------------------------------------------------------------------- model

def load_processor(device: str, floor: float):
    os.environ["SAM3_DEVICE"] = device          # read by the ACT3d Mac patches
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    warnings.filterwarnings("ignore")
    from sam3.model_builder import build_sam3_image_model
    from sam3.model.sam3_image_processor import Sam3Processor
    model = build_sam3_image_model(device=device, checkpoint_path=str(CKPT),
                                   load_from_HF=False).to(device).eval()
    return Sam3Processor(model, device=device, confidence_threshold=floor)


def _find_stage(k: int, device: str):
    import torch
    from sam3.model.data_misc import FindStage
    t = lambda v: torch.tensor([v], device=device, dtype=torch.long)
    return FindStage(img_ids=t(k), text_ids=t(0), input_boxes=None, input_boxes_mask=None,
                     input_boxes_label=None, input_points=None, input_points_mask=None)


def run_batch(proc, rgbs, prompts, tray_thr, tray_prompt=None):
    """One backbone pass for the batch (all images the same size), then each prompt per image (the
    image is picked from the batched features with FindStage.img_ids). Returns per image: list of
    (prompt, score, mask bool HxW) for the pot prompts and a list of (score, box) trays
    (``tray_prompt=""`` skips the tray prompt)."""
    import torch
    from PIL import Image
    tray_prompt = TRAY_PROMPT if tray_prompt is None else tray_prompt
    pils = [Image.fromarray(x) for x in rgbs]
    state = proc.set_image_batch(pils)
    state["original_height"], state["original_width"] = pils[0].height, pils[0].width
    out = []
    for k in range(len(pils)):
        proc.find_stage = _find_stage(k, proc.device)
        dets, trays = [], []
        for p in prompts:
            o = proc.set_text_prompt(prompt=p, state=state)
            s = o["scores"].float().cpu().numpy()
            if len(s):
                m = o["masks"][:, 0].cpu().numpy()
                dets += [(p, float(s[j]), m[j]) for j in range(len(s))]
        if tray_prompt:
            o = proc.set_text_prompt(prompt=tray_prompt, state=state)
            s, b = o["scores"].float().cpu().numpy(), o["boxes"].float().cpu().numpy()
            trays = [(float(s[j]), b[j].tolist()) for j in range(len(s)) if s[j] >= tray_thr]
        out.append((dets, trays))
    del state
    if proc.device == "mps":
        torch.mps.empty_cache()
    return out


# ----------------------------------------------------------------------------- tiling (small pots)

def tile_boxes(W: int, H: int, cols: int, rows: int, overlap_px: float):
    """cols x rows equal-sized tiles (x0, y0, x1, y1) covering W x H; neighbours overlap by at
    least ``overlap_px`` (a pot cut by one tile's edge is whole in the next tile)."""
    tw = W if cols == 1 else min(W, int(np.ceil(W / cols + overlap_px)))
    th = H if rows == 1 else min(H, int(np.ceil(H / rows + overlap_px)))
    xs = [0] if cols == 1 else [int(round(c * (W - tw) / (cols - 1))) for c in range(cols)]
    ys = [0] if rows == 1 else [int(round(r * (H - th) / (rows - 1))) for r in range(rows)]
    return [(x, y, x + tw, y + th) for y in ys for x in xs]


def plan_tiles(side: float, W: int, H: int, below: float = TILE_BELOW, target: float = TILE_TARGET):
    """(cols, rows) so that a pot of ``side`` px is about ``target`` of a tile's long side; (1, 1)
    when the pot is already >= ``below`` of the frame's long side (SAM squeezes every input to
    1008 x 1008, so a pot of 4 % of the long side has only ~40 px there)."""
    L = max(W, H)
    if not side or side / L >= below:
        return 1, 1
    n = int(min(TILE_MAX, np.ceil(target * L / side)))      # tiles along the long side
    m = int(max(1, min(TILE_MAX, round(n * min(W, H) / L))))  # near-square tiles
    return (n, m) if W >= H else (m, n)


def run_tiles(proc, rgb, prompts, tiles, batch=4):
    """Pot prompts on each tile of one frame. Returns dets (prompt, score, mask, (x0, y0)) with
    tile-sized masks and their offset; detections touching an inner tile edge are dropped (the
    overlapping neighbour tile has them whole)."""
    H, W = rgb.shape[:2]
    dets = []
    for b in range(0, len(tiles), batch):
        chunk = tiles[b:b + batch]
        res = run_batch(proc, [np.ascontiguousarray(rgb[y0:y1, x0:x1]) for x0, y0, x1, y1 in chunk], prompts, 1.0, "")
        for (x0, y0, x1, y1), (td, _) in zip(chunk, res):
            for p, s, m in td:
                ys, xs = np.nonzero(m)
                if not len(xs):
                    continue
                e = 2
                if (xs.min() <= e and x0 > 0) or (ys.min() <= e and y0 > 0) or \
                        (xs.max() >= x1 - x0 - 1 - e and x1 < W) or (ys.max() >= y1 - y0 - 1 - e and y1 < H):
                    continue
                dets.append((p, s, m, (x0, y0)))
    return dets


# ----------------------------------------------------------------------------- post-processing

def box_iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    aa, ab = (a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])
    return i / max(1e-9, aa + ab - i)


def _contain(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1e-9, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def split_parts(m: np.ndarray, min_area: float, f: int = 4, k: int = 5):
    """SAM sometimes returns one mask spanning two neighbouring pots joined by a thin bridge, or
    with a stray blob. Open the mask (k x k at 1/f resolution, i.e. bridges < ~k*f px wide
    break), split it into connected parts and return each part (>= min_area px at full
    resolution) as its own full-resolution mask."""
    f = max(1, min(f, min(m.shape) // 8))
    small = cv2.resize(m.astype(np.uint8), (max(1, m.shape[1] // f), max(1, m.shape[0] // f)), interpolation=cv2.INTER_AREA)
    ker = np.ones((k, k), np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(small, cv2.MORPH_OPEN, ker), connectivity=8)
    parts = []        # always clip to the parts: lone stray pixels vanish at 1/f and are dropped
    for j in range(1, n):
        if st[j, cv2.CC_STAT_AREA] * f * f < min_area:
            continue
        keep = cv2.dilate((lab == j).astype(np.uint8), ker)
        keep = cv2.resize(keep, (m.shape[1], m.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
        parts.append(m & keep)
    return parts


def _open_params(W: int):
    """(f, k) for split_parts: bridges thinner than ~0.5 % of the frame width break, at any image
    size (4 and 5 on a 3840 px frame, the values this was tuned with)."""
    f = max(1, W // 960)
    return f, max(3, int(round(0.0052 * W / f)) | 1)


def mask_overlap(a, b) -> int:
    """Pixels shared by two candidates (dicts with "box" and the mask cropped to that box)."""
    x0, y0 = max(a["box"][0], b["box"][0]), max(a["box"][1], b["box"][1])
    x1, y1 = min(a["box"][2], b["box"][2]), min(a["box"][3], b["box"][3])
    if x1 <= x0 or y1 <= y0:
        return 0
    ma = a["mask"][y0 - a["box"][1]:y1 - a["box"][1], x0 - a["box"][0]:x1 - a["box"][0]]
    mb = b["mask"][y0 - b["box"][1]:y1 - b["box"][1], x0 - b["box"][0]:x1 - b["box"][0]]
    return int(np.count_nonzero(ma & mb))


def candidates(dets, W, H, thr, side_px, rej):
    """Score, split and shape filters. dets: (prompt, score, mask[, (x_off, y_off)]); the mask is
    the whole frame, or a tile at that offset. Returns dicts {box, score, prompt, mask (cropped to
    the box), side, area}. Shape is measured on the mask's minimum-area (rotated) rectangle, so
    pots standing at an angle to the frame pass like upright ones."""
    lo, hi = side_px
    f, k = _open_params(W)
    border = max(2.0, BORDER_PX * W / 3840.0)
    cand = []
    for det in dets:
        p, s, m = det[:3]
        ox, oy = det[3] if len(det) > 3 else (0, 0)
        if s < thr:
            rej["score"] += 1
            continue
        ys, xs = np.nonzero(m)
        if not len(xs):
            rej["size"] += 1
            continue
        pad = f * (k + 1)                                  # work on the mask's own extent only,
        mx0, my0 = int(xs.min()) - pad, int(ys.min()) - pad    # padded so opening acts as on the frame
        sub = np.pad(m[my0 + pad:int(ys.max()) + 1, mx0 + pad:int(xs.max()) + 1], pad)
        for part in split_parts(sub, 0.25 * lo * lo, f, k):
            ys, xs = np.nonzero(part)
            if not len(xs):
                rej["size"] += 1
                continue
            px0, py0, px1, py1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
            part = part[py0:py1, px0:px1]
            area = len(xs)
            cnt, _ = cv2.findContours(part.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            (_, _), (rw, rh), _ = cv2.minAreaRect(np.vstack(cnt))
            rw, rh = rw + 1.0, rh + 1.0                    # contour points are pixel centres
            if not (lo <= min(rw, rh) and max(rw, rh) <= hi):
                rej["size"] += 1
                continue
            if not (ASPECT[0] <= rw / rh <= ASPECT[1]):
                rej["aspect"] += 1
                continue
            if area / (rw * rh) < MIN_FILL:
                rej["fill"] += 1
                continue
            x0, y0, x1, y1 = ox + mx0 + px0, oy + my0 + py0, ox + mx0 + px1, oy + my0 + py1
            if x0 <= border or y0 <= border or x1 >= W - border or y1 >= H - border:
                rej["border"] += 1
                continue
            cand.append({"box": [x0, y0, x1, y1], "score": s, "prompt": p, "mask": part,
                         "side": float(np.sqrt(rw * rh)), "area": area})
    return cand


def consensus_side(cand) -> float:
    """Score-weighted median side of the candidates: the pots of one scene are one size."""
    if not cand:
        return 0.0
    sides = np.array([d["side"] for d in cand])
    w = np.array([d["score"] for d in cand])
    o = np.argsort(sides)
    cw = np.cumsum(w[o])
    return float(sides[o][min(len(o) - 1, np.searchsorted(cw, cw[-1] / 2))])


def filter_pots(dets, trays, W, H, thr, side_frac=None, size_tol=SIZE_TOL):
    """dets: (prompt, score, mask[, (x_off, y_off)]). Returns the kept list of dicts {box, score,
    prompt, mask (cropped to the box), side, area}, a dict of reject counts and the tray boxes used.

    Size: with ``side_frac`` (lo, hi) the pot's sides must lie in that fraction of the frame width
    (the old fixed prior, SIDE_FRAC, fits one camera height). Without it (default) the size is taken
    from the scene: sides within the wide SIDE_LIMITS, then within ``size_tol`` x the score-weighted
    median side of the candidates that passed every other test, so the same settings work at any
    camera height."""
    rej = {"score": 0, "size": 0, "aspect": 0, "fill": 0, "border": 0, "tray": 0, "dup": 0}
    lim = side_frac if side_frac else SIDE_LIMITS
    cand = candidates(dets, W, H, thr, (lim[0] * W, lim[1] * W), rej)
    # trays: only boxes clearly bigger than the pot (fixed prior: than the smallest pot allowed)
    def tray_ok(t, side):
        return (t[2] - t[0]) > side and (t[3] - t[1]) > side
    if side_frac:
        tray_boxes = [b for s, b in trays if tray_ok(b, 2.5 * lim[0] * W)]
    else:
        ref = consensus_side(cand)
        tray_boxes = [b for s, b in trays if tray_ok(b, 1.8 * ref)] if ref else []
    if tray_boxes:
        m = 0.03 * W
        ok = []
        for d in cand:
            cx, cy = (d["box"][0] + d["box"][2]) / 2, (d["box"][1] + d["box"][3]) / 2
            if any(t[0] - m <= cx <= t[2] + m and t[1] - m <= cy <= t[3] + m for t in tray_boxes):
                ok.append(d)
        # the gate is for stragglers beside the trays; when it would drop most candidates it is
        # the tray detection that failed (trays missed, e.g. very small in the frame): skip it
        if len(ok) >= TRAY_MIN_INSIDE * len(cand):
            rej["tray"] += len(cand) - len(ok)
            cand = ok
        else:
            tray_boxes = []
    if not side_frac and cand:
        ref = consensus_side(cand)
        ok = [d for d in cand if size_tol[0] * ref <= d["side"] <= size_tol[1] * ref]
        rej["size"] += len(cand) - len(ok)
        cand = ok
    kept = []
    for d in sorted(cand, key=lambda d: -d["score"]):
        dup = False
        for k in kept:           # duplicates on masks: boxes of pots standing at an angle overlap
            i = mask_overlap(d, k)
            if i and (i / float(d["area"] + k["area"] - i) > 0.5 or i / float(min(d["area"], k["area"])) > 0.7):
                dup = True
                break
        if dup:
            rej["dup"] += 1
            continue
        kept.append(d)
    row = max(1.0, 200.0 * W / 3840.0)
    kept.sort(key=lambda d: (d["box"][1] // row, d["box"][0]))   # roughly row-major
    return kept, rej, tray_boxes


def detect_frame(proc, rgb, dets, trays, a):
    """Filter one frame's full-frame detections; with ``--tile`` also run the pot prompts on tiles
    (always for RxC; for "auto" only when the pots are small in the frame) and filter the union.
    Returns kept, reject counts, tray boxes, (cols, rows) of the tiles used ((1, 1) = none)."""
    H, W = rgb.shape[:2]
    side_frac = tuple(a.side_frac) if a.side_frac else None
    tol = tuple(a.size_tol)
    lim = side_frac or SIDE_LIMITS

    def pot_side(d):
        # from every shape-passing candidate down to TILE_FLOOR: small pots score low on the full
        # frame, and the few confident masks there can be groups of pots
        return consensus_side(candidates(d, W, H, min(a.thr, TILE_FLOOR), (lim[0] * W, lim[1] * W),
                                         {"score": 0, "size": 0, "aspect": 0, "fill": 0, "border": 0}))

    def tiled(grid, overlap):
        return run_tiles(proc, rgb, a.prompts, tile_boxes(W, H, grid[0], grid[1], overlap), a.batch)

    grid, tdets = (1, 1), []
    if a.tile == "auto":
        side = pot_side(dets)
        if side:
            grid = plan_tiles(side, W, H, a.tile_below)
        if grid != (1, 1):
            tdets = tiled(grid, 1.6 * side)
        elif not filter_pots(dets, trays, W, H, a.thr, side_frac, tol)[0]:
            # no pot on the full frame (pots too small to score there, or none at all): look at
            # coarse tiles, then at the tiles their pot size asks for (the finest when still blind)
            L = max(W, H)
            grid = plan_tiles(0.999 * a.tile_below * L, W, H, a.tile_below)
            tdets = tiled(grid, 0.1 * L)
            side = pot_side(tdets)
            finer = plan_tiles(side or 1.0, W, H, a.tile_below)
            if finer[0] * finer[1] > grid[0] * grid[1]:
                grid, tdets = finer, tiled(finer, 1.6 * side if side else 0.05 * L)
    elif a.tile != "off":
        r, c = (int(v) for v in a.tile.lower().split("x"))
        grid = (c, r)
        if grid != (1, 1):
            tdets = tiled(grid, 0.2 * max(W / c, H / r))
    kept, rej, tray_boxes = filter_pots(list(dets) + tdets, trays, W, H, a.thr, side_frac, tol)
    return kept, rej, tray_boxes, grid


# ----------------------------------------------------------------------------- drawing

def draw(img, boxes, color, scale, labels=None, thick=3):
    for j, b in enumerate(boxes):
        x0, y0, x1, y1 = [int(round(v * scale)) for v in b]
        cv2.rectangle(img, (x0, y0), (x1, y1), color, thick)
        if labels is not None:
            cv2.putText(img, labels[j], (x0 + 3, y0 + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
    return img


def overlay(small, kept, scale):
    vis = small.copy()
    tint = np.zeros_like(vis)
    for d in kept:
        x0, y0, x1, y1 = [int(round(v * scale)) for v in d["box"]]
        x1, y1 = min(max(x1, x0 + 1), vis.shape[1]), min(max(y1, y0 + 1), vis.shape[0])
        m = cv2.resize(d["mask"].astype(np.uint8), (x1 - x0, y1 - y0), interpolation=cv2.INTER_NEAREST) > 0
        tint[y0:y1, x0:x1][m] = (255, 128, 0)
    vis = cv2.addWeighted(vis, 1.0, tint, 0.35, 0)
    draw(vis, [d["box"] for d in kept], (0, 255, 0), scale, [f"{d['score']:.2f}" for d in kept], 2)
    return vis


# ----------------------------------------------------------------------------- labelling

def reader(paths, q, dark):
    """Reads frames ahead of the model. Night frames (mean grey < dark on a 1/16 thumbnail) are
    passed on as (path, None): they are skipped, not labelled."""
    for p in paths:
        bgr = cv2.imread(str(p))
        if bgr is not None and cv2.resize(bgr, (bgr.shape[1] // 16, bgr.shape[0] // 16),
                                          interpolation=cv2.INTER_AREA).mean() < dark:
            bgr = None
        q.put((p, bgr))
    q.put(None)


IMAGE_EXT = (".jpg", ".jpeg", ".png")


def source_frames(src: Path, n: int, last: int):
    """[(index, path)]. A camera timelapse folder (TIMELAPSE_NNNN.JPG): n frames spread over
    1..last. Any other folder (searched recursively, e.g. an earlier OUT/images): every image, or n
    spread evenly; the index is the number in the file name (f0123.jpg -> 123), else its position."""
    if any(src.glob("TIMELAPSE_*.JPG")):
        return [(int(i), src / f"TIMELAPSE_{i:04d}.JPG") for i in frame_indices(n, last)]
    files = sorted((f for f in src.rglob("*") if f.suffix.lower() in IMAGE_EXT), key=lambda f: (f.stem, str(f)))
    if not files:
        raise SystemExit(f"no TIMELAPSE_*.JPG and no images under {src}")
    if 0 < n < len(files):
        files = [files[j] for j in np.unique(np.linspace(0, len(files) - 1, n).round().astype(int))]
    out = []
    for j, f in enumerate(files, 1):
        digits = "".join(c for c in f.stem if c.isdigit())
        out.append((int(digits) if digits else j, f))
    if len({i for i, _ in out}) < len(out):       # ambiguous numbers: fall back to the position
        out = [(j, f) for j, (_, f) in enumerate(out, 1)]
    return out


def label(a):
    import torch
    src, out = Path(a.src), Path(a.out)
    frames = source_frames(src, a.n, a.last)
    idx = np.array([i for i, _ in frames])
    for d in ("images/train", "images/val", "labels/train", "labels/val", "masks", "preview"):
        (out / d).mkdir(parents=True, exist_ok=True)
    dev = a.device or ("mps" if torch.backends.mps.is_available() else "cpu")
    t0 = time.time()
    proc = load_processor(dev, floor=min(a.thr, a.tray_thr, TILE_FLOOR) if a.tile == "auto" else min(a.thr, a.tray_thr))
    print(f"model loaded on {dev} in {time.time() - t0:.1f}s; {len(idx)} frames; prompts {a.prompts}", flush=True)

    paths = [f for _, f in frames]
    index_of = {f: i for i, f in frames}
    q = queue.Queue(maxsize=3 * a.batch)
    threading.Thread(target=reader, args=(paths, q, a.dark), daemon=True).start()
    preview_at = set(idx[np.linspace(0, len(idx) - 1, a.previews).round().astype(int)].tolist())
    result, times, rej_tot, skipped, tiled = {}, [], {}, [], 0
    done, t_start = 0, time.time()
    pending_preview = False
    finished = False
    while not finished:
        batch = []
        while len(batch) < a.batch:
            item = q.get()
            if item is None:
                finished = True
                break
            if item[1] is None:                       # night / unreadable: skip
                i = index_of[item[0]]
                skipped.append(f"f{i:04d}")
                pending_preview |= i in preview_at    # preview the next lit frame instead
                continue
            batch.append(item)
        if not batch:
            break
        t = time.time()
        rgbs = [b[..., ::-1].copy() for _, b in batch]
        if len({x.shape for x in rgbs}) == 1:
            res = run_batch(proc, rgbs, a.prompts, a.tray_thr)
        else:                                     # mixed image sizes: one at a time
            res = [run_batch(proc, [x], a.prompts, a.tray_thr)[0] for x in rgbs]
        t_model = (time.time() - t) / len(batch)
        for (p, bgr), rgb, (dets, trays) in zip(batch, rgbs, res):
            i = index_of[p]
            name, sp = f"f{i:04d}", (split_of(i) if a.split == "auto" else a.split)
            H, W = bgr.shape[:2]
            kept, rej, tray_boxes, grid = detect_frame(proc, rgb, dets, trays, a)
            tiled += grid != (1, 1)
            for k, v in rej.items():
                rej_tot[k] = rej_tot.get(k, 0) + v
            s = LONG_SIDE / max(W, H)
            small = cv2.resize(bgr, (round(W * s), round(H * s)), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(out / "images" / sp / f"{name}.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 92])
            with open(out / "labels" / sp / f"{name}.txt", "w") as fh:
                for d in kept:
                    x0, y0, x1, y1 = d["box"]
                    fh.write(f"0 {(x0 + x1) / 2 / W:.6f} {(y0 + y1) / 2 / H:.6f} {(x1 - x0) / W:.6f} {(y1 - y0) / H:.6f}\n")
            inst = np.zeros((H, W), np.uint8)
            for k, d in enumerate(kept, 1):
                x0, y0, x1, y1 = d["box"]
                view = inst[y0:y1, x0:x1]
                view[d["mask"] & (view == 0)] = k
            cv2.imwrite(str(out / "masks" / f"{name}.png"), inst, [cv2.IMWRITE_PNG_COMPRESSION, 9])
            result[name] = {"file": p.name, "split": sp, "W": W, "H": H,
                            "mean_gray": round(float(small.mean()), 1),
                            "boxes": [d["box"] for d in kept],
                            "scores": [round(d["score"], 4) for d in kept],
                            "trays": [[int(v) for v in b] for b in tray_boxes]}
            if grid != (1, 1):
                result[name]["tiles"] = list(grid)
            if i in preview_at or pending_preview:
                pending_preview = False
                vis = overlay(small, kept, s)
                draw(vis, tray_boxes, (0, 200, 255), s, None, 1)
                cv2.putText(vis, f"{name} n={len(kept)}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)
                cv2.imwrite(str(out / "preview" / f"{name}.jpg"), vis, [cv2.IMWRITE_JPEG_QUALITY, 85])
            times.append(t_model)
            done += 1
        if done % 40 < a.batch:
            el = time.time() - t_start
            print(f"  {done}/{len(idx)}  {el / done:.2f} s/frame (model {np.mean(times):.2f})  "
                  f"last n={len(result[name]['boxes'])}", flush=True)
    wall = time.time() - t_start
    counts = np.array([len(v["boxes"]) for v in result.values()])
    info = {"prompts": a.prompts, "score_thr": a.thr, "tray_prompt": TRAY_PROMPT, "tray_thr": a.tray_thr,
            "side_frac": list(a.side_frac) if a.side_frac else None, "side_limits": SIDE_LIMITS,
            "size_tol": list(a.size_tol), "tile": a.tile, "tile_below": a.tile_below, "n_frames_tiled": int(tiled),
            "aspect": ASPECT, "min_fill": MIN_FILL, "border_px": BORDER_PX,
            "device": dev, "batch": a.batch, "checkpoint": str(CKPT), "n_frames": len(result),
            "dark_thr": a.dark, "n_skipped_dark": len(skipped), "skipped_dark": skipped,
            "s_per_frame_wall": round(wall / max(1, done), 3), "s_per_frame_model": round(float(np.mean(times)), 3),
            "rejected": rej_tot, "count_hist": {str(k): int(v) for k, v in zip(*np.unique(counts, return_counts=True))},
            "command": " ".join([sys.executable] + sys.argv)}
    (out / "boxes_sam.json").write_text(json.dumps({"info": info, "frames": result}, indent=1))
    (out / "data.yaml").write_text(f"path: {out.resolve()}\ntrain: images/train\nval: images/val\nnc: 1\nnames: [pot]\n")
    print(json.dumps(info, indent=1))


# ----------------------------------------------------------------------------- comparison

def _xyxy(b):
    if isinstance(b, dict):
        for k in ("box", "xyxy", "bbox"):
            if k in b:
                return _xyxy(b[k])
        if "quad" in b or "corners" in b:
            q = np.asarray(b.get("quad", b.get("corners")), float).reshape(-1, 2)
            return [q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max()]
        if {"x0", "y0", "x1", "y1"} <= set(b):
            return [b["x0"], b["y0"], b["x1"], b["y1"]]
        raise ValueError(f"unknown box format: {list(b)}")
    b = np.asarray(b, float).ravel()
    if len(b) == 4:
        return b.tolist()
    q = b.reshape(-1, 2)
    return [q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max()]


def _frame_key(k) -> str:
    digits = "".join(c for c in str(Path(str(k)).stem) if c.isdigit())
    return f"f{int(digits):04d}" if digits else str(k)


def load_classical(path):
    d = json.loads(Path(path).read_text())
    if isinstance(d, dict) and "frames" in d:
        d = d["frames"]
    if isinstance(d, list):
        d = {x.get("frame", x.get("file", x.get("name"))): x for x in d}
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            for key in ("boxes", "pots", "dets", "detections"):
                if key in v:
                    v = v[key]
                    break
        out[_frame_key(k)] = [_xyxy(b) for b in v]
    return out


def match(a, b, thr=0.5):
    """Greedy one-to-one matching on IoU. Returns list of (i, j, iou) with iou >= thr."""
    pairs = sorted(((box_iou(x, y), i, j) for i, x in enumerate(a) for j, y in enumerate(b)), reverse=True)
    ua, ub, m = set(), set(), []
    for v, i, j in pairs:
        if v < thr:
            break
        if i in ua or j in ub:
            continue
        ua.add(i); ub.add(j); m.append((i, j, v))
    return m


def compare(a):
    out = Path(a.out)
    cpath = Path(a.classical) if a.classical else out.parent / "pots" / "boxes_classical.json"
    if not cpath.exists():
        print(f"no classical labels at {cpath}; skipping comparison")
        return
    sam = json.loads((out / "boxes_sam.json").read_text())["frames"]
    cla = load_classical(cpath)
    rows = []
    for name, v in sam.items():
        if name not in cla:
            continue
        sb, cb = v["boxes"], cla[name]
        if a.classical_width and a.classical_width != v["W"]:      # labels made at another image size
            cb = [[c * v["W"] / a.classical_width for c in b] for b in cb]
            cla[name] = cb
        m = match(sb, cb)
        rows.append({"frame": name, "split": v["split"], "n_sam": len(sb), "n_classical": len(cb),
                     "matched_iou50": len(m), "mean_iou_matched": round(float(np.mean([x[2] for x in m])), 4) if m else "",
                     "sam_only": len(sb) - len(m), "classical_only": len(cb) - len(m),
                     "disagreements": len(sb) + len(cb) - 2 * len(m)})
    if not rows:
        print("no common frames with the classical labels")
        return
    with open(out / "compare_sam_vs_classical.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    cdir = out / "compare"
    cdir.mkdir(exist_ok=True)
    # worst first: most unmatched boxes, then lowest mean IoU of the matched ones
    worst = sorted(rows, key=lambda r: (-r["disagreements"], r["mean_iou_matched"] if r["mean_iou_matched"] != "" else 0,
                                        r["frame"]))[: a.worst]
    for r in worst:
        v = sam[r["frame"]]
        img = cv2.imread(str(out / "images" / v["split"] / f"{r['frame']}.jpg"))
        s = img.shape[1] / v["W"]
        draw(img, cla[r["frame"]], (0, 0, 255), s, None, 3)        # classical: red, thick
        draw(img, v["boxes"], (0, 255, 0), s, None, 1)             # SAM: green, thin
        cv2.putText(img, f"{r['frame']} SAM(green)={r['n_sam']} classical(red)={r['n_classical']} "
                    f"matched={r['matched_iou50']} meanIoU={r['mean_iou_matched']}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.imwrite(str(cdir / f"{r['frame']}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    ns = np.array([r["n_sam"] for r in rows]); nc = np.array([r["n_classical"] for r in rows])
    mt = np.array([r["matched_iou50"] for r in rows])
    ious = [r["mean_iou_matched"] for r in rows if r["mean_iou_matched"] != ""]
    print(f"compared {len(rows)} frames: SAM boxes {ns.sum()}, classical {nc.sum()}, matched@0.5 {mt.sum()} "
          f"({mt.sum() / max(1, ns.sum()):.3f} of SAM, {mt.sum() / max(1, nc.sum()):.3f} of classical); "
          f"mean matched IoU {np.mean(ious):.3f}; frames with full agreement "
          f"{sum(r['disagreements'] == 0 for r in rows)}/{len(rows)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src", help="timelapse folder (TIMELAPSE_NNNN.JPG) or any folder of images")
    ap.add_argument("out")
    ap.add_argument("--n", type=int, default=600, help="frames to label (0 = every image of an image folder)")
    ap.add_argument("--last", type=int, default=3775, help="last TIMELAPSE index")
    ap.add_argument("--prompts", nargs="+", default=["plant pot", "pot with soil"])
    ap.add_argument("--split", choices=("auto", "train", "val"), default="auto",
                    help=f"auto: frame index >= {VAL_FROM} is val; or put every frame in one split")
    ap.add_argument("--thr", type=float, default=0.5, help="SAM score threshold for pots")
    ap.add_argument("--tray-thr", type=float, default=0.6)
    ap.add_argument("--side-frac", type=float, nargs=2, default=None, metavar=("LO", "HI"),
                    help="fixed pot side as a fraction of the frame width (the old prior was "
                         f"{SIDE_FRAC[0]} {SIDE_FRAC[1]}); default: size taken from the scene")
    ap.add_argument("--size-tol", type=float, nargs=2, default=list(SIZE_TOL), metavar=("LO", "HI"),
                    help="scene-derived size: allowed side relative to the median pot side")
    ap.add_argument("--tile", default="auto",
                    help="auto (default: tiles only when the pots are small in the frame), off, or RxC")
    ap.add_argument("--tile-below", type=float, default=TILE_BELOW,
                    help="--tile auto: tile when the pot side is below this fraction of the long side")
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--dark", type=float, default=10.0,
                    help="skip frames whose mean grey (0-255) is below this (night frames)")
    ap.add_argument("--device", default=None)
    ap.add_argument("--previews", type=int, default=20)
    ap.add_argument("--classical", default=None, help="default: OUT/../pots/boxes_classical.json")
    ap.add_argument("--classical-width", type=float, default=3840,
                    help="frame width the classical boxes refer to (scaled to the SAM frames; 0 = same)")
    ap.add_argument("--worst", type=int, default=8, help="overlays of the worst disagreements")
    ap.add_argument("--compare-only", action="store_true")
    a = ap.parse_args()
    if not a.compare_only:
        label(a)
    compare(a)


if __name__ == "__main__":
    main()
