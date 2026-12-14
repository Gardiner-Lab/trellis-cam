"""Tests for device/trellis_cam/autoadjust.py (automatic WB / exposure / focus adjustment).

Pure logic on synthetic frames: a simple camera model renders a scene whose grey patch and
brightness respond to the applied colour gains / exposure like the real ISP would (linear light
x gains, then the sRGB curve).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_autoadjust.py"
"""

from __future__ import annotations

import csv
import io
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from trellis_cam import autoadjust as aa  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402

ROI = [0.1, 0.1, 0.3, 0.3]


def _ENC(lin):
    """Vectorised sRGB encode (linear 0-1 -> 0-255 float), same curve as aa.linear_to_srgb."""
    c = np.clip(lin, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055) * 255.0


def render(gains, illum=(0.45, 1.0, 0.7), level=0.35, noise=0.0, size=(160, 90), seed=None,
           roi=ROI, exposure=1.0):
    """Synthetic frame: green 'plants' background + a neutral patch in ``roi``.

    ``illum`` = camera-native response to the light (R, G, B), i.e. the colour cast the gains
    must undo; processed linear = illum * [gr, 1, gb] * level * exposure, then sRGB-encoded."""
    w, h = size
    rng = np.random.default_rng(seed)
    lin = np.empty((h, w, 3))
    lin[...] = np.array([0.08, 0.25, 0.06])  # foliage reflectance
    x0, y0, x1, y1 = (int(roi[0] * w), int(roi[1] * h), int(roi[2] * w), int(roi[3] * h))
    lin[y0:y1, x0:x1] = 1.0  # neutral patch
    lin = lin * np.array(illum) * np.array([gains[0], 1.0, gains[1]]) * level * exposure
    if noise:
        lin = lin * (1.0 + rng.normal(0.0, noise, size=lin.shape))
    srgb = np.clip(np.rint(_ENC(np.clip(lin, 0, 1))), 0, 255).astype(np.uint8)
    return Image.fromarray(srgb)


def ideal_for(illum):
    return [illum[1] / illum[0], illum[1] / illum[2]]


class TestValidation(unittest.TestCase):
    def test_defaults_simplest_first(self):
        c = aa.validate({})
        self.assertEqual((c["white_balance"], c["exposure"], c["focus"]), ("locked", "locked", "daily"))
        self.assertIsNone(c["reference_roi"])
        self.assertEqual(aa.validate(None), c)

    def test_partial_nested_override(self):
        c = aa.validate({"white_balance": "reference", "wb_reference": {"deadband_pct": "3"}})
        self.assertEqual(c["wb_reference"]["deadband_pct"], 3.0)
        self.assertEqual(c["wb_reference"]["persist_frames"], 3)  # default kept

    def test_errors(self):
        bad = [
            {"white_balance": "manual"},
            {"exposure": "auto"},
            {"focus": "continuous"},
            {"bogus": 1},
            {"wb_reference": {"nope": 1}},
            {"wb_reference": 5},
            {"wb_reference": {"min_gain": 4, "max_gain": 2}},
            {"wb_reference": {"persist_frames": 1.5}},
            {"bounded_exposure": {"metric": "max"}},
            {"bounded_exposure": {"min_exposure_us": 5000, "max_exposure_us": 100}},
            {"bounded_exposure": {"max_gain": 0.5}},
            {"bounded_exposure": {"target": True}},
            {"daily": {"settle_minutes": -1}},
            {"focus_drift": {"drop_pct": 0}},
            {"reference_roi": [0.1, 0.1, 0.2]},
            {"reference_roi": [0.1, 0.1, 1.5, 0.2]},
            {"reference_roi": [0.1, 0.1, 0.101, 0.5]},
            {"reference_roi": "box"},
        ]
        for patch in bad:
            with self.subTest(patch=patch), self.assertRaises(ValueError) as cm:
                aa.validate(patch)
            self.assertIn("camera.auto_adjust", str(cm.exception))

    def test_roi_normalised(self):
        self.assertEqual(aa.validate_roi([0.5, 0.6, 0.2, 0.1]), [0.2, 0.1, 0.5, 0.6])
        self.assertIsNone(aa.validate_roi(None))
        self.assertIsNone(aa.validate_roi([]))

    def test_recommended_and_warnings(self):
        self.assertEqual(aa.recommended_modes(True),
                         {"white_balance": "locked", "exposure": "locked", "focus": "daily"})
        self.assertEqual(aa.recommended_modes(False, changing_light=True),
                         {"white_balance": "daily", "exposure": "daily", "focus": "locked"})
        for part, modes in (("white_balance", aa.WB_MODES), ("exposure", aa.EXPOSURE_MODES),
                            ("focus", aa.FOCUS_MODES)):
            self.assertEqual(set(aa.MODE_HINTS[part]), set(modes))
        self.assertIn("Advanced", aa.MODE_HINTS["white_balance"]["reference"])
        self.assertIn("RAW", aa.MODE_HINTS["raw_note"])
        w = aa.mode_warnings(aa.validate({"white_balance": "auto"}))
        self.assertTrue(any("AUTO" in x for x in w))
        self.assertIn(aa.RAW_NOTE, w)
        w = aa.mode_warnings(aa.validate({"white_balance": "reference"}))
        self.assertTrue(any("no reference patch" in x for x in w))
        w = aa.mode_warnings(aa.validate({"focus": "daily"}), af_capable=False)
        self.assertTrue(any("no autofocus" in x for x in w))
        self.assertEqual(aa.mode_warnings(aa.validate({})), [])


