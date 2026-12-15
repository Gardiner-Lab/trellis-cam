"""Tests for device/trellis_cam/pots.py (optional on-device pot identification) with fake detectors.

Run from the repo root:
    .venv/bin/python -m pytest -q tests/test_device_pots.py
"""

from __future__ import annotations

import csv
import json
import random
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

import yaml  # noqa: E402
from PIL import Image  # noqa: E402

from trellis_cam import config as config_mod  # noqa: E402
from trellis_cam import pots  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402
from trellis_cam.capture import CaptureService  # noqa: E402

ROWS, COLS = 2, 3
ROOT = Path(__file__).resolve().parents[1]
CLASSICAL_SRC = ROOT / "desktop" / "trellis_pots" / "classical.py"
CLASSICAL_DEV = ROOT / "device" / "trellis_cam" / "pots_classical.py"
VENDOR_MARK = "# --- end of vendoring header ---\n"


def vendor_classical():
    """Refresh the device copy of the classical detector from desktop/ (keeps the header)."""
    head = CLASSICAL_DEV.read_text(encoding="utf-8").split(VENDOR_MARK, 1)[0] + VENDOR_MARK
    CLASSICAL_DEV.write_text(head + CLASSICAL_SRC.read_text(encoding="utf-8"), encoding="utf-8")


def grid_boxes(w, h, rows=ROWS, cols=COLS, drop=(), jitter=0.0, shift=(0, 0), rng=None):
    """Pot boxes on a rows x cols grid filling an image of w x h px (ids A1.. in row/col order)."""
    rng = rng or random.Random(0)
    cw, ch = w / (cols + 1.0), h / (rows + 1.0)
    pw, ph = cw * 0.6, ch * 0.6
    out = []
    for r in range(rows):
        for c in range(cols):
            if f"{pots.row_label(r)}{c + 1}" in drop:
                continue
            cx, cy = (c + 1) * cw + shift[0], (r + 1) * ch + shift[1]
            j = [rng.uniform(-jitter, jitter) for _ in range(4)]
            out.append({"bbox": [cx - pw / 2 + j[0], cy - ph / 2 + j[1], cx + pw / 2 + j[2], cy + ph / 2 + j[3]],
                        "score": 0.9})
    return out


class FakeDetector:
    """Grid detector in the pixel space of the image it is given (like PotDetector.detect)."""

    model = "fake-pots"
    model_version = "fake-1"

    def __init__(self):
        self.calls = 0
        self.drop = ()
        self.extra = []
        self.shapes = []

    def __call__(self, image_bgr):
        self.calls += 1
        h, w = image_bgr.shape[:2]
        self.shapes.append((w, h))
        return grid_boxes(w, h, drop=self.drop) + [dict(e) for e in self.extra]


# --------------------------------------------------------------------------- pure functions


