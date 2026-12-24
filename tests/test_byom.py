"""Tests for "bring your own model" (desktop/trellis_byom); run from the repo root:

    .venv/bin/python -m unittest tests.test_byom

No model files are kept in the repository: the ONNX models here are written at run time by
tests/onnx_tiny.py (a few nodes each) and run by onnxruntime when it is installed.
"""
from __future__ import annotations

import io
import itertools
import json
import os
import stat
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

from _optional import require_modules  # noqa: E402

require_modules("cv2", "flask", "trellis_byom.readers")

import cv2  # noqa: E402

import make_synthetic  # noqa: E402
import onnx_tiny as tiny  # noqa: E402
from trellis_byom import analysis, archive, cli, onnxfile, readers, registry, runtime, schema  # noqa: E402

try:
    import onnxruntime  # noqa: F401
    HAVE_ORT = True
except ImportError:
    HAVE_ORT = False
needs_ort = unittest.skipUnless(HAVE_ORT, "onnxruntime is not installed")


def meta_for(reader, classes, **extra):
    raw = {"schema": 1, "id": "t", "name": "T", "version": "1", "reader": reader, "classes": classes,
           "input": {"size": [64, 64]} if reader != "maskrcnn" else {}, "licence": "MIT", "authors": ["x"]}
    raw.update(extra)
    m, P, _W, _G = schema.validate(raw)
    assert not P, P
    return m


