"""Web UI + JSON API for the capture service.

Served by Flask's threaded server (``create_app(service).run(host, port, threaded=True)``),
which is plenty for one or two phones connected to the Pi's own hotspot.

Everything is self-contained (no CDNs): the phone usually has no internet while it is
joined to the camera's hotspot.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import ipaddress
import json
import os
import platform
import re
import subprocess
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
)

from . import __version__

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is a hard dependency of config.py
    yaml = None

# Strict validation of anything that ends up in a filesystem path.
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# .dng: optional RAW file saved next to the JPEG (camera.raw.enabled)
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}\.(jpg|json|dng)$")
STAMP_RE = re.compile(r"(\d{8}T\d{6}Z)")

# NetworkManager "shared" mode address; hotspot.sh pins the AP to this address.
HOTSPOT_IP = "10.42.0.1"
HOTSPOT_NET = ipaddress.ip_network("10.42.0.0/24")

# Paths that phones / OSes probe to detect a captive portal. Anything other than the
# "expected" answer makes the OS pop up a sign-in sheet, which is exactly what we want:
# the camera UI opens automatically after joining the hotspot.
CAPTIVE_PROBES = (
    "/generate_204",  # Android / Chrome
    "/gen_204",
    "/hotspot-detect.html",  # Apple
    "/library/test/success.html",  # Apple (older)
    "/connecttest.txt",  # Windows 10+
    "/ncsi.txt",  # Windows (older)
    "/redirect",  # Windows
    "/success.txt",  # Firefox
    "/canonical.html",  # Firefox / Ubuntu
    "/check_network_status.txt",  # Ubuntu / NetworkManager
)

MJPEG_BOUNDARY = "trellisframe"
LIVE_MAX_SECONDS = 15 * 60  # safety net: a forgotten phone can't hog the camera forever
ZIP_CHUNK = 256 * 1024
MIN_PLAUSIBLE_EPOCH = 1796083200  # 2026-12-01, before this software was built: reject obviously wrong phone clocks
CLOCK_DRIFT_TOLERANCE_S = 5.0
CLOCK_MAX_AHEAD_S = 86400  # a phone more than a day past max(Pi clock, last photo) needs "confirm_forward"
SET_CLOCK_HELPER = "/usr/local/sbin/trellis-set-clock"  # installed by install.sh
META_FILES = ("captures.csv", "skipped.csv", "events.csv")  # root logs added to day ZIPs as _meta/...
MAX_IMPORT_BYTES = 256 * 1024
MEDIA = ("usb", "sd")  # storage media; photos are looked up on the USB stick first


# --------------------------------------------------------------------------- helpers


class _ChunkSink(io.RawIOBase):
    """Unseekable in-memory sink for zipfile; drained after every write burst."""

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


def _is_linux() -> bool:
    return platform.system() == "Linux"


def _set_system_clock(epoch_seconds: int) -> tuple[bool, str]:
    """Set the system clock via the narrow sudoers rule installed by install.sh.

    /usr/local/sbin/trellis-set-clock validates its single integer argument, refuses if
    NTP is synchronised, runs `date -u -s @<sec>`, writes the RTC (hwclock -w) if present and saves fake-hwclock."""
    try:
        proc = subprocess.run(
            ["sudo", "-n", SET_CLOCK_HELPER, str(int(epoch_seconds))],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
    return True, proc.stdout.strip()


def _frame_urls(day: str, name: str) -> dict:
    stem = name.rsplit(".", 1)[0]
    return {
        "full_url": f"/frames/{day}/{stem}.jpg",
        "thumb_url": f"/thumbs/{day}/{stem}.jpg",
        "meta_url": f"/frames/{day}/{stem}.json",
    }


def _decorate_record(rec):
    """Add URLs the UI can use directly to a capture record (best effort)."""
    if not isinstance(rec, dict):
        return rec
    out = dict(rec)
    out.setdefault("storage", "sd")
    out.setdefault("stored_on", out.get("storage"))
    day = str(out.get("day") or "")
    name = Path(str(out.get("file") or "")).name
    if DAY_RE.match(day) and NAME_RE.match(name):
        out.update(_frame_urls(day, name))
        raw = Path(str(out.get("raw_file") or "")).name
        out["raw_url"] = f"/frames/{day}/{raw}" if raw.endswith(".dng") and NAME_RE.match(raw) else None
    return out


def _stamp_to_iso(name: str):
    m = STAMP_RE.search(name)
    if not m:
        return None
    s = m.group(1)
    return f"{s[0:4]}-{s[4:6]}-{s[6:8]}T{s[9:11]}:{s[11:13]}:{s[13:15]}Z"


def _log_event(service, event: str, details: dict) -> None:
    fn = getattr(service, "log_event", None)
    if callable(fn):
        try:
            fn(event, details)
        except Exception:  # pragma: no cover - log_event never raises, but be safe
            pass


def _iso_utc(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _asset_version() -> str:
    """Short hash of the static files' names, sizes and times plus the release: the pages' ?v=."""
    h = hashlib.sha1(__version__.encode())
    static = Path(__file__).resolve().parent / "static"
    try:
        for f in sorted(static.iterdir()):
            if f.is_file():
                st = f.stat()
                h.update(f"{f.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    except OSError:
        pass
    return h.hexdigest()[:10]


def _last_capture_epoch(status: dict):
    """Epoch seconds of the status' last photo (``last_capture.timestamp_utc``), or None."""
    lc = status.get("last_capture") if isinstance(status, dict) else None
    ts = lc.get("timestamp_utc") if isinstance(lc, dict) else None
    if not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _inside(root: Path, path: Path) -> bool:
    """True if ``path`` resolves to a location inside ``root`` (defence in depth on top of the
    DAY_RE / NAME_RE whitelists: no traversal, no symlinks pointing out of the data folders)."""
    try:
        rr, rp = root.resolve(), path.resolve()
    except (OSError, RuntimeError):
        return False
    return rp == rr or rr in rp.parents


