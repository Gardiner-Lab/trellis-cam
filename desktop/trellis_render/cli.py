"""Command-line entry point: discover -> analyse -> deflicker -> render/encode."""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import sys
import tempfile
import time as _time
from datetime import date
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from . import __version__
from .analyze import LUMA_W, analyze, bounded_map
from .deflicker import apply_gains, compute_gains
from .encode import EncodeError, PipeEncoder, check_support, encode_sequence
from .frames import Frame, apply_filters, discover, parse_hours, parse_triggers, parse_tz, resolve_input
from .interpolate import minterpolate_filter, run_rife


def _size(s: str) -> Tuple[int, int]:
    w, h = (int(v) for v in s.lower().split("x"))
    if w <= 0 or h <= 0 or w % 2 or h % 2:
        raise argparse.ArgumentTypeError("size must be positive and even, e.g. 3840x2160")
    return w, h


def _crop(s: str) -> Tuple[int, int, int, int]:
    v = tuple(int(x) for x in s.split(","))
    if len(v) != 4 or v[2] <= 0 or v[3] <= 0 or v[0] < 0 or v[1] < 0:
        raise argparse.ArgumentTypeError("crop must be x,y,w,h with w,h > 0")
    return v  # type: ignore[return-value]


def _triggers(s: str) -> Tuple[str, ...]:
    try:
        return parse_triggers(s)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def _tz(s: str):
    try:
        return parse_tz(s)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m trellis_render",
                                description="Render a stabilised, deflickered timelapse from plant-cam photos.")
    p.add_argument("input_dir", type=Path,
                   help="camera data folder (flat <cam>_<ts>Z.jpg files and/or legacy YYYY-MM-DD/ day folders); "
                        "DATA/YYYY-MM-DD still works and selects that local day")
    p.add_argument("-o", "--output", type=Path, default=Path("timelapse.mp4"))
    p.add_argument("--fps", type=float, default=30.0, help="output frame rate (default 30)")
    p.add_argument("--start", type=date.fromisoformat, help="first local date to include (YYYY-MM-DD)")
    p.add_argument("--end", type=date.fromisoformat, help="last local date to include (YYYY-MM-DD)")
    p.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                   help="only this local date (same as --start D --end D)")
    p.add_argument("--tz", type=_tz, metavar="ZONE",
                   help="time zone for frames whose sidecar has no local time, e.g. Europe/Berlin or +01:00 "
                        "(default: TRELLIS_TZ, else this computer's)")
    p.add_argument("--hours", type=parse_hours, help="local time window HH:MM-HH:MM (may wrap midnight)")
    p.add_argument("--every", type=int, default=1, help="keep every Nth frame after date/hour filters")
    p.add_argument("--triggers", type=_triggers, metavar="LIST",
                   help="only frames with these sidecar triggers, e.g. 'schedule' to leave out manual "
                        "test shots (default: all; frames without a sidecar trigger are always kept)")
    p.add_argument("--min-brightness", type=float, default=10.0, help="drop frames with mean luma below this (0-255)")
    p.add_argument("--deflicker", choices=["smooth", "flat", "off"], default="smooth")
    p.add_argument("--deflicker-window", type=int, default=15, help="frames in rolling median (smooth mode)")
    p.add_argument("--no-stabilize", dest="stabilize", action="store_false")
    p.add_argument("--crop", type=_crop, help="x,y,w,h in full-resolution pixels (applied after stabilisation)")
    p.add_argument("--size", type=_size, default=(3840, 2160), help="output WxH (default 3840x2160)")
    p.add_argument("--codec", choices=["h264", "h265"], default="h264")
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--interpolate", type=int, default=1, metavar="N", help="generate N x frames (video N x longer)")
    p.add_argument("--rife", metavar="EXE", help="path to rife-ncnn-vulkan for --interpolate (experimental)")
    p.add_argument("--overlay", action="store_true", help="burn local timestamp into frames")
    p.add_argument("--report", type=Path, help="write per-frame CSV report")
    p.add_argument("--save-frames", type=Path, metavar="DIR", help="also save processed frames as PNG")
    cal = p.add_argument_group("measurement calibration (trellis_calib profile from the /calibrate wizard)")
    cal.add_argument("--calibration", type=Path, metavar="PROFILE",
                     help="calibration_profile.json, its session folder, or 'auto' = newest profile in "
                          "INPUT_DIR/_calibration/")
    cal.add_argument("--undistort", action="store_true", help="remove lens distortion (needs --calibration)")
    cal.add_argument("--colour-correct", "--color-correct", dest="colour_correct", action="store_true",
                     help="apply the colour-chart correction matrix (needs --calibration)")
    cal.add_argument("--flat-field", dest="flat_field", action="store_true",
                     help="correct vignetting / uneven light with the flat-field gain map (needs --calibration)")
    p.add_argument("--dry-run", action="store_true", help="list/filter frames only; no image processing")
    p.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4))
    p.add_argument("--version", action="version", version=__version__)
    return p


