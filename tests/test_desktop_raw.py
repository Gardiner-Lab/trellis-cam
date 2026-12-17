"""Desktop side of RAW (DNG) files and frame averaging: the renderer must ignore .dng files,
the dashboard shows AveragedFrames and a RAW indicator/link.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_desktop_raw*.py"
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

from _optional import require_modules  # noqa: E402

require_modules("cv2", "trellis_dashboard.app", "trellis_render.frames")  # desktop-only: skipped on the Pi

import make_synthetic  # noqa: E402
from trellis_dashboard.app import create_app  # noqa: E402
from trellis_render.frames import apply_filters, discover  # noqa: E402

SIZE = (320, 180)


def add_raw(data_dir: Path, every: int = 2, averaged: int = 4) -> list:
    """Device-style RAW files + averaging metadata on every ``every``-th frame. Returns DNG paths."""
    dngs = []
    for k, jpg in enumerate(sorted(data_dir.glob("2026-*/*.jpg"))):
        side_p = jpg.with_suffix(".json")
        side = json.loads(side_p.read_text(encoding="utf-8"))
        side["metadata"] = {"ExposureTime": 10000, "AnalogueGain": 1.0, "AveragedFrames": averaged,
                            "AveragingSpanS": 0.42}
        side["raw_file"] = None
        if k % every == 0:
            dng = jpg.with_suffix(".dng")
            dng.write_bytes(b"II*\x00" + b"\x00" * 1000)  # TIFF-ish header; content irrelevant here
            side["raw_file"] = dng.name
            dngs.append(dng)
        side_p.write_text(json.dumps(side), encoding="utf-8")
    return dngs


class RendererIgnoresDng(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis_dng_"))
        make_synthetic.generate(self.tmp, 6, SIZE, seed=2)
        self.dngs = add_raw(self.tmp)
        # an orphan DNG without a JPEG, and an upper-case extension
        (self.tmp / "2026-12-01" / "trellis-test_20261201T235900Z.DNG").write_bytes(b"II*\x00")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_discover_skips_dng(self):
        frames = discover(self.tmp)
        self.assertEqual(len(frames), 6)
        self.assertTrue(all(f.path.suffix.lower() == ".jpg" for f in frames))
        self.assertTrue(all(f.ts_source == "sidecar" for f in frames))
        self.assertEqual(len(apply_filters(frames)), 6)
        self.assertEqual(len(self.dngs), 3)


class DashboardRaw(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_dash_dng_"))
        cls.lib = cls.tmp / "library"
        cls.ds = cls.lib / "camRaw"
        make_synthetic.generate(cls.ds, 6, SIZE, seed=7)
        cls.dngs = add_raw(cls.ds)
        cls.plain = cls.lib / "camPlain"
        make_synthetic.generate(cls.plain, 4, SIZE, seed=8)
        cls.app = create_app(cls.lib, warm=False)
        cls.app.testing = True
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def datasets(self):
        return {d["name"]: d for d in self.client.get("/api/library").get_json()["datasets"]}

    def test_summary_counts(self):
        ds = self.datasets()
        self.assertEqual(ds["camRaw"]["count"], 6)  # DNGs are not frames
        self.assertEqual(ds["camRaw"]["n_raw"], 3)
        self.assertEqual(ds["camRaw"]["n_averaged"], 6)
        self.assertEqual(ds["camPlain"]["n_raw"], 0)
        self.assertEqual(ds["camPlain"]["n_averaged"], 0)

    def test_frame_metadata_has_raw_link_and_averaging(self):
        ds_id = self.datasets()["camRaw"]["id"]
        m = self.client.get(f"/api/ds/{ds_id}/frame/0").get_json()
        self.assertEqual(m["averaged_frames"], 4)
        self.assertTrue(m["raw"].endswith(".dng"))
        self.assertEqual(m["raw_size_bytes"], 1004)
        self.assertEqual(m["sidecar"]["raw_file"], Path(m["raw"]).name)
        r = self.client.get(f"/api/ds/{ds_id}/file", query_string={"path": m["raw"], "download": "1"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data[:4], b"II*\x00")
        self.assertIn("attachment", r.headers["Content-Disposition"])
        r.close()
        m1 = self.client.get(f"/api/ds/{ds_id}/frame/1").get_json()
        self.assertIsNone(m1["raw"])
        self.assertIsNone(m1["raw_size_bytes"])

    def test_missing_or_unsafe_raw_file_is_ignored(self):
        ds_id = self.datasets()["camRaw"]["id"]
        frames = sorted(self.ds.glob("2026-*/*.jpg"))
        side_p = frames[2].with_suffix(".json")
        side = json.loads(side_p.read_text(encoding="utf-8"))
        orig = dict(side)
        try:
            for bad in ("../../secret.dng", "nothere.dng", "x.jpg"):
                side["raw_file"] = bad
                side_p.write_text(json.dumps(side), encoding="utf-8")
                self.client.get(f"/api/ds/{ds_id}?refresh=1")
                m = self.client.get(f"/api/ds/{ds_id}/frame/2").get_json()
                self.assertIsNone(m["raw"], bad)
        finally:
            side_p.write_text(json.dumps(orig), encoding="utf-8")
            self.client.get(f"/api/ds/{ds_id}?refresh=1")

    def test_averaged_frames_series(self):
        ds_id = self.datasets()["camRaw"]["id"]
        data = self.client.get(f"/api/ds/{ds_id}/frames").get_json()
        series = {s["key"]: s for s in data["series"]}
        self.assertEqual(series["averaged_frames"]["values"], [4.0] * 6)

    def test_ui_shows_indicators(self):
        js = (HERE.parent / "desktop" / "trellis_dashboard" / "static" / "app.js").read_text(encoding="utf-8")
        for needle in ("Averaged frames", "n_raw", "m.raw", "RAW"):
            self.assertIn(needle, js)


if __name__ == "__main__":
    unittest.main()
