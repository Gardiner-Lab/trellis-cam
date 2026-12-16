#!/usr/bin/env bash
# Trellis Cam - Wi-Fi hotspot (access point) via NetworkManager (Raspberry Pi OS Bookworm).
#
# The Pi broadcasts its own Wi-Fi network so a phone standing next to the camera can
# join it and open the live view / settings - no router or internet needed.
#
#   sudo ./hotspot.sh up [ssid] [password]   create/update + enable the hotspot (persistent, autoconnects on boot)
#   sudo ./hotspot.sh down                   disable the hotspot and go back to normal Wi-Fi client mode
#   sudo ./hotspot.sh status                 show state, SSID, password and address
#
# Details:
#  * NetworkManager connection "trellis-hotspot": mode AP, band bg (2.4 GHz, works with every
#    phone and the Zero 2 W), WPA2-PSK (CCMP), ipv4.method shared -> the Pi is 10.42.0.1 and
#    NetworkManager's dnsmasq hands out DHCP leases to phones.
#  * Captive portal: /etc/NetworkManager/dnsmasq-shared.d/trellis-captive.conf makes dnsmasq
#    answer EVERY DNS name with 10.42.0.1. Phones' connectivity checks (captive.apple.com,
#    connectivitycheck.gstatic.com, ...) then hit the camera web server on port 80, which
#    redirects them to the UI, so iOS/Android pop the camera page up automatically.
#  * The Pi Zero 2 W (and in practice the Pi 4/5 with NetworkManager) cannot reliably run an
#    AP and a Wi-Fi client connection at the same time on the single wlan0 radio. Hotspot mode
#    therefore REPLACES normal Wi-Fi client mode. While it is up the Pi has no internet and no
#    NTP (the web UI sets the clock from the phone instead). `down` restores client mode.
#    Ethernet (Pi 4/5) keeps working alongside the hotspot.
#  * WARNING: if you are connected over SSH via Wi-Fi, `up` / `down` will drop your session.
#
# Default SSID: Trellis-<camera_id from config.yaml, else hostname>.
# Default password: kept from the existing connection, else a random one (printed; see `status`).
# Environment: TRELLIS_CONFIG=/path/to/config.yaml, WIFI_IFACE=wlan0, HOTSPOT_COUNTRY=GB
set -euo pipefail

CON="trellis-hotspot"
IFACE="${WIFI_IFACE:-wlan0}"
ADDR="10.42.0.1"
DNSMASQ_DIR="/etc/NetworkManager/dnsmasq-shared.d"
DNSMASQ_FILE="$DNSMASQ_DIR/trellis-captive.conf"

die() { echo "error: $*" >&2; exit 1; }

need_root() {
    [ "$(id -u)" -eq 0 ] || exec sudo --preserve-env=TRELLIS_CONFIG,WIFI_IFACE,HOTSPOT_COUNTRY bash "$0" "$@"
}

have_con() { nmcli -t -f NAME connection show 2>/dev/null | grep -Fxq "$CON"; }

camera_id() {
    local user_home cfg
    user_home="$(getent passwd "${SUDO_USER:-$(id -un)}" | cut -d: -f6)"
    cfg="${TRELLIS_CONFIG:-$user_home/trellis/config.yaml}"
    if [ -f "$cfg" ]; then
        python3 - "$cfg" <<'PY' 2>/dev/null || true
import sys, yaml
c = yaml.safe_load(open(sys.argv[1])) or {}
print(c.get("camera_id") or "")
PY
    fi
}

default_ssid() {
    local id
    id="$(camera_id)"
    [ -n "$id" ] || id="$(hostname)"
    # SSIDs are max 32 bytes; keep it to safe characters.
    printf 'Trellis-%s' "$id" | tr -c 'A-Za-z0-9._-' '-' | cut -c1-32
}

random_password() {
    # 12 chars, no look-alike characters (easy to type on a phone).
    tr -dc 'abcdefghjkmnpqrstuvwxyz23456789' </dev/urandom | head -c 12 || true
}

check_country() {
    # An AP will not start (or uses a crippled channel set) without a regulatory country.
    local cc
    cc="$(iw reg get 2>/dev/null | awk '/^country/ {sub(":","",$2); print $2; exit}')" || true
    if [ -n "${HOTSPOT_COUNTRY:-}" ]; then
        if command -v raspi-config >/dev/null; then
            raspi-config nonint do_wifi_country "$HOTSPOT_COUNTRY" || true
        else
            iw reg set "$HOTSPOT_COUNTRY" || true
        fi
    elif [ -z "$cc" ] || [ "$cc" = "00" ]; then
        echo "warning: Wi-Fi country is not set (iw reg: '${cc:-none}'). If the hotspot does not" >&2
        echo "         appear, run: sudo raspi-config nonint do_wifi_country <CC>  (or HOTSPOT_COUNTRY=<CC> $0 up)" >&2
    fi
}

restart_avahi() {
    # After a Wi-Fi <-> hotspot switch avahi-daemon can see its own previous announcement on the
    # new network, report "Host name conflict, retrying with <name>-2" and publish <name>-2.local,
    # so http://<hostname>.local stops working. Restarting it re-announces the real name cleanly.
    sleep 2
    systemctl restart avahi-daemon 2>/dev/null || true
}