def _progress(label: str):
    t0 = _time.time()
    step = [0]

    def cb(i: int, n: int) -> None:
        if i == n or i >= step[0]:
            step[0] = i + max(1, n // 20)
            rate = i / max(_time.time() - t0, 1e-6)
            print(f"\r{label}: {i}/{n} ({rate:.1f} fr/s)", end="\n" if i == n else "", flush=True)
    return cb


def _region(w: int, h: int, crop: Optional[Tuple[int, int, int, int]], aspect: float) -> Tuple[int, int, int, int]:
    """Crop box (clipped to the image) then centre-cropped to the output aspect ratio."""
    x, y, cw, ch = crop if crop else (0, 0, w, h)
    x, y = min(x, w - 1), min(y, h - 1)
    cw, ch = min(cw, w - x), min(ch, h - y)
    if cw / ch > aspect:
        nw = max(1, round(ch * aspect))
        x, cw = x + (cw - nw) // 2, nw
    else:
        nh = max(1, round(cw / aspect))
        y, ch = y + (ch - nh) // 2, nh
    return x, y, cw, ch


def render_frame(f: Frame, gains: np.ndarray, args) -> np.ndarray:
    img = cv2.imread(str(f.path), cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f"cannot read {f.path}")
    calib = getattr(args, "calib_apply", None)
    if calib is not None:
        img = calib(img)
    h, w = img.shape[:2]
    out_w, out_h = args.size
    x, y, cw, ch = _region(w, h, args.crop, out_w / out_h)
    warp = f.stats.get("warp")
    if args.stabilize and warp is not None:
        # dst(u) = src(W (u + offset)): stabilise and crop in a single resampling step
        m = np.vstack([warp, [0, 0, 1]]) @ np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], np.float64)
        img = cv2.warpAffine(img, m[:2], (cw, ch), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                             borderMode=cv2.BORDER_REPLICATE)
    else:
        img = img[y:y + ch, x:x + cw]
    interp = cv2.INTER_AREA if cw >= out_w else cv2.INTER_CUBIC
    img = cv2.resize(img, (out_w, out_h), interpolation=interp)
    img = apply_gains(img, gains)
    if args.overlay:
        text = f.ts_local.strftime("%Y-%m-%d %H:%M")
        scale = out_h / 1080 * 1.2
        org = (int(out_h * 0.03), int(out_h * 0.96))
        th = max(1, round(scale * 2))
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), th * 3, cv2.LINE_AA)
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), th, cv2.LINE_AA)
    return img


