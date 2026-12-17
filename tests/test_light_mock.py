"""Trellis-CAM Light: the desktop mock server (light/tools/mock_server.py) and data compatibility.

* The Light writes the Pi's captures.csv / events.csv / skipped.csv headers and the Pi's folder
  layout; check the headers against the device code and that the desktop tools (renderer frame
  discovery, dashboard library) read a Light-layout card folder.
* The mock server serves the firmware's pages and a fake JSON API (used for UI screenshots).

    .venv/Scripts/python -m unittest tests.test_light_mock
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "light" / "tools"))
sys.path.insert(0, str(REPO / "desktop"))
sys.path.insert(0, str(REPO / "device"))
sys.path.insert(0, str(HERE))

from _optional import require_modules  # noqa: E402

require_modules("PIL")

import mock_server  # noqa: E402

LOGIC_CPP = REPO / "light" / "firmware" / "src" / "logic" / "logic.cpp"


def _cpp_fields(name: str) -> list:
    """The column list of a const char* array in the firmware's logic.cpp."""
    import re
    src = LOGIC_CPP.read_text(encoding="utf-8")
    m = re.search(name + r"\[\]\s*=\s*\{(.*?)\};", src, re.S)
    return re.findall(r'"([^"]+)"', m.group(1))


class CsvCompatibility(unittest.TestCase):
    def test_capture_header_matches_pi(self):
        from trellis_cam import autoadjust
        import ast
        # capture.CSV_FIELDS without importing capture.py (it pulls in the camera stack)
        tree = ast.parse((REPO / "device" / "trellis_cam" / "capture.py").read_text(encoding="utf-8"))
        pi = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "CSV_FIELDS":
                pi = [e.value for e in node.value.elts if isinstance(e, ast.Constant)]
        self.assertIsNotNone(pi)
        pi = pi + list(autoadjust.CSV_FIELDS)
        self.assertEqual(_cpp_fields("CAPTURE_CSV_FIELDS"), pi)
        self.assertEqual(mock_server.CAPTURE_FIELDS, pi)

    def test_event_and_skip_headers_match_pi(self):
        import ast
        tree = ast.parse((REPO / "device" / "trellis_cam" / "capture.py").read_text(encoding="utf-8"))
        consts = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.List):
                name = getattr(node.targets[0], "id", "")
                consts[name] = [e.value for e in node.value.elts if isinstance(e, ast.Constant)]
        self.assertEqual(_cpp_fields("EVENT_CSV_FIELDS"), consts["EVENT_CSV_FIELDS"])
        self.assertEqual(_cpp_fields("SKIP_CSV_FIELDS"), consts["SKIP_CSV_FIELDS"])

    def test_row_format_matches_firmware_unit_test(self):
        # the same row the C++ unit test pins (test/test_logic/test_logic.cpp, test_csv)
        row = mock_server.capture_row(1797461100, -8 * 3600, "2026-12-16/Trellis-LIGHT1_20261216T224500Z.jpg",
                                      "schedule", 0.25)
        self.assertEqual(row, "2026-12-16T22:45:00Z,2026-12-16T14:45:00-08:00,2026-12-16/Trellis-LIGHT1_20261216T224500Z.jpg,"
                              "schedule,,,,,,,,,0.25,sd,,,,auto,auto,manual,,,,,,,,,\r\n")


