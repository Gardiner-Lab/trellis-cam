"""Picamera2Camera averaging / RAW logic against a fake ``picamera2`` + ``libcamera`` module.

This does not prove the real Picamera2 API behaves the same (see the hardware notes in the
report), but it exercises the request handling: consecutive requests, one buffer held at a time,
in-place accumulation through MappedArray views with stride padding, dark abort after the first
frame and the DNG written from the first frame's copied raw buffer after release.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_picamera2*.py"
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

W, H, PAD = 64, 48, 8  # PAD: stride padding columns + an alpha-like 4th byte are NOT used (BGR888 = 3 ch)


class FakeRequest:
    def __init__(self, cam, idx):
        self.cam, self.idx = cam, idx
        rng = np.random.default_rng(idx)
        base = np.full((H, W + PAD, 3), 100, np.int16)
        base[:, W:, :] = 255  # padding garbage must never reach the image
        noise = rng.integers(-20, 21, size=(H, W, 1), dtype=np.int16)
        base[:, :W, :] += noise
        self.main = np.clip(base, 0, 255).astype(np.uint8)
        self.md = {"ExposureTime": 10000, "AnalogueGain": 1.0, "Lux": cam.lux, "SensorTimestamp": idx}
        self.config = {"raw": {"format": "SRGGB10", "size": (W, H), "stride": W * 2}}
        self.released = False

    def get_metadata(self):
        return dict(self.md)

    def make_array(self, name):
        assert not self.released
        return self.main.copy()[:, :W, :]

    def make_buffer(self, name):
        assert name == "raw" and not self.released
        self.cam.raw_copied_from.append(self.idx)
        return np.full(W * H * 2, 7, np.uint8)

    def release(self):
        assert not self.released, "released twice"
        self.released = True
        self.cam.held -= 1


class FakeMappedArray:
    def __init__(self, request, name):
        self.request = request

    def __enter__(self):
        assert not self.request.released
        self.array = self.request.main  # (H, W + PAD, 3) view with padding
        return self

    def __exit__(self, *a):
        return False


class FakeHelpers:
    def __init__(self, cam):
        self.cam = cam

    def save_dng(self, buf, metadata, config, filename):
        assert self.cam.held == 0, "DNG must be written after the request is released"
        Path(filename).write_bytes(b"II*\x00" + bytes(buf[:16]))
        self.cam.dng_written.append(filename)


class FakePicamera2:
    instances = []

    def __init__(self):
        self.camera_properties = {"PixelArraySize": (W, H), "Model": "imx708"}
        self.sensor_format = "SRGGB10_CSI2P"
        self.camera_controls = {}
        self.camera_config = None
        self.configs = []
        self.grabbed = 0
        self.held = 0
        self.max_held = 0
        self.lux = 300.0
        self.raw_copied_from = []
        self.dng_written = []
        self.helpers = FakeHelpers(self)
        self.reject_raw = False
        FakePicamera2.instances.append(self)

    def create_still_configuration(self, **kw):
        if self.reject_raw and kw.get("raw") is not None:
            raise RuntimeError("no raw")
        return kw

    def configure(self, cfg):
        self.configs.append(cfg)
        self.camera_config = {"main": {"size": cfg["main"]["size"]}}
        if cfg.get("raw") is not None:
            self.camera_config["raw"] = dict(cfg["raw"], format=cfg["raw"].get("format", "SRGGB10_CSI2P"))

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass

    def set_controls(self, c):
        pass

    def capture_metadata(self):
        return {}

    def capture_request(self):
        assert self.held == 0, "only one request may be held at a time"
        self.grabbed += 1
        self.held += 1
        self.max_held = max(self.max_held, self.held)
        return FakeRequest(self, self.grabbed)


def fake_modules():
    pc = types.ModuleType("picamera2")
    pc.Picamera2 = FakePicamera2
    pc.MappedArray = FakeMappedArray
    lc = types.ModuleType("libcamera")
    lc.Transform = lambda hflip=0, vflip=0: ("T", hflip, vflip)
    lc.controls = types.SimpleNamespace()
    return {"picamera2": pc, "libcamera": lc}


class Picamera2CaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-fakepc-"))
        self.mods = mock.patch.dict(sys.modules, fake_modules())
        self.mods.start()
        from trellis_cam.camera import Picamera2Camera

        self.cam = Picamera2Camera()
        self.cam._is_pi5 = lambda: True
        self.pc = self.cam.picam2

    def tearDown(self):
        self.mods.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def configure(self, raw=False):
        self.cam.configure({"resolution": [W, H], "raw": {"enabled": raw, "every_n": 1}, "focus": {"mode": "manual"}},
                           {"width": 32, "height": 24})

    def test_average_consecutive_frames(self):
        self.configure()
        self.cam._settle = 0
        md, small = self.cam.capture(self.tmp / "a.jpg", 95, frames=8)
        self.assertEqual(self.pc.grabbed, 8)
        self.assertEqual(self.pc.max_held, 1)
        self.assertEqual(md["AveragedFrames"], 8)
        self.assertEqual(md["SensorTimestamp"], 5)  # middle frame's metadata (index 8 // 2)
        self.assertNotIn("RawSaved", md)
        with Image.open(self.tmp / "a.jpg") as im:
            self.assertEqual(im.size, (W, H))
        # exact rounded mean of the 8 frames, padding excluded
        frames = [FakeRequest(self.pc, i).main[:, :W, :].astype(np.int32) for i in range(1, 9)]
        expected = ((sum(frames) + 4) // 8).astype(np.uint8)
        np.testing.assert_array_equal(np.asarray(small), expected)
        self.assertNotIn("raw", self.pc.configs[-1])

    def test_dark_abort_after_first_frame(self):
        from trellis_cam.camera import CaptureAborted

        self.configure(raw=True)
        self.cam._settle = 0
        self.pc.lux = 0.5
        with self.assertRaises(CaptureAborted):
            self.cam.capture(self.tmp / "b.jpg", 95, frames=8, raw_path=self.tmp / "b.dng",
                             check_first=lambda img, md: "dark" if md["Lux"] < 5 else None)
        self.assertEqual(self.pc.grabbed, 1)
        self.assertEqual(self.pc.held, 0)
        self.assertEqual(self.pc.raw_copied_from, [])
        self.assertFalse((self.tmp / "b.jpg").exists())
        self.assertFalse((self.tmp / "b.dng").exists())

    def test_raw_from_first_frame(self):
        self.configure(raw=True)
        self.assertTrue(self.cam.raw_supported)
        self.assertEqual(self.pc.configs[-1]["raw"], {"size": (W, H), "format": "SRGGB10"})  # Pi 5: unpacked
        self.cam._settle = 0
        md, _ = self.cam.capture(self.tmp / "c.jpg", 95, frames=4, raw_path=self.tmp / "c.dng")
        self.assertTrue(md["RawSaved"])
        self.assertEqual(self.pc.raw_copied_from, [1])
        self.assertEqual(self.pc.dng_written, [str(self.tmp / "c.dng")])
        self.assertTrue((self.tmp / "c.dng").is_file())
        self.assertEqual(self.pc.grabbed, 4)

    def test_raw_unavailable_falls_back_to_jpeg_only(self):
        self.pc.reject_raw = True
        self.configure(raw=True)
        self.assertFalse(self.cam.raw_supported)
        self.cam._settle = 0
        md, _ = self.cam.capture(self.tmp / "d.jpg", 95, raw_path=self.tmp / "d.dng")
        self.assertFalse(md["RawSaved"])
        self.assertIn("not configured", md["RawError"])
        self.assertTrue((self.tmp / "d.jpg").is_file())
        self.assertFalse((self.tmp / "d.dng").exists())

    def test_raw_toggle_reconfigures(self):
        self.configure(raw=False)
        n = len(self.pc.configs)
        self.configure(raw=False)
        self.assertEqual(len(self.pc.configs), n)
        self.configure(raw=True)
        self.assertEqual(len(self.pc.configs), n + 1)


    def test_preview_jpeg_subsamples_mapped_buffer_and_is_shared(self):
        """/api/preview.jpg: no capture_array("main") full-frame copy (the fake has none), one grab
        shared by concurrent / rapid callers."""
        import io
        import threading

        self.configure()
        self.cam._settle = 0
        self.assertFalse(hasattr(self.pc, "capture_array"))
        out = []
        threads = [threading.Thread(target=lambda: out.append(self.cam.preview_jpeg(32))) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(len(out), 6)
        self.assertEqual(self.pc.grabbed, 1)  # 6 callers, 1 frame
        self.assertEqual(self.pc.held, 0)
        with Image.open(io.BytesIO(out[0])) as im:
            self.assertEqual(im.width, 32)
        self.cam.preview_min_interval_s = 0.0
        self.cam.preview_jpeg(32)
        self.assertEqual(self.pc.grabbed, 2)

    def test_recover_reopens_picamera2(self):
        self.configure()
        first = self.pc
        cfg = {"resolution": [W, H], "raw": {"enabled": False}, "focus": {"mode": "manual"}}
        self.cam._started = False  # e.g. a failed reconfigure: "camera not configured" forever
        self.cam.recover(cfg, {"width": 32, "height": 24})
        self.assertIsNot(self.cam.picam2, first)
        self.assertTrue(self.cam._started)
        self.cam._settle = 0
        md, _ = self.cam.capture(self.tmp / "r.jpg", 90)
        self.assertTrue((self.tmp / "r.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
