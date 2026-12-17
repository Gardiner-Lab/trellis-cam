"""Colour: ColorChecker (24-patch) detection, patch sampling and a colour-correction fit
(3x3 matrix or 2nd-order root-polynomial in linear RGB), with CIEDE2000 before / after.

The fit is done on the JPEG (sRGB) values, linearised with the sRGB curve, because that is what
the renderer and any downstream analysis read. (A DNG-based fit would only help a RAW pipeline; no DNG
reader is installed in the main environment.)"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .common import delta_e2000, linear_to_srgb, srgb_to_lab, srgb_to_linear, stats

# Calibrite / X-Rite ColorChecker Classic, 8-bit sRGB (D65), rows top to bottom, patch 1 =
# dark skin at the top left (grey row at the bottom). Classic Mini / Passport "classic" side and
# SpyderCheckr 24's ColorChecker-compatible side use the same 24 colours.
CHART_NAMES = ["dark skin", "light skin", "blue sky", "foliage", "blue flower", "bluish green",
               "orange", "purplish blue", "moderate red", "purple", "yellow green", "orange yellow",
               "blue", "green", "red", "yellow", "magenta", "cyan",
               "white 9.5", "neutral 8", "neutral 6.5", "neutral 5", "neutral 3.5", "black 2"]
CHART_SRGB = np.array([
    [115, 82, 68], [194, 150, 130], [98, 122, 157], [87, 108, 67], [133, 128, 177], [103, 189, 170],
    [214, 126, 44], [80, 91, 166], [193, 90, 99], [94, 60, 108], [157, 188, 64], [224, 163, 46],
    [56, 61, 150], [70, 148, 73], [175, 54, 60], [231, 199, 31], [187, 86, 149], [8, 133, 161],
    [243, 243, 242], [200, 200, 200], [160, 160, 160], [122, 122, 121], [85, 85, 85], [52, 52, 52]],
    dtype=np.float64)
GREYS = list(range(18, 24))
CLIP_HI, CLIP_LO = 250, 3
DE_PASS, DE_WARN = 3.0, 6.0
SPECTRAL_NOTE = ("Under narrow-band (red/blue) LED grow lights a chart-based correction is only exact for "
                 "colours with spectra like the chart's patches; leaf colours can still be off (metamerism). "
                 "Calibrate under the experiment's light, and prefer broad-spectrum white light for colour work.")

# ---------------------------------------------------------------------------------------------
# detection


def _candidates(bgr: np.ndarray) -> List[dict]:
    """Square-ish, solid, uniform regions enclosed by edges (each chart patch is one)."""
    h, w = bgr.shape[:2]
    area_img = h * w
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2Lab)
    found = []
    for blur, (lo, hi), dil in ((3, (20, 50), 3), (5, (10, 30), 3), (3, (30, 80), 5)):
        edges = np.zeros((h, w), np.uint8)
        for c in range(3):
            ch = cv2.GaussianBlur(lab[..., c], (blur, blur), 0)
            edges |= cv2.Canny(ch, lo, hi)
        edges = cv2.dilate(edges, np.ones((dil, dil), np.uint8))
        n, labels, st, cent = cv2.connectedComponentsWithStats((edges == 0).astype(np.uint8), connectivity=4)
        for k in range(1, n):
            x, y, bw, bh, a = st[k]
            if a < max(40, area_img / 40000) or a > area_img / 40:
                continue
            if x == 0 or y == 0 or x + bw >= w or y + bh >= h:
                continue
            ys, xs = np.nonzero(labels[y:y + bh, x:x + bw] == k)
            pts = np.stack([xs + x, ys + y], axis=1).astype(np.float32)
            (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
            if rw < 4 or rh < 4:
                continue
            asp = max(rw, rh) / min(rw, rh)
            fill = a / (rw * rh)
            if asp > 1.35 or fill < 0.82:
                continue
            found.append({"c": np.array([cx, cy]), "side": float(np.sqrt(rw * rh)), "angle": ang % 90.0,
                          "area": float(a)})
    # de-duplicate (the same patch found in several passes)
    out: List[dict] = []
    for f in sorted(found, key=lambda d: -d["area"]):
        if all(np.linalg.norm(f["c"] - o["c"]) > 0.4 * min(f["side"], o["side"]) for o in out):
            out.append(f)
    return out


def _angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 90.0
    return min(d, 90.0 - d)


def _best_group(cands: List[dict]) -> List[dict]:
    """Largest set of candidates with similar size and orientation that sit on a common lattice."""
    best: List[dict] = []
    for ref in cands:
        grp = [c for c in cands if 0.75 < c["side"] / ref["side"] < 1.33 and _angle_diff(c["angle"], ref["angle"]) < 8]
        if len(grp) <= len(best):
            continue
        # keep the connected cluster (neighbours within ~1.8 patch sides) containing ref
        side = np.median([g["side"] for g in grp])
        cl = [ref]
        rest = [g for g in grp if g is not ref]
        changed = True
        while changed:
            changed = False
            keep = []
            for g in rest:
                if any(np.linalg.norm(g["c"] - c["c"]) < 1.9 * side for c in cl):
                    cl.append(g)
                    changed = True
                else:
                    keep.append(g)
            rest = keep
        if len(cl) > len(best):
            best = cl
    return best


def _lattice(group: List[dict]) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Integer lattice indices (N, 2) for the group's centres and a homography index -> pixel."""
    if len(group) < 6:
        return None
    pts = np.array([g["c"] for g in group])
    th = np.radians(np.median([g["angle"] for g in group]))
    u = np.array([np.cos(th), np.sin(th)])
    v = np.array([-np.sin(th), np.cos(th)])
    d = pts[:, None, :] - pts[None, :, :]
    dist = np.linalg.norm(d, axis=2) + np.eye(len(pts)) * 1e9
    pitch = float(np.median(dist.min(axis=1)))
    proj = np.stack([pts @ u, pts @ v], axis=1)
    o = proj[np.argmin(proj.sum(axis=1))]
    idx = np.rint((proj - o) / pitch).astype(int)
    idx -= idx.min(axis=0)
    if len({tuple(i) for i in idx}) != len(idx):
        return None
    if idx[:, 0].max() > 5 or idx[:, 1].max() > 5:
        return None
    H, _ = cv2.findHomography(idx.astype(np.float64), pts.astype(np.float64), 0)
    if H is None:
        return None
    return idx, H


