"""trellis_segment at camera distances of 0.35-2 m (CM3 Wide 4608 x 2592, HQ 4056 x 3040 + 8/12/16 mm):
synthetic trays rendered at the pixel sizes of those set-ups (docs/research/MOUNTING_DISTANCE.md).

    .venv/Scripts/python -m unittest tests.test_segment_distance

No torch: the SAM backend is exercised with a stand-in torch and a mocked model call.
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import math
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_calib.profile import FORMAT, Profile  # noqa: E402
from trellis_segment import cli as seg_cli  # noqa: E402
from trellis_segment import resolution as R  # noqa: E402
from trellis_segment.backends.color import ColorBackend  # noqa: E402
from trellis_segment.core import Detection  # noqa: E402
from trellis_segment.layout import LayoutError, TrayLayout, detect_tray, detect_tray_fallback  # noqa: E402
from trellis_segment.measure import PLANT_COLUMNS  # noqa: E402
from trellis_segment.pipeline import read_image, run, segment_dir  # noqa: E402
from trellis_segment.tracking import Tracker  # noqa: E402

# mm/px of the full-resolution photo (geometric; the synthetic frames have no lens blur)
WIDE_1M = 2 * 1000 * math.tan(math.radians(51)) / 4608      # 0.536
WIDE_2M = 2 * 2000 * math.tan(math.radians(51)) / 4608      # 1.072
WIDE_35 = 2 * 350 * math.tan(math.radians(51)) / 4608       # 0.188
HQ12_15 = 1500 * 6.287 / (12 * 4056)                        # 0.194
CELL_MM = 40.0  # 4 x 3 cells of 40 mm (small tray: only the pixel sizes matter)
NAMES = [f"{chr(65 + r)}{c + 1}" for r in range(3) for c in range(4)]


def quiet(_m):
    pass


def read_csv(p: Path):
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def seedling_r(size_mm: float, mm_per_px: float) -> float:
    """generate_tray seedling radius (px) for a seedling ``size_mm`` across (span ~ 2.1 r)."""
    return size_mm / (2.1 * mm_per_px)


def far_tray(root: Path, mm_per_px: float, aspect: float, radii_mm, count=1, specks_mm2=(), **kw):
    """A 4 x 3 tray of 40 mm cells rendered at ``mm_per_px``; ``radii_mm`` {cell: seedling size mm}.
    -> (truth, size, tray_frac). The tray fills ~55 % of the frame width."""
    c = CELL_MM / mm_per_px
    tw, th = 4 * c, 3 * c
    W = int(max(320, tw / 0.55))
    H = int(W / aspect)
    frac = ((W - tw) / 2 / W, (H - th) / 2 / H, (W + tw) / 2 / W, (H + th) / 2 / H)
    radii = {n: seedling_r(v, mm_per_px) for n, v in radii_mm.items()}
    x0, y0 = frac[0] * W, frac[1] * H
    specks = [(x0 + (k + 0.2) * c, y0 + 2.2 * c, math.sqrt(a / math.pi) / mm_per_px)
              for k, a in enumerate(specks_mm2)]
    truth = make_synthetic.generate_tray(root, count, (W, H), tray_frac=frac, radii=radii, never=set(),
                                         late={}, touch_pair=(), specks=specks, **kw)
    return truth, (W, H), frac


def write_scale(ds: Path, mm_per_px: float, size):
    (ds / "scale.json").write_text(json.dumps({"version": 1, "mm_per_px": mm_per_px, "image_size": list(size)}),
                                   encoding="utf-8")


def write_config(ds: Path, text: str):
    (ds / "_meta").mkdir(parents=True, exist_ok=True)
    (ds / "_meta" / "config.yaml").write_text(text, encoding="utf-8")


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis_dist_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------------------------------------
# 3. mm-based minimum areas (colour backend)


class ColourFarTests(TmpCase):
    def check_scale(self, name, mm, aspect):
        ds = self.tmp / name
        sizes = {n: (10.0 if i % 2 == 0 else 20.0) for i, n in enumerate(NAMES)}
        truth, size, _f = far_tray(ds, mm, aspect, sizes)
        make_synthetic.write_tray_layout(ds, truth)
        write_scale(ds, mm, size)
        info = run(ds, log=quiet)
        rows = read_csv(segment_dir(ds) / "plants.csv")
        self.assertEqual(sorted(r["cell"] for r in rows), sorted(NAMES), name)  # every 1 cm and 2 cm seedling
        tr = truth["frames"][0]["plants"]
        for r in rows:
            ratio = float(r["area_px"]) / tr[r["cell"]]["area"]
            self.assertTrue(0.7 < ratio < 3.0, (name, r["cell"], r["area_px"], tr[r["cell"]]["area"]))
            self.assertIn(r["resolution_flag"], ("ok", "blocky", "count_only", "too_small"))
        res = info["resolution"]
        self.assertAlmostEqual(res["px_per_cm_full"], 10 / mm, delta=0.2)
        self.assertEqual(res["thresholds"]["min_area_px"], R.mm2_to_px(R.MIN_AREA_MM2_COLOR, mm))
        return info, rows

    def test_wide_1m(self):
        info, rows = self.check_scale("wide1m", WIDE_1M, 16 / 9)
        self.assertIn("can't be measured reliably", info["resolution"]["warning"])  # 19 px per 1 cm

    def test_wide_2m(self):
        info, rows = self.check_scale("wide2m", WIDE_2M, 16 / 9)
        self.assertIn("seedlings below 4.3 cm", info["resolution"]["warning"])
        # the old pixel default (2e-5 x a 12 MP frame = 238 px) would have dropped every 1 cm seedling
        legacy = ColorBackend()
        legacy.set_scale(None, (4608, 2592))
        one_cm = [int(r["area_px"]) for r in rows if NAMES.index(r["cell"]) % 2 == 0]
        self.assertTrue(all(a < legacy.min_area(2592, 4608) for a in one_cm), one_cm)
        self.assertTrue({r["resolution_flag"] for r in rows} <= {"too_small", "count_only", "blocky"})

    def test_hq12_at_1_5m(self):
        info, rows = self.check_scale("hq12", HQ12_15, 4 / 3)
        self.assertIsNone(info["resolution"]["warning"])  # 52 px per 1 cm seedling
        self.assertEqual({r["resolution_flag"] for r in rows}, {"ok"})

    def test_specks_below_the_floor_are_dropped(self):
        """HQ + 12 mm at 1.5 m (0.19 mm/px, like the Wide at 35 cm): 3 mm seedlings stay, 0.5 and 1 mm2
        specks go, a 4 mm2 speck (above the floor) stays."""
        for name, mm, aspect in (("hq", HQ12_15, 4 / 3), ("wide35", WIDE_35, 16 / 9)):
            ds = self.tmp / name
            truth, size, _f = far_tray(ds, mm, aspect, {n: 3.0 for n in NAMES}, specks_mm2=(0.5, 1.0, 1.0, 4.0))
            write_scale(ds, mm, size)
            run(ds, log=quiet)  # free tracking: every kept blob is a plant row
            rows = read_csv(segment_dir(ds) / "plants.csv")
            fr = truth["frames"][0]
            pts = [(p["cx"], p["cy"], "seedling") for p in fr["plants"].values()] + \
                  [(s["cx"], s["cy"], f"speck{k}") for k, s in enumerate(fr["specks"])]
            found = []
            for r in rows:
                x, y = float(r["centroid_x"]), float(r["centroid_y"])
                found.append(min(pts, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)[2])
            self.assertEqual(found.count("seedling"), 12, (name, found))
            self.assertEqual(sorted(f for f in found if f != "seedling"), ["speck3"], (name, found))

    def test_no_scale_keeps_the_old_pixel_defaults(self):
        b = ColorBackend()
        b.set_scale(None, (4608, 2592))
        self.assertEqual(b.min_area(1000, 1000), 238)  # from the full frame, not the crop it is given
        self.assertEqual(b.morph_px(1.0), (2, 3))
        b.set_scale(WIDE_35, (4608, 2592))
        self.assertEqual(b.morph_px(1.0), (2, 3))  # same as before at 35 cm
        # physical: on a 12 MP frame shrunk to 2048 px (0.42 mm per working px) 0.4 / 0.6 mm -> 1 / 1 px
        # (the old code used 2 / 3 working px there, i.e. 0.85 / 1.3 mm)
        self.assertEqual(b.morph_px(2048 / 4608), (1, 1))
        b.set_scale(WIDE_2M, (4608, 2592))
        self.assertEqual(b.morph_px(1.0), (0, 1))
        self.assertEqual(b.min_area(10, 10), R.MIN_AREA_PX_FLOOR)


# ---------------------------------------------------------------------------------------------
# 2. tray detection and the tray_roi quad


def small_tray_frame(path: Path, area_frac: float, size=(1600, 900)):
    W, H = size
    tw = math.sqrt(area_frac * W * H * 2.0)  # 2:1 tray
    th = tw / 2
    frac = ((W - tw) / 2 / W, (H - th) / 2 / H, (W + tw) / 2 / W, (H + th) / 2 / H)
    truth = make_synthetic.generate_tray(path, 1, size, tray_frac=frac, radii={n: 3 for n in NAMES},
                                         never=set(), late={}, touch_pair=())
    return truth, read_image(next(path.rglob("*.jpg")))


class TrayOutlineTests(TmpCase):
    def test_small_trays_are_detected(self):
        for frac in (0.005, 0.01, 0.05):
            truth, img = small_tray_frame(self.tmp / f"t{frac}", frac)
            want = np.array(truth["corners"])
            if frac < 0.15:
                with self.assertRaises(LayoutError):
                    detect_tray(img)  # the old 15 % minimum
            msgs = []
            got, how = detect_tray_fallback(img, None, msgs.append)  # no scale: floor + warning
            self.assertEqual(how, "detected_floor")
            self.assertTrue(any("0.5 % floor" in m for m in msgs), msgs)
            self.assertLess(np.abs(got - want).max(), 6, (frac, got, want))
            # with a scale the minimum follows the expected tray size: found directly
            tw_px = want[1][0] - want[0][0]
            mm = R.TRAY_MM[0] / tw_px
            mf = R.tray_min_frac((1600, 900), mm)
            self.assertLessEqual(mf, frac)
            got2, how2 = detect_tray_fallback(img, mf, msgs.append)
            self.assertEqual(how2, "detected")
            self.assertLess(np.abs(got2 - want).max(), 6)

    def test_min_frac_scales_with_distance(self):
        f35 = R.tray_min_frac((4608, 2592), WIDE_35)  # tray ~34 % of the frame
        self.assertTrue(0.05 < f35 <= R.TRAY_MIN_FRAC, f35)
        self.assertAlmostEqual(R.tray_min_frac((4608, 2592), WIDE_2M), 0.005, places=4)  # 1.1 % tray
        hq8_2m = 2000 * 6.287 / (8 * 4056)
        f = R.tray_min_frac((4056, 3040), hq8_2m)  # 7.7 % tray
        self.assertTrue(0.015 < f < 0.025, f)
        self.assertIsNone(R.tray_min_frac((4608, 2592), None))

    def test_quad_cell_mapping_rotated_perspective(self):
        rows, cols = 3, 4
        Hm = np.array([[0.93, -0.30, 260.0], [0.27, 0.88, 120.0], [2.2e-4, -1.6e-4, 1.0]])

        def P(u, v):  # grid (u, v) -> image via a rotated + perspective homography
            p = Hm @ np.array([u * 100.0, v * 100.0, 1.0])
            return p[0] / p[2], p[1] / p[2]
        quad = [P(0, 0), P(cols, 0), P(cols, rows), P(0, rows)]
        lay = TrayLayout(rows, cols, quad)
        for r in range(rows):
            for c in range(cols):
                x, y = P(c + 0.5, r + 0.5)
                self.assertEqual(lay.flat_name(int(lay.cell_index(np.array([x]), np.array([y]))[0])),
                                 f"{chr(65 + r)}{c + 1}")
                # near a cell's corner (inside) still maps to that cell
                x, y = P(c + 0.08, r + 0.92)
                self.assertEqual(lay.flat_name(int(lay.cell_index(np.array([x]), np.array([y]))[0])),
                                 f"{chr(65 + r)}{c + 1}")
        x, y = P(-0.2, 1.5)
        self.assertEqual(int(lay.cell_index(np.array([x]), np.array([y]))[0]), -1)
        self.assertGreater(lay.pitch_px(), 70)

    def warped_dataset(self, ds: Path, roi_where: str):
        """A tray dataset whose frames are rotated/perspective-warped; tray.yaml has corners: auto and
        the outline is in the setup wizard's tray_roi (events.csv or config.yaml)."""
        size = (800, 600)
        truth = make_synthetic.generate_tray(ds, 3, size)
        M = np.array([[0.92, -0.17, 70.0], [0.15, 0.86, 40.0], [1.5e-4, -1.0e-4, 1.0]])
        for f in ds.rglob("*.jpg"):
            img = read_image(f)
            out = cv2.warpPerspective(img, M, size, borderValue=(205, 205, 205))
            cv2.imwrite(str(f), out, [cv2.IMWRITE_JPEG_QUALITY, 95])

        def tf(x, y):
            p = M @ np.array([x, y, 1.0])
            return p[0] / p[2], p[1] / p[2]
        corners = [tf(*c) for c in truth["corners"]]
        roi = [[round(x / size[0], 4), round(y / size[1], 4)] for x, y in corners]
        (ds / "tray.yaml").write_text(json.dumps({"corners": "auto", "rows": 3, "cols": 4}), encoding="utf-8")
        if roi_where == "events":
            det = json.dumps({"step": "framing", "action": "tray_roi", "values": {"tray_roi": roi}})
            with open(ds / "events.csv", "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["timestamp_utc", "event", "details"])
                w.writerow(["2026-11-30T10:00:00Z", "setup", json.dumps({"values": {"tray_roi": [[0, 0], [0.5, 0], [0.5, 0.5], [0, 0.5]]}})])
                w.writerow(["2026-11-30T11:00:00Z", "setup", det])  # the latest one wins
        else:
            write_config(ds, "experiment:\n  camera_height_mm: 350\ntray_roi:\n" +
                         "".join(f"  - [{x}, {y}]\n" for x, y in roi))
        cent = {}
        for fr in truth["frames"]:
            for cell, p in fr["plants"].items():
                cent[(fr["t"], cell)] = tf(p["cx"], p["cy"])
        return truth, corners, cent

    def test_tray_roi_quad_drives_the_cells(self):
        for where in ("events", "config"):
            ds = self.tmp / where
            truth, corners, cent = self.warped_dataset(ds, where)
            info = run(ds, log=quiet)
            lr = json.loads((segment_dir(ds) / "layout_resolved.json").read_text(encoding="utf-8"))
            self.assertEqual(lr["corners_source"], "tray_roi")
            self.assertLess(np.abs(np.array(lr["corners"]) - np.array(corners)).max(), 1.0)
            self.assertEqual(info["resolution"]["crop"]["source"], "layout: tray_roi")
            rows = read_csv(segment_dir(ds) / "plants.csv")
            self.assertTrue(rows)
            for r in rows:
                x, y = float(r["centroid_x"]), float(r["centroid_y"])
                t = float(r["t"])
                best = min((c for (tt, c) in cent if tt == t),
                           key=lambda c: (cent[(t, c)][0] - x) ** 2 + (cent[(t, c)][1] - y) ** 2)
                if best in ("A1", "A2"):
                    self.assertIn(r["cell"], ("A1", "A2"))
                else:
                    self.assertEqual(r["cell"], best, (where, r["frame"], x, y))

    def test_no_tray_roi_detects_with_scale(self):
        ds = self.tmp / "det"
        truth, img = small_tray_frame(ds, 0.02)
        (ds / "tray.yaml").write_text(json.dumps({"corners": "auto", "rows": 3, "cols": 4}), encoding="utf-8")
        tw_px = truth["corners"][1][0] - truth["corners"][0][0]
        write_scale(ds, R.TRAY_MM[0] / tw_px, (1600, 900))
        msgs = []
        run(ds, log=msgs.append)
        lr = json.loads((segment_dir(ds) / "layout_resolved.json").read_text(encoding="utf-8"))
        self.assertEqual(lr["corners_source"], "detected")
        self.assertLess(np.abs(np.array(lr["corners"]) - np.array(truth["corners"])).max(), 6)
        self.assertFalse(any("floor" in m for m in msgs))


# ---------------------------------------------------------------------------------------------
# 4. tracking gate


def blob(x, y, r=4):
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    return Detection(x - r, y - r, xx ** 2 + yy ** 2 <= r * r)


class GateTests(unittest.TestCase):
    def scenario(self, tr: Tracker):
        """A seedling is missed for a frame while its neighbour one cell pitch away (27 mm = 25 px at
        2 m with the Wide) emerges: does the neighbour inherit the first plant's ID?"""
        o = tr.update([blob(100, 100)], 0)
        first = o[0].track.plant_id
        tr.update([], 1)
        o = tr.update([blob(125, 100)], 2)
        return first, o[0].track.plant_id

    def test_legacy_px_gate_jumps_mm_gate_does_not(self):
        a, b = self.scenario(Tracker(gate_px=60))  # old behaviour: 60 px = 64 mm at 2 m
        self.assertEqual(a, b)
        tr = Tracker(gate_px=60)
        eff = tr.set_scale(WIDE_2M)
        self.assertAlmostEqual(eff["gate_px"], R.GATE_MM / WIDE_2M, places=1)  # 10.3 px
        a, b = self.scenario(tr)
        self.assertNotEqual(a, b)

    def test_gate_conversion_and_priorities(self):
        tr = Tracker(gate_mm=20.0)
        self.assertEqual(tr.set_scale(0.5)["gate_px"], 40.0)
        self.assertEqual(Tracker().set_scale(WIDE_35)["gate_px"], round(R.GATE_MM / WIDE_35, 2))  # ~58.5 px
        self.assertEqual(Tracker().set_scale(1.0, pitch_px=100.0)["gate_px"], 40.0)  # 40 % of the cell pitch
        self.assertEqual(Tracker(gate_mm=20.0).set_scale(1.0, pitch_px=100.0)["gate_px"], 20.0)  # --gate-mm wins
        self.assertEqual(Tracker(gate_px=33, fixed_gate=True).set_scale(1.0, 100.0)["gate_px"], 33)  # --gate wins
        self.assertEqual(Tracker().set_scale(None)["gate_px"], 60.0)  # no scale: the old pixels
        tr = Tracker(min_new_area_mm2=2.0)
        self.assertEqual(tr.set_scale(0.2)["min_new_area_px"], 50)
        self.assertEqual(Tracker(min_new_area=7, min_new_area_mm2=2.0).set_scale(0.2)["min_new_area_px"], 7)

    def test_layout_pitch(self):
        lay = TrayLayout(3, 4, [[0, 0], [400, 0], [400, 300], [0, 300]])
        self.assertAlmostEqual(lay.pitch_px(), 100.0)


# ---------------------------------------------------------------------------------------------
# 1. SAM: tray crop + --tile auto from mm/px (mocked model, no torch)


class FakeOOM(RuntimeError):
    pass


def fake_torch(device_cuda=False):
    cuda = types.SimpleNamespace(OutOfMemoryError=FakeOOM, is_available=lambda: device_cuda,
                                 empty_cache=lambda: None, reset_peak_memory_stats=lambda: None,
                                 max_memory_allocated=lambda: 1.5 * 2 ** 30, max_memory_reserved=lambda: 2 * 2 ** 30)
    return types.SimpleNamespace(cuda=cuda, __version__="fake")


def mocked_sam(tile="auto", device="cpu", oom_above=None):
    from trellis_segment.backends.sam3 import Sam3Backend
    b = Sam3Backend.__new__(Sam3Backend)  # skip __init__ (torch, weights)
    b.torch = fake_torch(device == "cuda")
    b.prompts, b.score_threshold, b.checkpoint, b.want_device = ["seedling"], 0.4, "auto", device
    b.tile, b.tile_overlap, b.fp16, b.work_max_side = tile, 0.15, True, 1008
    b.min_area_px, b.nms_iou, b.resolution, b.last_info = None, 0.5, 1008, {}
    b.version, b.weights_path, b.load_notes, b._non_finite = "sam3", None, [], 0
    b.device, b.mm_per_px, b.frame_size = device, None, None
    b.calls = []

    def run_region(rgb, work_max):
        if oom_above and work_max > oom_above:
            raise FakeOOM("out of memory")
        b.calls.append((rgb.shape[1], rgb.shape[0], work_max))
        return [], min(1.0, work_max / float(max(rgb.shape[:2])))
    b._run_region = run_region
    b.close = lambda: None
    return b


class SamTilingTests(TmpCase):
    def test_plan_from_mm_per_px(self):
        b = mocked_sam()
        # Wide at 35 cm, tray crop ~2960 x 1510: 53 px per 1 cm at full res -> tiles until >= 40 px
        b.set_scale(WIDE_35, (4608, 2592))
        boxes = b.regions(2960, 1510, 1008)
        self.assertEqual((b.tile_plan["rows"], b.tile_plan["cols"]), (2, 3))
        self.assertGreaterEqual(b.tile_plan["px_per_cm_effective"], 40)
        self.assertEqual(len(boxes), 6)
        # whole 12 MP frame without the crop: 15 tiles (and capped at 16)
        b.regions(4608, 2592, 1008)
        self.assertEqual(b.tile_plan["n_tiles"], 15)
        self.assertGreaterEqual(b.tile_plan["px_per_cm_effective"], 40)
        # Wide at 1 m (19 px per 1 cm at full res): tile just enough to reach full resolution
        b.set_scale(WIDE_1M, (4608, 2592))
        b.regions(1040, 530, 1008)
        self.assertEqual(b.tile_plan["n_tiles"], 2)
        self.assertAlmostEqual(b.tile_plan["px_per_cm_effective"], 10 / WIDE_1M, delta=0.1)
        # Wide at 2 m: the tray crop (~520 x 280) already fits the model input: one pass
        b.set_scale(WIDE_2M, (4608, 2592))
        b.regions(520, 280, 1008)
        self.assertEqual(b.tile_plan["n_tiles"], 1)
        # HQ + 12 mm at 1.5 m: 52 px per 1 cm, tray crop ~2900 x 1470
        b.set_scale(HQ12_15, (4056, 3040))
        b.regions(2900, 1470, 1008)
        self.assertGreaterEqual(b.tile_plan["px_per_cm_effective"], 40)
        # no scale: the old ~2048 px heuristic; --tile off / RxC as asked
        b.set_scale(None, (4608, 2592))
        b.regions(4608, 2592, 1008)
        self.assertEqual((b.tile_plan["rows"], b.tile_plan["cols"]), (1, 2))
        b.tile = None
        self.assertEqual(len(b.regions(4608, 2592, 1008)), 1)
        b.tile = (2, 2)
        self.assertEqual(len(b.regions(4608, 2592, 1008)), 4)

    def test_plan_tiles_function(self):
        p = R.plan_tiles(3000, 1500, WIDE_35, 1008)
        self.assertFalse(p["capped"])
        p = R.plan_tiles(9000, 9000, 0.3, 1008, max_tiles=16)
        self.assertTrue(p["capped"])
        self.assertLessEqual(p["rows"] * p["cols"], 16)

    def test_oom_step_down_replans_more_tiles(self):
        b = mocked_sam(device="cuda", oom_above=900)
        b.set_scale(WIDE_35, (4608, 2592))
        img = np.zeros((1510, 2960, 3), np.uint8)
        with contextlib.redirect_stderr(io.StringIO()):
            b.segment(img)
        self.assertEqual(b.last_info["retries"], 1)
        self.assertEqual(b.last_info["work_max_side"], 756)
        self.assertGreater(b.last_info["tiles"]["n_tiles"], 6)  # smaller input -> more tiles
        self.assertGreaterEqual(b.last_info["px_per_cm_effective"], 40)
        self.assertTrue(all(w == 756 for _w, _h, w in b.calls))

    def test_pipeline_crops_to_the_tray_and_reports(self):
        ds = self.tmp / "sam"
        truth, size, frac = far_tray(ds, WIDE_1M, 16 / 9, {n: 10.0 for n in NAMES})
        write_config(ds, "experiment:\n  camera_height_mm: 1000\n  lens_focal_mm: null\n")
        b = mocked_sam()
        msgs = []
        info = run(ds, backend=b, backend_name="sam3", log=msgs.append)
        res = info["resolution"]
        self.assertIn("optics", res["scale_source"])  # camera height from the setup wizard + Wide FoV
        self.assertAlmostEqual(res["mm_per_px"] * size[0] / 4608, WIDE_1M, delta=0.002)
        W, H = size
        cw = b.calls[0][0]
        self.assertLess(cw, 0.75 * W)  # the model saw the tray crop, not the whole frame
        self.assertEqual(res["crop"]["source"], "detected")
        self.assertIsNotNone(res["px_per_cm_effective"])
        self.assertTrue(any(m.startswith("resolution: ") and "px at the segmenter's input" in m for m in msgs))
        self.assertIn("HQ camera + 8 mm lens", res["warning"])  # D = 1 m -> the 8 mm band
        self.assertEqual(res["thresholds"]["min_area_mm2"], R.MIN_AREA_MM2)  # SAM default floor
        rec = json.loads(next((segment_dir(ds) / "frames").rglob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(rec["info"]["tiles"]["n_tiles"], 1)


# ---------------------------------------------------------------------------------------------
# 5. calibration profile: scale and undistortion


def distortion_profile(size, px_per_mm=None, k1=-0.18):
    W, H = size
    f = 0.9 * W
    K = [[f, 0, (W - 1) / 2], [0, f, (H - 1) / 2], [0, 0, 1]]
    data = {"format": FORMAT, "resolution": [W, H],
            "distortion": {"status": "pass", "model": "standard", "camera_matrix": K, "new_camera_matrix": K,
                           "dist_coeffs": [k1, 0.03, 0, 0, 0], "rms_px": 0.3}}
    if px_per_mm:
        data["scale"] = {"status": "pass", "px_per_mm": px_per_mm}
    return data


class ProfileTests(TmpCase):
    def test_profile_scale_beats_scale_json(self):
        ds = self.tmp / "p"
        truth = make_synthetic.generate_tray(ds, 2, (800, 600))
        write_scale(ds, 0.2, (800, 600))
        prof = {"format": FORMAT, "resolution": [1600, 1200], "scale": {"status": "pass", "px_per_mm": 2.0}}
        (ds / "calibration_profile.json").write_text(json.dumps(prof), encoding="utf-8")
        info = run(ds, undistort="off", log=quiet)
        self.assertEqual(info["scale"]["source"], "trellis_calib profile")
        self.assertAlmostEqual(info["scale"]["mm_per_px"], 1.0)  # 2 px/mm at 1600 wide -> 1 px/mm at 800
        rows = read_csv(segment_dir(ds) / "plants.csv")
        self.assertAlmostEqual(float(rows[0]["area_mm2"]), float(rows[0]["area_px"]), places=2)
        (ds / "calibration_profile.json").unlink()
        info = run(ds, force=True, log=quiet)
        self.assertEqual(info["scale"]["source"], "scale.json")
        self.assertAlmostEqual(info["scale"]["mm_per_px"], 0.2)

    def test_two_height_profile_gives_soil_scale(self):
        from trellis_calib.scale import height_model
        meas = [{"height_mm": h, "px_per_mm": 1000.0 / (1000.0 - h)} for h in (0.0, 60.0)]
        data = {"format": FORMAT, "resolution": [800, 600],
                "scale": {"status": "pass", "px_per_mm": meas[1]["px_per_mm"], "height_model": height_model(meas)}}
        v = R.profile_mm_per_px(Profile(data, {}), (800, 600))
        self.assertAlmostEqual(v, 1.0, places=3)  # soil level, not the bar 60 mm up

    def test_undistort(self):
        from trellis_calib import apply as calib_apply
        size = (800, 600)
        ds = self.tmp / "u"
        truth = make_synthetic.generate_tray(ds, 2, size)
        make_synthetic.write_tray_layout(ds, truth)
        data = distortion_profile(size, px_per_mm=5.0)
        (ds / "calibration_profile.json").write_text(json.dumps(data), encoding="utf-8")
        info = run(ds, log=quiet)  # auto: the profile is valid -> undistorted
        self.assertTrue(info["undistort"]["applied"])
        self.assertTrue(info["config"]["undistorted"])
        out = segment_dir(ds)
        lr = json.loads((out / "layout_resolved.json").read_text(encoding="utf-8"))
        self.assertEqual(lr["corners_source"], "tray.yaml (undistorted)")
        prof = Profile(data, {})
        f = ds / truth["frames"][0]["file"]
        orig = read_image(f)
        und = calib_apply(orig, prof, steps=("undistort",))
        green = lambda im: ColorBackend(min_area_px=1).plant_mask(im) > 0  # noqa: E731
        from trellis_segment.core import read_label_png
        lab = read_label_png(out / "masks" / (f.stem + ".png"))

        def iou(a, b):
            return (a & b).sum() / max(1, (a | b).sum())
        self.assertGreater(iou(lab > 0, green(und)), 0.7)  # masks are in the undistorted geometry
        back = R.labels_to_original(lab, prof, size)
        self.assertGreater(iou(back > 0, green(orig)), 0.7)  # and map back onto the original photo
        self.assertGreater(iou(back > 0, green(orig)), iou(lab > 0, green(orig)) + 0.05)
        # every plant still lands in its own cell
        rows = read_csv(out / "plants.csv")
        self.assertEqual(len({r["cell"] for r in rows if r["timestamp_utc"] == rows[-1]["timestamp_utc"]}),
                         len(truth["frames"][1]["plants"]))
        # a camera move after the calibration invalidates the profile: auto -> not undistorted
        with open(ds / "events.csv", "w", newline="", encoding="utf-8") as fh:
            fh.write("timestamp_utc,event,details\n2026-11-30T12:00:00Z,camera_moved,{}\n")
        info = run(ds, force=True, log=quiet)
        self.assertFalse(info["undistort"]["applied"])
        self.assertEqual(run(ds, force=True, undistort="off", log=quiet)["undistort"]["mode"], "off")


# ---------------------------------------------------------------------------------------------
# 6. low-resolution guard + 35 cm unchanged


class GuardAndRegressionTests(TmpCase):
    def test_flags_column_and_cli_warning(self):
        ds = self.tmp / "g"
        truth, size, _f = far_tray(ds, WIDE_2M, 16 / 9, {n: (10.0 if i % 2 == 0 else 40.0) for i, n in enumerate(NAMES)})
        write_config(ds, "experiment:\n  camera_height_mm: 2000\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(seg_cli.main([str(ds)]), 0)
        self.assertIn("WARNING: seedlings below", out.getvalue())
        self.assertIn("HQ camera + 16 mm lens", out.getvalue())
        with open(segment_dir(ds) / "plants.csv", encoding="utf-8") as fh:
            head = fh.readline().strip().split(",")
        self.assertEqual(head, PLANT_COLUMNS)
        self.assertEqual(head[-1], "resolution_flag")
        rows = read_csv(segment_dir(ds) / "plants.csv")
        flags = {r["cell"]: r["resolution_flag"] for r in rows}
        big = [flags[n] for i, n in enumerate(NAMES) if i % 2 and n in flags]
        small = [flags[n] for i, n in enumerate(NAMES) if not i % 2 and n in flags]
        self.assertTrue(set(big) <= {"ok", "blocky"}, big)  # 4 cm at 2 m: ~37 px
        self.assertTrue(set(small) <= {"too_small", "count_only"}, small)
        rj = json.loads((segment_dir(ds) / "run.json").read_text(encoding="utf-8"))
        self.assertIn("can't be measured reliably", rj["resolution"]["warning"])
        self.assertLess(rj["resolution"]["px_per_cm_effective"], 20)

    def test_flag_thresholds(self):
        self.assertEqual([R.resolution_flag(v) for v in (60, 40, 39.9, 20, 15, 10, 9.9)],
                         ["ok", "ok", "blocky", "blocky", "count_only", "count_only", "too_small"])
        self.assertEqual(R.plant_flag({"bbox": [0, 0, 50, 12]}), "ok")
        self.assertEqual(R.plant_flag({"span_px": 50}, input_scale=0.3), "count_only")  # SAM downscale counts

    def test_optics_scale(self):
        self.assertAlmostEqual(R.optics_mm_per_px((4608, 2592), 1000)[0], 0.536, places=3)
        self.assertAlmostEqual(R.optics_mm_per_px((4056, 3040), 1500, 12)[0], HQ12_15, places=4)
        self.assertIsNone(R.optics_mm_per_px((4056, 3040), 1500))  # HQ without a focal length
        self.assertIn("HQ camera + 12 mm", R.summarize({"mm_per_px": 0.8, "camera_height_mm": 1500}, 12.5)["warning"])
        self.assertIn("--tile auto", R.summarize({"mm_per_px": 0.2}, 15.0, 0.3)["warning"])
        self.assertIsNone(R.summarize({"mm_per_px": 0.2}, 50.0)["warning"])

    def test_dashboard_shows_the_warning(self):
        from trellis_dashboard.app import create_app
        lib = self.tmp / "lib"
        ds = lib / "far"
        _t, size, _f = far_tray(ds, WIDE_2M, 16 / 9, {n: 10.0 for n in NAMES})
        write_scale(ds, WIDE_2M, size)
        run(ds, log=quiet)
        app = create_app(lib, warm=False)
        app.testing = True
        try:
            c = app.test_client()
            ids = {d["name"]: d["id"] for d in c.get("/api/library").get_json()["datasets"]}
            j = c.get(f"/api/ds/{ids['far']}/plants").get_json()
            self.assertIn("can't be measured reliably", j["run"]["resolution"]["warning"])
        finally:
            app.config["LIBRARY"].stop()
            app.config["JOBS"].cancel()
        js = (HERE.parent / "desktop" / "trellis_dashboard" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("res.warning", js)

    def test_35cm_outputs_unchanged(self):
        """The test_segment synthetic datasets (0.2 mm/px with tray.yaml + scale.json, and without any
        scale) give the same plants as before the distance changes (tests/data baseline)."""
        base = json.loads((HERE / "data" / "segment_baseline_35cm.json").read_text(encoding="utf-8"))
        size, count, dark = (800, 600), 10, (6,)
        cells = {"A1": {"plant_id": "WT-1", "genotype": "Col-0", "treatment": "control"},
                 "B3": {"genotype": "mutant", "treatment": "drought"}}
        # the baseline was recorded on the legacy YYYY-MM-DD/ day-folder layout (paths in "frame")
        free = self.tmp / "free"
        truth = make_synthetic.generate_tray(free, count, size, dark_frames=dark, layout="days")
        tray = self.tmp / "tray"
        make_synthetic.generate_tray(tray, count, size, dark_frames=dark, layout="days")
        make_synthetic.write_tray_layout(tray, truth, cells)
        write_scale(tray, 0.2, size)
        for name, ds in (("free", free), ("tray", tray)):
            run(ds, log=quiet)
            rows = read_csv(segment_dir(ds) / "plants.csv")
            old = base[name]
            self.assertEqual(len(rows), len(old), name)
            for r, o in zip(rows, old):
                self.assertEqual((r["frame"], r["plant_id"], r["cell"], r["flags"]), (o[0], o[1], o[2], o[4]))
                self.assertLessEqual(abs(int(r["area_px"]) - o[3]), max(2, 0.02 * o[3]), (name, r["frame"], r["cell"]))


if __name__ == "__main__":
    unittest.main()
