"""Frame discovery, timestamp resolution and time-based filtering.

This is the one place the desktop tools (trellis_render, trellis_dashboard, trellis_segment,
trellis_calib) find capture frames in a camera data folder. Two layouts are read, also mixed:

* flat (current firmware): ``<data_dir>/<camera_id>_YYYYMMDDTHHMMSSZ[_N].jpg`` + ``.json`` sidecar
  (+ optional ``.dng``), the UTC time only in the file name;
* legacy day folders: ``<data_dir>/YYYY-MM-DD/<camera_id>_YYYYMMDDTHHMMSSZ[_N].jpg``.

Only files matching that capture name are frames. Other folders in the data folder never are:
``pots/<pot_id>/`` (per-pot crops), ``timelapse/`` (videos), ``segments/``, ``_calibration/``,
``_analysis/``, ``_sideview/``, ``renders/`` and hidden folders such as ``.thumbs/``. A folder
with no capture-named photos at all (e.g. a folder of phone pictures) is read the old, generic way:
every image, recursively, minus those folders.

The local date of a frame (``Frame.local_date``, used wherever the tools group "by day") comes from
the sidecar (``timestamp_local``, else a ``timezone`` / ``utc_offset`` field), else from the
configured time zone (``discover(tz=...)``, ``set_default_tz`` or the ``TRELLIS_TZ`` environment
variable), else from this computer's time zone. The day-folder name is never used.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from typing import List, Optional, Tuple, Union

# Only these are frames. RAW .dng files the camera may save next to a JPEG (sidecar "raw_file")
# are deliberately NOT frames: they are the un-averaged first exposure, for manual processing.
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
TS_RE = re.compile(r"(\d{8})T(\d{6})(Z?)")
# Capture file stem written by the camera: <camera_id>_YYYYMMDDTHHMMSSZ, plus _N when a name was
# already taken (only possible if the clock went backwards).
CAPTURE_RE = re.compile(r"^(?P<camera>.+?)_(?P<date>\d{8})T(?P<time>\d{6})Z(?:_(?P<n>\d+))?$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")  # legacy day folder (the camera's LOCAL date)
# Derived-output folders inside a dataset that never contain frames (trellis_segment writes mask
# PNGs and overlay JPEGs under _analysis/; the camera's measurement-calibration wizard writes
# checkerboard / colour-chart / flat-field shots under _calibration/<session>/; side-view height
# photos live under _sideview/; the camera writes per-pot crops under pots/<pot_id>/ and videos
# under timelapse/).
CALIB_DIR = "_calibration"
CALIB_TRIGGER = "calibration"  # sidecar trigger of calibration shots: never a frame, wherever they are
SIDEVIEW_DIR = "_sideview"  # side-view phone photos for plant heights (trellis_segment.heights)
POTS_DIR = "pots"
TIMELAPSE_DIR = "timelapse"
NON_FRAME_DIRS = {POTS_DIR, TIMELAPSE_DIR, "segments", "renders", "calibration", "__pycache__"}
SKIP_DIR_NAMES = {"_analysis", CALIB_DIR, SIDEVIEW_DIR} | NON_FRAME_DIRS
TZ_ENV = "TRELLIS_TZ"

_default_tz: Optional[tzinfo] = None


def parse_tz(spec: Union[str, tzinfo, None]) -> Optional[tzinfo]:
    """'Europe/Berlin', 'UTC', '+01:00' / '-0530', a tzinfo, or None/''/'local' (= this computer)."""
    if spec is None or isinstance(spec, tzinfo):
        return spec
    s = str(spec).strip()
    if not s or s.lower() == "local":
        return None
    if s.upper() in ("UTC", "Z", "GMT"):
        return timezone.utc
    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2}):?(\d{2})?", s, re.I)
    if m:
        off = timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
        return timezone(-off if m.group(1) == "-" else off)
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(s)
    except Exception as e:  # ZoneInfoNotFoundError, ValueError, missing tzdata
        raise ValueError(f"unknown time zone {spec!r} (use e.g. Europe/Berlin, UTC or +01:00)") from e


def set_default_tz(spec: Union[str, tzinfo, None]) -> None:
    """Time zone for frames whose sidecar has no local time (None = TRELLIS_TZ, else this computer)."""
    global _default_tz
    _default_tz = parse_tz(spec)


def default_tz() -> Optional[tzinfo]:
    if _default_tz is not None:
        return _default_tz
    env = os.environ.get(TZ_ENV)
    if env:
        try:
            return parse_tz(env)
        except ValueError:
            return None
    return None


def _to_local(utc: datetime, tz: Optional[tzinfo]) -> datetime:
    return utc.astimezone(tz) if tz is not None else utc.astimezone()


@dataclass
class Frame:
    path: Path
    rel: str
    ts_utc: datetime                 # timezone-aware, UTC
    ts_local: datetime               # timezone-aware, camera local time
    ts_source: str                   # sidecar | filename | mtime
    status: str = "kept"             # "kept" or "dropped:<reason>"
    stats: dict = field(default_factory=dict)
    trigger: Optional[str] = None    # sidecar "trigger": "schedule" | "manual" (None if unknown)
    camera_id: Optional[str] = None  # from the capture file name

    @property
    def kept(self) -> bool:
        return self.status == "kept"

    @property
    def local_date(self) -> date:
        """The camera's local date of this frame (what the tools group "by day")."""
        return self.ts_local.date()


