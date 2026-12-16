"""Tests for the calibration-support features of the device service (mock camera):
exposure check (histogram + clipping), focus aid, partial calibration with settle check,
event log, settings export/import, clock fields - at service level and through the web app.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_calibration*.py"
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import yaml  # noqa: E402
from PIL import Image  # noqa: E402

from trellis_cam import web  # noqa: E402
from trellis_cam.autoadjust import CSV_FIELDS as AA_CSV_FIELDS  # noqa: E402
from trellis_cam.camera import MockCamera, normalize_parts, wait_settled  # noqa: E402
from trellis_cam.capture import (  # noqa: E402
    CSV_FIELDS,
    EVENT_CSV_FIELDS,
    CaptureService,
    config_diff,
    exposure_stats,
    exposure_warning,
)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _device_isolation import NO_USB, block_real_usb  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-calib-"))
        block_real_usb(self)
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({
                "camera_id": "cal-cam",
                "data_dir": str(self.data),
                "camera": {"resolution": [640, 360], "jpeg_quality": 85},
                "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": NO_USB},
                "live": {"width": 320, "height": 180},
            }, f)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def csv_rows(self, name):
        with open(self.data / name, newline="", encoding="utf-8") as f:
            return list(csv.reader(f))

    def events(self):
        return [e["event"] for e in self.service.read_events(100)]


# ----------------------------------------------------------------------------- exposure check


class TestExposureStats(Base):
    def test_unit_half_white_half_black(self):
        img = Image.new("RGB", (400, 200), (0, 0, 0))
        img.paste((255, 255, 255), (0, 0, 200, 200))
        st = exposure_stats(img)
        self.assertEqual(len(st["Histogram"]), 64)
        self.assertAlmostEqual(st["Histogram"][0], 50, delta=0.5)
        self.assertAlmostEqual(st["Histogram"][-1], 50, delta=0.5)
        self.assertAlmostEqual(st["ClippedHighPct"], 50, delta=0.5)
        self.assertAlmostEqual(st["ClippedLowPct"], 50, delta=0.5)
        self.assertIn("Highlights", exposure_warning(st))
        # one saturated channel counts as clipped high; a dark saturated colour is not "black"
        st = exposure_stats(Image.new("RGB", (100, 50), (255, 40, 0)))
        self.assertEqual(st["ClippedHighPct"], 100)
        self.assertEqual(st["ClippedLowPct"], 0)
        self.assertIsNone(exposure_warning({"ClippedHighPct": 0.5, "ClippedLowPct": 1.0}))
        self.assertIn("Shadows", exposure_warning({"ClippedHighPct": 0.0, "ClippedLowPct": 20.0}))

    def test_sidecar_and_csv_have_stats(self):
        rec = self.service.capture_now("schedule")
        md = rec["metadata"]
        self.assertEqual(len(md["Histogram"]), 64)
        self.assertAlmostEqual(sum(md["Histogram"]), 100, delta=0.5)
        self.assertLess(md["ClippedHighPct"], 1.0)
        self.assertIn("ClippedLowPct", md)
        with open(self.data / rec["path"].replace(".jpg", ".json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["metadata"]["Histogram"], md["Histogram"])
        rows = self.csv_rows("captures.csv")
        self.assertEqual(rows[0], CSV_FIELDS)
        self.assertEqual(rows[0][12], "clipped_high_pct")  # appended after the original 12 columns
        self.assertEqual(rows[0][:12], CSV_FIELDS[:12])  # existing column order unchanged
        self.assertEqual(float(rows[1][12]), md["ClippedHighPct"])
        self.assertEqual(rows[0][13:17], ["storage", "volume_label", "volume_uuid", "migrated_utc"])
        self.assertEqual(rows[0][17:], AA_CSV_FIELDS)  # auto-adjust columns appended after them
        self.assertEqual(rows[1][13], "sd")

    def test_hot_spot_is_detected(self):
        self.camera.hot_spot = True
        rec = self.service.capture_now("manual")
        self.assertGreater(rec["metadata"]["ClippedHighPct"], 1.0)

    def test_existing_csv_with_old_header_keeps_its_columns(self):
        self.data.mkdir(parents=True, exist_ok=True)
        old = CSV_FIELDS[:-1]
        with open(self.data / "captures.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(old)
        self.service.capture_now()
        self.service.capture_now()
        rows = self.csv_rows("captures.csv")
        self.assertEqual(rows[0], old)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(len(r) == len(old) for r in rows))

    def test_preview_stats_saves_nothing(self):
        self.camera.hot_spot = True
        st = self.service.preview_stats()
        self.assertEqual(len(st["Histogram"]), 64)
        self.assertGreater(st["ClippedHighPct"], 1.0)
        self.assertIn("lower", st["warning"])
        self.assertIn("ExposureTime", st["metadata"])
        json.dumps(st)
        self.assertEqual(list(self.data.glob("*/*.jpg")), [])
        self.assertEqual(self.service.status()["capture_count"], 0)
        self.camera.hot_spot = False
        self.assertIsNone(self.service.preview_stats()["warning"])


# ----------------------------------------------------------------------------- focus aid


class TestFocus(Base):
    def fom_at(self, lens):
        self.service.update_config({"camera": {"focus": {"mode": "manual", "lens_position": lens}}})
        return self.service.capture_now()["metadata"]["FocusFoM"]

    def test_fom_peaks_at_true_focus(self):
        true = self.camera._af_lens
        sharp, off, far_off = self.fom_at(true), self.fom_at(true + 0.3), self.fom_at(true + 1.5)
        self.assertGreater(sharp, off)
        self.assertGreater(off, far_off)
        self.assertGreater(sharp, 1500)
        md = self.service.status()["last_capture"]["metadata"]
        self.assertIn("SensorTemperature", md)
        self.assertIn("FocusFoM", md)

    def test_focus_crop_is_full_resolution_centre(self):
        self.service.update_config({"camera": {"resolution": [1280, 720]}})
        jpeg, md = self.camera.focus_crop(640, 360)
        with Image.open(io.BytesIO(jpeg)) as im:
            self.assertEqual(im.size, (640, 360))
        self.assertIsInstance(md["FocusFoM"], int)
        jpeg, _ = self.camera.focus_crop(4000, 4000)  # clamped to the frame
        with Image.open(io.BytesIO(jpeg)) as im:
            self.assertEqual(im.size, (1280, 720))


# ----------------------------------------------------------------------------- calibration


class TestCalibration(Base):
    def test_normalize_parts(self):
        self.assertEqual(normalize_parts(None), ("exposure", "white_balance", "focus"))
        self.assertEqual(normalize_parts([]), ("exposure", "white_balance", "focus"))
        self.assertEqual(normalize_parts(["focus", "exposure"]), ("exposure", "focus"))
        self.assertEqual(normalize_parts("white_balance"), ("white_balance",))
        for bad in (["colour"], 5, {"x": 1}):
            with self.assertRaises(ValueError):
                normalize_parts(bad)

    def test_focus_only_leaves_exposure_and_wb_alone(self):
        cfg = self.service.calibrate(parts=["focus"])
        cam = cfg["camera"]
        self.assertEqual(cam["focus"]["mode"], "manual")
        self.assertEqual(cam["exposure"]["mode"], "auto")
        self.assertEqual(cam["white_balance"]["mode"], "auto")
        self.assertEqual(cfg["calibration"]["parts"], ["focus"])
        self.assertTrue(cfg["calibration"]["settled"])
        self.assertEqual(set(cfg["calibration"]["locked"]), {"focus"})

    def test_exposure_and_wb_only(self):
        cfg = self.service.calibrate(parts=["exposure", "white_balance"])
        cam = cfg["camera"]
        self.assertEqual((cam["exposure"]["mode"], cam["white_balance"]["mode"], cam["focus"]["mode"]),
                         ("manual", "manual", "auto"))

    def test_default_is_all_parts(self):
        cfg = self.service.calibrate()
        self.assertEqual(cfg["calibration"]["parts"], ["exposure", "white_balance", "focus"])
        self.assertEqual({cfg["camera"][k]["mode"] for k in ("exposure", "white_balance", "focus")}, {"manual"})

    def test_invalid_parts(self):
        with self.assertRaises(ValueError):
            self.service.calibrate(parts=["exposure", "iso"])
        self.assertEqual(self.service.cfg["camera"]["exposure"]["mode"], "auto")

    def test_not_settled_is_reported(self):
        self.camera.never_settle = True
        t0 = time.monotonic()
        cfg = self.service.calibrate(parts=["exposure"])
        self.assertFalse(cfg["calibration"]["settled"])
        self.assertGreaterEqual(cfg["calibration"]["settle_s"], MockCamera.SETTLE_TIMEOUT_S - 0.05)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(cfg["camera"]["exposure"]["mode"], "manual")  # values are still locked
        ev = self.service.read_events(1)[0]
        self.assertEqual(ev["event"], "calibrate")
        self.assertFalse(ev["details"]["settled"])

    def test_wait_settled_with_fake_clock(self):
        clock = [0.0]

        def tick():
            return clock[0]

        def stable():
            clock[0] += 0.1
            return {"ExposureTime": 10000, "AnalogueGain": 2.0, "ColourGains": [2.0, 1.5]}

        md, settled, elapsed = wait_settled(stable, ("exposure", "white_balance"), clock=tick)
        self.assertTrue(settled)
        self.assertLess(elapsed, 1.0)

        clock[0] = 0.0
        n = [0]

        def hunting():
            clock[0] += 0.1
            n[0] += 1
            return {"ExposureTime": 10000 * (1.1 if n[0] % 2 else 0.9), "AnalogueGain": 1.0}

        md, settled, elapsed = wait_settled(hunting, ("exposure",), timeout_s=2.0, clock=tick)
        self.assertFalse(settled)
        self.assertGreaterEqual(elapsed, 2.0)

        clock[0] = 0.0
        md, settled, elapsed = wait_settled(stable, ("focus",), clock=tick)  # nothing to check
        self.assertTrue(settled)

        # ColourGains still drifting by >2% -> not settled even though exposure is stable
        clock[0] = 0.0
        n[0] = 0

        def wb_drift():
            clock[0] += 0.1
            n[0] += 1
            return {"ExposureTime": 10000, "AnalogueGain": 1.0, "ColourGains": [2.0 + 0.05 * n[0], 1.5]}

        self.assertFalse(wait_settled(wb_drift, ("exposure", "white_balance"), timeout_s=1.5, clock=tick)[1])
        clock[0] = 0.0
        self.assertTrue(wait_settled(wb_drift, ("exposure",), timeout_s=1.5, clock=tick)[1])


# ----------------------------------------------------------------------------- event log


class TestEvents(Base):
    def test_events_logged(self):
        self.service.start()
        self.service.update_config({"schedule": {"enabled": False}})
        self.service.update_config({"schedule": {"enabled": True}})
        self.service.update_config({"camera": {"exposure": {"mode": "manual", "exposure_time_us": 12345}}})
        self.service.update_config({"camera": {"exposure": {"mode": "manual", "exposure_time_us": 12345}}})  # no-op
        self.service.calibrate(parts=["white_balance"])
        self.service.stop()
        self.assertEqual(self.events(), ["service_start", "schedule_paused", "schedule_resumed", "config_change",
                                         "calibrate", "service_stop"])
        evs = self.service.read_events(100)
        change = evs[3]["details"]["changes"]
        self.assertEqual(change["camera.exposure.exposure_time_us"], [20000, 12345])
        self.assertEqual(change["camera.exposure.mode"], ["auto", "manual"])
        cal = evs[4]["details"]
        self.assertEqual(cal["parts"], ["white_balance"])
        self.assertIn("camera.white_balance.mode", cal["changes"])
        self.assertEqual(evs[0]["details"]["version"], self.service.status()["version"])
        rows = self.csv_rows("events.csv")
        self.assertEqual(rows[0], EVENT_CSV_FIELDS)
        self.assertRegex(rows[1][0], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertIsNotNone(json.loads(rows[1][3]))

    def test_read_events_reads_only_the_tail(self):
        for k in range(400):
            self.service.log_event("config_change", {"k": k, "pad": "x" * 300})
        evs = self.service.read_events(5)
        self.assertEqual([e["details"]["k"] for e in evs], [395, 396, 397, 398, 399])
        self.assertEqual(self.service.read_events(1000)[-1]["details"]["k"], 399)

    def test_config_diff(self):
        d = config_diff({"a": {"b": 1, "c": [1, 2]}, "x": 1}, {"a": {"b": 2, "c": [1, 2]}, "x": 1, "y": 3})
        self.assertEqual(d, {"a.b": [1, 2], "y": [None, 3]})


# ----------------------------------------------------------------------------- export / import


class TestSettingsTransfer(Base):
    def test_export_import_roundtrip(self):
        self.service.update_config({"schedule": {"interval_seconds": 300, "enabled": False},
                                    "camera": {"exposure": {"mode": "manual", "exposure_time_us": 9000}}})
        doc = self.service.export_settings()
        self.assertEqual(set(doc), {"trellis_settings_export", "camera", "schedule"})
        self.assertEqual(doc["trellis_settings_export"]["camera_id"], "cal-cam")
        text = yaml.safe_dump(doc)
        self.assertNotIn("data_dir", text)
        self.assertNotIn("web:", text)

        other_cfg = self.tmp / "other.yaml"
        with open(other_cfg, "w", encoding="utf-8") as f:
            yaml.safe_dump({"camera_id": "other-cam", "data_dir": str(self.tmp / "other"),
                            "storage": {"usb": NO_USB}}, f)
        other = CaptureService(other_cfg, MockCamera(), mock=True)
        res = other.import_settings(yaml.safe_load(text))
        cfg = other.cfg
        self.assertEqual(cfg["camera_id"], "other-cam")
        self.assertEqual(cfg["data_dir"], str(self.tmp / "other"))
        self.assertEqual(cfg["schedule"]["interval_seconds"], 300)
        self.assertTrue(cfg["schedule"]["enabled"])  # pause state is not copied
        self.assertIn("schedule.enabled", res["ignored"])
        self.assertEqual(cfg["camera"]["exposure"]["exposure_time_us"], 9000)
        self.assertIn("camera.exposure.exposure_time_us", res["changes"])
        ev = other.read_events(1)[0]
        self.assertEqual(ev["event"], "config_import")
        self.assertEqual(ev["details"]["source_camera_id"], "cal-cam")

    def test_import_validation(self):
        before = self.service.cfg
        for bad in ([1, 2], {"camera_id": "x"}, {"camera": "manual"},
                    {"camera": {"exposure": {"mode": "sometimes"}}}, {"camera": {"bogus": 1}}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.service.import_settings(bad)
        self.assertEqual(self.service.cfg, before)
        res = self.service.import_settings({"camera": {"jpeg_quality": 90}, "web": {"port": 1}, "data_dir": "/x"})
        self.assertEqual(sorted(res["ignored"]), ["data_dir", "web"])
        self.assertEqual(self.service.cfg["web"], before["web"])


# ----------------------------------------------------------------------------- web (real service)


class TestWebIntegration(Base):
    def setUp(self):
        super().setUp()
        self.app = web.create_app(self.service)
        self.app.testing = True
        self.client = self.app.test_client()

    def test_status_clock_fields(self):
        st = self.client.get("/api/status").get_json()
        self.assertIsInstance(st["rtc_present"], bool)
        self.assertRegex(st["utc_offset"], r"^[+-]\d{2}:\d{2}$")
        self.assertIn("timezone", st)
        self.assertIn("capture_count", st)

    def test_preview_stats_and_focus_crop(self):
        self.camera.hot_spot = True
        j = self.client.get("/api/preview_stats").get_json()
        self.assertEqual(len(j["Histogram"]), 64)
        self.assertTrue(j["warning"])
        r = self.client.get("/api/focus_crop.jpg")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "image/jpeg")
        self.assertGreater(int(r.headers["X-Focus-FoM"]), 0)
        self.assertIn("X-Lens-Position", r.headers)
        with Image.open(io.BytesIO(r.data)) as im:
            self.assertEqual(im.size, (640, 360))
        self.assertEqual(self.service.status()["capture_count"], 0)

    def test_calibrate_api(self):
        j = self.client.post("/api/calibrate", json={"parts": ["focus"]}).get_json()
        self.assertEqual(j["calibration"]["parts"], ["focus"])
        self.assertEqual(j["camera"]["exposure"]["mode"], "auto")
        self.assertEqual(self.client.post("/api/calibrate", json={"parts": ["nope"]}).status_code, 400)
        j = self.client.post("/api/calibrate").get_json()
        self.assertEqual(j["camera"]["exposure"]["mode"], "manual")
        self.assertIn("settled", j["calibration"])
        ev = self.client.get("/api/events?n=2").get_json()["events"]
        self.assertEqual([e["event"] for e in ev], ["calibrate", "calibrate"])

    def test_export_import_api(self):
        r = self.client.get("/api/config/export")
        self.assertEqual(r.status_code, 200)
        self.assertIn("cal-cam_settings.yaml", r.headers["Content-Disposition"])
        doc = yaml.safe_load(r.data)
        self.assertEqual(set(doc), {"trellis_settings_export", "camera", "schedule"})
        r = self.client.get("/api/config/export?format=json")
        self.assertEqual(json.loads(r.data)["camera"]["resolution"], [640, 360])

        doc["camera"]["jpeg_quality"] = 77
        r = self.client.post("/api/config/import", data=yaml.safe_dump(doc), content_type="text/plain")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.get_json()["config"]["camera"]["jpeg_quality"], 77)
        doc["schedule"]["interval_seconds"] = 900
        r = self.client.post("/api/config/import", json=doc)
        self.assertEqual(r.get_json()["changes"]["schedule.interval_seconds"], [600, 900])

        for body, ctype in (("camera: [unclosed", "text/plain"), ("", "text/plain"),
                            (json.dumps({"camera": {"jpeg_quality": 500}}), "application/json"),
                            (json.dumps({"camera_id": "x"}), "application/json")):
            r = self.client.post("/api/config/import", data=body, content_type=ctype)
            self.assertEqual(r.status_code, 400, body)
        self.assertEqual(self.service.cfg["camera"]["jpeg_quality"], 77)

    def test_day_zip_contains_logs(self):
        rec = self.service.capture_now()
        self.service.log_event("calibrate", {"parts": ["focus"]})
        r = self.client.get(f"/download/{rec['day']}.zip", buffered=False)
        data = b"".join(r.response)
        r.close()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIsNone(zf.testzip())
            names = zf.namelist()
            self.assertIn("_meta/captures.csv", names)
            self.assertIn("_meta/events.csv", names)
            self.assertNotIn("_meta/skipped.csv", names)
            self.assertIn(b"calibrate", zf.read("_meta/events.csv"))
        with self.client.get("/download/events.csv") as r:
            self.assertEqual(r.status_code, 200)

    def test_index_has_new_controls_and_stays_offline(self):
        body = self.client.get("/").get_data(as_text=True)
        for needle in ("/api/preview_stats", "/api/focus_crop.jpg", "data-parts=\"focus\"", "/api/config/export",
                       "/api/config/import", "/api/events", "/download/events.csv", "CLOCK_RECHECK_MS"):
            self.assertIn(needle, body)
        self.assertIsNone(re.search(r"https?://(?!www\.w3\.org)", body))


if __name__ == "__main__":
    unittest.main()
