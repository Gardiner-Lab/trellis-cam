import sys, csv, time, pickle
sys.path.insert(0, "desktop/trellis_pots")
import numpy as np, cv2
import sam_label as SL
L = "../trellis-cam-data/leaves"
rows = list(csv.DictReader(open(f"{L}/manifest.csv")))
want = [("0005", p, "f2640") for p in ("P01", "P04", "P10", "P14", "P18", "P19", "P03", "P09")] + [("0004", "P01", "f0001"), ("0004", "P17", "f2055")]
sel = [r for w in want for r in rows if (r["seq"], r["pot"], r["frame"]) == w]
proc = SL.load_processor("mps", 0.2)
res = {}
for prompt in ("leaf", "green leaf"):
    t0 = time.time()
    for r in sel:
        bgr = cv2.imread(f"{L}/{r['split']}/{r['batch']}/{r['file']}")
        rgb = cv2.cvtColor(cv2.resize(bgr, (1008, 1008), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB)
        dets, _ = SL.run_batch(proc, [rgb], [prompt], 1.0, tray_prompt="")[0]
        res[(prompt, r["file"])] = [(s, cv2.resize(m.astype(np.uint8), bgr.shape[1::-1], interpolation=cv2.INTER_NEAREST).astype(bool)) for _, s, m in dets]
    print(prompt, round((time.time() - t0) / len(sel), 2), "s/crop")
pickle.dump((sel, res), open(sys.argv[1] + "/leaf_proto.pkl", "wb"))
cols = [(255, 80, 80), (80, 255, 255), (255, 80, 255), (80, 160, 255), (255, 255, 80), (160, 80, 255), (80, 255, 80), (255, 160, 80)]
for prompt in ("leaf", "green leaf"):
    tiles = []
    for r in sel:
        bgr = cv2.resize(cv2.imread(f"{L}/{r['split']}/{r['batch']}/{r['file']}"), (384, 384), interpolation=cv2.INTER_CUBIC)
        raw = bgr.copy(); n = 0
        for k, (s, m) in enumerate(sorted(res[(prompt, r["file"])], key=lambda d: -d[0])):
            if s < 0.4: continue
            n += 1
            mm = cv2.resize(m.astype(np.uint8), (384, 384), interpolation=cv2.INTER_NEAREST)
            cs, _ = cv2.findContours(mm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(bgr, cs, -1, cols[k % len(cols)], 1)
        cv2.putText(bgr, f"{r['pot']} n={n}", (5, 18), 0, 0.5, (255, 255, 255), 1)
        tiles.append(np.vstack([raw, bgr]))
    cv2.imwrite(sys.argv[1] + f"/leaf_proto_{prompt.replace(' ', '_')}.jpg", np.hstack(tiles[:5])); cv2.imwrite(sys.argv[1] + f"/leaf_proto_{prompt.replace(' ', '_')}_b.jpg", np.hstack(tiles[5:]))
    print(prompt, [(r["pot"], [round(s, 2) for s, _ in sorted(res[(prompt, r["file"])], key=lambda d: -d[0])][:8]) for r in sel])
