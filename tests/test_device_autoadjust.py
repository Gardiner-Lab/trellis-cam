"""Service + web integration of automatic camera adjustment (autoadjust.py) on the mock camera:
sidecar / captures.csv / events.csv provenance, reference-patch loop, daily lights-on run,
one-tap "Set colour & lock", the reference-ROI API, status.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_autoadjust.py"
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import yaml  # noqa: E402
from PIL import ImageDraw  # noqa: E402

from trellis_cam import autoadjust, web  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402
from trellis_cam.capture import CSV_FIELDS, CaptureService  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _device_isolation import NO_USB, block_real_usb  # noqa: E402

CAST = (0.85, 1.0, 1.15)  # the light's colour cast on the grey card (R, G, B)
CARD_ROI = [0.05, 0.08, 0.25, 0.38]


class CardCamera(MockCamera):
    """Mock camera with a grey card in the frame whose colour follows the applied colour gains
    like a real one: manual gains (g_r, g_b) give R = grey * CAST_r * g_r / 2.05 etc., so the
    card is neutral at gains (2.05 / CAST_r, 1.58 / CAST_b)."""

    card_box = CARD_ROI
    card = True

    def calibrate(self, parts=None):
        """AWB lands ~7% off the card's neutral (as real AWB on a mixed scene would)."""
        res = super().calibrate(parts)
        if res.get("colour_gains"):
            res["colour_gains"] = [round(2.05 / CAST[0] * 0.93, 4), round(1.58 / CAST[2] * 1.06, 4)]
        return res

    def _render(self, width, height, cam_cfg, noise=True):
        img = super()._render(width, height, cam_cfg, noise)
        if not self.card or self.scene_light < 0.5:
            return img
        wb = cam_cfg.get("white_balance", {})
        g = wb.get("colour_gains", [2.05, 1.58]) if wb.get("mode") == "manual" else [2.05 * 1.0 / CAST[0], 1.58 / CAST[2]]
        grey = autoadjust.srgb_to_linear(140.0)  # gains act on linear light, then the sRGB curve
        lin = (grey * CAST[0] * float(g[0]) / 2.05, grey, grey * CAST[2] * float(g[1]) / 1.58)
        col = tuple(int(round(autoadjust.linear_to_srgb(v))) for v in lin)
        x0, y0, x1, y1 = self.card_box
        ImageDraw.Draw(img).rectangle([x0 * width, y0 * height, x1 * width - 1, y1 * height - 1], fill=col)
        return img