class TestMeasurements(unittest.TestCase):
    def test_srgb_roundtrip(self):
        for v in (0, 10, 50, 118, 200, 255):
            self.assertAlmostEqual(aa.linear_to_srgb(aa.srgb_to_linear(v)), v, delta=1e-6)

    def test_neutral_patch_has_zero_error(self):
        illum = (0.45, 1.0, 0.7)
        st = aa.patch_stats(render(ideal_for(illum), illum), ROI)
        self.assertTrue(st["valid"], st)
        self.assertLess(st["error_pct"], 1.0)

    def test_cast_detected_and_ideal_gains(self):
        illum = (0.45, 1.0, 0.7)
        gains = [1.5, 1.2]
        st = aa.patch_stats(render(gains, illum), ROI)
        self.assertGreater(st["error_pct"], 10)
        ideal = aa.ideal_gains(gains, st["linear_rgb"])
        for got, want in zip(ideal, ideal_for(illum)):
            self.assertAlmostEqual(got, want, delta=want * 0.02)
        neutral = aa.as_shot_neutral(ideal)
        self.assertEqual(neutral[1], 1.0)
        self.assertAlmostEqual(neutral[0], illum[0], delta=0.01)
        self.assertAlmostEqual(neutral[2], illum[2], delta=0.01)

    def test_invalid_patch_reasons(self):
        illum = (0.45, 1.0, 0.7)
        dark = aa.patch_stats(render(ideal_for(illum), illum, level=0.003), ROI)
        self.assertFalse(dark["valid"])
        self.assertIn("dark", dark["reason"])
        clipped = aa.patch_stats(render(ideal_for(illum), illum, level=3.0), ROI)
        self.assertFalse(clipped["valid"])
        self.assertIn("clipped", clipped["reason"])

    def test_roi_pixels_inset_and_bounds(self):
        self.assertEqual(aa.roi_pixels([0.0, 0.0, 1.0, 1.0], 100, 50, inset=0.0), (0, 0, 100, 50))
        x0, y0, x1, y1 = aa.roi_pixels([0.1, 0.1, 0.3, 0.3], 100, 100)
        self.assertEqual((x0, y0, x1, y1), (12, 12, 28, 28))

    def test_luma_stats_and_sharpness(self):
        img = Image.new("RGB", (100, 100), (100, 100, 100))
        st = aa.luma_stats(img)
        self.assertAlmostEqual(st["mean"], 100, delta=0.5)
        self.assertEqual(st["clipped_high_pct"], 0)
        self.assertEqual(aa.sharpness(img), 0)
        checker = Image.fromarray((np.indices((64, 64)).sum(axis=0) % 2 * 255).astype(np.uint8)).convert("RGB")
        self.assertGreater(aa.sharpness(checker), aa.sharpness(checker.resize((16, 16)).resize((64, 64), Image.BILINEAR)))


