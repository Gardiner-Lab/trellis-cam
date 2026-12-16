"""Outline leaves on pot crops with a trained LeafNet, and compare with traced outlines.

    .venv-train/bin/python desktop/trellis_leaves/predict.py MODEL IMAGES OUT [--coco instances.json]

MODEL   leafnet.pt from train.py
IMAGES  a folder of pot crops (searched recursively)
OUT     folder for predictions.json ({file: [{"points": [x, y, ...], "score": s}]}, crop px) and
        overlays/<file>: the crop three times - plain, traced outlines (with --coco), predicted.
With --coco (a COCO file whose images are in IMAGES) it also prints, per crop, how many traced
leaves were found (mask IoU >= 0.5) and writes scores.csv, worst crops first.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train as T


def outline(mask: np.ndarray) -> list:
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return []
    c = cv2.approxPolyDP(max(cs, key=cv2.contourArea), 0.35, True).reshape(-1, 2)
    return [float(v) for v in c.reshape(-1)] if len(c) >= 3 else []


def draw(img, polys, colour):
    out = cv2.resize(img, (384, 384), interpolation=cv2.INTER_CUBIC)
    s = 384 / img.shape[1]
    for p in polys:
        cv2.polylines(out, [(np.array(p).reshape(-1, 2) * s).round().astype(np.int32)], True, colour, 1)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model", type=Path)
    ap.add_argument("images", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--coco", type=Path)
    ap.add_argument("--thr", type=float, default=0.5)
    ap.add_argument("--device", default="auto")
    a = ap.parse_args(argv)
    ck = torch.load(a.model, map_location="cpu")
    size = ck.get("size", T.SIZE)
    device = T.pick_device(a.device)
    model = T.build_model(False, size)
    model.load_state_dict(ck["model"])
    model.eval().to(device)
    files = sorted(p for p in a.images.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    traced = {}
    if a.coco:
        d = json.load(open(a.coco))
        names = {im["id"]: Path(im["file_name"]).name for im in d["images"]}
        for an in d["annotations"]:
            traced.setdefault(names[an["image_id"]], []).append(an["segmentation"][0])
        files = [f for f in files if f.name in set(names.values())]
    (a.out / "overlays").mkdir(parents=True, exist_ok=True)
    preds, rows = {}, []
    for f in files:
        bgr = cv2.imread(str(f))
        h, w = bgr.shape[:2]
        x = torch.from_numpy(cv2.cvtColor(cv2.resize(bgr, (size, size)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255)
        with torch.no_grad():
            o = {k: v.cpu() for k, v in model([x.permute(2, 0, 1).to(device)])[0].items()}
        keep = o["scores"] >= a.thr
        masks = [cv2.resize(m.numpy().astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
                 for m in (o["masks"][keep, 0] >= 0.5)]
        shapes = [{"points": outline(m), "score": round(float(s), 3)} for m, s in zip(masks, o["scores"][keep])]
        pairs = [(sh, m) for sh, m in zip(shapes, masks) if sh["points"]]
        preds[f.name] = [sh for sh, _ in pairs]
        panels = [draw(bgr, [], None)]
        if a.coco:
            t = traced.get(f.name, [])
            tm = np.zeros((len(t), h, w), np.uint8)
            for k, p in enumerate(t):
                cv2.fillPoly(tm[k], [np.array(p, np.float32).reshape(-1, 2).round().astype(np.int32)], 1)
            pm = np.stack([m for _, m in pairs]) if pairs else np.zeros((0, h, w), bool)
            found = T.match(pm, tm.astype(bool))
            rows.append({"file": f.name, "traced": len(t), "predicted": len(pairs), "found": found,
                         "missed": len(t) - found, "extra": len(pairs) - found})
            panels.append(draw(bgr, t, (255, 255, 0)))
        panels.append(draw(bgr, [sh["points"] for sh, _ in pairs], (255, 0, 255)))
        cv2.imwrite(str(a.out / "overlays" / f.name), np.hstack(panels))
    (a.out / "predictions.json").write_text(json.dumps(preds))
    print(f"{len(files)} crops, {sum(len(v) for v in preds.values())} leaves predicted -> {a.out}")
    if rows:
        rows.sort(key=lambda r: -(r["missed"] + r["extra"]))
        with open(a.out / "scores.csv", "w", newline="") as fh:
            w_ = csv.DictWriter(fh, list(rows[0]))
            w_.writeheader()
            w_.writerows(rows)
        tr, pr, fo = (sum(r[k] for r in rows) for k in ("traced", "predicted", "found"))
        print(f"traced {tr}, predicted {pr}, found {fo}: recall {fo / max(tr, 1):.3f}, precision {fo / max(pr, 1):.3f}; "
              f"{sum(r['missed'] == 0 and r['extra'] == 0 for r in rows)} of {len(rows)} crops exactly right")


if __name__ == "__main__":
    main()
