"""Cut per-pot crops from full-resolution photos and sort them into tracing batches for CVAT.

    python desktop/trellis_leaves/batches.py SRC OUT --layout summary.json --seq 0004

SRC     folder of the original photos (e.g. .../DCIM/TIMELAPSE/001_0004)
OUT     dataset folder; several sequences can be added to the same OUT (one call per --seq)
--layout  summary.json written by trellis_pots/autolabel.py for the same sequence: gives the pot
          boxes (full-resolution px), which photos were dark, and each frame's source file name

Layout of OUT:
    train/batch_01/<seq>_<pot>_<frame>.jpg ...   one CVAT task per batch folder
    test/batch_01/...
    manifest.csv                                  one row per crop

Split: whole pots are held out for the test set (--test-pots, seeded), the same pot ids in every
sequence, so no plant is in both sets. Inside a split the crops are sorted by pot, then by time, so
a batch shows the same plants growing: tracing goes faster and mistakes stand out.
The crop window is fixed per pot (median box over the sequence, squared, --margin as on the device).
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
from pathlib import Path

import cv2

FIELDS = ["file", "split", "batch", "seq", "pot", "frame", "source", "x1", "y1", "x2", "y2"]


def pot_order(boxes) -> list:
    """Indices of boxes in reading order: rows top to bottom, then left to right."""
    idx = sorted(range(len(boxes)), key=lambda i: (boxes[i][1] + boxes[i][3]) / 2)
    side = statistics.median(b[3] - b[1] for b in boxes)
    rows, cur = [], [idx[0]]
    for i in idx[1:]:
        prev = boxes[cur[-1]]
        if (boxes[i][1] + boxes[i][3]) / 2 - (prev[1] + prev[3]) / 2 > 0.5 * side:
            rows.append(cur)
            cur = [i]
        else:
            cur.append(i)
    rows.append(cur)
    return [i for r in rows for i in sorted(r, key=lambda i: boxes[i][0])]


def reference_boxes(frames: dict) -> dict:
    """{pot id: median box} from the frames of a summary.json that have the usual pot count."""
    lit = [f["boxes"] for f in frames.values() if f.get("boxes")]
    n = statistics.mode(len(b) for b in lit)
    lit = [b for b in lit if len(b) == n]
    med = [[statistics.median(b[i][k] for b in lit) for k in range(4)] for i in range(n)]
    return {f"P{j + 1:02d}": med[i] for j, i in enumerate(pot_order(med))}


def crop_window(box, size, margin: float = 0.0) -> list:
    """Square window around a box, shifted to stay inside the frame (same rule as the device)."""
    W, H = size
    x1, y1, x2, y2 = box
    side = int(round(min(max((max(x2 - x1, y2 - y1)) * (1 + 2 * margin), 2), W, H)))
    left = max(0, min(W - side, int(round((x1 + x2) / 2 - side / 2))))
    top = max(0, min(H - side, int(round((y1 + y2) / 2 - side / 2))))
    return [left, top, left + side, top + side]


def pick_frames(frames: dict, src: Path, n: int) -> list:
    """n (frame id, photo path) pairs spread evenly over the lit frames whose photo is in src."""
    by_name = {p.name.lower(): p for p in src.iterdir() if p.is_file()}
    ok = []
    for fid in sorted(frames):
        f = frames[fid]
        p = by_name.get(Path(f.get("source", "")).name.lower())
        if f.get("boxes") and p is not None:
            ok.append((fid, p))
    if n <= 0 or n >= len(ok):
        return ok
    return [ok[round(i * (len(ok) - 1) / (n - 1))] for i in range(n)] if n > 1 else [ok[0]]


def test_pots(pot_ids, n: int, seed: int) -> set:
    return set(random.Random(seed).sample(sorted(pot_ids), min(n, len(pot_ids))))


def rebatch(out: Path, batch_size: int) -> list:
    """Sort every crop under OUT into <split>/batch_NN by pot, sequence, frame; rewrite the manifest."""
    rows = list(csv.DictReader(open(out / "manifest.csv"))) if (out / "manifest.csv").exists() else []
    rows.sort(key=lambda r: (r["split"], r["pot"], r["seq"], r["frame"]))
    counts = {}
    for r in rows:
        k = counts.get(r["split"], 0)
        counts[r["split"]] = k + 1
        batch = f"batch_{k // batch_size + 1:02d}"
        old = out / r["split"] / r["batch"] / r["file"]
        new = out / r["split"] / batch / r["file"]
        if old != new:
            new.parent.mkdir(parents=True, exist_ok=True)
            old.rename(new)
            r["batch"] = batch
    with open(out / "manifest.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        w.writeheader()
        w.writerows(rows)
    for d in out.glob("*/batch_*"):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    return rows


def build(src: Path, out: Path, layout: Path, seq: str, n_frames: int = 8, margin: float = 0.0,
          n_test: int = 4, seed: int = 0, batch_size: int = 40, layout_width: float = 0,
          quality: int = 95) -> list:
    frames = json.load(open(layout))["frames"]
    ref = reference_boxes(frames)
    held = test_pots(ref, n_test, seed)
    picked = pick_frames(frames, src, n_frames)
    if not picked:
        raise SystemExit(f"no photo named in {layout} was found in {src}")
    out.mkdir(parents=True, exist_ok=True)
    man = out / "manifest.csv"
    rows = [r for r in csv.DictReader(open(man))] if man.exists() else []
    for r in rows:  # re-running a sequence replaces its crops
        if r["seq"] == seq:
            (out / r["split"] / r["batch"] / r["file"]).unlink(missing_ok=True)
    rows = [r for r in rows if r["seq"] != seq]
    for fid, photo in picked:
        img = cv2.imread(str(photo))
        if img is None:
            print(f"skipped unreadable {photo}")
            continue
        H, W = img.shape[:2]
        s = W / layout_width if layout_width else 1.0
        for pot, box in ref.items():
            x1, y1, x2, y2 = crop_window([v * s for v in box], (W, H), margin)
            split = "test" if pot in held else "train"
            name = f"{seq}_{pot}_{fid}.jpg"
            d = out / split / "batch_00"
            d.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(d / name), img[y1:y2, x1:x2], [cv2.IMWRITE_JPEG_QUALITY, quality])
            rows.append(dict(file=name, split=split, batch="batch_00", seq=seq, pot=pot, frame=fid,
                             source=photo.name, x1=x1, y1=y1, x2=x2, y2=y2))
    with open(man, "w", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        w.writeheader()
        w.writerows(rows)
    return rebatch(out, batch_size)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--layout", type=Path, required=True, help="summary.json of the same sequence")
    ap.add_argument("--seq", required=True, help="short sequence name used in file names, e.g. 0004")
    ap.add_argument("--frames", type=int, default=8, help="time points per sequence (0 = all lit frames)")
    ap.add_argument("--margin", type=float, default=0.0)
    ap.add_argument("--test-pots", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--batch-size", type=int, default=40)
    ap.add_argument("--layout-width", type=float, default=0,
                    help="photo width the layout boxes refer to, if SRC photos are a resized copy")
    a = ap.parse_args(argv)
    rows = build(a.src, a.out, a.layout, a.seq, a.frames, a.margin, a.test_pots, a.seed,
                 a.batch_size, a.layout_width)
    for split in ("train", "test"):
        r = [x for x in rows if x["split"] == split]
        print(f"{split}: {len(r)} crops, {len({x['pot'] for x in r})} pots, "
              f"{len({x['batch'] for x in r})} batches")


if __name__ == "__main__":
    main()