class TestWhiteBalanceController(unittest.TestCase):
    def params(self, **kw):
        p = dict(aa.DEFAULTS["wb_reference"])
        p.update(kw)
        return p

    def run_loop(self, ctl, gains, illum, frames, noise=0.0, seed=1):
        history, adjustments = [list(gains)], 0
        for i in range(frames):
            st = aa.patch_stats(render(gains, illum, noise=noise, seed=seed + i), ROI)
            d = ctl.update(gains, st)
            if d["action"] == "adjust":
                gains = d["gains"]
                adjustments += 1
            history.append(list(gains))
        return gains, history, adjustments

    def test_converges_on_colour_cast(self):
        for illum in [(0.45, 1.0, 0.7), (0.8, 1.0, 0.35), (0.3, 1.0, 0.9)]:
            with self.subTest(illum=illum):
                ctl = aa.WhiteBalanceController(self.params())
                gains, hist, n = self.run_loop(ctl, [2.0, 1.6], illum, 40)
                want = ideal_for(illum)
                self.assertGreater(n, 0)
                for g, w in zip(gains, want):
                    self.assertAlmostEqual(g, w, delta=w * 0.02)
                st = aa.patch_stats(render(gains, illum), ROI)
                self.assertLess(st["error_pct"], 2.0)

    def test_no_overshoot_beyond_quantisation(self):
        illum = (0.45, 1.0, 0.7)
        ctl = aa.WhiteBalanceController(self.params())
        _, hist, _ = self.run_loop(ctl, [1.2, 1.0], illum, 40)
        want = ideal_for(illum)
        for ch in (0, 1):
            seq = [h[ch] for h in hist]
            # rising from below: never more than 2% past the ideal gain (8-bit patch values are
            # ~1.5% apart in linear light at mid-grey), and it settles there
            self.assertLessEqual(max(seq), want[ch] * 1.02, seq)
            self.assertLessEqual(abs(seq[-1] - want[ch]), want[ch] * 0.02)
            self.assertEqual(len(set(seq[-15:])), 1, seq)  # settled, no hunting

    def test_converges_when_response_is_steeper_than_srgb(self):
        """Patch values proportional to the gains in sRGB space (2.4x steeper than the linear
        model): damping + halving on reversal still converge, no endless oscillation."""
        cast = (0.85, 1.0, 1.15)
        ideal = [1.0 / cast[0], 1.0 / cast[2]]

        def frame(g):
            img = Image.new("RGB", (40, 40), (20, 120, 10))
            col = tuple(int(round(v)) for v in (140 * cast[0] * g[0], 140, 140 * cast[2] * g[1]))
            img.paste(col, (4, 4, 12, 12))
            return img

        ctl = aa.WhiteBalanceController(self.params(persist_frames=1, max_step_pct=30))
        gains, hist = [0.8, 1.1], []
        for _ in range(40):
            d = ctl.update(gains, aa.patch_stats(frame(gains), ROI))
            if d["action"] == "adjust":
                gains = d["gains"]
            hist.append(gains)
        for g, w in zip(gains, ideal):
            self.assertAlmostEqual(g, w, delta=w * 0.02)
        self.assertEqual(len(set(map(tuple, hist[-10:]))), 1, hist[-12:])

    def test_step_limit_and_persistence(self):
        illum = (0.45, 1.0, 0.7)
        ctl = aa.WhiteBalanceController(self.params(max_step_pct=5.0, persist_frames=3))
        gains = [1.2, 1.0]
        st = aa.patch_stats(render(gains, illum), ROI)
        self.assertEqual(ctl.update(gains, st)["action"], "hold")
        self.assertEqual(ctl.update(gains, st)["action"], "hold")
        d = ctl.update(gains, st)
        self.assertEqual(d["action"], "adjust")
        self.assertAlmostEqual(d["gains"][0], 1.26, places=3)
        self.assertAlmostEqual(d["gains"][1], 1.05, places=3)
        self.assertIn("step limited", d["reason"])

    def test_stable_under_noise(self):
        illum = (0.45, 1.0, 0.7)
        ctl = aa.WhiteBalanceController(self.params())
        start = [round(g, 4) for g in ideal_for(illum)]
        # ~1.5% per-pixel noise: the patch mean wobbles well inside the deadband
        gains, hist, n = self.run_loop(ctl, start, illum, 150, noise=0.015)
        self.assertEqual(n, 0, hist[-5:])
        # small real offset (1% - inside the 2% deadband) is also left alone
        ctl.reset()
        gains, _, n = self.run_loop(ctl, [start[0] * 1.01, start[1]], illum, 60, noise=0.01)
        self.assertEqual(n, 0)

    def test_isolated_outliers_do_not_trigger(self):
        illum = (0.45, 1.0, 0.7)
        ctl = aa.WhiteBalanceController(self.params(persist_frames=3))
        gains = ideal_for(illum)
        good = aa.patch_stats(render(gains, illum), ROI)
        bad = aa.patch_stats(render(gains, (0.6, 1.0, 0.7)), ROI)  # e.g. a hand/shadow over the card
        for seq in ([bad, bad, good] * 10, [bad, good] * 10):
            for st in seq:
                self.assertEqual(ctl.update(gains, st)["action"], "hold")

    def test_invalid_patch_holds_and_breaks_run(self):
        ctl = aa.WhiteBalanceController(self.params(persist_frames=2))
        illum = (0.45, 1.0, 0.7)
        off = aa.patch_stats(render([1.2, 1.0], illum), ROI)
        dark = aa.patch_stats(render([1.2, 1.0], illum, level=0.003), ROI)
        self.assertEqual(ctl.update([1.2, 1.0], off)["action"], "hold")
        d = ctl.update([1.2, 1.0], dark)
        self.assertEqual(d["action"], "hold")
        self.assertIn("dark", d["reason"])
        self.assertEqual(ctl.update([1.2, 1.0], off)["action"], "hold")  # run restarted
        self.assertEqual(ctl.update([1.2, 1.0], off)["action"], "adjust")
        self.assertEqual(ctl.update([1.2, 1.0], None)["action"], "hold")

    def test_clamps_hold(self):
        illum = (0.1, 1.0, 0.7)  # would need a red gain of 10
        ctl = aa.WhiteBalanceController(self.params(max_gain=4.0, min_gain=0.5, max_step_pct=50))
        gains, hist, _ = self.run_loop(ctl, [2.0, 1.6], illum, 30)
        self.assertTrue(all(0.5 <= g <= 4.0 for h in hist for g in h))
        self.assertEqual(gains[0], 4.0)
        self.assertEqual(hist[-10:], [gains] * 10)  # holds at the clamp, no re-issuing
        # lower clamp: a neutral light (ideal 1.0) with min_gain 1.2 stops at 1.2
        ctl = aa.WhiteBalanceController(self.params(min_gain=1.2, max_step_pct=50))
        gains, hist, _ = self.run_loop(ctl, [2.0, 1.6], (1.0, 1.0, 1.0), 30)
        self.assertEqual(gains, [1.2, 1.2])
        self.assertTrue(all(g >= 1.2 for h in hist for g in h))


class ExposureSim:
    """Scene with a fixed linear brightness field; luma responds to exposure x gain."""

    def __init__(self, light=1.0, hot=False):
        rng = np.random.default_rng(3)
        self.field = np.clip(rng.gamma(2.0, 0.08, size=(60, 80)), 0, 2)
        if hot:
            self.field[:6, :6] = 50.0  # lamp in the frame
        self.light = light

    def image(self, et, gain):
        lin = self.field * self.light * et * gain / 20000.0
        srgb = np.clip(np.rint(_ENC(np.clip(lin, 0, 1))), 0, 255).astype(np.uint8)
        return Image.fromarray(np.repeat(srgb[..., None], 3, axis=2))


