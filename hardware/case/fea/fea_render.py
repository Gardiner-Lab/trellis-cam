"""Tiny software renderer for FEA heat maps (OpenCV only, no matplotlib).

Flat-shaded boundary triangles, painter's algorithm, turbo colour map,
colour bar in MPa, hot-spot marker and an axis triad (case coordinates).
"""
from __future__ import annotations

import cv2
import numpy as np


def turbo(x):
    """Polynomial approximation of Google's Turbo colormap, x in [0,1] -> RGB 0..1."""
    x = np.clip(np.asarray(x, float), 0, 1)
    r = 0.13572138 + x * (4.61539260 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943))))
    g = 0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604))))
    b = 0.10667330 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))))
    return np.clip(np.stack([r, g, b], -1), 0, 1)


def view_matrix(az, el):
    """Rows = screen right, screen up, toward viewer; az about +Z (case), el above XY plane."""
    a, e = np.radians(az), np.radians(el)
    d = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])  # toward viewer
    up0 = np.array([0, 0, 1.0]) if abs(d[2]) < 0.95 else np.array([1.0, 0, 0])
    right = np.cross(up0, d); right /= np.linalg.norm(right)
    up = np.cross(d, right)
    return np.stack([right, up, d])


def render(pts, tris, val, out, az=30, el=25, title="", vmin=None, vmax=None, unit="MPa",
           mark=None, mark_label="", size=(900, 700), zoom_box=None, label_lines=(), up_hint=None):
    V = view_matrix(az, el)
    P = pts @ V.T
    vals_t = val[tris].mean(axis=1)
    if vmin is None:
        vmin = float(np.min(val))
    if vmax is None:
        vmax = float(np.percentile(val, 99.9))
    W, Hh = size
    S = 2  # supersample
    plot_w = int((W - 170) * S); plot_h = int((Hh - 70) * S)
    if zoom_box is not None:
        lo, hi = np.asarray(zoom_box[0]), np.asarray(zoom_box[1])
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) @ V.T
        mn, mx = corners[:, :2].min(0), corners[:, :2].max(0)
    else:
        mn, mx = P[:, :2].min(0), P[:, :2].max(0)
    sc = 0.92 * min(plot_w / (mx[0] - mn[0]), plot_h / (mx[1] - mn[1]))
    c0 = (mn + mx) / 2
    sx = (P[:, 0] - c0[0]) * sc + plot_w / 2 + 10 * S
    sy = -(P[:, 1] - c0[1]) * sc + plot_h / 2 + 50 * S
    # z-buffer rasteriser with per-pixel interpolation of the field (Gouraud) and flat shading
    HH, WW = Hh * S, W * S
    zbuf = np.full((HH, WW), -np.inf)
    vbuf = np.full((HH, WW), np.nan)
    sbuf = np.ones((HH, WW))
    a, b, c = pts[tris[:, 0]], pts[tris[:, 1]], pts[tris[:, 2]]
    n = np.cross(b - a, c - a); n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-30
    light = np.array([0.35, 0.5, 0.8]); light /= np.linalg.norm(light)
    shade = 0.55 + 0.45 * np.abs((n @ V.T) @ light)
    X, Y, Z = sx[tris], sy[tris], P[tris, 2]
    vv = val[tris]
    x0s = np.clip(np.floor(X.min(1)).astype(int), 0, WW - 1); x1s = np.clip(np.ceil(X.max(1)).astype(int), 0, WW - 1)
    y0s = np.clip(np.floor(Y.min(1)).astype(int), 0, HH - 1); y1s = np.clip(np.ceil(Y.max(1)).astype(int), 0, HH - 1)
    for k in range(len(tris)):
        xa, xb, ya, yb = x0s[k], x1s[k], y0s[k], y1s[k]
        if xb < xa or yb < ya:
            continue
        gx, gy = np.meshgrid(np.arange(xa, xb + 1) + 0.5, np.arange(ya, yb + 1) + 0.5)
        (p0x, p1x, p2x), (p0y, p1y, p2y) = X[k], Y[k]
        den = (p1y - p2y) * (p0x - p2x) + (p2x - p1x) * (p0y - p2y)
        if abs(den) < 1e-12:
            continue
        l0 = ((p1y - p2y) * (gx - p2x) + (p2x - p1x) * (gy - p2y)) / den
        l1 = ((p2y - p0y) * (gx - p2x) + (p0x - p2x) * (gy - p2y)) / den
        l2 = 1 - l0 - l1
        inside = (l0 >= -1e-3) & (l1 >= -1e-3) & (l2 >= -1e-3)
        if not inside.any():
            continue
        zz = l0 * Z[k, 0] + l1 * Z[k, 1] + l2 * Z[k, 2]
        sub = zbuf[ya:yb + 1, xa:xb + 1]
        upd = inside & (zz > sub)
        if not upd.any():
            continue
        sub[upd] = zz[upd]
        vbuf[ya:yb + 1, xa:xb + 1][upd] = (l0 * vv[k, 0] + l1 * vv[k, 1] + l2 * vv[k, 2])[upd]
        sbuf[ya:yb + 1, xa:xb + 1][upd] = shade[k]
    img = np.full((HH, WW, 3), 255, np.uint8)
    hit = np.isfinite(zbuf)
    colf = turbo((vbuf[hit] - vmin) / max(vmax - vmin, 1e-12)) * sbuf[hit][:, None]
    img[hit] = (colf[:, ::-1] * 255).astype(np.uint8)
    if mark is not None:
        mp = np.asarray(mark) @ V.T
        mx_, my_ = (mp[0] - c0[0]) * sc + plot_w / 2 + 10 * S, -(mp[1] - c0[1]) * sc + plot_h / 2 + 50 * S
        cv2.circle(img, (int(mx_), int(my_)), 14 * S, (0, 0, 0), 2 * S, cv2.LINE_AA)
        cv2.circle(img, (int(mx_), int(my_)), 16 * S, (255, 255, 255), 1 * S, cv2.LINE_AA)
        if mark_label:
            cv2.putText(img, mark_label, (int(mx_) + 18 * S, int(my_) - 10 * S), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55 * S, (0, 0, 0), 2 * S, cv2.LINE_AA)
    img = cv2.resize(img, (W, Hh), interpolation=cv2.INTER_AREA)
    # title
    cv2.putText(img, title, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (0, 0, 0), 1, cv2.LINE_AA)
    for i, line in enumerate(label_lines):
        cv2.putText(img, line, (12, 48 + 18 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (40, 40, 40), 1, cv2.LINE_AA)
    # colour bar
    x0, y0, bw, bh = W - 120, 70, 26, Hh - 150
    grad = turbo(np.linspace(1, 0, bh))[:, None, ::-1] * 255
    img[y0:y0 + bh, x0:x0 + bw] = np.repeat(grad, bw, axis=1).astype(np.uint8)
    cv2.rectangle(img, (x0, y0), (x0 + bw, y0 + bh), (0, 0, 0), 1)
    for k in range(6):
        v = vmin + (vmax - vmin) * k / 5
        yy = int(y0 + bh - bh * k / 5)
        cv2.line(img, (x0 + bw, yy), (x0 + bw + 5, yy), (0, 0, 0), 1)
        cv2.putText(img, f"{v:.1f}", (x0 + bw + 8, yy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.putText(img, unit, (x0 - 4, y0 - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    # axis triad (case coordinates)
    o = np.array([60, Hh - 55])
    for vec, name, cc in (([1, 0, 0], "X", (0, 0, 200)), ([0, 1, 0], "Y", (0, 150, 0)), ([0, 0, 1], "Z", (200, 0, 0))):
        d = V @ np.array(vec, float)
        e = (o + np.array([d[0], -d[1]]) * 35).astype(int)
        cv2.arrowedLine(img, tuple(o), tuple(e), cc, 2, cv2.LINE_AA, tipLength=0.25)
        cv2.putText(img, name, tuple(e + np.array([3, 4])), cv2.FONT_HERSHEY_SIMPLEX, 0.5, cc, 1, cv2.LINE_AA)
    if up_hint:
        cv2.putText(img, up_hint, (110, Hh - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (60, 60, 60), 1, cv2.LINE_AA)
    cv2.imwrite(str(out), img)
    return out
