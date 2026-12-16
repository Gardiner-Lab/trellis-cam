import sys, collections
import numpy as np, cv2
from ana import S, load
import stress

def split_parts(m, min_area, W):
    f = max(1, W // 960); k = max(3, int(round(0.0052 * W / f)) | 1)
    return S.split_parts(m, min_area, f, k)

def filter_v2(dets, trays, W, H, thr, side_frac=None, tol=(0.62, 1.6), aspect=1.55, min_fill=0.6, rot=True, mask_nms=True, consensus=True):
    rej = collections.Counter()
    lo, hi = (side_frac[0] * W, side_frac[1] * W) if side_frac else (0.012 * W, 0.35 * W)
    cand = []
    for p, s, m in dets:
        if s < thr: rej["score"] += 1; continue
        for part in split_parts(m, 0.25 * lo * lo, W):
            ys, xs = np.nonzero(part)
            if not len(xs): continue
            x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
            area = len(xs)
            if rot:
                c, _ = cv2.findContours(part[y0:y1, x0:x1].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                (_, _), (rw, rh), _ = cv2.minAreaRect(np.vstack(c))
                rw, rh = rw + 1, rh + 1
            else:
                rw, rh = x1 - x0, y1 - y0
            side = float(np.sqrt(rw * rh))
            if not (lo <= min(rw, rh) and max(rw, rh) <= hi): rej["size"] += 1; continue
            if max(rw, rh) / min(rw, rh) > aspect: rej["aspect"] += 1; continue
            if area / (rw * rh) < min_fill: rej["fill"] += 1; continue
            if x0 <= S.BORDER_PX*W/3840 or y0 <= S.BORDER_PX*W/3840 or x1 >= W - S.BORDER_PX*W/3840 or y1 >= H - S.BORDER_PX*W/3840: rej["border"] += 1; continue
            cand.append({"box": [x0, y0, x1, y1], "score": s, "prompt": p, "mask": part, "side": side, "area": area})
    # trays: clearly bigger than the pot they hold
    def in_tray(d):
        cx, cy = (d["box"][0] + d["box"][2]) / 2, (d["box"][1] + d["box"][3]) / 2
        tb = [b for s, b in trays if (b[2] - b[0]) > 1.8 * d["side"] and (b[3] - b[1]) > 1.8 * d["side"]]
        return (not tb) or any(t[0] - 0.03 * W <= cx <= t[2] + 0.03 * W and t[1] - 0.03 * W <= cy <= t[3] + 0.03 * W for t in tb)
    if trays:
        c2 = [d for d in cand if in_tray(d)]; rej["tray"] += len(cand) - len(c2); cand = c2
    if consensus and not side_frac and cand:
        sides = np.array([d["side"] for d in cand]); w = np.array([d["score"] for d in cand])
        o = np.argsort(sides); cw = np.cumsum(w[o]); med = sides[o][np.searchsorted(cw, cw[-1] / 2)]
        c2 = [d for d in cand if tol[0] * med <= d["side"] <= tol[1] * med]; rej["size"] += len(cand) - len(c2); cand = c2
    kept = []
    for d in sorted(cand, key=lambda d: -d["score"]):
        dup = False
        for k in kept:
            if S.box_iou(d["box"], k["box"]) <= 0.05: continue
            if mask_nms:
                x0, y0 = min(d["box"][0], k["box"][0]), min(d["box"][1], k["box"][1]); x1, y1 = max(d["box"][2], k["box"][2]), max(d["box"][3], k["box"][3])
                i = np.count_nonzero(d["mask"][y0:y1, x0:x1] & k["mask"][y0:y1, x0:x1])
                if i / (d["area"] + k["area"] - i) > 0.5 or i / min(d["area"], k["area"]) > 0.7: dup = True; break
            elif S.box_iou(d["box"], k["box"]) > 0.5 or S._contain(d["box"], k["box"]) > 0.7: dup = True; break
        if dup: rej["dup"] += 1; continue
        kept.append(d)
    return kept, rej

def mk(ps=("plant pot", "pot with soil"), thr=0.5, **kw):
    return lambda dets, trays, W, H: [x["box"] for x in filter_v2([d for d in dets if d[0] in ps], [t for t in trays if t[0] >= 0.6], W, H, thr, **kw)[0]]
if __name__ == "__main__":
    for v in sys.argv[1:]:
        d = load(f"raw_{v}.pkl")
        print(v, "baseline", stress.evaluate(d, stress.baseline(), v))
        print(v, "v2      ", stress.evaluate(d, mk(), v))
        print(v, "v2 norot", stress.evaluate(d, mk(rot=False), v))
        print(v, "v2 1prompt", stress.evaluate(d, mk(ps=("plant pot",)), v))
        print(v, "v2 3prompt", stress.evaluate(d, mk(ps=("plant pot","pot with soil","square plant pot")), v))
        print(v, "v2 thr.35", stress.evaluate(d, mk(thr=0.35), v), flush=True)
