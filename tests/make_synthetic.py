"""Generate synthetic plant-cam frames in the device layout (for testing the renderer and dashboard).

Each frame shows a static textured scene with a growing green "plant", shifted by a random
sub-pixel translation and multiplied by a random brightness/colour flicker. The injected values are
stored in each sidecar under "synthetic".

    python tests/make_synthetic.py OUT_DIR [--count 30] [--size 960x540] [--dark 0] [--seed 1]
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np

CAMERA_ID = "synthcam"
LOCAL_TZ = timezone(timedelta(hours=1))


def _background(w: int, h: int, rng: np.random.Generator) -> np.ndarray:
    noise = rng.normal(0, 1, (h // 8 + 1, w // 8 + 1, 3)).astype(np.float32)
    tex = cv2.resize(noise, (w, h), interpolation=cv2.INTER_CUBIC)
    bg = np.clip(120 + tex * np.float32([18, 22, 28]), 0, 255).astype(np.uint8)  # greyish-brown
    for x in range(0, w, w // 12):  # trellis grid
        cv2.line(bg, (x, 0), (x, h), (60, 80, 110), max(1, w // 400), cv2.LINE_AA)
    for y in range(0, h, h // 8):
        cv2.line(bg, (0, y), (w, y), (60, 80, 110), max(1, w // 400), cv2.LINE_AA)
    pot = np.array([[w * .4, h * .78], [w * .6, h * .78], [w * .57, h * .98], [w * .43, h * .98]], np.int32)
    cv2.fillPoly(bg, [pot], (40, 70, 150), cv2.LINE_AA)
    cv2.circle(bg, (int(w * .15), int(h * .25)), int(h * .08), (200, 200, 210), -1, cv2.LINE_AA)
    return bg


def _draw_plant(img: np.ndarray, growth: float, ox: int, oy: int) -> None:
    h, w = img.shape[0] - 2 * oy, img.shape[1] - 2 * ox
    base = (ox + w // 2, oy + int(h * 0.78))
    top = (base[0], int(base[1] - growth * h * 0.6))
    cv2.line(img, base, top, (30, 140, 40), max(2, w // 200), cv2.LINE_AA)
    n_leaves = int(1 + growth * 8)
    for k in range(n_leaves):
        t = (k + 1) / (n_leaves + 1)
        cy = int(base[1] + (top[1] - base[1]) * t)
        size = int(w * 0.05 * growth * (1.2 - t * 0.5)) + 2
        side = 1 if k % 2 else -1
        cv2.ellipse(img, (base[0] + side * size, cy), (size, max(1, size // 2)), side * -20, 0, 360,
                    (40, 170 + 10 * (k % 3), 50), -1, cv2.LINE_AA)


def generate(out_dir: Path, count: int = 30, size=(960, 540), dark: int = 0, seed: int = 1,
             max_shift: float = 0.012, flicker: float = 0.25) -> list:
    """Write ``count`` frames; the last ``dark`` frames are night-dark. Returns injected params."""
    rng = np.random.default_rng(seed)
    w, h = size
    m = int(max(w, h) * max_shift) + 4
    bg = _background(w + 2 * m, h + 2 * m, rng)
    t0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    out_dir = Path(out_dir)
    params = []
    log = ["timestamp_utc,file"]
    for i in range(count):
        ts = t0 + timedelta(minutes=10 * i)
        scene = bg.copy()
        _draw_plant(scene, 0.15 + 0.85 * i / max(1, count - 1), m, m)
        dx, dy = rng.uniform(-1, 1, 2) * max(w, h) * max_shift
        # frame(x) = scene(x - d + m): scene content appears shifted by +d
        M = np.float32([[1, 0, m - dx], [0, 1, m - dy]])
        img = cv2.warpAffine(scene, M, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        gain = 1 + rng.uniform(-flicker, flicker)
        if i >= count - dark:
            gain = 0.03
        cgain = gain * (1 + rng.uniform(-0.04, 0.04, 3))
        img = img.astype(np.float32) * cgain + rng.normal(0, 2, img.shape)
        img = np.clip(img, 0, 255).astype(np.uint8)

        stem = f"{CAMERA_ID}_{ts:%Y%m%dT%H%M%SZ}"
        day = out_dir / f"{ts.astimezone(LOCAL_TZ):%Y-%m-%d}"
        day.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(day / f"{stem}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        side = {"timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "timestamp_local": ts.astimezone(LOCAL_TZ).isoformat(),
                "camera_id": CAMERA_ID, "width": w, "height": h,
                "synthetic": {"dx": float(dx), "dy": float(dy), "gain": [float(g) for g in cgain]}}
        (day / f"{stem}.json").write_text(json.dumps(side, indent=2), encoding="utf-8")
        log.append(f"{side['timestamp_utc']},{day.name}/{stem}.jpg")
        params.append(side)
        if i == 0:  # device-style thumbnail that the renderer must ignore
            (out_dir / ".thumbs").mkdir(exist_ok=True)
            cv2.imwrite(str(out_dir / ".thumbs" / f"{stem}.jpg"), cv2.resize(img, (w // 8, h // 8)))
    (out_dir / "captures.csv").write_text("\n".join(log) + "\n", encoding="utf-8")
    return params


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--size", default="960x540")
    ap.add_argument("--dark", type=int, default=0, help="make the last N frames dark")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    w, h = (int(v) for v in a.size.lower().split("x"))
    generate(a.out_dir, a.count, (w, h), a.dark, a.seed)
    print(f"wrote {a.count} frames to {a.out_dir}")


if __name__ == "__main__":
    main()
