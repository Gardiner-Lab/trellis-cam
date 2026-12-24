"""Library scanning, per-dataset frame index, thumbnails/luma cache, gaps, videos and annotations.

A *library* is a directory holding one or more *datasets* (a camera's data folder as copied off the
device: ``YYYY-MM-DD/<camera>_<ts>Z.jpg`` + sidecar JSON, ``captures.csv``, ``.thumbs/``).
Frame discovery and timestamp resolution are delegated to :mod:`trellis_render.frames`.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from trellis_render.analyze import LUMA_W
from trellis_render.encode import EncodeError, ffmpeg_exe
from trellis_render.frames import IMAGE_EXTS, TS_RE, Frame, discover

DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CACHE_DIR = ".dashboard_cache"
RENDERS_DIR = "renders"
ANNOTATIONS_FILE = "annotations.json"
LIBRARY_FILE = ".trellis-library.json"  # in the library folder: which datasets were removed from the list,
#                                         and which folders elsewhere are used where they are ("linked")
LINKED_FRESH_S = 20.0  # how long the listing of a folder used where it is is taken as it is
TIMES_FILE = "photo_times.json"  # in the cache folder: capture times read from photos whose name has none
SCALE_FILE = "scale.json"
META_DIR = "_meta"  # day ZIPs from the camera carry captures/skipped/events.csv here
# derived-output folders that separate analysis tools may write into a dataset: never frames
ANALYSIS_DIR = "_analysis"
SIDEVIEW_DIR = "_sideview"
SKIP_DIRS = {RENDERS_DIR, CACHE_DIR, ANALYSIS_DIR, SIDEVIEW_DIR, "__pycache__"}
THUMB_W = 480
DARK_LUMA = 10.0  # same default as trellis_render --min-brightness
MAX_SCAN_DEPTH = 4

# (key, label, unit, sidecar metadata key, scale, list index)
META_SERIES = [
    ("mean_brightness", "Mean brightness (camera)", "0-255", "MeanBrightness", 1.0, None),
    ("exposure_ms", "Exposure time", "ms", "ExposureTime", 1e-3, None),
    ("analogue_gain", "Analogue gain", "x", "AnalogueGain", 1.0, None),
    ("colour_temperature", "Colour temperature", "K", "ColourTemperature", 1.0, None),
    ("lux", "Lux", "lx", "Lux", 1.0, None),
    ("sensor_temperature", "Sensor temperature", "°C", "SensorTemperature", 1.0, None),
    ("lens_position", "Lens position", "dpt", "LensPosition", 1.0, None),
    ("colour_gain_r", "Colour gain R", "x", "ColourGains", 1.0, 0),
    ("colour_gain_b", "Colour gain B", "x", "ColourGains", 1.0, 1),
    ("averaged_frames", "Averaged frames", "n", "AveragedFrames", 1.0, None),
]
REPORT_SERIES = ["dx", "dy", "angle_deg", "ecc", "luma"]


class PathError(ValueError):
    """A client-supplied path escapes its allowed root or is malformed."""


def safe_join(base: Path, rel: str) -> Path:
    """Resolve ``rel`` under ``base``; raise PathError on traversal, absolute paths or drive letters."""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        raise PathError("empty or invalid path")
    norm = rel.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm) or norm.startswith("//"):
        raise PathError("absolute paths are not allowed")
    parts = PurePosixPath(norm).parts
    if any(p in ("..", "") for p in parts) or any(":" in p for p in parts):
        raise PathError("path traversal is not allowed")
    base_r = Path(base).resolve()
    target = (base_r / Path(*parts)).resolve()
    if target != base_r and not target.is_relative_to(base_r):
        raise PathError("path escapes the library")
    return target


def _num(v, index=None, scale=1.0) -> Optional[float]:
    if index is not None:
        try:
            v = v[index]
        except (TypeError, IndexError, KeyError):
            return None
    elif isinstance(v, (list, tuple)):
        v = v[0] if v else None
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v) * scale
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def read_skipped(p: Path) -> List[dict]:
    """Parse the device's ``skipped.csv`` (slots skipped because the scene was dark)."""
    out: List[dict] = []
    if not p.is_file():
        return out
    try:
        with open(p, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                ts = (row.get("timestamp_utc") or "").strip()
                if not ts:
                    continue
                try:
                    dt = datetime.fromisoformat(ts[:-1] + "+00:00" if ts.endswith("Z") else ts)
                except ValueError:
                    continue
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                out.append({"t": dt.timestamp(), "local": (row.get("timestamp_local") or "").strip(),
                            "reason": (row.get("reason") or "").strip(),
                            "brightness": _num(row.get("brightness")), "lux": _num(row.get("lux")),
                            "exposure_ms": _num(row.get("exposure_time_us"), scale=1e-3),
                            "analogue_gain": _num(row.get("analogue_gain"))})
    except OSError:
        return out
    out.sort(key=lambda r: r["t"])
    return out


def read_events(p: Path) -> List[dict]:
    """Parse the device's ``events.csv`` (calibrations, settings changes, pause/resume, clock
    sets, restarts: possible discontinuities in the data)."""
    out: List[dict] = []
    if not p.is_file():
        return out
    try:
        with open(p, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                ts = (row.get("timestamp_utc") or "").strip()
                ev = (row.get("event") or "").strip()
                if not ts or not ev:
                    continue
                try:
                    dt = datetime.fromisoformat(ts[:-1] + "+00:00" if ts.endswith("Z") else ts)
                except ValueError:
                    continue
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                raw = row.get("details") or ""
                try:
                    details = json.loads(raw) if raw.strip() else {}
                except ValueError:
                    details = raw
                out.append({"t": dt.timestamp(), "utc": ts, "local": (row.get("timestamp_local") or "").strip(),
                            "event": ev, "details": details})
    except (OSError, csv.Error, UnicodeDecodeError):
        return out
    out.sort(key=lambda r: r["t"])
    return out


def _read_json(p: Path) -> Optional[dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def write_json_atomic(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def read_image(path: Path, flags: int = cv2.IMREAD_COLOR) -> Optional[np.ndarray]:
    """cv2 image read that also works with non-ASCII Windows paths."""
    try:
        buf = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if buf.size == 0:
        return None
    return cv2.imdecode(buf, flags)


def make_thumb(src: Path, width: int = THUMB_W) -> Optional[np.ndarray]:
    """Decode at reduced resolution (fast for 12 MP JPEGs) and resize to ``width``."""
    try:
        with Image.open(src) as im:
            w0 = im.size[0]
    except OSError:
        return None
    flag = cv2.IMREAD_COLOR
    for f, red in ((8, cv2.IMREAD_REDUCED_COLOR_8), (4, cv2.IMREAD_REDUCED_COLOR_4), (2, cv2.IMREAD_REDUCED_COLOR_2)):
        if w0 // f >= width:
            flag = red
            break
    img = read_image(src, flag)
    if img is None:
        return None
    h, w = img.shape[:2]
    if w > width:
        img = cv2.resize(img, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)
    return img


def image_luma(img: np.ndarray) -> float:
    return float(np.array(cv2.mean(img)[:3]) @ LUMA_W)


# ---------------------------------------------------------------------------------------------
# dataset discovery


def _images_in(d: Path, limit: int = 2000) -> bool:
    try:
        with os.scandir(d) as entries:
            for i, e in enumerate(entries):
                if i > limit:
                    break
                if e.is_file() and not e.name.startswith(".") and Path(e.name).suffix.lower() in IMAGE_EXTS:
                    return True
    except OSError:
        pass
    return False


PHOTOS_MARK = ".trellis-photos.json"  # a folder of separate photos (not a timelapse), imported as it is


def is_photo_set(d: Path) -> bool:
    """A library folder of separate photos: imported with its sub-folders and file names kept."""
    return (Path(d) / PHOTOS_MARK).is_file()


def is_dataset_dir(d: Path) -> bool:
    if DAY_RE.match(d.name):
        return False  # a day folder is part of a dataset, never a dataset by itself
    if (d / "captures.csv").is_file() or is_photo_set(d):
        return True
    try:
        for e in os.scandir(d):
            if e.is_dir() and DAY_RE.match(e.name) and _images_in(Path(e.path)):
                return True
            if e.is_file() and TS_RE.search(e.name) and Path(e.name).suffix.lower() in IMAGE_EXTS:
                return True
    except OSError:
        return False
    return False


def _walk_some(root: Path, max_depth: int = MAX_SCAN_DEPTH, limit: int = 400):
    """os.walk of the first folders of ``root`` (not the results and cache folders): to see whether it holds photos."""
    seen = 0
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS)
        if len(Path(d).relative_to(root).parts) >= max_depth:
            dirs[:] = []
        yield d, dirs, files
        seen += 1
        if seen >= limit:
            return


def find_datasets(root: Path, max_depth: int = MAX_SCAN_DEPTH) -> List[Path]:
    root = Path(root).resolve()
    found: List[Path] = []
    stack: List[Tuple[Path, int]] = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        if is_dataset_dir(d):
            found.append(d)
            continue
        if depth >= max_depth:
            continue
        try:
            subs = sorted((Path(e.path) for e in os.scandir(d) if e.is_dir()), reverse=True)
        except OSError:
            continue
        for s in subs:
            if s.name.startswith(".") or s.name in SKIP_DIRS:
                continue
            try:
                if not s.resolve().is_relative_to(root):  # symlink/junction out of the library
                    continue
            except OSError:
                continue
            stack.append((s, depth + 1))
    return sorted(found, key=lambda p: p.as_posix().lower())


# ---------------------------------------------------------------------------------------------
# gaps


def detect_gaps(t: List[float], local_minutes: List[float], factor: float = 1.5,
                skipped: Optional[List[float]] = None) -> dict:
    """Find intervals longer than ``factor`` x the median capture interval.

    Each gap gets a ``kind``:

    * ``dark``      - covered by rows of the device's ``skipped.csv`` (shot skipped because the lights
                      were off); explained, not flagged.
    * ``scheduled`` - recurs at the same local time of day (e.g. an active-hours window); not flagged.
    * ``missed``    - unexplained missed captures; flagged.
    """
    res = {"interval_s": None, "gaps": [], "n_gaps": 0, "n_flagged": 0, "missed": 0,
           "n_dark_gaps": 0, "n_scheduled": 0}
    if len(t) < 3:
        return res
    d = np.diff(np.asarray(t, np.float64))
    pos = d[d > 0]
    if not len(pos):
        return res
    interval = float(np.median(pos))
    res["interval_s"] = round(interval, 3)
    sk = np.sort(np.asarray(skipped or [], np.float64))
    gaps = []
    for i in np.nonzero(d > factor * interval)[0]:
        i = int(i)
        missed = max(1, int(round(d[i] / interval)) - 1)
        n_sk = int(np.searchsorted(sk, t[i + 1], "left") - np.searchsorted(sk, t[i], "right")) if len(sk) else 0
        gaps.append({"after": i, "start": t[i], "end": t[i + 1], "duration_s": float(d[i]),
                     "missed": missed, "skipped": n_sk,
                     "start_tod": local_minutes[i], "end_tod": local_minutes[i + 1], "scheduled": False,
                     "kind": "dark" if n_sk >= max(1, 0.5 * missed) else "missed"})
    tol = max(2 * interval / 60.0, 15.0)

    def close(a, b):
        x = abs(a - b) % 1440
        return min(x, 1440 - x) <= tol

    for g in gaps:
        if g["duration_s"] >= 86400 or g["kind"] == "dark":
            continue
        g["scheduled"] = any(o is not g and o["duration_s"] < 86400 and close(o["start_tod"], g["start_tod"])
                             and close(o["end_tod"], g["end_tod"]) for o in gaps)
    for g in gaps:
        g.pop("start_tod")
        g.pop("end_tod")
        if g["scheduled"]:
            g["kind"] = "scheduled"
        g["scheduled"] = g["kind"] != "missed"  # back-compat: "explained" (not flagged)
    flagged = [g for g in gaps if g["kind"] == "missed"]
    res.update(gaps=gaps, n_gaps=len(gaps), n_flagged=len(flagged), missed=sum(g["missed"] for g in flagged),
               n_dark_gaps=sum(g["kind"] == "dark" for g in gaps),
               n_scheduled=sum(g["kind"] == "scheduled" for g in gaps))
    return res


# ---------------------------------------------------------------------------------------------
# video probing


_probe_cache: Dict[Tuple[str, float, int], dict] = {}


def probe_video(path: Path) -> dict:
    """Parse ``ffmpeg -i`` output: duration, fps, size, comment metadata (render args)."""
    st = path.stat()
    key = (str(path), st.st_mtime, st.st_size)
    if key in _probe_cache:
        return _probe_cache[key]
    info: dict = {"duration_s": None, "fps": None, "width": None, "height": None, "comment": None}
    try:
        out = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True,
                             text=True, errors="replace", timeout=20).stderr
    except (EncodeError, OSError, subprocess.SubprocessError):
        return info
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", out)
    if m:
        info["duration_s"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", out)
    if m:
        info["width"], info["height"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"([\d.]+) fps", out) or re.search(r"([\d.]+) tbr", out)
    if m:
        info["fps"] = float(m.group(1))
    m = re.search(r"^\s*comment\s*:\s*(.*)$", out, re.M)
    if m:
        info["comment"] = m.group(1).strip()
    _probe_cache[key] = info
    return info


# ---------------------------------------------------------------------------------------------
# dataset


def linked_id(folder: Path) -> str:
    """The id of a folder used where it is (not inside the library folder)."""
    return hashlib.sha1(("link:" + str(folder)).encode("utf-8")).hexdigest()[:10]


def photo_time(path: Path) -> str:
    """When a photo was taken, from the photo itself (EXIF), as local time 2026-12-08T15:19:55; '' when it has none."""
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            for stamp in (exif.get_ifd(0x8769).get(36867), exif.get(306)):
                try:
                    return datetime.strptime(str(stamp).strip()[:19], "%Y:%m:%d %H:%M:%S").isoformat(timespec="seconds")
                except ValueError:
                    continue
    except Exception:  # noqa: BLE001 - not an image Pillow reads, or no EXIF: the file's date stays
        pass
    return ""


class Dataset:
    def __init__(self, root: Path, library_root: Path, linked: bool = False):
        self.root = Path(root).resolve()
        self.linked = linked            # a folder elsewhere, used where it is: everything is read and written there
        if linked:
            self.rel = str(self.root)
            self.name = self.root.name
            self.id = linked_id(self.root)
        else:
            rel = self.root.relative_to(library_root).as_posix()
            self.rel = "" if rel == "." else rel
            self.name = self.rel or self.root.name
            self.id = hashlib.sha1(self.rel.encode("utf-8")).hexdigest()[:10]
        self.lock = threading.RLock()
        self.ann_lock = threading.Lock()
        self._sig = None
        self.frames: List[Frame] = []
        self.records: List[dict] = []
        self.camera_id: Optional[str] = None
        self.gaps: dict = {}
        self.skipped: List[dict] = []
        self.events: List[dict] = []
        self._luma: Dict[str, list] = {}  # rel -> [mtime, size, luma]
        self._luma_loaded = False
        self._luma_dirty = 0
        self.warm_state = {"running": False, "done": 0, "total": 0}
        self._sig_at = 0.0
        self._dev_thumbs = True         # is there a .thumbs folder from the camera (looked up when loading)

    # -- index ------------------------------------------------------------------------------

    def _signature(self):
        sig = []
        try:
            st = self.root.stat()
            sig.append(st.st_mtime_ns)
            for name in ("skipped.csv", "events.csv"):
                sk = self.log_path(name)
                if sk.is_file():
                    sig.append((name, sk.stat().st_mtime_ns, sk.stat().st_size))
            for e in os.scandir(self.root):
                if e.is_dir() and not e.name.startswith(".") and e.name not in SKIP_DIRS:
                    sig.append((e.name, e.stat().st_mtime_ns))
        except OSError:
            pass
        return tuple(sig)

    def log_path(self, name: str) -> Path:
        """A device log (skipped.csv / events.csv) at the dataset root, or in _meta/ (day ZIP)."""
        p = self.root / name
        if not p.is_file() and (self.root / META_DIR / name).is_file():
            return self.root / META_DIR / name
        return p

    def load(self, force: bool = False) -> "Dataset":
        with self.lock:
            # a folder used where it is, often on a network drive: listing a long series there takes
            # seconds, so what was read is taken as it is for a short while (Rescan reads it anew)
            if not force and self.linked and self._sig is not None and time.time() - self._sig_at < LINKED_FRESH_S:
                return self
            sig = self._signature()
            self._sig_at = time.time()
            if not force and sig == self._sig and self.frames is not None and self._sig is not None:
                return self
            known = {k: v for k, v in (_read_json(self.cache_dir / TIMES_FILE) or {}).items() if isinstance(v, str)}
            frames = [f for f in discover(self.root, known)
                      if not f.rel.startswith(RENDERS_DIR + "/")]
            frames = self._photo_times(frames, known)
            self._dev_thumbs = (self.root / ".thumbs").is_dir()
            records = []
            cams = {}
            for i, f in enumerate(frames):
                side = (_read_json(f.path.with_suffix(".json")) if f.sidecar is not False else None) or {}
                md = side.get("metadata") if isinstance(side.get("metadata"), dict) else {}
                rec = {"i": i, "rel": f.rel, "t": f.ts_utc.timestamp(),
                       "local": f.ts_local.isoformat(timespec="seconds"),
                       "off": int(f.ts_local.utcoffset().total_seconds() // 60) if f.ts_local.utcoffset() else 0,
                       "src": f.ts_source, "trigger": side.get("trigger")}
                for key, _l, _u, mkey, scale, idx in META_SERIES:
                    rec[key] = _num(md.get(mkey), idx, scale)
                rec["raw"] = self._raw_rel(f, side)
                cam = side.get("camera_id")
                if not cam:
                    m = re.match(r"(.+?)_\d{8}T\d{6}", f.path.stem)
                    cam = m.group(1) if m else None
                if cam:
                    cams[cam] = cams.get(cam, 0) + 1
                res = side.get("resolution")
                if isinstance(res, (list, tuple)) and len(res) == 2:
                    rec["w"], rec["h"] = res
                elif side.get("width") and side.get("height"):
                    rec["w"], rec["h"] = side["width"], side["height"]
                records.append(rec)
            self.frames, self.records = frames, records
            self.camera_id = max(cams, key=cams.get) if cams else None
            mins = []
            for f in frames:
                lt = f.ts_local
                mins.append(lt.hour * 60 + lt.minute + lt.second / 60.0)
            self.skipped = read_skipped(self.log_path("skipped.csv"))
            self.events = read_events(self.log_path("events.csv"))
            self.gaps = detect_gaps([r["t"] for r in records], mins, skipped=[s["t"] for s in self.skipped])
            self._sig = sig
            self._load_luma()
            return self

    def _photo_times(self, frames: List[Frame], known: dict) -> List[Frame]:
        """Photos whose name carries no time (another camera's, used where they are) would be ordered
        by the file's date. Their time is read from the photo itself instead, once: it is kept in
        the cache folder (``known``, which discover has used already), so only new photos are opened
        the next time. A photo without a time of its own is kept as '' and keeps its file date."""
        todo = [f for f in frames if f.ts_source == "mtime" and f.rel not in known]
        if not todo:
            return frames
        with ThreadPoolExecutor(8, thread_name_prefix="photo-times") as pool:
            for f, when in zip(todo, pool.map(lambda f: photo_time(f.path), todo)):
                known[f.rel] = when
                if when:
                    local = datetime.fromisoformat(when).astimezone()   # of this computer's zone, like a time in a file name
                    f.ts_local, f.ts_utc, f.ts_source = local, local.astimezone(timezone.utc), "photo"
        there = {f.rel for f in frames}
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.cache_dir / TIMES_FILE, {k: v for k, v in known.items() if k in there and isinstance(v, str)})
        except OSError:
            pass   # a folder that cannot be written: the times are read again the next time
        frames.sort(key=lambda f: (f.ts_utc, f.rel))
        return frames

    @staticmethod
    def _raw_rel(f: Frame, side: dict) -> Optional[str]:
        """Dataset-relative path of the frame's RAW .dng (sidecar ``raw_file``), if it exists.
        DNGs are never frames themselves (trellis_render.frames ignores them)."""
        name = side.get("raw_file")
        if not isinstance(name, str) or not name.lower().endswith(".dng") or "/" in name or "\\" in name \
                or name.startswith("."):
            return None
        if not (f.path.parent / name).is_file():
            return None
        return str(PurePosixPath(f.rel).parent / name)

    def frame(self, i: int) -> Frame:
        self.load()
        if not 0 <= i < len(self.frames):
            raise IndexError(i)
        return self.frames[i]

    # -- thumbnails & luma ------------------------------------------------------------------

    @property
    def cache_dir(self) -> Path:
        return self.root / CACHE_DIR

    def _load_luma(self) -> None:
        if self._luma_loaded:
            return
        d = _read_json(self.cache_dir / "luma.json") or {}
        self._luma = {k: v for k, v in d.get("frames", {}).items() if isinstance(v, list) and len(v) == 3}
        self._luma_loaded = True

    def save_luma(self) -> None:
        with self.lock:
            if not self._luma_dirty:
                return
            data = {"version": 1, "thumb_width": THUMB_W, "frames": dict(self._luma)}
            self._luma_dirty = 0
        try:
            write_json_atomic(self.cache_dir / "luma.json", data)
        except OSError:
            pass

    def device_thumb(self, f: Frame) -> Optional[Path]:
        if not self._dev_thumbs:
            return None
        rel = PurePosixPath(f.rel)
        for cand in (self.root / ".thumbs" / rel.parent / (rel.stem + ".jpg"),
                     self.root / ".thumbs" / (rel.stem + ".jpg")):
            if cand.is_file():
                return cand
        return None

    def cached_thumb_path(self, f: Frame) -> Path:
        rel = PurePosixPath(f.rel)
        return self.cache_dir / "thumbs" / rel.parent / (rel.stem + ".jpg")

    def luma_of(self, f: Frame) -> Optional[float]:
        v = self._luma.get(f.rel)
        if not v:
            return None
        if self.linked:   # used where it is, often on a network drive: asking for every photo takes minutes there
            return v[2]
        try:
            st = f.path.stat()
        except OSError:
            return None
        return v[2] if (v[0] == int(st.st_mtime) and v[1] == st.st_size) else None

    def ensure_thumb(self, i: int) -> Tuple[Optional[Path], Optional[bytes]]:
        """Return (path, None) of a thumbnail on disk, or (None, jpeg bytes) if it can't be cached."""
        f = self.frame(i)
        dev = self.device_thumb(f)
        cached = self.cached_thumb_path(f)
        try:
            st = f.path.stat()
        except OSError:
            return None, None
        if dev is None and cached.is_file() and cached.stat().st_mtime >= st.st_mtime:
            if self.luma_of(f) is None:
                img = read_image(cached)
                if img is not None:
                    self._set_luma(f, st, image_luma(img))
            return cached, None
        if dev is not None:
            if self.luma_of(f) is None:
                img = read_image(dev)
                if img is not None:
                    self._set_luma(f, st, image_luma(img))
            return dev, None
        img = make_thumb(f.path)
        if img is None:
            return None, None
        self._set_luma(f, st, image_luma(img))
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 82])
        if not ok:
            return None, None
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_name(f".{cached.name}.{uuid.uuid4().hex[:6]}.tmp")
            tmp.write_bytes(buf.tobytes())
            os.replace(tmp, cached)
            return cached, None
        except OSError:
            return None, buf.tobytes()  # read-only dataset: serve from memory

    def _set_luma(self, f: Frame, st, luma: float) -> None:
        with self.lock:
            self._luma[f.rel] = [int(st.st_mtime), st.st_size, round(luma, 2)]
            self._luma_dirty += 1

    def warm(self, stop: Optional[threading.Event] = None) -> None:
        """Generate missing thumbnails and luma values (run in a background thread)."""
        self.load()
        have = set()      # the thumbnails made earlier, from one listing per folder
        base = self.cache_dir / "thumbs"
        for d, _dirs, files in os.walk(base):
            have.update((Path(d) / n).relative_to(base).as_posix() for n in files)
        todo = [i for i, f in enumerate(self.frames)
                if self.luma_of(f) is None or (self.device_thumb(f) is None
                                               and self.cached_thumb_path(f).relative_to(base).as_posix() not in have)]
        self.warm_state = {"running": True, "done": 0, "total": len(todo)}
        try:
            for k, i in enumerate(todo):
                if stop is not None and stop.is_set():
                    break
                try:
                    self.ensure_thumb(i)
                except (IndexError, OSError, cv2.error):
                    pass
                self.warm_state["done"] = k + 1
                if self._luma_dirty >= 200:
                    self.save_luma()
        finally:
            self.save_luma()
            self.warm_state["running"] = False

    def luma_pending(self) -> int:
        return sum(self.luma_of(f) is None for f in self.frames)

    # -- renders ----------------------------------------------------------------------------

    @property
    def renders_dir(self) -> Path:
        return self.root / RENDERS_DIR

    def videos(self) -> List[dict]:
        out = []
        if not self.renders_dir.is_dir():
            return out
        for p in sorted(self.renders_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
            st = p.stat()
            item = {"name": p.name, "size": st.st_size,
                    "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            pj = p.with_suffix(".json")
            item["params"] = _read_json(pj) if pj.is_file() else None
            item["report"] = p.with_suffix(".csv").name if p.with_suffix(".csv").is_file() else None
            item.update(probe_video(p))
            out.append(item)
        return out

    def reports(self) -> List[str]:
        if not self.renders_dir.is_dir():
            return []
        res = []
        for p in sorted(self.renders_dir.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                with open(p, newline="", encoding="utf-8") as fh:
                    head = fh.readline()
            except OSError:
                continue
            if "status" in head and "dx" in head and "file" in head:
                res.append(p.name)
        return res

    def read_report(self, name: str) -> Optional[dict]:
        p = safe_join(self.renders_dir, name)
        if p.suffix.lower() != ".csv" or not p.is_file():
            return None
        by_rel = {}
        with open(p, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                by_rel[row.get("file", "")] = row
        cols = {k: [] for k in REPORT_SERIES}
        status = []
        for f in self.frames:
            row = by_rel.get(f.rel)
            status.append(row.get("status") if row else None)
            for k in REPORT_SERIES:
                cols[k].append(_num(row.get(k)) if row else None)
        return {"name": p.name, "status": status, "series": cols, "matched": sum(s is not None for s in status)}

    # -- summary ----------------------------------------------------------------------------

    def summary(self) -> dict:
        self.load()
        r = self.records
        n_videos = len(list(self.renders_dir.glob("*.mp4"))) if self.renders_dir.is_dir() else 0
        lumas = [self.luma_of(f) for f in self.frames]
        n_dark = sum(1 for v in lumas if v is not None and v < DARK_LUMA)
        latest = len(r) - 1  # newest frame that isn't dark (if brightness is known)
        while latest > 0 and lumas[latest] is not None and lumas[latest] < DARK_LUMA:
            latest -= 1
        return {
            "id": self.id, "name": self.name, "rel": self.rel, "camera_id": self.camera_id,
            "linked": self.linked, "path": str(self.root),   # linked: used where it is, not inside the library folder
            "photo_set": is_photo_set(self.root),   # separate photos, not a timelapse: times and gaps mean little
            "count": len(r),
            "first": r[0]["local"] if r else None, "last": r[-1]["local"] if r else None,
            "first_t": r[0]["t"] if r else None, "last_t": r[-1]["t"] if r else None,
            "interval_s": self.gaps.get("interval_s"),
            "n_gaps": self.gaps.get("n_gaps", 0), "n_flagged_gaps": self.gaps.get("n_flagged", 0),
            "missed": self.gaps.get("missed", 0), "n_dark": n_dark,
            "n_dark_gaps": self.gaps.get("n_dark_gaps", 0), "n_scheduled_gaps": self.gaps.get("n_scheduled", 0),
            "n_skipped": len(self.skipped),
            "n_events": len(self.events),
            "n_manual": sum(1 for x in r if x.get("trigger") == "manual"),
            "n_raw": sum(1 for x in r if x.get("raw")),
            "n_averaged": sum(1 for x in r if (x.get("averaged_frames") or 1) > 1),
            "n_videos": n_videos,
            "has_captures_csv": (self.root / "captures.csv").is_file(),
            "latest_thumb": f"/api/ds/{self.id}/thumb/{latest}" if r else None,
            "latest_index": latest if r else None,
        }

    # -- scale (mm per pixel) ---------------------------------------------------------------

    @property
    def scale_path(self) -> Path:
        return self.root / SCALE_FILE

    def get_scale(self) -> Optional[dict]:
        d = _read_json(self.scale_path) if self.scale_path.is_file() else None
        return d if d and isinstance(d.get("mm_per_px"), (int, float)) else None

    def set_scale(self, data: dict) -> dict:
        """Store a scale calibration: two points (full-resolution pixels) on a scale bar of
        known length. Raises ValueError on bad input."""
        self.load()
        pts = data.get("points")
        try:
            pts = [[float(pts[k][0]), float(pts[k][1])] for k in range(2)]
        except (TypeError, IndexError, KeyError, ValueError):
            raise ValueError("points must be [[x1, y1], [x2, y2]] in full-resolution pixels")
        if len(data.get("points")) != 2 or not all(np.isfinite(v) and v >= 0 for pt in pts for v in pt):
            raise ValueError("points must be two finite, non-negative [x, y] pairs")
        length_mm = _num(data.get("length_mm"))
        if length_mm is None or not 0 < length_mm <= 100000:
            raise ValueError("length_mm must be a number between 0 and 100000")
        out = {"version": 1}
        size = None
        if data.get("frame") is not None:
            try:
                i = int(data["frame"])
                f = self.frame(i)
            except (TypeError, ValueError, IndexError):
                raise ValueError("frame index out of range")
            rec = self.records[i]
            size = (rec.get("w"), rec.get("h"))
            if not size[0]:
                try:
                    with Image.open(f.path) as im:
                        size = im.size
                except OSError:
                    size = None
            out.update(frame=i, file=f.rel, frame_timestamp_utc=f.ts_utc.strftime("%Y-%m-%dT%H:%M:%SZ"))
            if size and size[0]:
                out["image_size"] = [int(size[0]), int(size[1])]
                if any(pt[0] > size[0] or pt[1] > size[1] for pt in pts):
                    raise ValueError("points lie outside the image")
        length_px = float(np.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]))
        if length_px < 5:
            raise ValueError("the two points must be at least 5 pixels apart")
        note = data.get("note") or ""
        if not isinstance(note, str) or len(note) > 500:
            raise ValueError("note must be text (max 500 characters)")
        out.update(mm_per_px=length_mm / length_px, px_per_mm=length_px / length_mm, length_mm=length_mm,
                   length_px=round(length_px, 3), points=[[round(v, 2) for v in pt] for pt in pts],
                   note=note.strip(), created=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        write_json_atomic(self.scale_path, out)
        return out

    def delete_scale(self) -> bool:
        try:
            self.scale_path.unlink()
            return True
        except FileNotFoundError:
            return False

    # -- annotations ------------------------------------------------------------------------

    @property
    def annotations_path(self) -> Path:
        return self.root / ANNOTATIONS_FILE

    def annotations(self) -> List[dict]:
        d = _read_json(self.annotations_path) if self.annotations_path.is_file() else None
        items = (d or {}).get("annotations", [])
        return sorted((a for a in items if isinstance(a, dict)), key=lambda a: a.get("t", 0))

    def _save_annotations(self, items: List[dict]) -> None:
        write_json_atomic(self.annotations_path, {"version": 1, "dataset": self.name, "annotations": items})

    @staticmethod
    def _clean_ann(data: dict, partial: bool = False) -> dict:
        out = {}
        if "text" in data or not partial:
            text = data.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 5000:
                raise ValueError("text is required (max 5000 characters)")
            out["text"] = text.strip()
        if "tags" in data:
            tags = data["tags"]
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",")]
            if not isinstance(tags, list) or len(tags) > 20:
                raise ValueError("tags must be a list")
            out["tags"] = [str(t)[:40] for t in tags if str(t).strip()]
        if "author" in data:
            out["author"] = str(data["author"] or "")[:80]
        return out

    def add_annotation(self, data: dict) -> dict:
        self.load()
        ann = self._clean_ann(data)
        if "frame" in data and data["frame"] is not None:
            try:
                f = self.frames[int(data["frame"])]
            except (ValueError, TypeError, IndexError):
                raise ValueError("frame index out of range")
            t = f.ts_utc.timestamp()
            ann.update(file=f.rel, local=f.ts_local.isoformat(timespec="seconds"))
        elif "t" in data:
            t = _num(data["t"])
            if t is None:
                raise ValueError("t must be a unix timestamp")
            ann["file"] = None
        else:
            raise ValueError("frame or t is required")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ann.update(id=uuid.uuid4().hex[:12], t=t,
                   timestamp_utc=datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   created=now, updated=now)
        ann.setdefault("tags", [])
        with self.ann_lock:
            items = self.annotations()
            items.append(ann)
            self._save_annotations(items)
        return ann

    def update_annotation(self, aid: str, data: dict) -> Optional[dict]:
        patch = self._clean_ann(data, partial=True)
        with self.ann_lock:
            items = self.annotations()
            for a in items:
                if a.get("id") == aid:
                    a.update(patch)
                    a["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    self._save_annotations(items)
                    return a
        return None

    def delete_annotation(self, aid: str) -> bool:
        with self.ann_lock:
            items = self.annotations()
            keep = [a for a in items if a.get("id") != aid]
            if len(keep) == len(items):
                return False
            self._save_annotations(keep)
            return True

    def annotations_csv(self) -> str:
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(["id", "timestamp_utc", "timestamp_local", "file", "text", "tags", "author", "created", "updated"])
        for a in self.annotations():
            wr.writerow([a.get("id"), a.get("timestamp_utc"), a.get("local", ""), a.get("file") or "",
                         a.get("text", ""), ";".join(a.get("tags", [])), a.get("author", ""),
                         a.get("created", ""), a.get("updated", "")])
        return buf.getvalue()


class LibraryWriteError(ValueError):
    """The library's own list could not be saved (a read-only folder, a removed drive)."""


class Library:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise FileNotFoundError(f"library directory not found: {root}")
        self._datasets: Dict[str, Dataset] = {}
        self._lock = threading.Lock()
        self._list_lock = threading.Lock()  # .trellis-library.json (removed / put back)
        self._scanned = 0.0
        self._warm_thread: Optional[threading.Thread] = None
        self._warm_queue: List[Dataset] = []
        self._stop = threading.Event()

    # -- removed from the library: not listed any more, the data stays where it is ---------------
    # Kept in <library>/.trellis-library.json, so it travels with the library folder.

    def _list(self) -> dict:
        try:
            data = json.loads((self.root / LIBRARY_FILE).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def removed(self) -> List[str]:
        """Library-relative folders taken out of the list (their data is untouched)."""
        got = self._list().get("removed", [])
        return sorted({str(r) for r in got if isinstance(r, str) and r}) if isinstance(got, list) else []

    def linked(self) -> List[str]:
        """Folders elsewhere (a network drive, say) that are used where they are: listed like the
        library's own, nothing of them is copied, and their results are written there."""
        got = self._list().get("linked", [])
        return sorted({str(p) for p in got if isinstance(p, str) and os.path.isabs(p)}) if isinstance(got, list) else []

    def unreachable(self) -> List[str]:
        """Linked folders that are not there right now (the drive is not connected)."""
        return [p for p in self.linked() if not Path(p).is_dir()]

    def link(self, folder) -> "Dataset":
        """Use a folder where it is. ValueError with a sentence when it cannot be."""
        p = Path(str(folder)).expanduser()
        if not p.is_absolute() or not p.is_dir():
            raise ValueError("that folder was not found")
        p = p.resolve()
        if p == self.root or self.root in p.parents:
            raise ValueError("that folder is inside the library folder: it is listed already, or can be put back in the list")
        if p in self.root.parents:
            raise ValueError("the library folder is inside that folder: choose the folder with the photos")
        if not any(_images_in(Path(d)) for d, _dirs, _files in _walk_some(p)):
            raise ValueError("no photos (.jpg, .png) were found in that folder")
        with self._list_lock:
            self._write_removed(self.removed(), self.linked() + [str(p)])
        self.scan(force=True)
        ds = self._datasets.get(linked_id(p))
        if ds is None:
            raise ValueError("that folder could not be read")
        return ds

    def _write_removed(self, rels, linked=None) -> None:
        """Save the list; OSError becomes ValueError with a sentence (a read-only library folder, say)."""
        tmp = self.root / f".{LIBRARY_FILE}.{uuid.uuid4().hex[:6]}.part"
        linked = sorted(set(self.linked() if linked is None else linked))
        try:
            tmp.write_text(json.dumps(dict({"note": "Trellis Cam library: folders removed from the list. Their data is "
                                                    "untouched; delete this file to list everything again.",
                                            "removed": sorted(set(rels))}, **({"linked": linked} if linked else {})),
                                      indent=1), encoding="utf-8")
            os.replace(tmp, self.root / LIBRARY_FILE)
        except OSError as e:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise LibraryWriteError(f"the library folder could not be changed ({e.strerror or e}); "
                             "is it read-only, or on a drive that was removed?") from None

    def remove(self, ds: "Dataset") -> str:
        """Take a dataset out of the list. Nothing of it is deleted or moved. ValueError when the
        list cannot be saved."""
        if getattr(ds, "linked", False):   # a folder used where it is: only forgotten, it was never in the library folder
            with self._list_lock:
                self._write_removed(self.removed(), [p for p in self.linked() if linked_id(Path(p).resolve()) != ds.id])
            self.scan(force=True)
            return str(ds.root)
        rel = ds.root.relative_to(self.root).as_posix()
        with self._list_lock:  # read-modify-write: two requests at once must not lose one
            self._write_removed(self.removed() + [rel])
        self.scan(force=True)
        return rel

    def put_back(self, folder) -> List[str]:
        """List again what was removed at ``folder`` (library-relative or absolute) or below it,
        e.g. the uppermost folder of a tray. Returns what came back. ValueError when the folder is
        not inside the library."""
        p = Path(str(folder))
        p = (p if p.is_absolute() else self.root / p).resolve()
        if p != self.root and self.root not in p.parents:
            raise ValueError(f"that folder is not inside the library folder ({self.root})")
        rel = "." if p == self.root else p.relative_to(self.root).as_posix()
        with self._list_lock:
            before = self.removed()
            back = [r for r in before if rel == "." or r == rel or r.startswith(rel + "/")]
            if back:
                self._write_removed([r for r in before if r not in back])
        if back:
            self.scan(force=True)
        return back

    def scan(self, force: bool = False) -> List[Dataset]:
        with self._lock:
            if force or not self._scanned or time.time() - self._scanned > 30:
                found = {}
                gone = set(self.removed())
                for p in find_datasets(self.root):
                    rel = p.relative_to(self.root).as_posix()
                    if rel in gone:
                        continue
                    ds_id = hashlib.sha1(("" if rel == "." else rel).encode("utf-8")).hexdigest()[:10]
                    found[ds_id] = self._datasets.get(ds_id) or Dataset(p, self.root)
                for p in self.linked():      # folders elsewhere, used where they are (not there: the drive is not connected)
                    try:
                        path = Path(p).resolve()
                        if not path.is_dir():
                            continue
                    except OSError:
                        continue
                    ds_id = linked_id(path)
                    found[ds_id] = self._datasets.get(ds_id) or Dataset(path, self.root, linked=True)
                self._datasets = found
                self._scanned = time.time()
            return list(self._datasets.values())

    def get(self, ds_id: str) -> Optional[Dataset]:
        if ds_id not in self._datasets:
            self.scan(force=True)
        return self._datasets.get(ds_id)

    # -- background thumbnail/luma warming ---------------------------------------------------

    def request_warm(self, ds: Dataset) -> None:
        with self._lock:
            if ds.warm_state.get("running") or ds in self._warm_queue:
                return
            self._warm_queue.append(ds)
            if self._warm_thread is None or not self._warm_thread.is_alive():
                self._warm_thread = threading.Thread(target=self._warm_loop, name="dashboard-warm", daemon=True)
                self._warm_thread.start()

    def _warm_loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                if not self._warm_queue:
                    self._warm_thread = None
                    return
                ds = self._warm_queue.pop(0)
            try:
                ds.warm(self._stop)
            except Exception:  # never kill the worker on one bad dataset
                ds.warm_state["running"] = False

    def stop(self) -> None:
        self._stop.set()
