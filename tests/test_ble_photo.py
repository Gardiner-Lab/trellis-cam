"""Unit tests for the latest-photo-over-Bluetooth feature (device/ble/ble_photo.py, its wiring in
ble_logic.Controller, the photo code in toggle.html, and the camera web app's /ble page).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_ble*.py"
"""

import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLE_DIR = os.path.join(ROOT, "device", "ble")
if BLE_DIR not in sys.path:
    sys.path.insert(0, BLE_DIR)

import ble_logic as L  # noqa: E402
import ble_photo as P  # noqa: E402

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

THUMB = "/thumbs/2026-12-16/Trellis-CAM1_20261216T201945Z.jpg"
THUMB2 = "/thumbs/2026-12-16/Trellis-CAM1_20261216T203000Z.jpg"
T1 = 1797452385.0  # 2026-12-16T20:19:45Z


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def status(thumb=THUMB, unix=T1, **extra):
    d = {"enabled": True, "in_active_hours": True, "next_capture_utc": "2026-12-16T20:29:45Z",
         "capture_count": 7, "storage": {"active": "usb", "usb": {"days_remaining": 8.2}, "alerts": []},
         "last_capture": {"thumb_url": thumb, "timestamp_unix": unix, "day": "2026-12-16",
                          "file": thumb.rsplit("/", 1)[-1], "timestamp_utc": "2026-12-16T20:19:45Z"}}
    d.update(extra)
    return d


