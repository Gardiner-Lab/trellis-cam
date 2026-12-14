"""Calibration sessions as written by the camera's /calibrate wizard::

    <data>/_calibration/<session_id>/session.json
    <data>/_calibration/<session_id>/<step>_<NN>_<camera>_<UTC stamp>.jpg / .json / .dng

Sidecars carry ``"trigger": "calibration"``, ``calib_step``, ``calib_session``, ``calib_params``.
``manual.json`` (written by the dashboard calibration page) holds clicked scale points, chart
corners and excluded shots.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

CALIB_DIR = "_calibration"
SESSION_RE = re.compile(r"^\d{8}T\d{6}Z(?:-[A-Za-z0-9]{1,16})?$")
SHOT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}\.(?:jpg|jpeg|png)$", re.I)
STEPS = ("scale", "distortion", "colour", "flat", "dark", "reference")
PROFILE_JSON = "calibration_profile.json"
PROFILE_NPZ = "calibration_profile.npz"
REPORT_HTML = "report.html"
MANUAL_JSON = "manual.json"
SESSION_JSON = "session.json"


def _read_json(p: Path) -> Optional[dict]:
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def parse_utc(s) -> Optional[float]:
    if not isinstance(s, str) or not s.strip():
        return None
    s = s.strip()
    try:
        dt = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)
    except ValueError:
        m = re.match(r"^(\d{8})T(\d{6})Z", s)
        if not m:
            return None
        dt = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def utc_iso(t: Optional[float]) -> Optional[str]:
    if t is None:
        return None
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Shot:
    name: str
    path: Path
    step: str
    index: int
    params: dict
    sidecar: dict
    t: Optional[float]

    @property
    def raw_path(self) -> Optional[Path]:
        raw = self.sidecar.get("raw_file")
        if isinstance(raw, str) and raw.lower().endswith(".dng") and "/" not in raw and "\\" not in raw:
            p = self.path.parent / raw
            return p if p.is_file() else None
        return None


@dataclass
class Session:
    dir: Path
    meta: dict
    shots: List[Shot]
    manual: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return self.dir.name

    @property
    def camera_id(self) -> Optional[str]:
        return self.meta.get("camera_id") or next((s.sidecar.get("camera_id") for s in self.shots
                                                   if s.sidecar.get("camera_id")), None)

    @property
    def started(self) -> Optional[float]:
        t = parse_utc(self.meta.get("created_utc")) or parse_utc(self.id)
        cands = [x for x in [t] + [s.t for s in self.shots] if x is not None]
        return min(cands) if cands else None

    @property
    def finished(self) -> Optional[float]:
        t = parse_utc(self.meta.get("finished_utc"))
        ts = [s.t for s in self.shots if s.t is not None]
        cands = [x for x in [t] + ts if x is not None]
        return max(cands) if cands else self.started

    def by_step(self, step: str, include_excluded: bool = False) -> List[Shot]:
        excl = set(self.manual.get("exclude") or [])
        return [s for s in self.shots if s.step == step and (include_excluded or s.name not in excl)]

    @property
    def resolution(self) -> Optional[List[int]]:
        for s in self.shots:
            r = s.sidecar.get("resolution")
            if isinstance(r, list) and len(r) == 2:
                return [int(r[0]), int(r[1])]
        r = self.meta.get("resolution")
        return [int(r[0]), int(r[1])] if isinstance(r, list) and len(r) == 2 else None

    @property
    def dataset_dir(self) -> Optional[Path]:
        """<data> if this session lives in <data>/_calibration/<id>/."""
        return self.dir.parent.parent if self.dir.parent.name == CALIB_DIR else None

    def events_path(self) -> Optional[Path]:
        for base in [self.dir] + ([self.dataset_dir] if self.dataset_dir else []):
            for p in (base / "events.csv", base / "_meta" / "events.csv"):
                if p.is_file():
                    return p
        return None

    def counts(self) -> Dict[str, int]:
        out = {s: 0 for s in STEPS}
        for sh in self.shots:
            out[sh.step] = out.get(sh.step, 0) + 1
        return out


def load_session(path) -> Session:
    """``path``: a session folder, a ``_calibration`` folder or a dataset folder (newest session)."""
    p = Path(path)
    if not p.is_dir():
        raise FileNotFoundError(f"{p} is not a directory")
    if not (p / SESSION_JSON).is_file() and not _has_calib_shots(p):
        sess = list_sessions(p)
        if not sess:
            raise FileNotFoundError(f"no calibration session in {p} (expected {CALIB_DIR}/<session_id>/)")
        p = sess[0]
    meta = _read_json(p / SESSION_JSON) or {}
    shots = []
    for f in sorted(p.iterdir()):
        if not f.is_file() or not SHOT_RE.match(f.name) or f.name.startswith("."):
            continue
        side = _read_json(f.with_suffix(".json")) or {}
        step = side.get("calib_step")
        if side.get("trigger") != "calibration" or step not in STEPS:
            m = re.match(r"^([a-z]+)_\d+_", f.name)
            if not m or m.group(1) not in STEPS:
                continue
            step = m.group(1)
        params = side.get("calib_params") if isinstance(side.get("calib_params"), dict) else {}
        t = parse_utc(side.get("timestamp_utc"))
        try:
            idx = int(side.get("calib_index") or re.match(r"^[a-z]+_(\d+)_", f.name).group(1))
        except (AttributeError, ValueError, TypeError):
            idx = 0
        shots.append(Shot(f.name, f, step, idx, params, side, t))
    shots.sort(key=lambda s: (STEPS.index(s.step), s.index, s.name))
    return Session(p, meta, shots, _read_json(p / MANUAL_JSON) or {})


def _has_calib_shots(p: Path) -> bool:
    try:
        return any(SHOT_RE.match(f.name) and re.match(r"^(%s)_\d+_" % "|".join(STEPS), f.name) for f in p.iterdir())
    except OSError:
        return False


def list_sessions(root) -> List[Path]:
    """Session folders under ``root`` (a dataset or a ``_calibration`` folder), newest first."""
    root = Path(root)
    base = root if root.name == CALIB_DIR else root / CALIB_DIR
    if not base.is_dir():
        return []
    out = [d for d in base.iterdir() if d.is_dir() and SESSION_RE.match(d.name)]
    return sorted(out, key=lambda d: d.name, reverse=True)
