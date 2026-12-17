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
from datetime import time
from pathlib import Path

from _optional import require_modules  # noqa: E402

require_modules("cv2", "trellis_render.cli")  # desktop-only: skipped on the Pi

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_render import cli  # noqa: E402
from trellis_render.deflicker import compute_gains  # noqa: E402
from trellis_render.frames import apply_filters, discover, in_hours, parse_hours, parse_triggers  # noqa: E402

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
        for jpg in sorted(self.data.glob("2026-*/*.jpg"))[:6]:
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
            sides = sorted(Path(d).glob("2026-*/*.json"))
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


if __name__ == "__main__":
    unittest.main()
