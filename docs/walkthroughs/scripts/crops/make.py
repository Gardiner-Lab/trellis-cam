import sys, json, glob, os
import cv2, numpy as np
sys.path.insert(0, "device")
from trellis_cam.pots import crop_window
out = sys.argv[1]
for name in ("pots_sam_v2", "pots_0005_sam_v2"):
    root = f"../trellis-cam-data/{name}"
    fr = json.load(open(f"{root}/boxes_sam.json"))["frames"]
    keys = sorted(fr)
    path = lambda k: glob.glob(f"{root}/images/*/{fr[k]['file']}")[0]
    ref = fr[keys[0]]
    W, H = ref["W"], ref["H"]
    # order: rows top to bottom (cluster by y centre), then left to right
    bx = sorted(ref["boxes"], key=lambda b: (b[1] + b[3]) / 2)
    rows, cur = [], [bx[0]]
    for b in bx[1:]:
        if (b[1] + b[3]) / 2 - (cur[-1][1] + cur[-1][3]) / 2 > 40: rows.append(cur); cur = [b]
        else: cur.append(b)
    rows.append(cur)
    boxes = [b for r in rows for b in sorted(r, key=lambda b: b[0])]
    wins = [crop_window(b, (W, H), 0.15) for b in boxes]
    def tile(img, w, label):
        t = cv2.resize(img[w[1]:w[3], w[0]:w[2]], (256, 256), interpolation=cv2.INTER_LANCZOS4)
        cv2.putText(t, label, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3)
        cv2.putText(t, label, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        return t
    img = cv2.imread(path(keys[0]))
    tiles = [tile(img, w, f"#{i+1} {w[2]-w[0]}px") for i, w in enumerate(wins)]
    while len(tiles) % 5: tiles.append(np.zeros_like(tiles[0]))
    sheet = np.vstack([np.hstack(tiles[i:i+5]) for i in range(0, len(tiles), 5)])
    cv2.imwrite(f"{out}/{name}_all_pots_{keys[0]}.jpg", sheet)
    # same fixed windows over time, 4 pots x 8 frames
    ks = [keys[int(i)] for i in np.linspace(0, len(keys) - 1, 8)]
    pots = [0, len(wins)//3, 2*len(wins)//3, len(wins)-1]
    strip = []
    for p in pots:
        strip.append(np.hstack([tile(cv2.imread(path(k)), wins[p], f"#{p+1} {k}") for k in ks]))
    cv2.imwrite(f"{out}/{name}_over_time.jpg", np.vstack(strip))
    print(name, len(keys), "frames", (W, H), "windows px:", sorted(w[2]-w[0] for w in wins))
