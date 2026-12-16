"""Tests for multi-frame averaging and RAW (DNG) capture on the device, using the mock camera.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_averaging*.py"
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import numpy as np  # noqa: E402
import yaml  # noqa: E402
from PIL import Image  # noqa: E402

from trellis_cam import capture as capture_mod  # noqa: E402
from trellis_cam import config as config_mod  # noqa: E402
from trellis_cam import web  # noqa: E402
from trellis_cam.camera import CaptureAborted, MockCamera, averaging_peak_mb  # noqa: E402
from trellis_cam.capture import (  # noqa: E402
    SMALL_BOARD_MAX_FRAMES,
    CaptureService,
    effective_frames,
    raw_size_mb,
    storage_estimate,
    validate_config,
)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _device_isolation import NO_USB, block_real_usb  # noqa: E402

W, H = 640, 360
SMALL_BOARD = 420.0  # MemTotal (MiB) of a Pi Zero 2 W
BIG_BOARD = 950.0  # a "1 GB" Pi 5


def flat_noise(img: Image.Image) -> float:
    """Noise (std) of a flat wall region: left of the plant, below the label bar. The wall has
    a purely vertical gradient, so subtracting each row's mean leaves only the noise."""
    a = np.asarray(img.convert("L"), dtype=np.float64)
    h, w = a.shape
    region = a[int(h * 0.30):int(h * 0.50), int(w * 0.05):int(w * 0.25)]
    return float((region - region.mean(axis=1, keepdims=True)).std())


