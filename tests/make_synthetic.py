"""Generate synthetic plant-cam frames in the device layout (for testing the renderer and
``generate_tray`` for trellis_segment).

Each frame shows a static textured scene with a growing green "plant", shifted by a random
sub-pixel translation and multiplied by a random brightness/colour flicker. The injected values are
stored in each sidecar under "synthetic".

    python tests/make_synthetic.py OUT_DIR [--count 30] [--size 960x540] [--dark 0] [--seed 1]
                                   [--layout flat|days|mixed]

Layouts: ``flat`` (current firmware: every photo directly in OUT_DIR), ``days`` (legacy
``YYYY-MM-DD/`` local-date day folders) and ``mixed`` (first half in day folders, the rest flat, as
after a firmware update).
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
LAYOUTS = ("flat", "days", "mixed")


def frame_dir(out_dir: Path, ts: datetime, i: int, count: int, layout: str = "flat") -> Path:
    """Folder of frame ``i`` of ``count`` in the given layout (created)."""
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}")
    legacy = layout == "days" or (layout == "mixed" and i < count // 2)
    d = Path(out_dir) / f"{ts.astimezone(LOCAL_TZ):%Y-%m-%d}" if legacy else Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d


def rel_file(out_dir: Path, p: Path) -> str:
    return p.relative_to(out_dir).as_posix()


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
             max_shift: float = 0.012, flicker: float = 0.25, layout: str = "flat") -> list:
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
        day = frame_dir(out_dir, ts, i, count, layout)
        cv2.imwrite(str(day / f"{stem}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        side = {"timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "timestamp_local": ts.astimezone(LOCAL_TZ).isoformat(),
                "camera_id": CAMERA_ID, "width": w, "height": h,
                "synthetic": {"dx": float(dx), "dy": float(dy), "gain": [float(g) for g in cgain]}}
        (day / f"{stem}.json").write_text(json.dumps(side, indent=2), encoding="utf-8")
        log.append(f"{side['timestamp_utc']},{rel_file(out_dir, day / (stem + '.jpg'))}")
        params.append(side)
        if i == 0:  # device-style thumbnail that the renderer must ignore
            (out_dir / ".thumbs").mkdir(exist_ok=True)
            cv2.imwrite(str(out_dir / ".thumbs" / f"{stem}.jpg"), cv2.resize(img, (w // 8, h // 8)))
    (out_dir / "captures.csv").write_text("\n".join(log) + "\n", encoding="utf-8")
    return params


# ---------------------------------------------------------------------------------------------
# top-down seedling tray (for trellis_segment)

TRAY_FRAC = (0.12, 0.10, 0.88, 0.92)  # tray outline as fractions of W, H (x0, y0, x1, y1)


def tray_corners(size, frac=TRAY_FRAC):
    w, h = size
    x0, y0, x1, y1 = frac[0] * w, frac[1] * h, frac[2] * w, frac[3] * h
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _seedling_mask(shape, cx, cy, r, angle):
    """Two cotyledon ellipses + a small centre: a top-down seedling of 'radius' r."""
    m = np.zeros(shape, np.uint8)
    if r <= 0:
        return m.astype(bool)
    a = np.deg2rad(angle)
    for side in (-1, 1):
        ex, ey = cx + side * 0.5 * r * np.cos(a), cy + side * 0.5 * r * np.sin(a)
        cv2.ellipse(m, (int(round(ex)), int(round(ey))), (max(1, int(0.55 * r)), max(1, int(0.32 * r))),
                    angle, 0, 360, 1, -1)
    cv2.circle(m, (int(round(cx)), int(round(cy))), max(1, int(0.18 * r)), 1, -1)
    return m.astype(bool)


def generate_tray(out_dir: Path, count: int = 12, size=(1200, 900), rows: int = 3, cols: int = 4,
                  seed: int = 7, interval_min: int = 240, dark_frames=(), late=None, never=None,
                  touch_pair=None, camera_id: str = "traycam", tray_frac=None, radii=None, specks=(),
                  jpeg_quality: int = 95, layout: str = "flat") -> dict:
    """Top-down seedling tray: brown soil in a dark grid tray on a light bench, one seedling per
    cell growing linearly in radius. Returns the ground truth:

    {"corners", "rows", "cols", "frames": [{"file", "t", "dark", "plants": {cell: {"cx","cy","r","area"}}}]}

    ``late``: {cell: first frame index the seedling is visible}; ``never``: cells left empty;
    ``touch_pair``: two horizontally adjacent cells whose seedlings grow into each other by the end.

    Distance tests (pixel sizes of a far camera): ``tray_frac`` places the tray (x0, y0, x1, y1 as
    fractions of the frame; default TRAY_FRAC); ``radii`` {cell: radius px} gives those seedlings a
    fixed size in every frame (a seedling of radius r is ~2.1 r across); ``specks`` [(x, y, r_px)]
    adds small green discs (algae / debris, listed in the truth as "specks").
    """
    rng = np.random.default_rng(seed)
    w, h = size
    late = {"B2": 3, "C4": 5} if late is None else late
    never = {"C1"} if never is None else set(never)
    touch_pair = ("A1", "A2") if touch_pair is None else touch_pair
    corners = tray_corners(size, tray_frac or TRAY_FRAC)
    (x0, y0), (x1, y1) = corners[0], corners[2]
    cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
    # background: light bench, dark tray, brown soil per cell
    bench = np.clip(rng.normal(205, 4, (h, w, 3)), 0, 255).astype(np.uint8)
    img0 = bench.copy()
    cv2.rectangle(img0, (int(x0), int(y0)), (int(x1), int(y1)), (35, 35, 38), -1)
    noise = cv2.resize(rng.normal(0, 1, (h // 6 + 1, w // 6 + 1)).astype(np.float32), (w, h))
    names = [f"{chr(65 + r)}{c + 1}" for r in range(rows) for c in range(cols)]
    wall = max(3, int(min(cw, ch) * 0.06))
    for r in range(rows):
        for c in range(cols):
            a = (int(x0 + c * cw + wall), int(y0 + r * ch + wall))
            b = (int(x0 + (c + 1) * cw - wall), int(y0 + (r + 1) * ch - wall))
            cv2.rectangle(img0, a, b, (45, 65, 95), -1)  # soil (BGR brown)
    soil = (img0 == np.array([45, 65, 95], np.uint8)).all(axis=2)
    tex = np.clip(img0.astype(np.float32) + noise[..., None] * 9, 0, 255).astype(np.uint8)
    img0[soil] = tex[soil]
    plants = {}
    rmax = 0.36 * min(cw, ch)
    for k, name in enumerate(names):
        r, c = divmod(k, cols)
        cx = x0 + (c + 0.5) * cw + rng.uniform(-0.08, 0.08) * cw
        cy = y0 + (r + 0.5) * ch + rng.uniform(-0.08, 0.08) * ch
        grow = rmax
        if touch_pair and name in touch_pair:  # move towards the shared wall and grow over it
            cy = y0 + (r + 0.5) * ch
            side = 1 if name == touch_pair[0] else -1
            cx = x0 + (c + 0.5) * cw + side * 0.30 * cw
            grow = 0.40 * cw
        angle = 0.0 if touch_pair and name in touch_pair else float(rng.uniform(0, 180))
        plants[name] = {"cx": cx, "cy": cy, "angle": angle, "rmax": grow,
                        "start": late.get(name, 0)}
    t0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
    out_dir = Path(out_dir)
    truth = {"corners": corners, "rows": rows, "cols": cols, "frames": []}
    log = ["timestamp_utc,file"]
    for i in range(count):
        ts = t0 + timedelta(minutes=interval_min * i)
        img = img0.copy()
        fr = {"t": ts.timestamp(), "dark": i in dark_frames, "plants": {}}
        for name, p in plants.items():
            if name in never or i < p["start"]:
                continue
            g = (i - p["start"] + 1) / max(1, count - p["start"])
            rad = 6 + (p["rmax"] - 6) * g
            if radii and name in radii:
                rad = float(radii[name])
            m = _seedling_mask((h, w), p["cx"], p["cy"], rad, p["angle"])
            img[m] = (40, 165, 55)
            fr["plants"][name] = {"cx": p["cx"], "cy": p["cy"], "r": rad, "area": int(m.sum())}
        if specks:
            fr["specks"] = []
            for sx, sy, sr in specks:
                m = np.zeros((h, w), np.uint8)
                cv2.circle(m, (int(round(sx)), int(round(sy))), max(1, int(round(sr))), 1, -1)
                img[m.astype(bool)] = (40, 165, 55)
                fr["specks"].append({"cx": sx, "cy": sy, "area": int(m.sum())})
        img = np.clip(img.astype(np.float32) + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)
        if fr["dark"]:
            img = (img * 0.02).astype(np.uint8)
        stem = f"{camera_id}_{ts:%Y%m%dT%H%M%SZ}"
        day = frame_dir(out_dir, ts, i, count, layout)
        cv2.imwrite(str(day / f"{stem}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, int(jpeg_quality)])
        side = {"timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "timestamp_local": ts.astimezone(LOCAL_TZ).isoformat(), "camera_id": camera_id,
                "width": w, "height": h, "trigger": "schedule"}
        (day / f"{stem}.json").write_text(json.dumps(side, indent=2), encoding="utf-8")
        fr["file"] = rel_file(out_dir, day / f"{stem}.jpg")
        log.append(f"{side['timestamp_utc']},{fr['file']}")
        truth["frames"].append(fr)
    (out_dir / "captures.csv").write_text("\n".join(log) + "\n", encoding="utf-8")
    return truth


def write_tray_layout(out_dir: Path, truth: dict, cells=None, name: str = "tray.yaml") -> Path:
    """Write a tray.yaml (JSON-compatible YAML) for ``generate_tray`` output."""
    d = {"corners": truth["corners"], "rows": truth["rows"], "cols": truth["cols"], "cells": cells or {}}
    p = Path(out_dir) / name
    p.write_text(json.dumps(d, indent=2), encoding="utf-8")
    return p


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--size", default="960x540")
    ap.add_argument("--dark", type=int, default=0, help="make the last N frames dark")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--layout", choices=LAYOUTS, default="flat")
    a = ap.parse_args()
    w, h = (int(v) for v in a.size.lower().split("x"))
    generate(a.out_dir, a.count, (w, h), a.dark, a.seed, layout=a.layout)
    print(f"wrote {a.count} frames to {a.out_dir}")


if __name__ == "__main__":
    main()
