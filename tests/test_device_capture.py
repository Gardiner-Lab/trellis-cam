"""Tests for the device capture service using the mock camera.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device*.py"
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import yaml  # noqa: E402
from PIL import Image  # noqa: E402

from trellis_cam import config as config_mod  # noqa: E402
from trellis_cam.camera import MockCamera, make_camera  # noqa: E402
from trellis_cam.capture import (  # noqa: E402
    CSV_FIELDS,
    CaptureService,
    in_active_hours,
    next_capture_time,
    next_slot,
)

NAME_RE = re.compile(r"^test-cam_\d{8}T\d{6}Z$")


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-test-"))
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        user_cfg = {
            "camera_id": "test-cam",
            "data_dir": str(self.data),
            "schedule": {"interval_seconds": 600},
            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160},
            "live": {"width": 320, "height": 180},
        }
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(user_cfg, f)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestCapture(ServiceTestCase):
    def test_capture_now_writes_all_files(self):
        rec = self.service.capture_now("manual")
        stem = Path(rec["file"]).stem
        self.assertRegex(stem, NAME_RE)
        day = rec["day"]
        self.assertRegex(day, r"^\d{4}-\d{2}-\d{2}$")

        # flat layout: no day folders; the date/time is only in the (UTC) file name
        jpg = self.data / f"{stem}.jpg"
        sidecar = self.data / f"{stem}.json"
        thumb = self.data / ".thumbs" / f"{stem}.jpg"
        self.assertFalse((self.data / day).exists())
        self.assertTrue(jpg.is_file())
        self.assertTrue(sidecar.is_file())
        self.assertTrue(thumb.is_file())
        self.assertEqual(rec["thumb"], f".thumbs/{stem}.jpg")
        self.assertEqual(rec["path"], f"{stem}.jpg")

        with Image.open(jpg) as im:
            self.assertEqual(im.format, "JPEG")
            self.assertEqual(im.size, (640, 360))
        with Image.open(thumb) as im:
            self.assertEqual(im.width, 160)

        with open(sidecar, encoding="utf-8") as f:
            sc = json.load(f)
        for key in ("camera_id", "file", "trigger", "timestamp_utc", "timestamp_local", "ntp_synced",
                    "hostname", "software_version", "resolution", "settings", "metadata"):
            self.assertIn(key, sc)
        self.assertEqual(sc["camera_id"], "test-cam")
        self.assertEqual(sc["trigger"], "manual")
        self.assertEqual(sc["resolution"], [640, 360])
        self.assertRegex(sc["timestamp_utc"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        # file name encodes the UTC timestamp
        ts = sc["timestamp_utc"].replace("-", "").replace(":", "")
        self.assertEqual(stem, f"test-cam_{ts}")
        # local timestamp carries an offset and "day" is the local date
        local = datetime.fromisoformat(sc["timestamp_local"])
        self.assertIsNotNone(local.utcoffset())
        self.assertEqual(local.strftime("%Y-%m-%d"), day)
        self.assertIsInstance(sc["timezone"], str)
        self.assertTrue(sc["timezone"])
        self.assertRegex(sc["utc_offset"], r"^[+-]\d{2}:\d{2}$")
        self.assertEqual(sc["utc_offset"], sc["timestamp_local"][-6:].replace("Z", "+00:00"))
        self.assertEqual(sc["settings"]["jpeg_quality"], 85)
        self.assertIsInstance(sc["metadata"]["ColourGains"], list)
        self.assertIn("ExposureTime", sc["metadata"])
        json.dumps(rec)  # JSON-safe

        # second capture: unique name, csv header only once
        rec2 = self.service.capture_now("schedule")
        self.assertNotEqual(rec["file"], rec2["file"])
        with open(self.data / "captures.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], CSV_FIELDS)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][2], f"{stem}.jpg")
        self.assertEqual(rows[2][3], "schedule")

        st = self.service.status()
        self.assertEqual(st["capture_count"], 2)
        self.assertEqual(st["last_capture"]["file"], rec2["file"])
        self.assertIsNone(st["error"])

    def test_capture_count_and_last_from_disk(self):
        rec = self.service.capture_now()
        other = CaptureService(self.config_path, MockCamera(), mock=True)
        st = other.status()
        self.assertEqual(st["capture_count"], 1)
        self.assertEqual(st["last_capture"]["file"], rec["file"])
        self.assertEqual(st["last_capture"]["thumb"], rec["thumb"])

    def test_legacy_day_folders_are_counted_and_never_moved(self):
        # older data in a YYYY-MM-DD/ folder (local date) next to new flat photos
        legacy = self.data / "2026-01-05"
        legacy.mkdir(parents=True)
        Image.new("RGB", (32, 18)).save(legacy / "test-cam_20260105T120000Z.jpg")
        (legacy / "test-cam_20260105T120000Z.json").write_text(json.dumps({"file": "test-cam_20260105T120000Z.jpg"}))
        other = CaptureService(self.config_path, MockCamera(), mock=True)
        st = other.status()
        self.assertEqual(st["capture_count"], 1)
        self.assertEqual(st["last_capture"]["path"], "2026-01-05/test-cam_20260105T120000Z.jpg")
        self.assertEqual(st["last_capture"]["day"], "2026-01-05")
        self.assertEqual(st["last_capture"]["thumb"], ".thumbs/2026-01-05/test-cam_20260105T120000Z.jpg")
        rec = other.capture_now()  # newer, flat
        self.assertEqual(rec["path"], rec["file"])
        third = CaptureService(self.config_path, MockCamera(), mock=True)
        st = third.status()
        self.assertEqual(st["capture_count"], 2)
        self.assertEqual(st["last_capture"]["file"], rec["file"])
        self.assertTrue((legacy / "test-cam_20260105T120000Z.jpg").is_file())  # untouched

    def test_low_disk_space_skips(self):
        self.service.update_config({"storage": {"min_free_mb": 10 ** 12}})
        with self.assertRaises(RuntimeError):
            self.service.capture_now()
        st = self.service.status()
        self.assertIn("disk", st["error"].lower())
        self.assertEqual(st["capture_count"], 0)

    def test_status_json_safe(self):
        st = self.service.status()
        json.dumps(st)
        for key in ("camera_id", "version", "mock", "enabled", "interval_seconds", "active_hours",
                    "in_active_hours", "next_capture_utc", "last_capture", "capture_count", "disk_free_mb",
                    "error", "time_synced", "now_utc"):
            self.assertIn(key, st)
        self.assertTrue(st["mock"])
        self.assertIsNone(st["last_capture"])
        self.assertRegex(st["next_capture_utc"], r"Z$")

    def test_scheduler_start_stop(self):
        self.service.start()
        time.sleep(0.2)
        st = self.service.status()
        nxt = datetime.strptime(st["next_capture_utc"], "%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual((nxt.minute * 60 + nxt.second) % 600, 0)
        t0 = time.monotonic()
        self.service.update_config({"schedule": {"interval_seconds": 30}})
        time.sleep(0.2)
        nxt = datetime.strptime(self.service.status()["next_capture_utc"], "%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(nxt.second % 30, 0)
        self.service.stop()
        self.assertLess(time.monotonic() - t0, 5)


class TestScheduling(unittest.TestCase):
    def test_next_slot_alignment(self):
        self.assertEqual(next_slot(1000.5, 600), 1200)
        self.assertEqual(next_slot(1200, 600), 1200)
        self.assertEqual(next_slot(1200.001, 600), 1800)
        self.assertEqual(next_slot(17, 10), 20)

    def test_active_hours_plain(self):
        ah = ["06:00", "22:00"]
        self.assertTrue(in_active_hours(datetime(2026, 12, 14, 6, 0), ah))
        self.assertTrue(in_active_hours(datetime(2026, 12, 14, 21, 59), ah))
        self.assertFalse(in_active_hours(datetime(2026, 12, 14, 22, 0), ah))
        self.assertFalse(in_active_hours(datetime(2026, 12, 14, 3, 0), ah))
        self.assertTrue(in_active_hours(datetime(2026, 12, 14, 3, 0), None))

    def test_active_hours_wrap_midnight(self):
        ah = ["22:00", "06:00"]
        self.assertTrue(in_active_hours(datetime(2026, 12, 14, 23, 0), ah))
        self.assertTrue(in_active_hours(datetime(2026, 12, 14, 0, 30), ah))
        self.assertTrue(in_active_hours(datetime(2026, 12, 14, 5, 59), ah))
        self.assertFalse(in_active_hours(datetime(2026, 12, 14, 6, 0), ah))
        self.assertFalse(in_active_hours(datetime(2026, 12, 14, 12, 0), ah))

    def test_next_capture_time_skips_inactive(self):
        now = datetime(2026, 12, 14, 12, 0, 5).timestamp()
        t = next_capture_time(now, 600, ["13:00", "14:00"])
        local = datetime.fromtimestamp(t)
        self.assertTrue(in_active_hours(local, ["13:00", "14:00"]))
        self.assertEqual(t % 600, 0)
        self.assertLessEqual(t - datetime(2026, 12, 14, 13, 0).timestamp(), 600)

        # wrapping window, now inside -> next aligned slot
        now = datetime(2026, 12, 14, 23, 0, 1).timestamp()
        t = next_capture_time(now, 60, ["22:00", "06:00"])
        self.assertEqual(t, next_slot(now, 60))


class TestConfig(ServiceTestCase):
    def test_update_config_validation(self):
        bad = [
            {"schedule": {"interval_seconds": 5}},
            {"schedule": {"interval_seconds": "abc"}},
            {"schedule": {"enabled": "maybe"}},
            {"schedule": {"active_hours": ["25:00", "06:00"]}},
            {"camera": {"exposure": {"mode": "sometimes"}}},
            {"camera": {"focus": {"mode": "fixed"}}},
            {"camera": {"white_balance": {"colour_gains": [1.0]}}},
            {"camera": {"jpeg_quality": 101}},
            {"camera": {"nonsense": 1}},
            {"camera_id": "bad id/../x"},
            {"bogus": True},
        ]
        before = self.config_path.read_text(encoding="utf-8")
        for patch in bad:
            with self.subTest(patch=patch):
                with self.assertRaises(ValueError):
                    self.service.update_config(patch)
        self.assertEqual(self.config_path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.service.cfg["schedule"]["interval_seconds"], 600)

    def test_update_config_applies_and_saves(self):
        cfg = self.service.update_config({
            "schedule": {"interval_seconds": "120", "active_hours": ["22:00", "6:00"]},
            "camera": {"exposure": {"mode": "manual", "exposure_time_us": 10000}},
        })
        self.assertEqual(cfg["schedule"]["interval_seconds"], 120)
        self.assertEqual(cfg["schedule"]["active_hours"], ["22:00", "06:00"])
        self.assertEqual(cfg["camera"]["exposure"]["mode"], "manual")
        on_disk = config_mod.load(self.config_path)
        self.assertEqual(on_disk["schedule"]["interval_seconds"], 120)
        self.assertEqual(on_disk["camera"]["exposure"]["exposure_time_us"], 10000)
        self.assertEqual(self.camera._cam_cfg["exposure"]["mode"], "manual")

    def test_calibrate_sets_manual(self):
        cfg = self.service.calibrate()
        cam = cfg["camera"]
        self.assertEqual(cam["exposure"]["mode"], "manual")
        self.assertEqual(cam["white_balance"]["mode"], "manual")
        self.assertEqual(cam["focus"]["mode"], "manual")
        self.assertIsInstance(cam["exposure"]["exposure_time_us"], int)
        self.assertEqual(len(cam["white_balance"]["colour_gains"]), 2)
        on_disk = config_mod.load(self.config_path)
        self.assertEqual(on_disk["camera"]["focus"]["mode"], "manual")
        rec = self.service.capture_now()
        self.assertEqual(rec["metadata"]["ExposureTime"], cam["exposure"]["exposure_time_us"])


class TestCamera(ServiceTestCase):
    def test_make_camera_mock(self):
        self.assertIsInstance(make_camera(True), MockCamera)

    def test_preview_jpeg(self):
        data = self.camera.preview_jpeg(200)
        self.assertTrue(data.startswith(b"\xff\xd8"))
        import io

        with Image.open(io.BytesIO(data)) as im:
            self.assertEqual(im.width, 200)

    def test_live_stream_yields_jpegs_and_captures_still_work(self):
        frames_a, frames_b = [], []

        def viewer(out, n):
            with self.camera.live_stream() as frames:
                for frame in frames:
                    out.append(frame)
                    if len(out) >= n:
                        break

        tb = threading.Thread(target=viewer, args=(frames_b, 3))
        tb.start()
        with self.camera.live_stream() as frames:
            self.assertGreaterEqual(self.camera.viewer_count, 1)
            rec = self.service.capture_now()  # capture while streaming
            for frame in frames:
                frames_a.append(frame)
                if len(frames_a) >= 3:
                    break
        tb.join(timeout=10)
        self.assertFalse(tb.is_alive())
        self.assertTrue((self.data / rec["path"]).is_file())
        for f in frames_a + frames_b:
            self.assertTrue(f.startswith(b"\xff\xd8"))
            self.assertTrue(f.rstrip(b"\x00").endswith(b"\xff\xd9"))
        self.assertEqual(self.camera.viewer_count, 0)
        self.assertIsNone(self.camera._stream_thread)


class TestSkipDark(ServiceTestCase):
    def _jpgs(self):
        return list(self.data.glob("*.jpg")) + list(self.data.glob("[0-9]*-*-*/*.jpg"))  # flat + legacy

    def test_bright_scheduled_frame_is_kept(self):
        rec = self.service.capture_now("schedule")
        self.assertNotIn("skipped", rec)
        self.assertEqual(len(self._jpgs()), 1)
        self.assertIn("MeanBrightness", rec["metadata"])
        st = self.service.status()
        self.assertGreater(st["last_light"]["brightness"], 10)
        self.assertEqual(st["skipped_dark_count"], 0)

    def test_dark_scheduled_frame_is_skipped_and_logged(self):
        self.camera.scene_light = 0.01  # lights off
        rec = self.service.capture_now("schedule")
        self.assertTrue(rec["skipped"])
        self.assertEqual(self._jpgs(), [])
        self.assertFalse((self.data / ".capture-tmp.jpg").exists())
        with open(self.data / "skipped.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["reason"])
        st = self.service.status()
        self.assertEqual(st["skipped_dark_count"], 1)
        self.assertEqual(st["capture_count"], 0)

    def test_dark_with_auto_exposure_caught_by_lux(self):
        # Auto exposure brightens a dim scene, so brightness alone would pass; lux catches it.
        self.service.update_config({"schedule": {"skip_dark": {"min_brightness": 0}}})
        self.camera.scene_light = 0.005
        rec = self.service.capture_now("schedule")
        self.assertTrue(rec.get("skipped"))
        self.assertIn("lux", rec["reason"])

    def test_manual_capture_never_skipped(self):
        self.camera.scene_light = 0.01
        rec = self.service.capture_now("manual")
        self.assertNotIn("skipped", rec)
        self.assertEqual(len(self._jpgs()), 1)

    def test_disabled(self):
        self.service.update_config({"schedule": {"skip_dark": {"enabled": False}}})
        self.camera.scene_light = 0.01
        rec = self.service.capture_now("schedule")
        self.assertNotIn("skipped", rec)

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.service.update_config({"schedule": {"skip_dark": {"min_brightness": 300}}})
        with self.assertRaises(ValueError):
            self.service.update_config({"schedule": {"skip_dark": {"min_lux": -1}}})


if __name__ == "__main__":
    unittest.main()
