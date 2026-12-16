"""Unit tests for device/ble/ble_logic.py (pure logic; no D-Bus/BlueZ needed).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_ble*.py"
"""

import json
import os
import py_compile
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLE_DIR = os.path.join(ROOT, "device", "ble")
if BLE_DIR not in sys.path:
    sys.path.insert(0, BLE_DIR)

import ble_logic as L  # noqa: E402


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class FakeHotspot(L.HotspotBackend):
    def __init__(self, on=False, clients=0, ssid="Trellis-test", fail_up=False):
        self.on = on
        self.clients = clients
        self.ssid = ssid
        self.fail_up = fail_up
        self.calls = []

    def info(self):
        return L.HotspotInfo(
            on=self.on,
            ssid=self.ssid,
            ip="10.42.0.1" if self.on else None,
            clients=self.clients if self.on else 0,
        )

    def up(self):
        self.calls.append("up")
        if self.fail_up:
            raise L.BackendError("nmcli exit 4: no AP")
        self.on = True

    def down(self):
        self.calls.append("down")
        self.on = False


def make_controller(on=False, clients=0, timeout=30 * 60, clock=None, **guard_kw):
    clock = clock or FakeClock()
    hs = FakeHotspot(on=on, clients=clients)
    guard = L.PinGuard("123456", clock=clock, **guard_kw)
    events = []
    ctl = L.Controller(hs, guard, L.AutoOffTimer(timeout, clock=clock), captures_fn=lambda: 42,
                       on_change=events.append)
    return ctl, hs, clock, events


# --------------------------------------------------------------------------- parsing


class ParseCommandTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(L.parse_command(b"123456:on"), ("123456", "on"))
        self.assertEqual(L.parse_command(b"123456:off"), ("123456", "off"))
        self.assertEqual(L.parse_command(b"123456:toggle"), ("123456", "toggle"))

    def test_tolerant(self):
        self.assertEqual(L.parse_command(b" 123456 : ON \r\n"), ("123456", "on"))
        self.assertEqual(L.parse_command(b"123456:off\x00"), ("123456", "off"))
        self.assertEqual(L.parse_command("0042:Off"), ("0042", "off"))
        self.assertEqual(L.parse_command([0x31, 0x32, 0x33, 0x34, 0x3A, 0x6F, 0x6E]), ("1234", "on"))
        self.assertEqual(L.parse_command(bytearray(b"1234:on")), ("1234", "on"))

    def test_rejects(self):
        for bad in (b"", b"on", b"123456", b"123456:", b":on", b"123456:reboot",
                    b"\xff\xfe:on", b"1" * 70 + b":on"):
            with self.subTest(bad=bad):
                with self.assertRaises(L.CommandError) as cm:
                    L.parse_command(bad)
                self.assertEqual(cm.exception.kind, L.CommandError.FORMAT)


class ConfigTests(unittest.TestCase):
    def test_defaults_and_overrides(self):
        cfg = L.parse_config_text(
            "[ble]\npin = 482913\nauto_off_minutes = 10  # comment\nencryption = yes\n"
            "hotspot_script =\n"
        )
        self.assertEqual(cfg.pin, "482913")
        self.assertEqual(cfg.auto_off_minutes, 10)
        self.assertTrue(cfg.encryption)
        self.assertEqual(cfg.hotspot_script, "")
        self.assertEqual(cfg.connection, "trellis-hotspot")
        self.assertEqual(cfg.max_failures, 5)

    def test_default_script(self):
        cfg = L.parse_config_text("[ble]\npin=1234\n")
        self.assertEqual(cfg.hotspot_script, "/opt/trellis-cam/hotspot.sh")
        self.assertEqual(cfg.status_url, "http://127.0.0.1/api/status")

    def test_bad_pin(self):
        for text in ("[ble]\n", "[ble]\npin=12\n", "[ble]\npin=12 34\n", "[ble]\npin=12:34\n", "pin=1234"):
            with self.subTest(text=text):
                with self.assertRaises(L.ConfigError):
                    L.parse_config_text(text)

    def test_bad_numbers(self):
        with self.assertRaises(L.ConfigError):
            L.parse_config_text("[ble]\npin=1234\nauto_off_minutes=soon\n")
        with self.assertRaises(L.ConfigError):
            L.parse_config_text("[ble]\npin=1234\nmax_failures=0\n")

    def test_load_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ble.conf")
            with open(p, "w") as f:
                f.write("[ble]\npin = 777777\nname = Trellis-Basil\n")
            cfg = L.load_config(p)
            self.assertEqual(cfg.advertised_name, "Trellis-Basil")
        with self.assertRaises(L.ConfigError):
            L.load_config(os.path.join(ROOT, "does-not-exist.conf"))

    def test_default_name(self):
        self.assertEqual(L.default_name("raspberrypi"), "Trellis-raspberrypi")
        self.assertEqual(L.default_name("trellis-01.local"), "trellis-01")
        self.assertLessEqual(len(L.default_name("x" * 60)), 24)


# --------------------------------------------------------------------------- PIN guard


