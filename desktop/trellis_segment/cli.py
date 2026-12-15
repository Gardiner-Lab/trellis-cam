"""``python -m trellis_segment DATA_DIR [options]`` and ``python -m trellis_segment heights DATA_DIR ...``
-- see README.md."""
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
    p.add_argument("data_dir", type=Path, help="camera data folder (<cam>_<ts>Z.jpg + sidecars, flat and/or in legacy "
                                                    "YYYY-MM-DD/ day folders)")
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
    g.add_argument("--tile", default="auto",
                   help="auto (default): tile the tray crop when a 1 cm seedling would have < 40 px at the "
                        "model's ~1008 px input (decided from mm/px; ~2048 px tiles without a scale); off; or "
                        "RxC (e.g. 2x2) overlapping tiles")
    g.add_argument("--tile-overlap", type=float, default=0.15, help="tile overlap fraction (default 0.15)")
    g.add_argument("--fp32", action="store_true", help="disable fp16 autocast on CUDA")
    g = p.add_argument_group("color backend")
    g.add_argument("--color-method", choices=("exg", "hsv"), default="exg")
    g.add_argument("--exg-threshold", type=float, default=0.10,
                   help="ExG threshold (default 0.10); negative = Otsu")
    g = p.add_argument_group("frames")
    g.add_argument("--start", help="first local date YYYY-MM-DD (inclusive)")
    g.add_argument("--end", help="last local date YYYY-MM-DD (inclusive)")
    g.add_argument("--date", help="only this local date YYYY-MM-DD (same as --start D --end D)")
    g.add_argument("--tz", metavar="ZONE", help="time zone for frames whose sidecar has no local time "
                                                "(e.g. Europe/Berlin; default TRELLIS_TZ, else this computer's)")
    g.add_argument("--hours", help="local time window HH:MM-HH:MM")
    g.add_argument("--every", type=int, default=1, help="use every Nth frame")
    g.add_argument("--triggers", help="only these sidecar triggers, e.g. 'schedule'")
    g.add_argument("--limit", type=int, help="segment at most N new frames this run (resume later)")
    g.add_argument("--min-brightness", type=float, default=10.0, help="skip darker frames (default 10)")
    g = p.add_argument_group("tracking & layout")
    g.add_argument("--layout", type=Path,
                   help="tray layout (tray.yaml/.json/.csv); default DATA_DIR/tray.yaml if present")
    g.add_argument("--min-area-mm2", type=float, default=None, metavar="A",
                   help="ignore masks smaller than A mm2 (default 2.5 colour / 2 sam3: drops ~1 mm2 specks, keeps "
                        "3 mm seedlings); converted with the frame's mm/px")
    g.add_argument("--min-area", type=int, help="ignore masks smaller than this many pixels (overrides --min-area-mm2; "
                                                "without a known scale the default is max(20, 2e-5 x frame pixels))")
    g.add_argument("--gate-mm", type=float, default=None,
                   help="min tracking gate in mm (default: 40%% of the tray.yaml cell pitch, else 11 mm)")
    g.add_argument("--gate", type=float, default=None, help="min tracking gate in pixels (fixed; overrides --gate-mm; "
                                                            "60 px is used when the scale is unknown)")
    g.add_argument("--crop", choices=("auto", "off"), default="auto",
                   help="auto (default): segment only the tray (tray.yaml corners, the setup wizard's tray_roi, or "
                        "the detected tray) plus a 5%% margin; off: the whole frame")
    g.add_argument("--undistort", choices=("auto", "on", "off"), default="auto",
                   help="remove lens distortion with the trellis_calib profile first (auto = when the dataset has a "
                        "valid profile with a lens step); masks/overlays are then in the undistorted geometry")
    g.add_argument("--max-missed", type=int, default=12, help="frames a plant may vanish before it is lost")
    g = p.add_argument_group("height correction (side-view photos; see README 'Height correction')")
    g.add_argument("--heights", default="auto", metavar="auto|PATH|off",
                   help="auto (default): use DATA_DIR/_analysis/heights/heights.csv if present; a CSV path; or off")
    g.add_argument("--camera-height-mm", type=float, metavar="D",
                   help="lens-to-soil distance in mm (e.g. 350, 1000, 2000), used when there is no trellis_calib "
                        "two-height profile (and, with --focal-mm or the CM3 Wide's field of view, for mm/px when "
                        "there is no profile or scale.json); default from heights settings.json or the setup wizard")
    g.add_argument("--scale-height-mm", type=float, help="height above the soil of the scale.json bar (default 0)")
    g.add_argument("--focal-mm", type=float, help="lens focal length (mm): soil mm/px without scale.json or profile "
                                                  "(default: the setup wizard's experiment.lens_focal_mm)")
    g.add_argument("--sensor-width-mm", type=float, help="sensor width for --focal-mm (default CM3 6.451; HQ 6.287)")
    g.add_argument("--height-extrapolate-days", type=float,
                   help="after a plant's last measurement extrapolate at most N days with the recent slope "
                        "(default 0 = hold the last value)")
    g.add_argument("--height-interp", choices=("auto", "linear", "pchip"), help="auto = PCHIP if scipy is present")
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
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "heights":
        from .heights import main as heights_main
        return heights_main(argv[1:])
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
    from trellis_render.frames import parse_tz, resolve_input, set_default_tz
    a.data_dir, day = resolve_input(a.data_dir)  # DATA/YYYY-MM-DD on a flat folder -> DATA + that day
    day = a.date or (day.isoformat() if day else None)
    if day:
        if (a.start and a.start != day) or (a.end and a.end != day):
            p.error("--date (or a DATA/YYYY-MM-DD argument) can't be combined with another --start/--end")
        a.start = a.end = day
    if a.tz:
        try:
            set_default_tz(parse_tz(a.tz))
        except ValueError as e:
            p.error(str(e))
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
            min_brightness=a.min_brightness, min_area_px=a.min_area, min_area_mm2=a.min_area_mm2,
            crop=a.crop, undistort=a.undistort,
            tracker_opts=dict({"gate_px": a.gate, "fixed_gate": True} if a.gate is not None else {},
                              gate_mm=a.gate_mm, max_missed=a.max_missed), heights=a.heights,
            height_opts={"camera_height_mm": a.camera_height_mm, "scale_height_mm": a.scale_height_mm,
                         "focal_mm": a.focal_mm, "sensor_width_mm": a.sensor_width_mm,
                         "extrapolate_days": a.height_extrapolate_days, "method": a.height_interp})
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
