"""Tests for the Wi-Fi settings part of device/trellis-net.sh (saved client networks, scan, join with
fallback, hotspot name / password with automatic restore), against a stateful fake NetworkManager.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_trellis_net_wifi*.py"

Needs a bash (Git Bash on Windows). The helper is sourced (main() only runs when executed); nmcli,
systemctl, systemd-run, hostname, iw, rfkill, timeout and sleep are shell functions. The fake keeps
its connection "database" in a temp directory: one folder per profile UUID, one file per property.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "device" / "trellis-net.sh"
sys.path.insert(0, str(ROOT / "device"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_diagnose import _find_bash  # noqa: E402
from trellis_cam import network  # noqa: E402

BASH = _find_bash()
PY = Path(sys.executable).as_posix()
SECRET = "Sup3rSecretPw9"          # a password that must never leave the keyfile
NEW_HS_SECRET = "N3wHotsp0tKey"

HOTSPOT_KEYFILE = """[connection]
id=trellis-hotspot
uuid=11111111-1111-1111-1111-111111111111
type=wifi
autoconnect=true
autoconnect-priority=100

[wifi]
band=bg
channel=6
mode=ap
ssid=Trellis-CAM1

[wifi-security]
key-mgmt=wpa-psk
psk=OldHotsp0tPw