cmd_up() {
    local ssid="${1:-}" pass="${2:-}"
    command -v nmcli >/dev/null || die "nmcli not found (NetworkManager is required; Raspberry Pi OS Bookworm has it)"
    [ -n "$ssid" ] || ssid="$(default_ssid)"
    if [ -z "$pass" ] && have_con; then
        pass="$(nmcli -s -g 802-11-wireless-security.psk connection show "$CON" 2>/dev/null || true)"
    fi
    [ -n "$pass" ] || pass="$(random_password)"
    [ "${#pass}" -ge 8 ] && [ "${#pass}" -le 63 ] || die "WPA2 password must be 8-63 characters"

    rfkill unblock wifi 2>/dev/null || true
    check_country

    if ! have_con; then
        nmcli connection add type wifi ifname "$IFACE" con-name "$CON" ssid "$ssid" >/dev/null
    fi
    # (Re)apply all settings every time so the script is idempotent.
    nmcli connection modify "$CON" \
        connection.interface-name "$IFACE" \
        connection.autoconnect yes \
        connection.autoconnect-priority 100 \
        802-11-wireless.ssid "$ssid" \
        802-11-wireless.mode ap \
        802-11-wireless.band bg \
        802-11-wireless.channel 6 \
        802-11-wireless.powersave 2 \
        802-11-wireless-security.key-mgmt wpa-psk \
        802-11-wireless-security.proto rsn \
        802-11-wireless-security.pairwise ccmp \
        802-11-wireless-security.group ccmp \
        802-11-wireless-security.pmf disable \
        802-11-wireless-security.psk "$pass" \
        ipv4.method shared \
        ipv4.addresses "$ADDR/24" \
        ipv6.method disabled

    # Captive portal DNS: every name -> the Pi.
    mkdir -p "$DNSMASQ_DIR"
    cat >"$DNSMASQ_FILE" <<EOF
# Installed by trellis-cam hotspot.sh: resolve every DNS name to the Pi so that phones'
# captive-portal checks reach the camera web UI (http://$ADDR/).
address=/#/$ADDR
EOF

    echo "Starting hotspot '$ssid' on $IFACE (Wi-Fi client connections will be dropped)..."
    nmcli connection down "$CON" >/dev/null 2>&1 || true   # restart so dnsmasq picks up config
    nmcli connection up "$CON" >/dev/null
    restart_avahi
    echo
    echo "Hotspot is UP (and will start automatically on boot)."
    echo "  Wi-Fi network: $ssid"
    echo "  Password:      $pass"
    echo "  Camera UI:     http://$ADDR/   (phones should open it automatically after joining)"
}

cmd_down() {
    command -v nmcli >/dev/null || die "nmcli not found"
    if have_con; then
        nmcli connection modify "$CON" connection.autoconnect no
        nmcli connection down "$CON" >/dev/null 2>&1 || true
    fi
    rm -f "$DNSMASQ_FILE"
    # Reconnect to a known Wi-Fi network (client mode). Bring a client connection up by name:
    # "nmcli device connect" re-activates the most recently used connection - the hotspot
    # itself - even with autoconnect off, so the hotspot came straight back.
    nmcli device wifi rescan ifname "$IFACE" >/dev/null 2>&1 || true
    sleep 2
    local name type ac joined=""
    while IFS=: read -r name type ac; do
        [ "$type" = "802-11-wireless" ] && [ "$name" != "$CON" ] && [ "$ac" = "yes" ] || continue
        [ "$(nmcli -g 802-11-wireless.mode connection show "$name" 2>/dev/null)" = "ap" ] && continue
        if nmcli connection up "$name" ifname "$IFACE" >/dev/null 2>&1; then
            joined="$name"
            break
        fi
    done < <(nmcli -t -f NAME,TYPE,AUTOCONNECT connection show 2>/dev/null)
    if [ -z "$joined" ]; then
        echo "No known Wi-Fi network joined yet; NetworkManager keeps trying (autoconnect)."
    fi
    restart_avahi
    echo "Hotspot is DOWN (autoconnect disabled). Wi-Fi client mode restored:"
    nmcli -t -f DEVICE,STATE,CONNECTION device status | grep "^$IFACE:" || true
}

cmd_status() {
    command -v nmcli >/dev/null || die "nmcli not found"
    if ! have_con; then
        echo "Hotspot connection '$CON' is not configured. Run: sudo $0 up"
        return 0
    fi
    local active="no"
    nmcli -t -f NAME connection show --active | grep -Fxq "$CON" && active="yes"
    echo "Hotspot active:   $active"
    echo "Autoconnect:      $(nmcli -g connection.autoconnect connection show "$CON")"
    echo "SSID:             $(nmcli -g 802-11-wireless.ssid connection show "$CON")"
    if [ "$(id -u)" -eq 0 ]; then
        echo "Password:         $(nmcli -s -g 802-11-wireless-security.psk connection show "$CON")"
    else
        echo "Password:         (run with sudo to show)"
    fi
    echo "Address:          $ADDR  ->  http://$ADDR/"
    echo "Captive DNS:      $([ -f "$DNSMASQ_FILE" ] && echo enabled || echo disabled)"
    if [ "$active" = "yes" ] && [ -r /var/lib/NetworkManager/dnsmasq-"$IFACE".leases ]; then
        echo "Connected clients (DHCP leases):"
        awk '{print "  " $3 "  " $4 "  " $2}' /var/lib/NetworkManager/dnsmasq-"$IFACE".leases
    fi
}

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

main() {
    local sub="${1:-}"
    [ $# -gt 0 ] && shift
    case "$sub" in
        up) need_root up "$@"; cmd_up "$@" ;;
        down) need_root down; cmd_down ;;
        status) cmd_status ;;
        -h|--help|help|"") usage 0 ;;
        *) echo "unknown command: $sub" >&2; usage 1 ;;
    esac
}

main "$@"
