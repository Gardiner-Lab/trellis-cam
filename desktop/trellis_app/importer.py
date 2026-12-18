"""Copy a camera's photos from a USB stick (or any folder) into the library.

A source is a camera data folder as the dashboard knows it (``trellis_dashboard.library``): the
photos, their JSON sidecars and RAW files, ``captures.csv`` / ``events.csv`` / ``skipped.csv``,
per-pot crops and timelapse videos made on the camera. It is copied to ``<library>/<name>/``.

Copying is safe to repeat: a file already in the library with the same size is left alone, so a
second import of the same stick copies only what is new. Nothing is ever deleted or changed on the
stick, and nothing already in the library is overwritten by a different file (that one is reported
and skipped). Each file is written under a temporary name and renamed when complete, so a stick
pulled out halfway leaves no half-written photo.

Photos from another camera (an action camera's ``DCIM`` folder, say) have names like
``TIMELAPSE_0001.JPG`` that say nothing about when they were taken. Such a folder is imported too:
each copy is named ``<camera model>_<date>T<time>.jpg`` from the capture time stored in the photo,
which is what the dashboard reads. The originals keep their names. ``.trellis-import.json`` in the
library folder remembers which original became which copy, so a second import still copies only
what is new.
"""
from __future__ import annotations

import json
import os
import shutil
import string
import sys
import threading
import time
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from trellis_dashboard.library import CACHE_DIR, find_datasets
from trellis_render.frames import IMAGE_EXTS, TS_RE

SCAN_DEPTH = 3  # how deep below a stick's top folder a camera data folder is looked for
SKIP_NAMES = {CACHE_DIR, "__pycache__", "System Volume Information", "$RECYCLE.BIN", "lost+found"}
TMP_SUFFIX = ".trellis-part"
MAP_NAME = ".trellis-import.json"  # in a library folder of renamed photos: original -> copy


KEEP_HIDDEN = {".thumbs"}  # the camera's own thumbnails: the dashboard shows them without making its own


def _skip(name: str) -> bool:
    return (name.startswith(".") and name not in KEEP_HIDDEN) or name in SKIP_NAMES or name.endswith(TMP_SUFFIX)


def volumes() -> List[Path]:
    """Mounted removable drives: where a camera's USB stick shows up on this computer."""
    found: List[Path] = []
    if sys.platform == "darwin":
        roots = [Path("/Volumes")]
    elif os.name == "nt":
        roots = []
        try:
            import ctypes
            kernel = ctypes.windll.kernel32
            mask = kernel.GetLogicalDrives()
            for i, letter in enumerate(string.ascii_uppercase):
                if mask >> i & 1 and kernel.GetDriveTypeW(f"{letter}:\\") == 2:  # DRIVE_REMOVABLE
                    found.append(Path(f"{letter}:\\"))
        except Exception:  # noqa: BLE001 - no drive list: the person can still choose a folder
            pass
    else:
        user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        roots = [Path("/media") / user, Path("/run/media") / user, Path("/media"), Path("/mnt")]
    for root in roots:
        try:
            for p in sorted(root.iterdir()):
                if p.is_dir() and not p.name.startswith(".") and os.path.ismount(p) and p not in found:
                    if sys.platform == "darwin" and p.resolve() == Path("/"):
                        continue  # the startup disk is listed in /Volumes too
                    found.append(p)
        except OSError:
            continue
    return found


def _files(folder: Path) -> Iterator[Tuple[Path, int]]:
    """Every file to copy below ``folder``, with its size."""
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not _skip(d))
        for n in sorted(names):
            if _skip(n):
                continue
            p = Path(root) / n
            try:
                yield p, p.stat().st_size
            except OSError:
                continue


