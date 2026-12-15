"""Mounting distance 0.35-2 m: the CM3 Wide (prototype) and the HQ Camera (production) must both work.

Synthetic targets rendered at the pixel sizes the cameras see at 2 m (docs/research/MOUNTING_DISTANCE.md):

* CM3 Wide at 2 m: 1.07 mm/px in the full 4608 x 2592 photo (2.14 mm/px in the half-size copy
  the Pi measures the grey card on).
* HQ + 16 mm lens at 2 m (the recommended lens for 1.6-2 m): 0.194 mm/px in the 4056 x 3040 photo,
  the same as the Wide at 35 cm, so the existing tests cover its sizes; spot checks here.

Defaults for the 35 cm case are unchanged (A4 targets, 120 mm bar, 25 mm squares).
"""

from __future__ import annotations

import math
import re
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device"))
sys.path.insert(0, str(ROOT / "desktop"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from trellis_cam import calib_capture  # noqa: E402
from trellis_cam import setup_wizard as sw  # noqa: E402

try:
    import cv2

    HAVE_CV2 = True
    HAVE_ARUCO = hasattr(cv2, "aruco")
except Exception:  # pragma: no cover
    cv2 = None
    HAVE_CV2 = HAVE_ARUCO = False

if HAVE_CV2:
    from trellis_calib import colour, distortion, scale, synth  # noqa: E402

CAL = ROOT / "docs" / "calibration"
WIDE_W, WIDE_H = 4608, 2592
WIDE_2M = 2 * 2000 * math.tan(math.radians(51)) / WIDE_W  # mm per px, CM3 Wide at 2 m (1.072)
WIDE_1M = WIDE_2M / 2
HQ16_2M = 6.287 / 16 * 2000 / 4056  # HQ + 16 mm at 2 m (0.194)
HQ8_2M = 6.287 / 8 * 2000 / 4056


# --------------------------------------------------------------------------- optics / wizard


class TestOptics(unittest.TestCase):
    def test_wide_35cm_defaults_unchanged(self):
        o = sw.optics("wide", 350)
        self.assertAlmostEqual(o["px_1cm"], 53, delta=3)
        self.assertEqual(o["checkerboard"]["file"], "checkerboard_9x6_25mm_A4.svg")
        self.assertEqual(o["scale_bar"]["file"], "scale_bars_120mm_A4.svg")
        self.assertEqual(o["grey_card"], "card85")
        self.assertTrue(o["markers_ok"])
        self.assertTrue(o["tray_fits"])
        self.assertEqual(o["hints"], [])

    def test_wide_2m(self):
        o = sw.optics("wide", 2000)
        self.assertAlmostEqual(o["mm_per_px"], WIDE_2M, places=3)
        self.assertAlmostEqual(o["px_1cm"], 9.3, delta=0.3)
        self.assertAlmostEqual(o["px_2cm"], 18.7, delta=0.5)
        self.assertAlmostEqual(o["min_plant_mm_for_goal"], 43, delta=1)
        self.assertEqual(o["checkerboard"]["paper"], "A2")
        self.assertEqual(o["scale_bar"]["paper"], "A3")
        self.assertGreaterEqual(o["scale_bar"]["block_px"], sw.MIN_BAR_BLOCK_PX)
        self.assertFalse(o["markers_ok"])
        self.assertEqual(o["grey_card"], "card4x6")
        self.assertTrue(any("1 cm seedling" in h for h in o["hints"]))
        self.assertLess(o["tray_area_pct"], 2.0)

    def test_hq_lens_bands(self):
        self.assertEqual([sw.suggest_hq_lens(h) for h in (600, 900, 1000, 1150, 1300, 1700, 1800, 2000)],
                         [6, 8, 8, 8, 12, 12, 16, 16])
        for h in (1000, 1500, 2000):
            o = sw.optics("hq", h)
            with self.subTest(height=h):
                self.assertTrue(o["tray_fits"])
                self.assertGreaterEqual(o["px_1cm"], sw.SEEDLING_PX_GOAL)
                self.assertEqual(o["checkerboard"]["paper"], "A4")
                self.assertEqual(o["scale_bar"]["paper"], "A4")
                self.assertTrue(o["markers_ok"])
                self.assertEqual(o["grey_card"], "card85")
        self.assertAlmostEqual(sw.optics("hq", 2000)["mm_per_px"], HQ16_2M, places=3)
        o8 = sw.optics("hq", 2000, 8)  # keeping the 8 mm lens at 2 m halves the detail
        self.assertEqual(o8["lens_mm"], 8.0)
        self.assertLess(o8["px_1cm"], sw.SEEDLING_PX_GOAL)  # ~26 px (geometric)

    def test_unknown_inputs(self):
        self.assertIsNone(sw.optics("unknown", 1000))
        self.assertIsNone(sw.optics("wide", "x"))
        self.assertIsNone(sw.optics("wide", 0))

    def test_validate_camera_height(self):
        self.assertEqual(sw.validate_camera_height({"camera_height_mm": "1999.6"}),
                         {"camera_height_mm": 2000, "lens_focal_mm": None})
        self.assertEqual(sw.validate_camera_height({"camera_height_mm": None, "lens_focal_mm": 16}),
                         {"camera_height_mm": None, "lens_focal_mm": 16.0})
        for bad in ({"camera_height_mm": 100}, {"camera_height_mm": 3500}, {"camera_height_mm": True},
                    {"camera_height_mm": "x"}, {"lens_focal_mm": 1}, {"lens_focal_mm": True}, "nope"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sw.validate_camera_height(bad)


def _tray_outline(frac_w, frac_h, cx=0.5, cy=0.5):
    return [[cx - frac_w / 2, cy - frac_h / 2], [cx + frac_w / 2, cy - frac_h / 2],
            [cx + frac_w / 2, cy + frac_h / 2], [cx - frac_w / 2, cy + frac_h / 2]]


class TestTrayOutlineFar(unittest.TestCase):
    def test_wide_2m_tray_is_accepted(self):
        o = sw.optics("wide", 2000)
        fw, fh = o["frame_mm"]
        roi = _tray_outline(530 / fw, 270 / fh)  # ~1.1 % of the frame (the old minimum was 2 %)
        pts = sw.validate_tray_roi(roi)
        g = sw.tray_geometry(pts, WIDE_W / WIDE_H)
        self.assertTrue(g["small"])
        self.assertTrue(g["level_ok"])
        self.assertTrue(g["notes"])

    def test_small_outline_does_not_fake_a_tilt(self):
        # one corner placed 1 % of the frame off: a 10 % "keystone" from placement error alone
        roi = _tray_outline(0.11, 0.10)
        roi[1][0] += 0.011
        g = sw.tray_geometry(sw.validate_tray_roi(roi), 16 / 9)
        self.assertGreater(g["keystone_top_bottom"], 1.08)
        self.assertTrue(g["level_ok"], g["hints"])
        # rotation is still reported
        rot = [[0.45, 0.45], [0.56, 0.47], [0.555, 0.56], [0.445, 0.54]]
        self.assertFalse(sw.tray_geometry(sw.validate_tray_roi(rot), 16 / 9)["level_ok"])

    def test_large_outline_unchanged(self):
        trap = [[0.1, 0.1], [0.9, 0.1], [0.75, 0.9], [0.25, 0.9]]
        g = sw.tray_geometry(trap)
        self.assertFalse(g["level_ok"])
        self.assertFalse(g["small"])

    def test_too_small_still_rejected(self):
        with self.assertRaises(ValueError):
            sw.validate_tray_roi(_tray_outline(0.06, 0.06))  # 0.36 %


from test_setup_wizard import WizardAppCase  # noqa: E402


class TestCameraHeightApi(WizardAppCase):
    def test_store_and_read(self):
        j = self.post("/api/setup/camera_height", {"camera_height_mm": 2000, "lens_focal_mm": 16})
        self.assertEqual(j["camera_height_mm"], 2000)
        self.assertIsNone(j["lens_focal_mm"])  # mock camera = Camera Module 3: fixed lens
        self.assertEqual(j["stored"], "config")
        self.assertEqual(self.service.cfg["experiment"]["camera_height_mm"], 2000)
        o = self.get("/api/setup/optics").get_json()["optics"]
        self.assertEqual(o["height_mm"], 2000)
        self.assertEqual(o["checkerboard"]["paper"], "A2")
        o = self.get("/api/setup/optics?height_mm=350").get_json()["optics"]
        self.assertEqual(o["checkerboard"]["paper"], "A4")
        self.get("/api/setup/optics?height_mm=9000", status=400)
        self.post("/api/setup/camera_height", {"camera_height_mm": 50}, status=400)
        # the experiment step keeps the height
        self.post("/api/setup/experiment", {"camera_id": "test-cam", "name": "far"})
        self.assertEqual(self.service.cfg["experiment"]["camera_height_mm"], 2000)
        self.assertTrue(any(e["details"].get("action") == "camera_height" for e in self.events()))
        # cleared again
        self.post("/api/setup/camera_height", {"camera_height_mm": None})
        self.assertIsNone(self.service.cfg["experiment"]["camera_height_mm"])

    def test_config_validation(self):
        with self.assertRaises(ValueError):
            self.service.update_config({"experiment": {"camera_height_mm": 10}})
        self.service.update_config({"experiment": {"camera_height_mm": 1500.4}})
        self.assertEqual(self.service.cfg["experiment"]["camera_height_mm"], 1500)

    def test_calibration_info_recommends_targets(self):
        info = self.client.get("/api/calib/info").get_json()
        self.assertIsNone(info["targets"])
        self.post("/api/setup/camera_height", {"camera_height_mm": 2000})
        t = self.client.get("/api/calib/info").get_json()["targets"]
        self.assertEqual(t["checkerboard"]["square_mm"], 50.0)
        self.assertEqual(t["scale_bar"]["bar_mm"], 300.0)


# --------------------------------------------------------------------------- calibration capture (Pi)


class TestCalibCaptureFar(unittest.TestCase):
    def test_bigger_target_parameters(self):
        p = calib_capture.clean_params({"bar_measured_mm": 419.5, "square_measured_mm": 50.1})
        self.assertEqual(p, {"bar_measured_mm": 419.5, "square_measured_mm": 50.1})
        for bad in ({"bar_measured_mm": 700}, {"square_measured_mm": 200}):
            with self.assertRaises(ValueError):
                calib_capture.clean_params(bad)

    def test_recommended_targets(self):
        self.assertIsNone(calib_capture.recommended_targets({}, "imx708_wide"))
        t = calib_capture.recommended_targets({"experiment": {"camera_height_mm": 350}}, "imx708_wide")
        self.assertEqual((t["checkerboard"]["square_mm"], t["scale_bar"]["bar_mm"]), (25.0, 120.0))
        t = calib_capture.recommended_targets({"experiment": {"camera_height_mm": 2000, "lens_focal_mm": 16}}, "imx477")
        self.assertEqual((t["variant"], t["lens_mm"], t["checkerboard"]["square_mm"]), ("hq", 16.0, 25.0))

    def _half_res_board(self, square_px):
        """Half-size copy of a Wide photo (what the Pi checks) with a 10 x 7 checkerboard."""
        from PIL import Image

        w, h = WIDE_W // 2, WIDE_H // 2
        img = np.full((h, w), 80, np.uint8)
        x0, y0 = int(w * 0.4), int(h * 0.4)
        sq = square_px
        img[y0 - 10:y0 + int(7 * sq) + 10, x0 - 10:x0 + int(10 * sq) + 10] = 200
        for j in range(7):
            for i in range(10):
                if (i + j) % 2 == 0:
                    img[y0 + int(j * sq):y0 + int((j + 1) * sq), x0 + int(i * sq):x0 + int((i + 1) * sq)] = 25
        return Image.fromarray(img).convert("RGB")

    def test_checkerboard_check_at_2m(self):
        # A2 board (50 mm squares) at 2 m with the Wide: 23 px squares in the half-size copy,
        # only 3 px on the 320 px preview: found on the larger retry copy
        out = calib_capture.sanity_check("distortion", self._half_res_board(50 / (2 * WIDE_2M)), {})
        self.assertGreaterEqual(out["corners"], 20, out)
        self.assertIn(4, out["zones_guess"])
        self.assertEqual(out["checks"][0]["level"], "ok")

    @unittest.skipUnless(HAVE_CV2, "needs OpenCV")
    def test_scale_bar_check_at_2m(self):
        from PIL import Image

        img, _ = synth.render_scale_scene(2.5 / (2 * WIDE_2M), size=(WIDE_W // 2, WIDE_H // 2), blur=0.8)
        out = calib_capture.sanity_check("scale", Image.fromarray(img[..., ::-1]), {})
        self.assertEqual(out["checks"][0]["level"], "ok", out)


# --------------------------------------------------------------------------- desktop detection


def _svg_black_rects(path: Path):
    """(x, y, w, h) in mm of the solid black rectangles of a generated target SVG."""
    out = []
    text = path.read_text(encoding="utf-8")
    group_black = '<g fill="#000">' in text
    for m in re.finditer(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"([^>]*)/>', text):
        x, y, w, h = (float(v) for v in m.groups()[:4])
        attrs = m.group(5)
        if 'fill="#000"' in attrs or (group_black and "fill=" not in attrs):
            out.append((x, y, w, h))
    return out


def _rasterise(rects, ppm, size, offset_px=(40, 40), background=205):
    """Gray image of the black rectangles at ``ppm`` px per mm (area-averaged, blurred, noisy)."""
    ss = 4
    w, h = size
    img = np.full((h * ss, w * ss), float(background), np.float32)
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    for x, y, rw, rh in rects:
        a = int(round(((x - x0) * ppm + offset_px[0]) * ss))
        b = int(round(((y - y0) * ppm + offset_px[1]) * ss))
        img[b:b + int(round(rh * ppm * ss)), a:a + int(round(rw * ppm * ss))] = 20
    img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
    img = cv2.GaussianBlur(img, (0, 0), 0.8) + np.random.default_rng(1).normal(0, 2.0, (h, w))
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class TestDesktopDetectionFar(unittest.TestCase):
    def test_generated_targets_exist_and_match_the_a4_design(self):
        for name in ("checkerboard_9x6_35mm_A3.svg", "checkerboard_9x6_50mm_A2.svg",
                     "scale_bar_300mm_A3.svg", "scale_bar_420mm_A2.svg"):
            self.assertTrue((CAL / name).is_file(), name)
        sys.path.insert(0, str(CAL))
        import make_large_targets as mk

        for name, make in mk.TARGETS.items():  # the committed files are the generator's output
            self.assertEqual((CAL / name).read_text(encoding="utf-8"), make(), name)
        bar = _svg_black_rects(CAL / "scale_bar_300mm_A3.svg")
        blocks = sorted(r for r in bar if abs(r[2] - 25.0) < 0.01)
        self.assertEqual(len(blocks), 6)
        self.assertTrue(all(abs(b[3] - 20.0) < 0.01 for b in blocks))
        self.assertAlmostEqual(blocks[1][0] - blocks[0][0], 50.0, places=2)  # 20 mm pitch x 2.5
        sq = [r for r in bar if abs(r[2] - 50.0) < 0.01 and abs(r[3] - 50.0) < 0.01]
        self.assertEqual(len(sq), 1)

    def test_120mm_bar_at_2m_wide(self):
        ppm = 1 / WIDE_2M  # 10 mm blocks = 9.3 px: still found, but near the limit (~6 px)
        img, _ = synth.render_scale_scene(ppm, size=(2400, 1350), centre=(0.5, 0.5))
        det = scale.detect_scale_bar(img)
        self.assertIsNotNone(det)
        self.assertLess(abs(det["px_per_mm"] / ppm - 1), 0.01)

    def test_enlarged_bars_from_the_svg_at_2m_wide(self):
        ppm = 1 / WIDE_2M
        for name, k in (("scale_bar_300mm_A3.svg", 2.5), ("scale_bar_420mm_A2.svg", 3.5)):
            with self.subTest(target=name):
                img = _rasterise(_svg_black_rects(CAL / name), ppm, (1100, 400))
                det = scale.detect_scale_bar(img)
                self.assertIsNotNone(det, name)
                # compute.run_scale divides by k = measured bar / 120 mm
                self.assertLess(abs(det["px_per_mm"] / k / ppm - 1), 0.01)

    def test_enlarged_checkerboards_from_the_svg_at_2m_wide(self):
        ppm = 1 / WIDE_2M
        for name, sq in (("checkerboard_9x6_35mm_A3.svg", 35.0), ("checkerboard_9x6_50mm_A2.svg", 50.0)):
            with self.subTest(target=name):
                rects = _svg_black_rects(CAL / name)
                self.assertEqual(len(rects), 35)
                img = _rasterise(rects, ppm, (int(10 * sq * ppm) + 80, int(7 * sq * ppm) + 80), background=215)
                c = distortion.detect_corners(img)
                self.assertIsNotNone(c, name)
                pts = c.reshape(6, 9, 2)
                pitch = float(np.median(np.linalg.norm(np.diff(pts, axis=1), axis=2)))
                self.assertAlmostEqual(pitch, sq * ppm, delta=0.02 * sq * ppm)

    def test_a4_board_at_2m_wide_full_frame(self):
        # 25 mm squares = 23 px in the 4608 px photo (8 px on the 1600 px detection copy)
        img = _board_frame(25 / WIDE_2M, (WIDE_W, WIDE_H))
        c = distortion.detect_corners(img)
        self.assertIsNotNone(c)
        self.assertEqual(len(c), 54)

    def test_small_board_found_on_the_retry(self):
        img = _board_frame(13.0, (2400, 1350))
        s = 800 / 2400
        self.assertIsNone(distortion._find_board(img, s, distortion.PATTERN))  # 4.3 px squares: lost
        c = distortion.detect_corners(img, max_dim=800)  # retried at 1600 px
        self.assertIsNotNone(c)
        self.assertEqual(len(c), 54)

    def test_colour_charts_far(self):
        # ColorChecker Classic (~40 mm patches) at 2 m with the Wide: found on the 1600 px copy
        img, _ = synth.render_colour_chart(size=(WIDE_W, WIDE_H), patch=round(40 / WIDE_2M), gap=6)
        self.assertIsNotNone(colour.detect_chart(img))
        # Classic Mini (~13 mm patches) at 1 m: lost on the 1600 px copy, found on the full-size retry
        img, _ = synth.render_colour_chart(size=(WIDE_W, WIDE_H), patch=round(13 / WIDE_1M), gap=6)
        self.assertIsNotNone(colour.detect_chart(img))

    def test_height_model_at_2m(self):
        f = WIDE_W / 2 / math.tan(math.radians(51))  # focal length in px

        def m(h):
            return {"height_mm": h, "px_per_mm": f / (2000.0 - h)}

        hm = scale.height_model([m(0), m(150)])
        self.assertTrue(hm["valid"])
        self.assertAlmostEqual(hm["lens_to_soil_mm"], 2000, delta=1)
        self.assertNotIn("warning", hm)
        hm = scale.height_model([m(0), m(40)])  # seedling-height bar at 2 m: only 2 % apart
        self.assertTrue(hm["valid"])
        self.assertIn("warning", hm)
        self.assertAlmostEqual(scale.px_per_mm_at(hm, 20), f / 1980, delta=1e-6)
        # the 35 cm case: 4 cm apart is plenty, no warning
        f35 = f
        hm = scale.height_model([{"height_mm": h, "px_per_mm": f35 / (350.0 - h)} for h in (0, 40)])
        self.assertNotIn("warning", hm)


def _board_frame(sq_px, size, nx=10, ny=7):
    w, h = size
    c = 40
    hi = np.full(((ny + 2) * c, (nx + 2) * c), 215, np.float32)
    for j in range(ny):
        for i in range(nx):
            if (i + j) % 2 == 0:
                hi[(j + 1) * c:(j + 2) * c, (i + 1) * c:(i + 2) * c] = 25
    M = cv2.getRotationMatrix2D((hi.shape[1] / 2, hi.shape[0] / 2), 10, sq_px / c)
    M[0, 2] += w / 2 - hi.shape[1] / 2
    M[1, 2] += h / 2 - hi.shape[0] / 2
    out = cv2.warpAffine(hi, M, (w, h), flags=cv2.INTER_AREA, borderValue=75)
    out = cv2.GaussianBlur(out, (0, 0), 0.8) + np.random.default_rng(0).normal(0, 3, (h, w))
    return np.clip(out, 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- grey reference (Pi)


@unittest.skipUnless(HAVE_ARUCO, "needs cv2.aruco")
class TestGreyReferenceFar(unittest.TestCase):
    """The Pi measures the grey card on the half-size copy of each photo."""

    @classmethod
    def setUpClass(cls):
        from trellis_cam import refpatch
        import test_refpatch as tr

        cls.rp, cls.tr = refpatch, tr

    def test_markers_found_where_the_wizard_says(self):
        cases = (("wide", 1000, None, (2304, 1296)), ("hq", 2000, 16, (2028, 1520)), ("hq", 2000, 8, (2028, 1520)))
        for variant, height, lens, size in cases:
            o = sw.optics(variant, height, lens)
            ppm = 1 / (2 * o["mm_per_px"])
            with self.subTest(variant=variant, height=height, lens=lens):
                self.assertTrue(o["markers_ok"])
                img, truth = self.tr.make_scene(w=size[0], h=size[1], px_per_mm=ppm, angle=8, seed=5)
                r = self.rp.find_reference(img)
                self.assertEqual(r.method, "markers", r.reason)
                self.assertTrue(r.usable, r.stats.reason)

    def test_wide_2m_markers_too_small_but_roi_works(self):
        o = sw.optics("wide", 2000)
        self.assertFalse(o["markers_ok"])
        ppm = 1 / (2 * o["mm_per_px"])  # 0.47 px/mm: a 30 mm marker is 14 px (2.3 px per module)
        img, truth = self.tr.make_scene(w=2304, h=1296, layout=o["grey_card"], px_per_mm=ppm, seed=6)
        self.assertNotEqual(self.rp.find_reference(img).method, "markers")
        xs, ys = truth[:, 0], truth[:, 1]
        roi = [xs.min() / 2304, ys.min() / 1296, xs.max() / 2304, ys.max() / 1296]
        r = self.rp.find_reference(img, hint_roi=roi, mode="roi")
        self.assertTrue(r.usable, r.stats.reason)

    def test_min_marker_side_parameter(self):
        # OpenCV's default skips markers below 3 % of the image side (35 px in a 4608 px photo)
        g = np.full((100, 4608), 128, np.uint8)
        self.assertEqual(self.rp._aruco_raw(g), [])
        self.assertLess(4.0 * self.rp.MIN_MARKER_SIDE_PX / 4608, 0.03)


if __name__ == "__main__":
    unittest.main()
