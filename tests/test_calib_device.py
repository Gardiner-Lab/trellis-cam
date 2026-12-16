"""Device side of the measurement-calibration wizard (/calibrate, /api/calib/*), with the mock
camera; no Raspberry Pi needed.

    .venv/Scripts/python -m unittest discover -s tests -p "test_calib_device.py"
"""
from __future__ import annotations

import copy
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device"))

from trellis_cam import calib_capture, web  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402
from trellis_cam.config import DEFAULTS, deep_merge  # noqa: E402


class FakeService:
    """Just enough of CaptureService for web.create_app + the calibration blueprint."""

    def __init__(self, data_dir: Path, usb_dir: Path = None):
        self.sd = data_dir
        self.usb = usb_dir
        self.mock = True
        self._cfg = deep_merge(copy.deepcopy(DEFAULTS), {
            "camera_id": "cam1", "data_dir": str(data_dir),
            "camera": {"resolution": [640, 360], "raw": {"enabled": True},
                       "focus": {"mode": "manual", "lens_position": 2.0}}})
        self.camera = MockCamera()
        self.camera.configure(self._cfg["camera"], self._cfg["live"])
        self._capture_lock = threading.Lock()
        self.events = []

    @property
    def cfg(self):
        return copy.deepcopy(self._cfg)

    @property
    def data_dir(self):
        return self.sd

    @property
    def active_dir(self):
        return self.usb if self.usb is not None else self.sd

    def storage_roots(self):
        return ([("usb", self.usb)] if self.usb is not None else []) + [("sd", self.sd)]

    def update_config(self, patch):
        self._cfg = deep_merge(self._cfg, patch)
        return self.cfg

    def log_event(self, event, details=None, media=None):
        self.events.append((event, details))

    def status(self):
        return {"camera_id": "cam1", "mock": True, "enabled": False, "time_synced": True}

    def read_events(self, n=50):
        return []


