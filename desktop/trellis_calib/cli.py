"""``python -m trellis_calib <calibration_session_dir> [--out profile.json]``

Also: ``python -m trellis_calib --status <dataset_dir>`` lists the dataset's calibration sessions,
profiles and whether a later camera move / refocus (events.csv) invalidated them."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__


def _pattern(s: str):
    try:
        a, b = (int(v) for v in s.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("pattern must look like 9x6 (inner corners)")
    if a < 3 or b < 3:
        raise argparse.ArgumentTypeError("pattern needs at least 3x3 inner corners")
    return a, b


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m trellis_calib",
                                description="Compute a measurement calibration profile (lens distortion, px/mm, colour, "
                                            "flat field) from a /calibrate session taken on the camera.")
    p.add_argument("path", type=Path, help="session folder (<data>/_calibration/<session_id>), or a dataset / "
                                           "_calibration folder (newest session is used)")
    p.add_argument("--out", type=Path, help="profile JSON path (default: <session>/calibration_profile.json)")
    p.add_argument("--square-mm", type=float, help="measured checkerboard square size (default: from the wizard, else 25)")
    p.add_argument("--bar-mm", type=float, help="measured length of the printed 120 mm scale bar (default: wizard / 120)")
    p.add_argument("--alpha", type=float, default=0.5,
                   help="undistorted field of view: 0 = crop to valid pixels, 1 = keep every pixel (default 0.5)")
    p.add_argument("--model", choices=["standard", "rational", "fisheye"],
                   help="force a distortion model (default: pick by cross-validated reprojection error)")
    p.add_argument("--events", type=Path, help="events.csv for the validity check (default: found next to the data)")
    p.add_argument("--no-report", action="store_true", help="don't write report.html")
    p.add_argument("--status", action="store_true", help="only list sessions / profiles and their validity")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--version", action="version", version=__version__)
    return p


def status(root: Path) -> int:
    from .profile import _load_file, check_validity, read_events
    from .session import PROFILE_JSON, list_sessions, load_session
    sessions = list_sessions(root) or ([root] if (root / "session.json").is_file() else [])
    if not sessions:
        print(f"no calibration sessions in {root}")
        return 1
    for sdir in sessions:
        s = load_session(sdir)
        line = f"{s.id}: {len(s.shots)} shots ({', '.join(f'{k} {v}' for k, v in s.counts().items() if v)})"
        pj = sdir / PROFILE_JSON
        if pj.is_file():
            prof = _load_file(pj)
            v = check_validity(prof, read_events(s.events_path()))
            ppm = prof.px_per_mm()
            line += f"\n    profile: steps {json.dumps(prof.data.get('steps'))}"
            line += f"\n    px/mm {ppm:.4f}" if ppm else ""
            line += f"\n    validity: {v['status']}" + "".join(f"\n      - {w}" for w in v["warnings"])
            if s.dataset_dir is not None:
                from .profile import lens_check_dataset
                lc = lens_check_dataset(prof, s.dataset_dir)
                if lc["n_flagged"]:
                    line += (f"\n    lens position: {lc['n_flagged']} of {lc['checked']} frames differ from the "
                             f"calibration's {lc['profile_lens_position']} by > {lc['tolerance_dpt']} dpt (flagged)")
                elif lc["checked"]:
                    line += f"\n    lens position: all {lc['checked']} frames match the calibration"
        else:
            line += "\n    no profile yet: python -m trellis_calib " + str(sdir)
        print(line)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.path.exists():
        print(f"error: {args.path} does not exist", file=sys.stderr)
        return 2
    if args.status:
        return status(args.path)
    if not 0 <= args.alpha <= 1:
        print("error: --alpha must be between 0 and 1", file=sys.stderr)
        return 2
    from .compute import compute_session
    try:
        res = compute_session(args.path, out=args.out, square_mm=args.square_mm, bar_mm=args.bar_mm,
                              alpha=args.alpha, model=args.model, report=not args.no_report,
                              events_path=args.events, workers=max(1, args.workers))
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    d = res["profile"]
    print("steps: " + ", ".join(f"{k} {v}" for k, v in d["steps"].items()))
    if d["scale"].get("px_per_mm"):
        print(f"scale: {d['scale']['px_per_mm']:.4f} px/mm ({d['scale']['space']} image)")
    if d["distortion"].get("rms_px") is not None:
        print(f"distortion: {d['distortion']['model']} model, RMS {d['distortion']['rms_px']:.3f} px, "
              f"coverage {d['distortion']['coverage']['fraction']:.0%}")
    if d["colour"].get("delta_e_after"):
        print(f"colour: dE2000 {d['colour']['delta_e_before']['mean']:.2f} -> {d['colour']['delta_e_after']['mean']:.2f}")
    v = d.get("validity_check") or {}
    print(f"validity: {v.get('status')}")
    for w in d.get("warnings", []) + v.get("warnings", []):
        print(f"  warning: {w}")
    return 0 if all(s != "fail" for s in d["steps"].values()) else 1
