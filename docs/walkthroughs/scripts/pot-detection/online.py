"""Online evaluation: old filter vs new (tile off / auto) on stress variants. python online.py v1 v2 ..."""
import sys, glob, argparse, time, collections
from pathlib import Path
import numpy as np, cv2
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop/trellis_pots")
import sam_label as S
import sam_label_old as O
import raw
from stress import tref
from ana import ref
D = raw.D
def files(sets):
    out = []
    for s in sets:
        name, n = s.split(":"); fs = sorted(glob.glob(str(D / name / "images" / "*" / "*.jpg")), key=lambda p: Path(p).stem)
        out += [(name, fs[i]) for i in np.unique(np.linspace(0, len(fs)-1, int(n) or len(fs)).round().astype(int))]
    return out
def score(kb, rb, region, ign, acc):
    kb = [k for k in kb if region[0] <= (k[0]+k[2])/2 <= region[2] and region[1] <= (k[1]+k[3])/2 <= region[3]]
    m = S.match(kb, rb, 0.5); mi = {i for i, _, _ in m}; mj = {j for _, j, _ in m}
    fn = sum(1 for j in range(len(rb)) if j not in mj and not ign[j])
    fp = sum(1 for i in range(len(kb)) if i not in mi and not any(ign[j] and S.box_iou(kb[i], rb[j]) > 0.2 for j in range(len(rb))))
    acc["tp"] += sum(1 for j in mj if not ign[j]); acc["fn"] += fn; acc["fp"] += fp; acc["n"] += 1; acc["perfect"] += (fn == 0 and fp == 0)
    acc["ious"] = acc.get("ious", []) + [x[2] for x in m if not ign[x[1]]]
def show(a):
    return "recall %.3f  fp/frame %.2f  iou %.3f  perfect %d/%d" % (a["tp"]/max(1, a["tp"]+a["fn"]), a["fp"]/a["n"], np.mean(a["ious"]) if a["ious"] else 0, a["perfect"], a["n"])
if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("variants", nargs="+"); ap.add_argument("--sets", nargs="+", default=["pots_sam:16", "pots_0005:8"])
    ap.add_argument("--thr", type=float, default=0.5); ap.add_argument("--dump", default=None)
    a0 = ap.parse_args()
    proc = S.load_processor("mps", 0.25)
    A = argparse.Namespace(thr=a0.thr, side_frac=None, size_tol=list(S.SIZE_TOL), tile="auto", tile_below=S.TILE_BELOW, prompts=["plant pot", "pot with soil"], batch=4)
    for v in a0.variants:
        acc = collections.defaultdict(lambda: collections.Counter()); tiles = collections.Counter(); t_auto = 0
        for name, f in files(a0.sets):
            bgr = raw.variant(cv2.imread(f), v); rgb = bgr[..., ::-1].copy(); H, W = bgr.shape[:2]
            dets, trays = S.run_batch(proc, [rgb], A.prompts, 0.6)[0]
            rb, region, ign = tref(ref(name, Path(f).stem, W, H), v, W, H)
            osp = O.split_parts; O.split_parts = lambda m, ma, f_=max(1, W//960), k_=5: osp(m, ma, f_, k_)   # old code, kernel scaled to the image like at 4K
            ko, _, _ = O.filter_pots(dets, trays, W, H, a0.thr); O.split_parts = osp
            score([k["box"] for k in ko], rb, region, ign, acc["old"])
            A.tile = "off"; kn, _, _, _ = S.detect_frame(proc, rgb, dets, trays, A)
            score([k["box"] for k in kn], rb, region, ign, acc["new tile=off"])
            t = time.time(); A.tile = "auto"; ka, _, _, grid = S.detect_frame(proc, rgb, dets, trays, A); t_auto += time.time() - t
            score([k["box"] for k in ka], rb, region, ign, acc["new tile=auto"]); tiles[grid] += 1
            if a0.dump and name == "pots_sam" and acc["old"]["n"] == 1:
                img = bgr.copy()
                for b in rb: cv2.rectangle(img, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 0, 255), 1)
                for k in ko: b = k["box"]; cv2.rectangle(img, (b[0]+2, b[1]+2), (b[2]-3, b[3]-3), (255, 0, 255), 1)
                img = S.overlay(img, ka, 1.0)
                cv2.imwrite(f"{a0.dump}_{v}.jpg", img)
        for k, x in acc.items(): print(f"{v:8s} {k:14s} {show(x)}", flush=True)
        print(f"{v:8s} tiles {dict(tiles)}  auto extra {t_auto/acc['old']['n']:.2f} s/frame", flush=True)