def noisy_jpeg(w=480, h=270, quality=80, seed=1):
    import random
    rnd = random.Random(seed)
    im = Image.new("RGB", (w, h))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(w * h)])
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def plant_jpeg(w=480, h=270):
    """A smooth, photo-like image (gradients + blobs), like a real seedling tray."""
    from PIL import ImageDraw, ImageFilter
    im = Image.new("RGB", (w, h), (90, 70, 50))
    d = ImageDraw.Draw(im)
    for i in range(0, w, 40):
        for j in range(0, h, 40):
            d.ellipse([i + 5, j + 5, i + 30, j + 28], fill=(40 + i % 120, 140 + j % 80, 50))
    im = im.filter(ImageFilter.GaussianBlur(1.2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return buf.getvalue()


class FakeFetch:
    def __init__(self, data=b"jpeg-bytes"):
        self.data = data
        self.urls = []
        self.fail = None

    def __call__(self, url):
        self.urls.append(url)
        if self.fail:
            raise P.PhotoError(self.fail)
        return self.data


def fake_encode(raw):
    return b"small:" + raw, 320, 180


def make_service(**kw):
    clock, wall = FakeClock(), FakeClock(T1 + 600)
    fetch = FakeFetch()
    svc = P.PhotoService("http://127.0.0.1/api/status", 30, clock=clock, wall_clock=wall, fetch=fetch,
                         encode=kw.pop("encode", fake_encode), **kw)
    return svc, fetch, clock, wall


def download(svc, device, mtu=None):
    """What toggle.html does: write offset 0, read until an empty chunk."""
    svc.set_offset(device, struct.pack("<I", 0))
    out, ids = b"", set()
    for _ in range(10000):
        v = svc.chunk(device, mtu)
        cid, off = struct.unpack("<II", v[:8])
        ids.add(cid)
        assert off == len(out), (off, len(out))
        if len(v) == 8:
            return out, ids
        out += v[8:]
    raise AssertionError("no end")


# --------------------------------------------------------------------------- sessions


class AuthSessionTests(unittest.TestCase):
    def test_grant_expire_revoke(self):
        c = FakeClock()
        s = P.AuthSessions(30, clock=c)
        self.assertFalse(s.valid("dev1"))
        self.assertFalse(s.any_active())
        s.grant("dev1")
        self.assertTrue(s.valid("dev1"))
        self.assertFalse(s.valid("dev2"))  # per connection
        self.assertTrue(s.any_active())
        c.advance(29 * 60)
        self.assertTrue(s.valid("dev1"))
        self.assertAlmostEqual(s.remaining("dev1"), 60)
        c.advance(61)
        self.assertFalse(s.valid("dev1"))
        self.assertFalse(s.any_active())
        s.grant("dev1")
        s.revoke("dev1")
        self.assertFalse(s.valid("dev1"))

    def test_minimum_one_minute(self):
        self.assertEqual(P.AuthSessions(0).seconds, 60)


# --------------------------------------------------------------------------- /api/status parsing


class StatusParsingTests(unittest.TestCase):
    def test_photo_meta(self):
        m = P.extract_photo_meta(status())
        self.assertEqual(m.url, THUMB)
        self.assertEqual(m.stamp, "20261216T201945Z")
        self.assertEqual(m.unix, T1)

    def test_meta_from_day_and_file_and_iso(self):
        m = P.extract_photo_meta({"last_capture": {"day": "2026-12-16", "file": "2026-12-16/cam_20261216T201945Z.jpg"}})
        self.assertEqual(m.url, "/thumbs/2026-12-16/cam_20261216T201945Z.jpg")
        self.assertEqual(m.unix, T1)  # from the file name stamp

    def test_meta_rejects_bad_urls(self):
        for bad in ({"last_capture": {"thumb_url": "/thumbs/../../etc/passwd"}},
                    {"last_capture": {"thumb_url": "http://evil/x.jpg"}},
                    {"last_capture": {"thumb_url": "/thumbs/2026-12-16/..jpg", "day": "x", "file": "y"}},
                    {"last_capture": None}, {}, None, [1], {"last_capture": {"day": "2026-12-16", "file": "a/../b.png"}}):
            with self.subTest(bad=bad):
                self.assertIsNone(P.extract_photo_meta(bad))

    def test_schedule(self):
        now = T1  # 10 min before next_capture_utc
        self.assertEqual(P.extract_schedule(status(), now), {"sched": "run", "next": 600, "days": 8})
        self.assertEqual(P.extract_schedule(status(enabled=False), now)["sched"], "paused")
        self.assertNotIn("next", P.extract_schedule(status(enabled=False), now))
        self.assertEqual(P.extract_schedule(status(in_active_hours=False), now)["sched"], "hours")
        self.assertEqual(P.extract_schedule({"storage": {"active": "none"}}, now), {})
        self.assertEqual(P.extract_schedule(None, now), {})
        self.assertEqual(P.extract_schedule({"enabled": "yes", "storage": 3}, now), {})


# --------------------------------------------------------------------------- image


@unittest.skipIf(Image is None, "Pillow not installed")
class ShrinkTests(unittest.TestCase):
    def test_typical_thumbnail(self):
        out, w, h = P.shrink_jpeg(plant_jpeg())
        self.assertEqual((w, h), (320, 180))
        self.assertLessEqual(len(out), P.PHOTO_MAX_BYTES)
        with Image.open(io.BytesIO(out)) as im:
            self.assertEqual(im.size, (320, 180))
            self.assertEqual(im.format, "JPEG")

    def test_worst_case_noise_is_bounded(self):
        out, w, h = P.shrink_jpeg(noisy_jpeg(480, 270, 95))
        self.assertLessEqual(w, 320)
        self.assertLessEqual(len(out), P.PHOTO_MAX_BYTES)

    def test_big_source_uses_draft_and_small_never_upscaled(self):
        out, w, h = P.shrink_jpeg(plant_jpeg(2000, 1125))
        self.assertEqual(w, 320)
        out, w, h = P.shrink_jpeg(plant_jpeg(200, 100))
        self.assertEqual((w, h), (200, 100))

    def test_bad_image(self):
        with self.assertRaises(P.PhotoError):
            P.shrink_jpeg(b"not a jpeg")


class FetchTests(unittest.TestCase):
    def test_size_cap_and_errors(self):
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"x" * (2000 if "big" in self.path else 100)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            self.assertEqual(len(P.fetch_bytes(base + "/small", max_bytes=1000)), 100)
            with self.assertRaises(P.PhotoError):
                P.fetch_bytes(base + "/big", max_bytes=1000)
        finally:
            srv.shutdown()
            srv.server_close()
        with self.assertRaises(P.PhotoError):
            P.fetch_bytes("http://127.0.0.1:1/x", timeout=0.5)

    def test_origin(self):
        self.assertEqual(P.origin_of("http://127.0.0.1/api/status"), "http://127.0.0.1")
        self.assertEqual(P.origin_of("http://127.0.0.1:8080/api/status"), "http://127.0.0.1:8080")
        self.assertEqual(P.origin_of(""), "")


# --------------------------------------------------------------------------- chunks


class ChunkTests(unittest.TestCase):
    def test_chunk_size_fits_one_att_read(self):
        self.assertEqual(P.chunk_size(None), 500 - 8)
        self.assertEqual(P.chunk_size(23), 500 - 8)  # tiny MTU: BlueZ long reads instead
        self.assertEqual(P.chunk_size(185), 185 - 2 - 8)  # iOS
        self.assertEqual(P.chunk_size(247), 247 - 2 - 8)
        self.assertEqual(P.chunk_size(517), 500 - 8)  # Android max: capped below 512
        self.assertEqual(P.chunk_size("junk"), 492)

    def test_make_chunk_and_offsets(self):
        data = bytes(range(256)) * 4
        ph = P.PreparedPhoto("u", data, zlib.crc32(data), 1, 1, "s", None)
        v = P.make_chunk(ph, 0, 185)
        self.assertEqual(len(v), 183)
        self.assertEqual(struct.unpack("<II", v[:8]), (ph.crc, 0))
        self.assertEqual(v[8:], data[:175])
        self.assertEqual(P.make_chunk(ph, len(data), 185)[8:], b"")
        self.assertEqual(P.make_chunk(ph, 10 ** 9)[4:8], struct.pack("<I", len(data)))  # clamped
        self.assertEqual(P.make_chunk(None, 0), b"\0" * 8)

    def test_parse_offset(self):
        self.assertEqual(P.parse_offset(struct.pack("<I", 4711)), 4711)
        for bad in (b"", b"123", b"12345", b"0"):
            with self.assertRaises(P.PhotoOffsetError):
                P.parse_offset(bad)


# --------------------------------------------------------------------------- service


class PhotoServiceTests(unittest.TestCase):
    def test_nothing_fetched_without_a_session(self):
        svc, fetch, clock, wall = make_service()
        svc.update_from_status(status())
        self.assertEqual(fetch.urls, [])
        info = json.loads(svc.info_bytes("dev1"))
        self.assertEqual(info, {"state": "auth", "taken": "20261216T201945Z", "age": 600})
        with self.assertRaises(P.PhotoAuthError):
            svc.chunk("dev1")
        with self.assertRaises(P.PhotoAuthError):
            svc.set_offset("dev1", b"\0\0\0\0")

    def test_session_prepares_once_and_caches(self):
        svc, fetch, clock, wall = make_service()
        svc.grant("dev1")
        self.assertTrue(svc.update_from_status(status()))
        self.assertEqual(fetch.urls, ["http://127.0.0.1" + THUMB])
        self.assertFalse(svc.update_from_status(status()))  # same photo: cached, no fetch
        self.assertEqual(len(fetch.urls), 1)
        info = json.loads(svc.info_bytes("dev1", mtu=185))
        data = b"small:jpeg-bytes"
        self.assertEqual(info["state"], "ok")
        self.assertEqual(info["id"], "%08x" % zlib.crc32(data))
        self.assertEqual((info["bytes"], info["w"], info["h"], info["chunk"]), (len(data), 320, 180, 175))
        self.assertEqual(info["auth"], 1800)
        self.assertLessEqual(len(svc.info_bytes("dev1")), P.INFO_MAX_BYTES)
        out, ids = download(svc, "dev1", mtu=185)
        self.assertEqual(out, data)
        # A newer photo invalidates the cache.
        fetch.data = b"newer"
        self.assertTrue(svc.update_from_status(status(THUMB2, T1 + 615)))
        self.assertEqual(fetch.urls[-1], "http://127.0.0.1" + THUMB2)
        self.assertEqual(download(svc, "dev1")[0], b"small:newer")
        self.assertEqual(json.loads(svc.info_bytes("dev1"))["taken"], "20261216T203000Z")

    def test_auth_triggers_prepare_before_next_poll(self):
        svc, fetch, clock, wall = make_service()
        svc.update_from_status(status())  # poll without session: meta only
        svc.grant("dev1")
        self.assertEqual(json.loads(svc.info_bytes("dev1"))["state"], "preparing")
        svc.want_photo()
        self.assertTrue(svc.update_from_status(status()))  # what PHOTO_JOB does
        self.assertEqual(json.loads(svc.info_bytes("dev1"))["state"], "ok")

    def test_no_photo_yet(self):
        svc, fetch, clock, wall = make_service()
        svc.grant("dev1")
        svc.update_from_status({"last_capture": None, "enabled": False})
        self.assertEqual(json.loads(svc.info_bytes("dev1")), {"state": "none", "auth": 1800})
        self.assertEqual(download(svc, "dev1")[0], b"")  # empty, header only
        self.assertEqual(fetch.urls, [])

    def test_web_ui_down(self):
        svc, fetch, clock, wall = make_service()
        svc.grant("dev1")
        svc.update_from_status(None)
        self.assertEqual(json.loads(svc.info_bytes("dev1")), {"state": "web_down", "auth": 1800, "web": 0})
        self.assertEqual(svc.status_fields(), {"web": 0})
        # Cached photo survives the web UI going down.
        svc.update_from_status(status())
        svc.update_from_status(None)
        info = json.loads(svc.info_bytes("dev1"))
        self.assertEqual((info["state"], info["web"]), ("ok", 0))
        self.assertEqual(download(svc, "dev1")[0], b"small:jpeg-bytes")
        self.assertIn("photo", svc.status_fields())

    def test_error_is_retried_but_not_every_poll(self):
        svc, fetch, clock, wall = make_service()
        svc.grant("dev1")
        fetch.fail = "fetch failed: boom"
        svc.update_from_status(status())
        info = json.loads(svc.info_bytes("dev1"))
        self.assertEqual((info["state"], info["err"]), ("error", "fetch failed: boom"))
        svc.update_from_status(status())
        self.assertEqual(len(fetch.urls), 1)  # no retry within RETRY_SECONDS
        clock.advance(P.RETRY_SECONDS + 1)
        fetch.fail = None
        self.assertTrue(svc.update_from_status(status()))
        self.assertEqual(len(fetch.urls), 2)
        self.assertEqual(json.loads(svc.info_bytes("dev1"))["state"], "ok")

    def test_photo_changes_mid_transfer(self):
        svc, fetch, clock, wall = make_service()
        fetch.data = b"A" * 3000
        svc.grant("dev1")
        svc.update_from_status(status())
        svc.set_offset("dev1", b"\0\0\0\0")
        first = svc.chunk("dev1", 185)
        fetch.data = b"B" * 3000
        svc.update_from_status(status(THUMB2))
        second = svc.chunk("dev1", 185)
        self.assertNotEqual(first[:4], second[:4])  # client sees the id change and restarts

    def test_offsets_are_per_connection_and_forget_ends_session(self):
        svc, fetch, clock, wall = make_service()
        fetch.data = b"x" * 2000
        svc.grant("dev1")
        svc.grant("dev2")
        svc.update_from_status(status())
        svc.set_offset("dev1", b"\0\0\0\0")
        svc.chunk("dev1", 185)
        v2 = svc.chunk("dev2", 185)
        self.assertEqual(struct.unpack("<I", v2[4:8])[0], 0)
        svc.forget("dev1")
        with self.assertRaises(P.PhotoAuthError):
            svc.chunk("dev1")
        self.assertEqual(json.loads(svc.info_bytes("dev1"))["state"], "auth")
        svc.chunk("dev2")  # other phone unaffected

    def test_session_expiry_stops_work(self):
        svc, fetch, clock, wall = make_service()
        svc.grant("dev1")
        clock.advance(31 * 60)
        svc.update_from_status(status())
        self.assertEqual(fetch.urls, [])
        with self.assertRaises(P.PhotoAuthError):
            svc.chunk("dev1")

    @unittest.skipIf(Image is None, "Pillow not installed")
    def test_real_reencode_through_service(self):
        svc, fetch, clock, wall = make_service(encode=P.shrink_jpeg)
        fetch.data = plant_jpeg()
        svc.grant("d")
        svc.update_from_status(status())
        info = json.loads(svc.info_bytes("d"))
        self.assertEqual((info["w"], info["h"]), (320, 180))
        self.assertLessEqual(info["bytes"], P.PHOTO_MAX_BYTES)
        out, _ = download(svc, "d", mtu=517)
        self.assertEqual(len(out), info["bytes"])
        Image.open(io.BytesIO(out)).verify()

    def test_status_fields(self):
        svc, fetch, clock, wall = make_service()
        wall.t = T1  # 600 s before next_capture_utc
        svc.update_from_status(status())
        wall.advance(100)
        self.assertEqual(svc.status_fields(), {"photo": "20261216T201945Z", "photo_age": 100, "sched": "run",
                                               "next": 500, "days": 8})


# --------------------------------------------------------------------------- controller wiring


class FakeHotspot(L.HotspotBackend):
    def __init__(self):
        self.on = False
        self.calls = []

    def info(self):
        return L.HotspotInfo(on=self.on, ssid="Trellis-CAM1", ip="10.42.0.1" if self.on else None,
                             clients=0)

    def up(self):
        self.calls.append("up")
        self.on = True

    def down(self):
        self.calls.append("down")
        self.on = False


def make_controller(status_data=None):
    clock = FakeClock()
    svc, fetch, _, wall = make_service()
    svc.sessions._clock = clock
    hs = FakeHotspot()
    guard = L.PinGuard("123456", max_failures=3, lockout_seconds=60, clock=clock)
    events = []
    box = {"data": status_data if status_data is not None else status()}
    ctl = L.Controller(hs, guard, L.AutoOffTimer(1800, clock=clock), on_change=events.append,
                       status_fn=lambda: box["data"], photo=svc)
    return ctl, hs, svc, fetch, clock, events, box


class ControllerPhotoTests(unittest.TestCase):
    def test_parse_auth(self):
        self.assertEqual(L.parse_command(b"123456:auth"), ("123456", "auth"))
        self.assertEqual(L.parse_command(b"123456:AUTH\n"), ("123456", "auth"))

    def test_auth_opens_session_without_touching_hotspot(self):
        ctl, hs, svc, fetch, clock, events, box = make_controller()
        self.assertEqual(ctl.authorize(b"123456:auth", device="/org/bluez/hci0/dev_AA"), L.AUTH_COMMAND)
        self.assertEqual(ctl.result, "ok:auth 30m")
        self.assertTrue(svc.sessions.valid("/org/bluez/hci0/dev_AA"))
        self.assertFalse(svc.sessions.valid("/org/bluez/hci0/dev_BB"))
        self.assertFalse(ctl._busy)
        ctl.photo_job()
        self.assertEqual(hs.calls, [])
        self.assertIn("photo", events)
        self.assertEqual(json.loads(svc.info_bytes("/org/bluez/hci0/dev_AA"))["state"], "ok")

    def test_auth_works_while_hotspot_command_runs(self):
        ctl, hs, svc, fetch, clock, events, box = make_controller()
        ctl.authorize(b"123456:on")
        self.assertTrue(ctl._busy)
        self.assertEqual(ctl.authorize(b"123456:auth", device="d"), L.AUTH_COMMAND)

    def test_wrong_pin_on_auth_shares_the_lockout(self):
        ctl, hs, svc, fetch, clock, events, box = make_controller()
        for _ in range(2):
            with self.assertRaises(L.CommandError) as cm:
                ctl.authorize(b"000000:auth", device="d")
            self.assertEqual(cm.exception.kind, L.CommandError.PIN)
        with self.assertRaises(L.CommandError):
            ctl.authorize(b"000000:on")  # third failure, via the hotspot command -> locked
        for payload in (b"123456:auth", b"123456:on"):
            with self.assertRaises(L.CommandError) as cm:
                ctl.authorize(payload, device="d")
            self.assertEqual(cm.exception.kind, L.CommandError.LOCKED)
        self.assertFalse(svc.sessions.valid("d"))
        self.assertTrue(ctl.result.startswith("err:locked"))
        clock.advance(61)
        self.assertEqual(ctl.authorize(b"123456:auth", device="d"), L.AUTH_COMMAND)

    def test_poll_prepares_only_with_session(self):
        ctl, hs, svc, fetch, clock, events, box = make_controller()
        ctl.poll()
        self.assertEqual(fetch.urls, [])
        ctl.authorize(b"123456:auth", device="d")
        ctl.poll()
        self.assertEqual(len(fetch.urls), 1)
        box["data"] = status(THUMB2)
        events.clear()
        ctl.poll()
        self.assertEqual(len(fetch.urls), 2)
        self.assertIn("photo", events)

    def test_status_json_has_photo_and_schedule_within_limit(self):
        ctl, hs, svc, fetch, clock, events, box = make_controller()
        ctl.poll()
        out = ctl.status_bytes()
        d = json.loads(out)
        self.assertLessEqual(len(out), L.STATUS_MAX_BYTES)
        self.assertEqual(d["photo"], "20261216T201945Z")
        self.assertIn("photo_age", d)
        self.assertEqual(d["sched"], "run")
        self.assertEqual(d["captures"], 7)

    def test_status_budget_worst_case_keeps_alert_and_hotspot(self):
        extra = {"web": 0, "photo": "20261216T201945Z", "photo_age": 10 ** 9, "next": 10 ** 9, "sched": "paused",
                 "days": 999}
        alert = L.StorageAlert(text="!:USB full>SD 3d RAW off", count=3)
        info = L.HotspotInfo(True, "S" * 32, "255.255.255.255", 99)
        out = L.format_status("starting", info, 10 ** 12, 10 ** 9, alert=alert, extra=extra)
        d = json.loads(out)
        self.assertLessEqual(len(out), L.STATUS_MAX_BYTES)
        self.assertEqual((d["hotspot"], d["alert"]), ("starting", "!:USB full>SD 3d RAW off"))
        self.assertNotIn("days", d)  # extras go first
        self.assertEqual(d.get("web"), 0)  # web-down outlives the other extras

    def test_status_says_when_web_ui_is_down(self):
        ctl, hs, svc, fetch, clock, events, box = make_controller()
        box["data"] = None
        ctl.poll()
        self.assertEqual(json.loads(ctl.status_bytes())["web"], 0)

    def test_worker_runs_photo_job(self):
        import threading
        ctl, hs, svc, fetch, clock, events, box = make_controller()
        done = threading.Event()
        ctl.on_change = lambda what: done.set() if what == "photo" else None
        w = L.Worker(ctl, poll_seconds=30)
        w.start()
        try:
            ctl.authorize(b"123456:auth", device="d")
            w.submit(L.PHOTO_JOB)
            self.assertTrue(done.wait(5))
        finally:
            w.stop()
            w.join(5)
        self.assertEqual(hs.calls, [])

    def test_config_session_minutes(self):
        self.assertEqual(L.parse_config_text("[ble]\npin=123456\n").photo_session_minutes, 30)
        self.assertEqual(L.parse_config_text("[ble]\npin=123456\nphoto_session_minutes=5\n").photo_session_minutes, 5)
        with self.assertRaises(L.ConfigError):
            L.parse_config_text("[ble]\npin=123456\nphoto_session_minutes=0\n")

    def test_build_controller_has_photo_service(self):
        cfg = L.parse_config_text("[ble]\npin=123456\nstatus_url=http://127.0.0.1:8080/api/status\n")
        ctl = L.build_controller(cfg)
        self.assertEqual(ctl.photo.origin, "http://127.0.0.1:8080")

    def test_installer_copies_photo_module(self):
        with open(os.path.join(BLE_DIR, "install_ble.sh"), encoding="utf-8") as f:
            sh = f.read()
        self.assertIn('"$SCRIPT_DIR/ble_photo.py"', sh)
        self.assertIn("python3-pil", sh)


# --------------------------------------------------------------------------- toggle.html


class ToggleHtmlPhotoTests(unittest.TestCase):
    PATH = os.path.join(BLE_DIR, "toggle.html")

    def setUp(self):
        import shutil as sh
        self.node = sh.which("node")
        if not self.node:
            self.skipTest("node not installed")
        with open(self.PATH, encoding="utf-8") as f:
            self.html = f.read()
        self.src = re.search(r"<script>(.*?)</script>", self.html, re.S).group(1)

    def block(self, name):
        return self.src[self.src.index(f"// --- {name} begin"):self.src.index(f"// --- {name} end")]

    def run_js(self, js):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(js)
            r = subprocess.run([self.node, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_title_uuids_and_no_external_urls(self):
        self.assertIn("<title>Trellis Cam — Bluetooth</title>", self.html)
        for uuid in (P.PHOTO_INFO_CHAR_UUID, P.PHOTO_DATA_CHAR_UUID, L.SERVICE_UUID, L.HOTSPOT_CHAR_UUID):
            self.assertIn(uuid, self.html)
        # Only link out to the camera's own hotspot address.
        self.assertIsNone(re.search(r"""(src|href)=["']https?://(?!10\.42\.0\.1/)""", self.html))
        self.assertNotIn("@import", self.html)

    def test_download_matches_python_chunks(self):
        """The JS downloader reassembles what PhotoService serves (MTU 185 and none), incl. CRC."""
        svc, fetch, clock, wall = make_service()
        fetch.data = bytes((i * 7) % 256 for i in range(5000))
        svc.grant("d")
        svc.update_from_status(status())
        info = json.loads(svc.info_bytes("d", 185))
        chunks = {}
        for mtu in (185, None):
            seq = []
            svc.set_offset("d", b"\0\0\0\0")
            while True:
                v = svc.chunk("d", mtu)
                seq.append(v.hex())
                if len(v) == 8:
                    break
            chunks[str(mtu)] = seq
        expected_hex = (b"small:" + fetch.data).hex()
        js = self.block("photo-proto") + f"""
const info = {json.dumps(info)};
const chunks = {json.dumps(chunks)};
const hexToDv = (h) => new DataView(new Uint8Array(h.match(/../g).map((x) => parseInt(x, 16))).buffer);
(async () => {{
  const out = {{}};
  for (const k of Object.keys(chunks)) {{
    let i = 0, writes = [];
    const buf = await downloadPhoto(info, async () => hexToDv(chunks[k][i++]), async (n) => {{ writes.push(n); }});
    out[k] = [Buffer.from(buf).toString("hex") === "{expected_hex}", writes];
  }}
  // a changed id mid-transfer is reported as e.changed
  try {{ await downloadPhoto({{id: "00000001", bytes: 10}}, async () => hexToDv(chunks["185"][0]), async () => {{}}); }}
  catch (e) {{ out.changed = !!e.changed; }}
  // a corrupted byte fails the checksum
  const bad = chunks["185"].slice(); bad[0] = bad[0].slice(0, 20) + (bad[0][20] === "0" ? "1" : "0") + bad[0].slice(21);
  try {{ let i = 0; await downloadPhoto(info, async () => hexToDv(bad[i++]), async () => {{}}); out.crc = "no error"; }}
  catch (e) {{ out.crc = e.message; }}
  // a lost read (offset out of step) makes the client rewrite the offset
  let i = 0, writes = []; const seq = chunks["185"];
  const order = [0, 2, 1, ...seq.map((_, j) => j).slice(2)];
  const buf = await downloadPhoto(info, async () => hexToDv(seq[order[i++]]), async (n) => {{ writes.push(n); }});
  out.rewind = [Buffer.from(buf).toString("hex") === "{expected_hex}", writes.length];
  console.log(JSON.stringify(out));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        out = self.run_js(js)
        self.assertEqual(out["185"], [True, [0]])
        self.assertEqual(out["None"], [True, [0]])
        self.assertTrue(out["changed"])
        self.assertEqual(out["crc"], "checksum mismatch")
        self.assertEqual(out["rewind"], [True, 2])

    def test_time_text(self):
        js = self.block("time-text") + """
console.log(JSON.stringify({
  d: stampToDate("20261216T201945Z").toISOString(), bad: stampToDate("x"),
  a: [ago(5), ago(65), ago(12 * 60), ago(3600), ago(5 * 3600), ago(3 * 86400), ago(null)],
  n: [inMinutes(20), inMinutes(600), inMinutes(7200), inMinutes(null)]}));
"""
        out = self.run_js(js)
        self.assertEqual(out["d"], "2026-12-16T20:19:45.000Z")
        self.assertIsNone(out["bad"])
        self.assertEqual(out["a"], ["just now", "1 min ago", "12 min ago", "1 hour ago", "5 hours ago",
                                    "3 days ago", ""])
        self.assertEqual(out["n"], ["under a minute", "10 min", "2 h", ""])

    def test_insecure_and_ios_messages_present(self):
        self.assertIn('id="insecure"', self.html)
        self.assertIn("Bluefy", self.html)
        self.assertIn("WebBLE", self.html)
        self.assertIn("window.isSecureContext", self.src)


# --------------------------------------------------------------------------- web app /ble


class WebBlePageTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "device"))
        try:
            from trellis_cam import web  # noqa: F401
        except Exception as exc:  # pragma: no cover - flask missing
            self.skipTest(f"trellis_cam.web not importable: {exc}")
        tests_dir = os.path.dirname(os.path.abspath(__file__))
        if tests_dir not in sys.path:
            sys.path.insert(0, tests_dir)
        from test_device_web import FakeService
        self.tmp = Path(tempfile.mkdtemp())
        self.web = web
        self.client = web.create_app(FakeService(self.tmp)).test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_serves_toggle_html(self):
        with open(os.path.join(BLE_DIR, "toggle.html"), "rb") as f:
            want = f.read()
        with self.client.get("/ble") as r:
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.data, want)
            self.assertTrue(r.mimetype.startswith("text/html"))
            self.assertNotIn("attachment", r.headers.get("Content-Disposition", ""))
        with self.client.get("/ble?download=1") as r:
            self.assertIn("attachment", r.headers["Content-Disposition"])
            self.assertIn("trellis-cam-bluetooth.html", r.headers["Content-Disposition"])

if __name__ == "__main__":
    unittest.main()
