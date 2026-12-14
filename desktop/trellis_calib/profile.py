"""Calibration profile: load, apply to images, convert pixels to mm, and check validity against
the camera's events.csv (a later camera move / refocus invalidates the geometry)."""
from __future__ import annotations

import csv
import json
import threading
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

from .common import linear_to_u8, u8_to_linear
from .session import CALIB_DIR, PROFILE_JSON, PROFILE_NPZ, list_sessions, parse_utc, utc_iso

FORMAT = "trellis_calibration_profile"
STEP_NAMES = ("distortion", "scale", "colour", "flat_field", "reference")
APPLY_ORDER = ("flat_field", "colour", "undistort")
_ALIASES = {"flat": "flat_field", "flatfield": "flat_field", "flat_field": "flat_field", "flat-field": "flat_field",
            "colour": "colour", "color": "colour", "ccm": "colour", "colour_correct": "colour",
            "undistort": "undistort", "distortion": "undistort", "lens": "undistort"}
MAX_AGE_DAYS = 90
# Lens-position tolerance (dioptres) for refocus events and per-frame checks. Focus breathing
# changes the image scale by about f[m] x delta-dioptres: 0.05 dpt is ~0.02 % on the Camera
# Module 3 (f 4.74 mm), so this only catches real refocusing, not autofocus repeatability noise
# being measured differently. The camera settings in manual focus report the set value exactly.
LENS_TOL_DPT = 0.05
# events.csv rows that mean the camera geometry changed (some are written by future firmware;
# unknown names are harmless)
MOVE_EVENTS = {"camera_moved", "camera_move", "camera_remounted", "remount", "mount_changed", "refocus",
               "lens_changed", "camera_bumped", "calibration_invalidate", "setup_reframe"}
GEOMETRY_KEYS = ("camera.focus.lens_position", "camera.focus.mode", "camera.resolution", "camera.hflip",
                 "camera.vflip", "camera.rotation", "camera.scaler_crop", "camera.zoom")
COLOUR_KEYS = ("camera.white_balance", "camera.exposure", "camera.colour", "camera.saturation",
               "camera.contrast", "camera.brightness", "camera.tuning")


def norm_steps(steps) -> Tuple[str, ...]:
    if steps is None or steps == "all":
        return APPLY_ORDER
    if isinstance(steps, str):
        steps = [s for s in steps.replace(",", " ").split() if s]
    out = []
    for s in steps:
        k = _ALIASES.get(str(s).lower())
        if k is None:
            raise ValueError(f"unknown calibration step {s!r} (use flat_field, colour, undistort)")
        out.append(k)
    return tuple(k for k in APPLY_ORDER if k in out)


