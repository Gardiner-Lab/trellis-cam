"""Segmentation backends behind one interface.

A backend turns one BGR frame (full resolution, uint8) into a list of :class:`Detection` with
masks in full-resolution pixel coordinates. Backends only *find and outline*; identity is assigned
later by :mod:`trellis_segment.tracking`.
"""
from __future__ import annotations

from typing import List

import numpy as np

from ..core import Detection


class Backend:
    name = "base"

    def describe(self) -> dict:
        """Model/parameter description recorded in run.json."""
        return {"backend": self.name}

    def segment(self, image_bgr: np.ndarray) -> List[Detection]:  # pragma: no cover - interface
        raise NotImplementedError

    def set_scale(self, mm_per_px, frame_size=None) -> None:
        """Called by the pipeline once the full-resolution mm/px of the frames is known (None if
        unknown) so that sizes can be physical. ``segment`` may then receive a tray crop."""
        self.mm_per_px = mm_per_px
        self.frame_size = frame_size

    def close(self) -> None:
        pass

    # set by segment(): diagnostics for the last frame (device used, VRAM, retries...)
    last_info: dict = {}


def get_backend(name: str, **opts) -> Backend:
    name = (name or "color").lower()
    if name in ("color", "colour"):
        from .color import ColorBackend
        return ColorBackend(**{k: v for k, v in opts.items() if k in ColorBackend.OPTIONS})
    if name == "sam3":
        from .sam3 import Sam3Backend  # imports torch lazily
        return Sam3Backend(**{k: v for k, v in opts.items() if k in Sam3Backend.OPTIONS})
    raise ValueError(f"unknown backend {name!r} (expected sam3 or color)")
