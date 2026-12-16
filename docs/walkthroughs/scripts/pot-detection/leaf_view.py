import sys, pickle, numpy as np, cv2
import leaf_ana as L
from leaf_ana import Detection, mask_nms
res = pickle.load(open(sys.argv[1], "rb")); k = list(res)[int(sys.argv[2])]; r = res[k]; thr = float(sys.argv[4]) if len(sys.argv) > 4 else 0.4
img, g, lab, n = L.gt_for(r)
dets = mask_nms([Detection(x, y, m, s, l) for x, y, m, s, l in r["dets"] if l in ("seedling", "plant") and s >= thr], 0.5, 0.85)
vis = cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
c, _ = cv2.findContours(cv2.resize((lab > 0).astype(np.uint8), None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); cv2.drawContours(vis, c, -1, (0, 0, 255), 1)
for d in dets:
    full = np.zeros(lab.shape, np.uint8); full[d.y0:d.y1, d.x0:d.x1] = d.mask
    c, _ = cv2.findContours(cv2.resize(full, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); cv2.drawContours(vis, c, -1, (0, 255, 255), 1)
    cv2.putText(vis, f"{d.score:.2f}", (2*d.x0, 2*d.y0-3), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
print(k, "gt", n, "dets", len(dets)); cv2.imwrite(sys.argv[3], vis)