class PinGuardTests(unittest.TestCase):
    def test_ok_and_bad(self):
        g = L.PinGuard("123456", clock=FakeClock())
        self.assertEqual(g.check("123456"), L.PinGuard.OK)
        self.assertEqual(g.check("000000"), L.PinGuard.BAD_PIN)
        self.assertEqual(g.attempts_left(), 4)
        self.assertEqual(g.check("123456"), L.PinGuard.OK)
        self.assertEqual(g.attempts_left(), 5)  # success resets the counter

    def test_lockout_and_backoff(self):
        clock = FakeClock()
        g = L.PinGuard("123456", max_failures=3, lockout_seconds=60, max_lockout_seconds=200, clock=clock)
        for _ in range(3):
            self.assertEqual(g.check("1"), L.PinGuard.BAD_PIN)
        self.assertAlmostEqual(g.locked_for(), 60)
        # Even the right PIN is refused while locked.
        self.assertEqual(g.check("123456"), L.PinGuard.LOCKED)
        clock.advance(59)
        self.assertEqual(g.check("123456"), L.PinGuard.LOCKED)
        clock.advance(1.01)
        # Second round of failures -> doubled lockout.
        for _ in range(3):
            g.check("2")
        self.assertAlmostEqual(g.locked_for(), 120)
        clock.advance(121)
        for _ in range(3):
            g.check("3")
        self.assertAlmostEqual(g.locked_for(), 200)  # capped
        clock.advance(201)
        self.assertEqual(g.check("123456"), L.PinGuard.OK)
        for _ in range(3):
            g.check("4")
        self.assertAlmostEqual(g.locked_for(), 60)  # success reset the back-off level

    def test_locked_attempts_do_not_extend(self):
        clock = FakeClock()
        g = L.PinGuard("123456", max_failures=2, lockout_seconds=60, clock=clock)
        g.check("x")
        g.check("x")
        for _ in range(50):
            self.assertEqual(g.check("x"), L.PinGuard.LOCKED)
        self.assertAlmostEqual(g.locked_for(), 60)


# --------------------------------------------------------------------------- auto-off


class AutoOffTests(unittest.TestCase):
    def test_fires_after_idle_timeout(self):
        clock = FakeClock()
        t = L.AutoOffTimer(1800, clock=clock)
        self.assertFalse(t.update(True, 0))  # countdown starts
        clock.advance(1799)
        self.assertFalse(t.update(True, 0))
        self.assertAlmostEqual(t.remaining(), 1)
        clock.advance(1)
        self.assertTrue(t.update(True, 0))
        self.assertIsNone(t.remaining())  # re-armed

    def test_clients_reset(self):
        clock = FakeClock()
        t = L.AutoOffTimer(600, clock=clock)
        t.update(True, 0)
        clock.advance(500)
        self.assertFalse(t.update(True, 2))  # phone joined
        clock.advance(500)
        self.assertFalse(t.update(True, 0))  # left -> fresh countdown
        clock.advance(599)
        self.assertFalse(t.update(True, 0))
        clock.advance(1)
        self.assertTrue(t.update(True, 0))

    def test_unknown_clients_and_off_and_disabled(self):
        clock = FakeClock()
        t = L.AutoOffTimer(60, clock=clock)
        t.update(True, 0)
        clock.advance(100)
        self.assertFalse(t.update(True, None))  # unknown -> never strands a user
        self.assertFalse(t.update(False, 0))
        clock.advance(100)
        self.assertFalse(t.update(False, 0))
        d = L.AutoOffTimer(0, clock=clock)
        d.update(True, 0)
        clock.advance(10 ** 6)
        self.assertFalse(d.update(True, 0))
        self.assertIsNone(d.remaining())


# --------------------------------------------------------------------------- status


class StatusTests(unittest.TestCase):
    def test_normal(self):
        out = L.format_status("on", L.HotspotInfo(True, "Trellis-01", "10.42.0.1", 2), captures=1234, off_in=0)
        d = json.loads(out)
        self.assertEqual(d, {"hotspot": "on", "ssid": "Trellis-01", "ip": "10.42.0.1", "clients": 2,
                             "captures": 1234, "off_in": 0})
        self.assertLessEqual(len(out), L.STATUS_MAX_BYTES)

    def test_size_limit_worst_case(self):
        # 32-byte SSID of 4-byte emoji -> JSON-escaped would be huge; ensure_ascii=False keeps
        # it as UTF-8, and the formatter must still stay under the limit.
        ssids = ["x" * 32, "\U0001F331" * 8, 'q"\\' * 10, "é" * 16]
        for ssid in ssids:
            for limit in (L.STATUS_MAX_BYTES, 60, 20):
                with self.subTest(ssid=ssid, limit=limit):
                    out = L.format_status("stopping", L.HotspotInfo(True, ssid, "255.255.255.255", 99999),
                                          captures=10 ** 12, off_in=10 ** 9, max_bytes=limit)
                    self.assertLessEqual(len(out), limit)
                    if limit >= 60:
                        self.assertEqual(json.loads(out.decode("utf-8"))["hotspot"], "stopping")

    def test_drop_order(self):
        info = L.HotspotInfo(True, "S" * 32, "10.42.0.1", 3)
        full = L.format_status("on", info, captures=5, off_in=100)
        out = L.format_status("on", info, captures=5, off_in=100, max_bytes=len(full) - 1)
        d = json.loads(out)
        self.assertNotIn("off_in", d)
        self.assertIn("captures", d)

    def test_off_minimal(self):
        self.assertEqual(json.loads(L.format_status("off", None)), {"hotspot": "off"})

    def test_capture_count_extraction(self):
        self.assertEqual(L.extract_capture_count({"capture_count": 7}), 7)
        self.assertEqual(L.extract_capture_count({"captures": {"total": 9, "today": 2}}), 9)
        self.assertIsNone(L.extract_capture_count({"captures": True}))
        self.assertIsNone(L.extract_capture_count([1, 2]))
        self.assertIsNone(L.fetch_capture_count(""))


