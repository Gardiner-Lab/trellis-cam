"""Tests for the vendored ONNX pot detector (device/trellis_cam/onnx_infer.py).

Run from the repo root:
    .venv/bin/python -m pytest -q tests/test_device_pots_onnx.py

The detector test builds a tiny constant-output ONNX model and needs ``onnx`` + ``onnxruntime``
(e.g. .venv-train); it is skipped when they are missing.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ONNX_INFER_SRC = ROOT / "desktop" / "trellis_pots" / "onnx_infer.py"
ONNX_INFER_DEV = ROOT / "device" / "trellis_cam" / "onnx_infer.py"
VENDOR_MARK = "# --- end of vendoring header ---\n"

sys.path.insert(0, str(ROOT / "device"))


def vendor_onnx_infer():
    """Refresh the device copy of onnx_infer from desktop/ (keeps the header)."""
    head = ONNX_INFER_DEV.read_text(encoding="utf-8").split(VENDOR_MARK, 1)[0] + VENDOR_MARK
    ONNX_INFER_DEV.write_text(head + ONNX_INFER_SRC.read_text(encoding="utf-8"), encoding="utf-8")


def _has(mod):
    return importlib.util.find_spec(mod) is not None


def tiny_model(path, size=64, dets=None):
    """ONNX model with the PotNet I/O contract whose output is a constant (1, N, 5) array."""
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    dets = np.asarray(dets, np.float32)[None]
    nodes = [
        helper.make_node("ReduceMean", ["images"], ["m"], keepdims=0),
        helper.make_node("Mul", ["m", "zero"], ["z"]),
        helper.make_node("Add", ["const", "z"], ["dets"]),
    ]
    graph = helper.make_graph(
        nodes, "tiny_pots",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, size, size])],
        [helper.make_tensor_value_info("dets", TensorProto.FLOAT, list(dets.shape))],
        initializer=[numpy_helper.from_array(dets, "const"), numpy_helper.from_array(np.zeros((), np.float32), "zero")])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8  # loadable by onnxruntime >= 1.14
    meta = model.metadata_props.add()
    meta.key, meta.value = "version", "tiny-test"
    onnx.save(model, str(path))


class TestVendoredOnnxInfer(unittest.TestCase):
    def test_device_copy_identical_to_desktop_source(self):
        dev = ONNX_INFER_DEV.read_text(encoding="utf-8")
        self.assertIn(VENDOR_MARK, dev)
        head, body = dev.split(VENDOR_MARK, 1)
        self.assertIn("desktop/trellis_pots/onnx_infer.py", head)
        self.assertTrue(all(line.startswith("#") for line in head.splitlines()))
        if not ONNX_INFER_SRC.is_file():
            self.skipTest("desktop/trellis_pots/onnx_infer.py not in this checkout")
        self.assertEqual(body, ONNX_INFER_SRC.read_text(encoding="utf-8"),
                         "device/trellis_cam/onnx_infer.py is out of date: run tests.test_device_pots_onnx.vendor_onnx_infer()")

    def test_imports_without_onnxruntime(self):
        from trellis_cam import onnx_infer  # must not import onnxruntime at module level

        self.assertTrue(hasattr(onnx_infer, "PotDetector"))
        boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], np.float32)
        keep = onnx_infer.nms(boxes, np.array([0.9, 0.8, 0.7], np.float32), 0.5)
        self.assertEqual(keep.tolist(), [0, 2])

    @unittest.skipUnless(_has("onnx") and _has("onnxruntime"), "needs onnx + onnxruntime")
    def test_detect_contract_on_tiny_model(self):
        from trellis_cam import onnx_infer

        # letterboxed 64 px space; the 128x64 image is scaled 0.5 and padded 16 px top/bottom
        raw = [[10, 26, 30, 46, 0.9],   # -> [20, 20, 60, 60] in image pixels
               [11, 27, 31, 47, 0.8],   # duplicate: removed by NMS
               [40, 20, 60, 40, 0.6],   # -> [80, 8, 120, 48]
               [0, 0, 5, 5, 0.1]]       # below conf
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tiny.onnx"
            tiny_model(path, 64, raw)
            det = onnx_infer.PotDetector(str(path), input_size=64, threads=1)
            self.assertEqual(det.model_version, "tiny-test")
            img = np.zeros((64, 128, 3), np.uint8)  # H x W x 3 BGR
            out = det.detect(img)
            self.assertIsInstance(out, list)
            self.assertEqual(len(out), 2)
            self.assertEqual(set(out[0]), {"bbox", "score"})
            self.assertIsInstance(out[0]["score"], float)
            np.testing.assert_allclose(out[0]["bbox"], [20, 20, 60, 60], atol=1e-3)
            np.testing.assert_allclose(out[1]["bbox"], [80, 8, 120, 48], atol=1e-3)
            self.assertAlmostEqual(out[0]["score"], 0.9, places=5)
            with self.assertRaises(ValueError):
                onnx_infer.PotDetector(str(path), input_size=640, threads=1)


if __name__ == "__main__":
    unittest.main()
