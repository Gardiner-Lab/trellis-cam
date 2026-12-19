"""The models a person has added to the app, kept in the app's settings folder:

    <settings folder>/models/<id>@<version>/     model.onnx, model.json, sample.jpg, ...
    <settings folder>/models/.removed/            removed models, kept a while for Undo

The settings folder is the desktop app's (trellis_app.settings.home(): ~/Library/Application
Support/Trellis Cam on macOS, %APPDATA%\\Trellis Cam on Windows, ~/.config/trellis-cam on Linux,
or $TRELLIS_APP_HOME).

The API for add-ons (docs/BRING_YOUR_OWN_MODEL.md, "For add-ons")::

    from trellis_byom import registry
    registry.list(task="instance-segmentation", run_on="crops")   # -> [dict, ...]
    model = registry.load("leaf-outline@1.0")                     # or load("leaf-outline"): newest
    result = registry.run_on_image(model, bgr)                    # -> readers.Result
    result.to_dict()
"""
from __future__ import annotations

import builtins
import os
import re
import secrets
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import numpy as np

from . import onnxfile, readers, runtime

INSTALL_FILE = ".trellis-model.json"
REMOVED = ".removed"
KEY_RE = re.compile(r"^([a-z0-9][a-z0-9._-]{0,62})@([0-9A-Za-z][0-9A-Za-z._-]{0,31})$")
KEEP_REMOVED_S = 7 * 24 * 3600
EXTRA_FILES = ("sample_expected.json", "README.md", "README.txt") + runtime.LICENCE_NAMES
_lock = threading.RLock()
_list = builtins.list


def home() -> Path:
    try:
        from trellis_app import settings
        return settings.home()
    except ImportError:  # the dashboard without the desktop app: the same rule
        env = os.environ.get("TRELLIS_APP_HOME")
        if env:
            return Path(env)
        import sys
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "Trellis Cam"
        if os.name == "nt":
            return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Trellis Cam"
        return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "trellis-cam"


def root() -> Path:
    return home() / "models"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def folder_of(key: str) -> Path:
    if not KEY_RE.match(key or ""):
        raise KeyError(key)
    return root() / key


def _installed(folder: Path) -> dict:
    d, _ = runtime.schema.load_json((folder / INSTALL_FILE).read_text(encoding="utf-8")) \
        if (folder / INSTALL_FILE).is_file() else (None, None)
    return d or {}


def _entry(folder: Path) -> dict:
    model, rep = runtime.open_folder(folder, hash_file=False)
    inst = _installed(folder)
    m = rep.meta or {}
    e = {"key": folder.name, "id": m.get("id") or folder.name.split("@")[0], "version": m.get("version", ""),
         "name": m.get("name") or folder.name, "task": m.get("task"), "reader": m.get("reader"),
         "classes": m.get("classes", []), "run_on": m.get("run_on", "photos"), "licence": m.get("licence", ""),
         "authors": m.get("authors", []), "link": m.get("link", ""), "trained_on": m.get("trained_on", ""),
         "description": m.get("description", ""), "size": rep.size or sum(f["size"] for f in rep.files),
         "sha256": inst.get("sha256", ""), "added": inst.get("added", ""), "source": inst.get("source", ""),
         "sample": rep.sample, "ok": model is not None, "problems": rep.problems, "warnings": rep.warnings,
         "has_licence_file": bool(rep.licence_text)}
    return e


def list(task: Optional[str] = None, reader: Optional[str] = None, run_on: Optional[str] = None) -> List[dict]:  # noqa: A001
    """The added models (newest first), optionally only those of a task, a reader or for photos/crops."""
    out = []
    try:
        folders = sorted((p for p in root().iterdir() if p.is_dir() and KEY_RE.match(p.name)), key=lambda p: p.name)
    except OSError:
        return out
    for f in folders:
        e = _entry(f)
        if task and e["task"] != task:
            continue
        if reader and e["reader"] != reader:
            continue
        if run_on and e["run_on"] != run_on:
            continue
        out.append(e)
    out.sort(key=lambda e: e.get("added") or "", reverse=True)
    return out


def resolve(key_or_id: str) -> str:
    """'id@version' as it is, or the newest added version of 'id'."""
    if KEY_RE.match(key_or_id or ""):
        if (root() / key_or_id).is_dir():
            return key_or_id
        raise KeyError(key_or_id)
    cands = [e for e in list() if e["id"] == key_or_id]
    if not cands:
        raise KeyError(key_or_id)
    return cands[0]["key"]


def load(key_or_id: str) -> runtime.Model:
    """The model, checked and ready to run. KeyError if there is none, ValueError if it is broken."""
    key = resolve(key_or_id)
    folder = root() / key
    model, rep = runtime.open_folder(folder, hash_file=False)
    if model is None:
        raise ValueError(f"the model {key} cannot be used: " + " ".join(rep.problems))
    model.sha256 = _installed(folder).get("sha256", "")
    return model


def run_on_image(model: runtime.Model, bgr: np.ndarray) -> readers.Result:
    """Run a model on one picture (BGR, as OpenCV reads it)."""
    return model.run(bgr)


