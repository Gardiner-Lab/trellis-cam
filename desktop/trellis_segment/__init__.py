"""Plant segmentation & tracking for Trellis Cam datasets (SAM 3 / SAM 3.1 or a colour fallback).

    python -m trellis_segment DATA_DIR [--backend sam3|color] ...

SAM (or the colour backend) only *finds and outlines* plant-like regions in each frame; plant
identity comes from the tracker (and the tray layout, when one is given).
"""
__version__ = "0.1.0"