def write_model(folder: Path, onnx: bytes, meta: dict, sample=None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.onnx").write_bytes(onnx)
    (folder / "model.json").write_text(json.dumps(meta), encoding="utf-8")
    if sample is not None:
        cv2.imwrite(str(folder / "sample.jpg"), sample)
    return folder


def green_sample():
    img = np.full((120, 160, 3), 60, np.uint8)
    cv2.circle(img, (50, 60), 25, (40, 180, 50), -1)       # BGR: green
    cv2.rectangle(img, (100, 20), (140, 50), (40, 170, 40), -1)
    return img


GREEN_META = {"schema": 1, "id": "green", "name": "Green", "version": "1.0", "reader": "segmentation",
              "classes": ["background", "plant"], "input": {"resize": "keep", "max_side": 512, "multiple_of": 8},
              "licence": "MIT", "authors": ["tests"]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"TRELLIS_APP_HOME": str(self.root / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(runtime.forget_sessions)


# -- model.json -------------------------------------------------------------------------------------

class SchemaTest(unittest.TestCase):
    def test_a_good_description_gets_its_defaults(self):
        m, P, W, G = schema.validate({"schema": 1, "id": "leaf-outline", "name": "Leaf outlines", "version": "1.0",
                                      "reader": "yolo-segment", "classes": ["leaf"], "input": {"size": [640, 640]},
                                      "licence": "MIT", "authors": ["A. Person"]})
        self.assertEqual(P, [])
        self.assertEqual(W, [])
        self.assertEqual(m["task"], "instance-segmentation")
        self.assertEqual(m["input"]["resize"], "letterbox")
        self.assertEqual(m["input"]["pad_value"], 114)
        self.assertEqual(m["thresholds"], {"score": 0.25, "mask": 0.5, "nms_iou": 0.7, "max_detections": 300, "min_area_px": 0})
        self.assertEqual(m["run_on"], "photos")

    def test_each_problem_is_a_sentence(self):
        _m, P, W, _G = schema.validate({"id": "Bad Id", "version": "", "reader": "yolo", "classes": ["a", "a"],
                                        "input": {"channels": "RGBA", "scale": 255, "size": [5, 5]},
                                        "thresholds": {"score": 2}, "run_on": "everything", "colour": 1})
        text = " ".join(P)
        for bit in ('"schema": 1', '"id"', '"name" is missing', '"version"', '"reader" is "yolo"', '"input.channels"',
                    '"input.scale"', 'input.size"', '"thresholds.score"', '"run_on"'):
            self.assertIn(bit, text)
        self.assertTrue(all(p.endswith(".") for p in P))
        self.assertTrue(any("'colour'" in w for w in W))           # unknown fields: a warning, not a stop
        self.assertTrue(any("licence" in w for w in W))

    def test_sam_needs_its_two_files(self):    # a SAM folder is read by sam.py (tests/test_byom_sam.py)
        _m, P, _W, _G = schema.validate({"schema": 1, "id": "s", "name": "S", "version": "1", "reader": "sam", "classes": ["x"]})
        self.assertTrue(any("encoder.onnx and decoder.onnx" in p for p in P))

    def test_what_the_onnx_file_says_fills_the_gaps(self):
        info = onnxfile.OnnxInfo(ir_version=8, producer="pytorch",
                                 inputs=[onnxfile.Tensor("images", "float32", [1, 3, 640, 480])],
                                 outputs=[onnxfile.Tensor("output0", "float32", [1, 6, 6300])],
                                 metadata={"names": "{0: 'leaf', 1: 'flower'}", "task": "detect", "author": "Ultralytics"})
        m, P, _W, G = schema.validate({"schema": 1, "id": "y", "name": "Y", "version": "1"}, info)
        self.assertEqual(P, [])
        self.assertEqual(m["reader"], "yolo-detect")
        self.assertEqual(m["classes"], ["leaf", "flower"])
        self.assertEqual(m["input"]["size"], [480, 640])             # [width, height]
        self.assertEqual(len(G), 3)
        _m, P, _W, _G = schema.validate({"schema": 1, "id": "y", "name": "Y", "version": "1", "classes": ["a"],
                                         "input": {"size": [320, 320]}}, info)
        self.assertTrue(any("takes 480×640" in p for p in P))

    def test_the_reader_is_guessed_from_the_outputs(self):
        T = onnxfile.Tensor
        cases = [([T("o", "f", [1, 5])], "classify"), ([T("o", "f", [1, 3, 64, 64])], "segmentation"),
                 ([T("o", "f", [1, 84, 8400])], "yolo-detect"),
                 ([T("output0", "f", [1, 116, 8400]), T("output1", "f", [1, 32, 160, 160])], "yolo-segment"),
                 ([T("boxes", "f", ["n", 4]), T("labels", "i", ["n"]), T("scores", "f", ["n"]), T("masks", "f", ["n", 1, "h", "w"])], "maskrcnn")]
        for outs, want in cases:
            got, why = schema.guess_reader(onnxfile.OnnxInfo(outputs=outs))
            self.assertEqual(got, want, why)


# -- readers, on numbers alone ------------------------------------------------------------------------

class ReaderTest(unittest.TestCase):
    def test_letterbox_maths_matches_ultralytics_and_goes_back(self):
        nw, nh, left, top, r = readers.letterbox_geometry(1920, 1080, 640, 640)
        self.assertEqual((nw, nh, left, top), (640, 360, 0, 140))
        x, t = readers.prepare(np.zeros((1080, 1920, 3), np.uint8), {"size": [640, 640], "resize": "letterbox", "pad_value": 114})
        self.assertEqual(x.shape, (1, 3, 640, 640))
        self.assertAlmostEqual(float(x[0, 0, 0, 0]), 114 / 255, places=5)     # the padding
        self.assertAlmostEqual(float(x[0, 0, 320, 320]), 0.0)
        b = t.boxes_to_image(np.array([[0, 140, 640, 500]]))
        np.testing.assert_allclose(b[0], [0, 0, 1920, 1080])
        x, t = readers.prepare(np.zeros((100, 50, 3), np.uint8), {"size": [64, 64], "resize": "pad"})
        self.assertEqual((t.px, t.py, t.sx), (0, 0, 0.64))
        x, t = readers.prepare(np.zeros((90, 200, 3), np.uint8), {"resize": "keep", "max_side": 100, "multiple_of": 32}, batch=False)
        self.assertEqual(x.shape, (3, 64, 128))
        self.assertAlmostEqual(t.sx, 0.5)

    def test_channels_scale_mean_and_layout(self):
        img = np.zeros((4, 4, 3), np.uint8)
        img[..., 2] = 255                                   # BGR: red
        x, _ = readers.prepare(img, {"size": [4, 4], "resize": "resize", "channels": "RGB", "scale": "0-1"})
        self.assertEqual(float(x[0, 0].mean()), 1.0)
        x, _ = readers.prepare(img, {"size": [4, 4], "resize": "resize", "channels": "BGR", "scale": "0-255", "layout": "NHWC"})
        self.assertEqual(x.shape, (1, 4, 4, 3))
        self.assertEqual(float(x[0, ..., 2].mean()), 255.0)
        x, _ = readers.prepare(img, {"size": [4, 4], "resize": "resize", "mean": [0.5, 0.5, 0.5], "std": [0.5, 0.5, 0.5]})
        self.assertAlmostEqual(float(x[0, 0].mean()), 1.0)
        self.assertAlmostEqual(float(x[0, 1].mean()), -1.0)

    def test_nms_keeps_the_best_box_of_each_class(self):
        boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [0, 0, 10, 10], [50, 50, 60, 60]], float)
        scores = np.array([0.9, 0.8, 0.7, 0.6])
        self.assertEqual(readers.nms(boxes, scores, 0.5).tolist(), [0, 3])
        self.assertEqual(readers.nms(boxes, scores, 0.5, classes=np.array([0, 0, 1, 0])).tolist(), [0, 2, 3])
        self.assertEqual(readers.nms(boxes, scores, 0.5, max_det=1).tolist(), [0])

    def _yolo_out(self, transposed=False):
        out = np.zeros((1, 6, 10), np.float32)
        out[0, :4, 0] = [100, 200, 40, 20]
        out[0, 4, 0] = 0.9                                    # leaf
        out[0, :4, 1] = [101, 201, 40, 20]
        out[0, 4, 1] = 0.6                                    # the same leaf again: NMS
        out[0, :4, 2] = [300, 300, 50, 50]
        out[0, 5, 2] = 0.5                                    # flower
        out[0, :4, 3] = [10, 10, 5, 5]
        out[0, 5, 3] = 0.1                                    # below the score threshold
        return out.transpose(0, 2, 1) if transposed else out

    def test_yolo_detect_in_both_layouts(self):
        meta = meta_for("yolo-detect", ["leaf", "flower"], input={"size": [640, 640]})
        _x, t = readers.prepare(np.zeros((360, 640, 3), np.uint8), meta["input"])     # letterbox: 140 px top pad
        for tr in (False, True):
            res = readers.decode("yolo-detect", [self._yolo_out(tr)], ["output0"], t, meta)
            self.assertEqual(res.counts, {"leaf": 1, "flower": 1})
            leaf = res.instances[0]
            self.assertEqual(leaf.class_name, "leaf")
            np.testing.assert_allclose(leaf.box, [80, 50, 120, 70], atol=0.01)
            self.assertEqual(leaf.area_px, 800)
            self.assertEqual(len(leaf.polygon), 4)
        with self.assertRaisesRegex(ValueError, "check \"classes\""):
            readers.decode("yolo-detect", [self._yolo_out()], ["o"], t, meta_for("yolo-detect", ["a", "b", "c"], input={"size": [640, 640]}))

    def test_yolo_segment_masks_are_cut_to_their_box(self):
        meta = meta_for("yolo-segment", ["leaf"], input={"size": [64, 64]})
        _x, t = readers.prepare(np.zeros((64, 64, 3), np.uint8), meta["input"])
        out0 = np.zeros((1, 4 + 1 + 2, 5), np.float32)
        out0[0, :4, 0] = [32, 32, 32, 32]                    # a box 16..48
        out0[0, 4, 0] = 0.9
        out0[0, 5, 0] = 10.0                                  # uses prototype 0 (all "on")
        protos = np.zeros((1, 2, 16, 16), np.float32)
        protos[0, 0] = 1.0
        res = readers.decode("yolo-segment", [out0, protos], ["output0", "output1"], t, meta)
        self.assertEqual(res.counts, {"leaf": 1})
        inst = res.instances[0]
        self.assertAlmostEqual(inst.area_px, 32 * 32, delta=70)   # the whole box, nothing outside it
        self.assertGreaterEqual(len(inst.polygon), 4)
        xs = [p[0] for p in inst.polygon]
        self.assertGreaterEqual(min(xs), 15)
        self.assertLessEqual(max(xs), 49)

    def test_maskrcnn_with_torchvision_labels(self):
        meta = meta_for("maskrcnn", ["leaf", "flower"])
        img = np.zeros((100, 200, 3), np.uint8)
        _x, t = readers.prepare(img, meta["input"], batch=False)
        masks = np.zeros((2, 1, 100, 200), np.float32)
        masks[0, 0, 10:30, 20:60] = 0.9
        masks[1, 0, 50:90, 100:150] = 0.8
        outs = [np.array([[20, 10, 60, 30], [100, 50, 150, 90]], np.float32), np.array([1, 2], np.int64),
                np.array([0.95, 0.3], np.float32), masks]
        res = readers.decode("maskrcnn", outs, ["boxes", "labels", "scores", "masks"], t, meta)
        self.assertEqual(res.counts, {"leaf": 1, "flower": 0})              # the flower is below 0.5
        self.assertAlmostEqual(res.instances[0].area_px, 40 * 20, delta=60)
        res = readers.decode("maskrcnn", outs[::-1], ["a", "b", "c", "d"], t, meta)      # found by shape, too
        self.assertEqual(res.counts["leaf"], 1)

    def test_segmentation_areas_leave_out_the_padding(self):
        meta = meta_for("segmentation", ["background", "plant"], input={"size": [64, 64], "resize": "letterbox"})
        _x, t = readers.prepare(np.zeros((32, 64, 3), np.uint8), meta["input"])     # 16 px pad top and bottom
        logits = np.zeros((1, 2, 64, 64), np.float32)
        logits[0, 1] = 1.0                                    # "plant" everywhere, padding included
        res = readers.decode("segmentation", [logits], ["logits"], t, meta)
        self.assertEqual(res.class_areas, {"plant": 64 * 32})
        self.assertEqual(res.counts, {"plant": 1})
        self.assertEqual(res.label_map.shape, (32, 64))
        one = meta_for("segmentation", ["plant"], input={"size": [64, 64], "resize": "resize"})
        res = readers.decode("segmentation", [np.full((1, 1, 32, 32), -3.0, np.float32)], ["o"], t, one)   # sigmoid: < 0.5
        self.assertEqual(res.class_areas, {"plant": 0})

    def test_classify_softmax_only_when_needed(self):
        meta = meta_for("classify", ["a", "b"])
        t = readers.Transform(10, 10, 64, 64, 1, 1)
        res = readers.decode("classify", [np.array([[2.0, 0.0]])], ["o"], t, meta)
        self.assertAlmostEqual(res.probabilities["a"], 1 / (1 + np.exp(-2)), places=5)
        res = readers.decode("classify", [np.array([[0.25, 0.75]])], ["o"], t, meta)
        self.assertEqual(res.top, {"class": "b", "score": 0.75})
        self.assertEqual(res.to_dict()["counts"], {"a": 0, "b": 1})


# -- the ONNX file -----------------------------------------------------------------------------------

class OnnxFileTest(Base):
    def test_inputs_outputs_and_metadata_are_read(self):
        g = tiny.Graph()
        x = g.input("images", [1, 3, "h", 64])
        g.node("Sigmoid", [x], ["out"])
        g.output("out", [1, 3, "h", 64])
        p = self.root / "m.onnx"
        p.write_bytes(g.model())
        info = onnxfile.read(p)
        self.assertEqual(info.inputs[0].shape, [1, 3, "h", 64])
        self.assertEqual(info.outputs[0].name, "out")
        self.assertEqual(info.op_types, {"Sigmoid": 1})
        self.assertEqual(onnxfile.problems(info, self.root), [])
        p.write_bytes(b"this is not a model")
        with self.assertRaises(onnxfile.OnnxFormatError):
            onnxfile.read(p)

    def test_custom_operators_are_refused(self):
        g = tiny.Graph()
        x = g.input("images", [1, 3, 8, 8])
        g.node("Magic", [x], ["out"], domain="evil.ops")
        g.output("out", [1, 3, 8, 8])
        p = self.root / "m.onnx"
        p.write_bytes(g.model())
        P = onnxfile.problems(onnxfile.read(p), self.root)
        self.assertEqual(len(P), 1)
        self.assertIn("custom operators (from 'evil.ops')", P[0])

    def test_external_data_must_stay_in_the_folder(self):
        folder = self.root / "model"
        folder.mkdir()
        (self.root / "secret.bin").write_bytes(b"\0" * 16)
        (folder / "weights.bin").write_bytes(np.ones(4, np.float32).tobytes())
        for loc, ok in (("weights.bin", True), ("../secret.bin", False), (str(self.root / "secret.bin"), False),
                        ("missing.bin", False)):
            g = tiny.Graph()
            x = g.input("x", [4])
            w = g.const(np.zeros(4, np.float32), "w", external={"location": loc, "offset": 0, "length": 16})
            g.node("Add", [x, w], ["y"])
            g.output("y", [4])
            (folder / "model.onnx").write_bytes(g.model())
            info = onnxfile.read(folder / "model.onnx")
            P = onnxfile.problems(info, folder)
            self.assertEqual(P == [], ok, (loc, P))
        os.symlink(self.root / "secret.bin", folder / "link.bin")        # a link out of the folder
        self.assertIsNone(onnxfile.external_path(folder, "link.bin"))
        if HAVE_ORT:                                         # and the good one runs, weights from the side file
            g = tiny.Graph()
            x = g.input("x", [4])
            w = g.const(np.zeros(4, np.float32), "w", external={"location": "weights.bin", "offset": 0, "length": 16})
            g.node("Add", [x, w], ["y"])
            g.output("y", [4])
            (folder / "model.onnx").write_bytes(g.model())
            out = runtime.session_for(folder / "model.onnx").run(None, {"x": np.zeros(4, np.float32)})[0]
            self.assertEqual(out.tolist(), [1, 1, 1, 1])

    def test_the_size_cap(self):
        p = self.root / "m.onnx"
        p.write_bytes(tiny.channel_classifier())
        P = onnxfile.problems(onnxfile.read(p), self.root, max_bytes=100)
        self.assertTrue(any("takes models up to" in x for x in P))


class ArchiveTest(Base):
    def zip_with(self, entries):
        p = self.root / f"m{len(list(self.root.glob('*.zip')))}.zip"
        with zipfile.ZipFile(p, "w") as z:
            for name, data, mode in entries:
                info = zipfile.ZipInfo(name)
                if mode:
                    info.external_attr = mode << 16
                z.writestr(info, data)
        return p

    def test_a_zip_holding_one_folder_is_that_folder(self):
        p = self.zip_with([("leaf/model.json", "{}", 0), ("leaf/model.onnx", "x", 0), ("__MACOSX/._x", "", 0)])
        got = archive.extract(p, self.root / "out")
        self.assertEqual(got, self.root / "out" / "leaf")
        self.assertFalse((self.root / "out" / "__MACOSX").exists())

    def test_traversal_links_and_absolute_paths_are_refused(self):
        bad = [[("../evil.txt", "x", 0)], [("a/../../evil.txt", "x", 0)], [("/etc/evil", "x", 0)],
               [("link", "/etc/passwd", stat.S_IFLNK | 0o777)], [("C:/evil", "x", 0)]]
        for k, entries in enumerate(bad):
            with self.assertRaises(archive.ArchiveError, msg=entries):
                archive.extract(self.zip_with(entries), self.root / f"bad{k}")
        self.assertFalse((self.root / "evil.txt").exists())
        with self.assertRaises(archive.ArchiveError):
            archive.extract(self.zip_with([("a", "x" * 5000, 0)]), self.root / "big", max_bytes=100)
        (self.root / "notzip.zip").write_bytes(b"nope")
        with self.assertRaises(archive.ArchiveError):
            archive.extract(self.root / "notzip.zip", self.root / "nz")


# -- whole models through onnxruntime ------------------------------------------------------------------

@needs_ort
class EndToEndTest(Base):
    def test_yolo_detect(self):
        out = np.zeros((1, 6, 20), np.float32)
        out[0, :4, 0] = [32, 40, 16, 8]
        out[0, 4, 0] = 0.95
        folder = write_model(self.root / "det", tiny.constant_outputs("images", [1, 3, 64, 64], {"output0": out}),
                             {"schema": 1, "id": "det", "name": "Det", "version": "1", "reader": "yolo-detect",
                              "classes": ["leaf", "flower"], "licence": "MIT", "authors": ["t"]})
        model, rep = runtime.open_folder(folder)
        self.assertTrue(rep.ok, rep.problems)
        self.assertTrue(any("64×64" in g for g in rep.guessed))
        res = model.run(np.zeros((32, 64, 3), np.uint8))       # letterbox: 16 px pad top
        self.assertEqual(res.counts, {"leaf": 1, "flower": 0})
        np.testing.assert_allclose(res.instances[0].box, [24, 20, 40, 28], atol=0.01)

    def test_segmentation_finds_the_green(self):
        folder = write_model(self.root / "green", tiny.green_segmenter(dynamic=True), GREEN_META, green_sample())
        model, rep = runtime.open_folder(folder)
        self.assertTrue(rep.ok, rep.problems)
        res = model.run(green_sample())
        want = np.pi * 25 ** 2 + 41 * 31
        self.assertAlmostEqual(res.class_areas["plant"], want, delta=want * 0.08)
        self.assertEqual(res.counts["plant"], 2)
        self.assertEqual(set(res.class_polygons), {"plant"})
        self.assertLess(res.ms, 5000)

    def test_classify(self):
        folder = write_model(self.root / "cls", tiny.channel_classifier(32),
                             {"schema": 1, "id": "cls", "name": "C", "version": "1", "reader": "classify",
                              "classes": ["red", "green", "blue"], "licence": "MIT", "authors": ["t"]})
        model, rep = runtime.open_folder(folder)
        self.assertTrue(rep.ok, rep.problems)
        img = np.zeros((50, 70, 3), np.uint8)
        img[..., 0] = 200                                    # BGR: blue
        self.assertEqual(model.run(img).top["class"], "blue")

    def test_maskrcnn_without_a_batch(self):
        masks = np.zeros((1, 1, 48, 64), np.float32)
        masks[0, 0, 8:24, 8:40] = 1
        onnx = tiny.constant_outputs("image", [3, 48, 64], {
            "boxes": np.array([[8, 8, 40, 24]], np.float32), "labels": np.array([1], np.int64),
            "scores": np.array([0.9], np.float32), "masks": masks})
        folder = write_model(self.root / "mr", onnx, {"schema": 1, "id": "mr", "name": "M", "version": "1",
                                                      "reader": "maskrcnn", "classes": ["leaf"], "input": {"resize": "resize"},
                                                      "licence": "MIT", "authors": ["t"]})
        model, rep = runtime.open_folder(folder)
        self.assertTrue(rep.ok, rep.problems)
        res = model.run(np.zeros((96, 128, 3), np.uint8))      # twice the model's size
        self.assertEqual(res.counts, {"leaf": 1})
        np.testing.assert_allclose(res.instances[0].box, [16, 16, 80, 48])
        self.assertAlmostEqual(res.instances[0].area_px, 64 * 32, delta=200)

    def test_the_cli(self):
        folder = write_model(self.root / "green", tiny.green_segmenter(dynamic=True), GREEN_META, green_sample())
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["check", str(folder), "--write-expected"]), 0)
            self.assertEqual(cli.main(["check", str(folder)]), 0)
        self.assertIn("as expected", buf.getvalue())
        exp = json.loads((folder / "sample_expected.json").read_text())
        exp["counts"]["plant"] = 5
        (folder / "sample_expected.json").write_text(json.dumps(exp))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["check", str(folder)]), 1)
        self.assertIn("expected 5 × plant, found 2", out.getvalue())
        # init writes a model.json from the ONNX file
        bare = self.root / "bare"
        bare.mkdir()
        (bare / "model.onnx").write_bytes(tiny.channel_classifier(32))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["init", str(bare), "--reader", "classify", "--classes", "r", "g", "b", "--id", "rgb"]), 0)
            self.assertEqual(cli.main(["init", str(bare), "--reader", "classify"]), 2)      # exists already
        d = json.loads((bare / "model.json").read_text())
        self.assertEqual((d["id"], d["input"]["size"], d["input"]["name"], d["outputs"]), ("rgb", [32, 32], "input", ["logits"]))
        _m, rep = runtime.open_folder(bare)
        self.assertEqual(rep.problems, [])


