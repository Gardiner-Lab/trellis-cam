import numpy as np, cv2, sys
from ana import load, S
import v2
d = load("raw_orig.pkl")
def tight(m):
    ys, xs = np.nonzero(m); return [xs.min(), ys.min(), xs.max()+1, ys.max()+1]
def run(mode, ps=("plant pot", "pot with soil")):
    prev = {}; diffs = []
    seqs = {}
    for (name, stem), r in d["res"].items():
        H, W = r["shape"]
        dets = [x for x in r["dets"] if x[0] in ps]
        kept, _ = v2.filter_v2(dets, [t for t in r["trays"] if t[0] >= .6], W, H, 0.5)
        boxes = []
        for k in kept:
            if mode == "best": boxes.append(k["box"]); continue
            # all >=thr dets (any prompt) that are the same object
            grp = [k["mask"]]
            for p, s, m in dets:
                if s < 0.5: continue
                i = np.count_nonzero(m & k["mask"])
                if i and i / (np.count_nonzero(m) + k["area"] - i) > 0.7 and not (m is k["mask"]): grp.append(m)
            if mode == "meanbox": boxes.append(np.mean([tight(g) for g in grp], 0).tolist())
            elif mode == "union": boxes.append(tight(np.any(grp, 0)))
            elif mode == "inter": boxes.append(tight(np.all(grp, 0)))
            elif mode == "open":   # box of the opened mask (drops thin spurs)
                kk = cv2.morphologyEx(k["mask"].astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 9), np.uint8)); boxes.append(tight(kk))
        seqs.setdefault(name, []).append(boxes)
    for name, seq in seqs.items():
        dd = []
        for a, b in zip(seq[:-1], seq[1:]):
            for i, j, iou in S.match(a, b, 0.5):
                dd += list(np.abs(np.array(a[i], float) - np.array(b[j], float)))
        dd = np.array(dd)
        print(mode, ps, name, "edge |diff| px@1280: mean %.2f median %.1f p90 %.1f p99 %.1f max %.0f" % (dd.mean(), np.median(dd), np.percentile(dd, 90), np.percentile(dd, 99), dd.max()))
for m in ("best", "meanbox", "union", "inter", "open"): run(m)
run("best", ("plant pot",)); run("best", ("pot with soil",)); run("best", ("square plant pot",)); run("meanbox", ("plant pot", "pot with soil", "square plant pot", "flower pot"))