# --------------------------------------------------------------------------- nmcli parsing


class FakeRunner:
    def __init__(self, responses):
        self.responses = responses  # list of (predicate, returncode, stdout)
        self.calls = []

    def __call__(self, args, **kw):
        self.calls.append((args, kw))
        key = " ".join(args)
        for match, rc, out in self.responses:
            if match in key:
                return subprocess.CompletedProcess(args, rc, out, "boom" if rc else "")
        return subprocess.CompletedProcess(args, 0, "", "")


class NmParsingTests(unittest.TestCase):
    def test_active_connections(self):
        text = "Wired connection 1:activated\ntrellis-hotspot:activated\nmy\\:wifi:activating\n"
        self.assertEqual(L.parse_active_connections(text),
                         [("Wired connection 1", "activated"), ("trellis-hotspot", "activated"),
                          ("my:wifi", "activating")])

    def test_stations(self):
        dump = ("Station aa:bb:cc:dd:ee:ff (on wlan0)\n\tinactive time:\t10 ms\n"
                "Station 11:22:33:44:55:66 (on wlan0)\n\trx bytes:\t1\n")
        self.assertEqual(L.count_stations(dump), 2)
        self.assertEqual(L.count_stations(""), 0)

    def test_first_ipv4(self):
        self.assertEqual(L.first_ipv4("10.42.0.1/24\n"), "10.42.0.1")
        self.assertEqual(L.first_ipv4("10.42.0.1/24 | 192.168.1.2/24"), "10.42.0.1")
        self.assertIsNone(L.first_ipv4(""))

    def test_info_on(self):
        r = FakeRunner([
            ("--active", 0, "trellis-hotspot:activated\n"),
            ("802-11-wireless.ssid", 0, "Trellis-01\n"),
            ("IP4.ADDRESS", 0, "10.42.0.1/24\n"),
            ("station dump", 0, "Station aa:bb:cc:dd:ee:ff (on wlan0)\n"),
        ])
        info = L.NmHotspot(runner=r, script="").info()
        self.assertEqual(info, L.HotspotInfo(True, "Trellis-01", "10.42.0.1", 1))

    def test_info_off(self):
        r = FakeRunner([("--active", 0, "preconfigured:activated\n"), ("ssid", 10, "")])
        self.assertEqual(L.NmHotspot(runner=r).info(), L.HotspotInfo(False, None, None, 0))

    def test_up_requires_existing_connection_and_uses_nmcli(self):
        r = FakeRunner([("ssid", 0, "Trellis-Basil\n")])
        hs = L.NmHotspot(runner=r, script="/opt/trellis-cam/hotspot.sh", exists=lambda p: True)
        hs.up()
        cmds = [c[0] for c in r.calls]
        self.assertIn(["nmcli", "connection", "up", "trellis-hotspot"], cmds)
        self.assertFalse(any(c[0].endswith("hotspot.sh") for c in cmds))  # never creates/renames

    def test_up_refuses_when_hotspot_not_set_up(self):
        r = FakeRunner([("ssid", 10, "")])  # nmcli: no such connection
        with self.assertRaises(L.BackendError) as cm:
            L.NmHotspot(runner=r).up()
        self.assertIn("not set up", str(cm.exception))
        self.assertFalse(any("up" in c[0] and "connection" in c[0] and c[0][-1] == "trellis-hotspot"
                             and c[0][2] == "up" for c in r.calls))

    def test_down_keeps_autoconnect(self):
        # `nmcli connection down`, not `hotspot.sh down` (which disables autoconnect):
        # a power cycle must always bring the hotspot back.
        r = FakeRunner([("--active", 0, "trellis-hotspot:activated\n")])
        L.NmHotspot(runner=r, script="/opt/trellis-cam/hotspot.sh", exists=lambda p: True).down()
        cmds = [c[0] for c in r.calls]
        self.assertIn(["nmcli", "connection", "down", "trellis-hotspot"], cmds)
        self.assertFalse(any(c[0].endswith("hotspot.sh") for c in cmds))

    def test_down_when_already_down_is_noop(self):
        r = FakeRunner([("--active", 0, "")])
        L.NmHotspot(runner=r, script="").down()
        self.assertEqual(len(r.calls), 1)

    def test_errors(self):
        r = FakeRunner([("connection up", 4, "")])
        with self.assertRaises(L.BackendError):
            L.NmHotspot(runner=r, script="").up()

        def missing(args, **kw):
            raise FileNotFoundError("nmcli")
        with self.assertRaises(L.BackendError):
            L.NmHotspot(runner=missing).info()


# --------------------------------------------------------------------------- controller


