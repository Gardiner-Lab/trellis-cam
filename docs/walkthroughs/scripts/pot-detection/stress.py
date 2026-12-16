import sys, collections, importlib
import numpy as np, cv2
import ana
from ana import S, load, ref
def tref(boxes, v, W, H):
    """reference boxes under the variant; returns (boxes, valid region xyxy, ignore flags)"""
    b = np.array(boxes, float); c = np.array([W/2, H/2, W/2, H/2]); region = [0, 0, W, H]
    if v.startswith("zoom"):
        s = int(v[4:])/100; b = (b-c)*s+c; region = [W/2-W*s/2, H/2-H*s/2, W/2+W*s/2, H/2+H*s/2]
    elif v.startswith("crop"):
        s = int(v[4:])/100; b = (b-c)/s+c
    elif v.startswith("rot"):
        M = cv2.getRotationMatrix2D((W/2, H/2), float(v[3:]), 1.0); out = []
        for x0, y0, x1, y1 in b:
            p = np.array([[x0, y0, 1], [x1, y0, 1], [x1, y1, 1], [x0, y1, 1]]) @ M.T
            out.append([p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()])
        b = np.array(out)
    ign = [(x0 < 10 or y0 < 10 or x1 > W-10 or y1 > H-10) for x0, y0, x1, y1 in b]
    return b.tolist(), region, ign
def evaluate(d, fn, v, iou_thr=0.5):
    """fn(dets, trays, W, H) -> list of boxes. Returns recall, fp/frame, mean iou, frames perfect"""
    tp = fn_ = fp = 0; ious = []; perfect = 0
    for (name, stem), r in d["res"].items():
        H, W = r["shape"]
        rb, region, ign = tref(ref(name, stem, W, H), v, W, H)
        kb = fn(r["dets"], r["trays"], W, H)
        kb = [k for k in kb if region[0] <= (k[0]+k[2])/2 <= region[2] and region[1] <= (k[1]+k[3])/2 <= region[3]]
        m = S.match(kb, rb, iou_thr)
        mi = {i for i, _, _ in m}; mj = {j for _, j, _ in m}
        t = sum(1 for j in mj if not ign[j]); f_n = sum(1 for j in range(len(rb)) if j not in mj and not ign[j])
        # unmatched kept that overlap an ignored ref are not FPs
        f_p = sum(1 for i in range(len(kb)) if i not in mi and not any(ign[j] and S.box_iou(kb[i], rb[j]) > 0.2 for j in range(len(rb))))
        tp += t; fn_ += f_n; fp += f_p; ious += [x[2] for x in m if not ign[x[1]]]; perfect += (f_n == 0 and f_p == 0)
    n = len(d["res"])
    return dict(recall=round(tp/max(1, tp+fn_), 3), fp_per_frame=round(fp/n, 2), iou=round(float(np.mean(ious)) if ious else 0, 3), perfect=f"{perfect}/{n}")
def baseline(ps=("plant pot", "pot with soil"), thr=0.5, f=1, k=7):
    def fn(dets, trays, W, H):
        o = S.split_parts
        S.split_parts = lambda m, a, f_=f, k_=k: o(m, a, f_, k_)
        try:
            kept, _, _ = S.filter_pots([x for x in dets if x[0] in ps], [t for t in trays if t[0] >= 0.6], W, H, thr)
        finally:
            S.split_parts = o
        return [x["box"] for x in kept]
    return fn
if __name__ == "__main__":
    for v in sys.argv[1:]:
        d = load(f"raw_{v}.pkl")
        print(v, "baseline", evaluate(d, baseline(), v), flush=True)
