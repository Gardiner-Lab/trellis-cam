"""Turn leaf predictions into the results file the camera's "Leaf check" page reads.

    python desktop/trellis_leaves/to_device.py PRED --manifest OUT/manifest.csv RESULTS.json

PRED is a folder with predictions.json (predict.py); the manifest (batches.py) gives each crop's
pot, sequence, frame and size. RESULTS.json is uploaded on the camera page, or put on a storage
medium as <medium dir>/leaves/leaves.json. Outlines are stored as fractions of the crop.

The page draws the outlines on the camera's own crops, <medium dir>/pots/<pot>/<stem>.jpg, where
<stem> is "<seq>_<frame>" here. For crops that did not come from that camera (a demo, or testing
the page), --stage DIR also copies the crops into DIR/pots/<pot>/<stem>.jpg at 512 px.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path


def convert(preds: dict, manifest: list, model: str = "") -> dict:
    crops = []
    for m in manifest:
        if m["file"] not in preds:
            continue
        side = float(int(m["x2"]) - int(m["x1"]))
        crops.append({"pot": m["pot"], "stem": f"{m['seq']}_{m['frame']}", "group": m["seq"], "time": m["frame"],
                      "leaves": [{"points": [round(min(max(v / side, 0.0), 1.0), 4) for v in s["points"]],
                                  "score": s.get("score")} for s in preds[m["file"]] if len(s["points"]) >= 6]})
    return {"version": 1, "model": model, "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "crops": crops}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pred", type=Path)
    ap.add_argument("results", type=Path)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--model", default="LeafNet")
    ap.add_argument("--stage", type=Path, help="also copy the crops to DIR/pots/<pot>/<stem>.jpg (512 px)")
    a = ap.parse_args(argv)
    manifest = list(csv.DictReader(open(a.manifest)))
    doc = convert(json.load(open(a.pred / "predictions.json")), manifest, a.model)
    a.results.parent.mkdir(parents=True, exist_ok=True)
    a.results.write_text(json.dumps(doc))
    print(f"{len(doc['crops'])} crops, {sum(len(c['leaves']) for c in doc['crops'])} leaves -> {a.results}")
    if a.stage:
        import cv2
        root = a.manifest.parent
        for m in manifest:
            src = root / m["split"] / m["batch"] / m["file"]
            dst = a.stage / "pots" / m["pot"] / f"{m['seq']}_{m['frame']}.jpg"
            dst.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(dst), cv2.resize(cv2.imread(str(src)), (512, 512), interpolation=cv2.INTER_CUBIC),
                        [cv2.IMWRITE_JPEG_QUALITY, 90])
        print(f"crops staged under {a.stage / 'pots'}")


if __name__ == "__main__":
    main()
