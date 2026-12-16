#!/usr/bin/env python3
"""Can this Pi run the leaf model overnight? Measures memory, speed and heat.

    python3 pi_leaf_bench.py MODEL.onnx CROPS_DIR [--threads 2] [--limit 0] [--expected expected.json]

Needs only what the camera already has: onnxruntime, numpy, Pillow. Runs MODEL on every crop in
CROPS_DIR and prints, then writes to leaf_bench_<model>.json next to this script:
  - free memory before, the job's peak memory, and the lowest free memory seen during the run
  - seconds per crop (median, slowest) and the time one day's crops would take
  - CPU temperature at start and end, and whether the Pi throttled
  - with --expected: on how many crops the leaf count matches the count from the desktop

Run it twice: with the camera service running, and with it stopped
(sudo systemctl stop trellis-cam ... sudo systemctl start trellis-cam).
It runs on a Mac or PC too (memory and heat lines are then partly empty).
"""
from __future__ import annotations

import argparse
import json
import platform
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path


def mem_available_mb():
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return None


def mem_total_mb():
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return None


def peak_rss_mb() -> int:
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(v / 2**20) if sys.platform == "darwin" else int(v / 1024)  # macOS: bytes, Linux: KB


def temperature_c():
    try:
        return round(int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000, 1)
    except (OSError, ValueError):
        return None


def throttled():
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=5).stdout
        return out.strip().split("=")[-1] or None
    except (OSError, subprocess.SubprocessError):
        return None


def service_active():
    try:
        return subprocess.run(["systemctl", "is-active", "trellis-cam"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model", type=Path)
    ap.add_argument("crops", type=Path)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="only the first N crops (0 = all)")
    ap.add_argument("--expected", type=Path, help="expected.json: {crop file: leaf count} from the desktop")
    ap.add_argument("--crops-per-day", type=int, default=1920, help="for the time estimate (20 pots x 96 photos)")
    a = ap.parse_args(argv)

    report = {"model": a.model.name, "machine": platform.machine(), "platform": platform.platform(),
              "threads": a.threads, "mem_total_mb": mem_total_mb(), "mem_available_before_mb": mem_available_mb(),
              "temp_start_c": temperature_c(), "throttled_start": throttled(), "camera_service": service_active()}
    import numpy as np
    import onnxruntime as ort
    from PIL import Image

    so = ort.SessionOptions()
    so.intra_op_num_threads = a.threads
    so.inter_op_num_threads = 1
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.enable_cpu_mem_arena = False   # give memory back between crops instead of keeping a pool
    so.enable_mem_pattern = False
    t0 = time.perf_counter()
    sess = ort.InferenceSession(str(a.model), so, providers=["CPUExecutionProvider"])
    size = int(sess.get_inputs()[0].shape[-1])
    report.update(onnxruntime=ort.__version__, input_px=size, load_s=round(time.perf_counter() - t0, 2),
                  rss_after_load_mb=peak_rss_mb())
    files = sorted(p for p in a.crops.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if a.limit:
        files = files[:a.limit]
    if not files:
        print(f"no images in {a.crops}")
        return 2
    expected = json.load(open(a.expected)) if a.expected else {}
    times, counts, low = [], {}, report["mem_available_before_mb"]
    for i, f in enumerate(files, 1):
        img = Image.open(f).convert("RGB").resize((size, size), Image.BILINEAR)
        x = np.ascontiguousarray(np.asarray(img, dtype=np.float32).transpose(2, 0, 1) / 255.0)
        t = time.perf_counter()
        scores = sess.run(["scores"], {"image": x})[0]
        times.append(time.perf_counter() - t)
        counts[f.name] = int((scores >= 0.5).sum())
        m = mem_available_mb()
        low = min(low, m) if (low is not None and m is not None) else (m if low is None else low)
        if i % 10 == 0 or i == len(files):
            print(f"{i}/{len(files)}  {times[-1]:.1f} s  peak {peak_rss_mb()} MB  free {m} MB  {temperature_c()} C", flush=True)
    med = statistics.median(times)
    report.update(crops=len(files), s_per_crop_median=round(med, 2), s_per_crop_max=round(max(times), 2),
                  hours_per_day_of_crops=round(med * a.crops_per_day / 3600, 2), crops_per_day=a.crops_per_day,
                  peak_rss_mb=peak_rss_mb(), mem_available_lowest_mb=low, mem_available_after_mb=mem_available_mb(),
                  temp_end_c=temperature_c(), throttled_end=throttled())
    if expected:
        both = [k for k in counts if k in expected]
        report["leaf_count_matches"] = sum(counts[k] == expected[k] for k in both)
        report["leaf_count_compared"] = len(both)
    report["leaf_counts"] = counts
    out = Path(__file__).resolve().parent / f"leaf_bench_{a.model.stem}{'_svc-' + report['camera_service'] if report['camera_service'] else ''}.json"
    out.write_text(json.dumps(report, indent=1))
    print("\n--- result ---")
    for k in ("model", "input_px", "threads", "camera_service", "mem_total_mb", "mem_available_before_mb", "peak_rss_mb",
              "mem_available_lowest_mb", "s_per_crop_median", "s_per_crop_max", "hours_per_day_of_crops",
              "temp_start_c", "temp_end_c", "throttled_end", "leaf_count_matches", "leaf_count_compared"):
        if k in report:
            print(f"{k:26} {report[k]}")
    print(f"saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
