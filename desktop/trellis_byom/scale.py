"""How many millimetres one pixel of a picture is: the scale that turns a model's areas in pixels
into mm².

A scale comes from a *provider*: a function ``fn(entry_dir, picture) -> dict | None`` that gives,
for one picture of a library entry,

    {"mm_per_px": 0.1203, "source": "entry scale (Review tab)", "validity": "valid"}

or None when it knows no scale for that picture. Providers are asked in turn, add-on providers
first (in the order they were registered), then the app's own:

    entry-scale    the scale set on the Review tab (<entry>/scale.json): two points on a scale bar
                   of known length, in the full-size pixels of one of the entry's photos. Used for
                   the entry's own photos only (at the top of the entry or in a day folder
                   YYYY-MM-DD), corrected when a photo has another size than the one the scale was
                   set on. Pictures elsewhere (crops and the like) get no scale from it: the app
                   cannot know how they were cut or resized.
    calibration    the scale of a calibration made with the calibration tool
                   (<entry>/_calibration/<session>/calibration_profile.json), when the entry has no
                   Review-tab scale, for photos taken while the calibration is valid (the camera
                   was not moved or refocused since). Measured in the calibration's undistorted
                   picture: on the photos as taken, which are not undistorted, it is approximate.

Areas are measured in the pixels of the picture as it is on disk (the model readers map their
output back to the picture's own size), so area_mm2 = area_px * mm_per_px ** 2. Lens distortion is
not corrected.

The first provider that gives an answer is used. A provider that fails (raises) is skipped and its
error noted once in the log.
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

Provider = Callable[[Path, Path], Optional[dict]]
SCALE_FILE = "scale.json"            # trellis_dashboard.library.SCALE_FILE
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
SAMPLE = 8                           # pictures whose scale is kept in run.json to see if it changed later

_lock = threading.Lock()
_addons: List[Tuple[str, Provider]] = []
_failed: set = set()
_cache: Dict[tuple, object] = {}


# -- the hook ---------------------------------------------------------------------------------

def register_provider(name: str, fn: Provider) -> None:
    """Add a scale provider (an add-on's). Asked before the app's own, in the order of registration;
    registering a name again replaces that provider in its place."""
    if not callable(fn):
        raise TypeError("fn must be callable: fn(entry_dir: Path, picture: Path) -> dict | None")
    name = str(name)
    with _lock:
        for k, (n, _f) in enumerate(_addons):
            if n == name:
                _addons[k] = (name, fn)
                break
        else:
            _addons.append((name, fn))
        _failed.discard(name)


def unregister_provider(name: str) -> bool:
    with _lock:
        before = len(_addons)
        _addons[:] = [(n, f) for n, f in _addons if n != name]
        return len(_addons) != before


def providers() -> List[str]:
    """The providers' names, in the order they are asked."""
    with _lock:
        return [n for n, _f in _addons] + [n for n, _f in BUILTIN]


def scale_for(entry_dir: Path, picture: Path) -> Optional[dict]:
    """The scale of one picture: {"mm_per_px", "source", "validity", "provider"} or None."""
    entry_dir, picture = Path(entry_dir), Path(picture)
    with _lock:
        chain = list(_addons) + list(BUILTIN)
    for name, fn in chain:
        try:
            got = fn(entry_dir, picture)
        except Exception as e:  # noqa: BLE001 - an add-on's bug must not stop a run
            if name not in _failed:
                _failed.add(name)
                log.warning("scale provider %s failed on %s: %s", name, picture, e)
            continue
        if not got:
            continue
        try:
            v = float(got.get("mm_per_px"))
        except (TypeError, ValueError, AttributeError):
            continue
        if not math.isfinite(v) or v <= 0:
            continue
        return {"mm_per_px": v, "source": str(got.get("source") or name)[:200],
                "validity": str(got.get("validity") or "valid")[:300], "provider": name}
    return None


# -- the app's own providers ------------------------------------------------------------------

def is_entry_photo(entry_dir: Path, picture: Path) -> bool:
    """A timelapse photo of the entry: at its top or in a day folder (YYYY-MM-DD)."""
    try:
        rel = Path(picture).resolve().relative_to(Path(entry_dir).resolve())
    except (ValueError, OSError):
        return False
    if rel.suffix.lower() not in IMAGE_EXTS or rel.name.startswith("."):
        return False
    return len(rel.parts) == 1 or (len(rel.parts) == 2 and bool(DAY_RE.match(rel.parts[0])))


def picture_size(picture: Path) -> Optional[Tuple[int, int]]:
    """(width, height) as the picture is shown (EXIF rotation applied, as OpenCV reads it)."""
    try:
        st = Path(picture).stat()
    except OSError:
        return None
    key = ("size", str(picture), st.st_mtime_ns, st.st_size)
    with _lock:
        if key in _cache:
            return _cache[key]
    size = None
    try:
        from PIL import Image
        with Image.open(picture) as im:
            w, h = im.size
            try:
                if im.getexif().get(0x0112) in (5, 6, 7, 8):     # rotated a quarter turn
                    w, h = h, w
            except Exception:  # noqa: BLE001
                pass
            size = (int(w), int(h))
    except Exception:  # noqa: BLE001 - no PIL, or not a picture PIL reads
        try:
            import cv2
            full = cv2.imread(str(picture), cv2.IMREAD_GRAYSCALE)
            size = (int(full.shape[1]), int(full.shape[0])) if full is not None else None
        except Exception:  # noqa: BLE001
            size = None
    with _lock:
        if len(_cache) > 4096:
            _cache.clear()
        _cache[key] = size
    return size


def _read_json_cached(path: Path) -> Optional[dict]:
    try:
        st = path.stat()
    except OSError:
        return None
    key = ("json", str(path), st.st_mtime_ns, st.st_size)
    with _lock:
        if key in _cache:
            return _cache[key]
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = None
    d = d if isinstance(d, dict) else None
    with _lock:
        _cache[key] = d
    return d


def entry_scale(entry_dir: Path) -> Optional[dict]:
    """The entry's scale.json (set on the Review tab), or None."""
    d = _read_json_cached(Path(entry_dir) / SCALE_FILE)
    if not d:
        return None
    v = d.get("mm_per_px")
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v <= 0:
        return None
    return d


def resize_factor(ref: Optional[Tuple[int, int]], size: Optional[Tuple[int, int]]) -> Tuple[float, str]:
    """How much bigger one pixel of a picture of ``size`` is than one of ``ref`` (the same view,
    resized), and a note when the two do not have the same shape."""
    if not ref or not size or not all(ref) or not all(size):
        return 1.0, ""
    (w0, h0), (w, h) = ref, size
    if (w, h) == (w0, h0):
        return 1.0, ""
    if (h, w) == (w0, h0):
        return 1.0, ""                                   # the same photo, turned a quarter
    f = math.sqrt((w0 * h0) / (w * h))
    a0 = w0 / h0
    a = w / h if (w0 >= h0) == (w >= h) else h / w      # turned a quarter: compare the same sides
    note = "" if abs(a - a0) <= 0.01 * a0 else (
        f"approximate: this photo ({w}×{h}) has another shape than the photo the scale was set on ({w0}×{h0})")
    return f, note


def _entry_scale_provider(entry_dir: Path, picture: Path) -> Optional[dict]:
    if not is_entry_photo(entry_dir, picture):
        return None
    d = entry_scale(entry_dir)
    if d is None:
        return None
    ref = d.get("image_size")
    ref = (int(ref[0]), int(ref[1])) if isinstance(ref, list) and len(ref) == 2 and all(
        isinstance(x, (int, float)) and x > 0 for x in ref) else None
    size = picture_size(picture)
    f, note = resize_factor(ref, size)
    validity = note or "valid"
    if ref is None:
        validity = "approximate: the size of the photo the scale was set on is not known; taken as the same as this photo"
    return {"mm_per_px": float(d["mm_per_px"]) * f, "source": "entry scale (Review tab)", "validity": validity}


def _calibration_state(entry_dir: Path):
    """(profile, validity) of the entry's newest calibration with a scale that is not invalid, or None."""
    root = Path(entry_dir)
    cdir = root / "_calibration"
    if not cdir.is_dir():
        return None
    stamps = []
    for p in (cdir, root / "events.csv", root / "_meta" / "events.csv"):
        try:
            stamps.append(p.stat().st_mtime_ns)
        except OSError:
            stamps.append(0)
    try:
        stamps += [s.stat().st_mtime_ns for s in cdir.iterdir()]
    except OSError:
        pass
    key = ("calib", str(root), tuple(stamps))
    with _lock:
        if key in _cache:
            return _cache[key]
    state = None
    try:
        from trellis_calib.dashboard import _events_for
        from trellis_calib.profile import _load_file, check_validity, find_profiles
        events = _events_for(root)
        for pj in find_profiles(cdir):
            prof = _load_file(pj)
            if not prof.has("scale"):
                continue
            v = check_validity(prof, events)
            if v["status"] == "invalid" and not v.get("valid_until_utc"):
                continue
            state = (prof, v)
            break
    except Exception:  # noqa: BLE001 - no calibration tool in this copy, or an unreadable profile
        state = None
    with _lock:
        _cache[key] = state
    return state


def _calibration_provider(entry_dir: Path, picture: Path) -> Optional[dict]:
    if not is_entry_photo(entry_dir, picture) or entry_scale(entry_dir) is not None:
        return None
    state = _calibration_state(entry_dir)
    if state is None:
        return None
    prof, validity = state
    try:
        from trellis_calib.profile import frame_covered
        from trellis_render.frames import _resolve_time
        t = _resolve_time(Path(picture))[0].timestamp()
        if not frame_covered(validity, t):
            return None
        size = picture_size(picture)
        v = prof.mm_per_px(size=size) if size else prof.mm_per_px()
    except Exception:  # noqa: BLE001 - another shape than the calibration (it says so), no time
        return None
    if not v:
        return None
    sid = (prof.data.get("session") or {}).get("id") or (prof.path.parent.name if prof.path else "")
    note = "approximate: measured in the calibration's undistorted picture; lens distortion is not corrected"
    if validity.get("status") == "warn":
        note += "; the calibration has warnings"
    return {"mm_per_px": float(v), "source": f"calibration {sid}".strip(), "validity": note}


BUILTIN: List[Tuple[str, Provider]] = [("entry-scale", _entry_scale_provider), ("calibration", _calibration_provider)]


# -- results made with an older scale ---------------------------------------------------------

def sample_of(pictures: List[dict]) -> List[list]:
    """[[rel, mm_per_px or None], ...] for up to SAMPLE analysed pictures spread through a run: kept
    in run.json, to tell later whether the scale has changed since."""
    done = [p for p in pictures if "result" in p]
    if not done:
        return []
    n = min(SAMPLE, len(done))
    idx = sorted({round(k * (len(done) - 1) / max(1, n - 1)) for k in range(n)})
    return [[done[i]["rel"], done[i].get("mm_per_px")] for i in idx]


def check_sample(entry_dir: Path, sample) -> dict:
    """Is the scale of a run's pictures still the one it was made with?
    {"state": "current" | "older" | "new", "message": str}: "older" (the scale changed or was
    removed since the run), "new" (a scale has been set since a run that had none)."""
    if not isinstance(sample, list) or not sample:
        return {"state": "current", "message": ""}
    root = Path(entry_dir)
    had = now_has = changed = False
    for item in sample:
        try:
            rel, was = item[0], item[1]
        except (TypeError, IndexError, KeyError):
            continue
        p = root / str(rel)
        if not p.is_file():
            continue
        cur = scale_for(root, p)
        cur = cur["mm_per_px"] if cur else None
        had = had or was is not None
        now_has = now_has or cur is not None
        if (was is None) != (cur is None) or (was is not None and abs(float(was) - cur) > 1e-9 * max(abs(cur), 1e-12)):
            changed = True
    if not changed:
        return {"state": "current", "message": ""}
    if not had and now_has:
        return {"state": "new", "message": "A scale has been set since this run: run again to get areas in mm²."}
    return {"state": "older", "message": "Made with an older scale; run again to update."}


def no_scale_reason(source: str) -> str:
    if source == "folder":
        return ("No scale for these pictures: the entry's scale (set on the Review tab) is for its own photos; "
                "pictures in a folder, such as crops, may have been cut or resized.")
    return "No scale for these pictures: set one on the Review tab."