class TestIds(unittest.TestCase):
    def test_grid_ids_sort_by_row_then_column(self):
        boxes = grid_boxes(1200, 900, rows=3, cols=4)
        random.Random(3).shuffle(boxes)
        items = pots.assign_grid_ids(boxes)
        self.assertEqual([i["id"] for i in items],
                         ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "B4", "C1", "C2", "C3", "C4"])
        a = {i["id"]: i["bbox"] for i in items}
        self.assertLess(a["A1"][0], a["A2"][0])
        self.assertLess(a["A1"][1], a["B1"][1])

    def test_slightly_tilted_rows_still_group(self):
        boxes = []
        for r in range(2):
            for c in range(5):
                y = 100 + r * 200 + c * 8  # tray rotated ~2 degrees
                boxes.append({"bbox": [50 + c * 150, y, 150 + c * 150, y + 100], "score": 1.0})
        ids = [i["id"] for i in pots.assign_grid_ids(boxes)]
        self.assertEqual(ids, ["A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3", "B4", "B5"])

    def test_row_labels(self):
        self.assertEqual([pots.row_label(i) for i in (0, 1, 25, 26, 27)], ["A", "B", "Z", "AA", "AB"])

    def test_ids_stable_under_jitter_and_shift(self):
        ref = {"items": pots.assign_grid_ids(grid_boxes(1600, 1200, rows=4, cols=6)), "image_size": [1600, 1200]}
        truth = {i["id"]: pots._center(i["bbox"]) for i in ref["items"]}
        rng = random.Random(42)
        for trial in range(25):
            shift = (rng.uniform(-60, 60), rng.uniform(-60, 60))  # camera nudged
            dets = grid_boxes(1600, 1200, rows=4, cols=6, jitter=12, shift=shift, rng=rng)
            rng.shuffle(dets)
            res = pots.identify(dets, ref, [1600, 1200])
            self.assertEqual(res["missing"], [], trial)
            self.assertEqual(res["extra"], [], trial)
            self.assertEqual(len(res["items"]), 24)
            for it in res["items"]:
                cx, cy = pots._center(it["bbox"])
                tx, ty = truth[it["id"]]
                self.assertLess(abs(cx - shift[0] - tx) + abs(cy - shift[1] - ty), 40, (trial, it["id"]))

    def test_missing_and_extra(self):
        ref = {"items": pots.assign_grid_ids(grid_boxes(1200, 900, rows=3, cols=4)), "image_size": [1200, 900]}
        dets = grid_boxes(1200, 900, rows=3, cols=4, drop=("B2", "C4"), jitter=5)
        dets.append({"bbox": [5, 5, 60, 60], "score": 0.5})  # weed / label in a corner
        res = pots.identify(pots.normalize_detections(dets), ref, [1200, 900])
        self.assertEqual(res["missing"], ["B2", "C4"])
        self.assertEqual(len(res["extra"]), 1)
        self.assertEqual(res["extra"][0]["bbox"], [5, 5, 60, 60])
        self.assertEqual(len(res["items"]), 10)
        self.assertNotIn("B2", [i["id"] for i in res["items"]])
        self.assertTrue(res["reference"])

    def test_reference_scaled_to_other_resolution(self):
        ref = {"items": pots.assign_grid_ids(grid_boxes(4608, 2592)), "image_size": [4608, 2592]}
        res = pots.identify(grid_boxes(2304, 1296), ref, [2304, 1296])
        self.assertEqual((len(res["items"]), res["missing"], res["extra"]), (6, [], []))

    def test_no_reference_gives_provisional_ids(self):
        res = pots.identify(pots.normalize_detections(grid_boxes(640, 360)), None, [640, 360])
        self.assertFalse(res["reference"])
        self.assertEqual([i["id"] for i in res["items"]], ["A1", "A2", "A3", "B1", "B2", "B3"])

    def test_normalize_scales_clips_and_drops_junk(self):
        raw = [{"bbox": [10, 10, 20, 30], "score": 0.8}, {"bbox": [-5, 0, 1000, 10]}, {"bbox": [1, 2]},
               {"score": 1}, {"bbox": [5, 5, 5, 9]}, "junk", {"bbox": [float("nan"), 0, 1, 1]}]
        out = pots.normalize_detections(raw, scale=(4.0, 4.0), size=(1000, 500))
        self.assertEqual(out, [{"bbox": [40, 40, 80, 120], "score": 0.8}, {"bbox": [0, 0, 1000, 40], "score": 1.0}])

    def test_downscale_for_detection(self):
        small, scale = pots.downscale(Image.new("RGB", (4608, 2592)))
        self.assertLessEqual(max(small.size), pots.DETECT_MAX_SIDE)
        self.assertAlmostEqual(scale[0] * small.width, 4608)
        self.assertAlmostEqual(scale[1] * small.height, 2592)


class TestCropWindows(unittest.TestCase):
    def test_square_with_margin_and_stable(self):
        w = pots.crop_window([100, 200, 200, 260], (1000, 800), margin=0.15)
        self.assertEqual(w[2] - w[0], w[3] - w[1])
        self.assertEqual(w[2] - w[0], 130)  # larger side 100 x (1 + 2 x 0.15)
        self.assertEqual(((w[0] + w[2]) / 2, (w[1] + w[3]) / 2), (150, 230))
        self.assertEqual(w, pots.crop_window([100, 200, 200, 260], (1000, 800), margin=0.15))

    def test_clamped_to_frame(self):
        self.assertEqual(pots.crop_window([0, 0, 100, 100], (1000, 800), 0.5), [0, 0, 200, 200])
        self.assertEqual(pots.crop_window([900, 700, 1000, 800], (1000, 800), 0.5), [800, 600, 1000, 800])
        big = pots.crop_window([0, 0, 990, 790], (1000, 800), 0.5)  # capped at the shorter side
        self.assertEqual(big[2] - big[0], 800)
        self.assertTrue(0 <= big[0] and big[2] <= 1000 and 0 <= big[1] and big[3] <= 800)

    def test_windows_from_reference_ignore_detections_and_scale(self):
        ref = {"items": pots.assign_grid_ids(grid_boxes(4608, 2592)), "image_size": [4608, 2592]}
        full = pots.crop_windows(ref, (4608, 2592), 0.15)
        half = pots.crop_windows(ref, (2304, 1296), 0.15)
        self.assertEqual(sorted(full), ["A1", "A2", "A3", "B1", "B2", "B3"])
        for k in full:
            self.assertLessEqual(max(abs(a / 2.0 - b) for a, b in zip(full[k], half[k])), 1.0)
        self.assertEqual(pots.crop_windows(None, (10, 10)), {})