# The 8 ways a 6x4 chart can appear (rotations, and mirrored when the camera flips one axis).
def _layouts():
    out = []
    for rot in range(4):
        for mirror in (False, True):
            def f(c, r, rot=rot, mirror=mirror):
                # (c, r) on the reference chart (6 cols x 4 rows) -> displayed lattice position
                x, y, W, H = c, r, 6, 4
                if mirror:
                    x = W - 1 - x
                for _ in range(rot):
                    x, y, W, H = H - 1 - y, x, H, W
                return x, y, W, H
            out.append(((rot, mirror), f))
    return out


LAYOUTS = _layouts()


def _fit_residual(cam_rgb: np.ndarray) -> float:
    """Mean dE2000 after a 3x3 linear fit (orientation score; robust to any colour cast)."""
    try:
        M = fit_matrix(srgb_to_linear(cam_rgb / 255.0), srgb_to_linear(CHART_SRGB / 255.0), "ccm3x3")
    except np.linalg.LinAlgError:
        return 1e9
    pred = np.clip(linear_to_srgb(_features(srgb_to_linear(cam_rgb / 255.0), "ccm3x3") @ M), 0, 1) * 255
    return float(np.mean(delta_e2000(srgb_to_lab(pred), srgb_to_lab(CHART_SRGB))))