class TestExposureController(unittest.TestCase):
    def params(self, **kw):
        p = dict(aa.DEFAULTS["bounded_exposure"])
        p.update(kw)
        return p

    def run_loop(self, ctl, sim, et, gain, frames):
        hist = [(et, gain)]
        for _ in range(frames):
            d = ctl.update(et, gain, aa.luma_stats(sim.image(et, gain)))
            if d["action"] == "adjust":
                et, gain = d["exposure_time_us"], d["analogue_gain"]
            hist.append((et, gain))
        return et, gain, hist

    def assert_monotonic(self, hist):
        totals = [e * g for e, g in hist]
        diffs = [b - a for a, b in zip(totals, totals[1:]) if abs(b - a) > 1e-6]
        self.assertTrue(all(d > 0 for d in diffs) or all(d < 0 for d in diffs), totals)

    def test_converges_up_without_oscillation(self):
        p = self.params()
        ctl = aa.ExposureController(p)
        sim = ExposureSim(light=0.3)
        et, gain, hist = self.run_loop(ctl, sim, 5000, 1.0, 60)
        self.assert_monotonic(hist)
        mean = aa.luma_stats(sim.image(et, gain))["mean"]
        self.assertLess(abs(math.log2(aa.srgb_to_linear(mean) / aa.srgb_to_linear(p["target"]))), p["deadband_ev"])
        for a, b in zip(hist, hist[1:]):  # per-step limit
            self.assertLessEqual(abs(math.log2((b[0] * b[1]) / (a[0] * a[1]))), p["max_step_ev"] + 0.01)

    def test_converges_down_lowers_gain_first(self):
        ctl = aa.ExposureController(self.params())
        sim = ExposureSim(light=1.0)
        et, gain, hist = self.run_loop(ctl, sim, 60000, 4.0, 60)
        self.assert_monotonic(hist)
        self.assertEqual(gain, 1.0)
        # gain reached 1.0 before the exposure time started to shrink
        first_et_drop = next(i for i, (e, _) in enumerate(hist) if e < 60000)
        self.assertEqual(hist[first_et_drop - 1][1], 1.0)

    def test_exposure_before_gain_and_bounds(self):
        p = self.params(max_exposure_us=30000, max_gain=4.0)
        ctl = aa.ExposureController(p)
        sim = ExposureSim(light=0.02)  # far too dark: will hit both bounds
        et, gain, hist = self.run_loop(ctl, sim, 1000, 1.0, 80)
        for e, g in hist:
            self.assertLessEqual(e, 30000)
            self.assertLessEqual(g, 4.0)
            if g > 1.0:
                self.assertEqual(e, 30000)  # gain only once exposure is maxed
        self.assertEqual((et, gain), (30000, 4.0))
        reasons = []
        for _ in range(p["persist_frames"]):  # the run restarts after hitting the bounds
            d = ctl.update(et, gain, aa.luma_stats(sim.image(et, gain)))
            self.assertEqual(d["action"], "hold")
            reasons.append(d["reason"])
        self.assertIn("bounds", reasons[-1])

    def test_min_exposure_bound(self):
        ctl = aa.ExposureController(self.params(min_exposure_us=2000))
        sim = ExposureSim(light=40.0)
        et, gain, hist = self.run_loop(ctl, sim, 20000, 1.0, 40)
        self.assertTrue(all(e >= 2000 for e, _ in hist))
        self.assertEqual(et, 2000)

    def test_clipping_limit(self):
        ctl = aa.ExposureController(self.params(max_clipped_high_pct=1.0, target=200))
        sim = ExposureSim(light=0.5, hot=True)  # lamp: ~0.75% of pixels always clip...
        stats = aa.luma_stats(sim.image(20000, 1.0))
        self.assertGreater(stats["clipped_high_pct"], 0.5)
        ev, reason = ctl.desired_ev(stats)
        self.assertEqual(ev, 0.0)  # ...so it refuses to brighten toward the target
        self.assertIn("clipping", reason)
        over = dict(stats, clipped_high_pct=5.0)
        ev, reason = ctl.desired_ev(over)
        self.assertLess(ev, 0)

    def test_noise_inside_deadband_is_ignored(self):
        p = self.params()
        ctl = aa.ExposureController(p)
        rng = random.Random(5)
        for _ in range(100):
            v = p["target"] * (1 + rng.uniform(-0.04, 0.04))
            stats = {"mean": v, "median": v, "p95": v, "p99": v, "clipped_high_pct": 0.0}
            self.assertEqual(ctl.update(20000, 1.0, stats)["action"], "hold")

    def test_flicker_quantisation(self):
        p = self.params(flicker_period_us=10000)
        et, gain = aa.allocate_exposure(25000.0, p)
        self.assertEqual(et, 20000)
        self.assertAlmostEqual(gain, 1.25, places=3)
        et, gain = aa.allocate_exposure(4000.0, p)  # shorter than one period: untouched
        self.assertEqual((et, gain), (4000, 1.0))


