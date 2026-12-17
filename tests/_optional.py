"""Skip desktop-only test modules cleanly where their dependencies are missing.

The device test run on a Raspberry Pi has no OpenCV (cv2) and no desktop packages
(trellis_calib, trellis_render, trellis_segment, trellis_dashboard). A test module that needs
them calls ``require_modules(...)`` before importing them; the module is then reported as
skipped (unittest.SkipTest during import) instead of as an import error.
"""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

_DESKTOP = str(Path(__file__).resolve().parent.parent / "desktop")


def require_modules(*names: str) -> None:
    """Raise unittest.SkipTest unless every module in ``names`` imports."""
    if _DESKTOP not in sys.path:
        sys.path.insert(0, _DESKTOP)
    missing = []
    for name in names:
        try:
            importlib.import_module(name)
        except ImportError as e:  # ModuleNotFoundError included
            missing.append(f"{name} ({e})")
    if missing:
        raise unittest.SkipTest("desktop-only test, not available here: " + "; ".join(missing))
