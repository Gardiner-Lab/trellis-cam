"""Trellis Cam case branding: turn the Trellis Tools logo (trellis.svg) into
filled OpenSCAD polygons (trellis_logo.scad).

OpenSCAD's SVG import ignores strokes and masks, and the logo is built from
both (stroked strands, rungs, vine and tendril; masks cut the over/under gaps
and the leaf veins).  So this script:

  1. copies the SVG with stroke widths raised so that, at the printed size,
     no line is thinner than MIN_LINE_MM and no gap narrower than MIN_GAP_MM
     (the mask "halo" strokes set the gap widths).  The leaf veins cannot be
     printed at this size and are left out;
  2. renders the original and the print-ready copy with Inkscape (exact mask
     rendering) at 64 px per SVG unit;
  3. trims what a 0.4 mm nozzle cannot make (opening with a 0.8 mm disc,
     filling enclosed holes < 0.6 mm), splits the pixels into the logo's two colours (brown trellis, green
     vine) and traces them with OpenCV (contours with holes);
  4. writes trellis_logo.scad: polygon() data for "all" (one colour), "trellis"
     and "vine", in SVG units, centred on the drawn logo, y up;
  5. prints the measured minimum features (renders and clean.png stay in $TRELLIS_WORK or a temp dir).

Usage (from the project root):
  .venv/Scripts/python hardware/case/branding/make_logo.py <path to trellis.svg> [design_height_mm, default 28]
"""
import os
import re
import subprocess
import sys
import tempfile

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
INKSCAPE = r"C:/Program Files/Inkscape/bin/inkscape.exe"
PX_PER_U = 64                 # raster resolution (SVG units are 0..64)
MIN_LINE_MM = 0.85            # rule: >= 0.8 (0.4 nozzle, 2 perimeters); small margin
MIN_GAP_MM = 0.65             # rule: >= 0.6
BROWN = (0x8b, 0x5a, 0x2b)
GREEN = (0x2f, 0x8f, 0x46)


def render(svg_text, png):
    src = png[:-4] + ".svg"
    cached = os.path.exists(png) and os.path.exists(src) and open(src, encoding="utf-8").read() == svg_text
    with open(src, "w", encoding="utf-8") as f:
        f.write(svg_text)
    if not cached:
        subprocess.run([INKSCAPE, src, "--export-type=png", f"--export-filename={png}",
                        f"--export-width={64 * PX_PER_U}", "--export-background=white",
                        "--export-background-opacity=1"], check=True, capture_output=True)
    img = cv2.imread(png, cv2.IMREAD_COLOR)[:, :, ::-1].astype(np.int32)   # RGB
    return img


def classify(img):
    """0 = paper, 1 = brown, 2 = green (nearest colour; edge pixels split at ~50 %)."""
    cols = np.array([(255, 255, 255), BROWN, GREEN], np.int32)
    d = ((img[:, :, None, :] - cols[None, None, :, :]) ** 2).sum(-1)
    return d.argmin(-1).astype(np.uint8)


def print_ready(svg, s_mm):
    """Raise stroke widths / mask gaps for a logo printed at s_mm per SVG unit."""
    L = MIN_LINE_MM / s_mm
    G = MIN_GAP_MM / s_mm
    w = {  # original width -> role
        "2.4": max(2.4, L),       # strands behind
        "1.5": max(1.5, L),       # rungs (slats)
        "4.6": max(4.6, L),       # strands in front
        "3": max(3.0, L),         # ground line
        "3.00": max(3.0, L),      # vine stem
        "1.60": max(1.6, L),      # tendril
    }
    halo = {  # mask strokes: line width + a gap each side
        "6.80": max(4.6, L) + 2 * max(1.1, G),   # around the front strands
        "5.20": max(3.0, L) + 2 * max(1.1, G),   # around the vine stem
        "3.80": max(1.6, L) + 2 * max(1.1, G),   # around the tendril
    }
    out = svg
    # around each (filled) leaf: its stroke is scaled with the leaf by the transform
    out = re.sub(r'scale\(([\d.]+)\)(" d="[^"]*" fill="black" stroke="black") stroke-width="2.20"',
                 lambda m: f'scale({m.group(1)}){m.group(2)} stroke-width="{2 * max(1.1, G) / float(m.group(1)):.3f}"',
                 out)
    # mask halos first (they are unique numbers), then the drawn strokes
    for k, v in halo.items():
        out = out.replace(f'stroke-width="{k}"', f'stroke-width="{v:.3f}"')
    # leaf veins (stroke-width=".9"): not printable at this size -> remove the vein mask use
    out = out.replace('<g mask="url(#veins)">', "<g>")
    for k, v in w.items():
        out = out.replace(f'stroke-width="{k}"', f'stroke-width="{v:.3f}"')
    return out, L, G


def trace(mask, cx, cy):
    """Contours (outer + holes) of a binary mask -> (points, paths) in SVG units, y up, centred."""
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_TREE, cv2.CHAIN_APPROX_NONE)
    pts, paths = [], []
    for c in cs:
        if cv2.contourArea(c) < 4:          # specks
            continue
        a = cv2.approxPolyDP(c, 0.75, True).reshape(-1, 2)
        if len(a) < 3:
            continue
        idx = []
        for x, y in a:
            idx.append(len(pts))
            pts.append(((x + 0.5) / PX_PER_U - cx, cy - (y + 0.5) / PX_PER_U))
        paths.append(idx)
    return pts, paths


