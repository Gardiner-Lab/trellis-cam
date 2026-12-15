"""Lens distortion: checkerboard corner detection, camera calibration with model selection
(standard / rational / fisheye) by cross-validated reprojection error, coverage and undistortion."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .common import to_gray

PATTERN = (9, 6)        # inner corners of docs/calibration/checkerboard_9x6_25mm_A4.svg
SQUARE_MM = 25.0
DETECT_MAX_DIM = 1600   # corners are found on a downscaled copy, then refined at full resolution
MODELS = ("standard", "rational", "fisheye")
N_PARAMS = {"standard": 5, "rational": 8, "fisheye": 4}
COVERAGE_GRID = (8, 6)  # cells across x down for the coverage map
RMS_PASS, RMS_WARN = 0.5, 1.0
COVERAGE_PASS, COVERAGE_WARN = 0.75, 0.5
SUBPIX = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 1e-3)
CAL_CRIT = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 200, 1e-9)
UNDIST_CRIT = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 100, 1e-10)  # default is 5 iterations only


def object_points(pattern=PATTERN, square_mm: float = SQUARE_MM) -> np.ndarray:
    nx, ny = pattern
    g = np.zeros((nx * ny, 3), np.float32)
    g[:, :2] = np.mgrid[0:nx, 0:ny].T.reshape(-1, 2) * square_mm
    return g


def _find_board(gray: np.ndarray, s: float, pattern) -> Optional[np.ndarray]:
    """Corners found on ``gray`` resized by ``s`` (in the resized image's pixels), or None."""
    h, w = gray.shape
    small = cv2.resize(gray, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else gray
    try:
        ok, c = cv2.findChessboardCornersSB(small, pattern, flags=cv2.CALIB_CB_NORMALIZE_IMAGE
                                            | cv2.CALIB_CB_EXHAUSTIVE | cv2.CALIB_CB_ACCURACY)
        if ok:
            return c
    except cv2.error:
        pass
    ok, c = cv2.findChessboardCorners(small, pattern, flags=cv2.CALIB_CB_ADAPTIVE_THRESH
                                      | cv2.CALIB_CB_NORMALIZE_IMAGE)
    return c if ok else None


def detect_corners(img: np.ndarray, pattern=PATTERN, max_dim: int = DETECT_MAX_DIM) -> Optional[np.ndarray]:
    """(N, 1, 2) float32 sub-pixel corners in full-resolution pixels, or None."""
    gray = to_gray(img)
    h, w = gray.shape
    corners, s = None, 1.0
    # A board far from the camera (small squares, e.g. an A4 board at 1.5-2 m with the Wide) is
    # lost on the downscaled copy: retry once at twice the size before giving up.
    for md in (max_dim, max_dim * 2):
        s = min(1.0, md / max(h, w))
        corners = _find_board(gray, s, pattern)
        if corners is not None or s >= 1.0:
            break
    if corners is None:
        return None
    corners = corners.reshape(-1, 1, 2).astype(np.float32)
    if s < 1:
        corners = (corners + 0.5) / s - 0.5
    # refine at full resolution; window ~ a quarter of the local square size
    pts = corners.reshape(pattern[1], pattern[0], 2)
    d = min(np.median(np.linalg.norm(np.diff(pts, axis=1), axis=2)),
            np.median(np.linalg.norm(np.diff(pts, axis=0), axis=2)))
    win = int(max(2, min(15, d * 0.25)))
    try:
        corners = cv2.cornerSubPix(gray, corners, (win, win), (-1, -1), SUBPIX)
    except cv2.error:
        pass
    return corners


# ---------------------------------------------------------------------------------------------
# calibration


def _calibrate_one(model: str, objp: List[np.ndarray], imgp: List[np.ndarray], size: Tuple[int, int]):
    """-> (rms, K, dist, rvecs, tvecs) or raises cv2.error."""
    if model == "fisheye":
        obj = [o.reshape(-1, 1, 3).astype(np.float64) for o in objp]
        img = [i.reshape(-1, 1, 2).astype(np.float64) for i in imgp]
        K = np.eye(3)
        D = np.zeros((4, 1))
        flags = cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC | cv2.fisheye.CALIB_FIX_SKEW
        rms, K, D, rv, tv = cv2.fisheye.calibrate(obj, img, size, K, D, flags=flags, criteria=CAL_CRIT)
        return float(rms), K, D.reshape(-1), list(rv), list(tv)
    flags = cv2.CALIB_RATIONAL_MODEL if model == "rational" else 0
    rms, K, D, rv, tv = cv2.calibrateCamera([o.astype(np.float32) for o in objp],
                                            [i.astype(np.float32) for i in imgp], size, None, None,
                                            flags=flags, criteria=CAL_CRIT)
    return float(rms), K, D.reshape(-1), list(rv), list(tv)


def project(model: str, objp: np.ndarray, rvec, tvec, K, D) -> np.ndarray:
    if model == "fisheye":
        p, _ = cv2.fisheye.projectPoints(objp.reshape(-1, 1, 3).astype(np.float64), np.asarray(rvec, np.float64),
                                         np.asarray(tvec, np.float64), K, np.asarray(D, np.float64).reshape(4, 1))
    else:
        p, _ = cv2.projectPoints(objp.astype(np.float64), np.asarray(rvec, np.float64),
                                 np.asarray(tvec, np.float64), K, np.asarray(D, np.float64))
    return p.reshape(-1, 2)


def _pose(model: str, objp, imgp, K, D):
    if model == "fisheye":
        ok, rv, tv = cv2.fisheye.solvePnP(objp.reshape(-1, 1, 3).astype(np.float64),
                                          imgp.reshape(-1, 1, 2).astype(np.float64), K,
                                          np.asarray(D, np.float64).reshape(4, 1))
    else:
        ok, rv, tv = cv2.solvePnP(objp.astype(np.float64), imgp.reshape(-1, 2).astype(np.float64), K,
                                  np.asarray(D, np.float64))
    if not ok:
        raise cv2.error("solvePnP failed")
    return rv, tv


def _cross_validated_rms(model: str, objp, imgp, size, folds: int = 5) -> Optional[float]:
    """Held-out reprojection RMS: calibrate on k-1 folds, solvePnP + reproject the held-out views.
    Penalises over-fitted models (more distortion terms) honestly."""
    n = len(imgp)
    if n < 6:
        return None
    folds = min(folds, n)
    idx = np.arange(n)
    sq, cnt = 0.0, 0
    for k in range(folds):
        test = idx[k::folds]
        train = np.setdiff1d(idx, test)
        try:
            _, K, D, _, _ = _calibrate_one(model, [objp[i] for i in train], [imgp[i] for i in train], size)
            for i in test:
                rv, tv = _pose(model, objp[i], imgp[i], K, D)
                err = project(model, objp[i], rv, tv, K, D) - imgp[i].reshape(-1, 2)
                sq += float(np.sum(err ** 2))
                cnt += err.shape[0]
        except cv2.error:
            return None
    return math.sqrt(sq / max(cnt, 1)) if cnt else None


def undistort_points(pts, model: str, K, D, P=None) -> np.ndarray:
    """Distorted pixel coords (N, 2) -> undistorted pixel coords in camera matrix P (default K)."""
    pts = np.asarray(pts, np.float64).reshape(-1, 1, 2)
    P = K if P is None else P
    if model == "fisheye":
        out = cv2.fisheye.undistortPoints(pts, np.asarray(K, np.float64), np.asarray(D, np.float64).reshape(4, 1),
                                          R=np.eye(3), P=np.asarray(P, np.float64), criteria=UNDIST_CRIT)
    else:
        out = cv2.undistortPoints(pts, np.asarray(K, np.float64), np.asarray(D, np.float64), R=np.eye(3),
                                  P=np.asarray(P, np.float64), criteria=UNDIST_CRIT)
    return out.reshape(-1, 2)


def distort_points(pts_undist, model: str, K, D, P=None) -> np.ndarray:
    """Inverse of undistort_points: undistorted pixels (in P) -> distorted pixels."""
    P = K if P is None else np.asarray(P, np.float64)
    pts = np.asarray(pts_undist, np.float64).reshape(-1, 2)
    xn = (pts[:, 0] - P[0, 2]) / P[0, 0]
    yn = (pts[:, 1] - P[1, 2]) / P[1, 1]
    obj = np.stack([xn, yn, np.ones_like(xn)], axis=1)
    return project(model, obj, np.zeros(3), np.zeros(3), np.asarray(K, np.float64), D)


def new_camera_matrix(model: str, K, D, size: Tuple[int, int], alpha: float) -> np.ndarray:
    """Camera matrix of the undistorted image. alpha 0 = only valid pixels (crop), 1 = keep every
    source pixel (black borders); in between trades field of view for centre resolution."""
    K = np.asarray(K, np.float64)
    if model == "fisheye":
        return cv2.fisheye.estimateNewCameraMatrixForUndistortRectify(
            K, np.asarray(D, np.float64).reshape(4, 1), size, np.eye(3), balance=float(alpha))
    P, _ = cv2.getOptimalNewCameraMatrix(K, np.asarray(D, np.float64), size, float(alpha), size)
    return P


def undistort_maps(model: str, K, D, P, size: Tuple[int, int]):
    K = np.asarray(K, np.float64)
    P = np.asarray(P, np.float64)
    if model == "fisheye":
        return cv2.fisheye.initUndistortRectifyMap(K, np.asarray(D, np.float64).reshape(4, 1), np.eye(3), P,
                                                   size, cv2.CV_16SC2)
    return cv2.initUndistortRectifyMap(K, np.asarray(D, np.float64), np.eye(3), P, size, cv2.CV_16SC2)


def coverage(imgp: Sequence[np.ndarray], size: Tuple[int, int], grid=COVERAGE_GRID) -> dict:
    """Which cells of a grid over the frame contain detected corners (counts per cell)."""
    gx, gy = grid
    w, h = size
    counts = np.zeros((gy, gx), int)
    for c in imgp:
        p = c.reshape(-1, 2)
        ix = np.clip((p[:, 0] / w * gx).astype(int), 0, gx - 1)
        iy = np.clip((p[:, 1] / h * gy).astype(int), 0, gy - 1)
        np.add.at(counts, (iy, ix), 1)
    zones = np.zeros((3, 3), int)
    for c in imgp:
        p = c.reshape(-1, 2)
        ix = np.clip((p[:, 0] / w * 3).astype(int), 0, 2)
        iy = np.clip((p[:, 1] / h * 3).astype(int), 0, 2)
        np.add.at(zones, (iy, ix), 1)
    return {"grid": counts.tolist(), "fraction": round(float(np.mean(counts > 0)), 3),
            "zones_3x3": zones.tolist(), "zones_covered": int(np.sum(zones > 0))}


def straightness(model: str, K, D, P, imgp: Sequence[np.ndarray], pattern=PATTERN) -> dict:
    """Max / RMS deviation (px) of undistorted board rows+columns from straight lines; the same for
    the raw (distorted) corners, which shows how much the lens bends lines."""
    def dev(pts_list):
        worst, sq, n = 0.0, 0.0, 0
        for c in pts_list:
            g = c.reshape(pattern[1], pattern[0], 2)
            for line in list(g) + list(g.transpose(1, 0, 2)):
                m = line.mean(axis=0)
                _, _, vt = np.linalg.svd(line - m)
                d = (line - m) @ vt[1]
                worst = max(worst, float(np.max(np.abs(d))))
                sq += float(np.sum(d ** 2))
                n += d.size
        return round(worst, 3), round(math.sqrt(sq / max(n, 1)), 3)
    und = [undistort_points(c, model, K, D, P) for c in imgp]
    (mu, ru), (md, rd) = dev(und), dev([c.reshape(-1, 2) for c in imgp])
    return {"undistorted_max_px": mu, "undistorted_rms_px": ru, "raw_max_px": md, "raw_rms_px": rd}


def calibrate(views: List[Tuple[str, np.ndarray]], size: Tuple[int, int], square_mm: float = SQUARE_MM,
              pattern=PATTERN, models: Sequence[str] = MODELS, alpha: float = 0.5,
              force_model: Optional[str] = None) -> dict:
    """views: [(name, corners (N,1,2))]. Fits every model, picks the one with the lowest
    cross-validated reprojection RMS (a simpler model wins within 1 %), drops outlier views
    (per-view RMS > 3x median and > 1 px) once, and returns a JSON-able result + arrays."""
    objp_one = object_points(pattern, square_mm)
    names = [v[0] for v in views]
    imgp = [v[1].reshape(-1, 1, 2).astype(np.float32) for v in views]
    if len(imgp) < 3:
        return {"status": "fail", "error": f"only {len(imgp)} usable checkerboard view(s); need >= 3 (10-20 recommended)"}
    use = list(range(len(imgp)))
    result: Dict = {}
    for attempt in range(2):
        objp = [objp_one] * len(use)
        ip = [imgp[i] for i in use]
        fits = {}
        for m in (models if force_model is None else (force_model,)):
            try:
                rms, K, D, rv, tv = _calibrate_one(m, objp, ip, size)
            except cv2.error as e:
                fits[m] = {"error": str(e).strip().splitlines()[-1][:200]}
                continue
            if not (np.all(np.isfinite(K)) and np.all(np.isfinite(D))):
                fits[m] = {"error": "non-finite result"}
                continue
            per = []
            for o, i, r, t in zip(objp, ip, rv, tv):
                e = project(m, o, r, t, K, D) - i.reshape(-1, 2)
                per.append(math.sqrt(float(np.mean(np.sum(e ** 2, axis=1)))))
            fits[m] = {"rms": rms, "K": K, "D": D, "rvecs": rv, "tvecs": tv, "per_view": per,
                       "cv_rms": _cross_validated_rms(m, objp, ip, size) if force_model is None else None}
        ok = {m: f for m, f in fits.items() if "error" not in f}
        if not ok:
            return {"status": "fail", "error": "calibration failed for every model: "
                    + "; ".join(f"{m}: {f['error']}" for m, f in fits.items())}

        def score(m):
            f = ok[m]
            return f["cv_rms"] if f["cv_rms"] is not None else f["rms"] * (1 + 0.02 * N_PARAMS[m])
        best = min(ok, key=score)
        for m in sorted(ok, key=lambda k: N_PARAMS[k]):  # a simpler model within 1 % wins
            if N_PARAMS[m] < N_PARAMS[best] and score(m) <= score(best) * 1.01:
                best = m
                break
        per = np.array(ok[best]["per_view"])
        bad = [use[k] for k, e in enumerate(per) if e > max(1.0, 3 * float(np.median(per)))]
        result = {"fits": fits, "best": best, "use": list(use)}
        if attempt == 0 and bad and len(use) - len(bad) >= 3:
            use = [i for i in use if i not in bad]
            continue
        break

    fits, best, use = result["fits"], result["best"], result["use"]
    f = fits[best]
    K, D = f["K"], f["D"]
    P = new_camera_matrix(best, K, D, size, alpha)
    cov = coverage([imgp[i] for i in use], size)
    st = straightness(best, K, D, P, [imgp[i] for i in use], pattern)
    rms = f["rms"]
    status = "pass"
    warnings = []
    if rms > RMS_WARN:
        status = "warn"
        warnings.append(f"reprojection RMS {rms:.2f} px > {RMS_WARN} px: blurred or badly detected shots?")
    elif rms > RMS_PASS:
        status = "warn"
        warnings.append(f"reprojection RMS {rms:.2f} px is above the {RMS_PASS} px target")
    if cov["fraction"] < COVERAGE_WARN:
        status = "warn"
        warnings.append(f"the board covered only {cov['fraction']:.0%} of the frame; take more shots near "
                        "the edges and corners")
    elif cov["fraction"] < COVERAGE_PASS:
        warnings.append(f"coverage {cov['fraction']:.0%} (target >= {COVERAGE_PASS:.0%}): edges may be extrapolated")
        status = "warn" if status == "pass" else status
    if len(use) < 8:
        warnings.append(f"only {len(use)} views used (10-20 recommended)")
        status = "warn" if status == "pass" else status
    dropped = [names[i] for i in range(len(names)) if i not in use]
    fx = float(K[0, 0])
    hfov = math.degrees(2 * math.atan(size[0] / (2 * fx)))
    return {
        "status": status, "model": best, "image_size": list(size),
        "camera_matrix": np.asarray(K).tolist(), "dist_coeffs": np.asarray(D).reshape(-1).tolist(),
        "new_camera_matrix": np.asarray(P).tolist(), "alpha": alpha,
        "rms_px": round(rms, 4), "cv_rms_px": None if f["cv_rms"] is None else round(f["cv_rms"], 4),
        "models_compared": {m: ({"error": v["error"]} if "error" in v else
                                {"rms_px": round(v["rms"], 4),
                                 "cv_rms_px": None if v["cv_rms"] is None else round(v["cv_rms"], 4),
                                 "dist_coeffs": np.asarray(v["D"]).reshape(-1).round(6).tolist()})
                            for m, v in fits.items()},
        "square_mm": square_mm, "pattern": list(pattern),
        "n_views": len(names), "n_used": len(use), "dropped_views": dropped,
        "per_view": [{"shot": names[i], "rms_px": round(f["per_view"][k], 4)} for k, i in enumerate(use)],
        "coverage": cov, "straightness": st,
        "focal_px": [round(float(K[0, 0]), 3), round(float(K[1, 1]), 3)],
        "pinhole_hfov_deg": round(hfov, 2),
        "warnings": warnings,
        "_views_used": [names[i] for i in use],
        "_rvecs": [np.asarray(r).reshape(-1).tolist() for r in f["rvecs"]],
        "_tvecs": [np.asarray(t).reshape(-1).tolist() for t in f["tvecs"]],
    }
