"""Auto-label pots in a fixed-camera timelapse with the classical detector -> YOLO dataset.

    python -m trellis_pots.autolabel SRC OUT [--n 600] [--val-from 3020] [--workers 6]

Frames: ``idx = unique(linspace(1, LAST, n).round())`` where LAST is the highest
``*_NNNN.JPG`` frame number in SRC, so another labeller using the same rule picks the same frames.
Each output keeps the frame number (``f0001.jpg``). Frames with number > ``--val-from`` are the
validation split (a time block, not random: neighbouring frames are near-duplicates).

Labels per frame: the per-frame detections are matched (IoU >= 0.5) to a consensus layout
(:func:`stable_pots` over the neighbouring sampled frames, +-``--window``):

* matched consensus pot -> the per-frame box (tightest, follows small pot moves);
* consensus pot with no per-frame match -> it is *occluded* if its region differs from the
  window's median image (more than ``--occ-frac`` of its pixels change by > 40 grey levels, e.g.
  a person, arm or hand over it) and is then dropped; otherwise the detector just missed it and the
  consensus box is used;
* per-frame detections with no consensus pot -> dropped (one-off false positives).

Night / black frames (mean grey < 20) are skipped (no image, empty list in the JSON).

Outputs in OUT: ``images/{train,val}/fNNNN.jpg`` (long side ``--long``), ``labels/{train,val}``
(class 0 = pot, normalised cx cy w h), ``data.yaml``, ``boxes_classical.json`` ({"fNNNN": [[x1, y1,
x2, y2] full-res px, ...]}), ``summary.json`` (per-frame provenance and counts) and ``preview/``.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np

from .classical import box_iou, detect_pots, stable_pots

THUMB_W = 480
DARK_MEAN = 20.0


def frame_index(src: Path) -> dict:
    """{frame number: path} for ``*_NNNN.JPG`` files in ``src``."""
    out = {}
    for p in src.iterdir():
        m = re.search(r"(\d+)\.jpe?g$", p.name, re.I)
        if m and not p.name.startswith("."):
            out[int(m.group(1))] = p
    return out


def select_frames(last: int, n: int) -> list:
    return [int(i) for i in np.unique(np.linspace(1, last, n).round().astype(int))]


def _process(args):
    num, path = args
    cv2.setNumThreads(1)
    img = cv2.imread(str(path))
    if img is None:
        return num, None
    H, W = img.shape[:2]
    small = cv2.resize(img, (THUMB_W, int(round(H * THUMB_W / W))), interpolation=cv2.INTER_AREA)
    dark = float(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).mean()) < DARK_MEAN
    dets = [] if dark else detect_pots(img)
    return num, {"dets": dets, "thumb": small, "dark": dark, "size": (W, H)}


def _occluded(thumb, med, bbox, scale, frac_thr) -> float:
    x1, y1, x2, y2 = [int(round(v * scale)) for v in bbox]
    a = cv2.cvtColor(thumb[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY).astype(np.int16)
    b = cv2.cvtColor(med[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY).astype(np.int16)
    if a.size == 0:
        return 1.0
    return float((np.abs(a - b) > 40).mean())


def label_frames(res: dict, window: int, occ_frac: float) -> dict:
    """res: {num: {"dets", "thumb", "dark", "size"}} -> {num: {"boxes", "kinds", ...}}."""
    nums = [k for k in sorted(res) if res[k] and not res[k]["dark"]]
    out = {}
    for i, num in enumerate(nums):
        lo, hi = max(0, i - window), min(len(nums), i + window + 1)
        win = nums[lo:hi]
        layout = stable_pots([res[k]["dets"] for k in win], min_frac=0.5)
        med = np.median(np.stack([res[k]["thumb"] for k in win]), 0).astype(np.uint8)
        r = res[num]
        scale = THUMB_W / r["size"][0]
        dets = r["dets"]
        used = set()
        boxes, kinds, dropped = [], [], []
        for s in layout:
            best, bj = 0.5, None
            for j, d in enumerate(dets):
                if j in used:
                    continue
                v = box_iou(s["bbox"], d["bbox"])
                if v >= best:
                    best, bj = v, j
            if bj is not None:
                used.add(bj)
                boxes.append(dets[bj]["bbox"])
                kinds.append("det")
                continue
            occ = _occluded(r["thumb"], med, s["bbox"], scale, occ_frac)
            if occ > occ_frac:
                dropped.append({"bbox": s["bbox"], "why": "occluded", "changed": round(occ, 3)})
            else:
                boxes.append(s["bbox"])
                kinds.append("consensus")
        extra = [dets[j]["bbox"] for j in range(len(dets)) if j not in used]
        out[num] = {"boxes": [[round(v, 1) for v in b] for b in boxes], "kinds": kinds,
                    "dropped": dropped, "extra": [[round(v, 1) for v in b] for b in extra],
                    "n_raw": len(dets), "n_layout": len(layout)}
    return out


def _draw(img, lab, f):
    vis = img.copy()
    t = max(2, int(round(3 * f * 2)))
    col = {"det": (0, 220, 0), "consensus": (0, 220, 255)}
    for b, k in zip(lab["boxes"], lab["kinds"]):
        x1, y1, x2, y2 = [int(round(v * f)) for v in b]
        cv2.rectangle(vis, (x1, y1), (x2, y2), col[k], t)
    for d in lab["dropped"]:
        x1, y1, x2, y2 = [int(round(v * f)) for v in d["bbox"]]
        cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 0, 255), t)
        cv2.line(vis, (x1, y1), (x2, y2), (0, 0, 255), t)
    for b in lab["extra"]:
        x1, y1, x2, y2 = [int(round(v * f)) for v in b]
        cv2.rectangle(vis, (x1, y1), (x2, y2), (255, 0, 255), 1)
    cv2.putText(vis, f"{len(lab['boxes'])} pots  green=detected yellow=consensus red=occluded(dropped)",
                (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    return vis


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--n", type=int, default=600, help="frames to sample (default 600)")
    ap.add_argument("--last", type=int, default=None, help="last frame number (default: highest in SRC)")
    ap.add_argument("--val-from", type=int, default=3020, help="frames numbered > this go to val")
    ap.add_argument("--long", type=int, default=1280, help="long side of the written images")
    ap.add_argument("--window", type=int, default=7, help="neighbouring sampled frames for consensus")
    ap.add_argument("--occ-frac", type=float, default=0.25)
    ap.add_argument("--previews", type=int, default=20)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args(argv)

    files = frame_index(a.src)
    if not files:
        print(f"no frames in {a.src}", file=sys.stderr)
        return 1
    last = a.last or max(files)
    nums = [k for k in select_frames(last, a.n) if k in files]
    print(f"{len(files)} frames in {a.src}; sampling {len(nums)} (1..{last})", flush=True)

    res = {}
    with Pool(a.workers) as pool:
        for i, (num, r) in enumerate(pool.imap_unordered(_process, [(k, files[k]) for k in nums]), 1):
            res[num] = r
            if i % 50 == 0:
                print(f"  detected {i}/{len(nums)}", flush=True)
    labels = label_frames(res, a.window, a.occ_frac)

    out = a.out
    for sub in ("images/train", "images/val", "labels/train", "labels/val", "preview"):
        (out / sub).mkdir(parents=True, exist_ok=True)
        for old in (out / sub).glob("f*.*"):
            old.unlink()
    boxes_json, frames_meta = {}, {}
    split_n = Counter()
    for num in nums:
        name = f"f{num:04d}"
        r = res.get(num)
        if r is None or r["dark"] or num not in labels:
            boxes_json[name] = []
            frames_meta[name] = {"skipped": "unreadable" if r is None else "dark"}
            continue
        lab = labels[num]
        split = "val" if num > a.val_from else "train"
        img = cv2.imread(str(files[num]))
        H, W = img.shape[:2]
        f = a.long / max(H, W)
        small = cv2.resize(img, (int(round(W * f)), int(round(H * f))), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out / "images" / split / f"{name}.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 92])
        lines = []
        for x1, y1, x2, y2 in lab["boxes"]:
            lines.append(f"0 {(x1 + x2) / 2 / W:.6f} {(y1 + y2) / 2 / H:.6f} {(x2 - x1) / W:.6f} {(y2 - y1) / H:.6f}")
        (out / "labels" / split / f"{name}.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
        boxes_json[name] = lab["boxes"]
        frames_meta[name] = dict(lab, split=split, source=str(files[num]))
        split_n[split] += 1

    (out / "data.yaml").write_text(
        f"# pots auto-labelled by trellis_pots.autolabel (classical detector) from {a.src}\n"
        f"path: {out.resolve()}\ntrain: images/train\nval: images/val\nnames:\n  0: pot\n")
    (out / "boxes_classical.json").write_text(json.dumps(boxes_json, indent=0))

    written = [k for k in frames_meta if "skipped" not in frames_meta[k]]
    raw = Counter(labels[int(k[1:])]["n_raw"] for k in written)
    fin = Counter(len(labels[int(k[1:])]["boxes"]) for k in written)
    kinds = Counter(x for k in written for x in labels[int(k[1:])]["kinds"])
    n_occ = sum(len(labels[int(k[1:])]["dropped"]) for k in written)
    n_extra = sum(len(labels[int(k[1:])]["extra"]) for k in written)
    summary = {"src": str(a.src), "sampled": len(nums), "written": len(written),
               "skipped": {k: v["skipped"] for k, v in frames_meta.items() if "skipped" in v},
               "split": dict(split_n), "raw_count_hist": dict(sorted(raw.items())),
               "label_count_hist": dict(sorted(fin.items())), "box_kinds": dict(kinds),
               "occluded_dropped": n_occ, "extra_dropped": n_extra, "frames": frames_meta}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))

    # previews: frames with occlusions / consensus fills first, then evenly spread
    interesting = [k for k in written if labels[int(k[1:])]["dropped"] or "consensus" in labels[int(k[1:])]["kinds"]]
    pick = interesting[:: max(1, len(interesting) // (a.previews // 2))][: a.previews // 2] if interesting else []
    rest = [k for k in written if k not in pick]
    pick += [rest[i] for i in np.linspace(0, len(rest) - 1, a.previews - len(pick)).round().astype(int)] if rest else []
    for k in pick:
        num = int(k[1:])
        img = cv2.imread(str(files[num]))
        f = a.long / max(img.shape[:2])
        small = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out / "preview" / f"{k}.jpg"), _draw(small, labels[num], f))

    print(f"wrote {len(written)} frames (train {split_n['train']}, val {split_n['val']}), "
          f"skipped {len(nums) - len(written)}")
    print(f"raw per-frame counts: {dict(sorted(raw.items()))}")
    print(f"label counts:         {dict(sorted(fin.items()))}")
    print(f"boxes: {dict(kinds)}; occluded dropped {n_occ}; extra detections dropped {n_extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
