import sys, pickle, collections
from pathlib import Path
import numpy as np, cv2
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop/trellis_pots")
import sam_label as S
D = Path("/Users/Gardi004/Documents/Trellis-Projects/trellis-cam-data")
def load(p):
    d = pickle.load(open(p, "rb"))
    for k, v in d["res"].items():
        H, W = v["shape"]
        v["dets"] = [(p_, s, np.unpackbits(m)[:H*W].reshape(H, W).astype(bool)) for p_, s, m in v["dets"]]
    return d
def ref(name, stem, W, H):
    f = list((D / name / "labels").glob(f"*/{stem}.txt"))[0]
    a = np.loadtxt(f).reshape(-1, 5)
    return [[(c-w/2)*W, (r-h/2)*H, (c+w/2)*W, (r+h/2)*H] for _, c, r, w, h in a]
if __name__ == "__main__":
    d = load(sys.argv[1])
    orig_split = S.split_parts
    S.split_parts = lambda m, min_area, f=1, k=7: orig_split(m, min_area, f, k)
    for ps in [[p] for p in d["prompts"]] + [["plant pot", "pot with soil"]]:
        for thr in (0.5,):
            cnt = collections.Counter(); ious = []; rejt = collections.Counter(); smin = 1
            for (name, stem), v in d["res"].items():
                H, W = v["shape"]
                dets = [x for x in v["dets"] if x[0] in ps]
                kept, rej, _ = S.filter_pots(dets, [t for t in v["trays"] if t[0] >= 0.6], W, H, thr)
                rejt.update(rej)
                r = ref(name, stem, W, H)
                m = S.match([k["box"] for k in kept], r)
                cnt[(name, len(kept), len(m))] += 1; ious += [x[2] for x in m]
                if kept: smin = min(smin, min(k["score"] for k in kept))
            print(ps, thr, dict(cnt), "iou %.3f" % np.mean(ious), "minscore %.2f" % smin, dict(rejt))
