"""Picture-quality integration: wizard report card + flicker-safe exposure (setup_wizard.py), the
"Pictures are getting blurry" drift alert (capture.SharpnessDrift), the optional /api/quality/*
blueprints in web.py, and the page assets (offline, unique ids).

Run from the repo root:
    .venv/Scripts/python -m unittest tests.test_quality_ui
"""

from __future__ import annotations

import csv
import importlib
import json
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import numpy as np  # noqa: E402
import yaml  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

from trellis_cam import capture as cap  # noqa: E402
from trellis_cam import setup_wizard as sw  # noqa: E402
from trellis_cam import web  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402
from trellis_cam.capture import CaptureService, SharpnessDrift  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "device" / "trellis_cam"


def texture(w=480, h=270, seed=1, blur=0.0):
    rng = np.random.default_rng(seed)
    a = (rng.random((h // 6, w // 6)) * 255).astype(np.uint8)
    im = Image.fromarray(a).resize((w, h), Image.NEAREST).convert("RGB")
    return im.filter(ImageFilter.GaussianBlur(blur)) if blur else im


# --------------------------------------------------------------------------- pure functions


class TestReportCard(unittest.TestCase):
    def test_missing_and_unknown(self):
        card = sw.validate_report_card({"checks": {"focus": {"status": "ok", "message": "fine"},
                                                   "glare": {"status": "bad", "action": "Move the light"},
                                                   "bogus": {"status": "ok"}, "noise": {"status": "weird"}}})
        self.assertEqual(set(card["checks"]), set(sw.REPORT_CARD_CHECKS))
        self.assertNotIn("bogus", card["checks"])
        self.assertEqual(card["checks"]["noise"]["status"], "not_checked")
        self.assertEqual(card["checks"]["tilt"]["status"], "not_checked")
        self.assertEqual(card["checks"]["glare"]["step"], "framing")
        self.assertEqual(card["to_look_at"], 1)
        self.assertTrue(card["summary"].startswith("1 thing to look at"))

    def test_all_good_and_numbers_cleaned(self):
        checks = {k: {"status": "ok"} for k in sw.REPORT_CARD_CHECKS}
        checks["focus"]["numbers"] = {"lens": 2.2761234, "nan": float("nan"), "obj": {"x": 1}, "ok": True,
                                      "zones": [0.5, 1.0], "s": "x" * 99}
        checks["focus"]["message"] = "m" * 500
        card = sw.validate_report_card({"checks": checks})
        self.assertEqual(card["summary"], "All good")
        n = card["checks"]["focus"]["numbers"]
        self.assertEqual(n["lens"], 2.2761)
        self.assertNotIn("nan", n)
        self.assertNotIn("obj", n)
        self.assertEqual(n["zones"], [0.5, 1.0])
        self.assertEqual(len(n["s"]), 40)
        self.assertEqual(len(card["checks"]["focus"]["message"]), 200)

    def test_not_a_dict(self):
        self.assertIsNone(sw.validate_report_card(None))
        self.assertIsNone(sw.validate_report_card([1]))

    def test_two_things(self):
        card = sw.validate_report_card({"checks": {"tilt": {"status": "warn"}, "haze": {"status": "bad"}}})
        self.assertTrue(card["summary"].startswith("2 things to look at"))
        self.assertIn("not checked", card["summary"])

    def test_dark_counts_as_not_checked(self):
        checks = {k: {"status": "ok"} for k in sw.REPORT_CARD_CHECKS}
        checks["flicker"] = {"status": "dark", "message": "Too dark to check"}
        checks["noise"] = {"status": "dark"}
        card = sw.validate_report_card({"checks": checks})
        self.assertEqual(card["checks"]["flicker"]["status"], "dark")
        self.assertEqual(card["counts"]["dark"], 2)
        self.assertEqual(card["to_look_at"], 0)
        self.assertEqual(card["summary"], "All good (2 not checked, 2 too dark)")

    def test_setup_js_dark_state(self):
        js = (PKG / "static" / "setup.js").read_text(encoding="utf-8")
        self.assertIn('dark: "Too dark \\u2014 turn lights on"', js)
        self.assertIn('s === "dark" ? "dark"', js)  # its own grey state, not ok/warn/bad
        self.assertIn('st === "not_checked" || st === "dark"', js)  # summary: not checked
        self.assertIn(".qword.dark", (PKG / "static" / "cam.css").read_text(encoding="utf-8"))


class TestLockExposureTime(unittest.TestCase):
    def test_gain_keeps_brightness(self):
        r = sw.lock_exposure_time(15000, 2.0, 10000)
        self.assertEqual(r["exposure_time_us"], 10000)
        self.assertAlmostEqual(r["analogue_gain"], 3.0)
        self.assertEqual(r["brightness_ratio"], 1.0)

    def test_gain_limits(self):
        lo = sw.lock_exposure_time(5000, 1.0, 20000)  # would need gain 0.25
        self.assertEqual(lo["analogue_gain"], 1.0)
        self.assertGreater(lo["brightness_ratio"], 1.0)
        hi = sw.lock_exposure_time(100000, 16.0, 10000)
        self.assertEqual(hi["analogue_gain"], sw.FLICKER_MAX_GAIN)
        self.assertLess(hi["brightness_ratio"], 1.0)

    def test_bad_target(self):
        for v in (0, 50, 5_000_000, "x", None):
            with self.assertRaises((ValueError, TypeError)):
                sw.lock_exposure_time(10000, 1.0, v)


class TestSharpnessDrift(unittest.TestCase):
    def feed(self, d, vals, t0=0.0, step=3600.0, brightness=120.0, dark=10.0):
        out = []
        for i, v in enumerate(vals):
            out.append(d.observe(t0 + i * step, v, brightness, dark))
        return out

    def test_anchor_then_threshold_needs_three(self):
        d = SharpnessDrift()
        self.assertTrue(d.due(0))
        self.feed(d, [10, 11, 9])
        self.assertEqual(d.anchor, 10)
        self.assertFalse(d.due(7200 + 100))  # within an hour of the last reference photo
        self.assertTrue(d.due(7200 + 3600))
        r = self.feed(d, [7.0, 7.0], t0=4 * 3600)  # 30 % drop twice: not yet
        self.assertEqual(r, [None, None])
        self.assertFalse(d.active)
        self.assertEqual(d.observe(6 * 3600, 6.8, 120, 10), "raised")
        a = d.alert()
        self.assertEqual(a["code"], "sharpness_drift")
        self.assertEqual(a["level"], "warning")
        self.assertIn("−32% sharpness since setup", a["message"])
        self.assertEqual(a["action"], "Re-run Focus in the setup wizard")

    def test_interrupted_run_resets(self):
        d = SharpnessDrift()
        self.feed(d, [10, 10, 10])
        self.feed(d, [6, 6, 9.5, 6, 6], t0=10 * 3600)
        self.assertFalse(d.active)

    def test_hysteresis(self):
        d = SharpnessDrift()
        self.feed(d, [10, 10, 10])
        self.feed(d, [6, 6, 6], t0=10 * 3600)
        self.assertTrue(d.active)
        self.assertIsNone(d.observe(20 * 3600, 8.0, 120, 10))  # 20 % below: still blurry
        self.assertTrue(d.active)
        self.assertEqual(d.observe(21 * 3600, 9.0, 120, 10), "cleared")  # within 15 %
        self.assertIsNone(d.alert())

    def test_ignores_dark_and_odd_light(self):
        d = SharpnessDrift()
        self.feed(d, [10, 10, 10])
        for i in range(5):  # lights off (below 1.5x the dark-skip threshold)
            self.assertIsNone(d.observe((10 + i) * 3600, 1.0, 12.0, 10.0))
        self.assertEqual(d.bad_run, 0)
        for i in range(5):  # lights dimmed to half: not comparable
            self.assertIsNone(d.observe((20 + i) * 3600, 1.0, 60.0, 10.0))
        self.assertFalse(d.active)
        self.assertEqual(d.last["ignored"], "brightness")
        d2 = SharpnessDrift()
        d2.observe(0, 1.0, 5.0, 10.0)  # dark frames never become the reference
        self.assertEqual(d2._anchor, [])

    def test_state_round_trip(self):
        d = SharpnessDrift()
        self.feed(d, [10, 10, 10])
        self.feed(d, [6, 6, 6], t0=10 * 3600)
        d2 = SharpnessDrift(state=json.loads(json.dumps(d.state())))
        self.assertTrue(d2.active)
        self.assertEqual(d2.anchor, 10)
        d2.reset({"median": 3})
        self.assertFalse(d2.active)
        self.assertIsNone(d2.anchor)
        self.assertEqual(d2.baseline, {"median": 3})

    def test_frame_sharpness_blur_is_lower(self):
        sharp = cap.frame_sharpness(texture())
        blur = cap.frame_sharpness(texture(blur=3))
        self.assertEqual(len(sharp["zones"]), 9)
        self.assertLess(blur["median"], 0.75 * sharp["median"])
        self.assertIsNone(cap.frame_sharpness(Image.new("RGB", (4, 4))))

    def test_frame_sharpness_fallback_without_focus_tools(self):
        with mock.patch.dict(sys.modules, {"trellis_cam.focus_tools": None}):
            r = cap.frame_sharpness(texture())
        self.assertEqual(len(r["zones"]), 9)
        self.assertGreater(r["median"], 0)


# --------------------------------------------------------------------------- service + Flask app


class AppCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-quality-"))
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({"camera_id": "q-cam", "data_dir": str(self.data), "schedule": {"enabled": False},
                            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
                            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": {"enabled": False}},
                            "live": {"width": 320, "height": 180}}, f)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)
        self.app = web.create_app(self.service)
        self.app.testing = True
        self.client = self.app.test_client()

    def tearDown(self):
        bp = self.app.blueprints.get("setup_wizard")
        if bp is not None and getattr(bp, "start_timer", None):
            bp.start_timer.cancel()
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, url, body=None, status=200):
        r = self.client.post(url, json=body if body is not None else {})
        self.assertEqual(r.status_code, status, r.get_data(as_text=True)[:300])
        return r.get_json()

    def events(self, name):
        p = self.data / "events.csv"
        if not p.exists():
            return []
        with open(p, newline="", encoding="utf-8") as f:
            return [dict(r, details=json.loads(r["details"])) for r in csv.DictReader(f) if r["event"] == name]


class TestDriftService(AppCase):
    def test_alert_raise_status_banner_and_clear(self):
        svc = self.service
        svc.set_sharpness_baseline({"median": 1.0, "source": "preview"})
        cfg = svc.cfg
        sharp, blur = texture(160, 90), texture(160, 90, blur=3)
        t0 = time.time()
        for i in range(3):
            svc._sharpness_check(cfg, t0 + i, sharp, 120.0)
        self.assertIsNotNone(svc.sharpness_status()["reference"])
        svc._sharpness_check(cfg, t0 + 10, blur, 120.0)  # within the hour: not measured
        self.assertEqual(svc.sharpness_status()["blurred_checks"], 0)
        for i in range(3):
            svc._sharpness_check(cfg, t0 + (i + 1) * 3700, blur, 120.0)
        st = svc.status()
        self.assertTrue(st["sharpness"]["alert"])
        codes = [a["code"] for a in st["storage"]["alerts"]]
        self.assertIn("sharpness_drift", codes)
        a = next(a for a in st["storage"]["alerts"] if a["code"] == "sharpness_drift")
        self.assertIn("Pictures are getting blurry", a["message"])
        self.assertEqual(a["fix_url"], "/setup?step=5")
        self.assertTrue(a.get("since"))
        self.assertEqual(len(self.events("sharpness_drift")), 1)
        svc._sharpness_check(cfg, t0 + 5 * 3700, blur, 120.0)  # still blurry: no second event
        self.assertEqual(len(self.events("sharpness_drift")), 1)
        # restart keeps the state
        svc2 = CaptureService(self.config_path, self.camera, mock=True)
        self.assertTrue(svc2.sharpness_status()["alert"])
        svc._sharpness_check(cfg, t0 + 6 * 3700, sharp, 120.0)
        self.assertFalse(svc.sharpness_status()["alert"])
        self.assertEqual(len(self.events("sharpness_recovered")), 1)
        self.assertNotIn("sharpness_drift", [a["code"] for a in svc.status()["storage"]["alerts"]])

    def test_dark_photos_ignored(self):
        svc = self.service
        cfg = svc.cfg
        t0 = time.time()
        for i in range(3):
            svc._sharpness_check(cfg, t0 + i, texture(160, 90), 120.0)
        for i in range(5):
            svc._sharpness_check(cfg, t0 + (i + 1) * 3700, texture(160, 90, blur=3), 3.0)
        self.assertFalse(svc.sharpness_status()["alert"])

    def test_capture_feeds_monitor_from_thumbnail(self):
        with mock.patch.object(self.service, "_sharpness_check", wraps=self.service._sharpness_check) as m:
            self.service.capture_now()
        self.assertEqual(m.call_count, 1)
        thumb = m.call_args[0][2]
        self.assertEqual(thumb.width, 160)  # the thumbnail already in memory, not a new grab
        self.assertEqual(self.service.sharpness_status()["reference_photos"], 1)


class TestWizardFinishCard(AppCase):
    def test_finish_with_report_card(self):
        card = {"checks": {"focus": {"status": "ok", "message": "Focus set", "numbers": {"chosen_lens_position": 2.3}},
                           "glare": {"status": "warn", "message": "Reflections", "action": "Move the light"}}}
        j = self.post("/api/setup/finish", {"start": "now", "results": {}, "report_card": card})
        self.assertEqual(j["quality_report"]["checks"]["glare"]["status"], "warn")
        rep = json.loads((self.data / sw.REPORT_NAME).read_text(encoding="utf-8"))
        self.assertEqual(rep["quality_report"]["checks"]["focus"]["numbers"]["chosen_lens_position"], 2.3)
        self.assertEqual(rep["quality_report"]["checks"]["noise"]["status"], "not_checked")
        self.assertEqual(rep["quality_report"]["to_look_at"], 1)
        base = rep["sharpness_baseline"]
        self.assertEqual(len(base["zones"]), 9)
        self.assertEqual(base["width"], 160)
        self.assertEqual(self.service.sharpness_status()["baseline"], base["median"])
        ev = [e for e in self.events("setup") if e["details"].get("action") == "report_card"]
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["details"]["values"]["glare"], "warn")
        self.assertEqual(ev[0]["details"]["result"], "warn")

    def test_finish_without_card_is_backward_compatible(self):
        j = self.post("/api/setup/finish", {"start": "now", "results": {"welcome": {"result": "ok"}}})
        self.assertIsNone(j["quality_report"])
        rep = json.loads((self.data / sw.REPORT_NAME).read_text(encoding="utf-8"))
        self.assertNotIn("quality_report", rep)
        self.assertEqual(rep["steps"]["welcome"]["result"], "ok")

    def test_flicker_safe_exposure_kept_by_colour_lock(self):
        j = self.post("/api/setup/exposure", {"exposure_time_us": 10000})
        self.assertEqual(j["exposure"]["mode"], "manual")
        self.assertEqual(j["exposure"]["exposure_time_us"], 10000)
        c = self.post("/api/setup/colour", {"exposure_time_us": 10000})
        self.assertEqual(c["exposure"]["exposure_time_us"], 10000)
        self.assertEqual(self.service.cfg["camera"]["exposure"]["exposure_time_us"], 10000)
        self.assertEqual(c["flicker_safe"]["exposure_time_us"], 10000)
        self.post("/api/setup/exposure", {"exposure_time_us": 5}, status=400)
        self.post("/api/setup/colour", {"exposure_time_us": "x"}, status=400)

    def test_flicker_period_reaches_auto_adjust(self):
        """Accepting the flicker-safe exposure also makes later automatic exposure changes keep whole
        flicker periods (autoadjust bounded_exposure.flicker_period_us), and the step-7 lock keeps it."""
        aa = self.service.cfg["camera"].get("auto_adjust")
        if not isinstance(aa, dict) or "bounded_exposure" not in aa:
            self.skipTest("no auto-adjust exposure block in this build")
        j = self.post("/api/setup/exposure", {"exposure_time_us": 10000, "flicker_period_us": 10000})
        self.assertEqual(j["flicker_safe"]["flicker_period_us"], 10000)
        self.assertEqual(self.service.cfg["camera"]["auto_adjust"]["bounded_exposure"]["flicker_period_us"], 10000)
        self.post("/api/setup/colour", {"exposure_time_us": 20000, "flicker_period_us": 10000})
        cam = self.service.cfg["camera"]
        self.assertEqual(cam["exposure"]["exposure_time_us"], 20000)
        self.assertEqual(cam["exposure"]["mode"], "manual")
        self.post("/api/setup/exposure", {"exposure_time_us": 10000, "flicker_period_us": -1}, status=400)
        from trellis_cam import autoadjust
        et, _g = autoadjust.allocate_exposure(25000.0, cam["auto_adjust"]["bounded_exposure"])
        self.assertEqual(et % 10000, 0)
        self.assertIsNone(sw.flicker_period_patch({}, 10000))
        self.assertIsNone(sw.flicker_period_patch(cam, None))

    def test_features_list_quality_routes(self):
        feats = self.client.get("/api/setup/state").get_json()["features"]
        self.assertIsInstance(feats["quality_api"], list)
        for r in feats["quality_api"]:
            self.assertTrue(r.startswith("/api/quality/"))


