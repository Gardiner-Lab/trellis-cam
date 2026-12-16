"""Tests for the web UI Hotspot / Bluetooth switches (device/trellis_cam/network.py) with a fake
trellis-net runner (no Pi, no sudo).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_network*.py"
"""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "device"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from trellis_cam import network, web  # noqa: E402
from test_device_web import FakeService  # noqa: E402

STATUS = {
    "hostname": "Trellis-CAM1",
    "hotspot": {"configured": True, "active": False, "autoconnect": False, "ssid": "Trellis-CAM1",
                "clients": 0, "address": "10.42.0.1"},
    "wifi": {"active_connection": "Home", "ssid": "HomeNet"},
    "known_wifi_saved": [{"name": "Home", "ssid": "HomeNet"}],
    "ethernet": False,
    "ble": {"installed": True, "enabled": True, "active": True},
}


class FakeRunner:
    def __init__(self, status=None):
        self.st = copy.deepcopy(status or STATUS)
        self.calls = []
        self.rc = {}  # (cmd, arg) -> (rc, stdout, stderr)

    def __call__(self, args, timeout):
        self.calls.append(tuple(args))
        key = tuple(args)
        if key in self.rc:
            rc, out, err = self.rc[key]
        elif key == ("status",):
            rc, out, err = 0, json.dumps(self.st), ""
        else:
            rc, out, err = 0, json.dumps({"ok": True, "changed": True, "scheduled": args[0] == "hotspot",
                                          "delay_s": 3 if args[0] == "hotspot" else 0,
                                          "message": f"{args[0]} {args[1]} done"}), ""
        return subprocess.CompletedProcess(["sudo"] + list(args), rc, out, err)


class NetworkApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.svc = FakeService(self.tmp)
        self.app = web.create_app(self.svc)
        self.app.testing = True
        self.runner = FakeRunner()
        self.app.extensions[network.EXT_KEY].runner = self.runner
        self.client = self.app.test_client()

    def post(self, path, body, remote="192.168.1.50"):
        # From the hotspot subnet the captive portal redirects any Host other than 10.42.0.1.
        headers = {"Host": "10.42.0.1"} if remote.startswith("10.42.0.") else {}
        r = self.client.post(path, json=body, environ_base={"REMOTE_ADDR": remote}, headers=headers)
        return r.status_code, r.get_json()

    def test_status(self):
        r = self.client.get("/api/network")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        st = r.get_json()
        self.assertTrue(st["available"])
        self.assertFalse(st["client_via_hotspot"])
        self.assertEqual(st["hotspot"]["ssid"], "Trellis-CAM1")
        self.assertEqual(st["wifi"]["ssid"], "HomeNet")
        self.assertEqual(self.runner.calls, [("status",)])
        self.assertNotIn("psk", json.dumps(st).lower())

    def test_status_via_hotspot(self):
        r = self.client.get("/api/network", environ_base={"REMOTE_ADDR": "10.42.0.23"},
                            headers={"Host": "10.42.0.1"})
        self.assertTrue(r.get_json()["client_via_hotspot"])

    def test_hotspot_on(self):
        code, body = self.post("/api/network/hotspot", {"on": True})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["ok"])
        self.assertTrue(body["scheduled"])
        self.assertEqual(body["delay_s"], 3)
        self.assertEqual(self.runner.calls, [("status",), ("hotspot", "on")])
        self.assertEqual(self.svc.events[-1][0], "hotspot_on")
        self.assertEqual(self.svc.events[-1][1]["ssid"], "Trellis-CAM1")

    def test_hotspot_off(self):
        self.runner.st["hotspot"].update(active=True, autoconnect=True)
        code, body = self.post("/api/network/hotspot", {"on": False}, remote="10.42.0.20")
        self.assertEqual(code, 200, body)
        self.assertEqual(self.runner.calls[-1], ("hotspot", "off"))
        self.assertEqual(self.svc.events[-1][0], "hotspot_off")
        self.assertTrue(self.svc.events[-1][1]["client_via_hotspot"])

    def test_ble_on_off(self):
        self.runner.st["hotspot"].update(autoconnect=True)
        code, body = self.post("/api/network/ble", {"on": False})
        self.assertEqual(code, 200, body)
        code, body = self.post("/api/network/ble", {"on": True})
        self.assertEqual(code, 200, body)
        self.assertEqual([c for c in self.runner.calls if c != ("status",)], [("ble", "off"), ("ble", "on")])
        self.assertEqual([e for e, _ in self.svc.events], ["ble_off", "ble_on"])

    def test_unchanged_is_not_logged(self):
        self.runner.rc[("ble", "on")] = (0, json.dumps({"ok": True, "changed": False, "scheduled": False,
                                                         "delay_s": 0, "message": "Bluetooth is already on."}), "")
        code, body = self.post("/api/network/ble", {"on": True})
        self.assertEqual(code, 200)
        self.assertEqual(body["message"], "Bluetooth is already on.")
        self.assertEqual(self.svc.events, [])

    def test_refuse_hotspot_off_without_ble(self):
        self.runner.st["ble"].update(enabled=False, active=False)
        code, body = self.post("/api/network/hotspot", {"on": False})
        self.assertEqual(code, 409)
        self.assertTrue(body["refused"])
        self.assertIn("Bluetooth is off", body["error"])
        self.assertNotIn(("hotspot", "off"), self.runner.calls)  # refused before calling the helper
        self.assertEqual(self.svc.events, [])

    def test_refuse_hotspot_off_no_ble_no_wifi(self):
        self.runner.st["ble"] = {"installed": False, "enabled": False, "active": False}
        self.runner.st["known_wifi_saved"] = []
        code, body = self.post("/api/network/hotspot", {"on": False})
        self.assertEqual(code, 409)
        self.assertIn("no Wi-Fi network is saved", body["error"])
        # ... but allowed with a saved network
        self.runner.st["known_wifi_saved"] = [{"name": "Home", "ssid": "HomeNet"}]
        code, body = self.post("/api/network/hotspot", {"on": False})
        self.assertEqual(code, 200, body)

    def test_refuse_ble_off_without_hotspot_at_boot(self):
        code, body = self.post("/api/network/ble", {"on": False})
        self.assertEqual(code, 409)
        self.assertIn("not set to start at boot", body["error"])
        self.assertNotIn(("ble", "off"), self.runner.calls)

    def test_helper_refusal_maps_to_409(self):
        # The helper's own check wins if the state changed between status and the switch.
        self.runner.st["hotspot"].update(autoconnect=True)
        self.runner.rc[("ble", "off")] = (4, "", "Refused: the hotspot is not set to start at boot.")
        code, body = self.post("/api/network/ble", {"on": False})
        self.assertEqual(code, 409)
        self.assertEqual(body["error"], "Refused: the hotspot is not set to start at boot.")

    def test_hotspot_not_set_up(self):
        self.runner.rc[("hotspot", "on")] = (3, "", "The hotspot has not been set up yet. ...")
        code, body = self.post("/api/network/hotspot", {"on": True})
        self.assertEqual(code, 409)
        self.assertTrue(body["not_set_up"])

    def test_helper_failure_500(self):
        self.runner.rc[("hotspot", "on")] = (1, "", "error: nmcli not found")
        code, body = self.post("/api/network/hotspot", {"on": True})
        self.assertEqual(code, 500)
        self.assertIn("nmcli", body["error"])

    def test_bad_body(self):
        for body in ({}, {"on": "yes"}, {"on": 1}, None, []):
            code, _ = self.post("/api/network/hotspot", body)
            self.assertEqual(code, 400, body)
        self.assertEqual(self.runner.calls, [])

    def test_sudo_not_permitted_is_unavailable(self):
        self.runner.rc[("status",)] = (1, "", "sudo: a password is required")
        st = self.client.get("/api/network").get_json()
        self.assertFalse(st["available"])
        self.assertIn("sudoers", st["reason"])
        code, body = self.post("/api/network/hotspot", {"on": True})
        self.assertEqual(code, 503)
        self.assertFalse(body["available"])

    def test_bad_json_is_unavailable(self):
        self.runner.rc[("status",)] = (0, "not json", "")
        self.assertFalse(self.client.get("/api/network").get_json()["available"])

    def test_timeout(self):
        def slow(args, timeout):
            raise subprocess.TimeoutExpired(args, timeout)
        self.app.extensions[network.EXT_KEY].runner = slow
        st = self.client.get("/api/network").get_json()
        self.assertFalse(st["available"])
        self.assertIn("timed out", st["reason"])


