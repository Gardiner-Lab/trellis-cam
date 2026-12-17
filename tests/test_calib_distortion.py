"""trellis_calib lens-distortion calibration on synthetic checkerboards with known intrinsics.

    .venv/Scripts/python -m unittest discover -s tests -p "test_calib_distortion.py"
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

from _optional import require_modules  # noqa: E402

require_modules("cv2", "trellis_calib.distortion")  # desktop-only: skipped on the Pi

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))

from trellis_calib import distortion as dist  # noqa: E402
from trellis_calib import synth  # noqa: E402

SIZE = (960, 540)


def geometric_error(pts, true_model, K, D, est):
    """For each pixel: its ray through the TRUE lens, projected back through the ESTIMATED lens,
    compared with the pixel, in original-image pixels. Returns (raw error, error after removing
    a best-fit uniform scale + offset about the image). A ~0.2 % focal-length / distortion
    trade-off is such a uniform scale; the px/mm step measures in the same undistorted image and
    absorbs it, so the second number is what measurements see."""
    ray = dist.undistort_points(pts, true_model, K, D, K)
    back = dist.distort_points(ray, est["model"], np.array(est["camera_matrix"]), np.array(est["dist_coeffs"]), K)
    raw = np.linalg.norm(back - pts, axis=1)
    M = np.zeros((2 * len(pts), 3))
    M[0::2, 0], M[0::2, 1] = back[:, 0], 1
    M[1::2, 0], M[1::2, 2] = back[:, 1], 1
    sol, *_ = np.linalg.lstsq(M, pts.reshape(-1), rcond=None)
    fit = np.stack([sol[0] * back[:, 0] + sol[1], sol[0] * back[:, 1] + sol[2]], axis=1)
    return raw, np.linalg.norm(fit - pts, axis=1)


def covered_grid(views, size, step=10):
    allc = np.concatenate([c.reshape(-1, 2) for _, c in views]).astype(np.float32)
    hull = cv2.convexHull(allc)
    ys, xs = np.mgrid[step:size[1]:step, step:size[0]:step]
    pts = np.stack([xs.ravel(), ys.ravel()], 1).astype(np.float64)
    inside = np.array([cv2.pointPolygonTest(hull, (float(x), float(y)), False) >= 0 for x, y in pts])
    return pts[inside]


class _Case:
    size = SIZE
    seed = 3
    model = ""
    K = D = None
    distance = 0.0

    @classmethod
    def setUpClass(cls):
        imgs = synth.checker_views(cls.K, cls.D, cls.model, cls.size, n=12, distance_mm=cls.distance, spread=0.9,
                                   seed=cls.seed)
        cls.views = [(f"v{i}", c) for i, im in enumerate(imgs) for c in [dist.detect_corners(im)] if c is not None]
        cls.res = dist.calibrate(cls.views, cls.size, alpha=0.5)

    def test_detects_and_fits(self):
        self.assertGreaterEqual(len(self.views), 10)
        self.assertIn(self.res["status"], ("pass", "warn"))
        self.assertLess(self.res["rms_px"], 0.3)
        self.assertEqual(self.res["coverage"]["zones_covered"], 9)

    def test_intrinsics(self):
        K = np.array(self.res["camera_matrix"])
        self.assertAlmostEqual(K[0, 0] / self.K[0, 0], 1.0, delta=0.01)
        self.assertAlmostEqual(K[1, 1] / self.K[1, 1], 1.0, delta=0.01)
        self.assertAlmostEqual(K[0, 2], self.K[0, 2], delta=0.01 * self.size[0])
        self.assertAlmostEqual(K[1, 2], self.K[1, 2], delta=0.01 * self.size[0])

    def test_undistortion_error_below_1px(self):
        pts = covered_grid(self.views, self.size)
        raw, geo = geometric_error(pts, self.model, self.K, self.D, self.res)
        print(f"\n  [{self.model}] chosen {self.res['model']}, RMS {self.res['rms_px']:.3f} px, "
              f"fx {self.res['focal_px'][0]:.1f} (true {self.K[0, 0]:.0f}), undistortion error "
              f"median {np.median(geo):.3f} / max {geo.max():.3f} px (raw {np.median(raw):.2f} / {raw.max():.2f})")
        self.assertLess(float(geo.max()), 1.0)
        self.assertLess(float(np.median(geo)), 0.3)

    def test_straight_lines_after_undistortion(self):
        st = self.res["straightness"]
        self.assertGreater(st["raw_max_px"], 1.0)  # the lens visibly bends the board edges ...
        self.assertLess(st["undistorted_max_px"], 0.5 * st["raw_max_px"])  # ... and the model straightens them
        self.assertLess(st["undistorted_rms_px"], 0.2)


class TestStandardLens(_Case, unittest.TestCase):
    model = "standard"
    K = np.array([[680.0, 0, 482.0], [0, 680.0, 266.0], [0, 0, 1]])
    D = np.array([-0.28, 0.10, 0.0005, -0.0003, -0.015])
    distance = 450.0

    def test_model_family(self):
        self.assertIn(self.res["model"], ("standard", "rational"))


class TestWideFisheye(_Case, unittest.TestCase):
    """~CM3 Wide geometry (102 deg HFOV): the fisheye model must win on cross-validated error."""
    model = "fisheye"
    size = (1280, 720)
    seed = 1
    K = synth.WIDE_K
    D = synth.WIDE_D
    distance = 330.0

    def test_model_choice(self):
        self.assertEqual(self.res["model"], "fisheye")
        comp = self.res["models_compared"]
        self.assertLess(comp["fisheye"]["cv_rms_px"], comp["standard"]["cv_rms_px"])


class TestHelpers(unittest.TestCase):
    def test_too_few_views(self):
        r = dist.calibrate([("a", np.zeros((54, 1, 2), np.float32))], SIZE)
        self.assertEqual(r["status"], "fail")

    def test_no_board(self):
        self.assertIsNone(dist.detect_corners(np.full((540, 960), 128, np.uint8)))

    def test_distort_inverts_undistort(self):
        K = TestWideFisheye.K
        pts = np.array([[100.0, 80.0], [480.0, 270.0], [900.0, 500.0]])
        for model, D in (("fisheye", TestWideFisheye.D), ("standard", TestStandardLens.D)):
            und = dist.undistort_points(pts, model, K, D, K)
            back = dist.distort_points(und, model, K, D, K)
            np.testing.assert_allclose(back, pts, atol=1e-3)


if __name__ == "__main__":
    unittest.main()