def parse_capture_name(name: str) -> Optional[Tuple[str, datetime, int]]:
    """'<cam>_20261201T080000Z_2.jpg' -> ('<cam>', 2026-12-01 08:00:00 UTC, 2); None if not a
    capture file name (any extension, or a bare stem)."""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    m = CAPTURE_RE.match(stem)
    if not m:
        return None
    try:
        utc = datetime.strptime(m.group("date") + m.group("time"), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return m.group("camera"), utc, int(m.group("n") or 0)


def is_capture_file(name: str) -> bool:
    return (not name.startswith(".") and os.path.splitext(name)[1].lower() in IMAGE_EXTS
            and parse_capture_name(name) is not None)


def _parse_iso(s: str) -> datetime:
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)  # py3.9: handles +HH:MM offsets


def _resolve_time(path: Path, tz: Optional[tzinfo] = None) -> Tuple[datetime, datetime, str, Optional[str]]:
    """(utc, local, source, trigger) from the sidecar, else the file name, else the mtime.

    Local time: sidecar ``timestamp_local``, else sidecar ``timezone`` (IANA) / ``utc_offset``,
    else ``tz`` (None = this computer's zone)."""
    side = path.with_suffix(".json")
    trigger = None
    if side.is_file():
        try:
            meta = json.loads(side.read_text(encoding="utf-8"))
            if isinstance(meta, dict) and isinstance(meta.get("trigger"), str):
                trigger = meta["trigger"]
            utc = _parse_iso(meta["timestamp_utc"])
            if utc.tzinfo is None:
                utc = utc.replace(tzinfo=timezone.utc)
            utc = utc.astimezone(timezone.utc)
            local = None
            loc = meta.get("timestamp_local")
            if loc:
                local = _parse_iso(loc)
                if local.tzinfo is None:
                    local = None  # wall time without an offset: ambiguous, use the zone instead
            if local is None:
                side_tz = None
                for key in ("timezone", "utc_offset"):
                    if isinstance(meta.get(key), str):
                        try:
                            side_tz = parse_tz(meta[key])
                        except ValueError:
                            side_tz = None
                        if side_tz is not None:
                            break
                local = _to_local(utc, side_tz or tz)
            return utc, local, "sidecar", trigger
        except (ValueError, KeyError, OSError, TypeError, AttributeError):
            pass
    m = TS_RE.search(path.stem)
    if m:
        try:
            naive = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
            if m.group(3):  # trailing Z -> UTC
                utc = naive.replace(tzinfo=timezone.utc)
                return utc, _to_local(utc, tz), "filename", trigger
            # no Z: interpret as local time of the configured zone (else this machine's)
            local = naive.replace(tzinfo=tz) if tz is not None else naive.astimezone()
            return local.astimezone(timezone.utc), local, "filename", trigger
        except ValueError:
            pass
    utc = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return utc, _to_local(utc, tz), "mtime", trigger


def _scan(d: Path) -> List[os.DirEntry]:
    try:
        return list(os.scandir(d))
    except OSError:
        return []


def capture_files(data_dir: Path) -> List[Path]:
    """Capture-named photos of a camera data folder: at the top level (flat layout) and in
    ``YYYY-MM-DD/`` day folders (legacy layout), unsorted. Nothing else is looked at."""
    data_dir = Path(data_dir)
    out = []
    for e in _scan(data_dir):
        if e.is_file():
            if is_capture_file(e.name):
                out.append(Path(e.path))
        elif e.is_dir() and DAY_RE.match(e.name):
            out.extend(Path(x.path) for x in _scan(Path(e.path)) if x.is_file() and is_capture_file(x.name))
    return out


