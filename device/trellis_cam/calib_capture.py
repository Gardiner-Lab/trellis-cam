"""Measurement-calibration capture: the /calibrate phone wizard and its JSON API.

The Pi only *takes* tagged calibration shots; everything is computed on the desktop
(``python -m trellis_calib``). Layout on the active storage medium (USB stick or SD card)::

    <root>/_calibration/<session_id>/session.json
    <root>/_calibration/<session_id>/<step>_<NN>_<camera>_<UTC>.jpg   (+ .json sidecar, + .dng)
    <root>/_calibration/<session_id>/.thumbs/<same name>.jpg

Sidecars carry ``"trigger": "calibration"``, ``calib_step``, ``calib_session``, ``calib_index`` and
``calib_params``. Nothing is appended to captures.csv, and ``_calibration`` is not a day folder,
so these shots never show up in the gallery, the day ZIPs, the timelapse or the analysis.
Only the session start / finish go to events.csv.

Sanity checks run on the small preview of each shot with numpy only (no OpenCV on the Pi):
clipping, brightness, and for checkerboard shots a cheap saddle-point (X-corner) detector that
guesses which of the 3x3 frame zones the board covered (the user confirms in the UI).

Python 3.9 compatible.
"""
from __future__ import annotations

import copy
import io
import json
import logging
import math
import os
import re
import shutil
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, Response, abort, jsonify, render_template, request, send_from_directory

from . import __version__

log = logging.getLogger(__name__)

CALIB_DIR = "_calibration"
THUMBS = ".thumbs"
SESSION_JSON = "session.json"
SESSION_RE = re.compile(r"^\d{8}T\d{6}Z(?:-[0-9]{1,3})?$")
FILE_RE = re.compile(r"^(scale|distortion|colour|flat|dark|reference)_\d{2,3}_[A-Za-z0-9._-]{1,80}\.(jpg|json|dng)$")
STEPS = ("scale", "distortion", "colour", "flat", "dark", "reference")
MAX_SHOTS_PER_STEP = 60
EXTRA_FREE_MB = 60  # on top of storage.min_free_mb: one JPEG + one DNG
THUMB_W = 480
STATS_W = 320
ZIP_CHUNK = 256 * 1024
DEFAULT_SQUARE_MM = 25.0
DEFAULT_BAR_MM = 120.0
# Bigger printed targets for a camera far above the tray (docs/calibration/TARGETS.md).
BAR_MM_MAX, SQUARE_MM_MAX = 600.0, 150.0
# Checkerboard preview check: corners are first looked for on the STATS_W preview; a board far
# away (few px per square) is looked for again on a larger copy.
SADDLE_RETRY_W = 1280
# Scale-bar preview check: the marker is a small part of the frame when the camera is high.
SCALE_MIN_DARK_PCT, SCALE_MIN_LIGHT_PCT = 0.02, 0.05
# Saddle detector: a corner counts if its response is above this fraction of the strongest one
# AND above an absolute floor (0-255 image units, after a 3x3 box blur).
SADDLE_REL, SADDLE_ABS = 0.25, 60.0


# ---------------------------------------------------------------------------------------------
# helpers


