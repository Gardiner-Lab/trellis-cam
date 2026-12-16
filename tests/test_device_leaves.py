"""Leaf check on the device (leaves.py): rules, results file, review verdicts, web endpoints."""
import csv
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device"))

from trellis_cam import leaves  # noqa: E402

SQ = [0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6]  # 0.04 of the crop
DOT = [0.50, 0.50, 0.52, 0.50, 0.52, 0.52]     # 0.0002 of the crop


def crop(pot, t, n, pts=SQ, group="e1"):
    return {"pot": pot, "stem": f"{group}_{t:03d}", "group": group, "time": f"{t:03d}",
            "leaves": [{"points": list(pts), "score": 0.9} for _ in range(n)]}


def tray(counts, times=6, **special):
    """20-ish pots x times photos; counts = {pot: leaves}; special = {pot: [leaves per time]}."""
    out = []
    for t in range(times):
        for pot, n in counts.items():
            out.append(crop(pot, t, special[pot][t] if pot in special else n))
    return out


class RulesTest(unittest.TestCase):
    def test_polygon_area(self):
        self.assertAlmostEqual(leaves.polygon_area(SQ), 0.04)

    def test_few_leaves_and_tiny_plant(self):
        crops = tray({"A1": 4, "A2": 4, "A3": 4, "A4": 2, "A5": 3})
        crops += [crop("A6", t, 4, DOT) for t in range(6)]
        rows = leaves.flag_crops(crops)
        by = {}
        for r in rows:
            by.setdefault(r["pot"], set()).update(r["reasons"])
        self.assertEqual(by["A1"], set())
        self.assertEqual(by["A5"], set())            # one fewer than the tray is not flagged
        self.assertEqual(by["A4"], {"few_leaves"})
        self.assertEqual(by["A6"], {"tiny_plant"})
        pots = {p["pot"]: p for p in leaves.flag_pots(rows)}
        self.assertTrue(pots["A4"]["flagged"] and pots["A6"]["flagged"])
        self.assertFalse(pots["A1"]["flagged"])
        self.assertEqual([p["pot"] for p in leaves.flag_pots(rows)][:2], ["A4", "A6"])  # flagged first

    def test_no_plant_drop_and_spike(self):
        crops = tray({"A1": 4, "A2": 4, "A3": 4, "A4": 4, "A5": 4},
                     A4=[4, 4, 4, 3, 4, 4], A5=[4, 5, 4, 4, 4, 0])
        r = {(x["pot"], x["time"]): x["reasons"] for x in leaves.flag_crops(crops)}
        self.assertEqual(r[("A4", "003")], ["count_drop"])
        self.assertEqual(r[("A5", "001")], ["count_spike"])
        self.assertIn("no_plant", r[("A5", "005")])
        self.assertEqual(r[("A1", "003")], [])
        pots = {p["pot"]: p for p in leaves.flag_pots(leaves.flag_crops(crops))}
        self.assertFalse(pots["A4"]["flagged"])      # one odd photo does not flag the pot
        self.assertEqual(pots["A4"]["flagged_crops"], 1)

    def test_same_flags_as_the_desktop_script(self):
        sys.path.insert(0, str(ROOT / "desktop" / "trellis_leaves"))
        import flag as desktop
        crops = tray({"A1": 4, "A2": 4, "A3": 4, "A4": 2, "A5": 4}, A5=[4, 5, 4, 3, 4, 0])
        crops += [crop("A6", t, 4, DOT) for t in range(6)]
        side = 300
        preds = {f"{c['stem']}_{c['pot']}.jpg": [{"points": [v * side for v in lf["points"]]} for lf in c["leaves"]]
                 for c in crops}
        manifest = [{"file": f"{c['stem']}_{c['pot']}.jpg", "split": "train", "seq": c["group"], "pot": c["pot"],
                     "frame": c["time"], "x1": 0, "x2": side} for c in crops]
        d = {(r["pot"], r["frame"]): r["reasons"] for r in desktop.flag_crops(preds, manifest)}
        v = {(r["pot"], r["time"]): "+".join(r["reasons"]) for r in leaves.flag_crops(crops)}
        self.assertEqual(d, v)
        self.assertTrue(any(v.values()))


class ValidateTest(unittest.TestCase):
    def test_accepts_and_trims(self):
        doc = leaves.validate({"model": "m", "crops": [dict(crop("A1", 0, 2), extra="x")]})
        self.assertEqual(set(doc["crops"][0]), {"pot", "stem", "group", "time", "leaves"})

    def test_rejects_bad_input(self):
        bad = [[], {"crops": "x"}, {"crops": [crop("a1", 0, 1)]}, {"crops": [dict(crop("A1", 0, 1), stem="../x")]},
               {"crops": [crop("A1", 0, 1), crop("A1", 0, 1)]},
               {"crops": [dict(crop("A1", 0, 0), leaves=[{"points": [0.1, 0.2, 0.3]}])]},
               {"crops": [dict(crop("A1", 0, 0), leaves=[{"points": [5, 5, 6, 5, 6, 6]}])]}]
        for doc in bad:
            with self.assertRaises(ValueError, msg=repr(doc)[:60]):
                leaves.validate(doc)


