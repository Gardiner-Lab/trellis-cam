#!/usr/bin/env python3
"""Render the Trellis Cam case assembly video.

Pipeline
  1. prepare: copy hardware/case/trellis_case.scad into cache/case_lib.scad with its
     top-level OUTPUT block removed (so assembly_anim.scad can `include` it and still
     see every variable and module), and render body / lid (/ branding inlay) to
     binary STL once per geometry version (key = hash of the .scad files + -D flags).
  2. frames: one OpenSCAD preview PNG per animated frame (-D scene=N -D t=...),
     run in parallel.  Holds are duplicated frames, not re-rendered.
  3. compose (Pillow): gradient background, step badge, caption, warning icons,
     check-point badge, title + end cards, fades.
  4. encode: H.264 / yuv420p / CRF 20 / 30 fps via imageio-ffmpeg's bundled ffmpeg.
     Also writes chapters.txt (YouTube style), trellis_cam_assembly.srt,
     contact_sheet.png and render_info.json (hashes, timings).

Usage (from the repo root):
  .venv/Scripts/python docs/assembly_video/make_video.py              # final, 1280x720
  .venv/Scripts/python docs/assembly_video/make_video.py --draft      # fast check
  .venv/Scripts/python docs/assembly_video/make_video.py --scene 12   # one scene only
  .venv/Scripts/python docs/assembly_video/make_video.py --hd         # 1920x1080
  .venv/Scripts/python docs/assembly_video/make_video.py --style bio  # if the case has style=
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CASE_DIR = REPO / "hardware" / "case"
CASE_SCAD = CASE_DIR / "trellis_case.scad"
ANIM_SCAD = HERE / "assembly_anim.scad"
CACHE = HERE / "cache"
OUT_MP4 = HERE / "trellis_cam_assembly.mp4"
LOGO_SVG = Path(os.environ.get("TRELLIS_LOGO_SVG", str(HERE / "assets" / "trellis.svg")))  # brand logo copy; override with TRELLIS_LOGO_SVG
OPENSCAD_CANDIDATES = [r"C:\Program Files\OpenSCAD\openscad.exe", "openscad"]
EDGE_CANDIDATES = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                   r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

# Brand colours (hardware/case/branding/branding.scad: Trellis Tools trellis.css)
BROWN = (139, 90, 43)
GREEN = (47, 143, 70)
INK = (24, 30, 28)

FPS = 30            # output frame rate
RENDER_FPS = 15     # animated frames rendered per second of animation; each is shown FPS/RENDER_FPS times
COLORSCHEME = "Tomorrow"   # light background; replaced by a gradient in compose()

# ---------------------------------------------------------------------------
#  Storyboard (mirrors storyboard.md).  Times in seconds.
#  cam = [tx, ty, tz, rx, ry, rz, dist] OpenSCAD gimbal camera, start -> end.
#  icons: esd, hot, crease, contacts, torque, power
# ---------------------------------------------------------------------------

SCENES = [
    dict(id=0, kind="title", hold=5.0, chapter="Intro",
         title="Trellis Cam: case assembly",
         caption="Pi 5 + Camera Module 3 Wide, bio case, 200 mm Z-fold cable, USB-stick opening"),
    dict(id=1, title="Parts", anim=8, hold=3, chapter="Intro",
         caption="Printed bio body + lid (wide, fold-200, USB), Pi 5, Camera Module 3 Wide, 200 mm cable,\n11 inserts, screws, heatsink, RTC cell, USB stick, GoPro buckle, strip label + hang tag",
         camA=[-15, 20, 92, 66, 0, 24, 860], camB=[-15, 20, 92, 64, 0, 50, 830],
         panel=True, check="INC-01"),
    dict(id=2, title="Heat-set inserts: camera bosses", anim=6, hold=3, chapter="Heat-set inserts",
         caption="4 × M2 inserts into the camera bosses (body, front wall).\nIron ~220 °C for these thin bosses; straight, light pressure, stop flush.",
         camA=[16, 46, 46, 44, 0, 18, 300], camB=[16, 46, 46, 42, 0, 44, 280],
         icons=["hot"], hot="220 °C", check="FIT-02"),
    dict(id=3, title="Heat-set inserts: Pi standoffs", anim=6, hold=2, chapter="Heat-set inserts",
         caption="4 × M2.5 inserts into the Pi standoffs on the lid's back wall. Iron ~230 °C.\nLid on its back, propped clear of the mount fingers, standoffs pointing up.",
         camA=[26, 31, 52, 36, 0, 14, 430], camB=[26, 31, 52, 34, 0, 36, 410],
         icons=["hot"], hot="230 °C", check="FIT-02"),
    dict(id=4, title="Heat-set inserts: lid screw blocks", anim=5, hold=2, chapter="Heat-set inserts",
         caption="3 × M3 inserts into the lid blocks (front GPIO side, mid + back USB-C side), ~230 °C.\nOnly 3: the 4th corner is next to the Wi-Fi antenna.",
         camA=[24, 33, 78, 38, 0, 20, 340], camB=[24, 33, 78, 36, 0, 42, 330],
         icons=["hot"], hot="230 °C", check="FIT-02"),
    dict(id=5, title="Window (optional)", anim=4, hold=2, chapter="Window, heatsink, ribbon",
         caption="Optional: glue the Ø15 × 1 mm window into the front pocket\nwith a thin bead of clear silicone. Let it cure before the camera goes in.",
         camA=[56, 46, 40, 66, 0, 52, 330], camB=[56, 46, 40, 64, 0, 72, 300]),
    dict(id=6, title="Heatsink on the SoC", anim=4, hold=3, chapter="Window, heatsink, ribbon",
         caption="Stick the heatsink (max 10 mm tall) on the SoC, the big metal-lidded chip.\nHold boards by the edges; touch earth first.",
         camA=[28, 31, 50, 68, 0, 62, 320], camB=[28, 31, 50, 66, 0, 82, 300],
         icons=["esd"], check="FIT-13"),
    dict(id=7, title="200 mm cable into the Pi 5", anim=5, hold=4, chapter="Window, heatsink, ribbon",
         caption="22-pin end of the 200 mm cable into the CAM/DISP port nearer the Ethernet jack,\ngold contacts away from the flap. Close the flap, tug gently.",
         camA=[38, 50, 62, 52, 0, 44, 250], camB=[38, 50, 62, 50, 0, 64, 230],
         icons=["contacts", "power"], check="FIT-05"),
    dict(id=8, title="Pi 5 into the lid", anim=7, hold=3, chapter="Pi and RTC battery",
         caption="Pi on the 4 standoffs: components facing you, microSD end to the open\nbottom, USB-C to the cutout wall. 4 × M2.5 × 6, snug.",
         camA=[42, 33, 52, 68, 0, 58, 420], camB=[42, 33, 52, 66, 0, 74, 400],
         icons=["esd", "torque"], check="FIT-03"),
    dict(id=9, title="RTC battery (optional)", anim=5, hold=3, chapter="Pi and RTC battery",
         caption="Peel the pad, stick the cell inside the ring on the USB-C wall,\nlead toward the bottom; plug it into J5 \"BAT\".",
         camA=[20, 52, 40, 60, 0, 18, 300], camB=[20, 52, 40, 58, 0, 34, 280],
         check="FIT-11"),
    dict(id=10, title="Camera into the body", anim=9, hold=3, chapter="Camera and first test",
         caption="Peel the lens film. 15-pin end into the camera, contacts toward its PCB.\nSlide it in from behind, connector edge DOWN (cable from below); 4 × M2 × 5, snug.",
         camA=[14, 40, 84, 76, 0, 12, 600], camB=[18, 40, 84, 76, 0, 26, 570],
         icons=["contacts", "torque"], check="FIT-04"),
    dict(id=11, title="Test before folding", anim=3, hold=6, chapter="Camera and first test",
         caption="Power up and run  rpicam-hello --list-cameras  (expect imx708_wide),\nthen  rpicam-still -o test.jpg.  Power down before touching the cable.",
         camA=[18, 40, 84, 76, 0, 26, 570], camB=[20, 40, 84, 76, 0, 20, 560],
         terminal=True, icons=["power"], check="BRG-04"),
    dict(id=12, title="Fold the 200 mm cable into a Z", anim=10, hold=3, chapter="Fold and close",
         caption="Work from the camera: down, bottom fold near the floor over a ~6 mm round former,\nup, top fold, down to the Pi. Never pinch or crease a fold.",
         camA=[20, 40, 84, 76, 0, 20, 560], camB=[26, 40, 90, 76, 0, 30, 530],
         icons=["crease"], check="FIT-05"),
    dict(id=13, title="Lower the lid", anim=7, hold=3, chapter="Fold and close",
         caption="Lower the lid slowly and straight; the bottom fold rolls down.\nIf anything resists: stop, lift, re-dress the folds. Never force it.",
         camA=[26, 40, 90, 76, 0, 34, 530], camB=[26, 36, 62, 70, 0, 46, 400],
         icons=["crease"], check="FIT-06"),
    dict(id=14, title="Re-test, lid resting on", anim=3, hold=5, chapter="Fold and close",
         caption="With the lid resting on, repeat the rpicam test. Shine a torch up through\nthe floor vents: the bottom fold should look round, not flattened.",
         camA=[24, 33, 30, 136, 0, 30, 470], camB=[24, 33, 30, 136, 0, 42, 460],
         terminal=True, icons=["power"], check="FIT-05"),
    dict(id=15, title="Lid screws", anim=6, hold=2, chapter="Screws, microSD, USB stick",
         caption="3 × M3 × 8 button-head screws from underneath the floor.\nSnug, not tight: they go into heat-set inserts in PETG.",
         camA=[24, 33, 24, 132, 0, 40, 450], camB=[24, 33, 24, 130, 0, 56, 430],
         icons=["torque"], check="FIT-06"),
    dict(id=16, title="microSD card", anim=4, hold=3, chapter="Screws, microSD, USB stick",
         caption="Push the flashed card in through the floor slot until it seats.\nTo remove it, grip the tail in the scoop with a fingernail.",
         camA=[16, 30, 22, 128, 0, 22, 400], camB=[16, 30, 22, 128, 0, 36, 380],
         check="FIT-07"),
    dict(id=17, title="USB stick", anim=4, hold=3, chapter="Screws, microSD, USB stick",
         caption="Push a low-profile USB stick (e.g. SanDisk Ultra Fit) through the lid-top opening\ninto the outer USB 3.0 port. It stands ~13 mm proud: pinch it to pull it out.",
         camA=[24, 33, 64, 60, 0, 34, 380], camB=[24, 33, 64, 58, 0, 52, 360]),
    dict(id=18, title="Strip label; logo on the side", anim=6, hold=4, chapter="Label, mount, hang",
         caption="58 × 15 mm strip label on the lid top, between the USB opening and the lens edge,\nbottom edge toward the lens. The Trellis logo is debossed in the side wall.",
         camA=[30, 30, 74, 50, 0, 52, 360], camB=[24, 30, 50, 64, 0, 14, 420]),
    dict(id=19, title="GoPro buckle on the back", anim=7, hold=3, chapter="Label, mount, hang",
         caption="Slide the buckle onto the 2 fingers on the back, push the M5 thumb screw through,\ntighten {TORQUE}. Wet sites: vents and USB-C sideways or down.",
         camA=[0, 33, 50, 70, 0, 222, 420], camB=[0, 33, 50, 72, 0, 244, 400],
         icons=["torque"], check="FIT-12, MNT-03"),
    dict(id=20, title="Hang it lens-down", anim=8, hold=3, chapter="Label, mount, hang",
         caption="Lens down, centred over the tray: the case hangs plumb under the bolt.\nCM3 Wide: ~30-40 cm above the plants. Add a safety tether.",
         camA=[10, 33, 40, 74, 0, 30, 520], camB=[10, 33, -140, 76, 0, 50, 1800],
         check="MNT-01"),
    dict(id=21, title="Hang tag on the arm", anim=5, hold=3, chapter="Label, mount, hang",
         caption="Tie the 50 × 85 mm hang tag to the arm through its Ø5 hole (cable tie or string).\nIt carries the QR code and setup steps. Keep it off the vents and the lens.",
         camA=[-16, 33, 108, 80, 0, 14, 500], camB=[-16, 33, 108, 82, 0, 30, 480]),
    dict(id=22, kind="end", hold=7, chapter="Label, mount, hang",
         title="Done: Trellis Cam assembled",
         caption="Full steps: hardware/case/README.md, docs/BUILD.md; checks: docs/prototype/TEST_PLAN.md"),
]


# ---------------------------------------------------------------------------
def find_exe(cands):
    for c in cands:
        p = shutil.which(c) if not os.path.isabs(c) else (c if os.path.exists(c) else None)
        if p:
            return p
    return None


def sha(path: Path, n=12):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:n]


def strip_output(src: str) -> str:
    """Remove the top-level `if (part == ...) {...} else ...` OUTPUT block."""
    m = re.search(r"^if\s*\(\s*part\s*==", src, re.M)
    if not m:
        return src
    i = m.start()
    j = i
    depth = 0
    n = len(src)
    while j < n:
        ch = src[j]
        if ch == "/" and src.startswith("//", j):
            j = src.find("\n", j)
            j = n if j < 0 else j
            continue
        if ch == "/" and src.startswith("/*", j):
            j = src.find("*/", j) + 2
            continue
        if ch == '"':
            j += 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                k = j + 1
                while k < n and src[k] in " \t\r\n":
                    k += 1
                if src.startswith("else", k):
                    j = k + 4
                    continue
                return src[:i] + "// [OUTPUT block removed by make_video.py]\n" + src[j + 1:]
        j += 1
    return src[:i]


def absolutise_includes(src: str, base: Path) -> str:
    def fix(m):
        kw, path = m.group(1), m.group(2)
        p = Path(path)
        if not p.is_absolute():
            p = (base / p).resolve()
        return f"{kw} <{p.as_posix()}>"
    return re.sub(r"\b(include|use)\s*<([^>]+)>", fix, src)


def case_defines(args, src: str):
    d = {"cam_variant": f'"{args.cam_variant}"', "cable": '"fold"', "cable_len": str(args.cable_len),
         "usb_a_cutout": "true" if args.usb_a else "false", "branding_face": f'"{args.branding_face}"'}
    has_style = re.search(r"^\s*style\s*=", src, re.M) is not None
    if args.style:
        if has_style:
            d["style"] = f'"{args.style}"'
        else:
            print(f"WARNING: --style {args.style} ignored: trellis_case.scad has no `style` parameter yet")
    return d, has_style


def deliverable_suffix(defines):
    """hardware/case STL name suffix for a config, e.g. wide_fold200_usb_bio (README file table)."""
    v = {k: str(x).strip('"') for k, x in defines.items()}
    parts = []
    if v.get("cam_variant") == "wide":
        parts.append("wide")
    if v.get("cable") == "fold":
        parts.append(f"fold{v.get('cable_len', '200')}")
    if v.get("usb_a_cutout") == "true":
        parts.append("usb")
    if v.get("style") == "bio":
        parts.append("bio")
    return "_".join(parts)


def stl_arg(p: Path) -> str:
    try:
        return p.relative_to(HERE).as_posix()
    except ValueError:
        return p.as_posix()


def read_stl(path: Path) -> np.ndarray:
    """Triangles (n, 3, 3) from an ASCII or binary STL."""
    data = path.read_bytes()
    if data[:5] == b"solid" and b"facet" in data[:400]:
        v = np.array(re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data), dtype=np.float64)
        return v.reshape(-1, 3, 3)
    n = int.from_bytes(data[80:84], "little")
    rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                        count=n, offset=84)
    return rec["v"].astype(np.float64)


def write_assembled_stl(src: Path, dst: Path, part: str, dims):
    """Binary STL of a hardware/case deliverable, turned from print orientation back into the
    assembled one.  OpenSCAD 2021.01 spends ~20 s parsing the ASCII bio lid in every frame;
    a binary STL imports in well under a second."""
    OL, OW, H = dims[0], dims[1], dims[2]
    tri = read_stl(src)
    x, y, z = tri[..., 0].copy(), tri[..., 1].copy(), tri[..., 2].copy()
    if part == "body":         # print = translate([0,0,OL]) rotate([0,90,0])
        tri[..., 0], tri[..., 1], tri[..., 2] = OL - z, y, x
    else:                      # lid: print = translate([0,OW,H]) rotate([180,0,0])
        tri[..., 0], tri[..., 1], tri[..., 2] = x, OW - y, H - z
    rec = np.zeros(len(tri), dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["v"] = tri.astype("<f4")
    hdr = f"assembled from {src.name}".encode()[:80].ljust(80, b" ")
    dst.write_bytes(hdr + len(tri).to_bytes(4, "little") + rec.tobytes())


def dflags(d):
    out = []
    for k, v in d.items():
        out += ["-D", f"{k}={v}"]
    return out


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(cmd)}\n{r.stderr[-3000:]}")
    return r


def prepare(args, openscad):
    CACHE.mkdir(exist_ok=True)
    gi = CACHE.parent / ".gitignore"
    if not gi.exists():
        gi.write_text("cache/\nframes/\n*.mp4\n")
    src = CASE_SCAD.read_text(encoding="utf-8")
    defines, has_style = case_defines(args, src)
    lib = ("// GENERATED by make_video.py from hardware/case/trellis_case.scad -- do not edit\n"
           f"// source sha256[:12] = {sha(CASE_SCAD)}\n"
           + absolutise_includes(strip_output(src), CASE_DIR))
    (CACHE / "case_lib.scad").write_text(lib, encoding="utf-8")

    # geometry version key: every .scad under hardware/case/ (incl. branding/) + defines
    files = sorted(p for p in CASE_DIR.rglob("*.scad") if "zero2w" not in p.parts and "hq" not in p.parts)
    h = hashlib.sha256()
    hashes = {}
    for p in files:
        b = p.read_bytes()
        h.update(p.as_posix().encode())
        h.update(b)
        hashes[p.relative_to(REPO).as_posix()] = hashlib.sha256(b).hexdigest()[:12]
    h.update(json.dumps(defines, sort_keys=True).encode())
    key = h.hexdigest()[:10]

    parts = ["body", "lid"]
    if re.search(r"^module\s+brand_inlay\s*\(", src, re.M):
        parts.append("brand_inlay")
    driver = CACHE / "part_driver.scad"
    driver.write_text('include <case_lib.scad>\nwhich = "body";\n'
                      'if (which == "body") body();\n'
                      'else if (which == "lid") lid();\n'
                      'else if (which == "brand_inlay") brand_inlay();\n')
    stls = {}
    print_orient = {}          # part -> True if the STL is a hardware/case deliverable (print orientation)
    jobs = []
    newest_scad = max(p.stat().st_mtime for p in files)
    for p in parts:
        out = CACHE / f"{p}_{key}.stl"
        deliv = CASE_DIR / f"{p}_{deliverable_suffix(defines)}.stl"
        if (p != "brand_inlay" and not out.exists() and not getattr(args, "no_deliverables", False)
                and deliv.exists() and deliv.stat().st_mtime >= newest_scad):
            # the committed STL for exactly this config, newer than every .scad: reuse it instead of a
            # 3-20 min CGAL render (the bio lid is the slow one).  assembly_anim.scad turns it back.
            stls[p] = deliv
            print_orient[p] = True
            print(f"prepare: {p}: reusing {deliv.relative_to(REPO).as_posix()} (newer than every .scad)")
            continue
        stls[p] = out
        print_orient[p] = False
        if not out.exists():
            jobs.append((p, out))
    t0 = time.time()
    # one CGAL job at a time: the bio lid needs several GB of RAM on its own
    for p, o in jobs:
        print(f"prepare: rendering {p} to STL (CGAL, once per geometry version) ...", flush=True)
        t1 = time.time()
        run([openscad, "-o", str(o), "--export-format", "binstl", "-D", f'which="{p}"']
            + dflags(defines) + [str(driver)])
        print(f"prepare: {p} done in {time.time() - t1:.0f} s", flush=True)
    # dimensions for the record
    echo = CACHE / f"dims_{key}.echo"
    if not echo.exists():
        (CACHE / "dims_driver.scad").write_text(
            'include <case_lib.scad>\necho(DIMS=[OL, OW, H, lens_z, cam_zt, fold_zb, fold_zt, x_run1, x_run3]);\n')
        run([openscad, "-o", str(echo)] + dflags(defines) + [str(CACHE / "dims_driver.scad")])
    dims = re.search(r"DIMS = \[([^\]]*)\]", echo.read_text())
    stl_hashes = {p: sha(s) for p, s in stls.items()}
    dimv = [float(x) for x in dims.group(1).split(",")]
    for p in parts:
        if print_orient.get(p):
            src = stls[p]
            asm = CACHE / f"{p}_{key}_from_{deliverable_suffix(defines)}.stl"
            if not asm.exists() or asm.stat().st_mtime < src.stat().st_mtime:
                write_assembled_stl(src, asm, p, dimv)
            stl_hashes[p + "_source"] = sha(src)
            stls[p], print_orient[p] = asm, False
            stl_hashes[p] = sha(asm)
    return dict(defines=defines, has_style=has_style, key=key, stls=stls, po=print_orient, scad_hashes=hashes,
                stl_hashes=stl_hashes, dims=dims.group(1) if dims else "?", prep_s=time.time() - t0)


# ---------------------------------------------------------------------------
#  Frame rendering
# ---------------------------------------------------------------------------
def ease(u):
    return u * u * (3 - 2 * u)


def cam_at(sc, u):
    a, b = sc["camA"], sc["camB"]
    e = ease(u)
    return [a[i] + (b[i] - a[i]) * e for i in range(7)]


def frame_jobs(sc, fps, draft):
    n = max(2, int(round(sc["anim"] * (5 if draft else fps))))
    return [(k, (k / (n - 1)) if n > 1 else 1.0) for k in range(n)]


def frame_name(sc, k):
    """Cache name: changes when the scene's timing / camera change (geometry + anim.scad are in the dir name)."""
    h = hashlib.sha256(json.dumps([sc.get("anim"), sc.get("camA"), sc.get("camB"), TORQUE_SHORT]).encode()).hexdigest()[:6]
    return f"s{sc['id']:02d}_{h}_{k:04d}.png"


