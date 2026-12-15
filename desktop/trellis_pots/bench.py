"""Benchmark an exported pot model with onnxruntime on the CPU (default 4 threads).

Reports per-image latency (pre / model / post), peak RSS and box counts (and the label count when a
YOLO labels/ file exists next to images/). Imports only the standard library + onnx_infer (numpy,
Pillow, onnxruntime), so bench.py + onnx_infer.py can be copied to the Pi together:

    python bench.py pots_int8.onnx IMAGES... | IMAGE_DIR [--threads 4] [--n 20] [--warmup 2] [--vis OUT_DIR]
    python -m trellis_pots.bench ...   (on the desktop)
"""
from __future__ import annotations

import argparse
import json
import platform
import resource
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from onnx_infer import PotDetector, letterbox, load_rgb, postprocess  # noqa: E402

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def rss_mb():
    """Current RSS in MB (Linux /proc; falls back to peak on macOS)."""
    try:
        for line in open("/proc/self/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return peak_rss_mb()


def peak_rss_mb():
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / 1024 / 1024 if sys.platform == "darwin" else r / 1024  # bytes on macOS, KB on Linux


def n_labels(img: Path):
    parts = list(img.parts)
    if "images" not in parts:
        return None
    i = len(parts) - 1 - parts[::-1].index("images")
    parts[i] = "labels"
    lp = Path(*parts).with_suffix(".txt")
    return sum(1 for l in lp.read_text().splitlines() if l.strip()) if lp.exists() else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model")
    ap.add_argument("images", nargs="+", help="image files or directories")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--conf", type=float, default=0.5)
    ap.add_argument("--iou", type=float, default=0.5)
    ap.add_argument("--n", type=int, default=20, help="max images")
    ap.add_argument("--warmup", type=int, default=2)
    ap.add_argument("--vis", help="write images with drawn boxes here")
    ap.add_argument("--json", help="write the full report here")
    a = ap.parse_args(argv)

    files = []
    for s in a.images:
        p = Path(s)
        files += sorted(f for f in p.rglob("*") if f.suffix.lower() in IMG_EXTS) if p.is_dir() else [p]
    files = files[:a.n]
    if not files:
        raise SystemExit("no images")

    rss0 = rss_mb()
    t = time.perf_counter()
    det = PotDetector(a.model, threads=a.threads, conf=a.conf, iou=a.iou)
    load_s = time.perf_counter() - t
    rss_loaded = rss_mb()

    for f in files[:a.warmup]:
        det(f)

    rows = []
    for f in files:
        t0 = time.perf_counter()
        im = load_rgb(f)
        chw, s, pad = letterbox(im, det.imgsz)
        t1 = time.perf_counter()
        raw = det.run_raw(chw)
        t2 = time.perf_counter()
        boxes, scores = postprocess(raw, s, pad, im.size, a.conf, a.iou)
        t3 = time.perf_counter()
        rows.append(dict(image=f.name, pre_ms=(t1 - t0) * 1e3, model_ms=(t2 - t1) * 1e3, post_ms=(t3 - t2) * 1e3,
                         total_ms=(t3 - t0) * 1e3, n_boxes=len(boxes), n_labels=n_labels(f)))
        if a.vis:
            from PIL import ImageDraw
            out = Path(a.vis); out.mkdir(parents=True, exist_ok=True)
            d = ImageDraw.Draw(im)
            for b, sc in zip(boxes, scores):
                d.rectangle([float(v) for v in b], outline=(255, 0, 0), width=3)
                d.text((float(b[0]) + 3, float(b[1]) + 2), f"{sc:.2f}", fill=(255, 0, 0))
            im.save(out / (f.stem + "_pots.jpg"), quality=85)

    def stat(k):
        v = [r[k] for r in rows]
        return dict(mean=round(statistics.mean(v), 1), median=round(statistics.median(v), 1), max=round(max(v), 1))

    lab = [(r["n_boxes"], r["n_labels"]) for r in rows if r["n_labels"] is not None]
    rep = dict(model=str(a.model), meta_version=det.meta.get("version"), size_mb=round(Path(a.model).stat().st_size / 1e6, 2),
               host=f"{platform.machine()} {platform.system()} py{platform.python_version()}",
               threads=a.threads, images=len(rows), load_s=round(load_s, 3),
               rss_mb=dict(before_load=round(rss0, 1), after_load=round(rss_loaded, 1), peak=round(peak_rss_mb(), 1)),
               latency_ms={k: stat(k) for k in ("pre_ms", "model_ms", "post_ms", "total_ms")},
               boxes=dict(total=sum(r["n_boxes"] for r in rows), per_image=[r["n_boxes"] for r in rows]),
               vs_labels=dict(images=len(lab), abs_count_error=sum(abs(b - l) for b, l in lab),
                              boxes=sum(b for b, _ in lab), labels=sum(l for _, l in lab)) if lab else None)
    print(json.dumps(rep, indent=2))
    if a.json:
        Path(a.json).write_text(json.dumps({**rep, "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
