"""Capture service: wall-clock aligned scheduler, storage layout, metadata, config updates.

Storage layout (the desktop renderer relies on it)::

    <data_dir>/YYYY-MM-DD/<camera_id>_YYYYMMDDTHHMMSSZ.jpg     (folder = local date, name = UTC)
    <data_dir>/YYYY-MM-DD/<camera_id>_YYYYMMDDTHHMMSSZ.json    (sidecar)
    <data_dir>/.thumbs/YYYY-MM-DD/<camera_id>_YYYYMMDDTHHMMSSZ.jpg
    <data_dir>/captures.csv
    <data_dir>/skipped.csv      (scheduled slots skipped because the scene was dark)
    <data_dir>/events.csv       (calibrations, settings changes, pause/resume, clock sets, restarts)

With ``storage.usb.enabled`` (the default) the same layout lives on the active USB stick at
``<mount_point>/<stick key>/trellis-data/<camera_id>/``: any stick is used (no label needed), the one
with the most free space becomes active and stays active until it is removed, fails, is ejected or
full; ``data_dir`` (SD card) is the fallback. Each medium keeps its own CSVs next to its photos;
photos on the SD card are moved to a stick (with their CSV rows) automatically
(``storage.usb.auto_migrate``) or with "Move photos from SD to USB" (migrate_to_usb).
"""

from __future__ import annotations

import contextlib
import copy
import csv
import errno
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
from . import timelapse as timelapse_mod
from . import camera as camera_mod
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
FRAME_NAME_MAX_WAIT_S = 1.1  # longest wait for the next whole second (1 s file-name resolution)
CLOCK_STEP_S = 30.0  # wall clock vs. monotonic drift beyond this while waiting = clock stepped
# Watchdog (see CaptureService.start_watchdog): a hung or dead camera makes the process exit so
# systemd (Restart=always) starts it again with a fresh camera stack.
WATCHDOG_POLL_S = 10.0  # health check + systemd WATCHDOG=1 heartbeat period
WATCHDOG_MIN_STALL_S = 600.0  # no capture outcome for max(3 x interval, this) = stalled
WATCHDOG_INTERVALS = 3
WATCHDOG_HUNG_S = 600.0  # one capture / calibration holding the camera this long = hung
WATCHDOG_REOPEN_AFTER = 3  # consecutive camera errors before one in-process camera re-open
WATCHDOG_MAX_ERRORS = 5  # consecutive camera errors before the process exits
WATCHDOG_EXIT_CODE = 3
# Camera health (works with the schedule OFF: previews, quality checks, the live view count too).
# Every camera call is bounded (camera.FRAME_TIMEOUT_S); these decide when to act on timeouts.
CAMERA_TIMEOUTS_REOPEN = 3  # consecutive timed-out camera calls -> re-open the camera in-process
CAMERA_STALL_S = 30.0  # camera calls attempted but none succeeded for this long -> re-open
CAMERA_ACTIVE_S = 60.0  # "being attempted" = an attempt within this window (or a live viewer)
CAMERA_BUSY_STALL_S = 120.0  # callers kept failing to get the camera lock this long = lock holder wedged
CAMERA_REOPEN_TIMEOUT_S = 30.0  # the re-open + one test frame must finish within this, else exit
CAMERA_REOPEN_WINDOW_S = 180.0  # not responding again this soon after a re-open -> exit (systemd restart)
CAMERA_ALERT_CODE = "camera_not_responding"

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
MIGRATE_THROTTLE_S = 0.02  # pause between migrated photos (low priority next to captures)
CAPTURE_DELAY_LOG_S = 1.0  # a capture that waited longer than this for the camera lock is logged
ENOSPC_CLEAR_MB = 100.0  # a stick that hit "no space left" is used again once this much more is free
NEARLY_FULL_DAYS = 1.0  # storage alert usb_nearly_full: less than this many days of capture left ...
NEARLY_FULL_PCT = 5.0  # ... or less than this % free on the active stick
ALERT_EVENT_CODES = ("usb_full", "usb_nearly_full", "all_full")  # logged to events.csv once per episode
USB_USED_MARKER = ".usb-used"  # in data_dir: a stick has been used by this camera (see _usb_expected)
# Sharpness drift alert ("Pictures are getting blurry"): the median zone sharpness of saved photos'
# thumbnails vs the first photos after the setup wizard (see SharpnessDrift).
DRIFT_STATE_NAME = ".sharpness_drift.json"  # in data_dir (SD card)
DRIFT_DROP = 0.25  # alert when sharpness is more than 25 % below the reference ...
DRIFT_CHECKS = 3  # ... in this many consecutive checks
DRIFT_CLEAR = 0.15  # cleared again when a check is within 15 % of the reference (hysteresis)
DRIFT_MIN_INTERVAL_S = 3600.0  # at most one check per hour (the reference photos: every photo)
DRIFT_ANCHOR_N = 3  # photos after setup whose median sharpness becomes the reference
DRIFT_BRIGHTNESS_TOL = 0.4  # photos more than 40 % brighter / darker than the reference are not compared
DRIFT_GRID = 3
DRIFT_FIX_URL = "/setup?step=5"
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


def sd_notify(message: str) -> bool:
    """Send ``message`` (e.g. "READY=1", "WATCHDOG=1") to systemd's $NOTIFY_SOCKET without the
    python-systemd package. No-op (False) when not run by systemd or on platforms without
    AF_UNIX. Never raises."""
    addr = os.environ.get("NOTIFY_SOCKET")
    family = getattr(socket, "AF_UNIX", None)
    if not addr or family is None:
        return False
    if addr.startswith("@"):  # abstract namespace
        addr = "\0" + addr[1:]
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.settimeout(1.0)
            sock.sendto(message.encode("utf-8"), addr)
        return True
    except OSError as e:
        log.debug("sd_notify(%s) failed: %s", message, e)
        return False


def watchdog_enabled_by_systemd() -> bool:
    """True if systemd expects WATCHDOG=1 heartbeats from this process (WatchdogSec= set)."""
    if not os.environ.get("WATCHDOG_USEC"):
        return False
    pid = os.environ.get("WATCHDOG_PID")
    return not pid or pid == str(os.getpid())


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
    st["usb"]["migrate_reserve_mb"] = _num("storage.usb.migrate_reserve_mb", st["usb"].get("migrate_reserve_mb"),
                                           minimum=0)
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
    c["timelapse"] = timelapse_mod.validate_config(c.get("timelapse"))
    exp = c.get("experiment")
    if isinstance(exp, dict) and (exp.get("camera_height_mm") is not None or exp.get("lens_focal_mm") is not None):
        from .setup_wizard import validate_camera_height  # lazy, as above
        exp.update(validate_camera_height(exp))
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


def _flat_numbers(v) -> list:
    """Zone values in any nesting (list of rows, numpy array, {"zones": ...}) -> flat float list."""
    if isinstance(v, dict):
        v = v.get("zones", v.get("sharpness"))
    if hasattr(v, "tolist"):
        v = v.tolist()
    out = []
    if isinstance(v, (list, tuple)):
        for x in v:
            if isinstance(x, (list, tuple)) or hasattr(x, "tolist") or isinstance(x, dict):
                out.extend(_flat_numbers(x))
            elif isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x)):
                out.append(float(x))
    return out


