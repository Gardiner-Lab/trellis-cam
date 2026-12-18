"""Where the app keeps its settings and add-ons, and what is in them.

    macOS    ~/Library/Application Support/Trellis Cam/
    Windows  %APPDATA%\\Trellis Cam\\
    Linux    $XDG_CONFIG_HOME/trellis-cam/   (default ~/.config/trellis-cam/)

``settings.json`` there holds the library folder. ``addons/`` holds add-ons: each a folder with an
``addon.json`` ({"module": "name"}) next to the Python package of that name. $TRELLIS_APP_HOME
moves the whole folder (tests, portable installs).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import List, Tuple

APP_NAME = "Trellis Cam"
HOME_ENV = "TRELLIS_APP_HOME"


def home() -> Path:
    env = os.environ.get(HOME_ENV)
    if env:
        return Path(env)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "trellis-cam"


def default_library() -> Path:
    """Where photos go until the person chooses somewhere else: Documents if there is one."""
    docs = Path.home() / "Documents"
    return (docs if docs.is_dir() else Path.home()) / APP_NAME


def read() -> dict:
    try:
        data = json.loads((home() / "settings.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write(**changes) -> dict:
    data = read()
    data.update(changes)
    folder = home()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "settings.json.tmp"
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, folder / "settings.json")
    return data


def library() -> Path:
    """The library folder in use: the one saved, else the default (made if missing)."""
    saved = read().get("library")
    path = Path(saved) if saved else default_library()
    if not saved or not path.is_dir():
        if saved and not path.is_dir():  # the saved one is gone (a drive not plugged in): fall back, keep the setting
            path = default_library()
        path.mkdir(parents=True, exist_ok=True)
    return path


def addon_folders() -> List[Tuple[str, Path]]:
    """(module name, folder to put on sys.path) for every add-on installed in ``addons/``."""
    out = []
    root = home() / "addons"
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return out
    for folder in folders:
        try:
            module = json.loads((folder / "addon.json").read_text(encoding="utf-8")).get("module")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(module, str) and module:
            out.append((module, folder))
    return out
