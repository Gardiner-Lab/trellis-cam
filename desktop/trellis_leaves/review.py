"""Build a review package: the crops of flagged pots with the model's outlines, to correct in CVAT.

From desktop predictions:
    python desktop/trellis_leaves/review.py PACKAGE --pred PRED --manifest OUT/manifest.csv
From a camera's storage (SD card data folder or USB stick folder):
    python desktop/trellis_leaves/review.py PACKAGE --camera MEDIUM_DIR

The flag rules of flag.py pick the pots (leaf count against the tray, plant area, count changes
over time). For every flagged pot the package holds --per-pot crops spread over time.

PACKAGE is laid out like a batches.py dataset, so the existing tools load it into the lab's CVAT:
    <split>/batch_rNN/<crop>.jpg     the crops
    drafts.json                       the model's outlines for them (crop px)
    manifest.csv, review.csv          where each crop comes from; why it was picked
    cvat/<split>_batch_rNN.zip        the same batch as images + COCO 1.0 annotations, for a CVAT
                                      on another computer (create a task from the images, then
                                      upload instances_default.json as "COCO 1.0")

    python desktop/trellis_leaves/cvat_tasks.py PACKAGE --prefix "review <date>"
    python desktop/trellis_leaves/cvat_tasks.py PACKAGE --prefix "review <date>" --drafts

The tasks get the subset Train or Test, so once corrected and marked completed they join the
training data at the next cvat_export.py. Crops of --test-pots go to Test (default: the held-out
pots of the 2026-12 trays when --manifest is used; none for --camera).
--skip MANIFEST leaves out crops that were already traced (repeat it for several manifests);
--pots limits the package to some of the flagged pots, e.g. for more examples of one pot.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flag as F

FIELDS = ["file", "split", "batch", "seq", "pot", "frame", "source", "x1", "y1", "x2", "y2"]


def spread(items: list, n: int) -> list:
    if len(items) <= n:
        return items
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)] if n > 1 else items[:1]


def from_camera(medium: Path):
    """(predictions {file: shapes in px}, manifest rows, {file: source path}) from a camera folder."""
    from PIL import Image
    doc = json.loads((medium / "leaves" / "leaves.json").read_text())
    preds, manifest, src = {}, [], {}
    for c in doc["crops"]:
        p = medium / "pots" / c["pot"] / f"{c['stem']}.jpg"
        if not p.is_file():
            continue
        with Image.open(p) as im:
            side = im.size[0]
        name = f"{c['pot']}_{c['stem']}.jpg"
        preds[name] = [{"points": [round(v * side, 2) for v in lf["points"]], "score": lf.get("score")}
                       for lf in c["leaves"]]
        manifest.append(dict(file=name, split="train", batch="", seq=c.get("group", ""), pot=c["pot"],
                             frame=c.get("time", c["stem"]), source=c["stem"], x1=0, y1=0, x2=side, y2=side))
        src[name] = p
    return preds, manifest, src


def pick(preds: dict, manifest: list, per_pot: int, skip: set) -> list:
    rows = F.flag_crops(preds, manifest)
    for r in rows:
        r["reasons"] = "+".join(r["reasons"]) if isinstance(r["reasons"], list) else r["reasons"]
    pots = {(p["seq"], p["pot"]): p for p in F.flag_pots(rows)}
    by_pot = defaultdict(list)
    for r in rows:
        if pots[(r["seq"], r["pot"])]["flagged"] and r["file"] not in skip:
            by_pot[(r["pot"], r["seq"])].append(r)
    out = []
    for key in sorted(by_pot):
        g = sorted(by_pot[key], key=lambda r: r["frame"])
        flagged = [r for r in g if r["reasons"]] or g
        for r in spread(flagged, per_pot):
            out.append(dict(r, pot_reasons=pots[(r["seq"], r["pot"])]["reasons"]))
    return out


def coco(files: list, preds: dict, sizes: dict) -> dict:
    images, anns = [], []
    for i, f in enumerate(files, 1):
        w, h = sizes[f]
        images.append({"id": i, "file_name": f, "width": w, "height": h})
        for s in preds.get(f, []):
            xs, ys = s["points"][0::2], s["points"][1::2]
            anns.append({"id": len(anns) + 1, "image_id": i, "category_id": 1, "iscrowd": 0,
                         "segmentation": [s["points"]], "area": round(F.polygon_area(s["points"]), 2),
                         "bbox": [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]})
    return {"licenses": [], "info": {}, "categories": [{"id": 1, "name": "leaf", "supercategory": ""}],
            "images": images, "annotations": anns}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("package", type=Path)
    ap.add_argument("--pred", type=Path, help="folder with predictions.json (predict.py)")
    ap.add_argument("--manifest", type=Path, help="manifest.csv of the predicted crops (batches.py)")
    ap.add_argument("--camera", type=Path, help="a camera's medium folder: leaves/leaves.json + pots/<pot>/<stem>.jpg")
    ap.add_argument("--per-pot", type=int, default=6, help="crops per flagged pot and sequence")
    ap.add_argument("--batch-size", type=int, default=40)
    ap.add_argument("--skip", type=Path, action="append", default=[], help="manifest.csv of crops already traced")
    ap.add_argument("--pots", nargs="*", help="only these flagged pots (default: every flagged pot)")
    ap.add_argument("--test-pots", nargs="*", help="pot ids whose crops go to the Test subset")
    a = ap.parse_args(argv)
    if bool(a.camera) == bool(a.pred and a.manifest):
        raise SystemExit("give either --camera DIR, or --pred DIR with --manifest FILE")
    if a.camera:
        preds, manifest, src = from_camera(a.camera)
        test = set(a.test_pots or [])
    else:
        preds = json.load(open(a.pred / "predictions.json"))
        manifest = list(csv.DictReader(open(a.manifest)))
        root = a.manifest.parent
        src = {m["file"]: root / m["split"] / m["batch"] / m["file"] for m in manifest}
        test = set(a.test_pots) if a.test_pots is not None else {m["pot"] for m in manifest if m["split"] == "test"}
    if not manifest:
        raise SystemExit("no crops with predictions found")
    skip = {r["file"] for s in a.skip for r in csv.DictReader(open(s))}
    chosen = pick(preds, manifest, a.per_pot, skip)
    if a.pots:
        chosen = [r for r in chosen if r["pot"] in set(a.pots)]
    if not chosen:
        print("no pot is flagged: nothing to review")
        return
    if a.package.exists():
        shutil.rmtree(a.package)
    info = {m["file"]: m for m in manifest}
    from PIL import Image
    counts, man, rev, sizes, batches = defaultdict(int), [], [], {}, defaultdict(list)
    for r in sorted(chosen, key=lambda r: (r["pot"] not in test, r["pot"], r["seq"], r["frame"])):
        split = "test" if r["pot"] in test else "train"
        batch = f"batch_r{counts[split] // a.batch_size + 1:02d}"
        counts[split] += 1
        d = a.package / split / batch
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(src[r["file"]], d / r["file"])
        with Image.open(d / r["file"]) as im:
            sizes[r["file"]] = im.size
        batches[(split, batch)].append(r["file"])
        man.append(dict(info[r["file"]], split=split, batch=batch))
        rev.append({"file": r["file"], "split": split, "batch": batch, "pot": r["pot"], "seq": r["seq"],
                    "frame": r["frame"], "leaves_predicted": r["leaves"], "crop_reasons": r["reasons"],
                    "pot_reasons": r["pot_reasons"]})
    for name, rows, fields in (("manifest.csv", man, FIELDS), ("review.csv", rev, list(rev[0]))):
        with open(a.package / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    files = [r["file"] for r in rev]
    (a.package / "drafts.json").write_text(json.dumps({f: preds.get(f, []) for f in files}))
    (a.package / "cvat").mkdir()
    for (split, batch), fs in batches.items():
        with zipfile.ZipFile(a.package / "cvat" / f"{split}_{batch}.zip", "w", zipfile.ZIP_STORED) as z:
            for f in fs:
                z.write(a.package / split / batch / f, f"images/{f}")
            z.writestr("annotations/instances_default.json", json.dumps(coco(fs, preds, sizes)))
    pots = sorted({(r["pot"], r["seq"]) for r in rev})
    print(f"{len(files)} crops of {len(pots)} flagged pot-sequences -> {a.package}")
    for split in ("train", "test"):
        if counts[split]:
            print(f"  {split}: {counts[split]} crops, pots {', '.join(sorted({r['pot'] for r in rev if r['split'] == split}))}")


if __name__ == "__main__":
    main()
