"""Tests for device/trellis-net.sh (the root helper behind the web UI Hotspot / Bluetooth switches),
its install.sh sudoers rule, and the hotspot.sh avahi restart.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_trellis_net*.py"

Needs a bash (Git Bash on Windows). The script is sourced (main() only runs when it is executed),
nmcli / systemctl / iw / hostname are replaced by shell functions.
"""

from __future__ import annotations

import itertools
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "device" / "trellis-net.sh"
INSTALL = ROOT / "device" / "install.sh"
HOTSPOT = ROOT / "device" / "hotspot.sh"
sys.path.insert(0, str(ROOT / "device"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_diagnose import _find_bash  # noqa: E402
from trellis_cam.network import invariant_refusal  # noqa: E402

BASH = _find_bash()


def run_bash(code: str) -> subprocess.CompletedProcess:
    # Note: sourcing the script turns on set -euo pipefail in this shell too.
    return subprocess.run([BASH, "-c", 'source "$1" || exit 99\n' + code, "bash", SCRIPT.as_posix()],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)


# Fake NetworkManager / systemd: hotspot configured + active, one saved home network whose name
# contains a ':' (nmcli escapes it), Bluetooth installed + enabled.
FAKES = r'''
nmcli() {
    case "$*" in
        "-t -f NAME connection show") printf 'trellis-hotspot\nHome\\:Net\nWired connection 1\n' ;;
        "-t -f NAME connection show --active") printf '%s\n' "${HS_ACTIVE_NAME-trellis-hotspot}" ;;
        "-g connection.autoconnect connection show trellis-hotspot") echo "${HS_AUTO-yes}" ;;
        "-g 802-11-wireless.ssid connection show trellis-hotspot") echo 'Trellis-CAM1' ;;
        "-g 802-11-wireless.ssid connection show Home:Net") echo 'Home "Net"' ;;
        "-g 802-11-wireless.mode connection show Home:Net") echo infrastructure ;;
        "-g 802-11-wireless.mode connection show trellis-hotspot") echo ap ;;
        "-t -f TYPE,AUTOCONNECT,NAME connection show") printf '802-11-wireless:yes:trellis-hotspot\n802-11-wireless:yes:Home\\:Net\n802-3-ethernet:yes:Wired connection 1\n' ;;
        "-t -f DEVICE,STATE,CONNECTION device status") printf 'eth0:unavailable:\nwlan0:connected:%s\nlo:connected (externally):lo\n' "${WLAN_CON-trellis-hotspot}" ;;
        "-t -f TYPE,STATE device status") printf 'ethernet:unavailable\nwifi:connected\n' ;;
        *) echo "unexpected nmcli $*" >&2; return 1 ;;
    esac
}
systemctl() {
    case "$*" in
        "list-unit-files --no-legend trellis-ble.service") echo "trellis-ble.service enabled enabled" ;;
        "is-enabled trellis-ble.service") echo "${BLE_EN-enabled}" ;;
        "is-active trellis-ble.service") echo active ;;
        *) echo "unexpected systemctl $*" >&2; return 1 ;;
    esac
}
iw() { printf 'Station aa:bb (on wlan0)\n\tinactive time: 1\nStation cc:dd (on wlan0)\n'; }
hostname() { echo Trellis-CAM1; }
'''


class FileTests(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")

    def test_lf_shebang_strict(self):
        self.assertNotIn(b"\r", SCRIPT.read_bytes(), "trellis-net.sh must have LF line endings")
        self.assertTrue(self.text.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("\nset -euo pipefail\n", self.text)
        self.assertIn('if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then', self.text)

    def test_never_reads_secrets(self):
        for bad in (" -s ", "--show-secrets", "security.psk", "ble.conf", "pin", "PIN="):
            for line in self.text.splitlines():
                if line.lstrip().startswith("#"):
                    continue
                self.assertNotIn(bad, line, f"trellis-net.sh must not read secrets: {line!r}")

    def test_hotspot_on_never_renames(self):
        # `hotspot.sh up` without an SSID would rename the hotspot; the helper never calls `up`.
        self.assertNotIn('HOTSPOT_SH" up\n', self.text)
        self.assertNotIn("hotspot.sh up \"", self.text)
        self.assertIn('/bin/bash "$HOTSPOT_SH" down', self.text)

    def test_delayed_apply(self):
        self.assertIn("APPLY_DELAY=3\n", self.text)
        self.assertIn('--on-active="$APPLY_DELAY"', self.text)
        self.assertIn("setsid nohup", self.text)  # fallback without systemd-run
        self.assertIn("restart_avahi", self.text)

    def test_marker_matches_ble_logic(self):
        sys.path.insert(0, str(ROOT / "device" / "ble"))
        import ble_logic
        self.assertIn(f'RUN_DIR="{Path(ble_logic.WEB_HOTSPOT_MARKER).parent.as_posix()}"', self.text)
        self.assertIn(f'WEB_MARKER="$RUN_DIR/{Path(ble_logic.WEB_HOTSPOT_MARKER).name}"', self.text)


class InstallTests(unittest.TestCase):
    def test_sudoers_rule_exact(self):
        text = INSTALL.read_text(encoding="utf-8")
        self.assertIn('NET_HELPER="/usr/local/sbin/trellis-net"', text)
        self.assertIn('NET_SUDOERS_DST="/etc/sudoers.d/trellis-net"', text)
        self.assertIn(
            "$TARGET_USER ALL=(root) NOPASSWD: $NET_HELPER status, $NET_HELPER hotspot on, $NET_HELPER hotspot off, "
            "$NET_HELPER ble on, $NET_HELPER ble off\n", text)
        self.assertIn(
            "$TARGET_USER ALL=(root) NOPASSWD: $NET_HELPER wifi list, $NET_HELPER wifi scan, $NET_HELPER wifi add, "
            "$NET_HELPER wifi forget, $NET_HELPER wifi join, $NET_HELPER hotspot settings\n", text)
        rules = [ln for ln in text.splitlines() if "NOPASSWD: $NET_HELPER" in ln]
        self.assertEqual(len(rules), 2)
        for rule in rules:
            self.assertNotIn("*", rule)       # no wildcards: every allowed command is a fixed argument list
            self.assertNotIn("\\", rule)
            self.assertNotIn('""', rule)
        self.assertIn('visudo -cqf "$NET_SUDOERS_TMP"', text)
        self.assertIn('install -m 0440 -o root -g root "$NET_SUDOERS_TMP" "$NET_SUDOERS_DST"', text)
        self.assertIn('install -m 0755 -o root -g root "$SCRIPT_DIR/trellis-net.sh" "$NET_HELPER.tmp"', text)

    def test_hotspot_sh_restarts_avahi_after_switch(self):
        text = HOTSPOT.read_text(encoding="utf-8")
        self.assertIn("systemctl restart avahi-daemon 2>/dev/null || true", text)
        up = text.split("cmd_up() {", 1)[1].split("\n}\n", 1)[0]
        down = text.split("cmd_down() {", 1)[1].split("\n}\n", 1)[0]
        self.assertLess(up.index('nmcli connection up "$CON"'), up.index("restart_avahi"))
        self.assertIn("restart_avahi", down)
        self.assertLess(down.rindex("nmcli connection up"), down.index("restart_avahi"))


@unittest.skipUnless(BASH, "bash (Git Bash) not found")
class BashTests(unittest.TestCase):
    def test_syntax(self):
        for path in (SCRIPT, HOTSPOT, INSTALL):
            r = subprocess.run([BASH, "-n", path.as_posix()], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=60)
            self.assertEqual(r.returncode, 0, f"{path.name}: {r.stderr.decode('utf-8', 'replace')}")

    def test_sourcing_does_not_run_main(self):
        r = run_bash("echo sourced-ok")
        self.assertEqual(r.stdout.decode().strip(), "sourced-ok", r.stderr.decode())

    def test_json_str(self):
        r = run_bash(r'''json_str 'a"b\c'"$(printf '\t')"'x' ''')
        self.assertEqual(json.loads(r.stdout.decode("utf-8")), 'a"b\\cx')

    def test_invariant_matches_python_mirror(self):
        cases = [(action, flags) for flags in itertools.product((0, 1), repeat=5)
                 for action in ("hotspot-off", "ble-off", "wifi-forget-last", "hotspot-on", "ble-on")]
        code = ('while read -r a f1 f2 f3 f4 f5; do m="$(invariant_refusal "$a" "$f1" "$f2" "$f3" "$f4" "$f5")" '
                '&& rc=0 || rc=1; echo "$rc|$m"; done <<\'EOF\'\n'
                + "".join(f'{a} {" ".join(map(str, f))}\n' for a, f in cases) + "EOF\n")
        r = run_bash(code)
        lines = r.stdout.decode("utf-8").splitlines()
        self.assertEqual(len(lines), len(cases), r.stderr.decode())
        for (action, (hs_conf, hs_auto, ble_inst, ble_en, known)), line in zip(cases, lines):
            st = {"hotspot": {"configured": bool(hs_conf), "autoconnect": bool(hs_auto)},
                  "ble": {"installed": bool(ble_inst), "enabled": bool(ble_en)},
                  "known_wifi_saved": [{"name": "Home"}] if known else []}
            rc, msg = line.split("|", 1)
            py = invariant_refusal(action, st)
            self.assertEqual(rc, "1" if py else "0", (action, st))
            self.assertEqual(msg, py or "", (action, st))

    def test_invariant_cases(self):
        def refused(*args):
            return run_bash("invariant_refusal " + " ".join(map(str, args)) + " >/dev/null && echo 0 || echo 1").stdout.decode().strip() == "1"
        # hotspot off: BLE installed + enabled -> ok; installed + disabled -> refused
        self.assertFalse(refused("hotspot-off", 1, 1, 1, 1, 0))
        self.assertTrue(refused("hotspot-off", 1, 1, 1, 0, 1))
        # BLE not installed: needs a saved Wi-Fi network
        self.assertTrue(refused("hotspot-off", 1, 1, 0, 0, 0))
        self.assertFalse(refused("hotspot-off", 1, 1, 0, 0, 1))
        # ble off: only while the hotspot starts at boot
        self.assertFalse(refused("ble-off", 1, 1, 1, 1, 0))
        self.assertTrue(refused("ble-off", 1, 0, 1, 1, 1))
        self.assertTrue(refused("ble-off", 0, 0, 1, 1, 1))

    def status(self, env=""):
        r = run_bash(FAKES + env + "\ncmd_status")
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return json.loads(r.stdout.decode("utf-8"))

    def test_status_json_hotspot_mode(self):
        st = self.status()
        self.assertEqual(st["hostname"], "Trellis-CAM1")
        self.assertEqual(st["hotspot"], {"configured": True, "active": True, "autoconnect": True,
                                         "ssid": "Trellis-CAM1", "clients": 2, "address": "10.42.0.1"})
        self.assertEqual(st["wifi"], {"active_connection": None, "ssid": None})
        self.assertEqual(st["known_wifi_saved"], [{"name": "Home:Net", "ssid": 'Home "Net"'}])
        self.assertFalse(st["ethernet"])
        self.assertEqual(st["ble"], {"installed": True, "enabled": True, "active": True})

    def test_status_json_client_mode(self):
        st = self.status("HS_ACTIVE_NAME='Home\\:Net'; HS_AUTO=no; WLAN_CON='Home\\:Net'; BLE_EN=disabled")
        self.assertFalse(st["hotspot"]["active"])
        self.assertFalse(st["hotspot"]["autoconnect"])
        self.assertEqual(st["hotspot"]["clients"], 0)
        self.assertEqual(st["wifi"], {"active_connection": "Home:Net", "ssid": 'Home "Net"'})
        self.assertFalse(st["ble"]["enabled"])

    def test_refusals_exit_4(self):
        # Bluetooth disabled -> "hotspot off" refused with exit 4 before anything is scheduled.
        r = run_bash(FAKES + "BLE_EN=disabled; schedule_apply() { echo SCHEDULED; }; cmd_hotspot_off")
        self.assertEqual(r.returncode, 4)
        self.assertIn("Refused: Bluetooth is off", r.stderr.decode())
        self.assertNotIn("SCHEDULED", r.stdout.decode())
        # Hotspot not starting at boot -> "ble off" refused.
        r = run_bash(FAKES + "HS_AUTO=no; cmd_ble off")
        self.assertEqual(r.returncode, 4)
        self.assertIn("not set to start at boot", r.stderr.decode())

    def test_hotspot_off_schedules(self):
        r = run_bash(FAKES + 'WEB_MARKER="$(mktemp)"; schedule_apply() { echo "SCHEDULED $1" >&2; }; cmd_hotspot_off; '
                     '[ -e "$WEB_MARKER" ] && echo marker-left >&2; true')
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        res = json.loads(r.stdout.decode())
        self.assertEqual((res["ok"], res["changed"], res["scheduled"], res["delay_s"]), (True, True, True, 3))
        self.assertIn("SCHEDULED hotspot-off", r.stderr.decode())
        self.assertNotIn("marker-left", r.stderr.decode())


if __name__ == "__main__":
    unittest.main()
