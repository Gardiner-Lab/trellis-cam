"""Pot detection for Trellis Cam: a classical (OpenCV-only, no training) detector and the tools to
turn its output into a labelled YOLO dataset.

    from trellis_pots.classical import detect_pots, stable_pots
    python -m trellis_pots.autolabel SRC OUT --n 600
"""
__version__ = "0.1.0"
