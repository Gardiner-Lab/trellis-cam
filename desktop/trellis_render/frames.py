"""Frame discovery, timestamp resolution and time-based filtering."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import List, Optional, Tuple

# Only these are frames. RAW .dng files the camera may save next to a JPEG (sidecar "raw_file")
# are deliberately NOT frames: they are the un-averaged first exposure, for manual processing.
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
TS_RE = re.compile(r"(\d{8})T(\d{6})(Z?)")
# Derived-output folders inside a dataset that never contain frames (separate analysis tools may
# write under _analysis/ and _sideview/; the camera's measurement-calibration wizard writes
# checkerboard / colour-chart / flat-field shots under _calibration/<session>/).
CALIB_DIR = "_calibration"
CALIB_TRIGGER = "calibration"  # sidecar trigger of calibration shots: never a frame, wherever they are
SIDEVIEW_DIR = "_sideview"  # side-view photos taken for external analysis
SKIP_DIR_NAMES = {"_analysis", CALIB_DIR, SIDEVIEW_DIR}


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
    sidecar: Optional[bool] = None   # is there a <name>.json next to it (None: not looked)

    @property
    def kept(self) -> bool:
        return self.status == "kept"


def _parse_iso(s: str) -> datetime:
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)  # py3.9: handles +HH:MM offsets


def _resolve_time(path: Path, has_side: Optional[bool] = None,
                  known: Optional[str] = None) -> Tuple[datetime, datetime, str, Optional[str]]:
    """(utc, local, source, trigger) from the sidecar, else the file name, else the time already
    read from the photo (``known``, local time as ISO text; source "photo"), else the mtime.

    ``has_side`` says whether the sidecar is there when the caller has the folder's listing: on a
    network drive asking for each file takes minutes for a long series."""
    side = path.with_suffix(".json")
    trigger = None
    if side.is_file() if has_side is None else has_side:
        try:
            meta = json.loads(side.read_text(encoding="utf-8"))
            if isinstance(meta, dict) and isinstance(meta.get("trigger"), str):
                trigger = meta["trigger"]
            utc = _parse_iso(meta["timestamp_utc"])
            if utc.tzinfo is None:
                utc = utc.replace(tzinfo=timezone.utc)
            utc = utc.astimezone(timezone.utc)
            loc = meta.get("timestamp_local")
            local = _parse_iso(loc) if loc else utc.astimezone()
            if local.tzinfo is None:
                local = local.astimezone()
            return utc, local, "sidecar", trigger
        except (ValueError, KeyError, OSError, TypeError):
            pass
    m = TS_RE.search(path.stem)
    if m:
        try:
            naive = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
            if m.group(3):  # trailing Z -> UTC
                utc = naive.replace(tzinfo=timezone.utc)
                return utc, utc.astimezone(), "filename", trigger
            local = naive.astimezone()  # no Z: interpret as this machine's local time
            return local.astimezone(timezone.utc), local, "filename", trigger
        except ValueError:
            pass
    if known:
        try:
            local = datetime.fromisoformat(known).astimezone()
            return local.astimezone(timezone.utc), local, "photo", trigger
        except ValueError:
            pass
    utc = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return utc, utc.astimezone(), "mtime", trigger


def discover(input_dir: Path, known_times: Optional[dict] = None) -> List[Frame]:
    """Recursively find images (skipping hidden dirs such as .thumbs), sorted by time.

    ``known_times``: {path relative to input_dir: local time as ISO text} for photos whose name
    carries no time, read from the photos earlier (see _resolve_time)."""
    input_dir = Path(input_dir)
    frames = []
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIR_NAMES)
        names = set(files)   # the sidecars are looked up here: no question to the disk per photo
        for name in files:
            p = Path(root) / name
            if p.suffix.lower() not in IMAGE_EXTS or name.startswith("."):
                continue
            rel = p.relative_to(input_dir).as_posix()
            has_side = (p.stem + ".json") in names
            utc, local, src, trigger = _resolve_time(p, has_side, known_times.get(rel) if known_times else None)
            if trigger == CALIB_TRIGGER:
                continue
            frames.append(Frame(p, rel, utc, local, src, trigger=trigger, sidecar=has_side))
    frames.sort(key=lambda f: (f.ts_utc, f.rel))
    return frames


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
        d = f.ts_local.date()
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
