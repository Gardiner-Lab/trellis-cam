"""Leaf/seedling study with the real Sam3Backend on MPS. Caches raw (pre-NMS) detections per tile config."""
import os, sys, glob, pickle, time
from pathlib import Path
import numpy as np, cv2
os.environ["SAM3_DEVICE"] = "mps"; os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop")
from trellis_segment.backends import sam3 as B
from trellis_segment.backends.color import excess_green
D = Path("/Users/Gardi004/Documents/Trellis-Projects/trellis-cam-data")
CK = "/Users/Gardi004/Documents/ACT3d/models/sam3.1/sam3.1_multiplex.pt"
PROMPTS = ["seedling", "plant", "leaf", "small green plant", "green leaves", "sprout", "rosette"]
def frames(sets=("pots_sam:12", "pots_0005:6")):
    out = []
    for s in sets:
        name, n = s.split(":"); fs = sorted(glob.glob(str(D / name / "images" / "*" / "*.jpg")), key=lambda p: Path(p).stem)
        out += [(name, fs[i]) for i in np.unique(np.linspace(0, len(fs)-1, int(n)).round().astype(int))]
    return out
def pots(name, f, W, H):
    a = np.loadtxt(list((D / name / "labels").glob(f"*/{Path(f).stem}.txt"))[0]).reshape(-1, 5)
    return [[int((c-w/2)*W), int((r-h/2)*H), int((c+w/2)*W), int((r+h/2)*H)] for _, c, r, w, h in a]
def crop_of(pb, W, H, m=25):
    b = np.array(pb); return max(0, b[:, 0].min()-m), max(0, b[:, 1].min()-m), min(W, b[:, 2].max()+m), min(H, b[:, 3].max()+m)
if __name__ == "__main__":
    tile = sys.argv[1]; out = sys.argv[2]; work = int(sys.argv[3]) if len(sys.argv) > 3 else 1008
    t = None if tile == "off" else tuple(int(v) for v in tile.split("x"))
    B.mask_nms = lambda dets, *a, **k: dets          # keep everything; NMS is applied in the analysis
    be = B.Sam3Backend(prompts=PROMPTS, score_threshold=0.15, checkpoint=CK, device="mps", tile=t, fp16=False, work_max_side=work)
    print(be.describe()["load_notes"], be.device)
    res = {}; t0 = time.time()
    for name, f in frames():
        bgr = cv2.imread(f); H, W = bgr.shape[:2]; pb = pots(name, f, W, H); x0, y0, x1, y1 = crop_of(pb, W, H)
        t1 = time.time(); dets = be.segment(bgr[y0:y1, x0:x1])
        res[(name, Path(f).stem)] = {"file": f, "crop": (x0, y0, x1, y1), "pots": pb, "secs": time.time() - t1,
                                     "dets": [(d.x0, d.y0, d.mask, d.score, d.label) for d in dets]}
        print(name, Path(f).stem, len(dets), round(time.time() - t0), flush=True)
    pickle.dump(res, open(out, "wb"))
