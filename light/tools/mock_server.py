"""Trellis-CAM Light mock server: the firmware's web pages + a fake JSON API on the desktop.

    python light/tools/mock_server.py [--port 8765] [--data DIR] [--state fresh|running|problems]

Open http://127.0.0.1:8765/ (the setup wizard opens first in the "fresh" state). Serves the SAME
files the firmware embeds (light/firmware/web/* + the Pi camera's trellis.css, cam.css, icons.svg,
favicon.svg) so the pages can be developed and screenshot-tested without the board or its Wi-Fi.
The live view is a synthetic MJPEG stream on the same port (/stream).

make_dataset() writes a small photo folder in exactly the layout and CSV format the firmware writes
on the microSD card (trellis-data/<camera_id>/...), used by tests/test_light_mock.py to check that
the desktop tools ingest Light data. Stdlib + Pillow only.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
LIGHT = HERE.parent
REPO = LIGHT.parent
WEB = LIGHT / "firmware" / "web"
PI_STATIC = REPO / "device" / "trellis_cam" / "static"

ASSETS = {
    "/": WEB / "index.html",
    "/index.html": WEB / "index.html",
    "/setup": WEB / "setup.html",
    "/static/light.css": WEB / "light.css",
    "/static/common.js": WEB / "common.js",
    "/static/app.js": WEB / "app.js",
    "/static/setup.js": WEB / "setup.js",
    "/static/trellis.css": PI_STATIC / "trellis.css",
    "/static/cam.css": PI_STATIC / "cam.css",
    "/static/icons.svg": PI_STATIC / "icons.svg",
    "/static/favicon.svg": PI_STATIC / "favicon.svg",
}
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "application/javascript",
        ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".json": "application/json", ".csv": "text/csv"}

# The firmware's CSV formats (src/logic/logic.cpp, pinned by test/test_logic): the Pi's headers.
CAPTURE_FIELDS = [
    "timestamp_utc", "timestamp_local", "file", "trigger", "exposure_time_us", "analogue_gain",
    "colour_gain_r", "colour_gain_b", "lens_position", "lux", "colour_temperature", "sensor_temperature",
    "clipped_high_pct", "storage", "volume_label", "volume_uuid", "migrated_utc", "wb_mode", "exposure_mode",
    "focus_mode", "patch_r", "patch_g", "patch_b", "patch_error_pct", "asshot_neutral_r", "asshot_neutral_b",
    "sharpness_drop_pct", "wb_referenced", "auto_adjust_changes"]
EVENT_FIELDS = ["timestamp_utc", "timestamp_local", "event", "details"]
SKIP_FIELDS = ["timestamp_utc", "timestamp_local", "reason", "brightness", "lux", "exposure_time_us", "analogue_gain"]
CAMERA_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.(jpg|json)$")


def _csv_field(v: str) -> str:
    v = "" if v is None else str(v)
    if any(c in v for c in ',"\r\n'):
        return '"' + v.replace('"', '""') + '"'
    return v


def _iso_local(ts: float, off_s: int) -> str:
    dt = datetime.fromtimestamp(ts, timezone(timedelta(seconds=off_s)))
    return dt.isoformat(timespec="seconds")


def _iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def capture_row(ts: float, off_s: int, rel: str, trigger: str, clipped: float, wb="auto", ae="auto") -> str:
    """One captures.csv line exactly as the firmware writes it (\\r\\n, Pi column order)."""
    cols = [""] * len(CAPTURE_FIELDS)
    cols[0], cols[1], cols[2], cols[3] = _iso_utc(ts), _iso_local(ts, off_s), rel, trigger
    cols[12] = f"{clipped:.3f}".rstrip("0").rstrip(".") if "." in f"{clipped:.3f}" else f"{clipped}"
    if cols[12].endswith("."):
        cols[12] += "0"
    cols[13], cols[17], cols[18], cols[19] = "sd", wb, ae, "manual"
    return ",".join(_csv_field(c) for c in cols) + "\r\n"


def event_row(ts: float, off_s: int, event: str, details: dict) -> str:
    return ",".join([_iso_utc(ts), _iso_local(ts, off_s), _csv_field(event), _csv_field(json.dumps(details))]) + "\r\n"


# ---------------------------------------------------------------------------- synthetic pictures

def _pil():
    from PIL import Image, ImageDraw, ImageFilter  # noqa: F401
    return Image, ImageDraw, ImageFilter


def plant_image(w: int, h: int, growth: float = 0.5, blur: float = 0.0, seed: int = 1, label: str = ""):
    """A seedling tray seen from above: brown soil cells with green rosettes of size ~growth."""
    Image, ImageDraw, ImageFilter = _pil()
    rnd = random.Random(seed)
    im = Image.new("RGB", (w, h), (92, 70, 48))
    d = ImageDraw.Draw(im)
    cols, rows = 6, 4
    cw, ch = w / cols, h / rows
    for r in range(rows):
        for c in range(cols):
            x0, y0 = c * cw + cw * 0.06, r * ch + ch * 0.06
            d.rectangle([x0, y0, x0 + cw * 0.88, y0 + ch * 0.88], fill=(70 + rnd.randint(-6, 6), 52, 36), outline=(40, 30, 22), width=max(1, w // 400))
            cx, cy = c * cw + cw / 2, r * ch + ch / 2
            rad = min(cw, ch) * 0.38 * max(0.05, min(1.0, growth + rnd.uniform(-0.1, 0.1)))
            for k in range(6):
                a = k * math.pi / 3 + rnd.uniform(0, 0.5)
                lx, ly = cx + math.cos(a) * rad * 0.55, cy + math.sin(a) * rad * 0.55
                d.ellipse([lx - rad * 0.5, ly - rad * 0.3, lx + rad * 0.5, ly + rad * 0.3], fill=(60 + rnd.randint(0, 30), 140 + rnd.randint(0, 40), 60))
    if label:
        d.rectangle([10, h - 40, 10 + 11 * len(label), h - 12], fill=(250, 250, 245))
        d.text((16, h - 36), label, fill=(20, 20, 20))
    if blur > 0:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    return im


def jpeg_bytes(im, quality=82) -> bytes:
    b = io.BytesIO()
    im.save(b, "JPEG", quality=quality)
    return b.getvalue()


# ---------------------------------------------------------------------------- dataset (firmware layout)

def host_from_id(camera_id: str) -> str:
    """The mDNS name (without .local), the same rule as tl::hostname_from_id in the firmware."""
    h = ""
    for c in camera_id.lower():
        if len(h) >= 32:
            break
        if not ("a" <= c <= "z" or "0" <= c <= "9"):
            c = "-"
        if c == "-" and (not h or h[-1] == "-"):
            continue
        h += c
    return h.rstrip("-") or "trellis-light"


def make_dataset(sd_root: Path, camera_id: str = "Trellis-LIGHT1", days: int = 2, per_day: int = 4,
                 off_s: int = -8 * 3600, start: datetime = None, size=(400, 300)) -> Path:
    """Write <sd_root>/trellis-data/<camera_id>/ like the firmware: day folders (local date) with
    <id>_YYYYMMDDTHHMMSSZ.jpg + .json sidecars, .thumbs/, captures.csv, events.csv, skipped.csv."""
    cam = Path(sd_root) / "trellis-data" / camera_id
    cam.mkdir(parents=True, exist_ok=True)
    start = start or datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)
    caps = io.StringIO()
    caps.write(",".join(CAPTURE_FIELDS) + "\r\n")
    evs = io.StringIO()
    evs.write(",".join(EVENT_FIELDS) + "\r\n")
    t0 = start.timestamp()
    evs.write(event_row(t0 - 60, off_s, "boot", {"reset_reason": "power_on", "version": "0.1.0", "boot": 1,
                                                  "time_source": "unset", "camera": "OV2640"}))
    evs.write(event_row(t0 - 30, off_s, "clock_set", {"source": "phone", "drift_seconds": 1.2}))
    evs.write(event_row(t0 - 10, off_s, "schedule_resumed", {"interval_seconds": 3600}))
    n = 0
    for day in range(days):
        for k in range(per_day):
            ts = t0 + day * 86400 + k * 3600
            local = datetime.fromtimestamp(ts, timezone(timedelta(seconds=off_s)))
            dname = local.strftime("%Y-%m-%d")
            stem = f"{camera_id}_{datetime.fromtimestamp(ts, timezone.utc):%Y%m%dT%H%M%SZ}"
            (cam / dname).mkdir(exist_ok=True)
            (cam / ".thumbs" / dname).mkdir(parents=True, exist_ok=True)
            im = plant_image(size[0], size[1], growth=0.2 + 0.1 * n, seed=n)
            (cam / dname / f"{stem}.jpg").write_bytes(jpeg_bytes(im))
            (cam / ".thumbs" / dname / f"{stem}.jpg").write_bytes(jpeg_bytes(im.resize((size[0] // 4, size[1] // 4))))
            side = {"camera_id": camera_id, "file": f"{stem}.jpg", "trigger": "schedule",
                    "timestamp_utc": _iso_utc(ts), "timestamp_local": _iso_local(ts, off_s), "timestamp_unix": int(ts),
                    "time_source": "phone", "ntp_synced": False, "timezone": "America/Los_Angeles",
                    "hostname": host_from_id(camera_id), "device": "Trellis-CAM Light", "software_version": "light-0.1.0",
                    "resolution": [size[0], size[1]], "settings": {"resolution": "UXGA", "jpeg_quality": 10},
                    "metadata": {"Sensor": "OV2640", "MeanBrightness": 96.5, "ClippedHighPct": 0.12,
                                 "ClippedLowPct": 0.4, "JpegBytes": 1234},
                    "raw_file": None, "storage": "sd", "volume": {"label": None, "uuid": None}}
            (cam / dname / f"{stem}.json").write_text(json.dumps(side, indent=2) + "\n", encoding="utf-8")
            caps.write(capture_row(ts, off_s, f"{dname}/{stem}.jpg", "schedule", 0.12))
            n += 1
    (cam / "captures.csv").write_bytes(caps.getvalue().encode("utf-8"))
    (cam / "events.csv").write_bytes(evs.getvalue().encode("utf-8"))
    ts = t0 + 86400 * days - 3600 * 6
    (cam / "skipped.csv").write_bytes((",".join(SKIP_FIELDS) + "\r\n" + ",".join(
        [_iso_utc(ts), _iso_local(ts, off_s), "brightness 3.1 < 10", "3.1", "", "", ""]) + "\r\n").encode("utf-8"))
    (Path(sd_root) / "TRELLIS_CAMERA.txt").write_text(
        "Trellis Cam photo card (Trellis-CAM Light). Photos: trellis-data/<camera_id>/YYYY-MM-DD/\n"
        f"camera_id={camera_id}\n", encoding="utf-8")
    return cam


# ---------------------------------------------------------------------------- fake device state

def default_config():
    return {
        "camera_id": "Trellis-LIGHT1",
        "schedule": {"enabled": False, "interval_seconds": 600, "active_hours": None,
                     "skip_dark": {"enabled": True, "min_brightness": 10.0}},
        "camera": {"resolution": "UXGA", "jpeg_quality": 10, "vflip": False, "hmirror": False, "brightness": 0,
                   "contrast": 0, "saturation": 0, "awb": True, "wb_mode": 0, "awb_gain": True, "aec": True,
                   "aec_value": 300, "ae_level": 0, "aec2": False, "agc": True, "agc_gain": 0, "gainceiling": 2,
                   "lenc": True, "settle_frames": 2, "flash_fill": False, "flash_duty": 30},
        "device": {"status_led": True},
        "network": {"ap_ssid": "", "ap_channel": 6, "ap_password_set": True, "sta_ssid": "", "sta_password_set": False},
        "time": {"tz_posix": "UTC0", "tz_name": ""},
        "setup_done": False,
    }


class Mock:
    def __init__(self, data_dir: Path, scenario: str = "fresh"):
        self.lock = threading.Lock()
        self.cfg = default_config()
        self.sd = Path(data_dir)
        self.boot = time.time()
        self.offset_s = 0.0  # camera clock = real time + offset
        self.time_source = "unset"
        self.photos_total = 0
        self.skipped = 0
        self.last = None
        self.events = []
        self.sd_present = True
        self.camera_ok = True
        if scenario == "fresh":
            self.offset_s = -(time.time() - 1735689600 + 3600)  # a 2024 clock until the phone sets it
        else:
            self.time_source = "phone"
            self.cfg["setup_done"] = True
            self.cfg["schedule"]["enabled"] = True
            self.cfg["time"] = {"tz_posix": "STD8DST,M3.2.0,M11.1.0", "tz_name": "America/Los_Angeles"}
            t = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(days=2, hours=6)
            make_dataset(self.sd, self.cfg["camera_id"], days=3, per_day=6, start=t)
            self.photos_total = 18
        if scenario == "problems":
            self.sd_present = False
            self.time_source = "estimated"

    @property
    def camdir(self) -> Path:
        return self.sd / "trellis-data" / self.cfg["camera_id"]

    def now(self) -> float:
        return time.time() + self.offset_s

    def tz_offset(self) -> int:
        return -8 * 3600 if self.cfg["time"]["tz_name"] else 0

    def log(self, event, details):
        ts = self.now()
        self.events.append({"timestamp_utc": _iso_utc(ts), "timestamp_local": _iso_local(ts, self.tz_offset()),
                            "event": event, "details": json.dumps(details)})

    def blocker(self):
        if not self.camera_ok:
            return "Camera not working: Camera not found (ESP_ERR_NOT_FOUND) - check the ribbon cable"
        if not self.sd_present:
            return "No microSD card - insert a FAT32 microSD card"
        if self.time_source == "unset":
            return "The camera clock is not set - open the page on your phone to set it"
        return ""

    def state(self):
        if not self.camera_ok:
            return "camera_error"
        if not self.cfg["schedule"]["enabled"]:
            return "paused"
        if not self.sd_present:
            return "no_card"
        if self.time_source == "unset":
            return "waiting_clock"
        return "running"

    def status(self):
        c = self.cfg
        now = self.now()
        off = self.tz_offset()
        iv = c["schedule"]["interval_seconds"]
        nxt = math.ceil(now / iv) * iv if self.state() == "running" else None
        free = 28500.0
        shots = 86400 / iv
        alerts = []
        if not self.sd_present:
            alerts.append({"level": "critical" if c["schedule"]["enabled"] else "warning", "code": "no_card",
                           "message": "No microSD card" + (" - no photos are being saved." if c["schedule"]["enabled"] else ".")})
        if self.time_source == "unset":
            alerts.append({"level": "warning", "code": "clock_unset", "message": "The camera clock is not set. Open this page on your phone to set it."})
        elif self.time_source == "estimated":
            alerts.append({"level": "warning", "code": "clock_estimated", "message": "The camera restarted after a power cut and guessed the time. Set the clock from this phone."})
        st = {
            "device": "Trellis-CAM Light", "version": "0.1.0", "build": "mock", "camera_id": c["camera_id"],
            "state": self.state(), "enabled": c["schedule"]["enabled"], "setup_done": c["setup_done"],
            "server_epoch_ms": int(now * 1000), "now_utc": _iso_utc(now), "now_local": _iso_local(now, off),
            "utc_offset_min": off // 60, "time_source": self.time_source,
            "time_valid": self.time_source in ("phone", "ntp"), "time_usable": self.time_source != "unset",
            "time_synced": False, "rtc_present": False, "tz_name": c["time"]["tz_name"], "tz_posix": c["time"]["tz_posix"],
            "interval_seconds": iv, "active_hours": c["schedule"]["active_hours"],
            "next_capture_utc": _iso_utc(nxt) if nxt else None,
            "photos_total": self.photos_total, "photos_boot": 3, "skipped_dark": self.skipped,
            "sd": {"mounted": self.sd_present, "card": "SD32G" if self.sd_present else "", "total_mb": 30436 if self.sd_present else 0,
                   "free_mb": free if self.sd_present else 0, "full": False, "write_error": False,
                   "error": "" if self.sd_present else "No microSD card"},
            "estimate": {"shots_per_day": round(shots, 1), "mb_per_day": round(shots * 0.256, 1), "photo_kb": 230,
                         "days_remaining": round((free - 20) / (shots * 0.256), 1) if self.sd_present else None},
            "camera": {"ok": self.camera_ok, "sensor": "OV2640", "pid": 0x26, "error": "", "failures": 0, "reinits": 0},
            "system": {"uptime_s": int(time.time() - self.boot), "heap_free": 182000, "heap_min": 160000,
                       "psram_size": 4192123, "psram_free": 2310000, "reset_reason": "power_on", "boot_count": 4, "chip": "ESP32-D0WD-V3"},
            "wifi": {"mode": "hotspot", "ap_ssid": c["network"]["ap_ssid"] or c["camera_id"], "ap_ip": "192.168.4.1",
                     "ap_clients": 1, "ap_channel": c["network"]["ap_channel"], "hostname": host_from_id(c["camera_id"]) + ".local",
                     "sta_ssid": c["network"]["sta_ssid"], "sta_connected": False, "fallback_reason": "", "password_source": "random"},
            "alerts": alerts,
        }
        if self.blocker():
            st["blocker"] = self.blocker()
        if nxt:
            st["next_capture_local"] = _iso_local(nxt, off)
        st["last_capture"] = self.last_capture()
        return st

    def last_capture(self):
        if self.last:
            return self.last
        files = sorted(self.camdir.glob("????-??-??/*.jpg")) if self.sd_present else []
        if not files:
            return None
        f = files[-1]
        side = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
        return {"file": f"{f.parent.name}/{f.name}", "timestamp_utc": side["timestamp_utc"],
                "timestamp_local": side["timestamp_local"], "trigger": side["trigger"], "skipped": False,
                "brightness": 96.5, "bytes": f.stat().st_size, "time_source": "phone", "width": 1600, "height": 1200, "ms": 2140}

    def apply_config(self, patch):
        """A subset of config_apply_json(): same validation messages for the common cases."""
        c = json.loads(json.dumps(self.cfg))
        if "schedule" in patch and "enabled" in (patch["schedule"] or {}):
            return None, "use /api/schedule to pause or resume"
        if "camera_id" in patch:
            if not isinstance(patch["camera_id"], str) or not CAMERA_ID_RE.match(patch["camera_id"]):
                return None, "camera_id: 1-32 letters, digits, '.', '_' or '-' (starting with a letter or digit)"
            c["camera_id"] = patch["camera_id"]
        s = patch.get("schedule") or {}
        if "interval_seconds" in s:
            iv = s["interval_seconds"]
            if not isinstance(iv, int) or isinstance(iv, bool) or not 30 <= iv <= 86400:
                return None, "schedule.interval_seconds must be a whole number 30..86400"
            c["schedule"]["interval_seconds"] = iv
        if "active_hours" in s:
            ah = s["active_hours"]
            if ah is not None and not (isinstance(ah, list) and len(ah) == 2 and all(re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", str(x)) for x in ah)):
                return None, 'schedule.active_hours must be null or ["HH:MM", "HH:MM"]'
            c["schedule"]["active_hours"] = ah
        if "skip_dark" in s:
            c["schedule"]["skip_dark"].update(s["skip_dark"])
        for k, v in (patch.get("camera") or {}).items():
            if k in c["camera"]:
                c["camera"][k] = v
        n = patch.get("network") or {}
        for k in ("ap_ssid", "ap_channel", "sta_ssid"):
            if k in n:
                c["network"][k] = n[k]
        if "ap_password" in n and not (8 <= len(n["ap_password"]) <= 63):
            return None, "network.ap_password must be 8-63 characters"
        if n.get("sta_password"):
            c["network"]["sta_password_set"] = True
        if "sta_ssid" in n and not n["sta_ssid"]:
            c["network"]["sta_password_set"] = False
        if "device" in patch:
            c["device"].update(patch["device"])
        changed = [k for k in ("camera_id", "schedule", "camera", "network", "device") if c[k] != self.cfg[k]]
        if "ap_password" in n:
            changed.append("network")
        self.cfg = c
        return c, ",".join(dict.fromkeys(changed))


# ---------------------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    mock: Mock = None
    server_version = "TrellisLightMock/0.1"

    def log_message(self, fmt, *args):  # quiet
        if os.environ.get("MOCK_VERBOSE"):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def _send(self, code, body: bytes, ctype: str, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode("utf-8"), "application/json")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            return None

    def do_GET(self):  # noqa: C901
        m = self.mock
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        if p == "/_phone":  # dev aid: the page in a 390 px wide frame (headless screenshots)
            u = (q.get("u") or ["/"])[0]
            if not u.startswith("/"):
                u = "/"
            html = ('<!DOCTYPE html><html><body style="margin:0;background:#888">'
                    '<iframe style="border:0;width:390px;height:100vh;display:block" src="%s"></iframe></body></html>'
                    % u.replace('"', "%22"))
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if p in ASSETS:
            f = ASSETS[p]
            return self._send(200, f.read_bytes(), MIME.get(f.suffix, "application/octet-stream"))
        with m.lock:
            if p == "/api/status":
                return self._json(m.status())
            if p == "/api/config":
                d = json.loads(json.dumps(m.cfg))
                d["limits"] = {"min_interval_seconds": 30}
                d["password_source"] = "random"
                return self._json(d)
            if p == "/api/focus":
                t = time.time()
                score = 180 + 160 * math.sin(t / 3.0) ** 2
                return self._json({"ok": True, "score": round(score, 1), "brightness": 104.2, "clipped_high_pct": 0.4,
                                   "clipped_low_pct": 1.1, "ms": 140})
            if p == "/api/days":
                if not m.sd_present:
                    return self._json({"days": [], "error": "No microSD card"})
                days = sorted((d.name for d in m.camdir.iterdir() if d.is_dir() and DAY_RE.match(d.name)), reverse=True) if m.camdir.exists() else []
                return self._json({"days": [{"day": d, "count": len(list((m.camdir / d).glob("*.jpg")))} for d in days]})
            if p == "/api/day":
                d = (q.get("d") or [""])[0]
                if not DAY_RE.match(d):
                    return self._json({"ok": False, "error": "d=YYYY-MM-DD required"}, 400)
                files = sorted(f.name for f in (m.camdir / d).glob("*.jpg")) if (m.camdir / d).exists() else []
                return self._json({"day": d, "files": files})
            if p == "/api/events":
                rows = []
                ev = m.camdir / "events.csv"
                if m.sd_present and ev.exists():
                    import csv
                    with open(ev, newline="", encoding="utf-8") as fh:
                        rows = list(csv.DictReader(fh))
                return self._json({"events": (rows + m.events)[-30:]})
            if p == "/api/wifi/scan":
                return self._json({"networks": [{"ssid": "LabNet", "rssi": -58, "secure": True},
                                                {"ssid": "Greenhouse-IoT", "rssi": -71, "secure": True}]})
        if p == "/api/snapshot.jpg":
            return self._send(200, _stream_frames()[0], "image/jpeg")
        if p == "/stream":
            return self._stream()
        if p.startswith("/photos/") or p.startswith("/thumbs/"):
            parts = p.split("/")
            if len(parts) != 4 or not DAY_RE.match(parts[2]) or not NAME_RE.match(parts[3]):
                return self._json({"ok": False, "error": "bad path"}, 400)
            base = m.camdir / (".thumbs" if parts[1] == "thumbs" else "") / parts[2] / parts[3]
            if not base.is_file():
                return self._json({"ok": False, "error": "not found"}, 404)
            return self._send(200, base.read_bytes(), MIME[base.suffix])
        if p.startswith("/files/"):
            name = p[7:]
            f = m.camdir / name
            if name not in ("captures.csv", "events.csv", "skipped.csv", "setup_report.json") or not f.is_file():
                return self._json({"ok": False, "error": "not found"}, 404)
            return self._send(200, f.read_bytes(), MIME[f.suffix],
                              {"Content-Disposition": f'attachment; filename="{m.cfg["camera_id"]}_{name}"'})
        if p in ("/generate_204", "/hotspot-detect.html"):
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()
            return
        self._json({"ok": False, "error": "not found"}, 404)

    def _stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace;boundary=trellislightframe")
        self.end_headers()
        frames = _stream_frames()
        try:
            for i in range(600):
                frame = frames[i % len(frames)]
                self.wfile.write(b"\r\n--trellislightframe\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(frame))
                self.wfile.write(frame)
                self.wfile.flush()
                time.sleep(0.25)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_POST(self):  # noqa: C901
        m = self.mock
        p = urlparse(self.path).path
        if p == "/api/ota":
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            return self._json({"ok": False, "error": "The mock server cannot install firmware."}, 400)
        body = self._body()
        if body is None:
            return self._json({"ok": False, "error": "JSON object expected"}, 400)
        with m.lock:
            if p == "/api/config":
                cfg, changed = m.apply_config(body)
                if cfg is None:
                    return self._json({"ok": False, "error": changed}, 400)
                if changed:
                    m.log("settings_changed", {"changed": changed})
                out = {"ok": True, "changed": changed, "config": cfg}
                if "network" in changed.split(","):
                    out["note"] = "Wi-Fi restarts in 2 s: reconnect your phone to the new hotspot name / password if you changed them."
                return self._json(out)
            if p == "/api/time":
                if not isinstance(body.get("epoch_ms"), (int, float)):
                    return self._json({"ok": False, "error": "epoch_ms (integer milliseconds) required"}, 400)
                if body.get("tz_posix"):
                    m.cfg["time"] = {"tz_posix": body["tz_posix"], "tz_name": body.get("tz_name", "")}
                drift = body["epoch_ms"] / 1000.0 - m.now()
                if body["epoch_ms"] < 1735689600000:
                    return self._json({"ok": False, "error": "Phone clock looks wrong; refusing to set."}, 400)
                if m.time_source == "phone" and abs(drift) <= 5:
                    return self._json({"ok": True, "set": False, "drift_seconds": round(drift, 3), "reason": "Clock already within tolerance."})
                if m.time_source == "phone" and drift < -5 and not body.get("confirm_backwards"):
                    return self._json({"ok": False, "set": False, "need_confirm": "backwards", "drift_seconds": round(drift, 3),
                                       "error": "This would set the camera clock back; confirm to set it."}, 409)
                m.offset_s = body["epoch_ms"] / 1000.0 - time.time()
                m.time_source = "phone"
                m.log("clock_set", {"source": "phone", "drift_seconds": round(drift, 3)})
                return self._json({"ok": True, "set": True, "drift_seconds": round(drift, 3), "time_source": "phone",
                                   "reason": f"Clock set from phone (was off by {drift:+.0f} s)."})
            if p == "/api/schedule":
                en = body.get("enabled")
                if not isinstance(en, bool):
                    return self._json({"ok": False, "error": "enabled: true or false required"}, 400)
                if en and m.blocker():
                    return self._json({"ok": False, "error": "Cannot start photos: " + m.blocker()}, 409)
                m.cfg["schedule"]["enabled"] = en
                m.log("schedule_resumed" if en else "schedule_paused", {"interval_seconds": m.cfg["schedule"]["interval_seconds"]})
                return self._json({"ok": True, "enabled": en})
            if p == "/api/capture":
                if m.blocker():
                    return self._json({"ok": False, "error": m.blocker()}, 409)
                ts = m.now()
                off = m.tz_offset()
                local = datetime.fromtimestamp(ts, timezone(timedelta(seconds=off)))
                day = local.strftime("%Y-%m-%d")
                stem = f"{m.cfg['camera_id']}_{datetime.fromtimestamp(ts, timezone.utc):%Y%m%dT%H%M%SZ}"
                (m.camdir / day).mkdir(parents=True, exist_ok=True)
                (m.camdir / ".thumbs" / day).mkdir(parents=True, exist_ok=True)
                im = plant_image(1600, 1200, 0.7, label=stem)
                data = jpeg_bytes(im, 85)
                (m.camdir / day / f"{stem}.jpg").write_bytes(data)
                (m.camdir / ".thumbs" / day / f"{stem}.jpg").write_bytes(jpeg_bytes(im.resize((400, 300))))
                (m.camdir / day / f"{stem}.json").write_text(json.dumps({"camera_id": m.cfg["camera_id"], "file": f"{stem}.jpg",
                    "trigger": "manual", "timestamp_utc": _iso_utc(ts), "timestamp_local": _iso_local(ts, off)}), encoding="utf-8")
                cap = m.camdir / "captures.csv"
                with open(cap, "ab") as fh:
                    if not cap.exists() or cap.stat().st_size == 0:
                        fh.write((",".join(CAPTURE_FIELDS) + "\r\n").encode())
                    fh.write(capture_row(ts, off, f"{day}/{stem}.jpg", "manual", 0.2).encode())
                m.photos_total += 1
                m.last = {"file": f"{day}/{stem}.jpg", "timestamp_utc": _iso_utc(ts), "timestamp_local": _iso_local(ts, off),
                          "trigger": "manual", "skipped": False, "brightness": 101.3, "bytes": len(data),
                          "time_source": m.time_source, "width": 1600, "height": 1200, "ms": 2210}
                return self._json({"ok": True, "file": f"{day}/{stem}.jpg", "timestamp_utc": _iso_utc(ts), "brightness": 101.3,
                                   "bytes": len(data), "width": 1600, "height": 1200, "ms": 2210})
            if p == "/api/storage/test":
                ok = m.sd_present
                return self._json({"ok": ok, "message": "Write test passed" if ok else "No microSD card", "mounted": ok,
                                   "card": "SD32G" if ok else "", "total_mb": 30436 if ok else 0, "free_mb": 28500 if ok else 0})
            if p == "/api/camera/lock":
                lock = bool(body.get("lock"))
                m.cfg["camera"].update({"aec": not lock, "agc": not lock, "awb": not lock})
                if lock:
                    m.cfg["camera"].update({"aec_value": 412, "agc_gain": 3})
                return self._json({"ok": True, "locked": lock, "aec_value": 412 if lock else 0, "agc_gain": 3 if lock else 0})
            if p == "/api/setup/report":
                body["device"] = "Trellis-CAM Light"
                if m.sd_present:
                    m.camdir.mkdir(parents=True, exist_ok=True)
                    (m.camdir / "setup_report.json").write_text(json.dumps(body, indent=2), encoding="utf-8")
                m.cfg["setup_done"] = True
                m.log("setup_complete", {"report_saved": m.sd_present})
                return self._json({"ok": True, "saved": m.sd_present})
            if p == "/api/restart":
                return self._json({"ok": True})
        self._json({"ok": False, "error": "not found"}, 404)


_FRAMES = []


def _stream_frames():
    """A short focus sweep (sharp -> blurred -> sharp), rendered once."""
    if not _FRAMES:
        for k in range(12):
            _FRAMES.append(jpeg_bytes(plant_image(640, 480, 0.6, blur=abs(math.sin(k * math.pi / 12)) * 3), 70))
    return _FRAMES


def make_server(port: int, data_dir: Path, scenario: str = "fresh", host: str = "127.0.0.1"):
    mock = Mock(data_dir, scenario)
    handler = type("BoundHandler", (Handler,), {"mock": mock})
    srv = ThreadingHTTPServer((host, port), handler)
    srv.daemon_threads = True
    return srv, mock


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--data", type=Path, default=None, help="fake microSD card folder (default: a temp folder)")
    ap.add_argument("--state", choices=("fresh", "running", "problems"), default="fresh")
    a = ap.parse_args(argv)
    tmp = None
    data = a.data
    if data is None:
        tmp = tempfile.mkdtemp(prefix="trellis-light-mock-")
        data = Path(tmp)
    srv, _ = make_server(a.port, data, a.state)
    print(f"Trellis-CAM Light mock ({a.state}) on http://127.0.0.1:{a.port}/  (fake card: {data})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