def _zone_sharpness_fallback(luma, grid: int) -> list:
    """Variance of the Laplacian per zone of a grid x grid split (used when focus_tools is missing)."""
    import numpy as np

    g = np.asarray(luma, dtype=np.float32)
    lap = g[1:-1, :-2] + g[1:-1, 2:] + g[:-2, 1:-1] + g[2:, 1:-1] - 4.0 * g[1:-1, 1:-1]
    h, w = lap.shape
    out = []
    for r in range(grid):
        for c in range(grid):
            z = lap[r * h // grid:(r + 1) * h // grid, c * w // grid:(c + 1) * w // grid]
            out.append(float(z.var()) if z.size else 0.0)
    return out


def frame_sharpness(image, width=None, grid: int = DRIFT_GRID):
    """Zone sharpness of a (small) PIL image: {"zones": [grid*grid floats, row by row], "median",
    "brightness", "grid"} or None. Uses focus_tools.zone_sharpness when this build has it (the
    same numbers the wizard's focus step shows), else a variance-of-Laplacian fallback. Cheap:
    run on a thumbnail-sized copy (``width`` caps it), never on the full-resolution frame."""
    try:
        import numpy as np

        small = image
        if width and image.width > width:
            small = image.resize((int(width), max(1, round(image.height * width / image.width))))
        luma = np.asarray(small.convert("L"), dtype=np.float32)
        if luma.shape[0] < 3 * grid or luma.shape[1] < 3 * grid:
            return None
        zones = None
        try:
            from . import focus_tools  # optional module (wizard focus tools)

            zones = _flat_numbers(focus_tools.zone_sharpness(luma, grid))
        except Exception:
            zones = None
        if not zones or len(zones) != grid * grid:
            zones = _zone_sharpness_fallback(luma, grid)
        med = float(np.median(np.asarray(zones)))
        return {"zones": [round(z, 3) for z in zones], "median": round(med, 3),
                "brightness": round(float(luma.mean()), 2), "grid": grid}
    except Exception:
        log.exception("frame sharpness failed")
        return None


class SharpnessDrift:
    """Pure logic of the "Pictures are getting blurry" alert (no I/O; the service feeds it).

    Reference: the median of the first DRIFT_ANCHOR_N comparable photos after the setup wizard (the
    wizard's preview-frame baseline is kept for the report: a preview frame is scaled by the ISP,
    a thumbnail from the full-resolution photo, so only photos are compared with photos). Then at
    most one check per ``min_interval_s``: a photo whose median zone sharpness is more than ``drop``
    below the reference counts as blurred; ``checks`` blurred checks in a row raise the alert, one
    check within ``clear`` of the reference clears it. Photos darker than 1.5x the dark-skip
    threshold or with a brightness more than DRIFT_BRIGHTNESS_TOL off the reference's are ignored
    (lights off / dimming: not a focus problem). ``observe`` returns "raised", "cleared" or None."""

    def __init__(self, drop=DRIFT_DROP, clear=DRIFT_CLEAR, checks=DRIFT_CHECKS,
                 min_interval_s=DRIFT_MIN_INTERVAL_S, anchor_n=DRIFT_ANCHOR_N, state=None):
        self.drop, self.clear, self.checks = float(drop), float(clear), int(checks)
        self.min_interval_s, self.anchor_n = float(min_interval_s), int(anchor_n)
        self.reset()
        if isinstance(state, dict):
            self.load(state)

    def reset(self, baseline=None) -> None:
        self.baseline = baseline if isinstance(baseline, dict) else None
        self.anchor = None  # reference median sharpness of the run
        self.anchor_brightness = None
        self._anchor = []  # (median, brightness) of the reference photos so far
        self.last_check_ts = None
        self.bad_run = 0
        self.active = False
        self.last = None  # {"timestamp", "median", "drop_pct", "ignored"?}

    def state(self) -> dict:
        return {"baseline": self.baseline, "anchor": self.anchor, "anchor_brightness": self.anchor_brightness,
                "anchor_samples": [list(x) for x in self._anchor], "last_check_ts": self.last_check_ts,
                "bad_run": self.bad_run, "active": self.active, "last": self.last}

    def load(self, st: dict) -> None:
        def num(v):
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
        self.baseline = st.get("baseline") if isinstance(st.get("baseline"), dict) else None
        self.anchor = num(st.get("anchor"))
        self.anchor_brightness = num(st.get("anchor_brightness"))
        self._anchor = [(float(a), float(b)) for a, b in (st.get("anchor_samples") or [])
                        if num(a) is not None and num(b) is not None][: self.anchor_n]
        self.last_check_ts = num(st.get("last_check_ts"))
        self.bad_run = int(st.get("bad_run") or 0)
        self.active = bool(st.get("active")) and self.anchor is not None
        self.last = st.get("last") if isinstance(st.get("last"), dict) else None

    def due(self, ts: float) -> bool:
        """Worth measuring this photo? (every photo until the reference is set, then hourly)"""
        if self.anchor is None:
            return True
        return self.last_check_ts is None or ts - self.last_check_ts >= self.min_interval_s

    def drop_pct(self, median):
        if not self.anchor or median is None:
            return None
        return round(max(0.0, 1.0 - float(median) / self.anchor) * 100.0, 1)

    def observe(self, ts: float, median, brightness=None, dark_brightness=None):
        if not isinstance(median, (int, float)) or not math.isfinite(median) or median < 0:
            return None
        if isinstance(brightness, (int, float)) and isinstance(dark_brightness, (int, float)) \
                and dark_brightness > 0 and brightness < 1.5 * dark_brightness:
            self.last = {"timestamp": ts, "median": median, "ignored": "dark"}
            return None
        if self.anchor is None:
            self._anchor.append((float(median), float(brightness) if isinstance(brightness, (int, float)) else 0.0))
            if len(self._anchor) >= self.anchor_n:
                meds = sorted(m for m, _b in self._anchor)
                brs = sorted(b for _m, b in self._anchor)
                self.anchor = meds[len(meds) // 2]
                self.anchor_brightness = brs[len(brs) // 2] or None
                self.last_check_ts = ts
            self.last = {"timestamp": ts, "median": median, "reference_photos": len(self._anchor)}
            return None
        if self.anchor <= 0:
            return None
        if isinstance(brightness, (int, float)) and self.anchor_brightness \
                and abs(brightness / self.anchor_brightness - 1.0) > DRIFT_BRIGHTNESS_TOL:
            self.last = {"timestamp": ts, "median": median, "ignored": "brightness"}
            return None
        self.last_check_ts = ts
        drop = 1.0 - float(median) / self.anchor
        self.last = {"timestamp": ts, "median": median, "drop_pct": self.drop_pct(median)}
        if drop > self.drop:
            self.bad_run += 1
        else:
            self.bad_run = 0
        if not self.active and self.bad_run >= self.checks:
            self.active = True
            return "raised"
        if self.active and drop < self.clear:
            self.active = False
            self.bad_run = 0
            return "cleared"
        return None

    def alert(self):
        """The storage.alerts entry while active, else None."""
        if not self.active:
            return None
        pct = (self.last or {}).get("drop_pct")
        pct = round(pct) if isinstance(pct, (int, float)) else round(self.drop * 100)
        return {"level": "warning", "code": "sharpness_drift", "active": True,
                "message": f"Pictures are getting blurry (−{pct}% sharpness since setup) — condensation, "
                           "a bump, or the lens moved?",
                "action": "Re-run Focus in the setup wizard", "fix_url": DRIFT_FIX_URL, "drop_pct": pct}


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


def _lower_thread_priority() -> None:
    """Best effort: nice 10 + idle I/O class for the calling thread (Linux; no-op elsewhere)."""
    if os.name != "posix":
        return
    tid = threading.get_native_id()
    try:
        os.setpriority(os.PRIO_PROCESS, tid, 10)
    except (OSError, AttributeError):
        pass
    try:
        subprocess.run(["ionice", "-c", "3", "-p", str(tid)], capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def remaining_run_days(cfg: dict, now=None):
    """Days of the planned run still to come: experiment.planned_days minus the days since
    experiment.start_utc (else setup_utc); the whole run if it has not started. None: no plan."""
    exp = cfg.get("experiment") or {}
    planned = exp.get("planned_days")
    if not isinstance(planned, (int, float)) or isinstance(planned, bool) or planned <= 0:
        return None
    start = _parse_utc(exp.get("start_utc")) or _parse_utc(exp.get("setup_utc"))
    now = time.time() if now is None else now
    if start is None or start > now:
        return float(planned)
    return max(0.0, float(planned) - (now - start) / 86400.0)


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


def fmt_left(days, prefix="about "):
    """Time left for people: under 1 h "less than 1 h", under 2 days "about N h", else "about N days"
    (the same rule as the web pages' fmtLeft and the BLE status). None for an unknown value."""
    if not isinstance(days, (int, float)):
        return None
    hours = days * 24.0
    if hours < 1:
        return "less than 1 h"
    if days < 2:
        return f"{prefix}{round(hours):.0f} h"
    return f"{prefix}{days:.0f} days"


def _parse_utc(v):
    try:
        return datetime.strptime(str(v)[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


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

        # Watchdog bookkeeping (always kept; acted on only once start_watchdog() ran - __main__).
        self._wd_lock = threading.Lock()
        self._wd_last_ok = time.monotonic()  # last capture outcome that proves the pipeline works
        self._wd_busy = {}  # token -> (operation, monotonic start) of camera work in progress
        self._wd_errors = 0  # consecutive camera errors (reset by any good outcome)
        self._wd_reopened = False  # one in-process re-open per error streak
        self._wd_thread = None
        self._wd_exit = None  # callable(code) when the watchdog is armed
        self._wd_systemd = False
        self.watchdog_poll_s = WATCHDOG_POLL_S
        self.watchdog_min_stall_s = WATCHDOG_MIN_STALL_S
        self.watchdog_hung_s = WATCHDOG_HUNG_S
        self.watchdog_max_errors = WATCHDOG_MAX_ERRORS
        self.watchdog_reopen_after = WATCHDOG_REOPEN_AFTER
        # Camera health watchdog (see _wd_camera_step): state "ok" | "not_responding" |
        # "recovering" | "restarting"; tests shorten the limits.
        self._cam_state = "ok"
        self._cam_reopen_at = None  # monotonic time of the last health re-open
        self._cam_problem = None  # what was wrong at the last re-open / exit
        self._cam_error_set = False  # self._error currently holds the camera message
        self.camera_timeouts_reopen = CAMERA_TIMEOUTS_REOPEN
        self.camera_stall_s = CAMERA_STALL_S
        self.camera_active_s = CAMERA_ACTIVE_S
        self.camera_busy_stall_s = CAMERA_BUSY_STALL_S
        self.camera_reopen_timeout_s = CAMERA_REOPEN_TIMEOUT_S
        self.camera_reopen_window_s = CAMERA_REOPEN_WINDOW_S
        # Hung-camera drill: while <config dir>/simulate-camera-hang exists, camera calls hang.
        if hasattr(camera, "fault_file"):
            camera.fault_file = self.config_path.parent / camera_mod.FAULT_FILE_NAME

        # USB-stick storage state (see usb_storage.py)
        self._csv_lock = threading.RLock()  # captures.csv appends vs. migration merges
        self._usb_refresh_lock = threading.RLock()
        self._usb = {"enabled": False, "usable": False, "reason": "disabled"}
        self._usb_checked = 0.0  # monotonic time of the last probe
        self._usb_was_usable = None  # None = not probed yet
        self._usb_active = None  # key of the stick photos go to (None = no usable stick)
        self._usb_seen = set()  # stick keys mounted at the previous probe (prefer_new_larger)
        self._usb_last_sticks = {}  # key -> state at the previous probe (for usb_switched "from")
        self._usb_usable_keys = set()  # keys usable at the previous probe (auto_migrate trigger)
        self._usb_switch_reason = None
        self._usb_mount_keys = {}  # key -> (key, device, uuid) of the mount the write test ran on
        self._usb_write = {}  # key -> (ok, message) of that write test
        self._usb_io_error = {}  # key -> I/O error while capturing to that stick
        self._usb_enospc = {}  # key -> free MB when a write failed with "no space left"
        self._usb_ejected = {}  # key -> {"device", "uuid", "label", "utc"} after a safe eject, until pulled
        self._usb_ejecting = set()
        self._usb_marker = {}
        self._usb_mount_try = 0.0
        self._usb_thread = None
        self._auto_mig_thread = None
        self._mig_no_room_logged = False
        self._capture_pending = 0  # captures waiting for / holding the capture lock (migration yields)
        self._usb_used = None  # cached: has this camera ever saved to a stick? (USB_USED_MARKER)
        self._alerts_lock = threading.Lock()
        self._alerts_since = {}  # alert code -> UTC of the start of the current episode
        self._skipped_no_storage = 0
        self._counts_cache = {}  # medium -> (monotonic t, photo count)
        self._mig_lock = threading.Lock()
        self._mig_cancel = threading.Event()
        self._mig_thread = None
        self._mig = {"running": False, "total": 0, "done": 0, "failed": 0, "bytes": 0, "error": None,
                     "started_utc": None, "finished_utc": None, "cancelled": False}

        self.data_dir.mkdir(parents=True, exist_ok=True)
        # Timelapse MP4 (timelapse.py): nightly + on demand, in its own thread; video in
        # <data_dir>/timelapse/<experiment>/ (SD card), frames from every medium.
        self.timelapse = timelapse_mod.TimelapseService(
            lambda: self.cfg, self.storage_roots, lambda: self.data_dir / timelapse_mod.TL_DIR,
            self.config_path.parent, log_event=self.log_event)
        # "Pictures are getting blurry" alert (SharpnessDrift); its state survives restarts.
        self._drift_lock = threading.Lock()
        self._drift = SharpnessDrift(state=self._load_drift_state())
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
        """SD data_dir, or (medium "usb") the folder on the ACTIVE stick."""
        cfg = cfg or self.cfg
        if medium == "usb":
            return self._stick_dir(self._usb_active, cfg)
        return config_mod.data_dir(cfg)

    def storage_roots(self) -> list:
        """[(medium, Path)] the web UI serves photos from: the folders on every mounted stick (the
        active one first; also read-only / full ones), then the SD data_dir."""
        cfg = self.cfg
        roots = []
        usb = self._usb_state(cfg)
        sticks = sorted(usb.get("sticks") or [], key=lambda s: not s.get("active"))
        for s in sticks:
            if s.get("mounted") and s.get("label_ok") and not s.get("stale"):
                d = self._stick_dir(s["key"], cfg)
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
        self.timelapse.start()  # nightly trigger (no-op until timelapse.enabled)
        cam = self.cfg["camera"]
        self.log_event("service_start", {
            "version": __version__, "hostname": self._hostname, "mock": self.mock,
            "schedule_enabled": self.cfg["schedule"]["enabled"],
            "exposure": cam["exposure"], "white_balance": cam["white_balance"], "focus": cam["focus"],
        })
        log.info("scheduler started")

    def stop(self, join_timeout: float = 30.0) -> None:
        was_running = self._thread is not None and self._thread.is_alive()
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=join_timeout)
        self._thread = None
        self._mig_cancel.set()
        for t in (self._auto_mig_thread, self._mig_thread, self._usb_thread):
            if t is not None and t is not threading.current_thread():
                t.join(timeout=join_timeout)
        self._usb_thread = None
        self.timelapse.stop()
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
                if m == "usb" and not (self._usb_active and self._usb.get("mounted") and self._usb.get("writable")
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
                self._wd_ok()  # paused: nothing is expected of the camera
                self._wake.wait(60)
                continue
            interval = sched["interval_seconds"]
            now = time.time()
            mono = time.monotonic()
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
                self._wd_ok()  # no active hours at all: nothing to capture
                self._wake.wait(300)
                continue

            interrupted = False
            while not self._stop.is_set():
                wall = time.time()
                # The wait itself runs on the monotonic clock (Event.wait); the wall clock is
                # compared with it after every chunk so a step either way (NTP sync at boot,
                # phone clock sync, RTC correction) replans from the new time at once instead of
                # waiting for a slot computed from the old one.
                step = wall - (now + (time.monotonic() - mono))
                if abs(step) > CLOCK_STEP_S:
                    log.warning("wall clock stepped by %+.0f s while waiting; rescheduling", step)
                    interrupted = True
                    break
                remaining = slot - wall
                if remaining <= 0:
                    break
                if remaining > interval + LATE_SLOT_TOLERANCE_S:
                    self._wd_ok()  # outside the active hours: a deliberate pause, not a stall
                # wait in short chunks so wall-clock jumps are noticed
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
        t_req = time.monotonic()
        with self._state_lock:
            self._capture_pending += 1  # a running migration pauses between files
        try:
            with self._capture_lock, self._wd_busy_op(f"capture:{trigger}"):
                waited = time.monotonic() - t_req
                if waited > CAPTURE_DELAY_LOG_S:
                    self.log_event("capture_delayed", {"seconds": round(waited, 2), "trigger": trigger,
                                                       "migration_running": bool(self._mig.get("running"))})
                return self._capture_with_failover(trigger)
        finally:
            with self._state_lock:
                self._capture_pending -= 1

    # -- watchdog ---------------------------------------------------------------
    # A wedged libcamera call (capture_request / capture_metadata / autofocus_cycle never
    # returning) or a camera that only errors ("camera not configured" after a failed
    # reconfigure) leaves the process alive, so systemd's Restart=always never fires and a
    # multi-week timelapse silently stops. The watchdog thread (armed by __main__ via
    # start_watchdog) checks every few seconds and, when the pipeline is clearly stuck, logs
    # a watchdog_restart event and exits non-zero; systemd restarts the service. While healthy it
    # sends WATCHDOG=1 to systemd (WatchdogSec= in the unit), which covers a process so wedged
    # that even this thread stops running.
    @contextlib.contextmanager
    def _wd_busy_op(self, op: str):
        token = object()
        with self._wd_lock:
            self._wd_busy[token] = (op, time.monotonic())
        try:
            yield
        finally:
            with self._wd_lock:
                self._wd_busy.pop(token, None)

    def _wd_ok(self) -> None:
        """A capture outcome that proves the camera pipeline works (photo stored, dark / no-storage
        skip, low-disk refusal) or a deliberate pause (schedule paused, outside active hours)."""
        with self._wd_lock:
            self._wd_last_ok = time.monotonic()

    def _wd_camera_result(self, ok: bool) -> None:
        with self._wd_lock:
            if ok:
                self._wd_last_ok = time.monotonic()
                self._wd_errors = 0
                self._wd_reopened = False
            else:
                self._wd_errors += 1

    def _wd_try_reopen(self, cfg: dict, error: str) -> None:
        """After WATCHDOG_REOPEN_AFTER consecutive camera errors: close and re-open the camera
        once, in-process (caller holds _capture_lock). If that does not help, the watchdog exits
        after WATCHDOG_MAX_ERRORS errors."""
        with self._wd_lock:
            if self._wd_reopened or self._wd_errors < self.watchdog_reopen_after:
                return
            self._wd_reopened = True
            errors = self._wd_errors
        # bounded: on a wedged camera the re-open itself can hang (the watchdog then exits)
        ok, err = self._camera_reopen_bounded(cfg, take_lock=False, test_frame=False)
        if ok:
            self.log_event("camera_reopen", {"ok": True, "consecutive_errors": errors, "last_error": error})
        else:
            log.error("in-process camera re-open failed: %s", err)
            self.log_event("camera_reopen", {"ok": False, "consecutive_errors": errors, "last_error": error,
                                             "error": err})

    def watchdog_check(self, now=None):
        """None if healthy, else {"reason", ...details} why the service should be restarted."""
        now = time.monotonic() if now is None else now
        cfg = self.cfg
        sched = cfg["schedule"]
        with self._wd_lock:
            busy = list(self._wd_busy.values())
            last_ok, errors = self._wd_last_ok, self._wd_errors
        if errors >= self.watchdog_max_errors:
            return {"reason": "camera_errors", "consecutive_errors": errors, "last_error": self._error}
        for op, t0 in busy:
            if now - t0 > self.watchdog_hung_s:
                return {"reason": "camera_hung", "operation": op, "seconds": round(now - t0, 1),
                        "limit_s": self.watchdog_hung_s}
        if sched["enabled"]:
            limit = max(WATCHDOG_INTERVALS * float(sched["interval_seconds"]), self.watchdog_min_stall_s)
            if now - last_ok > limit:
                return {"reason": "no_capture", "seconds": round(now - last_ok, 1), "limit_s": limit,
                        "busy": [op for op, _ in busy], "last_error": self._error}
        thread = self._thread
        if thread is not None and not thread.is_alive() and not self._stop.is_set():
            return {"reason": "scheduler_dead"}
        return None

    # -- camera health (bounded camera calls; works with the schedule off) -----------------
    def _camera_health(self):
        fn = getattr(self.camera, "health", None)
        if not callable(fn):
            return None
        try:
            return fn()
        except Exception:
            log.exception("camera health check failed")
            return None

    def _camera_problem(self, h):
        """Why the camera counts as not responding (dict), or None. ``h``: camera.health()."""
        if not h:
            return None
        if (h.get("consecutive_timeouts") or 0) >= self.camera_timeouts_reopen:
            return {"why": "timeouts", "consecutive_timeouts": h["consecutive_timeouts"],
                    "last_timeout": h.get("last_timeout")}
        attempted = (h.get("last_attempt_age_s") is not None and h["last_attempt_age_s"] <= self.camera_active_s)
        failing = h.get("failing_for_s")
        if attempted and failing is not None and failing > self.camera_stall_s and \
                (h.get("stuck_calls") or h.get("consecutive_timeouts") or h.get("last_ok_age_s") is None
                 or h["last_ok_age_s"] > self.camera_stall_s):
            return {"why": "no_frame", "seconds": failing, "last_timeout": h.get("last_timeout")}
        stalled = h.get("live_stalled_s")
        if stalled is not None and stalled > self.camera_stall_s:
            return {"why": "live_stalled", "seconds": stalled}
        busy = h.get("busy_for_s")
        if busy is not None and busy > self.camera_busy_stall_s and \
                (h.get("last_ok_age_s") is None or h["last_ok_age_s"] > self.camera_busy_stall_s):
            return {"why": "lock_wedged", "seconds": busy}
        return None

    def _set_camera_error(self, on: bool) -> None:
        with self._state_lock:
            if on:
                if not self._error or self._cam_error_set:
                    self._error = camera_mod.CAMERA_NOT_RESPONDING
                    self._cam_error_set = True
            elif self._cam_error_set:
                if self._error == camera_mod.CAMERA_NOT_RESPONDING:
                    self._error = None
                self._cam_error_set = False

    def _camera_reopen_bounded(self, cfg: dict, take_lock: bool = True, test_frame: bool = True):
        """Close + re-open the camera and (``test_frame``) grab one test frame, all within
        camera_reopen_timeout_s (a wedged libcamera can block stop()/close() forever).
        ``take_lock``: hold _capture_lock meanwhile (False when the caller already holds it).
        Returns (ok, error message)."""
        box = {}

        def work():
            try:
                recover = getattr(self.camera, "recover", None) or self.camera.configure
                recover(cfg["camera"], cfg["live"])
                if test_frame:
                    self.camera.preview_image(160)  # proves frames flow again
                box["ok"] = True
            except Exception as e:  # noqa: BLE001
                box["error"] = f"{type(e).__name__}: {e}"

        if take_lock and not self._capture_lock.acquire(timeout=self.camera_reopen_timeout_s):
            return False, "a capture still holds the camera"
        try:
            t = threading.Thread(target=work, name="camera-reopen", daemon=True)
            t.start()
            t.join(self.camera_reopen_timeout_s)
            if t.is_alive():
                return False, f"re-opening the camera did not finish within {self.camera_reopen_timeout_s:g} s"
            if not box.get("ok"):
                return False, box.get("error") or "re-open failed"
            return True, None
        finally:
            if take_lock:
                self._capture_lock.release()

    def _wd_camera_step(self, now=None):
        """Camera health round of the watchdog: None if fine (or recovered by an in-process
        re-open), else a problem dict -> the watchdog exits and systemd restarts the service.
        Escalation: not responding -> re-open + test frame; re-open fails / times out, or the
        camera stops responding again within camera_reopen_window_s -> exit."""
        now = time.monotonic() if now is None else now
        h = self._camera_health()
        problem = self._camera_problem(h)
        if problem is None:
            if self._cam_state != "ok":
                self.log_event("camera_recovered", {"state_was": self._cam_state})
            self._cam_state = "ok"
            self._set_camera_error(False)
            return None
        self._cam_problem = dict(problem, health=h)
        self._set_camera_error(True)
        if self._cam_reopen_at is not None and now - self._cam_reopen_at < self.camera_reopen_window_s:
            self._cam_state = "restarting"
            return {"reason": "camera_not_responding", "after_reopen": True,
                    "seconds_since_reopen": round(now - self._cam_reopen_at, 1), **problem}
        self._cam_state = "recovering"
        log.error("camera not responding (%s): re-opening the camera", problem)
        self.log_event("camera_not_responding", dict(problem, action="reopen"))
        ok, error = self._camera_reopen_bounded(self.cfg)
        self.log_event("camera_reopen", {"ok": ok, "trigger": "health", "error": error, **problem})
        if not ok:
            self._cam_state = "restarting"
            return {"reason": "camera_not_responding", "reopen_error": error, **problem}
        self._cam_reopen_at = time.monotonic()
        self._cam_state = "ok"
        self._set_camera_error(False)
        log.warning("camera re-opened after it stopped responding")
        return None

    def camera_status(self) -> dict:
        """The camera block of /api/status: state + health numbers."""
        h = self._camera_health() or {}
        state = self._cam_state
        if state == "ok" and h and (h.get("stuck_calls") or self._camera_problem(h)):
            state = "not_responding"
        return {"state": state, "message": None if state == "ok" else camera_mod.CAMERA_NOT_RESPONDING,
                "health": h, "last_problem": self._cam_problem}

    def _camera_alerts(self) -> list:
        st = self.camera_status()
        if st["state"] == "ok":
            return []
        return [{"level": "critical", "code": CAMERA_ALERT_CODE, "active": True,
                 "message": camera_mod.CAMERA_NOT_RESPONDING + ": the camera stopped delivering pictures. "
                 "It is re-opened automatically; if that fails the camera service restarts (about 30 s).",
                 "state": st["state"]}]

    def watchdog_tick(self) -> bool:
        """One watchdog round: heartbeat if healthy, else log + exit. False if it fired."""
        if self._stop.is_set():
            return True
        problem = self.watchdog_check()
        if problem is None:
            problem = self._wd_camera_step()
        if problem is None:
            if self._wd_systemd:
                sd_notify("WATCHDOG=1")
            return True
        log.critical("watchdog: %s - exiting so systemd restarts the service", problem)
        self.log_event("watchdog_restart", problem)
        ff = getattr(self.camera, "fault_file", None)
        if ff is not None:  # end the hung-camera drill so the restarted service comes back healthy
            with contextlib.suppress(OSError):
                if os.path.exists(ff):
                    os.remove(ff)
                    log.warning("removed %s (hung-camera drill finished)", ff)
        for h in logging.getLogger().handlers:  # os._exit skips the normal flush
            try:
                h.flush()
            except Exception:
                pass
        if self._wd_exit is not None:
            self._wd_exit(WATCHDOG_EXIT_CODE)
        return False

    def start_watchdog(self, exit_fn=None) -> None:
        """Arm the watchdog (called by __main__, not by tests): ``exit_fn(code)`` ends the
        process - os._exit by default, because a thread stuck inside libcamera can block a
        clean shutdown forever."""
        self._wd_exit = exit_fn or os._exit
        self._wd_systemd = watchdog_enabled_by_systemd()
        self._wd_ok()  # the service just (re)started
        if self._wd_thread is not None and self._wd_thread.is_alive():
            return
        sd_notify("READY=1")

        def loop():
            while not self._stop.wait(self.watchdog_poll_s):
                if not self.watchdog_tick():
                    return

        self._wd_thread = threading.Thread(target=loop, name="watchdog", daemon=True)
        self._wd_thread.start()

    def _capture_with_failover(self, trigger: str) -> dict:
        cfg = self.cfg
        target = self._select_storage(cfg)
        if target is None:
            return self._skip_no_storage(cfg, trigger)
        try:
            return self._capture_locked(cfg, target, trigger)
        except RuntimeError as e:
            if target["medium"] != "usb" or not isinstance(e.__cause__, OSError):
                raise
            # The stick failed mid-capture (pulled out, I/O error, read-only, no space left): stop
            # using it and retry the shot once on the next stick (most free space) or the fallback.
            exc, key = e.__cause__, target.get("key")
            enospc = getattr(exc, "errno", None) == errno.ENOSPC
            with self._usb_refresh_lock:
                if enospc:
                    self._usb_enospc[key] = _disk_free_mb(target["dir"]) or 0.0
                else:
                    self._usb_io_error[key] = str(exc)
            self._refresh_usb(cfg, force=True)
            target = self._select_storage(cfg)
            self.log_event("usb_io_error", {"error": str(exc), "enospc": enospc, "key": key, "trigger": trigger,
                                            "retry_on": (target or {}).get("name") or "nothing (fallback: skip)",
                                            "fallback": cfg["storage"]["usb"]["fallback"]}, media=("sd", "usb"))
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
            self._wd_ok()  # a restart would not free any space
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

        # File names have 1 s resolution: never take two frames in the same second. Only ever a
        # sub-second wait: after the clock was stepped BACKWARDS the last frame lies in the
        # "future" and waiting for it would stall every capture (and hold the capture lock) for
        # as long as the step - _store's _2/_3 suffix handles the rare name clash instead.
        if self._last_frame_ts is not None:
            wait = math.floor(self._last_frame_ts) + 1 - time.time()
            if 0 < wait <= FRAME_NAME_MAX_WAIT_S:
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
                self._wd_camera_result(True)
                return self._skip_dark(ddir, trigger, ab.reason, ab.metadata, ab.image, t_request)
            except Exception as e:
                msg = f"Capture failed: {e}"
                self._set_error(msg)
                log.exception("capture failed")
                self._wd_camera_result(False)
                self._wd_try_reopen(cfg, str(e))
                raise RuntimeError(msg) from e
            self._wd_camera_result(True)  # the camera delivered; storage problems are not its fault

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
        self._sharpness_check(cfg, ts, small, metadata.get("MeanBrightness"))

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
    # Plug-and-play (see usb_storage.py): the helper mounts every eligible stick at
    # <mount_point>/<key>; here we pick the ACTIVE one (most free space), keep it while it works
    # (no hopping), fail over to the next one (most free space) on removal / failure / eject / full,
    # and fall back to the SD card only when no stick qualifies.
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

    @staticmethod
    def _stick_brief(s: dict) -> dict:
        return {k: s.get(k) for k in ("key", "label", "uuid", "fstype", "size_mb", "free_mb", "usable", "reason")}

    def _check_stick(self, st: dict, cfg: dict) -> bool:
        """Once-per-mount write test + marker, I/O errors, ENOSPC and the free-space floor of one
        mounted stick. Sets st["usable"]. Returns True if this is a new mount. Caller holds the lock."""
        key = st["key"]
        mkey = (key, st.get("device"), st.get("uuid"))
        new = self._usb_mount_keys.get(key) != mkey
        if new:
            self._usb_mount_keys[key] = mkey
            for d in (self._usb_write, self._usb_io_error, self._usb_enospc, self._usb_marker):
                d.pop(key, None)
        usable = st["reason"] is None and key not in self._usb_ejecting
        if usable and key not in self._usb_write:
            self._usb_write[key] = usb_storage.write_test(self._stick_dir(key, cfg))
            if self._usb_write[key][0]:
                try:
                    marker = usb_storage.read_marker(st["mount_point"])
                    if marker is None and usb_storage.write_marker(st["mount_point"], cfg["camera_id"]):
                        marker = cfg["camera_id"]
                    self._usb_marker[key] = marker
                except OSError as exc:  # e.g. ext4 root owned by root: harmless
                    log.info("could not write %s on %s: %s", usb_storage.MARKER_NAME, key, exc)
        wt = self._usb_write.get(key)
        if usable and wt and not wt[0]:
            usable = False
            st["reason"] = f"write test failed: {wt[1]}"
        if usable and self._usb_io_error.get(key):
            usable = False
            st["reason"] = f"I/O error: {self._usb_io_error[key]}"
        if key in self._usb_enospc:
            at = self._usb_enospc[key]
            if st.get("free_mb") is not None and at is not None and st["free_mb"] > at + ENOSPC_CLEAR_MB:
                self._usb_enospc.pop(key)  # space was freed (files deleted on a PC)
            elif usable:
                usable = False
                st["reason"] = "full (no space left on the stick)"
        if usable and st.get("free_mb") is not None and st["free_mb"] < cfg["storage"]["min_free_mb"]:
            usable = False
            st["reason"] = "full"
        st["full"] = str(st.get("reason") or "").startswith("full")
        st["usable"] = usable
        st["marker_camera_id"] = self._usb_marker.get(key)
        st["write_test"] = None if wt is None else ("ok" if wt[0] else wt[1])
        return new

    def _ejected_match(self, cand: dict):
        for key, ej in self._usb_ejected.items():
            if cand.get("path") == ej.get("device") and (not ej.get("uuid") or cand.get("uuid") == ej.get("uuid")):
                return key
        return None

    def _refresh_usb(self, cfg=None, force: bool = False, log_events: bool = True) -> dict:
        """Probe every mounted stick, run the once-per-mount write tests, choose / keep the active
        stick, and log transitions (usb_detected / usb_selected / usb_switched / usb_ready /
        usb_lost / usb_removed / usb_unavailable) to events.csv."""
        cfg = cfg or self.cfg
        u = cfg["storage"]["usb"]
        events = []
        kick_migration = False
        with self._usb_refresh_lock:
            if not u["enabled"]:
                self._usb = {"enabled": False, "usable": False, "reason": "disabled", "sticks": [], "detected": []}
                self._usb_was_usable = None
                self._usb_active = None
                self._usb_checked = time.monotonic()
                return dict(self._usb)
            mp = u["mount_point"]
            try:
                raw = usb_storage.list_sticks(mp)
            except OSError:
                raw = []
            try:
                cands = usb_storage.candidate_devices(u["label"], mp) or {}
            except Exception:  # lsblk missing / odd output: detection falls back to the helper
                log.exception("USB device detection failed")
                cands = {}
            sticks = []
            for s in raw:
                st = usb_storage.probe_stick(s, u["label"])
                if self._check_stick(st, cfg) and not st.get("stale"):
                    events.append(("usb_detected", {
                        "key": st["key"], "label": st.get("label") or "unnamed", "uuid": st.get("uuid"),
                        "fstype": st.get("fstype"), "size_mb": st.get("size_mb"), "free_mb": st.get("free_mb"),
                        "writable": bool(st.get("writable")), "usable": st["usable"], "reason": st.get("reason"),
                        "detected_because": st.get("detect_reason"), "read_only_reason": st.get("ro_reason"),
                        "fsck": st.get("fsck")}, ("sd", "usb")))
                sticks.append(st)
            by_key = {s["key"]: s for s in sticks}
            eligible = [c for c in (cands.get("eligible") or []) if not c.get("mounted_at")]
            present = {(c.get("path"), c.get("uuid")) for c in (cands.get("eligible") or [])}
            for key, ej in list(self._usb_ejected.items()):
                if key in by_key and not by_key[key].get("stale") and key not in self._usb_ejecting:
                    del self._usb_ejected[key]  # mounted again (re-plugged, or "Mount" pressed)
                elif key not in by_key and not any(p == ej.get("device") for p, _ in present):
                    del self._usb_ejected[key]  # the ejected stick has been pulled out
                    events.append(("usb_removed", {"key": key, "label": ej.get("label"), "ejected_utc": ej.get("utc")},
                                   ("sd",)))
            pending = [c for c in eligible if self._ejected_match(c) is None]

            # -- the active stick: keep it while it works; else the one with the most free space
            usable = [s for s in sticks if s["usable"]]
            prev_key = self._usb_active
            prev = by_key.get(prev_key) if prev_key else None
            new_key, why = (prev_key, None) if prev is not None and prev["usable"] else (None, None)
            if new_key is None and usable:
                best = max(usable, key=lambda s: (s.get("free_mb") or 0.0, s["key"]))
                new_key = best["key"]
                why = ("most free space of %d usable sticks" % len(usable)) if len(usable) > 1 else "the only usable stick"
            elif new_key is not None and u["prefer_new_larger"]:
                newer = [s for s in usable if s["key"] not in self._usb_seen
                         and (s.get("free_mb") or 0.0) > (prev.get("free_mb") or 0.0)]
                if newer:
                    new_key = max(newer, key=lambda s: s.get("free_mb") or 0.0)["key"]
                    why = "prefer_new_larger: a newly plugged-in stick has more free space"
            self._usb_seen = set(by_key)
            if new_key != prev_key:
                self._usb_active = new_key
                old = prev or self._usb_last_sticks.get(prev_key) or {"key": prev_key}
                if prev_key in self._usb_ejected:
                    from_reason = "ejected"
                elif prev is None:
                    from_reason = "removed"
                elif why and why.startswith("prefer_new_larger"):
                    from_reason = why
                else:
                    from_reason = prev.get("reason") or "not usable"
                if new_key is not None:
                    chosen = by_key[new_key]
                    events.append(("usb_selected", {
                        "active": new_key, "label": chosen.get("label") or "unnamed", "uuid": chosen.get("uuid"),
                        "free_mb": chosen.get("free_mb"), "reason": why,
                        "candidates": [self._stick_brief(s) for s in sticks]}, ("usb", "sd")))
                    if prev_key is not None:
                        events.append(("usb_switched", {
                            "from": {"key": prev_key, "label": old.get("label"), "uuid": old.get("uuid")},
                            "to": {"key": new_key, "label": chosen.get("label"), "uuid": chosen.get("uuid"),
                                   "free_mb": chosen.get("free_mb")},
                            "reason": from_reason}, ("usb", "sd")))
                self._usb_switch_reason = from_reason if prev_key is not None else None
            active = by_key.get(self._usb_active) if self._usb_active else None
            self._usb_last_sticks = {k: dict(v) for k, v in by_key.items()}
            usable_keys = {s["key"] for s in usable}
            if u["auto_migrate"] and usable_keys - self._usb_usable_keys:
                kick_migration = True
            self._usb_usable_keys = usable_keys

            # -- flattened state: the active stick (else the first mounted one) + all sticks
            display = active or next((s for s in sticks if not s.get("stale")), None) or (sticks[0] if sticks else None)
            st = dict(display) if display else {
                "key": None, "mount_point": mp, "mounted": False, "writable": False, "read_only": False,
                "device": None, "fstype": None, "label": None, "uuid": None, "label_ok": False,
                "size_mb": None, "free_mb": None, "stale": False, "marker_camera_id": None, "write_test": None}
            is_usable = active is not None and not self._usb_ejecting.intersection({active["key"]})
            if is_usable:
                st["reason"] = None
            elif display is None:
                st["reason"] = ("ejected" if self._usb_ejected and not pending
                                else "detected, mounting..." if pending else "missing")
            if self._usb_active and self._usb_active in self._usb_ejecting:
                st["reason"] = "ejecting"
            mounted_keys = set(by_key)
            st.update(
                enabled=True, usable=is_usable, active_key=self._usb_active if is_usable else None,
                chosen_because=self._usb_choice_reason(active, why),
                sticks=[dict(s, active=(s["key"] == self._usb_active and is_usable)) for s in sticks],
                detected=[{"path": c.get("path"), "label": c.get("label"), "uuid": c.get("uuid"),
                           "fstype": c.get("fstype"), "size_mb": round((c.get("size") or 0) / 1048576, 1),
                           "read_only_reason": c.get("ro_reason")} for c in pending],
                excluded=list(cands.get("excluded") or []),
                device_present=bool(sticks) or bool(pending),
                ejected=bool(self._usb_ejected), ejecting=bool(self._usb_ejecting),
                safe_to_remove=any(k not in mounted_keys for k in self._usb_ejected),
                stale=bool(display and display.get("stale")),
                switch_reason=self._usb_switch_reason)
            if why:
                self._usb_why = why
            prev_usable = self._usb_was_usable
            self._usb_was_usable = is_usable
            self._usb = st
            self._usb_checked = time.monotonic()
            base = {"key": st.get("key"), "label": st.get("label"), "uuid": st.get("uuid"), "device": st.get("device"),
                    "reason": st["reason"]}
            if is_usable:
                self._mark_usb_used(cfg)
            if prev_usable is not True and is_usable:
                events.append(("usb_ready", dict(
                    base, label=st.get("label") or "unnamed", fstype=st.get("fstype"), size_mb=st.get("size_mb"),
                    free_mb=st.get("free_mb"), chosen_because=st["chosen_because"], resumed=prev_usable is False,
                    marker_camera_id=st.get("marker_camera_id")), ("usb", "sd")))
            elif prev_usable is True and not is_usable and st["reason"] not in ("ejected", "ejecting"):
                with self._state_lock:
                    last = (self._last or {}).get("path")
                events.append(("usb_lost", dict(base, fallback=u["fallback"], last_frame=last), ("sd",)))
            elif prev_usable is None and not is_usable and (sticks or pending or self._usb_expected(cfg)):
                events.append(("usb_unavailable", dict(base, fallback=u["fallback"]), ("sd",)))
            changed = (prev_usable is not None and prev_usable != is_usable) or any(e[0] == "usb_switched" for e in events)
        if changed:
            self._counts_cache.clear()
        if log_events:
            for event, details, media in events:
                if event == "usb_ready":
                    details["pending_sd_photos"] = self._photo_count("sd", cfg)
                self.log_event(event, details, media=media)
            if kick_migration:
                self._kick_auto_migration()
        return dict(st)

    def _usb_expected(self, cfg) -> bool:
        """Is a missing stick worth a warning (and the SD reserve)? Only once a stick has been used by
        this camera (remembered in data_dir/.usb-used, also across restarts), or with required: true /
        fallback: skip. A camera that never had a stick behaves exactly like an SD-only camera."""
        u = cfg["storage"]["usb"]
        if u["required"] or u["fallback"] == "skip":
            return True
        if self._usb_used is None:
            self._usb_used = (config_mod.data_dir(cfg) / USB_USED_MARKER).exists()
        return self._usb_used

    def _mark_usb_used(self, cfg) -> None:
        if self._usb_used:
            return
        self._usb_used = True
        try:
            d = config_mod.data_dir(cfg)
            d.mkdir(parents=True, exist_ok=True)
            (d / USB_USED_MARKER).write_text("A USB stick has been used by this camera: a missing stick is a "
                                             "warning from now on.\n", encoding="utf-8")
        except OSError:
            log.warning("could not write %s", USB_USED_MARKER)

    def _usb_choice_reason(self, active, why) -> str:
        if not active:
            return None
        parts = [why or getattr(self, "_usb_why", None) or "kept: still working",
                 active.get("detect_reason") or f"USB stick, {active.get('fstype')}"]
        return "; ".join(p for p in parts if p)

    def _stick_dir(self, key, cfg=None) -> Path:
        cfg = cfg or self.cfg
        base = Path(cfg["storage"]["usb"]["mount_point"])
        if key:
            base = base / key
        return base / usb_storage.USB_SUBDIR / cfg["camera_id"]

    def _select_storage(self, cfg: dict):
        """Target of the next capture: {"medium", "key", "name", "dir", "min_free_mb", "label", "uuid",
        "warning"}; None when no stick is usable and storage.usb.fallback is "skip"."""
        st_cfg, u = cfg["storage"], cfg["storage"]["usb"]
        sd = dict(self._sd_volume(cfg), medium="sd", key=None, name="SD card", dir=self._dir_for("sd", cfg),
                  min_free_mb=st_cfg["min_free_mb"], warning=None)
        if not u["enabled"]:
            return sd
        usb = self._refresh_usb(cfg)
        if usb.get("usable") and usb.get("active_key"):
            key = usb["active_key"]
            return {"medium": "usb", "key": key, "name": f"USB stick {usb.get('label') or 'unnamed'}",
                    "dir": self._stick_dir(key, cfg), "min_free_mb": st_cfg["min_free_mb"],
                    "label": usb.get("label"), "uuid": usb.get("uuid"), "warning": None}
        if u["fallback"] == "skip":
            return None
        if not self._usb_expected(cfg) and not usb.get("sticks"):
            return sd  # never had a stick: an ordinary SD-card camera
        # Falling back to the card the OS runs from: keep an extra reserve free.
        sd["min_free_mb"] = st_cfg["min_free_mb"] + u["sd_reserve_mb"]
        sd["warning"] = f"USB stick {usb.get('reason') or 'missing'}, saving to SD"
        return sd

    def _skip_no_storage(self, cfg: dict, trigger: str) -> dict:
        """fallback = "skip" and no usable stick: log the slot to skipped.csv (reason no_storage)."""
        detail = f"USB stick {self._usb.get('reason') or 'missing'}"
        self._wd_ok()  # deliberate skip: restarting would not bring a stick back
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
        """One poll: refresh the state and the storage alerts; run the helper's ``mount`` when a
        supported stick is plugged in but not mounted (unless it was just ejected) or a stick was
        pulled out without eject (``mount`` also detaches such dead mounts)."""
        cfg = self.cfg
        if not cfg["storage"]["usb"]["enabled"]:
            return self._usb_state(cfg)
        st = self._refresh_usb(cfg)
        try:
            self.storage_status(cfg)  # logs usb_full / usb_nearly_full episodes even with no browser open
        except Exception:
            log.exception("storage alerts failed")
        now = time.monotonic()
        if now - self._usb_mount_try < USB_MOUNT_RETRY_S:
            return st
        if any(s.get("stale") for s in st.get("sticks") or []) or st.get("detected"):
            self._usb_mount_try = now
            ok, msg = usb_storage.run_helper("mount")
            (log.info if ok else log.warning)("trellis-usb mount: %s", msg)
            st = self._refresh_usb(cfg, force=True)
            if ok:
                self._rescan()
        return st

    def _rescan(self) -> None:
        count, last = self._scan_existing()
        with self._state_lock:
            self._count, self._last = count, last

    def eject_usb(self, key: str = None) -> dict:
        """Safe eject of the ACTIVE stick (or stick ``key``): cancel a running migration, wait for an
        in-progress capture, log the event (on the stick and the SD card), sync, unmount. Photos then
        go to the next stick with the most free space, else follow storage.usb.fallback."""
        cfg = self.cfg
        u = cfg["storage"]["usb"]
        if not u["enabled"]:
            raise ValueError("USB storage is not enabled (storage.usb.enabled)")
        if key is not None and (not isinstance(key, str) or not usb_storage.KEY_RE.match(key)):
            raise ValueError("bad stick key")
        self._cancel_migration()
        self.timelapse.cancel()  # ffmpeg may be reading photos from the stick: stop it first
        with self._capture_lock:  # the scheduler pauses here until the current capture is stored
            st = self._refresh_usb(cfg, force=True)
            sticks = st.get("sticks") or []
            if key is None:
                key = st.get("active_key") or (sticks[0]["key"] if sticks else None)
            target = next((s for s in sticks if s["key"] == key), None)
            if target is None:
                if key is not None and sticks:
                    raise ValueError(f"no USB stick {key!r} is mounted")
                return {"ok": True, "safe_to_remove": True, "message": "No USB stick is mounted - safe to remove.",
                        "usb": st}
            photos = usb_storage.list_photos(self._stick_dir(key, cfg))
            last_frame = f"{photos[-1][0]}/{photos[-1][1]}.jpg" if photos else None
            name = target.get("label") or "unnamed"
            details = {"key": key, "label": target.get("label"), "uuid": target.get("uuid"),
                       "photo_count": len(photos), "last_frame": last_frame, "fallback": u["fallback"],
                       "active": key == st.get("active_key")}
            self.log_event("usb_eject", details, media=("usb", "sd"))
            with self._usb_refresh_lock:
                self._usb_ejecting.add(key)
                self._usb_ejected[key] = {"device": target.get("device"), "uuid": target.get("uuid"),
                                          "label": target.get("label"), "utc": _utc_iso(time.time()),
                                          "photo_count": len(photos), "last_frame": last_frame}
            try:
                usb_storage.sync_all()
                ok, msg = usb_storage.run_helper("umount", key)
            finally:
                with self._usb_refresh_lock:
                    self._usb_ejecting.discard(key)
            if not ok:
                with self._usb_refresh_lock:
                    self._usb_ejected.pop(key, None)
                self._refresh_usb(cfg, force=True)
                self.log_event("usb_eject_failed", {"key": key, "error": msg}, media=("usb", "sd"))
                raise RuntimeError(f"Could not unmount the USB stick: {msg}")
            st = self._refresh_usb(cfg, force=True)
            self._counts_cache.clear()
            self._rescan()
        gone = not any(s["key"] == key for s in st.get("sticks") or [])
        if st.get("usable"):
            then = f"New photos go to USB stick '{st.get('label') or 'unnamed'}'."
        elif u["fallback"] == "sd":
            then = "Until a stick is inserted again new photos are saved to the SD card."
        else:
            then = "Until a stick is inserted again photos are NOT saved (fallback: skip)."
        return {"ok": True, "safe_to_remove": gone, "key": key, "photo_count": len(photos), "last_frame": last_frame,
                "message": f"Safe to remove USB stick '{name}' ({len(photos)} photos on it). {then}", "usb": st}

    def mount_usb(self) -> dict:
        """Mount ejected sticks again without pulling them out, via the root helper."""
        cfg = self.cfg
        if not cfg["storage"]["usb"]["enabled"]:
            raise ValueError("USB storage is not enabled (storage.usb.enabled)")
        with self._usb_refresh_lock:
            self._usb_ejected.clear()
        self._usb_mount_try = time.monotonic()
        ok, msg = usb_storage.run_helper("mount", "all")
        st = self._refresh_usb(cfg, force=True)
        if not st.get("sticks"):
            raise RuntimeError(f"Could not mount the USB stick: {msg}")
        self._rescan()
        return {"ok": True, "usb": st}

    # -- storage alerts (Status banner, diagnose.sh, BLE) -----------------------------
    def _storage_alerts(self, cfg, active, usb_block, sd_block, raw_warning, error=None) -> list:
        """[{level, code, message, since, active, action, raw_paused, target?, days_left?, hours_left?}].

        Codes: usb_nearly_full (warning: the active stick has < 1 day of capture left at the current
        settings, RAW + averaging included, or < 5 % free), usb_full (critical: a stick reached
        min_free_mb or a write failed with ENOSPC), all_full (critical: every stick full and the SD
        card at its reserve / fallback skip), usb_required (critical), sd_reserve (critical: saving to
        the SD card and it reached its reserve), sd_nearly_full (warning: < 1 day left on the SD
        fallback), raw_paused (warning), usb_missing (info: no stick, saving to the SD card).
        ``action``: what the camera does now - "switched" (to stick ``target``), "sd" or "skip"."""
        out = []
        if not usb_block:
            return out
        sticks = usb_block.get("sticks") or []
        full = [s for s in sticks if s.get("full")]
        pending = sd_block.get("pending_migration") or 0
        waiting = (f" {pending} photo{'s' if pending != 1 else ''} on the SD card wait to be moved to a stick."
                   if pending else "")
        sd_full = (isinstance(sd_block.get("free_mb"), (int, float))
                   and sd_block["free_mb"] < sd_block.get("min_free_mb", 0))
        action = {"usb": None, "sd": "sd"}.get(active, "skip")  # usb_full on another stick: "switched"
        raw_paused = bool(sd_block.get("raw_paused") if active == "sd" else usb_block.get("raw_paused") if active == "usb"
                          else False)
        sd_days = sd_block.get("days_remaining")
        target = (usb_block.get("label") or "unnamed") if active == "usb" else None

        def add(level, code, msg, days=None, **extra):
            a = {"level": level, "code": code, "message": msg, "active": True, "action": action,
                 "raw_paused": raw_paused}
            if a["action"] is None:
                del a["action"]
            if target and code in ("usb_full",):
                a["target"] = target
            if isinstance(days, (int, float)):
                a["days_left"] = round(days, 1)
                a["hours_left"] = max(0, round(days * 24))
            a.update(extra)
            out.append(a)

        if full and active != "usb" and (sd_full or active == "none"):
            add("critical", "all_full", "All USB sticks are full and the SD card reached its reserve: photos are NOT "
                "being saved. Plug in a stick with free space." + waiting, sd_days if active == "sd" else None)
        elif full:
            names = ", ".join(f"'{s.get('label') or 'unnamed'}'" for s in full)
            if active == "usb":
                did = f"switched to stick '{target}' ({usb_storage.fmt_size(usb_block.get('free_mb'))} free)"
                days = usb_block.get("days_remaining")
            elif active == "sd":
                did = ("saving to the SD card" + (f": {fmt_left(sd_days)} left there"
                                                  if isinstance(sd_days, (int, float)) else "")
                       + (", RAW paused" if sd_block.get("raw_paused") else ""))
                days = sd_days
            else:
                did, days = "photos are being skipped (fallback: skip)", None
            add("critical", "usb_full", f"USB stick {names} full: {did}." + waiting, days,
                **({"action": "switched"} if active == "usb" else {}))
        elif active == "sd" and sd_full:
            add("critical", "sd_reserve", "No usable USB stick and the SD card reached its reserve: photos are NOT "
                "being saved. Plug in a USB stick." + waiting, sd_days)
        if error and usb_block.get("required"):
            add("critical", "usb_required", error)
        if active == "usb" and usb_block.get("usable"):
            days = usb_block.get("days_remaining")
            size, free = usb_block.get("size_mb"), usb_block.get("free_mb")
            pct = (100.0 * free / size) if isinstance(size, (int, float)) and size > 0 and free is not None else None
            if (isinstance(days, (int, float)) and days < NEARLY_FULL_DAYS) or (pct is not None and pct < NEARLY_FULL_PCT):
                left = f"{fmt_left(days)} left" if isinstance(days, (int, float)) else f"{pct:.0f} % free"
                a_target = target
                add("warning", "usb_nearly_full", f"USB stick '{a_target}' nearly full: {left}. "
                    "Plug in another stick or swap it.", days, target=a_target)
        if active == "sd" and not sd_full and isinstance(sd_days, (int, float)) and sd_days < NEARLY_FULL_DAYS:
            add("warning", "sd_nearly_full", f"Saving to the SD card and it is nearly full: "
                f"{fmt_left(sd_days)} left. Plug in a USB stick.", sd_days)
        if raw_warning:
            add("warning", "raw_paused", raw_warning)
        if active == "sd" and not full and not sticks and usb_block.get("reason") in ("missing", "ejected") \
                and self._usb_expected(cfg):
            add("info", "usb_missing", f"No USB stick ({usb_block.get('reason')}): saving to the SD card"
                + (f", {fmt_left(sd_days)} left there." if isinstance(sd_days, (int, float)) else "."), sd_days)
        with self._alerts_lock:
            now = _utc_iso(time.time())
            for a in out:
                a["since"] = self._alerts_since.get(a["code"]) or now
        return out

    def _track_alerts(self, alerts: list) -> None:
        """Log each alert episode once (usb_full / usb_nearly_full / all_full) and usb_full_resolved."""
        events = []
        now = _utc_iso(time.time())
        with self._alerts_lock:
            current = {a["code"]: a for a in alerts}
            for code, a in current.items():
                if code not in self._alerts_since:
                    self._alerts_since[code] = a["since"] = now
                    if code in ALERT_EVENT_CODES:
                        events.append((code, {"level": a["level"], "message": a["message"]}))
            for code in list(self._alerts_since):
                if code not in current:
                    since = self._alerts_since.pop(code)
                    if code in ("usb_full", "all_full"):
                        events.append(("usb_full_resolved", {"code": code, "since": since}))
        for event, details in events:
            self.log_event(event, details, media=("usb", "sd"))

    # -- sharpness drift alert ("Pictures are getting blurry") --------------------------
    def _drift_state_path(self) -> Path:
        return self.data_dir / DRIFT_STATE_NAME

    def _load_drift_state(self):
        """The saved SharpnessDrift state, else the setup report's preview baseline (or None)."""
        try:
            p = self._drift_state_path()
            if p.is_file():
                return json.loads(p.read_text(encoding="utf-8"))
            rep = self.data_dir / "setup_report.json"
            if rep.is_file():
                base = json.loads(rep.read_text(encoding="utf-8")).get("sharpness_baseline")
                if isinstance(base, dict):
                    return {"baseline": base}
        except (OSError, ValueError, AttributeError):
            log.warning("cannot read the sharpness drift state; starting afresh")
        return None

    def _save_drift_state(self) -> None:
        try:
            _write_json_atomic(self._drift_state_path(), self._drift.state())
        except OSError:
            log.exception("saving the sharpness drift state failed")

    def set_sharpness_baseline(self, baseline=None) -> None:
        """Called by the setup wizard's "Start experiment": a new focus / framing, so the drift
        reference starts again from the next photos (``baseline``: the wizard's preview-frame
        zone sharpness, kept for the record). A raised alert is cleared (logged)."""
        with self._drift_lock:
            was = self._drift.active
            self._drift.reset(baseline)
            self._save_drift_state()
        if was:
            self.log_event("sharpness_recovered", {"reason": "setup wizard finished"})

    def _sharpness_check(self, cfg: dict, ts: float, thumb, brightness=None) -> None:
        """Measure a saved photo's thumbnail (already in memory: no extra camera grab) when the
        drift monitor wants a sample, at most hourly once its reference is set. Never raises."""
        try:
            with self._drift_lock:
                if not self._drift.due(ts):
                    return
            res = frame_sharpness(thumb, width=int(cfg["storage"]["thumbnail_width"]))
            if res is None:
                return
            sd = cfg["schedule"]["skip_dark"]
            dark = float(sd["min_brightness"]) if sd.get("enabled") else None
            br = brightness if isinstance(brightness, (int, float)) else res["brightness"]
            with self._drift_lock:
                change = self._drift.observe(ts, res["median"], br, dark)
                drop = self._drift.drop_pct(res["median"])
                anchor = self._drift.anchor
                self._save_drift_state()
            if change == "raised":
                log.warning("sharpness drift: %.0f%% below the reference", drop or 0)
                self.log_event("sharpness_drift", {"drop_pct": drop, "median": res["median"], "reference": anchor,
                                                   "zones": res["zones"]})
            elif change == "cleared":
                self.log_event("sharpness_recovered", {"drop_pct": drop, "median": res["median"], "reference": anchor})
        except Exception:
            log.exception("sharpness drift check failed")

    def sharpness_status(self) -> dict:
        """The ``sharpness`` block of /api/status (Status tab)."""
        with self._drift_lock:
            d = self._drift
            last = dict(d.last) if d.last else None
            return {"reference": d.anchor, "reference_photos": len(d._anchor) if d.anchor is None else d.anchor_n,
                    "reference_needed": d.anchor_n, "baseline": (d.baseline or {}).get("median"),
                    "last": last, "drop_pct": (last or {}).get("drop_pct"), "blurred_checks": d.bad_run,
                    "alert": d.active, "threshold_pct": round(d.drop * 100)}

    def _drift_alerts(self) -> list:
        with self._drift_lock:
            a = self._drift.alert()
        return [a] if a else []

    # -- migration SD -> USB ----------------------------------------------------------
    def migration_status(self) -> dict:
        with self._mig_lock:
            return dict(self._mig)

    def _kick_auto_migration(self) -> None:
        """storage.usb.auto_migrate: a stick became usable - move waiting SD photos in the background."""
        if self._stop.is_set() and self._thread is not None:
            return
        try:
            if usb_storage.count_photos(self._dir_for("sd")) == 0:
                return
        except OSError:
            return

        def run():
            try:
                self.start_migration(auto=True)
            except Exception as exc:  # no room anywhere, stick gone again, ...: next trigger retries
                log.info("automatic move of SD photos not started: %s", exc)

        t = threading.Thread(target=run, name="usb-auto-migrate", daemon=True)
        self._auto_mig_thread = t
        t.start()

    def _migration_plan(self, cfg: dict, st: dict, items: list) -> dict:
        """Which stick the SD photos go to and how many fit: the active stick if it has room for all
        of them plus the reserve, else another usable stick that has; else as many as fit (oldest days
        first) on the stick with the most free space. Reserve: min_free_mb + max(migrate_reserve_mb,
        ~1 day of capture at the current settings)."""
        sd = self._dir_for("sd", cfg)
        sizes = []
        for day, stem in items:
            n = 0
            for p in (sd / day / f"{stem}.jpg", sd / day / f"{stem}.dng", sd / day / f"{stem}.json",
                      sd / THUMBS_DIR / day / f"{stem}.jpg"):
                try:
                    n += p.stat().st_size
                except OSError:
                    pass
            sizes.append(n)
        total = sum(sizes)
        per_day = storage_estimate(cfg)["mb_per_day"]
        u = cfg["storage"]["usb"]
        reserve_mb = cfg["storage"]["min_free_mb"] + max(float(u["migrate_reserve_mb"]), float(per_day))
        usable = [s for s in st.get("sticks") or [] if s.get("usable")]
        active = st.get("active_key")
        order = sorted(usable, key=lambda s: (s["key"] != active, -(s.get("free_mb") or 0.0)))

        def room(s):
            return max(0.0, ((s.get("free_mb") or 0.0) - reserve_mb) * 1048576.0)

        plan = {"items": [], "total": len(items), "bytes_total": total, "reserve_mb": round(reserve_mb, 1),
                "key": None, "partial": False}
        for s in order:
            if room(s) >= total:
                plan.update(key=s["key"], items=list(items), bytes=total, free_mb=s.get("free_mb"))
                return plan
        if not order:
            return plan
        best = max(order, key=lambda s: s.get("free_mb") or 0.0)
        cap, used, take = room(best), 0, []
        for item, size in zip(items, sizes):  # oldest first
            if used + size > cap:
                break
            used += size
            take.append(item)
        plan.update(key=best["key"], items=take, bytes=used, free_mb=best.get("free_mb"), partial=True)
        return plan

    def start_migration(self, wait: bool = False, auto: bool = False) -> dict:
        """Move the photos from the SD data_dir to a USB stick (background thread): verified copy,
        then delete from the SD card. Resumable; never overwrites a file."""
        cfg = self.cfg
        with self._mig_lock:
            if self._mig["running"]:
                return dict(self._mig)
            if not cfg["storage"]["usb"]["enabled"]:
                raise ValueError("USB storage is not enabled (storage.usb.enabled)")
            st = self._refresh_usb(cfg, force=True, log_events=not auto)
            if not any(s.get("usable") for s in st.get("sticks") or []):
                raise RuntimeError(f"USB stick not ready ({st.get('reason')})")
            items = usb_storage.list_photos(self._dir_for("sd", cfg))
            if auto and not items:
                return dict(self._mig)
            plan = self._migration_plan(cfg, st, items)
            if plan["key"] is None or (items and not plan["items"]):
                msg = (f"no USB stick has room for the {len(items)} SD photos (keeping {plan['reserve_mb']:.0f} MB "
                       "free on the stick for new photos)")
                self._mig.update(partial={"moved": 0, "remaining": len(items), "reserve_mb": plan["reserve_mb"],
                                          "utc": _utc_iso(time.time())})
                if not self._mig_no_room_logged:
                    self._mig_no_room_logged = True
                    self.log_event("usb_migrate_partial", {"planned": 0, "total": len(items),
                                                           "remaining": len(items), "reserve_mb": plan["reserve_mb"]},
                                   media=("usb", "sd"))
                raise RuntimeError(msg)
            self._mig_no_room_logged = False
            self._mig = {"running": True, "total": len(plan["items"]), "pending_total": len(items), "done": 0,
                         "failed": 0, "bytes": 0, "error": None, "started_utc": _utc_iso(time.time()),
                         "finished_utc": None, "cancelled": False, "auto": auto, "target": plan["key"],
                         "partial": None}
            self._mig_cancel.clear()
            t = threading.Thread(target=self._migrate, args=(cfg, plan), name="usb-migrate", daemon=True)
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

    def _wait_for_capture(self) -> None:
        """Migration yields to captures: wait while one is pending or running (scheduled shots on time)."""
        while self._capture_pending > 0 and not self._mig_cancel.is_set() and not self._stop.is_set():
            time.sleep(0.02)

    def _migrate(self, cfg: dict, plan: dict) -> None:
        _lower_thread_priority()
        items, key = plan["items"], plan["key"]
        sd, usb = self._dir_for("sd", cfg), self._stick_dir(key, cfg)
        stick = next((s for s in self._usb.get("sticks") or [] if s["key"] == key), {})
        vol = {"key": key, "label": stick.get("label"), "uuid": stick.get("uuid")}
        floor = plan["reserve_mb"]
        done = failed = nbytes = 0
        error, batch, mig = None, [], None
        t0 = time.monotonic()
        self.log_event("usb_migrate_start", {"photos": len(items), "pending_on_sd": plan["total"],
                                             "bytes": plan.get("bytes"), "stick": vol, "reserve_mb": floor,
                                             "partial": plan["partial"], "auto": self._mig.get("auto")},
                       media=("usb", "sd"))
        if plan["partial"]:
            self.log_event("usb_migrate_partial", {"planned": len(items), "total": plan["total"],
                                                   "remaining": plan["total"] - len(items), "stick": vol,
                                                   "free_mb": plan.get("free_mb"), "reserve_mb": floor},
                           media=("usb", "sd"))
        try:
            mig = self._migration_index(sd, usb, items)
            if mig["orphans"]:  # finish the CSV of an interrupted earlier run
                self._commit_migration(cfg, sd, usb, [], mig, recovered=mig["orphans"])
            for day, stem in items:
                if self._mig_cancel.is_set() or self._stop.is_set():
                    break
                self._wait_for_capture()
                cur = self._usb_state(cfg)
                s = next((x for x in cur.get("sticks") or [] if x["key"] == key), None)
                if s is None or not (s.get("mounted") and s.get("writable")) or s.get("stale") \
                        or key in self._usb_ejecting:
                    error = f"USB stick no longer usable ({(s or {}).get('reason') or 'removed'})"
                    break
                need = sum(p.stat().st_size for p in (sd / day / f"{stem}{e}" for e in (".jpg", ".dng"))
                           if p.exists()) / 1048576.0
                free = _disk_free_mb(usb.parent if not usb.exists() else usb)
                if free is not None and free - need < floor:
                    error = "USB stick full (reserve for new photos reached)"
                    break
                try:
                    size = self._migrate_one(sd, usb, day, stem, vol, self._sd_volume(cfg))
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
                    self._commit_migration(cfg, sd, usb, batch, mig)
                    batch = []
                with self._mig_lock:
                    self._mig.update(done=done, bytes=nbytes)
                if MIGRATE_THROTTLE_S:
                    time.sleep(MIGRATE_THROTTLE_S)
        except Exception as exc:  # never leave the state "running"
            log.exception("migration failed")
            error = error or str(exc)
        finally:
            try:
                if batch and mig is not None:
                    self._commit_migration(cfg, sd, usb, batch, mig)
            except Exception as exc:
                log.exception("committing the migration failed")
                error = error or f"commit failed: {exc}"
            try:
                if mig is not None and mig["moved"]:
                    # ONE rewrite of the SD captures.csv per migration (not per batch).
                    usb_storage.rewrite_csv_without(sd / "captures.csv", "file", mig["moved"], lock=self._csv_lock)
            except Exception as exc:
                log.exception("rewriting the SD captures.csv failed")
                error = error or f"commit failed: {exc}"
            cancelled = self._mig_cancel.is_set() and error is None and done < len(items)
            remaining = usb_storage.count_photos(sd)
            complete = error is None and not cancelled and remaining == 0
            if complete:
                try:  # the small logs follow the photos: merge SD skipped.csv / events.csv into the stick's
                    with self._events_lock:
                        usb_storage.merge_log_csv(sd / "events.csv", usb / "events.csv", EVENT_CSV_FIELDS)
                    with self._csv_lock:
                        usb_storage.merge_log_csv(sd / "skipped.csv", usb / "skipped.csv", SKIP_CSV_FIELDS)
                except OSError as exc:
                    error = f"merging logs failed: {exc}"
            partial = None
            if remaining and error is None and not cancelled:
                partial = {"moved": done, "remaining": remaining, "reserve_mb": floor, "utc": _utc_iso(time.time())}
            with self._mig_lock:
                self._mig.update(running=False, done=done, failed=failed, bytes=nbytes, error=error,
                                 cancelled=cancelled, finished_utc=_utc_iso(time.time()), partial=partial,
                                 remaining=remaining)
            self._counts_cache.clear()
            details = {"count": done, "moved": done, "total": len(items), "bytes": nbytes,
                       "duration_s": round(time.monotonic() - t0, 1), "stick": vol, "remaining_on_sd": remaining,
                       "cancelled": cancelled, "error": error}
            if error:
                self.log_event("usb_migrate_failed", details, media=("usb", "sd"))
            else:
                self.log_event("usb_migrate_done", details, media=("usb",) if complete else ("usb", "sd"))
            try:
                self._rescan()
            except Exception:
                log.exception("rescan after migration failed")

    def _migrate_one(self, sd: Path, usb: Path, day: str, stem: str, vol: dict, sdvol: dict = None):
        """Copy one photo (JPEG, DNG, thumbnail, sidecar + "migrated" block) to the stick, verified.
        Nothing is deleted here. Returns the bytes copied, or None if the photo is gone."""
        src = sd / day / f"{stem}.jpg"
        if not src.exists():
            return None
        sdvol = sdvol or {}
        info = {"from": "sd", "to": "usb", "utc": _utc_iso(time.time()), "volume_label": vol.get("label"),
                "volume_uuid": vol.get("uuid"), "volume_key": vol.get("key"),
                "from_volume": {"label": sdvol.get("label"), "uuid": sdvol.get("uuid")},
                "to_volume": {"key": vol.get("key"), "label": vol.get("label"), "uuid": vol.get("uuid")}}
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

    def _migration_index(self, sd: Path, usb: Path, items: list) -> dict:
        """State for one migration's CSV bookkeeping, from ONE streaming pass over each captures.csv
        (no lock held: while a migration runs the SD captures.csv is only appended to - its one
        rewrite happens at the end, by this migration):

        - ``index``: file -> byte offset of its row in the SD captures.csv, for the planned photos
          and for "orphans" (recovery of an interrupted run: photo gone from the SD card but on the
          stick, its row still in the SD captures.csv);
        - ``have``: which of those files already have a row in the stick's captures.csv;
        - ``moved``: files whose rows go from the SD captures.csv at the end.
        Memory is bounded by the photos being moved, never by the size of the CSVs."""
        planned = {f"{d}/{s}.jpg" for d, s in items}
        orphans = []

        def want(f):
            if f in planned:
                return True
            if f and CSV_REL_RE.match(f) and not (sd / f).exists() and (usb / f).exists():
                orphans.append(f)
                return True
            return False

        header, index = usb_storage.index_csv_column(sd / "captures.csv", "file", want)
        have = usb_storage.csv_column_values(usb / "captures.csv", "file", among=set(index)) if index else set()
        return {"header": header, "index": index, "have": have, "orphans": orphans, "moved": set()}

    def _commit_migration(self, cfg: dict, sd: Path, usb: Path, batch: list, mig: dict, recovered=()) -> None:
        """After the files of ``batch`` are verified on the stick: append their captures.csv rows to
        the stick's captures.csv (fsync), THEN delete them from the SD card. Their rows leave the
        SD captures.csv in one atomic rewrite at the end of the migration (_migrate). Every step is
        idempotent, so a migration interrupted anywhere is completed by running it again: rows of
        photos already on the stick but gone from the SD card are found again (``recovered``) and
        never duplicated or lost."""
        rels = [f"{d}/{s}.jpg" for d, s in batch] + list(recovered)
        if not rels:
            return
        index, have = mig["index"], mig["have"]
        offsets, seen = [], set()
        for f in rels:
            if f in index and f not in have and f not in seen:
                offsets.append(index[f])
                seen.add(f)
        add = []
        if offsets:
            now = _utc_iso(time.time())
            sdvol = self._sd_volume(cfg)
            for row in usb_storage.read_csv_rows_at(sd / "captures.csv", mig["header"], offsets):
                row.pop(None, None)
                row["storage"] = row.get("storage") or "sd"
                if row["storage"] == "sd":
                    row["volume_label"] = row.get("volume_label") or sdvol.get("label") or ""
                    row["volume_uuid"] = row.get("volume_uuid") or sdvol.get("uuid") or ""
                row["migrated_utc"] = now
                add.append(row)
        if add:
            with self._csv_lock:
                usb.mkdir(parents=True, exist_ok=True)
                usb_storage.append_csv_rows(usb / "captures.csv", add, CSV_FIELDS)
            have.update(r.get("file") for r in add)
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
        mig["moved"].update(rels)

    def storage_status(self, cfg=None, jpeg_mb=None) -> dict:
        """The ``storage`` block of /api/status: active medium, warnings, every stick with its free
        space, both media with days-left estimates (RAW included), migration progress and the
        ``alerts`` list [{level, code, message, since}] (usb_nearly_full / usb_full / all_full)."""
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
        expected = u["enabled"] and (self._usb_expected(cfg) or bool(usb.get("sticks")))
        sd_floor = st_cfg["min_free_mb"] + (u["sd_reserve_mb"] if expected else 0)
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
                active, warning = "sd", (f"USB stick {reason}, saving to SD" if expected else None)
            else:
                active, warning = "none", f"USB stick {reason}: photos are NOT being saved (fallback: skip)"
            if u["required"] and active != "usb":
                error = f"USB stick required but {reason}"
            usb_block = {k: usb.get(k) for k in (
                "mounted", "usable", "writable", "read_only", "reason", "device", "device_present", "fstype", "label",
                "uuid", "size_mb", "free_mb", "ejected", "ejecting", "safe_to_remove", "stale", "marker_camera_id",
                "write_test", "key", "active_key", "chosen_because", "ro_reason", "switch_reason")}
            usb_block.update(enabled=True, expected_label=u["label"], mount_point=u["mount_point"],
                             required=u["required"], fallback=u["fallback"], auto_migrate=u["auto_migrate"],
                             prefer_new_larger=u["prefer_new_larger"], photo_count=None, days_remaining=None)
            if usb.get("mounted") and usb.get("label_ok") and not usb.get("stale"):
                usb_block.update(medium(usb.get("free_mb"), st_cfg["min_free_mb"]))
                usb_block["photo_count"] = self._photo_count("usb", cfg) if usb.get("usable") else None
            sticks = []
            for s in usb.get("sticks") or []:
                b = {k: s.get(k) for k in ("key", "label", "uuid", "fstype", "size_mb", "free_mb", "usable", "reason",
                                           "read_only", "stale", "full", "active", "ro_reason", "detect_reason")}
                if s.get("free_mb") is not None and not s.get("stale"):
                    b["days_remaining"] = medium(s.get("free_mb"), st_cfg["min_free_mb"])["days_remaining"]
                sticks.append(b)
            usb_block["sticks"] = sticks
            usb_block["detected"] = usb.get("detected") or []
            usb_block["excluded"] = usb.get("excluded") or []
            ok_sticks = [s for s in sticks if s.get("usable")]
            if ok_sticks:
                total_free = sum(s["free_mb"] or 0.0 for s in ok_sticks)
                usb_block["total_free_mb"] = round(total_free, 1)
                usb_block["days_remaining_total"] = storage_estimate(
                    cfg, total_free, jpeg_mb, min_free_mb=st_cfg["min_free_mb"] * len(ok_sticks))["days_remaining"]
            else:
                usb_block["total_free_mb"] = usb_block["days_remaining_total"] = None
            usb_block["detected_message"] = (
                f"USB stick detected: {usb.get('label') or 'unnamed'} ({usb_storage.fmt_size(usb.get('size_mb'))}, "
                f"{usb.get('fstype') or '?'}): saving photos here" if usb.get("usable") else None)
            fst = usb.get("fstype") if usb.get("mounted") else None
            usb_block["fs_warning"] = (
                None if not fst or fst in usb_storage.GOOD_FSTYPES else
                "FAT32 stick: files over 4 GB cannot be stored (fine for photos and DNGs); exFAT is recommended"
                if fst == "vfat" else
                f"filesystem {fst}: exFAT is recommended (readable on Windows and macOS without drivers)")
            usb_block["capacity_warning"] = None
            run_left = remaining_run_days(cfg)
            d = usb_block.get("days_remaining")
            total = usb_block.get("days_remaining_total")
            # Only when the sticks genuinely cannot hold the REST of the run (several sticks: their total).
            if usb.get("usable") and run_left and isinstance(d, (int, float)) and d < run_left \
                    and not (isinstance(total, (int, float)) and total >= run_left):
                usb_block["capacity_warning"] = (
                    f"USB stick '{usb.get('label') or 'unnamed'}' ({usb_storage.fmt_size(usb.get('size_mb'))}) cannot "
                    f"hold the rest of the run ({fmt_left(run_left, '')} at "
                    f"{usb_storage.fmt_size(usb_block.get('mb_per_day'))}/day): {fmt_left(d)} left on it. "
                    "Plug in a second stick or swap it in time.")
            marker = usb.get("marker_camera_id")
            usb_block["marker_warning"] = (f"this stick was first used by camera {marker!r}; photos go to its "
                                           f"trellis-data/{cfg['camera_id']}/ folder"
                                           if marker and marker != cfg["camera_id"] else None)
        act = usb_block if active == "usb" else sd_block
        active_name = (f"USB stick '{usb_block.get('label') or 'unnamed'}'" if active == "usb"
                       else "SD card" if active == "sd" else None)
        raw_warning = None
        if active != "none" and act.get("raw_paused"):
            where = active_name
            raw_warning = (f"RAW (DNG) paused: {act['free_mb']:.0f} MB free on the {where} (DNGs need more than "
                           f"{act['raw_floor_mb']:.0f} MB); JPEGs continue down to {act['min_free_mb']:.0f} MB")
        mig = self.migration_status()
        mig_warning = None
        if u["enabled"] and mig.get("partial") and sd_block["pending_migration"]:
            mig_warning = (f"{sd_block['pending_migration']} photos stay on the SD card: no USB stick has room for them "
                           f"(keeping {mig['partial'].get('reserve_mb', 0):.0f} MB free for new photos). "
                           "They are moved when a stick with more space is plugged in.")
        alerts = self._storage_alerts(cfg, active, usb_block, sd_block, raw_warning, error) if u["enabled"] else []
        # not storage, but the same list feeds the banner on every page, diagnose and BLE
        for a in self._drift_alerts() + self._camera_alerts():
            with self._alerts_lock:
                a["since"] = self._alerts_since.get(a["code"]) or _utc_iso(time.time())
            alerts.append(a)
        self._track_alerts(alerts)
        with self._state_lock:
            no_storage = self._skipped_no_storage
            last_ns = copy.deepcopy(getattr(self, "_last_no_storage", None))
        return {
            "active": active,
            "active_name": active_name,  # what pages say: "USB stick 'LAB-A'" / "SD card" / None (skipping)
            "active_dir": str(self._dir_for("usb" if active == "usb" else "sd", cfg)),
            "warning": warning,
            "error": error,
            "raw_paused": bool(act.get("raw_paused")) if active != "none" else False,
            "raw_warning": raw_warning,
            "skipped_no_storage_count": no_storage,
            "last_no_storage": last_ns,
            "alerts": alerts,
            "migration_warning": mig_warning,
            "usb": usb_block,
            "sd": sd_block,
            "migration": mig,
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
        with self._capture_lock, self._wd_busy_op("set_colour_lock"):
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
            with self._capture_lock, self._wd_busy_op("recalibrate"):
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
        camera_block = self.camera_status()
        if camera_block["state"] != "ok" and not error:
            error = camera_mod.CAMERA_NOT_RESPONDING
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
            # timelapse MP4 built on the Pi (additive)
            "timelapse": self._timelapse_brief(),
            # picture sharpness vs the first photos after setup (drift alert, additive)
            "sharpness": self.sharpness_status(),
            # camera health: ok | not_responding | recovering | restarting (additive)
            "camera_state": camera_block["state"],
            "camera": camera_block,
        }

    def _timelapse_brief(self) -> dict:
        try:
            return self.timelapse.status()
        except Exception:
            log.exception("timelapse status failed")
            return {}

    def day_zip_extras(self, day: str) -> list:
        """[(Path, arcname)] added to the day ZIP (web.download_day): the day's timelapse segment."""
        return timelapse_mod.day_segments(self.data_dir / timelapse_mod.TL_DIR, day)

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
