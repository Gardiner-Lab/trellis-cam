"""End-to-end and unit tests for the desktop renderer (unittest; run from the repo root):

    .venv/Scripts/python -m unittest discover -s tests -p "test_render*.py"
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import shutil
import sys
import tempfile
import unittest
import os
from datetime import date, time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_render import cli  # noqa: E402
from trellis_render.deflicker import compute_gains  # noqa: E402
from trellis_render import frames as frames_mod  # noqa: E402
from trellis_render.frames import (apply_filters, discover, in_hours, local_days, parse_capture_name,  # noqa: E402
                                   parse_hours, parse_triggers, parse_tz, resolve_input)

COUNT, DARK = 30, 2


def run_cli(*argv) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return cli.main([str(a) for a in argv])


def luma(img: np.ndarray) -> float:
    return float(np.mean(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)))


def frame_count(path: Path) -> int:
    import imageio_ffmpeg
    return imageio_ffmpeg.count_frames_and_secs(str(path))[0]


class RenderEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_test_"))
        cls.data = cls.tmp / "data"
        cls.params = make_synthetic.generate(cls.data, COUNT, (960, 540), dark=DARK, seed=7)
        cls.out = cls.tmp / "out.mp4"
        cls.report = cls.tmp / "frames.csv"
        cls.frames_dir = cls.tmp / "frames"
        cls.rc = run_cli(cls.data, "-o", cls.out, "--size", "640x360", "--report", cls.report,
                         "--save-frames", cls.frames_dir, "--overlay")
        with open(cls.report, newline="", encoding="utf-8") as fh:
            cls.rows = list(csv.DictReader(fh))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_video_written(self):
        self.assertEqual(self.rc, 0)
        self.assertTrue(self.out.is_file())
        self.assertGreater(self.out.stat().st_size, 1000)
        self.assertEqual(frame_count(self.out), COUNT - DARK)

    def test_report_and_filtering(self):
        self.assertEqual(len(self.rows), COUNT)  # .thumbs ignored
        self.assertTrue(all(not r["file"].startswith(".") for r in self.rows))
        self.assertEqual(sum(r["status"] == "dropped:dark" for r in self.rows), DARK)
        self.assertTrue(all(r["ts_source"] == "sidecar" for r in self.rows))

    def test_translation_recovered(self):
        p0 = self.params[0]["synthetic"]
        errs = []
        for r, p in zip(self.rows, self.params):
            if r["status"] != "kept":
                continue
            exp = np.array([p["synthetic"]["dx"] - p0["dx"], p["synthetic"]["dy"] - p0["dy"]])
            errs.append(np.abs(np.array([float(r["dx"]), float(r["dy"])]) - exp))
            self.assertLess(abs(float(r["angle_deg"])), 0.1)
        errs = np.array(errs)
        self.assertLess(errs.max(), 1.0, f"max translation error {errs.max():.3f}px")
        self.assertLess(errs.mean(), 0.3)

    def test_deflicker_reduces_luma_variance(self):
        kept = [r for r in self.rows if r["status"] == "kept"]
        raw = np.array([float(r["luma"]) for r in kept])
        out = np.array([luma(cv2.imread(str(p))) for p in sorted(self.frames_dir.glob("*.png"))])
        self.assertEqual(len(out), len(raw))
        # frame-to-frame jumps (flicker) should shrink a lot; slow growth trend is kept
        self.assertLess(np.std(np.diff(out)), 0.35 * np.std(np.diff(raw)))
        self.assertLess(np.std(out), 0.5 * np.std(raw))

    def test_interpolate_and_h265(self):
        out = self.tmp / "interp.mp4"
        rc = run_cli(self.data, "-o", out, "--size", "320x180", "--interpolate", "2", "--fps", "24",
                     "--codec", "h265", "--hours", "09:00-12:00")
        self.assertEqual(rc, 0)
        # 18 frames in 09:00-12:00 local, fed at 12 fps, minterpolated to 24 fps -> ~2x frames
        # (minterpolate may drop a couple of trailing frames)
        self.assertGreaterEqual(frame_count(out), 2 * 18 - 4)

    def test_plain_folder_without_sidecars(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        for jpg in sorted(self.data.glob("*_2026????T??????Z.jpg"))[:6]:
            shutil.copy(jpg, plain / jpg.name.replace("synthcam_", "IMG_"))
        frames = discover(plain)
        self.assertEqual(len(frames), 6)
        self.assertTrue(all(f.ts_source == "filename" for f in frames))
        self.assertEqual(frames[0].ts_utc.strftime("%H%M"), "0800")
        out = self.tmp / "plain.mp4"
        self.assertEqual(run_cli(plain, "-o", out, "--size", "320x180", "--deflicker", "flat"), 0)
        self.assertGreater(out.stat().st_size, 0)


class Units(unittest.TestCase):
    def test_hours_wrap(self):
        s, e = parse_hours("22:00-06:00")
        self.assertTrue(in_hours(time(23, 30), s, e))
        self.assertTrue(in_hours(time(0, 0), s, e))
        self.assertTrue(in_hours(time(5, 59), s, e))
        self.assertFalse(in_hours(time(6, 0), s, e))
        self.assertFalse(in_hours(time(12, 0), s, e))
        self.assertTrue(in_hours(time(22, 0), s, e))
        s, e = parse_hours("07:00-21:00")
        self.assertTrue(in_hours(time(7, 0), s, e))
        self.assertFalse(in_hours(time(21, 0), s, e))
        self.assertFalse(in_hours(time(3, 0), s, e))

    def test_filters_on_synthetic_layout(self):
        with tempfile.TemporaryDirectory() as d:
            make_synthetic.generate(Path(d), 12, (160, 90))  # 09:00..10:50 local (+01:00)
            frames = discover(Path(d))
            kept = apply_filters(frames, hours=parse_hours("10:00-09:30"), every=2)  # wraps midnight
            self.assertEqual([f.ts_local.strftime("%H:%M") for f in kept],
                             ["09:00", "09:20", "10:10", "10:30", "10:50"])
            sidecar = json.loads(frames[0].path.with_suffix(".json").read_text())
            self.assertEqual(frames[0].ts_local.isoformat(), sidecar["timestamp_local"])

    def test_trigger_filter(self):
        with tempfile.TemporaryDirectory() as d:
            make_synthetic.generate(Path(d), 10, (160, 90))
            sides = sorted(Path(d).glob("*_2026????T??????Z.json"))
            for k, sp in enumerate(sides):
                side = json.loads(sp.read_text(encoding="utf-8"))
                if k == 9:
                    continue  # no trigger recorded (e.g. older firmware) -> always kept
                side["trigger"] = "manual" if k in (2, 5) else "schedule"
                sp.write_text(json.dumps(side), encoding="utf-8")
            frames = discover(Path(d))
            self.assertEqual([f.trigger for f in frames][:3], ["schedule", "schedule", "manual"])
            self.assertIsNone(frames[9].trigger)
            kept = apply_filters(frames, triggers=parse_triggers("schedule"))
            self.assertEqual(len(kept), 8)
            self.assertEqual([i for i, f in enumerate(frames) if f.status == "dropped:trigger"], [2, 5])
            kept = apply_filters(discover(Path(d)), every=2, triggers=("schedule",))  # every counts kept frames only
            self.assertEqual(len(kept), 4)
            # default: all triggers
            self.assertEqual(len(apply_filters(discover(Path(d)))), 10)
            # CLI: dry run report shows the drop reason and the trigger column
            report = Path(d) / "r.csv"
            self.assertEqual(run_cli(d, "--dry-run", "--triggers", "schedule", "--report", report), 0)
            with open(report, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["status"] for r in rows].count("dropped:trigger"), 2)
            self.assertEqual(rows[2]["trigger"], "manual")
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.build_parser().parse_args([d, "--triggers", "sched ule"])
            with self.assertRaises(ValueError):
                parse_triggers(",")

    def test_gains(self):
        means = np.array([[100, 100, 100], [50, 50, 50], [100, 100, 100], [400, 10, 100]], float)
        g = compute_gains(means, "flat")
        self.assertTrue(np.all(g >= 0.5) and np.all(g <= 2.0))
        # medians: b=100, g=75, r=100
        np.testing.assert_allclose(g[1], [2, 1.5, 2])
        np.testing.assert_allclose(g[3], [0.5, 2, 1])  # clipped
        np.testing.assert_allclose(compute_gains(means, "off"), np.ones((4, 3)))
        self.assertEqual(compute_gains(means, "smooth", 3).shape, (4, 3))


class Layouts(unittest.TestCase):
    """Flat (current firmware), legacy YYYY-MM-DD/ day folders and a mix of both; non-frame folders."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis_layout_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        frames_mod.set_default_tz(None)

    def gen(self, layout, count=12):
        d = self.tmp / layout
        make_synthetic.generate(d, count, (160, 90), layout=layout)  # 09:00.. local (+01:00), 10 min apart
        return d

    def add_non_frames(self, d: Path) -> None:
        """What the camera / tools put next to the frames: never frames themselves."""
        first = sorted(d.glob("*_2026????T??????Z.jpg")) or sorted(d.glob("2026-*/*.jpg"))
        src = first[0]
        for sub in ("pots/A1", "pots/B2", "timelapse", "segments", "_calibration/20261201T070000Z_x",
                    "_analysis/segment/overlays", "renders", ".thumbs"):
            (d / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy(src, d / sub / src.name)  # same capture-style name: must still be ignored
            shutil.copy(src.with_suffix(".json"), d / sub / (src.stem + ".json"))
        (d / "timelapse" / "timelapse_20261201.mp4").write_bytes(b"\x00")
        shutil.copy(src, d / "IMG_1234.jpg")              # not a capture file name
        shutil.copy(src, d / "notes.png")
        (d / src.with_suffix(".dng").name).write_bytes(b"II*\x00")  # RAW beside the JPEG

    def check(self, d: Path, count=12):
        frames = discover(d)
        self.assertEqual(len(frames), count)
        self.assertEqual([f.ts_utc for f in frames], sorted(f.ts_utc for f in frames))
        self.assertTrue(all(parse_capture_name(f.path.name) for f in frames))
        self.assertFalse(any(f.rel.split("/")[0] in ("pots", "timelapse", "segments", "_calibration",
                                                     "_analysis", "renders", ".thumbs") for f in frames))
        self.assertTrue(all(f.camera_id == "synthcam" for f in frames))
        self.assertEqual(frames[0].ts_local.strftime("%Y-%m-%d %H:%M"), "2026-12-01 09:00")
        return frames

    def test_flat(self):
        d = self.gen("flat")
        self.assertFalse([p for p in d.iterdir() if p.is_dir() and not p.name.startswith(".")])
        self.add_non_frames(d)
        frames = self.check(d)
        self.assertTrue(all("/" not in f.rel for f in frames))

    def test_legacy_days(self):
        d = self.gen("days")
        self.add_non_frames(d)
        frames = self.check(d)
        self.assertTrue(all(f.rel.startswith("2026-12-01/") for f in frames))

    def test_mixed(self):
        d = self.gen("mixed")
        self.add_non_frames(d)
        frames = self.check(d)
        self.assertEqual(sum("/" in f.rel for f in frames), 6)  # first half in day folders, the rest flat
        self.assertEqual([("/" in f.rel) for f in frames], [True] * 6 + [False] * 6)  # one time order

    def test_collision_suffix_sorted_after_original(self):
        d = self.gen("flat", 3)
        src = sorted(d.glob("*.jpg"))[1]
        dup = d / (src.stem + "_1.jpg")  # clock went backwards: same second, _1
        shutil.copy(src, dup)
        shutil.copy(src.with_suffix(".json"), dup.with_suffix(".json"))
        self.assertEqual(parse_capture_name(dup.name)[2], 1)
        names = [f.path.name for f in discover(d)]
        self.assertEqual(names.index(dup.name), names.index(src.name) + 1)

    def test_local_date_from_sidecar_not_folder(self):
        d = self.tmp / "tz"
        (d / "2026-12-01").mkdir(parents=True)  # a misleading day folder name
        stem = "cam_20261201T233000Z"            # 23:30 UTC = 00:30 on 2 Dec at +01:00
        shutil.copy(sorted(self.gen("flat", 1).glob("*.jpg"))[0], d / "2026-12-01" / f"{stem}.jpg")
        side = d / "2026-12-01" / f"{stem}.json"
        side.write_text(json.dumps({"timestamp_utc": "2026-12-01T23:30:00Z",
                                    "timestamp_local": "2026-12-02T00:30:00+01:00"}), encoding="utf-8")
        self.assertEqual(discover(d)[0].local_date, date(2026, 12, 2))
        # no timestamp_local: the sidecar's IANA time zone / UTC offset
        side.write_text(json.dumps({"timestamp_utc": "2026-12-01T23:30:00Z", "timezone": "Europe/Berlin"}),
                        encoding="utf-8")
        self.assertEqual(discover(d)[0].local_date, date(2026, 12, 2))
        side.write_text(json.dumps({"timestamp_utc": "2026-12-01T23:30:00Z", "utc_offset": "-05:00"}),
                        encoding="utf-8")
        self.assertEqual(discover(d)[0].ts_local.strftime("%Y-%m-%d %H:%M"), "2026-12-01 18:30")
        # no local time at all: the configured zone (argument, set_default_tz, TRELLIS_TZ)
        side.unlink()
        self.assertEqual(discover(d, tz="+02:00")[0].local_date, date(2026, 12, 2))
        self.assertEqual(discover(d, tz="UTC")[0].local_date, date(2026, 12, 1))
        frames_mod.set_default_tz("Asia/Tokyo")
        self.assertEqual(discover(d)[0].ts_local.strftime("%Y-%m-%d %H:%M"), "2026-12-02 08:30")
        frames_mod.set_default_tz(None)
        old = os.environ.get(frames_mod.TZ_ENV)
        os.environ[frames_mod.TZ_ENV] = "America/New_York"
        try:
            self.assertEqual(discover(d)[0].local_date, date(2026, 12, 1))
        finally:
            if old is None:
                os.environ.pop(frames_mod.TZ_ENV, None)
            else:
                os.environ[frames_mod.TZ_ENV] = old
        with self.assertRaises(ValueError):
            parse_tz("Not/AZone")

    def test_local_days_and_date_filter(self):
        d = self.tmp / "days3"
        make_synthetic.generate(d, 3, (160, 90))
        src = sorted(d.glob("*.jpg"))
        # move the frames to three local days (sidecar local time decides, not the folder)
        for k, jpg in enumerate(src):
            side = json.loads(jpg.with_suffix(".json").read_text(encoding="utf-8"))
            side["timestamp_utc"] = f"2026-12-0{k + 1}T08:00:00Z"
            side["timestamp_local"] = f"2026-12-0{k + 1}T09:00:00+01:00"
            new = d / f"synthcam_2026120{k + 1}T080000Z.jpg"
            jpg.rename(new)
            jpg.with_suffix(".json").unlink()
            new.with_suffix(".json").write_text(json.dumps(side), encoding="utf-8")
        frames = discover(d)
        self.assertEqual([x["date"] for x in local_days(frames)], ["2026-12-01", "2026-12-02", "2026-12-03"])
        kept = apply_filters(frames, date(2026, 12, 2), date(2026, 12, 3))
        self.assertEqual([f.local_date.day for f in kept], [2, 3])
        # CLI: --date, and the old DATA/YYYY-MM-DD argument on a flat folder
        self.assertEqual(resolve_input(d / "2026-12-02"), (d, date(2026, 12, 2)))
        self.assertEqual(resolve_input(d), (d, None))
        for argv in (["--date", "2026-12-02"], [], ["--start", "2026-12-02", "--end", "2026-12-02"]):
            report = self.tmp / "r.csv"
            target = d / "2026-12-02" if not argv else d
            self.assertEqual(run_cli(target, "--dry-run", "--report", report, *argv), 0, argv)
            with open(report, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["status"] for r in rows], ["dropped:date", "kept", "dropped:date"], argv)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run_cli(d / "2026-12-02", "--dry-run", "--date", "2026-12-03"), 2)
        # a legacy day folder that exists is still read as it is
        legacy = self.gen("days", 2)
        day = next(p for p in legacy.iterdir() if p.is_dir() and p.name.startswith("2026-"))
        self.assertEqual(resolve_input(day), (day, None))
        self.assertEqual(len(discover(day)), 2)


if __name__ == "__main__":
    unittest.main()
