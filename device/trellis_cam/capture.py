"""Capture service: wall-clock aligned scheduler, storage layout, metadata, config updates.

Storage layout (the desktop renderer relies on it)::

    <data_dir>/YYYY-MM-DD/<camera_id>_YYYYMMDDTHHMMSSZ.jpg     (folder = local date, name = UTC)
    <data_dir>/YYYY-MM-DD/<camera_id>_YYYYMMDDTHHMMSSZ.json    (sidecar)
    <data_dir>/.thumbs/YYYY-MM-DD/<camera_id>_YYYYMMDDTHHMMSSZ.jpg
    <data_dir>/captures.csv
    <data_dir>/skipped.csv      (scheduled slots skipped because the scene was dark)
    <data_dir>/events.csv       (calibrations, settings changes, pause/resume, clock sets, restarts)

With ``storage.usb.enabled`` the same layout lives on the USB stick at
``<mount_point>/trellis-data/<camera_id>/`` and is used whenever the stick is mounted and
writable; ``data_dir`` (SD card) is the fallback. Each medium keeps its own CSVs next to its
photos; "Move photos from SD to USB" (migrate_to_usb) moves photos + their CSV rows.
"""

from __future__ import annotations

import copy
import csv
import json
import logging
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import __version__
from . import config as config_mod
from . import usb_storage
from . import autoadjust
from .camera import MAX_AVERAGE_FRAMES, CaptureAborted, averaging_peak_mb, normalize_parts

log = logging.getLogger(__name__)

CSV_FIELDS = [
    "timestamp_utc",
    "timestamp_local",
    "file",
    "trigger",
    "exposure_time_us",
    "analogue_gain",
    "colour_gain_r",
    "colour_gain_b",
    "lens_position",
    "lux",
    "colour_temperature",
    "sensor_temperature",
    # appended later; an existing captures.csv with the older header keeps its own columns
    "clipped_high_pct",
    # USB storage: medium + volume the photo was WRITTEN to at capture time, and when it was
    # moved from the SD card to the USB stick (empty if never moved).
    "storage",
    "volume_label",
    "volume_uuid",
    "migrated_utc",
    # automatic camera-setting adjustment (autoadjust.CSV_FIELDS): modes, reference patch,
    # as-shot neutral, sharpness drop, how the WB lock was made, settings changed after the frame
    *autoadjust.CSV_FIELDS,
]

EVENT_CSV_FIELDS = ["timestamp_utc", "timestamp_local", "event", "details"]

# Exposure check (computed on a <= STATS_WIDTH px nearest-neighbour subsample of each frame).
STATS_WIDTH = 320
HIST_BINS = 64
CLIP_HIGH = 250  # a pixel is clipped high if ANY channel >= this
CLIP_LOW = 5  # a pixel is clipped low (crushed black) if ALL channels <= this
CLIP_WARN_HIGH_PCT = 1.0
CLIP_WARN_LOW_PCT = 5.0

# Config sections that /api/config/export carries from one camera to another.
EXPORT_SECTIONS = ("camera", "schedule")
RTC_DEVICE = "/dev/rtc0"

DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
CAMERA_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
THUMBS_DIR = ".thumbs"
MIN_INTERVAL_S = 10
LATE_SLOT_TOLERANCE_S = 60  # a slot missed by more than this (e.g. clock jump) is skipped

# Boards with less RAM than this (MemTotal, MiB) count as "< 1 GB": the 512 MB Pi Zero 2 W
# reports ~420 MiB; a 1 GB Pi 5 / Pi 4 reports ~900-1000 MiB (firmware reservations), so the
# threshold sits well between them.
SMALL_BOARD_MEM_MB = 700
SMALL_BOARD_MAX_FRAMES = 4  # averaging cap on small boards (RAM + ~0.4 s per frame on a Zero 2 W)
RAW_BYTES_PER_PIXEL = 2.0  # DNG from the 16-bit raw buffer: ~24 MB at 4608x2592 / 4056x3040
AA_STATE_NAME = ".auto_adjust_state.json"  # in data_dir (SD card)
TMP_RAW_NAME = ".capture-tmp.dng"  # must end in .dng (the DNG writer appends .dng otherwise)
USB_POLL_S = 5.0  # USB stick state is re-probed this often (also by the usb-monitor thread)
USB_MOUNT_RETRY_S = 30.0  # min. seconds between mount / cleanup attempts of the root helper
MIGRATE_BATCH = 25  # photos per CSV commit while moving photos from the SD card to the stick
CSV_REL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}/[A-Za-z0-9][A-Za-z0-9_.-]{0,200}\.jpg$")

EXPOSURE_MODES = ("auto", "manual")
WB_MODES = ("auto", "manual")
FOCUS_MODES = ("auto", "continuous", "manual")


# ---------------------------------------------------------------------------
# time helpers (module level so they can be unit tested)


def next_slot(now: float, interval: float) -> float:
    """First wall-clock aligned slot at or after ``now`` (epoch seconds)."""
    return math.ceil(now / interval) * interval


def _parse_hhmm(s: str) -> tuple:
    m = HHMM_RE.match(str(s).strip())
    if not m:
        raise ValueError(f"invalid time {s!r}, expected HH:MM")
    return int(m.group(1)), int(m.group(2))


def in_active_hours(dt_local: datetime, active_hours) -> bool:
    """True if local time ``dt_local`` is inside ``[start, end)``; the window may wrap midnight."""
    if not active_hours:
        return True
    sh, sm = _parse_hhmm(active_hours[0])
    eh, em = _parse_hhmm(active_hours[1])
    start, end = sh * 60 + sm, eh * 60 + em
    if start == end:
        return True
    m = dt_local.hour * 60 + dt_local.minute + dt_local.second / 60.0 + dt_local.microsecond / 6e7
    if start < end:
        return start <= m < end
    return m >= start or m < end


def next_capture_time(now: float, interval: float, active_hours=None):
    """Next aligned slot at/after ``now`` that falls inside the active hours (None if none found)."""
    t = next_slot(now, interval)
    if not active_hours:
        return t
    sh, sm = _parse_hhmm(active_hours[0])
    for _ in range(1000):
        local = datetime.fromtimestamp(t)
        if in_active_hours(local, active_hours):
            return t
        start = local.replace(hour=sh, minute=sm, second=0, microsecond=0)
        if start <= local:
            start += timedelta(days=1)
        t = next_slot(max(start.timestamp(), t + 1e-6), interval)
    return None


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# validation


def _num(path: str, value, *, integer: bool = False, minimum=None, maximum=None):
    if isinstance(value, bool):
        raise ValueError(f"{path} must be a number, got {value!r}")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError(f"{path} must be a number, got {value!r}") from None
    if not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f"{path} must be a number, got {value!r}")
    if integer:
        if float(value) != int(value):
            raise ValueError(f"{path} must be a whole number, got {value!r}")
        value = int(value)
    if minimum is not None and value < minimum:
        raise ValueError(f"{path} must be >= {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{path} must be <= {maximum}, got {value}")
    return value


def _bool(path: str, value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("true", "false", "on", "off", "yes", "no", "1", "0"):
        return value.strip().lower() in ("true", "on", "yes", "1")
    raise ValueError(f"{path} must be true or false, got {value!r}")


def _choice(path: str, value, allowed) -> str:
    if value not in allowed:
        raise ValueError(f"{path} must be one of {', '.join(allowed)}; got {value!r}")
    return value


def _pair(path: str, value, *, integer: bool = False, minimum=None, maximum=None) -> list:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{path} must be a list of two numbers, got {value!r}")
    return [_num(f"{path}[{i}]", v, integer=integer, minimum=minimum, maximum=maximum) for i, v in enumerate(value)]


def _check_known_keys(patch: dict, reference: dict, prefix: str = "") -> None:
    for key, value in patch.items():
        path = f"{prefix}{key}"
        if key not in reference:
            raise ValueError(f"unknown setting '{path}'")
        if isinstance(reference[key], dict):
            if not isinstance(value, dict):
                raise ValueError(f"setting '{path}' must be a mapping")
            _check_known_keys(value, reference[key], path + ".")


def raw_size_mb(resolution) -> float:
    """Estimated size of one DNG (MB) for a capture resolution [w, h] (full sensor readout)."""
    try:
        w, h = int(resolution[0]), int(resolution[1])
    except (TypeError, ValueError, IndexError):
        w, h = 4608, 2592
    return round(w * h * RAW_BYTES_PER_PIXEL / 1e6, 1)


def effective_frames(requested: int, mem_mb=None):
    """(frames to grab, warning or None): caps averaging on boards with < 1 GB RAM."""
    n = max(1, min(int(requested), MAX_AVERAGE_FRAMES))
    if mem_mb is not None and mem_mb < SMALL_BOARD_MEM_MB and n > SMALL_BOARD_MAX_FRAMES:
        return SMALL_BOARD_MAX_FRAMES, (f"averaging capped at {SMALL_BOARD_MAX_FRAMES} frames (requested {n}): "
                                        f"this board has only {mem_mb:.0f} MB RAM")
    return n, None


def validate_config(cfg: dict, mem_mb=None) -> dict:
    """Validate and normalize a full config. Returns a new dict; raises ValueError.

    ``mem_mb`` (MemTotal of this board, see config.mem_total_mb) enables the RAM-dependent
    checks: RAW capture is refused on boards with < 1 GB RAM."""
    c = copy.deepcopy(cfg)

    cid = c.get("camera_id")
    if not isinstance(cid, str) or not CAMERA_ID_RE.match(cid):
        raise ValueError("camera_id must be 1-64 characters of letters, digits, '.', '_' or '-' "
                         f"(it is used in file names); got {cid!r}")
    if not isinstance(c.get("data_dir"), str) or not c["data_dir"].strip():
        raise ValueError("data_dir must be a non-empty path")

    s = c["schedule"]
    s["enabled"] = _bool("schedule.enabled", s.get("enabled"))
    s["interval_seconds"] = _num("schedule.interval_seconds", s.get("interval_seconds"), minimum=MIN_INTERVAL_S)
    if float(s["interval_seconds"]).is_integer():
        s["interval_seconds"] = int(s["interval_seconds"])
    ah = s.get("active_hours")
    if ah in (None, "", [], ()):
        s["active_hours"] = None
    else:
        if isinstance(ah, str) and "-" in ah:
            ah = [p.strip() for p in ah.split("-", 1)]
        if not isinstance(ah, (list, tuple)) or len(ah) != 2:
            raise ValueError('schedule.active_hours must be null or a pair ["HH:MM", "HH:MM"]')
        norm = []
        for v in ah:
            h, m = _parse_hhmm(v) if HHMM_RE.match(str(v).strip()) else (None, None)
            if h is None:
                raise ValueError(f"schedule.active_hours: invalid time {v!r}, expected HH:MM")
            norm.append(f"{h:02d}:{m:02d}")
        s["active_hours"] = norm
    sd = s["skip_dark"]
    sd["enabled"] = _bool("schedule.skip_dark.enabled", sd.get("enabled"))
    sd["min_brightness"] = float(_num("schedule.skip_dark.min_brightness", sd.get("min_brightness"),
                                      minimum=0, maximum=255))
    sd["min_lux"] = float(_num("schedule.skip_dark.min_lux", sd.get("min_lux"), minimum=0, maximum=100000))

    cam = c["camera"]
    cam["resolution"] = _pair("camera.resolution", cam.get("resolution"), integer=True, minimum=64, maximum=16384)
    cam["jpeg_quality"] = _num("camera.jpeg_quality", cam.get("jpeg_quality"), integer=True, minimum=1, maximum=100)
    cam["hflip"] = _bool("camera.hflip", cam.get("hflip"))
    cam["vflip"] = _bool("camera.vflip", cam.get("vflip"))
    exp = cam["exposure"]
    exp["mode"] = _choice("camera.exposure.mode", exp.get("mode"), EXPOSURE_MODES)
    exp["exposure_time_us"] = _num("camera.exposure.exposure_time_us", exp.get("exposure_time_us"),
                                   integer=True, minimum=1, maximum=120_000_000)
    exp["analogue_gain"] = float(_num("camera.exposure.analogue_gain", exp.get("analogue_gain"),
                                      minimum=1.0, maximum=64.0))
    wb = cam["white_balance"]
    wb["mode"] = _choice("camera.white_balance.mode", wb.get("mode"), WB_MODES)
    wb["colour_gains"] = [float(g) for g in _pair("camera.white_balance.colour_gains", wb.get("colour_gains"),
                                                  minimum=0.0, maximum=32.0)]
    if min(wb["colour_gains"]) <= 0:
        raise ValueError("camera.white_balance.colour_gains must be > 0")
    focus = cam["focus"]
    focus["mode"] = _choice("camera.focus.mode", focus.get("mode"), FOCUS_MODES)
    focus["lens_position"] = float(_num("camera.focus.lens_position", focus.get("lens_position"),
                                        minimum=0.0, maximum=32.0))
    cam["auto_adjust"] = autoadjust.validate(cam.get("auto_adjust"))
    avg = cam.get("averaging")
    if not isinstance(avg, dict):
        raise ValueError("camera.averaging must be a mapping like {frames: 4}")
    try:
        avg["frames"] = _num("camera.averaging.frames", avg.get("frames"), integer=True,
                             minimum=1, maximum=MAX_AVERAGE_FRAMES)
    except ValueError as e:
        raise ValueError(f"{e} (number of frames to average: 1 = off, up to {MAX_AVERAGE_FRAMES}; "
                         "4-8 recommended)") from None
    raw = cam.get("raw")
    if not isinstance(raw, dict):
        raise ValueError("camera.raw must be a mapping like {enabled: false, every_n: 1}")
    raw["enabled"] = _bool("camera.raw.enabled", raw.get("enabled"))
    raw["every_n"] = _num("camera.raw.every_n", raw.get("every_n"), integer=True, minimum=1, maximum=10000)
    if raw["enabled"] and mem_mb is not None and mem_mb < SMALL_BOARD_MEM_MB:
        raise ValueError(f"camera.raw.enabled: RAW (DNG) capture needs a board with at least 1 GB RAM "
                         f"(this one has {mem_mb:.0f} MB); the extra raw buffers do not fit next to "
                         "the 12 MP image on a Pi Zero 2 W")

    st = c["storage"]
    st["min_free_mb"] = _num("storage.min_free_mb", st.get("min_free_mb"), minimum=0)
    st["raw_reserve_mb"] = _num("storage.raw_reserve_mb", st.get("raw_reserve_mb"), minimum=0)
    usb_storage.validate_usb_config(st.get("usb"), _bool, _choice)
    st["usb"]["sd_reserve_mb"] = _num("storage.usb.sd_reserve_mb", st["usb"].get("sd_reserve_mb"), minimum=0)
    st["thumbnail_width"] = _num("storage.thumbnail_width", st.get("thumbnail_width"), integer=True,
                                 minimum=32, maximum=4096)

    live = c["live"]
    live["width"] = _num("live.width", live.get("width"), integer=True, minimum=64, maximum=4096)
    live["height"] = _num("live.height", live.get("height"), integer=True, minimum=64, maximum=4096)

    web = c["web"]
    if not isinstance(web.get("host"), str):
        raise ValueError("web.host must be a string")
    web["port"] = _num("web.port", web.get("port"), integer=True, minimum=1, maximum=65535)

    # Setup-wizard keys: also validated here so a direct /api/config post can't store junk.
    if "setup_completed" in c and not isinstance(c["setup_completed"], bool):
        raise ValueError("setup_completed must be true or false")
    if c.get("tray_roi") not in (None, [], {}):
        from .setup_wizard import validate_tray_roi  # lazy: setup_wizard imports flask
        c["tray_roi"] = validate_tray_roi(c["tray_roi"])
    return c


# ---------------------------------------------------------------------------
# misc helpers


_ntp_cache = {"t": 0.0, "value": None}


def ntp_synchronized():
    """True/False from systemd-timedated, None if unavailable (e.g. Windows). Cached 30 s."""
    now = time.monotonic()
    if _ntp_cache["t"] and now - _ntp_cache["t"] < 30:
        return _ntp_cache["value"]
    value = None
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                             capture_output=True, text=True, timeout=3)
        if out.returncode == 0:
            v = out.stdout.strip().lower()
            value = True if v == "yes" else False if v == "no" else None
    except (OSError, subprocess.SubprocessError):
        value = None
    _ntp_cache.update(t=now, value=value)
    return value


