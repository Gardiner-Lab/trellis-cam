"""Copy a camera's photos from a USB stick (or any folder) into the library.

A source is a camera data folder as the dashboard knows it (``trellis_dashboard.library``): the
photos, their JSON sidecars and RAW files, ``captures.csv`` / ``events.csv`` / ``skipped.csv``,
per-pot crops and timelapse videos made on the camera. It is copied to ``<library>/<name>/``.

Copying is safe to repeat: a file already in the library with the same size is left alone, so a
second import of the same stick copies only what is new. Nothing is ever deleted or changed on the
stick, and nothing already in the library is overwritten by a different file (that one is reported
and skipped). Each file is written under a temporary name and renamed when complete, so a stick
pulled out halfway leaves no half-written photo.
"""
from __future__ import annotations

import os
import shutil
import string
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from trellis_dashboard.library import CACHE_DIR, find_datasets
from trellis_render.frames import IMAGE_EXTS, TS_RE

SCAN_DEPTH = 3  # how deep below a stick's top folder a camera data folder is looked for
SKIP_NAMES = {CACHE_DIR, "__pycache__", "System Volume Information", "$RECYCLE.BIN", "lost+found"}
TMP_SUFFIX = ".trellis-part"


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


def dest_name(folder: Path, volume: Optional[Path] = None) -> str:
    """The library folder a data folder goes to: its own name, or the camera id when the photos
    are at the top of the stick (whose own name says nothing)."""
    name = folder.name
    if volume is not None and folder.resolve() == volume.resolve() or not name:
        name = _camera_name(folder) or (volume.name if volume else "") or "camera"
    keep = "".join(c if c.isalnum() or c in " ._-" else "_" for c in name).strip(" .")
    return keep or "camera"


def describe(folder: Path, library: Path, volume: Optional[Path] = None) -> dict:
    """What importing ``folder`` would do."""
    dest = library / dest_name(folder, volume)
    files = new = size = new_size = photos = 0
    for p, n in _files(folder):
        files += 1
        photos += _is_photo(p.name) and not KEEP_HIDDEN.intersection(p.relative_to(folder).parts)
        size += n
        target = dest / p.relative_to(folder)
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
            "photos": photos}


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
        for folder in found:
            key = str(folder.resolve())
            if key in seen or _inside(folder, library) or _inside(library, folder):
                continue
            seen.add(key)
            out.append(describe(folder, library, volume if removable else None))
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

    def to_dict(self) -> Dict:
        return {"source": str(self.source), "dest": str(self.dest), "name": self.dest.name,
                "total_files": self.total_files, "total_bytes": self.total_bytes,
                "done_files": self.done_files, "done_bytes": self.done_bytes, "copied": self.copied,
                "skipped": self.skipped, "status": self.status, "error": self.error,
                "problems": self.problems[:20], "n_problems": len(self.problems), "current": self.current,
                "elapsed_s": round((self.finished or time.time()) - self.started, 1)}


def copy_folder(job: ImportJob) -> ImportJob:
    """Do the copy described by ``job`` (in the calling thread)."""
    try:
        todo = list(_files(job.source))
        job.total_files = len(todo)
        job.total_bytes = sum(n for _, n in todo)
        free = shutil.disk_usage(job.dest.parent if not job.dest.exists() else job.dest).free
        need = 0
        for p, n in todo:
            target = job.dest / p.relative_to(job.source)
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
                if target.is_file() and target.stat().st_size == n:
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
            job = ImportJob(source, Path(library) / dest_name(source, volume))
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
