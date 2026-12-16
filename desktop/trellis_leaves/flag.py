"""Flag pots whose leaf predictions should be checked by a person.

    python desktop/trellis_leaves/flag.py PRED --manifest OUT/manifest.csv [--out DIR]

PRED      folder with predictions.json from predict.py
manifest  manifest.csv of the crops (batches.py): gives pot, sequence, frame and crop size
Writes DIR/flags.csv (one row per crop) and DIR/pots.csv (one row per pot and sequence); DIR
defaults to PRED. Needs no traced outlines and no model: only the predictions.

Rules per crop (reasons are joined with "+"):
  no_plant     no leaf predicted
  few_leaves   at least --few fewer leaves than the median of the tray in the same photo
  tiny_plant   predicted leaf area below --tiny (fraction of the crop)
  count_drop   fewer leaves than the median of the pot's previous three photos (plants do not
               lose leaves from one photo to the next)
  count_spike  more leaves than both the previous and the next photo of the pot
A pot is flagged for a sequence when at least --pot-share of its crops carry a flag.
The model's own confidence is not used: on tiny seedlings it is confidently wrong.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path


def polygon_area(pts) -> float:
    xs, ys = pts[0::2], pts[1::2]
    return abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i] for i in range(len(xs)))) / 2


def flag_crops(preds: dict, manifest: list, few: int = 2, tiny: float = 0.0015) -> list:
    rows = []
    for m in manifest:
        if m["file"] not in preds:
            continue
        shapes = preds[m["file"]]
        side = int(m["x2"]) - int(m["x1"])
        rows.append({"file": m["file"], "split": m["split"], "seq": m["seq"], "pot": m["pot"], "frame": m["frame"],
                     "leaves": len(shapes),
                     "area_frac": round(sum(polygon_area(s["points"]) for s in shapes) / max(side * side, 1), 5),
                     "reasons": []})
    by_photo, by_pot = defaultdict(list), defaultdict(list)
    for r in rows:
        by_photo[(r["seq"], r["frame"])].append(r)
        by_pot[(r["seq"], r["pot"])].append(r)
    for group in by_photo.values():
        typical = statistics.median(r["leaves"] for r in group)
        for r in group:
            r["tray_median"] = typical
            if r["leaves"] == 0:
                r["reasons"].append("no_plant")
            else:
                if r["leaves"] <= typical - few:
                    r["reasons"].append("few_leaves")
                if r["area_frac"] < tiny:
                    r["reasons"].append("tiny_plant")
    for group in by_pot.values():
        group.sort(key=lambda r: r["frame"])
        n = [r["leaves"] for r in group]
        for i, r in enumerate(group):
            if i >= 1 and n[i] < statistics.median(n[max(0, i - 3):i]):
                r["reasons"].append("count_drop")
            if 0 < i < len(n) - 1 and n[i] > n[i - 1] and n[i] > n[i + 1]:
                r["reasons"].append("count_spike")
    for r in rows:
        r["reasons"] = "+".join(r["reasons"])
    return rows


def flag_pots(rows: list, share: float = 0.5) -> list:
    by_pot = defaultdict(list)
    for r in rows:
        by_pot[(r["seq"], r["pot"])].append(r)
    out = []
    for (seq, pot), g in sorted(by_pot.items()):
        flagged = [r for r in g if r["reasons"]]
        kinds = defaultdict(int)
        for r in flagged:
            for k in r["reasons"].split("+"):
                kinds[k] += 1
        out.append({"seq": seq, "pot": pot, "split": g[0]["split"], "crops": len(g), "flagged_crops": len(flagged),
                    "flagged": int(len(flagged) >= share * len(g)),
                    "median_leaves": statistics.median(r["leaves"] for r in g),
                    "reasons": ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]))})
    return out


def write(path: Path, rows: list):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pred", type=Path)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--few", type=int, default=2)
    ap.add_argument("--tiny", type=float, default=0.0015)
    ap.add_argument("--pot-share", type=float, default=0.5)
    a = ap.parse_args(argv)
    out = a.out or a.pred
    out.mkdir(parents=True, exist_ok=True)
    crops = flag_crops(json.load(open(a.pred / "predictions.json")), list(csv.DictReader(open(a.manifest))), a.few, a.tiny)
    pots = flag_pots(crops, a.pot_share)
    write(out / "flags.csv", crops)
    write(out / "pots.csv", pots)
    fl = [p for p in pots if p["flagged"]]
    print(f"{sum(bool(r['reasons']) for r in crops)} of {len(crops)} crops flagged; {len(fl)} of {len(pots)} pot-sequences flagged")
    for p in fl:
        print(f"  {p['seq']} {p['pot']} ({p['split']}): {p['flagged_crops']}/{p['crops']} crops - {p['reasons']}")


if __name__ == "__main__":
    main()