class TestDailyTrigger(unittest.TestCase):
    P = {"settle_minutes": 5.0, "min_gap_hours": 12.0, "min_dark_minutes": 60.0}

    def simulate(self, trig, days=3, on_h=6, off_h=22, step_min=10, blips=()):
        """Lights on on_h..off_h every day; returns the times the daily run fired."""
        fired = []
        t = 0.0
        while t < days * 86400:
            hour = (t % 86400) / 3600.0
            light = on_h <= hour < off_h and not any(a <= t < b for a, b in blips)
            if trig.due(t):  # checked before the capture, like the service does
                trig.mark_done(t)
                fired.append(t)
            trig.observe(t, light)
            t += step_min * 60
        return fired

    def test_once_per_day_after_settle(self):
        trig = aa.DailyTrigger(self.P)
        fired = self.simulate(trig, days=3)
        self.assertEqual(len(fired), 3)
        for i, t in enumerate(fired):
            self.assertAlmostEqual(t - i * 86400, 6 * 3600 + 600, delta=1)  # 2nd lit frame

    def test_blips_do_not_retrigger(self):
        for start_h in (8, 12, 20):  # a 20-min lamp-off at various times of day
            with self.subTest(blip_at=start_h):
                trig = aa.DailyTrigger(self.P)
                blip = (start_h * 3600, start_h * 3600 + 1200)
                fired = self.simulate(trig, days=3, blips=[blip])
                self.assertEqual(len(fired), 3, [f / 3600 for f in fired])
                self.assertAlmostEqual(fired[1] - 86400, 6 * 3600 + 600, delta=1)

    def test_not_due_while_dark(self):
        trig = aa.DailyTrigger(self.P)
        trig.observe(0.0, True)
        trig.observe(600.0, False)  # brief dark spell: light period kept, but not due right now
        self.assertFalse(trig.due(1200.0))
        trig.observe(1200.0, True)
        self.assertTrue(trig.due(1800.0))

    def test_continuous_light_every_24h(self):
        trig = aa.DailyTrigger(self.P)
        fired = self.simulate(trig, days=3, on_h=0, off_h=24)
        self.assertEqual(len(fired), 3)
        self.assertAlmostEqual(fired[1] - fired[0], 86400, delta=600)

    def test_dark_never_due_and_force(self):
        trig = aa.DailyTrigger(self.P, last_done=0.0)
        trig.observe(100.0, False)
        self.assertFalse(trig.due(1e6))
        trig.observe(100.0 + 3600, False)
        trig.observe(4000.0, True)
        self.assertFalse(trig.due(4000.0 + 299))  # settling
        self.assertFalse(trig.due(4000.0 + 301))  # last run < 12 h ago (gap rule)
        trig.force()
        self.assertTrue(trig.due(4000.0 + 301))
        trig.mark_done(4301.0)
        self.assertFalse(trig.due(4302.0))


class TestFocusDrift(unittest.TestCase):
    def test_warns_once_per_episode(self):
        m = aa.FocusDriftMonitor({"drop_pct": 30.0, "persist_frames": 3}, reference=1000.0)
        seq = [990, 650, 640, 630, 620, 600, 980, 990, 600, 600, 600]
        warns = [m.update(v)["warn"] for v in seq]
        self.assertEqual(warns, [False, False, False, True, False, False, False, False, False, False, True])
        self.assertAlmostEqual(m.update(700)["drop_pct"], 30.0)

    def test_no_reference(self):
        m = aa.FocusDriftMonitor({"drop_pct": 30.0, "persist_frames": 3})
        self.assertEqual(m.update(500), {"drop_pct": None, "warn": False})