def _is_photo(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in IMAGE_EXTS and bool(TS_RE.search(name))


def _camera_name(folder: Path) -> str:
    """The camera id in the photo names of a data folder (``<camera>_<time>Z.jpg``), else ''."""
    for p, _n in _files(folder):
        if _is_photo(p.name) and not KEEP_HIDDEN.intersection(p.parts):
            return p.name[:TS_RE.search(p.name).start()].rstrip("_-")
    return ""


def _is_image(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in IMAGE_EXTS


def is_foreign(folder: Path) -> bool:
    """True when the folder holds photos but none with a camera time in its name: another camera's."""
    images = False
    for _root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not _skip(d)]
        for n in names:
            if _skip(n) or not _is_image(n):
                continue
            if TS_RE.search(n):
                return False
            images = True
    return images


def photo_folders(root: Path, max_depth: int = 2) -> List[Path]:
    """Folders at or below ``root`` that hold photos directly (not looked into any further)."""
    out: List[Path] = []
    todo = [(Path(root), 0)]
    while todo:
        folder, depth = todo.pop(0)
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        if any(_is_image(e.name) and not _skip(e.name) and e.is_file() for e in entries):
            out.append(folder)
        elif depth < max_depth:
            todo += [(Path(e.path), depth + 1) for e in entries if e.is_dir() and not _skip(e.name)]
    return out


def capture_time(path: Path) -> Tuple[datetime, str, str]:
    """(when the photo was taken, the camera model, where the time came from: photo | file date)."""
    model = ""
    try:
        from PIL import Image
        with Image.open(path) as im:
            exif = im.getexif()
            model = str(exif.get(272) or "").strip()
            for stamp in (exif.get_ifd(0x8769).get(36867), exif.get(306)):
                try:
                    return datetime.strptime(str(stamp).strip()[:19], "%Y:%m:%d %H:%M:%S"), model, "photo"
                except ValueError:
                    continue
    except Exception:  # noqa: BLE001 - no Pillow, not an image it reads, no EXIF: use the file's date
        pass
    return datetime.fromtimestamp(path.stat().st_mtime), model, "file date"


def _label(text: str) -> str:
    keep = "".join(c if c.isalnum() else "-" for c in text).strip("-")
    return "-".join(part for part in keep.split("-") if part)


def read_map(dest: Path) -> Dict[str, dict]:
    try:
        data = json.loads((dest / MAP_NAME).read_text(encoding="utf-8"))
        return data["files"] if isinstance(data.get("files"), dict) else {}
    except (OSError, ValueError, KeyError, AttributeError):
        return {}


def write_map(dest: Path, files: Dict[str, dict], source: Path) -> None:
    tmp = dest / (MAP_NAME + TMP_SUFFIX)
    tmp.write_text(json.dumps({"note": "Trellis Cam import: which original photo became which copy here",
                               "source": str(source), "files": files}, indent=1), encoding="utf-8")
    os.replace(tmp, dest / MAP_NAME)


def _have(dest: Path, done: Dict[str, dict], key: str, size: int) -> bool:
    """Is the original ``key`` (a path inside the source) already in ``dest`` under its new name?"""
    entry = done.get(key)
    try:
        return bool(entry) and (dest / entry["name"]).stat().st_size == size
    except (OSError, KeyError, TypeError):
        return False


def dest_name(folder: Path, volume: Optional[Path] = None) -> str:
    """The library folder a data folder goes to: its own name, or the camera id when the photos
    are at the top of the stick (whose own name says nothing)."""
    name = folder.name
    if volume is not None and folder.resolve() == volume.resolve() or not name:
        name = _camera_name(folder) or (volume.name if volume else "") or "camera"
    keep = "".join(c if c.isalnum() or c in " ._-" else "_" for c in name).strip(" .")
    return keep or "camera"


def describe(folder: Path, library: Path, volume: Optional[Path] = None, rename: Optional[bool] = None) -> dict:
    """What importing ``folder`` would do. ``rename``: another camera's photos, named by capture time."""
    dest = library / dest_name(folder, volume)
    rename = is_foreign(folder) if rename is None else rename
    done = read_map(dest) if rename else {}
    files = new = size = new_size = photos = 0
    for p, n in _files(folder):
        files += 1
        rel = p.relative_to(folder)
        if rename:
            photos += _is_image(p.name)
        else:
            photos += _is_photo(p.name) and not KEEP_HIDDEN.intersection(rel.parts)
        size += n
        if rename and _is_image(p.name):
            same = _have(dest, done, rel.as_posix(), n)
        else:
            target = dest / rel
            try:
                same = target.stat().st_size == n
            except OSError:
                same = False
        if not same:
            new += 1
            new_size += n
    return {"path": str(folder), "name": dest_name(folder, volume), "volume": str(volume) if volume else None,
            "volume_name": volume.name if volume else None, "dest": str(dest), "exists": dest.is_dir(),
            "files": files, "bytes": size, "new_files": new, "new_bytes": new_size,
            "photos": photos, "rename": rename}


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def sources(library: Path, extra: Optional[List[Path]] = None) -> List[dict]:
    """Camera data folders on the removable drives (and in ``extra`` folders), never the library's own."""
    out: List[dict] = []
    seen = set()
    for volume, removable in [(v, True) for v in volumes()] + [(Path(p), False) for p in extra or []]:
        try:
            found = find_datasets(volume, max_depth=SCAN_DEPTH)
        except OSError:
            continue
        # another camera's photos: on a card below DCIM; in a chosen folder when nothing else is there
        plain: List[Path] = []
        if removable and (volume / "DCIM").is_dir():
            plain = photo_folders(volume / "DCIM", SCAN_DEPTH)
        elif not removable and not found:
            plain = photo_folders(volume, SCAN_DEPTH)
        plain = [f for f in plain if not any(_inside(f, d) for d in found)]
        for folder, rename in [(f, False) for f in found] + [(f, None) for f in plain]:
            key = str(folder.resolve())
            if key in seen or _inside(folder, library) or _inside(library, folder):
                continue
            seen.add(key)
            info = describe(folder, library, volume if removable else None, rename)
            if rename is False or info["rename"]:
                out.append(info)
    return out


@dataclass
class ImportJob:
    source: Path
    dest: Path
    total_files: int = 0
    total_bytes: int = 0
    done_files: int = 0
    done_bytes: int = 0
    copied: int = 0
    skipped: int = 0
    status: str = "running"  # running | done | cancelled | failed
    error: Optional[str] = None
    problems: List[str] = field(default_factory=list)
    current: str = ""
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None
    cancel: threading.Event = field(default_factory=threading.Event)
    rename: bool = False             # another camera's photos: copies are named by capture time
    renamed: int = 0
    undated: int = 0                 # renamed by the file's date: the photo carried no capture time

    def to_dict(self) -> Dict:
        return {"source": str(self.source), "dest": str(self.dest), "name": self.dest.name,
                "total_files": self.total_files, "total_bytes": self.total_bytes,
                "done_files": self.done_files, "done_bytes": self.done_bytes, "copied": self.copied,
                "skipped": self.skipped, "status": self.status, "error": self.error,
                "rename": self.rename, "renamed": self.renamed, "undated": self.undated,
                "problems": self.problems[:20], "n_problems": len(self.problems), "current": self.current,
                "elapsed_s": round((self.finished or time.time()) - self.started, 1)}


def _copy_renamed(job: ImportJob, p: Path, rel: Path, n: int, done: Dict[str, dict]) -> None:
    """Copy one photo of another camera under a name made from its capture time."""
    key = rel.as_posix()
    if _have(job.dest, done, key, n):
        job.skipped += 1
        return
    folder = job.dest / rel.parent
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (p.name + TMP_SUFFIX)
    shutil.copy2(p, part)
    if part.stat().st_size != n:
        part.unlink(missing_ok=True)
        raise OSError("the copy is not the size of the original")
    when, model, how = capture_time(part)
    stem = f"{_label(model) or _label(job.source.name) or 'camera'}_{when:%Y%m%dT%H%M%S}"
    ext = p.suffix.lower()
    target, i = folder / (stem + ext), 1
    while target.exists():  # two photos in the same second
        i += 1
        target = folder / f"{stem}_{i}{ext}"
    os.replace(part, target)
    done[key] = {"name": (rel.parent / target.name).as_posix(), "bytes": n, "time_from": how}
    job.copied += 1
    job.renamed += 1
    job.undated += how != "photo"
    if job.copied % 200 == 0:  # so that a stopped import still knows what it has
        write_map(job.dest, done, job.source)


def copy_folder(job: ImportJob) -> ImportJob:
    """Do the copy described by ``job`` (in the calling thread)."""
    try:
        todo = list(_files(job.source))
        job.total_files = len(todo)
        job.total_bytes = sum(n for _, n in todo)
        free = shutil.disk_usage(job.dest.parent if not job.dest.exists() else job.dest).free
        done = read_map(job.dest) if job.rename else {}
        need = 0
        for p, n in todo:
            rel = p.relative_to(job.source)
            if job.rename and _is_image(p.name):
                need += 0 if _have(job.dest, done, rel.as_posix(), n) else n
                continue
            target = job.dest / rel
            if not (target.is_file() and target.stat().st_size == n):
                need += n
        if need > free:
            raise OSError(f"not enough space in the library: {need / 1e9:.1f} GB to copy, {free / 1e9:.1f} GB free")
        for p, n in todo:
            if job.cancel.is_set():
                job.status = "cancelled"
                break
            rel = p.relative_to(job.source)
            job.current = rel.as_posix()
            target = job.dest / rel
            try:
                if job.rename and _is_image(p.name):
                    _copy_renamed(job, p, rel, n, done)
                elif target.is_file() and target.stat().st_size == n:
                    job.skipped += 1
                elif target.exists():
                    job.problems.append(f"{rel.as_posix()}: a different file of this name is already in the library; kept that one")
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    part = target.with_name(target.name + TMP_SUFFIX)
                    shutil.copy2(p, part)
                    if part.stat().st_size != n:
                        part.unlink(missing_ok=True)
                        raise OSError("the copy is not the size of the original")
                    os.replace(part, target)
                    job.copied += 1
            except OSError as e:
                job.problems.append(f"{rel.as_posix()}: {e.strerror or e}")
                if not job.source.exists():  # the stick was pulled out: no point going on
                    raise OSError("the source is gone (was the stick removed?)")
            job.done_files += 1
            job.done_bytes += n
        else:
            job.status = "done"
    except OSError as e:
        job.status, job.error = "failed", str(e.strerror or e) if e.filename is None else str(e)
    if job.rename and job.copied:
        try:
            write_map(job.dest, done, job.source)
        except OSError as e:
            job.problems.append(f"the list of renamed photos could not be saved: {e.strerror or e}")
    job.current = ""
    job.finished = time.time()
    return job


class Importer:
    """One import at a time, in a background thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.job: Optional[ImportJob] = None

    def busy(self) -> bool:
        return self.job is not None and self.job.status == "running"

    def start(self, source: Path, library: Path, volume: Optional[Path] = None, wait: bool = False) -> ImportJob:
        source = Path(source)
        if not source.is_dir():
            raise ValueError("that folder is not there any more")
        if _inside(source, library) or _inside(library, source):
            raise ValueError("that folder is the library itself")
        with self.lock:
            if self.busy():
                raise RuntimeError("an import is already running")
            job = ImportJob(source, Path(library) / dest_name(source, volume), rename=is_foreign(source))
            self.job = job
        if wait:
            return copy_folder(job)
        threading.Thread(target=copy_folder, args=(job,), name="import", daemon=True).start()
        return job

    def cancel(self) -> bool:
        if not self.busy():
            return False
        self.job.cancel.set()
        return True
