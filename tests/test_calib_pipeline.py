"""End to end: a synthetic /calibrate session inside a dataset -> python -m trellis_calib ->
profile / apply / validity, and the renderer + dashboard integration (calibration shots never
become frames; --calibration flags; /calib/ page and API).

    .venv/Scripts/python -m unittest discover -s tests -p "test_calib_pipeline.py"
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
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_calib import apply, check_validity, load_profile, synth  # noqa: E402
from trellis_calib.cli import main as calib_main  # noqa: E402
from trellis_calib.profile import frame_covered, read_events  # noqa: E402
from trellis_render import cli as render_cli  # noqa: E402
from trellis_render.frames import discover  # noqa: E402

SID = "20261201T070000Z"
SIZE = (1280, 720)


def write_events(path: Path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["timestamp_utc", "timestamp_local", "event", "details"])
        for t, ev, det in rows:
            w.writerow([t, t, ev, json.dumps(det)])


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = fn(*a, **k)
    return rc, out.getvalue()


class TestPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_calib_pipe_"))
        cls.lib = cls.tmp / "lib"
        cls.ds = cls.lib / "traycam"
        make_synthetic.generate(cls.ds, 8, SIZE, seed=5)
        # frames report the lens position they were taken at: the last two after a refocus
        sides = sorted(p for p in cls.ds.glob("*_2026????T??????Z.json"))
        for i, js in enumerate(sides):
            side = json.loads(js.read_text(encoding="utf-8"))
            side["metadata"] = {"LensPosition": 2.5 if i < len(sides) - 2 else 2.9}
            js.write_text(json.dumps(side), encoding="utf-8")
        cls.refocused = [f"{js.stem}.jpg" for js in sides[-2:]]  # flat layout: names at the top level
        cls.sdir, cls.truth = synth.make_session(cls.ds, size=SIZE, n_boards=10, session_id=SID)
        # a stray calibration shot among the frames (e.g. copied by hand): must not be a frame either
        stray = cls.ds / "traycam_20261201T081500Z.jpg"
        shutil.copy(next(cls.sdir.glob("colour_01_*.jpg")), stray)
        stray.with_suffix(".json").write_text(json.dumps({"trigger": "calibration", "calib_step": "colour",
                                                          "timestamp_utc": "2026-12-01T08:15:00Z"}), encoding="utf-8")
        cls.rc, cls.out = quiet(calib_main, [str(cls.sdir)])
        cls.prof = load_profile(cls.ds)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- computation --------------------------------------------------------------------------
    def test_profile_written(self):
        self.assertEqual(self.rc, 0, self.out)
        for name in ("calibration_profile.json", "calibration_profile.npz", "report.html"):
            self.assertTrue((self.sdir / name).is_file(), name)
        d = self.prof.data
        self.assertEqual(d["steps"], {"distortion": "pass", "scale": "pass", "colour": "pass", "flat_field": "pass",
                                      "reference": "skipped"})
        self.assertEqual(d["camera_id"], "simcam")
        self.assertEqual(d["resolution"], list(SIZE))
        self.assertEqual(d["distortion"]["model"], "fisheye")
        self.assertLess(d["distortion"]["rms_px"], 0.3)
        html = (self.sdir / "report.html").read_text(encoding="utf-8")
        self.assertGreaterEqual(html.count("data:image/jpeg;base64,"), 6)

    def test_scale_matches_truth(self):
        P = np.array(self.prof.data["distortion"]["new_camera_matrix"])
        k = P[0, 0] / self.truth["K"][0, 0]  # undistorted image magnification vs the pinhole truth
        canopy, soil = self.truth["scale_ppm_pinhole"][1] * k, self.truth["scale_ppm_pinhole"][0] * k
        err = abs(self.prof.px_per_mm() / canopy - 1)
        print(f"\n  [pipeline] px/mm {self.prof.px_per_mm():.4f} vs truth {canopy:.4f} ({err:.3%}); "
              f"dE {self.prof.data['colour']['delta_e_before']['mean']:.2f} -> "
              f"{self.prof.data['colour']['delta_e_after']['mean']:.2f}")
        self.assertLess(err, 0.005)
        self.assertAlmostEqual(self.prof.px_per_mm(height_mm=0.0) / soil, 1.0, delta=0.005)
        self.assertAlmostEqual(self.prof.mm2_per_px2(), (1 / self.prof.px_per_mm()) ** 2)
        self.assertAlmostEqual(self.prof.px_per_mm(size=(640, 360)), self.prof.px_per_mm() / 2)
        hm = self.prof.data["scale"]["height_model"]
        self.assertTrue(hm["valid"])

    def test_colour_and_flat(self):
        col = self.prof.data["colour"]
        self.assertLess(col["delta_e_after"]["mean"], 2.5)
        self.assertLess(col["delta_e_after"]["mean"], col["delta_e_before"]["mean"] / 3)
        self.assertTrue(col["flat_field_applied"])
        ff = self.prof.data["flat_field"]
        self.assertLess(ff["nonuniformity_after"], 0.01)
        self.assertEqual(self.prof.arrays["flat_gain"].dtype, np.float16)

    def test_apply(self):
        flat = cv2.imread(str(next(self.sdir.glob("flat_01_*.jpg"))))
        out = apply(flat, self.prof, steps=("flat_field",))
        self.assertEqual(out.shape, flat.shape)
        g_in, g_out = flat[..., 1].astype(float), out[..., 1].astype(float)
        self.assertLess(g_out.std() / g_out.mean(), 0.5 * g_in.std() / g_in.mean())
        allsteps = apply(flat, self.prof)
        self.assertEqual(allsteps.shape, flat.shape)
        small = apply(cv2.resize(flat, (320, 180)), self.prof, steps="flat,colour,undistort")
        self.assertEqual(small.shape, (180, 320, 3))
        with self.assertRaises(ValueError):
            apply(np.zeros((100, 100, 3), np.uint8), self.prof, steps=("undistort",))
        with self.assertRaises(ValueError):
            apply(flat, self.prof, steps=("sharpen",))
        # undistortion straightens the board: corners of an undistorted view lie on straight lines
        from trellis_calib.distortion import detect_corners, straightness
        board = cv2.imread(str(sorted(self.sdir.glob("distortion_*.jpg"))[0]))
        c = detect_corners(apply(board, self.prof, steps=("undistort",)))
        self.assertIsNotNone(c)
        eye = np.eye(3)
        st = straightness("standard", eye, np.zeros(5), eye, [c])
        self.assertLess(st["raw_max_px"], 0.6)

    # -- validity -----------------------------------------------------------------------------
    def test_validity_rules(self):
        lens = self.prof.data["lens_position"]
        self.assertEqual(check_validity(self.prof, [])["status"], "valid")
        cases = [
            ("camera_moved", {}, "invalid"),
            ("calibrate", {"parts": ["focus"], "locked": {"focus": {"lens_position": lens + 0.5}}}, "invalid"),
            ("calibrate", {"parts": ["exposure", "white_balance"], "locked": {}}, "warn"),
            ("config_change", {"changes": {"camera.focus.lens_position": [lens, lens + 0.3]}}, "invalid"),
            ("config_change", {"changes": {"camera.focus.lens_position": [lens + 0.3, lens]}}, "valid"),
            ("config_change", {"changes": {"camera.white_balance.colour_gains": [[2, 1.6], [2.1, 1.5]]}}, "warn"),
            ("config_change", {"changes": {"schedule.interval_seconds": [600, 900]}}, "valid"),
            ("auto_adjust", {"part": "focus"}, "invalid"),
            ("focus_drift", {"drop_pct": 40}, "warn"),
            ("calibration_session", {"session": SID}, "valid"),
            ("auto_adjust_daily", {"parts": ["focus"], "locked": {"focus": {"lens_position": lens + 0.4}}}, "invalid"),
            ("auto_adjust_daily", {"parts": ["focus"], "locked": {"focus": {"lens_position": lens + 0.01}}}, "valid"),
            ("auto_adjust_daily", {"parts": ["white_balance"], "locked": {}}, "warn"),
            ("calibration_focus_lock", {"changes": {"camera.auto_adjust.focus": ["daily", "locked"]}}, "valid"),
        ]
        for ev, det, want in cases:
            with self.subTest(event=ev, details=det):
                rows = read_events(self._events([("2026-12-02T10:00:00Z", ev, det)]))
                self.assertEqual(check_validity(self.prof, rows)["status"], want)

    def test_validity_window(self):
        rows = read_events(self._events([("2026-11-20T10:00:00Z", "camera_moved", {}),
                                         ("2026-12-03T12:00:00Z", "camera_moved", {})]))
        v = check_validity(self.prof, rows)
        self.assertEqual(v["status"], "invalid")
        self.assertEqual(v["valid_from_utc"], "2026-11-20T10:00:00Z")
        self.assertEqual(v["valid_until_utc"], "2026-12-03T12:00:00Z")
        self.assertIn("distortion", v["invalid_steps"])
        self.assertTrue(any("moved" in w for w in v["warnings"]))
        from trellis_calib.session import parse_utc
        self.assertTrue(frame_covered(v, parse_utc("2026-12-01T08:00:00Z")))
        self.assertFalse(frame_covered(v, parse_utc("2026-12-04T08:00:00Z")))
        self.assertFalse(frame_covered(v, parse_utc("2026-11-19T08:00:00Z")))

    def test_lens_position_flags_frames(self):
        from trellis_calib import lens_check, lens_check_dataset
        self.assertEqual(self.prof.data["lens_position"], 2.5)
        lc = lens_check_dataset(self.prof, self.ds)
        self.assertEqual((lc["checked"], lc["unknown"], lc["n_flagged"]), (8, 0, 2))
        self.assertEqual(sorted(x["frame"] for x in lc["flagged"]), sorted(self.refocused))
        self.assertAlmostEqual(lc["max_delta_dpt"], 0.4, places=4)
        # within tolerance / unknown / settings fallback
        small = lens_check(self.prof, [("a", 2.53), ("b", None), ("c", {"settings": {"focus": {"mode": "manual",
                                                                                                "lens_position": 3.0}}})])
        self.assertEqual((small["checked"], small["unknown"], small["n_flagged"]), (2, 1, 1))
        self.assertEqual(small["flagged"][0]["frame"], "c")

    def test_lens_check_legacy_and_mixed_layouts(self):
        from trellis_calib import lens_check_dataset
        for layout in ("days", "mixed"):
            d = self.tmp / f"lens_{layout}"
            make_synthetic.generate(d, 6, SIZE, seed=5, layout=layout)
            sides = sorted(d.rglob("*_2026????T??????Z.json"))
            for i, js in enumerate(sides):
                side = json.loads(js.read_text(encoding="utf-8"))
                side["metadata"] = {"LensPosition": 2.9 if i == 5 else 2.5}
                js.write_text(json.dumps(side), encoding="utf-8")
            (d / "pots" / "A1").mkdir(parents=True)  # per-pot crops: never frames
            shutil.copy(sides[5].with_suffix(".jpg"), d / "pots" / "A1" / sides[5].with_suffix(".jpg").name)
            shutil.copy(sides[5], d / "pots" / "A1" / sides[5].name)
            lc = lens_check_dataset(self.prof, d)
            self.assertEqual((lc["checked"], lc["n_flagged"]), (6, 1), layout)
            self.assertFalse(lc["flagged"][0]["frame"].startswith("pots/"), layout)

    def _events(self, rows) -> Path:
        p = self.tmp / f"events_{len(list(self.tmp.glob('events_*')))}.csv"
        write_events(p, rows)
        return p

    def test_status_cli(self):
        rc, out = quiet(calib_main, ["--status", str(self.ds)])
        self.assertEqual(rc, 0)
        self.assertIn(SID, out)
        self.assertIn("validity: valid", out)

    # -- renderer -------------------------------------------------------------------------------
    def test_renderer_ignores_calibration_shots(self):
        frames = discover(self.ds)
        self.assertEqual(len(frames), 8)
        self.assertFalse(any("_calibration" in f.rel or f.trigger == "calibration" for f in frames))

    def test_render_flags(self):
        rc, _ = quiet(render_cli.main, [str(self.ds), "--undistort", "--dry-run"])
        self.assertEqual(rc, 2)  # a step without --calibration
        rc, _ = quiet(render_cli.main, [str(self.ds), "--calibration", "auto", "--dry-run"])
        self.assertEqual(rc, 2)  # --calibration without a step
        rc, _ = quiet(render_cli.main, [str(self.ds), "--calibration", str(self.tmp / "nope.json"), "--flat-field",
                                        "--dry-run"])
        self.assertEqual(rc, 2)
        out_dir = self.tmp / "frames_cal"
        rc, out = quiet(render_cli.main, [str(self.ds), "--calibration", "auto", "--undistort", "--colour-correct",
                                          "--flat-field", "--size", "640x360", "--fps", "10", "--deflicker", "off",
                                          "--save-frames", str(out_dir), "-o", str(self.tmp / "cal.mp4")])
        self.assertEqual(rc, 0, out)
        self.assertIn("calibration:", out)
        self.assertIn("2 of 8 frames were taken at a lens position", out)
        self.assertEqual(len(list(out_dir.glob("*.png"))), 8)
        img = cv2.imread(str(sorted(out_dir.glob("*.png"))[0]))
        self.assertEqual(img.shape, (360, 640, 3))

    # -- dashboard ------------------------------------------------------------------------------
    def test_dashboard(self):
        from trellis_dashboard.app import create_app
        app = create_app(self.lib, warm=False)
        c = app.test_client()
        lib = c.get("/api/library").get_json()["datasets"]
        self.assertEqual([d["count"] for d in lib], [8])  # calibration shots are not in the library
        ds_id = lib[0]["id"]
        self.assertEqual(c.get(f"/api/ds/{ds_id}/frames").get_json()["n"], 8)
        cal = c.get("/api/calib/library").get_json()["datasets"][0]
        self.assertEqual(cal["state"], "warn")  # two frames refocused: flagged, the profile stays active
        self.assertEqual(cal["active"], SID)
        lc = cal["sessions"][0]["lens_check"]
        self.assertEqual(lc["n_flagged"], 2)
        self.assertTrue(any("lens position" in w for w in cal["sessions"][0]["validity"]["warnings"]))
        self.assertEqual(cal["sessions"][0]["frames_covered"], 8)
        r = c.get("/calib/")
        self.assertEqual(r.status_code, 200)
        r.close()
        js = c.get("/calib/static/calib.js")
        self.assertEqual(js.status_code, 200)
        js.close()
        sess = c.get(f"/api/ds/{ds_id}/calibration/{SID}").get_json()
        self.assertTrue(sess["has_profile"])
        scale_shot = next(s["name"] for s in sess["shots"] if s["step"] == "scale")
        r = c.get(f"/api/ds/{ds_id}/calibration/{SID}/shot/{scale_shot}?w=320")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["X-Full-Size"], "1280x720")
        r.close()
        r = c.get(f"/api/ds/{ds_id}/calibration/{SID}/report")
        self.assertEqual(r.status_code, 200)
        r.close()
        # manual scale points: validated, stored in manual.json, used by the CLI
        bad = [{"scale": {"../../x.jpg": {"points": [[0, 0], [100, 0]], "length_mm": 10}}},
               {"scale": {scale_shot: {"points": [[0, 0]], "length_mm": 10}}},
               {"scale": {scale_shot: {"points": [[0, 0], [100, 0]], "length_mm": -1}}},
               {"chart": {scale_shot: [[0, 0]] * 3}}, {"exclude": ["nope.jpg"]}]
        for b in bad:
            with self.subTest(body=b):
                self.assertEqual(c.put(f"/api/ds/{ds_id}/calibration/{SID}/manual", json=b).status_code, 400)
        for url in (f"/api/ds/{ds_id}/calibration/..%2F..%2Fx", f"/api/ds/{ds_id}/calibration/{SID}/shot/..%2Fsession.json",
                    f"/api/ds/{ds_id}/calibration/{SID}/shot/..%5C..%5Ccaptures.csv", "/api/ds/zzz/calibration"):
            with self.subTest(url=url):
                r = c.get(url)
                self.assertIn(r.status_code, (400, 404))
                r.close()
        ok = c.put(f"/api/ds/{ds_id}/calibration/{SID}/manual", json={"exclude": [scale_shot]})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(json.loads((self.sdir / "manual.json").read_text())["exclude"], [scale_shot])
        c.put(f"/api/ds/{ds_id}/calibration/{SID}/manual", json={"exclude": []})
        # a camera move after the session invalidates it in the dashboard
        write_events(self.ds / "events.csv", [("2026-12-02T09:00:00Z", "camera_moved", {"source": "test"})])
        try:
            app2 = create_app(self.lib, warm=False)
            cal = app2.test_client().get("/api/calib/library").get_json()["datasets"][0]
            self.assertEqual(cal["state"], "invalid")
            self.assertTrue(any("moved" in w for w in cal["sessions"][0]["validity"]["warnings"]))
        finally:
            (self.ds / "events.csv").unlink()


if __name__ == "__main__":
    unittest.main()