def render_frame(openscad, out, sc, u, prep, size, draft):
    cam = cam_at(sc, u)
    cmd = [openscad, "-o", str(out), f"--imgsize={size[0]},{size[1]}",
           "--camera=" + ",".join(f"{v:.3f}" for v in cam), "--projection=p",
           f"--colorscheme={COLORSCHEME}",
           "-D", f"scene={sc['id']}", "-D", f"t={u:.5f}", "-D", f"draft={'true' if draft else 'false'}",
           "-D", f'body_stl="{stl_arg(prep["stls"]["body"])}"',
           "-D", f'lid_stl="{stl_arg(prep["stls"]["lid"])}"',
           "-D", f'body_po={"true" if prep["po"]["body"] else "false"}',
           "-D", f'lid_po={"true" if prep["po"]["lid"] else "false"}']
    if "brand_inlay" in prep["stls"]:
        cmd += ["-D", f'inlay_stl="{stl_arg(prep["stls"]["brand_inlay"])}"']
    cmd += ["-D", f'torque_note="{TORQUE_SHORT}"']
    cmd += dflags(prep["defines"]) + [str(ANIM_SCAD)]
    for attempt in range(3):
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(HERE))
        if r.returncode == 0 and out.exists():
            return out
        time.sleep(0.5)
    raise RuntimeError(f"frame failed: {out}\n{r.stderr[-2000:]}")


