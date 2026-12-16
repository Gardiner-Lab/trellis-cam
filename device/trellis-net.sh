#!/usr/bin/env bash
# Trellis Cam - Hotspot / Bluetooth switches for the web UI (root helper).
#
# Installed by install.sh as /usr/local/sbin/trellis-net (root:root 0755). The web service user may
# run EXACTLY these through sudo (/etc/sudoers.d/trellis-net, no wildcards):
#
#   trellis-net status          JSON: hotspot, Wi-Fi client, saved Wi-Fi, Ethernet, Bluetooth (no secrets)
#   trellis-net hotspot on      autoconnect yes + bring the EXISTING hotspot up (SSID/password kept)
#   trellis-net hotspot off     hotspot.sh down: autoconnect off + rejoin a saved Wi-Fi network
#   trellis-net ble on          systemctl enable --now trellis-ble
#   trellis-net ble off         systemctl disable --now trellis-ble
#
# Hotspot changes are NOT applied inline: they are scheduled ~3 s later in a detached transient
# systemd unit, so the HTTP response reaches the phone before the Wi-Fi connection drops.
#
# Safety rule (checked here and in the web API): after any change at least one way back in must
# survive a power cycle - the hotspot starting at boot (autoconnect yes) or trellis-ble enabled.
# "hotspot off" is refused while Bluetooth is disabled (or, without trellis-ble installed, when
# no client Wi-Fi network is saved); "ble off" is refused unless the hotspot starts at boot.
#
# Exit codes: 0 ok, 2 usage, 3 not set up / not installed, 4 refused by the safety rule, 1 other.
# Never prints the hotspot password or the Bluetooth PIN.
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
#   ACTION: hotspot-off | ble-off (anything else is always allowed). Flags are 1/0.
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
    esac
    return 0
}

# ---------------------------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------------------------

die() { echo "error: $*" >&2; exit "${2:-1}"; }

have() { command -v "$1" >/dev/null 2>&1; }

# (grep reads a here-string, not a pipe: with pipefail, grep -q exiting early could SIGPIPE nmcli.)
have_con() { grep -Fxq "$CON" <<<"$(nmcli -t -f NAME connection show 2>/dev/null | nm_unescape || true)"; }

con_get() { nmcli -g "$1" connection show "$2" 2>/dev/null | head -n 1 | nm_unescape || true; }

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
            --timer-property=AccuracySec=100ms /bin/bash "$self" _apply "$what" >/dev/null 2>&1; then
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

# Internal: the delayed part of "hotspot on|off" (run as root by the transient unit).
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
        *) die "unknown apply target: $1" 2 ;;
    esac
}

usage() { sed -n '2,23p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

main() {
    [ "$(id -u)" -eq 0 ] || die "run as root (sudo -n /usr/local/sbin/trellis-net ...)"
    [ $# -le 2 ] || { echo "usage: trellis-net status | hotspot on|off | ble on|off" >&2; exit 2; }
    case "${1:-} ${2:-}" in
        "status ") cmd_status ;;
        "hotspot on") cmd_hotspot_on ;;
        "hotspot off") cmd_hotspot_off ;;
        "ble on") cmd_ble on ;;
        "ble off") cmd_ble off ;;
        "_apply hotspot-on"|"_apply hotspot-off") cmd_apply "$2" ;;
        "-h "|"--help "|"help ") usage 0 ;;
        *) echo "usage: trellis-net status | hotspot on|off | ble on|off" >&2; exit 2 ;;
    esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