class ControllerTests(unittest.TestCase):
    def test_authorize_and_execute_on(self):
        ctl, hs, clock, events = make_controller(on=False)
        ctl.poll()
        self.assertEqual(ctl.state_bytes(), b"off")
        self.assertEqual(ctl.authorize(b"123456:on"), "on")
        self.assertEqual(ctl.result_bytes(), b"pending:on")
        self.assertEqual(ctl.execute("on"), "ok:on")
        self.assertEqual(hs.calls, ["up"])
        self.assertEqual(ctl.state_bytes(), b"on")
        self.assertIn("state", events)
        d = json.loads(ctl.status_bytes())
        self.assertEqual(d["hotspot"], "on")
        self.assertEqual(d["captures"], 42)

    def test_wrong_pin_and_lock(self):
        ctl, hs, clock, events = make_controller(max_failures=2, lockout_seconds=60)
        with self.assertRaises(L.CommandError) as cm:
            ctl.authorize(b"000000:on")
        self.assertEqual(cm.exception.kind, L.CommandError.PIN)
        self.assertIn(b"1 left", ctl.result_bytes())
        with self.assertRaises(L.CommandError):
            ctl.authorize(b"000000:on")
        with self.assertRaises(L.CommandError) as cm:
            ctl.authorize(b"123456:on")
        self.assertEqual(cm.exception.kind, L.CommandError.LOCKED)
        self.assertTrue(ctl.result_bytes().startswith(b"err:locked"))
        clock.advance(61)
        self.assertEqual(ctl.authorize(b"123456:on"), "on")
        self.assertEqual(hs.calls, [])  # authorize never touches the backend

    def test_format_error_does_not_count_as_pin_failure(self):
        ctl, hs, clock, events = make_controller(max_failures=1)
        for _ in range(5):
            with self.assertRaises(L.CommandError) as cm:
                ctl.authorize(b"garbage")
            self.assertEqual(cm.exception.kind, L.CommandError.FORMAT)
        self.assertEqual(ctl.authorize(b"123456:off"), "off")

    def test_busy(self):
        ctl, hs, clock, events = make_controller()
        ctl.authorize(b"123456:on")
        with self.assertRaises(L.CommandError) as cm:
            ctl.authorize(b"123456:off")
        self.assertEqual(cm.exception.kind, L.CommandError.BUSY)
        ctl.execute("on")
        ctl.authorize(b"123456:off")  # busy cleared

    def test_toggle_and_noop(self):
        ctl, hs, clock, events = make_controller(on=True, clients=1)
        ctl.poll()
        ctl.authorize(b"123456:toggle")
        self.assertEqual(ctl.execute("toggle"), "ok:off")
        ctl.authorize(b"123456:off")
        self.assertEqual(ctl.execute("off"), "ok:off")  # already off: no backend call
        self.assertEqual(hs.calls, ["down"])
        ctl.authorize(b"123456:toggle")
        self.assertEqual(ctl.execute("toggle"), "ok:on")
        ctl.authorize(b"123456:on")
        self.assertEqual(ctl.execute("on"), "ok:on")  # already on: AP not restarted
        self.assertEqual(hs.calls, ["down", "up"])

    def test_backend_failure(self):
        ctl, hs, clock, events = make_controller()
        hs.fail_up = True
        ctl.authorize(b"123456:on")
        res = ctl.execute("on")
        self.assertTrue(res.startswith("err:"))
        self.assertEqual(ctl.state, L.STATE_OFF)
        self.assertLessEqual(len(ctl.result_bytes()), L.RESULT_MAX_BYTES)
        ctl.authorize(b"123456:on")  # not stuck busy

    def test_auto_off_with_fake_clock(self):
        clock = FakeClock()
        ctl, hs, clock, events = make_controller(on=False, timeout=30 * 60, clock=clock)
        ctl.authorize(b"123456:on")
        ctl.execute("on")
        hs.clients = 1
        for _ in range(10):  # a phone is connected for 50 minutes
            clock.advance(300)
            ctl.poll()
        self.assertTrue(hs.on)
        hs.clients = 0
        ctl.poll()  # idle countdown starts
        self.assertEqual(json.loads(ctl.status_bytes())["off_in"], 1800)
        clock.advance(29 * 60)
        ctl.poll()
        self.assertTrue(hs.on)
        clock.advance(60)
        ctl.poll()
        self.assertFalse(hs.on)
        self.assertEqual(hs.calls, ["up", "down"])
        self.assertEqual(ctl.result, "auto-ok:off")
        self.assertEqual(ctl.state, L.STATE_OFF)

    def test_auto_off_grace_restarts_on_command(self):
        ctl, hs, clock, events = make_controller(on=False, clients=0, timeout=600)
        ctl.authorize(b"123456:on")
        ctl.execute("on")  # switched on over Bluetooth -> auto-off applies
        clock.advance(590)
        ctl.authorize(b"123456:on")
        ctl.execute("on")  # already on, but restarts the grace period
        clock.advance(20)
        ctl.poll()
        self.assertTrue(hs.on)
        clock.advance(600)
        ctl.poll()
        self.assertFalse(hs.on)

    def test_auto_off_ignores_hotspot_not_started_over_ble(self):
        # Hotspot already on at boot (install.sh --hotspot): never auto-off.
        ctl, hs, clock, events = make_controller(on=True, clients=0, timeout=600)
        ctl.poll()
        clock.advance(10 * 600)
        ctl.poll()
        self.assertTrue(hs.on)
        ctl.authorize(b"123456:on")
        ctl.execute("on")  # "on" while already on does not start a BLE session either
        clock.advance(10 * 600)
        ctl.poll()
        self.assertTrue(hs.on)

    def _web_controller(self, marker):
        clock = FakeClock()
        hs = FakeHotspot(on=False, clients=0)
        ctl = L.Controller(hs, L.PinGuard("123456", clock=clock), L.AutoOffTimer(600, clock=clock),
                           captures_fn=lambda: 1, web_on_since_fn=lambda: marker["t"], wall_clock=clock)
        return ctl, hs, clock

    def test_web_hotspot_on_is_persistent(self):
        # The web UI switches on a hotspot that is already up from a Bluetooth session (trellis-net
        # touches /run/trellis/hotspot-web-on): auto-off must never switch it off afterwards.
        marker = {"t": None}
        ctl, hs, clock = self._web_controller(marker)
        ctl.authorize(b"123456:on")
        ctl.execute("on")
        clock.advance(300)
        marker["t"] = clock()  # web "hotspot on" now
        ctl.poll()
        self.assertFalse(ctl.ble_session)
        clock.advance(10 * 600)
        ctl.poll()
        self.assertTrue(hs.on)
        self.assertEqual(hs.calls, ["up"])
        self.assertNotIn("off_in", json.loads(ctl.status_bytes()))

    def test_old_web_marker_does_not_cancel_later_ble_session(self):
        # Web switched it on earlier, Bluetooth switched it off and on again: auto-off applies again.
        marker = {"t": 500.0}
        ctl, hs, clock = self._web_controller(marker)
        ctl.authorize(b"123456:on")
        ctl.execute("on")  # session starts at t=1000 > marker
        ctl.poll()
        self.assertTrue(ctl.ble_session)
        clock.advance(601)
        ctl.poll()
        self.assertFalse(hs.on)

    def test_web_marker_errors_are_ignored(self):
        clock = FakeClock()
        hs = FakeHotspot(on=False)

        def boom():
            raise OSError("no /run")

        ctl = L.Controller(hs, L.PinGuard("123456", clock=clock), L.AutoOffTimer(600, clock=clock),
                           web_on_since_fn=boom, wall_clock=clock)
        ctl.authorize(b"123456:on")
        ctl.execute("on")
        ctl.poll()
        self.assertTrue(ctl.ble_session)

    def test_web_marker_mtime(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "hotspot-web-on")
            self.assertIsNone(L.web_marker_mtime(p))
            open(p, "w").close()
            self.assertIsInstance(L.web_marker_mtime(p), float)
        self.assertEqual(L.WEB_HOTSPOT_MARKER, "/run/trellis/hotspot-web-on")