class Base(unittest.TestCase):
    extra_cfg: dict = {}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-avg-"))
        block_real_usb(self)
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        cfg = {
            "camera_id": "avg-cam",
            "data_dir": str(self.data),
            "camera": {"resolution": [W, H], "jpeg_quality": 85,
                       "exposure": {"mode": "manual", "exposure_time_us": 15000, "analogue_gain": 1.0}},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": NO_USB},
            "live": {"width": 320, "height": 180},
        }
        cfg = config_mod.deep_merge(cfg, self.extra_cfg)
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f)
        self.mem = mock.patch.object(capture_mod, "mem_total_mb", return_value=BIG_BOARD)
        self.mem.start()
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        self.mem.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sidecar(self, rec) -> dict:
        p = self.data / rec["day"] / (Path(rec["file"]).stem + ".json")
        return json.loads(p.read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------- averaging


class TestAveragingNoise(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-noise-"))
        self.cam = MockCamera()
        self.cam.noise_sigma = 8.0
        self.cam.configure({"resolution": [W, H], "exposure": {"mode": "manual", "exposure_time_us": 15000,
                                                               "analogue_gain": 1.0}}, {"width": 320, "height": 180})

    def tearDown(self):
        self.cam.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_averaging_8_frames_reduces_noise_by_sqrt8(self):
        n1 = np.mean([flat_noise(self.cam.capture(self.tmp / f"a{i}.jpg", 95, frames=1)[1]) for i in range(3)])
        n8 = np.mean([flat_noise(self.cam.capture(self.tmp / f"b{i}.jpg", 95, frames=8)[1]) for i in range(3)])
        ratio = n8 / n1
        self.assertGreater(n1, 5.0)  # sanity: the mock really is noisy
        self.assertAlmostEqual(ratio, 1 / np.sqrt(8), delta=0.06, msg=f"noise {n1:.2f} -> {n8:.2f} (ratio {ratio:.3f})")

    def test_frame_count_and_metadata(self):
        before = self.cam.frames_grabbed
        md, img = self.cam.capture(self.tmp / "c.jpg", 90, frames=4)
        self.assertEqual(self.cam.frames_grabbed - before, 4)
        self.assertEqual(md["AveragedFrames"], 4)
        self.assertGreater(md["AveragingSpanS"], 0)
        self.assertIn("AveragingEvSpreadPct", md)
        self.assertEqual(img.size, (W, H))
        self.assertTrue((self.tmp / "c.jpg").is_file())

    def test_frames_clamped_to_16(self):
        before = self.cam.frames_grabbed
        md, _ = self.cam.capture(self.tmp / "d.jpg", 90, frames=99)
        self.assertEqual(self.cam.frames_grabbed - before, 16)
        self.assertEqual(md["AveragedFrames"], 16)

    def test_check_first_aborts_after_one_frame(self):
        before = self.cam.frames_grabbed
        seen = []

        def check(img, md):
            seen.append((img.size, md.get("Lux")))
            return "too dark"

        with self.assertRaises(CaptureAborted) as cm:
            self.cam.capture(self.tmp / "e.jpg", 90, frames=8, raw_path=self.tmp / "e.dng", check_first=check)
        self.assertEqual(cm.exception.reason, "too dark")
        self.assertEqual(self.cam.frames_grabbed - before, 1)
        self.assertEqual(len(seen), 1)
        self.assertFalse((self.tmp / "e.jpg").exists())
        self.assertFalse((self.tmp / "e.dng").exists())

    def test_peak_memory_estimate(self):
        # 12 MP, 8 frames: uint16 accumulator 72 MB + uint8 result 36 MB + PIL copy 36 MB
        self.assertAlmostEqual(averaging_peak_mb(4608, 2592, 8), 143.3, delta=0.5)
        self.assertLess(averaging_peak_mb(4608, 2592, 1), averaging_peak_mb(4608, 2592, 2))
        self.assertEqual(averaging_peak_mb(4608, 2592, 4), averaging_peak_mb(4608, 2592, 16))  # independent of N


class TestAveragingService(Base):
    def test_sidecar_fields_and_timestamp(self):
        self.service.update_config({"camera": {"averaging": {"frames": 4}}})
        rec = self.service.capture_now("manual")
        side = self.sidecar(rec)
        md = side["metadata"]
        self.assertEqual(md["AveragedFrames"], 4)
        self.assertGreater(md["AveragingSpanS"], 0)
        self.assertNotIn("AveragingWithAutoExposure", md)  # exposure is manual
        self.assertIsNone(side["raw_file"])
        # file name and timestamps use FrameWallTime (middle of the burst)
        utc = datetime.fromtimestamp(md["FrameWallTime"], timezone.utc)
        self.assertEqual(side["timestamp_utc"], utc.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertIn(utc.strftime("%Y%m%dT%H%M%SZ"), side["file"])
        self.assertEqual(side["settings"]["averaging"], {"frames": 4})
        # the existing pipeline ran on the averaged image
        self.assertIn("Histogram", md)
        self.assertIn("MeanBrightness", md)
        self.assertTrue((self.data / ".thumbs" / rec["day"] / side["file"]).is_file())

    def test_single_frame_default(self):
        rec = self.service.capture_now("manual")
        md = self.sidecar(rec)["metadata"]
        self.assertEqual(md["AveragedFrames"], 1)
        self.assertNotIn("AveragingSpanS", md)

    def test_auto_exposure_is_flagged(self):
        self.service.update_config({"camera": {"averaging": {"frames": 2}, "exposure": {"mode": "auto"}}})
        md = self.sidecar(self.service.capture_now("manual"))["metadata"]
        self.assertTrue(md["AveragingWithAutoExposure"])
        st = self.service.status()
        self.assertIn("AUTO exposure", st["averaging_warning"])
        self.assertEqual(st["averaging_frames_effective"], 2)

    def test_dark_skip_decided_on_first_frame(self):
        self.service.update_config({"camera": {"averaging": {"frames": 8}, "raw": {"enabled": True}}})
        self.camera.scene_light = 0.02
        before = self.camera.frames_grabbed
        res = self.service.capture_now("schedule")
        self.assertTrue(res.get("skipped"))
        self.assertEqual(self.camera.frames_grabbed - before, 1)  # not 8
        self.assertEqual(list(self.data.glob("20*/*.jpg")), [])
        self.assertEqual(list(self.data.glob("**/*.dng")), [])  # incl. the temp file
        with open(self.data / "skipped.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1)
        self.assertLess(float(rows[0]["brightness"]), 10)
        # a manual capture is never skipped and grabs all frames
        before = self.camera.frames_grabbed
        rec = self.service.capture_now("manual")
        self.assertEqual(self.camera.frames_grabbed - before, 8)
        self.assertFalse(rec.get("skipped"))

    def test_ram_cap_on_small_board(self):
        self.service.update_config({"camera": {"averaging": {"frames": 8}}})
        with mock.patch.object(capture_mod, "mem_total_mb", return_value=SMALL_BOARD), \
                self.assertLogs("trellis_cam.capture", level="WARNING") as logs:
            before = self.camera.frames_grabbed
            rec = self.service.capture_now("manual")
            st = self.service.status()
        self.assertEqual(self.camera.frames_grabbed - before, SMALL_BOARD_MAX_FRAMES)
        md = self.sidecar(rec)["metadata"]
        self.assertEqual(md["AveragedFrames"], SMALL_BOARD_MAX_FRAMES)
        self.assertEqual(md["AveragingRequestedFrames"], 8)
        self.assertTrue(any("capped" in m for m in logs.output))
        self.assertEqual(st["averaging_frames"], 8)
        self.assertEqual(st["averaging_frames_effective"], SMALL_BOARD_MAX_FRAMES)
        self.assertIn("capped", st["averaging_warning"])

    def test_effective_frames(self):
        self.assertEqual(effective_frames(8, None), (8, None))
        self.assertEqual(effective_frames(8, BIG_BOARD), (8, None))
        self.assertEqual(effective_frames(4, SMALL_BOARD), (4, None))
        n, warn = effective_frames(16, SMALL_BOARD)
        self.assertEqual(n, SMALL_BOARD_MAX_FRAMES)
        self.assertIn("RAM", warn)


# ----------------------------------------------------------------------------- RAW


class TestRaw(Base):
    def test_raw_written_with_sidecar(self):
        self.service.update_config({"camera": {"raw": {"enabled": True}}})
        rec = self.service.capture_now("manual")
        side = self.sidecar(rec)
        stem = Path(side["file"]).stem
        self.assertEqual(side["raw_file"], f"{stem}.dng")
        self.assertTrue(side["mock_raw"])
        dng = self.data / rec["day"] / f"{stem}.dng"
        self.assertTrue(dng.is_file())
        with Image.open(dng) as im:  # mock: a 16-bit TIFF under the .dng name
            self.assertEqual(im.format, "TIFF")
            self.assertEqual(im.size, (W, H))
            self.assertIn(im.mode, ("I;16", "I;16L", "I"))
        self.assertNotIn("RawSaved", side["metadata"])
        self.assertFalse((self.data / ".capture-tmp.dng").exists())
        self.assertEqual(self.service.status()["raw_saved_count"], 1)
        self.assertEqual(rec["raw_file"], dng.name)

    def test_raw_with_averaging_uses_first_frame(self):
        self.service.update_config({"camera": {"raw": {"enabled": True}, "averaging": {"frames": 4}}})
        side = self.sidecar(self.service.capture_now("manual"))
        self.assertEqual(side["metadata"]["AveragedFrames"], 4)
        self.assertTrue((self.data / side["timestamp_local"][:10] / side["raw_file"]).is_file())

    def test_every_n(self):
        self.service.update_config({"camera": {"raw": {"enabled": True, "every_n": 3}}})
        raws = [self.sidecar(self.service.capture_now("manual"))["raw_file"] is not None for _ in range(5)]
        self.assertEqual(raws, [True, False, False, True, False])
        self.assertEqual(len(list(self.data.glob("20*/*.dng"))), 2)

    def test_raw_disabled_by_default(self):
        side = self.sidecar(self.service.capture_now("manual"))
        self.assertIn("raw_file", side)
        self.assertIsNone(side["raw_file"])
        self.assertNotIn("mock_raw", side)
        self.assertEqual(list(self.data.glob("**/*.dng")), [])

    def test_low_disk_skips_only_the_dng(self):
        self.service.update_config({"camera": {"raw": {"enabled": True}}, "storage": {"min_free_mb": 100}})
        with mock.patch.object(capture_mod, "_disk_free_mb", return_value=100.2):  # DNG here ~0.46 MB
            rec = self.service.capture_now("manual")
        side = self.sidecar(rec)
        self.assertIsNone(side["raw_file"])
        self.assertIn("DNG skipped", side["metadata"]["RawError"])
        self.assertTrue((self.data / rec["path"]).is_file())
        # still due: the next capture with enough space gets the DNG
        with mock.patch.object(capture_mod, "_disk_free_mb", return_value=10000.0):
            side = self.sidecar(self.service.capture_now("manual"))
        self.assertIsNotNone(side["raw_file"])

    def test_raw_refused_on_small_board(self):
        with mock.patch.object(capture_mod, "mem_total_mb", return_value=SMALL_BOARD):
            with self.assertRaisesRegex(ValueError, "at least 1 GB RAM"):
                self.service.update_config({"camera": {"raw": {"enabled": True}}})
            # import goes through the same validation
            doc = self.service.export_settings()
            doc["camera"]["raw"]["enabled"] = True
            with self.assertRaisesRegex(ValueError, "camera.raw.enabled"):
                self.service.import_settings(doc)
        self.assertFalse(self.service.cfg["camera"]["raw"]["enabled"])

    def test_startup_on_small_board_disables_raw(self):
        cfg = yaml.safe_load(self.config_path.read_text(encoding="utf-8"))
        cfg.setdefault("camera", {})["raw"] = {"enabled": True, "every_n": 2}
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        cam = MockCamera()
        with mock.patch.object(capture_mod, "mem_total_mb", return_value=SMALL_BOARD):
            svc = CaptureService(self.config_path, cam, mock=True)
        try:
            self.assertFalse(svc.cfg["camera"]["raw"]["enabled"])
            self.assertFalse(cam.raw_supported)
        finally:
            svc.stop()
            cam.close()

    def test_toggling_raw_reconfigures_camera(self):
        n = self.camera.reconfigure_count
        self.service.update_config({"camera": {"raw": {"enabled": True}}})
        self.assertEqual(self.camera.reconfigure_count, n + 1)
        self.assertTrue(self.camera.raw_supported)
        self.service.update_config({"camera": {"raw": {"every_n": 5}}})  # no stream change
        self.assertEqual(self.camera.reconfigure_count, n + 1)

    def test_storage_estimate(self):
        cfg = self.service.cfg
        cfg["camera"]["resolution"] = [4608, 2592]
        cfg["schedule"]["interval_seconds"] = 600
        cfg["camera"]["raw"] = {"enabled": True, "every_n": 1}
        est = storage_estimate(cfg, free_mb=20000, jpeg_mb=5.0)
        self.assertEqual(est["shots_per_day"], 144.0)
        self.assertAlmostEqual(raw_size_mb([4608, 2592]), 23.9, delta=0.1)
        self.assertAlmostEqual(est["raw_mb_per_day"], 144 * 23.9, delta=10)  # ~3.4 GB/day
        self.assertLess(est["days_remaining"], 14)
        cfg["camera"]["raw"]["every_n"] = 6
        cfg["schedule"]["active_hours"] = ["06:00", "18:00"]
        est = storage_estimate(cfg, free_mb=20000, jpeg_mb=5.0)
        self.assertEqual(est["shots_per_day"], 72.0)
        self.assertAlmostEqual(est["raw_mb_per_day"], 12 * 23.9, delta=5)


# ----------------------------------------------------------------------------- validation / export


class TestValidation(Base):
    def test_validation_errors(self):
        bad = [
            ({"camera": {"averaging": {"frames": 0}}}, "camera.averaging.frames must be >= 1"),
            ({"camera": {"averaging": {"frames": 17}}}, "camera.averaging.frames must be <= 16"),
            ({"camera": {"averaging": {"frames": 2.5}}}, "whole number"),
            ({"camera": {"averaging": {"frames": "many"}}}, "camera.averaging.frames must be a number"),
            ({"camera": {"averaging": 4}}, "must be a mapping"),
            ({"camera": {"raw": {"enabled": "maybe"}}}, "camera.raw.enabled must be true or false"),
            ({"camera": {"raw": {"every_n": 0}}}, "camera.raw.every_n must be >= 1"),
            ({"camera": {"raw": {"bogus": 1}}}, "unknown setting 'camera.raw.bogus'"),
        ]
        for patch, msg in bad:
            with self.assertRaises(ValueError, msg=patch) as cm:
                self.service.update_config(patch)
            self.assertIn(msg, str(cm.exception), patch)
        self.assertEqual(self.service.cfg["camera"]["averaging"], {"frames": 1})

    def test_validate_normalizes(self):
        cfg = config_mod.deep_merge(config_mod.DEFAULTS, {"camera": {"averaging": {"frames": "8"},
                                                                     "raw": {"enabled": "yes", "every_n": "3"}}})
        out = validate_config(cfg, mem_mb=None)
        self.assertEqual(out["camera"]["averaging"]["frames"], 8)
        self.assertEqual(out["camera"]["raw"], {"enabled": True, "every_n": 3})

    def test_export_import_include_new_keys(self):
        self.service.update_config({"camera": {"averaging": {"frames": 8}, "raw": {"enabled": True, "every_n": 4}}})
        doc = self.service.export_settings()
        self.assertEqual(doc["camera"]["averaging"], {"frames": 8})
        self.assertEqual(doc["camera"]["raw"], {"enabled": True, "every_n": 4})
        self.service.update_config({"camera": {"averaging": {"frames": 1}, "raw": {"enabled": False}}})
        res = self.service.import_settings(json.loads(json.dumps(doc)))
        self.assertIn("camera.averaging.frames", res["changes"])
        self.assertEqual(self.service.cfg["camera"]["averaging"]["frames"], 8)
        self.assertTrue(self.service.cfg["camera"]["raw"]["enabled"])


# ----------------------------------------------------------------------------- web


class TestWebRaw(Base):
    def setUp(self):
        super().setUp()
        self.app = web.create_app(self.service)
        self.app.testing = True
        self.client = self.app.test_client()

    def zip_names(self, url):
        r = self.client.get(url, buffered=False)
        self.assertEqual(r.status_code, 200)
        data = b"".join(r.response)
        disp = r.headers["Content-Disposition"]
        r.close()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIsNone(zf.testzip())
            return zf.namelist(), disp

    def test_raw_routes(self):
        self.client.post("/api/config", json={"camera": {"raw": {"enabled": True}, "averaging": {"frames": 2}}})
        rec = self.client.post("/api/capture").get_json()
        day, stem = rec["day"], Path(rec["file"]).stem
        self.assertEqual(rec["raw_url"], f"/frames/{day}/{stem}.dng")

        st = self.client.get("/api/status").get_json()
        self.assertEqual(st["last_capture"]["raw_url"], f"/frames/{day}/{stem}.dng")
        self.assertEqual(st["last_capture"]["metadata"]["AveragedFrames"], 2)
        for k in ("averaging_frames", "averaging_frames_effective", "raw_enabled", "raw_every_n", "raw_supported",
                  "storage_estimate", "disk_free_mb", "capture_count", "last_capture"):
            self.assertIn(k, st)
        self.assertTrue(st["raw_enabled"])
        self.assertTrue(st["raw_supported"])

        r = self.client.get(f"/frames/{day}/{stem}.dng")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, (self.data / day / f"{stem}.dng").read_bytes())
        r.close()
        r = self.client.get(f"/frames/{day}/{stem}.dng?dl=1")
        self.assertIn("attachment", r.headers["Content-Disposition"])
        r.close()
        self.assertEqual(self.client.get(f"/thumbs/{day}/{stem}.dng").status_code, 404)

        days = self.client.get("/api/days").get_json()["days"]
        self.assertEqual(days[0]["raw_count"], 1)
        self.assertEqual(days[0]["zip_raw_url"], f"/download/{day}.zip?raw=1")
        frames = self.client.get(f"/api/days/{day}").get_json()
        self.assertEqual(frames["frames"][0]["raw_url"], f"/frames/{day}/{stem}.dng")
        self.assertEqual(frames["raw_count"], 1)

        names, disp = self.zip_names(f"/download/{day}.zip")
        self.assertIn(f"{day}/{stem}.jpg", names)
        self.assertNotIn(f"{day}/{stem}.dng", names)  # default: no RAW (size)
        self.assertNotIn("with_raw", disp)
        names, disp = self.zip_names(f"/download/{day}.zip?raw=1")
        self.assertIn(f"{day}/{stem}.dng", names)
        self.assertIn(f"{day}/{stem}.jpg", names)
        self.assertIn("with_raw", disp)

    def test_no_raw_url_without_dng(self):
        rec = self.client.post("/api/capture").get_json()
        self.assertIsNone(rec["raw_url"])
        frames = self.client.get(f"/api/days/{rec['day']}").get_json()
        self.assertIsNone(frames["frames"][0]["raw_url"])
        self.assertIsNone(frames["zip_raw_url"])

    def test_filename_regex(self):
        for ok in ("cam_20261201T080000Z.dng", "cam_20261201T080000Z.jpg", "cam_20261201T080000Z.json",
                   "cam_20261201T080000Z_2.dng"):
            self.assertTrue(web.NAME_RE.match(ok), ok)
        for bad in ("cam.dngx", "cam.DNG.exe", ".capture-tmp.dng", "../x.dng", "x.tif", "cam.dng/.."):
            self.assertFalse(web.NAME_RE.match(bad) and ".." not in bad, bad)
        rec = self.client.post("/api/capture").get_json()
        self.assertEqual(self.client.get(f"/frames/{rec['day']}/..%2Fsecret.dng").status_code, 404)
        self.assertEqual(self.client.get(f"/frames/{rec['day']}/missing.dng").status_code, 404)

    def test_validation_error_via_api(self):
        r = self.client.post("/api/config", json={"camera": {"averaging": {"frames": 32}}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("camera.averaging.frames", r.get_json()["error"])
        with mock.patch.object(capture_mod, "mem_total_mb", return_value=SMALL_BOARD):
            r = self.client.post("/api/config", json={"camera": {"raw": {"enabled": True}}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("1 GB", r.get_json()["error"])

    def test_export_contains_new_keys(self):
        body = self.client.get("/api/config/export").get_data(as_text=True)
        doc = yaml.safe_load(body)
        self.assertEqual(doc["camera"]["averaging"], {"frames": 1})
        self.assertEqual(doc["camera"]["raw"], {"enabled": False, "every_n": 1})

    def test_index_has_controls(self):
        body = self.client.get("/").get_data(as_text=True)
        for needle in ('data-path="camera.averaging.frames"', 'data-path="camera.raw.enabled"',
                       'data-path="camera.raw.every_n"', "day-zip-raw", "v-raw", "AveragedFrames", "raw_url"):
            self.assertIn(needle, body)


if __name__ == "__main__":
    unittest.main()
