"""Unpack a model folder sent as a .zip, refusing anything that could land outside it.

Refused: names that are absolute or climb out with "..", links, devices and other special files,
more than MAX_FILES files, more than the size cap once unpacked, and archives that unpack to far
more than they weigh (zip bombs). A zip holding one folder with model.json in it is taken as that
folder.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from .onnxfile import MAX_MODEL_BYTES

MAX_FILES = 200
MAX_RATIO = 200          # unpacked size / packed size, per file of more than 1 MB


class ArchiveError(ValueError):
    pass


def _safe_name(name: str) -> PurePosixPath:
    norm = name.replace("\\", "/")
    if "\x00" in norm or norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise ArchiveError(f"the zip holds a file with an absolute path ({name}); it was not unpacked")
    p = PurePosixPath(norm)
    if any(part == ".." for part in p.parts):
        raise ArchiveError(f"the zip holds a file that would land outside its folder ({name}); it was not unpacked")
    return p


def extract(zip_path: Path, dest: Path, max_bytes: int = MAX_MODEL_BYTES + 64 * 1024 ** 2) -> Path:
    """Unpack ``zip_path`` into the new folder ``dest``; returns the model folder inside it."""
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as e:
        raise ArchiveError(f"the file is not a zip archive ({e})")
    with zf:
        infos = zf.infolist()
        files = [i for i in infos if not i.is_dir()]
        if len(files) > MAX_FILES:
            raise ArchiveError(f"the zip holds {len(files)} files; a model folder has only a few")
        total = 0
        for i in infos:
            _safe_name(i.filename)
            mode = (i.external_attr >> 16) & 0xFFFF
            ftype = stat.S_IFMT(mode)          # 0: no type given (some zip writers): a plain file
            if ftype and ftype not in (stat.S_IFREG, stat.S_IFDIR):
                raise ArchiveError(f"the zip holds a link or special file ({i.filename}); it was not unpacked")
            if i.flag_bits & 0x1:
                raise ArchiveError("the zip is protected with a password")
            total += i.file_size
            if i.file_size > 1024 ** 2 and i.compress_size and i.file_size / i.compress_size > MAX_RATIO:
                raise ArchiveError(f"{i.filename} unpacks to far more than it weighs; it was not unpacked")
        if total > max_bytes:
            raise ArchiveError(f"the zip unpacks to {total / 1024 ** 3:.1f} GB, more than the app takes")
        dest.mkdir(parents=True, exist_ok=False)
        base = dest.resolve()
        written = 0
        for i in files:
            rel = _safe_name(i.filename)
            parts = [p for p in rel.parts if p not in ("", ".")]
            if not parts or parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
                continue
            target = (base / Path(*parts)).resolve()
            if not target.is_relative_to(base):
                raise ArchiveError(f"the zip holds a file that would land outside its folder ({i.filename})")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(i) as src, open(target, "xb") as out:
                while True:
                    block = src.read(1 << 20)
                    if not block:
                        break
                    written += len(block)
                    if written > max_bytes:          # the sizes in the zip's index were not true
                        raise ArchiveError("the zip unpacks to more than it says")
                    out.write(block)
            os.chmod(target, 0o644)
    if (dest / "model.json").is_file():
        return dest
    subs = [p for p in dest.iterdir() if p.is_dir() and not p.name.startswith(".")]
    loose = [p for p in dest.iterdir() if p.is_file() and not p.name.startswith(".")]
    if len(subs) == 1 and not loose and (subs[0] / "model.json").is_file():
        return subs[0]
    return dest


def remove_tree(p: Path) -> None:
    shutil.rmtree(p, ignore_errors=True)