def mem_total_mb():
    """This board's RAM in MiB (None off-Linux). Module-level so tests can patch it."""
    return config_mod.mem_total_mb()


def _disk_free_mb(path: Path):
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return round(shutil.disk_usage(str(p)).free / (1024 * 1024), 1)
    except OSError:
        return None


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())  # durable across power cuts, not just atomic
    os.replace(tmp, path)


def image_brightness(image) -> float:
    """Mean luma (0-255) of a PIL image, computed on a small copy."""
    from PIL import ImageStat

    small = image.copy()
    small.thumbnail((160, 160))
    return round(ImageStat.Stat(small.convert("L")).mean[0], 2)


def dark_reason(brightness, lux, skip_cfg: dict):
    """Return a reason string if the frame should be skipped as dark, else None."""
    if not skip_cfg.get("enabled"):
        return None
    if brightness is not None and brightness < skip_cfg["min_brightness"]:
        return f"brightness {brightness:.1f} < {skip_cfg['min_brightness']:g}"
    if isinstance(lux, (int, float)) and lux < skip_cfg["min_lux"]:
        return f"lux {lux:.2f} < {skip_cfg['min_lux']:g}"
    return None


SKIP_CSV_FIELDS = ["timestamp_utc", "timestamp_local", "reason", "brightness", "lux",
                   "exposure_time_us", "analogue_gain"]


def exposure_stats(image) -> dict:
    """64-bin luma histogram (percent of pixels per bin) and clipping percentages.

    Uses a nearest-neighbour subsample <= STATS_WIDTH px wide: cheap on a Pi Zero, and unlike
    an averaging downscale it keeps real pixel values, so the clipped fractions are unbiased
    estimates for the full frame."""
    import numpy as np
    from PIL import Image

    img = image if image.mode == "RGB" else image.convert("RGB")
    if img.width > STATS_WIDTH:
        img = img.resize((STATS_WIDTH, max(1, round(img.height * STATS_WIDTH / img.width))), Image.NEAREST)
    a = np.asarray(img)
    n = max(1, a.shape[0] * a.shape[1])
    luma = a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
    hist, _ = np.histogram(luma, bins=HIST_BINS, range=(0.0, 256.0))
    high = np.count_nonzero(a.max(axis=2) >= CLIP_HIGH)
    low = np.count_nonzero(a.max(axis=2) <= CLIP_LOW)
    return {
        "Histogram": [round(float(v) * 100.0 / n, 2) for v in hist],
        "ClippedHighPct": round(high * 100.0 / n, 3),
        "ClippedLowPct": round(low * 100.0 / n, 3),
    }


def exposure_warning(stats: dict):
    """Human-readable exposure warning for exposure_stats() output (None if fine)."""
    hi, lo = stats.get("ClippedHighPct"), stats.get("ClippedLowPct")
    if isinstance(hi, (int, float)) and hi > CLIP_WARN_HIGH_PCT:
        return f"Highlights clipped ({hi:.1f}% of pixels) - lower the exposure"
    if isinstance(lo, (int, float)) and lo > CLIP_WARN_LOW_PCT:
        return f"Shadows clipped ({lo:.1f}% of pixels black) - raise the exposure or add light"
    return None


_csv_header_warned = set()


def _csv_fieldnames(path: Path, default: list) -> tuple:
    """(fieldnames, write_header). An existing CSV keeps its own header (append-only files:
    columns are never reordered and new columns only go into new files)."""
    try:
        if path.exists() and path.stat().st_size > 0:
            with open(path, "r", newline="", encoding="utf-8") as f:
                header = next(csv.reader(f), None)
            if header:
                if header != list(default) and str(path) not in _csv_header_warned:
                    _csv_header_warned.add(str(path))
                    log.info("%s has an older header; appending its %d columns only (new columns go "
                             "into a fresh file after it is renamed/archived)", path.name, len(header))
                return header, False
    except (OSError, csv.Error, UnicodeDecodeError):
        pass
    return list(default), True


def config_diff(old, new, prefix: str = "") -> dict:
    """{"a.b.c": [old, new]} for every changed leaf (lists compared as a whole)."""
    out = {}
    keys = list(old.keys()) + [k for k in new.keys() if k not in old]
    for k in keys:
        a, b = old.get(k), new.get(k)
        path = f"{prefix}{k}"
        if isinstance(a, dict) and isinstance(b, dict):
            out.update(config_diff(a, b, path + "."))
        elif a != b:
            out[path] = [a, b]
    return out


_tz_cache = {"t": 0.0, "value": None}


def system_timezone() -> str:
    """IANA time zone name of the Pi (e.g. Europe/Berlin), falling back to the abbreviation."""
    now = time.monotonic()
    if _tz_cache["t"] and now - _tz_cache["t"] < 300:
        return _tz_cache["value"]
    name = None
    try:
        with open("/etc/timezone", "r", encoding="utf-8") as f:
            name = f.read().strip() or None
    except OSError:
        pass
    if not name:
        try:
            link = os.readlink("/etc/localtime")
            if "zoneinfo/" in link:
                name = link.split("zoneinfo/", 1)[1]
        except (OSError, AttributeError, NotImplementedError):
            pass
    if not name:
        name = time.strftime("%Z") or None
    _tz_cache.update(t=now, value=name)
    return name


