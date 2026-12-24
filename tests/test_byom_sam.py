"""SAM (Segment Anything) as a model a person brings: desktop/trellis_byom/sam.py and web_sam.py.

    python -m unittest tests.test_byom_sam

No real SAM weights are used (none are kept in this repository and none are downloaded): the
encoder and decoder are tiny ONNX graphs with the official segment-anything export's interface,
written at run time by tests/onnx_tiny.py. The decoder's mask is a disc around the first point,
so where the outline lands says whether the points went to the model and came back right.
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

from _optional import require_modules  # noqa: E402

require_modules("numpy", "cv2")

import cv2  # noqa: E402

import make_synthetic  # noqa: E402
import onnx_tiny as tiny  # noqa: E402
from trellis_byom import registry, runtime, sam, schema  # noqa: E402

try:
    import onnxruntime  # noqa: F401
    HAVE_ORT = True
except ImportError:
    HAVE_ORT = False
needs_ort = unittest.skipUnless(HAVE_ORT, "onnxruntime is not installed")

SIZE = 64          # the stand-in encoder's "1024"
RADIUS = 8.0       # the decoder's disc, in pixels of the SIZE x SIZE input
META = {"schema": 1, "id": "tiny-sam", "name": "Tiny SAM", "version": "1.0", "reader": "sam",
        "task": "prompted-segmentation", "input": {"size": SIZE}, "classes": ["leaf"], "licence": "Apache-2.0",
        "authors": ["tests"]}


def sample(w=120, h=90) -> np.ndarray:
    img = np.full((h, w, 3), 70, np.uint8)
    cv2.circle(img, (w // 2, h // 2), min(w, h) // 4, (40, 170, 50), -1)
    return img


def write_sam(folder: Path, meta=None, orig_size=False, masks=1, encoder=None, decoder=None, picture=True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "encoder.onnx").write_bytes(encoder or tiny.sam_encoder(SIZE))
    (folder / "decoder.onnx").write_bytes(decoder or tiny.sam_decoder(SIZE, RADIUS, orig_size=orig_size, masks=masks))
    (folder / "model.json").write_text(json.dumps(meta or META), encoding="utf-8")
    if picture:
        cv2.imwrite(str(folder / "sample.jpg"), sample())
    return folder


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"TRELLIS_APP_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(runtime.forget_sessions)
        self.addCleanup(sam.forget)

    def open(self, folder):
        model, rep = runtime.open_folder(folder)
        self.assertIsNotNone(model, rep.problems)
        self.assertTrue(runtime.load_session(model, rep), rep.problems)
        return model


# -- the maths, without a model ----------------------------------------------------------------------

class GeometryTest(unittest.TestCase):
    INP = {"size": 64, "channels": "RGB", "scale": "0-255", "mean": sam.SAM_MEAN_255, "std": sam.SAM_STD_255,
           "layout": "NCHW", "elem": "float32"}

    def test_the_longest_side_becomes_the_size_as_segment_anything_does_it(self):
        self.assertEqual(sam.resized_shape(1600, 1200, 1024), (1024, 768))
        self.assertEqual(sam.resized_shape(1200, 1600, 1024), (768, 1024))
        self.assertEqual(sam.resized_shape(333, 250, 1024), (1024, 769))      # int(768.8 + 0.5)
        self.assertEqual(sam.resized_shape(120, 90, 64), (64, 48))

    def test_the_picture_is_normalised_then_padded_with_zeros(self):
        img = np.zeros((90, 120, 3), np.uint8)
        img[:] = (10, 100, 200)                                              # BGR
        x, rw, rh = sam.prepare(img, self.INP)
        self.assertEqual((rw, rh), (64, 48))
        self.assertEqual(x.shape, (1, 3, 64, 64))
        self.assertEqual(x.dtype, np.float32)
        want = [(200 - 123.675) / 58.395, (100 - 116.28) / 57.12, (10 - 103.53) / 57.375]   # RGB
        for c in range(3):
            self.assertAlmostEqual(float(x[0, c, 10, 10]), want[c], places=4)
            self.assertAlmostEqual(float(x[0, c, 47, 63]), want[c], places=4)
        self.assertTrue((x[0, :, 48:, :] == 0).all())                         # the bottom is padding
        same_in_0_1 = dict(self.INP, scale="0-1", mean=sam.IMAGENET_MEAN, std=sam.IMAGENET_STD)
        x1, _, _ = sam.prepare(img, same_in_0_1)
        self.assertTrue(np.allclose(x, x1, atol=2e-3))                        # SAM's mean/std are ImageNet's x 255

    def test_other_layouts_and_a_graph_that_normalises_itself(self):
        img = np.full((40, 20, 3), 7, np.uint8)
        x, rw, rh = sam.prepare(img, dict(self.INP, layout="HWC", elem="uint8", mean=None, std=None))
        self.assertEqual((x.shape, x.dtype, rw, rh), ((64, 64, 3), np.uint8, 32, 64))
        self.assertEqual(int(x[0, 0, 0]), 7)
        self.assertEqual(int(x[0, 40, 0]), 0)
        x, _, _ = sam.prepare(img, dict(self.INP, layout="NHWC"))
        self.assertEqual(x.shape, (1, 64, 64, 3))

    def test_points_and_boxes_go_to_input_pixels_and_back(self):
        emb = sam.Embedding({}, 1600, 1200, 1024, 768, 1024)
        self.assertEqual(emb.to_input(800, 600), (512.0, 384.0))
        self.assertEqual(emb.to_picture(512, 384), (800.0, 600.0))
        model = mock.Mock(meta={"point_space": "input"})
        coords, labels = sam.prompt(model, emb, [(800, 600, 1), (100, 50, 0)], None)
        self.assertEqual(coords.tolist(), [[512, 384], [64, 32], [0, 0]])    # with a padding point
        self.assertEqual(labels.tolist(), [1, 0, -1])
        coords, labels = sam.prompt(model, emb, [], (100, 50, 900, 650))
        self.assertEqual(coords.tolist(), [[64, 32], [576, 416]])
        self.assertEqual(labels.tolist(), [2, 3])                            # a box: two corners, no padding
        model.meta["point_space"] = "picture"
        coords, _ = sam.prompt(model, emb, [(800, 600, 1)], None)
        self.assertEqual(coords.tolist()[0], [800, 600])

    def test_points_and_boxes_are_checked(self):
        self.assertEqual(sam.clean_points([[5, 6], [500, -3, 0]], 100, 80), [(5.0, 6.0, 1), (100.0, 0.0, 0)])
        self.assertEqual(sam.clean_points([{"x": 1, "y": 2, "label": 0}], 10, 10), [(1.0, 2.0, 0)])
        for bad in ("x", [[1]], [[1, 2, 5]], [[float("nan"), 1]], [[True, 1]], [[1, 2]] * 40):
            with self.assertRaises(ValueError):
                sam.clean_points(bad, 100, 100)
        self.assertEqual(sam.clean_box([90, 70, 10, 5], 100, 80), (10, 5, 90, 70))
        for bad in ([1, 2, 3], [0, 0, 0.5, 0.5], ["a", 1, 2, 3]):
            with self.assertRaises(ValueError):
                sam.clean_box(bad, 100, 100)

    def test_which_of_four_masks(self):
        s = np.array([0.5, 0.9, 0.6, 0.7])
        self.assertEqual(sam.pick(s, 4, 2), 1)      # one click (+ padding): the best of the three
        self.assertEqual(sam.pick(s, 4, 3), 0)      # two clicks: the single-mask output
        self.assertEqual(sam.pick(np.array([0.2, 0.8]), 2, 2), 1)
        self.assertEqual(sam.pick(None, 3, 2), 0)

    def test_a_low_resolution_mask_is_cut_to_the_picture(self):
        emb = sam.Embedding({}, 120, 90, 64, 48, 64)
        m = np.full((16, 16), -1.0, np.float32)
        m[:12, :] = 1.0                        # the 48 of 64 input rows that are the picture: inside
        up = sam.to_picture(m, emb)
        self.assertEqual(up.shape, (90, 120))
        self.assertTrue((up > 0).mean() > 0.97)


# -- model.json and the folder -------------------------------------------------------------------------

@needs_ort
class FolderTest(Base):
    def test_a_sam_folder_is_read_with_its_defaults(self):
        folder = write_sam(self.root / "m")
        self.assertTrue(sam.is_sam_folder(folder))
        model, rep = runtime.open_folder(folder)
        self.assertEqual(rep.problems, [])
        self.assertIsInstance(model, sam.SamModel)
        m = rep.meta
        self.assertEqual((m["reader"], m["task"], m["run_on"], m["classes"]), ("sam", "prompted-segmentation", "crops", ["leaf"]))
        self.assertEqual(m["input"]["mean"], sam.SAM_MEAN_255)
        self.assertEqual(m["input"]["scale"], "0-255")
        self.assertEqual(m["roles"]["coords"], "point_coords")
        self.assertEqual(m["roles"]["orig_size"], "orig_im_size")
        self.assertEqual(len(rep.sha256), 64)
        self.assertEqual(set(rep.onnx), {"encoder", "decoder"})

    def test_what_is_wrong_is_said(self):
        bad = dict(META, input={"size": 1024}, task="detection", classes=["a", "b"])
        _m, rep = runtime.open_folder(write_sam(self.root / "b", bad))
        text = " ".join(rep.problems)
        self.assertIn("encoder takes 64×64", text)
        self.assertIn('"task"', text)
        self.assertIn('"classes"', text)
        folder = self.root / "half"
        write_sam(folder)
        (folder / "decoder.onnx").unlink()
        _m, rep = runtime.open_folder(folder)
        self.assertTrue(any("no decoder.onnx" in p for p in rep.problems))

    def test_sam_2_is_refused_in_a_plain_sentence(self):
        _m, rep = runtime.open_folder(write_sam(self.root / "s2", dict(META, reader="sam2")))
        self.assertTrue(any("SAM 2" in p and "not support it yet" in p for p in rep.problems), rep.problems)
        dec = tiny.sam_decoder(SIZE, RADIUS, extra_input="high_res_feats_0")
        _m, rep = runtime.open_folder(write_sam(self.root / "s2b", decoder=dec))
        self.assertTrue(any("SAM 2" in p for p in rep.problems), rep.problems)

    def test_both_files_get_the_safety_checks(self):
        _m, rep = runtime.open_folder(write_sam(self.root / "c", encoder=tiny.sam_encoder(SIZE, domain="evil.ops")))
        self.assertTrue(any(p.startswith("encoder.onnx:") and "custom operators" in p for p in rep.problems), rep.problems)
        dec = tiny.sam_decoder(SIZE, RADIUS, extra_input="mystery")
        _m, rep = runtime.open_folder(write_sam(self.root / "d", decoder=dec))
        self.assertTrue(any("'mystery'" in p for p in rep.problems), rep.problems)
        folder = write_sam(self.root / "e")
        with mock.patch.dict(os.environ, {"TRELLIS_BYOM_MAX_GB": "0.000001"}):
            _m, rep = runtime.open_folder(folder)
        self.assertTrue(any("GB" in p for p in rep.problems))

    def test_a_model_onnx_that_says_sam_is_told_what_is_needed(self):
        _m, P, _W, _G = schema.validate(dict(META))
        self.assertTrue(any("encoder.onnx and decoder.onnx" in p for p in P))


# -- running it ----------------------------------------------------------------------------------------

@needs_ort
class RunTest(Base):
    def check_disc(self, out, cx, cy, r_px):
        self.assertTrue(out["polygon"])
        pts = np.asarray(out["polygon"], np.float64)
        self.assertAlmostEqual(pts[:, 0].mean(), cx, delta=2.5)
        self.assertAlmostEqual(pts[:, 1].mean(), cy, delta=2.5)
        self.assertAlmostEqual(out["area_px"], math.pi * r_px ** 2, delta=0.12 * math.pi * r_px ** 2)
        self.assertEqual(out["mask"].shape, (90, 120))

    def test_a_click_gives_the_outline_around_it_in_picture_pixels(self):
        for orig in (False, True):
            with self.subTest(orig_im_size=orig):
                model = self.open(write_sam(self.root / f"m{orig}", orig_size=orig))
                emb = sam.embed(model, sample())
                self.assertEqual((emb.width, emb.height, emb.rw, emb.rh), (120, 90, 64, 48))
                r_px = RADIUS * 120 / 64
                self.check_disc(sam.segment(model, emb, points=[(30, 40, 1)]), 30, 40, r_px)
                self.check_disc(sam.segment(model, emb, points=[(90, 60, 1), (10, 10, 0)]), 90, 60, r_px)
                out = sam.segment(model, emb, box=[80, 50, 110, 80])   # the stand-in's disc: round the first corner
                self.check_disc(out, 80, 50, r_px)
                with self.assertRaises(ValueError):
                    sam.segment(model, emb)
                runtime.forget_sessions()

    def test_the_best_of_four_masks_is_taken(self):
        model = self.open(write_sam(self.root / "four", masks=4))
        emb = sam.embed(model, sample())
        one = sam.segment(model, emb, points=[(60, 45, 1)])
        self.assertEqual((one["mask_index"], one["score"]), (1, 0.9))       # radius x 1
        two = sam.segment(model, emb, points=[(60, 45, 1), (62, 46, 1)])
        self.assertEqual(two["mask_index"], 0)                             # radius x 0.5
        self.assertLess(two["area_px"], one["area_px"] / 3)

    def test_sam_hq_style_extra_embeddings_are_passed_through(self):
        enc = tiny.sam_encoder(SIZE, extra_output="interm_embeddings")
        dec = tiny.sam_decoder(SIZE, RADIUS, extra_input="interm_embeddings")
        model = self.open(write_sam(self.root / "hq", encoder=enc, decoder=dec))
        self.assertEqual(model.meta["roles"]["passthrough"], ["interm_embeddings"])
        self.assertTrue(sam.segment(model, sam.embed(model, sample()), points=[(60, 45, 1)])["polygon"])

    def test_the_check_of_my_models_gets_instances_with_an_outline(self):
        model = self.open(write_sam(self.root / "m"))
        res = model.run(sample()).to_dict()
        self.assertEqual(res["kind"], "instances")
        self.assertEqual(res["counts"], {"leaf": 1})
        self.assertGreater(len(res["instances"][0]["polygon"]), 4)
        self.assertTrue(res["notes"])

    def test_embeddings_are_cached_per_file_and_date(self):
        model = self.open(write_sam(self.root / "m"))
        pic = self.root / "pic.png"
        cv2.imwrite(str(pic), sample())
        calls = []
        real = sam.prepare
        with mock.patch.object(sam, "prepare", side_effect=lambda *a: calls.append(1) or real(*a)):
            a = sam.embed_file(model, pic)
            b = sam.embed_file(model, pic)
            self.assertEqual((a.cached, b.cached, len(calls)), (False, True, 1))
            st = pic.stat()
            os.utime(pic, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))      # the file changed
            self.assertFalse(sam.embed_file(model, pic).cached)
            self.assertEqual(len(calls), 2)
            for i in range(sam.MAX_CACHED + 1):                                       # a few at most
                p = self.root / f"p{i}.png"
                cv2.imwrite(str(p), sample())
                sam.embed_file(model, p)
            self.assertLessEqual(len(sam._CACHE), sam.MAX_CACHED)
            self.assertFalse(sam.embed_file(model, pic).cached)                      # the oldest went

    def test_added_listed_and_checked_like_the_other_models(self):
        entry = registry.add(write_sam(self.root / "m"))
        self.assertEqual(entry["key"], "tiny-sam@1.0")
        self.assertTrue(entry["ok"], entry["problems"])
        dest = registry.root() / "tiny-sam@1.0"
        self.assertEqual(sorted(p.name for p in dest.iterdir() if not p.name.startswith(".")),
                         ["decoder.onnx", "encoder.onnx", "model.json", "sample.jpg"])
        self.assertEqual([e["key"] for e in registry.list(task="prompted-segmentation")], ["tiny-sam@1.0"])
        self.assertEqual(registry.list(task="instance-segmentation"), [])
        chk = registry.check("tiny-sam@1.0")
        self.assertTrue(chk["report"]["ok"], chk["report"]["problems"])
        self.assertEqual(chk["result"]["counts"], {"leaf": 1})
        self.assertIsInstance(registry.load("tiny-sam"), sam.SamModel)
        (dest / "decoder.onnx").write_bytes(tiny.sam_decoder(SIZE, RADIUS * 2))
        chk = registry.check("tiny-sam@1.0")
        self.assertTrue(any("changed since the model was added" in p for p in chk["report"]["problems"]))


# -- the routes ----------------------------------------------------------------------------------------

@needs_ort
class RouteTest(Base):
    def setUp(self):
        super().setUp()
        from trellis_dashboard.app import create_app
        self.lib = self.root / "library"
        self.cam = self.lib / "camA"
        make_synthetic.generate(self.cam, 4, (160, 90), dark=0, seed=3)
        crops = self.cam / "_analysis" / "pots" / "crops" / "A1"
        crops.mkdir(parents=True)
        cv2.imwrite(str(crops / "pot_A1.jpg"), sample())
        (self.cam / ".hidden").mkdir()
        cv2.imwrite(str(self.cam / ".hidden" / "x.jpg"), sample())
        (self.cam / "notes.txt").write_text("not a picture")
        cv2.imwrite(str(self.root / "outside.jpg"), sample())
        self.app = create_app(self.lib, warm=False)
        self.app.testing = True
        self.addCleanup(self.app.config["LIBRARY"].stop)
        self.c = self.app.test_client()
        self.ds = self.c.get("/api/library").get_json()["datasets"][0]["id"]
        registry.add(write_sam(self.root / "m"))
        self.pic = "_analysis/pots/crops/A1/pot_A1.jpg"

    def post(self, url, **data):
        return self.c.post(url, json=data)

    def test_list_embed_and_segment(self):
        r = self.c.get("/api/my-models?task=prompted-segmentation").get_json()
        self.assertEqual([m["key"] for m in r["models"]], ["tiny-sam@1.0"])
        r = self.post("/api/my-models/sam/embed", model="tiny-sam@1.0", ds=self.ds, picture=self.pic)
        self.assertEqual(r.status_code, 200, r.get_json())
        d = r.get_json()
        self.assertEqual((d["width"], d["height"], d["cached"], d["model"]["key"]), (120, 90, False, "tiny-sam@1.0"))
        t0 = time.perf_counter()
        r = self.post("/api/my-models/sam/segment", model="tiny-sam", ds="ds:" + self.ds, picture=self.pic,
                      points=[[40, 30, 1]])
        self.assertLess(time.perf_counter() - t0, 1.0)
        d = r.get_json()
        self.assertEqual(r.status_code, 200, d)
        self.assertNotIn("mask", d)
        self.assertEqual(d["embed_ms"], 0)                     # the embedding of /embed was used
        pts = np.asarray(d["polygon"])
        self.assertAlmostEqual(pts[:, 0].mean(), 40, delta=2.5)
        self.assertGreater(d["area_px"], 100)
        r = self.post("/api/my-models/sam/segment", model="tiny-sam@1.0", ds=self.ds, picture=self.pic, box=[50, 40, 90, 80])
        self.assertEqual(r.status_code, 200, r.get_json())

    def test_pictures_outside_an_entry_are_refused(self):
        for pic, code in (("../outside.jpg", 400), (str(self.root / "outside.jpg"), 400), (".hidden/x.jpg", 400),
                          ("notes.txt", 400), ("nothere.jpg", 404), ("", 400), (None, 400)):
            with self.subTest(picture=pic):
                r = self.post("/api/my-models/sam/embed", model="tiny-sam@1.0", ds=self.ds, picture=pic)
                self.assertEqual(r.status_code, code, r.get_json())
                self.assertIn("error", r.get_json())
        link = self.cam / "link.jpg"
        try:
            link.symlink_to(self.root / "outside.jpg")
        except OSError:
            pass
        else:
            r = self.post("/api/my-models/sam/embed", model="tiny-sam@1.0", ds=self.ds, picture="link.jpg")
            self.assertEqual(r.status_code, 400)
        self.assertEqual(self.post("/api/my-models/sam/embed", model="tiny-sam@1.0", ds="0123456789", picture=self.pic).status_code, 404)
        self.assertEqual(self.post("/api/my-models/sam/embed", model="tiny-sam@1.0", ds="../x", picture=self.pic).status_code, 400)

    def test_wrong_models_prompts_and_origins_are_refused(self):
        self.assertEqual(self.post("/api/my-models/sam/embed", model="nope@1", ds=self.ds, picture=self.pic).status_code, 404)
        green = self.root / "green"
        green.mkdir()
        (green / "model.onnx").write_bytes(tiny.channel_classifier(32))
        (green / "model.json").write_text(json.dumps({"schema": 1, "id": "cls", "name": "C", "version": "1", "reader": "classify",
                                                      "classes": ["r", "g", "b"], "licence": "MIT", "authors": ["t"]}))
        registry.add(green)
        r = self.post("/api/my-models/sam/embed", model="cls@1", ds=self.ds, picture=self.pic)
        self.assertEqual(r.status_code, 400)
        self.assertIn("not a SAM model", r.get_json()["error"])
        for bad in ({"points": [[1, 2, 7]]}, {"points": "x"}, {}, {"box": [1, 2]}):
            r = self.post("/api/my-models/sam/segment", model="tiny-sam@1.0", ds=self.ds, picture=self.pic, **bad)
            self.assertEqual(r.status_code, 400, bad)
        r = self.c.post("/api/my-models/sam/segment", json={"model": "tiny-sam@1.0", "ds": self.ds, "picture": self.pic,
                                                            "points": [[1, 1, 1]]}, headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        r = self.c.post("/api/my-models/sam/segment", data="model=tiny-sam", content_type="application/x-www-form-urlencoded")
        self.assertEqual(r.status_code, 415)

    def test_the_my_models_check_flow_takes_a_sam_folder(self):
        folder = write_sam(self.root / "m2", dict(META, version="2.0"))
        r = self.post("/api/my-models/check", path=str(folder))
        d = r.get_json()
        self.assertEqual(r.status_code, 200, d)
        self.assertTrue(d["report"]["ok"], d["report"]["problems"])
        r = self.post(f"/api/my-models/check/{d['token']}/run", photo="sample")
        res = r.get_json()
        self.assertEqual(r.status_code, 200, res)
        self.assertEqual(res["result"]["counts"], {"leaf": 1})
        self.assertTrue(res["result"]["instances"][0]["polygon"])
        r = self.post(f"/api/my-models/check/{d['token']}/add")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["model"]["task"], "prompted-segmentation")


if __name__ == "__main__":
    unittest.main()
