import json, sys, numpy as np
sys.path.insert(0, "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam/desktop/trellis_pots")
import sam_label as S
D = "/Users/Gardi004/Documents/Trellis-Projects/trellis-cam-data/"
def frames(p, key="frames"):
    d = json.load(open(D + p)); return d.get(key, d), d.get("info")
new, info = frames(sys.argv[1]); print({k: info[k] for k in ("count_hist", "rejected", "n_frames", "n_frames_tiled", "s_per_frame_wall", "s_per_frame_model", "n_skipped_dark")})
ref = S.load_classical(D + sys.argv[2]); refw = float(sys.argv[3])
ious = []; d_edge = []; un = 0
for name, v in new.items():
    rb = [[c * v["W"] / refw for c in b] for b in ref[name]]
    m = S.match(v["boxes"], rb); un += len(v["boxes"]) + len(rb) - 2 * len(m)
    ious += [x[2] for x in m]; d_edge += [abs(a - b) for i, j, _ in m for a, b in zip(v["boxes"][i], rb[j])]
print(sys.argv[2], "frames", len(new), "unmatched", un, "mean IoU %.4f min %.3f" % (np.mean(ious), np.min(ious)), "edge diff px mean %.2f p99 %.1f max %.1f" % (np.mean(d_edge), np.percentile(d_edge, 99), np.max(d_edge)))
sc = np.concatenate([v["scores"] for v in new.values()]); print("score min %.3f p1 %.3f median %.3f" % (sc.min(), np.percentile(sc, 1), np.median(sc)))