class WebTest(unittest.TestCase):
    def setUp(self):
        import yaml
        from trellis_cam.camera import MockCamera
        from trellis_cam.capture import CaptureService
        from trellis_cam import web

        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-leaves-"))
        self.data = self.tmp / "data"
        cfgp = self.tmp / "config.yaml"
        cfgp.write_text(yaml.safe_dump({
            "camera_id": "test-cam", "data_dir": str(self.data),
            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": {"enabled": False}},
            "live": {"width": 320, "height": 180}}))
        self.camera = MockCamera()
        self.service = CaptureService(cfgp, self.camera, mock=True)
        self.client = web.create_app(self.service).test_client()
        self.doc = {"model": "LeafNet", "created_utc": "2026-12-16T12:00:00Z",
                    "crops": tray({"A1": 4, "A2": 4, "A3": 4, "A4": 2})}

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, doc=None):
        return self.client.post("/api/leaves/import", data=json.dumps(doc or self.doc), content_type="application/json")

    def test_no_results_means_hidden(self):
        j = self.client.get("/api/leaves").get_json()
        self.assertEqual((j["ok"], j["available"]), (True, False))
        self.assertEqual(self.client.get("/leaves.js").status_code, 200)
        self.assertIn(b'id="leaves-card"', self.client.get("/?nosetup=1").data)

    def test_import_status_and_examples(self):
        r = self.put()
        self.assertEqual((r.status_code, r.get_json()["crops"]), (200, 24))
        self.assertTrue((self.data / "leaves" / "leaves.json").is_file())
        j = self.client.get("/api/leaves").get_json()
        self.assertEqual((j["n_pots"], j["n_flagged"], j["n_unchecked"]), (4, 1, 1))
        a4 = j["pots"][0]
        self.assertEqual((a4["pot"], a4["flagged"], a4["flagged_crops"]), ("A4", True, 6))
        self.assertEqual(a4["reason_text"], ["fewer leaves than the rest of the tray"])
        self.assertEqual(len(a4["examples"]), 3)
        self.assertEqual(len(a4["examples"][0]["outlines"]), 2)
        self.assertFalse(a4["examples"][0]["has_crop"])
        self.assertEqual(j["pots"][1]["examples"], [])

    def test_import_rejects_junk(self):
        self.assertEqual(self.put({"crops": [{"pot": "nope"}]}).status_code, 400)
        r = self.client.post("/api/leaves/import", data="not json", content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse((self.data / "leaves" / "leaves.json").exists())

    def test_crop_is_served_only_from_the_pots_folder(self):
        self.put()
        d = self.data / "pots" / "A4"
        d.mkdir(parents=True)
        (d / "e1_000.jpg").write_bytes(b"\xff\xd8jpeg")
        (self.data / "secret.jpg").write_bytes(b"x")
        self.assertEqual(self.client.get("/leaves/crop/A4/e1_000.jpg").data, b"\xff\xd8jpeg")
        self.assertTrue(self.client.get("/api/leaves").get_json()["pots"][0]["examples"][0]["has_crop"])
        for url in ("/leaves/crop/A4/missing.jpg", "/leaves/crop/A4/..%2F..%2Fsecret.jpg",
                    "/leaves/crop/secret/e1_000.jpg", "/leaves/crop/a4/e1_000.jpg", "/leaves/crop/A4/e1_000.png"):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_review_is_kept_and_reset_by_new_results(self):
        self.put()
        post = lambda body: self.client.post("/api/leaves/review", data=json.dumps(body), content_type="application/json")
        self.assertEqual(post({"pot": "A4", "status": "wrong"}).status_code, 200)
        j = self.client.get("/api/leaves").get_json()
        self.assertEqual((j["pots"][0]["review"]["status"], j["n_unchecked"]), ("wrong", 0))
        self.assertEqual(post({"pot": "Z9", "status": "ok"}).status_code, 400)
        self.assertEqual(post({"pot": "A4", "status": "maybe"}).status_code, 400)
        self.assertEqual(post({"pot": "A4", "status": None}).status_code, 200)
        self.assertIsNone(self.client.get("/api/leaves").get_json()["pots"][0]["review"])
        post({"pot": "A4", "status": "ok"})
        self.put(dict(self.doc, created_utc="2026-12-17T12:00:00Z"))
        self.assertIsNone(self.client.get("/api/leaves").get_json()["pots"][0]["review"])

    def test_newest_results_file_on_any_medium_wins(self):
        self.put()
        lc = self.service.leaves
        self.assertEqual(lc.status()["n_pots"], 4)
        p = self.data / "leaves" / "leaves.json"
        p.write_text("{broken")
        self.assertFalse(lc.status()["available"])


if __name__ == "__main__":
    unittest.main()