def sample_patches(bgr: np.ndarray, centres: np.ndarray, half: float) -> Tuple[np.ndarray, np.ndarray]:
    """Median RGB (0-255, R,G,B) and clipped fraction in a (2*half)^2 box around each centre."""
    h, w = bgr.shape[:2]
    rgb = np.zeros((len(centres), 3))
    clip = np.zeros(len(centres))
    hf = max(1, int(half))
    for k, (x, y) in enumerate(centres):
        x0, x1 = int(round(x)) - hf, int(round(x)) + hf + 1
        y0, y1 = int(round(y)) - hf, int(round(y)) + hf + 1
        if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
            rgb[k] = np.nan
            clip[k] = 1
            continue
        box = bgr[y0:y1, x0:x1].reshape(-1, 3)
        rgb[k] = np.median(box, axis=0)[::-1]
        clip[k] = float(np.mean((box >= CLIP_HI).any(axis=1) | (box <= CLIP_LO).all(axis=1)))
    return rgb, clip


def detect_chart(bgr: np.ndarray, max_dim: int = 1600) -> Optional[dict]:
    """Find a 24-patch chart. Returns {"centres" (24,2) full-res px in reference order, "pitch_px",
    "orientation", "n_found", "method"} or None. A small chart (camera far above the tray, e.g. a
    Mini chart at 1 m with the CM3 Wide: ~24 px patches) is lost on the downscaled copy, so a miss
    is retried once at full resolution."""
    h, w = bgr.shape[:2]
    det = _detect_chart_at(bgr, min(1.0, max_dim / max(h, w)))
    if det is None and max_dim < max(h, w):
        det = _detect_chart_at(bgr, 1.0)
    return det


