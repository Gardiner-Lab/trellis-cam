"""Tests for hardware/label/make_labels.py (camera identification labels).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_labels.py"
"""

import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
import warnings

import cv2
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in (os.path.join(ROOT, "hardware", "label"), os.path.join(ROOT, "device", "ble")):
    if d not in sys.path:
        sys.path.insert(0, d)

import make_labels as M  # noqa: E402

warnings.filterwarnings("ignore", category=M.LabelWarning)  # tests that need them record them

SECRET = "Sup3rS3cretWPA"
PIN = "482913"
CSV = (
    "camera_id,hotspot_ssid,password,ble_pin,location,experiment,owner,install_date,ble,case\n"
    f"trellis-cam-01,Trellis-trellis-cam-01,{SECRET},{PIN},Chamber 2,Tray A,Plant Lab,2026-12-14,yes,pi5\n"
    f"trellis-cam-02,,,,Bay {SECRET},Trial B,Plant Lab,2026-12-14,no,zero2w\n"
)


def decode_qr(path) -> str:
    with Image.open(path) as img:
        arr = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    arr = cv2.copyMakeBorder(arr, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    text, _, _ = cv2.QRCodeDetector().detectAndDecode(arr)
    return text


def walk(items):
    for it in items:
        if isinstance(it, M.Group):
            yield from walk(it.items)
        else:
            yield it


class LabelGenerationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = os.path.join(cls.tmp.name, "cams.csv")
        with open(src, "w", encoding="utf-8") as f:
            f.write(CSV)
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            cls.cams = M.load_cameras(src)
            cls.out = os.path.join(cls.tmp.name, "out")
            cls.written = M.generate(cls.cams, cls.out, color=True, dpi=300, pdf_dpi=300)
        cls.warn_text = "\n".join(str(x.message) for x in w)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # --- secrets ---------------------------------------------------------
    def test_secret_columns_ignored_and_warned(self):
        self.assertIn("'password' looks like a secret", self.warn_text)
        self.assertIn("'ble_pin' looks like a secret", self.warn_text)
        for cam in self.cams:
            self.assertFalse({"password", "ble_pin", "pin"} & set(cam))

    def test_field_containing_secret_is_blanked(self):
        self.assertIn("contains a secret value", self.warn_text)
        self.assertEqual(self.cams[1]["location"], "")

    def test_no_secret_in_any_output(self):
        files = [p for k in ("svg",) for p in self.written[k]]
        files += [os.path.join(self.out, f) for f in os.listdir(self.out) if f.endswith(".svg")]
        self.assertTrue(files)
        for p in files:
            with open(p, encoding="utf-8") as f:
                txt = f.read()
            self.assertFalse(SECRET in txt or PIN in txt, f"secret found in {p}")
            self.assertIn("password store", txt, p)
        for cam in self.cams:
            for spec in M.SPECS.values():
                texts = " ".join(t.text for t in walk(M.build_label(cam, spec)) if isinstance(t, M.Text))
                self.assertNotIn(SECRET, texts)
                self.assertNotIn(PIN, texts)

    # --- sizes -----------------------------------------------------------
    def test_svg_and_png_sizes_in_mm(self):
        for spec in M.SPECS.values():
            for cam in self.cams:
                base = os.path.join(self.out, "labels", f"{cam['camera_id']}_{spec.name}")
                with open(base + ".svg", encoding="utf-8") as f:
                    head = f.read(400)
                self.assertRegex(head, rf'width="{re.escape(M._f(spec.w))}mm" height="{re.escape(M._f(spec.h))}mm"')
                with Image.open(base + ".png") as im:
                    size = im.size
                self.assertAlmostEqual(size[0] / 300 * 25.4, spec.w, delta=0.1)
                self.assertAlmostEqual(size[1] / 300 * 25.4, spec.h, delta=0.1)
        self.assertEqual((M.SPECS["case"].w, M.SPECS["case"].h), (58.0, 31.0))
        self.assertEqual((M.SPECS["a4-21"].w, M.SPECS["a4-21"].h), (63.5, 38.1))
        self.assertEqual(M.SPECS["ql62"].w, 62.0)

    def test_ql62_png_is_696_dots_wide(self):
        with Image.open(os.path.join(self.out, "labels", "trellis-cam-01_ql62_696px.png")) as im:
            self.assertEqual(im.width, 696)

    def test_sheets_are_a4_pdf_and_png(self):
        for name in ("sheet_case.pdf", "sheet_a4-21.pdf", "sheet_a4-21_color.pdf", "ql62.pdf"):
            with open(os.path.join(self.out, name), "rb") as f:
                data = f.read()
            self.assertTrue(data.startswith(b"%PDF"), name)
            if name.startswith("sheet"):
                box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)", data)
                self.assertAlmostEqual(float(box.group(1)), 595.28, delta=1.0)
                self.assertAlmostEqual(float(box.group(2)), 841.89, delta=1.0)
        with Image.open(os.path.join(self.out, "sheet_a4-21_p1.png")) as im:
            self.assertEqual(im.size, (2480, 3508))

    def test_avery_grid_fits_a4(self):
        g, s = M.GRIDS["a4-21"], M.SPECS["a4-21"]
        self.assertAlmostEqual(g.left * 2 + (g.cols - 1) * g.pitch_x + s.w, 210.0, delta=0.05)
        self.assertAlmostEqual(g.top * 2 + (g.rows - 1) * g.pitch_y + s.h, 297.0, delta=0.05)

    def test_sheet_has_ruler_of_100_mm(self):
        page = M.sheet_pages(self.cams, "case")[0]
        ticks = [it for it in page if isinstance(it, M.Line) and abs(it.x1 - it.x2) < 1e-9]
        major = sorted(it.x1 for it in ticks if abs((it.y2 - it.y1) - 4.0) < 1e-9)
        self.assertEqual(len(major), 11)
        self.assertAlmostEqual(major[-1] - major[0], 100.0, places=6)

    # --- QR --------------------------------------------------------------
    def test_qr_decodes_on_every_label_png(self):
        pngs = [p for p in self.written["png"]]
        self.assertGreaterEqual(len(pngs), 12)
        for p in pngs:
            self.assertEqual(decode_qr(p), M.PHONE_URL, p)
        self.assertEqual(decode_qr(os.path.join(self.out, "labels", "trellis-cam-01_ql62_696px.png")), M.PHONE_URL)

    def test_qr_size_quiet_zone_and_ecc(self):
        self.assertEqual(M.PHONE_URL, "http://10.42.0.1/")
        for spec in M.SPECS.values():
            qrs = [it for it in walk(M.build_label(self.cams[0], spec)) if isinstance(it, M.QR)]
            self.assertEqual(len(qrs), 1)
            q = qrs[0]
            self.assertGreaterEqual(q.matrix.shape[0] * q.module, 12.0, spec.name)
            self.assertEqual(q.quiet, 4)
            # quiet zone inside the label
            self.assertGreaterEqual(q.x, 0)
            self.assertGreaterEqual(q.y, 0)
            self.assertLessEqual(q.x + q.size, spec.w)
        self.assertEqual(M.cv2_params().correction_level, cv2.QRCodeEncoder_CORRECT_LEVEL_Q)

    # --- content / legibility -------------------------------------------
    def test_text_at_least_6pt_and_inside_label(self):
        for spec in M.SPECS.values():
            for cam in self.cams:
                for it in walk(M.build_label(cam, spec)):
                    if not isinstance(it, M.Text):
                        continue
                    self.assertGreaterEqual(it.pt, 6.0, (spec.name, it.text))
                    if it.rot == 0:
                        left = it.x - {"start": 0, "middle": it.width / 2, "end": it.width}[it.anchor]
                        self.assertGreaterEqual(left, spec.margin - 0.01, (spec.name, it.text))
                        self.assertLessEqual(left + it.width, spec.w - spec.margin + 0.01, (spec.name, it.text))

    def test_required_content(self):
        texts = " ".join(t.text for t in walk(M.build_label(self.cams[0], M.SPECS["case"]))
                         if isinstance(t, M.Text))
        for s in ("Trellis Cam", "trellis-cam-01", "Trellis-trellis-cam-01", "password store",
                  "Bluetooth", "USB-C", "pin hole", "VENTS", "10.42.0.1"):
            self.assertIn(s, texts)
        # BLE disabled -> no Bluetooth line
        texts2 = " ".join(t.text for t in walk(M.build_label(self.cams[1], M.SPECS["a4-21"]))
                          if isinstance(t, M.Text))
        self.assertNotIn("Bluetooth", texts2)

    def test_default_ssid_and_ble_name_match_device_code(self):
        self.assertEqual(self.cams[1]["hotspot_ssid"], "Trellis-trellis-cam-02")
        self.assertEqual(M.default_ssid("trellis-01"), "Trellis-trellis-01")
        self.assertEqual(M.default_ssid("a b/c"), "Trellis-a-b-c")
        import ble_logic
        for host in ("trellis-cam-01", "raspberrypi", "Trellis.local", "pi 5!", "x" * 40):
            self.assertEqual(M.default_ble_name(host), ble_logic.default_name(host), host)

    def test_long_names_are_never_truncated(self):
        cam = M.clean_camera({"camera_id": "c1", "hotspot_ssid": "Trellis-" + "x" * 24})
        with self.assertRaises(M.LabelError):
            M.build_label(cam, M.SPECS["case"])

    def test_case_size_is_a_parameter(self):
        try:
            M.set_case_size(52, 28)
            spec = M.SPECS["case"]
            self.assertEqual((spec.w, spec.h), (52.0, 28.0))
            items = M.build_label(self.cams[0], spec)
            png = os.path.join(self.tmp.name, "small.png")
            M.render_png(items, spec.w, spec.h, 300).save(png)
            self.assertEqual(decode_qr(png), M.PHONE_URL)
            page = M.sheet_pages(self.cams[:1], "case")[0]
            self.assertTrue(any(isinstance(it, M.Group) for it in page))
            with self.assertRaises(M.LabelError):
                M.set_case_size(30, 20)
        finally:
            M.set_case_size(*M.CASE_DEFAULT)
        self.assertEqual((M.SPECS["case"].w, M.SPECS["case"].h), (58.0, 31.0))

    def test_face_default_and_bar(self):
        self.assertEqual(self.cams[0]["face"], "back")     # classic Pi 5: lid top carries the badge
        self.assertEqual(self.cams[1]["face"], "top")      # zero2w
        txt = lambda c: " ".join(t.text for t in walk(M.build_label(c, M.SPECS["case"])) if isinstance(t, M.Text))
        self.assertNotIn("LENS SIDE", txt(self.cams[0]))
        self.assertIn("VENTS", txt(self.cams[0]))
        top = M.clean_camera({"camera_id": "c1", "face": "top"})
        self.assertIn("LENS SIDE", txt(top))

    def test_yaml_input(self):
        p = os.path.join(self.tmp.name, "c.yaml")
        with open(p, "w", encoding="utf-8") as f:
            f.write("cameras:\n  - camera_id: trellis-cam-09\n    psk: hunter22\n    owner: Plant Lab\n")
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            cams = M.load_cameras(p)
        self.assertEqual(cams[0]["camera_id"], "trellis-cam-09")
        self.assertNotIn("psk", cams[0])
        self.assertTrue(any("psk" in str(x.message) for x in w))

    def test_cli_example_runs(self):
        out = os.path.join(self.tmp.name, "cli")
        with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
            warnings.simplefilter("ignore")
            rc = M.main([os.path.join(ROOT, "hardware", "label", "cameras.example.csv"), "-o", out,
                         "--sizes", "case", "--pdf-dpi", "300"])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(os.path.join(out, "sheet_case.pdf")))


if __name__ == "__main__":
    unittest.main()