class Profile:
    """A loaded calibration profile (JSON + NPZ arrays)."""

    def __init__(self, data: dict, arrays: Dict[str, np.ndarray], path: Optional[Path] = None):
        self.data = data
        self.arrays = arrays
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._cache: Dict[tuple, object] = {}

    # -- metadata -------------------------------------------------------------------------
    @property
    def resolution(self) -> Tuple[int, int]:
        w, h = self.data["resolution"]
        return int(w), int(h)

    @property
    def camera_id(self) -> Optional[str]:
        return self.data.get("camera_id")

    def step(self, name: str) -> dict:
        return self.data.get(name) or {}

    def has(self, name: str) -> bool:
        name = {"undistort": "distortion"}.get(name, name)
        st = self.step(name)
        return bool(st) and st.get("status") in ("pass", "warn")

    # -- geometry -------------------------------------------------------------------------
    def _scale_xy(self, size) -> Tuple[float, float]:
        w0, h0 = self.resolution
        w, h = size
        if abs(w / h - w0 / h0) > 0.01 * (w0 / h0):
            raise ValueError(f"image {w}x{h} has a different aspect ratio than the calibration ({w0}x{h0})")
        return w / w0, h / h0

    def matrices(self, size=None):
        """(model, K, D, P) for an image of ``size`` (w, h) (default: the calibration resolution)."""
        d = self.step("distortion")
        if not self.has("distortion"):
            return None
        K = np.array(d["camera_matrix"], np.float64)
        P = np.array(d["new_camera_matrix"], np.float64)
        D = np.array(d["dist_coeffs"], np.float64)
        if size is not None and tuple(size) != self.resolution:
            sx, sy = self._scale_xy(size)
            S = np.array([[sx, 0, 0.5 * sx - 0.5], [0, sy, 0.5 * sy - 0.5], [0, 0, 1]])
            K, P = S @ K, S @ P
        return d["model"], K, D, P

    def undistort_points(self, pts, size=None) -> np.ndarray:
        """Pixel coords in an original (distorted) image -> coords in the undistorted image."""
        from .distortion import undistort_points
        m = self.matrices(size)
        if m is None:
            return np.asarray(pts, np.float64).reshape(-1, 2)
        model, K, D, P = m
        return undistort_points(pts, model, K, D, P)

    def _maps(self, size):
        key = ("maps", tuple(size))
        with self._lock:
            if key not in self._cache:
                from .distortion import undistort_maps
                model, K, D, P = self.matrices(size)
                self._cache[key] = undistort_maps(model, K, D, P, tuple(size))
            return self._cache[key]

    def _gain(self, size):
        key = ("gain", tuple(size))
        with self._lock:
            if key not in self._cache:
                from .flatfield import gain_full
                g = self.arrays.get("flat_gain")
                self._cache[key] = None if g is None else gain_full(g.astype(np.float32), size)
            return self._cache[key]

    # -- scale ----------------------------------------------------------------------------
    def px_per_mm(self, height_mm: Optional[float] = None, size=None) -> Optional[float]:
        """px/mm in the UNDISTORTED image (or the original one if the profile has no distortion
        step) at the canopy height, or at ``height_mm`` above the soil when a 2-height model exists.
        ``size`` rescales to another image width (e.g. a downscaled render)."""
        sc = self.step("scale")
        if not self.has("scale"):
            return None
        v = sc.get("px_per_mm")
        if height_mm is not None:
            from .scale import px_per_mm_at
            v = px_per_mm_at(sc.get("height_model"), height_mm, v)
        if v is None:
            return None
        if size is not None:
            v *= self._scale_xy(size)[0]
        return float(v)

    def mm_per_px(self, height_mm: Optional[float] = None, size=None) -> Optional[float]:
        v = self.px_per_mm(height_mm, size)
        return 1.0 / v if v else None

    def mm2_per_px2(self, height_mm: Optional[float] = None, size=None) -> Optional[float]:
        v = self.mm_per_px(height_mm, size)
        return v * v if v else None

    def summary(self) -> dict:
        d = self.data
        return {"path": str(self.path) if self.path else None, "camera_id": d.get("camera_id"),
                "session_id": (d.get("session") or {}).get("id"), "created_utc": d.get("created_utc"),
                "valid_from_utc": d.get("valid_from_utc"), "resolution": d.get("resolution"),
                "steps": d.get("steps"), "px_per_mm": self.px_per_mm(),
                "distortion_model": self.step("distortion").get("model"),
                "rms_px": self.step("distortion").get("rms_px"),
                "delta_e_after": (self.step("colour").get("delta_e_after") or {}).get("mean"),
                "delta_e_before": (self.step("colour").get("delta_e_before") or {}).get("mean"),
                "warnings": d.get("warnings", [])}


# ---------------------------------------------------------------------------------------------


def apply(img: np.ndarray, profile: Profile, steps=APPLY_ORDER) -> np.ndarray:
    """Return a corrected copy of a BGR uint8 image (any resolution with the calibration's aspect
    ratio). Steps run in the fixed order flat_field -> colour -> undistort (photometric steps are
    defined in the original sensor geometry). Steps the profile lacks are skipped silently;
    check ``profile.has(step)`` if that matters."""
    import cv2

    steps = norm_steps(steps)
    h, w = img.shape[:2]
    out = img
    photometric = [s for s in ("flat_field", "colour") if s in steps and profile.has(s)]
    if photometric:
        lin = u8_to_linear(out if out.ndim == 3 else cv2.cvtColor(out, cv2.COLOR_GRAY2BGR))
        if "flat_field" in photometric:
            dark = profile.step("flat_field").get("dark_level_linear")
            if dark:
                lin = np.clip(lin - np.asarray(dark, np.float32), 0, None)
            g = profile._gain((w, h))
            if g is not None:
                lin = lin * g
        if "colour" in photometric:
            from .colour import correct_linear
            c = profile.step("colour")
            M = np.asarray(c["matrix"], np.float64)
            rgb = correct_linear(lin[..., ::-1], M, c["model"])
            lin = rgb[..., ::-1]
        out = linear_to_u8(np.ascontiguousarray(lin, dtype=np.float32))
    if "undistort" in steps and profile.has("distortion"):
        m1, m2 = profile._maps((w, h))
        out = cv2.remap(out, m1, m2, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    return out if out is not img else img.copy()


# ---------------------------------------------------------------------------------------------
# loading


def _load_file(json_path: Path) -> Profile:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"{json_path} is not a Trellis calibration profile")
    arrays = {}
    npz = json_path.with_name(data.get("npz") or json_path.with_suffix(".npz").name)
    if npz.is_file():
        with np.load(npz, allow_pickle=False) as z:
            arrays = {k: z[k] for k in z.files}
    return Profile(data, arrays, json_path)