# --------------------------------------------------------------------------- storage alerts


def _alert(level, code, message="", **details):
    return dict(level=level, code=code, message=message, since="2026-12-15T10:00:00Z", **details)


def _status(*alerts, **storage):
    return {"capture_count": 7, "storage": dict(storage, alerts=list(alerts))}


class AlertFormatTests(unittest.TestCase):
    def check(self, data, text):
        a = L.extract_alert(data)
        self.assertIsNotNone(a)
        self.assertEqual(a.text, text)
        self.assertLessEqual(len(a.text.encode("ascii")), L.ALERT_MAX_BYTES)
        return a

    def test_usb_nearly_full(self):
        self.check(_status(_alert("warning", "usb_nearly_full", "USB stick nearly full", hours_left=9)),
                   "w:USB ~9h left")
        self.check(_status(_alert("warning", "usb_nearly_full", "USB stick nearly full: about 2 days left")),
                   "w:USB ~2d left")
        self.check(_status(_alert("warning", "usb_nearly_full", "USB stick nearly full")), "w:USB nearly full")
        self.check(_status(_alert("warning", "usb_nearly_full", details={"days_remaining": 0.4})),
                   "w:USB ~10h left")

    def test_usb_full_variants(self):
        self.check(_status(_alert("critical", "usb_full", "USB stick full - saving to the SD card",
                                  days_left=3.2, raw_paused=True)), "!:USB full>SD 3d RAW off")
        # details only from the storage block (active medium, SD estimate, RAW pause)
        self.check(_status(_alert("critical", "usb_full", "USB stick full"), active="sd", raw_paused=True,
                           sd={"days_remaining": 5}), "!:USB full>SD 5d RAW off")
        self.check(_status(_alert("critical", "usb_full", "USB stick full", action="sd", days_left=1)),
                   "!:USB full>SD 24h")
        self.check(_status(_alert("critical", "usb_full", "USB stick full, switched to the other stick")),
                   "!:USB full>next stick")
        self.check(_status(_alert("critical", "usb_full", "USB stick full: skipping photos")),
                   "!:USB full, skipping")
        self.check(_status(_alert("critical", "usb_full", "USB stick full"), active="none"), "!:USB full, skipping")
        self.check(_status(_alert("critical", "usb_full", "")), "!:USB full")

    def test_all_full_and_sd(self):
        self.check(_status(_alert("critical", "all_full", "All storage full, skipping photos")),
                   "!:all full, skipping")
        self.check(_status(_alert("critical", "sd_reserve", "SD card reserve reached, skipping photos")),
                   "!:SD reserve, skipping")
        self.check(_status(_alert("warning", "sd_reserve", "SD card close to its reserve")), "w:SD at reserve")
        self.check(_status(_alert("warning", "sd_nearly_full", "", days_left=4)), "w:SD ~4d left")
        self.check(_status(_alert("warning", "raw_paused", "RAW paused")), "w:RAW paused, low space")

    def test_unknown_code_uses_ascii_message(self):
        a = self.check(_status(_alert("critical", "brand_new_code",
                                      "Stick “DATA” — café \\ → something rather long here")),
                       "!:Stick 'DATA' - cafe / > something rath")
        self.assertTrue(a.critical)
        self.check(_status(_alert("weird-level", "x_y", "")), "w:x y")
        self.check(_status(_alert("critical", "", "")), "!:storage problem")

    def test_level_letter_never_lost(self):
        a = L.extract_alert(_status(_alert("critical", "zzz", "x" * 500)))
        self.assertTrue(a.text.startswith("!:"))
        self.assertEqual(len(a.text), L.ALERT_MAX_BYTES)

    def test_most_severe_wins(self):
        data = _status(_alert("warning", "usb_nearly_full", hours_left=5),
                       _alert("critical", "usb_full", "USB stick full", action="sd"),
                       _alert("warning", "raw_paused", "RAW paused"),
                       _alert("critical", "all_full", "All full"))
        a = L.extract_alert(data)
        self.assertEqual(a.text, "!:all full, skipping")
        self.assertEqual(a.count, 4)
        a = L.extract_alert(_status(_alert("warning", "raw_paused"), _alert("warning", "usb_nearly_full"),
                                    _alert("info", "usb_ok"), _alert("critical", "x", "old", active=False)))
        self.assertEqual(a.text, "w:USB nearly full")
        self.assertEqual(a.count, 2)
        # critical beats warning regardless of order / code
        a = L.extract_alert(_status(_alert("warning", "all_full"), _alert("critical", "usb_nearly_full")))
        self.assertTrue(a.text.startswith("!:USB"))

    def test_empty_alerts_list_means_no_alert(self):
        self.assertIsNone(L.extract_alert(_status()))
        # an explicit (empty) list wins over the legacy fields
        self.assertIsNone(L.extract_alert({"storage": {"alerts": [], "warning": "USB stick missing, saving to SD"},
                                           "storage_warning": "USB stick missing, saving to SD"}))

    def test_legacy_status_format(self):
        st = {"storage": {"active": "sd", "warning": "USB stick missing, saving to SD", "error": None,
                          "raw_warning": None}, "storage_warning": "USB stick missing, saving to SD"}
        self.assertEqual(L.extract_alert(st).text, "w:USB missing>SD")
        st = {"storage": {"active": "none", "error": None, "raw_warning": None,
                          "warning": "USB stick removed: photos are NOT being saved (fallback: skip)"}}
        self.assertEqual(L.extract_alert(st).text, "!:USB removed, skipping")
        st = {"storage": {"active": "sd", "warning": "USB stick missing, saving to SD",
                          "error": "USB stick required but missing",
                          "raw_warning": "RAW (DNG) paused: 300 MB free on the SD card (DNGs need more than 500 MB)"}}
        a = L.extract_alert(st)
        self.assertEqual(a.text, "!:USB missing (required)")
        self.assertEqual(a.count, 3)
        self.assertEqual(L.extract_alert({"storage_warning": "RAW (DNG) paused: 3 MB free"}).text,
                         "w:RAW paused, low space")
        self.assertIsNone(L.extract_alert({"capture_count": 3, "storage": {"warning": None, "error": None}}))
        self.assertIsNone(L.extract_alert({"capture_count": 3}))  # pre-USB web UI

    def test_bad_input_never_raises(self):
        for bad in (None, [], "x", 5, {"storage": "x"}, {"storage": {"alerts": "nope"}},
                    {"storage": {"alerts": [None, 3, "x", {"level": 5, "code": 7, "message": 9}]}},
                    {"storage": {"alerts": [{"level": "critical", "code": "usb_full", "days_left": "3",
                                             "details": "x", "raw_paused": "yes"}], "sd": 4, "active": 1}}):
            with self.subTest(bad=bad):
                a = L.extract_alert(bad)
                if a is not None:
                    self.assertRegex(a.text, r"^[!w]:[ -~]+$")

    def test_alert_survives_budget_with_long_ssid(self):
        alert = L.extract_alert(_status(_alert("warning", "usb_nearly_full", hours_left=9),
                                        _alert("critical", "usb_full", "USB stick full", days_left=3,
                                               raw_paused=True, action="sd")))
        for ssid in ("x" * 32, "\U0001F331" * 8, 'q"\\' * 10, "é" * 16):
            with self.subTest(ssid=ssid):
                out = L.format_status("stopping", L.HotspotInfo(True, ssid, "255.255.255.255", 99999),
                                      captures=10 ** 12, off_in=10 ** 9, alert=alert)
                self.assertLessEqual(len(out), L.STATUS_MAX_BYTES)
                d = json.loads(out.decode("utf-8"))
                self.assertEqual(d["alert"], "!:USB full>SD 3d RAW off")
                self.assertEqual(d["hotspot"], "stopping")
                self.assertTrue(out.startswith(b'{"hotspot":"stopping","alert":"!:'))  # early in notifications
        # Tight budget: ip/clients/captures/off_in/alerts go and the SSID is cut before the alert.
        out = L.format_status("on", L.HotspotInfo(True, "S" * 32, "10.42.0.1", 3), captures=5, off_in=100,
                              alert=alert, max_bytes=80)
        d = json.loads(out)
        self.assertEqual(d["alert"], "!:USB full>SD 3d RAW off")
        for k in ("alerts", "off_in", "captures", "clients", "ip"):
            self.assertNotIn(k, d)
        self.assertLess(len(d["ssid"]), 32)
        # Absurd budget: alert shortened, but the level letter stays.
        out = L.format_status("on", L.HotspotInfo(True, "S" * 32), alert=alert, max_bytes=40)
        self.assertLessEqual(len(out), 40)
        self.assertTrue(json.loads(out)["alert"].startswith("!:"))

    def test_alerts_count_only_when_it_fits(self):
        alert = L.StorageAlert("w:USB ~9h left", count=3)
        d = json.loads(L.format_status("on", L.HotspotInfo(True, "Trellis-01", "10.42.0.1", 1), alert=alert))
        self.assertEqual(d["alerts"], 3)
        d = json.loads(L.format_status("on", None, alert=L.StorageAlert("w:USB ~9h left", count=1)))
        self.assertNotIn("alerts", d)
        self.assertNotIn("alert", json.loads(L.format_status("on", None, alert=None)))

    def test_fetch_status_tolerates_failures(self):
        import http.server
        import threading

        bodies = {"/ok": b'{"capture_count": 4, "storage": {"alerts": [{"level": "critical", "code": "all_full"}]}}',
                  "/bad": b"{not json", "/list": b"[1, 2]"}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/slow":
                    import time as _t
                    _t.sleep(1.0)
                body = bodies.get(self.path, b"{}")
                try:
                    self.send_response(200 if self.path in bodies or self.path == "/slow" else 500)
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:  # /slow: the client already gave up
                    pass

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            data = L.fetch_status(base + "/ok")
            self.assertEqual(L.extract_capture_count(data), 4)
            self.assertEqual(L.extract_alert(data).text, "!:all full, skipping")
            self.assertIsNone(L.fetch_status(base + "/bad"))
            self.assertIsNone(L.fetch_status(base + "/list"))
            self.assertIsNone(L.fetch_status(base + "/missing"))  # HTTP 500
            self.assertIsNone(L.fetch_status(base + "/slow", timeout=0.2))
            self.assertIsNone(L.fetch_status(""))
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertIsNone(L.fetch_status(base + "/ok", timeout=0.5))  # connection refused


