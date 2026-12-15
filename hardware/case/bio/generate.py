#!/usr/bin/env python
"""Trellis Cam, bio-inspired style: pattern generator.

Writes bio_patterns.scad (OpenSCAD functions that return plain data) next to
this script.  Everything is deterministic (fixed seed), so re-running gives a
byte-identical file.

  leaf venation  (side walls of the lid, style="bio")
      A crop of one large leaf: a midrib along Z (the case height) and
      alternate secondary veins that leave it at ~55 deg and bend slowly
      toward the apex, plus fine percurrent tertiary veins between them.
      Drawn in mm on the reference side face (depth OL_REF x height H_REF,
      the Wide + fold-200 case); the .scad scales X by OL/OL_REF for other
      depths.  Each vein is a polyline of [x, z, width].
      trellis_case.scad decides per segment whether a vein is a through
      vent (inside a vent zone) or only a shallow groove (texture).
  wall voronoi   cells for vent_pattern="voronoi" on the side walls:
      anisotropic (wide in X, short in Z) so that, after the rib inset, no
      cell is taller than the 45 deg channel shift: no straight line of sight.
  floor leaf     herring-bone venation tile for the body floor.
  floor voronoi  isotropic cells for the body floor.

Usage:  .venv/Scripts/python hardware/case/bio/generate.py
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.spatial import Voronoi

SEED = 20261214
HERE = Path(__file__).resolve().parent
OUT = HERE / "bio_patterns.scad"

OL_REF = 48.87      # Wide + fold-200 case depth (mm)
H_REF = 93.7        # Pi 5 case height (mm), the same for every Pi 5 variant
LEAF_PITCH = 4.8    # secondary veins: spacing along the midrib, per side (mm)


# ---------------------------------------------------------------------------
#  Leaf venation for the side walls
# ---------------------------------------------------------------------------
def leaf(rng):
    veins = []           # [kind, [[x, z, w], ...]]   kind 0 midrib, 1 secondary
    xm0 = 0.50 * OL_REF  # midrib position
    def xm(z):           # gentle bow of the midrib
        return xm0 + 1.4 * math.sin(math.pi * (z + 6) / (H_REF + 12))
    def wm(z):           # midrib width tapers toward the apex (top)
        return 1.9 - 0.8 * min(max(z / H_REF, 0), 1)
    zs = np.arange(-6.0, H_REF + 6.01, 1.0)
    veins.append([0, [[xm(z), z, wm(z)] for z in zs]])

    # secondaries: alternate, PITCH mm apart on each side.  Near the base they
    # spread almost square to the midrib (as in most dicot leaves), toward the
    # apex they rise; each bends a further ~10 deg toward the apex.
    pitch = LEAF_PITCH
    z = -8.0
    side = 1
    while z < H_REF + 4:
        zj = z + rng.uniform(-0.4, 0.4)
        f = min(max(zj / H_REF, 0.0), 1.0)
        a0 = math.radians(12 + 24 * f + rng.uniform(-1.5, 1.5))   # from the X axis, at the midrib
        a1 = a0 + math.radians(10)
        x, zz = xm(zj), zj
        pts = []
        L, n = 36.0, 36
        for k in range(n + 1):
            t = k / n
            a = a0 + (a1 - a0) * t * t
            pts.append([x, zz, 2.9 - 0.8 * t])
            x += side * L / n * math.cos(a)
            zz += L / n * math.sin(a)
            if x < -4 or x > OL_REF + 4:
                break
        veins.append([1, pts])
        z += pitch / 2
        side = -side
    return veins


# ---------------------------------------------------------------------------
#  Voronoi helpers
# ---------------------------------------------------------------------------
def jittered_seeds(rng, x0, x1, y0, y1, sx, sy, jit=0.32):
    pts = []
    row = 0
    y = y0
    while y <= y1:
        off = (row % 2) * sx / 2
        x = x0 + off
        while x <= x1:
            pts.append([x + rng.uniform(-jit, jit) * sx, y + rng.uniform(-jit, jit) * sy])
            x += sx
        y += sy
        row += 1
    return np.array(pts)


def voronoi_cells(seeds, box):
    """Finite Voronoi cells (convex polygons, CCW) of the seeds inside box."""
    x0, x1, y0, y1 = box
    vor = Voronoi(seeds)
    cells = []
    for i, ri in enumerate(vor.point_region):
        reg = vor.regions[ri]
        if not reg or -1 in reg:
            continue
        poly = vor.vertices[reg]
        if (poly[:, 0] < x0).any() or (poly[:, 0] > x1).any() or (poly[:, 1] < y0).any() or (poly[:, 1] > y1).any():
            continue
        c = poly.mean(0)
        ang = np.arctan2(poly[:, 1] - c[1], poly[:, 0] - c[0])
        poly = poly[np.argsort(ang)]
        cells.append(poly)
    return cells


def inset_convex(poly, d):
    """Inset a convex CCW polygon by d (half-plane intersection)."""
    n = len(poly)
    lines = []
    for k in range(n):
        p, q = poly[k], poly[(k + 1) % n]
        t = q - p
        L = np.linalg.norm(t)
        if L < 1e-9:
            continue
        nrm = np.array([-t[1], t[0]]) / L          # inward normal for CCW
        lines.append((p + nrm * d, t / L))
    out = []
    m = len(lines)
    for k in range(m):
        (p1, t1), (p2, t2) = lines[k - 1], lines[k]
        den = t1[0] * t2[1] - t1[1] * t2[0]
        if abs(den) < 1e-12:
            continue
        s = ((p2[0] - p1[0]) * t2[1] - (p2[1] - p1[1]) * t2[0]) / den
        out.append(p1 + s * t1)
    out = np.array(out)
    # validate: every vertex must be inside all inset half-planes
    for p, t in lines:
        nrm = np.array([-t[1], t[0]])
        if ((out - p) @ nrm < -1e-6).any():
            return None
    return out


def area(poly):
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def wall_voronoi(rng, rib=1.5, max_h=3.3):
    seeds = jittered_seeds(rng, -12, OL_REF + 70, -12, H_REF + 14, 6.4, 4.3, 0.28)
    out = []
    for c in voronoi_cells(seeds, (-20, OL_REF + 80, -20, H_REF + 25)):
        ci = inset_convex(c, rib / 2)
        if ci is None or area(ci) < 3.0:
            continue
        if ci[:, 1].max() - ci[:, 1].min() > max_h:          # keep every cell shorter than the channel shift
            cz = ci[:, 1].mean()
            ci[:, 1] = cz + (ci[:, 1] - cz) * max_h / (ci[:, 1].max() - ci[:, 1].min())
        out.append(ci)
    return out


def floor_voronoi(rng, rib=1.6):
    seeds = jittered_seeds(rng, -10, 75, -10, 85, 5.6, 4.85, 0.3)
    out = []
    for c in voronoi_cells(seeds, (-20, 85, -20, 95)):
        ci = inset_convex(c, rib / 2)
        if ci is not None and area(ci) >= 3.0:
            out.append(ci)
    return out


def floor_leaf(rng):
    """Floor tile (x = depth, y = across): separate lens-shaped 'leaflet' slots
    in chevron columns (a herring-bone of secondary veins without the midrib).
    Each slot is a 3-point polyline: pointed ends, widest in the middle."""
    veins = []
    # Rows are NOT staggered: every PX there is a solid "rung" (>= 1.4 mm) right across the floor,
    # so the floor (vertical when the body prints front face down) never becomes a lattice of
    # tiny islands (PrusaSlicer: "thin fragile part").  Webs >= 1.44 mm (checked analytically).
    L, W, PX, PY, ANG = 6.4, 2.5, 8.5, 4.0, 15
    for j, yc in enumerate(np.arange(-8, 84, PY)):
        a = math.radians(ANG if j % 2 else -ANG)
        for x0 in np.arange(-8, 76, PX):
            c = np.array([x0, yc])
            d = np.array([math.cos(a), math.sin(a)]) * L / 2
            # subdivided (0.65 mm) so the .scad can trim a leaflet near a keep-out instead of dropping it
            n = 10
            pts = []
            for k in range(n + 1):
                t = -1 + 2 * k / n
                pts.append([*(c + t * d), 0.9 + (W - 0.9) * (1 - abs(t))])
            veins.append([1, pts])
    return veins


# ---------------------------------------------------------------------------
def fmt_pts(pts, nd=3):
    return "[" + ",".join("[" + ",".join(f"{v:.{nd}f}" for v in p) + "]" for p in pts) + "]"


def main():
    rng = np.random.default_rng(SEED)
    lv = leaf(rng)
    wv = wall_voronoi(rng)
    fv = floor_voronoi(rng)
    fl = floor_leaf(rng)
    lines = [
        "// GENERATED by generate.py (seed %d). Do not edit; re-run the script." % SEED,
        "// Plain data for trellis_case.scad, style = \"bio\".  Units: mm.",
        f"function bio_leaf_ref() = [{OL_REF}, {H_REF}];   // reference side face [depth X, height Z]",
        "// side-wall leaf: [kind, [[x, z, width], ...]]  kind 0 = midrib, 1 = secondary, 2 = tertiary",
        "function bio_leaf_veins() = [",
        ",\n".join(f" [{k}, {fmt_pts(p)}]" for k, p in lv),
        "];",
        "// side-wall Voronoi cells (already inset by half a rib), [[x, z], ...]",
        "function bio_wall_cells() = [",
        ",\n".join(" " + fmt_pts(c) for c in wv),
        "];",
        "// floor Voronoi cells (inset), [[x, y], ...]",
        "function bio_floor_cells() = [",
        ",\n".join(" " + fmt_pts(c) for c in fv),
        "];",
        "// floor herring-bone venation tile: [kind, [[x, y, width], ...]]",
        "function bio_floor_veins() = [",
        ",\n".join(f" [{k}, {fmt_pts(p)}]" for k, p in fl),
        "];",
        "",
    ]
    OUT.write_bytes("\n".join(lines).encode("utf-8"))
    print(f"wrote {OUT}: {len(lv)} leaf veins, {len(wv)} wall cells, {len(fv)} floor cells, {len(fl)} floor veins")


if __name__ == "__main__":
    main()