def _detect_chart_at(bgr: np.ndarray, s: float) -> Optional[dict]:
    h, w = bgr.shape[:2]
    small = cv2.resize(bgr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else bgr
    group = _best_group(_candidates(small))
    lat = _lattice(group)
    if lat is None:
        return None
    idx, H = lat
    span = idx.max(axis=0) + 1
    best = None
    for (rot, mirror), f in LAYOUTS:
        _, _, W, Hh = f(0, 0)
        if span[0] > W or span[1] > Hh:
            continue
        for ox in range(W - span[0] + 1):
            for oy in range(Hh - span[1] + 1):
                grid = np.zeros((24, 2))
                for k in range(24):
                    r, c = divmod(k, 6)
                    x, y, _, _ = f(c, r)
                    grid[k] = (x - ox, y - oy)
                pts = cv2.perspectiveTransform(grid.reshape(-1, 1, 2), H).reshape(-1, 2)
                if pts.min() < 0 or pts[:, 0].max() >= small.shape[1] or pts[:, 1].max() >= small.shape[0]:
                    continue
                pitch = float(np.median(np.linalg.norm(np.diff(pts.reshape(4, 6, 2), axis=1), axis=2)))
                rgb, _ = sample_patches(small, pts, 0.18 * pitch)
                if np.isnan(rgb).any():
                    continue
                score = _fit_residual(rgb)
                if best is None or score < best[0]:
                    best = (score, pts, pitch, (rot, mirror))
    if best is None:
        return None
    score, pts, pitch, (rot, mirror) = best
    return {"centres": (pts + 0.5) / s - 0.5, "pitch_px": pitch / s, "orientation_deg": 90 * rot,
            "mirrored": mirror, "n_found": len(group), "fit_score": round(score, 3), "method": "auto"}


def chart_from_corners(corners: Sequence[Sequence[float]]) -> dict:
    """Manual fallback: centres of patches 1 (dark skin), 6 (bluish green), 24 (black) and 19
    (white), clicked in that order, in full-resolution pixels."""
    src = np.array([[0, 0], [5, 0], [5, 3], [0, 3]], np.float64)
    dst = np.asarray(corners, np.float64).reshape(4, 2)
    H = cv2.getPerspectiveTransform(src.astype(np.float32), dst.astype(np.float32))
    grid = np.array([[c, r] for r in range(4) for c in range(6)], np.float64)
    pts = cv2.perspectiveTransform(grid.reshape(-1, 1, 2), H).reshape(-1, 2)
    pitch = float(np.median(np.linalg.norm(np.diff(pts.reshape(4, 6, 2), axis=1), axis=2)))
    return {"centres": pts, "pitch_px": pitch, "orientation_deg": None, "mirrored": None, "n_found": 4,
            "method": "manual"}


# ---------------------------------------------------------------------------------------------
# fit


def _features(lin: np.ndarray, model: str) -> np.ndarray:
    lin = np.clip(np.asarray(lin, np.float64), 0, None)
    if model == "ccm3x3":
        return lin
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    return np.stack([r, g, b, np.sqrt(r * g), np.sqrt(g * b), np.sqrt(r * b)], axis=-1)


def fit_matrix(cam_lin: np.ndarray, ref_lin: np.ndarray, model: str, weights=None) -> np.ndarray:
    X = _features(cam_lin, model)
    if weights is not None:
        sw = np.sqrt(np.asarray(weights, np.float64))[:, None]
        X, Y = X * sw, ref_lin * sw
    else:
        Y = ref_lin
    M, *_ = np.linalg.lstsq(X, Y, rcond=None)
    return M


def correct_linear(lin: np.ndarray, M: np.ndarray, model: str) -> np.ndarray:
    """Apply a fitted correction to linear RGB (..., 3) (R, G, B order)."""
    # Elementwise sums rather than ``X @ M``: renderers call this from thread pools, and the
    # concurrent BLAS matmul crashed (access violation) with numpy 2.0 / OpenBLAS on Windows.
    lin = np.clip(np.asarray(lin, np.float32), 0, None)
    M = np.asarray(M, np.float32)
    feats = [lin[..., 0], lin[..., 1], lin[..., 2]]
    if model != "ccm3x3":
        r, g, b = feats
        feats += [np.sqrt(r * g), np.sqrt(g * b), np.sqrt(r * b)]
    out = np.empty(lin.shape, np.float32)
    for c in range(3):
        acc = feats[0] * M[0, c]
        for k in range(1, len(feats)):
            acc += feats[k] * M[k, c]
        out[..., c] = acc
    return out


def _de(rgb_u8: np.ndarray, ref_u8: np.ndarray) -> np.ndarray:
    return delta_e2000(srgb_to_lab(rgb_u8), srgb_to_lab(ref_u8))


def fit_colour(rgb: np.ndarray, clipped: np.ndarray, models=("ccm3x3", "rootpoly2")) -> dict:
    """rgb: (24, 3) measured sRGB 0-255 in reference order. Picks the model with the lowest
    leave-one-out dE2000 (the 3x3 matrix unless root-polynomial is clearly, >10 %, better)."""
    ok = ~np.isnan(rgb).any(axis=1) & (clipped < 0.05)
    n_ok = int(ok.sum())
    if n_ok < 10:
        return {"status": "fail", "error": f"only {n_ok} unclipped patches could be measured (need >= 10)"}
    cam_lin = srgb_to_linear(np.nan_to_num(rgb) / 255.0)
    ref_lin = srgb_to_linear(CHART_SRGB / 255.0)
    before = _de(np.nan_to_num(rgb), CHART_SRGB)
    res = {}
    for m in models:
        M = fit_matrix(cam_lin[ok], ref_lin[ok], m)
        pred = np.clip(linear_to_srgb(correct_linear(cam_lin, M, m)), 0, 1) * 255
        after = _de(pred, CHART_SRGB)
        loo = np.full(24, np.nan)
        idx = np.nonzero(ok)[0]
        for k in idx:
            keep = ok.copy()
            keep[k] = False
            Mk = fit_matrix(cam_lin[keep], ref_lin[keep], m)
            pk = np.clip(linear_to_srgb(correct_linear(cam_lin[k:k + 1], Mk, m)), 0, 1) * 255
            loo[k] = _de(pk, CHART_SRGB[k:k + 1])[0]
        res[m] = {"M": M, "after": after, "loo": loo, "pred": pred}
    best = "ccm3x3"
    if "rootpoly2" in res and "ccm3x3" in res and \
            np.nanmean(res["rootpoly2"]["loo"]) < 0.9 * np.nanmean(res["ccm3x3"]["loo"]):
        best = "rootpoly2"
    if best not in res:
        best = next(iter(res))
    r = res[best]
    de_after = stats(r["after"][ok])
    status = "pass" if de_after["mean"] <= DE_PASS else ("warn" if de_after["mean"] <= DE_WARN else "fail")
    warnings = []
    if n_ok < 24:
        warnings.append(f"{24 - n_ok} patch(es) clipped or unreadable and left out of the fit: "
                        + ", ".join(CHART_NAMES[k] for k in range(24) if not ok[k]))
    if status != "pass":
        warnings.append(f"mean dE2000 after correction {de_after['mean']:.1f} (target <= {DE_PASS})")
    grey = [k for k in GREYS if ok[k]]
    return {
        "status": status, "model": best, "matrix": np.asarray(r["M"]).tolist(), "space": "linear sRGB (R,G,B)",
        "source": "jpeg",
        "delta_e_before": stats(before[ok]), "delta_e_after": stats(r["after"][ok]),
        "delta_e_loo": stats(r["loo"][ok]),
        "models_compared": {m: {"delta_e_after_mean": stats(v["after"][ok])["mean"],
                                "delta_e_loo_mean": stats(v["loo"][ok])["mean"]} for m, v in res.items()},
        "white_balance_error_before": _grey_cast(rgb[grey]) if grey else None,
        "white_balance_error_after": _grey_cast(r["pred"][grey]) if grey else None,
        "patches": [{"n": k + 1, "name": CHART_NAMES[k], "measured": None if np.isnan(rgb[k]).any() else
                     [round(float(x), 1) for x in rgb[k]], "reference": CHART_SRGB[k].astype(int).tolist(),
                     "corrected": [round(float(x), 1) for x in r["pred"][k]],
                     "de_before": round(float(before[k]), 2), "de_after": round(float(r["after"][k]), 2),
                     "used": bool(ok[k]), "clipped_frac": round(float(clipped[k]), 3)} for k in range(24)],
        "note": SPECTRAL_NOTE, "warnings": warnings,
    }


def _grey_cast(rgb: np.ndarray) -> float:
    """Mean chroma of the neutral patches as max |R-G|,|B-G| relative to G (0 = neutral)."""
    rgb = np.asarray(rgb, np.float64)
    g = np.maximum(rgb[:, 1], 1)
    return round(float(np.mean(np.maximum(np.abs(rgb[:, 0] - g), np.abs(rgb[:, 2] - g)) / g)), 4)


def analyse_chart(bgr: np.ndarray, corners=None) -> dict:
    det = chart_from_corners(corners) if corners is not None else detect_chart(bgr)
    if det is None:
        return {"status": "fail", "error": "colour chart not found; click the centres of patches 1, 6, 24 and 19 "
                "in the dashboard calibration page (manual fallback)"}
    rgb, clip = sample_patches(bgr, det["centres"], 0.18 * det["pitch_px"])
    out = fit_colour(rgb, clip)
    out["detection"] = {k: (np.round(v, 2).tolist() if isinstance(v, np.ndarray) else v) for k, v in det.items()}
    return out


def iter_orientations() -> List[Tuple[int, bool]]:
    return [k for k, _ in LAYOUTS]


__all__ = ["CHART_SRGB", "CHART_NAMES", "detect_chart", "chart_from_corners", "fit_colour", "analyse_chart",
           "correct_linear", "SPECTRAL_NOTE"]