class UnavailableTests(unittest.TestCase):
    """Default runner (no injection): Windows / mock camera / helper missing -> available: false."""

    def setUp(self):
        self.svc = FakeService(Path(tempfile.mkdtemp()))
        self.app = web.create_app(self.svc)
        self.app.testing = True
        self.client = self.app.test_client()

    def test_non_linux(self):
        with mock.patch.object(network.platform, "system", return_value="Windows"):
            st = self.client.get("/api/network").get_json()
        self.assertFalse(st["available"])
        self.assertIn("reason", st)

    def test_mock_camera(self):
        self.svc.mock = True
        with mock.patch.object(network.platform, "system", return_value="Linux"), \
                mock.patch.object(network, "_sudo_runner") as runner:
            st = self.client.get("/api/network").get_json()
            code = self.client.post("/api/network/hotspot", json={"on": True}).status_code
        self.assertFalse(st["available"])
        self.assertIn("mock", st["reason"])
        self.assertEqual(code, 503)
        runner.assert_not_called()

    def test_helper_missing(self):
        with mock.patch.object(network.platform, "system", return_value="Linux"), \
                mock.patch.object(network.os.path, "exists", return_value=False):
            st = self.client.get("/api/network").get_json()
        self.assertFalse(st["available"])
        self.assertIn("trellis-net", st["reason"])

    def test_page_has_connectivity_card(self):
        html = self.client.get("/?nosetup=1").get_data(as_text=True)
        for needle in ('id="net-card"', 'id="net-hs" role="switch" aria-checked="false"',
                       'id="net-ble" role="switch"', "#i-wifi", "#i-bluetooth", "/api/network",
                       "//10.42.0.1", 'id="net-summary"'):
            self.assertIn(needle, html)
        self.assertNotIn("https://", html.split('id="net-card"')[1].split("</section>")[0])
        sprite = (Path(web.__file__).parent / "static" / "icons.svg").read_text(encoding="utf-8")
        self.assertIn('id="i-wifi"', sprite)
        self.assertIn('id="i-bluetooth"', sprite)


class InvariantTests(unittest.TestCase):
    def test_rules(self):
        st = copy.deepcopy(STATUS)
        self.assertIsNone(network.invariant_refusal("hotspot-off", st))
        self.assertIsNotNone(network.invariant_refusal("ble-off", st))  # hotspot not at boot
        st["hotspot"]["autoconnect"] = True
        self.assertIsNone(network.invariant_refusal("ble-off", st))
        st["ble"]["enabled"] = False
        self.assertIsNotNone(network.invariant_refusal("hotspot-off", st))
        self.assertIsNone(network.invariant_refusal("hotspot-on", st))
        self.assertIsNone(network.invariant_refusal("ble-on", st))


if __name__ == "__main__":
    unittest.main()