def utc_offset_str(ts=None) -> str:
    off = datetime.fromtimestamp(time.time() if ts is None else ts).astimezone().utcoffset()
    minutes = int(off.total_seconds() // 60) if off is not None else 0
    sign = "+" if minutes >= 0 else "-"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def active_fraction(active_hours) -> float:
    """Fraction of the day inside the active-hours window (1.0 = always)."""
    if not active_hours:
        return 1.0
    try:
        sh, sm = _parse_hhmm(active_hours[0])
        eh, em = _parse_hhmm(active_hours[1])
    except (ValueError, IndexError, TypeError):
        return 1.0
    minutes = (eh * 60 + em - sh * 60 - sm) % 1440
    return 1.0 if minutes == 0 else minutes / 1440.0


def storage_estimate(cfg: dict, free_mb=None, jpeg_mb=None, min_free_mb=None) -> dict:
    """Upper-bound disk use per day (no dark skips assumed, RAW included when enabled) and days
    until the free-space floor (``min_free_mb``, default storage.min_free_mb) is reached.
    ``jpeg_mb``: size of a recent JPEG (default: ~0.4 bytes/pixel at quality ~93)."""
    sched, cam = cfg["schedule"], cfg["camera"]
    shots = 86400.0 * active_fraction(sched.get("active_hours")) / max(1.0, float(sched["interval_seconds"]))
    w, h = cam["resolution"]
    if not isinstance(jpeg_mb, (int, float)) or jpeg_mb <= 0:
        jpeg_mb = w * h * 0.4 / 1e6
    per_shot = jpeg_mb + 0.05  # + thumbnail and sidecar
    raw_mb = raw_size_mb(cam["resolution"]) if cam["raw"]["enabled"] else 0.0
    raw_per_day = shots * raw_mb / max(1, int(cam["raw"]["every_n"])) if raw_mb else 0.0
    per_day = shots * per_shot + raw_per_day
    out = {"shots_per_day": round(shots, 1), "jpeg_mb": round(jpeg_mb, 2), "raw_mb": raw_mb,
           "mb_per_day": round(per_day, 1), "raw_mb_per_day": round(raw_per_day, 1), "days_remaining": None}
    if isinstance(free_mb, (int, float)) and per_day > 0:
        floor = cfg["storage"]["min_free_mb"] if min_free_mb is None else min_free_mb
        usable = max(0.0, free_mb - float(floor))
        out["days_remaining"] = round(usable / per_day, 1)
    return out


def _first(md: dict, key: str, index=None):
    v = md.get(key)
    if v is None:
        return ""
    if index is not None:
        try:
            return v[index]
        except (IndexError, TypeError, KeyError):
            return ""
    return v


# ---------------------------------------------------------------------------
# service


class CaptureService:
    def __init__(self, config_path: Path, camera, mock: bool = False):
        self.config_path = Path(config_path)
        self.camera = camera
        self.mock = bool(mock)
        loaded = config_mod.load(self.config_path)
        try:
            self._cfg = validate_config(loaded)
        except ValueError as e:
            raise ValueError(f"invalid configuration in {self.config_path}: {e}") from None
        mem = mem_total_mb()
        if self._cfg["camera"]["raw"]["enabled"] and mem is not None and mem < SMALL_BOARD_MEM_MB:
            # Don't refuse to start a running timelapse over this: switch RAW off and say why.
            log.error("camera.raw.enabled is set but this board has only %.0f MB RAM; RAW (DNG) capture "
                      "needs >= 1 GB - disabled", mem)
            self._cfg["camera"]["raw"]["enabled"] = False
        if not self.config_path.exists():
            config_mod.save(self.config_path, self._cfg)

        self._cfg_lock = threading.RLock()  # protects self._cfg
        self._update_lock = threading.Lock()  # serializes update_config / calibrate
        self._capture_lock = threading.Lock()  # serializes captures
        self._state_lock = threading.Lock()  # protects counters / last capture / error
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._next = None
        self._error = None
        self._last_frame_ts = None
        self._last_light = None  # {"timestamp_utc", "brightness", "lux"} of the latest frame
        self._last_skip = None
        self._skipped_dark = 0
        self._hostname = socket.gethostname()
        self._events_lock = threading.Lock()
        self._since_raw = None  # kept captures since the last DNG (None = next kept one gets a DNG)
        self._raw_count = 0  # DNGs written since start
        self._averaging_warned = False

        # USB-stick storage state (see usb_storage.py)
        self._csv_lock = threading.RLock()  # captures.csv appends vs. migration merges
        self._usb_refresh_lock = threading.RLock()
        self._usb = {"enabled": False, "usable": False, "reason": "disabled"}
        self._usb_checked = 0.0  # monotonic time of the last probe
        self._usb_was_usable = None  # None = not probed yet
        self._usb_mount_key = None  # (device, uuid) of the mount the write test ran on
        self._usb_write = None  # (ok, message) of that write test
        self._usb_io_error = None  # I/O error while capturing to the current mount
        self._usb_ejected = None  # {"device", "label", "utc"} after a safe eject, until the stick is pulled
        self._usb_ejecting = False
        self._usb_marker = None
        self._usb_mount_try = 0.0
        self._usb_thread = None
        self._skipped_no_storage = 0
        self._counts_cache = {}  # medium -> (monotonic t, photo count)
        self._mig_lock = threading.Lock()
        self._mig_cancel = threading.Event()
        self._mig_thread = None
        self._mig = {"running": False, "total": 0, "done": 0, "failed": 0, "bytes": 0, "error": None,
                     "started_utc": None, "finished_utc": None, "cancelled": False}

        self.data_dir.mkdir(parents=True, exist_ok=True)
        if self._cfg["storage"]["usb"]["enabled"]:
            self._refresh_usb(self._cfg)
        self.camera.configure(self._cfg["camera"], self._cfg["live"])
        self._count, self._last = self._scan_existing()

        # Automatic camera-setting adjustment (autoadjust.py). Its small state (last daily run,
        # focus reference, how the WB lock was made) survives restarts in AA_STATE_NAME.
        self._aa_lock = threading.RLock()
        self._aa = autoadjust.AutoAdjuster(self._cfg["camera"]["auto_adjust"], af_capable=self._af_capable(),
                                           state=self._load_aa_state())
        self._aa_last_daily = None  # {"timestamp_utc", "parts", "ok", "error"}
        overrides = self._aa.camera_overrides(self._cfg["camera"])
        if overrides:  # e.g. white_balance 'auto' with a manual camera.white_balance in the file
            try:
                self._apply_config({"camera": overrides}, event="auto_adjust",
                                   details={"reason": "camera settings required by camera.auto_adjust modes"})
            except Exception:
                log.exception("applying auto_adjust mode overrides failed")

    # -- properties -----------------------------------------------------------
    @property
    def cfg(self) -> dict:
        with self._cfg_lock:
            return copy.deepcopy(self._cfg)

    @property
    def data_dir(self) -> Path:
        """The SD-card data directory (config ``data_dir``). See active_dir / storage_roots for USB."""
        with self._cfg_lock:
            return config_mod.data_dir(self._cfg)

    @property
    def active_dir(self) -> Path:
        """Where captures and events go right now: the USB stick's folder when it is usable,
        else data_dir (also with fallback "skip": events and skip rows still go to the SD card)."""
        cfg = self.cfg
        usb = self._usb_state(cfg)
        return self._dir_for("usb" if usb.get("usable") else "sd", cfg)

    def _dir_for(self, medium: str, cfg=None) -> Path:
        cfg = cfg or self.cfg
        if medium == "usb":
            return Path(cfg["storage"]["usb"]["mount_point"]) / usb_storage.USB_SUBDIR / cfg["camera_id"]
        return config_mod.data_dir(cfg)

    def storage_roots(self) -> list:
        """[(medium, Path)] the web UI serves photos from: the USB folder first (while a stick with
        the right label is mounted, even read-only), then the SD data_dir."""
        cfg = self.cfg
        roots = []
        usb = self._usb_state(cfg)
        if usb.get("mounted") and usb.get("label_ok") and not usb.get("stale"):
            d = self._dir_for("usb", cfg)
            if d.is_dir():
                roots.append(("usb", d))
        roots.append(("sd", self._dir_for("sd", cfg)))
        return roots

    # -- lifecycle ------------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="capture-scheduler", daemon=True)
        self._thread.start()
        if self._usb_thread is None or not self._usb_thread.is_alive():
            self._usb_thread = threading.Thread(target=self._usb_monitor, name="usb-monitor", daemon=True)
            self._usb_thread.start()
        cam = self.cfg["camera"]
        self.log_event("service_start", {
            "version": __version__, "hostname": self._hostname, "mock": self.mock,
            "schedule_enabled": self.cfg["schedule"]["enabled"],
            "exposure": cam["exposure"], "white_balance": cam["white_balance"], "focus": cam["focus"],
        })
        log.info("scheduler started")

    def stop(self) -> None:
        was_running = self._thread is not None and self._thread.is_alive()
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=30)
        self._thread = None
        self._mig_cancel.set()
        for t in (self._mig_thread, self._usb_thread):
            if t is not None and t is not threading.current_thread():
                t.join(timeout=30)
        self._usb_thread = None
        self._next = None
        if was_running:
            self.log_event("service_stop", {})
        log.info("scheduler stopped")

    # -- event log ------------------------------------------------------------
    def log_event(self, event: str, details=None, media=None) -> dict:
        """Append one row to events.csv (things that can cause discontinuities in the data:
        calibrations, settings changes, pause/resume, clock sets, restarts, USB stick changes).
        Goes to the active medium's events.csv; ``media`` (e.g. ("usb", "sd")) writes the same
        row to each of those media that is writable (used for USB transitions, so both the stick
        and the SD card record them). Never raises: the event log must not break capturing."""
        now = time.time()
        row = {
            "timestamp_utc": _utc_iso(now),
            "timestamp_local": datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds"),
            "event": str(event),
            "details": json.dumps(details if details is not None else {}, sort_keys=True, default=str,
                                  ensure_ascii=False),
        }
        cfg = self.cfg
        usb_ok = bool(self._usb.get("usable")) if cfg["storage"]["usb"]["enabled"] else False
        if media is None:
            dirs = [self._dir_for("usb" if usb_ok else "sd", cfg)]
        else:
            dirs = []
            for m in media:
                if m == "usb" and not (self._usb.get("mounted") and self._usb.get("writable")
                                       and self._usb.get("label_ok") and not self._usb.get("stale")):
                    continue
                d = self._dir_for(m, cfg)
                if d not in dirs:
                    dirs.append(d)
        for ddir in dirs:
            try:
                with self._events_lock:
                    ddir.mkdir(parents=True, exist_ok=True)
                    path = ddir / "events.csv"
                    fields, write_header = _csv_fieldnames(path, EVENT_CSV_FIELDS)
                    with open(path, "a", newline="", encoding="utf-8") as f:
                        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
                        if write_header:
                            w.writeheader()
                        w.writerow(row)
                        f.flush()
                        os.fsync(f.fileno())
            except Exception:
                log.exception("writing %s/events.csv failed", ddir)
        log.info("event %s: %s", row["event"], row["details"])
        return row

    def read_events(self, n: int = 50) -> list:
        """Last ``n`` rows of events.csv (oldest first); ``details`` parsed from JSON.
        Only the tail of the file is read, so this stays cheap however long the log gets."""
        path = self.active_dir / "events.csv"
        n = max(1, min(int(n), 1000))
        try:
            size = path.stat().st_size
        except OSError:
            return []
        tail = 64 * 1024 + n * 512
        try:
            with open(path, "rb") as f:
                if size > tail:
                    f.seek(size - tail)
                    f.readline()  # drop the partial first line
                    lines = f.read().decode("utf-8", "replace").splitlines()
                    lines.insert(0, ",".join(EVENT_CSV_FIELDS))
                else:
                    lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            return []
        out = []
        try:
            for row in csv.DictReader(lines):
                if not row.get("event"):
                    continue
                try:
                    details = json.loads(row.get("details") or "{}")
                except ValueError:
                    details = row.get("details")
                out.append({"timestamp_utc": row.get("timestamp_utc"), "timestamp_local": row.get("timestamp_local"),
                            "event": row.get("event"), "details": details})
        except csv.Error:
            pass
        # Rows merged in from the SD card by a migration may sit out of order: sort (stable).
        out.sort(key=lambda r: r.get("timestamp_utc") or "")
        return out[-n:]

    def _run(self) -> None:
        last_slot = None
        while not self._stop.is_set():
            self._wake.clear()
            sched = self.cfg["schedule"]
            if not sched["enabled"]:
                self._next = None
                self._wake.wait(60)
                continue
            interval = sched["interval_seconds"]
            now = time.time()
            if last_slot is not None and now < last_slot - LATE_SLOT_TOLERANCE_S:
                # The clock was stepped backwards (e.g. phone/NTP correction of a clock that
                # was ahead): forget the old slot, otherwise nothing is captured until the
                # clock catches up with it again.
                log.warning("clock moved backwards by %.0f s; rescheduling", last_slot - now)
                last_slot = None
            after = now if last_slot is None else max(now, last_slot + 1e-3)
            slot = next_capture_time(after, interval, sched["active_hours"])
            self._next = slot
            if slot is None:
                self._wake.wait(300)
                continue

            interrupted = False
            while not self._stop.is_set():
                remaining = slot - time.time()
                if remaining <= 0:
                    break
                if time.time() < now - LATE_SLOT_TOLERANCE_S:
                    # Clock stepped backwards while waiting: replan from the new time.
                    log.warning("clock moved backwards while waiting; rescheduling")
                    interrupted = True
                    break
                # wait in short chunks so wall-clock jumps (NTP sync at boot) are noticed
                if self._wake.wait(min(remaining, 30.0)):
                    interrupted = True
                    break
            if interrupted or self._stop.is_set():
                continue

            last_slot = slot
            late = time.time() - slot
            if late > LATE_SLOT_TOLERANCE_S:
                log.warning("skipping slot %s: %.0f s late (clock jump?)", _utc_iso(slot), late)
                continue
            try:
                self.capture_now("schedule")
            except Exception as e:
                log.error("scheduled capture failed: %s", e)

    # -- capture --------------------------------------------------------------
    def _set_error(self, msg):
        with self._state_lock:
            self._error = msg

    def capture_now(self, trigger: str = "manual") -> dict:
        with self._capture_lock:
            cfg = self.cfg
            target = self._select_storage(cfg)
            if target is None:
                return self._skip_no_storage(cfg, trigger)
            try:
                return self._capture_locked(cfg, target, trigger)
            except RuntimeError as e:
                if target["medium"] != "usb" or not isinstance(e.__cause__, OSError):
                    raise
                # The stick failed mid-capture (pulled out, I/O error, remounted read-only):
                # stop using this mount and retry the shot once on the fallback.
                with self._usb_refresh_lock:
                    self._usb_io_error = str(e.__cause__)
                self._refresh_usb(cfg, force=True)
                self.log_event("usb_io_error", {"error": str(e.__cause__), "trigger": trigger,
                                                "fallback": cfg["storage"]["usb"]["fallback"]}, media=("sd",))
                target = self._select_storage(cfg)
                if target is None:
                    return self._skip_no_storage(cfg, trigger)
                return self._capture_locked(cfg, target, trigger)

    def _capture_locked(self, cfg: dict, target: dict, trigger: str) -> dict:
        """One capture to ``target`` (from _select_storage). Caller holds _capture_lock."""
        if trigger == "schedule" and self._auto_daily_if_due():
            cfg = self.cfg  # the daily run locked new values: capture with them
        ddir = target["dir"]
        ddir.mkdir(parents=True, exist_ok=True)

        free = _disk_free_mb(ddir)
        min_free = target["min_free_mb"]
        if free is not None and free < min_free:
            msg = (f"Low disk space on {target['name']}: {free:.0f} MB free (minimum {min_free:g} MB) - "
                   "capture skipped")
            self._set_error(msg)
            log.error(msg)
            raise RuntimeError(msg)

        cam = cfg["camera"]
        requested = cam["averaging"]["frames"]
        frames, cap_warning = effective_frames(requested, mem_total_mb())
        if cap_warning and not self._averaging_warned:
            log.warning(cap_warning)
            self._averaging_warned = True

        # RAW (DNG) on every every_n-th kept capture, if there is room for it on top of min_free_mb.
        raw_path, raw_due, raw_note = None, False, None
        if cam["raw"]["enabled"]:
            raw_due = self._since_raw is None or self._since_raw + 1 >= cam["raw"]["every_n"]
            if raw_due:
                # RAW goes first when space runs low: keep raw_reserve_mb on top of the floor.
                reserve = cfg["storage"]["raw_reserve_mb"]
                need = min_free + reserve + raw_size_mb(cam["resolution"])
                if free is not None and free < need:
                    raw_note = (f"DNG skipped: {free:.0f} MB free on {target['name']}, a DNG needs "
                                f"~{raw_size_mb(cam['resolution']):.0f} MB above the free-space floor "
                                f"({min_free:g} MB) + storage.raw_reserve_mb ({reserve:g} MB)")
                    log.warning(raw_note)
                else:
                    raw_path = ddir / TMP_RAW_NAME

        # File names have 1 s resolution: never take two frames in the same second.
        if self._last_frame_ts is not None:
            wait = math.floor(self._last_frame_ts) + 1 - time.time()
            if wait > 0:
                time.sleep(wait + 0.01)

        tmp = ddir / ".capture-tmp.jpg"
        skip_cfg = cfg["schedule"]["skip_dark"]
        check_first = None
        if trigger == "schedule" and skip_cfg.get("enabled"):
            # Decide on the FIRST frame, before the remaining N-1 frames are grabbed and before
            # any JPEG / DNG is written: a dark slot at night costs one frame time.
            def check_first(img, md):
                return dark_reason(image_brightness(img), md.get("Lux"), skip_cfg)

        t_request = time.time()
        try:
            try:
                metadata, image = self.camera.capture(tmp, cam["jpeg_quality"], frames=frames,
                                                      raw_path=raw_path, check_first=check_first)
            except CaptureAborted as ab:
                return self._skip_dark(ddir, trigger, ab.reason, ab.metadata, ab.image, t_request)
            except Exception as e:
                msg = f"Capture failed: {e}"
                self._set_error(msg)
                log.exception("capture failed")
                raise RuntimeError(msg) from e

            brightness = image_brightness(image)
            lux = metadata.get("Lux")
            # Re-check the final (averaged) image too: the lights may have gone off mid-capture.
            reason = dark_reason(brightness, lux, skip_cfg) if trigger == "schedule" else None
            if reason:
                return self._skip_dark(ddir, trigger, reason, metadata, image, t_request, brightness=brightness)
            ts = metadata.get("FrameWallTime")
            ts = ts if isinstance(ts, (int, float)) else t_request
            with self._state_lock:
                self._last_light = {"timestamp_utc": _utc_iso(ts), "brightness": brightness,
                                    "lux": round(lux, 2) if isinstance(lux, (int, float)) else None}

            raw_saved = bool(metadata.pop("RawSaved", False)) and raw_path is not None and raw_path.exists()
            metadata = dict(metadata, MeanBrightness=brightness)
            metadata.setdefault("AveragedFrames", frames)
            if frames > 1 and cam["exposure"]["mode"] != "manual":
                metadata["AveragingWithAutoExposure"] = True
            if frames != requested:
                metadata["AveragingRequestedFrames"] = requested
            if raw_note:
                metadata["RawError"] = raw_note
            try:
                metadata.update(exposure_stats(image))
            except Exception:  # never lose a photo over the statistics
                log.exception("exposure statistics failed")
            aa_res = self._auto_adjust_frame(cfg, ts, image, metadata, brightness, lux)
            try:
                record = self._store(cfg, ddir, tmp, metadata, image, trigger, t_request,
                                     raw_tmp=raw_path if raw_saved else None, target=target,
                                     auto_adjust=(aa_res or {}).get("sidecar"))
            except Exception as e:
                msg = f"Saving capture failed: {e}"
                self._set_error(msg)
                log.exception("storing capture failed")
                raise RuntimeError(msg) from e
        finally:
            for leftover in (tmp, raw_path):
                if leftover is not None and leftover.exists():
                    try:
                        leftover.unlink()
                    except OSError:
                        pass

        if cam["raw"]["enabled"]:
            if record.get("raw_file"):
                self._since_raw = 0
            elif not raw_due:
                self._since_raw = (self._since_raw or 0) + 1
            # due but not written (low disk / error): stays due for the next capture

        with self._state_lock:
            self._count += 1
            if record.get("raw_file"):
                self._raw_count += 1
            self._last = record
            self._error = None
        self._counts_cache.pop(target["medium"], None)
        self._auto_adjust_apply(aa_res)  # takes effect from the NEXT capture (never inside a burst)
        log.info("captured %s (%s%s%s)", record["path"], trigger,
                 f", {frames} frames averaged" if frames > 1 else "", ", +DNG" if record.get("raw_file") else "")
        return record

    def _skip_dark(self, ddir: Path, trigger: str, reason: str, metadata: dict, image, t_request: float,
                   brightness=None) -> dict:
        """Log a scheduled slot skipped because the scene is dark (nothing is stored)."""
        metadata = metadata or {}
        if brightness is None:
            brightness = image_brightness(image) if image is not None else None
        lux = metadata.get("Lux")
        ts = metadata.get("FrameWallTime")
        ts = ts if isinstance(ts, (int, float)) else t_request
        light = {"timestamp_utc": _utc_iso(ts), "brightness": brightness,
                 "lux": round(lux, 2) if isinstance(lux, (int, float)) else None}
        skip = dict(light, skipped=True, reason=reason, trigger=trigger)
        self._append_skip_csv(ddir, ts, reason, brightness, lux, metadata)
        with self._aa_lock:
            self._aa.observe_light(ts, False)
        with self._state_lock:
            self._last_light = light
            self._skipped_dark += 1
            self._last_skip = skip
            self._error = None
        log.info("skipped dark frame (%s)", reason)
        return skip

    def _store(self, cfg, ddir: Path, tmp: Path, metadata: dict, image, trigger: str, t_request: float,
               raw_tmp=None, target=None, auto_adjust=None) -> dict:
        from PIL import Image

        ts = metadata.get("FrameWallTime")
        if not isinstance(ts, (int, float)):
            ts = t_request
        self._last_frame_ts = ts
        utc = datetime.fromtimestamp(ts, timezone.utc)
        local = datetime.fromtimestamp(ts).astimezone()
        day = local.strftime("%Y-%m-%d")
        camera_id = cfg["camera_id"]
        stem = f"{camera_id}_{utc:%Y%m%dT%H%M%SZ}"

        day_dir = ddir / day
        day_dir.mkdir(parents=True, exist_ok=True)
        jpg = day_dir / f"{stem}.jpg"
        n = 1
        while jpg.exists():  # only possible if the clock went backwards
            n += 1
            log.warning("file %s exists; using suffix _%d", jpg.name, n)
            jpg = day_dir / f"{camera_id}_{utc:%Y%m%dT%H%M%SZ}_{n}.jpg"
        stem = jpg.stem
        os.replace(tmp, jpg)
        usb_storage.fsync_dir(day_dir)  # the rename itself must survive a power cut / stick pull
        raw_file = None
        if raw_tmp is not None:
            dng = day_dir / f"{stem}.dng"
            try:
                os.replace(raw_tmp, dng)  # the camera already fsync'ed it
                raw_file = dng.name
            except OSError as e:  # never lose the JPEG over the DNG
                log.error("storing DNG %s failed: %s", dng.name, e)
                metadata["RawError"] = f"storing DNG failed: {e}"

        with Image.open(jpg) as im:
            resolution = [im.width, im.height]

        # thumbnail
        thumb_dir = ddir / THUMBS_DIR / day
        thumb_dir.mkdir(parents=True, exist_ok=True)
        thumb = thumb_dir / f"{stem}.jpg"
        tw = int(cfg["storage"]["thumbnail_width"])
        th = max(1, round(image.height * tw / image.width))
        small = image if image.mode == "RGB" else image.convert("RGB")
        small = small.resize((tw, th), Image.LANCZOS)
        small.save(thumb, format="JPEG", quality=80)

        sidecar = {
            "camera_id": camera_id,
            "file": jpg.name,
            "trigger": trigger,
            "timestamp_utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timestamp_local": local.isoformat(timespec="seconds"),
            "timestamp_unix": round(ts, 3),
            "ntp_synced": ntp_synchronized(),
            "hostname": self._hostname,
            "software_version": __version__,
            "resolution": resolution,
            "settings": copy.deepcopy(cfg["camera"]),
            "metadata": metadata,
            "raw_file": raw_file,  # <stem>.dng next to the JPEG (first frame, not averaged) or null
            # Medium + volume this photo was WRITTEN to (kept unchanged if it is later moved to the
            # USB stick; the move adds a "migrated" block instead).
            "storage": (target or {}).get("medium", "sd"),
            "volume": {"label": (target or {}).get("label"), "uuid": (target or {}).get("uuid")},
        }
        if auto_adjust is not None:
            # modes, values used, reference-patch measurement + as-shot neutral, decisions
            sidecar["auto_adjust"] = auto_adjust
        if self.mock:
            sidecar["mock"] = True
            if raw_file:
                sidecar["mock_raw"] = True  # 16-bit TIFF under the .dng name, not a real DNG
        _write_json_atomic(day_dir / f"{stem}.json", sidecar)

        rel = f"{day}/{jpg.name}"
        with self._csv_lock:
            self._append_csv(ddir, sidecar, rel, metadata)

        record = dict(sidecar)
        record["day"] = day
        record["path"] = rel
        record["thumb"] = f"{THUMBS_DIR}/{day}/{stem}.jpg"
        record["stored_on"] = sidecar["storage"]  # where the file is now
        return record

    @staticmethod
    def _append_csv(ddir: Path, sidecar: dict, rel: str, md: dict) -> None:
        path = ddir / "captures.csv"
        fields, write_header = _csv_fieldnames(path, CSV_FIELDS)
        row = {
            "timestamp_utc": sidecar["timestamp_utc"],
            "timestamp_local": sidecar["timestamp_local"],
            "file": rel,
            "trigger": sidecar["trigger"],
            "exposure_time_us": _first(md, "ExposureTime"),
            "analogue_gain": _first(md, "AnalogueGain"),
            "colour_gain_r": _first(md, "ColourGains", 0),
            "colour_gain_b": _first(md, "ColourGains", 1),
            "lens_position": _first(md, "LensPosition"),
            "lux": _first(md, "Lux"),
            "colour_temperature": _first(md, "ColourTemperature"),
            "sensor_temperature": _first(md, "SensorTemperature"),
            "clipped_high_pct": _first(md, "ClippedHighPct"),
            "storage": sidecar.get("storage", "sd"),
            "volume_label": (sidecar.get("volume") or {}).get("label") or "",
            "volume_uuid": (sidecar.get("volume") or {}).get("uuid") or "",
            "migrated_utc": "",
        }
        row.update(autoadjust.csv_row(sidecar.get("auto_adjust")))
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            if write_header:
                w.writeheader()
            w.writerow(row)
            f.flush()
            os.fsync(f.fileno())

    @staticmethod
    def _append_skip_csv(ddir: Path, ts: float, reason: str, brightness, lux, md: dict) -> None:
        """Log skipped (dark) slots so gaps in the data are explained."""
        path = ddir / "skipped.csv"
        write_header = not path.exists() or path.stat().st_size == 0
        row = {
            "timestamp_utc": _utc_iso(ts),
            "timestamp_local": datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds"),
            "reason": reason,
            "brightness": brightness,
            "lux": lux if isinstance(lux, (int, float)) else "",
            "exposure_time_us": _first(md, "ExposureTime"),
            "analogue_gain": _first(md, "AnalogueGain"),
        }
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=SKIP_CSV_FIELDS)
            if write_header:
                w.writeheader()
            w.writerow(row)
            f.flush()
            os.fsync(f.fileno())

    def _scan_existing(self):
        """Count existing captures on all media (USB stick + SD) and load the most recent sidecar."""
        count = 0
        best = None  # (day, sidecar name, medium, path)
        for medium, ddir in self.storage_roots():
            days = []
            if ddir.exists():
                for d in ddir.iterdir():
                    if d.is_dir() and DAY_RE.match(d.name):
                        days.append(d)
                        count += sum(1 for _ in d.glob("*.jpg"))
            for d in sorted(days, key=lambda p: p.name, reverse=True):
                sidecars = sorted(d.glob("*.json"), key=lambda p: p.name, reverse=True)
                if sidecars:
                    key = (d.name, sidecars[0].name)
                    if best is None or key > best[:2]:
                        best = (d.name, sidecars[0].name, medium, d)
                    break
        last = None
        if best is not None:
            d = best[3]
            for sc in sorted(d.glob("*.json"), key=lambda p: p.name, reverse=True):
                try:
                    with open(sc, "r", encoding="utf-8") as f:
                        rec = json.load(f)
                    rec["day"] = d.name
                    rec["path"] = f"{d.name}/{rec.get('file', sc.stem + '.jpg')}"
                    rec["thumb"] = f"{THUMBS_DIR}/{d.name}/{sc.stem}.jpg"
                    rec.setdefault("storage", best[2])
                    rec["stored_on"] = best[2]  # where the file is now (may differ from "storage" after a move)
                    last = rec
                    break
                except (OSError, ValueError):
                    continue
        return count, last

    # -- USB-stick storage ------------------------------------------------------------
    def _sd_volume(self, cfg) -> dict:
        key = str(config_mod.data_dir(cfg))
        cached = getattr(self, "_sd_volume_cache", None)
        if not cached or cached[0] != key:
            try:
                vol = usb_storage.volume_of(key)
            except OSError:
                vol = {"label": None, "uuid": None}
            self._sd_volume_cache = cached = (key, vol)
        return dict(cached[1])

    def _usb_state(self, cfg=None, max_age: float = None) -> dict:
        """Cached USB state, re-probed when older than ``max_age`` seconds (default USB_POLL_S)."""
        cfg = cfg or self.cfg
        max_age = USB_POLL_S if max_age is None else max_age
        if not cfg["storage"]["usb"]["enabled"]:
            if self._usb.get("enabled"):
                return self._refresh_usb(cfg)
            return dict(self._usb)
        if time.monotonic() - self._usb_checked > max_age:
            return self._refresh_usb(cfg)
        return dict(self._usb)

    def _refresh_usb(self, cfg=None, force: bool = False, log_events: bool = True) -> dict:
        """Probe the stick, run the once-per-mount write test, and log transitions
        (usb_ready / usb_lost / usb_removed / usb_unavailable) to events.csv."""
        cfg = cfg or self.cfg
        u = cfg["storage"]["usb"]
        events = []
        with self._usb_refresh_lock:
            if not u["enabled"]:
                self._usb = {"enabled": False, "usable": False, "reason": "disabled"}
                self._usb_was_usable = None
                self._usb_checked = time.monotonic()
                return dict(self._usb)
            st = usb_storage.probe(u["mount_point"], u["label"])
            st["enabled"] = True
            key = (st["device"], st["uuid"]) if st["mounted"] else None
            ej = self._usb_ejected
            if ej and not st["mounted"] and not st["device_present"]:
                self._usb_ejected = None  # the ejected stick has been pulled out
                events.append(("usb_removed", {"label": ej.get("label"), "ejected_utc": ej.get("utc")}, ("sd",)))
            elif ej and st["mounted"] and not self._usb_ejecting:
                self._usb_ejected = None  # a stick is mounted again (new stick, or "Mount" pressed)
            if key != self._usb_mount_key:
                self._usb_mount_key = key
                self._usb_write = None
                self._usb_io_error = None
                self._usb_marker = None
            usable = bool(st["mounted"]) and st["reason"] is None and not self._usb_ejecting
            if usable and self._usb_write is None:
                self._usb_write = usb_storage.write_test(self._dir_for("usb", cfg))
                if self._usb_write[0]:
                    try:
                        marker = usb_storage.read_marker(u["mount_point"])
                        if marker is None:
                            usb_storage.write_marker(u["mount_point"], cfg["camera_id"])
                            marker = cfg["camera_id"]
                        self._usb_marker = marker
                    except OSError as exc:
                        log.warning("could not write %s: %s", usb_storage.MARKER_NAME, exc)
            if usable and self._usb_write and not self._usb_write[0]:
                usable = False
                st["reason"] = f"write test failed: {self._usb_write[1]}"
            if usable and self._usb_io_error:
                usable = False
                st["reason"] = f"I/O error: {self._usb_io_error}"
            if usable and st["free_mb"] is not None and st["free_mb"] < cfg["storage"]["min_free_mb"]:
                usable = False
                st["reason"] = "full"
            if not st["mounted"] and self._usb_ejected:
                st["reason"] = "ejected"
            st.update(usable=usable, ejected=bool(self._usb_ejected), ejecting=self._usb_ejecting,
                      safe_to_remove=bool(self._usb_ejected) and not st["mounted"],
                      marker_camera_id=self._usb_marker,
                      write_test=None if self._usb_write is None else ("ok" if self._usb_write[0] else self._usb_write[1]))
            prev = self._usb_was_usable
            self._usb_was_usable = usable
            self._usb = st
            self._usb_checked = time.monotonic()
            base = {"label": st["label"], "uuid": st["uuid"], "device": st["device"], "reason": st["reason"]}
            if prev is not True and usable:
                events.append(("usb_ready", dict(base, fstype=st["fstype"], size_mb=st["size_mb"], free_mb=st["free_mb"],
                                                 resumed=prev is False, marker_camera_id=self._usb_marker), ("usb", "sd")))
            elif prev is True and not usable and st["reason"] != "ejected":
                with self._state_lock:
                    last = (self._last or {}).get("path")
                events.append(("usb_lost", dict(base, fallback=u["fallback"], last_frame=last), ("sd",)))
            elif prev is None and not usable:
                events.append(("usb_unavailable", dict(base, fallback=u["fallback"]), ("sd",)))
            changed = prev is not None and prev != usable
        if changed:
            self._counts_cache.clear()
        if log_events:
            for event, details, media in events:
                if event == "usb_ready":
                    details["pending_sd_photos"] = self._photo_count("sd", cfg)
                self.log_event(event, details, media=media)
        return dict(st)

    def _select_storage(self, cfg: dict):
        """Target of the next capture: {"medium", "name", "dir", "min_free_mb", "label", "uuid",
        "warning"}; None when the stick is unavailable and storage.usb.fallback is "skip"."""
        st_cfg, u = cfg["storage"], cfg["storage"]["usb"]
        sd = dict(self._sd_volume(cfg), medium="sd", name="SD card", dir=self._dir_for("sd", cfg),
                  min_free_mb=st_cfg["min_free_mb"], warning=None)
        if not u["enabled"]:
            return sd
        usb = self._refresh_usb(cfg)
        if usb.get("usable"):
            return {"medium": "usb", "name": f"USB stick {usb.get('label')}", "dir": self._dir_for("usb", cfg),
                    "min_free_mb": st_cfg["min_free_mb"], "label": usb.get("label"), "uuid": usb.get("uuid"),
                    "warning": None}
        if u["fallback"] == "skip":
            return None
        # Falling back to the card the OS runs from: keep an extra reserve free.
        sd["min_free_mb"] = st_cfg["min_free_mb"] + u["sd_reserve_mb"]
        sd["warning"] = f"USB stick {usb.get('reason') or 'missing'}, saving to SD"
        return sd

    def _skip_no_storage(self, cfg: dict, trigger: str) -> dict:
        """fallback = "skip" and no usable stick: log the slot to skipped.csv (reason no_storage)."""
        detail = f"USB stick {self._usb.get('reason') or 'missing'}"
        if trigger != "schedule":
            raise RuntimeError(f"Not saved: {detail} and storage.usb.fallback is 'skip'")
        ts = time.time()
        try:
            sd = self._dir_for("sd", cfg)
            sd.mkdir(parents=True, exist_ok=True)
            self._append_skip_csv(sd, ts, "no_storage", "", None, {})
        except OSError:
            log.exception("writing skipped.csv failed")
        skip = {"timestamp_utc": _utc_iso(ts), "skipped": True, "reason": "no_storage", "detail": detail,
                "trigger": trigger}
        with self._state_lock:
            self._skipped_no_storage += 1
            self._last_no_storage = skip
        log.warning("slot skipped: %s (storage.usb.fallback = skip)", detail)
        return skip

    def _photo_count(self, medium: str, cfg=None, max_age: float = 30.0) -> int:
        cfg = cfg or self.cfg
        hit = self._counts_cache.get(medium)
        if hit and time.monotonic() - hit[0] < max_age:
            return hit[1]
        n = usb_storage.count_photos(self._dir_for(medium, cfg))
        self._counts_cache[medium] = (time.monotonic(), n)
        return n

    def _usb_monitor(self) -> None:
        while not self._stop.wait(USB_POLL_S):
            try:
                self._usb_tick()
            except Exception:
                log.exception("USB monitor failed")

    def _usb_tick(self) -> dict:
        """One poll: refresh the state; mount a plugged-in stick that is not mounted (unless it was
        just ejected); clean up the dead mount of a stick pulled out without ejecting."""
        cfg = self.cfg
        if not cfg["storage"]["usb"]["enabled"]:
            return self._usb_state(cfg)
        st = self._refresh_usb(cfg)
        now = time.monotonic()
        if now - self._usb_mount_try < USB_MOUNT_RETRY_S:
            return st
        action = None
        if st.get("stale"):
            action = "umount"
        elif not st.get("mounted") and st.get("device_present") and not self._usb_ejected:
            action = "mount"
        if action:
            self._usb_mount_try = now
            ok, msg = usb_storage.run_helper(action)
            (log.info if ok else log.warning)("trellis-usb %s: %s", action, msg)
            st = self._refresh_usb(cfg, force=True)
            if ok and action == "mount":
                self._rescan()
        return st

    def _rescan(self) -> None:
        count, last = self._scan_existing()
        with self._state_lock:
            self._count, self._last = count, last

    def eject_usb(self) -> dict:
        """Safe eject: cancel a running migration, wait for an in-progress capture, log the event
        (on the stick and the SD card), sync, unmount. Until a stick is mounted again, captures
        follow storage.usb.fallback."""
        cfg = self.cfg
        u = cfg["storage"]["usb"]
        if not u["enabled"]:
            raise ValueError("USB storage is not enabled (storage.usb.enabled)")
        self._cancel_migration()
        with self._capture_lock:  # the scheduler pauses here until the current capture is stored
            st = self._refresh_usb(cfg, force=True)
            if not st.get("mounted"):
                return {"ok": True, "safe_to_remove": True, "message": "No USB stick is mounted - safe to remove.",
                        "usb": st}
            usb_dir = self._dir_for("usb", cfg)
            photos = usb_storage.list_photos(usb_dir)
            last_frame = f"{photos[-1][0]}/{photos[-1][1]}.jpg" if photos else None
            details = {"label": st.get("label"), "uuid": st.get("uuid"), "photo_count": len(photos),
                       "last_frame": last_frame, "fallback": u["fallback"]}
            self.log_event("usb_eject", details, media=("usb", "sd"))
            with self._usb_refresh_lock:
                self._usb_ejecting = True
                self._usb_ejected = {"device": st.get("device"), "label": st.get("label"),
                                     "utc": _utc_iso(time.time()), "photo_count": len(photos), "last_frame": last_frame}
            try:
                usb_storage.sync_all()
                ok, msg = usb_storage.run_helper("umount")
            finally:
                with self._usb_refresh_lock:
                    self._usb_ejecting = False
            if not ok:
                with self._usb_refresh_lock:
                    self._usb_ejected = None
                self._refresh_usb(cfg, force=True)
                self.log_event("usb_eject_failed", {"error": msg}, media=("usb", "sd"))
                raise RuntimeError(f"Could not unmount the USB stick: {msg}")
            st = self._refresh_usb(cfg, force=True)
            self._counts_cache.clear()
            self._rescan()
        fb = ("new photos are saved to the SD card" if u["fallback"] == "sd"
              else "photos are NOT saved (fallback: skip)")
        return {"ok": True, "safe_to_remove": not st.get("mounted"), "photo_count": len(photos),
                "last_frame": last_frame,
                "message": f"Safe to remove the USB stick ({len(photos)} photos on it). Until a stick is "
                           f"inserted again {fb}.", "usb": st}

    def mount_usb(self) -> dict:
        """Mount the stick again without pulling it out (after an eject), via the root helper."""
        cfg = self.cfg
        if not cfg["storage"]["usb"]["enabled"]:
            raise ValueError("USB storage is not enabled (storage.usb.enabled)")
        with self._usb_refresh_lock:
            self._usb_ejected = None
        st = self._refresh_usb(cfg, force=True)
        if not st.get("mounted"):
            self._usb_mount_try = time.monotonic()
            ok, msg = usb_storage.run_helper("mount")
            st = self._refresh_usb(cfg, force=True)
            if not ok or not st.get("mounted"):
                raise RuntimeError(f"Could not mount the USB stick: {msg}")
        self._rescan()
        return {"ok": True, "usb": st}

    # -- migration SD -> USB ----------------------------------------------------------
    def migration_status(self) -> dict:
        with self._mig_lock:
            return dict(self._mig)

    def start_migration(self, wait: bool = False) -> dict:
        """Move every photo from the SD data_dir to the USB stick (background thread)."""
        cfg = self.cfg
        with self._mig_lock:
            if self._mig["running"]:
                return dict(self._mig)
            if not cfg["storage"]["usb"]["enabled"]:
                raise ValueError("USB storage is not enabled (storage.usb.enabled)")
            st = self._refresh_usb(cfg, force=True)
            if not st.get("usable"):
                raise RuntimeError(f"USB stick not ready ({st.get('reason')})")
            items = usb_storage.list_photos(self._dir_for("sd", cfg))
            self._mig = {"running": True, "total": len(items), "done": 0, "failed": 0, "bytes": 0, "error": None,
                         "started_utc": _utc_iso(time.time()), "finished_utc": None, "cancelled": False}
            self._mig_cancel.clear()
            t = threading.Thread(target=self._migrate, args=(cfg, items), name="usb-migrate", daemon=True)
            self._mig_thread = t
            t.start()
        if wait:
            t.join()
        return self.migration_status()

    def migrate_to_usb(self) -> dict:
        """Synchronous migration (tests, scripts)."""
        return self.start_migration(wait=True)

    def _cancel_migration(self) -> None:
        self._mig_cancel.set()
        t = self._mig_thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=300)

    def _migrate(self, cfg: dict, items: list) -> None:
        sd, usb = self._dir_for("sd", cfg), self._dir_for("usb", cfg)
        st = self._usb_state(cfg)
        vol = {"label": st.get("label"), "uuid": st.get("uuid")}
        done = failed = nbytes = 0
        error, batch = None, []
        self.log_event("usb_migration_start", {"photos": len(items), "label": vol["label"], "uuid": vol["uuid"]},
                       media=("usb", "sd"))
        try:
            with self._capture_lock:
                self._commit_migration(cfg, sd, usb, [])  # finish the CSV of an interrupted earlier run
            for day, stem in items:
                if self._mig_cancel.is_set() or self._stop.is_set():
                    break
                with self._capture_lock:  # one file at a time: captures wait at most one copy
                    cur = self._refresh_usb(cfg, force=True)
                    if not cur.get("usable"):
                        error = f"USB stick no longer usable ({cur.get('reason')})"
                        break
                    need = sum(p.stat().st_size for p in (sd / day / f"{stem}{e}" for e in (".jpg", ".dng"))
                               if p.exists()) / 1048576.0
                    if cur.get("free_mb") is not None and cur["free_mb"] - need < cfg["storage"]["min_free_mb"] + 10:
                        error = "USB stick full"
                        break
                    try:
                        size = self._migrate_one(sd, usb, day, stem, vol)
                    except (OSError, ValueError) as exc:
                        failed += 1
                        error = f"{day}/{stem}.jpg: {exc}"
                        log.error("migration stopped: %s", error)
                        break
                    if size is None:
                        continue
                    batch.append((day, stem))
                    done += 1
                    nbytes += size
                    if len(batch) >= MIGRATE_BATCH:
                        self._commit_migration(cfg, sd, usb, batch)
                        batch = []
                with self._mig_lock:
                    self._mig.update(done=done, bytes=nbytes)
        except Exception as exc:  # never leave the state "running"
            log.exception("migration failed")
            error = error or str(exc)
        finally:
            try:
                if batch:
                    with self._capture_lock:
                        self._commit_migration(cfg, sd, usb, batch)
            except Exception as exc:
                log.exception("committing the migration failed")
                error = error or f"commit failed: {exc}"
            cancelled = self._mig_cancel.is_set() and error is None and done < len(items)
            complete = error is None and not cancelled
            if complete:
                try:  # the small logs follow the photos: merge SD skipped.csv / events.csv into the stick's
                    with self._events_lock:
                        usb_storage.merge_log_csv(sd / "events.csv", usb / "events.csv", EVENT_CSV_FIELDS)
                    with self._csv_lock:
                        usb_storage.merge_log_csv(sd / "skipped.csv", usb / "skipped.csv", SKIP_CSV_FIELDS)
                except OSError as exc:
                    error = f"merging logs failed: {exc}"
            with self._mig_lock:
                self._mig.update(running=False, done=done, failed=failed, bytes=nbytes, error=error,
                                 cancelled=cancelled, finished_utc=_utc_iso(time.time()))
            self._counts_cache.clear()
            self.log_event("usb_migration_done", {"moved": done, "total": len(items), "bytes": nbytes,
                                                  "error": error, "cancelled": cancelled},
                           media=("usb",) if complete else ("usb", "sd"))
            try:
                self._rescan()
            except Exception:
                log.exception("rescan after migration failed")

    def _migrate_one(self, sd: Path, usb: Path, day: str, stem: str, vol: dict):
        """Copy one photo (JPEG, DNG, thumbnail, sidecar + "migrated" block) to the stick, verified.
        Nothing is deleted here. Returns the bytes copied, or None if the photo is gone."""
        src = sd / day / f"{stem}.jpg"
        if not src.exists():
            return None
        info = {"from": "sd", "to": "usb", "utc": _utc_iso(time.time()), "volume_label": vol.get("label"),
                "volume_uuid": vol.get("uuid")}
        r = usb_storage.copy_verified(src, usb / day / src.name)
        info.update(size=r["size"], sha256=r["sha256"])
        total = r["size"]
        dng = sd / day / f"{stem}.dng"
        if dng.exists():
            r = usb_storage.copy_verified(dng, usb / day / dng.name)
            info.update(dng_size=r["size"], dng_sha256=r["sha256"])
            total += r["size"]
        thumb = sd / THUMBS_DIR / day / f"{stem}.jpg"
        if thumb.exists():
            try:
                usb_storage.copy_verified(thumb, usb / THUMBS_DIR / day / thumb.name)
            except usb_storage.VerifyError:
                pass  # a different thumbnail is already there; thumbnails are regenerated on demand
        js = sd / day / f"{stem}.json"
        if js.exists():
            usb_storage.write_bytes_durable(usb / day / js.name, usb_storage.sidecar_with_migration(js, info))
        return total

    def _commit_migration(self, cfg: dict, sd: Path, usb: Path, batch: list) -> None:
        """After the files of ``batch`` are verified on the stick: append their captures.csv rows to
        the stick's captures.csv (fsync), THEN delete them from the SD card, then drop their rows
        from the SD captures.csv (atomic rewrite). Every step is idempotent, so a migration that was
        interrupted anywhere is completed by running it again (rows are never duplicated or lost)."""
        rels = {f"{d}/{s}.jpg" for d, s in batch}
        now = _utc_iso(time.time())
        sdvol = self._sd_volume(cfg)
        with self._csv_lock:
            s_header, s_rows = usb_storage.read_csv(sd / "captures.csv")
            for r in s_rows:  # recovery: photo already gone from the SD card but present on the stick
                f = r.get("file") or ""
                if f not in rels and CSV_REL_RE.match(f) and not (sd / f).exists() and (usb / f).exists():
                    rels.add(f)
            if not rels:
                return
            _, d_rows = usb_storage.read_csv(usb / "captures.csv")
            have = {r.get("file") for r in d_rows}
            add = []
            for r in s_rows:
                f = r.get("file")
                if f in rels and f not in have:
                    row = dict(r)
                    row["storage"] = row.get("storage") or "sd"
                    if row["storage"] == "sd":
                        row["volume_label"] = row.get("volume_label") or sdvol.get("label") or ""
                        row["volume_uuid"] = row.get("volume_uuid") or sdvol.get("uuid") or ""
                    row["migrated_utc"] = now
                    add.append(row)
                    have.add(f)
            usb.mkdir(parents=True, exist_ok=True)
            usb_storage.append_csv_rows(usb / "captures.csv", add, CSV_FIELDS)
        for d, s in batch:
            for p in (sd / d / f"{s}.jpg", sd / d / f"{s}.dng", sd / d / f"{s}.json", sd / THUMBS_DIR / d / f"{s}.jpg"):
                try:
                    p.unlink()
                except FileNotFoundError:
                    pass
        for d in {d for d, _ in batch}:
            for dd in (sd / d, sd / THUMBS_DIR / d):
                try:
                    dd.rmdir()  # only if empty
                except OSError:
                    pass
        with self._csv_lock:
            s_header, s_rows = usb_storage.read_csv(sd / "captures.csv")
            keep = [r for r in s_rows if r.get("file") not in rels]
            if s_header and len(keep) != len(s_rows):
                usb_storage.rewrite_csv(sd / "captures.csv", s_header, keep)

    def storage_status(self, cfg=None, jpeg_mb=None) -> dict:
        """The ``storage`` block of /api/status: active medium, warnings, both media with free
        space, photo counts and days-left estimates (RAW included), migration progress."""
        cfg = cfg or self.cfg
        st_cfg, u = cfg["storage"], cfg["storage"]["usb"]
        cam = cfg["camera"]
        raw_on = bool(cam["raw"]["enabled"])
        raw_mb = raw_size_mb(cam["resolution"]) if raw_on else 0.0
        usb = self._usb_state(cfg)

        def medium(free, floor):
            est = storage_estimate(cfg, free, jpeg_mb, min_free_mb=floor)
            raw_floor = floor + st_cfg["raw_reserve_mb"] + raw_mb if raw_on else None
            return {"free_mb": free, "min_free_mb": floor, "mb_per_day": est["mb_per_day"],
                    "days_remaining": est["days_remaining"], "raw_floor_mb": raw_floor,
                    "raw_paused": bool(raw_on and isinstance(free, (int, float)) and free < raw_floor)}

        sd_dir = self._dir_for("sd", cfg)
        sd_floor = st_cfg["min_free_mb"] + (u["sd_reserve_mb"] if u["enabled"] else 0)
        sd_block = dict(medium(_disk_free_mb(sd_dir), sd_floor), data_dir=str(sd_dir),
                        photo_count=self._photo_count("sd", cfg), volume=self._sd_volume(cfg))
        sd_block["pending_migration"] = sd_block["photo_count"] if u["enabled"] else 0
        warning = error = None
        if not u["enabled"]:
            active, usb_block = "sd", None
        else:
            reason = usb.get("reason") or "missing"
            if usb.get("usable"):
                active = "usb"
            elif u["fallback"] == "sd":
                active, warning = "sd", f"USB stick {reason}, saving to SD"
            else:
                active, warning = "none", f"USB stick {reason}: photos are NOT being saved (fallback: skip)"
            if u["required"] and active != "usb":
                error = f"USB stick required but {reason}"
            usb_block = {k: usb.get(k) for k in (
                "mounted", "usable", "writable", "read_only", "reason", "device", "device_present", "fstype", "label",
                "uuid", "size_mb", "free_mb", "ejected", "ejecting", "safe_to_remove", "stale", "marker_camera_id",
                "write_test")}
            usb_block.update(enabled=True, expected_label=u["label"], mount_point=u["mount_point"],
                             required=u["required"], fallback=u["fallback"], photo_count=None, days_remaining=None)
            if usb.get("mounted") and usb.get("label_ok") and not usb.get("stale"):
                usb_block.update(medium(usb.get("free_mb"), st_cfg["min_free_mb"]))
                usb_block["photo_count"] = self._photo_count("usb", cfg)
            usb_block["fs_warning"] = (
                f"filesystem {usb.get('fstype')}: exFAT is recommended (readable on Windows and macOS)"
                if usb.get("mounted") and usb.get("fstype") not in usb_storage.GOOD_FSTYPES else None)
            marker = usb.get("marker_camera_id")
            usb_block["marker_warning"] = (f"this stick was prepared for camera {marker!r}; photos go to its "
                                           f"trellis-data/{cfg['camera_id']}/ folder"
                                           if marker and marker != cfg["camera_id"] else None)
        act = usb_block if active == "usb" else sd_block
        raw_warning = None
        if active != "none" and act.get("raw_paused"):
            where = "USB stick" if active == "usb" else "SD card"
            raw_warning = (f"RAW (DNG) paused: {act['free_mb']:.0f} MB free on the {where} (DNGs need more than "
                           f"{act['raw_floor_mb']:.0f} MB); JPEGs continue down to {act['min_free_mb']:.0f} MB")
        with self._state_lock:
            no_storage = self._skipped_no_storage
            last_ns = copy.deepcopy(getattr(self, "_last_no_storage", None))
        return {
            "active": active,
            "active_dir": str(self._dir_for("usb" if active == "usb" else "sd", cfg)),
            "warning": warning,
            "error": error,
            "raw_paused": bool(act.get("raw_paused")) if active != "none" else False,
            "raw_warning": raw_warning,
            "skipped_no_storage_count": no_storage,
            "last_no_storage": last_ns,
            "usb": usb_block,
            "sd": sd_block,
            "migration": self.migration_status(),
        }

    # -- configuration ----------------------------------------------------------
    # -- automatic camera-setting adjustment (autoadjust.py) -----------------------
    def _af_capable(self) -> bool:
        """True if the sensor has autofocus (Camera Module 3); False for e.g. the HQ camera."""
        v = getattr(self.camera, "af_supported", None)
        if isinstance(v, bool):
            return v
        picam2 = getattr(self.camera, "picam2", None)
        if picam2 is not None:
            try:
                return "AfMode" in picam2.camera_controls
            except Exception:
                return False
        return bool(getattr(self.camera, "mock", False))

    def _aa_state_path(self) -> Path:
        return self.data_dir / AA_STATE_NAME

    def _load_aa_state(self):
        try:
            with open(self._aa_state_path(), "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _save_aa_state(self) -> None:
        try:
            with self._aa_lock:
                state = self._aa.state()
            self.data_dir.mkdir(parents=True, exist_ok=True)
            _write_json_atomic(self._aa_state_path(), state)
        except Exception:
            log.exception("saving auto_adjust state failed")

    def _auto_adjust_config_changed(self, old: dict, new: dict) -> None:
        """After a config change: update the controller, apply the camera settings the modes
        need, and drop a reference patch that no longer matches the image orientation."""
        if not hasattr(self, "_aa"):
            return  # during __init__
        ocam, ncam = old["camera"], new["camera"]
        if ncam["auto_adjust"] != ocam["auto_adjust"]:
            with self._aa_lock:
                self._aa.update_config(ncam["auto_adjust"])
        roi = ncam["auto_adjust"].get("reference_roi")
        if roi and (ncam["hflip"], ncam["vflip"]) != (ocam["hflip"], ocam["vflip"]) \
                and roi == ocam["auto_adjust"].get("reference_roi"):
            # the ROI was drawn on the flipped image: it now points somewhere else
            self._apply_config({"camera": {"auto_adjust": {"reference_roi": None}}}, event="auto_adjust_roi",
                               details={"reason": "image flip changed: reference patch cleared, draw it again",
                                        "old_roi": roi})
            return
        with self._aa_lock:
            overrides = self._aa.camera_overrides(ncam)
        if overrides:
            self._apply_config({"camera": overrides}, event="auto_adjust",
                               details={"reason": "camera settings required by camera.auto_adjust modes",
                                        "modes": {k: ncam["auto_adjust"][k] for k in ("white_balance", "exposure", "focus")}})

    def _auto_adjust_frame(self, cfg: dict, ts: float, image, metadata: dict, brightness, lux):
        """Feed one kept frame to the controller. Returns its result (sidecar block, camera patch,
        events) or None. Never raises: a photo is never lost over auto-adjust."""
        try:
            skip_cfg = dict(cfg["schedule"]["skip_dark"], enabled=True)  # lights-on detection only
            is_light = dark_reason(brightness, lux, skip_cfg) is None
            with self._aa_lock:
                self._aa.observe_light(ts, is_light)
                return self._aa.process_frame(ts, image, metadata, cfg["camera"])
        except Exception:
            log.exception("auto_adjust frame processing failed")
            return None

    def _auto_adjust_apply(self, res) -> None:
        """Apply the decisions taken on the last frame (logged; effective from the next capture)."""
        if not res:
            return
        try:
            if res.get("camera_patch"):
                self._apply_config({"camera": res["camera_patch"]}, event="auto_adjust",
                                   details={"adjustments": res.get("changes") or []})
            for ev in res.get("events") or []:
                if ev.get("event") != "auto_adjust":  # adjustments are in the row above
                    self.log_event(ev["event"], ev.get("details") or {})
        except Exception as e:
            log.exception("applying auto_adjust changes failed")
            self.log_event("auto_adjust_failed", {"error": str(e), "changes": res.get("changes")})

    def _auto_daily_if_due(self, now=None, reason: str = "lights_on") -> bool:
        """Run the 'daily' re-calibration if it is due (lights on + settled). True if new values
        were locked. Called before scheduled captures (capture lock held)."""
        now = time.time() if now is None else now
        with self._aa_lock:
            parts = self._aa.due_daily(now)
        if not parts:
            return False
        return self._run_daily(parts, reason)

    def _run_daily(self, parts, reason: str) -> bool:
        now = time.time()
        with self._aa_lock:
            modes = {k: self._aa.cfg[k] for k in ("white_balance", "exposure", "focus")}
        try:
            out = self.calibrate(parts=list(parts), event="auto_adjust_daily",
                                 extra={"reason": reason, "modes": modes})
        except Exception as e:
            log.exception("daily auto_adjust calibration failed")
            self._aa_last_daily = {"timestamp_utc": _utc_iso(now), "parts": list(parts), "ok": False, "error": str(e)}
            self.log_event("auto_adjust_daily_failed", {"parts": list(parts), "reason": reason, "error": str(e)})
            with self._aa_lock:  # don't retry on every frame: next chance is the next light period
                self._aa.daily_done(now)
            self._save_aa_state()
            return False
        rep = out.get("calibration") or {}
        with self._aa_lock:
            self._aa.daily_done(now, rep)
            if "white_balance" in parts:
                self._aa.set_wb_lock(now, "daily", {"colour_gains": (rep.get("locked") or {}).get(
                    "white_balance", {}).get("colour_gains"), "note": "daily AWB after lights-on"})
        self._aa_last_daily = {"timestamp_utc": _utc_iso(now), "parts": list(parts), "ok": True,
                               "settled": rep.get("settled")}
        self._save_aa_state()
        return True

    def set_colour_and_lock(self, card: bool = False, exposure: bool = True) -> dict:
        """One-tap "Set colour & lock": run AWB (and AE) until settled, then lock. If a grey /
        white card is in view (refpatch markers / a card near the centre) the gains are corrected
        so the card is neutral ("card"-referenced), else the AWB gains are locked ("awb").
        ``card``: the user says a card is held in view (recorded; a warning if none is found).
        Returns the new config plus ``calibration`` (one events.csv row: set_colour_lock)."""
        parts = ("exposure", "white_balance") if exposure else ("white_balance",)
        with self._capture_lock:
            res = self.camera.calibrate(parts=parts)
            cam_patch = self._calibration_patch(parts, res)
            if "white_balance" not in cam_patch:
                raise RuntimeError("white balance calibration returned no colour gains")
            old_cfg = self.cfg
            trial = config_mod.deep_merge(old_cfg["camera"], cam_patch)
            image = None
            try:  # a frame taken WITH the AWB gains (not saved), to look for the card
                self.camera.configure(trial, old_cfg["live"])
                image, _md = self.camera.preview_image(640)
            except Exception:
                log.exception("set colour & lock: preview frame failed; locking AWB gains")
            finally:
                try:
                    self.camera.configure(old_cfg["camera"], old_cfg["live"])
                except Exception:
                    log.exception("restoring camera settings failed")
            with self._aa_lock:
                lim = self._aa.cfg["wb_reference"]
                refpatch = self._aa.refpatch
            one = autoadjust.one_tap_white_balance(cam_patch["white_balance"]["colour_gains"], image,
                                                   refpatch=refpatch, min_gain=lim["min_gain"],
                                                   max_gain=lim["max_gain"])
            cam_patch["white_balance"]["colour_gains"] = one["colour_gains"]
            card_info = None
            if one["card"]:
                c = one["card"]
                card_info = {k: c.get(k) for k in ("source", "roi", "mean_rgb", "error_pct", "quality")}
            report = {
                "parts": list(parts),
                "settled": res.get("settled"),
                "settle_s": res.get("settle_s"),
                "referenced": one["referenced"],
                "awb_gains": one["awb_gains"],
                "colour_gains": one["colour_gains"],
                "as_shot_neutral": one["as_shot_neutral"],
                "card": card_info,
                "card_requested": bool(card),
                "note": one["note"],
                "locked": cam_patch,
            }
            if card and one["referenced"] != "card":
                report["warning"] = ("No grey/white card was recognised in the frame: the camera's own "
                                     "white balance was locked instead. Hold the card flat, filling the "
                                     "middle of the picture, and try again - or keep this result.")
            self._apply_config({"camera": cam_patch}, event="set_colour_lock", details=report)
            now = time.time()
            with self._aa_lock:
                self._aa.set_wb_lock(now, one["referenced"], one)
            self._save_aa_state()
        return dict(self.cfg, calibration=report)

    def set_reference_roi(self, roi) -> dict:
        """Set (fractions [x0, y0, x1, y1] of the live view) or clear (None) the grey reference
        patch; logged. Raises ValueError for a bad box."""
        roi = autoadjust.validate_roi(roi)
        self._apply_config({"camera": {"auto_adjust": {"reference_roi": roi}}}, event="auto_adjust_roi",
                           details={"roi": roi})
        return self.auto_adjust_status()

    def patch_readout(self, width: int = 640) -> dict:
        """Live measurement of the reference patch on a fresh preview frame (nothing saved)."""
        img, md = self.camera.preview_image(width)
        g = md.get("ColourGains")
        gains = [float(g[0]), float(g[1])] if isinstance(g, (list, tuple)) and len(g) >= 2 else \
            list(self.cfg["camera"]["white_balance"]["colour_gains"])
        with self._aa_lock:
            st = self._aa.measure_patch(img, gains)
            roi = self._aa.cfg["reference_roi"]
        return {"patch": st, "roi": roi, "colour_gains": [round(x, 4) for x in gains],
                "timestamp_utc": _utc_iso(time.time())}

    def recalibrate_now(self) -> dict:
        """'Recalibrate now': re-run the daily calibration immediately (daily modes) and restart
        the reference / bounded loops. Logged."""
        with self._aa_lock:
            self._aa.recalibrate_now()
            parts = self._aa.daily_parts()
        ran = False
        if parts:
            with self._capture_lock:
                ran = self._run_daily(parts, "manual")
        else:
            self.log_event("auto_adjust_recalibrate", {"note": "reference/bounded loops restarted"})
        return dict(self.auto_adjust_status(), ran=ran, parts=list(parts))

    def auto_adjust_status(self) -> dict:
        cfg = self.cfg
        cam = cfg["camera"]
        with self._aa_lock:
            st = self._aa.status(time.time())
            last = copy.deepcopy(self._aa.last_sidecar)
        af = st["af_capable"]
        return dict(st, config=cam["auto_adjust"], hints=autoadjust.MODE_HINTS,
                    recommended=autoadjust.recommended_modes(af), raw_note=autoadjust.RAW_NOTE,
                    raw_enabled=cam["raw"]["enabled"], last_daily=self._aa_last_daily,
                    current={"white_balance": cam["white_balance"], "exposure": cam["exposure"],
                             "focus": cam["focus"]},
                    last_frame=last)

    def update_config(self, patch: dict) -> dict:
        self._apply_config(patch)
        return self.cfg

    def _apply_config(self, patch: dict, event: str = "config_change", details=None) -> dict:
        """Validate + apply a config patch; log the change to events.csv. Returns the diff."""
        if not isinstance(patch, dict):
            raise ValueError("config update must be a JSON object")
        _check_known_keys(patch, config_mod.DEFAULTS)
        with self._update_lock:
            old = self.cfg
            new = validate_config(config_mod.deep_merge(old, patch), mem_mb=mem_total_mb())
            if new["camera"] != old["camera"] or new["live"] != old["live"]:
                try:
                    self.camera.configure(new["camera"], new["live"])
                except Exception as e:
                    log.exception("camera rejected new settings")
                    try:
                        self.camera.configure(old["camera"], old["live"])
                    except Exception:
                        log.exception("restoring previous camera settings failed")
                    raise ValueError(f"camera rejected the new settings: {e}") from e
            config_mod.save(self.config_path, new)
            with self._cfg_lock:
                self._cfg = new
            if new["storage"] != old["storage"] or new["camera_id"] != old["camera_id"]:
                self._usb_checked = 0.0  # re-probe the stick with the new settings
            if new["data_dir"] != old["data_dir"]:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                count, last = self._scan_existing()
                with self._state_lock:
                    self._count, self._last = count, last
        self._wake.set()
        log.info("configuration updated: %s", json.dumps(patch, default=str))

        diff = config_diff(old, new)
        enabled = diff.pop("schedule.enabled", None)
        if enabled is not None:
            self.log_event("schedule_resumed" if enabled[1] else "schedule_paused", {})
        if details is not None:
            self.log_event(event, dict(details, changes=diff))
        elif diff:
            self.log_event(event, {"changes": diff})
        self._auto_adjust_config_changed(old, new)
        return diff

    def calibrate(self, parts=None, event: str = "calibrate", extra=None) -> dict:
        """Run AE / AWB / AF once (all, or only the given ``parts``), then lock the measured
        values as manual settings. Returns the new config plus a ``calibration`` report
        (``settled`` is False if AE/AWB were still changing when the values were taken).
        ``event`` / ``extra``: events.csv event name and extra details (auto_adjust daily runs)."""
        parts = normalize_parts(parts)
        res = self.camera.calibrate(parts=parts)
        cam_patch = self._calibration_patch(parts, res)
        if not cam_patch:
            raise RuntimeError("calibration returned no usable values")
        log.info("calibration result: %s", res)
        report = {
            "parts": list(parts),
            "settled": res.get("settled"),
            "settle_s": res.get("settle_s"),
            "af_success": res.get("af_success"),
            "focus_fom": res.get("focus_fom"),
            "locked": cam_patch,
        }
        if extra:
            report.update(extra)
        self._apply_config({"camera": cam_patch}, event=event, details=report)
        if "white_balance" in parts and event == "calibrate":
            with self._aa_lock:
                self._aa.set_wb_lock(time.time(), "awb", {"colour_gains": cam_patch.get("white_balance", {}).get("colour_gains"),
                                                          "note": "Calibrate & lock (camera AWB)"})
            self._save_aa_state()
        return dict(self.cfg, calibration=report)

    @staticmethod
    def _calibration_patch(parts, res: dict) -> dict:
        """camera-config patch locking the values a camera.calibrate() run measured."""
        cam_patch = {}
        if "exposure" in parts and res.get("exposure_time_us") is not None and res.get("analogue_gain") is not None:
            cam_patch["exposure"] = {
                "mode": "manual",
                "exposure_time_us": int(round(float(res["exposure_time_us"]))),
                "analogue_gain": round(max(1.0, float(res["analogue_gain"])), 4),
            }
        gains = res.get("colour_gains")
        if "white_balance" in parts and gains:
            cam_patch["white_balance"] = {"mode": "manual", "colour_gains": [round(float(gains[0]), 4),
                                                                             round(float(gains[1]), 4)]}
        if "focus" in parts and res.get("lens_position") is not None:
            cam_patch["focus"] = {"mode": "manual", "lens_position": round(float(res["lens_position"]), 4)}
        return cam_patch

    # -- exposure check / settings transfer ---------------------------------------
    def preview_stats(self, width: int = STATS_WIDTH) -> dict:
        """Histogram + clipping of a fresh preview frame (nothing is saved). On demand only."""
        img, md = self.camera.preview_image(width)
        stats = exposure_stats(img)
        keep = ("ExposureTime", "AnalogueGain", "ColourGains", "Lux", "LensPosition", "FocusFoM",
                "SensorTemperature")
        out = {"metadata": {k: md.get(k) for k in keep if md.get(k) is not None}}
        out.update(stats)
        out["MeanBrightness"] = image_brightness(img)
        out["warning"] = exposure_warning(stats)
        out["thresholds"] = {"clip_high": CLIP_HIGH, "clip_low": CLIP_LOW,
                             "warn_high_pct": CLIP_WARN_HIGH_PCT, "warn_low_pct": CLIP_WARN_LOW_PCT}
        out["timestamp_utc"] = _utc_iso(time.time())
        return out

    def export_settings(self) -> dict:
        """The camera + schedule sections for copying to another camera (no camera_id,
        data_dir, web, storage or live settings)."""
        cfg = self.cfg
        doc = {"trellis_settings_export": {
            "version": 1, "software_version": __version__, "camera_id": cfg["camera_id"],
            "exported_utc": _utc_iso(time.time()), "sections": list(EXPORT_SECTIONS)}}
        for sec in EXPORT_SECTIONS:
            doc[sec] = cfg[sec]
        return doc

    def import_settings(self, doc) -> dict:
        """Apply an export_settings() document through the normal validation. ``schedule.enabled``
        is not imported (the target camera keeps running / paused as it is). Returns
        {"config", "changes", "ignored"}; raises ValueError."""
        if not isinstance(doc, dict):
            raise ValueError("settings file must contain a mapping (JSON object / YAML document)")
        patch, ignored = {}, []
        for key, value in doc.items():
            if key in EXPORT_SECTIONS:
                if not isinstance(value, dict):
                    raise ValueError(f"'{key}' must be a mapping")
                patch[key] = copy.deepcopy(value)
            elif key != "trellis_settings_export":
                ignored.append(key)
        if not patch:
            raise ValueError("no 'camera' or 'schedule' section found in the settings file")
        if isinstance(patch.get("schedule"), dict) and "enabled" in patch["schedule"]:
            patch["schedule"].pop("enabled")
            ignored.append("schedule.enabled")
        meta = doc.get("trellis_settings_export") if isinstance(doc.get("trellis_settings_export"), dict) else {}
        diff = self._apply_config(patch, event="config_import", details={
            "source_camera_id": meta.get("camera_id"), "source_exported_utc": meta.get("exported_utc"),
            "ignored": ignored})
        return {"config": self.cfg, "changes": diff, "ignored": ignored}

    # -- status -------------------------------------------------------------------
    def status(self) -> dict:
        cfg = self.cfg
        sched = cfg["schedule"]
        now = time.time()
        next_ts = None
        if sched["enabled"]:
            running = self._thread is not None and self._thread.is_alive()
            next_ts = self._next if running else None
            if next_ts is None:
                try:
                    next_ts = next_capture_time(now, sched["interval_seconds"], sched["active_hours"])
                except ValueError:
                    next_ts = None
        with self._state_lock:
            last = copy.deepcopy(self._last)
            count = self._count
            error = self._error
            last_light = copy.deepcopy(self._last_light)
            last_skip = copy.deepcopy(self._last_skip)
            skipped_dark = self._skipped_dark
            raw_count = self._raw_count
        cam = cfg["camera"]
        jpeg_mb = None
        if isinstance(last, dict) and last.get("path"):
            try:
                where = last.get("stored_on") or last.get("storage") or "sd"
                jpeg_mb = (self._dir_for(where, cfg) / last["path"]).stat().st_size / 1e6
            except (OSError, TypeError, ValueError):
                jpeg_mb = None
        storage = self.storage_status(cfg, jpeg_mb)
        # disk_free_mb / storage_estimate describe the ACTIVE medium (USB stick or SD card).
        active = storage["usb"] if storage["active"] == "usb" else storage["sd"]
        free_mb = active.get("free_mb")
        if storage["error"] and not error:
            error = storage["error"]
        frames_eff, cap_warning = effective_frames(cam["averaging"]["frames"], mem_total_mb())
        return {
            "skip_dark": sched["skip_dark"],
            "last_light": last_light,
            "last_skip": last_skip,
            "skipped_dark_count": skipped_dark,
            "camera_id": cfg["camera_id"],
            "version": __version__,
            "mock": self.mock,
            "enabled": sched["enabled"],
            "interval_seconds": sched["interval_seconds"],
            "active_hours": sched["active_hours"],
            "in_active_hours": in_active_hours(datetime.fromtimestamp(now), sched["active_hours"]),
            "next_capture_utc": _utc_iso(next_ts) if next_ts is not None else None,
            "last_capture": last,
            "capture_count": count,
            "disk_free_mb": free_mb,
            "error": error,
            "time_synced": ntp_synchronized(),
            "now_utc": _utc_iso(now),
            "timezone": system_timezone(),
            "utc_offset": utc_offset_str(now),
            "rtc_present": Path(RTC_DEVICE).exists(),
            # frame averaging / RAW (additive fields)
            "averaging_frames": cam["averaging"]["frames"],
            "averaging_frames_effective": frames_eff,
            "averaging_warning": cap_warning or (
                "Averaging with AUTO exposure: frames may differ in brightness - lock the exposure "
                "(Calibrate & lock)" if frames_eff > 1 and cam["exposure"]["mode"] != "manual" else None),
            "raw_enabled": cam["raw"]["enabled"],
            "raw_every_n": cam["raw"]["every_n"],
            "raw_supported": bool(getattr(self.camera, "raw_supported", False)),
            "raw_saved_count": raw_count,
            "storage_estimate": storage_estimate(cfg, free_mb, jpeg_mb, min_free_mb=active.get("min_free_mb")),
            # USB-stick storage (additive): active medium, warnings, both media, migration
            "storage": storage,
            "storage_medium": storage["active"],
            "storage_warning": storage["warning"] or storage["raw_warning"],
            # automatic camera-setting adjustment (additive)
            "auto_adjust": self._auto_adjust_brief(),
        }

    def _auto_adjust_brief(self) -> dict:
        try:
            with self._aa_lock:
                st = self._aa.status(time.time())
                lock = st.get("wb_lock")
            return {k: st.get(k) for k in ("modes", "af_capable", "patch_error_pct", "patch_valid", "patch_reason",
                                           "daily_last_done", "lights_on_since", "warnings", "reference_roi")} | {
                "wb_referenced": (lock or {}).get("referenced"), "last_daily": self._aa_last_daily}
        except Exception:
            log.exception("auto_adjust status failed")
            return {}
