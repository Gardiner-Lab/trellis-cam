"""Removable USB-stick photo storage: mount-state probing, the root mount helper, verified copies.

Design (see also device/usb_storage.sh and config.example.yaml ``storage.usb``):

* The stick is exFAT, volume label ``TRELLIS`` (readable on Windows / macOS without drivers).
  It is mounted by label at ``/media/trellis-usb`` by the root helper ``/usr/local/sbin/trellis-usb``
  (installed from device/usb_storage.sh by ``install.sh --usb-storage``), started from a udev rule
  through ``trellis-usb-mount.service`` and, as a fallback, by this service's own poller
  (``sudo -n trellis-usb mount``; exact-argument sudoers rule, like trellis-set-clock).
* Photos go to ``<mount>/trellis-data/<camera_id>/`` in the same layout as ``data_dir``.
  Each medium holds its OWN captures.csv / skipped.csv / events.csv (the CSV lives with the
  photos); migration SD -> USB moves the photos and merges their CSV rows into the stick's CSVs.

Everything Linux-specific is in ``mount_state`` / ``label_device`` / ``run_helper`` so the
tests can simulate mounts with temp dirs on Windows by patching those three functions.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

MOUNT_HELPER = "/usr/local/sbin/trellis-usb"  # installed by install.sh --usb-storage
USB_SUBDIR = "trellis-data"  # <mount>/trellis-data/<camera_id>/...
MARKER_NAME = "TRELLIS_CAMERA.txt"  # written by `usb_storage.sh prepare` (and by the service if missing)
WRITE_TEST_NAME = ".trellis-write-test"
LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,11}$")  # exFAT labels: max 11 characters
MOUNT_POINT_RE = re.compile(r"^/[A-Za-z0-9._/-]+$")
GOOD_FSTYPES = ("exfat",)
OK_FSTYPES = ("exfat", "vfat", "ext4", "ext3", "ext2", "btrfs", "f2fs", "xfs")
HELPER_TIMEOUT_S = 60
COPY_CHUNK = 1024 * 1024
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}$")
THUMBS_DIR = ".thumbs"


# --------------------------------------------------------------------------- validation


def validate_usb_config(u: dict, bool_fn, choice_fn) -> dict:
    """Normalize the ``storage.usb`` section in place (raises ValueError)."""
    if not isinstance(u, dict):
        raise ValueError("storage.usb must be a mapping like {enabled: false, label: TRELLIS, ...}")
    u["enabled"] = bool_fn("storage.usb.enabled", u.get("enabled"))
    u["required"] = bool_fn("storage.usb.required", u.get("required"))
    label = u.get("label")
    if not isinstance(label, str) or not LABEL_RE.match(label):
        raise ValueError("storage.usb.label must be 1-11 letters, digits, '_' or '-' (exFAT volume label); "
                         f"got {label!r}")
    mp = u.get("mount_point")
    if (not isinstance(mp, str) or not MOUNT_POINT_RE.match(mp) or "/../" in mp + "/" or "/./" in mp + "/"
            or mp.rstrip("/") in ("", "/media", "/mnt", "/boot", "/home", "/root", "/etc", "/usr", "/var")):
        raise ValueError("storage.usb.mount_point must be an absolute path like /media/trellis-usb "
                         f"(letters, digits, '.', '_', '-', '/'); got {mp!r}")
    u["mount_point"] = mp.rstrip("/")
    u["fallback"] = choice_fn("storage.usb.fallback", u.get("fallback"), ("sd", "skip"))
    return u


def volume_of(path) -> dict:
    """{"label", "uuid"} of the filesystem holding ``path`` (None/None where unknown, e.g. Windows)."""
    p = os.path.realpath(str(path))
    best = None
    for m in read_mounts():
        mp = m["mount_point"].rstrip("/") or "/"
        if p == mp or p.startswith(mp.rstrip("/") + "/"):
            if best is None or len(mp) > len(best["mount_point"]):
                best = m
    if not best or not best["device"].startswith("/dev/"):
        return {"label": None, "uuid": None}
    real = os.path.realpath(best["device"])
    return {"label": _links_to("/dev/disk/by-label", real), "uuid": _links_to("/dev/disk/by-uuid", real)}


# --------------------------------------------------------------------------- probing (Linux)


def _unescape(s: str) -> str:
    """Undo the octal escapes of /proc/mounts and udev link names (\\040, \\x20)."""
    s = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), s)


def read_mounts(path: str = "/proc/mounts") -> list:
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 4:
                    out.append({"device": _unescape(parts[0]), "mount_point": _unescape(parts[1]),
                                "fstype": parts[2], "options": parts[3].split(",")})
    except OSError:
        pass
    return out


def _links_to(directory: str, device_real: str):
    try:
        for name in os.listdir(directory):
            try:
                if os.path.realpath(os.path.join(directory, name)) == device_real:
                    return _unescape(name)
            except OSError:
                continue
    except OSError:
        pass
    return None


def mount_state(mount_point: str):
    """What is mounted at ``mount_point``: {"device", "device_present", "fstype", "options",
    "label", "uuid"}, or None if nothing is mounted there. Patched by the tests."""
    entry = None
    for m in read_mounts():
        if m["mount_point"].rstrip("/") == mount_point.rstrip("/"):
            entry = m  # last one wins (stacked mounts)
    if entry is None:
        return None
    dev = entry["device"]
    real = os.path.realpath(dev) if dev.startswith("/dev/") else dev
    return {
        "device": real,
        "device_present": os.path.exists(real),
        "fstype": entry["fstype"],
        "options": entry["options"],
        "label": _links_to("/dev/disk/by-label", real),
        "uuid": _links_to("/dev/disk/by-uuid", real),
    }


def label_device(label: str):
    """Real device node carrying ``label`` (e.g. /dev/sda1) if such a device is plugged in. Patched by tests."""
    link = os.path.join("/dev/disk/by-label", label)
    if not os.path.exists(link):
        return None
    return os.path.realpath(link)


def run_helper(action: str) -> tuple:
    """Run the root mount helper (``sudo -n trellis-usb mount|umount``). Returns (ok, message).
    Only these two exact argument lists are allowed by /etc/sudoers.d/trellis-usb."""
    if action not in ("mount", "umount"):
        raise ValueError(action)
    try:
        proc = subprocess.run(["sudo", "-n", MOUNT_HELPER, action], capture_output=True, text=True,
                              timeout=HELPER_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    msg = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode == 0, msg or f"exit {proc.returncode}"


def sync_all() -> None:
    sync = getattr(os, "sync", None)
    if callable(sync):
        try:
            sync()
        except OSError:
            pass


def probe(mount_point: str, label: str) -> dict:
    """Current state of the USB stick (no writes). ``usable`` is decided by the caller from
    ``mounted``, ``writable``, ``label_ok`` and the free space."""
    st = {
        "mount_point": mount_point, "mounted": False, "writable": False, "read_only": False,
        "device": None, "device_present": False, "fstype": None, "label": None, "uuid": None,
        "label_ok": False, "size_mb": None, "free_mb": None, "stale": False, "reason": "missing",
    }
    try:
        st["device_present"] = label_device(label) is not None
    except OSError:
        pass
    ms = mount_state(mount_point)
    if not ms:
        return st
    st.update(mounted=True, device=ms.get("device"), fstype=ms.get("fstype"), label=ms.get("label"),
              uuid=ms.get("uuid"))
    st["label_ok"] = st["label"] == label
    if not ms.get("device_present", True):
        st["stale"] = True
        st["reason"] = "removed without eject"
        return st
    if not st["label_ok"]:
        st["reason"] = f"wrong label {st['label']!r} (expected {label!r})"
    try:
        du = shutil.disk_usage(mount_point)
        st["size_mb"] = round(du.total / 1048576, 1)
        st["free_mb"] = round(du.free / 1048576, 1)
    except OSError as exc:
        st["reason"] = f"I/O error: {exc}"
        return st
    opts = ms.get("options") or []
    st["read_only"] = "ro" in opts
    st["writable"] = not st["read_only"] and os.access(mount_point, os.W_OK)
    if st["read_only"]:
        st["reason"] = "read-only"
    elif not st["writable"]:
        st["reason"] = "not writable"
    elif st["label_ok"]:
        st["reason"] = None
    return st


def write_test(directory: Path) -> tuple:
    """Write + fsync + read back + delete a small file. Returns (ok, message)."""
    p = Path(directory) / WRITE_TEST_NAME
    payload = os.urandom(4096)
    try:
        Path(directory).mkdir(parents=True, exist_ok=True)
        with open(p, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        ok = p.read_bytes() == payload
        p.unlink()
        return ok, "ok" if ok else "read-back mismatch"
    except OSError as exc:
        try:
            p.unlink()
        except OSError:
            pass
        return False, str(exc)


def read_marker(mount_point: str):
    try:
        with open(os.path.join(mount_point, MARKER_NAME), "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("camera_id="):
                    return line.split("=", 1)[1].strip() or None
    except OSError:
        pass
    return None


def write_marker(mount_point: str, camera_id: str) -> None:
    path = os.path.join(mount_point, MARKER_NAME)
    text = ("Trellis Cam photo stick. Photos: trellis-data/<camera_id>/YYYY-MM-DD/\n"
            "Eject it from the web UI (Status -> Eject USB stick) before pulling it out.\n"
            f"camera_id={camera_id}\n")
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# --------------------------------------------------------------------------- durable copies


def fsync_dir(path) -> None:
    """fsync a directory so a rename/creation inside it is durable (no-op where unsupported)."""
    if os.name == "nt":
        return
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def sha256_file(path, drop_cache: bool = False) -> tuple:
    """(size, sha256 hex). ``drop_cache``: evict the file from the page cache first so the hash
    is computed from what is really on the medium (Linux), not from RAM."""
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        if drop_cache and hasattr(os, "posix_fadvise"):
            try:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            except OSError:
                pass
        while True:
            chunk = f.read(COPY_CHUNK)
            if not chunk:
                break
            size += len(chunk)
            h.update(chunk)
    return size, h.hexdigest()


class VerifyError(OSError):
    pass


def copy_verified(src: Path, dst: Path) -> dict:
    """Copy ``src`` to ``dst`` durably and verified: write ``dst.part`` (hashing the source as it is
    read), fsync, re-read it from the medium, compare size + SHA-256, rename, fsync the directory.
    An existing ``dst`` with the same content is kept (idempotent: an interrupted migration can
    simply run again); a different existing ``dst`` raises VerifyError (never overwritten)."""
    src, dst = Path(src), Path(dst)
    if dst.exists():
        s_size, s_hash = sha256_file(src)
        d_size, d_hash = sha256_file(dst, drop_cache=True)
        if (s_size, s_hash) == (d_size, d_hash):
            return {"size": s_size, "sha256": s_hash, "copied": False}
        raise VerifyError(f"{dst.name} already exists on the stick with different content")
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    h = hashlib.sha256()
    size = 0
    try:
        with open(src, "rb") as fi, open(part, "wb") as fo:
            while True:
                chunk = fi.read(COPY_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                h.update(chunk)
                fo.write(chunk)
            fo.flush()
            os.fsync(fo.fileno())
        d_size, d_hash = sha256_file(part, drop_cache=True)
        if d_size != size or d_hash != h.hexdigest():
            raise VerifyError(f"verification failed for {dst.name} (size {d_size} vs {size})")
        try:
            shutil.copystat(src, part)  # keep the capture mtime (best effort)
        except OSError:
            pass
        os.replace(part, dst)
        fsync_dir(dst.parent)
    except BaseException:
        try:
            part.unlink()
        except OSError:
            pass
        raise
    return {"size": size, "sha256": h.hexdigest(), "copied": True}


def write_bytes_durable(path: Path, data: bytes) -> None:
    part = path.with_name(path.name + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(part, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if Path(part).read_bytes() != data:
        raise VerifyError(f"verification failed for {path.name}")
    os.replace(part, path)
    fsync_dir(path.parent)


# --------------------------------------------------------------------------- photo listing / CSV helpers


def list_photos(root: Path) -> list:
    """[(day, stem)] of every JPEG in the day folders of ``root``, oldest first."""
    out = []
    root = Path(root)
    try:
        days = sorted(e.name for e in os.scandir(root) if e.is_dir() and DAY_RE.match(e.name))
    except OSError:
        return out
    for day in days:
        try:
            names = sorted(e.name for e in os.scandir(root / day) if e.is_file() and e.name.endswith(".jpg"))
        except OSError:
            continue
        out.extend((day, n[:-4]) for n in names if STEM_RE.match(n[:-4]))
    return out


def count_photos(root: Path) -> int:
    n = 0
    root = Path(root)
    try:
        for e in os.scandir(root):
            if e.is_dir() and DAY_RE.match(e.name):
                try:
                    n += sum(1 for f in os.scandir(e.path) if f.name.endswith(".jpg") and f.is_file())
                except OSError:
                    continue
    except OSError:
        pass
    return n


def read_csv(path: Path) -> tuple:
    """(header, rows as dicts); ([], []) if missing."""
    try:
        with open(path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            return list(reader.fieldnames or []), rows
    except (OSError, csv.Error, UnicodeDecodeError):
        return [], []


def append_csv_rows(path: Path, rows: list, default_fields: list) -> int:
    """Append ``rows`` (dicts) to ``path`` with fsync, keeping an existing header. Returns the count."""
    if not rows:
        return 0
    header, _ = read_csv(path)
    write_header = not header
    fields = header or list(default_fields)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if write_header:
            w.writeheader()
        for r in rows:
            w.writerow(r)
        f.flush()
        os.fsync(f.fileno())
    return len(rows)


def rewrite_csv(path: Path, header: list, rows: list) -> None:
    """Atomically replace ``path`` with ``header`` + ``rows`` (tmp + fsync + rename)."""
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fsync_dir(path.parent)


def merge_log_csv(src: Path, dst: Path, default_fields: list) -> int:
    """Move all rows of a small log CSV (events.csv / skipped.csv) from ``src`` into ``dst``
    (rows already in ``dst`` are not duplicated), then delete ``src``. Idempotent."""
    s_header, s_rows = read_csv(src)
    if not s_header:
        return 0
    d_header, d_rows = read_csv(dst)
    fields = d_header or s_header or list(default_fields)
    seen = {tuple((r.get(k) or "") for k in fields) for r in d_rows}
    new = []
    for r in s_rows:
        key = tuple((r.get(k) or "") for k in fields)
        if key not in seen:
            seen.add(key)
            new.append(r)
    append_csv_rows(dst, new, fields)
    try:
        os.unlink(src)
    except OSError:
        pass
    return len(new)


def sidecar_with_migration(src_json: Path, info: dict) -> bytes:
    """The SD sidecar plus a ``migrated`` block (where it was moved, when, verified hashes).
    ``storage`` / ``volume`` keep saying where the photo was originally WRITTEN."""
    try:
        with open(src_json, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {"sidecar_error": "original sidecar unreadable"}
    doc.setdefault("storage", "sd")
    doc["migrated"] = info
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
