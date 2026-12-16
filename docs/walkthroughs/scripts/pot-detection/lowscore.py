import sys, argparse, collections, cv2, numpy as np
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop/trellis_pots")
import sam_label as S, raw, online
from stress import tref
from ana import ref
proc = S.load_processor("mps", 0.25)
A = argparse.Namespace(thr=0.5, side_frac=None, size_tol=list(S.SIZE_TOL), tile="auto", tile_below=S.TILE_BELOW, prompts=["plant pot", "pot with soil"], batch=4)
for v in sys.argv[1:]:
    inside = []; outside = []
    for name, f in online.files(["pots_sam:16", "pots_0005:8"]):
        bgr = raw.variant(cv2.imread(f), v); rgb = bgr[..., ::-1].copy(); H, W = bgr.shape[:2]
        dets, trays = S.run_batch(proc, [rgb], A.prompts, 0.6)[0]
        kept, rej, tb, grid = S.detect_frame(proc, rgb, dets, trays, A)
        _, region, _ = tref(ref(name, f.split("/")[-1][:-4], W, H), v, W, H)
        for k in kept:
            b = k["box"]; (inside if region[0] <= (b[0]+b[2])/2 <= region[2] and region[1] <= (b[1]+b[3])/2 <= region[3] else outside).append(k["score"])
    i, o = np.array(inside), np.array(outside)
    print(v, "inside scored region: n", len(i), "min %.2f" % i.min(), "| outside (mirror padding): n", len(o), "score<0.7:", int((o < 0.7).sum()), "score<0.6:", int((o < 0.6).sum()), "min %.2f" % (o.min() if len(o) else 0), flush=True)
