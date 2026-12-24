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
which is what the dashboard reads. The originals keep their names. Only the photos in that folder
itself are taken, not its subfolders (``_analysis`` and the like hold results, not photos). Every
such card has a folder called ``100MEDIA`` or the like, so the library folder is named after the
camera and the first photo's date too (``100MEDIA_AC003_20261208``), and photos of another card are
never put in with them. ``.trellis-import.json`` in the library folder remembers where the photos
came from and which original became which copy, so a second import still copies only what is new.

Photos that are not a timelapse at all (flower photos in group/plant folders, pictures for a
model of your own) are imported **as separate photos**: a chosen folder is also offered that way,
whole, with its sub-folders and file names kept as they are. ``.trellis-photos.json`` in the
library folder marks it as such, so the library lists it as one entry.

Only local drives are looked at for USB sticks: network shares (SMB, NFS...) are left out, and the
search stops after ``SCAN_SECONDS`` and says what it did not look at.
"""
from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
import string
import subprocess
import sys
import threading
import time
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from trellis_dashboard.library import CACHE_DIR, PHOTOS_MARK, SKIP_DIRS, find_datasets
from trellis_render.frames import IMAGE_EXTS, TS_RE

SCAN_DEPTH = 3  # how deep below a stick's top folder a camera data folder is looked for
SKIP_NAMES = {CACHE_DIR, "__pycache__", "System Volume Information", "$RECYCLE.BIN", "lost+found"}
TMP_SUFFIX = ".trellis-part"
MAP_NAME = ".trellis-import.json"  # in a library folder of renamed photos: original -> copy
SCAN_SECONDS = 20.0  # looking for photos on the sticks stops after this long
MAP_EVERY = (25, 2.0)  # the list of renamed photos is saved after this many copies or seconds
# file systems of network shares: never offered as a USB stick (macOS mount / Linux /proc/mounts names)
NETWORK_FS = {"smbfs", "afpfs", "nfs", "nfs4", "webdav", "cifs", "smb3", "smb2", "ncpfs", "9p", "afs", "ceph",
              "glusterfs", "davfs", "fuse.sshfs", "sshfs", "fuse.davfs2", "fuse.rclone", "fuse.gvfsd-fuse",
              "fuse.s3fs", "lustre", "gpfs", "autofs"}


KEEP_HIDDEN = {".thumbs"}  # the camera's own thumbnails: the dashboard shows them without making its own


def _skip(name: str) -> bool:
    return (name.startswith(".") and name not in KEEP_HIDDEN) or name in SKIP_NAMES or name.endswith(TMP_SUFFIX)


def _skip_dir(name: str) -> bool:
    """A folder never looked into for another camera's photos: hidden ones, results (_analysis...)."""
    return _skip(name) or name in SKIP_DIRS


def mounts() -> Optional[Dict[str, Tuple[str, bool]]]:
    """{mount point: (file system type, local)} for this computer, or None when it cannot be read.
    Read from the system's table, so a share that does not answer does not hold this up."""
    try:
        if sys.platform == "darwin":
            out = parse_mount(subprocess.run(["/sbin/mount"], capture_output=True, text=True, timeout=5).stdout)
        elif os.name != "nt":
            with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
                out = parse_proc_mounts(f.read())
        else:
            return None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return out or None


def parse_mount(text: str) -> Dict[str, Tuple[str, bool]]:
    """macOS ``mount``: "/dev/disk4s1 on /Volumes/MY STICK (msdos, local, nodev, ...)"."""
    out: Dict[str, Tuple[str, bool]] = {}
    for line in text.splitlines():
        m = re.match(r"^.* on (/.*) \(([^()]*)\)$", line)
        if m:
            opts = [o.strip() for o in m.group(2).split(",")]
            out[m.group(1)] = (opts[0].lower(), "local" in opts[1:])
    return out


def parse_proc_mounts(text: str) -> Dict[str, Tuple[str, bool]]:
    """Linux /proc/mounts: "device mount-point type options 0 0", spaces in names written as \\040."""
    out: Dict[str, Tuple[str, bool]] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            point = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[1])
            kind = parts[2].lower()
            out[point] = (kind, kind not in NETWORK_FS)
    return out


def _network(path: Path, table: Optional[Dict[str, Tuple[str, bool]]]) -> bool:
    if table is None:
        return False  # not known: the time limit on the search still keeps it short
    kind, local = table.get(str(path), ("", True))
    return kind in NETWORK_FS or not local


