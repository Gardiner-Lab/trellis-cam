#!/usr/bin/env bash
# Trellis Cam - Hotspot / Bluetooth / Wi-Fi settings for the web UI (root helper).
#
# Installed by install.sh as /usr/local/sbin/trellis-net (root:root 0755). The web service user may
# run EXACTLY these through sudo (/etc/sudoers.d/trellis-net, no wildcards, no free arguments):
#
#   trellis-net status            JSON: hotspot, Wi-Fi client, saved Wi-Fi, Ethernet, Bluetooth (no secrets)
#   trellis-net hotspot on        autoconnect yes + bring the EXISTING hotspot up (SSID/password kept)
#   trellis-net hotspot off       hotspot.sh down: autoconnect off + rejoin a saved Wi-Fi network
#   trellis-net ble on            systemctl enable --now trellis-ble
#   trellis-net ble off           systemctl disable --now trellis-ble
#   trellis-net wifi list         JSON: saved client Wi-Fi networks, hotspot settings, last change result
#   trellis-net wifi scan         JSON: nearby networks (client mode only; never scans while the hotspot is on)
#   trellis-net wifi add          stdin {"ssid","password"|"open":true,"hidden"}: save a client network
#   trellis-net wifi forget       stdin {"name"}: delete a saved client Wi-Fi profile
#   trellis-net wifi join         stdin {"name"}: switch to that network now (falls back if it fails)
#   trellis-net hotspot settings  stdin {"ssid","password"?,"channel"?}: rename / re-key the hotspot
#
# Requests that carry names or passwords are read as JSON from STDIN, never from argv (argv is
# visible to every user in ps), and validated strictly here: SSID 1-32 bytes UTF-8 without control
# characters; WPA2 password 8-63 printable ASCII characters or 64 hex digits; profile names only
# those of existing client Wi-Fi profiles. Passwords go straight into NetworkManager keyfiles
# (root 0600) through bash builtins; they are never printed, logged or put on a command line.
#
# Hotspot on/off, "wifi join" and "hotspot settings" are NOT applied inline: they are scheduled
# ~3 s later in a detached transient systemd unit, so the HTTP response reaches the phone before
# the Wi-Fi connection drops. "wifi join" falls back (previous Wi-Fi, else the hotspot) when the
# network is not joined within 45 s; "hotspot settings" restores the previous hotspot settings
# when the hotspot is not back up within 30 s. The outcome is written to
# /var/lib/trellis-net/last-change.json (no secrets), which the web page shows after reconnecting.
#
# Saved client networks get autoconnect-priority 10, below the hotspot's 100, so a hotspot set to
# start at boot always wins at boot. "wifi join" is temporary: it never changes the boot setting.
#
# Safety rule (checked here and in the web API): after any change at least one way back in must
# survive a power cycle - the hotspot starting at boot (autoconnect yes) or trellis-ble enabled.
# "hotspot off" is refused while Bluetooth is disabled (or, without trellis-ble installed, when
# no client Wi-Fi network is saved); "ble off" is refused unless the hotspot starts at boot;
# forgetting the last saved Wi-Fi network is refused while neither of the two is on.
#
# Exit codes: 0 ok, 2 usage / invalid request, 3 not set up / not installed, 4 refused (safety
# rule or conflict), 5 no such saved network, 1 other.
# Never prints the hotspot password, a Wi-Fi password or the Bluetooth PIN.
set -euo pipefail

CON="trellis-hotspot"
IFACE="wlan0"
ADDR="10.42.0.1"
HOTSPOT_SH="/opt/trellis-cam/hotspot.sh"
BLE_UNIT="trellis-ble.service"
RUN_DIR="/run/trellis"
WEB_MARKER="$RUN_DIR/hotspot-web-on"   # read by trellis-ble: a web-enabled hotspot is never auto-switched off
LOCK_FILE="$RUN_DIR/trellis-net.lock"
DNSMASQ_DIR="/etc/NetworkManager/dnsmasq-shared.d"
DNSMASQ_FILE="$DNSMASQ_DIR/trellis-captive.conf"
APPLY_DELAY=3
NM_DIR="/etc/NetworkManager/system-connections"   # NetworkManager keyfiles (root 0600)
STATE_DIR="/var/lib/trellis-net"
LAST_CHANGE="$STATE_DIR/last-change.json"          # outcome of the last join / hotspot settings change
PY="/usr/bin/python3"                              # parses + validates the JSON requests on stdin
CLIENT_PRIORITY=10                                 # saved client Wi-Fi: always below the hotspot's 100
JOIN_TIMEOUT=45                                    # s: "wifi join" falls back after this
HOTSPOT_TIMEOUT=30                                 # s: "hotspot settings" restores the old ones after this
SCAN_WAIT=3                                        # s: after a rescan, before reading the scan list
REQ_MAX=4096                                       # bytes: largest request accepted on stdin

# ---------------------------------------------------------------------------------------------
# Pure helpers (sourced and tested by tests/test_trellis_net.py)
# ---------------------------------------------------------------------------------------------

# json_str VALUE -> a JSON string literal (control characters dropped).
json_str() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="$(printf '%s' "$s" | tr -d '\000-\037')"
    printf '"%s"' "$s"
}

json_bool() { if [ "$1" = 1 ] || [ "$1" = yes ] || [ "$1" = true ]; then printf true; else printf false; fi; }

# nm_unescape: undo nmcli terse-mode escaping (\: and \\) on stdin.
nm_unescape() { sed -e 's/\\:/:/g' -e 's/\\\\/\\/g'; }

