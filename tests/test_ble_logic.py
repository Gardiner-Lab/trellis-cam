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
