"""Pot labels from SAM 3.1 (text-prompted), as a YOLO dataset for the tiny pot detector.

Run in the ``act3d-sam3`` conda env (SAM 3 code + Mac patches, see ACT3d/sam/README.md):

    ~/miniconda3/envs/act3d-sam3/bin/python -W ignore desktop/trellis_pots/sam_label.py \
        /Volumes/Lourdes-1/DCIM/TIMELAPSE/001_0004 ../trellis-cam-data/pots_sam --n 600

Frames: ``idx = np.unique(np.linspace(1, last, n).round())`` (same as the classical labeller);
index > 3020 is val, the rest train. Night frames (mean grey < --dark) are skipped: no image or
label is written, they are listed in boxes_sam.json info.skipped_dark.

Per frame: one image encoding, then each text prompt (default "plant pot", "pot with soil") at score >= --thr.
Post-processing (the prompt alone also returns the seed trays on the side shelves, the metal
trays and duplicates):
  * masks are opened and split into connected parts (SAM sometimes joins two neighbouring pots
    through a thin bridge); each part is a candidate;
  * box = tight box of the part; side length 4.5-11 % of the frame width, aspect 0.65-1.55,
    mask fill of its box >= 0.6;
  * pot must not touch the frame border (the side-shelf seed trays are cut by the frame edge);
  * pot centre must lie inside a "metal tray" detection (score >= --tray-thr), when any is found;
  * greedy NMS on boxes (IoU > 0.5 or 70 % contained -> keep the higher score).

Output (OUT):
  images/{train,val}/fNNNN.jpg   long side 1280
  labels/{train,val}/fNNNN.txt   "0 cx cy w h" (normalised)
  masks/fNNNN.png                full-res instance map (0 bg, k = k-th box in boxes_sam.json)
  preview/                       ~20 overlays
  boxes_sam.json                 frame -> full-res boxes [x0,y0,x1,y1] + scores + run info
  data.yaml
  compare_sam_vs_classical.csv + compare/  when OUT/../pots/boxes_classical.json (or --classical)
                                 exists; ``--compare-only`` redoes just that step.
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
BORDER_PX = 8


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


def run_batch(proc, rgbs, prompts, tray_thr):
    """One backbone pass for the batch, then each prompt per image (the image is picked from the
    batched features with FindStage.img_ids). Returns per image: list of (prompt, score, mask
    bool HxW, ...) for pot prompts and a list of tray boxes."""
    import torch
    from PIL import Image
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
        o = proc.set_text_prompt(prompt=TRAY_PROMPT, state=state)
        s, b = o["scores"].float().cpu().numpy(), o["boxes"].float().cpu().numpy()
        trays = [(float(s[j]), b[j].tolist()) for j in range(len(s)) if s[j] >= tray_thr]
        out.append((dets, trays))
    del state
    if proc.device == "mps":
        torch.mps.empty_cache()
    return out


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
    small = cv2.resize(m.astype(np.uint8), (m.shape[1] // f, m.shape[0] // f), interpolation=cv2.INTER_AREA)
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


def filter_pots(dets, trays, W, H, thr):
    """dets: (prompt, score, mask). Returns kept list of dicts {box, score, prompt, mask} and a
    dict of reject counts."""
    rej = {"score": 0, "size": 0, "aspect": 0, "fill": 0, "border": 0, "tray": 0, "dup": 0}
    cand = []
    lo, hi = SIDE_FRAC[0] * W, SIDE_FRAC[1] * W
    # trays: only boxes clearly bigger than a pot
    tray_boxes = [b for s, b in trays if (b[2] - b[0]) > 2.5 * lo and (b[3] - b[1]) > 2.5 * lo]
    parts = []
    for p, s, m in dets:
        if s < thr:
            rej["score"] += 1
            continue
        parts += [(p, s, x) for x in split_parts(m, 0.25 * lo * lo)]
    for p, s, m in parts:
        ys, xs = np.nonzero(m)
        if not len(xs):
            rej["size"] += 1
            continue
        x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        w, h = x1 - x0, y1 - y0
        if not (lo <= w <= hi and lo <= h <= hi):
            rej["size"] += 1
            continue
        if not (ASPECT[0] <= w / h <= ASPECT[1]):
            rej["aspect"] += 1
            continue
        if len(xs) / float(w * h) < MIN_FILL:
            rej["fill"] += 1
            continue
        if x0 <= BORDER_PX or y0 <= BORDER_PX or x1 >= W - BORDER_PX or y1 >= H - BORDER_PX:
            rej["border"] += 1
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if tray_boxes and not any(t[0] - 0.03 * W <= cx <= t[2] + 0.03 * W and
                                  t[1] - 0.03 * W <= cy <= t[3] + 0.03 * W for t in tray_boxes):
            rej["tray"] += 1
            continue
        cand.append({"box": [int(x0), int(y0), int(x1), int(y1)], "score": s, "prompt": p, "mask": m})
    kept = []
    for d in sorted(cand, key=lambda d: -d["score"]):
        if any(box_iou(d["box"], k["box"]) > 0.5 or _contain(d["box"], k["box"]) > 0.7 for k in kept):
            rej["dup"] += 1
            continue
        kept.append(d)
    kept.sort(key=lambda d: (d["box"][1] // 200, d["box"][0]))   # roughly row-major
    return kept, rej, tray_boxes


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
        m = cv2.resize(d["mask"].astype(np.uint8), (vis.shape[1], vis.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
        tint[m] = (255, 128, 0)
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


def label(a):
    import torch
    src, out = Path(a.src), Path(a.out)
    idx = frame_indices(a.n, a.last)
    for d in ("images/train", "images/val", "labels/train", "labels/val", "masks", "preview"):
        (out / d).mkdir(parents=True, exist_ok=True)
    dev = a.device or ("mps" if torch.backends.mps.is_available() else "cpu")
    t0 = time.time()
    proc = load_processor(dev, floor=min(a.thr, a.tray_thr))
    print(f"model loaded on {dev} in {time.time() - t0:.1f}s; {len(idx)} frames; prompts {a.prompts}", flush=True)

    paths = [src / f"TIMELAPSE_{i:04d}.JPG" for i in idx]
    q = queue.Queue(maxsize=3 * a.batch)
    threading.Thread(target=reader, args=(paths, q, a.dark), daemon=True).start()
    preview_at = set(idx[np.linspace(0, len(idx) - 1, a.previews).round().astype(int)].tolist())
    result, times, rej_tot, skipped = {}, [], {}, []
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
                i = int(item[0].stem.split("_")[-1])
                skipped.append(f"f{i:04d}")
                pending_preview |= i in preview_at    # preview the next lit frame instead
                continue
            batch.append(item)
        if not batch:
            break
        t = time.time()
        res = run_batch(proc, [b[..., ::-1].copy() for _, b in batch], a.prompts, a.tray_thr)
        t_model = (time.time() - t) / len(batch)
        for (p, bgr), (dets, trays) in zip(batch, res):
            i = int(p.stem.split("_")[-1])
            name, sp = f"f{i:04d}", split_of(i)
            H, W = bgr.shape[:2]
            kept, rej, tray_boxes = filter_pots(dets, trays, W, H, a.thr)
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
                inst[d["mask"] & (inst == 0)] = k
            cv2.imwrite(str(out / "masks" / f"{name}.png"), inst, [cv2.IMWRITE_PNG_COMPRESSION, 9])
            result[name] = {"file": p.name, "split": sp, "W": W, "H": H,
                            "mean_gray": round(float(small.mean()), 1),
                            "boxes": [d["box"] for d in kept],
                            "scores": [round(d["score"], 4) for d in kept],
                            "trays": [[int(v) for v in b] for b in tray_boxes]}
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
            "side_frac": SIDE_FRAC, "aspect": ASPECT, "min_fill": MIN_FILL, "border_px": BORDER_PX,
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
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--n", type=int, default=600)
    ap.add_argument("--last", type=int, default=3775, help="last TIMELAPSE index")
    ap.add_argument("--prompts", nargs="+", default=["plant pot", "pot with soil"])
    ap.add_argument("--thr", type=float, default=0.5, help="SAM score threshold for pots")
    ap.add_argument("--tray-thr", type=float, default=0.6)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--dark", type=float, default=10.0,
                    help="skip frames whose mean grey (0-255) is below this (night frames)")
    ap.add_argument("--device", default=None)
    ap.add_argument("--previews", type=int, default=20)
    ap.add_argument("--classical", default=None, help="default: OUT/../pots/boxes_classical.json")
    ap.add_argument("--worst", type=int, default=8, help="overlays of the worst disagreements")
    ap.add_argument("--compare-only", action="store_true")
    a = ap.parse_args()
    if not a.compare_only:
        label(a)
    compare(a)


if __name__ == "__main__":
    main()
