"""Configuration loading/saving. The config is a YAML file edited by hand or via the web UI."""

from __future__ import annotations

import copy
import os
import tempfile
from pathlib import Path

import yaml

from . import autoadjust as _autoadjust  # no package imports there: no import cycle
from . import usb_storage as _usb_storage  # stdlib only: no import cycle
from . import pots as _pots  # stdlib only at import time: no import cycle
from . import timelapse as _timelapse  # stdlib only at import time: no import cycle

DEFAULTS = {
    "camera_id": "trellis-01",
    "data_dir": "~/trellis-data",
    "schedule": {
        "enabled": True,
        "interval_seconds": 600,
        # Only capture between these local times, e.g. ["06:00", "22:00"]. null = always.
        "active_hours": None,
        # Skip scheduled shots when the lights are off. A frame counts as dark if its mean
        # brightness (0-255) is below min_brightness (catches darkness with locked exposure)
        # OR the camera's Lux estimate is below min_lux (catches darkness under auto exposure,
        # which would otherwise brighten a dark scene). Skips are logged to skipped.csv.
        # Manual "Capture now" shots are never skipped.
        "skip_dark": {
            "enabled": True,
            "min_brightness": 10,
            "min_lux": 5.0,
        },
    },
    "camera": {
        # Camera Module 3 full resolution (16:9). Rendered down to 3840x2160 on the desktop.
        "resolution": [4608, 2592],
        "jpeg_quality": 93,
        # The 3D-printed case (hardware/case) mounts the camera rotated 180 degrees (ribbon
        # connector up), so both flips are on by default. Set both to false for an upright camera.
        "hflip": True,
        "vflip": True,
        "exposure": {
            "mode": "auto",  # auto | manual
            "exposure_time_us": 20000,
            "analogue_gain": 1.0,
        },
        "white_balance": {
            "mode": "auto",  # auto | manual
            "colour_gains": [2.0, 1.6],  # [red, blue]
        },
        "focus": {
            "mode": "auto",  # auto (AF cycle before each shot) | continuous | manual
            "lens_position": 2.0,  # dioptres = 1 / distance in metres (2.0 = 50 cm)
        },
        # Noise reduction: average this many consecutive full-resolution frames into one photo
        # (noise falls by ~sqrt(frames); a capture takes ~frames x one frame time). 1 = off.
        # Allowed 1-16; 4-8 recommended. Lock the exposure first (Calibrate & lock).
        # Capped at 4 on boards with < 1 GB RAM (Pi Zero 2 W).
        "averaging": {
            "frames": 1,
        },
        # Also save the sensor's RAW data as <stem>.dng next to the JPEG, on every every_n-th
        # kept photo (1 = every photo). ~24 MB per DNG at 12 MP. Not allowed on < 1 GB RAM boards.
        "raw": {
            "enabled": False,
            "every_n": 1,
        },
        # Automatic, logged camera-setting adjustment (autoadjust.py has every key and its meaning).
        # white_balance: locked (set once by "Set colour & lock") | daily (once after lights-on;
        # for daylight / mixed light) | reference (advanced: grey card permanently in view) | auto.
        # exposure: locked | daily | bounded. focus: daily (AF once after lights-on; ignored without
        # autofocus) | locked. Every change goes to events.csv and the photo's sidecar.
        "auto_adjust": copy.deepcopy(_autoadjust.DEFAULTS),
    },
    "storage": {
        "min_free_mb": 500,
        # RAW is dropped first when space runs low: no DNG is written once free space would fall
        # below min_free_mb + raw_reserve_mb (JPEGs continue down to min_free_mb).
        "raw_reserve_mb": 2048,
        "thumbnail_width": 480,
        # Removable USB-stick storage, plug-and-play: ANY USB stick (exFAT recommended; FAT32, NTFS,
        # ext4 work too; formatting optional) is detected and used from the next photo. Photos go to
        # <stick>/trellis-data/<camera_id>/ in the same layout as data_dir. With several sticks the
        # one with the most free space is used until it is removed, fails, is ejected or is full.
        "usb": {
            "enabled": True,
            "label": "any",  # "any" = every stick; a volume label (e.g. TRELLIS) = only sticks with that label
            "mount_point": "/media/trellis-usb",  # each stick is mounted at <mount_point>/<UUID>
            "required": False,  # true: a missing stick is an error (red), not just a warning
            "fallback": "sd",  # stick missing / ejected / read-only / full: "sd" = save to data_dir, "skip" = don't capture
            # Extra space kept free on the SD card (on top of min_free_mb) while falling back to it,
            # so a long outage with RAW on can never fill the card the OS runs from.
            "sd_reserve_mb": 2048,
            # Move photos saved to the SD card (fallback) to a stick automatically (verified copy,
            # then delete from the SD card) as soon as a stick with enough space is available.
            "auto_migrate": True,
            # Space kept free on a stick when moving photos to it: the larger of this and about one
            # day of capture at the current settings (on top of min_free_mb).
            "migrate_reserve_mb": 2048,
            # false: stay on the active stick until it is removed / fails / is ejected / full, even if
            # a bigger stick is plugged in later (a run does not hop between sticks). true: switch to a
            # newly plugged-in stick with more free space.
            "prefer_new_larger": False,
        },
    },
    "live": {
        "width": 1280,
        "height": 720,
    },
    "web": {
        "host": "0.0.0.0",
        "port": 8080,
    },
    # Guided setup wizard (/setup, setup_wizard.py). false: the camera page opens the wizard
    # on first boot (only while no photos exist yet); "Start experiment" sets it to true.
    "setup_completed": False,
    # Written by the wizard (no personal data: operator = initials only).
    "experiment": {
        "name": "",
        "notes": "",
        "operator": "",
        "planned_days": 21,
        "setup_utc": None,
        "start_utc": None,  # a future time = the schedule switches on then ("start at")
        # Camera-to-soil distance (lens front to the soil surface, mm) from the wizard's framing
        # step, 200-3000; null = not entered. Used on the desktop for the height correction and to
        # pick calibration target sizes. lens_focal_mm: the HQ Camera's lens (null for the CM3).
        "camera_height_mm": None,
        "lens_focal_mm": None,
    },
    # Tray outline from the wizard's framing step, for desktop analysis: 4 corners [[x, y], ...]
    # as fractions (0-1) of the frame as shown (after hflip/vflip), TL, TR, BR, BL. null = none.
    "tray_roi": None,
    # Optional on-device pot identification (pots.py), off by default. After each kept capture
    # (every every_n_captures-th) a downscaled copy is analysed in a background thread; results go
    # to the sidecar ("pots" block), pots.csv and events.csv (pots_missing / pots_extra).
    # backend: auto (onnx if onnxruntime + model_path exist, else classical) | onnx | classical.
    # max_threads: CPU threads for inference (1-4; 2 leaves cores for capture on a Pi 5).
    "pots": copy.deepcopy(_pots.CONFIG_DEFAULTS),
    # Timelapse MP4s on the Pi (timelapse.py): one full-frame video + one per pot (from the pot
    # crops) for the whole experiment, in <data_dir>/timelapse/<experiment>/. Each local day is
    # encoded once as a segment; the segments are joined without re-encoding. Built nightly at
    # schedule (local HH:MM, null = on demand only) when enabled; needs ffmpeg (apt).
    "timelapse": copy.deepcopy(_timelapse.CONFIG_DEFAULTS),
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load(path: Path) -> dict:
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            user = yaml.safe_load(f) or {}
    else:
        user = {}
    _usb_storage.migrate_user_config(user)  # label TRELLIS of pre-plug-and-play files -> any
    return deep_merge(DEFAULTS, user)


def save(path: Path, cfg: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".config-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)
    os.replace(tmp, path)


def mem_total_mb():
    """MemTotal from /proc/meminfo in MiB (None where unavailable, e.g. Windows/macOS).

    Note: a "1 GB" Pi reports less than 1024 MiB (firmware/GPU reservations), a 512 MB
    Pi Zero 2 W about 420 MiB - see capture.SMALL_BOARD_MEM_MB for the threshold used."""
    try:
        with open("/proc/meminfo", "r", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except (OSError, ValueError, IndexError):
        return None
    return None


def data_dir(cfg: dict) -> Path:
    return Path(os.path.expanduser(cfg["data_dir"]))
