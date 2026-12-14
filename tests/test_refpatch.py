"""Tests for device/trellis_cam/refpatch.py (grey / white reference patch finder).

Synthetic top-down scenes: soil with seedlings, the 3D-printed holder (black frame, grey card
window, two ArUco 4x4 markers) rendered at a given scale / rotation / position, lit by a coloured
illuminant, blurred, encoded as sRGB with noise. Marker tests need cv2.aruco (dev venv has it).
"""

import json
import math
import os
import sys
import time
import unittest
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "device"))

from trellis_cam import refpatch  # noqa: E402

try:
    import cv2

    HAVE_CV2 = hasattr(cv2, "aruco")
except Exception:  # pragma: no cover
    cv2 = None
    HAVE_CV2 = False

WARM = (1.0, 0.78, 0.48)  # ~3000 K-ish white LED, linear multipliers
COOL = (0.75, 0.9, 1.0)
BLURPLE = (1.0, 0.32, 0.85)  # red/blue grow light: green is weak
GREY = (0.18, 0.18, 0.18)
LEAF = (0.06, 0.22, 0.05)


def srgb_encode(lin):
    lin = np.clip(lin, 0.0, 1.0)
    s = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * np.power(lin, 1 / 2.4) - 0.055)
    return s * 255.0


def _marker_img(mid, px):
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    if hasattr(cv2.aruco, "generateImageMarker"):
        return cv2.aruco.generateImageMarker(d, mid, px, borderBits=1)
    return cv2.aruco.drawMarker(d, mid, px, borderBits=1)  # pragma: no cover


def holder_canvas(layout="card85", ppm=6.0, card_refl=GREY, markers=True, plate=True, holder=0,
                  hide_marker=None):
    """Linear reflectance canvas of the holder in layout mm, its mask, and the mm origin."""
    lay = refpatch.LAYOUTS[layout]
    ww, wh = lay["window"]
    mx, my = lay["marker_xy"]
    if plate:
        x0, x1 = -(mx + 22.0), mx + 22.0
        y0, y1 = -wh / 2 - 5.0, wh / 2 + 8.4
        y0 = min(y0, my - 22.0)
        y1 = max(y1, my + 22.0)
    else:
        x0, x1, y0, y1 = -ww / 2, ww / 2, -wh / 2, wh / 2
    W, H = int(round((x1 - x0) * ppm)), int(round((y1 - y0) * ppm))
    can = np.empty((H, W, 3), np.float32)
    can[:] = 0.035 if plate else card_refl

    def box(cx0, cy0, cx1, cy1):
        return (int(round((cx0 - x0) * ppm)), int(round((cy0 - y0) * ppm)),
                int(round((cx1 - x0) * ppm)), int(round((cy1 - y0) * ppm)))

    if plate:
        a, b, c, d = box(-ww / 2, -wh / 2, ww / 2, wh / 2)
        can[b:d, a:c] = card_refl
    if plate and markers:
        for side in (0, 1):
            if hide_marker == side:
                continue
            mid = refpatch.IDS_PER_HOLDER * holder + 2 * lay["type"] + side
            cx = -mx if side == 0 else mx
            a, b, c, d = box(cx - 20, my - 20, cx + 20, my + 20)
            can[b:d, a:c] = 0.85
            a, b, c, d = box(cx - 15, my - 15, cx + 15, my + 15)
            mk = _marker_img(mid, c - a)[: d - b, : c - a].astype(np.float32) / 255.0
            can[b:d, a:c] = (0.035 + mk * (0.85 - 0.035))[..., None]
    return can, (x0, y0)


