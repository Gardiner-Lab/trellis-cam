"""Removable USB-stick photo storage: device detection, mount-state probing, the root mount
helper, verified copies.

Design (see also device/usb_storage.sh and config.example.yaml ``storage.usb``):

* Plug-and-play: ANY USB stick with a supported filesystem (exFAT recommended; FAT32, NTFS via
  the in-kernel ntfs3 driver, ext4) is used - no label, no formatting step. ``storage.usb.label``
  is "any" by default; a specific label restricts detection to sticks with that label (lab option).
* Every eligible stick is mounted, one mount per stick, at ``<mount_point>/<key>`` (key = the
  filesystem UUID, else the kernel name) by the root helper ``/usr/local/sbin/trellis-usb``
  (installed from device/usb_storage.sh by install.sh), started from a udev rule through
  ``trellis-usb-mount.service`` and, as a fallback, by this service's own poller
  (``sudo -n trellis-usb mount``; exact-argument sudoers rule, like trellis-set-clock).
  Which stick photos go to (the ACTIVE stick) is decided here, in CaptureService: the one with
  the most free space, kept until it is removed, fails, is ejected or is full.
* Photos go to ``<stick>/trellis-data/<camera_id>/`` in the same layout as ``data_dir``.
  Each medium holds its OWN captures.csv / skipped.csv / events.csv (the CSV lives with the
  photos); migration SD -> USB moves the photos and merges their CSV rows into the stick's CSVs.
  Nothing outside ``trellis-data/<camera_id>/`` is ever written, except ``TRELLIS_CAMERA.txt``
  in the stick's root, and only if it does not exist yet.

Everything Linux-specific is in ``list_sticks`` / ``candidate_devices`` / ``helper_info`` /
``run_helper`` so the tests can simulate sticks with temp dirs on Windows by patching those.
The candidate rules (``evaluate_devices``) are pure functions, shared with the root helper
through this module's command line (``python3 -I usb_storage.py select``).
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

MOUNT_HELPER = "/usr/local/sbin/trellis-usb"  # installed by install.sh (unless --no-usb-storage)
HELPER_RUN_DIR = "/run/trellis-usb"  # root-owned: <key>.info written by the helper at mount time
REQUEST_DIR = HELPER_RUN_DIR + "/req"  # owned by the service user: which stick to eject / remount
USB_SUBDIR = "trellis-data"  # <stick>/trellis-data/<camera_id>/...
MARKER_NAME = "TRELLIS_CAMERA.txt"  # written once (never overwritten) on first use of a stick
WRITE_TEST_NAME = ".trellis-write-test"
ANY_LABEL = "any"  # storage.usb.label: use any stick
LEGACY_DEFAULT_LABEL = "TRELLIS"  # the old (pre plug-and-play) default; migrated to "any" on load
LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,11}$")  # a specific label (exFAT labels: max 11 characters)
MOUNT_POINT_RE = re.compile(r"^/[A-Za-z0-9._/-]+$")
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DEV_RE = re.compile(r"^/dev/[A-Za-z0-9_][A-Za-z0-9_./-]{0,62}$")
GOOD_FSTYPES = ("exfat",)
SUPPORTED_FSTYPES = ("exfat", "vfat", "ntfs", "ntfs3", "ext4", "ext3", "ext2")
ENCRYPTED_FSTYPES = ("crypto_luks", "bitlocker", "veracrypt", "truecrypt")
MIN_STICK_BYTES = 1_000_000_000  # anything under 1 GB is never used
BOOT_MOUNTS = ("/", "/boot", "/boot/firmware")
HELPER_TIMEOUT_S = 120
COPY_CHUNK = 1024 * 1024
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}$")
THUMBS_DIR = ".thumbs"


# --------------------------------------------------------------------------- validation


def is_any_label(label) -> bool:
    return isinstance(label, str) and label.strip().lower() == ANY_LABEL


def label_matches(wanted, label) -> bool:
    """Does a stick with volume label ``label`` (None = unnamed) pass storage.usb.label ``wanted``?"""
    if wanted is None or is_any_label(wanted):
        return True
    return isinstance(label, str) and label.strip().upper() == str(wanted).strip().upper()


def validate_usb_config(u: dict, bool_fn, choice_fn) -> dict:
    """Normalize the ``storage.usb`` section in place (raises ValueError)."""
    if not isinstance(u, dict):
        raise ValueError("storage.usb must be a mapping like {enabled: true, label: any, ...}")
    for key in ("enabled", "required", "auto_migrate", "prefer_new_larger"):
        u[key] = bool_fn(f"storage.usb.{key}", u.get(key))
    label = u.get("label")
    if is_any_label(label):
        u["label"] = ANY_LABEL
    elif not isinstance(label, str) or not LABEL_RE.match(label):
        raise ValueError("storage.usb.label must be 'any' (use any USB stick) or a volume label of 1-11 "
                         f"letters, digits, '_' or '-' (only sticks with that label are used); got {label!r}")
    mp = u.get("mount_point")
    if (not isinstance(mp, str) or not MOUNT_POINT_RE.match(mp) or "/../" in mp + "/" or "/./" in mp + "/"
            or mp.rstrip("/") in ("", "/media", "/mnt", "/boot", "/home", "/root", "/etc", "/usr", "/var")):
        raise ValueError("storage.usb.mount_point must be an absolute path like /media/trellis-usb "
                         f"(letters, digits, '.', '_', '-', '/'); got {mp!r}")
    u["mount_point"] = mp.rstrip("/")
    u["fallback"] = choice_fn("storage.usb.fallback", u.get("fallback"), ("sd", "skip"))
    return u


def migrate_user_config(user: dict) -> dict:
    """Upgrade a config.yaml written before plug-and-play USB storage (in place; returns it).

    Such a file has a ``storage.usb`` mapping without ``auto_migrate``. Its ``label: TRELLIS`` was
    always the old installer's default (never a deliberate restriction), so it becomes ``any``.
    ``enabled`` is NOT changed here: an explicit ``false`` stays false (install.sh decides about
    old files whose ``false`` was only the old default - see install.sh)."""
    st = user.get("storage") if isinstance(user, dict) else None
    u = st.get("usb") if isinstance(st, dict) else None
    if isinstance(u, dict) and "auto_migrate" not in u:
        if isinstance(u.get("label"), str) and u["label"].strip().upper() == LEGACY_DEFAULT_LABEL:
            u["label"] = ANY_LABEL
    return user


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


def stick_key(uuid, name) -> str:
    """Mount-directory name of a stick: its filesystem UUID (else the kernel name), sanitized."""
    for v in (uuid, name):
        k = re.sub(r"[^A-Za-z0-9_-]", "", str(v or ""))[:64]
        if k:
            return k
    return "stick"


def fmt_size(mb) -> str:
    if mb is None:
        return "?"
    return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"


# --------------------------------------------------------------------------- candidate rules (pure)


def _s(v) -> str:
    return "" if v is None else str(v)


def parse_lsblk_json(text: str) -> list:
    """Flatten ``lsblk -J -b -o NAME,PATH,TYPE,FSTYPE,LABEL,UUID,SIZE,RO,RM,TRAN,MOUNTPOINT``
    into nodes with the whole disk they belong to (``disk``, ``disk_tran``) and the mount points of
    everything on that disk (``disk_mounts``)."""
    try:
        doc = json.loads(text or "{}")
    except ValueError:
        return []
    out = []

    def walk(node, top, depth):
        path = _s(node.get("path")) or ("/dev/" + _s(node.get("name")))
        mp = node.get("mountpoint")
        if mp is None and isinstance(node.get("mountpoints"), list):
            mp = next((m for m in node["mountpoints"] if m), None)
        item = {
            "name": _s(node.get("name")), "path": path, "type": _s(node.get("type")),
            "fstype": _s(node.get("fstype")).strip(), "label": node.get("label") or None,
            "uuid": node.get("uuid") or None, "size": int(node.get("size") or 0),
            "ro": str(node.get("ro")).lower() in ("1", "true"),
            "rm": str(node.get("rm")).lower() in ("1", "true"),
            "tran": _s(node.get("tran")).lower(), "mountpoint": mp or None,
            "has_children": bool(node.get("children")), "depth": depth,
            "disk": top["path"] if top else path, "disk_name": top["name"] if top else _s(node.get("name")),
        }
        out.append(item)
        for ch in node.get("children") or []:
            walk(ch, top or {"path": path, "name": item["name"], "tran": item["tran"]}, depth + 1)

    for dev in doc.get("blockdevices") or []:
        walk(dev, None, 0)
    tran = {}
    mounts = {}
    for n in out:
        if n["depth"] == 0:
            tran[n["disk"]] = n["tran"]
        if n["mountpoint"]:
            mounts.setdefault(n["disk"], []).append((n["path"], n["mountpoint"]))
    for n in out:
        n["disk_tran"] = tran.get(n["disk"], n["tran"])
        n["disk_mounts"] = mounts.get(n["disk"], [])
    return out


def parse_blkid_export(text: str) -> dict:
    """``blkid -o export`` -> {devname: {"TYPE", "LABEL", "UUID", ...}}."""
    out, cur = {}, {}
    for line in (text or "").splitlines() + [""]:
        line = line.strip()
        if not line:
            if cur.get("DEVNAME"):
                out[cur["DEVNAME"]] = cur
            cur = {}
            continue
        k, sep, v = line.partition("=")
        if sep:
            cur[k.strip()] = v.strip()
    return out


def _under(path, root) -> bool:
    root = (root or "").rstrip("/")
    return bool(root) and bool(path) and (path == root or path.startswith(root + "/"))


def evaluate_devices(nodes: list, label: str = ANY_LABEL, boot_sources=(), blkid=None, ntfs3: bool = True,
                     mount_root: str = None) -> tuple:
    """Split block devices into USB-stick candidates and exclusions. Returns (eligible, excluded).

    eligible: [{"path", "disk", "key", "fstype", "label", "uuid", "size", "ro", "rw_ok", "ro_reason",
    "mounted_at"}] (largest first). excluded: [{"path", "reason"}] for every filesystem-bearing device
    on a USB disk (and boot disks), for logs / diagnose. Never eligible: devices not on the USB bus,
    the boot / root disk (by mount point AND by ``boot_sources``, e.g. when booting from USB or NVMe),
    partitions mounted anywhere except under ``mount_root``, swap, encrypted or unsupported
    filesystems, anything under 1 GB, and (with a specific ``label``) other labels."""
    blkid = blkid or {}
    boot = {os.path.realpath(s) if s.startswith("/dev/") and os.path.exists(s) else s for s in boot_sources if s}
    boot |= {s for s in boot_sources if s}
    boot_disks = set()
    for n in nodes:
        if n["path"] in boot or n["disk"] in boot or (n["mountpoint"] in BOOT_MOUNTS):
            boot_disks.add(n["disk"])
    eligible, excluded = [], []
    for n in nodes:
        if n["type"] not in ("part", "disk") or (n["type"] == "disk" and n["has_children"]):
            continue
        b = blkid.get(n["path"], {})
        fstype = (n["fstype"] or b.get("TYPE") or "").strip()
        lab = n["label"] or b.get("LABEL") or None
        uuid = n["uuid"] or b.get("UUID") or None
        usb = n["disk_tran"] == "usb" or n["tran"] == "usb"
        why = None
        if n["disk"] in boot_disks:
            why = "boot/system disk (the Pi runs from it)"
        elif not usb:
            continue  # SD card, NVMe, ... : not a USB stick (not even worth listing)
        elif not fstype:
            why = "no filesystem"
        elif fstype == "swap":
            why = "swap"
        elif fstype.lower() in ENCRYPTED_FSTYPES:
            why = f"encrypted ({fstype})"
        elif fstype not in SUPPORTED_FSTYPES:
            why = f"unsupported filesystem {fstype} (use exFAT, FAT32, NTFS or ext4)"
        elif n["size"] and n["size"] < MIN_STICK_BYTES:
            why = f"smaller than 1 GB ({n['size'] // 1048576} MB)"
        elif n["mountpoint"] and not _under(n["mountpoint"], mount_root):
            why = f"already mounted at {n['mountpoint']}"
        elif not label_matches(label, lab):
            why = f"label {lab or 'unnamed'!s} is not {label} (storage.usb.label)"
        if why:
            excluded.append({"path": n["path"], "disk": n["disk"], "fstype": fstype, "label": lab, "reason": why})
            continue
        ro_reason = None
        if n["ro"]:
            ro_reason = "write-protected (read-only device)"
        elif fstype in ("ntfs", "ntfs3") and not ntfs3:
            ro_reason = "NTFS needs the kernel ntfs3 driver, which is missing: mounted read-only"
        eligible.append({
            "path": n["path"], "disk": n["disk"], "key": stick_key(uuid, n["name"]), "fstype": fstype,
            "label": lab, "uuid": uuid, "size": n["size"], "ro": n["ro"], "rw_ok": ro_reason is None,
            "ro_reason": ro_reason, "mounted_at": n["mountpoint"] if _under(n["mountpoint"], mount_root) else None,
        })
    eligible.sort(key=lambda c: (not c["rw_ok"], -c["size"]))
    return eligible, excluded


def lsblk_json() -> str:
    """Raw ``lsblk -J`` of all block devices ('' where unavailable, e.g. Windows)."""
    try:
        proc = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,FSTYPE,LABEL,UUID,SIZE,RO,RM,TRAN,MOUNTPOINT"],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout if proc.returncode == 0 else ""


def boot_sources() -> list:
    """Devices mounted at /, /boot, /boot/firmware (from /proc/mounts)."""
    return [m["device"] for m in read_mounts() if m["mount_point"] in BOOT_MOUNTS and m["device"].startswith("/dev/")]


def candidate_devices(label: str, mount_root: str) -> dict:
    """{"eligible", "excluded"} of the USB devices plugged in now (unprivileged; via lsblk).
    Patched by the tests."""
    text = lsblk_json()
    if not text:
        return {"eligible": [], "excluded": []}
    # ntfs3=True: the module is loaded on demand by the (root) helper, which decides read-only.
    el, ex = evaluate_devices(parse_lsblk_json(text), label, boot_sources(), None, True, mount_root)
    return {"eligible": el, "excluded": ex}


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


def list_sticks(mount_root: str) -> list:
    """The sticks mounted by the helper: one per directory directly under ``mount_root``.
    [{"key", "mount_point", "device", "device_present", "fstype", "options", "label", "uuid"}]
    (sorted by key). Patched by the tests."""
    root = mount_root.rstrip("/")
    found = {}
    for m in read_mounts():
        mp = m["mount_point"].rstrip("/")
        parent, _, key = mp.rpartition("/")
        if parent != root or not KEY_RE.match(key):
            continue
        dev = m["device"]
        real = os.path.realpath(dev) if dev.startswith("/dev/") else dev
        found[key] = {  # last one wins (stacked mounts)
            "key": key, "mount_point": mp, "device": real, "device_present": os.path.exists(real),
            "fstype": m["fstype"], "options": m["options"],
            "label": _links_to("/dev/disk/by-label", real), "uuid": _links_to("/dev/disk/by-uuid", real),
        }
    return [found[k] for k in sorted(found)]


def helper_info(key: str) -> dict:
    """What the root helper recorded when it mounted stick ``key`` (/run/trellis-usb/<key>.info:
    REASON, RO_REASON, FSCK, SIZE, ...). {} if unknown. Patched by the tests."""
    out = {}
    if not KEY_RE.match(key or ""):
        return out
    try:
        with open(os.path.join(HELPER_RUN_DIR, key + ".info"), "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                k, sep, v = line.rstrip("\n").partition("=")
                if sep and re.match(r"^[A-Z_]+$", k):
                    out[k] = v
    except OSError:
        pass
    return out


def write_request(kind: str, value: str) -> bool:
    """Tell the helper WHICH stick the next ``umount`` (kind "eject") is for, or that the next
    ``mount`` may remount ejected sticks (kind "mount", value "all"). The helper validates the
    value; sudoers stays at the two fixed commands."""
    if kind not in ("eject", "mount") or not (value == "all" or KEY_RE.match(value or "")):
        raise ValueError(f"bad request {kind}={value!r}")
    path = os.path.join(REQUEST_DIR, kind)
    try:
        tmp = path + ".part"
        with open(tmp, "w", encoding="ascii") as f:
            f.write(value + "\n")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def run_helper(action: str, key: str = None) -> tuple:
    """Run the root mount helper (``sudo -n trellis-usb mount|umount``). Returns (ok, message).
    Only these two exact argument lists are allowed by /etc/sudoers.d/trellis-usb; ``key`` (a
    stick to eject, or "all") is passed through a request file the helper validates."""
    if action not in ("mount", "umount"):
        raise ValueError(action)
    if key is not None:
        if not write_request("eject" if action == "umount" else "mount", key) and action == "umount":
            return False, f"cannot write the eject request to {REQUEST_DIR} (re-run install.sh)"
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


def probe_stick(stick: dict, label: str) -> dict:
    """State of one mounted stick (no writes). ``reason`` is None when it can take photos so far
    (the caller adds the write test, I/O errors and the free-space floor)."""
    mp = stick["mount_point"]
    info = helper_info(stick["key"]) or {}
    st = {
        "key": stick["key"], "mount_point": mp, "mounted": True, "writable": False, "read_only": False,
        "device": stick.get("device"), "device_present": bool(stick.get("device_present", True)),
        "fstype": stick.get("fstype"), "label": stick.get("label") or info.get("LABEL") or None,
        "uuid": stick.get("uuid") or info.get("UUID") or None, "label_ok": label_matches(label, stick.get("label")),
        "size_mb": None, "free_mb": None, "stale": False, "reason": None,
        "detect_reason": info.get("REASON") or None, "ro_reason": info.get("RO_REASON") or None,
        "fsck": info.get("FSCK") or None,
    }
    if not st["device_present"]:
        st["stale"] = True
        st["reason"] = "removed without eject"
        return st
    try:
        du = shutil.disk_usage(mp)
        st["size_mb"] = round(du.total / 1048576, 1)
        st["free_mb"] = round(du.free / 1048576, 1)
    except OSError as exc:
        st["reason"] = f"I/O error: {exc}"
        return st
    opts = stick.get("options") or []
    st["read_only"] = "ro" in opts
    st["writable"] = not st["read_only"] and os.access(mp, os.W_OK)
    if not st["label_ok"]:
        st["reason"] = f"label {st['label'] or 'unnamed'} is not {label} (storage.usb.label)"
    elif st["read_only"]:
        st["reason"] = "read-only" + (f": {st['ro_reason']}" if st["ro_reason"] else "")
    elif not st["writable"]:
        st["reason"] = "not writable"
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


def marker_exists(mount_point: str) -> bool:
    return os.path.lexists(os.path.join(mount_point, MARKER_NAME))


def write_marker(mount_point: str, camera_id: str) -> bool:
    """Create TRELLIS_CAMERA.txt in the stick's root - only if there is none (never overwritten,
    whatever it contains). Returns True if it was written."""
    path = os.path.join(mount_point, MARKER_NAME)
    if os.path.lexists(path):
        return False
    text = ("Trellis Cam photo stick. Photos: trellis-data/<camera_id>/YYYY-MM-DD/\n"
            "Eject it from the web UI (Status -> Eject USB stick) before pulling it out.\n"
            f"camera_id={camera_id}\n")
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if os.path.lexists(path):  # appeared meanwhile: keep it
        os.unlink(tmp)
        return False
    os.replace(tmp, path)
    return True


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


def read_csv_header(path: Path) -> list:
    """The header row of a CSV ([] if missing / empty / unreadable). Reads only the first record."""
    try:
        with open(path, "r", newline="", encoding="utf-8") as f:
            return list(next(csv.reader(f), None) or [])
    except (OSError, csv.Error, UnicodeDecodeError):
        return []


def _records(f, end=None):
    """Yield (offset, raw bytes, fields) for each CSV record of binary file ``f`` from its current
    position, up to byte ``end`` (None = EOF). ``raw`` is the record exactly as stored (also a
    record with quoted line breaks), so filtered copies keep the file byte-for-byte."""
    pos = f.tell()
    pending = []

    def lines():
        while end is None or f.tell() < end:
            line = f.readline()
            if not line:
                return
            pending.append(line)
            yield line.decode("utf-8", "replace")

    for rec in csv.reader(lines()):
        raw = b"".join(pending)
        pending.clear()
        yield pos, raw, rec
        pos += len(raw)


def index_csv_column(path: Path, column: str, want) -> tuple:
    """Stream ``path`` once: (header, {value: byte offset of its first record}) for the rows whose
    ``column`` value satisfies ``want(value)``. Memory is bounded by the matches, not the file
    (captures.csv reaches tens of MB after a few months; csv.DictReader over all of it took
    ~128 MB at 43k rows)."""
    index = {}
    try:
        with open(path, "rb") as f:
            it = _records(f)
            first = next(it, None)
            if first is None:
                return [], index
            header = first[2]
            if column not in header:
                return header, index
            ci = header.index(column)
            for off, _raw, rec in it:
                if len(rec) > ci:
                    v = rec[ci]
                    if v not in index and want(v):
                        index[v] = off
            return header, index
    except OSError:
        return [], index


def csv_column_values(path: Path, column: str, among=None) -> set:
    """Set of ``column`` values in ``path`` (streamed); only those in ``among`` if given."""
    out = set()
    try:
        with open(path, "rb") as f:
            it = _records(f)
            first = next(it, None)
            if first is None or column not in first[2]:
                return out
            ci = first[2].index(column)
            for _off, _raw, rec in it:
                if len(rec) > ci and (among is None or rec[ci] in among):
                    out.add(rec[ci])
    except OSError:
        pass
    return out


def read_csv_rows_at(path: Path, header: list, offsets) -> list:
    """Rows (dicts keyed by ``header``) of the records starting at ``offsets`` (from
    index_csv_column), in the given order. Valid while the file is only appended to."""
    out = []
    with open(path, "rb") as f:
        for off in offsets:
            f.seek(off)
            rec = next(_records(f), None)
            if rec is None:
                continue
            fields = rec[2]
            out.append({k: (fields[i] if i < len(fields) else None) for i, k in enumerate(header)})
    return out


def _filtered_copy(src, out, ci: int, drop: set, end=None) -> int:
    dropped = 0
    first = True
    for _off, raw, rec in _records(src, end):
        if not first and len(rec) > ci and rec[ci] in drop:
            dropped += 1
            continue
        first = False
        if raw and not raw.endswith(b"\n"):
            raw += b"\r\n"
        out.write(raw)
    return dropped


def rewrite_csv_without(path: Path, column: str, drop: set, lock=None) -> int:
    """Atomically drop every row whose ``column`` is in ``drop`` from ``path`` (temp file + fsync
    + rename). Copy-on-write: the bulk of the file is copied WITHOUT ``lock`` (writers only append
    under it); the lock is held just to copy rows appended meanwhile and swap the files. Returns
    the number of rows dropped (0 = file untouched)."""
    path = Path(path)
    lock = lock if lock is not None else contextlib.nullcontext()
    if not drop:
        return 0
    with lock:
        try:
            st = os.stat(path)
        except OSError:
            return 0
    header = read_csv_header(path)
    if column not in header:
        return 0
    ci = header.index(column)
    tmp = path.with_name(path.name + ".part")
    end = st.st_size
    with open(tmp, "wb") as out:
        with open(path, "rb") as src:
            dropped = _filtered_copy(src, out, ci, drop, end)
    if not dropped:
        os.unlink(tmp)
        return 0
    with lock:
        try:
            st2 = os.stat(path)
            same = (st2.st_ino, st2.st_dev) == (st.st_ino, st.st_dev) and st2.st_size >= end
            with open(tmp, "r+b" if same else "wb") as out:
                with open(path, "rb") as src:
                    if same:  # only the rows appended since: raw copy (never dropped: they are new)
                        out.seek(0, os.SEEK_END)
                        src.seek(end)
                        shutil.copyfileobj(src, out)
                    else:  # replaced meanwhile (should not happen): redo it all under the lock
                        dropped = _filtered_copy(src, out, ci, drop)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        fsync_dir(path.parent)
    return dropped


def append_csv_rows(path: Path, rows: list, default_fields: list) -> int:
    """Append ``rows`` (dicts) to ``path`` with fsync, keeping an existing header. Returns the count.
    Only the header of an existing file is read."""
    if not rows:
        return 0
    header = read_csv_header(path)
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


# --------------------------------------------------------------------------- command line (root helper)


def _tsv(v) -> str:
    s = re.sub(r"[\t\r\n]", " ", "" if v is None else str(v))
    return s if s.strip() else "-"  # bash "read" collapses empty TAB fields


def main(argv=None) -> int:
    """``python3 -I usb_storage.py select [--label L] [--mount-root DIR] [--boot-source DEV]...
    [--no-ntfs3]`` reads ``lsblk -J`` output on stdin, optionally followed by a line ``#BLKID`` and
    ``blkid -o export`` output, and prints one TSV line per eligible stick, largest first:
    key, path, disk, fstype, size_bytes, rw_ok (1/0), label, uuid, ro_reason, mounted_at.
    Exclusions go to stderr as ``skip <path>: <reason>``. Used by device/usb_storage.sh."""
    import argparse
    ap = argparse.ArgumentParser(prog="usb_storage.py")
    ap.add_argument("command", choices=["select"])
    ap.add_argument("--label", default=ANY_LABEL)
    ap.add_argument("--mount-root", default="/media/trellis-usb")
    ap.add_argument("--boot-source", action="append", default=[])
    ap.add_argument("--no-ntfs3", action="store_true")
    a = ap.parse_args(argv)
    data = sys.stdin.read()
    lsblk_text, _, blkid_text = data.partition("#BLKID")
    nodes = parse_lsblk_json(lsblk_text)
    eligible, excluded = evaluate_devices(nodes, a.label, a.boot_source, parse_blkid_export(blkid_text),
                                          not a.no_ntfs3, a.mount_root)
    out = []
    for c in eligible:
        out.append("\t".join(_tsv(v) for v in (c["key"], c["path"], c["disk"], c["fstype"], c["size"],
                                                 1 if c["rw_ok"] else 0, c["label"], c["uuid"], c["ro_reason"],
                                                 c["mounted_at"])))
    sys.stdout.buffer.write(("".join(line + "\n" for line in out)).encode("utf-8"))
    sys.stdout.flush()
    for x in excluded:
        sys.stderr.buffer.write(f"skip {_tsv(x['path'])}: {_tsv(x['reason'])}\n".encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
