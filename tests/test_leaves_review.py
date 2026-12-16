"""trellis_leaves.review: which crops go into a review package, and its files (no model, no CVAT)."""
import csv
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop" / "trellis_leaves"))

try:
    from PIL import Image
    import review
except ImportError:
    review = None

SQ = [100, 100, 160, 100, 160, 160, 100, 160]


@unittest.skipIf(review is None, "needs Pillow")
class ReviewTest(unittest.TestCase):
    def dataset(self, tmp: Path):
        """5 pots x 8 photos; P4 has 2 leaves where the tray has 4; P5 is a held-out test pot with 1."""
        preds, rows = {}, []
        for t in range(8):
            for pot, n, split in (("P1", 4, "train"), ("P2", 4, "train"), ("P3", 4, "train"), ("P4", 2, "train"), ("P5", 1, "test")):
                f = f"s_{pot}_f{t:02d}.jpg"
                d = tmp / "out" / split / "batch_01"
                d.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (300, 300), (40, 30, 20)).save(d / f)
                preds[f] = [{"points": SQ, "score": 0.9}] * n
                rows.append(dict(file=f, split=split, batch="batch_01", seq="s", pot=pot, frame=f"f{t:02d}",
                                 source="x.jpg", x1=0, y1=0, x2=300, y2=300))
        (tmp / "pred").mkdir()
        (tmp / "pred" / "predictions.json").write_text(json.dumps(preds))
        with open(tmp / "out" / "manifest.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, review.FIELDS)
            w.writeheader()
            w.writerows(rows)
        return rows

    def test_package_holds_flagged_pots_only(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            rows = self.dataset(tmp)
            with open(tmp / "traced.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, review.FIELDS)
                w.writeheader()
                w.writerows(r for r in rows if r["frame"] == "f00")
            review.main([str(tmp / "pkg"), "--pred", str(tmp / "pred"), "--manifest", str(tmp / "out" / "manifest.csv"),
                         "--per-pot", "3", "--skip", str(tmp / "traced.csv")])
            rev = list(csv.DictReader(open(tmp / "pkg" / "review.csv")))
            self.assertEqual({r["pot"] for r in rev}, {"P4", "P5"})
            self.assertEqual(len(rev), 6)
            self.assertNotIn("f00", {r["frame"] for r in rev})                 # already traced
            self.assertEqual({r["split"] for r in rev if r["pot"] == "P5"}, {"test"})
            self.assertEqual({r["split"] for r in rev if r["pot"] == "P4"}, {"train"})
            self.assertIn("few_leaves", rev[0]["crop_reasons"])
            drafts = json.load(open(tmp / "pkg" / "drafts.json"))
            self.assertEqual(set(drafts), {r["file"] for r in rev})
            for r in rev:
                self.assertTrue((tmp / "pkg" / r["split"] / r["batch"] / r["file"]).is_file())
            z = zipfile.ZipFile(tmp / "pkg" / "cvat" / "train_batch_r01.zip")
            coco = json.loads(z.read("annotations/instances_default.json"))
            self.assertEqual(len(coco["images"]), 3)
            self.assertEqual(len(coco["annotations"]), 6)
            self.assertEqual(coco["annotations"][0]["bbox"], [100, 100, 60, 60])
            self.assertEqual({f"images/{i['file_name']}" for i in coco["images"]},
                             {n for n in z.namelist() if n.startswith("images/")})

    def test_nothing_flagged_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            rows = self.dataset(tmp)
            preds = {r["file"]: [{"points": SQ, "score": 0.9}] * 4 for r in rows}
            (tmp / "pred" / "predictions.json").write_text(json.dumps(preds))
            review.main([str(tmp / "pkg"), "--pred", str(tmp / "pred"), "--manifest", str(tmp / "out" / "manifest.csv")])
            self.assertFalse((tmp / "pkg").exists())


if __name__ == "__main__":
    unittest.main()