class TestAutoAdjuster(unittest.TestCase):
    ILLUM = (0.45, 1.0, 0.7)

    def cam_cfg(self, gains=(2.0, 1.6)):
        return {"white_balance": {"mode": "manual", "colour_gains": list(gains)},
                "exposure": {"mode": "manual", "exposure_time_us": 20000, "analogue_gain": 1.0},
                "focus": {"mode": "manual", "lens_position": 2.0}}

    def test_reference_loop_with_changes_events_and_sidecar(self):
        adj = aa.AutoAdjuster({"white_balance": "reference", "reference_roi": ROI})
        cam = self.cam_cfg()
        events, changes = [], []
        for i in range(30):
            g = cam["white_balance"]["colour_gains"]
            md = {"ColourGains": list(g), "ExposureTime": 20000, "AnalogueGain": 1.0, "FocusFoM": 1500}
            res = adj.process_frame(1000.0 + i * 600, render(g, self.ILLUM), md, cam)
            sc = res["sidecar"]
            self.assertEqual(sc["modes"]["white_balance"], "reference")
            self.assertEqual(sc["applied"]["colour_gains"], [round(x, 4) for x in g])
            self.assertIn("as_shot_neutral", sc["reference_patch"])
            self.assertIn("error_pct", sc["reference_patch"])
            if res["camera_patch"]:
                cam["white_balance"].update(res["camera_patch"]["white_balance"])
            events += res["events"]
            changes += res["changes"]
        self.assertTrue(changes)
        for ev in events:
            self.assertEqual(ev["event"], "auto_adjust")
            d = ev["details"]
            self.assertEqual(d["part"], "white_balance")
            self.assertEqual(d["mode"], "reference")
            self.assertIn("old", d)
            self.assertIn("new", d)
            self.assertIn("reason", d)
        self.assertEqual(changes[0]["old"], [2.0, 1.6])
        final = cam["white_balance"]["colour_gains"]
        for g, w in zip(final, ideal_for(self.ILLUM)):
            self.assertAlmostEqual(g, w, delta=w * 0.02)
        # the as-shot neutral in the last sidecar matches the light's camera-native colour
        asn = sc["reference_patch"]["as_shot_neutral"]
        self.assertAlmostEqual(asn[0], self.ILLUM[0], delta=0.01)
        self.assertAlmostEqual(asn[2], self.ILLUM[2], delta=0.01)
        row = aa.csv_row(sc)
        self.assertEqual(list(row), aa.CSV_FIELDS)
        self.assertEqual(row["wb_mode"], "reference")
        self.assertNotEqual(row["patch_error_pct"], "")

    def test_locked_mode_measures_but_never_changes(self):
        adj = aa.AutoAdjuster({"reference_roi": ROI})
        res = adj.process_frame(0.0, render([1.0, 1.0], self.ILLUM), {"ColourGains": [1.0, 1.0]},
                                self.cam_cfg((1.0, 1.0)))
        self.assertEqual(res["camera_patch"], {})
        self.assertEqual(res["changes"], [])
        self.assertGreater(res["sidecar"]["reference_patch"]["error_pct"], 10)

    def test_reference_without_roi_is_noop(self):
        adj = aa.AutoAdjuster({"white_balance": "reference"})
        res = adj.process_frame(0.0, render([1.0, 1.0], self.ILLUM), {}, self.cam_cfg())
        self.assertEqual(res["camera_patch"], {})
        self.assertNotIn("reference_patch", res["sidecar"])
        self.assertTrue(adj.status()["warnings"])

    def test_bounded_exposure_patch(self):
        adj = aa.AutoAdjuster({"exposure": "bounded"})
        sim = ExposureSim(light=0.2)
        cam = self.cam_cfg()
        changed = 0
        for i in range(40):
            e = cam["exposure"]
            res = adj.process_frame(float(i), sim.image(e["exposure_time_us"], e["analogue_gain"]),
                                    {"ExposureTime": e["exposure_time_us"], "AnalogueGain": e["analogue_gain"]}, cam)
            if res["camera_patch"]:
                self.assertEqual(res["camera_patch"]["exposure"]["mode"], "manual")
                cam["exposure"].update(res["camera_patch"]["exposure"])
                changed += 1
                self.assertEqual(res["events"][0]["details"]["part"], "exposure")
        self.assertGreater(changed, 0)
        self.assertIn("exposure_decision", res["sidecar"])
        self.assertEqual(res["sidecar"]["exposure_decision"]["action"], "hold")

    def test_daily_parts_and_af_capability(self):
        adj = aa.AutoAdjuster({"white_balance": "daily", "exposure": "daily", "focus": "daily"})
        self.assertEqual(adj.daily_parts(), ("exposure", "white_balance", "focus"))
        hq = aa.AutoAdjuster({"white_balance": "reference", "exposure": "daily", "focus": "daily"}, af_capable=False)
        self.assertEqual(hq.daily_parts(), ("exposure",))
        self.assertEqual(aa.AutoAdjuster({}).daily_parts(), ("focus",))  # default: daily AF only
        self.assertEqual(aa.AutoAdjuster({}, af_capable=False).daily_parts(), ())

    def test_daily_once_per_day_and_state(self):
        adj = aa.AutoAdjuster({"white_balance": "daily", "focus": "daily"})
        runs = []
        for day in range(3):
            for k in range(0, 24 * 6):
                t = day * 86400.0 + k * 600
                light = 6 <= (k / 6) < 22
                parts = adj.due_daily(t)
                if parts:
                    runs.append((t, parts))
                    adj.daily_done(t, {"calibration": {"focus_fom": 1700}})
                adj.observe_light(t, light)
        self.assertEqual(len(runs), 3)
        self.assertEqual(runs[0][1], ("white_balance", "focus"))
        self.assertEqual(adj.focus.reference, 1700)
        adj.set_wb_lock(5.0, "card", {"colour_gains": [2.2, 1.4], "ignored": 1})
        st = adj.state()
        again = aa.AutoAdjuster({"white_balance": "daily"}, state=st)
        self.assertEqual(again.wb_lock, {"timestamp": 5.0, "referenced": "card", "colour_gains": [2.2, 1.4]})
        sc = again.process_frame(0.0, None, {}, self.cam_cfg())["sidecar"]
        self.assertEqual(sc["wb_lock"]["referenced"], "card")
        self.assertEqual(aa.csv_row(sc)["wb_referenced"], "card")
        self.assertEqual(again.daily.last_done, runs[-1][0])
        self.assertEqual(again.focus.reference, 1700)

    def test_switching_to_daily_forces_a_run(self):
        adj = aa.AutoAdjuster({}, state={"daily_last_done": 0.0})
        adj.observe_light(0.0, True)
        adj.update_config({"exposure": "daily"})
        self.assertEqual(adj.due_daily(400.0), ("exposure", "focus"))

    def test_camera_overrides(self):
        cam = self.cam_cfg()
        self.assertEqual(aa.AutoAdjuster({"white_balance": "auto"}).camera_overrides(cam),
                         {"white_balance": {"mode": "auto"}})
        cam_auto = dict(cam, white_balance={"mode": "auto", "colour_gains": [2, 1.6]},
                        exposure={"mode": "auto"})
        self.assertEqual(aa.AutoAdjuster({"white_balance": "reference", "exposure": "bounded"}).camera_overrides(cam_auto),
                         {"white_balance": {"mode": "manual"}, "exposure": {"mode": "manual"}})
        self.assertEqual(aa.AutoAdjuster({}).camera_overrides(cam_auto), {})

    def test_focus_drift_event_and_image_fallback(self):
        adj = aa.AutoAdjuster({})
        cam = self.cam_cfg()
        img = render([2.0, 1.6], self.ILLUM)
        got = []
        for fom in [1500, 1480, 900, 900, 900, 900]:
            got += adj.process_frame(0.0, img, {"FocusFoM": fom}, cam)["events"]
        self.assertEqual([e["event"] for e in got], ["focus_drift"])
        self.assertAlmostEqual(got[0]["details"]["drop_pct"], 40.0)
        other = aa.AutoAdjuster({})
        sc = other.process_frame(0.0, img, {}, cam)["sidecar"]
        self.assertEqual(sc["focus"]["source"], "image_gradient")

    def test_with_mock_camera_frames(self):
        """Smoke test on real MockCamera output: a patch drawn on the mock frame is measured."""
        cam = MockCamera()
        try:
            cam.configure({"resolution": [320, 180], "white_balance": {"mode": "manual", "colour_gains": [2.05, 1.58]},
                           "exposure": {"mode": "manual", "exposure_time_us": 15000, "analogue_gain": 1.0},
                           "focus": {"mode": "manual", "lens_position": 2.1}}, {"width": 320, "height": 180})
            img, md = cam.preview_image(320)
            img = img.copy()
            img.paste((128, 128, 128), (20, 20, 60, 60))
            adj = aa.AutoAdjuster({"white_balance": "reference", "reference_roi": [20 / 320, 20 / 180, 60 / 320, 60 / 180]})
            res = adj.process_frame(md.get("FrameWallTime") or 0.0, img, md, cam._cam_cfg)
            p = res["sidecar"]["reference_patch"]
            self.assertTrue(p["valid"])
            self.assertLess(p["error_pct"], 1.0)
            self.assertEqual(res["changes"], [])
        finally:
            cam.close()