# invariant_refusal ACTION HOTSPOT_CONFIGURED HOTSPOT_AUTOCONNECT BLE_INSTALLED BLE_ENABLED KNOWN_WIFI
#   ACTION: hotspot-off | ble-off | wifi-forget-last (anything else is always allowed). Flags are 1/0.
#   Prints the refusal message and returns 1 when the change would leave no way back in after a
#   power cycle; prints nothing and returns 0 otherwise.
invariant_refusal() {
    local action="$1" hs_conf="$2" hs_auto="$3" ble_inst="$4" ble_en="$5" known="$6"
    case "$action" in
        hotspot-off)
            if [ "$ble_inst" = 1 ]; then
                if [ "$ble_en" != 1 ]; then
                    echo "Refused: Bluetooth is off. Turn Bluetooth on first, so you can still switch the hotspot back on after a power cut wherever the camera is."
                    return 1
                fi
            elif [ "$known" != 1 ]; then
                echo "Refused: Bluetooth is not installed and no Wi-Fi network is saved on the camera, so it would be unreachable. Add a Wi-Fi network first (sudo nmtui) or install Bluetooth (install.sh without --no-ble)."
                return 1
            fi
            ;;
        ble-off)
            if [ "$hs_conf" != 1 ] || [ "$hs_auto" != 1 ]; then
                echo "Refused: the hotspot is not set to start at boot. Turn the hotspot on first, so the camera stays reachable after a power cut."
                return 1
            fi
            ;;
        wifi-forget-last)
            # Forgetting the last saved (autoconnect) client Wi-Fi network.
            if { [ "$hs_conf" != 1 ] || [ "$hs_auto" != 1 ]; } && { [ "$ble_inst" != 1 ] || [ "$ble_en" != 1 ]; }; then
                echo "Refused: this is the last saved Wi-Fi network and neither the hotspot-at-boot nor Bluetooth is on, so the camera could become unreachable. Turn the hotspot on first."
                return 1
            fi
            ;;
    esac
    return 0
}

# kf_escape VALUE -> VALUE escaped for a NetworkManager keyfile (GKeyFile) string: \ -> \\,
# space -> \s (so leading / trailing spaces survive). Callers allow no control characters.
kf_escape() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s// /\\s}"
    printf '%s' "$s"
}

# ssid_byte_list SSID -> "84;114;101;" (the keyfile byte-list form: unambiguous for any SSID bytes).
ssid_byte_list() {
    local b out=""
    for b in $(printf '%s' "$1" | od -An -tu1 -v); do out+="$b;"; done
    printf '%s' "$out"
}

# slug TEXT -> a file-name-safe fragment (keyfile names only; never used as a profile name).
slug() { printf '%s' "$1" | LC_ALL=C tr -c 'A-Za-z0-9._-' '_' | cut -c1-24; }

# Validates a JSON request read from stdin (python3, data on stdin only) and prints
# "ok\0field\0field\0..." or "err\0message\0". Kinds: add, forget, join, hotspot.
read -r -d '' VALIDATOR <<'PYEOF' || true
import json, re, sys
kind = sys.argv[1]
def emit(*fields):
    sys.stdout.buffer.write(b"".join(str(f).encode("utf-8") + b"\0" for f in fields))
    sys.stdout.flush()
    sys.exit(0)
def bad(msg):
    emit("err", msg)
raw = sys.stdin.buffer.read(4097)
if len(raw) > 4096:
    bad("The request is too large.")
try:
    req = json.loads(raw.decode("utf-8"))
except Exception:
    bad("The request must be JSON.")
if not isinstance(req, dict):
    bad("The request must be a JSON object.")
def plain(v):
    return not any(ord(c) < 32 or 127 <= ord(c) < 160 for c in v)
def only(*keys):
    extra = sorted(set(req) - set(keys))
    if extra:
        bad("Unknown field: " + extra[0])
def ssid(v, what):
    if not isinstance(v, str) or v == "":
        bad(what + " is missing.")
    if not plain(v):
        bad(what + " must not contain control characters.")
    if len(v.encode("utf-8")) > 32:
        bad(what + " is too long (at most 32 bytes).")
    return v
def secret(v):
    if not isinstance(v, str):
        bad("The password must be text.")
    if re.fullmatch(r"[0-9A-Fa-f]{64}", v):
        return v
    if not 8 <= len(v) <= 63:
        bad("The password must be 8 to 63 characters long.")
    if any(not 32 <= ord(c) <= 126 for c in v):
        bad("The password may only contain letters A-Z, digits, spaces and ASCII symbols.")
    return v
def flag(k):
    v = req.get(k, False)
    if not isinstance(v, bool):
        bad(k + " must be true or false.")
    return "1" if v else "0"
if kind == "add":
    only("ssid", "password", "open", "hidden")
    s = ssid(req.get("ssid"), "The network name")
    op, hid = flag("open"), flag("hidden")
    pw = req.get("password")
    if op == "1":
        if pw not in (None, ""):
            bad("An open network has no password.")
        emit("ok", s, "", op, hid)
    emit("ok", s, secret("" if pw is None else pw), op, hid)
if kind in ("forget", "join"):
    only("name")
    n = req.get("name")
    if not isinstance(n, str) or not n or len(n) > 255 or not plain(n):
        bad("No such saved Wi-Fi network.")
    emit("ok", n)
if kind == "hotspot":
    only("ssid", "password", "channel")
    s = ssid(req.get("ssid"), "The hotspot name")
    pw = req.get("password")
    pw = "" if pw in (None, "") else secret(pw)
    ch = req.get("channel")
    if ch is None:
        ch = ""
    elif type(ch) is not int or ch not in (1, 6, 11):
        bad("The channel must be 1, 6 or 11.")
    emit("ok", s, pw, ch)
bad("Unknown request.")
PYEOF

# read_request KIND: reads one JSON request from stdin and validates it -> global array REQ.
# Invalid -> the message on stderr, exit 2. The request (and any password in it) only travels
# through pipes and bash variables, never through argv or the environment.
read_request() {
    local f=()
    exec 3<&0
    mapfile -d '' -t f < <(head -c $((REQ_MAX + 1)) <&3 | "$PY" -c "$VALIDATOR" "$1" 2>/dev/null || true)
    exec 3<&-
    if [ "${#f[@]}" -lt 1 ] || [ "${f[0]}" != ok ]; then
        echo "${f[1]:-The request could not be read.}" >&2
        exit 2
    fi
    REQ=("${f[@]:1}")
}

# ---------------------------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------------------------

die() { echo "error: $*" >&2; exit "${2:-1}"; }

have() { command -v "$1" >/dev/null 2>&1; }

# (grep reads a here-string, not a pipe: with pipefail, grep -q exiting early could SIGPIPE nmcli.)
have_con() { grep -Fxq "$CON" <<<"$(nmcli -t -f NAME connection show 2>/dev/null | nm_unescape || true)"; }