class TestVendoredClassical(unittest.TestCase):
    def test_device_copy_identical_to_desktop_source(self):
        dev = CLASSICAL_DEV.read_text(encoding="utf-8")
        self.assertIn(VENDOR_MARK, dev)
        head, body = dev.split(VENDOR_MARK, 1)
        self.assertIn("desktop/trellis_pots/classical.py", head)
        self.assertTrue(all(line.startswith("#") for line in head.splitlines()))
        if not CLASSICAL_SRC.is_file():
            self.skipTest("desktop/trellis_pots/classical.py not in this checkout")
        self.assertEqual(body, CLASSICAL_SRC.read_text(encoding="utf-8"),
                         "device/trellis_cam/pots_classical.py is out of date: run tests.test_device_pots.vendor_classical()")

    def test_classical_backend_loads(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("no cv2")
        be = pots.load_backend({"backend": "classical", "max_threads": 1})
        self.assertEqual(be.name, "classical")
        import numpy as np

        self.assertIsInstance(be(np.full((360, 640, 3), 200, np.uint8)), list)


class TestFullResolution(unittest.TestCase):
    """The camera may hand over a smaller image than the stored JPEG (mock: half-size preview)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-pots-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_boxes_and_crops_in_jpeg_pixels(self):
        full_w, full_h = 1200, 800
        stem = "cam1_20261201T120000Z"
        img = Image.new("RGB", (full_w, full_h), (230, 230, 230))
        img.paste((220, 20, 20), (600, 400, 800, 600))  # the red pot, full-res px
        img.save(self.tmp / f"{stem}.jpg", quality=95)
        (self.tmp / f"{stem}.json").write_text("{}")
        small = img.resize((full_w // 2, full_h // 2))  # what the camera hands to the service

        def det(bgr):
            h, w = bgr.shape[:2]
            ys, xs = ((bgr[:, :, 2] > 150) & (bgr[:, :, 1] < 100)).nonzero()
            return [{"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 1.0}]

        ps = pots.PotService(lambda: {"pots": {"enabled": True, "crops": {"size": 64, "margin": 0.0}}},
                             self.tmp, detector=det)
        ps.set_reference([{"bbox": [600, 400, 800, 600], "score": 1.0}], [full_w, full_h])
        rec = {"file": f"{stem}.jpg", "path": f"{stem}.jpg", "timestamp_utc": "2026-12-01T12:00:00Z"}
        try:
            self.assertTrue(ps.submit(small, rec, self.tmp))  # no "resolution": read from the JPEG
            self.assertTrue(ps.wait_idle(10))
        finally:
            ps.stop()
        side = json.loads((self.tmp / f"{stem}.json").read_text())["pots"]
        self.assertEqual(side["items"][0]["id"], "A1")
        for got, want in zip(side["items"][0]["bbox"], [600, 400, 800, 600]):
            self.assertLessEqual(abs(got - want), 3)
        rows = list(csv.DictReader((self.tmp / pots.CSV_NAME).open(encoding="utf-8")))
        self.assertLessEqual(abs(int(rows[0]["x2"]) - 800), 3)
        with Image.open(self.tmp / "pots" / "A1" / f"{stem}.jpg") as crop:
            r, g, b = crop.convert("RGB").resize((1, 1), Image.BOX).getpixel((0, 0))
        self.assertGreater(r, 180)  # the crop is the red pot, not a half-size-offset region
        self.assertLess(g, 80)

    def test_record_resolution_wins(self):
        rec = {"resolution": [4608, 2592], "file": "x.jpg"}
        self.assertEqual(pots._jpeg_size(rec, self.tmp), (4608, 2592))
        self.assertIsNone(pots._jpeg_size({"file": "missing.jpg"}, self.tmp))


class TestConfig(unittest.TestCase):
    def test_defaults_disabled(self):
        self.assertFalse(config_mod.DEFAULTS["pots"]["enabled"])
        self.assertEqual(config_mod.DEFAULTS["pots"]["backend"], "auto")
        cfg = pots.validate_config(None)
        self.assertEqual(set(cfg), {"enabled", "backend", "model_path", "every_n_captures", "max_threads", "crops"})
        self.assertEqual(cfg["crops"], {"enabled": True, "margin": 0.15, "size": 512, "quality": 90})

    def test_validation(self):
        self.assertEqual(pots.validate_config({"max_threads": 4.0})["max_threads"], 4)
        for bad in ({"backend": "tflite"}, {"max_threads": 0}, {"max_threads": 9}, {"every_n_captures": 0},
                    {"enabled": "yes"}, {"model_path": 5}, {"colour": 1}, [], {"crops": {"margin": -1}},
                    {"crops": {"size": 10}}, {"crops": {"quality": 101}}, {"crops": {"x": 1}}, {"crops": 3}):
            with self.assertRaises(ValueError, msg=bad):
                pots.validate_config(bad)

    def test_example_yaml_has_pots_section(self):
        doc = yaml.safe_load((Path(__file__).resolve().parents[1] / "device" / "config.example.yaml").read_text())
        self.assertEqual(pots.validate_config(doc["pots"]), pots.validate_config({}))


class TestBackends(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-pots-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for m in ("onnxruntime", "onnx_infer", "trellis_cam.onnx_infer", "trellis_cam.pots_classical"):
            sys.modules.pop(m, None)

    def test_classical_unavailable_without_module(self):
        with mock.patch.object(pots, "_import_optional", side_effect=ImportError("No module named x")):
            with self.assertRaises(pots.PotsUnavailable):
                pots.load_backend({"backend": "classical", "max_threads": 1})

    def test_onnx_unavailable_without_model(self):
        sys.modules["onnxruntime"] = types.ModuleType("onnxruntime")
        with self.assertRaisesRegex(pots.PotsUnavailable, "model file not found"):
            pots.load_backend({"backend": "onnx", "model_path": str(self.tmp / "nope.onnx"), "max_threads": 1})

    def test_auto_reports_both_reasons(self):
        sys.modules["onnxruntime"] = None  # import fails (tearDown removes it); no patch.dict: it
        # would drop numpy/cv2 imported meanwhile and numpy cannot be imported twice per process
        with mock.patch.object(pots, "_import_optional", side_effect=ImportError("absent")):
            with self.assertRaisesRegex(pots.PotsUnavailable, "onnx: .*classical: "):
                pots.load_backend({"backend": "auto", "model_path": "x.onnx", "max_threads": 1}, self.tmp)

    def test_onnx_contract(self):
        """The interface the model agent's onnx_infer.PotDetector must provide."""
        model = self.tmp / "pots.onnx"
        model.write_bytes(b"not really a model")
        seen = {}

        class PotDetector:
            def __init__(self, model_path, input_size=640, threads=4):
                seen.update(model_path=model_path, input_size=input_size, threads=threads)

            def detect(self, image):
                return [{"bbox": [1, 2, 30, 40], "score": 0.7}]

        stub = types.ModuleType("onnx_infer")
        stub.PotDetector = PotDetector
        sys.modules["onnxruntime"] = types.ModuleType("onnxruntime")
        sys.modules["trellis_cam.onnx_infer"] = stub
        be = pots.load_backend({"backend": "auto", "model_path": "pots.onnx", "max_threads": 3}, self.tmp)
        self.assertEqual((be.name, be.model), ("onnx", "pots.onnx"))
        self.assertEqual(seen, {"model_path": str(model), "input_size": 640, "threads": 3})
        self.assertTrue(be.model_version.startswith("sha256:"))
        self.assertEqual(be(None), [{"bbox": [1, 2, 30, 40], "score": 0.7}])

    def test_classical_contract(self):
        stub = types.ModuleType("trellis_cam.pots_classical")
        stub.detect_pots = lambda img: [{"bbox": [0, 0, 9, 9], "quad": [[0, 0], [9, 0], [9, 9], [0, 9]], "score": 1}]
        sys.modules["trellis_cam.pots_classical"] = stub
        be = pots.load_backend({"backend": "classical", "max_threads": 2})
        self.assertEqual(be.name, "classical")
        self.assertEqual(pots.normalize_detections(be(None)), [{"bbox": [0, 0, 9, 9], "score": 1.0}])


# --------------------------------------------------------------------------- with the capture service


class PotServiceTestCase(unittest.TestCase):
    pots_cfg = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-pots-"))
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        user_cfg = {
            "camera_id": "test-cam",
            "data_dir": str(self.data),
            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": {"enabled": False}},
            "live": {"width": 320, "height": 180},
        }
        if self.pots_cfg is not None:
            user_cfg["pots"] = self.pots_cfg
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(user_cfg, f)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)
        self.det = FakeDetector()
        self.service.pots.set_detector(self.det)

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def capture(self):
        rec = self.service.capture_now("manual")
        self.assertTrue(self.service.pots.wait_idle(10))
        return rec

    def sidecar(self, rec):
        stem = Path(rec["file"]).stem
        for p in (self.data / f"{stem}.json", self.data / str(rec.get("day")) / f"{stem}.json"):
            if p.is_file():
                return json.loads(p.read_text())
        raise AssertionError(f"no sidecar for {stem}")

    def photo(self, rec):
        stem = Path(rec["file"]).stem
        for p in (self.data / f"{stem}.jpg", self.data / str(rec.get("day")) / f"{stem}.jpg"):
            if p.is_file():
                return p
        raise AssertionError(f"no photo {stem}")

    def events(self, name=None):
        path = self.data / "events.csv"
        if not path.exists():
            return []
        rows = list(csv.DictReader(path.open(encoding="utf-8")))
        return [r for r in rows if name is None or r["event"] == name]