class FakeRefpatch:
    """Stand-in for refpatch.py (built by another agent): pixel ROI + quality flag."""

    def __init__(self, roi_px=None, quality="ok", fail=False):
        self.roi_px, self.quality, self.fail = roi_px, quality, fail
        self.calls = []

    def find_reference(self, img_rgb, hint_roi=None, **kw):
        self.calls.append(("find", hint_roi))
        if self.fail:
            raise RuntimeError("detector crashed")
        return {"roi": self.roi_px, "method": "aruco"} if self.roi_px else None

    def measure_patch(self, img_rgb, roi):
        self.calls.append(("measure", roi))
        h, w = img_rgb.shape[:2]
        x0, y0, x1, y1 = int(roi[0] * w) + 2, int(roi[1] * h) + 2, int(roi[2] * w) - 2, int(roi[3] * h) - 2
        m = img_rgb[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)
        return type("PatchStats", (), {"mean_rgb": list(m), "quality": self.quality, "pixels": (x1 - x0) * (y1 - y0)})()


class TestRefpatchAdapter(unittest.TestCase):
    ILLUM = (0.45, 1.0, 0.7)

    def test_builtin_fallback_without_module(self):
        st = aa.measure_reference(render([1.0, 1.0], self.ILLUM), ROI, refpatch=False)
        self.assertEqual(st["source"], "builtin_roi")
        self.assertIsNone(aa.measure_reference(render([1.0, 1.0], self.ILLUM), None, refpatch=False))

    def test_uses_refpatch_detection_in_pixels(self):
        img = render([1.0, 1.0], self.ILLUM, size=(160, 90))
        rp = FakeRefpatch(roi_px=[16, 9, 48, 27])  # = ROI in pixels
        st = aa.measure_reference(img, None, refpatch=rp)  # no drawn ROI: auto-detected card
        self.assertEqual(st["source"], "refpatch_aruco")
        self.assertEqual(st["roi"], [0.1, 0.1, 0.3, 0.3])
        self.assertTrue(st["valid"])
        self.assertGreater(st["error_pct"], 10)
        # drawn ROI used when nothing is detected
        rp2 = FakeRefpatch()
        st2 = aa.measure_reference(img, ROI, refpatch=rp2)
        self.assertEqual(st2["source"], "refpatch_roi")
        self.assertEqual(rp2.calls[0], ("find", ROI))
        self.assertIsNone(aa.measure_reference(img, None, refpatch=FakeRefpatch()))

    def test_bad_quality_reading_is_skipped(self):
        gains = [1.0, 1.0]
        img = render(gains, self.ILLUM)
        adj = aa.AutoAdjuster({"white_balance": "reference", "reference_roi": ROI,
                               "wb_reference": {"persist_frames": 1}},
                              refpatch=FakeRefpatch(quality="glare"))
        cam = {"white_balance": {"mode": "manual", "colour_gains": gains}}
        for _ in range(5):
            res = adj.process_frame(0.0, img, {"ColourGains": gains}, cam)
            self.assertEqual(res["changes"], [])
        p = res["sidecar"]["reference_patch"]
        self.assertFalse(p["valid"])
        self.assertIn("glare", p["reason"])
        # same frames with a good flag do get corrected
        adj.refpatch = FakeRefpatch(quality="ok")
        res = adj.process_frame(0.0, img, {"ColourGains": gains}, cam)
        self.assertEqual(len(res["changes"]), 1)

    def test_refpatch_failure_falls_back(self):
        st = aa.measure_reference(render([1.0, 1.0], self.ILLUM), ROI, refpatch=FakeRefpatch(fail=True))
        self.assertEqual(st["source"], "builtin_roi")
        self.assertIn("crashed", st["refpatch_error"])


