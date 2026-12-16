"""Cache raw SAM outputs: python raw.py OUT.pkl --prompts ... --frames list --variant name"""
import sys, pickle, argparse, time, glob
from pathlib import Path
import numpy as np, cv2
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop/trellis_pots")
import sam_label as S
D = Path("/Users/Gardi004/Documents/Trellis-Projects/trellis-cam-data")

def variant(bgr, v):
    H, W = bgr.shape[:2]
    if v == "orig": return bgr
    if v.startswith("zoom"):          # zoomXX: scale to XX% pasted centred on a blurred/grey canvas
        s = int(v[4:]) / 100
        sm = cv2.resize(bgr, (round(W*s), round(H*s)), interpolation=cv2.INTER_AREA)
        can = cv2.resize(cv2.GaussianBlur(bgr, (0, 0), 25), (W, H))
        can = cv2.copyMakeBorder(sm, (H-sm.shape[0])//2, H-sm.shape[0]-(H-sm.shape[0])//2, (W-sm.shape[1])//2, W-sm.shape[1]-(W-sm.shape[1])//2, cv2.BORDER_REFLECT_101)
        return can
    if v.startswith("crop"):          # cropXX: centre crop XX% then upscale (camera closer)
        s = int(v[4:]) / 100
        h, w = round(H*s), round(W*s); y, x = (H-h)//2, (W-w)//2
        return cv2.resize(bgr[y:y+h, x:x+w], (W, H), interpolation=cv2.INTER_CUBIC)
    if v.startswith("rot"):
        M = cv2.getRotationMatrix2D((W/2, H/2), float(v[3:]), 1.0)
        return cv2.warpAffine(bgr, M, (W, H), borderMode=cv2.BORDER_CONSTANT, borderValue=(150, 150, 150))
    if v.startswith("dim"):
        return np.clip(bgr.astype(np.float32) * int(v[3:]) / 100, 0, 255).astype(np.uint8)
    if v == "purple":                 # grow-light cast
        return np.clip(bgr.astype(np.float32) * np.array([1.15, 0.45, 1.1]), 0, 255).astype(np.uint8)
    raise ValueError(v)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--prompts", nargs="+", required=True)
    ap.add_argument("--sets", nargs="+", default=["pots_sam:40", "pots_0005:20"])
    ap.add_argument("--variant", default="orig"); ap.add_argument("--floor", type=float, default=0.2)
    ap.add_argument("--batch", type=int, default=4)
    a = ap.parse_args()
    files = []
    for s in a.sets:
        name, n = s.split(":")
        fs = sorted(glob.glob(str(D / name / "images" / "*" / "*.jpg")), key=lambda p: Path(p).stem)
        n = int(n) or len(fs)
        files += [(name, fs[i]) for i in np.unique(np.linspace(0, len(fs)-1, n).round().astype(int))]
    S.TRAY_PROMPT = "metal tray"
    proc = S.load_processor("mps", a.floor)
    res = {}; t0 = time.time()
    for b in range(0, len(files), a.batch):
        chunk = files[b:b+a.batch]
        imgs = [variant(cv2.imread(f), a.variant) for _, f in chunk]
        out = S.run_batch(proc, [x[..., ::-1].copy() for x in imgs], a.prompts, a.floor)
        for (name, f), (dets, trays) in zip(chunk, out):
            res[(name, Path(f).stem)] = {"file": f, "dets": [(p, s, np.packbits(m)) for p, s, m in dets], "trays": trays, "shape": imgs[0].shape[:2]}
        print(b, len(files), round(time.time()-t0), flush=True)
    pickle.dump({"prompts": a.prompts, "variant": a.variant, "res": res}, open(a.out, "wb"))
if __name__ == "__main__":
    main()