class TestBlueprintRegistration(unittest.TestCase):
    def make(self, missing=()):
        tmp = Path(tempfile.mkdtemp(prefix="trellis-reg-"))
        cfgp = tmp / "config.yaml"
        with open(cfgp, "w", encoding="utf-8") as f:
            yaml.safe_dump({"camera_id": "r-cam", "data_dir": str(tmp / "data"), "schedule": {"enabled": False},
                            "storage": {"min_free_mb": 0, "usb": {"enabled": False}},
                            "camera": {"resolution": [640, 360]}}, f)
        cam = MockCamera()
        svc = CaptureService(cfgp, cam, mock=True)
        real = importlib.import_module

        def fake(name, package=None):
            if name.lstrip(".") in missing:
                raise ModuleNotFoundError(name)
            return real(name, package)

        with mock.patch.object(web.importlib, "import_module", side_effect=fake):
            app = web.create_app(svc)
        self.addCleanup(lambda: (svc.stop(), cam.close(), shutil.rmtree(tmp, ignore_errors=True)))
        rules = {r.rule for r in app.url_map.iter_rules()}
        return app, rules

    def test_without_quality_modules(self):
        app, rules = self.make(missing=("focus_tools", "image_checks"))
        self.assertFalse([r for r in rules if r.startswith("/api/quality/")])
        c = app.test_client()
        self.assertEqual(c.get("/?nosetup=1").status_code, 200)
        self.assertEqual(c.get("/setup").status_code, 200)
        self.assertEqual(c.get("/api/setup/state").get_json()["features"]["quality_api"], [])

    def test_one_module_missing(self):
        _app, rules = self.make(missing=("image_checks",))
        has_focus = (PKG / "focus_tools.py").exists()
        self.assertEqual("/api/quality/zones" in rules, has_focus)
        self.assertNotIn("/api/quality/glare", rules)

    def test_with_quality_modules(self):
        if not ((PKG / "focus_tools.py").exists() and (PKG / "image_checks.py").exists()):
            self.skipTest("quality modules not in this build")
        _app, rules = self.make()
        for r in ("/api/quality/zones", "/api/quality/focus_sweep", "/api/quality/peaking.png", "/api/quality/glare",
                  "/api/quality/evenness", "/api/quality/flicker", "/api/quality/vibration", "/api/quality/noise",
                  "/api/quality/quick"):
            self.assertIn(r, rules)

    def test_broken_module_does_not_stop_the_app(self):
        tmp = Path(tempfile.mkdtemp(prefix="trellis-reg-"))
        cfgp = tmp / "config.yaml"
        with open(cfgp, "w", encoding="utf-8") as f:
            yaml.safe_dump({"camera_id": "r-cam", "data_dir": str(tmp / "data"),
                            "storage": {"min_free_mb": 0, "usb": {"enabled": False}}}, f)
        cam = MockCamera()
        svc = CaptureService(cfgp, cam, mock=True)
        self.addCleanup(lambda: (svc.stop(), cam.close(), shutil.rmtree(tmp, ignore_errors=True)))
        real = importlib.import_module

        def boom(name, package=None):
            if name.lstrip(".") == "focus_tools":
                raise RuntimeError("broken")
            return real(name, package)

        with mock.patch.object(web.importlib, "import_module", side_effect=boom):
            app = web.create_app(svc)
        self.assertEqual(app.test_client().get("/?nosetup=1").status_code, 200)


