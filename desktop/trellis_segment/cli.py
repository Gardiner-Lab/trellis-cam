"""``python -m trellis_segment DATA_DIR [options]`` -- see README.md."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

# trellis_render (frame discovery, ffmpeg) is a sibling package in desktop/
_DESKTOP = Path(__file__).resolve().parent.parent
if str(_DESKTOP) not in sys.path:
    sys.path.insert(0, str(_DESKTOP))

from . import __version__  # noqa: E402

DEFAULT_PROMPTS = "seedling,plant"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m trellis_segment",
        description="Segment and track plants in a Trellis Cam dataset. Results go to "
                    "DATA_DIR/_analysis/segment/ (resumable; already-processed frames are skipped).")
    p.add_argument("data_dir", type=Path, help="camera data folder (YYYY-MM-DD/<cam>_<ts>Z.jpg + sidecars)")
    p.add_argument("--backend", choices=("sam3", "color"), default="color",
                   help="sam3 = SAM 3 / SAM 3.1 text-prompted segmentation (needs .venv-sam + weights); "
                        "color = fast ExG/HSV threshold (default)")
    g = p.add_argument_group("sam3 backend")
    g.add_argument("--prompts", default=DEFAULT_PROMPTS,
                   help=f"comma separated text prompts (default {DEFAULT_PROMPTS!r}); masks from all prompts "
                        f"are merged with NMS")
    g.add_argument("--score", type=float, default=0.4, help="minimum detection score (default 0.4)")
    g.add_argument("--checkpoint", default="auto",
                   help="auto (SAM 3.1 if accessible, else SAM 3), sam3.1, sam3, or a local .pt path")
    g.add_argument("--device", choices=("cuda", "cpu", "auto"), default="auto")
    g.add_argument("--tile", default="off",
                   help="off, auto, or RxC (e.g. 2x2): run on overlapping tiles of the full frame and merge "
                        "(for plants that are too small at the model's ~1008 px input)")
    g.add_argument("--tile-overlap", type=float, default=0.15, help="tile overlap fraction (default 0.15)")
    g.add_argument("--fp32", action="store_true", help="disable fp16 autocast on CUDA")
    g = p.add_argument_group("color backend")
    g.add_argument("--color-method", choices=("exg", "hsv"), default="exg")
    g.add_argument("--exg-threshold", type=float, default=0.10,
                   help="ExG threshold (default 0.10); negative = Otsu")
    g = p.add_argument_group("frames")
    g.add_argument("--start", help="first local date YYYY-MM-DD (inclusive)")
    g.add_argument("--end", help="last local date YYYY-MM-DD (inclusive)")
    g.add_argument("--hours", help="local time window HH:MM-HH:MM")
    g.add_argument("--every", type=int, default=1, help="use every Nth frame")
    g.add_argument("--triggers", help="only these sidecar triggers, e.g. 'schedule'")
    g.add_argument("--limit", type=int, help="segment at most N new frames this run (resume later)")
    g.add_argument("--min-brightness", type=float, default=10.0, help="skip darker frames (default 10)")
    g = p.add_argument_group("tracking & layout")
    g.add_argument("--layout", type=Path,
                   help="tray layout (tray.yaml/.json/.csv); default DATA_DIR/tray.yaml if present")
    g.add_argument("--min-area", type=int, help="ignore masks smaller than this many pixels")
    g.add_argument("--gate", type=float, default=60.0, help="min tracking gate in pixels (default 60)")
    g.add_argument("--max-missed", type=int, default=12, help="frames a plant may vanish before it is lost")
    g = p.add_argument_group("output")
    g.add_argument("--overlays", type=int, default=0, metavar="N", help="write a QC overlay every N frames")
    g.add_argument("--overlay-width", type=int, default=1600)
    g.add_argument("--video", action="store_true", help="encode the overlays to overlays.mp4 at the end")
    g.add_argument("--force", action="store_true", help="discard previous results and start over")
    g.add_argument("--dry-run", action="store_true", help="only report what would be processed")
    p.add_argument("--version", action="version", version=__version__)
    return p


def parse_tile(spec: str):
    spec = (spec or "off").lower()
    if spec in ("off", "none", "0", "1x1"):
        return None
    if spec == "auto":
        return "auto"
    try:
        r, c = (int(v) for v in spec.split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("--tile must be off, auto or RxC")
    if not (1 <= r <= 8 and 1 <= c <= 8):
        raise argparse.ArgumentTypeError("--tile rows/cols must be 1..8")
    return (r, c)


def main(argv: Optional[List[str]] = None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    from .backends.sam3 import WeightsUnavailable  # torch is imported lazily, not here
    from .layout import LayoutError
    from .pipeline import SegmentError, run
    try:
        tile = parse_tile(a.tile)
    except argparse.ArgumentTypeError as e:
        p.error(str(e))
    if a.every < 1:
        p.error("--every must be >= 1")
    if a.backend == "sam3":
        prompts = [s.strip() for s in a.prompts.split(",") if s.strip()]
        if not prompts:
            p.error("--prompts is empty")
        opts = {"prompts": prompts, "score_threshold": a.score, "checkpoint": a.checkpoint,
                "device": a.device, "tile": tile, "tile_overlap": a.tile_overlap, "fp16": not a.fp32}
    else:
        opts = {"method": a.color_method, "exg_threshold": None if a.exg_threshold < 0 else a.exg_threshold}
    try:
        run(a.data_dir, backend_name=a.backend, backend_opts=opts, start=a.start, end=a.end, hours=a.hours,
            every=a.every, triggers=a.triggers, limit=a.limit, layout_path=a.layout, overlays=a.overlays,
            overlay_width=a.overlay_width, force=a.force, dry_run=a.dry_run, video=a.video,
            min_brightness=a.min_brightness, min_area_px=a.min_area,
            tracker_opts={"gate_px": a.gate, "max_missed": a.max_missed})
    except (SegmentError, LayoutError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except WeightsUnavailable as e:
        print(f"error: SAM weights not available: {e}\n"
              "To get them (you do this yourself; the licence asks for your contact details):\n"
              "  1. sign in at huggingface.co and accept the licence on https://huggingface.co/facebook/sam3.1\n"
              "     and https://huggingface.co/facebook/sam3 (wait until access is granted)\n"
              "  2. create a read token (Settings -> Access Tokens)\n"
              "  3. from the repo root run:  .venv-sam\\Scripts\\hf auth login\n"
              "Meanwhile use --backend color.", file=sys.stderr)
        return 4
    except ImportError as e:
        print(f"error: {e}\n(the sam3 backend needs the .venv-sam environment: see trellis_segment/README.md)",
              file=sys.stderr)
        return 3
    return 0