class DesktopIngest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="light-ds-"))
        self.cam = mock_server.make_dataset(self.tmp, "Trellis-LIGHT1", days=2, per_day=3)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_layout(self):
        self.assertTrue((self.cam / "captures.csv").is_file())
        days = sorted(p.name for p in self.cam.iterdir() if p.is_dir() and not p.name.startswith("."))
        self.assertEqual(len(days), 2)
        with open(self.cam / "captures.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 6)
        for r in rows:
            self.assertTrue((self.cam / r["file"]).is_file(), r["file"])
            self.assertEqual(r["storage"], "sd")
            self.assertEqual(r["focus_mode"], "manual")
            self.assertTrue((self.cam / ".thumbs" / r["file"]).is_file())

    def test_renderer_discovers_frames_with_sidecar_times(self):
        require_modules("cv2")
        from trellis_render.frames import discover
        frames = discover(self.cam)
        self.assertEqual(len(frames), 6)
        self.assertTrue(all(f.ts_source == "sidecar" for f in frames))
        self.assertEqual(frames[0].ts_local.utcoffset().total_seconds(), -8 * 3600)
        self.assertEqual(frames[0].trigger, "schedule")

    def test_dashboard_library_reads_card_folder(self):
        require_modules("cv2", "trellis_dashboard.library")
        from trellis_dashboard.library import Dataset, find_datasets, read_events, read_skipped
        found = find_datasets(self.tmp)
        self.assertIn(self.cam.resolve(), [p.resolve() for p in found])
        ds = Dataset(self.cam, self.tmp).load()
        self.assertEqual(ds.camera_id, "Trellis-LIGHT1")
        self.assertEqual(len(ds.records), 6)
        self.assertEqual(ds.records[0]["w"], 400)
        self.assertTrue(ds.summary()["has_captures_csv"])
        self.assertEqual(len(read_skipped(self.cam / "skipped.csv")), 1)
        self.assertGreaterEqual(len(read_events(self.cam / "events.csv")), 3)


class MockServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="light-mock-"))
        cls.srv, cls.mock = mock_server.make_server(0, cls.tmp, "fresh")
        cls.port = cls.srv.server_address[1]
        cls.th = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.th.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def req(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                   headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_pages_and_assets(self):
        for p in ("/", "/setup", "/static/app.js", "/static/setup.js", "/static/common.js", "/static/cam.css",
                  "/static/trellis.css", "/static/light.css", "/static/icons.svg"):
            code, body = self.req(p)
            self.assertEqual(code, 200, p)
            self.assertGreater(len(body), 100, p)
        _, html = self.req("/")
        import re
        # offline: no external scripts, styles, images or links (the hotspot has no internet)
        self.assertEqual(re.findall(rb'(?:src|href)="(?:https?:)?//[^"]*"', html), [])

    def test_flow_clock_start_capture(self):
        code, b = self.req("/api/status")
        st = json.loads(b)
        self.assertEqual(st["time_source"], "unset")
        self.assertEqual(st["state"], "paused")
        code, b = self.req("/api/schedule", {"enabled": True})
        self.assertEqual(code, 409)  # clock not set yet
        self.assertIn("clock", json.loads(b)["error"])
        import time as _t
        code, b = self.req("/api/time", {"epoch_ms": int(_t.time() * 1000), "tz_posix": "STD8DST,M3.2.0,M11.1.0",
                                         "tz_name": "America/Los_Angeles"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(b)["set"])
        self.assertEqual(self.req("/api/schedule", {"enabled": True})[0], 200)
        code, b = self.req("/api/capture", {})
        self.assertEqual(code, 200, b)
        f = json.loads(b)["file"]
        self.assertEqual(self.req("/photos/" + f)[0], 200)
        self.assertEqual(self.req("/thumbs/" + f)[0], 200)
        code, b = self.req("/api/days")
        self.assertEqual(json.loads(b)["days"][0]["count"], 1)
        code, b = self.req("/files/captures.csv")
        self.assertTrue(b.startswith(b"timestamp_utc,timestamp_local,file,trigger"))

    def test_hostname_rule(self):
        self.assertEqual(mock_server.host_from_id("Trellis-LIGHT1"), "trellis-light1")
        self.assertEqual(mock_server.host_from_id("Lab_Cam.2"), "lab-cam-2")
        self.assertEqual(mock_server.host_from_id("--"), "trellis-light")
        st = json.loads(self.req("/api/status")[1])
        self.assertEqual(st["wifi"]["hostname"], "trellis-light1.local")

    def test_config_validation(self):
        code, b = self.req("/api/config", {"schedule": {"interval_seconds": 10}})
        self.assertEqual(code, 400)
        code, b = self.req("/api/config", {"camera_id": "bad name"})
        self.assertEqual(code, 400)
        code, b = self.req("/api/config", {"camera": {"vflip": True}})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(b)["changed"], "camera")
        self.assertEqual(self.req("/photos/../../etc/passwd")[0], 400)


if __name__ == "__main__":
    unittest.main()