# --------------------------------------------------------------------------- page assets


class TestAssets(unittest.TestCase):
    FILES = ("static/setup.js", "static/alerts.js", "static/cam.css", "templates/index.html", "templates/setup.html")

    def test_offline_no_external_urls(self):
        for name in self.FILES:
            src = (PKG / name).read_text(encoding="utf-8")
            self.assertNotRegex(src, r"https?://(?!10\.42\.0\.1)", name)

    def test_template_ids_unique(self):
        for name in ("index.html", "setup.html"):
            html = (PKG / "templates" / name).read_text(encoding="utf-8")
            ids = re.findall(r"""\bid=["']([^"'{}]+)["']""", html)
            self.assertEqual(sorted({i for i in ids if ids.count(i) > 1}), [], name)

    def test_step_ids_unique_per_step(self):
        """Each wizard step renders its own ids once (frameHtml + the step's own markup)."""
        src = (PKG / "static" / "setup.js").read_text(encoding="utf-8")
        focus = src[src.index("  STEPS.focus = {"):src.index("  function runSweep()")]
        frame = src[src.index("  function frameHtml("):src.index("  /* Focus peaking: poll")]
        ids = re.findall(r"id='([a-z][\w-]*)'", focus + frame)
        self.assertEqual(sorted({i for i in ids if ids.count(i) > 1}), [])

    def test_wiring(self):
        js = (PKG / "static" / "setup.js").read_text(encoding="utf-8")
        for needle in ("/api/quality/", "report_card: cardPayload()", "cb.exposure_time_us = fs.us", "flicker_period_us",
                       "peaking.png?w=640", "Testing focus positions from far to near", "Hold still — checking for camera shake, 2 s",
                       "Check grow lights for flicker", "How tall will the plants get?"):
            self.assertIn(needle, js)
        html = (PKG / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="peak-toggle"', html)
        self.assertIn('id="peak-img"', html)
        self.assertIn("sharpness_drift", (PKG / "static" / "alerts.js").read_text(encoding="utf-8"))
        css = (PKG / "static" / "cam.css").read_text(encoding="utf-8")
        self.assertIn(".qcell", css)
        self.assertIn("#peak-img", css)


if __name__ == "__main__":
    unittest.main()