class TestDisabledByDefault(PotServiceTestCase):
    def test_nothing_happens_when_disabled(self):
        rec = self.capture()
        self.assertNotIn("pots", self.sidecar(rec))
        self.assertEqual(self.det.calls, 0)
        self.assertFalse((self.data / "pots.csv").exists())
        self.assertIsNone(self.service.pots._thread)
        st = self.service.status()["pots"]
        self.assertFalse(st["enabled"])
        self.assertEqual(st["processed"], 0)


class TestEnabled(PotServiceTestCase):
    pots_cfg = {"enabled": True}

    def test_sidecar_and_csv_without_reference(self):
        rec = self.capture()
        p = self.sidecar(rec)["pots"]
        self.assertEqual((p["model"], p["model_version"], p["n"]), ("fake-pots", "fake-1", 6))
        self.assertEqual([i["id"] for i in p["items"]], ["A1", "A2", "A3", "B1", "B2", "B3"])
        self.assertFalse(p["reference"])
        self.assertEqual(p["missing"], [])
        for it in p["items"]:
            x1, y1, x2, y2 = it["bbox"]
            self.assertTrue(0 <= x1 < x2 <= 640 and 0 <= y1 < y2 <= 360)
        rows = list(csv.DictReader((self.data / "pots.csv").open(encoding="utf-8")))
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["file"], rec["path"])
        self.assertEqual({r["status"] for r in rows}, {"ok"})
        self.assertEqual(list(rows[0]), pots.CSV_FIELDS)
        self.assertEqual(self.service.status()["pots"]["last"]["n"], 6)

    def test_missing_extra_and_events_on_change_only(self):
        ps = self.service.pots
        ps.set_reference(grid_boxes(640, 360), [640, 360], source_file="ref.jpg")
        self.assertTrue((self.tmp / pots.LAYOUT_NAME).is_file())  # config / state dir
        self.assertEqual(len(self.events("pots_reference")), 1)

        self.det.drop = ("B2",)
        r1 = self.capture()
        p = self.sidecar(r1)["pots"]
        self.assertEqual(p["missing"], ["B2"])
        self.assertTrue(p["reference"])
        self.capture()  # same state: no new event
        self.det.drop = ()
        self.det.extra = [{"bbox": [2, 2, 30, 30], "score": 0.4}]
        r3 = self.capture()
        self.assertEqual(len(self.sidecar(r3)["pots"]["extra"]), 1)
        self.det.extra = []
        self.capture()

        miss = self.events("pots_missing")
        self.assertEqual(len(miss), 1)
        self.assertEqual(json.loads(miss[0]["details"])["missing"], ["B2"])
        self.assertEqual(len(self.events("pots_extra")), 1)
        self.assertEqual(len(self.events("pots_restored")), 1)
        rows = list(csv.DictReader((self.data / "pots.csv").open(encoding="utf-8")))
        self.assertEqual(sum(r["status"] == "missing" for r in rows), 2)
        self.assertEqual(sum(r["status"] == "extra" for r in rows), 1)

    def test_crops_fixed_windows_and_missing_pots(self):
        self.service.update_config({"pots": {"crops": {"size": 96}}})
        ps = self.service.pots
        ps.set_reference(grid_boxes(640, 360), [640, 360])
        self.det.drop = ("B2",)
        self.det.extra = [{"bbox": [600, 10, 630, 40], "score": 0.3}]
        rec = self.capture()
        stem = Path(rec["file"]).stem
        p = self.sidecar(rec)["pots"]
        self.assertEqual(p["missing"], ["B2"])
        self.assertEqual(p["crops"], 6)
        crops = pots.crop_paths(self.data, stem)
        self.assertEqual([c.parent.name for c in crops], ["A1", "A2", "A3", "B1", "B2", "B3"])  # B2 too
        for c in crops:
            self.assertEqual(c.relative_to(self.data).as_posix(), f"pots/{c.parent.name}/{stem}.jpg")
            with Image.open(c) as im:
                self.assertEqual(im.size, (96, 96))
        self.assertFalse((self.data / "pots" / "B2" / f"{stem}.jpg.part").exists())

    def test_no_crops_without_reference_or_when_off(self):
        rec = self.capture()
        self.assertNotIn("crops", self.sidecar(rec)["pots"])
        self.assertFalse((self.data / "pots").exists())
        self.service.pots.set_reference(grid_boxes(640, 360), [640, 360])
        self.service.update_config({"pots": {"crops": {"enabled": False}}})
        self.capture()
        self.assertFalse((self.data / "pots").exists())

    def test_crops_happen_in_the_worker_not_the_capture(self):
        self.service.pots.set_reference(grid_boxes(640, 360), [640, 360])
        gate = threading.Event()
        real = pots.save_crops

        def slow_save(*a, **kw):
            gate.wait(20)
            return real(*a, **kw)

        with mock.patch.object(pots, "save_crops", slow_save):
            try:
                t0 = time.monotonic()
                rec = self.service.capture_now("manual")
                self.assertLess(time.monotonic() - t0, 3.0)
                self.assertEqual(pots.crop_paths(self.data, Path(rec["file"]).stem), [])
            finally:
                gate.set()
            self.assertTrue(self.service.pots.wait_idle(10))
        self.assertEqual(len(pots.crop_paths(self.data, Path(rec["file"]).stem)), 6)

    def test_reference_survives_restart(self):
        self.service.pots.set_reference(grid_boxes(640, 360), [640, 360])
        self.service.stop()
        other = CaptureService(self.config_path, MockCamera(), mock=True)
        try:
            self.assertEqual(other.pots.reference()["items"][0]["id"], "A1")
            self.assertEqual(other.status()["pots"]["reference"]["n"], 6)
        finally:
            other.stop()

    def test_capture_never_waits_for_detection(self):
        gate = threading.Event()
        started = threading.Event()

        def slow(img):
            started.set()
            gate.wait(20)
            return []

        self.service.pots.set_detector(slow)
        try:
            t0 = time.monotonic()
            r1 = self.service.capture_now("manual")
            self.assertTrue(started.wait(5))
            r2 = self.service.capture_now("manual")  # worker blocked: queued
            r3 = self.service.capture_now("manual")  # replaces r2 in the 1-slot queue
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 6.0)  # three 1-s-apart captures, no detector wait
            self.assertNotIn("pots", self.sidecar(r1))  # still running
            self.assertEqual(self.service.pots.status()["dropped"], 1)
        finally:
            gate.set()
        self.assertTrue(self.service.pots.wait_idle(10))
        self.assertIn("pots", self.sidecar(r1))
        self.assertNotIn("pots", self.sidecar(r2))
        self.assertIn("pots", self.sidecar(r3))

    def test_detector_errors_never_break_capture(self):
        def boom(img):
            raise RuntimeError("model exploded")

        self.service.pots.set_detector(boom)
        r1 = self.capture()
        r2 = self.capture()
        self.assertTrue(self.photo(r2).is_file())
        self.assertIn("model exploded", self.sidecar(r1)["pots"]["error"])
        self.assertEqual(len(self.events("pots_error")), 1)  # once per distinct error
        self.assertEqual(self.service.status()["pots"]["failed"], 2)

    def test_unavailable_backend_is_reported_not_raised(self):
        self.service.pots.set_detector(None)
        self.service.update_config({"pots": {"backend": "onnx", "model_path": str(self.tmp / "missing.onnx")}})
        rec = self.capture()
        self.assertIn("error", self.sidecar(rec)["pots"])
        self.assertTrue(self.service.status()["pots"]["error"])

    def test_every_n_captures(self):
        self.service.update_config({"pots": {"every_n_captures": 2}})
        r1, r2, r3 = self.capture(), self.capture(), self.capture()
        self.assertEqual(["pots" in self.sidecar(r) for r in (r1, r2, r3)], [True, False, True])

    def test_config_changes_are_logged_and_validated(self):
        self.service.update_config({"pots": {"max_threads": 1}})
        self.assertEqual(self.service.cfg["pots"]["max_threads"], 1)
        with self.assertRaises(ValueError):
            self.service.update_config({"pots": {"backend": "gpu"}})
        self.assertTrue(any("pots.max_threads" in r["details"] for r in self.events("config_change")))