def _windows_drives() -> List[Path]:
    """Removable and fixed drives other than the system drive; never network drives or CD/DVD."""
    found: List[Path] = []
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        mask = kernel.GetLogicalDrives()
        system = (os.environ.get("SystemDrive") or "C:").rstrip("\\").upper()
        for i, letter in enumerate(string.ascii_uppercase):
            if not mask >> i & 1 or f"{letter}:" == system:
                continue
            if kernel.GetDriveTypeW(f"{letter}:\\") in (2, 3):  # DRIVE_REMOVABLE, DRIVE_FIXED (4 = DRIVE_REMOTE)
                found.append(Path(f"{letter}:\\"))
    except Exception:  # noqa: BLE001 - no drive list: the person can still choose a folder
        pass
    return found


def volumes(roots: Optional[List[Path]] = None) -> List[Path]:
    """Mounted local drives other than the startup disk: where a camera's USB stick shows up on
    this computer. Network shares are left out, and so is any entry that cannot be read."""
    if os.name == "nt" and roots is None:
        return _windows_drives()
    found: List[Path] = []
    if roots is None and sys.platform == "darwin":
        roots = [Path("/Volumes")]
    elif roots is None:
        user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        roots = [Path("/media") / user, Path("/run/media") / user, Path("/media"), Path("/mnt")]
    table = mounts()
    for root in roots:
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.name.startswith(".") or p in found:
                continue
            try:  # one entry that cannot be read (another user's share) must not hide the rest
                if _network(p, table) or not (os.path.ismount(p) and p.is_dir()):
                    continue
                if sys.platform == "darwin" and p.resolve() == Path("/"):
                    continue  # the startup disk is listed in /Volumes too
            except OSError:
                continue
            found.append(p)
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
        dirs[:] = [d for d in dirs if not _skip_dir(d)]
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
            todo += [(Path(e.path), depth + 1) for e in entries if e.is_dir() and not _skip_dir(e.name)]
    return out


def _own_photos(folder: Path) -> List[Tuple[Path, int]]:
    """Another camera's folder: the photos in it, not in its subfolders, with their sizes."""
    out: List[Tuple[Path, int]] = []
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        return out
    for e in entries:
        if _skip(e.name) or not _is_image(e.name):
            continue
        try:
            if e.is_file():
                out.append((Path(e.path), e.stat().st_size))
        except OSError:
            continue
    return out


def _to_copy(folder: Path, rename: bool) -> List[Tuple[Path, int]]:
    return _own_photos(folder) if rename else list(_files(folder))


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
    try:
        return datetime.fromtimestamp(path.stat().st_mtime), model, "file date"
    except (OverflowError, ValueError) as e:  # a file date the clock cannot show
        raise OSError(f"the photo has no capture time and no usable file date ({e})") from None


def _stem(path: Path, source: Path) -> Tuple[str, str]:
    """(the name a copy of another camera's photo gets, without _2 and extension; where its time came from)."""
    when, model, how = capture_time(path)
    return f"{_label(model) or _label(source.name) or 'camera'}_{when:%Y%m%dT%H%M%S}", how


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
    dest.mkdir(parents=True, exist_ok=True)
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