def find_profiles(root) -> List[Path]:
    """Profile JSON files for a dataset / _calibration folder / session folder, newest first."""
    root = Path(root)
    if root.is_file():
        return [root]
    if (root / PROFILE_JSON).is_file():
        return [root / PROFILE_JSON]
    return [s / PROFILE_JSON for s in list_sessions(root) if (s / PROFILE_JSON).is_file()]


def load_profile(path) -> Profile:
    """Load a profile from a .json file, a session folder, or the newest one of a dataset."""
    found = find_profiles(path)
    if not found:
        raise FileNotFoundError(f"no {PROFILE_JSON} found for {path} (run python -m trellis_calib on the "
                                f"{CALIB_DIR}/<session> folder first)")
    return _load_file(found[0])


# ---------------------------------------------------------------------------------------------
# validity


def read_events(path) -> List[dict]:
    out = []
    if not path or not Path(path).is_file():
        return out
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                t = parse_utc(row.get("timestamp_utc"))
                if t is None or not row.get("event"):
                    continue
                raw = row.get("details") or ""
                try:
                    det = json.loads(raw) if raw.strip() else {}
                except ValueError:
                    det = {"raw": raw}
                out.append({"t": t, "utc": row.get("timestamp_utc"), "event": row["event"].strip(),
                            "details": det if isinstance(det, dict) else {"value": det}})
    except (OSError, csv.Error, UnicodeDecodeError):
        return out
    out.sort(key=lambda e: e["t"])
    return out


def classify_event(ev: dict, lens_position: Optional[float] = None) -> Optional[Tuple[str, str]]:
    """-> ("geometry" | "colour" | "check", reason) or None if the event does not matter."""
    name, det = ev["event"], ev.get("details") or {}
    if name in MOVE_EVENTS:
        return "geometry", f"{name}: camera moved / re-framed"
    if name in ("calibrate", "auto_adjust_daily"):
        # Calibrate & lock, and auto-adjust's daily run at lights-on (same details: parts, locked)
        what = "Calibrate & lock" if name == "calibrate" else "daily auto-adjust"
        locked = det.get("locked") or {}
        parts = det.get("parts") or list(locked)
        kinds = []
        if "focus" in parts:
            new = (locked.get("focus") or {}).get("lens_position")
            if lens_position is None or new is None or abs(float(new) - float(lens_position)) > LENS_TOL_DPT:
                return "geometry", f"refocused ({what}: lens position {lens_position} -> {new})"
        if "exposure" in parts or "white_balance" in parts:
            kinds.append("colour")
        if kinds:
            return "colour", f"exposure / white balance re-locked ({what})"
        return None
    if name in ("config_change", "config_import"):
        changes = det.get("changes") or {}
        if not isinstance(changes, dict):
            return None
        geo = [k for k in changes if k.startswith(GEOMETRY_KEYS)]
        if geo:
            if geo == ["camera.focus.lens_position"] and lens_position is not None:
                try:
                    if abs(float(changes[geo[0]][1]) - float(lens_position)) <= LENS_TOL_DPT:
                        return None
                except (TypeError, ValueError, IndexError):
                    pass
            return "geometry", "settings changed: " + ", ".join(geo)
        col = [k for k in changes if k.startswith(COLOUR_KEYS)]
        if col:
            return "colour", "settings changed: " + ", ".join(col)
        return None
    if name == "auto_adjust":
        part = det.get("part")
        if part == "focus":
            return "geometry", "auto-adjust changed focus"
        if part in ("white_balance", "exposure"):
            return "colour", f"auto-adjust changed {part.replace('_', ' ')}"
        return None
    if name == "focus_drift":
        return "check", "focus drift warning: check the camera has not moved"
    return None


