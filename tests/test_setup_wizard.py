"""Tests for the guided setup wizard (device/trellis_cam/setup_wizard.py, /setup).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_setup_wizard.py"
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import yaml  # noqa: E402

from trellis_cam import config as config_mod  # noqa: E402
from trellis_cam import setup_wizard as sw  # noqa: E402
from trellis_cam import web  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402
from trellis_cam.capture import CaptureService  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "device" / "trellis_cam" / "static" / "setup.js"
SECRET_WORDS = re.compile(r'"[^"]*(password|passphrase|psk|ble_pin|secret|token)[^"]*"\s*:', re.IGNORECASE)
HAS_SETUP_KEYS = "setup_completed" in config_mod.DEFAULTS
HTML = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}  # what a phone browser sends


# --------------------------------------------------------------------------- pure functions


class TestDarkThresholds(unittest.TestCase):
    def test_between_on_and_off_with_margin(self):
        r = sw.dark_thresholds({"brightness": 120, "lux": 400}, {"brightness": 4, "lux": 2})
        self.assertTrue(r["ok"])
        self.assertEqual(r["method"], "between")
        # strictly between, at least 2x above dark and at most half of lit
        self.assertGreaterEqual(r["min_brightness"], 8)
        self.assertLessEqual(r["min_brightness"], 60)
        self.assertGreaterEqual(r["min_lux"], 4)
        self.assertLessEqual(r["min_lux"], 200)
        # geometric mean
        self.assertAlmostEqual(r["min_brightness"], round((120 * 4) ** 0.5, 1), places=1)
        self.assertAlmostEqual(r["min_lux"], round((400 * 2) ** 0.5, 2), places=2)

    def test_zero_dark_reading_uses_floor(self):
        r = sw.dark_thresholds({"brightness": 100, "lux": 300}, {"brightness": 0, "lux": 0})
        self.assertTrue(r["ok"])
        self.assertGreater(r["min_brightness"], 0)
        self.assertGreater(r["min_lux"], 0)
        self.assertLess(r["min_brightness"], 50)

    def test_not_separated_keeps_current(self):
        cur = {"min_brightness": 10, "min_lux": 5}
        r = sw.dark_thresholds({"brightness": 100, "lux": 300}, {"brightness": 90, "lux": 280}, cur)
        self.assertFalse(r["ok"])
        self.assertEqual(r["method"], "unchanged")
        self.assertEqual((r["min_brightness"], r["min_lux"]), (10.0, 5.0))
        self.assertTrue(r["warnings"])

    def test_lux_only_separates(self):
        # auto exposure brightened the dark frame: brightness close, lux far apart
        r = sw.dark_thresholds({"brightness": 110, "lux": 400}, {"brightness": 60, "lux": 3})
        self.assertTrue(r["ok"])
        self.assertLessEqual(r["min_brightness"], 27.5)  # never above a quarter of the lit value
        self.assertGreater(r["min_lux"], 3)

    def test_on_only(self):
        r = sw.dark_thresholds({"brightness": 30, "lux": 20}, None, {"min_brightness": 10, "min_lux": 5})
        self.assertFalse(r["ok"])
        self.assertEqual(r["method"], "on_only")
        self.assertLessEqual(r["min_brightness"], 7.5)
        self.assertLessEqual(r["min_lux"], 2)

    def test_no_lux_sensor(self):
        r = sw.dark_thresholds({"brightness": 120, "lux": None}, {"brightness": 3, "lux": None})
        self.assertTrue(r["ok"])
        self.assertEqual(r["min_lux"], 0.0)

    def test_requires_on_reading(self):
        with self.assertRaises(ValueError):
            sw.dark_thresholds({}, None)


class TestStoragePlan(unittest.TestCase):
    def test_basic_maths(self):
        p = sw.storage_plan(free_mb=10000, floor_mb=500, days=21, interval_s=600, jpeg_mb=3.95)
        self.assertEqual(p["photos_per_day"], 144.0)
        self.assertEqual(p["photos_total"], 3024)
        self.assertAlmostEqual(p["mb_per_day"], 144 * 4.0, places=1)
        self.assertAlmostEqual(p["mb_needed"], 144 * 4.0 * 21, places=0)
        self.assertEqual(p["usable_mb"], 9500.0)
        self.assertAlmostEqual(p["days_fit"], round(9500 / 576.0, 1))
        self.assertFalse(p["fits"])

    def test_raw_and_active_hours(self):
        p = sw.storage_plan(free_mb=500000, floor_mb=500, days=21, interval_s=600, active_hours=["06:00", "18:00"],
                            jpeg_mb=3.95, raw_enabled=True, raw_mb=23.9, raw_every_n=1)
        self.assertEqual(p["photos_per_day"], 72.0)
        self.assertAlmostEqual(p["raw_mb_per_day"], 72 * 23.9, places=0)
        self.assertAlmostEqual(p["mb_per_day"], 72 * (4.0 + 23.9), places=0)
        self.assertTrue(p["fits"])
        self.assertGreater(p["days_fit_without_raw"], p["days_fit"])

    def test_raw_every_n_and_unknown_free(self):
        p = sw.storage_plan(free_mb=None, days=10, interval_s=60, jpeg_mb=1.0, raw_enabled=True, raw_mb=20, raw_every_n=10)
        self.assertAlmostEqual(p["raw_mb_per_day"], 1440 * 2.0, places=0)
        self.assertIsNone(p["fits"])
        self.assertIsNone(p["days_fit"])

    def test_active_fraction_wraps_midnight(self):
        self.assertAlmostEqual(sw.active_fraction(["20:00", "06:00"]), 10 / 24)
        self.assertEqual(sw.active_fraction(None), 1.0)
        self.assertEqual(sw.active_fraction(["06:00", "06:00"]), 1.0)

    def test_jpeg_size_by_quality(self):
        a = sw.jpeg_mb_for([4608, 2592], 85)
        b = sw.jpeg_mb_for([4608, 2592], 93)
        c = sw.jpeg_mb_for([4608, 2592], 95)
        self.assertLess(a, b)
        self.assertLess(b, c)
        self.assertAlmostEqual(b, 4608 * 2592 * 0.4 / 1e6, places=1)


class TestTrayRoi(unittest.TestCase):
    GOOD = [[0.1, 0.1], [0.9, 0.12], [0.88, 0.9], [0.12, 0.88]]

    def test_valid(self):
        pts = sw.validate_tray_roi(self.GOOD)
        self.assertEqual(len(pts), 4)
        self.assertEqual(sw.validate_tray_roi({"corners": self.GOOD}), pts)
        self.assertIsNone(sw.validate_tray_roi(None))

    def test_invalid(self):
        bad = [
            [[0, 0], [1, 0], [1, 1]],  # 3 corners
            [[0.1, 0.1], [0.9, 0.1], [0.1, 0.9], [0.9, 0.9]],  # crossed (bow-tie)
            [[0.1, 0.1], [0.1, 0.9], [0.9, 0.9], [0.9, 0.1]],  # counter-clockwise
            [[0.1, 0.1], [1.5, 0.1], [0.9, 0.9], [0.1, 0.9]],  # outside the frame
            [[0.5, 0.5], [0.52, 0.5], [0.52, 0.52], [0.5, 0.52]],  # tiny
            [[0.1, "a"], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
            [[0.1, True], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
            "nope",
        ]
        for roi in bad:
            with self.assertRaises(ValueError, msg=repr(roi)):
                sw.validate_tray_roi(roi)

    def test_geometry_and_rotation(self):
        square = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
        g = sw.tray_geometry(square)
        self.assertTrue(g["level_ok"])
        trap = [[0.1, 0.1], [0.9, 0.1], [0.75, 0.9], [0.25, 0.9]]
        g = sw.tray_geometry(trap)
        self.assertFalse(g["level_ok"])
        self.assertIn("top", g["hints"][0])
        rot = sw.rotate_roi_180(trap)
        self.assertEqual(rot[0], [0.25, 0.1])  # old bottom-right becomes top-left
        sw.validate_tray_roi(rot)  # still valid, still clockwise

    def test_camera_id(self):
        self.assertEqual(sw.validate_camera_id(" trellis-cam-01 "), "trellis-cam-01")
        for bad in ("", "a b", "-x", "x" * 18, None):
            with self.assertRaises(ValueError):
                sw.validate_camera_id(bad)
        self.assertEqual(len(sw.validate_camera_id("x" * 17)), 17)

    def test_experiment_validation(self):
        e = sw.validate_experiment({"name": "Drought B", "operator": "ab", "planned_days": "21"})
        self.assertEqual(e, {"name": "Drought B", "notes": "", "operator": "AB", "planned_days": 21})
        for bad in ({"operator": "Alice Smith"}, {"planned_days": 0}, {"name": "x" * 81}, {"planned_days": "x"}):
            with self.assertRaises(ValueError):
                sw.validate_experiment(bad)


class TestFeatureDetection(unittest.TestCase):
    BASE_CFG = {"camera": {"averaging": {"frames": 1}, "raw": {"enabled": False}}, "storage": {"usb": {"enabled": False}}}

    def test_without_usb_and_auto_adjust(self):
        st = {"mock": False, "averaging_frames": 1, "raw_enabled": False, "disk_free_mb": 1000}
        cfg = {"camera": {}, "storage": {}}
        svc = mock.Mock(spec=["camera"])
        svc.camera = mock.Mock(model="imx477")
        f = sw.detect_features(st, cfg, svc, ["/api/status"])
        self.assertFalse(f["usb"])
        self.assertFalse(f["usb_enabled"])
        self.assertFalse(f["usb_api"])
        self.assertFalse(f["auto_adjust"])
        self.assertIsNone(f["one_tap"])
        self.assertTrue(f["averaging"])
        self.assertTrue(f["raw"])
        self.assertEqual(f["variant"], "hq")
        self.assertFalse(f["af"])
        self.assertIn("1 m", f["height"]["text"])

    def test_with_usb_and_auto_adjust(self):
        st = {"storage": {"active": "usb", "usb": {"mounted": True, "free_mb": 50000, "label": "TRELLIS"}, "sd": {}},
              "averaging_frames": 4, "raw_enabled": True}
        cfg = {"camera": {"auto_adjust": {"white_balance": "locked", "exposure": "locked", "reference_roi": None}},
               "storage": {"usb": {"enabled": True}}}

        class Svc:
            camera = type("C", (), {"model": "imx708_wide"})()

            def set_colour_and_lock(self):
                return {}

        f = sw.detect_features(st, cfg, Svc(), ["/api/usb/eject", "/api/status"])
        self.assertTrue(f["usb"])
        self.assertTrue(f["usb_enabled"])
        self.assertTrue(f["usb_api"])
        self.assertTrue(f["auto_adjust"])
        self.assertIn("daily", f["auto_adjust_modes"]["white_balance"])
        self.assertEqual(f["one_tap"], "set_colour_and_lock")
        self.assertTrue(f["reference_roi"])
        self.assertEqual(f["variant"], "wide")
        self.assertTrue(f["af"])
        self.assertEqual(f["height"]["range_cm"], [30, 40])

    def test_auto_adjust_http_api_detected(self):
        rules = [("/api/auto_adjust", {"GET"}), ("/api/auto_adjust/roi", {"POST"}),
                 ("/api/auto_adjust/set_colour_lock", {"POST"}), ("/api/status", {"GET"})]
        f = sw.detect_features({}, {"camera": {}}, None, rules)
        self.assertTrue(f["auto_adjust"])
        self.assertEqual(f["one_tap_route"], "/api/auto_adjust/set_colour_lock")
        self.assertIn("/api/auto_adjust", f["auto_adjust_api"])
        f = sw.detect_features({}, {"camera": {}}, None, [("/api/status", {"GET"})])
        self.assertFalse(f["auto_adjust"])
        self.assertIsNone(f["one_tap_route"])

    def test_variants(self):
        self.assertEqual(sw.camera_variant("imx708"), "standard")
        self.assertEqual(sw.camera_variant("imx708_wide_noir"), "wide")
        self.assertEqual(sw.camera_variant("imx477"), "hq")
        self.assertEqual(sw.camera_variant(None), "unknown")

    def test_scrub_secrets(self):
        doc = {"a": 1, "wifi_password": "x", "nested": {"ble_pin": "1234", "psk": "y", "ok": [{"token": 1, "b": 2}]},
               "camera_id": "c", "pinned": 1}
        out = sw.scrub_secrets(doc)
        self.assertEqual(out, {"a": 1, "nested": {"ok": [{"b": 2}]}, "camera_id": "c", "pinned": 1})

    def test_should_redirect(self):
        now = 1_800_000_000
        on, off = {"enabled": True, "capture_count": 5}, {"enabled": False, "capture_count": 5}
        # never set up: wizard, even if the default install schedule already took photos
        self.assertTrue(sw.should_redirect({"setup_completed": False}, {"enabled": True, "capture_count": 0}))
        self.assertTrue(sw.should_redirect({"setup_completed": False}, on))
        # experiment running: camera page
        self.assertFalse(sw.should_redirect({"setup_completed": True}, on))
        # experiment paused / ended: wizard
        self.assertTrue(sw.should_redirect({"setup_completed": True}, off))
        # "start at" still pending counts as running; a past start time doesn't
        future = {"setup_completed": True, "experiment": {"start_utc": "2027-06-01T08:00:00Z"}}
        past = {"setup_completed": True, "experiment": {"start_utc": "2020-01-01T08:00:00Z"}}
        self.assertFalse(sw.should_redirect(future, off, now=now))
        self.assertTrue(sw.should_redirect(past, off, now=now))
        self.assertFalse(sw.should_redirect({}, off))  # key absent: older software


# --------------------------------------------------------------------------- Flask app + MockCamera


class WizardAppCase(unittest.TestCase):
    USER_CFG = {}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-setup-"))
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        user_cfg = {
            "camera_id": "test-cam",
            "data_dir": str(self.data),
            "schedule": {"interval_seconds": 600},
            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": {"enabled": False}},
            "live": {"width": 320, "height": 180},
        }
        user_cfg.update(self.USER_CFG)
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(user_cfg, f)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)
        self.app = web.create_app(self.service)
        self.app.testing = True
        self.client = self.app.test_client()
        self.responses = []

    def tearDown(self):
        bp = self.app.blueprints.get("setup_wizard")
        if bp is not None and getattr(bp, "start_timer", None):
            bp.start_timer.cancel()
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, url, body=None, status=200):
        r = self.client.post(url, json=body if body is not None else {})
        self.assertEqual(r.status_code, status, f"{url}: {r.get_data(as_text=True)[:300]}")
        self.responses.append(r.get_data(as_text=True))
        return r.get_json()

    def get(self, url, status=200):
        r = self.client.get(url)
        r.get_data()  # buffer the body, then release the file handle of send_from_directory
        r.close()
        self.assertEqual(r.status_code, status, f"{url}: {r.get_data(as_text=True)[:300]}")
        self.responses.append(r.get_data(as_text=True))
        return r

    def events(self, name="setup"):
        path = self.data / "events.csv"
        if not path.exists():
            return []
        with open(path, newline="", encoding="utf-8") as f:
            return [dict(r, details=json.loads(r["details"])) for r in csv.DictReader(f) if r["event"] == name]


class TestPageAndRedirect(WizardAppCase):
    def test_setup_page_and_js_served(self):
        r = self.get("/setup")
        html = r.get_data(as_text=True)
        self.assertIn("Trellis Cam setup", html)
        self.assertIn("/setup/setup.js", html)
        self.assertNotIn("http://", html.replace("http://10.42.0.1", ""))  # no CDN
        js = self.get("/setup/setup.js")
        self.assertIn("javascript", js.mimetype)
        self.assertIn("var T = {", js.get_data(as_text=True))

    @unittest.skipUnless(HAS_SETUP_KEYS, "config.DEFAULTS has no setup_completed yet")
    def test_first_boot_redirect(self):
        self.assertFalse(self.service.cfg["setup_completed"])
        r = self.client.get("/", headers=HTML)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/setup"))
        # escape hatch for the expert page
        r = self.client.get("/?nosetup=1", headers=HTML)
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Setup wizard", r.data)
        # non-browser clients (scripts, older tests) are never redirected
        self.assertEqual(self.client.get("/").status_code, 200)

    @unittest.skipUnless(HAS_SETUP_KEYS, "config.DEFAULTS has no setup_completed yet")
    def test_no_redirect_while_experiment_runs(self):
        self.service.update_config({"setup_completed": True, "schedule": {"enabled": True}})
        r = self.client.get("/", headers=HTML)
        self.assertEqual(r.status_code, 200)

    @unittest.skipUnless(HAS_SETUP_KEYS, "config.DEFAULTS has no setup_completed yet")
    def test_redirect_when_experiment_paused(self):
        self.service.update_config({"setup_completed": True, "schedule": {"enabled": False}})
        r = self.client.get("/", headers=HTML)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/setup"))

    @unittest.skipUnless(HAS_SETUP_KEYS, "config.DEFAULTS has no setup_completed yet")
    def test_redirect_when_photos_exist_but_never_set_up(self):
        self.service.capture_now("manual")
        r = self.client.get("/", headers=HTML)
        self.assertEqual(r.status_code, 302)


class TestWizardFlow(WizardAppCase):
    def test_state_feature_detection_live(self):
        j = self.get("/api/setup/state").get_json()
        self.assertTrue(j["ok"])
        f = j["features"]
        self.assertTrue(f["mock"])
        self.assertTrue(f["averaging"])
        self.assertTrue(f["raw"])
        self.assertIn("usb", f)
        self.assertEqual(j["steps"][0], "welcome")
        self.assertEqual(j["limits"]["camera_id_max"], 17)

    def test_experiment_saved_and_validated(self):
        j = self.post("/api/setup/experiment", {"camera_id": "tray-cam-02", "name": "Drought B", "operator": "jd",
                                                "notes": "tray 2", "planned_days": 21})
        self.assertEqual(j["camera_id"], "tray-cam-02")
        self.assertEqual(self.service.cfg["camera_id"], "tray-cam-02")
        if HAS_SETUP_KEYS:
            self.assertEqual(self.service.cfg["experiment"]["name"], "Drought B")
            self.assertEqual(self.service.cfg["experiment"]["operator"], "JD")
        self.post("/api/setup/experiment", {"camera_id": "much-too-long-camera-id"}, status=400)
        self.post("/api/setup/experiment", {"camera_id": "ok", "operator": "John Doe"}, status=400)

    def test_tray_roi_saved(self):
        roi = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]
        j = self.post("/api/setup/tray_roi", {"roi": roi})
        self.assertTrue(j["geometry"]["level_ok"])
        if HAS_SETUP_KEYS:
            self.assertEqual(j["stored"], "config")
            self.assertEqual(self.service.cfg["tray_roi"], roi)
            on_disk = yaml.safe_load(self.config_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["tray_roi"], roi)
        self.post("/api/setup/tray_roi", {"roi": [[0.1, 0.1], [0.9, 0.1], [0.1, 0.9], [0.9, 0.9]]}, status=400)

    @unittest.skipUnless(HAS_SETUP_KEYS, "config.DEFAULTS has no tray_roi yet")
    def test_orientation_flips_both_and_rotates_roi(self):
        roi = [[0.1, 0.1], [0.9, 0.1], [0.8, 0.9], [0.2, 0.9]]
        self.post("/api/setup/tray_roi", {"roi": roi})
        cur = self.service.cfg["camera"]["hflip"]
        j = self.post("/api/setup/orientation", {"rotate180": not cur})
        self.assertEqual(j["hflip"], not cur)
        self.assertEqual(j["vflip"], not cur)
        self.assertEqual(self.service.cfg["tray_roi"], sw.rotate_roi_180(roi))
        self.post("/api/setup/orientation", {"rotate180": "yes"}, status=400)

    def test_light_measure_and_dark_skip_applied(self):
        on = self.post("/api/setup/light", {"phase": "on"})["reading"]
        self.camera.scene_light = 0.01  # lights off
        off = self.post("/api/setup/light", {"phase": "off"})["reading"]
        self.assertLess(off["lux"], on["lux"])
        j = self.post("/api/setup/dark_skip", {"on": on, "off": off, "apply": True, "active_hours": ["06:00", "22:00"]})
        th = j["thresholds"]
        self.assertTrue(th["ok"], th)
        sd = self.service.cfg["schedule"]["skip_dark"]
        self.assertEqual(sd["min_lux"], th["min_lux"])
        self.assertEqual(sd["min_brightness"], th["min_brightness"])
        self.assertTrue(off["lux"] < sd["min_lux"] < on["lux"])
        self.assertEqual(self.service.cfg["schedule"]["active_hours"], ["06:00", "22:00"])

    def test_colour_lock_fallback_calibrate(self):
        j = self.post("/api/setup/colour", {"card": False})
        if callable(getattr(self.service, "set_colour_and_lock", None)):
            self.assertEqual(j["method"], "auto_adjust:set_colour_and_lock")  # real auto-adjust API
        else:
            self.assertEqual(j["method"], "calibrate")  # older build: Calibrate & lock
        cam = self.service.cfg["camera"]
        self.assertEqual(cam["exposure"]["mode"], "manual")
        self.assertEqual(cam["white_balance"]["mode"], "manual")
        self.assertIn("ClippedHighPct", j["check"])
        self.post("/api/setup/colour_mode", {"mode": "locked"})
        if "auto_adjust" not in self.service.cfg["camera"]:
            self.post("/api/setup/colour_mode", {"mode": "daily"}, status=400)
        else:
            self.post("/api/setup/colour_mode", {"mode": "daily"})
            aa = self.service.cfg["camera"]["auto_adjust"]
            self.assertEqual((aa["white_balance"], aa["exposure"]), ("daily", "daily"))
            self.post("/api/setup/colour_mode", {"mode": "reference"}, status=400)  # no reference ROI set
            self.post("/api/setup/colour_mode", {"mode": "locked"})

    def test_colour_lock_fallback_without_auto_adjust(self):
        # Older build: no one-tap service method and no /api/auto_adjust route -> Calibrate & lock.
        with mock.patch.object(sw, "ONE_TAP_METHODS", ()), mock.patch.object(sw, "_rule_methods", return_value=[]):
            j = self.post("/api/setup/colour", {})
        self.assertEqual(j["method"], "calibrate")
        self.assertEqual(self.service.cfg["camera"]["white_balance"]["mode"], "manual")

    def test_focus_and_sharpness(self):
        j = self.post("/api/setup/focus", {"action": "auto"})
        self.assertEqual(j["focus"]["mode"], "manual")
        s = self.get("/api/setup/sharpness").get_json()
        self.assertIsNotNone(s["sharpness"])
        self.assertGreater(s["sharpness"], 0)
        j = self.post("/api/setup/focus", {"action": "lens", "lens_position": 3.0})
        self.assertEqual(j["focus"]["lens_position"], 3.0)
        self.post("/api/setup/focus", {"action": "lens", "lens_position": 99}, status=400)

    def test_apply_is_limited(self):
        self.post("/api/setup/apply", {"step": "quality", "patch": {"camera": {"averaging": {"frames": 4},
                                                                             "raw": {"enabled": True, "every_n": 1}}}})
        self.assertEqual(self.service.cfg["camera"]["averaging"]["frames"], 4)
        self.assertTrue(self.service.cfg["camera"]["raw"]["enabled"])
        self.post("/api/setup/apply", {"step": "quality", "patch": {"data_dir": "/tmp/x"}}, status=400)
        self.post("/api/setup/apply", {"step": "quality", "patch": {"camera": {"exposure": {"mode": "auto"}}}}, status=400)

    def test_estimate_endpoint(self):
        j = self.post("/api/setup/estimate", {"days": 21, "interval_seconds": 600, "raw_enabled": True})
        p = j["plan"]
        self.assertEqual(p["photos_per_day"], 144.0)
        self.assertGreater(p["raw_mb_per_day"], 0)
        self.assertIn(p["medium"]["medium"], ("sd", "usb"))

    def test_full_flow_events_and_report(self):
        self.post("/api/setup/step", {"step": "welcome", "result": "ok", "summary": "clock ok", "values": {"drift_s": 0.3}})
        self.post("/api/setup/experiment", {"camera_id": "test-cam", "name": "Trial", "planned_days": 21})
        self.post("/api/setup/tray_roi", {"roi": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]})
        self.post("/api/setup/focus", {"action": "auto"})
        self.post("/api/setup/colour", {})
        t = self.post("/api/setup/test_capture", {"phone_epoch_ms": int(time.time() * 1000)})
        self.assertTrue(t["checklist"])
        ids = {c["id"] for c in t["checklist"]}
        self.assertTrue({"exposure_clip", "exposure_locked", "wb_locked", "clock"} <= ids)
        self.assertTrue(next(c for c in t["checklist"] if c["id"] == "exposure_locked")["ok"])
        self.assertIn("thumb_url", t["record"])
        self.post("/api/setup/step", {"step": "nope"}, status=400)
        self.service.update_config({"schedule": {"enabled": False}})
        results = {"welcome": {"result": "ok"}, "lights": {"result": "skipped"}}
        j = self.post("/api/setup/finish", {"start": "now", "results": results})
        self.assertTrue(self.service.cfg["schedule"]["enabled"])
        if HAS_SETUP_KEYS:
            self.assertTrue(self.service.cfg["setup_completed"])
            self.assertIsNotNone(self.service.cfg["experiment"]["start_utc"])
        report_path = self.data / sw.REPORT_NAME
        self.assertTrue(report_path.is_file())
        rep = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(rep["camera_id"], "test-cam")
        self.assertEqual(rep["steps"]["lights"]["result"], "skipped")
        self.assertIn("camera", rep["settings"])
        self.assertEqual(self.get("/api/setup/report").get_json()["report"]["camera_id"], "test-cam")
        ev = self.events("setup")
        steps = [e["details"].get("step") for e in ev]
        for s in ("welcome", "experiment", "framing", "focus", "colour", "start"):
            self.assertIn(s, steps)
        self.assertTrue(any(e["details"].get("action") == "finish" for e in ev))
        self.assertIn(str(report_path), j["report_paths"])

    def test_finish_start_at_arms_timer(self):
        self.service.update_config({"schedule": {"enabled": False}})
        when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
        j = self.post("/api/setup/finish", {"start": "at", "start_at": when})
        self.assertFalse(j["schedule_enabled"])
        self.assertEqual(j["start"]["mode"], "at")
        bp = self.app.blueprints["setup_wizard"]
        self.assertIsNotNone(bp.start_timer.when)
        self.post("/api/setup/finish", {"start": "at", "start_at": "2020-01-01T00:00:00Z"}, status=400)

    def test_no_secrets_in_any_wizard_response(self):
        # Even if a secret-looking key sneaks into the config/status, the wizard must not send it.
        orig_status = self.service.status

        def status_with_secret():
            st = dict(orig_status())
            st["hotspot"] = {"ssid": "Trellis-x", "password": "hunter2", "ble_pin": "123456"}
            return st

        with mock.patch.object(self.service, "status", side_effect=status_with_secret):
            self.get("/api/setup/state")
            self.post("/api/setup/estimate", {"days": 21})
            self.post("/api/setup/test_capture", {})
            self.post("/api/setup/finish", {"start": "now", "results": {"x": {"wifi_password": "p"}}})
            self.get("/api/setup/report")
        self.get("/setup")
        self.get("/setup/setup.js")
        for body in self.responses:
            self.assertNotIn("hunter2", body)
            self.assertNotIn("123456", body)
            if body.lstrip().startswith("{"):
                self.assertIsNone(SECRET_WORDS.search(body), SECRET_WORDS.search(body))
        rep = (self.data / sw.REPORT_NAME).read_text(encoding="utf-8")
        self.assertNotIn("hunter2", rep)
        self.assertNotIn('"wifi_password"', rep)


class TestFeatureDetectionMockStatus(WizardAppCase):
    """/api/setup/state with mocked /api/status payloads: with and without the USB block."""

    def test_status_without_usb_block(self):
        orig = self.service.status

        def no_usb():
            st = dict(orig())
            st.pop("storage", None)
            return st

        with mock.patch.object(self.service, "status", side_effect=no_usb):
            f = self.get("/api/setup/state").get_json()["features"]
            self.assertFalse(f["usb"])
            p = self.post("/api/setup/estimate", {"days": 5})["plan"]
            self.assertEqual(p["medium"]["medium"], "sd")

    def test_status_with_usb_block(self):
        orig = self.service.status

        def with_usb():
            st = dict(orig())
            st["storage"] = {"active": "usb", "usb": {"mounted": True, "free_mb": 100000.0, "min_free_mb": 500,
                                                       "label": "TRELLIS", "size_mb": 120000}, "sd": {"free_mb": 9000}}
            return st

        with mock.patch.object(self.service, "status", side_effect=with_usb):
            f = self.get("/api/setup/state").get_json()["features"]
            self.assertTrue(f["usb"])
            self.assertTrue(f["usb_enabled"])
            p = self.post("/api/setup/estimate", {"days": 21})["plan"]
            self.assertEqual(p["medium"]["medium"], "usb")
            self.assertEqual(p["usable_mb"], 99500.0)


class TestJavaScript(unittest.TestCase):
    def test_node_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        r = subprocess.run([node, "--check", str(JS)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_strings_in_one_object(self):
        src = JS.read_text(encoding="utf-8")
        self.assertIn("var T = {", src)
        self.assertNotIn("password", src.lower().replace("do not enter passwords", ""))


if __name__ == "__main__":
    unittest.main()
