"""Bring your own model: areas in mm² (trellis_byom.scale) and the time of pictures in a folder.

    python -m unittest tests.test_byom_scale
"""
from __future__ import annotations

import csv
import json
import sys
import time
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

from _optional import require_modules  # noqa: E402

require_modules("cv2", "flask", "trellis_byom.readers")

import cv2  # noqa: E402

import make_synthetic  # noqa: E402
import onnx_tiny as tiny  # noqa: E402
from test_byom import GREEN_META, Base, green_sample, needs_ort, write_model  # noqa: E402
from trellis_byom import analysis, registry, scale  # noqa: E402


def write_scale(entry: Path, mm_per_px: float, size=None) -> None:
    d = {"version": 1, "mm_per_px": mm_per_px, "px_per_mm": 1 / mm_per_px, "length_mm": 100,
         "created": f"2026-12-19T10:00:{int(time.time() * 1000) % 60:02d}Z"}
    if size:
        d["image_size"] = list(size)
    (entry / "scale.json").write_text(json.dumps(d), encoding="utf-8")


def read_csv(p: Path):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


class ProviderTest(Base):
    def setUp(self):
        super().setUp()
        self.entry = self.root / "entry"
        (self.entry / "2026-12-01").mkdir(parents=True)
        (self.entry / "_analysis" / "pots" / "crops").mkdir(parents=True)
        self.photo = self.entry / "cam_20261201T080000Z.jpg"
        cv2.imwrite(str(self.photo), np.zeros((100, 200, 3), np.uint8))
        self.day_photo = self.entry / "2026-12-01" / "cam_20261201T090000Z.jpg"
        cv2.imwrite(str(self.day_photo), np.zeros((100, 200, 3), np.uint8))
        self.crop = self.entry / "_analysis" / "pots" / "crops" / "A1.png"
        cv2.imwrite(str(self.crop), np.zeros((30, 30, 3), np.uint8))
        self.addCleanup(lambda: [scale.unregister_provider(n) for n in ("one", "two", "bad", "broken")])

    def test_the_entry_scale_for_its_own_photos_corrected_for_their_size(self):
        self.assertIsNone(scale.scale_for(self.entry, self.photo))            # no scale yet
        write_scale(self.entry, 0.1, (200, 100))
        got = scale.scale_for(self.entry, self.photo)
        self.assertAlmostEqual(got["mm_per_px"], 0.1)
        self.assertEqual((got["provider"], got["validity"]), ("entry-scale", "valid"))
        self.assertEqual(got["source"], "entry scale (Review tab)")
        self.assertAlmostEqual(scale.scale_for(self.entry, self.day_photo)["mm_per_px"], 0.1)
        # set on a photo twice as big: each pixel of these is twice as long
        write_scale(self.entry, 0.1, (400, 200))
        self.assertAlmostEqual(scale.scale_for(self.entry, self.photo)["mm_per_px"], 0.2)
        # another shape: approximate, and said so
        write_scale(self.entry, 0.1, (300, 300))
        got = scale.scale_for(self.entry, self.photo)
        self.assertTrue(got["validity"].startswith("approximate"), got)
        # the size it was set on is not known: taken as it is, approximate
        write_scale(self.entry, 0.1)
        got = scale.scale_for(self.entry, self.photo)
        self.assertAlmostEqual(got["mm_per_px"], 0.1)
        self.assertTrue(got["validity"].startswith("approximate"))
        # pictures elsewhere (crops) get none from the app
        self.assertIsNone(scale.scale_for(self.entry, self.crop))
        self.assertIsNone(scale.scale_for(self.entry, self.root / "elsewhere.jpg"))

    def test_add_on_providers_are_asked_first_in_order(self):
        write_scale(self.entry, 0.1, (200, 100))
        calls = []

        def one(entry_dir, picture):
            calls.append("one")
            return None if "crops" not in picture.as_posix() else {"mm_per_px": 0.05, "source": "pot crops"}

        def two(entry_dir, picture):
            calls.append("two")
            return {"mm_per_px": 0.3, "source": "two", "validity": "approximate: a test"}

        scale.register_provider("one", one)
        scale.register_provider("two", two)
        self.assertEqual(scale.providers()[:2], ["one", "two"])
        self.assertEqual(scale.providers()[-2:], ["entry-scale", "calibration"])
        got = scale.scale_for(self.entry, self.crop)
        self.assertEqual((got["mm_per_px"], got["source"], got["provider"], got["validity"]), (0.05, "pot crops", "one", "valid"))
        self.assertEqual(calls, ["one"])
        got = scale.scale_for(self.entry, self.photo)          # one says nothing: two answers before the app's own
        self.assertEqual((got["mm_per_px"], got["provider"]), (0.3, "two"))
        self.assertEqual(calls, ["one", "one", "two"])
        # registering a name again replaces it in its place
        scale.register_provider("one", lambda e, p: {"mm_per_px": 0.07})
        self.assertEqual(scale.providers()[:2], ["one", "two"])
        self.assertEqual(scale.scale_for(self.entry, self.photo)["mm_per_px"], 0.07)
        scale.unregister_provider("one")
        scale.unregister_provider("two")
        self.assertEqual(scale.scale_for(self.entry, self.photo)["provider"], "entry-scale")
        # a provider that fails or answers nonsense is passed over
        scale.register_provider("broken", lambda e, p: 1 / 0)
        scale.register_provider("bad", lambda e, p: {"mm_per_px": -1})
        with self.assertLogs("trellis_byom.scale", "WARNING"):
            self.assertEqual(scale.scale_for(self.entry, self.photo)["provider"], "entry-scale")
        with self.assertRaises(TypeError):
            scale.register_provider("x", "not a function")

    def test_the_stamp_tells_an_older_scale(self):
        write_scale(self.entry, 0.1, (200, 100))
        pics = [{"rel": "cam_20261201T080000Z.jpg", "result": {}, "mm_per_px": 0.1}]
        sample = scale.sample_of(pics)
        self.assertEqual(sample, [["cam_20261201T080000Z.jpg", 0.1]])
        self.assertEqual(scale.check_sample(self.entry, sample)["state"], "current")
        write_scale(self.entry, 0.12, (200, 100))
        chk = scale.check_sample(self.entry, sample)
        self.assertEqual(chk["state"], "older")
        self.assertIn("run again to update", chk["message"])
        (self.entry / "scale.json").unlink()
        self.assertEqual(scale.check_sample(self.entry, sample)["state"], "older")
        none = [["cam_20261201T080000Z.jpg", None]]
        self.assertEqual(scale.check_sample(self.entry, none)["state"], "current")
        write_scale(self.entry, 0.1, (200, 100))
        self.assertEqual(scale.check_sample(self.entry, none)["state"], "new")
        many = scale.sample_of([{"rel": f"{k}.jpg", "result": {}} for k in range(100)])
        self.assertEqual(len(many), scale.SAMPLE)
        self.assertEqual((many[0][0], many[-1][0]), ("0.jpg", "99.jpg"))