# -- the models added ----------------------------------------------------------------------------------

@needs_ort
class RegistryTest(Base):
    def test_add_list_check_remove_and_undo(self):
        src = write_model(self.root / "green", tiny.green_segmenter(dynamic=True), GREEN_META, green_sample())
        (src / "train.py").write_text("print('never copied')")
        (src / "LICENSE").write_text("MIT licence text")
        e = registry.add(src)
        self.assertEqual(e["key"], "green@1.0")
        self.assertEqual(len(e["sha256"]), 64)
        dest = self.root / "home" / "models" / "green@1.0"
        self.assertEqual(sorted(p.name for p in dest.iterdir()),
                         [".trellis-model.json", "LICENSE", "model.json", "model.onnx", "sample.jpg"])
        with self.assertRaises(FileExistsError):
            registry.add(src)
        self.assertEqual([m["key"] for m in registry.list(task="semantic-segmentation")], ["green@1.0"])
        self.assertEqual(registry.list(task="detection"), [])
        model = registry.load("green")                         # the id alone: the newest version
        res = registry.run_on_image(model, green_sample())
        self.assertEqual(res.counts["plant"], 2)
        chk = registry.check("green@1.0")
        self.assertTrue(chk["report"]["ok"])
        self.assertEqual(chk["result"]["counts"]["plant"], 2)
        (dest / "model.onnx").write_bytes(tiny.green_segmenter(size=32))     # changed behind the app's back
        self.assertTrue(any("have changed" in p for p in registry.check("green@1.0")["report"]["problems"]))
        token = registry.remove("green@1.0")
        self.assertEqual(registry.list(), [])
        self.assertEqual(registry.undo(token), "green@1.0")
        self.assertEqual(len(registry.list()), 1)
        with self.assertRaises(KeyError):
            registry.undo(token)

    def test_a_broken_folder_is_not_added(self):
        src = write_model(self.root / "b", b"junk", {"schema": 1})
        with self.assertRaises(ValueError):
            registry.add(src)
        self.assertFalse((self.root / "home" / "models").exists() and any((self.root / "home" / "models").iterdir()))