class TestWeb(PotServiceTestCase):
    def setUp(self):
        super().setUp()
        from trellis_cam import web

        self.client = web.create_app(self.service).test_client()

    def test_detect_overlay_accept_clear(self):
        st = self.client.get("/api/pots").get_json()
        self.assertTrue(st["ok"])
        self.assertIsNone(st["reference"])
        self.assertFalse(st["enabled"])  # the setup action works even with per-photo detection off

        r = self.client.post("/api/pots/detect", json={})
        self.assertEqual(r.status_code, 409)  # no photo yet

        self.service.capture_now("manual")
        r = self.client.post("/api/pots/detect", json={})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        d = r.get_json()
        self.assertEqual(d["n"], 6)
        self.assertEqual([i["id"] for i in d["items"]], ["A1", "A2", "A3", "B1", "B2", "B3"])
        self.assertNotIn("path", d)
        img = self.client.get(d["overlay_url"])
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img.mimetype, "image/jpeg")

        self.assertEqual(self.client.post("/api/pots/reference", json={"token": "stale"}).status_code, 409)
        a = self.client.post("/api/pots/reference", json={"token": d["token"]}).get_json()
        self.assertEqual(a["reference"]["n"], 6)
        self.assertTrue((self.tmp / pots.LAYOUT_NAME).is_file())
        self.assertEqual(self.client.get("/api/pots").get_json()["reference"]["n"], 6)

        self.det.drop = ("A3",)
        d2 = self.client.post("/api/pots/detect", json={}).get_json()
        self.assertEqual(d2["compare"]["missing"], ["A3"])
        self.assertTrue(d2["has_reference"])

        c = self.client.post("/api/pots/reference", json={"clear": True}).get_json()
        self.assertTrue(c["cleared"])
        self.assertFalse((self.tmp / pots.LAYOUT_NAME).exists())

    def test_detect_busy_returns_409_quickly(self):
        self.service.capture_now("manual")
        self.service.pots._infer_lock.acquire()  # the per-photo worker is busy
        try:
            t0 = time.monotonic()
            r = self.client.post("/api/pots/detect", json={})
            self.assertLess(time.monotonic() - t0, pots.DETECT_BUSY_TIMEOUT_S + 2)
        finally:
            self.service.pots._infer_lock.release()
        self.assertEqual(r.status_code, 409)
        self.assertIn("busy", r.get_json()["error"])

    def test_detect_without_backend_is_503(self):
        self.service.pots.set_detector(None)
        self.service.update_config({"pots": {"backend": "onnx", "model_path": str(self.tmp / "missing.onnx")}})
        self.service.capture_now("manual")
        r = self.client.post("/api/pots/detect", json={})
        self.assertEqual(r.status_code, 503)
        self.assertIn("error", r.get_json())

    def test_ui_assets(self):
        js = self.client.get("/pots/pots.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn("TrellisPots", js.get_data(as_text=True))
        self.assertIn("/pots/pots.js", self.client.get("/setup").get_data(as_text=True))
        self.assertIsInstance(self.client.get("/api/status").get_json()["pots"], dict)


if __name__ == "__main__":
    unittest.main()
