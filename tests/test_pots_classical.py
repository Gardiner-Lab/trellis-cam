"""Tests for trellis_pots.classical on small synthetic tray images (no external data):

    .venv/bin/python -m pytest tests/test_pots_classical.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))

from trellis_pots.classical import assign_ids, box_iou, detect_pots, stable_pots  # noqa: E402

SOIL_DARK = (25, 45, 60)        # BGR, dark brown soil
SOIL_VERM = (95, 160, 200)      # BGR, light-brown vermiculite


def make_tray(w=960, h=540, pot=56, soil=SOIL_DARK, seed=0, person=False, skip=()):
    """Grey shelf, a darker metal tray, a 3 x 4 grid of square pots (light rim + speckled soil and a
    green seedling). Returns (image, list of true pot boxes [x1, y1, x2, y2])."""
    rng = np.random.default_rng(seed)
    img = np.full((h, w, 3), (190, 192, 188), np.uint8)
    img = np.clip(img.astype(np.int16) + rng.normal(0, 4, img.shape), 0, 255).astype(np.uint8)
    cv2.rectangle(img, (300, 80), (300 + 4 * (pot + 10) + 30, 80 + 3 * (pot + 10) + 30), (120, 122, 118), -1)
    boxes = []
    for r in range(3):
        for c in range(4):
            if (r, c) in skip:
                continue
            x1, y1 = 315 + c * (pot + 10), 95 + r * (pot + 10)
            x2, y2 = x1 + pot, y1 + pot
            cv2.rectangle(img, (x1, y1), (x2, y2), (175, 178, 180), -1)            # rim
            m = 3
            cv2.rectangle(img, (x1 + m, y1 + m), (x2 - m, y2 - m), soil, -1)       # soil
            sp = rng.integers(0, 2, (y2 - y1 - 2 * m, x2 - x1 - 2 * m)) * rng.integers(-15, 15)
            img[y1 + m:y2 - m, x1 + m:x2 - m] = np.clip(
                img[y1 + m:y2 - m, x1 + m:x2 - m].astype(np.int16) + sp[..., None], 0, 255)
            cv2.circle(img, ((x1 + x2) // 2, (y1 + y2) // 2), 5, (40, 170, 60), -1)  # seedling
            boxes.append([x1, y1, x2, y2])
    if person:   # dark irregular blob + skin-coloured hand on the left
        cv2.ellipse(img, (120, 270), (110, 220), 10, 0, 360, (30, 28, 26), -1)
        cv2.ellipse(img, (230, 300), (30, 18), 0, 0, 360, (110, 140, 190), -1)
    return img, boxes


def match(dets, truth, thr=0.7):
    used, hits = set(), 0
    for t in truth:
        for j, d in enumerate(dets):
            if j not in used and box_iou(d["bbox"], t) >= thr:
                used.add(j)
                hits += 1
                break
    return hits


class TestDetect(unittest.TestCase):
    def test_dark_soil(self):
        img, truth = make_tray(soil=SOIL_DARK)
        dets = detect_pots(img)
        self.assertEqual(len(dets), 12)
        self.assertEqual(match(dets, truth), 12)

    def test_vermiculite(self):
        img, truth = make_tray(soil=SOIL_VERM, seed=1)
        dets = detect_pots(img)
        self.assertEqual(len(dets), 12)
        self.assertEqual(match(dets, truth), 12)

    def test_output_format_fullres(self):
        img, truth = make_tray(soil=SOIL_VERM)
        big = cv2.resize(img, (img.shape[1] * 3, img.shape[0] * 3), interpolation=cv2.INTER_NEAREST)
        dets = detect_pots(big)
        self.assertEqual(len(dets), 12)
        d = dets[0]
        self.assertEqual(set(d) >= {"bbox", "quad", "score"}, True)
        self.assertEqual(np.asarray(d["quad"]).shape, (4, 2))
        self.assertTrue(0 < d["score"] <= 1)
        self.assertEqual(match(dets, [[v * 3 for v in t] for t in truth]), 12)

    def test_ignores_person_and_empty(self):
        img, truth = make_tray(soil=SOIL_DARK, person=True)
        dets = detect_pots(img)
        self.assertEqual(match(dets, truth), 12)
        self.assertEqual(len(dets), 12)
        blank = np.full((300, 400, 3), 180, np.uint8)
        self.assertEqual(detect_pots(blank), [])


class TestStable(unittest.TestCase):
    def test_consensus_recovers_occluded(self):
        frames, truth = [], None
        for i in range(5):
            img, t = make_tray(soil=SOIL_VERM, seed=i)
            truth = truth or t
            if i in (1, 3):     # someone covers the first column in two frames
                cv2.rectangle(img, (300, 60), (390, 320), (30, 28, 26), -1)
            frames.append(img)
        pots = stable_pots(frames)
        self.assertEqual(len(pots), 12)
        self.assertEqual(match(pots, truth), 12)
        self.assertEqual([p["id"] for p in pots], list(range(1, 13)))
        self.assertEqual((pots[0]["row"], pots[0]["col"]), (1, 1))
        self.assertEqual((pots[-1]["row"], pots[-1]["col"]), (3, 4))

    def test_stable_accepts_detection_lists(self):
        img, _ = make_tray()
        d = detect_pots(img)
        self.assertEqual(len(stable_pots([d, d, []])), 12)

    def test_assign_ids_two_trays_and_gap(self):
        def box(x, y, s=50):
            return {"bbox": [x, y, x + s, y + s]}
        top = [box(100 + 60 * c, 100 + 60 * r) for r in range(3) for c in range(3) if (r, c) != (1, 2)]
        bottom = [box(100 + 60 * c, 400 + 60 * r) for r in range(2) for c in range(2)]
        pots = assign_ids(bottom + top)
        self.assertEqual(len(pots), 12)
        self.assertEqual({p["tray"] for p in pots}, {1, 2})
        self.assertEqual(sum(p["tray"] == 1 for p in pots), 8)
        third = [p for p in pots if p["tray"] == 1 and p["col"] == 3]
        self.assertEqual(sorted(p["row"] for p in third), [1, 3])


class TestAutolabel(unittest.TestCase):
    def test_small_run(self):
        from trellis_pots import autolabel
        self.assertEqual(autolabel.select_frames(3775, 600)[:3], [1, 7, 14])
        self.assertEqual(len(autolabel.select_frames(3775, 600)), 600)
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "src", Path(td) / "out"
            src.mkdir()
            for i in range(1, 9):
                img, _ = make_tray(soil=SOIL_VERM, seed=i)
                if i == 3:   # an arm over the first column: those 3 pots must be dropped
                    cv2.rectangle(img, (300, 60), (390, 320), (30, 28, 26), -1)
                cv2.imwrite(str(src / f"TIMELAPSE_{i:04d}.JPG"), img)
            rc = autolabel.main([str(src), str(out), "--n", "8", "--val-from", "6", "--workers", "1",
                                 "--previews", "2", "--long", "480"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(list((out / "images/train").glob("*.jpg"))), 6)
            self.assertEqual(len(list((out / "labels/val").glob("*.txt"))), 2)
            lines = (out / "labels/train/f0001.txt").read_text().split("\n")
            self.assertEqual(len([l for l in lines if l]), 12)
            self.assertTrue((out / "data.yaml").is_file())
            boxes = json.loads((out / "boxes_classical.json").read_text())
            self.assertEqual(sorted(boxes), [f"f{i:04d}" for i in range(1, 9)])
            self.assertEqual(len(boxes["f0003"]), 9)
            self.assertEqual(len(boxes["f0004"]), 12)
            summ = json.loads((out / "summary.json").read_text())
            self.assertEqual(len(summ["frames"]["f0003"]["dropped"]), 3)


if __name__ == "__main__":
    unittest.main()