def check_validity(profile: Profile, events: Iterable[dict] = (), now: Optional[float] = None) -> dict:
    """Validity window of a profile from the dataset's events.csv rows (read_events).
    status: "valid", "warn" (colour settings changed / old / focus-drift warnings) or "invalid"
    (camera moved or refocused after the calibration)."""
    import time
    now = time.time() if now is None else now
    d = profile.data
    start = parse_utc(d.get("valid_from_utc")) or parse_utc((d.get("session") or {}).get("started_utc"))
    lens = d.get("lens_position")
    reasons, invalid_steps, before = [], set(), None
    for ev in events:
        c = classify_event(ev, lens)
        if c is None:
            continue
        kind, why = c
        if start is not None and ev["t"] < start - 1:
            if kind == "geometry":
                before = ev["t"]  # the last geometry change before the session opens the window
            continue
        steps = {"geometry": ["distortion", "scale"], "colour": ["colour"], "check": []}[kind]
        invalid_steps.update(steps)
        reasons.append({"utc": ev.get("utc") or utc_iso(ev["t"]), "event": ev["event"], "kind": kind,
                        "reason": why, "steps": steps})
    geo = [r for r in reasons if r["kind"] == "geometry"]
    status = "invalid" if geo else ("warn" if reasons else "valid")
    age = (now - start) / 86400 if start else None
    warnings = []
    if geo:
        warnings.append(f"camera moved or refocused at {geo[0]['utc']} ({geo[0]['reason']}): the calibration "
                        "is not valid for later frames; run the calibration wizard again")
    for r in reasons:
        if r["kind"] != "geometry":
            warnings.append(f"{r['utc']}: {r['reason']}")
    if age is not None and age > MAX_AGE_DAYS:
        warnings.append(f"profile is {age:.0f} days old (> {MAX_AGE_DAYS}): recalibrate")
        status = "warn" if status == "valid" else status
    return {"status": status, "valid_from_utc": utc_iso(before) if before else None,
            "calibrated_utc": utc_iso(start), "valid_until_utc": geo[0]["utc"] if geo else None,
            "invalid_steps": sorted(invalid_steps), "reasons": reasons, "warnings": warnings,
            "age_days": None if age is None else round(age, 1)}


def frame_covered(validity: dict, t: float) -> bool:
    """True if a frame taken at unix time ``t`` lies inside the profile's validity window."""
    lo = parse_utc(validity.get("valid_from_utc"))
    hi = parse_utc(validity.get("valid_until_utc"))
    return (lo is None or t >= lo) and (hi is None or t < hi)


def sidecar_lens_position(side: dict) -> Optional[float]:
    """Lens position (dioptres) a frame was taken with: the camera's reported LensPosition, else
    the configured manual position from the sidecar settings. None if unknown (fixed-focus
    lens, HQ camera, old sidecars)."""
    if not isinstance(side, dict):
        return None
    md = side.get("metadata") if isinstance(side.get("metadata"), dict) else {}
    v = md.get("LensPosition")
    if v is None:
        foc = ((side.get("settings") or {}).get("focus") or {}) if isinstance(side.get("settings"), dict) else {}
        if foc.get("mode") == "manual":
            v = foc.get("lens_position")
    if isinstance(v, (list, tuple)):
        v = v[0] if v else None
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def lens_check(profile: Profile, frames, tol: float = LENS_TOL_DPT) -> dict:
    """Compare each frame's lens position with the profile's. ``frames``: iterable of
    (name, lens_position or sidecar dict). Frames outside the tolerance are FLAGGED, not dropped:
    their px/mm and undistortion come from a different focus than the calibration.
    -> {"profile_lens_position", "tolerance_dpt", "checked", "unknown", "n_flagged",
        "flagged": [{"frame", "lens_position", "delta_dpt"}], "max_delta_dpt"}"""
    ref = profile.data.get("lens_position") if isinstance(profile, Profile) else profile
    out = {"profile_lens_position": ref, "tolerance_dpt": tol, "checked": 0, "unknown": 0, "n_flagged": 0,
           "flagged": [], "max_delta_dpt": None}
    for name, v in frames:
        lp = sidecar_lens_position(v) if isinstance(v, dict) else v
        if ref is None or lp is None:
            out["unknown"] += 1
            continue
        out["checked"] += 1
        d = abs(float(lp) - float(ref))
        out["max_delta_dpt"] = round(d, 4) if out["max_delta_dpt"] is None else max(out["max_delta_dpt"], round(d, 4))
        if d > tol:
            out["n_flagged"] += 1
            out["flagged"].append({"frame": str(name), "lens_position": round(float(lp), 4), "delta_dpt": round(d, 4)})
    return out


def lens_check_dataset(profile: Profile, dataset_dir) -> dict:
    """lens_check over the frames of a dataset folder (sidecars of <day>/*.jpg, the same frames
    trellis_render discovers: no _calibration, _analysis or hidden folders, no calibration shots)."""
    root = Path(dataset_dir)
    items = []
    for js in sorted(root.glob("*/*.json")):
        top = js.parent.name
        if top.startswith((".", "_")) or not js.with_suffix(".jpg").is_file():
            continue
        try:
            side = json.loads(js.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            side = {}
        if isinstance(side, dict) and side.get("trigger") == "calibration":
            continue
        items.append((f"{top}/{js.stem}.jpg", side))
    return lens_check(profile, items)


__all__ = ["Profile", "apply", "load_profile", "find_profiles", "check_validity", "read_events",
           "classify_event", "frame_covered", "STEP_NAMES", "norm_steps", "lens_check", "lens_check_dataset",
           "sidecar_lens_position", "LENS_TOL_DPT"]