def background(w, h, rng, n_plants=20):
    bg = np.empty((h, w, 3), np.float32)
    tex = rng.normal(0, 1, (h // 8 + 1, w // 8 + 1)).astype(np.float32)
    tex = cv2.resize(tex, (w, h), interpolation=cv2.INTER_LINEAR)
    soil = 0.05 * (1.0 + 0.35 * tex)
    bg[..., 0], bg[..., 1], bg[..., 2] = soil * 1.2, soil * 0.95, soil * 0.75
    for _ in range(n_plants):
        cx, cy = int(rng.uniform(0, w)), int(rng.uniform(0, h))
        r = int(rng.uniform(10, 30))
        for k in range(3):
            ang = rng.uniform(0, math.pi)
            cv2.ellipse(bg, (cx, cy), (r, max(3, r // 3)), math.degrees(ang + k), 0, 360, LEAF, -1)
    return bg


def make_scene(w=1280, h=720, layout="card85", px_per_mm=1.3, angle=0.0, centre=None,
               illum=(1.0, 1.0, 1.0), exposure=1.25, card_refl=GREY, markers=True, plate=True,
               holder=0, hide_marker=None, leaf=None, glare=None, seed=1, noise=1.2, blur=0.6,
               split_illum=None):
    """-> (uint8 sRGB image, truth window quad 4 x 2 in image pixels).

    leaf: (dx_mm, dy_mm, rx_mm, ry_mm) ellipse relative to the window centre (layout coords).
    glare: (dx_mm, dy_mm, radius_mm, strength) additive specular blob (linear, white light).
    split_illum: second illuminant for the right half of the image (mixed light)."""
    rng = np.random.default_rng(seed)
    centre = centre or (w / 2.0, h / 2.0)
    img = background(w, h, rng)
    ppm_c = 6.0
    can, (x0, y0) = holder_canvas(layout, ppm_c, card_refl, markers, plate, holder, hide_marker)
    s = px_per_mm / ppm_c
    can_s = cv2.resize(can, (max(1, int(round(can.shape[1] * s))), max(1, int(round(can.shape[0] * s)))),
                       interpolation=cv2.INTER_AREA)
    th = math.radians(angle)
    R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])

    def mm_to_img(p):  # continuous image coords, pixel k covers [k, k+1)
        p = np.asarray(p, dtype=np.float64)
        return p @ (R.T * px_per_mm) + np.asarray(centre)

    # small-canvas pixel i (OpenCV: integer = pixel centre) is at mm x0 + (i + 0.5) / ppm_small;
    # OpenCV destination integer k is continuous k + 0.5.
    D = np.diag([can.shape[1] / ppm_c / can_s.shape[1], can.shape[0] / ppm_c / can_s.shape[0]])
    A = np.zeros((2, 3))
    A[:, :2] = R * px_per_mm @ D
    A[:, 2] = R * px_per_mm @ (np.array([x0, y0]) + D @ np.array([0.5, 0.5])) + np.asarray(centre) - 0.5
    warped = cv2.warpAffine(can_s, A, (w, h), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))
    mask = cv2.warpAffine(np.ones(can_s.shape[:2], np.float32), A, (w, h), flags=cv2.INTER_LINEAR)
    img = img * (1 - mask[..., None]) + warped * mask[..., None]
    lay = refpatch.LAYOUTS[layout]
    ww, wh = lay["window"]
    if leaf is not None:
        dx, dy, rx, ry = leaf
        c = mm_to_img([dx, dy])
        cv2.ellipse(img, (int(c[0]), int(c[1])), (int(rx * px_per_mm), int(ry * px_per_mm)),
                    angle, 0, 360, LEAF, -1)
    light = np.empty_like(img)
    light[:] = np.asarray(illum, np.float32)
    if split_illum is not None:
        light[:, w // 2:] = np.asarray(split_illum, np.float32)
    img = img * light * exposure
    if glare is not None:
        dx, dy, r, k = glare
        c = mm_to_img([dx, dy])
        yy, xx = np.mgrid[0:h, 0:w]
        blob = k * np.exp(-(((xx - c[0]) ** 2 + (yy - c[1]) ** 2) / (2 * (r * px_per_mm) ** 2)))
        img = img + (blob[..., None] * np.asarray(illum, np.float32) * exposure)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    out = srgb_encode(img) + rng.normal(0, noise, img.shape)
    out = np.clip(np.round(out), 0, 255).astype(np.uint8)
    truth = mm_to_img([[-ww / 2, -wh / 2], [ww / 2, -wh / 2], [ww / 2, wh / 2], [-ww / 2, wh / 2]])
    return out, truth


def expected_gains(illum):
    return illum[1] / illum[0], illum[1] / illum[2]


class Helpers(unittest.TestCase):
    def assertGainsClose(self, stats, illum, tol=0.02):
        rg, bg = refpatch.neutral_gains(stats)
        er, eb = expected_gains(illum)
        self.assertIsNotNone(rg)
        self.assertIsNotNone(bg)
        self.assertLess(abs(rg / er - 1), tol, f"r gain {rg} vs {er}")
        self.assertLess(abs(bg / eb - 1), tol, f"b gain {bg} vs {eb}")

    def assertQuadClose(self, quad, truth, tol_px):
        q = refpatch._order_quad(np.asarray(quad))
        t = refpatch._order_quad(np.asarray(truth))
        err = np.abs(q - t).max()
        self.assertLess(err, tol_px, f"quad error {err:.1f}px\n{q}\n{t}")


# ---------------------------------------------------------------------------


@unittest.skipUnless(HAVE_CV2, "needs cv2.aruco")
class MarkerDetection(Helpers):
    def test_basic_markers(self):
        img, truth = make_scene()
        r = refpatch.find_reference(img)
        self.assertTrue(r.found, r.reason)
        self.assertEqual(r.method, "markers")
        self.assertEqual(r.insert, "card85")
        self.assertEqual(r.marker_ids, [0, 1])
        self.assertAlmostEqual(r.px_per_mm, 1.3, delta=0.05)
        self.assertQuadClose(r.quad, truth, 3.0)
        self.assertTrue(r.usable, r.stats.reason)
        self.assertEqual(r.stats.quality, "good", r.stats.flags)
        self.assertGainsClose(r.stats, (1, 1, 1))

    def test_rotation(self):
        for ang in (15, 37, 90, 180, -120):
            with self.subTest(angle=ang):
                img, truth = make_scene(angle=ang, illum=WARM, seed=ang + 500)
                r = refpatch.find_reference(img)
                self.assertEqual(r.method, "markers", r.reason)
                self.assertQuadClose(r.quad, truth, 3.5)
                self.assertTrue(r.usable, r.stats.reason)
                self.assertGainsClose(r.stats, WARM)

    def test_scale(self):
        # 0.95 px/mm ~ CM3 Wide at 40 cm, image corner; 1.7 ~ Wide at 30 cm centre
        for ppm in (0.95, 1.3, 1.7, 2.5):
            with self.subTest(px_per_mm=ppm):
                img, truth = make_scene(px_per_mm=ppm, angle=8, seed=int(ppm * 10))
                r = refpatch.find_reference(img)
                self.assertEqual(r.method, "markers", r.reason)
                # within half the 12 % measurement inset: the measured region stays on the card
                self.assertQuadClose(r.quad, truth, max(3.5, 0.06 * 82.0 * ppm))
                self.assertTrue(r.usable)

    def test_off_centre_and_other_inserts(self):
        for lay, holder in (("tile50", 0), ("card4x6", 1), ("ptfe_tab", 2), ("mini109", 4)):
            with self.subTest(layout=lay):
                img, truth = make_scene(layout=lay, holder=holder, centre=(330, 470), angle=-20,
                                        px_per_mm=1.0 if lay in ("card4x6", "mini109") else 1.4,
                                        card_refl=(0.5, 0.5, 0.5) if lay == "ptfe_tab" else GREY)
                r = refpatch.find_reference(img)
                self.assertEqual(r.insert, lay)
                self.assertEqual(r.holder, holder)
                self.assertQuadClose(r.quad, truth, 4.0)
                self.assertTrue(r.usable, r.stats.reason)

    def test_one_marker_hidden(self):
        img, truth = make_scene(hide_marker=1, angle=25, illum=COOL)
        r = refpatch.find_reference(img)
        self.assertEqual(r.method, "markers")
        self.assertEqual(r.marker_ids, [0])
        self.assertQuadClose(r.quad, truth, 5.0)
        self.assertGainsClose(r.stats, COOL)

    def test_hint_roi_narrows_search(self):
        img, truth = make_scene(centre=(900, 250))
        roi = refpatch._frac_bbox(truth, 1280, 720)
        r = refpatch.find_reference(img, hint_roi=roi)
        self.assertEqual(r.method, "markers")
        self.assertQuadClose(r.quad, truth, 3.0)

    def test_full_res_refine(self):
        full, truth = make_scene(w=2560, h=1440, px_per_mm=2.6, seed=7, illum=WARM)
        lores = cv2.resize(full, (1280, 720), interpolation=cv2.INTER_AREA)
        r = refpatch.find_reference(lores, full_res=full)
        self.assertEqual(r.measured_on, "full_res")
        self.assertQuadClose(r.full_res_quad, truth, 5.0)
        self.assertGainsClose(r.stats, WARM, 0.015)
        self.assertGreater(r.stats.pixels, 3 * refpatch.measure_patch(lores, r.quad).pixels)


@unittest.skipUnless(HAVE_CV2, "needs cv2 for the synthetic renderer")
class ColourCasts(Helpers):
    def test_gains_neutralise_casts(self):
        for name, illum in (("warm", WARM), ("cool", COOL), ("blurple", BLURPLE)):
            with self.subTest(light=name):
                img, _ = make_scene(illum=illum, angle=12, seed=3)
                r = refpatch.find_reference(img)
                self.assertTrue(r.usable, r.reason)
                self.assertGainsClose(r.stats, illum)
                rg, bg = refpatch.neutral_gains(r.stats)
                lin = r.stats.linear_rgb
                self.assertAlmostEqual(lin[0] * rg / lin[1], 1.0, places=3)
                self.assertAlmostEqual(lin[2] * bg / lin[1], 1.0, places=3)

    def test_absolute_gains_and_autoadjust_compat(self):
        img, _ = make_scene(illum=WARM)
        st = refpatch.find_reference(img).stats
        rg, bg = refpatch.neutral_gains(st, current_gains=(2.0, 1.5))
        er, eb = expected_gains(WARM)
        self.assertAlmostEqual(rg, 2.0 * er, delta=0.04 * 2 * er)
        self.assertAlmostEqual(bg, 1.5 * eb, delta=0.04 * 1.5 * eb)
        d = st.to_dict()
        for k in ("valid", "reason", "mean_rgb", "linear_rgb", "clipped_pct", "r_over_g", "b_over_g",
                  "error_pct", "pixels"):
            self.assertIn(k, d)
        json.dumps(d)  # serialisable for logs
        self.assertEqual(refpatch.neutral_gains(d), refpatch.neutral_gains(st))
        # the autoadjust controller accepts the dict as its patch measurement
        try:
            from trellis_cam import autoadjust
        except Exception as e:  # pragma: no cover
            self.skipTest(f"autoadjust not importable: {e}")
        if not hasattr(autoadjust, "WhiteBalanceController"):
            self.skipTest("autoadjust has no WhiteBalanceController")
        p = dict(autoadjust.DEFAULTS["wb_reference"])
        p["persist_frames"] = 1
        ctl = autoadjust.WhiteBalanceController(p)
        out = ctl.update([1.0, 1.0], d)
        self.assertEqual(out["action"], "adjust")
        self.assertGreater(out["gains"][1], 1.0)  # warm light: more blue gain

    def test_mixed_light_flagged(self):
        # left half warm LED, right half daylight-ish: the card straddles the boundary
        img, _ = make_scene(illum=WARM, split_illum=COOL)
        r = refpatch.find_reference(img)
        self.assertTrue(r.found)
        self.assertGreater(r.stats.chroma_spread_pct, refpatch.CHROMA_SPREAD_MARGINAL_PCT)
        self.assertNotEqual(r.stats.quality, "good")


@unittest.skipUnless(HAVE_CV2, "needs cv2 for the synthetic renderer")
class Quality(Helpers):
    def test_partial_leaf_occlusion(self):
        img, _ = make_scene(leaf=(30, 10, 14, 9), illum=WARM)
        r = refpatch.find_reference(img)
        st = r.stats
        self.assertIn("occluded", st.flags)
        self.assertGreater(st.occluded_pct, refpatch.OCCLUDED_MARGINAL_PCT)
        self.assertTrue(st.usable)
        self.assertEqual(st.quality, "marginal")
        self.assertGainsClose(st, WARM, 0.025)  # leaf pixels rejected

    def test_heavy_occlusion_is_bad(self):
        img, _ = make_scene(leaf=(0, 0, 40, 22), hide_marker=None)
        r = refpatch.find_reference(img)
        self.assertTrue(r.found)  # markers still visible
        self.assertFalse(r.usable)
        self.assertEqual(r.stats.quality, "bad")

    def test_small_glare_flagged(self):
        img, _ = make_scene(glare=(-20, -8, 3.5, 0.5))
        st = refpatch.find_reference(img).stats
        self.assertIn("glare", st.flags)
        self.assertTrue(st.usable)
        self.assertGainsClose(st, (1, 1, 1), 0.02)

    def test_big_glare_is_bad(self):
        img, _ = make_scene(glare=(0, 0, 30, 0.6))
        st = refpatch.find_reference(img).stats
        self.assertFalse(st.usable)

    def test_too_dark(self):
        img, _ = make_scene(exposure=0.02)
        st = refpatch.find_reference(img).stats
        self.assertFalse(st.usable)
        self.assertIn("dark", st.reason)

    def test_white_ptfe_clipped_channel(self):
        # white PTFE at a grey-card exposure: green (strongest after WB) clips
        img, _ = make_scene(layout="ptfe_tab", card_refl=(0.95, 0.95, 0.95), exposure=1.9, illum=WARM)
        r = refpatch.find_reference(img)
        self.assertEqual(r.insert, "ptfe_tab")
        st = r.stats
        self.assertIn("g", st.clipped_channels)
        self.assertFalse(st.usable)
        self.assertEqual(refpatch.neutral_gains(st), (None, None))
        self.assertIn("clipped", st.reason)

    def test_white_ptfe_with_headroom(self):
        img, _ = make_scene(layout="ptfe_tab", card_refl=(0.95, 0.95, 0.95), exposure=0.8, illum=WARM)
        st = refpatch.find_reference(img).stats
        self.assertTrue(st.usable, st.reason)
        self.assertTrue(st.white)
        self.assertIn("white_reference", st.flags)
        self.assertGreater(st.headroom_ev, 0)
        self.assertGainsClose(st, WARM)

    def test_white_partly_clipped_uses_unclipped_pixels(self):
        # brightness gradient: a few percent of pixels clip, the rest is measured
        img, truth = make_scene(layout="ptfe_tab", card_refl=(0.95, 0.95, 0.95), exposure=0.85,
                                glare=(-30, -15, 8, 0.4))
        st = refpatch.find_reference(img).stats
        self.assertGreater(st.clipped_pct, 0.0)
        self.assertEqual(st.clipped_channels, [])
        self.assertIsNotNone(refpatch.neutral_gains(st)[0])


@unittest.skipUnless(HAVE_CV2, "needs cv2 for the synthetic renderer")
class NumpyFallback(Helpers):
    def test_roi_mode_without_opencv(self):
        img, truth = make_scene(illum=BLURPLE, angle=5, markers=True)
        roi = refpatch._frac_bbox(truth, 1280, 720)
        # user draws a loose box around the card
        roi = [roi[0] - 0.02, roi[1] - 0.03, roi[2] + 0.02, roi[3] + 0.03]
        with mock.patch.object(refpatch, "_HAVE_ARUCO", False):
            self.assertFalse(refpatch.aruco_available())
            r = refpatch.find_reference(img, hint_roi=roi)
        self.assertEqual(r.method, "roi", r.reason)
        self.assertTrue(r.usable, r.stats.reason)
        self.assertGainsClose(r.stats, BLURPLE)

    def test_roi_direct_when_roi_is_inside_the_card(self):
        img, truth = make_scene(illum=WARM)
        c = truth.mean(axis=0)
        roi = [(c[0] - 30) / 1280, (c[1] - 20) / 720, (c[0] + 30) / 1280, (c[1] + 20) / 720]
        r = refpatch.find_reference(img, hint_roi=roi, use_markers=False)
        self.assertIn(r.method, ("roi", "roi_direct"))
        self.assertGainsClose(r.stats, WARM)

    def test_centre_held_card(self):
        # one-tap setup: a bare grey card held in view near the centre, no markers, no ROI
        for name, illum, ang in (("white", (1, 1, 1), 20), ("warm", WARM, -10), ("blurple", BLURPLE, 0)):
            with self.subTest(light=name):
                img, truth = make_scene(layout="card85", plate=False, markers=False, illum=illum,
                                        angle=ang, centre=(700, 330), px_per_mm=1.6, seed=11)
                r = refpatch.find_reference(img)
                self.assertEqual(r.method, "centre", r.reason)
                self.assertTrue(r.usable, r.stats.reason)
                self.assertGainsClose(r.stats, illum)
                inter = np.asarray(r.quad).mean(axis=0) - truth.mean(axis=0)
                self.assertLess(np.hypot(*inter), 15)

    def test_centre_held_white_sheet(self):
        img, truth = make_scene(plate=False, markers=False, card_refl=(0.8, 0.8, 0.8), exposure=0.9,
                                illum=COOL, px_per_mm=1.8)
        r = refpatch.find_reference(img, mode="centre")
        self.assertTrue(r.usable, r.reason)
        self.assertGainsClose(r.stats, COOL)

    def test_no_reference_in_plain_scene(self):
        rng = np.random.default_rng(5)
        bg = background(1280, 720, rng, n_plants=40) * 1.2
        img = np.clip(np.round(srgb_encode(bg) + rng.normal(0, 1.2, bg.shape)), 0, 255).astype(np.uint8)
        r = refpatch.find_reference(img)
        self.assertFalse(r.usable)

    def test_measure_patch_roi_formats(self):
        img, truth = make_scene(illum=WARM)
        bb = refpatch._frac_bbox(truth, 1280, 720)
        s1 = refpatch.measure_patch(img, bb)
        px = [bb[0] * 1280, bb[1] * 720, bb[2] * 1280, bb[3] * 720]
        s2 = refpatch.measure_patch(img, px)
        s3 = refpatch.measure_patch(img, truth)
        for s in (s1, s2, s3):
            self.assertTrue(s.usable, s.reason)
            self.assertGainsClose(s, WARM)
        self.assertAlmostEqual(s1.linear_rgb[1], s2.linear_rgb[1], places=3)

    def test_pil_and_linear_uint16_input(self):
        from PIL import Image

        img, truth = make_scene(illum=COOL)
        st = refpatch.measure_patch(Image.fromarray(img), truth)
        self.assertGainsClose(st, COOL)
        # linear 16-bit (e.g. a demosaiced RAW): a flat patch with a known cast
        a = np.zeros((200, 300, 3), np.uint16)
        a[:] = (np.array([0.3, 0.2, 0.1]) * 65535).astype(np.uint16)
        st = refpatch.measure_patch(a, [0.1, 0.1, 0.9, 0.9], encoding="linear")
        rg, bg = refpatch.neutral_gains(st)
        self.assertAlmostEqual(rg, 0.2 / 0.3, places=3)
        self.assertAlmostEqual(bg, 2.0, places=3)

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            refpatch.measure_patch(np.zeros((10, 10)), [0, 0, 1, 1])
        st = refpatch.measure_patch(np.zeros((100, 100, 3), np.uint8), [0.5, 0.5, 0.51, 0.51])
        self.assertFalse(st.usable)
        self.assertEqual(refpatch.neutral_gains(None), (None, None))


@unittest.skipUnless(HAVE_CV2, "needs cv2 for the synthetic renderer")
class Speed(unittest.TestCase):
    def test_lores_timing(self):
        img, truth = make_scene(illum=WARM, angle=10)
        roi = refpatch._frac_bbox(truth, 1280, 720)
        cases = {
            "markers": dict(),
            "markers+hint": dict(hint_roi=roi),
            "roi (numpy)": dict(hint_roi=roi, use_markers=False),
            "centre (numpy)": dict(use_markers=False),
        }
        times = {}
        for name, kw in cases.items():
            refpatch.find_reference(img, **kw)
            t = []
            for _ in range(5):
                t0 = time.perf_counter()
                r = refpatch.find_reference(img, **kw)
                t.append((time.perf_counter() - t0) * 1000)
            self.assertTrue(r.found, name)
            times[name] = min(t)
        sys.stderr.write("\nrefpatch 1280x720 timings (ms, this machine): "
                         + ", ".join(f"{k} {v:.1f}" for k, v in times.items()) + "\n")
        # generous bound for a desktop; the Pi 5 is ~3-4x slower than a modern desktop core
        self.assertLess(max(times.values()), 150)


class LayoutMatchesScad(unittest.TestCase):
    def test_layout_json(self):
        p = os.path.join(ROOT, "hardware", "grey_card_holder", "layout.json")
        if not os.path.exists(p):
            self.skipTest("layout.json not built")
        with open(p, encoding="utf-8") as f:
            scad = json.load(f)
        for name, lay in refpatch.LAYOUTS.items():
            with self.subTest(insert=name):
                s = scad[name]
                self.assertEqual(s["type"], lay["type"])
                for k in ("window", "marker_xy"):
                    np.testing.assert_allclose(s[k], lay[k], atol=0.05)
                self.assertAlmostEqual(s["marker_mm"], refpatch.MARKER_MM)


if __name__ == "__main__":
    unittest.main()