def _utc_stamp(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name("." + path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read_json(path: Path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _json_error(message: str, status: int):
    resp = jsonify({"ok": False, "error": message})
    resp.status_code = status
    return resp


def _num(v, lo, hi, name):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if not (lo <= f <= hi) or math.isnan(f):
        raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
    return round(f, 3)


def clean_params(p) -> dict:
    """Whitelist + validate the per-shot parameters sent by the wizard."""
    if p is None:
        return {}
    if not isinstance(p, dict):
        raise ValueError("params must be an object")
    out = {}
    for k, v in p.items():
        if v is None or v == "":
            continue
        if k == "height_mm":
            out[k] = _num(v, -100, 5000, "height_mm")
        elif k == "bar_measured_mm":  # up to the 420 mm A2 bar printed a little large
            out[k] = _num(v, 50, BAR_MM_MAX, "bar_measured_mm")
        elif k == "square_measured_mm":  # up to the 50 mm A2 board, or bigger home-made boards
            out[k] = _num(v, 3, SQUARE_MM_MAX, "square_measured_mm")
        elif k == "label":
            if v not in ("canopy", "soil", "other"):
                raise ValueError("label must be canopy, soil or other")
            out[k] = v
        elif k == "zones":
            if not isinstance(v, list) or not all(isinstance(z, int) and 0 <= z <= 8 for z in v):
                raise ValueError("zones must be a list of zone numbers 0-8")
            out[k] = sorted(set(v))
        elif k == "roi":
            if not isinstance(v, list) or len(v) != 4:
                raise ValueError("roi must be [x0, y0, x1, y1] fractions")
            r = [_num(x, 0, 1, "roi") for x in v]
            if r[2] - r[0] < 0.005 or r[3] - r[1] < 0.005:
                raise ValueError("roi is empty")
            out[k] = r
        elif k in ("note", "position", "chart"):
            if not isinstance(v, str) or len(v) > 200:
                raise ValueError(f"{k} must be text (max 200 characters)")
            out[k] = v.strip()
        else:
            raise ValueError(f"unknown parameter {k!r}")
    return out


# ---------------------------------------------------------------------------------------------
# numpy-only sanity checks on the small preview image


def _gray_small(img, width=STATS_W):
    import numpy as np

    im = img.convert("RGB") if img.mode != "RGB" else img
    if im.width > width:
        im = im.resize((width, max(1, round(im.height * width / im.width))))
    a = np.asarray(im, dtype=np.float32)
    return a, a @ np.array([0.299, 0.587, 0.114], np.float32)


def _box3(g):
    import numpy as np

    p = np.pad(g, 1, mode="edge")
    return sum(p[dy:dy + g.shape[0], dx:dx + g.shape[1]] for dy in range(3) for dx in range(3)) / 9.0


def saddle_points(gray):
    """X-corner candidates (checkerboard inner corners): strongly negative Hessian determinant,
    local maxima of the response. Returns (list of (x, y) in [0,1] fractions, max response)."""
    import numpy as np

    g = _box3(_box3(gray))
    s = 2  # derivative step (px)
    gxx = g[s:-s, 2 * s:] - 2 * g[s:-s, s:-s] + g[s:-s, :-2 * s]
    gyy = g[2 * s:, s:-s] - 2 * g[s:-s, s:-s] + g[:-2 * s, s:-s]
    gxy = (g[2 * s:, 2 * s:] - g[2 * s:, :-2 * s] - g[:-2 * s, 2 * s:] + g[:-2 * s, :-2 * s]) / 4.0
    r = gxy ** 2 - gxx * gyy  # = -det(H) > 0 at saddles
    r = np.sqrt(np.clip(r, 0, None))
    mx = float(r.max()) if r.size else 0.0
    if mx < SADDLE_ABS:
        return [], mx
    thr = max(SADDLE_ABS, SADDLE_REL * mx)
    p = np.pad(r, 2, mode="constant")
    local = np.max([p[dy:dy + r.shape[0], dx:dx + r.shape[1]] for dy in range(5) for dx in range(5)], axis=0)
    ys, xs = np.nonzero((r >= thr) & (r >= local))
    h, w = gray.shape
    return [((x + s) / w, (y + s) / h) for x, y in zip(xs.tolist(), ys.tolist())], mx


def sanity_check(step: str, img, params: dict) -> dict:
    """Quick on-device checks of a calibration shot (small preview image). Never raises."""
    import numpy as np

    out = {"checks": []}

    def add(level, msg):
        out["checks"].append({"level": level, "msg": msg})

    try:
        rgb, gray = _gray_small(img)
        clip_hi = float(np.mean((rgb >= 250).any(axis=2)) * 100)
        clip_lo = float(np.mean((rgb <= 5).all(axis=2)) * 100)
        mean = float(gray.mean())
        out.update(brightness=round(mean, 1), clipped_high_pct=round(clip_hi, 2), clipped_low_pct=round(clip_lo, 2))
        if step != "dark":
            if clip_hi > 1.0:
                add("warn", f"{clip_hi:.1f}% of the frame is clipped white: lower the exposure or tilt the target "
                            "away from the lamp reflection")
            if mean < 25:
                add("warn", "very dark frame: are the grow lights on?")
        if step == "distortion":
            pts, mx = saddle_points(gray)
            if len(pts) < 20 and img.width > STATS_W:
                _rgb2, gray2 = _gray_small(img, SADDLE_RETRY_W)
                if gray2.shape != gray.shape:
                    pts, mx = saddle_points(gray2)
            zones = sorted({min(2, int(y * 3)) * 3 + min(2, int(x * 3)) for x, y in pts})
            ok = len(pts) >= 20
            out.update(corners=len(pts), zones_guess=zones if ok else [],
                       bbox=[round(min(p[0] for p in pts), 3), round(min(p[1] for p in pts), 3),
                             round(max(p[0] for p in pts), 3), round(max(p[1] for p in pts), 3)] if ok else None)
            if ok:
                add("ok", f"checkerboard-like corners found ({len(pts)}); zones guessed - please confirm")
            else:
                add("warn", "no checkerboard found in the preview: is the whole board in the frame and sharp?")
            if ok and (out["bbox"][0] < 0.01 or out["bbox"][1] < 0.01 or out["bbox"][2] > 0.99
                       or out["bbox"][3] > 0.99):
                add("warn", "the board touches the frame edge: all 9 x 6 inner corners must be visible")
        elif step == "scale":
            dark = float(np.mean(gray < 70) * 100)
            light = float(np.mean(gray > 170) * 100)
            if dark < SCALE_MIN_DARK_PCT or light < SCALE_MIN_LIGHT_PCT:
                add("warn", "little black-and-white contrast: is the scale bar in the frame?")
            else:
                add("ok", "contrast looks fine for the scale bar")
        elif step == "colour":
            sat = (rgb.max(axis=2) - rgb.min(axis=2))
            if float(np.mean(sat > 80) * 100) < 0.2:
                add("warn", "few saturated colours in the frame: is the colour chart visible?")
            else:
                add("ok", "colourful patches found")
        elif step == "flat":
            h, w = gray.shape
            by, bx = max(1, h // 6), max(1, w // 8)
            blocks = np.array([[gray[y:y + by, x:x + bx].mean() for x in range(0, bx * 8, bx)]
                               for y in range(0, by * 6, by)])
            lo, hi = float(blocks.min()), float(blocks.max())
            ratio = hi / max(lo, 1)
            out.update(uniformity_ratio=round(ratio, 2))
            if lo < 0.2 * hi:
                add("warn", "parts of the frame are much darker: does the sheet cover the whole tray?")
            else:
                add("ok", f"brightest / darkest zone = {ratio:.1f}x (vignetting + light falloff)")
        elif step == "dark":
            if mean > 15:
                add("warn", f"not dark (mean {mean:.0f}/255): cover the lens completely")
            else:
                add("ok", f"dark frame mean {mean:.1f}/255")
        elif step == "reference":
            roi = params.get("roi")
            if roi:
                h, w = gray.shape
                x0, y0 = int(roi[0] * w), int(roi[1] * h)
                x1, y1 = max(x0 + 1, int(roi[2] * w)), max(y0 + 1, int(roi[3] * h))
                patch = rgb[y0:y1, x0:x1].reshape(-1, 3)
                m = patch.mean(axis=0)
                out.update(reference_rgb=[round(float(v), 1) for v in m])
                if (patch >= 250).any(axis=1).mean() > 0.01:
                    add("warn", "the reference patch is clipped: lower the exposure")
                else:
                    add("ok", "reference patch RGB %.0f / %.0f / %.0f" % tuple(m))
        if not out["checks"]:
            add("ok", "looks fine")
    except Exception as e:  # pragma: no cover - checks must never lose a shot
        log.exception("calibration sanity check failed")
        add("warn", f"check failed: {e}")
    return out


# ---------------------------------------------------------------------------------------------
# storage


class _Sink(io.RawIOBase):
    """Unseekable in-memory sink for zipfile, drained after every write (streams big DNGs)."""

    def __init__(self) -> None:
        super().__init__()
        self._buf = bytearray()

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:  # type: ignore[override]
        mv = memoryview(b)
        self._buf += mv
        return mv.nbytes

    def take(self) -> bytes:
        data = bytes(self._buf)
        self._buf.clear()
        return data


class CalibrationStore:
    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()

    def media(self) -> list:
        """[(medium, root)] photos are served from (USB stick first, then the SD card)."""
        fn = getattr(self.service, "storage_roots", None)
        if callable(fn):
            try:
                return [(str(m), Path(p)) for m, p in fn()]
            except Exception:
                log.exception("storage_roots failed")
        return [("sd", Path(self.service.data_dir))]

    def roots(self) -> list:
        return [r for _m, r in self.media()]

    def active_root(self) -> Path:
        a = getattr(self.service, "active_dir", None)
        return Path(a) if a is not None else Path(self.service.data_dir)

    def medium(self, root=None) -> str:
        root = self.active_root() if root is None else Path(root)
        for m, p in self.media():
            if p == root:
                return m
        return "sd"

    def session_dir(self, sid: str) -> Path:
        """Existing session folder (any medium, USB first); 404 if absent or malformed."""
        if not SESSION_RE.match(sid or ""):
            abort(404)
        for r in self.roots():
            d = r / CALIB_DIR / sid
            if d.is_dir() and d.resolve().parent == (r / CALIB_DIR).resolve():
                return d
        abort(404)

    def sessions(self) -> list:
        out, seen = [], set()
        for r in self.roots():
            base = r / CALIB_DIR
            if not base.is_dir():
                continue
            for d in base.iterdir():
                if d.is_dir() and SESSION_RE.match(d.name) and d.name not in seen:
                    seen.add(d.name)
                    out.append(self.summary(d))
        out.sort(key=lambda s: s["session_id"], reverse=True)
        return out

    def shots(self, d: Path) -> list:
        out = []
        for f in sorted(d.iterdir()):
            if f.suffix != ".jpg" or not FILE_RE.match(f.name):
                continue
            side = _read_json(f.with_suffix(".json")) or {}
            raw = side.get("raw_file")
            out.append({"name": f.name, "step": side.get("calib_step") or f.name.split("_", 1)[0],
                        "index": side.get("calib_index"), "timestamp_utc": side.get("timestamp_utc"),
                        "params": side.get("calib_params") or {}, "sanity": side.get("sanity") or {},
                        "raw": raw if isinstance(raw, str) and (d / raw).is_file() else None,
                        "url": f"/calib/files/{d.name}/{f.name}", "thumb_url": f"/calib/thumbs/{d.name}/{f.name}"})
        return out

    def summary(self, d: Path) -> dict:
        meta = _read_json(d / SESSION_JSON) or {}
        shots = self.shots(d)
        counts = {s: 0 for s in STEPS}
        for s in shots:
            counts[s["step"]] = counts.get(s["step"], 0) + 1
        return {"session_id": d.name, "created_utc": meta.get("created_utc"), "finished_utc": meta.get("finished_utc"),
                "note": meta.get("note"), "counts": counts, "n_shots": len(shots),
                "medium": self.medium(d.parent.parent), "zip_url": f"/calib/download/{d.name}.zip",
                "lens_position": meta.get("lens_position")}


def _camera_model(service) -> str:
    cam = getattr(service, "camera", None)
    if getattr(cam, "mock", False):
        return "mock"
    try:
        props = getattr(getattr(cam, "picam2", None), "camera_properties", None) or {}
        return str(props.get("Model") or "unknown")
    except Exception:
        return "unknown"


def recommended_targets(cfg: dict, model) -> dict | None:
    """Checkerboard / scale bar / grey card sizes for this camera at the camera height stored by the
    setup wizard (experiment.camera_height_mm), or None when no height is stored."""
    exp = cfg.get("experiment") or {}
    h = exp.get("camera_height_mm")
    if not isinstance(h, (int, float)) or isinstance(h, bool) or h <= 0:
        return None
    try:
        from .setup_wizard import camera_variant, optics
    except Exception:  # pragma: no cover - flask missing
        return None
    variant = camera_variant(model)
    o = optics(variant if variant in ("wide", "standard", "hq") else "wide", h, exp.get("lens_focal_mm"))
    if not o:
        return None
    return {k: o[k] for k in ("variant", "height_mm", "lens_mm", "mm_per_px", "frame_mm", "checkerboard",
                              "scale_bar", "grey_card", "markers_ok")}


def _disk_free_mb(path: Path):
    try:
        return shutil.disk_usage(path).free / 1e6
    except OSError:
        return None


# ---------------------------------------------------------------------------------------------
# focus vs measurement calibration

FOCUS_LOCK_EVENT = "calibration_focus_lock"
FOCUS_DAILY_MSG = ("Automatic adjustment re-focuses every day at lights-on (focus: daily). Each refocus "
                   "changes the lens position, so the measurement calibration (px/mm, lens distortion) no "
                   "longer matches and frames after it are flagged. Lock focus for measurement runs.")


def focus_status(service, store: "CalibrationStore") -> dict:
    """Is the daily autofocus of auto-adjust on while this camera is (being) calibrated?
    ``calibrated``: a finished session with scale or distortion shots exists on a medium."""
    cam = service.cfg.get("camera", {})
    aa = cam.get("auto_adjust") if isinstance(cam.get("auto_adjust"), dict) else {}
    focus = cam.get("focus") or {}
    sessions = store.sessions()
    done = [s for s in sessions if s.get("finished_utc")
            and (s["counts"].get("scale") or s["counts"].get("distortion"))]
    daily = aa.get("focus") == "daily"
    return {"auto_adjust_focus": aa.get("focus"), "focus_mode": focus.get("mode"),
            "lens_position": focus.get("lens_position"), "daily": daily,
            "calibrated": bool(done), "last_session": done[0]["session_id"] if done else None,
            "lens_position_at_calibration": done[0].get("lens_position") if done else None,
            "warn": daily and bool(done), "message": FOCUS_DAILY_MSG if daily else None,
            "lockable": daily}


STATUS_JS = r"""/* Status card: warn when auto-adjust's daily autofocus would undo the measurement calibration
   (served by calib_capture.py). */
(function () {
  var box = document.getElementById("calib-focus-warn");
  if (!box) return;
  function show(st) {
    box.textContent = "";
    if (!st || !st.warn) { box.hidden = true; return; }
    box.hidden = false;
    box.appendChild(document.createTextNode("Measurement calibration " + (st.last_session || "") + ": " + st.message + " "));
    var b = document.createElement("button");
    b.className = "btn"; b.type = "button"; b.textContent = "Lock focus for measurement";
    b.onclick = function () {
      b.disabled = true;
      fetch("/api/calib/lock_focus", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({source: "status"})})
        .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.status); return j; }); })
        .then(function (j) { show(j.focus); })
        .catch(function (e) { b.disabled = false; alert("Could not lock focus: " + e.message); });
    };
    box.appendChild(b);
  }
  function load() {
    fetch("/api/calib/focus", {cache: "no-store"}).then(function (r) { return r.ok ? r.json() : null; })
      .then(show).catch(function () {});
  }
  load();
  setInterval(load, 60000);
})();
"""


# ---------------------------------------------------------------------------------------------
# blueprint


def make_blueprint(service) -> Blueprint:
    bp = Blueprint("calibration_wizard", __name__, template_folder="templates")
    store = CalibrationStore(service)

    def nostore(resp):
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def log_event(event: str, details: dict) -> None:
        fn = getattr(service, "log_event", None)
        if callable(fn):
            try:
                fn(event, details)
            except Exception:  # pragma: no cover
                log.exception("log_event failed")

    @bp.get("/calibrate")
    def page():
        return nostore(Response(render_template("calibrate_wizard.html", version=__version__)))

    @bp.get("/api/calib/info")
    def info():
        cfg = service.cfg
        cam = cfg.get("camera", {})
        aa = cam.get("auto_adjust") if isinstance(cam.get("auto_adjust"), dict) else None
        return nostore(jsonify({
            "camera_id": cfg.get("camera_id"), "sensor_model": _camera_model(service),
            "mock": bool(getattr(service, "mock", False)),
            "resolution": cam.get("resolution"), "raw_enabled": bool((cam.get("raw") or {}).get("enabled")),
            "raw_every_n": (cam.get("raw") or {}).get("every_n"),
            "focus": cam.get("focus"), "exposure_mode": (cam.get("exposure") or {}).get("mode"),
            "white_balance_mode": (cam.get("white_balance") or {}).get("mode"),
            "medium": store.medium(), "free_mb": _disk_free_mb(store.active_root()),
            "square_mm": DEFAULT_SQUARE_MM, "bar_mm": DEFAULT_BAR_MM, "pattern": [9, 6],
            "targets": recommended_targets(cfg, _camera_model(service)),
            "reference_roi": (aa or {}).get("reference_roi"),
            "reference_roi_supported": callable(getattr(service, "set_reference_roi", None)),
            "focus_status": focus_status(service, store),
            "sessions": store.sessions()}))

    @bp.get("/api/calib/focus")
    def focus_get():
        return nostore(jsonify(focus_status(service, store)))

    @bp.get("/calib/status.js")
    def status_js():
        return nostore(Response(STATUS_JS, mimetype="text/javascript"))

    @bp.post("/api/calib/lock_focus")
    def lock_focus():
        """One tap: camera.auto_adjust.focus -> "locked" (no daily autofocus), logged as an event."""
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _json_error("JSON body required", 400)
        source = body.get("source") if body.get("source") in ("wizard", "status") else "wizard"
        cam = service.cfg.get("camera", {})
        aa = cam.get("auto_adjust")
        if not isinstance(aa, dict) or "focus" not in aa:
            return _json_error("this firmware has no camera.auto_adjust.focus setting", 400)
        details = {"reason": "measurement calibration: daily autofocus would change the lens position",
                   "source": source, "from": aa.get("focus"),
                   "lens_position": (cam.get("focus") or {}).get("lens_position")}
        patch = {"camera": {"auto_adjust": {"focus": "locked"}}}
        try:
            apply_cfg = getattr(service, "_apply_config", None)
            if callable(apply_cfg):
                apply_cfg(patch, event=FOCUS_LOCK_EVENT, details=details)
            else:
                service.update_config(patch)
                log_event(FOCUS_LOCK_EVENT, details)
        except ValueError as e:
            return _json_error(str(e), 400)
        st = focus_status(service, store)
        warn = None
        if (cam.get("focus") or {}).get("mode") != "manual":
            warn = ("Daily autofocus is off, but the camera focus mode is not manual: lock the focus "
                    "(Calibrate & lock > Focus) so the lens cannot move.")
        return nostore(jsonify({"ok": True, "focus": st, "warning": warn}))

    @bp.get("/api/calib/sessions")
    def sessions():
        return nostore(jsonify({"sessions": store.sessions()}))

    @bp.post("/api/calib/sessions")
    def create():
        body = request.get_json(silent=True) or {}
        note = body.get("note") if isinstance(body, dict) else None
        if note is not None and (not isinstance(note, str) or len(note) > 200):
            return _json_error("note must be text (max 200 characters)", 400)
        cfg = service.cfg
        root = store.active_root()
        base = root / CALIB_DIR
        now = time.time()
        with store.lock:
            try:
                base.mkdir(parents=True, exist_ok=True)
                sid = _utc_stamp(now)
                n = 1
                while (base / sid).exists():
                    n += 1
                    if n > 999:
                        return _json_error("too many sessions this second", 409)
                    sid = f"{_utc_stamp(now)}-{n}"
                d = base / sid
                d.mkdir()
            except OSError as e:
                return _json_error(f"cannot create the session folder: {e}", 500)
            meta = {
                "session_id": sid, "camera_id": cfg.get("camera_id"), "created_utc": _utc_iso(now),
                "created_local": datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds"),
                "finished_utc": None, "software_version": __version__, "sensor_model": _camera_model(service),
                "resolution": cfg.get("camera", {}).get("resolution"), "settings": copy.deepcopy(cfg.get("camera")),
                "medium": store.medium(), "note": (note or "").strip(), "params": {},
                "format": "trellis_calibration_session", "version": 1,
            }
            _write_json_atomic(d / SESSION_JSON, meta)
        log_event("calibration_session_start", {"session": sid, "medium": meta["medium"]})
        return jsonify(dict(store.summary(d), ok=True))

    @bp.get("/api/calib/sessions/<sid>")
    def session(sid):
        d = store.session_dir(sid)
        return nostore(jsonify(dict(store.summary(d), meta=_read_json(d / SESSION_JSON) or {}, shots=store.shots(d))))

    @bp.post("/api/calib/sessions/<sid>/capture")
    def capture(sid):
        d = store.session_dir(sid)
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return _json_error("JSON body required", 400)
        step = body.get("step")
        if step not in STEPS:
            return _json_error(f"step must be one of {', '.join(STEPS)}", 400)
        try:
            params = clean_params(body.get("params"))
        except ValueError as e:
            return _json_error(str(e), 400)
        meta = _read_json(d / SESSION_JSON) or {}
        if meta.get("finished_utc"):
            return _json_error("this session is finished; start a new one", 409)
        try:
            rec = _capture(service, store, d, step, params)
        except ValueError as e:
            return _json_error(str(e), 409)
        except Exception as e:
            log.exception("calibration capture failed")
            return _json_error(f"Capture failed: {e}", 500)
        return jsonify(rec)

    @bp.post("/api/calib/sessions/<sid>/delete")
    def delete_shot(sid):
        d = store.session_dir(sid)
        body = request.get_json(silent=True) or {}
        name = body.get("name") if isinstance(body, dict) else None
        if not isinstance(name, str) or not FILE_RE.match(name) or not name.endswith(".jpg"):
            return _json_error("invalid shot name", 400)
        stem = name[:-4]
        side = _read_json(d / f"{stem}.json") or {}
        removed = []
        for p in (d / name, d / f"{stem}.json", d / f"{stem}.dng", d / THUMBS / name):
            if p.is_file():
                p.unlink()
                removed.append(p.name)
        raw = side.get("raw_file")
        if isinstance(raw, str) and FILE_RE.match(raw) and (d / raw).is_file():
            (d / raw).unlink()
        if not removed:
            return _json_error("no such shot", 404)
        return jsonify({"ok": True, "removed": removed})

    @bp.post("/api/calib/sessions/<sid>/finish")
    def finish(sid):
        d = store.session_dir(sid)
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return _json_error("JSON body required", 400)
        try:
            params = clean_params(body.get("params"))
        except ValueError as e:
            return _json_error(str(e), 400)
        note = body.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > 500):
            return _json_error("note must be text (max 500 characters)", 400)
        skipped = body.get("skipped") or []
        if not isinstance(skipped, list) or not all(s in STEPS for s in skipped):
            return _json_error("skipped must be a list of step names", 400)
        with store.lock:
            meta = _read_json(d / SESSION_JSON) or {"session_id": sid}
            meta["finished_utc"] = _utc_iso(time.time())
            meta["params"] = dict(meta.get("params") or {}, **params)
            meta["skipped_steps"] = sorted(set(skipped))
            if note:
                meta["finish_note"] = note.strip()
            summ = store.summary(d)
            meta["counts"] = summ["counts"]
            cam = service.cfg.get("camera", {})
            meta["lens_position"] = (cam.get("focus") or {}).get("lens_position")
            meta["focus_mode"] = (cam.get("focus") or {}).get("mode")
            meta["auto_adjust_focus"] = (cam.get("auto_adjust") or {}).get("focus") \
                if isinstance(cam.get("auto_adjust"), dict) else None
            _write_json_atomic(d / SESSION_JSON, meta)
        log_event("calibration_session", {"session": sid, "counts": summ["counts"], "skipped": meta["skipped_steps"],
                                          "folder": f"{CALIB_DIR}/{sid}"})
        return jsonify(dict(summ, ok=True, meta=meta, focus_status=focus_status(service, store)))

    @bp.get("/calib/files/<sid>/<name>")
    def file(sid, name):
        d = store.session_dir(sid)
        if not FILE_RE.match(name) or ".." in name:
            abort(404)
        if not (d / name).is_file():
            abort(404)
        kw = {"mimetype": "image/x-adobe-dng"} if name.endswith(".dng") else {}
        resp = send_from_directory(d, name, max_age=3600, **kw)
        if request.args.get("dl"):
            resp.headers["Content-Disposition"] = f'attachment; filename="{name}"'
        return resp

    @bp.get("/calib/thumbs/<sid>/<name>")
    def thumb(sid, name):
        d = store.session_dir(sid)
        if not FILE_RE.match(name) or not name.endswith(".jpg"):
            abort(404)
        if (d / THUMBS / name).is_file():
            return send_from_directory(d / THUMBS, name, max_age=3600)
        if (d / name).is_file():
            return send_from_directory(d, name, max_age=3600)
        abort(404)

    @bp.get("/calib/download/<sid>.zip")
    def download(sid):
        d = store.session_dir(sid)
        with_raw = request.args.get("raw", "").lower() in ("1", "true", "yes")
        names = sorted(f.name for f in d.iterdir() if f.is_file() and (
            f.name == SESSION_JSON or (FILE_RE.match(f.name) and (with_raw or not f.name.endswith(".dng")))))
        cam = re.sub(r"[^A-Za-z0-9_.-]", "_", str(service.cfg.get("camera_id", "trellis")))

        def generate():
            sink = _Sink()
            with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
                for name in names:
                    path = d / name
                    try:
                        info = zipfile.ZipInfo.from_file(path, f"{CALIB_DIR}/{sid}/{name}", strict_timestamps=False)
                    except OSError:
                        continue
                    info.compress_type = zipfile.ZIP_STORED
                    with open(path, "rb") as src, zf.open(info, "w") as dst:
                        while True:
                            chunk = src.read(ZIP_CHUNK)
                            if not chunk:
                                break
                            dst.write(chunk)
                            data = sink.take()
                            if data:
                                yield data
                    data = sink.take()
                    if data:
                        yield data
            yield sink.take()

        return Response(generate(), mimetype="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{cam}_calibration_{sid}{"_with_raw" if with_raw else ""}.zip"',
            "Cache-Control": "no-store"})

    return bp


def _capture(service, store: CalibrationStore, d: Path, step: str, params: dict) -> dict:
    """Take one full-resolution calibration shot (JPEG + DNG when RAW is enabled) into ``d``."""
    from PIL import Image

    cfg = service.cfg
    cam = cfg["camera"]
    min_free = float(cfg.get("storage", {}).get("min_free_mb", 0) or 0)
    free = _disk_free_mb(d)
    if free is not None and free < min_free + EXTRA_FREE_MB:
        raise ValueError(f"not enough free space ({free:.0f} MB) for a calibration shot")
    existing = [f for f in d.iterdir() if f.name.startswith(step + "_") and f.suffix == ".jpg"]
    if len(existing) >= MAX_SHOTS_PER_STEP:
        raise ValueError(f"already {len(existing)} {step} shots in this session")
    idx = 1 + max([int(f.name.split("_")[1]) for f in existing if f.name.split("_")[1].isdigit()] or [0])
    # averaging only where nothing moves and noise matters (flat / dark); a hand-held board blurs
    frames = 1
    if step in ("flat", "dark"):
        frames = max(1, int((cam.get("averaging") or {}).get("frames", 1) or 1))
    want_raw = bool((cam.get("raw") or {}).get("enabled"))
    tmp = d / ".calib-tmp.jpg"
    raw_tmp = d / ".calib-tmp.dng" if want_raw else None
    lock = getattr(service, "_capture_lock", None)  # serialise with the scheduler
    with (lock if lock is not None else threading.Lock()):
        t_req = time.time()
        try:
            md, small = service.camera.capture(tmp, int(cam.get("jpeg_quality", 95)), frames=frames, raw_path=raw_tmp)
            ts = md.get("FrameWallTime") if isinstance(md.get("FrameWallTime"), (int, float)) else t_req
            stem = f"{step}_{idx:02d}_{cfg['camera_id']}_{_utc_stamp(ts)}"
            jpg = d / f"{stem}.jpg"
            os.replace(tmp, jpg)
            raw_file = None
            if raw_tmp is not None and md.pop("RawSaved", False) and raw_tmp.exists():
                os.replace(raw_tmp, d / f"{stem}.dng")
                raw_file = f"{stem}.dng"
            md.pop("RawSaved", None)
        finally:
            for p in (tmp, raw_tmp):
                if p is not None and p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
    with Image.open(jpg) as im:
        resolution = [im.width, im.height]
    try:
        (d / THUMBS).mkdir(exist_ok=True)
        th = small.convert("RGB") if small.mode != "RGB" else small.copy()
        th.thumbnail((THUMB_W, THUMB_W * 4))
        th.save(d / THUMBS / jpg.name, "JPEG", quality=80)
    except Exception:
        log.exception("calibration thumbnail failed")
    sanity = sanity_check(step, small, params)
    if want_raw and raw_file is None:
        sanity["checks"].append({"level": "warn", "msg": "no DNG saved: " + str(md.get("RawError") or "RAW stream "
                                                                                 "not available")})
    utc = datetime.fromtimestamp(ts, timezone.utc)
    sidecar = {
        "camera_id": cfg["camera_id"], "file": jpg.name, "trigger": "calibration",
        "calib_step": step, "calib_session": d.name, "calib_index": idx, "calib_params": params,
        "timestamp_utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timestamp_local": datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds"),
        "timestamp_unix": round(ts, 3), "software_version": __version__, "sensor_model": _camera_model(service),
        "resolution": resolution, "settings": copy.deepcopy(cam), "metadata": md, "raw_file": raw_file,
        "storage": store.medium(), "sanity": sanity,
    }
    if getattr(service, "mock", False):
        sidecar["mock"] = True
        if raw_file:
            sidecar["mock_raw"] = True
    _write_json_atomic(d / f"{stem}.json", sidecar)
    return {"ok": True, "name": jpg.name, "step": step, "index": idx, "params": params, "raw": raw_file,
            "resolution": resolution, "sanity": sanity, "url": f"/calib/files/{d.name}/{jpg.name}",
            "thumb_url": f"/calib/thumbs/{d.name}/{jpg.name}",
            "metadata": {k: md.get(k) for k in ("ExposureTime", "AnalogueGain", "LensPosition", "ColourGains")}}
