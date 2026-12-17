"""Tests for the picture-quality checks (device/trellis_cam/image_checks.py) and the camera burst
helper / MockCamera quality scenes they use.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_image_checks.py"
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "device"))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
import yaml  # noqa: E402
from flask import Flask  # noqa: E402
from PIL import Image  # noqa: E402

from trellis_cam import image_checks as ic  # noqa: E402
from trellis_cam.camera import MockCamera, parse_mock_scene  # noqa: E402

H, W = 360, 640


def smooth_scene(h=H, w=W, dx=0.0, dy=0.0, seed=1, blobs=60, base=100.0):
    """Smooth synthetic luma scene (sum of Gaussian blobs) evaluated at a sub-pixel offset."""
    r = np.random.default_rng(seed)
    y = np.arange(h, dtype=np.float64) - dy
    x = np.arange(w, dtype=np.float64) - dx
    img = np.full((h, w), base)
    for _ in range(blobs):
        cx, cy, s, a = r.uniform(0, w), r.uniform(0, h), r.uniform(3, 20), r.uniform(-50, 50)
        img += a * np.outer(np.exp(-(y - cy) ** 2 / (2 * s * s)), np.exp(-(x - cx) ** 2 / (2 * s * s)))
    return img


def u8(a):
    return np.clip(np.rint(a), 0, 255).astype(np.uint8)


def rgb(luma):
    return np.repeat(u8(luma)[..., None], 3, axis=2)


# --------------------------------------------------------------------------- glare


class TestGlare(unittest.TestCase):
    def frame_with_boxes(self, boxes, specks=0):
        a = np.full((H, W, 3), 90, np.uint8)
        a[..., 1] = 110
        for x, y, w, h in boxes:
            a[int(y * H):int(round((y + h) * H)), int(x * W):int(round((x + w) * W))] = 255
        r = np.random.default_rng(3)
        for _ in range(specks):
            a[r.integers(0, H), r.integers(0, W)] = 255
        return a

    def test_known_spots_found_with_boxes_largest_first(self):
        boxes = [(0.20, 0.70, 0.05, 0.04), (0.61, 0.22, 0.08, 0.06)]
        g = ic.glare_blobs(self.frame_with_boxes(boxes, specks=40))
        self.assertEqual(len(g["blobs"]), 2, g)
        big, small = g["blobs"]
        self.assertGreater(big["pct"], small["pct"])
        for blob, (x, y, w, h) in ((big, boxes[1]), (small, boxes[0])):
            self.assertAlmostEqual(blob["x"], x, delta=0.01)
            self.assertAlmostEqual(blob["y"], y, delta=0.01)
            self.assertAlmostEqual(blob["w"], w, delta=0.01)
            self.assertAlmostEqual(blob["h"], h, delta=0.01)
            self.assertAlmostEqual(blob["cx"], x + w / 2, delta=0.01)
            self.assertAlmostEqual(blob["pct"], w * h * 100, delta=0.1)  # 2x-reduced mask grid
        self.assertAlmostEqual(g["clipped_pct"], (0.05 * 0.04 + 0.08 * 0.06) * 100, delta=0.1)

    def test_specks_only_are_ignored(self):
        g = ic.glare_blobs(self.frame_with_boxes([], specks=200))
        self.assertEqual(g["blobs"], [])
        c = ic.glare_check(self.frame_with_boxes([], specks=200))
        self.assertEqual(c["status"], "ok")

    def test_status_levels(self):
        self.assertEqual(ic.glare_check(self.frame_with_boxes([]))["status"], "ok")
        warn = ic.glare_check(self.frame_with_boxes([(0.5, 0.5, 0.05, 0.05)]))  # 0.25 %
        self.assertEqual(warn["status"], "warn")
        self.assertIn("1 place", warn["message"])
        self.assertIn("Move the light", warn["action"])
        two = ic.glare_check(self.frame_with_boxes([(0.1, 0.1, 0.05, 0.05), (0.6, 0.6, 0.05, 0.05)]))
        self.assertIn("2 places", two["message"])
        bad = ic.glare_check(self.frame_with_boxes([(0.4, 0.4, 0.15, 0.15)]))  # 2.25 %
        self.assertEqual(bad["status"], "bad")
        over = ic.glare_check(self.frame_with_boxes([(0.0, 0.0, 0.5, 0.5)]))  # 25 %
        self.assertEqual(over["status"], "bad")
        self.assertIn("too bright", over["message"])

    def test_diagonal_and_u_shapes_are_one_blob(self):
        m = np.zeros((10, 10), bool)
        m[[0, 1, 2], [0, 1, 2]] = True  # diagonal line (8-connected)
        m[5:9, 5] = m[5:9, 8] = True  # U shape joined at the bottom row
        m[8, 5:9] = True
        comps = sorted(ic._label_runs(m), key=lambda c: c["area"])
        self.assertEqual([c["area"] for c in comps], [3, 10])
        self.assertEqual((comps[1]["x0"], comps[1]["y0"], comps[1]["x1"], comps[1]["y1"]), (5, 5, 9, 9))

    def test_max_blobs(self):
        boxes = [(0.05 + 0.1 * i, 0.1 + 0.3 * j, 0.04, 0.05) for i in range(9) for j in range(2)]
        g = ic.glare_blobs(self.frame_with_boxes(boxes))
        self.assertEqual(len(g["blobs"]), 8)
        self.assertEqual(g["blob_count"], 18)


# --------------------------------------------------------------------------- evenness


class TestEvenness(unittest.TestCase):
    def lit(self, side=None, drop=0.35, plants=False):
        x = np.linspace(0, 1, W)[None, :]
        y = np.linspace(0, 1, H)[:, None]
        ramp = np.zeros((H, W))
        parts = 0
        for word, r in (("right", x), ("left", 1 - x), ("bottom", y), ("top", 1 - y)):
            if side and word in side:
                ramp = ramp + r
                parts += 1
        light = 1 - drop * ramp / max(parts, 1)
        a = np.empty((H, W, 3))
        a[..., 0], a[..., 1], a[..., 2] = 120 * light, 100 * light, 80 * light
        if plants:  # bright green seedlings on the dark right: must not count as light
            yy, xx = np.mgrid[0:H, 0:W]
            for cx in range(420, 640, 50):
                for cy in range(30, 360, 60):
                    a[(xx - cx) ** 2 + (yy - cy) ** 2 < 15 ** 2] = (60, 230, 50)
        return u8(a)

    def test_even(self):
        e = ic.evenness_check(self.lit())
        self.assertEqual(e["status"], "ok")
        self.assertEqual(e["darkest"], "none")
        self.assertEqual(e["min_rel"], 1.0)
        self.assertEqual(len(e["zones"]), 3)

    def test_right_side_darker(self):
        e = ic.evenness_check(self.lit("right", 0.35))
        self.assertEqual(e["darkest"], "right")
        self.assertIn(e["status"], ("warn", "bad"))
        self.assertGreater(e["gradient_pct"], 20)
        self.assertLess(e["gradient_pct"], 40)
        self.assertTrue(e["message"].startswith("Right side gets"), e["message"])
        self.assertIn("flat-field", e["action"])
        self.assertLess(e["zones"][1][2], e["zones"][1][0])

    def test_other_directions(self):
        self.assertEqual(ic.zone_evenness(self.lit("left"))["darkest"], "left")
        self.assertEqual(ic.zone_evenness(self.lit("top"))["darkest"], "top")
        self.assertEqual(ic.zone_evenness(self.lit("bottom"))["darkest"], "bottom")
        c = ic.zone_evenness(self.lit("top-left", 0.5))
        self.assertEqual(c["darkest"], "corner-top-left")
        self.assertIn("corner", ic.evenness_check(self.lit("bottom-right", 0.6))["message"])

    def test_strong_falloff_is_bad(self):
        self.assertEqual(ic.evenness_check(self.lit("right", 0.6))["status"], "bad")

    def test_plants_do_not_fake_light(self):
        e = ic.zone_evenness(self.lit("right", 0.35, plants=True))
        e0 = ic.zone_evenness(self.lit("right", 0.35))
        self.assertEqual(e["darkest"], "right")
        self.assertAlmostEqual(e["min_rel"], e0["min_rel"], delta=0.03)
        self.assertEqual(ic.zone_evenness(self.lit(plants=True))["darkest"], "none")

    def test_grid_size(self):
        e = ic.zone_evenness(self.lit("right"), grid=4)
        self.assertEqual((len(e["zones"]), len(e["zones"][0])), (4, 4))
        self.assertEqual(ic.zone_evenness(self.lit(), grid=99)["grid"], 6)


# --------------------------------------------------------------------------- flicker


def banded(scene, period=60.0, amp=0.04, phase=0.0):
    rows = np.arange(scene.shape[0])
    return scene * (1 + amp * np.sin(2 * np.pi * rows / period + phase))[:, None]


class TestFlicker(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(5)
        self.scene = smooth_scene()

    def noisy(self, a):
        return u8(a + self.rng.normal(0, 2.5, a.shape))

    def test_banding_pair_detected_with_period(self):
        f0 = self.noisy(banded(self.scene, phase=0.0))
        f1 = self.noisy(banded(self.scene, phase=2.0))
        r = ic.row_banding_score(f1, reference=f0)
        self.assertGreater(r["score"], 3.0)
        self.assertAlmostEqual(r["period_rows"], 60.0, delta=3)

    def test_clean_pair_not_detected(self):
        r = ic.row_banding_score(self.noisy(self.scene), reference=self.noisy(self.scene))
        self.assertLess(r["score"], ic.BANDING_WARN_PCT)

    def test_single_frame_banding_on_flat_scene(self):
        flat = np.full((H, W), 120.0)
        self.assertGreater(ic.row_banding_score(self.noisy(banded(flat)))["score"], 3.0)
        self.assertLess(ic.row_banding_score(self.noisy(flat))["score"], 0.5)
        # a smooth light gradient is not banding
        grad = flat * np.linspace(0.6, 1.0, H)[:, None]
        self.assertLess(ic.row_banding_score(self.noisy(grad))["score"], 0.5)

    def burst(self, amp, drift=0.4, shake=0):
        out = []
        for k in range(10):
            f = banded(self.scene, amp=amp, phase=k * drift) if amp else self.scene
            if shake:
                f = np.roll(f, (int(self.rng.integers(-shake, shake + 1)), int(self.rng.integers(-shake, shake + 1))),
                            axis=(0, 1))
            out.append(self.noisy(f))
        return out

    def test_analysis_100hz_banding(self):
        r = ic.flicker_analysis(self.burst(0.05), exposure_us=15000, gain=1.2, mains_hz=50)
        self.assertTrue(r["detected"])
        self.assertIn(r["status"], ("warn", "bad"))
        self.assertGreater(r["banding_score"], 2.0)
        self.assertEqual(r["recommended_exposure_us"], 10000)
        self.assertEqual(r["flicker_period_us"], 10000)
        self.assertEqual(r["recommended_gain"], 1.8)
        self.assertIn("10 ms", r["action"])
        self.assertIn("flicker", r["message"])

    def test_analysis_clean_and_shaken_not_detected(self):
        for frames in (self.burst(0), self.burst(0, shake=3)):
            r = ic.flicker_analysis(frames, exposure_us=20000, gain=1.0)
            self.assertFalse(r["detected"], r)
            self.assertEqual(r["status"], "ok")
            self.assertTrue(r["exposure_flicker_safe"])

    def test_frame_to_frame_jumps(self):
        frames = [u8(self.scene * (1 + 0.04 * (k % 2))) for k in range(6)]
        v = ic.frame_variation(frames)
        self.assertAlmostEqual(v["pct"], 4.0, delta=0.3)
        r = ic.flicker_analysis(frames, exposure_us=12000)
        self.assertTrue(r["detected"])
        self.assertEqual(ic.frame_variation([100, 100, 100])["pct"], 0.0)
        self.assertAlmostEqual(ic.frame_variation([95.0, 105.0])["pct"], 10.0)

    def test_flicker_safe_exposure(self):
        f = ic.flicker_safe_exposure
        self.assertEqual(f(15000), 10000)  # tie -> shorter
        self.assertEqual(f(15001), 20000)
        self.assertEqual(f(2000), 10000)  # at least one period
        self.assertEqual(f(0), 10000)
        self.assertEqual(f(33000), 30000)
        self.assertEqual(f(66000), 70000)
        self.assertEqual(f(500000), 100000)  # capped
        self.assertEqual(f(9000, mains_hz=60), 8333)
        self.assertEqual(f(30000, mains_hz=60), 33333)
        for v in (100, 12345, 47000, 99999):
            self.assertEqual(f(v) % 10000, 0)
        with self.assertRaises(ValueError):
            f(10000, mains_hz=55)

    def test_safe_exposure_but_still_flickering(self):
        r = ic.flicker_analysis(self.burst(0.05), exposure_us=20000, gain=1.0)
        self.assertTrue(r["detected"])
        self.assertIn("dimmer", r["action"])


# --------------------------------------------------------------------------- vibration


class TestVibration(unittest.TestCase):
    def test_known_shift_recovered(self):
        rng = np.random.default_rng(7)
        a = smooth_scene(256, 256, seed=2)
        for dx, dy in ((2.3, -1.6), (0.5, 0.5), (-3.7, 4.2), (0.0, 0.0), (6.0, -9.0)):
            b = smooth_scene(256, 256, dx, dy, seed=2)
            sx, sy, q = ic.phase_shift(a + rng.normal(0, 1.5, a.shape), b + rng.normal(0, 1.5, a.shape))
            self.assertAlmostEqual(sx, dx, delta=0.5)
            self.assertAlmostEqual(sy, dy, delta=0.5)
            self.assertGreater(q, 0.8)

    def test_brightness_change_is_not_movement(self):
        a = smooth_scene(256, 256, seed=4)
        sx, sy, _q = ic.phase_shift(a, a * 1.3 + 10)
        self.assertLess(abs(sx) + abs(sy), 0.1)

    def test_unrelated_frames_low_quality(self):
        rng = np.random.default_rng(1)
        _x, _y, q = ic.phase_shift(rng.normal(0, 1, (128, 128)), rng.normal(0, 1, (128, 128)))
        self.assertLess(q, ic.VIB_MIN_PEAK)

    def test_vibration_analysis_scales_to_full_res(self):
        offsets = [(0, 0), (1.0, 0.0), (-1.0, 0.5), (0.5, -1.0)]
        frames = [u8(smooth_scene(360, 640, dx, dy, seed=3)) for dx, dy in offsets]
        v = ic.vibration_check(frames, full_width=4608)
        expect = max(np.hypot(a[0] - b[0], a[1] - b[1]) for a in offsets for b in offsets)  # 2.06
        self.assertAlmostEqual(v["shift_px_max"], expect, delta=0.4)
        self.assertAlmostEqual(v["full_res_scale"], 7.2)
        self.assertAlmostEqual(v["in_full_res_px"], v["shift_px_max"] * 7.2, delta=0.1)
        self.assertEqual(v["status"], "bad")
        self.assertIn("px between frames", v["message"])
        steady = ic.vibration_check([u8(smooth_scene(360, 640, seed=3))] * 4, full_width=4608)
        self.assertEqual(steady["status"], "ok")
        self.assertEqual(steady["shift_px_max"], 0.0)


# --------------------------------------------------------------------------- noise


class TestNoise(unittest.TestCase):
    def test_two_frame_sigma_within_20pct(self):
        rng = np.random.default_rng(11)
        scene = smooth_scene()
        for sigma in (1.5, 3.0, 6.0):
            a = u8(scene + rng.normal(0, sigma, scene.shape))
            b = u8(scene + rng.normal(0, sigma, scene.shape))
            est = ic.estimate_noise(a, b)
            self.assertAlmostEqual(est, sigma, delta=0.2 * sigma + 0.1, msg=f"sigma {sigma}: {est}")

    def test_two_frame_ignores_texture_and_banding(self):
        rng = np.random.default_rng(12)
        texture = smooth_scene() + rng.normal(0, 15, (H, W))  # fixed fine texture: not noise
        a = u8(banded(texture, amp=0.05, phase=0) + rng.normal(0, 3, (H, W)))
        b = u8(banded(texture, amp=0.05, phase=2) * 1.03 + rng.normal(0, 3, (H, W)))
        self.assertAlmostEqual(ic.estimate_noise(a, b), 3.0, delta=0.6)

    def test_single_frame_sigma_within_20pct(self):
        rng = np.random.default_rng(13)
        scene = np.full((H, W), 110.0) + np.linspace(0, 40, W)[None, :]
        a = u8(scene + rng.normal(0, 4.0, scene.shape))
        self.assertAlmostEqual(ic.estimate_noise(a), 4.0, delta=0.8)

    def test_recommend_frames(self):
        self.assertEqual(ic.recommend_frames(1.0), 1)
        self.assertEqual(ic.recommend_frames(2.0), 1)
        self.assertEqual(ic.recommend_frames(2.5), 2)
        self.assertEqual(ic.recommend_frames(3.5), 4)
        self.assertEqual(ic.recommend_frames(5.0), 8)
        self.assertEqual(ic.recommend_frames(20.0), 8)

    def test_noise_check_messages_and_memory(self):
        rng = np.random.default_rng(14)
        scene = smooth_scene()
        frames = [u8(scene + rng.normal(0, 5, scene.shape)) for _ in range(2)]
        md = {"AnalogueGain": 4.0, "DigitalGain": 1.0, "ExposureTime": 20000}
        r = ic.noise_check(frames, md, current_frames=1, mem_mb=900)
        self.assertEqual(r["recommended_frames"], 8)
        self.assertTrue(r["memory_ok"])
        self.assertEqual(r["gain"], 4.0)
        self.assertEqual(r["status"], "warn")
        self.assertEqual(r["action"], "Set noise reduction to 8 frames.")
        small = ic.noise_check(frames, md, current_frames=1, mem_mb=420)  # Pi Zero 2 W
        self.assertFalse(small["memory_ok"])
        self.assertEqual(small["recommended_frames"], 4)
        done = ic.noise_check(frames, md, current_frames=8, mem_mb=900)
        self.assertEqual(done["status"], "ok")
        clean = [u8(scene + rng.normal(0, 2.4, scene.shape)) for _ in range(2)]
        c = ic.noise_check(clean, md, current_frames=1)
        self.assertEqual(c["recommended_frames"], 2)
        self.assertEqual(c["message"], "Low grain - averaging 2 frames is enough.")
        self.assertEqual(c["action"], "Set noise reduction to 2 frames.")
        dark = [u8(scene * 0.5 + rng.normal(0, 12, scene.shape)) for _ in range(2)]
        self.assertEqual(ic.noise_check(dark, md)["status"], "bad")


# --------------------------------------------------------------------------- camera helpers


class TestMockBurst(unittest.TestCase):
    def setUp(self):
        self.cam = MockCamera()
        self.cam.configure({"resolution": [1920, 1080]}, {"width": 320, "height": 180})

    def tearDown(self):
        self.cam.close()

    def test_burst_shapes_and_timestamps(self):
        frames = self.cam.burst(4, width=640)
        self.assertEqual(len(frames), 4)
        self.assertEqual(frames[0][0].shape, (360, 640))
        self.assertEqual(frames[0][0].dtype, np.uint8)
        ts = [md["SensorTimestamp"] for _, md in frames]
        self.assertEqual(ts, sorted(ts))
        self.assertAlmostEqual((ts[1] - ts[0]) / 1e9, 0.069669, places=4)
        rgbf = self.cam.burst(1, width=5000, luma=False)
        self.assertEqual(rgbf[0][0].shape, (720, 1280, 3))  # capped at MAX_BURST_WIDTH
        self.assertEqual(len(self.cam.burst(99, width=64)), 16)

    def test_parse_mock_scene(self):
        s = parse_mock_scene("tray, glare, noise=4, flicker=0.3, gradient=left, bogus")
        self.assertEqual(s["base"], "tray")
        self.assertEqual(s["noise"], 4.0)
        self.assertEqual(s["flicker"]["depth"], 0.3)
        self.assertEqual(s["gradient"]["side"], "left")
        self.assertNotIn("bogus", s)
        self.assertEqual(parse_mock_scene(""), {})

    def test_default_scene_unchanged(self):
        self.assertEqual(self.cam.quality_scene, {})
        img, _md = self.cam.preview_image(320)
        self.assertEqual(img.size, (320, 180))

    def test_flicker_cancels_at_flicker_safe_exposure(self):
        self.cam.quality_scene = parse_mock_scene("tray,flicker")
        auto = self.cam.burst(6)
        self.assertTrue(ic.flicker_analysis([f for f, _ in auto], 15000)["detected"])
        self.cam.configure({"resolution": [1920, 1080], "exposure": {"mode": "manual", "exposure_time_us": 10000,
                                                                    "analogue_gain": 1.5}},
                           {"width": 320, "height": 180})
        safe = self.cam.burst(6)
        self.assertFalse(ic.flicker_analysis([f for f, _ in safe], 10000)["detected"])

    def test_generic_burst_fallback(self):
        from trellis_cam.camera import Camera

        frames = Camera.burst(self.cam, 2, width=320)
        self.assertEqual(frames[0][0].shape, (180, 320))


class TestPicamera2Burst(unittest.TestCase):
    def test_consecutive_requests_subsampled(self):
        import test_device_picamera2_fake as fk

        with mock.patch.dict(sys.modules, fk.fake_modules()):
            from trellis_cam.camera import Picamera2Camera

            cam = Picamera2Camera()
            cam._is_pi5 = lambda: True
            cam.configure({"resolution": [fk.W, fk.H], "raw": {"enabled": False, "every_n": 1},
                           "focus": {"mode": "manual"}}, {"width": 32, "height": 24})
            pc = cam.picam2
            before = pc.grabbed
            frames = cam.burst(3, width=32)
            self.assertEqual(pc.grabbed - before, 3)
            self.assertEqual(pc.max_held, 1)
            self.assertEqual(frames[0][0].shape, (fk.H // 2, fk.W // 2))  # padding columns dropped
            self.assertLess(int(frames[0][0].max()), 200)  # the 255 stride padding never leaks in
            self.assertEqual([md["SensorTimestamp"] for _, md in frames], [before + 1, before + 2, before + 3])
            rgbf = cam.burst(1, width=64, luma=False, every=2)
            self.assertEqual(rgbf[0][0].shape, (fk.H, fk.W, 3))


# --------------------------------------------------------------------------- blueprint


class FakeService:
    def __init__(self, camera, frames=1, resolution=(1920, 1080)):
        self.camera = camera
        self.events = []
        self._cfg = {"camera": {"resolution": list(resolution), "averaging": {"frames": frames}}}

    @property
    def cfg(self):
        return json.loads(json.dumps(self._cfg))

    def log_event(self, event, details=None, media=None):
        self.events.append((event, details))


class BlueprintCase(unittest.TestCase):
    def setUp(self):
        self.cam = MockCamera()
        self.cam.configure({"resolution": [1920, 1080]}, {"width": 320, "height": 180})
        self.service = FakeService(self.cam)
        self.app = Flask(__name__)
        self.bp = ic.make_blueprint(self.service)
        self.app.register_blueprint(self.bp)
        self.client = self.app.test_client()

    def tearDown(self):
        self.cam.close()

    def get(self, url, status=200):
        r = self.client.get(url)
        self.assertEqual(r.status_code, status, r.get_data(as_text=True)[:300])
        return r.get_json()

    def post(self, url, body=None, status=200):
        r = self.client.post(url, json=body or {})
        self.assertEqual(r.status_code, status, r.get_data(as_text=True)[:300])
        return r.get_json()

    def assert_result(self, d):
        self.assertIn(d["status"], ("ok", "warn", "bad"))
        self.assertTrue(d["message"])
        self.assertTrue(d["action"])

    def test_glare(self):
        self.cam.quality_scene = parse_mock_scene("tray,glare")
        d = self.get("/api/quality/glare")
        self.assertTrue(d["ok"])
        self.assert_result(d)
        self.assertEqual(len(d["blobs"]), 2)
        self.assertAlmostEqual(d["blobs"][0]["x"], 0.62, delta=0.01)
        self.assertAlmostEqual(d["blobs"][0]["y"], 0.20, delta=0.01)
        self.assertIn("2 places", d["message"])
        self.cam.quality_scene = parse_mock_scene("tray")
        self.assertEqual(self.get("/api/quality/glare")["status"], "ok")

    def test_evenness(self):
        self.cam.quality_scene = parse_mock_scene("tray,gradient")
        d = self.get("/api/quality/evenness?grid=3")
        self.assert_result(d)
        self.assertEqual(d["darkest"], "right")
        self.assertEqual(d["status"], "warn")
        self.assertEqual(len(d["zones"]), 3)
        self.assertEqual(len(self.get("/api/quality/evenness?grid=abc")["zones"]), 3)

    def test_noise_and_quick(self):
        self.cam.quality_scene = parse_mock_scene("tray,noise=6")
        d = self.get("/api/quality/noise")
        self.assert_result(d)
        self.assertAlmostEqual(d["noise_sigma"], 6.0, delta=1.2)
        self.assertEqual(d["recommended_frames"], 8)
        self.assertIn("memory_ok", d)
        q = self.get("/api/quality/quick")
        self.assertEqual(set(q["checks"]), {"glare", "evenness", "noise"})
        for c in q["checks"].values():
            self.assert_result(c)
        self.assertIn(q["status"], ("ok", "warn", "bad"))
        self.assertEqual(self.service.events, [])  # quick checks are not logged

    def test_flicker_detected_and_logged(self):
        self.cam.quality_scene = parse_mock_scene("tray,flicker")
        d = self.post("/api/quality/flicker")
        self.assert_result(d)
        self.assertTrue(d["detected"])
        self.assertAlmostEqual(d["exposure_us"], 15000, delta=400)  # mock AE jitter
        self.assertIn(d["recommended_exposure_us"], (10000, 20000))  # 15 ms +- AE jitter: a tie
        self.assertEqual(d["recommended_exposure_us"], ic.flicker_safe_exposure(d["exposure_us"]))
        self.assertEqual(d["frames"], ic.FLICKER_FRAMES)
        self.assertGreater(d["burst_s"], 0.5)
        ev, details = self.service.events[-1]
        self.assertEqual(ev, "image_check")
        self.assertEqual(details["check"], "flicker")
        self.assertTrue(details["detected"])
        d60 = self.post("/api/quality/flicker", {"mains_hz": 60})
        self.assertEqual(d60["mains_hz"], 60)
        self.assertEqual(d60["recommended_exposure_us"], 16667)

    def test_flicker_clean(self):
        self.cam.quality_scene = parse_mock_scene("tray")
        d = self.post("/api/quality/flicker")
        self.assertFalse(d["detected"])
        self.assertEqual(d["status"], "ok")

    def test_vibration(self):
        self.cam.quality_scene = parse_mock_scene("tray,shake")
        d = self.post("/api/quality/vibration")
        self.assert_result(d)
        self.assertEqual(d["status"], "bad")
        self.assertEqual(d["analysis_width"], 1280)
        self.assertAlmostEqual(d["full_res_scale"], 1.5)
        self.assertEqual(self.service.events[-1][1]["check"], "vibration")
        self.cam.quality_scene = parse_mock_scene("tray")
        steady = self.post("/api/quality/vibration")
        self.assertEqual(steady["status"], "ok")
        self.assertLess(steady["in_full_res_px"], 1.0)

    def test_busy_409(self):
        with self.bp.busy_lock:
            d = self.post("/api/quality/flicker", status=409)
            self.assertTrue(d["busy"])
            self.get("/api/quality/glare", status=409)
        self.get("/api/quality/glare")

    def test_camera_error_503(self):
        cam = MockCamera()  # never configured
        app = Flask(__name__)
        app.register_blueprint(ic.make_blueprint(FakeService(cam)))
        r = app.test_client().get("/api/quality/glare")
        self.assertEqual(r.status_code, 503)
        self.assertFalse(r.get_json()["ok"])

    def test_camera_without_burst(self):
        class PreviewOnly:
            def preview_image(self, width):
                a = np.full((width * 9 // 16, width, 3), 100, np.uint8)
                return Image.fromarray(a), {"ExposureTime": 20000}

        app = Flask(__name__)
        app.register_blueprint(ic.make_blueprint(FakeService(PreviewOnly())))
        d = app.test_client().get("/api/quality/quick").get_json()
        self.assertTrue(d["ok"])
        self.assertEqual(d["checks"]["evenness"]["darkest"], "none")


class DarkCamera:
    """Lights off: mean luma ~0.3 of 255 with sensor noise and row noise (what the Pi saw)."""

    def __init__(self, level=0.3, hot_pixels=False):
        self.level, self.hot, self.n = level, hot_pixels, 0

    def _frame(self, width, luma):
        self.n += 1
        rng = np.random.default_rng(self.n)
        h = width * 9 // 16
        f = self.level + np.abs(rng.normal(0, 0.5, (h, width))) + np.abs(rng.normal(0, 0.4, (h, 1)))
        if self.hot:  # a status LED / a few hot pixels must not count as light
            f[:4, :6] = 255
        f = np.clip(np.rint(f), 0, 255).astype(np.uint8)
        return f if luma else np.repeat(f[..., None], 3, axis=2)

    def burst(self, n, width=640, luma=True, every=1):
        return [(self._frame(width, luma), {"ExposureTime": 100000, "AnalogueGain": 16.0, "SensorTimestamp": k * 70_000_000})
                for k in range(n)]

    def preview_image(self, width):
        return Image.fromarray(self._frame(width, False)), {"ExposureTime": 100000}


class TestDarkness(unittest.TestCase):
    """Every check answers status "dark" (not a confident verdict) with the lights off."""

    def setUp(self):
        self.service = FakeService(DarkCamera(hot_pixels=True))
        self.app = Flask(__name__)
        self.app.register_blueprint(ic.make_blueprint(self.service))
        self.client = self.app.test_client()

    def check_dark(self, d):
        self.assertTrue(d["ok"])
        self.assertEqual(d["status"], "dark")
        self.assertEqual(d["message"], "Too dark to check \u2014 turn the grow lights on first.")
        self.assertEqual(d["action"], "Turn the lights on, then tap Re-check.")
        self.assertLess(d["mean_luma"], 2.0)

    def test_every_endpoint_dark(self):
        for url in ("/api/quality/glare", "/api/quality/evenness", "/api/quality/noise"):
            self.check_dark(self.client.get(url).get_json())
        for url in ("/api/quality/flicker", "/api/quality/vibration"):
            d = self.client.post(url, json={}).get_json()
            self.check_dark(d)
        self.assertFalse(self.client.post("/api/quality/flicker", json={}).get_json()["detected"])
        q = self.client.get("/api/quality/quick").get_json()
        self.check_dark(q)
        self.assertEqual(set(q["checks"]), {"glare", "evenness", "noise"})
        for c in q["checks"].values():
            self.assertEqual(c["status"], "dark")
        logged = [d["status"] for e, d in self.service.events if e == "image_check"]
        self.assertTrue(logged and all(s == "dark" for s in logged))

    def test_threshold_helper(self):
        from trellis_cam import darkness as dk

        dark = np.full((90, 160), 8, np.uint8)
        self.assertIsNotNone(dk.darkness(dark))
        dim = np.full((90, 160), 30, np.uint8)  # dim, flat: p95 < 40 -> still too dark
        self.assertIsNotNone(dk.darkness(dim))
        usable = np.tile(np.linspace(10, 90, 160, dtype=np.float32), (90, 1))  # dim chamber, mean ~50
        self.assertIsNone(dk.darkness(usable))
        mean, p95 = dk.luma_stats([[dark, usable]])
        self.assertGreater(p95, mean)
        self.assertEqual(dk.darkness(dark)["status"], "dark")

    def test_dim_but_usable_chamber_is_judged(self):
        self.service.camera = DarkCamera(level=60)
        d = self.client.get("/api/quality/evenness").get_json()
        self.assertIn(d["status"], ("ok", "warn", "bad"))


class TestWithCaptureService(unittest.TestCase):
    """The blueprint against the real CaptureService: image_check rows land in events.csv."""

    def setUp(self):
        from _device_isolation import NO_USB, block_real_usb
        from trellis_cam.capture import CaptureService

        block_real_usb(self)
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-quality-"))
        cfg_path = self.tmp / "config.yaml"
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({"camera_id": "test-cam", "data_dir": str(self.tmp / "data"),
                            "camera": {"resolution": [640, 360]}, "live": {"width": 320, "height": 180},
                            "storage": {"min_free_mb": 0, "usb": NO_USB}}, f)
        self.cam = MockCamera()
        self.service = CaptureService(cfg_path, self.cam, mock=True)
        self.app = Flask(__name__)
        self.app.register_blueprint(ic.make_blueprint(self.service))
        self.cfg_before = cfg_path.read_text(encoding="utf-8")
        self.cfg_path = cfg_path

    def tearDown(self):
        self.service.stop()
        self.cam.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_event_logged_config_untouched(self):
        self.cam.quality_scene = parse_mock_scene("tray,flicker")
        c = self.app.test_client()
        t0 = time.monotonic()
        self.assertEqual(c.post("/api/quality/flicker").status_code, 200)
        self.assertEqual(c.get("/api/quality/quick").status_code, 200)
        self.assertLess(time.monotonic() - t0, 20)
        with open(self.service.data_dir / "events.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        checks = [json.loads(r["details"]) for r in rows if r["event"] == "image_check"]
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["check"], "flicker")
        self.assertEqual(self.cfg_path.read_text(encoding="utf-8"), self.cfg_before)


if __name__ == "__main__":
    unittest.main()
