import sys, json, glob
import cv2, numpy as np
sys.path.insert(0, "device")
from trellis_cam.pots import crop_window
out = sys.argv[1]
root = "../trellis-cam-data/pots_sam_v2"
fr = json.load(open(f"{root}/boxes_sam.json"))["frames"]
ref = fr["f0001"]; W, H = ref["W"], ref["H"]
img = cv2.imread(glob.glob(f"{root}/images/*/f0001.jpg")[0])
boxes = sorted(ref["boxes"], key=lambda b: (round((b[1]+b[3])/2/60), b[0]))
pick = [boxes[i] for i in (2, 7, 8, 9, 10, 13, 16, 19)]
def tile(b, margin, mask, label):
    w = crop_window(b, (W, H), margin)
    src = img
    if mask:
        dim = (img * 0.25 + 96).astype(np.uint8)   # flat grey wash outside the pot box
        src = dim.copy(); src[b[1]:b[3], b[0]:b[2]] = img[b[1]:b[3], b[0]:b[2]]
    t = cv2.resize(src[w[1]:w[3], w[0]:w[2]], (256, 256), interpolation=cv2.INTER_LANCZOS4)
    cv2.putText(t, label, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3)
    cv2.putText(t, label, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
    return t
rows = [("A margin 0.15", 0.15, False), ("B margin 0", 0.0, False), ("C 0.15 + greyed", 0.15, True)]
cv2.imwrite(f"{out}/crop_variants.jpg", np.vstack([np.hstack([tile(b, m, k, l) for b in pick]) for l, m, k in rows]))