# ---------------------------------------------------------------------------
#  Compositing
# ---------------------------------------------------------------------------
def font(size, bold=False, mono=False):
    names = (["consolab.ttf", "consola.ttf", "cour.ttf"] if mono else
             (["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"]))
    for n in names:
        p = FONT_DIR / n
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def sym_font(size):
    for n in ["seguisym.ttf", "seguiemj.ttf", "segoeui.ttf"]:
        p = FONT_DIR / n
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


_bg_cache = {}


def gradient_bg(w, h):
    if (w, h) not in _bg_cache:
        y = np.linspace(0, 1, h)[:, None]
        x = np.linspace(0, 1, w)[None, :]
        top = np.array([236, 241, 236], float)
        bot = np.array([196, 210, 200], float)
        g = top * (1 - y[..., None]) + bot * y[..., None]
        r = np.sqrt((x - 0.5) ** 2 + (y - 0.45) ** 2)[..., None]
        g = g * (1 - 0.12 * np.clip(r - 0.25, 0, 1))
        _bg_cache[(w, h)] = g.clip(0, 255).astype(np.uint8)
    return _bg_cache[(w, h)]


def replace_bg(img: Image.Image) -> Image.Image:
    a = np.asarray(img.convert("RGB")).copy()
    h, w = a.shape[:2]
    corners = [tuple(a[0, 0]), tuple(a[0, w - 1]), tuple(a[h - 1, 0]), tuple(a[h - 1, w - 1])]
    bg = max(set(corners), key=corners.count)
    mask = np.all(a == np.array(bg, np.uint8), axis=2)
    g = gradient_bg(w, h)
    a[mask] = g[mask]
    return Image.fromarray(a)