class _Base(unittest.TestCase):
    usb = False

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis_calib_dev_"))
        self.sd = self.tmp / "sd"
        self.sd.mkdir()
        usb = None
        if self.usb:
            usb = self.tmp / "usb" / "trellis-data" / "cam1"
            usb.mkdir(parents=True)
        self.svc = FakeService(self.sd, usb)
        self.app = web.create_app(self.svc)
        self.app.testing = True
        self.c = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def new_session(self):
        r = self.c.post("/api/calib/sessions", json={"note": "test"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()["session_id"]

    def capture(self, sid, step, params=None):
        return self.c.post(f"/api/calib/sessions/{sid}/capture", json={"step": step, "params": params or {}})


class TestWizardApi(_Base):
    def test_page_and_info(self):
        r = self.c.get("/calibrate")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Measurement calibration", r.get_data(as_text=True))
        self.assertIn("no-store", r.headers["Cache-Control"])
        info = self.c.get("/api/calib/info").get_json()
        self.assertTrue(info["raw_enabled"])
        self.assertEqual(info["sensor_model"], "mock")
        self.assertEqual(info["pattern"], [9, 6])
        self.assertEqual(info["medium"], "sd")
        self.assertIn('href="/calibrate"', self.c.get("/?nosetup=1").get_data(as_text=True))

    def test_capture_is_tagged_and_kept_apart(self):
        sid = self.new_session()
        sdir = self.sd / "_calibration" / sid
        self.assertTrue((sdir / "session.json").is_file())
        self.assertEqual(self.svc.events[0][0], "calibration_session_start")
        r = self.capture(sid, "scale", {"height_mm": 40, "label": "canopy", "bar_measured_mm": 119.5})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        rec = r.get_json()
        self.assertTrue(rec["name"].startswith("scale_01_cam1_"))
        side = json.loads((sdir / rec["name"].replace(".jpg", ".json")).read_text(encoding="utf-8"))
        self.assertEqual(side["trigger"], "calibration")
        self.assertEqual(side["calib_step"], "scale")
        self.assertEqual(side["calib_session"], sid)
        self.assertEqual(side["calib_params"], {"height_mm": 40.0, "label": "canopy", "bar_measured_mm": 119.5})
        self.assertEqual(side["resolution"], [640, 360])
        self.assertTrue(side["raw_file"].endswith(".dng"))
        self.assertTrue((sdir / side["raw_file"]).is_file())
        self.assertTrue((sdir / ".thumbs" / rec["name"]).is_file())
        self.assertIn("checks", side["sanity"])
        # nothing in the timelapse: no day folder, no captures.csv row, not in the gallery
        self.assertFalse((self.sd / "captures.csv").exists())
        self.assertEqual([p.name for p in self.sd.iterdir()], ["_calibration"])
        self.assertEqual(self.c.get("/api/days").get_json()["days"], [])
        r2 = self.capture(sid, "scale", {"label": "soil", "height_mm": 0})
        self.assertTrue(r2.get_json()["name"].startswith("scale_02_"))
        sess = self.c.get(f"/api/calib/sessions/{sid}").get_json()
        self.assertEqual(sess["counts"]["scale"], 2)
        self.assertEqual(len(sess["shots"]), 2)
        for key in ("url", "thumb_url"):
            r = self.c.get(sess["shots"][0][key])
            self.assertEqual(r.status_code, 200)
            r.close()

    def test_finish_zip_and_delete(self):
        sid = self.new_session()
        name = self.capture(sid, "flat").get_json()["name"]
        self.capture(sid, "dark")
        r = self.c.post(f"/api/calib/sessions/{sid}/finish", json={"params": {"zones": [0, 4, 8]}, "skipped": ["colour"]})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        meta = r.get_json()["meta"]
        self.assertIsNotNone(meta["finished_utc"])
        self.assertEqual(meta["skipped_steps"], ["colour"])
        self.assertEqual(self.svc.events[-1][0], "calibration_session")
        self.assertEqual(self.capture(sid, "flat").status_code, 409)  # finished sessions are closed
        z = self.c.get(f"/calib/download/{sid}.zip")
        self.assertEqual(z.status_code, 200)
        names = zipfile.ZipFile(io.BytesIO(z.data)).namelist()
        self.assertIn(f"_calibration/{sid}/session.json", names)
        self.assertIn(f"_calibration/{sid}/{name}", names)
        self.assertFalse(any(n.endswith(".dng") for n in names))
        zr = zipfile.ZipFile(io.BytesIO(self.c.get(f"/calib/download/{sid}.zip?raw=1").data)).namelist()
        self.assertTrue(any(n.endswith(".dng") for n in zr))
        d = self.c.post(f"/api/calib/sessions/{sid}/delete", json={"name": name})
        self.assertEqual(d.status_code, 200)
        self.assertFalse((self.sd / "_calibration" / sid / name).exists())
        self.assertFalse((self.sd / "_calibration" / sid / name.replace(".jpg", ".dng")).exists())

    def test_validation(self):
        sid = self.new_session()
        self.assertEqual(self.capture(sid, "selfie").status_code, 400)
        self.assertEqual(self.capture(sid, "scale", {"height_mm": "high"}).status_code, 400)
        self.assertEqual(self.capture(sid, "scale", {"evil": 1}).status_code, 400)
        self.assertEqual(self.capture(sid, "reference", {"roi": [0.5, 0.5, 0.2, 0.2]}).status_code, 400)
        self.assertEqual(self.c.post(f"/api/calib/sessions/{sid}/capture", data="x").status_code, 400)
        self.assertEqual(self.c.post("/api/calib/sessions", json={"note": "x" * 500}).status_code, 400)

    def test_no_path_traversal(self):
        sid = self.new_session()
        (self.sd / "secret.jpg").write_bytes(b"\xff\xd8secret")
        (self.sd / "_calibration" / "secret.json").write_text("{}")
        name = self.capture(sid, "colour").get_json()["name"]
        bad_get = [f"/calib/files/{sid}/..%2F..%2Fsecret.jpg", f"/calib/files/{sid}/../../secret.jpg",
                   f"/calib/files/{sid}/session.json", f"/calib/files/..%2F{sid}/{name}",
                   "/calib/files/../secret.jpg", f"/calib/thumbs/{sid}/..%2F..%2F..%2Fsecret.jpg",
                   "/api/calib/sessions/..%2F..", "/api/calib/sessions/20261201T000000Z",
                   "/calib/download/..%2F..%2Fsd.zip", f"/calib/files/{sid}/{name}%00.jpg",
                   f"/calib/files/{sid}/C:%5Csecret.jpg"]
        for url in bad_get:
            with self.subTest(url=url):
                r = self.c.get(url)
                self.assertIn(r.status_code, (400, 404))
                r.close()
        for nm in ("../../secret.jpg", "..\\secret.jpg", "/etc/passwd", "session.json", name.replace(".jpg", ".json")):
            with self.subTest(delete=nm):
                self.assertIn(self.c.post(f"/api/calib/sessions/{sid}/delete", json={"name": nm}).status_code, (400, 404))
        self.assertIn(self.c.post("/api/calib/sessions/..%2F..%2Fsd/capture", json={"step": "flat"}).status_code, (400, 404))
        self.assertTrue((self.sd / "secret.jpg").exists())


class TestFocusLock(_Base):
    """auto-adjust's daily autofocus moves the lens: the wizard and Status warn and offer a lock."""

    def test_daily_focus_warning_and_lock(self):
        self.svc.update_config({"camera": {"auto_adjust": {"focus": "daily"}}})
        fs = self.c.get("/api/calib/info").get_json()["focus_status"]
        self.assertTrue(fs["daily"])
        self.assertFalse(fs["warn"])  # Status only warns once a calibration exists
        self.assertIn("Lock focus", fs["message"])
        sid = self.new_session()
        self.capture(sid, "scale", {"height_mm": 0})
        fin = self.c.post(f"/api/calib/sessions/{sid}/finish", json={}).get_json()
        self.assertTrue(fin["focus_status"]["warn"])
        self.assertEqual(fin["meta"]["lens_position"], 2.0)
        self.assertEqual(fin["meta"]["auto_adjust_focus"], "daily")
        js = self.c.get("/calib/status.js")
        self.assertIn("calib-focus-warn", js.get_data(as_text=True))
        js.close()
        self.assertIn('id="calib-focus-warn"', self.c.get("/?nosetup=1").get_data(as_text=True))
        self.assertEqual(self.c.post("/api/calib/lock_focus", data="x").status_code, 400)
        r = self.c.post("/api/calib/lock_focus", json={"source": "status"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.svc.cfg["camera"]["auto_adjust"]["focus"], "locked")
        self.assertFalse(r.get_json()["focus"]["warn"])
        self.assertIsNone(r.get_json()["warning"])  # focus mode is manual in this config
        ev, det = self.svc.events[-1]
        self.assertEqual(ev, "calibration_focus_lock")
        self.assertEqual((det["from"], det["source"]), ("daily", "status"))
        self.assertFalse(self.c.get("/api/calib/focus").get_json()["warn"])

    def test_lock_with_real_service_logs_config_change(self):
        """Through CaptureService._apply_config: one events.csv row with the diff."""
        import csv as _csv

        import yaml
        from trellis_cam.capture import CaptureService
        cfg_path = self.tmp / "config.yaml"
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({"camera_id": "cam1", "data_dir": str(self.tmp / "real"),
                            "camera": {"resolution": [640, 360], "focus": {"mode": "manual", "lens_position": 2.0},
                                       "auto_adjust": {"focus": "daily"}},
                            "storage": {"min_free_mb": 0, "usb": {"enabled": False}},
                            "live": {"width": 320, "height": 180}}, f)
        cam = MockCamera()
        cam.af_supported = True
        svc = CaptureService(cfg_path, cam, mock=True)
        try:
            c = web.create_app(svc).test_client()
            self.assertEqual(svc.cfg["camera"]["auto_adjust"]["focus"], "daily")
            self.assertTrue(c.get("/api/calib/focus").get_json()["daily"])
            r = c.post("/api/calib/lock_focus", json={})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertEqual(svc.cfg["camera"]["auto_adjust"]["focus"], "locked")
            with open(svc.data_dir / "events.csv", encoding="utf-8", newline="") as f:
                rows = [x for x in _csv.DictReader(f) if x["event"] == "calibration_focus_lock"]
            self.assertEqual(len(rows), 1)
            self.assertIn("camera.auto_adjust.focus", rows[0]["details"])
        finally:
            svc.stop()
            cam.close()


class TestUsbMedium(_Base):
    usb = True

    def test_session_goes_to_active_medium(self):
        sid = self.new_session()
        self.assertTrue((self.svc.usb / "_calibration" / sid / "session.json").is_file())
        self.assertFalse((self.sd / "_calibration").exists())
        self.assertEqual(self.capture(sid, "flat").status_code, 200)
        lst = self.c.get("/api/calib/sessions").get_json()["sessions"]
        self.assertEqual(lst[0]["medium"], "usb")
        # the stick goes away: the session can't be found any more, nothing is written to SD
        self.svc.usb, old = None, self.svc.usb
        self.assertEqual(self.capture(sid, "flat").status_code, 404)
        self.assertFalse((self.sd / "_calibration").exists())
        del old


class TestSanityChecks(unittest.TestCase):
    def _board(self):
        img = np.full((360, 640), 190, np.uint8)
        sq = 22
        for j in range(7):
            for i in range(10):
                if (i + j) % 2 == 0:
                    img[40 + j * sq:40 + (j + 1) * sq, 30 + i * sq:30 + (i + 1) * sq] = 25
        return Image.fromarray(img).convert("RGB")

    def test_checkerboard_zones_guess(self):
        out = calib_capture.sanity_check("distortion", self._board(), {})
        self.assertGreaterEqual(out["corners"], 20)
        self.assertIn(0, out["zones_guess"])  # board is in the top-left of the frame
        self.assertNotIn(8, out["zones_guess"])

    def test_plain_frames(self):
        grey = Image.new("RGB", (640, 360), (128, 128, 128))
        self.assertEqual(calib_capture.sanity_check("distortion", grey, {})["corners"], 0)
        self.assertEqual(calib_capture.sanity_check("flat", grey, {})["checks"][0]["level"], "ok")
        dark = calib_capture.sanity_check("dark", Image.new("RGB", (64, 36), (2, 2, 2)), {})
        self.assertEqual(dark["checks"][0]["level"], "ok")
        notdark = calib_capture.sanity_check("dark", grey, {})
        self.assertEqual(notdark["checks"][0]["level"], "warn")
        clipped = calib_capture.sanity_check("colour", Image.new("RGB", (64, 36), (255, 255, 255)), {})
        self.assertTrue(any("clipped" in c["msg"] for c in clipped["checks"]))
        ref = calib_capture.sanity_check("reference", grey, {"roi": [0.1, 0.1, 0.3, 0.3]})
        self.assertEqual(ref["reference_rgb"], [128.0, 128.0, 128.0])


if __name__ == "__main__":
    unittest.main()