def files_to_copy(folder: Path, model: runtime.Model) -> List[Path]:
    """What is taken from a model folder: the model and its weights, model.json, the sample, the
    expected result, licence and readme. Nothing else (no scripts, nothing that could be run)."""
    if hasattr(model, "files_to_copy"):     # a SAM model: encoder.onnx and decoder.onnx (sam.SamModel)
        return model.files_to_copy()
    picks = [folder / runtime.MODEL_FILE, folder / runtime.META_FILE]
    s = runtime.find_sample(folder)
    if s:
        picks.append(s)
    picks += [folder / n for n in EXTRA_FILES if (folder / n).is_file() and not (folder / n).is_symlink()]
    picks += onnxfile.external_files(model.info, folder)
    out = []
    for p in picks:
        if p not in out:
            out.append(p)
    return out


def add(folder: Path, replace: bool = False, source: str = "", sha: str = "") -> dict:
    """Copy a checked model folder into the app. FileExistsError if that id@version is there already."""
    folder = Path(folder)
    model, rep = runtime.open_folder(folder, hash_file=not sha)
    if model is None:
        raise ValueError(" ".join(rep.problems) or "the model folder could not be read")
    key = model.key
    dest = root() / key
    with _lock:
        if dest.exists() and not replace:
            raise FileExistsError(f"{model.meta['name']} {model.meta['version']} is added already")
        root().mkdir(parents=True, exist_ok=True)
        tmp = root() / f".adding-{secrets.token_hex(4)}"
        tmp.mkdir()
        try:
            base = folder.resolve()
            for p in files_to_copy(folder, model):
                rel = p.resolve().relative_to(base)
                (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, tmp / rel)
            runtime.write_json(tmp / INSTALL_FILE, {"sha256": sha or rep.sha256, "added": _now(),
                                                    "source": source or str(folder), "size": rep.size})
            if dest.exists():
                _move_to_removed(dest)
            os.replace(tmp, dest)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    runtime.forget_sessions(dest)
    return _entry(dest)


def _move_to_removed(folder: Path) -> str:
    token = f"{int(time.time())}-{secrets.token_hex(4)}"
    bin_ = root() / REMOVED / token
    bin_.mkdir(parents=True)
    os.replace(folder, bin_ / folder.name)
    return token


def remove(key: str) -> str:
    """Take a model out of the app; returns a token for undo(). It is kept a week, then deleted."""
    folder = folder_of(key)
    with _lock:
        if not folder.is_dir():
            raise KeyError(key)
        runtime.forget_sessions(folder)
        token = _move_to_removed(folder)
    purge_removed()
    return token


def undo(token: str) -> str:
    """Put back a model removed with remove(); returns its key."""
    if not re.fullmatch(r"\d{1,12}-[0-9a-f]{8}", token or ""):
        raise KeyError(token)
    bin_ = root() / REMOVED / token
    with _lock:
        inside = [p for p in bin_.iterdir() if p.is_dir()] if bin_.is_dir() else []
        if not inside:
            raise KeyError(token)
        src = inside[0]
        dest = root() / src.name
        if dest.exists():
            raise FileExistsError(f"{src.name} has been added again since it was removed")
        os.replace(src, dest)
        shutil.rmtree(bin_, ignore_errors=True)
    return dest.name


def purge_removed(older_than_s: float = KEEP_REMOVED_S) -> None:
    try:
        bins = _list((root() / REMOVED).iterdir())
    except OSError:
        return
    now = time.time()
    for b in bins:
        try:
            if now - int(b.name.split("-")[0]) > older_than_s:
                shutil.rmtree(b, ignore_errors=True)
        except ValueError:
            continue


def check(key: str, photo: Optional[np.ndarray] = None) -> dict:
    """Check an added model again: the files, whether the model file changed since it was added,
    and a run on its sample picture (or ``photo``)."""
    folder = folder_of(key)
    if not folder.is_dir():
        raise KeyError(key)
    model, rep = runtime.open_folder(folder)
    out = {"key": key, "report": rep.to_dict(), "result": None, "differences": []}
    inst = _installed(folder)
    now = rep.sha256 or (runtime.sha256(folder / runtime.MODEL_FILE) if (folder / runtime.MODEL_FILE).is_file() else "")
    if inst.get("sha256") and now and inst["sha256"] != now:
        rep.problems.append("The model's files have changed since the model was added (its fingerprint is different). "
                            "Add the model again if that was meant.")
        rep.ok = False
    if model is None or not runtime.load_session(model, rep):
        out["report"] = rep.to_dict()
        return out
    img = photo
    if img is None and rep.sample:
        img = runtime.read_image(folder / rep.sample)
    if img is not None:
        try:
            res = model.run(img)
            out["result"] = res.to_dict()
            if rep.expected and photo is None:
                out["differences"] = runtime.compare_expected(res, rep.expected)
        except Exception as e:  # noqa: BLE001
            rep.problems.append(f"The model did not run on the picture: {e}")
            rep.ok = False
    out["report"] = rep.to_dict()
    return out