def draw_icon(d: ImageDraw.ImageDraw, x, y, s, kind, label):
    """Yellow warning triangle (ISO 7010 style) with a symbol, label below."""
    tri = [(x + s / 2, y), (x + s, y + s * 0.9), (x, y + s * 0.9)]
    d.polygon(tri, fill=(250, 204, 21), outline=(20, 20, 20))
    d.line(tri + [tri[0]], fill=(20, 20, 20), width=max(2, s // 18), joint="curve")
    cx, cy = x + s / 2, y + s * 0.58
    k = s / 100.0
    blk = (20, 20, 20)
    if kind == "esd":      # hand + lightning
        f = sym_font(int(s * 0.42))
        d.text((cx, cy), "\u26a1", font=f, fill=blk, anchor="mm")
    elif kind == "hot":    # three heat waves over a bar
        for dx in (-14, 0, 14):
            pts = [(cx + dx * k + 4 * k * math.sin(i / 3.0), cy - 22 * k + i * 2.6 * k) for i in range(14)]
            d.line(pts, fill=blk, width=max(2, int(4 * k)))
        d.line([(cx - 22 * k, cy + 18 * k), (cx + 22 * k, cy + 18 * k)], fill=blk, width=max(2, int(5 * k)))
    elif kind == "crease":  # sharp zig-zag, crossed out
        pts = [(cx - 22 * k, cy + 12 * k), (cx - 8 * k, cy - 16 * k), (cx + 6 * k, cy + 14 * k), (cx + 20 * k, cy - 14 * k)]
        d.line(pts, fill=blk, width=max(2, int(5 * k)))
        d.line([(cx - 24 * k, cy - 20 * k), (cx + 24 * k, cy + 20 * k)], fill=(200, 20, 20), width=max(3, int(6 * k)))
    elif kind == "contacts":  # ribbon end with contact stripes and an arrow
        d.rectangle([cx - 20 * k, cy - 4 * k, cx + 8 * k, cy + 20 * k], outline=blk, width=max(2, int(3 * k)))
        for i in range(5):
            xx = cx - 16 * k + i * 5 * k
            d.line([(xx, cy + 8 * k), (xx, cy + 18 * k)], fill=(170, 120, 0), width=max(1, int(3 * k)))
        d.line([(cx + 16 * k, cy + 18 * k), (cx + 16 * k, cy - 18 * k)], fill=blk, width=max(2, int(4 * k)))
        d.polygon([(cx + 16 * k, cy - 26 * k), (cx + 9 * k, cy - 14 * k), (cx + 23 * k, cy - 14 * k)], fill=blk)
    elif kind == "torque":  # circular arrow + "!"
        r = 18 * k
        d.arc([cx - r, cy - r, cx + r, cy + r], 200, 520, fill=blk, width=max(2, int(4 * k)))
        ax, ay = cx + r * math.cos(math.radians(160)), cy + r * math.sin(math.radians(160))
        d.polygon([(ax - 8 * k, ay - 2 * k), (ax + 6 * k, ay - 6 * k), (ax, ay + 8 * k)], fill=blk)
        d.text((cx, cy + 1 * k), "!", font=font(int(22 * k), True), fill=blk, anchor="mm")
    elif kind == "power":   # power symbol crossed
        r = 15 * k
        d.arc([cx - r, cy - r, cx + r, cy + r], 300, 600, fill=blk, width=max(2, int(4 * k)))
        d.line([(cx, cy - r - 4 * k), (cx, cy)], fill=blk, width=max(2, int(4 * k)))
    lf = font(max(11, int(s * 0.17)), True)
    d.text((x + s / 2, y + s * 0.9 + 4), label, font=lf, fill=(20, 20, 20), anchor="ma",
           stroke_width=3, stroke_fill=(255, 255, 255))


ICON_LABELS = {"esd": "ESD", "crease": "NO CREASE", "contacts": "CONTACTS",
               "torque": "SNUG ONLY", "power": "POWER OFF"}


def scene_overlay(sc, step_no, n_steps, size):
    """RGBA overlay with badge, title, caption, icons, check id (static per scene)."""
    w, h = size
    s = h / 720.0
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    # step badge + title
    bf = font(int(30 * s), True)
    tf = font(int(30 * s), True)
    pad = int(18 * s)
    badge = f"{step_no}/{n_steps}"
    bw = d.textlength(badge, font=bf) + 2 * pad
    d.rounded_rectangle([int(24 * s), int(22 * s), int(24 * s + bw), int(22 * s + 50 * s)], radius=int(12 * s),
                        fill=GREEN + (235,))
    d.text((int(24 * s + bw / 2), int(47 * s)), badge, font=bf, fill="white", anchor="mm")
    d.text((int(24 * s + bw + 16 * s), int(47 * s)), sc["title"], font=tf, fill=INK, anchor="lm",
           stroke_width=int(3 * s), stroke_fill=(255, 255, 255))
    # check-point badge (TEST_PLAN id)
    if sc.get("check"):
        cf_ = font(int(20 * s), True)
        txt = f"TEST_PLAN check {sc['check']}"
        tw = d.textlength(txt, font=cf_)
        x1 = w - int(24 * s)
        d.rounded_rectangle([x1 - tw - 2 * pad, int(26 * s), x1, int(62 * s)], radius=int(10 * s),
                            fill=(255, 255, 255, 215), outline=BROWN + (255,), width=max(1, int(2 * s)))
        d.text((x1 - pad - tw, int(44 * s)), txt, font=cf_, fill=BROWN, anchor="lm")
    # caption bar (<= 2 lines)
    cap = sc["caption"].replace("{TORQUE}", TORQUE_TEXT)
    lines = cap.split("\n")[:2]
    cfnt = font(int(27 * s))
    lh = int(37 * s)
    bh = lh * len(lines) + int(26 * s)
    y0 = h - bh - int(18 * s)
    d.rounded_rectangle([int(24 * s), y0, w - int(24 * s), h - int(18 * s)], radius=int(14 * s),
                        fill=(18, 26, 22, 205))
    d.rectangle([int(24 * s), y0 + int(10 * s), int(30 * s), h - int(28 * s)], fill=GREEN + (255,))
    for i, ln in enumerate(lines):
        d.text((int(48 * s), y0 + int(13 * s) + i * lh), ln, font=cfnt, fill=(245, 245, 240))
        if d.textlength(ln, font=cfnt) > w - int(72 * s):
            print(f"WARNING: scene {sc['id']} caption line too wide: {ln!r}")
    # warning icons, right side above the caption
    icons = sc.get("icons", [])
    isz = int(78 * s)
    lf = font(max(11, int(isz * 0.17)), True)
    xr = w - int(30 * s)
    for kind in reversed(icons):
        label = (f"HOT {sc.get('hot', '')}".strip() if kind == "hot" else ICON_LABELS[kind])
        slot = max(isz, d.textlength(label, font=lf) + 8)
        x = xr - slot / 2 - isz / 2
        y = y0 - isz - int(36 * s)
        draw_icon(d, int(x), y, isz, kind, label)
        xr -= slot + int(18 * s)
    # parts panel
    if sc.get("panel"):
        pf = font(int(20 * s))
        pb = font(int(21 * s), True)
        items = ["Body + lid (PETG): *_wide_fold200_usb_bio.stl", "Raspberry Pi 5 + heatsink (<= 10 mm)",
                 "Camera Module 3 Wide", "Standard-Mini cable, 200 mm", "4 x M2 insert + M2 x 5",
                 "4 x M2.5 insert + M2.5 x 6", "3 x M3 insert + M3 x 8 button head",
                 "RTC battery (optional)", "microSD card (flashed)", "Low-profile USB stick",
                 "GoPro buckle + M5 thumb screw", "58 x 15 strip label + hang tag",
                 "Tools: insert iron, ~6 mm round former"]
        x0p, y0p = int(24 * s), int(96 * s)
        pw = int(400 * s)
        ph = int(36 * s) + len(items) * int(27 * s)
        d.rounded_rectangle([x0p, y0p, x0p + pw, y0p + ph], radius=int(12 * s), fill=(255, 255, 255, 220))
        d.text((x0p + int(14 * s), y0p + int(8 * s)), "You need", font=pb, fill=BROWN)
        for i, it in enumerate(items):
            d.text((x0p + int(14 * s), y0p + int(36 * s) + i * int(27 * s)), "\u2022 " + it, font=pf, fill=INK)
    # terminal
    if sc.get("terminal"):
        mf = font(int(20 * s), mono=True)
        tl = ["$ rpicam-hello --list-cameras", "Available cameras", "-----------------",
              "0 : imx708_wide [4608x2592 10-bit RGGB] (/base/axi/pcie@120000/rp1/i2c@88000/imx708@1a)",
              "$ rpicam-still -o test.jpg", "$ sudo shutdown -h now   # then unplug"]
        tl[3] = tl[3][:46] + "..."
        x0t, y0t = int(24 * s), int(96 * s)
        tw = int(560 * s)
        th = int(26 * s) + len(tl) * int(27 * s)
        d.rounded_rectangle([x0t, y0t, x0t + tw, y0t + th], radius=int(10 * s), fill=(16, 20, 18, 235))
        for i, ln in enumerate(tl):
            col = (130, 230, 140) if ln.startswith("$") else (225, 225, 220)
            if "imx708_wide" in ln:
                col = (255, 214, 90)
            d.text((x0t + int(14 * s), y0t + int(13 * s) + i * int(27 * s)), ln, font=mf, fill=col)
    return ov


_logo = None


def logo_img():
    global _logo
    if _logo is not None:
        return _logo
    png = CACHE / "logo.png"
    if not png.exists() and LOGO_SVG.exists():
        edge = find_exe(EDGE_CANDIDATES)
        if edge:
            html = CACHE / "logo.html"
            html.write_text('<html><body style="margin:0;background:#ffffff">'
                            f'<img src="{LOGO_SVG.as_uri()}" style="width:512px;height:512px;display:block">'
                            '</body></html>')
            subprocess.run([edge, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            "--window-size=512,512", f"--screenshot={png}", html.as_uri()],
                           capture_output=True, timeout=60)
    if png.exists():
        im = Image.open(png).convert("RGB")
        a = np.asarray(im).astype(int)
        dist = np.abs(a - 255).sum(axis=2)                  # white background -> transparent
        alpha = np.clip(dist * 4, 0, 255).astype(np.uint8)
        rgba = np.dstack([a.astype(np.uint8), alpha])
        _logo = Image.fromarray(rgba)
    else:
        _logo = False
    return _logo


def card(sc, size, hero: Image.Image | None):
    w, h = size
    s = h / 720.0
    im = Image.fromarray(gradient_bg(w, h)).convert("RGBA")
    if hero is not None:
        hr = hero.convert("RGBA").resize(size)
        hr.putalpha(70)
        im.alpha_composite(hr)
    d = ImageDraw.Draw(im)
    if hero is not None:   # keep the text readable over the background frame
        pnl = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(pnl).rounded_rectangle([int(w * 0.12), int(h * 0.05), int(w * 0.88), int(h * 0.88)],
                                              radius=int(24 * s), fill=(250, 252, 250, 205))
        im.alpha_composite(pnl)
        d = ImageDraw.Draw(im)
    lg = logo_img()
    ty = int(h * 0.52)
    if lg:
        L = int(250 * s)
        im.alpha_composite(lg.resize((L, L), Image.LANCZOS), (w // 2 - L // 2, int(h * 0.08)))
    else:
        d.text((w // 2, int(h * 0.27)), "Trellis", font=font(int(110 * s), True), fill=BROWN, anchor="mm")
    d.text((w // 2, ty + int(40 * s)), sc["title"], font=font(int(52 * s), True), fill=INK, anchor="mm",
           stroke_width=int(4 * s), stroke_fill=(255, 255, 255))
    d.text((w // 2, ty + int(105 * s)), sc["caption"], font=font(int(26 * s)), fill=(40, 60, 48), anchor="mm",
           stroke_width=int(3 * s), stroke_fill=(255, 255, 255))
    if sc["kind"] == "title":
        d.text((w // 2, ty + int(160 * s)), "Animated guide. Read the warnings before each step.",
               font=font(int(22 * s)), fill=(70, 80, 74), anchor="mm")
        # icon legend
        kinds = ["esd", "hot", "crease", "contacts", "torque"]
        isz = int(62 * s)
        gap = int(130 * s)
        x0 = w // 2 - (len(kinds) - 1) * gap // 2 - isz // 2
        for i, k in enumerate(kinds):
            lab = "HOT IRON" if k == "hot" else ICON_LABELS[k]
            draw_icon(d, x0 + i * gap, ty + int(195 * s), isz, k, lab)
    else:
        d.text((w // 2, ty + int(160 * s)),
               "Re-render this video when the case geometry changes: docs/assembly_video/make_video.py",
               font=font(int(20 * s)), fill=(70, 80, 74), anchor="mm")
        d.text((w // 2, ty + int(200 * s)), "Trellis Tools", font=font(int(30 * s), True), fill=GREEN, anchor="mm")
    return im.convert("RGB")


# ---------------------------------------------------------------------------
def fmt_ts(sec, srt=False):
    ms = int(round(sec * 1000))
    hh, ms = divmod(ms, 3600000)
    mm, ms = divmod(ms, 60000)
    ss, ms = divmod(ms, 1000)
    if srt:
        return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"
    return f"{mm}:{ss:02d}" if hh == 0 else f"{hh}:{mm:02d}:{ss:02d}"


TORQUE_TEXT = "finger-tight"
TORQUE_SHORT = "finger-tight"


def detect_torque():
    """Follow the case README if the mount work added a 'finger-tight + 1/4 turn' rule."""
    global TORQUE_TEXT, TORQUE_SHORT
    txt = (CASE_DIR / "README.md").read_text(encoding="utf-8", errors="ignore").lower()
    if re.search(r"(1/4|\u00bc|quarter)[ -]?turn", txt):
        TORQUE_TEXT = "finger-tight + \u00bc turn, no pliers"
        TORQUE_SHORT = "finger-tight + 1/4 turn"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--draft", action="store_true", help="640x360, ~1/6 of the frames, fast")
    ap.add_argument("--hd", action="store_true", help="1920x1080 instead of 1280x720")
    ap.add_argument("--scene", type=str, default="", help="comma list of scene ids to render (e.g. 12 or 10,11)")
    ap.add_argument("--workers", type=int, default=2,
                    help="parallel OpenSCAD preview processes (default 2: the bio STLs make each one ~1 GB)")
    ap.add_argument("--style", type=str, default="bio", help='case style: "bio" (default, the printed case) or "classic"')
    ap.add_argument("--cam-variant", default="wide")
    ap.add_argument("--cable-len", type=int, default=200)
    ap.add_argument("--no-usb-a", dest="usb_a", action="store_false", help="case without the lid-top USB-A opening")
    ap.add_argument("--branding-face", default="side", choices=["side", "top"])
    ap.add_argument("--no-deliverables", action="store_true",
                    help="always CGAL-render body/lid into cache/ instead of reusing hardware/case/*.stl")
    ap.add_argument("--out", type=str, default="")
    ap.add_argument("--keep-frames", action="store_true")
    ap.add_argument("--rerender", action="store_true", help="ignore cached frames")
    ap.add_argument("--render-fps", type=int, default=RENDER_FPS,
                    help=f"rendered frames per animated second (default {RENDER_FPS}; 30 = every frame, ~2x time)")
    ap.add_argument("--stills", action="store_true", help="only render first/middle/last frame per scene to frames/stills/")
    args = ap.parse_args()

    t_start = time.time()
    openscad = find_exe(OPENSCAD_CANDIDATES)
    if not openscad:
        sys.exit("OpenSCAD not found")
    detect_torque()
    prep = prepare(args, openscad)
    print(f"geometry key {prep['key']}  dims [OL, OW, H, lens_z, cam_zt, fold_zb, fold_zt, x_run1, x_run3] = [{prep['dims']}]")

    size = (640, 360) if args.draft else ((1920, 1080) if args.hd else (1280, 720))
    tag = "draft" if args.draft else f"{size[1]}p"
    sel = [int(x) for x in args.scene.split(",") if x.strip()] if args.scene else None
    scenes = [s for s in SCENES if sel is None or s["id"] in sel]
    frames_dir = HERE / "frames" / f"{tag}_{prep['key']}_{sha(ANIM_SCAD, 8)}"
    frames_dir.mkdir(parents=True, exist_ok=True)

    if args.stills:   # quick look: first / middle / last frame of each scene, composed, to stills/
        sd = HERE / "frames" / "stills"
        sd.mkdir(parents=True, exist_ok=True)
        jobs = [(sc, u, sd / f"s{sc['id']:02d}_{int(u * 100):03d}.png") for sc in scenes
                if sc.get("kind") not in ("title", "end") for u in (0.0, 0.5, 1.0)]
        with cf.ThreadPoolExecutor(args.workers) as ex:
            list(ex.map(lambda j: render_frame(openscad, j[2], j[0], j[1], prep, size, args.draft), jobs))
        n_steps = len([s for s in SCENES if s.get("kind") not in ("title", "end")])
        for sc, u, out in jobs:
            im = replace_bg(Image.open(out)).convert("RGBA")
            im.alpha_composite(scene_overlay(sc, sc["id"], n_steps, size))
            im.convert("RGB").save(out)
        for sc in scenes:
            if sc.get("kind") in ("title", "end"):
                card(sc, size, None).save(sd / f"s{sc['id']:02d}_card.png")
        print(f"stills in {sd} ({time.time() - t_start:.0f} s)")
        return

    # 1. render animated frames in parallel
    jobs = []
    for sc in scenes:
        if sc.get("kind") in ("title", "end"):
            continue
        for k, u in frame_jobs(sc, args.render_fps, args.draft):
            out = frames_dir / frame_name(sc, k)
            if args.rerender or not out.exists():
                jobs.append((sc, u, out))
    t0 = time.time()
    print(f"rendering {len(jobs)} frames at {size[0]}x{size[1]} with {args.workers} workers ...")
    done = 0
    with cf.ThreadPoolExecutor(args.workers) as ex:
        futs = [ex.submit(render_frame, openscad, out, sc, u, prep, size, args.draft) for sc, u, out in jobs]
        for f in cf.as_completed(futs):
            f.result()
            done += 1
            if done % 50 == 0 or done == len(jobs):
                el = time.time() - t0
                print(f"  {done}/{len(jobs)} frames, {el:.0f} s elapsed, ~{el / done * (len(jobs) - done):.0f} s left",
                      flush=True)
    t_frames = time.time() - t0

    # 2. compose + encode
    import imageio_ffmpeg
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    out_mp4 = Path(args.out) if args.out else (
        OUT_MP4 if (sel is None and not args.draft) else
        HERE / (f"trellis_cam_assembly_{tag}" + (f"_scene{args.scene.replace(',', '-')}" if sel else "") + ".mp4"))
    fps_out = FPS
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}",
           "-r", str(fps_out), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n_steps = len([s for s in SCENES if s.get("kind") not in ("title", "end")])
    fade = 0 if args.draft else 8
    tcur = 0.0
    chapters, subs = [], []
    sheet_want = {12: 0.75, 17: 1.0, 18: 1.0, 19: 1.0, 20: 1.0}
    sheet = []
    last_hero = None
    t1 = time.time()
    for sc in scenes:
        if sc.get("kind") in ("title", "end"):
            hero = None
            if sc["kind"] == "end":
                hero = last_hero
            frames = [card(sc, size, hero)] * int(round(sc["hold"] * fps_out))
            dur = sc["hold"]
        else:
            ov = scene_overlay(sc, sc["id"], n_steps, size)
            seq = []
            fj = frame_jobs(sc, args.render_fps, args.draft)
            for k, u in fj:
                im = replace_bg(Image.open(frames_dir / frame_name(sc, k))).convert("RGBA")
                im.alpha_composite(ov)
                seq.append(im.convert("RGB"))
            n_real = int(round(sc["anim"] * fps_out))   # stretch rendered frames to the real duration
            seq = [seq[min(len(seq) - 1, int(i * len(seq) / n_real))] for i in range(n_real)]
            frames = seq + [seq[-1]] * int(round(sc["hold"] * fps_out))
            dur = sc["anim"] + sc["hold"]
            last_hero = Image.open(frames_dir / frame_name(sc, fj[-1][0]))
            last_hero = replace_bg(last_hero)
            if sc["id"] in sheet_want:
                sheet.append((sc, frames[min(len(seq) - 1, int(sheet_want[sc["id"]] * (len(seq) - 1)))]))
        if sc.get("kind") == "title":
            sheet.insert(0, (sc, frames[0]))
        # fades in/out through black
        n = len(frames)
        for i, fr in enumerate(frames):
            a = np.asarray(fr, dtype=np.uint8)
            k = 1.0
            if fade and i < fade:
                k = (i + 1) / (fade + 1)
            if fade and i >= n - fade:
                k = min(k, (n - i) / (fade + 1))
            if k < 1.0:
                a = (a.astype(np.float32) * k).astype(np.uint8)
            enc.stdin.write(a.tobytes())
        if not chapters or chapters[-1][1] != sc["chapter"]:
            chapters.append((tcur, sc["chapter"]))
        cap = sc["caption"].replace("{TORQUE}", TORQUE_TEXT)
        label = sc["title"] if sc.get("kind") else f"Step {sc['id']}/{n_steps}: {sc['title']}"
        subs.append((tcur, tcur + dur, label + "\n" + cap.replace("\n", " ")))
        tcur += dur
    enc.stdin.close()
    enc.wait()
    t_comp = time.time() - t1

    # 3. side files (only for full runs)
    if sel is None:
        stem = out_mp4.with_suffix("")
        (HERE / ("chapters.txt" if not args.draft else "chapters_draft.txt")).write_text(
            "\n".join(f"{fmt_ts(t)} {name}" for t, name in chapters) + "\n", encoding="utf-8")
        with open(str(stem) + ".srt", "w", encoding="utf-8") as f:
            for i, (a, b, txt) in enumerate(subs, 1):
                f.write(f"{i}\n{fmt_ts(a, True)} --> {fmt_ts(b, True)}\n{txt}\n\n")
        # contact sheet 3 x 2
        tiles = sheet[:6]
        if tiles:
            tw, th = 640, 360
            cs = Image.new("RGB", (3 * tw + 4 * 12, 2 * th + 3 * 12 + 2 * 34), (250, 250, 248))
            d = ImageDraw.Draw(cs)
            for i, (sc, fr) in enumerate(tiles):
                cx, cy = 12 + (i % 3) * (tw + 12), 12 + (i // 3) * (th + 12 + 34)
                cs.paste(fr.resize((tw, th), Image.LANCZOS), (cx, cy))
                d.text((cx, cy + th + 6), (sc["title"] if sc.get("kind") else f"{sc['id']}. {sc['title']}"),
                       font=font(20, True), fill=INK)
            cs.save(HERE / ("contact_sheet.png" if not args.draft else "contact_sheet_draft.png"))
    total = time.time() - t_start
    info = dict(output=out_mp4.name, size=size, fps=fps_out, seconds=round(tcur, 2),
                frames_rendered=len(jobs), frame_render_s=round(t_frames, 1), compose_encode_s=round(t_comp, 1),
                total_s=round(total, 1), workers=args.workers, geometry_key=prep["key"], defines=prep["defines"],
                style_param_present=prep["has_style"], scad_sha256_12=prep["scad_hashes"],
                stl_sha256_12=prep["stl_hashes"], case_dims=prep["dims"], torque_text=TORQUE_TEXT,
                rendered=time.strftime("%Y-%m-%d %H:%M"))
    if sel is None:
        (HERE / ("render_info.json" if not args.draft else "render_info_draft.json")).write_text(
            json.dumps(info, indent=2))
    print(json.dumps(info, indent=2))
    if not args.keep_frames and sel is None and not args.draft:
        pass  # frames are cached per geometry key; delete docs/assembly_video/frames/ to reclaim space


if __name__ == "__main__":
    main()
