"""trellis_pots.sam_label post-processing (no model: synthetic SAM outputs)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))

from trellis_pots import sam_label as S  # noqa: E402


def square(W, H, cx, cy, side, angle=0.0):
    m = np.zeros((H, W), np.uint8)
    pts = cv2.boxPoints(((cx, cy), (side, side), angle)).round().astype(np.int32)
    cv2.fillConvexPoly(m, pts, 1)
    return m.astype(bool)


def scene(W=1280, H=720, side=100, angle=0.0, n=(4, 2)):
    """Pots on a grid inside one tray; returns dets, trays, centres."""
    pitch = side * 1.5
    x0, y0 = W / 2 - pitch * (n[0] - 1) / 2, H / 2 - pitch * (n[1] - 1) / 2
    cs = [(x0 + i * pitch, y0 + j * pitch) for j in range(n[1]) for i in range(n[0])]
    dets = [("plant pot", 0.9, square(W, H, cx, cy, side, angle)) for cx, cy in cs]
    m = side
    tray = [x0 - m, y0 - m, x0 + pitch * (n[0] - 1) + m, y0 + pitch * (n[1] - 1) + m]
    return dets, [(0.9, tray)], cs


class FilterPots(unittest.TestCase):
    def test_keeps_pots_at_any_scale(self):
        for side in (30, 60, 100, 160):            # 2.3 % .. 12.5 % of the frame width
            dets, trays, cs = scene(side=side)
            kept, rej, _ = S.filter_pots(dets, trays, 1280, 720, 0.5)
            self.assertEqual(len(kept), len(cs), side)
            for d in kept:
                self.assertAlmostEqual(d["side"], side, delta=3)
                self.assertEqual(d["mask"].shape, (d["box"][3] - d["box"][1], d["box"][2] - d["box"][0]))

    def test_fixed_side_frac_is_the_old_prior(self):
        dets, trays, cs = scene(side=30)
        self.assertEqual(len(S.filter_pots(dets, trays, 1280, 720, 0.5, side_frac=S.SIDE_FRAC)[0]), 0)
        dets, trays, cs = scene(side=100)
        self.assertEqual(len(S.filter_pots(dets, trays, 1280, 720, 0.5, side_frac=S.SIDE_FRAC)[0]), len(cs))

    def test_rotated_pots_pass(self):
        dets, trays, cs = scene(side=90, angle=45)
        kept, rej, _ = S.filter_pots(dets, trays, 1280, 720, 0.5)
        self.assertEqual(len(kept), len(cs), rej)

    def test_size_consensus_drops_outliers(self):
        dets, trays, cs = scene(side=80)
        dets.append(("plant pot", 0.95, square(1280, 720, 200, 150, 30)))      # seed-tray cell
        dets.append(("plant pot", 0.95, square(1280, 720, 640, 360, 420)))     # the tray itself
        kept, rej, _ = S.filter_pots(dets, [], 1280, 720, 0.5)
        self.assertEqual(len(kept), len(cs))
        self.assertEqual(rej["size"], 2)

    def test_score_border_tray_shape(self):
        dets, trays, cs = scene(side=80)
        dets.append(("plant pot", 0.3, square(1280, 720, 100, 100, 80)))       # low score
        dets.append(("plant pot", 0.9, square(1280, 720, 30, 360, 80)))        # cut by the frame edge
        dets.append(("plant pot", 0.9, square(1280, 720, 1150, 620, 80)))      # outside the tray
        bar = np.zeros((720, 1280), bool)
        bar[340:380, 500:780] = True                                           # elongated, between pots
        dets.append(("plant pot", 0.9, bar))
        kept, rej, _ = S.filter_pots(dets, trays, 1280, 720, 0.5)
        self.assertEqual(len(kept), len(cs))
        self.assertEqual((rej["score"], rej["border"], rej["tray"], rej["aspect"]), (1, 1, 1, 1))

    def test_duplicates_and_bridge(self):
        dets, trays, cs = scene(side=80)
        dets += [("pot with soil", 0.8, m.copy()) for _, _, m in dets[:3]]     # second prompt, same pots
        joined = dets[0][2] | dets[1][2]
        y = int(cs[0][1])
        joined[y - 2:y + 2, int(cs[0][0]):int(cs[1][0])] = True                # two pots joined by a thin bridge
        dets = [("plant pot", 0.9, joined)] + dets[2:]
        kept, rej, _ = S.filter_pots(dets, trays, 1280, 720, 0.5)
        self.assertEqual(len(kept), len(cs))
        self.assertTrue(all(d["score"] == 0.9 for d in kept))
        self.assertGreaterEqual(rej["dup"], 3)

    def test_same_result_at_4k_and_1280(self):
        small, trays, cs = scene(side=80)
        big = [(p, s, cv2.resize(m.astype(np.uint8), (3840, 2160), interpolation=cv2.INTER_NEAREST) > 0) for p, s, m in small]
        a = S.filter_pots(small, trays, 1280, 720, 0.5)[0]
        b = S.filter_pots(big, [(s, [v * 3 for v in t]) for s, t in trays], 3840, 2160, 0.5)[0]
        self.assertEqual(len(a), len(b))
        for x, y in zip(a, b):
            self.assertLess(max(abs(3 * u - v) for u, v in zip(x["box"], y["box"])), 7)

    def test_tile_offsets(self):
        dets, trays, cs = scene(side=80)
        tiles = [(p, s, m[100:, 200:], (200, 100)) for p, s, m in dets]        # same pots given as a tile
        a = S.filter_pots(dets, trays, 1280, 720, 0.5)[0]
        b = S.filter_pots(tiles, trays, 1280, 720, 0.5)[0]
        self.assertEqual([d["box"] for d in a], [d["box"] for d in b])
        self.assertEqual(len(S.filter_pots(dets + tiles, trays, 1280, 720, 0.5)[0]), len(cs))


class Tiles(unittest.TestCase):
    def test_tile_boxes_cover_and_overlap(self):
        for cols, rows in ((2, 1), (3, 2), (4, 4)):
            t = S.tile_boxes(1280, 720, cols, rows, 60)
            self.assertEqual(len(t), cols * rows)
            self.assertEqual(len({(x1 - x0, y1 - y0) for x0, y0, x1, y1 in t}), 1)   # one size: batchable
            cover = np.zeros((720, 1280), np.uint8)
            for x0, y0, x1, y1 in t:
                self.assertTrue(0 <= x0 < x1 <= 1280 and 0 <= y0 < y1 <= 720)
                cover[y0:y1, x0:x1] += 1
            self.assertTrue((cover > 0).all())
            xs = sorted({x0 for x0, _, _, _ in t})
            if cols > 1:
                self.assertGreaterEqual(t[0][2] - xs[1], 60)

    def test_plan_tiles(self):
        self.assertEqual(S.plan_tiles(100, 1280, 720), (1, 1))     # 7.8 % of the long side: no tiles
        self.assertEqual(S.plan_tiles(0, 1280, 720), (1, 1))       # nothing found: nothing to plan
        c, r = S.plan_tiles(40, 1280, 720)
        self.assertGreater(c, 1)
        self.assertGreaterEqual(c, r)
        c2, r2 = S.plan_tiles(40, 720, 1280)                       # portrait: tiles along the height
        self.assertEqual((c2, r2), (r, c))
        self.assertLessEqual(max(S.plan_tiles(5, 1280, 720)), S.TILE_MAX)


class Sources(unittest.TestCase):
    def test_timelapse_and_image_folders(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "tl").mkdir()
            for i in range(1, 11):
                (td / "tl" / f"TIMELAPSE_{i:04d}.JPG").touch()
            fr = S.source_frames(td / "tl", 4, 10)
            self.assertEqual([i for i, _ in fr], [1, 4, 7, 10])
            (td / "img" / "train").mkdir(parents=True)
            (td / "img" / "val").mkdir()
            for i in (7, 1, 3021):
                (td / "img" / ("val" if i > 3020 else "train") / f"f{i:04d}.jpg").touch()
            fr = S.source_frames(td / "img", 0, 3775)
            self.assertEqual([i for i, _ in fr], [1, 7, 3021])
            self.assertEqual(S.split_of(fr[-1][0]), "val")
            self.assertEqual(len(S.source_frames(td / "img", 2, 3775)), 2)
            (td / "none").mkdir()
            with self.assertRaises(SystemExit):
                S.source_frames(td / "none", 4, 10)


if __name__ == "__main__":
    unittest.main()
