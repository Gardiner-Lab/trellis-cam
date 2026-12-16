import sys, cv2, numpy as np
from ana import load, S
import stress
v, key_i, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
d = load(f"raw_{v}.pkl"); keys = list(d["res"]); k = keys[key_i]; r = d["res"][k]
H, W = r["shape"]
import raw
img = raw.variant(cv2.imread(r["file"]), v)
o = S.split_parts; S.split_parts = lambda m, a, f=1, k=7: o(m, a, f, k)
kept, rej, trays = S.filter_pots([x for x in r["dets"] if x[0] in ("plant pot", "pot with soil")], [t for t in r["trays"] if t[0] >= .6], W, H, 0.5)
print(k, len(kept), rej)
for x in r["dets"]:
    if x[0] == "plant pot" and x[1] >= 0.3:
        c, _ = cv2.findContours(x[2].astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(img, c, -1, (0, 255, 255), 1)
for x in kept:
    b = x["box"]; cv2.rectangle(img, (b[0], b[1]), (b[2]-1, b[3]-1), (0, 255, 0), 1)
if len(sys.argv) > 4:
    x0, y0, x1, y1 = map(int, sys.argv[4:8]); img = cv2.resize(img[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
cv2.imwrite(out, img)