def make_alert_controller(responses):
    """Controller whose /api/status replies come from ``responses`` (one per poll)."""
    clock = FakeClock()
    hs = FakeHotspot(on=True, clients=1)
    events = []
    calls = []

    def status_fn():
        calls.append(1)
        r = responses.pop(0) if responses else None
        if isinstance(r, Exception):
            raise r
        return r

    ctl = L.Controller(hs, L.PinGuard("123456", clock=clock), L.AutoOffTimer(1800, clock=clock),
                       on_change=events.append, status_fn=status_fn)
    return ctl, events, calls


class AlertNotifyTests(unittest.TestCase):
    def test_notify_on_appear_change_and_clear(self):
        warn = _status(_alert("warning", "usb_nearly_full", hours_left=9))
        crit = _status(_alert("critical", "usb_full", "USB stick full", action="sd", days_left=3))
        ctl, events, calls = make_alert_controller([_status(), warn, warn, crit, crit, _status()])

        def poll():
            events.clear()
            ctl.poll()
            return json.loads(ctl.status_bytes())

        d = poll()
        self.assertNotIn("alert", d)
        self.assertEqual(d["captures"], 7)
        self.assertNotIn("alert", events)
        self.assertEqual(poll()["alert"], "w:USB ~9h left")  # appears
        self.assertIn("alert", events)
        poll()  # unchanged -> no alert event
        self.assertNotIn("alert", events)
        self.assertEqual(poll()["alert"], "!:USB full>SD 3d")  # level changed
        self.assertIn("alert", events)
        poll()
        self.assertNotIn("alert", events)
        self.assertNotIn("alert", poll())  # cleared
        self.assertIn("alert", events)
        self.assertEqual(len(calls), 6)  # exactly one /api/status request per poll

    def test_fetch_failures_keep_ble_working(self):
        crit = _status(_alert("critical", "all_full"))
        ctl, events, calls = make_alert_controller([crit, None, crit, ValueError("boom"), {"storage": 5}])
        ctl.poll()
        self.assertEqual(json.loads(ctl.status_bytes())["alert"], "!:all full, skipping")
        ctl.poll()  # web UI down -> no alert key, no captures, state still known
        d = json.loads(ctl.status_bytes())
        self.assertEqual(d["hotspot"], "on")
        self.assertNotIn("alert", d)
        self.assertNotIn("captures", d)
        ctl.poll()
        ctl.poll()  # status_fn raising
        self.assertEqual(ctl.state, L.STATE_ON)
        self.assertNotIn("alert", json.loads(ctl.status_bytes()))
        ctl.poll()  # garbage JSON object
        self.assertEqual(json.loads(ctl.status_bytes())["hotspot"], "on")

    def test_old_captures_fn_still_works(self):
        ctl, hs, clock, events = make_controller(on=True, clients=1)
        ctl.poll()
        d = json.loads(ctl.status_bytes())
        self.assertEqual(d["captures"], 42)
        self.assertNotIn("alert", d)

    def test_status_cli_prints_alert(self):
        import contextlib
        import io
        import trellis_ble

        class Ctl:
            alert = L.StorageAlert("!:all full, skipping", count=2, message="All storage full", level="critical")

            def poll(self):
                pass

            def status_bytes(self):
                return L.format_status("off", None, alert=self.alert)

        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ble.conf")
            with open(p, "w") as f:
                f.write("[ble]\npin=123456\n")
            orig = L.build_controller
            L.build_controller = lambda cfg, **kw: Ctl()
            try:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(trellis_ble.main(["--config", p, "--status"]), 0)
            finally:
                L.build_controller = orig
        self.assertEqual(json.loads(out.getvalue())["alert"], "!:all full, skipping")
        self.assertIn("storage alert [critical]: !:all full, skipping (+1 more) - All storage full", err.getvalue())


