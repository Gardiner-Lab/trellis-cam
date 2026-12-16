import sys, pickle, numpy as np, cv2, collections
import leaf_ana as L
from leaf_ana import Detection, mask_nms
res = pickle.load(open(sys.argv[1], "rb")); out = []; miss = collections.Counter()
for k, r in res.items():
    img, g, lab, n = L.gt_for(r)
    dets = mask_nms([Detection(x, y, m, s, l) for x, y, m, s, l in r["dets"] if l in ("seedling", "plant") and s >= 0.4], 0.5, 0.85)
    hit = set()
    for d in dets:
        sl = lab[d.y0:d.y1, d.x0:d.x1][d.mask]; gf = g[d.y0:d.y1, d.x0:d.x1][d.mask].mean()
        ids = [i for i in np.unique(sl[sl > 0]) if (sl == i).sum() >= 0.3 * (lab == i).sum()]; hit |= set(ids)
        if gf < 0.3 or not ids: out.append((k[1], d.x0, d.y0, d.w, d.h, round(d.score, 2), round(float(gf), 2), len(ids)))
    for i in range(1, n + 1):
        if i not in hit: miss[int((lab == i).sum())] += 1
print("FPs (frame,x,y,w,h,score,green,ids):"); [print(" ", o) for o in out]
print("missed pseudo-GT blob areas (px): ", sorted(miss.items()))