def _generic_files(input_dir: Path) -> List[Path]:
    """Every image below ``input_dir`` (hidden and non-frame folders skipped): plain photo folders."""
    out = []
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIR_NAMES)
        out.extend(Path(root) / n for n in files
                   if not n.startswith(".") and os.path.splitext(n)[1].lower() in IMAGE_EXTS)
    return out


def _sort_key(f: Frame):
    p = parse_capture_name(f.path.name)
    # capture frames: the UTC time in the file name, then the collision suffix _N
    return (p[1] if p else f.ts_utc, p[2] if p else 0, f.ts_utc, f.rel)


def discover(input_dir: Path, tz: Union[str, tzinfo, None] = None) -> List[Frame]:
    """Frames of a camera data folder (flat, day folders or both), sorted by capture time.

    Falls back to every image below ``input_dir`` (skipping hidden and non-frame folders) when
    the folder has no capture-named photos at all. ``tz`` is the time zone for frames whose
    sidecar has no local time (default: ``set_default_tz`` / TRELLIS_TZ / this computer)."""
    input_dir = Path(input_dir)
    zone = parse_tz(tz) if tz is not None else default_tz()
    paths = capture_files(input_dir) or _generic_files(input_dir)
    frames = []
    for p in paths:
        utc, local, src, trigger = _resolve_time(p, zone)
        if trigger == CALIB_TRIGGER:
            continue
        cap = parse_capture_name(p.name)
        frames.append(Frame(p, p.relative_to(input_dir).as_posix(), utc, local, src, trigger=trigger,
                            camera_id=cap[0] if cap else None))
    frames.sort(key=_sort_key)
    return frames


def resolve_input(path: Path) -> Tuple[Path, Optional[date]]:
    """Back-compat for commands that took a day folder: ``DATA/YYYY-MM-DD`` -> (DATA, that date).

    A day folder that exists and holds capture photos (legacy layout) is still returned as is
    (no date filter needed). One that doesn't exist but whose parent is a data folder (flat
    layout: the date lives in the file names) maps to the parent plus a one-day filter."""
    path = Path(path)
    if DAY_RE.match(path.name) and not path.is_dir() and path.parent.is_dir():
        try:
            return path.parent, date.fromisoformat(path.name)
        except ValueError:
            pass
    return path, None


def local_days(frames: List[Frame]) -> List[dict]:
    """[{"date": "YYYY-MM-DD", "first": i, "last": i, "n": k}] over a time-sorted frame list."""
    out: List[dict] = []
    by = {}
    for i, f in enumerate(frames):
        d = f.local_date.isoformat()
        if d not in by:
            by[d] = {"date": d, "first": i, "last": i, "n": 0}
            out.append(by[d])
        by[d]["last"] = i
        by[d]["n"] += 1
    return sorted(out, key=lambda x: x["date"])


def parse_triggers(spec: str) -> Tuple[str, ...]:
    """'schedule' or 'schedule,manual' -> ('schedule',) / ('schedule', 'manual')."""
    items = tuple(t.strip().lower() for t in str(spec).split(",") if t.strip())
    if not items or not all(re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", t) for t in items):
        raise ValueError(f"invalid trigger list {spec!r}, expected e.g. 'schedule' or 'schedule,manual'")
    return items


def parse_hours(spec: str) -> Tuple[time, time]:
    a, b = spec.split("-")
    return time.fromisoformat(a.strip()), time.fromisoformat(b.strip())


def in_hours(t: time, start: time, end: time) -> bool:
    """Half-open window [start, end); wraps midnight when start > end."""
    if start <= end:
        return start <= t < end
    return t >= start or t < end


def apply_filters(frames: List[Frame], start: Optional[date] = None, end: Optional[date] = None,
                  hours: Optional[Tuple[time, time]] = None, every: int = 1,
                  triggers: Optional[Tuple[str, ...]] = None) -> List[Frame]:
    """Mark filtered frames as dropped (dates are inclusive, local time); return kept frames.

    ``triggers`` keeps only frames whose sidecar trigger is in the list (e.g. ("schedule",) to
    leave out manual test shots). Frames without a known trigger (no sidecar) are kept."""
    kept = []
    for f in frames:
        d = f.local_date
        if (start and d < start) or (end and d > end):
            f.status = "dropped:date"
        elif hours and not in_hours(f.ts_local.time().replace(tzinfo=None), *hours):
            f.status = "dropped:hours"
        elif triggers and f.trigger is not None and f.trigger not in triggers:
            f.status = "dropped:trigger"
        else:
            kept.append(f)
    if every > 1:
        for i, f in enumerate(kept):
            if i % every:
                f.status = "dropped:every"
        kept = kept[::every]
    return kept