@needs_ort
class RunTest(Base):
    def setUp(self):
        super().setUp()
        from trellis_dashboard.app import create_app
        self.lib = self.root / "library"
        self.cam = self.lib / "camA"
        make_synthetic.generate(self.cam, 4, (160, 90), dark=0, seed=3)
        self.app = create_app(self.lib, warm=False)
        self.app.testing = True
        self.addCleanup(self.app.config["LIBRARY"].stop)
        self.c = self.app.test_client()
        self.ds_id = self.c.get("/api/library").get_json()["datasets"][0]["id"]
        self.ds = self.app.config["LIBRARY"].get(self.ds_id).load()
        registry.add(write_model(self.root / "green", tiny.green_segmenter(dynamic=True), GREEN_META, green_sample()))
        self.green = registry.load("green@1.0")

    def set_scale(self, length_mm=16.0):
        r = self.c.put(f"/api/ds/{self.ds_id}/scale", json={"frame": 0, "points": [[0, 0], [160, 0]], "length_mm": length_mm})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["scale"]["mm_per_px"]

    def runs(self):
        return {r["key"]: r for r in self.c.get(f"/api/ds/{self.ds_id}/my-models").get_json()["runs"]}

    def test_mm2_columns_when_a_scale_is_set_and_an_older_scale_is_told(self):
        mmpp = self.set_scale()                                    # 16 mm over 160 px: 0.1 mm per px
        self.assertAlmostEqual(mmpp, 0.1)
        out = analysis.run(self.ds, self.green, {"source": "photos", "skip_dark": False})
        rows = read_csv(out / "results.csv")
        self.assertEqual(len(rows), 4)
        for r in rows:
            self.assertAlmostEqual(float(r["area mm² plant"]), float(r["area px plant"]) * 0.01, places=3)
            self.assertAlmostEqual(float(r["mm_per_px"]), 0.1)
            self.assertEqual(r["scale_source"], "entry scale (Review tab)")
        run = json.loads((out / "run.json").read_text())
        self.assertTrue(run["scale"]["used"])
        self.assertAlmostEqual(run["scale"]["mm_per_px"], 0.1)
        self.assertEqual(run["scale"]["sources"], ["entry scale (Review tab)"])
        self.assertNotIn("reason", run["scale"])
        res = json.loads((out / "results.json").read_text())
        p0 = res["pictures"][0]
        self.assertAlmostEqual(p0["class_areas_mm2"]["plant"], p0["result"]["class_areas"]["plant"] * 0.01, places=4)
        self.assertEqual(self.runs()["green@1.0"]["scale_check"]["state"], "current")
        self.set_scale(32.0)                                      # the scale changed after the run
        chk = self.runs()["green@1.0"]["scale_check"]
        self.assertEqual(chk["state"], "older")
        self.assertEqual(chk["message"], "Made with an older scale; run again to update.")

    def test_no_scale_leaves_the_mm2_empty_and_says_why(self):
        out = analysis.run(self.ds, self.green, {"source": "photos", "skip_dark": False})
        rows = read_csv(out / "results.csv")
        self.assertIn("area mm² plant", rows[0])
        self.assertTrue(all(r["area mm² plant"] == "" and r["mm_per_px"] == "" for r in rows))
        run = json.loads((out / "run.json").read_text())
        self.assertFalse(run["scale"]["used"])
        self.assertEqual(run["scale"]["reason"], "No scale for these pictures: set one on the Review tab.")
        self.set_scale()
        self.assertEqual(self.runs()["green@1.0"]["scale_check"]["state"], "new")

    def test_instances_get_area_mm2_and_crops_take_an_add_on_scale(self):
        out = np.zeros((1, 5, 20), np.float32)
        out[0, :4, 0] = [32, 32, 20, 10]                           # a 20 x 10 box in a 64 x 64 input
        out[0, 4, 0] = 0.9
        det = write_model(self.root / "det", tiny.constant_outputs("images", [1, 3, 64, 64], {"output0": out}),
                          {"schema": 1, "id": "det", "name": "Det", "version": "1", "reader": "yolo-detect",
                           "input": {"resize": "resize"}, "classes": ["leaf"], "licence": "MIT", "authors": ["t"]})
        registry.add(det)
        model = registry.load("det@1")
        crops = self.cam / "_analysis" / "pots" / "crops"
        crops.mkdir(parents=True)
        cv2.imwrite(str(crops / "A1.png"), np.zeros((128, 128, 3), np.uint8))   # resized 2x for the model
        # the app gives crops no scale
        o = analysis.run(self.ds, model, {"source": "folder", "folder": "_analysis/pots/crops"})
        inst = read_csv(o / "instances.csv")
        self.assertEqual(inst[0]["area_px"], "800")                # areas are in the crop's own pixels
        self.assertEqual(inst[0]["area_mm2"], "")
        self.assertIn("crops", json.loads((o / "run.json").read_text())["scale"]["reason"])
        # an add-on that made them does
        scale.register_provider("pots-test", lambda e, p: {"mm_per_px": 0.5, "source": "pot crops"} if "crops" in p.as_posix() else None)
        self.addCleanup(scale.unregister_provider, "pots-test")
        o = analysis.run(self.ds, model, {"source": "folder", "folder": "_analysis/pots/crops"})
        inst = read_csv(o / "instances.csv")
        self.assertAlmostEqual(float(inst[0]["area_mm2"]), 800 * 0.25)
        self.assertEqual(read_csv(o / "results.csv")[0]["scale_source"], "pot crops")

    def test_pictures_in_a_folder_take_the_time_of_their_photo(self):
        recs = self.ds.records
        crops = self.cam / "_analysis" / "crops"
        (crops / "A1").mkdir(parents=True)
        (crops / "B1").mkdir(parents=True)
        stem1 = Path(recs[1]["rel"]).stem
        cv2.imwrite(str(crops / "A1" / f"{stem1}.png"), green_sample())          # the photo's own name
        cv2.imwrite(str(crops / "A1" / f"{Path(recs[2]['rel']).stem}_A1.png"), green_sample())   # ...followed by more
        cv2.imwrite(str(crops / "B1" / "frame_0004.png"), green_sample())         # photo 4, as the Review tab counts
        cv2.imwrite(str(crops / "B1" / "pot.png"), green_sample())                # nothing to go by
        items = {Path(i["rel"]).name: i for i in analysis.plan(self.ds, "folder", "_analysis/crops")}
        self.assertEqual((items[f"{stem1}.png"]["time"], items[f"{stem1}.png"]["time_from"]), (recs[1]["local"], "photo"))
        self.assertEqual(items[f"{stem1}.png"]["t"], recs[1]["t"])
        self.assertEqual(items[f"{Path(recs[2]['rel']).stem}_A1.png"]["time"], recs[2]["local"])
        self.assertEqual((items["frame_0004.png"]["time"], items["frame_0004.png"]["time_from"]), (recs[3]["local"], "frame 4"))
        self.assertEqual((items["pot.png"]["time"], items["pot.png"]["t"]), ("", None))
        self.assertNotIn("time_from", items["pot.png"])
        # numbered from 0: picture 0 is the first photo
        zero = self.cam / "_analysis" / "zero"
        zero.mkdir(parents=True)
        for k in (0, 1):
            cv2.imwrite(str(zero / f"{k}.png"), green_sample())
        items = {Path(i["rel"]).name: i for i in analysis.plan(self.ds, "folder", "_analysis/zero")}
        self.assertEqual((items["0.png"]["time"], items["1.png"]["time"]), (recs[0]["local"], recs[1]["local"]))
        # a frame number past the last photo: no time
        cv2.imwrite(str(zero / "99.png"), green_sample())
        items = {Path(i["rel"]).name: i for i in analysis.plan(self.ds, "folder", "_analysis/zero")}
        self.assertEqual(items["99.png"]["time"], "")
        # the run keeps where each time came from
        o = analysis.run(self.ds, self.green, {"source": "folder", "folder": "_analysis/crops"})
        pics = {Path(p["rel"]).name: p for p in json.loads((o / "results.json").read_text())["pictures"]}
        self.assertEqual(pics["frame_0004.png"]["time_from"], "frame 4")
        self.assertNotIn("time_from", pics["pot.png"])


if __name__ == "__main__":
    unittest.main()
