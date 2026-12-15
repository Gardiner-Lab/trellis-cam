"""Tests for device/trellis_cam/web.py using a fake CaptureService (no camera needed).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_web*.py"
"""

import contextlib
import copy
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "device"))

from trellis_cam import web  # noqa: E402
from trellis_cam.config import DEFAULTS, deep_merge  # noqa: E402

DAY = "2026-12-01"
STEMS = ["cam1_20261201T080000Z", "cam1_20261201T081000Z"]


def fake_jpeg(tag: bytes) -> bytes:
    return b"\xff\xd8\xff\xe0" + tag + b"\xff\xd9"


class FakeCamera:
    def __init__(self, frames=3, infinite=False):
        self.n = frames
        self.infinite = infinite
        self.entered = 0
        self.exited = 0

    def preview_jpeg(self, width):
        return fake_jpeg(b"preview-%d" % width)

    @contextlib.contextmanager
    def live_stream(self):
        self.entered += 1
        try:
            def frames():
                i = 0
                while self.infinite or i < self.n:
                    yield fake_jpeg(b"frame-%d" % i)
                    i += 1

            yield frames()
        finally:
            self.exited += 1


class FakeService:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.cfg = deep_merge(DEFAULTS, {"camera_id": "cam1"})
        self.camera = FakeCamera()
        self.time_synced = True
        self.mock = False
        self.captures = []
        self.events = []
        self.calibrated_parts = []

    def status(self):
        return {
            "camera_id": self.cfg["camera_id"],
            "version": "test",
            "mock": self.mock,
            "enabled": self.cfg["schedule"]["enabled"],
            "interval_seconds": self.cfg["schedule"]["interval_seconds"],
            "active_hours": self.cfg["schedule"]["active_hours"],
            "in_active_hours": True,
            "next_capture_utc": "2026-12-01T08:20:00Z",
            "last_capture": {
                "file": f"{DAY}/{STEMS[-1]}.jpg",
                "day": DAY,
                "thumb": f".thumbs/{DAY}/{STEMS[-1]}.jpg",
                "timestamp_utc": "2026-12-01T08:10:00Z",
                "timestamp_local": "2026-12-01T09:10:00+01:00",
                "metadata": {"ExposureTime": 10000, "AnalogueGain": 1.5},
            },
            "capture_count": 2,
            "disk_free_mb": 12345,
            "error": None,
            "time_synced": self.time_synced,
            "now_utc": "2026-12-01T08:15:00Z",
        }

    def capture_now(self, trigger="manual"):
        rec = {"file": f"{DAY}/{STEMS[0]}.jpg", "day": DAY, "trigger": trigger}
        self.captures.append(rec)
        return rec

    def update_config(self, patch):
        iv = patch.get("schedule", {}).get("interval_seconds")
        if iv is not None and (not isinstance(iv, int) or iv < 1):
            raise ValueError("interval_seconds must be a positive integer")
        self.cfg = deep_merge(self.cfg, patch)
        return copy.deepcopy(self.cfg)

    def calibrate(self, parts=None):
        if parts is not None and (not isinstance(parts, list) or not set(parts) <= {"exposure", "white_balance", "focus"}):
            raise ValueError("unknown calibration part")
        self.calibrated_parts.append(parts)
        self.cfg["camera"]["exposure"]["mode"] = "manual"
        return dict(copy.deepcopy(self.cfg), calibration={"parts": parts or ["exposure", "white_balance", "focus"],
                                                          "settled": True})

    def log_event(self, event, details=None):
        self.events.append((event, details))

    def read_events(self, n=50):
        return [{"event": e, "details": d} for e, d in self.events][-n:]


