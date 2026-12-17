"""Tests for the focus / picture-quality tools (device/trellis_cam/focus_tools.py).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_focus_tools.py"
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import numpy as np  # noqa: E402
import yaml  # noqa: E402
from flask import Flask  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

from _device_isolation import block_real_usb  # noqa: E402
from trellis_cam import focus_tools as ft  # noqa: E402
from trellis_cam.camera import MockCamera, zone_boxes  # noqa: E402
from trellis_cam.capture import CaptureService  # noqa: E402


# --------------------------------------------------------------------------- synthetic images

def soil_texture(w, h, seed=7, amp=45.0, mean=110.0):
    """Natural-looking multi-scale texture (soil grain + clods), float32 luma."""
    rng = np.random.default_rng(seed)
    out = np.zeros((h, w), np.float32)
    for scale, a in ((1, 0.5), (2, 1.0), (4, 1.0), (8, 0.8), (16, 0.6)):
        sh, sw = max(2, h // scale), max(2, w // scale)
        n = Image.fromarray((rng.random((sh, sw)) * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC)
        out += (np.asarray(n, np.float32) / 255.0 - 0.5) * a
    out = (out - out.mean()) / (out.std() + 1e-6)
    return np.clip(out * amp + mean, 0, 255).astype(np.float32)


def gblur(a, sigma):
    if sigma <= 0.05:
        return a.astype(np.float32)
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(sigma)), np.float32)


def add_noise(a, sigma=1.5, seed=3):
    rng = np.random.default_rng(seed)
    return np.clip(a + rng.normal(0, sigma, a.shape), 0, 255).astype(np.float32)


def blur_by_column(a, sigmas):
    """Blur each of len(sigmas) vertical strips with its own sigma."""
    h, w = a.shape
    out = np.empty_like(a, dtype=np.float32)
    n = len(sigmas)
    for k, s in enumerate(sigmas):
        x0, x1 = round(k * w / n), round((k + 1) * w / n)
        out[:, x0:x1] = gblur(a, s)[:, x0:x1]
    return out


# --------------------------------------------------------------------------- fake camera

class FakeLensCamera:
    """A camera over a fixed textured scene whose blur depends on the lens position and on the
    horizontal position (tilt): sharp where lens == true_focus + tilt * (x - 0.5)."""

    model = "imx708_wide"

    def __init__(self, true_focus=2.6, tilt=0.0, w=960, h=540, blur_per_d=2.5, motor=True):
        self._lock = threading.RLock()
        self.true_focus, self.tilt, self.blur_per_d, self.motor = true_focus, tilt, blur_per_d, motor
        self.base = soil_texture(w, h)
        self.config_lens = 1.0
        self.override = None
        self.moves = []
        self.grabs = 0

    def lens_range(self):
        return (0.0, 15.0) if self.motor else None

    def set_lens_override(self, lp):
        with self._lock:
            self.override = None if lp is None else float(lp)
            if lp is not None:
                self.moves.append(float(lp))

    def _lens(self):
        return self.override if self.override is not None else self.config_lens

    def frame(self):
        lens = self._lens()
        n = 8
        sig = [abs(lens - (self.true_focus + self.tilt * ((k + 0.5) / n - 0.5))) * self.blur_per_d for k in range(n)]
        return add_noise(blur_by_column(self.base, sig), seed=self.grabs)

    def zone_crops(self, grid=3, size=384):
        with self._lock:
            self.grabs += 1
            f = self.frame()
            h, w = f.shape
            return [[f[y0:y1, x0:x1].copy() for (x0, y0, x1, y1) in row] for row in zone_boxes(w, h, grid, size)], \
                {"LensPosition": self._lens()}

    def preview_image(self, width):
        with self._lock:
            f = self.frame()
            img = Image.fromarray(np.clip(f, 0, 255).astype(np.uint8)).convert("RGB")
            h = round(f.shape[0] * width / f.shape[1])
            return img.resize((width, h), Image.BILINEAR), {"LensPosition": self._lens()}

    def configure(self, cam_cfg, live_cfg=None):
        focus = cam_cfg.get("focus") or {}
        if focus.get("mode") == "manual":
            self.config_lens = float(focus["lens_position"])


class DarkLensCamera(FakeLensCamera):
    """The same scene with the grow lights off: mean luma ~0.3, sensor and row noise only."""

    def frame(self):
        rng = np.random.default_rng(self.grabs)
        f = super().frame() * 0.002 + np.abs(rng.normal(0, 0.4, self.base.shape))
        f += np.abs(rng.normal(0, 0.3, (self.base.shape[0], 1)))  # row noise ("flicker")
        return f.astype(np.float32)


class FlatCamera(FakeLensCamera):
    """A lit but featureless view (grey wall, lens cap off a blank card): nothing responds to focus."""

    def frame(self):
        rng = np.random.default_rng(self.grabs)
        return np.clip(120 + rng.normal(0, 1.5, self.base.shape), 0, 255).astype(np.float32)


class FakeService:
    def __init__(self, camera, height=None):
        self.camera = camera
        self._cfg = {"camera": {"focus": {"mode": "auto", "lens_position": 1.0}},
                     "experiment": {"camera_height_mm": height}}
        self.events = []
        self.patches = []

    @property
    def cfg(self):
        return json.loads(json.dumps(self._cfg))

    def update_config(self, patch):
        self.patches.append(patch)
        self._cfg["camera"]["focus"].update(patch["camera"]["focus"])
        self.camera.configure(self._cfg["camera"], {"width": 320, "height": 180})
        return self.cfg

    def log_event(self, event, details=None, media=None):
        self.events.append((event, details))


_APPS = []  # keep every test app alive: Flask 2.2's JSON provider holds only a weak reference to
# its app, so `make_client(svc).get(...).get_json()` raised ReferenceError on the Pi once the
# temporary client (and with it the app) had been garbage collected


def make_client(service):
    app = Flask(__name__)
    app.register_blueprint(ft.make_blueprint(service))
    app.testing = True
    _APPS.append(app)
    client = app.test_client()
    client.app_ref = app
    return client


# --------------------------------------------------------------------------- pure functions

class TestPatchMetrics(unittest.TestCase):
    def setUp(self):
        self.tex = soil_texture(384, 384)

    def test_sharper_scores_higher_and_monotonic(self):
        scores = [ft.patch_metrics(add_noise(gblur(self.tex, s)))["sharp"] for s in (0, 0.7, 1.4, 2.8)]
        self.assertTrue(all(a > b for a, b in zip(scores, scores[1:])), scores)
        self.assertGreater(scores[0], 3 * scores[2])

    def test_brightness_invariant(self):
        a = add_noise(self.tex)
        s1 = ft.patch_metrics(a)["sharp"]
        s2 = ft.patch_metrics(np.clip((a - 110) * 0.5 + 55, 0, 255))["sharp"]  # half the light
        self.assertAlmostEqual(s1, s2, delta=0.25 * s1)

    def test_flat_patch_is_not_informative(self):
        flat = add_noise(np.full((200, 200), 120.0, np.float32), sigma=2.0)
        m = ft.patch_metrics(flat)
        self.assertFalse(m["informative"])
        self.assertLess(m["sharp"], 0.2 * ft.patch_metrics(add_noise(self.tex))["sharp"] + 0.05)
        self.assertTrue(ft.patch_metrics(add_noise(self.tex))["informative"])

    def test_tiny_patch(self):
        self.assertFalse(ft.patch_metrics(np.zeros((3, 3)))["informative"])


class TestZonesTiltHaze(unittest.TestCase):
    def setUp(self):
        self.tex = soil_texture(900, 540)

    def analyse(self, img, grid=3):
        return ft.analyse_zones(ft.split_zones(img, grid), ft.global_contrast(img))

    def test_even_sharp_image_ok(self):
        r = self.analyse(add_noise(self.tex))
        self.assertEqual(r["tilt"]["status"], "ok", r["tilt"])
        self.assertEqual(r["haze"]["status"], "ok")
        self.assertEqual(r["status"], "ok", r["message"])
        self.assertEqual(len(r["zones"]), 3)
        self.assertEqual(max(v for row in r["rel"] for v in row), 1.0)

    def test_zone_sharpness_blurred_zone_lower(self):
        img = self.tex.copy()
        img[:180, :300] = gblur(self.tex, 2.5)[:180, :300]
        z = ft.zone_sharpness(add_noise(img), 3)
        self.assertLess(z[0][0], 0.4 * z[0][2])

    def test_tilted_blur_gradient_detected_left_softer(self):
        img = add_noise(blur_by_column(self.tex, [2.4, 2.0, 1.6, 1.0, 0.6, 0.2, 0.0, 0.0]))
        r = self.analyse(img)
        self.assertIn(r["tilt"]["status"], ("warn", "bad"), r["tilt"])
        self.assertEqual(r["tilt"]["axis"], "left-right")
        self.assertTrue(r["tilt"]["message"].startswith("Left edge is"), r["tilt"]["message"])
        self.assertLess(r["tilt"]["ratio"], ft.TILT_WARN_RATIO)
        self.assertNotEqual(r["status"], "ok")

    def test_top_bottom_tilt(self):
        img = add_noise(blur_by_column(self.tex.T.copy(), [0, 0, 0.3, 0.8, 1.4, 2.0, 2.4, 2.8]).T.copy())
        r = self.analyse(img)
        self.assertEqual(r["tilt"]["axis"], "top-bottom", r["tilt"])
        self.assertIn("Bottom edge", r["tilt"]["message"])

    def test_brightness_gradient_but_equally_sharp_no_tilt(self):
        ramp = np.linspace(0.35, 1.0, self.tex.shape[1], dtype=np.float32)[None, :]
        img = add_noise(self.tex * ramp)  # right side ~3x brighter, same focus
        r = self.analyse(img)
        self.assertEqual(r["tilt"]["status"], "ok", r["tilt"])

    def test_one_noisy_zone_does_not_decide(self):
        img = self.tex.copy()
        img[180:360, :300] = gblur(self.tex, 3.0)[180:360, :300]  # only the middle-left zone soft
        r = self.analyse(add_noise(img))
        self.assertEqual(r["tilt"]["status"], "ok", r["tilt"])

    def test_haze_low_contrast_low_detail(self):
        hazy = add_noise(gblur(self.tex, 1.5) * 0.12 + 150 * 0.88, sigma=1.0)  # veiling glare + soft
        r = self.analyse(hazy)
        self.assertEqual(r["haze"]["status"], "warn", r["haze"])
        self.assertIn("hazy", r["haze"]["message"])
        self.assertEqual(r["status"], "warn")
        self.assertLess(r["haze"]["contrast"], ft.HAZE_CONTRAST)

    def test_featureless_frame_warns_not_tilt(self):
        r = self.analyse(add_noise(np.full((540, 900), 120.0, np.float32)))
        self.assertEqual(r["tilt"]["status"], "ok")
        self.assertEqual(r["status"], "warn")

    def test_haze_check_accepts_grids(self):
        self.assertEqual(ft.haze_check([[0.02, 0.03], [0.04, 0.05]], [[0.1, 0.1]])["status"], "warn")
        self.assertEqual(ft.haze_check(0.3, [[0.1]])["status"], "ok")
        self.assertEqual(ft.haze_check(0.02, [[5.0]])["status"], "ok")  # low contrast but crisp detail


class TestBlankZonesAreNotBlur(unittest.TestCase):
    """Regression (Pi, 2026-12-17): a detailed monitor on one side and a smooth, low-noise wall on
    the other was reported as 'Right edge is 99% softer'. Blank zones must not count as blurry."""

    def setUp(self):
        self.tex = soil_texture(384, 384)

    def wall(self, level=180.0, sigma=0.4, seed=5):
        rng = np.random.default_rng(seed)
        yy, xx = np.mgrid[0:384, 0:384].astype(np.float32)
        return np.clip(level + 3.0 * xx / 384 + rng.normal(0, sigma, (384, 384)), 0, 255)

    def test_smooth_wall_is_not_informative(self):
        m = ft.patch_metrics(self.wall())
        self.assertFalse(m["informative"])
        self.assertLess(m["detail"], ft.MIN_DETAIL)
        self.assertTrue(ft.patch_metrics(add_noise(self.tex))["informative"])

    def test_detail_barely_depends_on_focus(self):
        t = add_noise(self.tex)
        d0 = ft.patch_metrics(t)["detail"]
        s0 = ft.patch_metrics(t)["sharp"]
        m1 = ft.patch_metrics(add_noise(gblur(self.tex, 1.5)))
        # coarse detail falls far less than fine sharpness, so sharp/detail tracks focus
        self.assertGreater(m1["detail"] / d0, 3 * m1["sharp"] / s0)
        self.assertLess(m1["detail"] * ft.DETAIL_MATCH, d0 * ft.DETAIL_MATCH ** 2)

    def test_content_on_one_side_wall_on_other_is_not_tilt(self):
        t = add_noise(self.tex)
        patches = [[t, t, self.wall(seed=i)] for i in range(3)]
        r = ft.analyse_zones(patches, contrast=0.3)
        self.assertEqual(r["tilt"]["status"], "ok")
        self.assertNotEqual(r["status"], "bad")

    def test_mismatched_content_pairs_are_skipped(self):
        dense = add_noise(self.tex)
        sparse = add_noise(np.clip(150 + (self.tex - self.tex.mean()) * 0.08, 0, 255))
        patches = [[dense, dense, sparse] for _ in range(3)]
        r = ft.analyse_zones(patches, contrast=0.3)
        self.assertEqual(r["tilt"]["status"], "ok", r["tilt"])

    def test_real_tilt_still_detected(self):
        patches = [[add_noise(self.tex), add_noise(gblur(self.tex, 0.8)), add_noise(gblur(self.tex, 2.5))]
                   for _ in range(3)]
        r = ft.analyse_zones(patches, contrast=0.3)
        self.assertIn(r["tilt"]["status"], ("warn", "bad"), r["tilt"])
        self.assertEqual(r["tilt"]["axis"], "left-right")
        self.assertIn("Right edge", r["tilt"]["message"])


class TestSweepChoice(unittest.TestCase):
    def test_min_max_picks_compromise(self):
        pos = [1.0, 1.5, 2.0, 2.5, 3.0]
        a = [1, 4, 10, 4, 1]  # zone A best at 2.0
        b = [1, 2, 4, 10, 4]  # zone B best at 2.5
        scores = [[a[i], b[i]] for i in range(5)]
        c = ft.choose_sweep_position(pos, scores)
        self.assertGreater(c["best_lens_position"], 2.0)
        self.assertLess(c["best_lens_position"], 2.5)
        self.assertAlmostEqual(c["zone_best"][0], 2.0, places=1)
        self.assertGreater(c["zone_best"][1], 2.3)
        self.assertFalse(c["at_edge"])

    def test_flat_zone_ignored(self):
        pos = [1.0, 1.5, 2.0, 2.5, 3.0]
        scores = [[1, 0.05], [4, 0.051], [10, 0.05], [4, 0.049], [1, 0.05]]
        c = ft.choose_sweep_position(pos, scores)
        self.assertEqual(c["responsive"], [True, False])
        self.assertAlmostEqual(c["best_lens_position"], 2.0, places=2)
        self.assertIsNone(c["zone_best"][1])

    def test_edge_flag(self):
        c = ft.choose_sweep_position([1, 2, 3, 4], [[1], [2], [3], [9]])
        self.assertTrue(c["at_edge"])
        self.assertEqual(c["best_index"], 3)

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            ft.choose_sweep_position([], [])

    def test_sweep_tilt(self):
        zb = [2.0, 2.4, 2.9] * 3
        t = ft.sweep_tilt(zb, 3)
        self.assertEqual(t["status"], "warn")
        self.assertEqual(t["axis"], "left-right")
        self.assertIn("right side", t["message"])  # higher dioptres = closer
        self.assertEqual(ft.sweep_tilt([2.0] * 9, 3)["status"], "ok")


class TestDepthOfField(unittest.TestCase):
    def test_cm3_wide_at_35cm(self):
        o = ft.SENSORS["wide"]
        d = ft.depth_of_field(350, o["focal_mm"], o["f_number"], ft.coc_mm("wide"))
        # hyperfocal f^2/(N c) + f = 2.75^2 / (2.2 * 0.0028) + 2.75 ~ 1230 mm
        self.assertAlmostEqual(d["hyperfocal_mm"], 1230, delta=10)
        self.assertAlmostEqual(d["near_mm"], 273, delta=5)
        self.assertAlmostEqual(d["far_mm"], 489, delta=8)

    def test_beyond_hyperfocal_far_is_infinite(self):
        o = ft.SENSORS["wide"]
        d = ft.depth_of_field(1500, o["focal_mm"], o["f_number"], ft.coc_mm("wide"))
        self.assertIsNone(d["far_mm"])
        self.assertAlmostEqual(d["near_mm"], d["hyperfocal_mm"] / 2 * 1500 * 2 / (d["hyperfocal_mm"] + 1500), delta=20)

    def test_standard_lens_shallower(self):
        w = ft.SENSORS["wide"]
        s = ft.SENSORS["standard"]
        dw = ft.depth_of_field(500, w["focal_mm"], w["f_number"], ft.coc_mm("wide"))
        ds = ft.depth_of_field(500, s["focal_mm"], s["f_number"], ft.coc_mm("standard"))
        self.assertLess(ds["far_mm"] - ds["near_mm"], (dw["far_mm"] or 1e9) - dw["near_mm"])

    def test_invalid(self):
        with self.assertRaises(ValueError):
            ft.depth_of_field(1, 2.75, 2.2, 0.0028)

    def test_plan_focus_shifts_toward_canopy_keeps_soil(self):
        p = ft.plan_focus(2.857, 60, 350, "wide")
        self.assertAlmostEqual(p["focus_distance_mm"], 320, delta=1)
        self.assertGreater(p["chosen_lens_position"], 2.857)
        self.assertAlmostEqual(p["chosen_lens_position"] - 2.857, 1000 / 320 - 1000 / 350, places=3)
        self.assertEqual(p["dof"]["sharp_from_mm_above_soil"], 0)
        self.assertGreaterEqual(p["dof"]["sharp_to_mm_above_soil"], 60)

    def test_plan_focus_constrained_for_standard_lens_tall_plants(self):
        p = ft.plan_focus(1000 / 600, 400, 600, "standard")
        self.assertTrue(p["constrained"])
        self.assertGreater(p["focus_distance_mm"], 600 - 200)
        self.assertEqual(p["dof"]["sharp_from_mm_above_soil"], 0)  # soil stays sharp

    def test_sweep_positions_cover_and_clamp(self):
        pos = ft.sweep_positions(2.0, 2.2, 10, (0.0, 15.0))
        self.assertEqual(len(pos), 10)
        self.assertLessEqual(pos[0], 2.0 - ft.SWEEP_MARGIN_D + 1e-6)
        self.assertGreaterEqual(pos[-1] - pos[0], ft.SWEEP_MIN_SPAN_D - 1e-6)
        pos = ft.sweep_positions(0.1, 0.2, 6, (0.0, 15.0))
        self.assertEqual(pos[0], 0.0)


class TestPeaking(unittest.TestCase):
    def test_sharp_edges_painted_blurred_not(self):
        tex = soil_texture(320, 180)
        sharp = add_noise(tex)
        soft = add_noise(gblur(tex, 3.0))
        ms, mb = ft.peaking_mask(sharp), ft.peaking_mask(soft)
        self.assertGreater(ms.mean(), 0.02)
        self.assertLessEqual(ms.mean(), 0.3)  # top 5 %, grown by a plus shape
        self.assertLess(mb.mean(), 0.3 * ms.mean())

    def test_flat_frame_not_painted(self):
        self.assertLess(ft.peaking_mask(add_noise(np.full((90, 160), 100.0, np.float32), 1.0)).mean(), 0.01)

    def test_png_rgba_colour(self):
        png = ft.peaking_png(add_noise(soil_texture(160, 90)))
        im = Image.open(io.BytesIO(png))
        self.assertEqual(im.mode, "RGBA")
        a = np.asarray(im)
        painted = a[a[..., 3] > 0]
        self.assertTrue(len(painted) > 0)
        self.assertEqual(tuple(painted[0]), ft.PEAK_COLOUR)
        self.assertTrue((a[a[..., 3] == 0][..., :3] == 0).all())


# --------------------------------------------------------------------------- blueprint (fake camera)

class TestBlueprintFake(unittest.TestCase):
    def test_zones_endpoint(self):
        cam = FakeLensCamera(true_focus=1.0)  # config lens 1.0 = in focus
        r = make_client(FakeService(cam)).get("/api/quality/zones?grid=3")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["grid"], 3)
        for k in ("zones", "rel", "tilt", "haze", "status", "message"):
            self.assertIn(k, j)
        self.assertEqual(j["status"], "ok", j["message"])
        self.assertEqual(set(j["tilt"]), {"status", "axis", "ratio", "message"})
        self.assertEqual(set(j["haze"]), {"status", "contrast", "message"})
        self.assertEqual(j["source"], "crops")
        self.assertEqual(r.headers.get("Cache-Control"), "no-store")

    def test_zones_tilted_mount(self):
        # Focused on the right-hand side (tilt around a centre focus blurs both edges equally,
        # which one frame cannot tell from field curvature; the sweep's zone_best catches that).
        cam = FakeLensCamera(true_focus=1.0, tilt=1.6)
        cam.config_lens = 1.7
        j = make_client(FakeService(cam)).get("/api/quality/zones").get_json()
        self.assertIn(j["tilt"]["status"], ("warn", "bad"), j["tilt"])
        self.assertEqual(j["tilt"]["axis"], "left-right")

    def test_zones_grid_clamped_and_bad_arg(self):
        c = make_client(FakeService(FakeLensCamera(true_focus=1.0)))
        self.assertEqual(c.get("/api/quality/zones?grid=9").get_json()["grid"], ft.GRID_RANGE[1])
        self.assertEqual(c.get("/api/quality/zones?grid=x").status_code, 400)

    def test_sweep_finds_optimum_and_locks(self):
        cam = FakeLensCamera(true_focus=2.6)
        svc = FakeService(cam, height=None)
        t0 = time.monotonic()
        r = make_client(svc).post("/api/quality/focus_sweep", json={"plant_height_mm": 60, "camera_height_mm": 385})
        dt = time.monotonic() - t0
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        j = r.get_json()
        self.assertAlmostEqual(j["best_lens_position"], 2.6, delta=0.12)
        self.assertGreater(j["chosen_lens_position"], j["best_lens_position"])  # shifted toward canopy
        self.assertAlmostEqual(j["focus_distance_mm"], 355, delta=2)
        self.assertEqual(len(j["scores"]), len(j["positions"]))
        self.assertEqual(len(j["scores"][0]), 9)
        self.assertEqual(len(j["worst"]), len(j["positions"]))
        self.assertEqual(j["dof"]["sharp_from_mm_above_soil"], 0)
        self.assertGreaterEqual(j["dof"]["sharp_to_mm_above_soil"], 60)
        for k in ("near_mm", "far_mm"):
            self.assertIn(k, j["dof"])
        self.assertEqual(j["status"], "ok", j["message"])
        self.assertIn("Focus set for the whole tray", j["message"])
        # locked through the config path, override dropped, event logged
        self.assertEqual(svc.patches[-1], {"camera": {"focus": {"mode": "manual",
                                                                "lens_position": j["chosen_lens_position"]}}})
        self.assertIsNone(cam.override)
        self.assertEqual(svc.cfg["camera"]["focus"]["mode"], "manual")
        self.assertEqual([e for e, _ in svc.events], ["focus_sweep"])
        self.assertEqual(svc.events[0][1]["chosen_lens_position"], j["chosen_lens_position"])
        self.assertLess(dt, 15)

    def test_sweep_uses_config_height_and_extends_at_edge(self):
        cam = FakeLensCamera(true_focus=4.6)
        svc = FakeService(cam, height=350)  # expected soil 2.86 D: optimum lies above the range
        j = make_client(svc).post("/api/quality/focus_sweep", json={"plant_height_mm": 20, "steps": 6}).get_json()
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["camera_height_source"], "config")
        self.assertGreater(len(j["positions"]), 6)  # extended past the end
        self.assertGreater(max(j["positions"]), 4.0)

    def test_sweep_detects_tilt(self):
        cam = FakeLensCamera(true_focus=2.6, tilt=1.4)
        j = make_client(FakeService(cam)).post("/api/quality/focus_sweep",
                                               json={"plant_height_mm": 30, "camera_height_mm": 385}).get_json()
        self.assertEqual(j["tilt"]["status"], "warn", j["tilt"])
        self.assertEqual(j["status"], "warn")

    def test_hq_camera_409(self):
        cam = FakeLensCamera(motor=False)
        svc = FakeService(cam)
        r = make_client(svc).post("/api/quality/focus_sweep", json={})
        self.assertEqual(r.status_code, 409)
        j = r.get_json()
        self.assertFalse(j["ok"])
        self.assertTrue(j["manual_focus"])
        self.assertIn("by hand", j["error"])
        self.assertEqual(svc.patches, [])

    def test_bad_inputs(self):
        c = make_client(FakeService(FakeLensCamera()))
        self.assertEqual(c.post("/api/quality/focus_sweep", json={"plant_height_mm": "x"}).status_code, 400)
        self.assertEqual(c.post("/api/quality/focus_sweep", json={"plant_height_mm": -5}).status_code, 400)
        self.assertEqual(c.post("/api/quality/focus_sweep", json={"camera_height_mm": 50}).status_code, 400)
        self.assertEqual(c.post("/api/quality/focus_sweep",
                                json={"camera_height_mm": 300, "plant_height_mm": 250}).status_code, 400)

    def test_busy_while_sweeping(self):
        svc = FakeService(FakeLensCamera())
        app = Flask(__name__)
        bp = ft.make_blueprint(svc)
        app.register_blueprint(bp)
        c = app.test_client()
        bp.sweep_lock.acquire()
        try:
            self.assertEqual(c.post("/api/quality/focus_sweep", json={}).status_code, 409)
            self.assertEqual(c.get("/api/quality/zones").status_code, 409)
            self.assertEqual(c.get("/api/quality/peaking.png").status_code, 409)
        finally:
            bp.sweep_lock.release()

    def test_camera_failure_restores_override(self):
        cam = FakeLensCamera()
        orig = cam.zone_crops
        calls = {"n": 0}

        def flaky(grid=3, size=384):
            calls["n"] += 1
            if calls["n"] == 3:
                raise RuntimeError("boom")
            return orig(grid, size)

        cam.zone_crops = flaky
        svc = FakeService(cam)
        r = make_client(svc).post("/api/quality/focus_sweep", json={"camera_height_mm": 400})
        self.assertEqual(r.status_code, 500)
        self.assertIsNone(cam.override)
        self.assertEqual(svc.patches, [])
        # the camera lock was released
        self.assertTrue(cam._lock.acquire(blocking=False))
        cam._lock.release()

    def test_sweep_without_height_finds_far_optimum(self):
        # No camera height anywhere, lens parked far from the truth (8 D): the full coarse pass
        # must find the optimum at 0.9 D (~1.1 m), not search +-0.8 D around 8 D.
        cam = FakeLensCamera(true_focus=0.9)
        cam.config_lens = 8.0
        svc = FakeService(cam, height=None)
        t0 = time.monotonic()
        j = make_client(svc).post("/api/quality/focus_sweep", json={"plant_height_mm": 50}).get_json()
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["search"], "full")
        self.assertEqual(j["camera_height_source"], "focus")
        self.assertAlmostEqual(j["best_lens_position"], 0.9, delta=0.12)
        self.assertAlmostEqual(j["camera_height_mm"], 1000 / j["best_lens_position"], delta=2)  # from the best focus
        self.assertLessEqual(min(j["positions"]), 0.05)
        self.assertGreaterEqual(max(j["positions"]), 3.9)  # the whole usable range was looked at
        self.assertLessEqual(len(j["positions"]), ft.COARSE_STEPS + ft.SWEEP_DEFAULT_STEPS + ft.SWEEP_EDGE_EXTRA)
        self.assertTrue(svc.patches)  # locked
        self.assertLess(time.monotonic() - t0, 20)

    def test_sweep_without_height_near_end_extends(self):
        cam = FakeLensCamera(true_focus=5.5)  # 18 cm: beyond the usual range, lens can still do it
        j = make_client(FakeService(cam)).post("/api/quality/focus_sweep", json={"plant_height_mm": 0}).get_json()
        self.assertAlmostEqual(j["best_lens_position"], 5.5, delta=0.15)

    def test_wrong_height_falls_back_to_full_search(self):
        cam = FakeLensCamera(true_focus=0.8)  # really ~1.25 m away ...
        svc = FakeService(cam)
        j = make_client(svc).post("/api/quality/focus_sweep",
                                  json={"plant_height_mm": 20, "camera_height_mm": 250}).get_json()  # ... said 25 cm
        self.assertEqual(j["search"], "narrow+full")
        self.assertAlmostEqual(j["best_lens_position"], 0.8, delta=0.12)

    def test_dark_sweep_changes_nothing(self):
        cam = DarkLensCamera(true_focus=2.0)
        svc = FakeService(cam)
        r = make_client(svc).post("/api/quality/focus_sweep", json={"plant_height_mm": 30})
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["status"], "dark")
        self.assertIn("Too dark to check", j["message"])
        self.assertIn("lights on", j["action"])
        self.assertLess(j["mean_luma"], 2)
        self.assertFalse(j["locked"])
        self.assertEqual(cam.moves, [])  # the lens never moved
        self.assertEqual(svc.patches, [])  # config untouched
        self.assertEqual(svc.cfg["camera"]["focus"]["mode"], "auto")
        self.assertIsNone(cam.override)

    def test_too_little_detail_does_not_lock(self):
        cam = FlatCamera()
        svc = FakeService(cam)
        j = make_client(svc).post("/api/quality/focus_sweep", json={"plant_height_mm": 30}).get_json()
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["status"], "warn")
        self.assertTrue(j["too_little_detail"])
        self.assertFalse(j["locked"])
        self.assertLess(sum(j["responsive"]), ft.min_responsive(9))
        self.assertEqual(svc.patches, [])
        self.assertIsNone(cam.override)  # lens back on the configured focus
        self.assertEqual(ft.min_responsive(9), 4)

    def test_two_responsive_zones_not_enough(self):
        # 2 of 9 zones respond (e.g. noise blobs): below the 4-zone minimum -> no lock
        pos = [1.0, 1.5, 2.0, 2.5, 3.0]
        scores = [[0.01] * 9 for _ in pos]
        for i, p in enumerate(pos):
            scores[i][0] = scores[i][4] = 1.0 / (1 + (p - 2.0) ** 2)
        c = ft.choose_sweep_position(pos, scores)
        self.assertEqual(sum(c["responsive"]), 2)
        self.assertLess(sum(c["responsive"]), ft.min_responsive(9))

    def test_dark_zones_and_peaking(self):
        cam = DarkLensCamera(true_focus=1.0)
        c = make_client(FakeService(cam))
        j = c.get("/api/quality/zones").get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["status"], "dark")
        self.assertNotIn("tilt", j)  # no sharpness / tilt verdict from noise
        self.assertEqual(j["grid"], 3)
        r = c.get("/api/quality/peaking.png?w=320")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["X-Quality-Status"], "dark")
        self.assertEqual(r.headers["X-Too-Dark"], "1")
        im = np.asarray(Image.open(io.BytesIO(r.data)))
        self.assertEqual(im.shape[2], 4)
        self.assertEqual(int(im[..., 3].max()), 0)  # fully transparent: nothing painted
        lit = make_client(FakeService(FakeLensCamera(true_focus=1.0))).get("/api/quality/peaking.png?w=320")
        self.assertEqual(lit.headers["X-Quality-Status"], "ok")

    def test_peaking_png_and_cache(self):
        cam = FakeLensCamera(true_focus=1.0)
        c = make_client(FakeService(cam))
        r = c.get("/api/quality/peaking.png?w=320")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "image/png")
        im = Image.open(io.BytesIO(r.data))
        self.assertEqual(im.mode, "RGBA")
        self.assertEqual(im.size, (320, 180))
        n = cam.grabs
        g0 = cam.grabs
        r2 = c.get("/api/quality/peaking.png?w=320")
        self.assertEqual(r2.data, r.data)  # cached (<= 0.5 s)
        self.assertEqual(cam.grabs, g0)
        self.assertEqual(n, g0)


# --------------------------------------------------------------------------- real service + MockCamera

class TestWithMockCamera(unittest.TestCase):
    def setUp(self):
        block_real_usb(self)
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-focus-"))
        self.config_path = self.tmp / "config.yaml"
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({"camera_id": "test-cam", "data_dir": str(self.tmp / "data"),
                            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
                            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": {"enabled": False}},
                            "live": {"width": 320, "height": 180}}, f)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)
        self.client = make_client(self.service)

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sweep_on_mock_locks_focus_and_logs(self):
        t0 = time.monotonic()
        r = self.client.post("/api/quality/focus_sweep", json={"plant_height_mm": 40, "steps": 10})
        dt = time.monotonic() - t0
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        j = r.get_json()
        # MockCamera's simulated true focus is 2.1 dioptres (no camera height: estimated from the lens)
        self.assertAlmostEqual(j["best_lens_position"], self.camera._af_lens, delta=0.15)
        self.assertEqual(j["camera_height_source"], "focus")  # derived from the best focus found
        self.assertEqual(j["search"], "full")
        focus = self.service.cfg["camera"]["focus"]
        self.assertEqual(focus["mode"], "manual")
        self.assertAlmostEqual(focus["lens_position"], j["chosen_lens_position"], places=3)
        self.assertIsNone(self.camera._lens_override)
        self.assertLess(dt, 15)
        events = []
        for p in (self.tmp / "data").rglob("events.csv"):
            with open(p, encoding="utf-8") as f:
                events += [row["event"] for row in csv.DictReader(f)]
        self.assertIn("focus_sweep", events)

    def test_mock_hq_409(self):
        self.camera.lens_motor = False
        self.assertEqual(self.client.post("/api/quality/focus_sweep", json={}).status_code, 409)

    def test_mock_zones_and_peaking(self):
        j = self.client.get("/api/quality/zones").get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(len(j["zones"]), 3)
        r = self.client.get("/api/quality/peaking.png?w=640")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Image.open(io.BytesIO(r.data)).size, (640, 360))

    def test_mock_zone_crops_shape(self):
        crops, md = self.camera.zone_crops(3, 384)
        self.assertEqual(len(crops), 3)
        self.assertEqual(crops[0][0].ndim, 2)
        self.assertIn("LensPosition", md)

    def test_mock_override_changes_blur(self):
        # The same zone of the *scene* (the mock's texture is uneven across the frame), whichever
        # way camera.vflip turns the image: image row 0 when flipped, row 2 when not.
        row = 2 if self.camera._cam_cfg.get("vflip") else 0
        def zone():
            return ft.zone_sharpness(ft.to_luma(self.camera.preview_image(640)[0]), 3)[2 - row][1]
        self.camera.set_lens_override(2.1)
        sharp = zone()
        self.camera.set_lens_override(3.5)
        soft = zone()
        self.camera.set_lens_override(None)
        self.assertLess(soft, 0.5 * sharp)


if __name__ == "__main__":
    unittest.main()
