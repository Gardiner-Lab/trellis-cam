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

from _optional import require_modules  # noqa: E402

require_modules("cv2")  # desktop-only: skipped on the Pi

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


def decode_qr_img(img) -> str:
    arr = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    arr = cv2.copyMakeBorder(arr, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    text, _, _ = cv2.QRCodeDetector().detectAndDecode(arr)
    return text


def texts_of(items) -> str:
    return " ".join(t.text for t in walk(items) if isinstance(t, M.Text))


class BioLayoutTest(unittest.TestCase):
    """Slim strip labels for the bio-inspired case and the hang tag (additions; classic sizes untouched)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = os.path.join(cls.tmp.name, "cams.csv")
        with open(src, "w", encoding="utf-8") as f:
            f.write(CSV)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cls.cams = M.load_cameras(src)
            cls.out = os.path.join(cls.tmp.name, "out")
            cls.written = M.generate(cls.cams, cls.out, sizes=("bio-strip", "bio-strip-back", "hang-tag"),
                                     color=True, dpi=300, pdf_dpi=300)
        # worst case the label rules allow: camera ID 17 characters, SSID 25
        cls.long = M.clean_camera({"camera_id": "greenhouse-bay-17", "hotspot_ssid": "Trellis-greenhouse-bay-17",
                                   "ble_name": "Trellis-greenhouse-bay-1"})

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # --- sizes -----------------------------------------------------------
    def test_default_sizes(self):
        s, b, t = (M.LAYOUTS[k] for k in ("bio-strip", "bio-strip-back", "hang-tag"))
        self.assertEqual((s.w, s.h, s.vertical), (58.0, 15.0, False))
        self.assertEqual((b.w, b.h, b.vertical), (10.0, 58.0, True))
        self.assertEqual((t.w, t.h), (50.0, 85.0))
        self.assertEqual(M.TAG_HOLE_D, 5.0)
        # the classic sizes are unchanged and stay out of the new registry
        self.assertEqual(set(M.SPECS), {"case", "ql62", "a4-21"})
        self.assertEqual((M.SPECS["case"].w, M.SPECS["case"].h), (58.0, 31.0))

    def test_strips_fit_bio_faces_with_margin(self):
        for name, face in (("bio-strip", "lid-top"), ("bio-strip-back", "back")):
            sp, (fw, fh) = M.LAYOUTS[name], M.BIO_FACES[face]
            self.assertLessEqual(sp.w + 2 * M.FACE_MARGIN, fw + 1e-9, name)
            self.assertLessEqual(sp.h + 2 * M.FACE_MARGIN, fh + 1e-9, name)
        self.assertEqual(M.label_for_face(63.8, 18.1), (60.5, 15.0))
        self.assertEqual(M.label_for_face(13.4, 62.4), (10.0, 59.0))
        # the side walls take no label
        for face in ("usb-side", "gpio-side"):
            w, h = M.label_for_face(*M.BIO_FACES[face])
            self.assertTrue(min(w, h) < M.STRIP_MIN[1] or max(w, h) < M.STRIP_MIN[0], face)

    def test_brother_ql_strip_fits_printable_width(self):
        self.assertLessEqual(M.LAYOUTS["bio-strip"].w, M.QL_DOTS / 300 * 25.4)
        with Image.open(os.path.join(self.out, "labels", "trellis-cam-01_bio-strip_ql62_696px.png")) as im:
            self.assertEqual(im.width, 696)
            self.assertEqual(decode_qr_img(im), M.PHONE_URL)

    def test_svg_and_png_sizes_in_mm(self):
        for name in ("bio-strip", "bio-strip-back", "hang-tag"):
            spec = M.LAYOUTS[name]
            base = os.path.join(self.out, "labels", f"trellis-cam-01_{name}")
            with open(base + ".svg", encoding="utf-8") as f:
                head = f.read(400)
            self.assertRegex(head, rf'width="{re.escape(M._f(spec.w))}mm" height="{re.escape(M._f(spec.h))}mm"')
            with Image.open(base + ".png") as im:
                self.assertAlmostEqual(im.size[0] / 300 * 25.4, spec.w, delta=0.1)
                self.assertAlmostEqual(im.size[1] / 300 * 25.4, spec.h, delta=0.1)

    def test_sizes_are_parameters(self):
        try:
            M.set_strip_size(56, 14)
            M.set_strip_size(9, 55, name="bio-strip-back")
            M.set_tag_size(48, 82)
            self.assertEqual((M.LAYOUTS["bio-strip"].w, M.LAYOUTS["bio-strip"].h), (56.0, 14.0))
            self.assertTrue(M.LAYOUTS["bio-strip-back"].vertical)
            for name in ("bio-strip", "bio-strip-back", "hang-tag"):
                sp = M.LAYOUTS[name]
                M.build_any(self.long, sp)
                self.assertTrue(M.sheet_pages(self.cams[:1], name, grid="hang-tag-8up" if name == "hang-tag" else None))
            with self.assertRaises(M.LabelError):
                M.set_strip_size(40, 6)
            with self.assertRaises(M.LabelError):
                M.set_tag_size(40, 70)
        finally:
            M.set_strip_size(*M.STRIP_DEFAULT, name="bio-strip")
            M.set_strip_size(*M.BACK_STRIP_DEFAULT, name="bio-strip-back")
            M.set_tag_size(*M.TAG_DEFAULT)
        self.assertEqual((M.LAYOUTS["hang-tag"].w, M.LAYOUTS["hang-tag"].h), (50.0, 85.0))

    def test_tag_sheets(self):
        g8, g2 = M.GRIDS["hang-tag-8up"], M.GRIDS["hang-tag-2up"]
        self.assertEqual(g8.cols * g8.rows, 8)
        self.assertEqual(g2.cols * g2.rows, 2)
        t = M.LAYOUTS["hang-tag"]
        for g in (g8, g2):
            pw, ph = g.page
            self.assertGreaterEqual(g.left, 10)
            self.assertLessEqual(g.left + (g.cols - 1) * g.pitch_x + t.w, pw - 10)
            self.assertLessEqual(g.top + (g.rows - 1) * g.pitch_y + t.h + 4, g.ruler_y if g.ruler_y else ph)
        self.assertGreaterEqual(g8.pitch_x - t.w, 6.0)   # >= 3 mm sealed laminate border each side
        with open(os.path.join(self.out, "sheet_hang-tag-8up.pdf"), "rb") as f:
            box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)", f.read())
        self.assertAlmostEqual(float(box.group(1)), 841.89, delta=1.0)   # A4 landscape
        self.assertAlmostEqual(float(box.group(2)), 595.28, delta=1.0)
        for name in ("sheet_hang-tag-2up.pdf", "sheet_bio-strip.pdf", "sheet_bio-strip-back.pdf"):
            with open(os.path.join(self.out, name), "rb") as f:
                box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)", f.read())
            self.assertAlmostEqual(float(box.group(1)), 595.28, delta=1.0, msg=name)
        page = M.sheet_pages(self.cams, "hang-tag", grid="hang-tag-8up")[0]
        ticks = [it for it in page if isinstance(it, M.Line) and abs(it.x1 - it.x2) < 1e-9
                 and abs((it.y2 - it.y1) - 4.0) < 1e-9]
        self.assertEqual(len(ticks), 11)
        self.assertLessEqual(max(it.y2 for it in ticks), 210.0 - 4.0)

    # --- secrets ---------------------------------------------------------
    def test_no_secret_in_any_output(self):
        files = list(self.written["svg"]) + [os.path.join(self.out, f) for f in os.listdir(self.out)
                                             if f.endswith(".svg")]
        self.assertGreaterEqual(len(files), 12)
        for p in files:
            with open(p, encoding="utf-8") as f:
                txt = f.read()
            self.assertFalse(SECRET in txt or PIN in txt, f"secret found in {p}")
        for cam in self.cams + [self.long]:
            for spec in M.LAYOUTS.values():
                txt = texts_of(M.build_any(cam, spec))
                self.assertNotIn(SECRET, txt)
                self.assertNotIn(PIN, txt)
                self.assertNotRegex(txt.lower(), r"\bpin\s*[:=]")
                for after in re.findall(r"password\s*[:=]\s*(\S+)", txt.lower()):
                    self.assertIn(after, ("see", "lab"))
        self.assertIn("password store", texts_of(M.build_any(self.cams[0], M.LAYOUTS["hang-tag"])))

    # --- QR --------------------------------------------------------------
    def test_strip_qr_decodes_at_300_and_203_dpi(self):
        spec = M.LAYOUTS["bio-strip"]
        mod = M.strip_qr_module(spec)
        self.assertIsNotNone(mod)
        self.assertGreaterEqual(mod, M.QR_MIN_MODULE)
        for cam in (self.cams[0], self.long):
            items = M.build_any(cam, spec)
            q = [it for it in walk(items) if isinstance(it, M.QR)][0]
            self.assertEqual(q.quiet, 4)
            self.assertGreaterEqual(q.x, 0)
            self.assertGreaterEqual(q.y, -1e-9)
            self.assertLessEqual(q.x + q.size, spec.w + 1e-9)
            self.assertLessEqual(q.y + q.size, spec.h + 1e-9)
            for dpi in (300, 203):
                im = M.render_png(items, spec.w, spec.h, dpi)
                self.assertEqual(decode_qr_img(im), M.PHONE_URL, (cam["camera_id"], dpi))
                bw = im.convert("1", dither=Image.Dither.NONE)        # thermal printers are 1-bit
                self.assertEqual(decode_qr_img(bw), M.PHONE_URL, (cam["camera_id"], dpi, "1-bit"))

    def test_qr_min_module_holds_at_203_dpi(self):
        mat = M.qr_matrix(M.PHONE_URL)
        for off in (0.0, 0.04, 0.08, 0.12):   # every sub-dot phase of a 0.125 mm thermal dot
            q = M.QR(off, off * 0.7, M.QR_MIN_MODULE, mat)
            im = M.render_png([q], q.size + 0.3, q.size + 0.3, 203)
            self.assertEqual(decode_qr_img(im), M.PHONE_URL, off)

    def test_back_strip_has_no_qr(self):
        spec = M.LAYOUTS["bio-strip-back"]
        self.assertIsNone(M.strip_qr_module(spec))   # a 10 mm strip needs 0.30 mm modules: fails at 203 dpi
        self.assertFalse([it for it in walk(M.build_any(self.cams[0], spec)) if isinstance(it, M.QR)])
        self.assertIsNone(M.fit_qr_module(10.0))

    def test_tag_qr_decodes_at_300_and_203_dpi(self):
        spec = M.LAYOUTS["hang-tag"]
        for cam in (self.cams[0], self.cams[1], self.long):
            items = M.build_any(cam, spec)
            qrs = [it for it in walk(items) if isinstance(it, M.QR)]
            self.assertEqual(len(qrs), 1)
            self.assertGreaterEqual(qrs[0].module, M.QR_MAX_MODULE)
            for dpi in (300, 203):
                self.assertEqual(decode_qr_img(M.render_png(items, spec.w, spec.h, dpi)), M.PHONE_URL,
                                 (cam["camera_id"], dpi))
        for p in self.written["png"]:
            if "hang-tag" in os.path.basename(p) or "bio-strip_" in os.path.basename(p) \
                    or os.path.basename(p).endswith("bio-strip.png"):
                self.assertEqual(decode_qr(p), M.PHONE_URL, p)

    # --- content ---------------------------------------------------------
    def test_strip_content_and_text_inside(self):
        for name in ("bio-strip", "bio-strip-back"):
            spec = M.LAYOUTS[name]
            for cam in (self.cams[0], self.long):
                items = M.build_any(cam, spec)
                txt = texts_of(items)
                self.assertIn(cam["camera_id"], txt)
                self.assertIn(cam["hotspot_ssid"], txt)
                ids = [t for t in walk(items) if isinstance(t, M.Text) and t.text == cam["camera_id"]]
                self.assertGreaterEqual(ids[0].pt, 9.0, (name, "ID readable at arm's length"))
                for t in walk(items):
                    if not isinstance(t, M.Text):
                        continue
                    self.assertGreaterEqual(t.pt, 6.0, (name, t.text))
                    self.assertEqual(t.rot, -90 if spec.vertical else 0)
                    if t.rot == 0:
                        x0, x1 = t.x, t.x + t.width
                        y0, y1 = t.y - t.pt * M.PT * 0.74, t.y + t.pt * M.PT * 0.22
                    else:   # reads bottom-to-top from (x, y)
                        x0, x1 = t.x - t.pt * M.PT * 0.74, t.x + t.pt * M.PT * 0.22
                        y0, y1 = t.y - t.width, t.y
                    self.assertGreaterEqual(min(x0, y0), 0.5, (name, t.text))
                    self.assertLessEqual(x1, spec.w - 0.5, (name, t.text))
                    self.assertLessEqual(y1, spec.h - 0.5, (name, t.text))

    def test_tag_content(self):
        spec = M.LAYOUTS["hang-tag"]
        items = M.build_any(self.cams[0], spec)
        txt = texts_of(items)
        for s in ("Trellis Cam", "trellis-cam-01", "Trellis-trellis-cam-01", "Password: see lab password store",
                  "10.42.0.1/setup", "setup wizard", "Bluetooth", "USB-C", "pin hole", "DO NOT COVER VENTS",
                  "finger-tight", "Experiment", "Location", "Lab", "Installed", "Notes",
                  "Tray A", "Chamber 2", "Plant Lab", "2026-12-14"):
            self.assertIn(s, txt)
        self.assertTrue(any(isinstance(it, M.Logo) for it in walk(items)))
        # Ø5 hole, centred near the top, clear of the edge
        holes = [it for it in walk(items) if isinstance(it, M.Rect) and abs(it.w - M.TAG_HOLE_D) < 1e-9
                 and abs(it.r - M.TAG_HOLE_D / 2) < 1e-9]
        self.assertEqual(len(holes), 1)
        self.assertAlmostEqual(holes[0].x + holes[0].w / 2, spec.w / 2)
        self.assertGreaterEqual(holes[0].y, 2.5)
        # blank fields become write-in lines; BLE off -> no Bluetooth line
        blank = M.clean_camera({"camera_id": "c1", "ble": "no"})
        items2 = M.build_any(blank, spec)
        self.assertNotIn("Bluetooth", texts_of(items2))
        self.assertGreaterEqual(len([it for it in walk(items2) if isinstance(it, M.Line)
                                     and abs(it.y1 - it.y2) < 1e-9 and it.x2 - it.x1 > 15]), 4)
        for cam in (self.cams[0], self.long, blank):
            for t in walk(M.build_any(cam, spec)):
                if isinstance(t, M.Text):
                    self.assertGreaterEqual(t.pt, 6.0, t.text)
                    left = t.x - {"start": 0, "middle": t.width / 2, "end": t.width}[t.anchor]
                    self.assertGreaterEqual(left, spec.margin - 0.01, t.text)
                    self.assertLessEqual(left + t.width, spec.w - spec.margin + 0.01, t.text)
                    self.assertLessEqual(t.y, spec.h - spec.margin, t.text)

    def test_long_names_are_never_truncated(self):
        cam = M.clean_camera({"camera_id": "c1", "hotspot_ssid": "Trellis-" + "x" * 60})
        for spec in M.LAYOUTS.values():
            with self.assertRaises(M.LabelError, msg=spec.name):
                M.build_any(cam, spec)

    # --- presets / CLI ---------------------------------------------------
    def test_layout_presets(self):
        self.assertEqual(M.LAYOUT_PRESETS["classic"], ["case", "ql62", "a4-21"])
        self.assertEqual(M.LAYOUT_PRESETS["bio"], ["bio-strip", "hang-tag"])
        for sizes in M.LAYOUT_PRESETS.values():
            for s in sizes:
                M.spec_of(s)

    def _cli(self, *args):
        out = os.path.join(self.tmp.name, "cli_" + "_".join(a.strip("-") for a in args if a.startswith("-")))
        with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            warnings.simplefilter("ignore")
            rc = M.main([os.path.join(ROOT, "hardware", "label", "cameras.example.csv"), "-o", out,
                         "--pdf-dpi", "300", *args])
        return rc, out

    def test_cli_layout_bio(self):
        rc, out = self._cli("--layout", "bio")
        self.assertEqual(rc, 0)
        names = set(os.listdir(out))
        for n in ("sheet_bio-strip.pdf", "sheet_hang-tag-8up.pdf", "sheet_hang-tag-2up.pdf"):
            self.assertIn(n, names)
        self.assertNotIn("sheet_case.pdf", names)    # --layout alone replaces the default sizes
        self.assertIn("trellis-cam-01_bio-strip_ql62_696px.png", os.listdir(os.path.join(out, "labels")))

    def test_cli_layout_options(self):
        try:
            rc, out = self._cli("--layout", "hang-tag,bio-strip-back", "--sizes", "case", "--tag-sheets", "2",
                                "--back-strip-size", "10x56", "--tag-size", "50x82")
            self.assertEqual(rc, 0)
            names = set(os.listdir(out))
            self.assertTrue({"sheet_case.pdf", "sheet_hang-tag-2up.pdf", "sheet_bio-strip-back.pdf"} <= names)
            self.assertNotIn("sheet_hang-tag-8up.pdf", names)
            self.assertEqual(M.LAYOUTS["bio-strip-back"].h, 56.0)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self._cli("--layout", "nope")
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self._cli("--layout", "bio", "--strip-size", "20x5")
        finally:
            M.set_strip_size(*M.STRIP_DEFAULT, name="bio-strip")
            M.set_strip_size(*M.BACK_STRIP_DEFAULT, name="bio-strip-back")
            M.set_tag_size(*M.TAG_DEFAULT)
            M.set_case_size(*M.CASE_DEFAULT)


if __name__ == "__main__":
    unittest.main()