class ToggleHtmlTests(unittest.TestCase):
    PATH = os.path.join(BLE_DIR, "toggle.html")

    def _script(self):
        import re
        with open(self.PATH, encoding="utf-8") as f:
            html = f.read()
        m = re.search(r"<script>(.*?)</script>", html, re.S)
        self.assertIsNotNone(m)
        return m.group(1)

    def _node(self):
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        return node

    def test_script_syntax(self):
        node = self._node()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "toggle.js")
            with open(p, "w", encoding="utf-8") as f:
                f.write(self._script())
            r = subprocess.run([node, "--check", p], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_describe_alert_wording(self):
        node = self._node()
        src = self._script()
        start, end = src.index("// --- alert-text begin"), src.index("// --- alert-text end")
        cases = {
            "w:USB ~9h left": "USB stick nearly full: about 9 hours left",
            "w:USB ~3d left": "USB stick nearly full: about 3 days left",
            "w:USB nearly full": "USB stick nearly full",
            "!:USB full>SD 3d RAW off": "USB stick full: saving to the SD card (about 3 days left), RAW (DNG) paused",
            "!:USB full>SD": "USB stick full: saving to the SD card",
            "!:USB full>next stick": "USB stick full: switched to the next stick",
            "!:USB full, skipping": "USB stick full: photos are NOT being saved",
            "!:all full, skipping": "All storage is full: photos are NOT being saved",
            "!:SD reserve, skipping": "SD card is down to its reserve: photos are NOT being saved",
            "w:USB missing>SD": "USB stick missing, saving to SD",
            "w:RAW paused, low space": "RAW (DNG) paused: low free space; JPEGs continue",
            "!:something new": "something new",
        }
        js = src[start:end] + "\nconst cases = " + json.dumps(cases) + ";\n" + (
            "const out = {}; for (const k of Object.keys(cases)) { const a = describeAlert(k); "
            "out[k] = [a.critical, a.text]; }\n"
            "out.bad = [describeAlert(undefined), describeAlert(''), describeAlert('xx')];\n"
            "console.log(JSON.stringify(out));\n")
        r = subprocess.run([node, "-e", js], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        for k, want in cases.items():
            self.assertEqual(out[k], [k.startswith("!"), want], k)
        self.assertEqual(out["bad"], [None, None, None])

    def test_banner_cleared_when_key_missing(self):
        src = self._script()
        self.assertIn('if (!a) { box.hidden = true; return; }', src)
        self.assertIn("showAlert(obj);", src)


class WorkerTests(unittest.TestCase):
    def test_worker_runs_commands(self):
        import threading
        ctl, hs, clock, events = make_controller()
        done = threading.Event()
        ctl.on_change = lambda what: done.set() if what == "status" and hs.on else None
        w = L.Worker(ctl, poll_seconds=0.05)
        w.start()
        try:
            ctl.authorize(b"123456:on")
            w.submit("on")
            self.assertTrue(done.wait(5))
        finally:
            w.stop()
            w.join(5)
        self.assertTrue(hs.on)


class EntryPointTests(unittest.TestCase):
    def test_modules_compile(self):
        for name in ("ble_logic.py", "ble_dbus.py", "trellis_ble.py"):
            py_compile.compile(os.path.join(BLE_DIR, name), doraise=True,
                               cfile=os.path.join(tempfile.gettempdir(), name + "c"))

    def test_trellis_ble_imports_without_dbus(self):
        import trellis_ble
        self.assertNotIn("dbus", sys.modules.get("trellis_ble").__dict__)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "ble.conf")
            with open(p, "w") as f:
                f.write("[ble]\npin=123456\n")
            self.assertEqual(trellis_ble.main(["--config", p, "--check-config"]), 0)
            self.assertEqual(trellis_ble.main(["--config", os.path.join(d, "missing.conf")]), 2)

    def test_shell_and_unit_files_use_lf(self):
        for name in ("install_ble.sh", "trellis-ble.service"):
            with open(os.path.join(BLE_DIR, name), "rb") as f:
                self.assertNotIn(b"\r\n", f.read(), name)


if __name__ == "__main__":
    unittest.main()
