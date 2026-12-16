import sys, cv2, numpy as np, collections
from ana import load, S, ref
import stress, v2, raw
v = sys.argv[1]; d = load(f"raw_{v}.pkl"); tot = collections.Counter()
for i, (k, r) in enumerate(d["res"].items()):
    H, W = r["shape"]
    dets = [x for x in r["dets"] if x[0] in ("plant pot", "pot with soil")]
    kept, rej = v2.filter_v2(dets, [t for t in r["trays"] if t[0] >= .6], W, H, 0.5)
    tot.update(rej)
    if i == int(sys.argv[2]):
        print(k, len(kept), rej, "n dets", len(dets), "scores", np.round(sorted([x[1] for x in dets])[-25:], 2), "trays", [(round(s,2), [int(z) for z in b]) for s, b in r["trays"]][:8])
        img = raw.variant(cv2.imread(r["file"]), v)
        rb, region, ign = stress.tref(ref(k[0], k[1], W, H), v, W, H)
        for b in rb: cv2.rectangle(img, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 0, 255), 1)
        for x in dets:
            c, _ = cv2.findContours(x[2].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE); cv2.drawContours(img, c, -1, (0, 255, 255), 1)
        for x in kept:
            b = x["box"]; cv2.rectangle(img, (b[0], b[1]), (b[2]-1, b[3]-1), (0, 255, 0), 1)
        cv2.imwrite(f"dbg_{v}.jpg", img)
print(tot)
