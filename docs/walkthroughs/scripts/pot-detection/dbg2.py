import sys, argparse, collections, cv2, numpy as np
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop/trellis_pots")
import sam_label as S, raw, online
proc = S.load_processor("mps", 0.25)
A = argparse.Namespace(thr=0.5, side_frac=None, size_tol=list(S.SIZE_TOL), tile="auto", tile_below=S.TILE_BELOW, prompts=["plant pot", "pot with soil"], batch=4)
for name, f in online.files(["pots_sam:16", "pots_0005:8"])[::3]:
    bgr = raw.variant(cv2.imread(f), "zoom25"); rgb = bgr[..., ::-1].copy(); H, W = bgr.shape[:2]
    dets, trays = S.run_batch(proc, [rgb], A.prompts, 0.6)[0]
    sc = sorted([d[1] for d in dets])[-3:]
    c = S.candidates(dets, W, H, 0.25, (S.SIDE_LIMITS[0]*W, S.SIDE_LIMITS[1]*W), collections.Counter())
    kept, rej, tb, grid = S.detect_frame(proc, rgb, dets, trays, A)
    print(name, f[-9:], "ndets", len(dets), "top", np.round(sc, 2), "cand", len(c), "side", round(S.consensus_side(c), 1), "grid", grid, "kept", len(kept), rej, "trays", len(tb), flush=True)
