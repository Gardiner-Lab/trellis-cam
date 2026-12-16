import sys, pickle, itertools
import numpy as np, cv2
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop")
from trellis_segment.core import Detection
from trellis_segment.backends.sam3 import mask_nms
from trellis_segment.backends.color import excess_green
def gt_for(r):
    """pseudo ground truth: ExG > 0.10 inside each pot (largest blob >= 8 px, opened) on the tray crop"""
    bgr = cv2.imread(r["file"]); x0, y0, x1, y1 = r["crop"]; img = bgr[y0:y1, x0:x1]
    g = (excess_green(img) > 0.10).astype(np.uint8)
    lab = np.zeros(g.shape, np.int32); n = 0
    for b in r["pots"]:
        bx0, by0, bx1, by1 = b[0]-x0, b[1]-y0, b[2]-x0, b[3]-y0
        sub = g[by0:by1, bx0:bx1]
        k, l, st, _ = cv2.connectedComponentsWithStats(sub, connectivity=8)
        if k > 1:
            j = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
            if st[j, cv2.CC_STAT_AREA] >= 8:
                n += 1
                # the plant = every green blob within 12 px of the largest
                near = cv2.dilate((l == j).astype(np.uint8), np.ones((25, 25), np.uint8)) > 0
                lab[by0:by1, bx0:bx1][(sub > 0) & near & (lab[by0:by1, bx0:bx1] == 0)] = n
    return img, g > 0, lab, n
def evaluate(res, prompts, thr, min_green=0.0, nms=(0.5, 0.85), cache={}):
    T = dict(gt=0, found=0, fp=0, merged=0, split=0, ndet=0); ious = []; cov = []
    for key, r in res.items():
        if key not in cache: cache[key] = gt_for(r)
        img, g, lab, n = cache[key]
        dets = [Detection(x, y, m, s, l) for x, y, m, s, l in r["dets"] if l in prompts and s >= thr]
        dets = mask_nms(dets, *nms)
        T["gt"] += n; hit = {}
        for d in dets:
            sub_l = lab[d.y0:d.y1, d.x0:d.x1][d.mask]; sub_g = g[d.y0:d.y1, d.x0:d.x1][d.mask]
            gf = sub_g.mean() if len(sub_g) else 0
            if min_green and gf < min_green: continue
            T["ndet"] += 1
            ids = [i for i in np.unique(sub_l[sub_l > 0]) if (sub_l == i).sum() >= 0.3 * (lab == i).sum()]
            if gf < 0.3 or not ids: T["fp"] += 1; continue
            if len(ids) > 1: T["merged"] += 1
            for i in ids: hit.setdefault(i, []).append(d)
        T["found"] += len(hit)
        for i, ds in hit.items():
            if len(ds) > 1: T["split"] += 1
            u = np.zeros(lab.shape, bool)
            for d in ds: u[d.y0:d.y1, d.x0:d.x1] |= d.mask
            gi = lab == i; inter = (u & gi).sum()
            ious.append(inter / float((u | gi).sum())); cov.append(inter / float(gi.sum()))
    nf = len(res)
    return dict(recall=round(T["found"]/max(1, T["gt"]), 3), gt=T["gt"], fp_per_frame=round(T["fp"]/nf, 2), merged=T["merged"], split=T["split"],
                iou=round(float(np.mean(ious)), 3) if ious else 0, coverage=round(float(np.mean(cov)), 3) if cov else 0)
if __name__ == "__main__":
    res = pickle.load(open(sys.argv[1], "rb"))
    print("s/frame", round(np.mean([r["secs"] for r in res.values()]), 2))
    P = sorted({d[4] for r in res.values() for d in r["dets"]})
    print("BASELINE seedling+plant @0.4:", evaluate(res, ("seedling", "plant"), 0.4))
    for p in P:
        for thr in (0.2, 0.3, 0.4, 0.5):
            print(f"{p:20s} thr {thr}", evaluate(res, (p,), thr))
    for ps in (("seedling", "plant"), ("seedling", "leaf"), ("seedling", "plant", "leaf"), ("seedling", "small green plant"), ("seedling", "sprout")):
        for thr in (0.2, 0.3, 0.4):
            print(ps, thr, evaluate(res, ps, thr), "| green-gated:", evaluate(res, ps, thr, min_green=0.3))