# con_get PROPERTY NAME   or   con_get PROPERTY uuid UUID
# (First line only, nmcli escaping undone like nm_unescape, without extra processes.)
con_get() {
    local v
    v="$(nmcli -g "$1" connection show "${@:2}" 2>/dev/null || true)"
    v="${v%%$'\n'*}"
    v="${v//\\:/:}"
    v="${v//\\\\/\\}"
    printf '%s' "$v"
}

hotspot_active() { grep -Fxq "$CON" <<<"$(nmcli -t -f NAME connection show --active 2>/dev/null | nm_unescape || true)"; }

hotspot_autoconnect() { [ "$(con_get connection.autoconnect "$CON")" = yes ]; }

# Saved client Wi-Fi profiles with autoconnect (not the hotspot, not any AP-mode profile): one name per line.
known_wifi() {
    local type ac name
    while IFS=: read -r type ac name; do
        [ "$type" = 802-11-wireless ] && [ "$ac" = yes ] || continue
        name="$(printf '%s' "$name" | nm_unescape)"
        [ "$name" != "$CON" ] || continue
        [ "$(con_get 802-11-wireless.mode "$name")" != ap ] || continue
        printf '%s\n' "$name"
    done < <(nmcli -t -f TYPE,AUTOCONNECT,NAME connection show 2>/dev/null || true)
}

ble_installed() {
    [ -n "$(systemctl list-unit-files --no-legend "$BLE_UNIT" 2>/dev/null)" ] \
        || [ -e "/etc/systemd/system/$BLE_UNIT" ]
}
ble_enabled() { [ "$(systemctl is-enabled "$BLE_UNIT" 2>/dev/null || true)" = enabled ]; }
ble_active() { [ "$(systemctl is-active "$BLE_UNIT" 2>/dev/null || true)" = active ]; }

flag() { if "$@"; then echo 1; else echo 0; fi; }

# Prints the refusal (and returns 1) if ACTION would break the safety rule right now.
check_invariant() {
    local known=0
    [ -n "$(known_wifi)" ] && known=1
    invariant_refusal "$1" "$(flag have_con)" "$(flag hotspot_autoconnect)" \
        "$(flag ble_installed)" "$(flag ble_enabled)" "$known"
}

now() { date +%s; }

# Saved client Wi-Fi profiles (not the hotspot, not any AP-mode profile), one per line:
#   UUID <tab> AUTOCONNECT <tab> PRIORITY <tab> LAST-USED (epoch, 0 = never) <tab> NAME
client_wifi() {
    local type ac prio ts uuid name
    while IFS=: read -r type ac prio ts uuid name; do
        [ "$type" = 802-11-wireless ] || continue
        name="$(printf '%s' "$name" | nm_unescape)"
        [ "$name" != "$CON" ] || continue
        [ "$(con_get 802-11-wireless.mode uuid "$uuid")" != ap ] || continue
        printf '%s\t%s\t%s\t%s\t%s\n' "$uuid" "$ac" "$prio" "$ts" "$name"
    done < <(nmcli -t -f TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY,TIMESTAMP,UUID,NAME connection show 2>/dev/null || true)
}

# The connection wlan0 is connected with right now (the hotspot or a client network), or nothing.
wlan_con() {
    local line state con
    line="$(grep "^$IFACE:" <<<"$(nmcli -t -f DEVICE,STATE,CONNECTION device status 2>/dev/null || true)" | head -n 1 || true)"
    [ -n "$line" ] || return 0
    state="${line#*:}"
    con="${state#*:}"
    state="${state%%:*}"
    [ "$state" = connected ] || return 0
    printf '%s' "$con" | nm_unescape
}

wlan_ipv4() { nmcli -g IP4.ADDRESS device show "$IFACE" 2>/dev/null | head -n 1 | cut -d/ -f1 || true; }

