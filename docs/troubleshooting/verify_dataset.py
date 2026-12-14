"""Check a copied Trellis Cam dataset against its captures.csv (TROUBLESHOOTING.md section 20.3).

usage:  python verify_dataset.py DATA_DIR [--interval SECONDS] [--decode] [--max-list N]

DATA_DIR is the folder that holds captures.csv and the YYYY-MM-DD day folders (the SD card's
trellis-data, or trellis-data/<camera_id> on the USB stick). Read-only: it never changes a file.
Standard library only; --decode also opens every JPEG with Pillow (slow, finds truncated files).
Exit code 0 = no problems, 1 = problems listed, 2 = usage error.
"""
import argparse
import csv
import json
import re
import statistics
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME_RE = re.compile(r"_(\d{8}T\d{6}Z)(?:_(\d+))?$")


def parse_utc(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            d = datetime.strptime(s, fmt)
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            pass
    return None


def read_csv(path):
    if not path.is_file():
        return None, None
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f)), None
    except Exception as e:  # noqa: BLE001 - reported, not fatal
        return None, str(e)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("--interval", type=float, help="capture interval in s (default: median of scheduled photos)")
    ap.add_argument("--decode", action="store_true", help="decode every JPEG with Pillow (slow)")
    ap.add_argument("--max-list", type=int, default=20, help="list at most N items per problem (default 20)")
    a = ap.parse_args(argv)
    root = a.data_dir
    if not root.is_dir():
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 2
    problems, notes = [], []

    def report(title, items):
        if items:
            problems.append(f"{title}: {len(items)}")
            for it in items[: a.max_list]:
                problems.append(f"    {it}")
            if len(items) > a.max_list:
                problems.append(f"    ... and {len(items) - a.max_list} more")

    # files on disk
    days = sorted(p for p in root.iterdir() if p.is_dir() and DAY_RE.match(p.name))
    jpgs = {f"{d.name}/{p.name}": p for d in days for p in d.glob("*.jpg")}
    jsons = {f"{d.name}/{p.name}": p for d in days for p in d.glob("*.json")}
    dngs = {f"{d.name}/{p.name}": p for d in days for p in d.glob("*.dng")}
    tmp = sorted(str(p.relative_to(root)) for p in root.rglob(".capture-tmp*")) + \
        sorted(str(p.relative_to(root)) for p in root.rglob("*.part"))
    notes.append(f"{len(days)} day folders, {len(jpgs)} JPEGs, {len(jsons)} sidecars, {len(dngs)} DNGs")

    # captures.csv
    rows, err = read_csv(root / "captures.csv")
    if err:
        report("captures.csv unreadable", [err])
        rows = []
    elif rows is None:
        report("captures.csv missing", [str(root / "captures.csv")])
        rows = []
    listed = Counter((r.get("file") or "").replace("\\", "/") for r in rows)
    for name in ("skipped.csv", "events.csv"):
        r2, e2 = read_csv(root / name)
        if e2:
            report(f"{name} unreadable", [e2])
        elif r2 is not None:
            notes.append(f"{name}: {len(r2)} rows")
    notes.append(f"captures.csv: {len(rows)} rows")

    report("rows in captures.csv whose JPEG is missing", sorted(f for f in listed if f and f not in jpgs))
    report("JPEGs not listed in captures.csv (moved from another medium? copied from elsewhere?)",
           sorted(f for f in jpgs if f not in listed))
    report("files listed more than once in captures.csv", sorted(f for f, n in listed.items() if n > 1))
    report("JPEGs without a sidecar (.json)", sorted(f for f in jpgs if f[:-4] + ".json" not in jsons))
    report("sidecars without a JPEG", sorted(f for f in jsons if f[:-5] + ".jpg" not in jpgs))
    report("zero-byte files", sorted(f for f, p in {**jpgs, **jsons, **dngs}.items() if p.stat().st_size == 0))
    report("DNGs under 20 MB (truncated?)", sorted(f for f, p in dngs.items() if 0 < p.stat().st_size < 20_000_000))
    report("leftover temporary files (interrupted capture or copy; safe to delete)", tmp)
    report("_2/_3 suffix files (clock went backwards: timestamps around them are suspect)",
           sorted(f for f in jpgs if NAME_RE.search(Path(f).stem) and NAME_RE.search(Path(f).stem).group(2)))

    bad_json = []
    for f, p in jsons.items():
        try:
            json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            bad_json.append(f"{f}: {e}")
    report("sidecars that are not valid JSON", sorted(bad_json))

    if a.decode:
        try:
            from PIL import Image
        except ImportError:
            print("error: --decode needs Pillow (pip install pillow)", file=sys.stderr)
            return 2
        bad = []
        for f, p in sorted(jpgs.items()):
            try:
                with Image.open(p) as im:
                    im.load()
            except Exception as e:  # noqa: BLE001
                bad.append(f"{f}: {e}")
        report("JPEGs that do not decode", bad)

    # timestamps
    ts = []
    for r in rows:
        t = parse_utc(r.get("timestamp_utc"))
        if t is None:
            report("rows with an unreadable timestamp_utc", [r.get("file")])
            continue
        ts.append((t, r))
    report("duplicate timestamp_utc values", sorted(k for k, n in Counter(r.get("timestamp_utc") for _, r in ts).items()
                                                    if n > 1))
    back = [f"{ts[i - 1][1].get('timestamp_utc')} -> {ts[i][1].get('timestamp_utc')} ({ts[i][1].get('file')})"
            for i in range(1, len(ts)) if ts[i][0] < ts[i - 1][0]]
    report("timestamps that go BACKWARDS in captures.csv (clock correction)", back)
    sched = sorted(t for t, r in ts if (r.get("trigger") or "schedule") == "schedule")
    diffs = [b - a2 for a2, b in zip(sched, sched[1:]) if b > a2]
    interval = a.interval or (statistics.median(diffs) if diffs else None)
    if interval:
        notes.append(f"interval used for gap detection: {interval:.0f} s")
        skipped, _ = read_csv(root / "skipped.csv")
        sk = sorted(t for t in (parse_utc(r.get("timestamp_utc")) for r in (skipped or [])) if t is not None)
        gaps, explained = [], []
        for a2, b in zip(sched, sched[1:]):
            if b - a2 > 1.5 * interval:
                n_sk = sum(1 for t in sk if a2 < t < b)
                missing = round((b - a2) / interval) - 1
                iso = datetime.fromtimestamp(a2, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                line = f"after {iso}: {(b - a2) / 60:.0f} min, ~{missing} slot(s) missing, {n_sk} in skipped.csv"
                (explained if n_sk >= missing else gaps).append(line)
        notes.append(f"gaps fully explained by skipped.csv rows (dark / no_storage): {len(explained)}")
        report("gaps NOT explained by skipped.csv (outside active hours, paused, service down, power cut?)", gaps)

    print("\n".join(notes))
    print("\n".join(problems) if problems else "no problems found")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
