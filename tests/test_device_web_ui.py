"""Camera web pages: Trellis style assets, unique element ids, live-view fallback, pause guard,
and the /api/time guard rails (+ static/clock.js decisions, run with node when available).

    .venv/Scripts/python -m unittest tests.test_device_web_ui
"""

import json
import re
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "device"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from trellis_cam import web  # noqa: E402
import test_device_web as _tdw  # noqa: E402  (module import: its tests are not collected twice)

PKG = ROOT / "device" / "trellis_cam"
PAGES = ("index.html", "setup.html", "calibrate_wizard.html")


class TemplateTests(unittest.TestCase):
    def read(self, name):
        return (PKG / "templates" / name).read_text(encoding="utf-8")

    def test_ids_unique(self):
        for name in PAGES:
            ids = re.findall(r"""\bid=["']([^"'{}]+)["']""", self.read(name))
            dup = sorted({i for i in ids if ids.count(i) > 1})
            self.assertEqual(dup, [], name)

    def test_grey_card_checkbox(self):
        html = self.read("index.html")
        self.assertIn('<input type="checkbox" id="aa-card-chk"><label for="aa-card-chk">', html)
        self.assertIn('$("aa-card-chk").checked', html)
        self.assertNotIn('$("aa-card").checked', html)

    def test_shared_stylesheet(self):
        for name in PAGES:
            html = self.read(name)
            self.assertNotIn("<style", html, name)  # one shared static/cam.css, no inline blocks
            self.assertIn('href="/static/trellis.css?v={{ asset_v }}"', html, name)
            self.assertIn('href="/static/cam.css?v={{ asset_v }}"', html, name)
            self.assertIn("/static/icons.svg?v={{ asset_v }}#i-mark", html, name)
        css = (PKG / "static" / "cam.css").read_text(encoding="utf-8") + (PKG / "static" / "trellis.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"url\(|@import|https?://")  # fully offline
        self.assertIn("--tt-green: #2b8040", css)
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertIn('id="i-mark"', (PKG / "static" / "icons.svg").read_text(encoding="utf-8"))

    def test_live_fallback_and_pause_guard(self):
        html = self.read("index.html")
        self.assertIn("Using snapshot mode (stream blocked)", html)
        self.assertIn("LIVE_FIRST_FRAME_MS = 2500", html)
        self.assertIn("sessionStorage.setItem(LIVE_MODE_KEY", html)
        self.assertIn("Pause photos? No photos are taken until you tap Resume.", html)
        self.assertIn("Resume photos", html)
        self.assertIn("Using snapshot mode (stream blocked)", self.read("calibrate_wizard.html"))
        # the old false alarm ("not NTP-synced, but it agrees") is gone
        self.assertNotIn("but it agrees with this phone", html)


class SettingsFormTests(unittest.TestCase):
    """Calibrate & lock writes values like gain 1.299 or lens 2.092: Save must not be blocked by
    the browser's step validation (the page checks the numbers itself)."""

    def test_no_native_step_validation(self):
        html = (PKG / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'<form id="settings"[^>]*\bnovalidate\b')
        for fid in ("e-gain", "w-r", "w-b", "f-lens"):
            tag = re.search(r'<input[^>]*id="%s"[^>]*>' % fid, html).group(0)
            self.assertIn('step="any"', tag, fid)

    def test_offline_and_keyboard(self):
        html = (PKG / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Lost connection to the camera", html)
        self.assertIn('"Offline"', html)
        self.assertIn("Can't reach the camera", html)
        self.assertIn('e.key === "Escape" && $("live-wrap").classList.contains("big")', html)
        js = (PKG / "static" / "setup.js").read_text(encoding="utf-8")
        self.assertIn("offline:", js)
        self.assertNotIn("values: res.values }).catch(function () {})", js)  # step results not silently lost


class AssetAndClockTests(unittest.TestCase):
    setUp = _tdw.WebTests.setUp  # the fake service + Flask client (its tests are not re-run here)
    tearDown = _tdw.WebTests.tearDown

    def test_assets_served(self):
        for path in ("/static/cam.css", "/static/trellis.css", "/static/clock.js", "/static/icons.svg"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            r.close()
        for page in ("/", "/setup", "/calibrate"):
            body = self.client.get(page).get_data(as_text=True)
            self.assertIn("/static/cam.css?v=", body, page)
            self.assertNotIn("{{", body, page)

    def test_versioned_static_cached(self):
        body = self.client.get("/").get_data(as_text=True)
        v = re.search(r"/static/cam\.css\?v=([0-9a-f]+)", body).group(1)
        self.assertIn("/static/icons.svg?v=%s#i-" % v, body)
        r = self.client.get("/static/icons.svg?v=" + v)
        self.assertIn("max-age=31536000", r.headers["Cache-Control"])
        r.close()
        r = self.client.get("/static/icons.svg")  # unversioned: revalidated as before
        self.assertNotIn("max-age=31536000", r.headers.get("Cache-Control", ""))
        r.close()

    def post(self, epoch_s, **kw):
        return self.client.post("/api/time", json=dict({"epoch_ms": int(epoch_s * 1000)}, **kw))

    def test_rejects_before_build_epoch(self):
        self.svc.time_synced = False
        with mock.patch.object(web, "_is_linux", return_value=True), \
                mock.patch.object(web, "_set_system_clock", return_value=(True, "")) as setter:
            self.assertEqual(self.post(web.MIN_PLAUSIBLE_EPOCH - 3600).status_code, 400)
            setter.assert_not_called()

    def test_backwards_needs_confirm(self):
        self.svc.time_synced = False
        with mock.patch.object(web, "_is_linux", return_value=True), \
                mock.patch.object(web, "_set_system_clock", return_value=(True, "")) as setter:
            r = self.post(time.time() - 600)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.get_json()["need_confirm"], "backwards")
            setter.assert_not_called()
            self.assertEqual(self.svc.events, [])
            r = self.post(time.time() - 600, confirm_backwards=True)
            self.assertTrue(r.get_json()["set"])
            setter.assert_called_once()
            # within 5 s backwards: a no-op, no confirmation needed
            setter.reset_mock()
            r = self.post(time.time() - 3)
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.get_json()["set"])
            setter.assert_not_called()

    def test_far_future_needs_confirm(self):
        self.svc.time_synced = False
        with mock.patch.object(web, "_is_linux", return_value=True), \
                mock.patch.object(web, "_set_system_clock", return_value=(True, "")) as setter:
            r = self.post(time.time() + 2 * 86400)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.get_json()["need_confirm"], "forward")
            setter.assert_not_called()
            r = self.post(time.time() + 2 * 86400, confirm_forward=True)
            self.assertTrue(r.get_json()["set"])
            # under a day ahead of max(now, last photo): set without confirmation
            setter.reset_mock()
            self.assertTrue(self.post(time.time() + 3600).get_json()["set"])
            setter.assert_called_once()

    def test_future_bound_uses_last_capture(self):
        self.svc.time_synced = False
        ahead = time.time() + 3 * 86400
        orig = self.svc.status

        def status():
            st = orig()
            st["last_capture"]["timestamp_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ahead))
            return st

        self.svc.status = status
        with mock.patch.object(web, "_is_linux", return_value=True), \
                mock.patch.object(web, "_set_system_clock", return_value=(True, "")):
            r = self.post(ahead + 3600)  # a day+ past the Pi clock, but within a day of the last photo
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.get_json()["set"])

    def test_last_capture_epoch(self):
        self.assertEqual(web._last_capture_epoch({"last_capture": {"timestamp_utc": "2026-12-01T00:00:00Z"}}), 1796083200)
        self.assertIsNone(web._last_capture_epoch({"last_capture": None}))
        self.assertIsNone(web._last_capture_epoch({"last_capture": {"timestamp_utc": "garbage"}}))


@unittest.skipUnless(shutil.which("node"), "node not found")
class ClockPlanTests(unittest.TestCase):
    """static/clock.js: when the page may set the camera clock on its own."""

    def plan(self, st, phone_ms):
        src = (PKG / "static" / "clock.js").read_text(encoding="utf-8")
        js = "var window = {};\n" + src + "\nconsole.log(JSON.stringify(window.TrellisClock.plan(%s, %d)));" % (json.dumps(st), phone_ms)
        r = subprocess.run(["node", "-e", js], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        return json.loads(r.stdout)

    NOW = 1796083200000 + 15 * 86400000  # 2026-12-16

    def st(self, offset_s=0, **kw):
        d = {"server_epoch_ms": self.NOW + int(offset_s * 1000), "time_synced": False, "rtc_present": False,
             "last_capture": {"timestamp_utc": "2026-12-15T12:00:00Z"}}
        d.update(kw)
        return d

    def test_agrees(self):
        p = self.plan(self.st(-3), self.NOW)
        self.assertEqual(p["action"], "none")

    def test_auto_only_when_clock_clearly_wrong_and_behind(self):
        old = 1704067200000  # 2024: fake-hwclock after a power cut
        self.assertEqual(self.plan({"server_epoch_ms": old, "time_synced": False}, self.NOW)["action"], "auto")
        # behind its own last photo
        self.assertEqual(self.plan(self.st(-2 * 86400), self.NOW)["action"], "auto")
        # a plausible clock 10 min behind: ask, don't auto-set
        self.assertEqual(self.plan(self.st(-600), self.NOW)["action"], "ask")

    def test_never_auto_backwards_ntp_or_rtc(self):
        self.assertEqual(self.plan(self.st(600), self.NOW)["action"], "ask")  # phone behind -> backward step
        p = self.plan(self.st(-2 * 86400, time_synced=True), self.NOW)
        self.assertEqual((p["action"], p["canSet"]), ("ask", False))
        p = self.plan(self.st(-2 * 86400, rtc_present=True), self.NOW)
        self.assertEqual((p["action"], p["reason"], p["canSet"]), ("ask", "rtc", True))


if __name__ == "__main__":
    unittest.main()
