"""Trellis measurement calibration: lens distortion, px/mm scale, colour and flat field.

The phone wizard on the camera (``/calibrate``) takes tagged calibration shots into
``<data>/_calibration/<session_id>/``; this package turns such a session into a
``calibration_profile.json`` (+ ``.npz``) and an HTML report, and lets other tools apply it::

    from trellis_calib import load_profile, apply
    prof = load_profile("<dataset or session dir or profile.json>")
    out = apply(bgr_image, prof, steps=("flat_field", "colour", "undistort"))
    mm2 = area_px * prof.mm2_per_px2()          # in the undistorted image, at canopy height

CLI: ``python -m trellis_calib <calibration_session_dir> [--out profile.json]``.
Python 3.9 compatible; needs numpy, opencv-python-headless, scipy (optional) and Pillow.
"""
from __future__ import annotations

__version__ = "0.1.0"

from .profile import (STEP_NAMES, Profile, apply, check_validity, find_profiles,  # noqa: E402,F401
                      lens_check, lens_check_dataset, load_profile)
