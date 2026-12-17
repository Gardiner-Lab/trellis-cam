"""Dashboard tests for the calibration-support features: device events (events.csv), manual-shot
marking / scheduled-only renders, and the mm-per-pixel scale API.

    .venv/Scripts/python -m unittest discover -s tests -p "test_dashboard*.py"
"""
from __future__ import annotations

import csv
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

require_modules("cv2", "trellis_dashboard.app")  # desktop-only: skipped on the Pi

import make_synthetic  # noqa: E402
from trellis_dashboard.app import create_app  # noqa: E402
from trellis_dashboard.jobs import JobError, build_render_args  # noqa: E402
from trellis_dashboard.library import read_events  # noqa: E402

SIZE = (320, 180)
EVENT_HEADER = ["timestamp_utc", "timestamp_local", "event", "details"]


def write_events(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(EVENT_HEADER)
        for r in rows:
            w.writerow(r)


class DashboardCalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_dash_cal_"))
        cls.lib = cls.tmp / "library"
        # dataset with triggers (frames 3 and 7 manual) and an events.csv at the root
        cls.a = cls.lib / "camA"
        make_synthetic.generate(cls.a, 12, SIZE, seed=11)
        for k, p in enumerate(sorted(cls.a.glob("2026-*/*.json"))):
            side = json.loads(p.read_text(encoding="utf-8"))
            side["trigger"] = "manual" if k in (3, 7) else "schedule"
            side["resolution"] = list(SIZE)
            p.write_text(json.dumps(side), encoding="utf-8")
        write_events(cls.a / "events.csv", [
            ["2026-12-01T08:25:00Z", "2026-12-01T09:25:00+01:00", "calibrate",
             json.dumps({"parts": ["focus"], "settled": True, "changes": {"camera.focus.mode": ["auto", "manual"]}})],
            ["2026-12-01T08:05:00Z", "2026-12-01T09:05:00+01:00", "service_start", "{}"],
            ["garbage", "", "x", "{}"],
            ["2026-12-01T09:00:00Z", "", "config_change", "not json"],
        ])
        # dataset unpacked from a day ZIP: logs live in _meta/
        cls.b = cls.lib / "camB"
        make_synthetic.generate(cls.b, 6, SIZE, seed=12)
        write_events(cls.b / "_meta" / "events.csv", [
            ["2026-12-01T08:15:00Z", "2026-12-01T09:15:00+01:00", "schedule_paused", "{}"]])
        (cls.tmp / "secret.txt").write_text("outside", encoding="utf-8")
        cls.app = create_app(cls.lib, warm=False)
        cls.app.testing = True
        cls.client = cls.app.test_client()
        cls.ids = {d["name"]: d["id"] for d in cls.client.get("/api/library").get_json()["datasets"]}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- events & triggers ----------------------------------------------------------------------

    def test_read_events(self):
        ev = read_events(self.a / "events.csv")
        self.assertEqual([e["event"] for e in ev], ["service_start", "calibrate", "config_change"])  # sorted, bad row dropped
        self.assertEqual(ev[1]["details"]["parts"], ["focus"])
        self.assertEqual(ev[2]["details"], "not json")
        self.assertEqual(read_events(self.tmp / "missing.csv"), [])

    def test_frames_payload_has_events_and_triggers(self):
        d = self.client.get(f"/api/ds/{self.ids['camA']}/frames").get_json()
        self.assertEqual(len(d["trigger"]), d["n"])
        self.assertEqual([i for i, t in enumerate(d["trigger"]) if t == "manual"], [3, 7])
        self.assertEqual(len(d["events"]), 3)
        self.assertEqual(d["events"][1]["event"], "calibrate")
        self.assertIsInstance(d["events"][1]["t"], float)
        self.assertEqual(self.client.get(f"/api/ds/{self.ids['camA']}/events").get_json()["events"][0]["event"],
                         "service_start")
        summary = {x["name"]: x for x in self.client.get("/api/library").get_json()["datasets"]}
        self.assertEqual(summary["camA"]["n_manual"], 2)
        self.assertEqual(summary["camA"]["n_events"], 3)

    def test_events_from_meta_folder(self):
        d = self.client.get(f"/api/ds/{self.ids['camB']}/frames").get_json()
        self.assertEqual([e["event"] for e in d["events"]], ["schedule_paused"])
        det = self.client.get(f"/api/ds/{self.ids['camB']}").get_json()
        self.assertEqual(det["logs"]["events.csv"], "_meta/events.csv")
        with self.client.get(f"/api/ds/{self.ids['camB']}/file?path=_meta/events.csv") as r:
            self.assertEqual(r.status_code, 200)

    def test_render_args_triggers(self):
        args, p = build_render_args({"triggers": "schedule"})
        self.assertIn("--triggers", args)
        self.assertEqual(args[args.index("--triggers") + 1], "schedule")
        self.assertEqual(p["triggers"], "schedule")
        args, p = build_render_args({"triggers": ["schedule", "manual"]})
        self.assertEqual(args[args.index("--triggers") + 1], "schedule,manual")
        args, p = build_render_args({"triggers": ""})
        self.assertNotIn("--triggers", args)
        for bad in ("schedule; rm -rf /", "a b", "-x", ","):
            with self.assertRaises(JobError):
                build_render_args({"triggers": bad})

    # -- scale ----------------------------------------------------------------------------------

    def test_scale_crud(self):
        ds_id = self.ids["camA"]
        url = f"/api/ds/{ds_id}/scale"
        self.assertIsNone(self.client.get(url).get_json()["scale"])
        self.assertEqual(self.client.delete(url).status_code, 404)
        r = self.client.put(url, json={"points": [[10, 20], [110, 20]], "length_mm": 50, "frame": 2, "note": "ruler"})
        self.assertEqual(r.status_code, 200, r.data)
        sc = r.get_json()["scale"]
        self.assertAlmostEqual(sc["mm_per_px"], 0.5)
        self.assertAlmostEqual(sc["px_per_mm"], 2.0)
        self.assertEqual(sc["length_px"], 100)
        self.assertEqual(sc["frame"], 2)
        self.assertTrue(sc["file"].endswith(".jpg"))
        self.assertEqual(sc["image_size"], list(SIZE))
        self.assertEqual(sc["note"], "ruler")
        self.assertRegex(sc["frame_timestamp_utc"], r"Z$")
        stored = json.loads((self.a / "scale.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(stored["mm_per_px"], 0.5)
        self.assertAlmostEqual(self.client.get(url).get_json()["scale"]["mm_per_px"], 0.5)
        self.assertAlmostEqual(self.client.get(f"/api/ds/{ds_id}").get_json()["scale"]["mm_per_px"], 0.5)
        self.assertEqual(self.client.delete(url).status_code, 200)
        self.assertFalse((self.a / "scale.json").exists())

    def test_scale_validation_and_guards(self):
        url = f"/api/ds/{self.ids['camB']}/scale"
        bad = [
            {"points": [[0, 0]], "length_mm": 10},
            {"points": [[0, 0], [1, 1], [2, 2]], "length_mm": 10},
            {"points": [[0, 0], ["a", 1]], "length_mm": 10},
            {"points": [[0, 0], [-5, 100]], "length_mm": 10},
            {"points": [[0, 0], [100, 0]], "length_mm": 0},
            {"points": [[0, 0], [100, 0]], "length_mm": "ten"},
            {"points": [[0, 0], [2, 2]], "length_mm": 10},  # too close
            {"points": [[0, 0], [1000, 0]], "length_mm": 10, "frame": 0},  # outside the 320 px wide image
            {"points": [[0, 0], [100, 0]], "length_mm": 10, "frame": 99},
            {"points": [[0, 0], [100, 0]], "length_mm": 10, "note": "x" * 600},
        ]
        for b in bad:
            with self.subTest(b=b):
                self.assertEqual(self.client.put(url, json=b).status_code, 400)
        self.assertFalse((self.b / "scale.json").exists())
        ok = {"points": [[0, 0], [100, 0]], "length_mm": 10}
        r = self.client.put(url, json=ok, headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        r = self.client.put(url, data="points=1", content_type="application/x-www-form-urlencoded")
        self.assertEqual(r.status_code, 415)
        self.assertEqual(self.client.get(url, headers={"Host": "evil.example"}).status_code, 403)
        self.assertEqual(self.client.put("/api/ds/0123456789/scale", json=ok).status_code, 404)
        self.assertEqual(self.client.put(url, json=ok).status_code, 200)  # no frame: plain points
        self.client.delete(url)

    def test_static_ui_has_new_features(self):
        with self.client.get("/static/app.js") as r:
            js = r.data.decode("utf-8")
        for needle in ("Measure scale", "Measure distance", "/scale`", "Scheduled photos only", "--event", "isManual"):
            self.assertIn(needle, js)


if __name__ == "__main__":
    unittest.main()