# con_filename NAME -> the profile's keyfile, only if it lives in $NM_DIR (else nothing).
con_filename() {
    local line f prefix
    prefix="$(printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/:/\\:/g'):"
    while IFS= read -r line; do
        [[ "$line" == "$prefix"* ]] || continue
        f="$(printf '%s' "${line#"$prefix"}" | nm_unescape)"
        case "$f" in "$NM_DIR"/*.nmconnection) printf '%s' "$f" ;; esac
        return 0
    done < <(nmcli -t -f NAME,FILENAME connection show 2>/dev/null || true)
}

# Any profile (of any type) with this exact name?
have_name() { grep -Fxq -- "$1" <<<"$(nmcli -t -f NAME connection show 2>/dev/null | nm_unescape || true)"; }

new_uuid() {
    cat /proc/sys/kernel/random/uuid 2>/dev/null || "$PY" -c 'import uuid; print(uuid.uuid4())'
}

# private_file PATH: create/truncate PATH readable by root only (before secrets are written to it).
private_file() { ( umask 077; : >"$1" ); chmod 600 "$1" 2>/dev/null || true; }

# record_change ACTION RESULT MESSAGE: the outcome of the last join / hotspot settings change, for
# the web page to show after reconnecting. Never contains a password.
record_change() {
    mkdir -p "$STATE_DIR"
    chmod 755 "$STATE_DIR" 2>/dev/null || true
    printf '{"action":%s,"result":%s,"message":%s,"time":%s}\n' "$(json_str "$1")" "$(json_str "$2")" \
        "$(json_str "$3")" "$(now)" >"$LAST_CHANGE.tmp"
    chmod 644 "$LAST_CHANGE.tmp" 2>/dev/null || true
    mv -f "$LAST_CHANGE.tmp" "$LAST_CHANGE"
}

# write_client_keyfile FILE SSID UUID PASSWORD HIDDEN(1/0): a new client Wi-Fi profile, written by
# bash builtins only (the password never appears in any process's argv). Empty PASSWORD = open.
write_client_keyfile() {
    local file="$1" tmp ssid_bytes
    ssid_bytes="$(ssid_byte_list "$2")"
    tmp="$(dirname "$file")/.$(basename "$file").tmp"
    private_file "$tmp"
    {
        printf '[connection]\nid=%s\nuuid=%s\ntype=wifi\nautoconnect=true\nautoconnect-priority=%s\n' \
            "$(kf_escape "$2")" "$3" "$CLIENT_PRIORITY"
        printf '\n[wifi]\nmode=infrastructure\nssid=%s\n' "$ssid_bytes"
        if [ "$5" = 1 ]; then printf 'hidden=true\n'; fi
        if [ -n "$4" ]; then printf '\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=%s\n' "$(kf_escape "$4")"; fi
        printf '\n[ipv4]\nmethod=auto\n\n[ipv6]\naddr-gen-mode=default\nmethod=auto\n'
    } >>"$tmp"
    mv -f "$tmp" "$file"
}

# keyfile_set_psk FILE PASSWORD: replace the WPA password in an existing keyfile ([wifi-security]
# psk=, any psk-flags dropped so it is stored), bash builtins only. Other lines are kept as they are.
keyfile_set_psk() {
    local file="$1" val tmp line sect="" put=0
    val="$(kf_escape "$2")"
    tmp="$(dirname "$file")/.$(basename "$file").tmp"
    private_file "$tmp"
    {
        while IFS= read -r line || [ -n "$line" ]; do
            if [[ "$line" == \[*\] ]]; then
                if [ "$sect" = wifi-security ] && [ "$put" = 0 ]; then printf 'psk=%s\n' "$val"; put=1; fi
                sect="${line:1:${#line}-2}"
            elif [ "$sect" = wifi-security ] && [[ "$line" == psk=* || "$line" == psk-flags=* ]]; then
                if [[ "$line" == psk=* ]] && [ "$put" = 0 ]; then printf 'psk=%s\n' "$val"; put=1; fi
                continue
            fi
            printf '%s\n' "$line"
        done <"$file"
        if [ "$put" = 0 ]; then
            if [ "$sect" != wifi-security ]; then printf '\n[wifi-security]\nkey-mgmt=wpa-psk\n'; fi
            printf 'psk=%s\n' "$val"
        fi
    } >>"$tmp" || { rm -f "$tmp"; return 1; }
    mv -f "$tmp" "$file"
}

# ---------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------

cmd_status() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    local hs_conf hs_act=0 hs_auto=0 ssid="" clients=0 wifi_con="" wifi_ssid="" eth=0 line
    hs_conf="$(flag have_con)"
    if [ "$hs_conf" = 1 ]; then
        hs_act="$(flag hotspot_active)"
        hs_auto="$(flag hotspot_autoconnect)"
        ssid="$(con_get 802-11-wireless.ssid "$CON")"
        if [ "$hs_act" = 1 ] && have iw; then
            clients="$(grep -c '^Station' <<<"$(iw dev "$IFACE" station dump 2>/dev/null || true)" || true)"
        fi
    fi
    # wlan0's current connection, if it is a client connection (CONNECTION last: it may contain ':').
    line="$(grep "^$IFACE:" <<<"$(nmcli -t -f DEVICE,STATE,CONNECTION device status 2>/dev/null || true)" | head -n 1 || true)"
    if [ -n "$line" ]; then
        local state="${line#*:}"
        local con="${state#*:}"
        state="${state%%:*}"
        con="$(printf '%s' "$con" | nm_unescape)"
        if [ "$state" = connected ] && [ -n "$con" ] && [ "$con" != "$CON" ]; then
            wifi_con="$con"
            wifi_ssid="$(con_get 802-11-wireless.ssid "$con")"
        fi
    fi
    grep -q '^ethernet:connected' <<<"$(nmcli -t -f TYPE,STATE device status 2>/dev/null || true)" && eth=1

    local known_json="" name first=1
    while IFS= read -r name; do
        [ -n "$name" ] || continue
        [ "$first" = 1 ] || known_json+=","
        first=0
        known_json+="{\"name\":$(json_str "$name"),\"ssid\":$(json_str "$(con_get 802-11-wireless.ssid "$name")")}"
    done < <(known_wifi)

    local b_inst b_en=0 b_act=0
    b_inst="$(flag ble_installed)"
    if [ "$b_inst" = 1 ]; then
        b_en="$(flag ble_enabled)"
        b_act="$(flag ble_active)"
    fi

    printf '{"hostname":%s,' "$(json_str "$(hostname)")"
    printf '"hotspot":{"configured":%s,"active":%s,"autoconnect":%s,"ssid":%s,"clients":%s,"address":%s},' \
        "$(json_bool "$hs_conf")" "$(json_bool "$hs_act")" "$(json_bool "$hs_auto")" \
        "$( [ -n "$ssid" ] && json_str "$ssid" || printf null)" "${clients:-0}" "$(json_str "$ADDR")"
    printf '"wifi":{"active_connection":%s,"ssid":%s},' \
        "$( [ -n "$wifi_con" ] && json_str "$wifi_con" || printf null)" \
        "$( [ -n "$wifi_ssid" ] && json_str "$wifi_ssid" || printf null)"
    printf '"known_wifi_saved":[%s],' "$known_json"
    printf '"ethernet":%s,' "$(json_bool "$eth")"
    printf '"ble":{"installed":%s,"enabled":%s,"active":%s}}\n' \
        "$(json_bool "$b_inst")" "$(json_bool "$b_en")" "$(json_bool "$b_act")"
}

result() {  # result CHANGED SCHEDULED MESSAGE -> one JSON line on stdout
    printf '{"ok":true,"changed":%s,"scheduled":%s,"delay_s":%s,"message":%s}\n' \
        "$(json_bool "$1")" "$(json_bool "$2")" "$( [ "$2" = 1 ] && echo "$APPLY_DELAY" || echo 0)" "$(json_str "$3")"
}

# Run "<this script> _apply WHAT" APPLY_DELAY seconds from now, detached from this process
# (and from sudo / the web request), so the caller gets its answer before Wi-Fi drops.
schedule_apply() {
    local what="$1" self unit
    self="$(readlink -f "${BASH_SOURCE[0]}")"
    unit="trellis-net-$what-$(date +%s%N)"
    if have systemd-run && systemd-run --quiet --collect --unit="$unit" --on-active="$APPLY_DELAY" \
            --timer-property=AccuracySec=100ms --property=RuntimeMaxSec=300 /bin/bash "$self" _apply "$what" >/dev/null 2>&1; then
        return 0
    fi
    # Fallback without systemd-run: a detached background shell.
    setsid nohup /bin/sh -c 'sleep "$1"; exec /bin/bash "$2" _apply "$3"' sh "$APPLY_DELAY" "$self" "$what" \
        >/dev/null 2>&1 </dev/null &
}

write_captive_dns() {
    mkdir -p "$DNSMASQ_DIR"
    cat >"$DNSMASQ_FILE" <<EOF
# Installed by trellis-cam hotspot.sh: resolve every DNS name to the Pi so that phones'
# captive-portal checks reach the camera web UI (http://$ADDR/).
address=/#/$ADDR
EOF
}

restart_avahi() {
    # After a Wi-Fi <-> hotspot switch avahi may see its own old announcement and rename the
    # host to <name>-2.local; a restart re-announces <hostname>.local cleanly.
    sleep 2
    systemctl restart avahi-daemon 2>/dev/null || true
}

cmd_hotspot_on() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    have_con || die "The hotspot has not been set up yet. Set it up once over SSH: sudo $HOTSPOT_SH up <ssid> <password>" 3
    mkdir -p "$RUN_DIR"
    touch "$WEB_MARKER"   # switched on from the web: persistent, Bluetooth auto-off leaves it alone
    local ssid was_auto
    ssid="$(con_get 802-11-wireless.ssid "$CON")"
    was_auto="$(flag hotspot_autoconnect)"
    nmcli connection modify "$CON" connection.autoconnect yes
    if hotspot_active; then
        result "$([ "$was_auto" = 1 ] && echo 0 || echo 1)" 0 "Hotspot '$ssid' is already on; it will also start at boot."
        return 0
    fi
    schedule_apply hotspot-on
    result 1 1 "Hotspot '$ssid' starts in $APPLY_DELAY s (and at every boot). Join '$ssid' and open http://$ADDR/"
}

cmd_hotspot_off() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    if ! have_con; then
        result 0 0 "The hotspot is not set up; nothing to switch off."
        return 0
    fi
    local msg
    if ! msg="$(check_invariant hotspot-off)"; then
        echo "$msg" >&2
        exit 4
    fi
    rm -f "$WEB_MARKER"
    if ! hotspot_active && ! hotspot_autoconnect; then
        result 0 0 "The hotspot is already off."
        return 0
    fi
    schedule_apply hotspot-off
    result 1 1 "Hotspot switches off in $APPLY_DELAY s; the camera then joins a saved Wi-Fi network."
}

cmd_ble() {
    local want="$1" msg
    ble_installed || die "Bluetooth control (trellis-ble) is not installed." 3
    if [ "$want" = on ]; then
        if ble_enabled && ble_active; then result 0 0 "Bluetooth is already on."; return 0; fi
        systemctl enable --now "$BLE_UNIT" >/dev/null 2>&1 || die "could not start $BLE_UNIT (journalctl -u trellis-ble)"
        result 1 0 "Bluetooth is on."
    else
        if ! msg="$(check_invariant ble-off)"; then
            echo "$msg" >&2
            exit 4
        fi
        if ! ble_enabled && ! ble_active; then result 0 0 "Bluetooth is already off."; return 0; fi
        systemctl disable --now "$BLE_UNIT" >/dev/null 2>&1 || die "could not stop $BLE_UNIT"
        result 1 0 "Bluetooth is off."
    fi
}

# ---------------------------------------------------------------------------------------------
# Wi-Fi settings: saved client networks, scan, join, hotspot name / password
# ---------------------------------------------------------------------------------------------

# Profile lookup by exact name among the saved client Wi-Fi networks: prints UUID<tab>AUTOCONNECT.
client_uuid() {
    local uuid ac prio ts name
    while IFS=$'\t' read -r uuid ac prio ts name; do
        if [ "$name" = "$1" ]; then printf '%s\t%s\n' "$uuid" "$ac"; return 0; fi
    done < <(client_wifi)
    return 1
}

cmd_wifi_list() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    local items="" first=1 uuid ac prio ts name ssid km hidden sec active cur last="null"
    cur="$(wlan_con)"
    while IFS=$'\t' read -r uuid ac prio ts name; do
        [ -n "$uuid" ] || continue
        ssid="$(con_get 802-11-wireless.ssid uuid "$uuid")"
        km="$(con_get 802-11-wireless-security.key-mgmt uuid "$uuid")"
        hidden="$(con_get 802-11-wireless.hidden uuid "$uuid")"
        case "$km" in
            "") sec=open ;;
            wpa-psk|sae) sec=password ;;
            wpa-eap|wpa-eap-suite-b-192|ieee8021x) sec=enterprise ;;
            *) sec=other ;;
        esac
        active=0
        [ "$name" = "$cur" ] && active=1
        [ "$first" = 1 ] || items+=","
        first=0
        items+="{\"name\":$(json_str "$name"),\"ssid\":$(json_str "$ssid"),\"autoconnect\":$(json_bool "$ac")"
        items+=",\"priority\":$([[ "$prio" =~ ^-?[0-9]+$ ]] && echo "$prio" || echo 0)"
        items+=",\"last_used\":$([[ "$ts" =~ ^[1-9][0-9]*$ ]] && echo "$ts" || echo null)"
        items+=",\"active\":$(json_bool "$active"),\"hidden\":$(json_bool "$hidden"),\"security\":$(json_str "$sec")}"
    done < <(client_wifi)

    local hs_conf hs_act=0 hs_auto=0 hs_ssid="" hs_ch=""
    hs_conf="$(flag have_con)"
    if [ "$hs_conf" = 1 ]; then
        hs_act="$(flag hotspot_active)"
        hs_auto="$(flag hotspot_autoconnect)"
        hs_ssid="$(con_get 802-11-wireless.ssid "$CON")"
        hs_ch="$(con_get 802-11-wireless.channel "$CON")"
    fi
    if [ -r "$LAST_CHANGE" ]; then
        last="$(head -c 2048 "$LAST_CHANGE" | tr -d '\n')"
        [[ "$last" == \{*\} ]] || last="null"
    fi
    printf '{"hostname":%s,"saved":[%s],"active_connection":%s,' "$(json_str "$(hostname)")" "$items" \
        "$( [ -n "$cur" ] && json_str "$cur" || printf null)"
    printf '"hotspot":{"configured":%s,"active":%s,"autoconnect":%s,"ssid":%s,"channel":%s},' \
        "$(json_bool "$hs_conf")" "$(json_bool "$hs_act")" "$(json_bool "$hs_auto")" \
        "$( [ -n "$hs_ssid" ] && json_str "$hs_ssid" || printf null)" \
        "$( [[ "$hs_ch" =~ ^[1-9][0-9]*$ ]] && echo "$hs_ch" || printf null)"
    printf '"client_priority":%s,"join_timeout_s":%s,"hotspot_timeout_s":%s,"last_change":%s}\n' \
        "$CLIENT_PRIORITY" "$JOIN_TIMEOUT" "$HOTSPOT_TIMEOUT" "$last"
}

cmd_wifi_scan() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    if hotspot_active; then
        # wlan0 is an access point: on the Pi's single radio a scan fails or briefly drops the
        # phones, so it is not attempted.
        printf '{"ok":true,"scan_available":false,"reason":%s,"networks":[]}\n' \
            "$(json_str "Scan isn't available while the hotspot is on; type the network name.")"
        return 0
    fi
    nmcli device wifi rescan ifname "$IFACE" >/dev/null 2>&1 || true
    sleep "$SCAN_WAIT"
    local list items="" first=1 sig sec ssid
    local -A seen=()
    list="$(nmcli -t -f SIGNAL,SECURITY,SSID device wifi list ifname "$IFACE" --rescan no 2>/dev/null || true)"
    while IFS=: read -r sig sec ssid; do
        ssid="$(printf '%s' "$ssid" | nm_unescape)"
        [ -n "$ssid" ] && [ -z "${seen["$ssid"]+x}" ] || continue
        seen["$ssid"]=1
        [[ "$sig" =~ ^[0-9]+$ ]] || sig=0
        if [ -z "$sec" ] || [ "$sec" = "--" ]; then sec=open; fi
        [ "$first" = 1 ] || items+=","
        first=0
        items+="{\"ssid\":$(json_str "$ssid"),\"signal\":$sig,\"security\":$(json_str "$sec"),\"open\":$(json_bool "$([ "$sec" = open ] && echo 1 || echo 0)")}"
    done < <(sort -t: -k1,1nr <<<"$list")
    printf '{"ok":true,"scan_available":true,"networks":[%s]}\n' "$items"
}

cmd_wifi_add() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    read_request add
    local ssid="${REQ[0]}" psk="${REQ[1]}" hidden="${REQ[3]}" uuid ac prio ts name file
    while IFS=$'\t' read -r uuid ac prio ts name; do
        [ -n "$uuid" ] || continue
        if [ "$name" = "$ssid" ] || [ "$(con_get 802-11-wireless.ssid uuid "$uuid")" = "$ssid" ]; then
            echo "'$ssid' is already saved (as '$name'). Forget it first, then add it again to change its password." >&2
            exit 4
        fi
    done < <(client_wifi)
    if [ "$ssid" = "$CON" ] || have_name "$ssid"; then
        echo "A network connection called '$ssid' already exists on the camera; it can't be added again." >&2
        exit 4
    fi
    [ -d "$NM_DIR" ] || die "$NM_DIR not found (NetworkManager keyfiles are required)" 3
    uuid="$(new_uuid)"
    [[ "$uuid" =~ ^[0-9a-fA-F-]{36}$ ]] || die "could not make a connection id"
    file="$NM_DIR/trellis-wifi-$(slug "$ssid")-${uuid:0:8}.nmconnection"
    write_client_keyfile "$file" "$ssid" "$uuid" "$psk" "$hidden"
    psk=""
    if ! nmcli connection load "$file" >/dev/null 2>&1 || [ -z "$(con_get connection.id uuid "$uuid")" ]; then
        rm -f "$file"
        nmcli connection reload >/dev/null 2>&1 || true
        die "NetworkManager did not accept the new network '$ssid'."
    fi
    result 1 0 "Saved Wi-Fi network '$ssid'."
}

cmd_wifi_forget() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    read_request forget
    local want="${REQ[0]}" found ac n_auto=0 uuid a prio ts name msg hs_conf hs_auto ble_inst ble_en=0
    if ! found="$(client_uuid "$want")"; then
        echo "No saved Wi-Fi network called '$want'." >&2
        exit 5
    fi
    ac="${found#*$'\t'}"
    found="${found%%$'\t'*}"
    if [ "$(wlan_con)" = "$want" ]; then
        echo "Refused: the camera is connected through '$want' right now. Switch the hotspot on (or join another network) first, then forget it." >&2
        exit 4
    fi
    while IFS=$'\t' read -r uuid a prio ts name; do
        [ "$a" = yes ] && n_auto=$((n_auto + 1))
    done < <(client_wifi)
    if [ "$ac" = yes ] && [ "$n_auto" -le 1 ]; then
        hs_conf="$(flag have_con)"; hs_auto="$(flag hotspot_autoconnect)"; ble_inst="$(flag ble_installed)"
        [ "$ble_inst" = 1 ] && ble_en="$(flag ble_enabled)"
        if ! msg="$(invariant_refusal wifi-forget-last "$hs_conf" "$hs_auto" "$ble_inst" "$ble_en" 1)"; then
            echo "$msg" >&2
            exit 4
        fi
    fi
    nmcli connection delete uuid "$found" >/dev/null 2>&1 || die "could not delete '$want'"
    result 1 0 "Forgot Wi-Fi network '$want'."
}

cmd_wifi_join() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    read_request join
    local want="${REQ[0]}" found ssid host back
    if ! found="$(client_uuid "$want")"; then
        echo "No saved Wi-Fi network called '$want'." >&2
        exit 5
    fi
    found="${found%%$'\t'*}"
    ssid="$(con_get 802-11-wireless.ssid uuid "$found")"
    [ -n "$ssid" ] || ssid="$want"
    if [ "$(wlan_con)" = "$want" ]; then
        result 0 0 "The camera is already on '$ssid'."
        return 0
    fi
    host="$(hostname | tr '[:upper:]' '[:lower:]')"
    back="the hotspot"
    have_con && back="the hotspot '$(con_get 802-11-wireless.ssid "$CON")'"
    mkdir -p "$RUN_DIR"
    ( umask 077; printf '%s\0%s\0' "$found" "$want" >"$RUN_DIR/join.req" )
    record_change join pending "Switching to '$ssid'..."
    schedule_apply wifi-join
    result 1 1 "The camera switches to '$ssid' in $APPLY_DELAY s. On that network open http://$host.local/ . If it can't join within $JOIN_TIMEOUT s it goes back to $back."
}

cmd_hotspot_settings() {
    have nmcli || die "nmcli not found (NetworkManager is required)"
    read_request hotspot
    local ssid="${REQ[0]}" psk="${REQ[1]}" ch="${REQ[2]}" file old_ssid old_ch
    have_con || die "The hotspot has not been set up yet. Set it up once over SSH: sudo $HOTSPOT_SH up <ssid> <password>" 3
    file="$(con_filename "$CON")"
    [ -n "$file" ] && [ -f "$file" ] \
        || die "The hotspot's settings file was not found in $NM_DIR; change it over SSH: sudo $HOTSPOT_SH up <ssid> <password>" 3
    old_ssid="$(con_get 802-11-wireless.ssid "$CON")"
    old_ch="$(con_get 802-11-wireless.channel "$CON")"
    if [ "$ssid" = "$old_ssid" ] && [ -z "$psk" ] && { [ -z "$ch" ] || [ "$ch" = "$old_ch" ]; }; then
        result 0 0 "Nothing to change: the hotspot is already '$ssid'."
        return 0
    fi
    mkdir -p "$RUN_DIR"
    ( umask 077; printf '%s\0%s\0%s\0' "$ssid" "$psk" "$ch" >"$RUN_DIR/hotspot-settings.req" )
    psk="${psk:+new}"
    record_change hotspot-settings pending "Changing the hotspot to '$ssid'..."
    schedule_apply hotspot-settings
    if hotspot_active; then
        result 1 1 "The hotspot restarts as '$ssid' in $APPLY_DELAY s. Your phone will disconnect: rejoin '$ssid'${psk:+ with the new password}. If it isn't back within $HOTSPOT_TIMEOUT s, the previous settings are restored."
    else
        result 1 1 "Saved: the hotspot will be '$ssid' the next time it starts."
    fi
}

# --- delayed parts (run as root by the transient unit) ---

# bring_hotspot_up: start the existing hotspot (boot setting unchanged), two tries.
bring_hotspot_up() {
    have_con || return 1
    write_captive_dns
    local i
    for i in 1 2; do
        timeout 40 nmcli --wait 30 connection up "$CON" >/dev/null 2>&1 && return 0
        sleep 3
    done
    return 1
}

# join_and_check UUID NAME DEADLINE: activate the client profile, then wait (until DEADLINE, epoch s)
# for wlan0 to be connected with it AND to have an IPv4 address.
join_and_check() {
    local left=$(( $3 - $(now) ))
    [ "$left" -ge 5 ] || left=5
    timeout $((left + 5)) nmcli --wait "$left" connection up uuid "$1" ifname "$IFACE" >/dev/null 2>&1 || return 1
    while :; do
        if [ "$(wlan_con)" = "$2" ] && [ -n "$(wlan_ipv4)" ]; then return 0; fi
        [ "$(now)" -lt "$3" ] || return 1
        sleep 1
    done
}

apply_wifi_join() {
    local f=() uuid name ssid prev deadline back="" addr host hs_ssid=""
    [ -r "$RUN_DIR/join.req" ] && mapfile -d '' -t f <"$RUN_DIR/join.req"
    rm -f "$RUN_DIR/join.req"
    uuid="${f[0]:-}"; name="${f[1]:-}"
    [ -n "$uuid" ] && [ -n "$name" ] || die "no join request"
    ssid="$(con_get 802-11-wireless.ssid uuid "$uuid")"
    [ -n "$ssid" ] || ssid="$name"
    have_con && hs_ssid="$(con_get 802-11-wireless.ssid "$CON")"
    prev="$(wlan_con)"
    deadline=$(( $(now) + JOIN_TIMEOUT ))
    rfkill unblock wifi 2>/dev/null || true
    if hotspot_active; then nmcli connection down "$CON" >/dev/null 2>&1 || true; fi
    nmcli device wifi rescan ifname "$IFACE" >/dev/null 2>&1 || true
    sleep "$SCAN_WAIT"
    if join_and_check "$uuid" "$name" "$deadline"; then
        restart_avahi
        addr="$(wlan_ipv4)"
        host="$(hostname | tr '[:upper:]' '[:lower:]')"
        record_change join ok "Joined '$ssid'${addr:+ ($addr)}. Open http://$host.local/ on that network. The hotspot comes back when you switch it on${hs_ssid:+ or at the next power-up if it starts at boot}."
        echo "joined $name"
        return 0
    fi
    # Fallback: the previous client network, else the hotspot - the camera must stay reachable.
    nmcli connection down uuid "$uuid" >/dev/null 2>&1 || true
    if [ -n "$prev" ] && [ "$prev" != "$CON" ] && [ "$prev" != "$name" ] \
            && timeout 40 nmcli --wait 30 connection up id "$prev" ifname "$IFACE" >/dev/null 2>&1; then
        back="'$prev'"
    elif bring_hotspot_up; then
        back="the hotspot${hs_ssid:+ '$hs_ssid'}"
    fi
    restart_avahi
    if [ -n "$back" ]; then
        record_change join fallback "Couldn't join '$ssid' within $JOIN_TIMEOUT s (wrong password, out of range, or the network needs a sign-in page). The camera went back to $back."
    else
        record_change join failed "Couldn't join '$ssid', and the hotspot did not come back. Power-cycle the camera (the hotspot starts at boot) or use Bluetooth."
    fi
    echo "join failed: $name" >&2
    return 1
}

# hotspot_set FILE SSID PASSWORD CHANNEL: write the new settings (empty PASSWORD / CHANNEL = keep).
hotspot_set() {
    local args=(802-11-wireless.ssid "$2")
    [ -z "$4" ] || args+=(802-11-wireless.band bg 802-11-wireless.channel "$4")
    nmcli connection modify "$CON" "${args[@]}" >/dev/null 2>&1 || return 1
    if [ -n "$3" ]; then
        keyfile_set_psk "$1" "$3" || return 1
        nmcli connection load "$1" >/dev/null 2>&1 || return 1
    fi
}

# hotspot_restart_check: restart the hotspot, true if it is up within HOTSPOT_TIMEOUT s.
hotspot_restart_check() {
    local deadline=$(( $(now) + HOTSPOT_TIMEOUT ))
    write_captive_dns
    nmcli connection down "$CON" >/dev/null 2>&1 || true
    timeout $((HOTSPOT_TIMEOUT + 5)) nmcli --wait "$HOTSPOT_TIMEOUT" connection up "$CON" >/dev/null 2>&1 || return 1
    while :; do
        hotspot_active && return 0
        [ "$(now)" -lt "$deadline" ] || return 1
        sleep 1
    done
}

# hotspot_restore FILE BACKUP WAS_ACTIVE: put the previous keyfile back (and restart the hotspot).
hotspot_restore() {
    cp -p "$2" "$1"
    nmcli connection load "$1" >/dev/null 2>&1 || nmcli connection reload >/dev/null 2>&1 || true
    if [ "$3" = 1 ]; then
        nmcli connection down "$CON" >/dev/null 2>&1 || true
        bring_hotspot_up || true
        restart_avahi
    fi
}

apply_hotspot_settings() {
    local f=() ssid psk ch file backup was_active old_ssid
    [ -r "$RUN_DIR/hotspot-settings.req" ] && mapfile -d '' -t f <"$RUN_DIR/hotspot-settings.req"
    rm -f "$RUN_DIR/hotspot-settings.req"
    ssid="${f[0]:-}"; psk="${f[1]:-}"; ch="${f[2]:-}"
    f=()
    [ -n "$ssid" ] || die "no hotspot settings request"
    have_con || die "hotspot not configured" 3
    file="$(con_filename "$CON")"
    [ -n "$file" ] && [ -f "$file" ] || die "hotspot keyfile not found" 3
    old_ssid="$(con_get 802-11-wireless.ssid "$CON")"
    backup="$RUN_DIR/hotspot-prev.nmconnection"
    private_file "$backup"
    cat "$file" >"$backup"
    was_active="$(flag hotspot_active)"
    if ! hotspot_set "$file" "$ssid" "$psk" "$ch"; then
        psk=""
        hotspot_restore "$file" "$backup" "$was_active"
        rm -f "$backup"
        record_change hotspot-settings restored "NetworkManager rejected the new hotspot settings; the hotspot keeps its previous name '$old_ssid' and password."
        return 1
    fi
    psk=""
    if [ "$was_active" = 1 ]; then
        if ! hotspot_restart_check; then
            hotspot_restore "$file" "$backup" 1
            rm -f "$backup"
            record_change hotspot-settings restored "The hotspot didn't come up as '$ssid' within $HOTSPOT_TIMEOUT s, so the previous settings were restored: rejoin '$old_ssid' with the old password."
            return 1
        fi
        restart_avahi
        record_change hotspot-settings ok "The hotspot is now '$ssid'."
    else
        record_change hotspot-settings saved "Saved: the hotspot will be '$ssid' the next time it starts."
    fi
    rm -f "$backup"
    echo "hotspot settings applied"
}

# Internal: the delayed part of "hotspot on|off", "wifi join" and "hotspot settings"
# (run as root by the transient unit).
cmd_apply() {
    [ "$(id -u)" -eq 0 ] || die "must run as root"
    mkdir -p "$RUN_DIR"
    exec 9>"$LOCK_FILE"
    flock -w 60 9 || true
    case "$1" in
        hotspot-on)
            have_con || die "hotspot not configured"
            rfkill unblock wifi 2>/dev/null || true
            write_captive_dns
            nmcli connection modify "$CON" connection.autoconnect yes
            nmcli connection down "$CON" >/dev/null 2>&1 || true   # restart so dnsmasq picks up config
            nmcli connection up "$CON" >/dev/null
            restart_avahi
            echo "hotspot on"
            ;;
        hotspot-off)
            # hotspot.sh down: autoconnect off, captive DNS removed, saved Wi-Fi joined by name,
            # avahi restarted.
            /bin/bash "$HOTSPOT_SH" down
            ;;
        wifi-join) apply_wifi_join ;;
        hotspot-settings) apply_hotspot_settings ;;
        *) die "unknown apply target: $1" 2 ;;
    esac
}

usage() { awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${BASH_SOURCE[0]}"; exit "${1:-0}"; }

USAGE="usage: trellis-net status | hotspot on|off|settings | ble on|off | wifi list|scan|add|forget|join"

main() {
    [ "$(id -u)" -eq 0 ] || die "run as root (sudo -n /usr/local/sbin/trellis-net ...)"
    [ $# -le 2 ] || { echo "$USAGE" >&2; exit 2; }
    case "${1:-} ${2:-}" in
        "status ") cmd_status ;;
        "hotspot on") cmd_hotspot_on ;;
        "hotspot off") cmd_hotspot_off ;;
        "ble on") cmd_ble on ;;
        "ble off") cmd_ble off ;;
        "hotspot settings") cmd_hotspot_settings ;;
        "wifi list") cmd_wifi_list ;;
        "wifi scan") cmd_wifi_scan ;;
        "wifi add") cmd_wifi_add ;;
        "wifi forget") cmd_wifi_forget ;;
        "wifi join") cmd_wifi_join ;;
        "_apply hotspot-on"|"_apply hotspot-off"|"_apply wifi-join"|"_apply hotspot-settings") cmd_apply "$2" ;;
        "-h "|"--help "|"help ") usage 0 ;;
        *) echo "$USAGE" >&2; exit 2 ;;
    esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