try:
    from trellis_cam import refpatch as real_refpatch  # built by another agent; optional
except Exception:  # pragma: no cover
    real_refpatch = None


@unittest.skipIf(real_refpatch is None, "refpatch.py not present")
class TestWithRealRefpatch(unittest.TestCase):
    ILLUM = (0.45, 1.0, 0.7)

    def test_drawn_roi_measured_and_loop_converges(self):
        adj = aa.AutoAdjuster({"white_balance": "reference", "reference_roi": ROI}, refpatch=real_refpatch)
        cam = {"white_balance": {"mode": "manual", "colour_gains": [1.6, 1.1]}}
        for i in range(30):
            g = cam["white_balance"]["colour_gains"]
            res = adj.process_frame(float(i), render(g, self.ILLUM, size=(320, 180), noise=0.01, seed=i),
                                    {"ColourGains": g}, cam)
            if res["camera_patch"]:
                cam["white_balance"].update(res["camera_patch"]["white_balance"])
        p = res["sidecar"]["reference_patch"]
        self.assertTrue(p["source"].startswith("refpatch"), p)
        self.assertTrue(p["valid"], p)
        for g, w in zip(cam["white_balance"]["colour_gains"], ideal_for(self.ILLUM)):
            self.assertAlmostEqual(g, w, delta=w * 0.03)

    def test_no_roi_never_measures_the_plants(self):
        img = render([1.0, 1.0], self.ILLUM, roi=[0.0, 0.0, 0.02, 0.02], size=(320, 180))
        self.assertIsNone(aa.measure_reference(img, None, refpatch=real_refpatch))

    def test_one_tap_card_in_centre(self):
        awb = [1.9, 1.3]
        img = render(awb, self.ILLUM, roi=[0.3, 0.3, 0.7, 0.7], level=0.5, size=(320, 180))
        res = aa.one_tap_white_balance(awb, img, refpatch=real_refpatch)
        self.assertEqual(res["referenced"], "card", res)
        for g, w in zip(res["colour_gains"], ideal_for(self.ILLUM)):
            self.assertAlmostEqual(g, w, delta=w * 0.03)


class TestOneTapLock(unittest.TestCase):
    ILLUM = (0.45, 1.0, 0.7)
    CENTRE = [0.25, 0.25, 0.75, 0.75]

    def test_card_referenced(self):
        awb = [1.9, 1.3]  # AWB is a bit off on this light (ideal 2.222, 1.429)
        img = render(awb, self.ILLUM, roi=self.CENTRE, level=0.5)
        res = aa.one_tap_white_balance(awb, img, refpatch=False)
        self.assertEqual(res["referenced"], "card")
        self.assertEqual(res["awb_gains"], awb)
        for g, w in zip(res["colour_gains"], ideal_for(self.ILLUM)):
            self.assertAlmostEqual(g, w, delta=w * 0.02)
        self.assertEqual(res["card"]["source"], "builtin_centre")
        self.assertIn("card-referenced", res["note"])
        self.assertEqual(res["as_shot_neutral"], aa.as_shot_neutral(res["colour_gains"]))

    def test_awb_referenced_without_card(self):
        awb = [2.0, 1.5]
        for img in (render(awb, self.ILLUM, roi=[0.0, 0.0, 0.05, 0.05]),  # plants only
                    render(awb, self.ILLUM, roi=self.CENTRE, level=0.03),  # card too dark
                    render(awb, self.ILLUM, roi=self.CENTRE, level=0.5, noise=0.4, seed=2)):  # not uniform
            with self.subTest():
                res = aa.one_tap_white_balance(awb, img, refpatch=False)
                self.assertEqual(res["referenced"], "awb")
                self.assertEqual(res["colour_gains"], awb)
                self.assertIsNone(res["card"])
        self.assertEqual(aa.one_tap_white_balance(awb, None, refpatch=False)["referenced"], "awb")

    def test_strong_colour_is_not_a_card(self):
        img = Image.new("RGB", (160, 90), (200, 120, 60))  # orange pot filling the centre
        self.assertIsNone(aa.detect_card(img, refpatch=False))

    def test_refpatch_detection_and_clamp(self):
        awb = [1.0, 1.0]
        img = render(awb, (0.1, 1.0, 0.7), size=(160, 90), level=0.6)
        res = aa.one_tap_white_balance(awb, img, refpatch=FakeRefpatch(roi_px=[16, 9, 48, 27]), max_gain=4.0)
        self.assertEqual(res["referenced"], "card")
        self.assertEqual(res["card"]["source"], "refpatch_aruco")
        self.assertEqual(res["colour_gains"][0], 4.0)  # clamped (ideal would be 10)


class TestCsvRow(unittest.TestCase):
    def test_empty_and_header_append(self):
        self.assertEqual(aa.csv_row(None), {k: "" for k in aa.CSV_FIELDS})
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["a"] + aa.CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerow(dict(aa.csv_row({"modes": {"white_balance": "daily"}}), a=1))
        rows = list(csv.reader(io.StringIO(buf.getvalue())))
        self.assertEqual(rows[0][-len(aa.CSV_FIELDS):], aa.CSV_FIELDS)
        self.assertEqual(rows[1][1], "daily")


if __name__ == "__main__":
    unittest.main()