class WebTests(unittest.TestCase):
    """Fixture: LEGACY layout (photos in a YYYY-MM-DD/ day folder), still served as before.
    FlatLayoutWebTests below covers the current flat layout."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / DAY).mkdir()
        (self.tmp / ".thumbs" / DAY).mkdir(parents=True)
        (self.tmp / "2026-11-30").mkdir()
        (self.tmp / "not-a-day").mkdir()
        for stem in STEMS:
            (self.tmp / DAY / f"{stem}.jpg").write_bytes(fake_jpeg(stem.encode()))
            (self.tmp / DAY / f"{stem}.json").write_text(json.dumps({"metadata": {"ExposureTime": 1}}))
            (self.tmp / ".thumbs" / DAY / f"{stem}.jpg").write_bytes(fake_jpeg(b"thumb"))
        (self.tmp / "captures.csv").write_text("file\n")
        (self.tmp / "secret.txt").write_text("nope")
        self.svc = FakeService(self.tmp)
        self.app = web.create_app(self.svc)
        self.app.testing = True
        self.client = self.app.test_client()

    def fetch(self, url):
        with self.client.get(url) as r:
            self.assertEqual(r.status_code, 200, url)
            return r.data

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------ UI / status / config

    def test_index(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("/live.mjpg", body)
        self.assertNotIn("http://", body.replace("http://www.w3.org", ""))  # no CDNs

    def test_status(self):
        r = self.client.get("/api/status")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertEqual(j["camera_id"], "cam1")
        self.assertEqual(j["last_capture"]["thumb_url"], f"/thumbs/{DAY}/{STEMS[-1]}.jpg")
        self.assertEqual(j["last_capture"]["full_url"], f"/frames/{DAY}/{STEMS[-1]}.jpg")
        self.assertIn("server_epoch_ms", j)

    def test_config_get_and_post(self):
        self.assertEqual(self.client.get("/api/config").get_json()["camera_id"], "cam1")
        r = self.client.post("/api/config", json={"schedule": {"interval_seconds": 300}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["schedule"]["interval_seconds"], 300)
        self.assertEqual(self.svc.cfg["schedule"]["interval_seconds"], 300)

    def test_config_post_invalid(self):
        r = self.client.post("/api/config", json={"schedule": {"interval_seconds": -5}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("interval_seconds", r.get_json()["error"])
        r = self.client.post("/api/config", data="[1,2]", content_type="application/json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/config", data="garbage", content_type="text/plain")
        self.assertEqual(r.status_code, 400)

    def test_capture_calibrate_preview(self):
        r = self.client.post("/api/capture")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.svc.captures[0]["trigger"], "manual")
        self.assertEqual(r.get_json()["thumb_url"], f"/thumbs/{DAY}/{STEMS[0]}.jpg")
        r = self.client.post("/api/calibrate")
        self.assertEqual(r.get_json()["camera"]["exposure"]["mode"], "manual")
        r = self.client.get("/api/preview.jpg?w=99999")
        self.assertEqual(r.mimetype, "image/jpeg")
        self.assertIn(b"preview-1920", r.data)

    # ------------------------------------------------------------ gallery

    def test_days(self):
        j = self.client.get("/api/days").get_json()
        # days come from the photos (an empty legacy folder or "not-a-day" is not a day)
        self.assertEqual([d["day"] for d in j["days"]], [DAY])
        self.assertEqual(j["days"][0]["count"], 2)

    def test_day_frames(self):
        j = self.client.get(f"/api/days/{DAY}").get_json()
        self.assertEqual(j["count"], 2)
        f0 = j["frames"][0]
        self.assertEqual(f0["name"], f"{STEMS[0]}.jpg")
        self.assertEqual(f0["timestamp_utc"], "2026-12-01T08:00:00Z")
        self.assertEqual(f0["thumb_url"], f"/thumbs/{DAY}/{STEMS[0]}.jpg")
        self.assertEqual(f0["meta_url"], f"/frames/{DAY}/{STEMS[0]}.json")
        self.assertEqual(self.fetch(f0["full_url"]), fake_jpeg(STEMS[0].encode()))
        self.assertEqual(self.fetch(f0["thumb_url"]), fake_jpeg(b"thumb"))
        self.assertEqual(json.loads(self.fetch(f0["meta_url"]))["metadata"]["ExposureTime"], 1)
        self.assertEqual(self.client.get("/api/days/2099-01-01").status_code, 404)

    def test_path_traversal_rejected(self):
        bad = [
            "/api/days/..",
            "/api/days/not-a-day",
            f"/frames/{DAY}/..%2F..%2Fsecret.txt",
            f"/frames/{DAY}/../secret.txt",
            "/frames/../secret.txt",
            "/frames/..%2F/secret.txt",
            f"/frames/{DAY}/secret.txt",
            f"/frames/{DAY}/.hidden.jpg",
            f"/thumbs/{DAY}/..%5C..%5Csecret.txt",
            "/thumbs/..%2F..%2F/x.jpg",
            "/download/..%2F..%2Fx.zip",
            "/download/not-a-day.zip",
        ]
        for url in bad:
            with self.client.get(url, follow_redirects=True) as r:
                self.assertIn(r.status_code, (404, 400), url)
                self.assertNotIn(b"nope", r.data, url)

    def test_thumb_generated_on_demand(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        stem = "cam1_20261201T090000Z"
        buf = io.BytesIO()
        Image.new("RGB", (1600, 900), (10, 200, 30)).save(buf, "JPEG")
        (self.tmp / DAY / f"{stem}.jpg").write_bytes(buf.getvalue())
        with Image.open(io.BytesIO(self.fetch(f"/thumbs/{DAY}/{stem}.jpg"))) as im:
            self.assertEqual(im.size[0], 480)
        self.assertTrue((self.tmp / ".thumbs" / DAY / f"{stem}.jpg").is_file())

    def test_zip_download_streamed(self):
        r = self.client.get(f"/download/{DAY}.zip", buffered=False)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/zip")
        self.assertIn(f"cam1_{DAY}.zip", r.headers["Content-Disposition"])
        self.assertNotIn("Content-Length", r.headers)
        data = b"".join(r.response)
        r.close()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIsNone(zf.testzip())
            names = sorted(zf.namelist())
            expected = sorted([f"{DAY}/{s}.{ext}" for s in STEMS for ext in ("jpg", "json")] + ["_meta/captures.csv"])
            self.assertEqual(names, expected)
            self.assertEqual(zf.read("_meta/captures.csv"), (self.tmp / "captures.csv").read_bytes())
            self.assertEqual(zf.read(f"{DAY}/{STEMS[0]}.jpg"), fake_jpeg(STEMS[0].encode()))
            self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist()))

    def test_csv_download(self):
        with self.client.get("/download/captures.csv") as r:
            self.assertEqual(r.status_code, 200)
            self.assertIn("attachment", r.headers["Content-Disposition"])

    # ------------------------------------------------------------ live view

    def test_live_mjpeg(self):
        r = self.client.get("/live.mjpg")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content_type.startswith("multipart/x-mixed-replace"))
        boundary = r.content_type.split("boundary=")[1]
        data = r.data
        self.assertEqual(data.count(b"--" + boundary.encode() + b"\r\n"), 3)
        for i in range(3):
            self.assertIn(fake_jpeg(b"frame-%d" % i), data)
        self.assertIn(b"Content-Type: image/jpeg", data)
        self.assertEqual(self.svc.camera.exited, 1)

    def test_live_stream_closed_on_disconnect(self):
        self.svc.camera = FakeCamera(infinite=True)
        r = self.client.get("/live.mjpg", buffered=False)
        it = iter(r.response)
        first = next(it)
        self.assertIn(b"frame-0", first)
        self.assertEqual(self.svc.camera.entered, 1)
        self.assertEqual(self.svc.camera.exited, 0)
        r.close()  # what the WSGI server does when the client goes away
        self.assertEqual(self.svc.camera.exited, 1)

    # ------------------------------------------------------------ captive portal

    def test_captive_probes_redirect(self):
        for path in ("/generate_204", "/hotspot-detect.html", "/connecttest.txt", "/ncsi.txt"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 302, path)
            self.assertTrue(r.headers["Location"].endswith("/"), path)

    def test_captive_from_hotspot_client(self):
        env = {"REMOTE_ADDR": "10.42.0.57"}
        r = self.client.get("/hotspot-detect.html", base_url="http://captive.apple.com", environ_overrides=env)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["Location"], "http://10.42.0.1/")
        r = self.client.get("/some/page", base_url="http://example.com", environ_overrides=env)
        self.assertEqual(r.headers["Location"], "http://10.42.0.1/")
        r = self.client.get("/api/status", base_url="http://10.42.0.1", environ_overrides=env)
        self.assertEqual(r.status_code, 200)

    # ------------------------------------------------------------ clock

    def test_time_not_set_when_synced(self):
        with mock.patch.object(web, "_set_system_clock") as setter:
            r = self.client.post("/api/time", json={"epoch_ms": int(time.time() * 1000) + 3600_000})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["set"])
        setter.assert_not_called()

    def test_time_set_when_unsynced(self):
        self.svc.time_synced = False
        target = int(time.time()) + 3600
        with mock.patch.object(web, "_is_linux", return_value=True), \
                mock.patch.object(web, "_set_system_clock", return_value=(True, "")) as setter:
            r = self.client.post("/api/time", json={"epoch_ms": target * 1000})
            self.assertTrue(r.get_json()["set"])
            setter.assert_called_once_with(target)
            # small drift -> no change
            setter.reset_mock()
            r = self.client.post("/api/time", json={"epoch_ms": int(time.time() * 1000) + 1000})
            self.assertFalse(r.get_json()["set"])
            setter.assert_not_called()
            # implausible phone clock -> refused
            r = self.client.post("/api/time", json={"epoch_ms": 1000})
            self.assertEqual(r.status_code, 400)
            r = self.client.post("/api/time", json={})
            self.assertEqual(r.status_code, 400)

    def test_time_set_logs_event(self):
        self.svc.time_synced = False
        target = int(time.time()) + 7200
        with mock.patch.object(web, "_is_linux", return_value=True), \
                mock.patch.object(web, "_set_system_clock", return_value=(True, "")):
            r = self.client.post("/api/time", json={"epoch_ms": target * 1000})
        self.assertTrue(r.get_json()["set"])
        self.assertEqual(len(self.svc.events), 1)
        event, details = self.svc.events[0]
        self.assertEqual(event, "clock_set")
        self.assertAlmostEqual(details["drift_seconds"], 7200, delta=5)
        self.assertRegex(details["old_utc"], r"Z$")
        self.assertEqual(details["new_utc"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(target)))
        # refused / no-op requests are not logged
        self.svc.time_synced = True
        self.client.post("/api/time", json={"epoch_ms": target * 1000})
        self.assertEqual(len(self.svc.events), 1)

    def test_calibrate_parts(self):
        r = self.client.post("/api/calibrate", json={"parts": ["focus"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.svc.calibrated_parts[-1], ["focus"])
        self.assertEqual(r.get_json()["calibration"]["parts"], ["focus"])
        r = self.client.post("/api/calibrate", json={"parts": ["colour"]})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/calibrate")  # no body: all parts (backward compatible)
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.svc.calibrated_parts[-1])

    def test_log_downloads(self):
        self.assertEqual(self.client.get("/download/skipped.csv").status_code, 404)
        self.assertEqual(self.client.get("/download/events.csv").status_code, 404)
        (self.tmp / "skipped.csv").write_text("timestamp_utc\n")
        (self.tmp / "events.csv").write_text("timestamp_utc,timestamp_local,event,details\n")
        for name in ("skipped.csv", "events.csv"):
            with self.client.get(f"/download/{name}") as r:
                self.assertEqual(r.status_code, 200, name)
                self.assertIn("attachment", r.headers["Content-Disposition"])
        r = self.client.get(f"/download/{DAY}.zip", buffered=False)
        data = b"".join(r.response)
        r.close()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIn("_meta/events.csv", zf.namelist())
            self.assertIn("_meta/skipped.csv", zf.namelist())

    def test_events_api(self):
        self.svc.log_event("calibrate", {"parts": ["focus"]})
        j = self.client.get("/api/events?n=5").get_json()
        self.assertEqual(j["events"][0]["event"], "calibrate")
        self.assertEqual(self.client.get("/api/events?n=abc").status_code, 200)

    def test_time_skipped_on_mock(self):
        self.svc.time_synced = False
        self.svc.mock = True
        with mock.patch.object(web, "_is_linux", return_value=True), \
                mock.patch.object(web, "_set_system_clock") as setter:
            r = self.client.post("/api/time", json={"epoch_ms": int(time.time() * 1000) + 3600_000})
        self.assertFalse(r.get_json()["set"])
        setter.assert_not_called()




class FlatLayoutWebTests(unittest.TestCase):
    """Current layout: photos directly in the data folder, the date only in the (UTC) name; the
    gallery and day ZIPs group by the LOCAL date of that stamp. Legacy day folders mix in."""

    def setUp(self):
        from trellis_cam import usb_storage

        self.tmp = Path(tempfile.mkdtemp())
        # 08:00 / 08:10 UTC on Dec 2 + one late-evening UTC shot whose LOCAL date may differ
        self.flat = ["cam1_20261202T080000Z", "cam1_20261202T081000Z", "cam1_20261202T233000Z"]
        for stem in self.flat:
            (self.tmp / f"{stem}.jpg").write_bytes(fake_jpeg(stem.encode()))
            (self.tmp / f"{stem}.json").write_text(json.dumps({"metadata": {"ExposureTime": 2}}))
        (self.tmp / ".thumbs").mkdir()
        (self.tmp / ".thumbs" / f"{self.flat[0]}.jpg").write_bytes(fake_jpeg(b"flat-thumb"))
        (self.tmp / "stray.jpg").write_bytes(fake_jpeg(b"no stamp"))  # not a photo of the camera
        # legacy day folder with one older photo
        (self.tmp / DAY).mkdir()
        (self.tmp / DAY / f"{STEMS[0]}.jpg").write_bytes(fake_jpeg(b"legacy"))
        (self.tmp / "captures.csv").write_text("file\n")
        self.day_of = {s: usb_storage.local_day(s) for s in self.flat}
        self.svc = FakeService(self.tmp)
        self.app = web.create_app(self.svc)
        self.app.testing = True
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fetch(self, url):
        with self.client.get(url) as r:
            self.assertEqual(r.status_code, 200, url)
            return r.data

    def test_days_by_local_date_of_the_file_name(self):
        days = {d["day"]: d["count"] for d in self.client.get("/api/days").get_json()["days"]}
        expected = {DAY: 1}
        for stem, day in self.day_of.items():
            expected[day] = expected.get(day, 0) + 1
        self.assertEqual(days, expected)

    def test_day_frames_and_files(self):
        day = self.day_of[self.flat[0]]
        j = self.client.get(f"/api/days/{day}").get_json()
        names = [f["name"] for f in j["frames"]]
        self.assertIn(f"{self.flat[0]}.jpg", names)
        f0 = next(f for f in j["frames"] if f["name"] == f"{self.flat[0]}.jpg")
        self.assertEqual(f0["full_url"], f"/frames/{day}/{self.flat[0]}.jpg")
        self.assertEqual(self.fetch(f0["full_url"]), fake_jpeg(self.flat[0].encode()))
        self.assertEqual(self.fetch(f0["thumb_url"]), fake_jpeg(b"flat-thumb"))
        self.assertEqual(json.loads(self.fetch(f0["meta_url"]))["metadata"]["ExposureTime"], 2)
        # legacy photo still served from its day folder
        self.assertEqual(self.fetch(f"/frames/{DAY}/{STEMS[0]}.jpg"), fake_jpeg(b"legacy"))
        self.assertEqual(self.client.get(f"/frames/{day}/stray.txt").status_code, 404)

    def test_thumb_generated_flat(self):
        from PIL import Image

        stem = "cam1_20261202T090000Z"
        buf = io.BytesIO()
        Image.new("RGB", (1600, 900), (10, 200, 30)).save(buf, "JPEG")
        (self.tmp / f"{stem}.jpg").write_bytes(buf.getvalue())
        from trellis_cam import usb_storage

        self.fetch(f"/thumbs/{usb_storage.local_day(stem)}/{stem}.jpg")
        self.assertTrue((self.tmp / ".thumbs" / f"{stem}.jpg").is_file())

    def test_zip_filters_by_local_date_and_mixes_legacy(self):
        # one flat photo on the legacy day too: both end up in that day's ZIP
        from trellis_cam import usb_storage

        extra = "cam1_20261201T120000Z"
        (self.tmp / f"{extra}.jpg").write_bytes(fake_jpeg(b"flat-on-legacy-day"))
        day = usb_storage.local_day(extra)
        r = self.client.get(f"/download/{day}.zip", buffered=False)
        data = b"".join(r.response)
        r.close()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
        self.assertIn(f"{day}/{extra}.jpg", names)
        if day == DAY:
            self.assertIn(f"{DAY}/{STEMS[0]}.jpg", names)
        for stem, d in self.day_of.items():
            self.assertEqual(f"{day}/{stem}.jpg" in names, d == day)
        self.assertNotIn(f"{day}/stray.jpg", names)

    def test_zip_extras_hook(self):
        day = self.day_of[self.flat[0]]
        seg = self.tmp / "segment.mp4"
        seg.write_bytes(b"video")
        self.svc.day_zip_extras = lambda d: [(seg, f"timelapse/{d}.mp4")] if d == day else []
        r = self.client.get(f"/download/{day}.zip", buffered=False)
        data = b"".join(r.response)
        r.close()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertEqual(zf.read(f"timelapse/{day}.mp4"), b"video")

if __name__ == "__main__":
    unittest.main()