class Base(unittest.TestCase):
    AA = {}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-aa-"))
        block_real_usb(self)
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        cfg = {
            "camera_id": "aa-cam",
            "data_dir": str(self.data),
            "camera": {"resolution": [640, 360], "jpeg_quality": 85, "hflip": False, "vflip": False,
                       "white_balance": {"mode": "manual", "colour_gains": [2.0, 1.6]},
                       "exposure": {"mode": "manual", "exposure_time_us": 15000, "analogue_gain": 1.0},
                       "auto_adjust": self.AA},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": NO_USB},
            "live": {"width": 320, "height": 180},
        }
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f)
        self.camera = CardCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def events(self, name=None):
        ev = self.service.read_events(500)
        return [e for e in ev if name is None or e["event"] == name]

    def csv_dicts(self):
        with open(self.data / "captures.csv", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def sidecar(self, rec):
        with open(self.data / rec["path"].replace(".jpg", ".json"), encoding="utf-8") as f:
            return json.load(f)


class TestDefaultsAndProvenance(Base):
    def test_defaults_and_sidecar_block(self):
        aa = self.service.cfg["camera"]["auto_adjust"]
        self.assertEqual((aa["white_balance"], aa["exposure"], aa["focus"]), ("locked", "locked", "daily"))
        rec = self.service.capture_now("manual")
        sc = self.sidecar(rec)
        block = sc["auto_adjust"]
        self.assertEqual(block["modes"]["white_balance"], "locked")
        self.assertEqual(block["applied"]["colour_gains"], [2.0, 1.6])
        self.assertIn("focus", block)  # sharpness tracked for the drift check
        self.assertNotIn("reference_patch", block)  # no ROI, no holder markers
        rows = self.csv_dicts()
        self.assertEqual(list(rows[0].keys()), CSV_FIELDS)
        self.assertEqual(CSV_FIELDS[-len(autoadjust.CSV_FIELDS):], autoadjust.CSV_FIELDS)
        self.assertEqual(rows[0]["wb_mode"], "locked")
        self.assertEqual(rows[0]["focus_mode"], "daily")
        self.assertEqual(rows[0]["auto_adjust_changes"], "")
        # locked: nothing changed
        self.assertEqual(self.events("auto_adjust"), [])

    def test_config_validation_errors(self):
        for patch in ({"white_balance": "manual"}, {"reference_roi": [0.1, 0.2]},
                      {"wb_reference": {"min_gain": 5, "max_gain": 1}}, {"nope": 1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.service.update_config({"camera": {"auto_adjust": patch}})

    def test_status_has_auto_adjust(self):
        st = self.service.status()["auto_adjust"]
        self.assertEqual(st["modes"]["focus"], "daily")
        self.assertTrue(st["af_capable"])
        full = self.service.auto_adjust_status()
        self.assertEqual(set(full["hints"]["white_balance"]), set(autoadjust.WB_MODES))
        self.assertEqual(full["recommended"]["white_balance"], "locked")

    def test_auto_mode_switches_camera_awb_on(self):
        self.service.update_config({"camera": {"auto_adjust": {"white_balance": "auto"}}})
        self.assertEqual(self.service.cfg["camera"]["white_balance"]["mode"], "auto")
        ev = self.events("auto_adjust")
        self.assertTrue(ev)
        self.assertIn("white_balance.mode", json.dumps(ev[-1]["details"]))
        self.assertTrue(any("AUTO" in w for w in self.service.auto_adjust_status()["warnings"]))


class TestReferenceLoop(Base):
    AA = {"white_balance": "reference", "reference_roi": CARD_ROI, "focus": "locked",
          "wb_reference": {"persist_frames": 1, "max_step_pct": 30}}

    def test_converges_logs_and_records(self):
        ideal = [2.05 / CAST[0], 1.58 / CAST[2]]
        for _ in range(8):
            self.service.capture_now("manual")
        gains = self.service.cfg["camera"]["white_balance"]["colour_gains"]
        for g, w in zip(gains, ideal):
            self.assertAlmostEqual(g, w, delta=w * 0.03)
        ev = self.events("auto_adjust")
        self.assertTrue(ev)
        first = ev[0]["details"]["adjustments"][0]
        self.assertEqual(first["part"], "white_balance")
        self.assertEqual(first["mode"], "reference")
        self.assertEqual(first["old"], [2.0, 1.6])
        self.assertIn("reason", first)
        self.assertIn("camera.white_balance.colour_gains", ev[0]["details"]["changes"])
        rows = self.csv_dicts()
        self.assertEqual(rows[0]["auto_adjust_changes"], "white_balance")
        self.assertEqual(rows[0]["wb_mode"], "reference")
        self.assertGreater(float(rows[0]["patch_error_pct"]), 10)
        self.assertLess(float(rows[-1]["patch_error_pct"]), 3)
        self.assertNotEqual(rows[-1]["asshot_neutral_r"], "")
        # the sidecar of the first photo records the gains it was taken with + the measurement
        days = sorted(p for p in self.data.iterdir() if p.is_dir() and p.name[0].isdigit())
        first_sc = json.loads(sorted(days[0].glob("*.json"))[0].read_text(encoding="utf-8"))
        block = first_sc["auto_adjust"]
        self.assertEqual(block["applied"]["colour_gains"], [2.0, 1.6])
        self.assertEqual(block["reference_patch"]["source"][:7] in ("builtin", "refpatc"), True)
        self.assertEqual(len(block["reference_patch"]["as_shot_neutral"]), 3)
        self.assertEqual(block["changes_after_this_frame"][0]["part"], "white_balance")

    def test_flip_change_clears_roi(self):
        self.service.update_config({"camera": {"hflip": True}})
        self.assertIsNone(self.service.cfg["camera"]["auto_adjust"]["reference_roi"])
        self.assertTrue(self.events("auto_adjust_roi"))


class TestDaily(Base):
    AA = {"white_balance": "daily", "daily": {"settle_minutes": 0}}

    def test_runs_once_after_lights_on(self):
        self.camera.scene_light = 0.0  # lights off: dark skip
        r = self.service.capture_now("schedule")
        self.assertTrue(r.get("skipped"))
        self.assertEqual(self.events("auto_adjust_daily"), [])
        self.camera.scene_light = 1.0
        self.service.capture_now("schedule")  # first lit frame: light period starts
        self.service.capture_now("schedule")  # settled: daily run before this capture
        self.service.capture_now("schedule")
        daily = self.events("auto_adjust_daily")
        self.assertEqual(len(daily), 1)
        d = daily[0]["details"]
        self.assertEqual(d["parts"], ["white_balance", "focus"])
        self.assertEqual(d["reason"], "lights_on")
        cam = self.service.cfg["camera"]
        self.assertEqual(cam["white_balance"]["mode"], "manual")
        self.assertEqual(cam["focus"]["mode"], "manual")
        st = self.service.auto_adjust_status()
        self.assertEqual(st["wb_lock"]["referenced"], "daily")
        self.assertIsNotNone(st["daily_last_done"])
        # state survives a restart: no second run on the next lit frame
        self.service.stop()
        self.service = CaptureService(self.config_path, self.camera, mock=True)
        self.service.capture_now("schedule")
        self.service.capture_now("schedule")
        self.assertEqual(len(self.events("auto_adjust_daily")), 1)
        self.assertEqual(self.csv_dicts()[-1]["wb_referenced"], "daily")

    def test_manual_captures_never_trigger(self):
        for _ in range(3):
            self.service.capture_now("manual")
        self.assertEqual(self.events("auto_adjust_daily"), [])

    def test_recalibrate_now(self):
        res = self.service.recalibrate_now()
        self.assertTrue(res["ran"])
        self.assertEqual(res["parts"], ["white_balance", "focus"])
        self.assertEqual(self.events("auto_adjust_daily")[0]["details"]["reason"], "manual")


class TestBoundedExposure(Base):
    AA = {"exposure": "bounded", "focus": "locked",
          "bounded_exposure": {"persist_frames": 1, "max_exposure_us": 30000, "target": 140}}

    def test_steps_within_bounds(self):
        self.camera.card = False
        self.service.update_config({"camera": {"exposure": {"exposure_time_us": 3000}}})
        for _ in range(4):
            self.service.capture_now("manual")
        ev = [a for e in self.events("auto_adjust") for a in (e["details"].get("adjustments") or [])]
        self.assertTrue(ev)
        self.assertEqual(ev[0]["part"], "exposure")
        exp = self.service.cfg["camera"]["exposure"]
        self.assertGreater(exp["exposure_time_us"], 3000)
        self.assertLessEqual(exp["exposure_time_us"], 30000)
        self.assertEqual(exp["mode"], "manual")


class TestOneTap(Base):
    def setUp(self):
        super().setUp()
        self.camera.card_box = [0.3, 0.3, 0.7, 0.7]  # card held in the middle of the frame

    def test_card_referenced(self):
        cfg = self.service.set_colour_and_lock(card=True)
        c = cfg["calibration"]
        self.assertEqual(c["referenced"], "card")
        self.assertNotIn("warning", c)
        self.assertEqual(cfg["camera"]["white_balance"]["mode"], "manual")
        self.assertEqual(cfg["camera"]["exposure"]["mode"], "manual")
        self.assertEqual(cfg["camera"]["white_balance"]["colour_gains"], c["colour_gains"])
        ev = self.events("set_colour_lock")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["details"]["referenced"], "card")
        self.assertIn("awb_gains", ev[0]["details"])
        rec = self.service.capture_now("manual")
        self.assertEqual(self.sidecar(rec)["auto_adjust"]["wb_lock"]["referenced"], "card")
        self.assertEqual(self.csv_dicts()[-1]["wb_referenced"], "card")

    def test_awb_referenced_without_card(self):
        self.camera.card = False
        cfg = self.service.set_colour_and_lock(card=True)
        c = cfg["calibration"]
        self.assertEqual(c["referenced"], "awb")
        self.assertEqual(c["colour_gains"], c["awb_gains"])
        self.assertIn("No grey/white card", c["warning"])
        self.assertEqual(self.events("set_colour_lock")[0]["details"]["referenced"], "awb")
        self.assertEqual(self.service.auto_adjust_status()["wb_lock"]["referenced"], "awb")


class TestWeb(Base):
    def setUp(self):
        super().setUp()
        self.client = web.create_app(self.service).test_client()

    def test_roi_api(self):
        r = self.client.post("/api/auto_adjust/roi", json={"roi": [0.5, 0.6, 0.2, 0.1]})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.get_json()["reference_roi"], [0.2, 0.1, 0.5, 0.6])
        self.assertEqual(self.service.cfg["camera"]["auto_adjust"]["reference_roi"], [0.2, 0.1, 0.5, 0.6])
        with open(self.config_path, encoding="utf-8") as f:
            self.assertEqual(yaml.safe_load(f)["camera"]["auto_adjust"]["reference_roi"], [0.2, 0.1, 0.5, 0.6])
        self.assertEqual(self.events("auto_adjust_roi")[-1]["details"]["roi"], [0.2, 0.1, 0.5, 0.6])
        for bad in ({"roi": [0.1, 0.1, 0.2]}, {"roi": [0, 0, 2, 1]}, {"roi": "x"}, {}, None,
                    {"roi": [0.1, 0.1, 0.1001, 0.5]}):
            with self.subTest(bad=bad):
                r = self.client.post("/api/auto_adjust/roi", json=bad)
                self.assertEqual(r.status_code, 400, r.data)
        r = self.client.post("/api/auto_adjust/roi", json={"roi": None})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.service.cfg["camera"]["auto_adjust"]["reference_roi"])

    def test_patch_readout_status_recalibrate_lock(self):
        self.client.post("/api/auto_adjust/roi", json={"roi": CARD_ROI})
        r = self.client.get("/api/auto_adjust/patch")
        self.assertEqual(r.status_code, 200, r.data)
        p = r.get_json()["patch"]
        self.assertTrue(p["valid"], p)
        self.assertGreater(p["error_pct"], 5)
        st = self.client.get("/api/auto_adjust").get_json()
        self.assertIn("hints", st)
        self.assertIn("raw_note", st)
        r = self.client.post("/api/auto_adjust/recalibrate", json={})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.get_json()["parts"], ["focus"])  # defaults: only focus is daily
        r = self.client.post("/api/auto_adjust/set_colour_lock", json={"card": False})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn(r.get_json()["calibration"]["referenced"], ("card", "awb"))
        self.assertIn("auto_adjust", self.client.get("/api/status").get_json())

    def test_settings_mode_change_via_config_api(self):
        r = self.client.post("/api/config", json={"camera": {"auto_adjust": {"white_balance": "daily"}}})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.service.auto_adjust_status()["modes"]["white_balance"], "daily")
        r = self.client.post("/api/config", json={"camera": {"auto_adjust": {"white_balance": "sometimes"}}})
        self.assertEqual(r.status_code, 400)

    def test_index_has_controls(self):
        body = self.client.get("/?nosetup=1").get_data(as_text=True)
        for needle in ('id="aa-wb"', 'camera.auto_adjust.exposure', "/api/auto_adjust/roi", "/api/auto_adjust/set_colour_lock",
                       'id="roi-box"', "Set colour &amp; lock", "/api/auto_adjust/recalibrate"):
            self.assertIn(needle, body)

    def test_setup_wizard_finds_one_tap(self):
        from trellis_cam import setup_wizard

        self.assertTrue(callable(getattr(self.service, setup_wizard.ONE_TAP_METHODS[0])))


if __name__ == "__main__":
    unittest.main()