def width_stats(mask, s_mm):
    """Measured min line width / gap (mm) via morphology: smallest disc that
    removes (opening) ink, or fills (closing) paper, beyond tips and corners."""
    def lost(m, d_px, op):
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d_px, d_px))
        r = cv2.morphologyEx(m, op, k)
        return np.count_nonzero(m != r)
    m = mask.astype(np.uint8)
    px_mm = PX_PER_U / s_mm
    res = {}
    for name, op in (("line", cv2.MORPH_OPEN), ("gap", cv2.MORPH_CLOSE)):
        rows = []
        for mm in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
            d = int(round(mm * px_mm)) | 1
            # thin-feature pixels: what the opening removes that a slightly
            # smaller disc (corner rounding only) does not, as a fraction of ink
            rows.append((mm, lost(m, d, op) / max(1, np.count_nonzero(m))))
        res[name] = rows
    return res


def scad_poly(name, pts, paths):
    p = ",".join(f"[{x:.3f},{y:.3f}]" for x, y in pts)
    q = ",".join("[" + ",".join(map(str, i)) + "]" for i in paths)
    return f"module trellis_logo_{name}_u() polygon(points=[{p}], paths=[{q}]);\n"


def main():
    svg_path = sys.argv[1]
    design_h = float(sys.argv[2]) if len(sys.argv) > 2 else 28.0
    work = os.environ.get("TRELLIS_WORK") or tempfile.mkdtemp(prefix="trellis_logo_")
    os.makedirs(work, exist_ok=True)
    print("renders in", work)
    svg = open(svg_path, encoding="utf-8").read()

    orig = classify(render(svg, os.path.join(work, "orig.png")))
    ys, xs = np.nonzero(orig)
    h_u = (ys.max() - ys.min() + 1) / PX_PER_U
    s = design_h / h_u                            # mm per SVG unit at the design size

    ready_svg, L, G = print_ready(svg, s)
    lab = classify(render(ready_svg, os.path.join(work, "ready.png")))
    ys, xs = np.nonzero(lab)   # (bbox from the raw render; cleaning only trims)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    cx, cy = (x0 + x1) / 2 / PX_PER_U, (y0 + y1) / 2 / PX_PER_U
    w_u, h_u2 = (x1 - x0) / PX_PER_U, (y1 - y0) / PX_PER_U

    # what a 0.4 mm nozzle can actually make: drop slivers thinner than
    # MIN_LINE (the tapering tails where a back strand dives under a front
    # strand, specks between two halos) and fill enclosed holes narrower than
    # MIN_GAP (the tendril's curl).  Acute wedges between a slat and a strand
    # stay: like the crotch of a "V" in a font, only their very tips are finer.
    px_mm = PX_PER_U / s
    def disc(mm):
        d = int(round(mm * px_mm)) | 1
        return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))
    def clean(m):
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, disc(0.8))
        paper = (1 - m).astype(np.uint8)
        n, cc = cv2.connectedComponents(paper, connectivity=4)
        dt = cv2.distanceTransform(paper, cv2.DIST_L2, 5)
        for i in range(1, n):
            reg = cc == i
            ys_, xs_ = np.nonzero(reg)
            touches = ys_.min() == 0 or xs_.min() == 0 or ys_.max() == m.shape[0] - 1 or xs_.max() == m.shape[1] - 1
            if not touches and 2 * dt[reg].max() < 0.6 * px_mm:
                m[reg] = 1
        return m > 0
    m_all = clean(lab > 0)
    vine = clean(lab == 2) & m_all
    parts = {"all": m_all, "trellis": m_all & ~vine, "vine": vine}   # the two colours tile "all"
    preview = np.full(lab.shape + (3,), 255, np.uint8)
    preview[parts["trellis"]] = BROWN[::-1]
    preview[parts["vine"]] = GREEN[::-1]
    cv2.imwrite(os.path.join(work, "clean.png"), preview)
    cv2.imwrite(os.path.join(work, "clean_all.png"), np.where(m_all, 0, 255).astype(np.uint8))
    out = ["// GENERATED by make_logo.py from the Trellis Tools logo (trellis.svg). Do not edit.\n",
           "// Filled outlines in SVG units (y up, centred on the drawn logo).  Strokes thickened\n",
           f"// for printing at >= {design_h} mm tall: lines >= {MIN_LINE_MM} mm, gaps >= {MIN_GAP_MM} mm;\n",
           "// leaf veins left out (too fine to print).\n",
           f"function trellis_logo_w_u() = {w_u:.3f};\n", f"function trellis_logo_h_u() = {h_u2:.3f};\n",
           f"function trellis_logo_min_h() = {design_h};   // mm: smallest height that keeps the minimum features\n"]
    for name, m in parts.items():
        pts, paths = trace(m, cx, cy)
        out.append(scad_poly(name, pts, paths))
        print(f"{name}: {len(paths)} contours, {len(pts)} points")
    with open(os.path.join(HERE, "trellis_logo.scad"), "w", encoding="ascii") as f:
        f.writelines(out)

    print(f"drawn size (units): {w_u:.2f} x {h_u2:.2f}; design height {design_h} mm -> "
          f"{s:.4f} mm/unit, width {w_u * s:.1f} mm")
    print(f"min line {L:.2f} u = {L * s:.2f} mm, min gap {G:.2f} u = {G * s:.2f} mm")
    for k, rows in width_stats(parts["all"], s).items():
        print(k, " ".join(f"{mm}:{f * 100:.2f}%" for mm, f in rows))


if __name__ == "__main__":
    main()