[ipv4]
address1=10.42.0.1/24
method=shared
"""

FAKE_NM = r'''
# State lives in shell variables: mutations (load, delete, modify, up, down) never run in a subshell.
declare -A P=()          # P[uuid.prop]
UUIDS=()
ACTIVE=""
mkcon() {  # uuid name type ac prio ts mode ssid km file
    UUIDS+=("$1")
    P[$1.name]="$2"; P[$1.type]="$3"; P[$1.ac]="$4"; P[$1.prio]="$5"; P[$1.ts]="$6"; P[$1.mode]="$7"
    P[$1.ssid]="$8"; P[$1.km]="$9"; P[$1.file]="${10}"; P[$1.hidden]=no; P[$1.channel]=""
}
getp() { printf '%s' "${P[$1.$2]-}"; }
setp() { P[$1.$2]="$3"; }
exists() { [ -n "${P[$1.name]+x}" ]; }
by_name() { local u; for u in "${UUIDS[@]}"; do exists "$u" && [ "${P[$u.name]}" = "$1" ] && { BY="$u"; return 0; }; done; return 1; }
nmesc() { local v="$1"; v="${v//\\/\\\\}"; v="${v//:/\\:}"; printf '%s' "$v"; }
prop() {
    case "$1" in
        connection.autoconnect) PR=ac ;; connection.id) PR=name ;;
        802-11-wireless.ssid) PR=ssid ;; 802-11-wireless.mode) PR=mode ;;
        802-11-wireless-security.key-mgmt) PR=km ;; 802-11-wireless.hidden) PR=hidden ;;
        802-11-wireless.channel) PR=channel ;; *) return 1 ;;
    esac
}
kf_load() {  # parse a keyfile into the state (id, uuid, ssid as string or byte list, hidden, channel)
    local f="$1" line sect="" id="" uuid="" ssid="" hidden=no ch="" km="" mode=infrastructure prio=0
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in \[*\]) sect="${line:1:${#line}-2}"; continue ;; esac
        case "$sect:$line" in
            connection:id=*) id="${line#id=}"; id="${id//\\s/ }"; id="${id//\\\\/\\}" ;;
            connection:uuid=*) uuid="${line#uuid=}" ;;
            connection:autoconnect-priority=*) prio="${line#*=}" ;;
            wifi:ssid=*) ssid="${line#ssid=}"
                if [[ "$ssid" =~ ^([0-9]+\;)+$ ]]; then
                    local b s=""; for b in ${ssid//;/ }; do s+="$(printf "\\$(printf '%03o' "$b")")"; done; ssid="$s"
                fi ;;
            wifi:hidden=true) hidden=yes ;;
            wifi:channel=*) ch="${line#channel=}" ;;
            wifi:mode=*) mode="${line#mode=}" ;;
            wifi-security:key-mgmt=*) km="${line#key-mgmt=}" ;;
        esac
    done <"$f"
    [ -n "$id" ] && [ -n "$uuid" ] || return 1
    exists "$uuid" || mkcon "$uuid" "$id" 802-11-wireless yes "$prio" 0 "$mode" "$ssid" "$km" "$f"
    P[$uuid.name]="$id"; P[$uuid.ssid]="$ssid"; P[$uuid.hidden]="$hidden"; P[$uuid.km]="$km"
    P[$uuid.channel]="$ch"; P[$uuid.prio]="$prio"; P[$uuid.file]="$f"
}
nmcli() {
    printf '%s\n' "$*" >>"$T/nmcli.log"
    [ "$1" != --wait ] || shift 2
    local u
    case "$*" in
        "-t -f NAME connection show") for u in "${UUIDS[@]}"; do exists "$u" && printf '%s\n' "$(nmesc "${P[$u.name]}")"; done; true ;;
        "-t -f NAME connection show --active") [ -z "$ACTIVE" ] || printf '%s\n' "$(nmesc "$ACTIVE")" ;;
        "-t -f TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY,TIMESTAMP,UUID,NAME connection show")
            for u in "${UUIDS[@]}"; do exists "$u" || continue; printf '%s:%s:%s:%s:%s:%s\n' "${P[$u.type]}" "${P[$u.ac]}" \
                "${P[$u.prio]}" "${P[$u.ts]}" "$u" "$(nmesc "${P[$u.name]}")"; done ;;
        "-t -f TYPE,AUTOCONNECT,NAME connection show")
            for u in "${UUIDS[@]}"; do exists "$u" || continue; printf '%s:%s:%s\n' "${P[$u.type]}" "${P[$u.ac]}" "$(nmesc "${P[$u.name]}")"; done ;;
        "-t -f NAME,FILENAME connection show")
            for u in "${UUIDS[@]}"; do exists "$u" || continue; printf '%s:%s\n' "$(nmesc "${P[$u.name]}")" "$(nmesc "${P[$u.file]}")"; done ;;
        "-t -f DEVICE,STATE,CONNECTION device status")
            if [ -n "$ACTIVE" ]; then printf 'wlan0:connected:%s\n' "$(nmesc "$ACTIVE")"; else echo "wlan0:disconnected:"; fi ;;
        "-t -f TYPE,STATE device status") echo "wifi:connected" ;;
        "-g IP4.ADDRESS device show wlan0") [ -z "$ACTIVE" ] || [ "$ACTIVE" = trellis-hotspot ] || echo "${IP-192.168.1.77/24}" ;;
        "-g "*" connection show uuid "*) u="$6"; exists "$u" && prop "$2" || return 10; printf '%s\n' "$(nmesc "${P[$u.$PR]}")" ;;
        "-g "*" connection show "*) by_name "${*:5}" && prop "$2" || return 10; printf '%s\n' "$(nmesc "${P[$BY.$PR]}")" ;;
        "connection load "*) [ -z "${LOAD_FAIL:-}" ] || return 1; kf_load "$3" ;;
        "connection reload") : ;;
        "connection delete uuid "*) exists "$4" || return 10; unset "P[$4.name]" ;;
        "connection modify trellis-hotspot "*)
            [ -z "${MODIFY_FAIL:-}" ] || return 1
            by_name trellis-hotspot; u="$BY"; shift 3
            while [ $# -ge 2 ]; do
                case "$1" in
                    802-11-wireless.ssid) P[$u.ssid]="$2"; sed -i "s/^ssid=.*/ssid=$2/" "${P[$u.file]}" ;;
                    802-11-wireless.channel) P[$u.channel]="$2"; sed -i "s/^channel=.*/channel=$2/" "${P[$u.file]}" ;;
                    connection.autoconnect) P[$u.ac]="$2" ;;
                esac
                shift 2
            done ;;
        "connection up uuid "*" ifname wlan0") [ "${JOIN_OK-1}" = 1 ] || return 4; ACTIVE="${P[$4.name]}" ;;
        "connection up id "*" ifname wlan0") [ "${PREV_OK-1}" = 1 ] || return 4; ACTIVE="$4" ;;
        "connection up trellis-hotspot")
            by_name trellis-hotspot
            if [ -n "${HS_FAIL_SSID:-}" ] && [ "${P[$BY.ssid]}" = "$HS_FAIL_SSID" ]; then return 4; fi
            [ "${HS_UP_OK-1}" = 1 ] || return 4
            ACTIVE=trellis-hotspot ;;
        "connection down uuid "*) [ "$ACTIVE" != "${P[$4.name]-}" ] || ACTIVE="" ;;
        "connection down "*) [ "$ACTIVE" != "${*:3}" ] || ACTIVE="" ;;
        "device wifi rescan ifname wlan0") : ;;
        "-t -f SIGNAL,SECURITY,SSID device wifi list ifname wlan0 --rescan no") printf '%b' "${SCAN:-}" ;;
        *) echo "unexpected nmcli $*" >&2; return 1 ;;
    esac
}
systemctl() {
    printf 'systemctl %s\n' "$*" >>"$T/ext.log"
    case "$*" in
        "list-unit-files --no-legend trellis-ble.service") [ "${BLE_INST-1}" = 1 ] && echo "trellis-ble.service enabled enabled" ;;
        "is-enabled trellis-ble.service") echo "${BLE_EN-enabled}" ;;
        "is-active trellis-ble.service") echo active ;;
        "restart avahi-daemon") : ;;
        *) return 1 ;;
    esac
}
systemd-run() { printf 'systemd-run %s\n' "$*" >>"$T/ext.log"; }
hostname() { echo Trellis-CAM1; }
iw() { :; }
rfkill() { :; }
sleep() { :; }
timeout() { shift; "$@"; }
id() { echo 0; }
'''


def setup_env(tmp: Path, hotspot_active=True, home=True, hotspot_auto="yes") -> str:
    """Shell code that points the helper at TMP and creates the fake profiles."""
    nm = tmp / "nm"
    nm.mkdir(exist_ok=True)
    (nm / "trellis-hotspot.nmconnection").write_bytes((HOTSPOT_KEYFILE).encode("utf-8"))
    code = [f'T="{tmp.as_posix()}"', f'PY="{PY}"', 'NM_DIR="$T/nm"', 'STATE_DIR="$T/state"',
            'LAST_CHANGE="$STATE_DIR/last-change.json"', 'RUN_DIR="$T/run"', 'LOCK_FILE="$RUN_DIR/lock"',
            'DNSMASQ_DIR="$T/dnsmasq"', 'DNSMASQ_FILE="$DNSMASQ_DIR/captive.conf"', 'mkdir -p "$RUN_DIR"',
            FAKE_NM,
            'mkcon 11111111-1111-1111-1111-111111111111 trellis-hotspot 802-11-wireless '
            f'{hotspot_auto} 100 1700000000 ap Trellis-CAM1 wpa-psk "$NM_DIR/trellis-hotspot.nmconnection"',
            'setp 11111111-1111-1111-1111-111111111111 channel 6']
    if home:
        code.append('mkcon 22222222-2222-2222-2222-222222222222 preconfigured 802-11-wireless yes 0 1765000000 '
                    'infrastructure "Home:Net" wpa-psk /etc/NetworkManager/system-connections/preconfigured.nmconnection')
    code.append('mkcon 33333333-3333-3333-3333-333333333333 "Wired connection 1" 802-3-ethernet yes 0 0 "" "" "" x')
    code.append(f'ACTIVE={"trellis-hotspot" if hotspot_active else ("preconfigured" if home else "")}')
    return "\n".join(code) + "\n"


@unittest.skipUnless(BASH, "bash (Git Bash) not found")
class WifiHelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def env(self, **kw):
        return setup_env(self.tmp, **kw)

    def sh(self, code: str, stdin: str = "", env: str = None) -> subprocess.CompletedProcess:
        # The program goes in a file: Windows command-line quoting mangles long scripts passed with -c.
        prog = 'source "$1" || exit 99\n' + (env if env is not None else self.env()) + code
        path = self.tmp / "prog.sh"
        path.write_bytes(prog.encode("utf-8"))
        return subprocess.run([BASH, path.as_posix(), SCRIPT.as_posix()], input=stdin.encode("utf-8"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)

    def read(self, rel):
        p = self.tmp / rel
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def last_change(self):
        return json.loads(self.read("state/last-change.json"))

    def assert_secret_nowhere(self, r, *secrets):
        logs = self.read("nmcli.log") + self.read("ext.log") + self.read("state/last-change.json")
        for s in secrets:
            self.assertNotIn(s, logs)
            self.assertNotIn(s, r.stdout.decode("utf-8", "replace"))
            self.assertNotIn(s, r.stderr.decode("utf-8", "replace"))

    # ---------------------------------------------------------------- add
    def test_add_writes_keyfile_below_hotspot_priority(self):
        r = self.sh("cmd_wifi_add", json.dumps({"ssid": "Lab WiFi", "password": SECRET}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        res = json.loads(r.stdout.decode())
        self.assertEqual((res["ok"], res["changed"], res["scheduled"]), (True, True, False))
        self.assertIn("Lab WiFi", res["message"])
        files = sorted((self.tmp / "nm").glob("trellis-wifi-*.nmconnection"))
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.startswith("trellis-wifi-Lab_WiFi-"))
        kf = files[0].read_text(encoding="utf-8")
        self.assertIn("id=Lab\\sWiFi\n", kf)
        self.assertIn("autoconnect=true\nautoconnect-priority=10\n", kf)
        self.assertIn("ssid=" + "".join(f"{b};" for b in b"Lab WiFi") + "\n", kf)
        self.assertIn(f"[wifi-security]\nkey-mgmt=wpa-psk\npsk={SECRET}\n", kf)
        self.assertNotIn("hidden=", kf)
        self.assertIn("connection load ", self.read("nmcli.log"))
        self.assert_secret_nowhere(r, SECRET)
        self.assertEqual(list((self.tmp / "nm").glob(".*.tmp")), [])
        # the new profile is listed, with priority 10 < 100, not active
        r = self.sh("cmd_wifi_add >/dev/null; cmd_wifi_list", json.dumps({"ssid": "Other", "password": SECRET}))
        st = json.loads(r.stdout.decode())
        other = [w for w in st["saved"] if w["name"] == "Other"][0]
        self.assertEqual(other["priority"], network_client_priority())
        self.assertLess(other["priority"], 100)
        self.assertEqual((other["ssid"], other["active"], other["security"], other["last_used"]),
                         ("Other", False, "password", None))
        self.assertEqual(st["active_connection"], "trellis-hotspot")

    def test_add_open_hidden_and_unicode(self):
        r = self.sh("cmd_wifi_add", json.dumps({"ssid": "Café 5G", "open": True, "hidden": True}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        kf = next((self.tmp / "nm").glob("trellis-wifi-*.nmconnection")).read_text(encoding="utf-8")
        self.assertNotIn("[wifi-security]", kf)
        self.assertIn("hidden=true\n", kf)
        self.assertIn("ssid=" + "".join(f"{b};" for b in "Café 5G".encode("utf-8")) + "\n", kf)

    def test_add_password_escaping_round_trips(self):
        pw = " a\\b c#;= "
        r = self.sh("cmd_wifi_add", json.dumps({"ssid": "Esc", "password": pw}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        kf = next((self.tmp / "nm").glob("trellis-wifi-*.nmconnection")).read_text(encoding="utf-8")
        line = [ln for ln in kf.splitlines() if ln.startswith("psk=")][0]
        self.assertEqual(gkeyfile_unescape(line[4:]), pw)

    def test_add_rejects_invalid_requests(self):
        bad = [
            "not json", "[]", json.dumps({"ssid": "", "password": SECRET}),
            json.dumps({"ssid": "x" * 33, "password": SECRET}),
            json.dumps({"ssid": "é" * 17, "password": SECRET}),             # 34 bytes
            json.dumps({"ssid": "a\nb", "password": SECRET}),
            json.dumps({"ssid": "Lab", "password": "short"}),
            json.dumps({"ssid": "Lab", "password": "x" * 64}),              # 64 but not hex
            json.dumps({"ssid": "Lab", "password": "pässword1"}),
            json.dumps({"ssid": "Lab"}),
            json.dumps({"ssid": "Lab", "open": True, "password": SECRET}),
            json.dumps({"ssid": "Lab", "password": SECRET, "name": "x"}),   # unknown field
            json.dumps({"ssid": "Lab", "password": SECRET, "hidden": "yes"}),
            json.dumps({"ssid": "Lab", "password": SECRET, "x": "y" * 5000}),
        ]
        for body in bad:
            r = self.sh("cmd_wifi_add", body)
            self.assertEqual(r.returncode, 2, (body[:60], r.stderr.decode()))
            self.assertTrue(r.stderr.decode().strip(), body[:60])
            self.assertNotIn(SECRET, r.stderr.decode())
        self.assertEqual(list((self.tmp / "nm").glob("trellis-wifi-*")), [])
        self.assertNotIn("connection load", self.read("nmcli.log"))
        # 64 hex digits are a valid raw key
        r = self.sh("cmd_wifi_add", json.dumps({"ssid": "Hex", "password": "ab" * 32}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())

    def test_add_duplicate_refused(self):
        for ssid in ("Home:Net", "preconfigured", "trellis-hotspot", "Wired connection 1"):
            r = self.sh("cmd_wifi_add", json.dumps({"ssid": ssid, "password": SECRET}))
            self.assertEqual(r.returncode, 4, ssid)
            self.assertIn("already", r.stderr.decode())

    def test_add_load_failure_removes_file(self):
        r = self.sh("LOAD_FAIL=1; cmd_wifi_add", json.dumps({"ssid": "Lab", "password": SECRET}))
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not accept", r.stderr.decode())
        self.assertEqual(list((self.tmp / "nm").glob("*wifi*")), [])
        self.assertEqual(list((self.tmp / "nm").glob(".*")), [])

    def test_password_never_in_argv_of_external_commands(self):
        """xtrace of add / hotspot settings (+ apply): every traced command that is not a bash builtin,
        keyword, assignment or function of the helper must not carry the password."""
        trace = self.tmp / "trace.txt"
        code = (f'exec 7>"{trace.as_posix()}"; BASH_XTRACEFD=7; PS4="+ "; set -x\n'
                'cmd_wifi_add\n'
                'printf \'%s\' \'{"ssid":"Trellis-NEW","password":"' + NEW_HS_SECRET + '"}\' | cmd_hotspot_settings\n'
                'apply_hotspot_settings\nset +x\ndeclare -F | awk \'{print $3}\' >"$T/funcs"\n')
        r = self.sh(code, json.dumps({"ssid": "Lab", "password": SECRET}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        funcs = set(self.read("funcs").split())
        builtins = {"printf", "echo", "local", "[", "[[", "read", "mapfile", "test", ":", "return", "exit", "exec",
                    "set", "shift", "true", "false", "case", "if", "while", "for", "declare", "continue", "break",
                    "cd", "umask", "eval", "unset", "export", "trap", "wait", "type", "command", "builtin",
                    "((", "let", "[[", "]]", "{", "}", "!"}
        checked = 0
        for raw in trace.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.lstrip("+").strip()
            if not line:
                continue
            word = line.split(" ", 1)[0].strip("'")
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=", word) or word in builtins or word in funcs:
                continue
            checked += 1
            for s in (SECRET, NEW_HS_SECRET):
                self.assertNotIn(s, line, f"password on the command line of: {line[:80]}")
        self.assertGreater(checked, 10)   # nmcli, head, python, mv, chmod, ... were traced
        self.assert_secret_nowhere(r, SECRET, NEW_HS_SECRET)

    # ---------------------------------------------------------------- forget
    def test_forget(self):
        env = self.env() + 'mkcon 44444444-4444-4444-4444-444444444444 Lab 802-11-wireless yes 10 0 infrastructure Lab wpa-psk x\n'
        r = self.sh("cmd_wifi_forget", json.dumps({"name": "Lab"}), env=env)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        self.assertIn("connection delete uuid 44444444-4444-4444-4444-444444444444", self.read("nmcli.log"))
        self.assertIn("Forgot", json.loads(r.stdout.decode())["message"])

    def test_forget_only_existing_client_profiles(self):
        env = self.env() + 'mkcon 55555555-5555-5555-5555-555555555555 OtherAP 802-11-wireless no 0 0 ap X wpa-psk x\n'
        for name in ("nope", "trellis-hotspot", "OtherAP", "Wired connection 1", "*", "uuid", "--help", "Home:Net"):
            r = self.sh("cmd_wifi_forget", json.dumps({"name": name}), env=env)
            self.assertEqual(r.returncode, 5, name)
        self.assertNotIn("connection delete", self.read("nmcli.log"))
        for body in ('{"name": ""}', '{"name": 5}', '{}', '{"name": "a", "uuid": "b"}', '{"name": "a\\u0000"}'):
            r = self.sh("cmd_wifi_forget", body, env=env)
            self.assertEqual(r.returncode, 2, body)

    def test_forget_active_refused(self):
        r = self.sh("cmd_wifi_forget", json.dumps({"name": "preconfigured"}), env=self.env(hotspot_active=False))
        self.assertEqual(r.returncode, 4)
        self.assertIn("connected through", r.stderr.decode())

    def test_forget_last_network_keeps_a_way_back_in(self):
        # hotspot not at boot + Bluetooth off: the last saved network can't go.
        env = self.env(hotspot_active=True, hotspot_auto="no")
        r = self.sh("BLE_EN=disabled; cmd_wifi_forget", json.dumps({"name": "preconfigured"}), env=env)
        self.assertEqual(r.returncode, 4)
        self.assertIn("last saved Wi-Fi network", r.stderr.decode())
        # ... allowed with Bluetooth on, or with the hotspot at boot
        r = self.sh("cmd_wifi_forget", json.dumps({"name": "preconfigured"}), env=env)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        r = self.sh("BLE_EN=disabled; cmd_wifi_forget", json.dumps({"name": "preconfigured"}), env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr.decode())

    # ---------------------------------------------------------------- argv / sudoers abuse
    def test_main_accepts_no_free_arguments(self):
        for args in ("wifi forget preconfigured", "wifi add Lab pass1234", "wifi join preconfigured",
                     "hotspot settings x", "wifi", "wifi delete", "_apply wifi-join x"):
            r = self.sh(f"main {args}", "{}")
            self.assertEqual(r.returncode, 2, args)
        self.assertNotIn("connection delete", self.read("nmcli.log"))
        r = self.sh("main wifi list")
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        self.assertIn('"saved":', r.stdout.decode())

    # ---------------------------------------------------------------- list / scan
    def test_list_shape(self):
        r = self.sh("cmd_wifi_list")
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        st = json.loads(r.stdout.decode())
        self.assertEqual(st["hostname"], "Trellis-CAM1")
        self.assertEqual(st["saved"], [{"name": "preconfigured", "ssid": "Home:Net", "autoconnect": True, "priority": 0,
                                        "last_used": 1765000000, "active": False, "hidden": False,
                                        "security": "password"}])
        self.assertEqual(st["active_connection"], "trellis-hotspot")
        self.assertEqual(st["hotspot"], {"configured": True, "active": True, "autoconnect": True,
                                         "ssid": "Trellis-CAM1", "channel": 6})
        self.assertEqual((st["client_priority"], st["join_timeout_s"], st["hotspot_timeout_s"]), (10, 45, 30))
        self.assertIsNone(st["last_change"])
        self.assertNotIn("psk", r.stdout.decode().lower())
        self.assertNotIn("OldHotsp0tPw", r.stdout.decode())

    def test_scan_not_attempted_in_hotspot_mode(self):
        r = self.sh("cmd_wifi_scan")
        res = json.loads(r.stdout.decode())
        self.assertFalse(res["scan_available"])
        self.assertIn("Scan isn't available while the hotspot is on", res["reason"])
        self.assertNotIn("rescan", self.read("nmcli.log"))
        self.assertNotIn("wifi list", self.read("nmcli.log"))

    def test_scan_client_mode_dedup_sorted(self):
        scan = r"40:WPA2:Lab\n80:WPA2 WPA3:Home\\:Net\n0::\n65::Guest\n90:WPA2:Lab\n"
        r = self.sh(f"SCAN='{scan}'; cmd_wifi_scan", env=self.env(hotspot_active=False))
        res = json.loads(r.stdout.decode())
        self.assertTrue(res["scan_available"])
        self.assertEqual(res["networks"], [
            {"ssid": "Lab", "signal": 90, "security": "WPA2", "open": False},
            {"ssid": "Home:Net", "signal": 80, "security": "WPA2 WPA3", "open": False},
            {"ssid": "Guest", "signal": 65, "security": "open", "open": True}])

    # ---------------------------------------------------------------- join + fallback
    def test_join_schedules_and_records_pending(self):
        r = self.sh("cmd_wifi_join", json.dumps({"name": "preconfigured"}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        res = json.loads(r.stdout.decode())
        self.assertEqual((res["changed"], res["scheduled"], res["delay_s"]), (True, True, 3))
        self.assertIn("http://trellis-cam1.local/", res["message"])
        self.assertIn("45 s", res["message"])
        self.assertIn("goes back to the hotspot 'Trellis-CAM1'", res["message"])
        ext = self.read("ext.log")
        self.assertIn("systemd-run", ext)
        self.assertIn("RuntimeMaxSec=300", ext)
        self.assertIn("_apply wifi-join", ext)
        self.assertNotIn("preconfigured", ext)          # the name travels in the root-only request file
        self.assertEqual(self.last_change()["result"], "pending")
        self.assertEqual(self.read("run/join.req").split("\0")[:2],
                         ["22222222-2222-2222-2222-222222222222", "preconfigured"])

    def test_join_unknown_or_already(self):
        r = self.sh("cmd_wifi_join", json.dumps({"name": "trellis-hotspot"}))
        self.assertEqual(r.returncode, 5)
        r = self.sh("cmd_wifi_join", json.dumps({"name": "preconfigured"}), env=self.env(hotspot_active=False))
        self.assertEqual(r.returncode, 0)
        self.assertFalse(json.loads(r.stdout.decode())["changed"])

    def test_apply_join_success(self):
        r = self.sh("cmd_wifi_join >/dev/null; apply_wifi_join; echo \"$ACTIVE\"", json.dumps({"name": "preconfigured"}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        self.assertIn("preconfigured", r.stdout.decode())
        lc = self.last_change()
        self.assertEqual((lc["action"], lc["result"]), ("join", "ok"))
        self.assertIn("Home:Net", lc["message"])
        self.assertIn("192.168.1.77", lc["message"])
        self.assertIn("http://trellis-cam1.local/", lc["message"])
        log = self.read("nmcli.log")
        self.assertIn("connection down trellis-hotspot", log)
        self.assertIn("connection up uuid 22222222-2222-2222-2222-222222222222 ifname wlan0", log)
        self.assertNotIn("connection modify", log)   # join never changes what starts at boot
        self.assertFalse((self.tmp / "run" / "join.req").exists())

    def test_apply_join_failure_falls_back_to_hotspot(self):
        r = self.sh("cmd_wifi_join >/dev/null; JOIN_OK=0; apply_wifi_join || echo rc=$?; echo \"$ACTIVE\"",
                    json.dumps({"name": "preconfigured"}))
        out = r.stdout.decode()
        self.assertIn("rc=1", out)
        self.assertIn("trellis-hotspot", out)            # the hotspot is back
        lc = self.last_change()
        self.assertEqual(lc["result"], "fallback")
        self.assertIn("went back to the hotspot 'Trellis-CAM1'", lc["message"])
        self.assertIn("45 s", lc["message"])
        self.assertTrue((self.tmp / "dnsmasq" / "captive.conf").exists())

    def test_apply_join_failure_no_ip_falls_back(self):
        # Associated but no DHCP address before the deadline -> fallback too.
        r = self.sh("cmd_wifi_join >/dev/null; IP=''; JOIN_TIMEOUT=0; apply_wifi_join || echo rc=$?; echo \"$ACTIVE\"",
                    json.dumps({"name": "preconfigured"}))
        self.assertIn("rc=1", r.stdout.decode())
        self.assertIn("trellis-hotspot", r.stdout.decode())
        self.assertEqual(self.last_change()["result"], "fallback")

    def test_apply_join_failure_from_client_mode_goes_back_to_previous(self):
        env = self.env(hotspot_active=False) + \
            'mkcon 44444444-4444-4444-4444-444444444444 Lab 802-11-wireless yes 10 0 infrastructure Lab wpa-psk x\n'
        r = self.sh("cmd_wifi_join >/dev/null; JOIN_OK=0; apply_wifi_join || true; echo \"$ACTIVE\"",
                    json.dumps({"name": "Lab"}), env=env)
        self.assertIn("preconfigured", r.stdout.decode())
        self.assertIn("went back to 'preconfigured'", self.last_change()["message"])

    def test_apply_join_total_failure_is_recorded(self):
        r = self.sh("cmd_wifi_join >/dev/null; JOIN_OK=0; HS_UP_OK=0; apply_wifi_join || echo rc=$?",
                    json.dumps({"name": "preconfigured"}))
        self.assertIn("rc=1", r.stdout.decode())
        lc = self.last_change()
        self.assertEqual(lc["result"], "failed")
        self.assertIn("Power-cycle", lc["message"])

    # ---------------------------------------------------------------- hotspot settings
    def test_hotspot_settings_schedules(self):
        r = self.sh("cmd_hotspot_settings", json.dumps({"ssid": "Trellis-Lab2", "password": NEW_HS_SECRET, "channel": 11}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        res = json.loads(r.stdout.decode())
        self.assertTrue(res["scheduled"])
        self.assertIn("rejoin 'Trellis-Lab2' with the new password", res["message"])
        self.assertIn("previous settings are restored", res["message"])
        self.assertIn("_apply hotspot-settings", self.read("ext.log"))
        self.assertEqual(self.read("run/hotspot-settings.req").split("\0")[:3], ["Trellis-Lab2", NEW_HS_SECRET, "11"])
        self.assert_secret_nowhere(r, NEW_HS_SECRET)
        # nothing modified yet (delayed)
        self.assertNotIn("connection modify", self.read("nmcli.log"))

    def test_hotspot_settings_nothing_to_change(self):
        r = self.sh("cmd_hotspot_settings", json.dumps({"ssid": "Trellis-CAM1", "channel": 6}))
        self.assertFalse(json.loads(r.stdout.decode())["changed"])
        self.assertNotIn("systemd-run", self.read("ext.log"))

    def test_hotspot_settings_validation(self):
        for body in ({"ssid": ""}, {"ssid": "x" * 33}, {"ssid": "ok", "password": "short"},
                     {"ssid": "ok", "channel": 13}, {"ssid": "ok", "channel": "6"}, {"ssid": "ok", "band": "a"}):
            r = self.sh("cmd_hotspot_settings", json.dumps(body))
            self.assertEqual(r.returncode, 2, body)
        self.assertFalse((self.tmp / "run" / "hotspot-settings.req").exists())

    def test_apply_hotspot_settings_success(self):
        r = self.sh("cmd_hotspot_settings >/dev/null; apply_hotspot_settings; echo \"$ACTIVE\"",
                    json.dumps({"ssid": "Trellis-Lab2", "password": NEW_HS_SECRET, "channel": 11}))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        kf = self.read("nm/trellis-hotspot.nmconnection")
        self.assertIn("ssid=Trellis-Lab2\n", kf)
        self.assertIn("channel=11\n", kf)
        self.assertIn(f"psk={NEW_HS_SECRET}\n", kf)
        self.assertNotIn("OldHotsp0tPw", kf)
        self.assertIn("[ipv4]\naddress1=10.42.0.1/24\nmethod=shared\n", kf)   # rest untouched
        lc = self.last_change()
        self.assertEqual((lc["action"], lc["result"]), ("hotspot-settings", "ok"))
        self.assertFalse((self.tmp / "run" / "hotspot-prev.nmconnection").exists())
        self.assertFalse((self.tmp / "run" / "hotspot-settings.req").exists())
        self.assertIn("trellis-hotspot", r.stdout.decode())
        log = self.read("nmcli.log")
        self.assertIn("connection modify trellis-hotspot 802-11-wireless.ssid Trellis-Lab2 802-11-wireless.band bg "
                      "802-11-wireless.channel 11", log)
        self.assert_secret_nowhere(r, NEW_HS_SECRET, "OldHotsp0tPw")

    def test_apply_hotspot_settings_restores_on_failure(self):
        before = HOTSPOT_KEYFILE
        r = self.sh("cmd_hotspot_settings >/dev/null; HS_FAIL_SSID=Trellis-Lab2; apply_hotspot_settings || echo rc=$?; "
                    "echo \"$ACTIVE\"", json.dumps({"ssid": "Trellis-Lab2", "password": NEW_HS_SECRET}))
        out = r.stdout.decode()
        self.assertIn("rc=1", out)
        self.assertIn("trellis-hotspot", out)            # back up with the old settings
        self.assertEqual(self.read("nm/trellis-hotspot.nmconnection"), before)
        lc = self.last_change()
        self.assertEqual(lc["result"], "restored")
        self.assertIn("rejoin 'Trellis-CAM1' with the old password", lc["message"])
        self.assertFalse((self.tmp / "run" / "hotspot-prev.nmconnection").exists())
        self.assert_secret_nowhere(r, NEW_HS_SECRET, "OldHotsp0tPw")

    def test_apply_hotspot_settings_modify_rejected(self):
        r = self.sh("cmd_hotspot_settings >/dev/null; MODIFY_FAIL=1; apply_hotspot_settings || echo rc=$?",
                    json.dumps({"ssid": "Trellis-Lab2"}))
        self.assertIn("rc=1", r.stdout.decode())
        self.assertEqual(self.read("nm/trellis-hotspot.nmconnection"), HOTSPOT_KEYFILE)
        self.assertEqual(self.last_change()["result"], "restored")

    def test_apply_hotspot_settings_while_off_only_saves(self):
        r = self.sh("cmd_hotspot_settings >/dev/null; apply_hotspot_settings",
                    json.dumps({"ssid": "Trellis-Lab2"}), env=self.env(hotspot_active=False))
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        self.assertEqual(self.last_change()["result"], "saved")
        self.assertNotIn("connection up trellis-hotspot", self.read("nmcli.log"))

    # ---------------------------------------------------------------- keyfile helpers
    def test_keyfile_set_psk(self):
        p = self.tmp / "k.nmconnection"
        p.write_bytes(b"[connection]\nid=x\n\n[wifi-security]\nkey-mgmt=wpa-psk\npsk-flags=1\npsk=old\n\n[ipv4]\nmethod=auto")
        r = self.sh(f'keyfile_set_psk "{p.as_posix()}" "new pass\\\\"')
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        self.assertEqual(p.read_text(encoding="utf-8"),
                         "[connection]\nid=x\n\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=new\\spass\\\\\n\n[ipv4]\nmethod=auto\n")
        p.write_bytes(("[connection]\nid=x\n\n[wifi]\nmode=ap\n").encode("utf-8"))
        self.sh(f'keyfile_set_psk "{p.as_posix()}" abcdefgh')
        self.assertTrue(p.read_text(encoding="utf-8").endswith("[wifi-security]\nkey-mgmt=wpa-psk\npsk=abcdefgh\n"))

    def test_validator_matches_python_mirror(self):
        samples = ["Lab", "", "x" * 32, "x" * 33, "é" * 16, "é" * 17, "a\tb", "a\x7fb", "Café", " sp ", "\u0085"]
        pws = ["12345678", "1234567", "x" * 63, "x" * 64, "ab" * 32, "ä" * 10, "pass word!", "tab\there"]
        cases = [(s, p) for s in samples for p in pws[:2]] + [("Lab", p) for p in pws]
        code = "".join(f"printf '%s' {sh_quote(json.dumps({'ssid': s, 'password': p}))} | "
                       "( read_request add >/dev/null 2>&1 ) && echo 0 || echo 1\n" for s, p in cases)
        r = self.sh(code)
        got = r.stdout.decode().split()
        self.assertEqual(len(got), len(cases), r.stderr.decode())
        for (s, p), g in zip(cases, got):
            try:
                network.validate_ssid(s)
                network.validate_password(p)
                py_ok = True
            except ValueError:
                py_ok = False
            self.assertEqual(g == "0", py_ok, (s, p))


def network_client_priority():
    m = re.search(r"^CLIENT_PRIORITY=(\d+)", SCRIPT.read_text(encoding="utf-8"), re.M)
    return int(m.group(1))


def sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def gkeyfile_unescape(v: str) -> str:
    out, i = [], 0
    while i < len(v):
        if v[i] == "\\" and i + 1 < len(v):
            out.append({"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}[v[i + 1]])
            i += 2
        else:
            out.append(v[i])
            i += 1
    return "".join(out)


class StaticTests(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")

    def test_client_priority_below_hotspot(self):
        self.assertLess(network_client_priority(), 100)
        hs = (ROOT / "device" / "hotspot.sh").read_text(encoding="utf-8")
        self.assertIn("connection.autoconnect-priority 100", hs)

    def test_passwords_never_on_a_command_line(self):
        # nmcli never gets a psk / password argument; secrets only reach keyfiles via printf.
        for line in self.text.splitlines():
            if line.lstrip().startswith("#"):
                continue
            if "nmcli" in line:
                self.assertNotRegex(line, r"psk|password|wifi-sec|\$\{?psk|REQ\[1\]", line)
        self.assertIn('mapfile -d \'\' -t f < <(head -c $((REQ_MAX + 1)) <&3 | "$PY" -c "$VALIDATOR" "$1"', self.text)

    def test_timeouts(self):
        self.assertRegex(self.text, r"\nJOIN_TIMEOUT=45\s")
        self.assertRegex(self.text, r"\nHOTSPOT_TIMEOUT=30\s")
        self.assertRegex(self.text, r"\nCLIENT_PRIORITY=10\s")


if __name__ == "__main__":
    unittest.main()
