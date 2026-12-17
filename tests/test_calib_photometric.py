"""trellis_calib colour chart, flat field and scale bar on synthetic images.

    .venv/Scripts/python -m unittest discover -s tests -p "test_calib_photometric.py"
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from _optional import require_modules  # noqa: E402

require_modules("trellis_calib.colour", "trellis_calib.common")  # desktop-only: skipped on the Pi

from trellis_calib import colour, flatfield, scale, synth  # noqa: E402
from trellis_calib.common import delta_e2000  # noqa: E402


class TestDeltaE2000(unittest.TestCase):
    def test_sharma_reference_pairs(self):
        # Sharma, Wu & Dalal (2005) test data, pairs 1, 7, 13, 25, 34
        pairs = [((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485), 2.0425),
                 ((50.0, 0.0, 0.0), (50.0, -1.0, 2.0), 2.3669),
                 ((50.0, 2.5, 0.0), (56.0, -27.0, -3.0), 31.9030),
                 ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
                 ((22.7233, 20.0904, -46.6940), (23.0331, 14.9730, -42.5619), 2.0373)]
        for a, b, de in pairs:
            self.assertAlmostEqual(float(delta_e2000(a, b)), de, places=3)


class TestColourChart(unittest.TestCase):
    def test_detect_all_orientations_and_reduce_delta_e(self):
        for o in range(4):
            with self.subTest(orientation=o):
                img, truth = synth.render_colour_chart(orientation=o, angle_deg=6 + 3 * o)
                det = colour.detect_chart(img)
                self.assertIsNotNone(det)
                err = np.linalg.norm(det["centres"] - truth, axis=1)
                self.assertLess(float(err.max()), 2.0)
                r = colour.analyse_chart(img)
                self.assertEqual(r["status"], "pass")
                before, after = r["delta_e_before"]["mean"], r["delta_e_after"]["mean"]
                if o == 0:
                    print(f"\n  [colour] dE2000 mean {before:.2f} -> {after:.2f} (max {r['delta_e_before']['max']:.1f} -> "
                          f"{r['delta_e_after']['max']:.1f}), leave-one-out {r['delta_e_loo']['mean']:.2f}, {r['model']}")
                self.assertGreater(before, 5.0)
                self.assertLess(after, 2.0)
                self.assertLess(r["delta_e_loo"]["mean"], 3.0)
                self.assertLess(r["white_balance_error_after"], r["white_balance_error_before"])

    def test_mirrored_chart(self):  # camera hflip without vflip
        img, truth = synth.render_colour_chart(angle_deg=4)
        det = colour.detect_chart(np.ascontiguousarray(img[:, ::-1]))
        self.assertIsNotNone(det)
        self.assertTrue(det["mirrored"])
        mirrored = truth.copy()
        mirrored[:, 0] = img.shape[1] - 1 - truth[:, 0]
        self.assertLess(float(np.linalg.norm(det["centres"] - mirrored, axis=1).max()), 2.0)

    def test_manual_corners(self):
        img, truth = synth.render_colour_chart()
        r = colour.analyse_chart(img, corners=[truth[0], truth[5], truth[23], truth[18]])
        self.assertEqual(r["detection"]["method"], "manual")
        self.assertLess(r["delta_e_after"]["mean"], 2.0)

    def test_no_chart(self):
        rng = np.random.default_rng(0)
        img = rng.integers(60, 90, (540, 960, 3), dtype=np.uint8)
        r = colour.analyse_chart(img)
        self.assertEqual(r["status"], "fail")

    def test_clipped_patches_left_out(self):
        img, truth = synth.render_colour_chart(exposure=1.6)
        r = colour.analyse_chart(img)
        unused = [p["name"] for p in r["patches"] if not p["used"]]
        self.assertIn("white 9.5", unused)


class TestFlatField(unittest.TestCase):
    def test_recovers_vignetting(self):
        img, S = synth.render_flat(size=(960, 540))
        img2, _ = synth.render_flat(size=(960, 540), seed=9)
        r = flatfield.compute_flat([img, img2])
        self.assertEqual(r["status"], "pass")
        g = flatfield.gain_full(r["gain"], (960, 540))
        prod = S[..., ::-1] * g  # true shading (RGB -> BGR) x recovered gain must be flat
        for c in range(3):
            rel = prod[..., c] / np.median(prod[..., c])
            self.assertLess(float(np.percentile(np.abs(rel - 1), 99)), 0.02)
        print(f"\n  [flat] non-uniformity {r['nonuniformity_before']:.1%} -> {r['nonuniformity_after']:.2%}, "
              f"corners {r['corner_to_centre']}")
        self.assertLess(r["nonuniformity_after"], 0.01)
        self.assertGreater(r["nonuniformity_before"], 0.1)

    def test_dark_frame(self):
        dark = np.full((90, 160, 3), 2, np.uint8)
        self.assertEqual(flatfield.dark_stats(dark)["status"], "pass")
        self.assertEqual(flatfield.dark_stats(np.full((90, 160, 3), 80, np.uint8))["status"], "warn")

    def test_partial_sheet_is_reported(self):
        img, _ = synth.render_flat(size=(960, 540))
        img[:, :500] = 5  # sheet does not cover the left half
        r = flatfield.compute_flat([img])
        self.assertTrue(any("usable sheet" in w for w in r["warnings"]))


class TestScaleBar(unittest.TestCase):
    def test_detection_accuracy(self):
        errs = []
        for ppm, ang, c in ((2.0, 5, (0.4, 0.5)), (3.3, -28, (0.6, 0.45)), (5.5, 63, (0.5, 0.5)), (4.1, 180 + 15, (0.5, 0.6))):
            with self.subTest(ppm=ppm, angle=ang):
                img, truth = synth.render_scale_scene(ppm, angle_deg=ang, centre=c)
                d = scale.detect_scale_bar(img)
                self.assertIsNotNone(d)
                self.assertEqual(d["n_blocks"], 6)
                err = abs(d["px_per_mm"] / ppm - 1)
                errs.append(err)
                self.assertLess(err, 0.005)
                if d["square_px_per_mm"]:
                    self.assertLess(abs(d["square_px_per_mm"] / ppm - 1), 0.03)
        print(f"\n  [scale] px/mm error max {max(errs):.3%} over {len(errs)} synthetic bars")

    def test_no_bar(self):
        rng = np.random.default_rng(1)
        img = rng.integers(50, 120, (540, 960, 3), dtype=np.uint8)
        self.assertIsNone(scale.detect_scale_bar(img))

    def test_height_model(self):
        f, D = 700.0, 370.0  # focal (px) and lens-to-soil distance (mm)
        meas = [{"height_mm": h, "px_per_mm": f / (D - h)} for h in (0.0, 60.0)]
        m = scale.height_model(meas)
        self.assertTrue(m["valid"])
        self.assertAlmostEqual(m["lens_to_soil_mm"], D, delta=0.5)
        self.assertAlmostEqual(scale.px_per_mm_at(m, 30.0), f / (D - 30.0), places=4)
        self.assertIsNone(scale.height_model(meas[:1]))
        bad = scale.height_model([{"height_mm": 0, "px_per_mm": 3.0}, {"height_mm": 50, "px_per_mm": 2.0}])
        self.assertFalse(bad["valid"])


if __name__ == "__main__":
    unittest.main()