def _holds_this(dest: Path, folder: Path, first: Optional[Tuple[Path, int]]) -> bool:
    """May another camera's ``folder`` be imported into library folder ``dest``: is ``dest`` not
    there yet, empty, or holding this same source's photos (a second import)?"""
    try:
        data = json.loads((dest / MAP_NAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        try:
            with os.scandir(dest) as entries:
                if not any(not e.name.startswith(".") for e in entries):
                    return True
        except FileNotFoundError:
            return True
        except OSError:
            return False
        # photos but no list (an import stopped before it saved one): is our first photo there?
        if first is None:
            return False
        try:
            stem, _how = _stem(first[0], folder)
        except OSError:
            return False
        ext = first[0].suffix.lower()
        return any(_same_file(first[0], dest / (stem + (f"_{i}" if i > 1 else "") + ext), first[1]) for i in range(1, 6))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    files = data.get("files") if isinstance(data.get("files"), dict) else {}
    if first is not None and isinstance(files.get(first[0].name), dict):
        # the same original name: the same card only when the photo is the same size too
        return files[first[0].name].get("bytes") == first[1]
    return data.get("source") == str(folder)


def dest_for(folder: Path, library: Path, volume: Optional[Path] = None, rename: bool = False) -> Path:
    """The library folder that ``folder`` is copied to.

    A Trellis Cam folder keeps its name. Another camera's folder has a name every card has
    (``100MEDIA``), so its copy is named after the camera model and the date of the first photo,
    and it never goes into a library folder that holds photos from somewhere else."""
    base = dest_name(folder, volume)
    if not rename:
        return Path(library) / base
    photos = _own_photos(folder)
    first = photos[0] if photos else None
    legacy = Path(library) / base  # imported under the plain name by an earlier version: keep using it
    if first is not None and (legacy / MAP_NAME).is_file() and _holds_this(legacy, folder, first):
        return legacy
    tag = ""
    if first is not None:
        try:
            when, model, _how = capture_time(first[0])
            tag = "_".join(t for t in (_label(model), f"{when:%Y%m%d}") if t)
        except Exception:  # noqa: BLE001 - no date to name it by: the folder name alone
            tag = ""
    name = f"{base}_{tag}" if tag else base
    for i in range(1, 1000):
        dest = Path(library) / (name if i == 1 else f"{name}_{i}")
        if _holds_this(dest, folder, first):
            return dest
    raise ValueError("there are too many library folders of this name")


def _photo_set_source(dest: Path) -> Optional[str]:
    try:
        data = json.loads((dest / PHOTOS_MARK).read_text(encoding="utf-8"))
        return str(data.get("source") or "") if isinstance(data, dict) else ""
    except (OSError, ValueError):
        return None


def dest_for_photos(folder: Path, library: Path) -> Path:
    """The library folder a folder of separate photos is copied to: its own name; never a library
    folder that holds something else."""
    base = dest_name(folder)
    for i in range(1, 1000):
        dest = Path(library) / (base if i == 1 else f"{base}_photos" if i == 2 else f"{base}_photos_{i - 1}")
        if not dest.exists() or _photo_set_source(dest) == str(folder):
            return dest
        try:
            with os.scandir(dest) as entries:
                if not any(not e.name.startswith(".") for e in entries):
                    return dest
        except OSError:
            continue
    raise ValueError("there are too many library folders of this name")


def write_photos_mark(dest: Path, source: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / (PHOTOS_MARK + TMP_SUFFIX)
    tmp.write_text(json.dumps({"version": 1, "kind": "photos", "source": str(source),
                               "imported": datetime.now().isoformat(timespec="seconds")}, indent=1), encoding="utf-8")
    os.replace(tmp, dest / PHOTOS_MARK)


def describe(folder: Path, library: Path, volume: Optional[Path] = None, rename: Optional[bool] = None,
             keep: bool = False) -> dict:
    """What importing ``folder`` would do. ``rename``: another camera's photos, named by capture time.
    ``keep``: separate photos, copied as they are (sub-folders and names kept)."""
    rename = False if keep else is_foreign(folder) if rename is None else rename
    dest = dest_for_photos(folder, library) if keep else dest_for(folder, library, volume, rename)
    done = read_map(dest) if rename else {}
    files = new = size = new_size = photos = 0
    for p, n in _to_copy(folder, rename):
        files += 1
        rel = p.relative_to(folder)
        if rename or keep:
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
    return {"path": str(folder), "name": dest.name, "volume": str(volume) if volume else None,
            "volume_name": volume.name if volume else None, "dest": str(dest), "exists": dest.is_dir(),
            "files": files, "bytes": size, "new_files": new, "new_bytes": new_size,
            "photos": photos, "rename": rename, "keep": keep}


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False


def sources(library: Path, extra: Optional[List[Path]] = None, skipped: Optional[List[str]] = None,
            time_limit: float = SCAN_SECONDS, sticks: bool = True) -> List[dict]:
    """Camera data folders on the removable drives (unless not ``sticks``) and in ``extra`` folders,
    never the library's own. The search stops after ``time_limit`` seconds; what was not looked at
    is added to ``skipped``."""
    out: List[dict] = []
    seen = set()
    deadline = time.monotonic() + time_limit
    drives = [(v, True) for v in volumes()] if sticks else []
    for volume, removable in drives + [(Path(p), False) for p in extra or []]:
        if time.monotonic() > deadline:
            if skipped is not None:
                skipped.append(str(volume))
            continue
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
            if time.monotonic() > deadline:
                if skipped is not None:
                    skipped.append(str(folder))
                continue
            try:
                info = describe(folder, library, volume if removable else None, rename)
            except (OSError, ValueError):
                continue
            if rename is False or info["rename"]:
                out.append(info)
        # a chosen folder of photos that are not a camera's timelapse: also offered whole, as separate photos
        if not removable and not found and plain and not (_inside(volume, library) or _inside(library, volume)):
            try:
                out.append(describe(volume, library, keep=True))
            except (OSError, ValueError):
                pass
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
    keep: bool = False               # separate photos: copied as they are, the library folder marked as such
    renamed: int = 0
    undated: int = 0                 # renamed by the file's date: the photo carried no capture time
    unsaved: int = 0                 # renamed copies not yet in the saved list (.trellis-import.json)
    saved_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict:
        return {"source": str(self.source), "dest": str(self.dest), "name": self.dest.name,
                "total_files": self.total_files, "total_bytes": self.total_bytes,
                "done_files": self.done_files, "done_bytes": self.done_bytes, "copied": self.copied,
                "skipped": self.skipped, "status": self.status, "error": self.error,
                "rename": self.rename, "keep": self.keep, "renamed": self.renamed, "undated": self.undated,
                "problems": self.problems[:20], "n_problems": len(self.problems), "current": self.current,
                "elapsed_s": round((self.finished or time.time()) - self.started, 1)}


def _same_file(a: Path, b: Path, size: int) -> bool:
    try:
        return b.stat().st_size == size and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _save_map(job: ImportJob, done: Dict[str, dict], force: bool = False) -> None:
    """Save which original became which copy: often, so that a stopped import knows what it has."""
    every, seconds = MAP_EVERY
    if job.unsaved and (force or job.unsaved >= every or time.time() - job.saved_at >= seconds):
        write_map(job.dest, done, job.source)
        job.unsaved, job.saved_at = 0, time.time()


def _copy_renamed(job: ImportJob, p: Path, rel: Path, n: int, done: Dict[str, dict]) -> None:
    """Copy one photo of another camera under a name made from its capture time."""
    key = rel.as_posix()
    if _have(job.dest, done, key, n):
        job.skipped += 1
        return
    folder = job.dest / rel.parent
    folder.mkdir(parents=True, exist_ok=True)
    stem, how = _stem(p, job.source)
    ext = p.suffix.lower()
    target, i = folder / (stem + ext), 1
    while target.exists():
        if _same_file(p, target, n):  # copied by an import that was stopped before it saved its list
            done[key] = {"name": (rel.parent / target.name).as_posix(), "bytes": n, "time_from": how}
            job.unsaved += 1
            job.skipped += 1
            _save_map(job, done)
            return
        i += 1  # two photos in the same second
        target = folder / f"{stem}_{i}{ext}"
    part = folder / (p.name + TMP_SUFFIX)
    shutil.copy2(p, part)
    if part.stat().st_size != n:
        part.unlink(missing_ok=True)
        raise OSError("the copy is not the size of the original")
    os.replace(part, target)
    done[key] = {"name": (rel.parent / target.name).as_posix(), "bytes": n, "time_from": how}
    job.copied += 1
    job.renamed += 1
    job.undated += how != "photo"
    job.unsaved += 1
    _save_map(job, done)


def copy_folder(job: ImportJob) -> ImportJob:
    """Do the copy described by ``job`` (in the calling thread)."""
    done: Dict[str, dict] = {}
    try:
        todo = _to_copy(job.source, job.rename)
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
        if job.rename:  # say where these photos come from before the first is copied
            write_map(job.dest, done, job.source)
        if job.keep:
            write_photos_mark(job.dest, job.source)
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
    except Exception as e:  # noqa: BLE001 - never leave the import "running" for ever
        job.status, job.error = "failed", f"something went wrong ({type(e).__name__}: {e})"
    finally:
        if job.rename and job.unsaved:
            try:
                _save_map(job, done, force=True)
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

    def start(self, source: Path, library: Path, volume: Optional[Path] = None, wait: bool = False,
              keep: bool = False) -> ImportJob:
        source = Path(source)
        if not source.is_dir():
            raise ValueError("that folder is not there any more")
        if _inside(source, library) or _inside(library, source):
            raise ValueError("that folder is the library itself")
        with self.lock:
            if self.busy():
                raise RuntimeError("an import is already running")
            rename = False if keep else is_foreign(source)
            dest = dest_for_photos(source, Path(library)) if keep else dest_for(source, Path(library), volume, rename)
            job = ImportJob(source, dest, rename=rename, keep=keep)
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