def write_report(path: Path, frames: List[Frame]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["index", "file", "timestamp_utc", "timestamp_local", "ts_source", "status", "luma",
            "mean_b", "mean_g", "mean_r", "gain_b", "gain_g", "gain_r", "luma_corrected",
            "dx", "dy", "angle_deg", "ecc", "align", "trigger"]
    fmt = lambda v, p=4: "" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{p}f}"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(cols)
        for f in frames:
            s = f.stats
            means, gains = s.get("means"), s.get("gains")
            row = [s.get("index", ""), f.rel, f.ts_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   f.ts_local.isoformat(), f.ts_source, f.status, fmt(s.get("luma"), 2)]
            row += [fmt(v, 2) for v in means] if means is not None else [""] * 3
            row += [fmt(v) for v in gains] if gains is not None else [""] * 3
            row.append(fmt(float((means * gains) @ LUMA_W), 2) if gains is not None else "")
            row += [fmt(s.get("dx"), 3), fmt(s.get("dy"), 3), fmt(s.get("angle")), fmt(s.get("ecc")),
                    s.get("align", ""), f.trigger or ""]
            wr.writerow(row)


def _setup_calibration(args) -> Optional[str]:
    """Load the trellis_calib profile and install the per-frame correction (analysis + render)."""
    from . import analyze as analyze_mod
    args.calib_apply = None
    analyze_mod.PREPROCESS = None
    steps = [s for s, on in (("flat_field", args.flat_field), ("colour", args.colour_correct),
                             ("undistort", args.undistort)) if on]
    if args.calibration is None:
        return "--undistort / --colour-correct / --flat-field need --calibration PROFILE" if steps else None
    if not steps:
        return "--calibration given but no step chosen: add --undistort, --colour-correct and/or --flat-field"
    try:
        from trellis_calib import check_validity, load_profile
        from trellis_calib.profile import read_events
    except ImportError as e:
        return f"--calibration needs the trellis_calib package next to trellis_render ({e})"
    src = args.input_dir if str(args.calibration).lower() == "auto" else args.calibration
    try:
        prof = load_profile(src)
    except (FileNotFoundError, ValueError) as e:
        return str(e)
    missing = [s for s in steps if not prof.has(s)]
    if missing:
        return f"the calibration profile has no usable {', '.join(missing)} step ({prof.path})"
    events = []
    for p in (args.input_dir / "events.csv", args.input_dir / "_meta" / "events.csv"):
        if p.is_file():
            events = read_events(p)
            break
    v = check_validity(prof, events)
    print(f"calibration: {prof.path} ({', '.join(steps)}), validity {v['status']}")
    for w in v["warnings"]:
        print(f"  warning: {w}")
    from trellis_calib import lens_check_dataset
    lc = lens_check_dataset(prof, args.input_dir)
    if lc["n_flagged"]:  # flagged, not dropped: the user decides (e.g. --start/--end)
        ex = ", ".join(f"{x['frame']} ({x['lens_position']})" for x in lc["flagged"][:3])
        print(f"  warning: {lc['n_flagged']} of {lc['checked']} frames were taken at a lens position more than "
              f"{lc['tolerance_dpt']} dpt from the calibration's {lc['profile_lens_position']} (refocused, e.g. "
              f"daily autofocus): their undistortion/scale are approximate. e.g. {ex}")
    from trellis_calib import apply as calib_apply_fn
    args.calib_apply = lambda img: calib_apply_fn(img, prof, steps)
    analyze_mod.PREPROCESS = args.calib_apply
    return None


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    args.input_dir, day = resolve_input(args.input_dir)  # old DATA/YYYY-MM-DD argument on a flat folder
    if args.date and day and args.date != day:
        print(f"error: --date {args.date} contradicts the day folder {day}", file=sys.stderr)
        return 2
    day = args.date or day
    if day:
        if (args.start and args.start != day) or (args.end and args.end != day):
            print("error: --date (or a DATA/YYYY-MM-DD argument) can't be combined with another --start/--end",
                  file=sys.stderr)
            return 2
        args.start = args.end = day
    if args.interpolate < 1 or args.every < 1 or args.fps <= 0:
        print("error: --interpolate, --every must be >= 1 and --fps > 0", file=sys.stderr)
        return 2
    if not args.input_dir.is_dir():
        print(f"error: {args.input_dir} is not a directory", file=sys.stderr)
        return 2

    err = _setup_calibration(args)
    if err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    frames = discover(args.input_dir, tz=args.tz)
    selected = apply_filters(frames, args.start, args.end, args.hours, args.every, args.triggers)
    n_trig = sum(f.status == "dropped:trigger" for f in frames)
    print(f"found {len(frames)} images, {len(selected)} after date/hour/trigger/every filters"
          + (f" ({n_trig} dropped by --triggers)" if n_trig else ""))
    if selected:
        print(f"  span {selected[0].ts_local:%Y-%m-%d %H:%M} -> {selected[-1].ts_local:%Y-%m-%d %H:%M} (local)")
    if args.dry_run:
        n_out = (len(selected) - 1) * args.interpolate + 1 if selected else 0
        print(f"dry run: ~{n_out} output frames, ~{n_out / args.fps:.1f} s at {args.fps:g} fps "
              f"(before dark-frame removal)")
        if args.report:
            write_report(args.report, frames)
        return 0
    if not selected:
        print("error: no frames to render", file=sys.stderr)
        return 1

    try:
        check_support(args.codec, minterpolate=args.interpolate > 1 and not args.rife)
    except EncodeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    kept = analyze(selected, args.min_brightness, args.stabilize, args.workers, _progress("analyse"))
    n_dark = sum(f.status == "dropped:dark" for f in selected)
    n_fail = sum(f.stats.get("align") == "failed" for f in kept)
    n_rekey = sum(f.stats.get("align") == "rekey" for f in kept)
    print(f"kept {len(kept)} frames ({n_dark} dark dropped); alignment: {n_rekey} re-keys, {n_fail} failures")
    if not kept:
        print("error: all frames dropped", file=sys.stderr)
        return 1

    gains = compute_gains(np.array([f.stats["means"] for f in kept]), args.deflicker, args.deflicker_window)
    for i, (f, g) in enumerate(zip(kept, gains)):
        f.stats.update(index=i, gains=g)
    if args.report:
        write_report(args.report, frames)
        print(f"report -> {args.report}")

    out_fps, n = args.fps, args.interpolate
    comment = f"trellis_render {__version__}: " + " ".join(sys.argv[1:] if argv is None else argv)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.save_frames:
        args.save_frames.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="trellis_rife_")) if (args.rife and n > 1) else None
    prog = _progress("render")
    enc = None
    try:
        if tmp is None:
            vf = minterpolate_filter(out_fps) if n > 1 else None
            enc = PipeEncoder(args.output, args.size, out_fps / n, out_fps, args.codec, args.crf, vf, comment)
        render = lambda f: render_frame(f, f.stats["gains"], args)
        for i, img in enumerate(bounded_map(render, kept, args.workers)):
            if enc:
                enc.write(img)
            else:
                (tmp / "in").mkdir(exist_ok=True)
                cv2.imwrite(str(tmp / "in" / f"{i + 1:08d}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 97])
            if args.save_frames:
                cv2.imwrite(str(args.save_frames / f"{i:06d}.png"), img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            prog(i + 1, len(kept))
        if tmp is None:
            print("finalising encode...", flush=True)
            enc.close()
            enc = None
        else:
            start = run_rife(args.rife, tmp / "in", tmp / "out", len(kept), n)
            encode_sequence(tmp / "out" / "%08d.jpg", args.output, out_fps, args.codec, args.crf, comment, start)
    except (EncodeError, RuntimeError) as e:
        print(f"\nerror: {e}", file=sys.stderr)
        return 1
    finally:
        if enc and enc.proc.poll() is None:
            enc.proc.kill()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    n_out = (len(kept) - 1) * n + 1 if n > 1 else len(kept)
    print(f"wrote {args.output} (~{n_out} frames, {n_out / out_fps:.1f} s at {out_fps:g} fps)")
    return 0
