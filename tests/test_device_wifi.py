"""Tests for the web UI Wi-Fi settings (device/trellis_cam/network.py: /api/network/wifi*,
/api/network/hotspot/settings) with a fake trellis-net runner (no Pi, no sudo), and the
Connectivity card's Wi-Fi elements in index.html.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_wifi*.py"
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
from test_device_network import STATUS  # noqa: E402

SECRET = "Sup3rSecretPw9"

WIFI_LIST = {
    "hostname": "Trellis-CAM1",
    "saved": [{"name": "preconfigured", "ssid": "HomeNet", "autoconnect": True, "priority": 0,
               "last_used": 1765000000, "active": False, "hidden": False, "security": "password"}],
    "active_connection": "trellis-hotspot",
    "hotspot": {"configured": True, "active": True, "autoconnect": True, "ssid": "Trellis-CAM1", "channel": 6},
    "client_priority": 10, "join_timeout_s": 45, "hotspot_timeout_s": 30,
    "last_change": {"action": "join", "result": "fallback", "message": "Couldn't join 'Lab' within 45 s.",
                    "time": 1765000100, "extra": "dropped"},
}


def secret_keys(obj):
    """Keys anywhere in a JSON value that look like they hold a secret."""
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if any(s in k.lower() for s in ("password", "psk", "secret", "pin")):
                found.append(k)
            found += secret_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            found += secret_keys(v)
    return found


class FakeRunner:
    def __init__(self):
        self.calls = []      # (args tuple, stdin text or None)
        self.rc = {}
        self.st = copy.deepcopy(STATUS)
        self.wifi = copy.deepcopy(WIFI_LIST)

    def __call__(self, args, timeout, input=None):
        key = tuple(args)
        self.calls.append((key, input))
        if key in self.rc:
            rc, out, err = self.rc[key]
        elif key == ("status",):
            rc, out, err = 0, json.dumps(self.st), ""
        elif key == ("wifi", "list"):
            rc, out, err = 0, json.dumps(self.wifi), ""
        elif key == ("wifi", "scan"):
            rc, out, err = 0, json.dumps({"ok": True, "scan_available": True, "networks": [
                {"ssid": "Lab", "signal": 80, "security": "WPA2", "open": False}]}), ""
        else:
            sched = key in (("wifi", "join"), ("hotspot", "settings"))
            rc, out, err = 0, json.dumps({"ok": True, "changed": True, "scheduled": sched, "delay_s": 3 if sched else 0,
                                          "message": f"{' '.join(key)} done"}), ""
        return subprocess.CompletedProcess(["sudo"] + list(args), rc, out, err)

    def helper_calls(self):
        return [c for c, _ in self.calls if c != ("status",)]


class WifiApiTests(unittest.TestCase):
    def setUp(self):
        self.svc = FakeService(Path(tempfile.mkdtemp()))
        self.app = web.create_app(self.svc)
        self.app.testing = True
        self.runner = FakeRunner()
        self.app.extensions[network.EXT_KEY].runner = self.runner
        self.client = self.app.test_client()

    def call(self, method, path, body=None, headers=None, remote="192.168.1.50", raw=None):
        hdrs = dict(headers or {})
        if remote.startswith("10.42.0."):
            hdrs.setdefault("Host", "10.42.0.1")
        kw = {"data": raw, "content_type": "text/plain"} if raw is not None else {"json": body}
        r = self.client.open(path, method=method, environ_base={"REMOTE_ADDR": remote}, headers=hdrs, **kw)
        return r.status_code, r.get_json(), r

    def assert_no_secret(self, *texts):
        for t in texts:
            self.assertNotIn(SECRET, t)
        for ev, details in self.svc.events:
            self.assertNotIn(SECRET, json.dumps(details))
            self.assertNotIn("password", {k.lower() for k in details})

    # ---------------------------------------------------------------- list
    def test_list(self):
        r = self.client.get("/api/network/wifi")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        st = r.get_json()
        self.assertTrue(st["available"])
        self.assertFalse(st["client_via_hotspot"])
        self.assertEqual(st["saved"][0]["name"], "preconfigured")
        self.assertEqual(st["hotspot"]["ssid"], "Trellis-CAM1")
        self.assertEqual(st["last_change"], {"action": "join", "result": "fallback",
                                             "message": "Couldn't join 'Lab' within 45 s.", "time": 1765000100})
        self.assertNotIn("psk", r.get_data(as_text=True).lower())
        self.assertFalse(secret_keys(st), "no password / psk fields in the answer")
        self.assertEqual(self.runner.helper_calls(), [("wifi", "list")])

    def test_list_unavailable(self):
        self.runner.rc[("wifi", "list")] = (1, "", "sudo: a password is required")
        st = self.client.get("/api/network/wifi").get_json()
        self.assertFalse(st["available"])
        self.assertIn("sudoers", st["reason"])
        self.runner.rc[("wifi", "list")] = (0, "garbage", "")
        self.assertFalse(self.client.get("/api/network/wifi").get_json()["available"])

    # ---------------------------------------------------------------- scan
    def test_scan(self):
        code, body, _ = self.call("POST", "/api/network/wifi/scan", {})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["scan_available"])
        self.assertEqual(body["networks"][0]["ssid"], "Lab")

    def test_scan_in_hotspot_mode(self):
        self.runner.rc[("wifi", "scan")] = (0, json.dumps({"ok": True, "scan_available": False, "networks": [],
                                                           "reason": "Scan isn't available while the hotspot is on; type the network name."}), "")
        code, body, _ = self.call("POST", "/api/network/wifi/scan", {})
        self.assertEqual(code, 200)
        self.assertFalse(body["scan_available"])
        self.assertIn("type the network name", body["reason"])

    # ---------------------------------------------------------------- add
    def test_add_sends_password_on_stdin_only(self):
        code, body, r = self.call("POST", "/api/network/wifi", {"ssid": "Lab WiFi", "password": SECRET})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["ok"])
        (args, stdin), = [c for c in self.runner.calls if c[0] == ("wifi", "add")]
        self.assertEqual(args, ("wifi", "add"))
        self.assertEqual(json.loads(stdin), {"ssid": "Lab WiFi", "open": False, "hidden": False, "password": SECRET})
        self.assertEqual(self.svc.events[-1], ("wifi_network_added",
                                               {"ssid": "Lab WiFi", "hidden": False, "open": False, "via": "web"}))
        self.assert_no_secret(r.get_data(as_text=True))

    def test_add_open_hidden(self):
        code, body, _ = self.call("POST", "/api/network/wifi", {"ssid": "Guest", "open": True, "hidden": True})
        self.assertEqual(code, 200, body)
        (_, stdin), = [c for c in self.runner.calls if c[0] == ("wifi", "add")]
        self.assertEqual(json.loads(stdin), {"ssid": "Guest", "open": True, "hidden": True})

    def test_add_validation(self):
        bad = [[], {}, {"ssid": ""}, {"ssid": "x" * 33, "password": SECRET}, {"ssid": "é" * 17, "password": SECRET},
               {"ssid": "a\x01b", "password": SECRET}, {"ssid": "Lab", "password": "short"},
               {"ssid": "Lab", "password": "x" * 64}, {"ssid": "Lab", "password": "pässword1"},
               {"ssid": "Lab"}, {"ssid": "Lab", "open": True, "password": SECRET},
               {"ssid": "Lab", "password": SECRET, "extra": 1}, {"ssid": "Lab", "password": SECRET, "hidden": "yes"},
               {"ssid": 5, "password": SECRET}, {"ssid": "Lab", "password": 12345678}]
        for b in bad:
            code, body, r = self.call("POST", "/api/network/wifi", b)
            self.assertEqual(code, 400, b)
            self.assertFalse(body["ok"])
            self.assertTrue(body["error"])
            self.assert_no_secret(r.get_data(as_text=True))
        self.assertEqual(self.runner.calls, [])
        self.assertEqual(self.svc.events, [])

    def test_add_conflict_and_failure(self):
        self.runner.rc[("wifi", "add")] = (4, "", "'Lab' is already saved (as 'Lab'). Forget it first.")
        code, body, _ = self.call("POST", "/api/network/wifi", {"ssid": "Lab", "password": SECRET})
        self.assertEqual(code, 409)
        self.assertTrue(body["refused"])
        self.runner.rc[("wifi", "add")] = (2, "", "The password must be 8 to 63 characters long.")
        self.assertEqual(self.call("POST", "/api/network/wifi", {"ssid": "Lab", "password": SECRET})[0], 400)
        self.runner.rc[("wifi", "add")] = (1, "", "error: NetworkManager did not accept the new network 'Lab'.")
        self.assertEqual(self.call("POST", "/api/network/wifi", {"ssid": "Lab", "password": SECRET})[0], 500)
        self.runner.rc[("wifi", "add")] = (1, "", "sudo: a password is required")
        code, body, _ = self.call("POST", "/api/network/wifi", {"ssid": "Lab", "password": SECRET})
        self.assertEqual(code, 503)
        self.assertIn("install.sh", body["error"])
        self.assertEqual(self.svc.events, [])

    # ---------------------------------------------------------------- forget
    def test_forget(self):
        code, body, _ = self.call("DELETE", "/api/network/wifi/Lab%20WiFi%2F2", {})
        self.assertEqual(code, 200, body)
        (args, stdin), = [c for c in self.runner.calls if c[0] == ("wifi", "forget")]
        self.assertEqual(json.loads(stdin), {"name": "Lab WiFi/2"})
        self.assertEqual(self.svc.events[-1][0], "wifi_network_forgotten")

    def test_forget_errors(self):
        self.runner.rc[("wifi", "forget")] = (5, "", "No saved Wi-Fi network called 'x'.")
        self.assertEqual(self.call("DELETE", "/api/network/wifi/x", {})[0], 404)
        self.runner.rc[("wifi", "forget")] = (4, "", "Refused: this is the last saved Wi-Fi network ...")
        code, body, _ = self.call("DELETE", "/api/network/wifi/x", {})
        self.assertEqual(code, 409)
        self.assertTrue(body["refused"])
        self.assertEqual(self.call("DELETE", "/api/network/wifi/a%01b", {})[0], 404)
        self.assertEqual(self.svc.events, [])

    # ---------------------------------------------------------------- join
    def test_join(self):
        code, body, _ = self.call("POST", "/api/network/wifi/join", {"name": "preconfigured"}, remote="10.42.0.20")
        self.assertEqual(code, 200, body)
        self.assertTrue(body["scheduled"])
        (args, stdin), = [c for c in self.runner.calls if c[0] == ("wifi", "join")]
        self.assertEqual(json.loads(stdin), {"name": "preconfigured"})
        ev, details = self.svc.events[-1]
        self.assertEqual(ev, "wifi_join")
        self.assertTrue(details["client_via_hotspot"])

    def test_join_validation(self):
        for b in ({}, {"name": ""}, {"name": 3}, {"name": "a", "x": 1}, []):
            self.assertEqual(self.call("POST", "/api/network/wifi/join", b)[0], 400, b)
        self.runner.rc[("wifi", "join")] = (5, "", "No saved Wi-Fi network called 'x'.")
        self.assertEqual(self.call("POST", "/api/network/wifi/join", {"name": "x"})[0], 404)

    # ---------------------------------------------------------------- hotspot settings
    def test_hotspot_settings(self):
        code, body, r = self.call("POST", "/api/network/hotspot/settings",
                                  {"ssid": "Trellis-Lab2", "password": SECRET, "channel": 11})
        self.assertEqual(code, 200, body)
        (args, stdin), = [c for c in self.runner.calls if c[0] == ("hotspot", "settings")]
        self.assertEqual(json.loads(stdin), {"ssid": "Trellis-Lab2", "password": SECRET, "channel": 11})
        ev, details = self.svc.events[-1]
        self.assertEqual(ev, "hotspot_settings")
        self.assertEqual(details["ssid"], "Trellis-Lab2")
        self.assertEqual(details["previous_ssid"], "Trellis-CAM1")
        self.assertTrue(details["password_changed"])
        self.assert_no_secret(r.get_data(as_text=True))

    def test_hotspot_settings_keep_password(self):
        code, body, _ = self.call("POST", "/api/network/hotspot/settings", {"ssid": "Trellis-Lab2", "password": ""})
        self.assertEqual(code, 200, body)
        (_, stdin), = [c for c in self.runner.calls if c[0] == ("hotspot", "settings")]
        self.assertEqual(json.loads(stdin), {"ssid": "Trellis-Lab2"})
        self.assertFalse(self.svc.events[-1][1]["password_changed"])

    def test_hotspot_settings_validation(self):
        for b in ({}, {"ssid": ""}, {"ssid": "x" * 33}, {"ssid": "ok", "password": "short"},
                  {"ssid": "ok", "channel": 13}, {"ssid": "ok", "channel": "6"}, {"ssid": "ok", "channel": True},
                  {"ssid": "ok", "band": "a"}):
            self.assertEqual(self.call("POST", "/api/network/hotspot/settings", b)[0], 400, b)
        self.assertEqual(self.runner.calls, [])

    def test_hotspot_settings_not_set_up(self):
        self.runner.rc[("hotspot", "settings")] = (3, "", "The hotspot has not been set up yet.")
        code, body, _ = self.call("POST", "/api/network/hotspot/settings", {"ssid": "x"})
        self.assertEqual(code, 409)
        self.assertTrue(body["not_set_up"])

    # ---------------------------------------------------------------- cross-site / content type
    def test_requires_json_content_type(self):
        for method, path in (("POST", "/api/network/wifi"), ("POST", "/api/network/wifi/join"),
                             ("POST", "/api/network/wifi/scan"), ("DELETE", "/api/network/wifi/x"),
                             ("POST", "/api/network/hotspot/settings")):
            code, body, _ = self.call(method, path, raw='{"ssid": "Lab", "password": "%s"}' % SECRET)
            self.assertEqual(code, 415, path)
            self.assertIn("JSON", body["error"])
        self.assertEqual(self.runner.calls, [])

    def test_cross_origin_refused(self):
        for origin in ("http://evil.example", "null", "http://10.42.0.1.evil.example"):
            code, body, _ = self.call("POST", "/api/network/wifi", {"ssid": "Lab", "password": SECRET},
                                      headers={"Origin": origin})
            self.assertEqual(code, 403, origin)
        code, _, _ = self.call("POST", "/api/network/hotspot", {"on": True}, headers={"Origin": "http://evil.example"})
        self.assertEqual(code, 403)
        self.assertEqual(self.runner.calls, [])
        # same origin is fine
        code, body, _ = self.call("POST", "/api/network/wifi", {"ssid": "Lab", "password": SECRET},
                                  headers={"Origin": "http://localhost"})
        self.assertEqual(code, 200, body)
        code, body, _ = self.call("POST", "/api/network/wifi/join", {"name": "x"}, remote="10.42.0.5",
                                  headers={"Origin": "http://10.42.0.1"})
        self.assertEqual(code, 200, body)

    def test_unavailable_503(self):
        self.svc.mock = True
        app = web.create_app(self.svc)
        app.testing = True
        c = app.test_client()
        with mock.patch.object(network.platform, "system", return_value="Linux"), \
                mock.patch.object(network, "_sudo_runner") as runner:
            st = c.get("/api/network/wifi").get_json()
            self.assertFalse(st["available"])
            for method, path, body in (("POST", "/api/network/wifi", {"ssid": "Lab", "password": SECRET}),
                                       ("POST", "/api/network/wifi/scan", {}),
                                       ("POST", "/api/network/wifi/join", {"name": "x"}),
                                       ("DELETE", "/api/network/wifi/x", {}),
                                       ("POST", "/api/network/hotspot/settings", {"ssid": "x"})):
                r = c.open(path, method=method, json=body)
                self.assertEqual(r.status_code, 503, path)
            runner.assert_not_called()


class RunnerTests(unittest.TestCase):
    def test_sudo_runner_passes_stdin_not_argv(self):
        with mock.patch.object(network.subprocess, "run") as run:
            network._sudo_runner(["wifi", "add"], 5, '{"password": "%s"}' % SECRET)
        argv = run.call_args[0][0]
        self.assertEqual(argv, ["sudo", "-n", network.HELPER, "wifi", "add"])
        self.assertNotIn(SECRET, " ".join(argv))
        self.assertIn(SECRET, run.call_args[1]["input"])

    def test_two_arg_runner_still_works(self):
        calls = []

        def old(args, timeout):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, json.dumps(STATUS), "")
        h = network.NetHelper(runner=old)
        self.assertTrue(h.status()["available"])
        self.assertEqual(calls, [["status"]])

    def test_validators(self):
        self.assertEqual(network.validate_ssid("Lab"), "Lab")
        self.assertEqual(network.validate_password("ab" * 32), "ab" * 32)
        for bad in ("", "x" * 33, "a\nb", None):
            with self.assertRaises(ValueError):
                network.validate_ssid(bad)
        for bad in ("1234567", "x" * 64, "pässword1", None, "tab\there1"):
            with self.assertRaises(ValueError) as cm:
                network.validate_password(bad)
            if isinstance(bad, str) and bad:
                self.assertNotIn(bad, str(cm.exception))

    def test_forget_last_mirror(self):
        st = copy.deepcopy(STATUS)   # hotspot not at boot, Bluetooth on
        self.assertIsNone(network.invariant_refusal("wifi-forget-last", st))
        st["ble"]["enabled"] = False
        self.assertIsNotNone(network.invariant_refusal("wifi-forget-last", st))
        st["hotspot"]["autoconnect"] = True
        self.assertIsNone(network.invariant_refusal("wifi-forget-last", st))


class PageTests(unittest.TestCase):
    def test_connectivity_card_wifi_elements(self):
        svc = FakeService(Path(tempfile.mkdtemp()))
        app = web.create_app(svc)
        app.testing = True
        html = app.test_client().get("/?nosetup=1").get_data(as_text=True)
        card = html.split('id="net-card"')[1].split("</section>")[0]
        for needle in ('id="wifi-box" hidden', 'id="wifi-list"', 'id="wifi-add-open"', 'id="wifi-add"',
                       'id="wifi-scan"', 'id="wifi-ssid" maxlength="32"', 'id="wifi-open"', 'type="password" id="wifi-pass"',
                       'id="wifi-pass-show" aria-pressed="false"', 'id="wifi-hidden"', 'id="wifi-last"',
                       'id="hs-set"', 'id="hs-ssid" maxlength="32"', 'type="password" id="hs-pass"', 'id="hs-pass-show"',
                       'id="hs-chan"', 'id="hs-set-save"', 'id="wifi-prio-warn"', "lab password store"):
            self.assertIn(needle, card)
        self.assertNotIn("https://", card)
        self.assertNotIn("http://", card.split("<script")[0])
        for needle in ('"/api/network/wifi"', '"/api/network/wifi/scan"', '"/api/network/wifi/join"',
                       '"/api/network/wifi/" + encodeURIComponent', '"/api/network/hotspot/settings"',
                       "Scan isn't available", "confirm(\"Forget the Wi-Fi network", "Your phone will disconnect",
                       "with the new password", "lab password store"):
            self.assertIn(needle, html)
        # the password field is never pre-filled and the API answer is never rendered into it
        self.assertNotIn('$("hs-pass").value = hs', html)
        self.assertNotIn('$("wifi-pass").value = w', html)

    def test_css_targets_and_dark_mode(self):
        css = (Path(web.__file__).parent / "static" / "cam.css").read_text(encoding="utf-8")
        self.assertIn("input[type=password]", css)
        self.assertIn(".wifi-btns .btn { min-height: 44px; }", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertIn("#wifi-box [hidden]", css)


if __name__ == "__main__":
    unittest.main()
