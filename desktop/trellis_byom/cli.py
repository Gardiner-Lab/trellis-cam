"""``python -m trellis_byom``: tools for the people who train models.

    python -m trellis_byom check FOLDER_OR_ZIP [--photo PICTURE] [--overlay OUT.png] [--write-expected] [--json]
        Checks model.json and model.onnx, runs the model on sample.jpg (or PICTURE), compares the
        result with sample_expected.json if there is one, and prints a report.
        Exit code 0: ready to add to Trellis Cam. 1: something to fix (it is printed). 2: wrong use.

    python -m trellis_byom init FOLDER --reader yolo-segment --classes leaf [flower ...] [--id ID] [--name NAME]
        Writes FOLDER/model.json for FOLDER/model.onnx, with the input and output names and sizes
        read from the ONNX file (and class names, for Ultralytics exports). Check it, then run check.

    python -m trellis_byom run FOLDER PICTURE [--overlay OUT.png] [--json]
        Runs the model on one picture and prints what it found.

The packaged app runs these too: "Trellis Cam" -m trellis_byom check FOLDER.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np

from . import __version__, archive, onnxfile, readers, runtime, schema

PALETTE = [(42, 157, 143), (231, 111, 81), (38, 70, 83), (233, 196, 106), (106, 76, 147), (25, 130, 196),
           (255, 89, 94), (138, 201, 38), (244, 162, 97), (118, 120, 237)]   # RGB


def draw(bgr: np.ndarray, res: readers.Result) -> np.ndarray:
    """The result drawn on the picture: outlines and boxes in class colours, or the top class."""
    out = bgr.copy()
    lw = max(1, int(round(max(out.shape[:2]) / 600)))
    col = {c: PALETTE[k % len(PALETTE)][::-1] for k, c in enumerate(res.classes)}
    if res.kind == "instances":
        for i in res.instances:
            c = col.get(i.class_name, (255, 255, 255))
            if len(i.polygon) >= 3:
                cv2.polylines(out, [np.array(i.polygon, np.int32)], True, c, lw, cv2.LINE_AA)
            x0, y0, x1, y1 = (int(round(v)) for v in i.box)
            cv2.rectangle(out, (x0, y0), (x1, y1), c, max(1, lw // 2))
            cv2.putText(out, f"{i.class_name} {i.score:.2f}", (x0, max(12, y0 - 4)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.4 * lw, c, max(1, lw // 2), cv2.LINE_AA)
    elif res.kind == "segmentation":
        for name, polys in res.class_polygons.items():
            c = col.get(name, (255, 255, 255))
            pts = [np.array(p, np.int32) for p in polys if len(p) >= 3]
            if pts:
                layer = out.copy()
                cv2.fillPoly(layer, pts, c)
                out = cv2.addWeighted(layer, 0.35, out, 0.65, 0)
                cv2.polylines(out, pts, True, c, lw, cv2.LINE_AA)
    elif res.top:
        cv2.putText(out, f"{res.top['class']} {res.top['score']:.2f}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8 * lw,
                    (255, 255, 255), lw + 1, cv2.LINE_AA)
    return out


def _print_list(title: str, items: List[str]) -> None:
    if items:
        print(title)
        for t in items:
            print("  -", t)


def _summary(res: readers.Result) -> str:
    if res.kind == "classification":
        top = res.top or {}
        return f"{top.get('class')} ({top.get('score', 0):.0%})"
    parts = []
    for c in res.classes:
        if c in res.counts or c in res.class_areas:
            parts.append(f"{res.counts.get(c, 0)} × {c} ({res.class_areas.get(c, 0):,} px)")
    return ", ".join(parts) or "nothing found"


def cmd_check(args) -> int:
    src = Path(args.folder)
    tmp = None
    if src.is_file() and src.suffix.lower() == ".zip":
        tmp = tempfile.TemporaryDirectory(prefix="trellis-model-")
        try:
            folder = archive.extract(src, Path(tmp.name) / "model")
        except archive.ArchiveError as e:
            print(f"NOT READY: {e}")
            return 1
    else:
        folder = src
    try:
        model, rep = runtime.open_folder(folder)
        result = None
        differences = []
        if model is not None and runtime.load_session(model, rep):
            picture = Path(args.photo) if args.photo else (folder / rep.sample if rep.sample else None)
            if picture is None:
                rep.warnings.append("There is no sample.jpg: add a typical picture so people can see what the model does.")
            else:
                img = runtime.read_image(picture)
                if img is None:
                    rep.problems.append(f"{picture.name} could not be read as a picture.")
                else:
                    try:
                        model.run(img)                  # the first run loads and warms up
                        result = model.run(img)
                    except Exception as e:  # noqa: BLE001
                        rep.problems.append(f"The model did not run on {picture.name}: {e}")
                    if result is not None:
                        if rep.expected and not args.photo:
                            differences = runtime.compare_expected(result, rep.expected)
                        if args.write_expected:
                            runtime.write_json(folder / runtime.EXPECTED_FILE, runtime.expected_from(result))
                        if args.overlay:
                            cv2.imwrite(str(args.overlay), draw(img, result))
        ok = not rep.problems and not differences
        if args.json:
            print(json.dumps({"ok": ok, "report": rep.to_dict(), "result": result.to_dict() if result else None,
                              "differences": differences}, indent=2))
            return 0 if ok else 1
        m = rep.meta or {}
        print(f"Model folder: {folder}")
        if m.get("name"):
            print(f"  {m['name']} {m.get('version', '')}  ({m.get('id')}@{m.get('version')})")
            print(f"  reader {m.get('reader')}, task {m.get('task')}, run on {schema.RUN_ON_WORDS.get(m.get('run_on'), '?')}")
            print(f"  classes: {', '.join(m.get('classes', []))}")
            i = m.get("input", {})
            size = f"{i['size'][0]}×{i['size'][1]}" if i.get("size") else f"own size (longest side up to {i.get('max_side')})"
            print(f"  input: {size}, {i.get('resize')}, {i.get('channels')}, {i.get('scale')}"
                  + (f", mean {i['mean']} std {i['std']}" if i.get("mean") else ""))
            print(f"  licence: {m.get('licence') or 'not given'}; authors: {', '.join(m.get('authors', [])) or 'not given'}")
        if rep.size:
            print(f"  size: {rep.size / 1024 ** 2:.1f} MB" + (f", sha256 {rep.sha256}" if rep.sha256 else ""))
        _print_list("Worked out by the app:", rep.guessed)
        _print_list("Warnings:", rep.warnings)
        if result is not None:
            print(f"Result on {Path(args.photo).name if args.photo else rep.sample}: {_summary(result)}; "
                  f"{result.ms:.0f} ms per picture")
            if args.overlay:
                print(f"  drawn on the picture: {args.overlay}")
            if args.write_expected:
                print(f"  written as the expected result: {folder / runtime.EXPECTED_FILE}")
        if rep.expected and not args.photo and result is not None:
            print("Compared with sample_expected.json: " + ("as expected." if not differences else "DIFFERENT"))
            _print_list("", differences)
        _print_list("To fix:", rep.problems)
        print("READY to add to Trellis Cam." if ok else "NOT READY.")
        return 0 if ok else 1
    finally:
        if tmp is not None:
            tmp.cleanup()


def cmd_init(args) -> int:
    folder = Path(args.folder)
    onnx = folder / runtime.MODEL_FILE
    if not onnx.is_file():
        print(f"error: there is no {onnx}: export the model to ONNX and name it model.onnx", file=sys.stderr)
        return 2
    out = folder / runtime.META_FILE
    if out.exists() and not args.force:
        print(f"error: {out} exists already (use --force to write over it)", file=sys.stderr)
        return 2
    try:
        info = onnxfile.read(onnx)
    except (onnxfile.OnnxFormatError, OSError) as e:
        print(f"error: model.onnx cannot be read: {e}", file=sys.stderr)
        return 2
    reader = args.reader
    if not reader:
        reader, why = schema.guess_reader(info)
        if not reader:
            print(f"error: say which reader (--reader): {why}", file=sys.stderr)
            return 2
        print(f"reader {reader}: {why}")
    data = schema.skeleton(reader, args.classes or [], info, id=args.id, name=args.name, version=args.version,
                           run_on=args.run_on)
    runtime.write_json(out, data)
    print(f"wrote {out}")
    print("  input " + ", ".join(f"{t.name} {t.shape}" for t in info.inputs) + "; outputs "
          + ", ".join(f"{t.name} {t.shape}" for t in info.outputs))
    print("Now fill in name, description, authors, trained_on, licence and link, check the input settings "
          "(size, resize, mean and std), and run:")
    print(f"  python -m trellis_byom check {folder}")
    return 0


def cmd_run(args) -> int:
    model, rep = runtime.open_folder(Path(args.folder), hash_file=False)
    if model is None or not runtime.load_session(model, rep):
        _print_list("The model cannot be used:", rep.problems)
        return 1
    img = runtime.read_image(Path(args.picture))
    if img is None:
        print(f"error: {args.picture} could not be read as a picture", file=sys.stderr)
        return 2
    res = model.run(img)
    if args.overlay:
        cv2.imwrite(str(args.overlay), draw(img, res))
    if args.json:
        print(json.dumps(res.to_dict(), indent=2))
    else:
        print(f"{Path(args.picture).name}: {_summary(res)} ({res.ms:.0f} ms)")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m trellis_byom", description="Check and prepare your own models for Trellis Cam.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="check a model folder (or .zip) and run it on its sample picture")
    c.add_argument("folder")
    c.add_argument("--photo", help="run on this picture instead of sample.jpg")
    c.add_argument("--overlay", help="save the result drawn on the picture to this PNG")
    c.add_argument("--write-expected", action="store_true", help="save the result as sample_expected.json")
    c.add_argument("--json", action="store_true", help="print the report as JSON")
    i = sub.add_parser("init", help="write a model.json for a model.onnx")
    i.add_argument("folder")
    i.add_argument("--reader", choices=sorted(schema.READERS))
    i.add_argument("--classes", nargs="+", help="class names, in the order the model numbers them")
    i.add_argument("--id")
    i.add_argument("--name")
    i.add_argument("--version")
    i.add_argument("--run-on", choices=schema.RUN_ON, default="photos")
    i.add_argument("--force", action="store_true")
    r = sub.add_parser("run", help="run a model folder on one picture")
    r.add_argument("folder")
    r.add_argument("picture")
    r.add_argument("--overlay")
    r.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "run":
        return cmd_run(args)
    p.print_help()
    return 2