def _json_error(message: str, status: int, **extra):
    resp = jsonify(dict(extra, ok=False, error=message))
    resp.status_code = status
    return resp


def _camera_503(exc, fallback: str):
    """503 reply for a failed camera grab: the standard "Camera not responding — restarting
    camera" / "Camera busy" text for timeouts / lock waits, else ``fallback: exc``."""
    from .camera import camera_http_error

    known = camera_http_error(exc)
    if known is not None:
        resp = _json_error(known[0], 503, **known[1])
    else:
        resp = _json_error(f"{fallback}: {exc}", 503)
    resp.headers["Retry-After"] = "5"
    resp.headers["Cache-Control"] = "no-store"
    return resp


# --------------------------------------------------------------------------- app


def create_app(service) -> Flask:
    app = Flask(__name__)
    app.config["JSON_SORT_KEYS"] = False
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    asset_v = _asset_version()

    @app.context_processor
    def _asset_v():
        # ?v= for /static links in the pages: changes whenever a static file changes (not just on a release)
        return {"asset_v": asset_v}

    @app.after_request
    def _static_cache(resp):
        """Versioned static files (/static/x?v=<asset_v>) are cached for a year: a phone on a slow
        hotspot then loads the icons, CSS and scripts once instead of revalidating each use."""
        if (request.path.startswith("/static/") and resp.status_code == 200
                and request.args.get("v") == asset_v):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            resp.headers.pop("Expires", None)
        return resp

    def data_dir() -> Path:
        """Directory of the root logs (captures.csv ...): the ACTIVE medium."""
        active = getattr(service, "active_dir", None)
        return Path(active) if active is not None else Path(service.data_dir)

    def roots() -> list:
        """[(medium, Path)]: every medium photos are served from (USB stick first, then SD)."""
        fn = getattr(service, "storage_roots", None)
        if callable(fn):
            try:
                return [(m, Path(p)) for m, p in fn() if m in MEDIA]
            except Exception:
                app.logger.exception("storage_roots failed")
        return [("sd", Path(service.data_dir))]

    def root_for(medium) -> Path:
        """Root of ``medium`` (?medium=usb|sd) or the active one; 404 for an unknown medium."""
        if not medium:
            return data_dir()
        for m, r in roots():
            if m == medium:
                return r
        abort(404)

    def day_dirs(day: str) -> list:
        """[(medium, Path)] of the media that have this day folder; 404 if none."""
        if not DAY_RE.match(day):
            abort(404)
        out = [(m, r / day) for m, r in roots() if (r / day).is_dir() and _inside(r, r / day)]
        if not out:
            abort(404)
        return out

    def day_dir(day: str) -> Path:
        return day_dirs(day)[0][1]

    def find_file(day: str, name: str):
        """(medium, directory) holding day/name, USB first; 404 if not found."""
        for m, d in day_dirs(day):
            if (d / name).is_file() and _inside(d, d / name):
                return m, d
        abort(404)

    def check_name(name: str) -> str:
        if not NAME_RE.match(name) or ".." in name:
            abort(404)
        return name

    def portal_url() -> str:
        port = request.environ.get("SERVER_PORT", "80")
        return f"http://{HOTSPOT_IP}/" if port in ("80", "") else f"http://{HOTSPOT_IP}:{port}/"

    def from_hotspot() -> bool:
        try:
            return ipaddress.ip_address(request.remote_addr or "") in HOTSPOT_NET
        except ValueError:
            return False

    # ---------------------------------------------------------------- captive portal

    @app.before_request
    def _captive_portal():
        """Phones on the hotspot get *every* DNS name resolved to the Pi (dnsmasq
        address=/#/10.42.0.1). Redirect requests for foreign host names to the UI so
        the OS captive-portal sheet shows the camera page."""
        if request.path in CAPTIVE_PROBES:
            return redirect(portal_url() if from_hotspot() else "/", code=302)
        if from_hotspot():
            host = request.host.rsplit(":", 1)[0].strip("[]")
            if host != HOTSPOT_IP:
                return redirect(portal_url(), code=302)
        return None

    # ---------------------------------------------------------------- UI

    # Guided setup wizard: /setup page + /api/setup/* (setup_wizard.py).
    from .setup_wizard import make_blueprint as _setup_blueprint, should_redirect as _setup_redirect

    app.register_blueprint(_setup_blueprint(service))
    # Measurement-calibration wizard: /calibrate page + /api/calib/* (calib_capture.py).
    from .calib_capture import make_blueprint as _calib_blueprint

    app.register_blueprint(_calib_blueprint(service))
    # Hotspot / Bluetooth switches: /api/network* (network.py, root helper trellis-net).
    from .network import make_blueprint as _network_blueprint

    app.register_blueprint(_network_blueprint(service))
    # Timelapse MP4 built on the Pi: /api/timelapse, /api/timelapse/build, /timelapse/<...>.mp4.
    from .timelapse import make_blueprint as _timelapse_blueprint

    app.register_blueprint(_timelapse_blueprint(service))
    # Picture-quality checks for the wizard and the Live tab: /api/quality/* (focus_tools.py:
    # zone sharpness, tilt, haze, focus sweep, focus peaking; image_checks.py: glare, light
    # evenness, flicker, camera shake, noise). Optional: the app starts without either module.
    for _mod in ("focus_tools", "image_checks"):
        try:
            _m = importlib.import_module(f".{_mod}", __package__)
            app.register_blueprint(_m.make_blueprint(service))
        except ModuleNotFoundError:  # not in this build: those checks show "Not checked"
            app.logger.info("picture-quality module %s not installed", _mod)
        except Exception:  # broken module: never stops the camera page
            app.logger.warning("picture-quality module %s failed to load", _mod, exc_info=True)

    @app.get("/")
    def index():
        # First boot: a browser opening the page goes to the setup wizard (API clients and
        # scripts, which don't ask for text/html, get the page as before).
        if not request.args.get("nosetup") and "text/html" in request.headers.get("Accept", ""):
            try:  # never blocks the page on errors
                if _setup_redirect(service.cfg, service.status()):
                    return redirect("/setup", code=302)
            except Exception:
                app.logger.exception("setup redirect check failed")
        resp = Response(render_template("index.html", version=__version__))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---------------------------------------------------------------- JSON API

    @app.get("/api/status")
    def api_status():
        st = dict(service.status())
        st["last_capture"] = _decorate_record(st.get("last_capture"))
        st["server_epoch_ms"] = int(time.time() * 1000)
        resp = jsonify(st)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/api/config", methods=["GET", "POST"])
    def api_config():
        if request.method == "GET":
            return jsonify(service.cfg)
        patch = request.get_json(silent=True)
        if not isinstance(patch, dict):
            return _json_error("Request body must be a JSON object", 400)
        try:
            cfg = service.update_config(patch)
        except ValueError as exc:
            return _json_error(str(exc), 400)
        return jsonify(cfg)

    @app.post("/api/capture")
    def api_capture():
        try:
            rec = service.capture_now(trigger="manual")
        except Exception as exc:  # camera errors must not kill the UI
            app.logger.exception("manual capture failed")
            return _json_error(f"Capture failed: {exc}", 500)
        return jsonify(_decorate_record(rec))

    @app.post("/api/calibrate")
    def api_calibrate():
        """Body (optional): {"parts": ["exposure", "white_balance", "focus"]} - default all.
        Returns the new config plus "calibration": {parts, settled, settle_s, locked, ...}."""
        body = request.get_json(silent=True)
        parts = body.get("parts") if isinstance(body, dict) else None
        try:
            cfg = service.calibrate() if parts is None else service.calibrate(parts=parts)
        except ValueError as exc:
            return _json_error(str(exc), 400)
        except Exception as exc:
            app.logger.exception("calibration failed")
            return _json_error(f"Calibration failed: {exc}", 500)
        return jsonify(cfg)

    @app.get("/api/preview_stats")
    def api_preview_stats():
        """Exposure check of a fresh frame (histogram + clipping) without saving a photo."""
        try:
            stats = service.preview_stats()
        except Exception as exc:
            app.logger.warning("preview stats failed: %s", exc)
            return _camera_503(exc, "Exposure check failed")
        resp = jsonify(stats)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/focus_crop.jpg")
    def api_focus_crop():
        """1:1 full-resolution centre crop (default 640x360) for judging focus. The focus
        figure of merit and lens position come back in X-Focus-FoM / X-Lens-Position."""
        def arg(name, default, lo, hi):
            try:
                return max(lo, min(int(request.args.get(name, default)), hi))
            except ValueError:
                return default
        w, h = arg("w", 640, 64, 1920), arg("h", 360, 64, 1080)
        try:
            jpeg, md = service.camera.focus_crop(w, h)
        except Exception as exc:
            app.logger.warning("focus crop failed: %s", exc)
            return _camera_503(exc, "Focus crop failed")
        headers = {"Cache-Control": "no-store"}
        for key, header in (("FocusFoM", "X-Focus-FoM"), ("LensPosition", "X-Lens-Position"),
                            ("AfState", "X-Af-State"), ("SensorTemperature", "X-Sensor-Temperature")):
            v = (md or {}).get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                headers[header] = str(round(v, 4) if isinstance(v, float) else v)
        return Response(jpeg, mimetype="image/jpeg", headers=headers)

    @app.get("/api/events")
    def api_events():
        try:
            n = int(request.args.get("n", 50))
        except ValueError:
            n = 50
        reader = getattr(service, "read_events", None)
        events = reader(max(1, min(n, 1000))) if callable(reader) else []
        resp = jsonify({"events": events})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/config/export")
    def api_config_export():
        """Download the camera + schedule settings (for copying to other cameras)."""
        doc = service.export_settings()
        camera_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(service.cfg.get("camera_id", "trellis")))
        if request.args.get("format", "yaml").lower() == "json" or yaml is None:
            body, mime, ext = json.dumps(doc, indent=2) + "\n", "application/json", "json"
        else:
            body = ("# Trellis Cam settings export (camera + schedule). Import it on another camera:\n"
                    "# Settings tab -> Import settings. camera_id, data_dir and network settings are not included.\n"
                    + yaml.safe_dump(doc, sort_keys=False))
            mime, ext = "application/x-yaml", "yaml"
        return Response(body, mimetype=mime, headers={
            "Content-Disposition": f'attachment; filename="{camera_id}_settings.{ext}"',
            "Cache-Control": "no-store"})

    @app.post("/api/config/import")
    def api_config_import():
        """Apply an exported settings file. Body: the JSON document, or the YAML/JSON file
        text (any other content type). Validation is the same as for /api/config."""
        if request.content_length and request.content_length > MAX_IMPORT_BYTES:
            return _json_error("Settings file too large", 413)
        doc = request.get_json(silent=True) if request.is_json else None
        if doc is None:
            text = request.get_data(cache=False, as_text=True)[:MAX_IMPORT_BYTES]
            if not text.strip():
                return _json_error("Empty settings file", 400)
            try:
                doc = yaml.safe_load(text) if yaml is not None else json.loads(text)
            except Exception as exc:
                return _json_error(f"Cannot read settings file: {exc}", 400)
        try:
            result = service.import_settings(doc)
        except ValueError as exc:
            return _json_error(str(exc), 400)
        return jsonify(result)

    @app.get("/api/preview.jpg")
    def api_preview():
        try:
            w = int(request.args.get("w", 640))
        except ValueError:
            w = 640
        w = max(160, min(w, 1920))
        try:
            jpeg = service.camera.preview_jpeg(w)
        except Exception as exc:
            app.logger.warning("preview failed: %s", exc)
            return _camera_503(exc, "Preview failed")
        return Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/api/time")
    def api_time():
        """Set the Pi clock from the phone's clock when NTP is unavailable.

        Without an RTC, after a power cut in hotspot mode (no internet) the clock restarts from
        the last fake-hwclock save, which would corrupt timestamps.

        Guard rails (the page sends this on its own when the Pi clock is clearly wrong): a phone
        clock before MIN_PLAUSIBLE_EPOCH is refused (400); a step BACK by more than
        CLOCK_DRIFT_TOLERANCE_S needs ``"confirm_backwards": true`` and a time more than
        CLOCK_MAX_AHEAD_S past max(Pi clock, last photo) needs ``"confirm_forward": true``
        (409 with ``need_confirm`` otherwise), so a phone with a wrong date can't silently move
        the photo timestamps."""
        body = request.get_json(silent=True) or {}
        try:
            phone_ms = int(body.get("epoch_ms"))
        except (TypeError, ValueError):
            return _json_error("epoch_ms (integer milliseconds) required", 400)
        phone_s = phone_ms / 1000.0
        now = time.time()
        drift = phone_s - now
        result = {"ok": True, "set": False, "drift_seconds": round(drift, 3)}
        st = service.status()
        if st.get("time_synced"):
            result["reason"] = "Clock is NTP-synchronised; not changed."
            return jsonify(result)
        if phone_s < MIN_PLAUSIBLE_EPOCH:
            return _json_error("Phone clock looks wrong; refusing to set.", 400)
        if abs(drift) <= CLOCK_DRIFT_TOLERANCE_S:
            result["reason"] = "Clock already within tolerance."
            return jsonify(result)

        def need_confirm(kind: str, message: str):
            resp = jsonify({"ok": False, "set": False, "need_confirm": kind, "error": message,
                            "drift_seconds": round(drift, 3)})
            resp.status_code = 409
            return resp

        if drift < -CLOCK_DRIFT_TOLERANCE_S and body.get("confirm_backwards") is not True:
            return need_confirm("backwards", f"This would set the camera clock back by {-drift:.0f} s; "
                                             "confirm to set it (confirm_backwards).")
        newest = max(now, _last_capture_epoch(st) or 0.0)
        if phone_s > newest + CLOCK_MAX_AHEAD_S and body.get("confirm_forward") is not True:
            return need_confirm("forward", "The phone clock is more than a day ahead of the camera clock "
                                           "and its last photo; confirm to set it (confirm_forward).")
        if st.get("mock") or not _is_linux():
            result["reason"] = "Clock setting skipped (mock camera or non-Linux host)."
            return jsonify(result)
        before = time.time()
        ok, msg = _set_system_clock(int(round(phone_s)))
        if not ok:
            result["ok"] = False
            result["reason"] = f"Could not set clock: {msg}"
            return jsonify(result), 500
        result["set"] = True
        result["reason"] = f"Clock set from phone (was off by {drift:+.0f} s)."
        app.logger.warning("system clock set from client: drift %.1fs", drift)
        _log_event(service, "clock_set", {"old_utc": _iso_utc(before), "new_utc": _iso_utc(phone_s),
                                          "drift_seconds": round(drift, 3), "source": "phone"})
        return jsonify(result)

    @app.get("/api/days")
    def api_days():
        by_day = {}
        for medium, root in roots():
            if not root.is_dir():
                continue
            for entry in os.scandir(root):
                if entry.is_dir() and DAY_RE.match(entry.name):
                    jpgs, dngs = set(), set()
                    with os.scandir(entry.path) as it:
                        for f in it:
                            if f.name.endswith(".jpg") and f.is_file():
                                jpgs.add(f.name)
                            elif f.name.endswith(".dng") and f.is_file():
                                dngs.add(f.name)
                    d = by_day.setdefault(entry.name, {"jpg": set(), "dng": set(), "media": []})
                    d["jpg"] |= jpgs  # a photo on both media (mid-migration) counts once
                    d["dng"] |= dngs
                    if jpgs or dngs:
                        d["media"].append(medium)
        days = []
        for day, d in by_day.items():
            n_raw = len(d["dng"])
            days.append({"day": day, "count": len(d["jpg"]), "zip_url": f"/download/{day}.zip",
                         "raw_count": n_raw, "zip_raw_url": f"/download/{day}.zip?raw=1" if n_raw else None,
                         "media": d["media"]})
        days.sort(key=lambda d: d["day"], reverse=True)
        return jsonify({"days": days})

    @app.get("/api/days/<day>")
    def api_day(day):
        names, medium_of = set(), {}
        for medium, d in day_dirs(day):
            for e in os.scandir(d):
                if e.is_file():
                    names.add(e.name)
                    medium_of.setdefault(e.name, medium)  # USB first
        frames = []
        for name in sorted(n for n in names if n.endswith(".jpg") and NAME_RE.match(n)):
            stem = name[:-4]
            item = {"name": name, "timestamp_utc": _stamp_to_iso(name), "storage": medium_of.get(name, "sd")}
            item.update(_frame_urls(day, name))
            if f"{stem}.json" not in names:
                item["meta_url"] = None
            item["raw_url"] = f"/frames/{day}/{stem}.dng" if f"{stem}.dng" in names else None
            frames.append(item)
        n_raw = sum(1 for f in frames if f["raw_url"])
        return jsonify({"day": day, "count": len(frames), "zip_url": f"/download/{day}.zip", "raw_count": n_raw,
                        "zip_raw_url": f"/download/{day}.zip?raw=1" if n_raw else None, "frames": frames})

    # ---------------------------------------------------------------- files

    @app.get("/frames/<day>/<name>")
    def frame_file(day, name):
        check_name(name)
        _medium, d = find_file(day, name)
        if name.endswith(".dng"):
            resp = send_from_directory(d, name, max_age=86400, mimetype="image/x-adobe-dng")
        else:
            resp = send_from_directory(d, name, max_age=86400)
        if request.args.get("dl"):
            resp.headers["Content-Disposition"] = f'attachment; filename="{name}"'
        return resp

    @app.get("/thumbs/<day>/<name>")
    def thumb_file(day, name):
        if not DAY_RE.match(day):
            abort(404)
        check_name(name)
        if not name.endswith(".jpg"):
            abort(404)
        for _medium, root in roots():
            tdir = root / ".thumbs" / day
            if (tdir / name).is_file() and _inside(root, tdir / name):
                return send_from_directory(tdir, name, max_age=86400)
        _medium, d = find_file(day, name)  # no thumbnail yet: make one next to that medium's photos
        tdir = d.parent / ".thumbs" / day
        if not _make_thumb(d / name, tdir / name, _thumb_width()):
            return send_from_directory(d, name, max_age=3600)
        return send_from_directory(tdir, name, max_age=86400)

    def _thumb_width() -> int:
        try:
            return int(service.cfg.get("storage", {}).get("thumbnail_width", 480))
        except (TypeError, ValueError, AttributeError):
            return 480

    # Root logs of the ACTIVE medium; ?medium=sd|usb picks one (each medium keeps its own CSVs).
    def _send_log(name: str, **kw):
        root = root_for(request.args.get("medium"))
        if not (root / name).is_file():
            abort(404)
        return send_from_directory(root, name, as_attachment=True, **kw)

    @app.get("/download/captures.csv")
    def download_csv():
        return _send_log("captures.csv")

    @app.get("/download/skipped.csv")
    def download_skipped_csv():
        return _send_log("skipped.csv", max_age=0)

    @app.get("/download/events.csv")
    def download_events_csv():
        return _send_log("events.csv", max_age=0)

    @app.get("/download/<day>.zip")
    def download_day(day):
        """All JPEGs + sidecars of a day (plus the root logs under _meta/). RAW .dng files
        (~24 MB each) only with ?raw=1. The day's timelapse segment (timelapse/...), if one was
        built, comes from the service's day_zip_extras."""
        dirs = day_dirs(day)
        with_raw = request.args.get("raw", "").lower() in ("1", "true", "yes")
        exts = (".jpg", ".json", ".dng") if with_raw else (".jpg", ".json")
        where = {}  # name -> directory (USB first; a photo present on both media is zipped once)
        for _medium, dd in dirs:
            for e in os.scandir(dd):
                if e.is_file() and NAME_RE.match(e.name) and e.name.endswith(exts):
                    where.setdefault(e.name, dd)
        entries = [(where[name] / name, f"{day}/{name}") for name in sorted(where)]
        # More files of this day (the timelapse segment): service.day_zip_extras(day) ->
        # [(Path, arcname)]; errors there never break the download.
        extras_fn = getattr(service, "day_zip_extras", None)
        if callable(extras_fn):
            try:
                entries += [(Path(p), str(a)) for p, a in (extras_fn(day) or [])]
            except Exception:
                app.logger.exception("day_zip_extras failed")
        meta_roots = [(m, r) for m, r in roots() if any(dd.parent == r for _m, dd in dirs)]
        camera_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(service.cfg.get("camera_id", "trellis")))
        zip_name = f"{camera_id}_{day}_with_raw.zip" if with_raw else f"{camera_id}_{day}.zip"

        def generate():
            sink = _ChunkSink()
            with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
                for path, arcname in entries:
                    try:
                        info = zipfile.ZipInfo.from_file(path, arcname, strict_timestamps=False)
                    except OSError:
                        continue  # file vanished (e.g. deleted) mid-download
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
                # The whole root logs (they span all days), so a day ZIP is self-describing. Each
                # medium keeps its own logs: the first medium's go to _meta/, others to _meta/<medium>/.
                metas = []
                for i, (medium, root) in enumerate(meta_roots or [("sd", data_dir())]):
                    for meta in META_FILES:
                        metas.append((root / meta, f"_meta/{meta}" if i == 0 else f"_meta/{medium}/{meta}"))
                for src_path, arcname in metas:
                    try:
                        content = src_path.read_bytes()  # small; snapshot while it is appended
                    except OSError:
                        continue
                    info = zipfile.ZipInfo(arcname, date_time=time.localtime()[:6])
                    info.compress_type = zipfile.ZIP_STORED
                    zf.writestr(info, content)
                    data = sink.take()
                    if data:
                        yield data
            yield sink.take()  # central directory

        return Response(
            generate(),
            mimetype="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{zip_name}"',
                "Cache-Control": "no-store",
            },
        )

    # ---------------------------------------------------------------- USB stick

    @app.get("/static/alerts.js")
    def alerts_js():
        """Storage alert banner shared by every page (static/alerts.js)."""
        resp = send_from_directory(Path(__file__).resolve().parent / "static", "alerts.js",
                                   mimetype="application/javascript", max_age=0)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/ble")
    def ble_page():
        """A copy of the Bluetooth page (device/ble/toggle.html, installed next to this package
        by install_ble.sh) to download or share. Web Bluetooth needs https or a local file, so
        it can't connect when opened from here over plain http; the page says so and offers the
        download. ?download=1 sends it as a file."""
        page = Path(__file__).resolve().parent.parent / "ble" / "toggle.html"
        if not page.is_file():
            return _json_error("Bluetooth page not installed (install.sh --no-ble?)", 404)
        resp = send_from_directory(page.parent, page.name, mimetype="text/html", max_age=0)
        if request.args.get("download"):
            resp.headers["Content-Disposition"] = 'attachment; filename="trellis-cam-bluetooth.html"'
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def _usb_call(method: str, **kwargs):
        fn = getattr(service, method, None)
        if not callable(fn):
            return _json_error("USB storage is not supported by this service", 404)
        try:
            result = fn(**kwargs)
        except ValueError as exc:
            return _json_error(str(exc), 400)
        except Exception as exc:
            app.logger.exception("%s failed", method)
            return _json_error(str(exc), 500)
        resp = jsonify(result)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/usb")
    def api_usb():
        """USB stick + SD state (the "storage" block of /api/status)."""
        st = service.status().get("storage")
        if st is None:
            return _json_error("USB storage is not supported by this service", 404)
        resp = jsonify(st)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/usb/eject")
    def api_usb_eject():
        """Waits for a capture in progress, syncs and unmounts the ACTIVE stick ("Safe to remove"),
        or the stick given as {"key": "<key from storage.usb.sticks>"}."""
        body = request.get_json(silent=True) or {}
        key = body.get("key") if isinstance(body, dict) else None
        if key is not None and (not isinstance(key, str) or not re.match(r"^[A-Za-z0-9_-]{1,64}$", key)):
            return _json_error("bad stick key", 400)
        return _usb_call("eject_usb", **({"key": key} if key else {}))

    @app.post("/api/usb/mount")
    def api_usb_mount():
        """Mount ejected sticks again without pulling them out."""
        return _usb_call("mount_usb")

    @app.route("/api/usb/migrate", methods=["GET", "POST"])
    def api_usb_migrate():
        """POST: start moving the photos from the SD card to the stick (copy, verify size +
        SHA-256, fsync, then delete from the SD card). GET: progress."""
        if request.method == "GET":
            return _usb_call("migration_status")
        return _usb_call("start_migration")

    # ---------------------------------------------------------------- live view

    @app.get("/live.mjpg")
    def live():
        camera = service.camera
        health = getattr(camera, "health", None)
        if callable(health):
            try:
                h = health()
            except Exception:
                h = {}
            if h.get("stuck_calls") or (h.get("live_stalled_s") or 0) > getattr(camera, "live_stall_s", 10):
                from .camera import CameraTimeout

                return _camera_503(CameraTimeout("live view"), "Live view failed")

        def generate():
            # Closing the generator (client disconnect -> WSGI close()) raises
            # GeneratorExit at the yield, which exits the camera's context manager.
            started = time.monotonic()
            with camera.live_stream() as frames:
                for frame in frames:
                    yield (
                        b"--" + MJPEG_BOUNDARY.encode() + b"\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(frame)).encode() + b"\r\n\r\n"
                        + frame + b"\r\n"
                    )
                    if time.monotonic() - started > LIVE_MAX_SECONDS:
                        break

        return Response(
            generate(),
            mimetype=f"multipart/x-mixed-replace; boundary={MJPEG_BOUNDARY}",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "Pragma": "no-cache",
                "X-Accel-Buffering": "no",
            },
            direct_passthrough=True,
        )

    from .camera import CameraBusy, CameraTimeout

    @app.errorhandler(CameraTimeout)
    @app.errorhandler(CameraBusy)
    def _camera_unavailable(e):
        # Any endpoint that lets a camera timeout escape answers 503 quickly instead of a 500.
        return _camera_503(e, "Camera error")

    @app.errorhandler(404)
    def _not_found(_e):
        if request.path.startswith("/api/"):
            return _json_error("Not found", 404)
        return Response("Not found", status=404, mimetype="text/plain")

    # ------------------------------------------------------------- automatic camera adjustment
    # (autoadjust.py; every change is logged to events.csv by the service)

    def _aa_call(fn, *args, **kw):
        try:
            out = fn(*args, **kw)
        except ValueError as exc:
            return _json_error(str(exc), 400)
        except Exception as exc:
            app.logger.exception("auto_adjust call failed")
            return _json_error(f"Auto-adjust failed: {exc}", 500)
        resp = jsonify(out)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/auto_adjust")
    def api_auto_adjust():
        """Modes, hints, recommendation, last patch reading, warnings, last daily run."""
        return _aa_call(service.auto_adjust_status)

    @app.post("/api/auto_adjust/roi")
    def api_auto_adjust_roi():
        """{"roi": [x0, y0, x1, y1] fractions of the live view} or {"roi": null} to clear."""
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or "roi" not in body:
            return _json_error('body must be {"roi": [x0, y0, x1, y1]} (fractions 0-1) or {"roi": null}', 400)
        return _aa_call(service.set_reference_roi, body["roi"])

    @app.get("/api/auto_adjust/patch")
    def api_auto_adjust_patch():
        """Live reference-patch reading on a fresh preview frame (nothing is saved)."""
        return _aa_call(service.patch_readout)

    @app.post("/api/auto_adjust/recalibrate")
    def api_auto_adjust_recalibrate():
        return _aa_call(service.recalibrate_now)

    @app.post("/api/auto_adjust/set_colour_lock")
    def api_auto_adjust_set_colour_lock():
        """One-tap "Set colour & lock". Body (optional): {"card": true} if a grey/white card is
        held in view, {"exposure": false} to lock only the colour."""
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        return _aa_call(service.set_colour_and_lock, card=bool(body.get("card")),
                        exposure=body.get("exposure", True) is not False)

    return app


def _make_thumb(src: Path, dst: Path, width: int) -> bool:
    """Generate a missing thumbnail on demand (e.g. for frames copied in by hand)."""
    try:
        from PIL import Image

        dst.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(src) as im:
            im.draft("RGB", (width, width))  # fast JPEG DCT downscale
            im = im.convert("RGB")
            im.thumbnail((width, width * 4))
            tmp = dst.with_suffix(".tmp")
            im.save(tmp, "JPEG", quality=80)
        os.replace(tmp, dst)
        return True
    except Exception:
        return False
