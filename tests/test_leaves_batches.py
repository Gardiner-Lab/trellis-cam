"""trellis_leaves.batches: pot order, crop windows, pot-level split and batch sorting (no model)."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop" / "trellis_leaves"))

try:
    import cv2
    import numpy as np
    import batches
except ImportError:  # the device-only test environment has no OpenCV
    batches = None


@unittest.skipIf(batches is None, "needs opencv")
class BatchesTest(unittest.TestCase):
    def grid(self, rows=2, cols=3, side=100, gap=20):
        return [[50 + c * (side + gap), 40 + r * (side + gap), 50 + c * (side + gap) + side,
                 40 + r * (side + gap) + side] for r in range(rows) for c in range(cols)]

    def test_pot_order_is_reading_order(self):
        boxes = self.grid()
        shuffled = [boxes[i] for i in (4, 0, 5, 2, 1, 3)]
        self.assertEqual([shuffled[i] for i in batches.pot_order(shuffled)], boxes)

    def test_crop_window_is_square_and_inside(self):
        self.assertEqual(batches.crop_window([10, 20, 110, 100], (400, 300)), [10, 10, 110, 110])
        x1, y1, x2, y2 = batches.crop_window([0, 0, 100, 80], (400, 300), margin=0.15)
        self.assertEqual((x2 - x1, y2 - y1), (130, 130))
        self.assertGreaterEqual(min(x1, y1), 0)

    def make(self, tmp, seqs=("a", "b"), n_frames=6):
        boxes = self.grid()
        for seq in seqs:
            src = tmp / f"src_{seq}"
            src.mkdir()
            frames = {}
            for i in range(n_frames):
                name = f"IMG_{i:04d}.JPG"
                cv2.imwrite(str(src / name), np.full((320, 420, 3), 30 * i, np.uint8))
                frames[f"f{i:04d}"] = {"boxes": boxes, "source": f"/gone/{name}"}
            frames["f9999"] = {"boxes": [], "source": "/gone/dark.JPG"}
            (tmp / f"{seq}.json").write_text(json.dumps({"frames": frames}))
            rows = batches.build(src, tmp / "out", tmp / f"{seq}.json", seq, n_frames=3, n_test=2, batch_size=8)
        return rows

    def test_split_holds_out_whole_pots_in_every_sequence(self):
        with tempfile.TemporaryDirectory() as d:
            rows = self.make(Path(d))
            self.assertEqual(len(rows), 2 * 3 * 6)
            test = {r["pot"] for r in rows if r["split"] == "test"}
            train = {r["pot"] for r in rows if r["split"] == "train"}
            self.assertEqual(len(test), 2)
            self.assertFalse(test & train)
            for seq in ("a", "b"):
                self.assertEqual({r["pot"] for r in rows if r["split"] == "test" and r["seq"] == seq}, test)

    def test_batches_are_sorted_by_pot_then_time_and_match_disk(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            rows = self.make(Path(d))
            train = [r for r in rows if r["split"] == "train"]
            self.assertEqual(train, sorted(train, key=lambda r: (r["pot"], r["seq"], r["frame"])))
            self.assertEqual([r["batch"] for r in train], [f"batch_{i // 8 + 1:02d}" for i in range(len(train))])
            on_disk = sorted(str(p.relative_to(out)) for p in out.rglob("*.jpg"))
            self.assertEqual(on_disk, sorted(f"{r['split']}/{r['batch']}/{r['file']}" for r in rows))
            self.assertEqual(len(list(csv.DictReader(open(out / "manifest.csv")))), len(rows))
            self.assertEqual(cv2.imread(str(out / "train" / train[0]["batch"] / train[0]["file"])).shape[:2], (100, 100))

    def test_rerunning_a_sequence_replaces_its_crops(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            n = len(self.make(tmp))
            rows = batches.build(tmp / "src_a", tmp / "out", tmp / "a.json", "a", n_frames=3, n_test=2, batch_size=8)
            self.assertEqual(len(rows), n)
            self.assertEqual(len(list((tmp / "out").rglob("*.jpg"))), n)


if __name__ == "__main__":
    unittest.main()