# -- the app: pages, routes and a run on a library entry -----------------------------------------------

@needs_ort
class AppTest(Base):
    def setUp(self):
        super().setUp()
        from trellis_dashboard.app import create_app
        self.lib = self.root / "library"
        self.cam = self.lib / "camA"
        make_synthetic.generate(self.cam, 6, (160, 90), dark=1, seed=2)
        crops = self.cam / "_analysis" / "pots" / "crops"
        for pot in ("A1", "B1"):
            (crops / pot).mkdir(parents=True)
            for k in range(3):
                cv2.imwrite(str(crops / pot / f"pot_{pot}_2026120{k + 1}T080000.jpg"), green_sample())
        self.app = create_app(self.lib, warm=False)
        self.app.testing = True
        self.addCleanup(self.app.config["LIBRARY"].stop)
        self.c = self.app.test_client()
        self.ds = self.c.get("/api/library").get_json()["datasets"][0]["id"]
        self.green = write_model(self.root / "green", tiny.green_segmenter(dynamic=True), GREEN_META, green_sample())

    def status(self, url):
        with self.c.get(url) as r:
            return r.status_code

    def text(self, url):
        with self.c.get(url) as r:
            return r.get_data(as_text=True)

    def wait_job(self):
        for _ in range(200):
            job = self.c.get("/api/job").get_json()["job"]
            if job and job["status"] not in ("running", "queued"):
                return job
            time.sleep(0.05)
        self.fail("the job did not finish")

    def add_green(self):
        r = self.c.post("/api/my-models/check", json={"path": str(self.green)})
        self.assertEqual(r.status_code, 200, r.get_json())
        tok = r.get_json()["token"]
        return self.c.post(f"/api/my-models/check/{tok}/add", json={}).get_json()["model"]

    def test_pages_and_the_top_bar(self):
        page = self.text("/my-models/")
        self.assertIn("/my-models/static/page.js", page)
        self.assertIn('id="topNav"', page)
        index = self.text("/")
        self.assertIn('href="/my-models/"', index)
        self.assertLess(index.index("/my-models/static/tab.js"), index.index("/static/app.js"))
        for f in ("byom.js", "page.js", "tab.js", "byom.css"):
            r = self.c.get(f"/my-models/static/{f}")
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(b"https://", r.data)
            r.close()
        with self.c.get("/my-models/") as r:
            self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])

    def test_check_try_add_remove_undo(self):
        info = self.c.get("/api/my-models").get_json()
        self.assertEqual(info["models"], [])
        self.assertTrue(info["onnxruntime"])
        r = self.c.post("/api/my-models/check", json={"path": str(self.green)}).get_json()
        self.assertTrue(r["report"]["ok"], r["report"]["problems"])
        tok = r["token"]
        self.assertEqual(self.status(r["sample_url"]), 200)
        run = self.c.post(f"/api/my-models/check/{tok}/run", json={"photo": "sample"}).get_json()
        self.assertEqual(run["result"]["counts"]["plant"], 2)
        self.assertIn("ms", run)
        # a picture of one's own, sent as it is
        ok, buf = cv2.imencode(".png", np.zeros((40, 40, 3), np.uint8))
        r2 = self.c.post(f"/api/my-models/upload?kind=photo&token={tok}", data=buf.tobytes(), content_type="image/png")
        self.assertEqual(r2.status_code, 200, r2.get_json())
        own = self.c.post(f"/api/my-models/check/{tok}/run", json={"photo": "own"}).get_json()
        self.assertEqual(own["result"]["counts"]["plant"], 0)
        self.assertEqual(self.c.post(f"/api/my-models/upload?kind=photo&token={tok}", data=b"x" * 10,
                                     content_type="text/plain").status_code, 415)
        added = self.c.post(f"/api/my-models/check/{tok}/add", json={}).get_json()["model"]
        self.assertEqual(added["key"], "green@1.0")
        self.assertEqual(self.c.post(f"/api/my-models/check/{tok}/add", json={}).status_code, 404)   # used up
        r = self.c.post("/api/my-models/check", json={"path": str(self.green)}).get_json()
        self.assertTrue(r["exists"])
        self.assertEqual(self.c.post(f"/api/my-models/check/{r['token']}/add", json={}).status_code, 409)
        self.assertEqual(self.c.post(f"/api/my-models/check/{r['token']}/add", json={"replace": True}).status_code, 200)
        self.assertEqual(len(self.c.get("/api/my-models").get_json()["models"]), 1)
        self.assertEqual(self.status("/api/my-models/green@1.0/sample"), 200)
        self.assertTrue(self.c.post("/api/my-models/green@1.0/check").get_json()["report"]["ok"])
        undo = self.c.post("/api/my-models/green@1.0/remove").get_json()["undo"]
        self.assertEqual(self.c.get("/api/my-models").get_json()["models"], [])
        self.assertEqual(self.c.post("/api/my-models/undo", json={"undo": undo}).get_json()["key"], "green@1.0")
        self.assertEqual(self.status("/api/my-models/../../etc"), 404)

    def test_a_zip_is_unpacked_and_checked_and_bad_ones_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for p in self.green.iterdir():
                z.write(p, f"green/{p.name}")
        r = self.c.post("/api/my-models/upload?kind=zip&name=green.zip", data=buf.getvalue(), content_type="application/zip")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertTrue(r.get_json()["report"]["ok"])
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../../evil.txt", "x")
        r = self.c.post("/api/my-models/upload?kind=zip", data=bad.getvalue(), content_type="application/zip")
        self.assertEqual(r.status_code, 400)
        self.assertIn("outside", r.get_json()["error"])
        # a form from another page cannot send one: not its kind of body, and not its origin
        self.assertEqual(self.c.post("/api/my-models/upload?kind=zip", data=buf.getvalue(), content_type="multipart/form-data").status_code, 415)
        self.assertEqual(self.c.post("/api/my-models/upload?kind=zip", data=buf.getvalue(), content_type="application/zip",
                                     headers={"Origin": "http://evil.example"}).status_code, 403)
        self.assertEqual(self.c.post("/api/my-models/check", json={"path": "relative/path"}).status_code, 400)

    def test_a_run_on_the_photos_and_on_a_folder_of_crops(self):
        key = self.add_green()["key"]
        info = self.c.get(f"/api/ds/{self.ds}/my-models").get_json()
        self.assertEqual([m["key"] for m in info["models"]], [key])
        self.assertIn({"rel": "_analysis/pots/crops", "pictures": 6}, info["folders"])
        self.assertIn({"rel": "_analysis/pots/crops/A1", "pictures": 3}, info["folders"])
        r = self.c.post(f"/api/ds/{self.ds}/my-models/run", json={"model": key, "source": "photos", "skip_dark": True})
        self.assertEqual(r.status_code, 202, r.get_json())
        self.assertEqual(r.get_json()["kind"], "model")
        job = self.wait_job()
        self.assertEqual(job["status"], "done", job)
        out = self.cam / "_analysis" / "models" / key
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["results.csv", "results.json", "run.json"])
        run = json.loads((out / "run.json").read_text())
        self.assertEqual((run["model"]["id"], run["model"]["version"], run["pictures"], run["skipped"]), ("green", "1.0", 6, 1))
        self.assertEqual(len(run["model"]["sha256"]), 64)
        rows = (out / "results.csv").read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(rows[0], "picture,time,group,width,height,skipped,count plant,area px plant,"
                         "area mm² plant,mm_per_px,scale_source")
        self.assertEqual(len(rows), 7)
        self.assertIn(",dark,", rows[-1])
        res = self.c.get(f"/api/ds/{self.ds}/my-models/{key}/results").get_json()
        self.assertEqual(len(res["pictures"]), 6)
        # the crops, every other one, with masks
        r = self.c.post(f"/api/ds/{self.ds}/my-models/run", json={"model": key, "source": "folder",
                                                                  "folder": "_analysis/pots/crops", "masks": True})
        self.assertEqual(r.status_code, 202, r.get_json())
        self.assertEqual(self.wait_job()["status"], "done")
        res = json.loads((out / "results.json").read_text())
        self.assertEqual(len(res["pictures"]), 6)
        self.assertEqual({p["group"] for p in res["pictures"]}, {"A1", "B1"})
        self.assertEqual(res["pictures"][0]["time"], "2026-12-01T08:00:00")
        self.assertEqual(res["pictures"][0]["result"]["counts"]["plant"], 2)
        self.assertEqual(len(list((out / "masks").glob("*.png"))), 6)
        mask = cv2.imread(str(next((out / "masks").glob("*.png"))), cv2.IMREAD_UNCHANGED)
        self.assertEqual(set(np.unique(mask).tolist()), {1, 2})            # background + 1, plant + 1
        self.assertEqual(self.status(f"/api/ds/{self.ds}/file?path=_analysis/models/{key}/results.csv&download=1"), 200)
        # refusals
        for bad in ({"model": "nope@1"}, {"model": key, "source": "folder", "folder": "../.."},
                    {"model": key, "source": "folder", "folder": "_analysis/models"},
                    {"model": key, "every_n": -1}, {"model": key, "start": "yesterday"}):
            self.assertIn(self.c.post(f"/api/ds/{self.ds}/my-models/run", json=bad).status_code, (400, 404), bad)

    def test_a_stopped_run_keeps_the_earlier_results_and_models_are_kept_apart(self):
        key = self.add_green()["key"]
        self.c.post(f"/api/ds/{self.ds}/my-models/run", json={"model": key})
        self.wait_job()
        out = self.cam / "_analysis" / "models" / key
        before = (out / "run.json").read_text()
        ds = self.app.config["LIBRARY"].get(self.ds)
        model = registry.load(key)
        ticks = itertools.count()
        with self.assertRaises(InterruptedError):                 # stopped at the third picture
            analysis.run(ds, model, {"source": "photos"}, cancelled=lambda: next(ticks) >= 2)
        self.assertEqual((out / "run.json").read_text(), before)
        self.assertEqual([p.name for p in out.parent.iterdir()], [key])     # nothing half-written left behind
        # a second model: a folder of its own
        cls = write_model(self.root / "cls", tiny.channel_classifier(32),
                          {"schema": 1, "id": "rgb", "name": "RGB", "version": "2", "reader": "classify",
                           "classes": ["red", "green", "blue"], "licence": "MIT", "authors": ["t"]})
        registry.add(cls)
        self.c.post(f"/api/ds/{self.ds}/my-models/run", json={"model": "rgb@2", "skip_dark": False})
        self.assertEqual(self.wait_job()["status"], "done")
        self.assertEqual(sorted(p.name for p in out.parent.iterdir()), [key, "rgb@2"])
        head = (out.parent / "rgb@2" / "results.csv").read_text(encoding="utf-8-sig").splitlines()[0]
        self.assertTrue(head.endswith("class,score,p red,p green,p blue"))
        runs = self.c.get(f"/api/ds/{self.ds}/my-models").get_json()["runs"]
        self.assertEqual({r["key"] for r in runs}, {key, "rgb@2"})

    def test_one_job_at_a_time(self):
        key = self.add_green()["key"]
        jobs = self.app.config["JOBS"]
        ds = self.app.config["LIBRARY"].get(self.ds)
        import threading
        gate = threading.Event()
        jobs.start_task(ds, "blocker", "model", lambda job: gate.wait(5), {}, self.root)
        r = self.c.post(f"/api/ds/{self.ds}/my-models/run", json={"model": key})
        self.assertEqual(r.status_code, 409)
        self.assertIn("running already", r.get_json()["error"])
        gate.set()
        self.wait_job()


if __name__ == "__main__":
    unittest.main()
