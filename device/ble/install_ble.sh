#!/usr/bin/env bash
# Trellis Cam - install the BLE hotspot toggle (Raspberry Pi OS Bookworm, BlueZ + NetworkManager).
#
# Usage (from a checkout of this repo on the Pi):
#   sudo bash device/ble/install_ble.sh              # install / update; keeps an existing PIN
#   sudo bash device/ble/install_ble.sh --new-pin    # ...and generate a new random 6-digit PIN
#   sudo bash device/ble/install_ble.sh --pin 4711   # ...and set this PIN (4-16 letters/digits)
#
# What it does (idempotent - safe to re-run after `git pull`):
#   1. apt installs python3-dbus python3-gi python3-pil bluez iw rfkill (only the missing ones).
#   2. Unblocks + enables Bluetooth. No `bluetoothd --experimental` is needed: GattManager1
#      and LEAdvertisingManager1 are stable APIs in BlueZ >= 5.48 (Bookworm ships 5.66).
#   3. Copies trellis_ble.py, ble_logic.py, ble_photo.py, ble_dbus.py (+ toggle.html) to /opt/trellis-cam/ble.
#   4. Creates /etc/trellis/ble.conf (root-only, 0600) with a random 6-digit PIN if missing.
#   5. Installs + (re)starts /etc/systemd/system/trellis-ble.service.
#   6. Prints the device name and PIN.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="/opt/trellis-cam/ble"
CONF_DIR="/etc/trellis"
CONF="$CONF_DIR/ble.conf"
UNIT_DST="/etc/systemd/system/trellis-ble.service"
CAM_UNIT="/etc/systemd/system/trellis-cam.service"

ORIG_ARGS=("$@")
NEW_PIN=0
SET_PIN=""
while [ $# -gt 0 ]; do
    case "$1" in
        --new-pin) NEW_PIN=1 ;;
        --pin) SET_PIN="${2:?--pin needs a value}"; shift ;;
        -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 1 ;;
    esac
    shift
done

if [ "$(id -u)" -ne 0 ]; then
    echo "Re-running with sudo..."
    exec sudo bash "$0" "${ORIG_ARGS[@]}"
fi

if [ -n "$SET_PIN" ] && ! [[ "$SET_PIN" =~ ^[0-9A-Za-z]{4,16}$ ]]; then
    echo "error: PIN must be 4-16 letters/digits" >&2
    exit 1
fi

for f in trellis_ble.py ble_logic.py ble_photo.py ble_dbus.py trellis-ble.service; do
    [ -f "$SCRIPT_DIR/$f" ] || { echo "error: $SCRIPT_DIR/$f not found" >&2; exit 1; }
done

echo "==> Packages"
# python3-pil: shrinks the newest thumbnail for the Bluetooth photo view (already there for trellis-cam).
PKGS=(python3-dbus python3-gi python3-pil bluez iw rfkill)
MISSING=()
for p in "${PKGS[@]}"; do
    dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed" || MISSING+=("$p")
done
if [ "${#MISSING[@]}" -gt 0 ]; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q
    apt-get install -y -q --no-install-recommends "${MISSING[@]}"
else
    echo "    all present"
fi

echo "==> Bluetooth"
rfkill unblock bluetooth 2>/dev/null || true
# Raspberry Pi: the on-board radio is attached over UART by hciuart.service (pi-bluetooth).
if systemctl list-unit-files hciuart.service >/dev/null 2>&1 && systemctl cat hciuart.service >/dev/null 2>&1; then
    systemctl enable --now hciuart.service >/dev/null 2>&1 || echo "    warning: hciuart.service failed to start" >&2
fi
systemctl enable --now bluetooth.service >/dev/null
BLUEZ_VER="$(bluetoothd --version 2>/dev/null || /usr/libexec/bluetooth/bluetoothd --version 2>/dev/null || echo unknown)"
echo "    BlueZ $BLUEZ_VER (LE advertising + GATT server APIs are stable; --experimental not required)"
if command -v bluetoothctl >/dev/null; then
    if timeout 5 bluetoothctl show 2>/dev/null | grep -q "Controller"; then
        timeout 5 bluetoothctl show 2>/dev/null | grep -E "Controller|Powered|Name:" | sed 's/^/    /' || true
    else
        echo "    warning: no Bluetooth controller visible yet (check 'sudo bluetoothctl show'," >&2
        echo "             'dmesg | grep -i blue'; on a Pi make sure dtoverlay=disable-bt is NOT set)" >&2
    fi
fi

echo "==> Installing to $APP_DIR"
install -d -m 0755 "$APP_DIR"
install -m 0644 "$SCRIPT_DIR/ble_logic.py" "$SCRIPT_DIR/ble_photo.py" "$SCRIPT_DIR/ble_dbus.py" "$APP_DIR/"
install -m 0755 "$SCRIPT_DIR/trellis_ble.py" "$APP_DIR/trellis_ble.py"
[ -f "$SCRIPT_DIR/toggle.html" ] && install -m 0644 "$SCRIPT_DIR/toggle.html" "$APP_DIR/toggle.html"
rm -rf "$APP_DIR/__pycache__"
chown -R root:root "$APP_DIR"

echo "==> Config $CONF"
install -d -m 0755 "$CONF_DIR"
random_pin() {
    local n
    n="$(od -An -N4 -tu4 /dev/urandom | tr -d ' ')"
    printf '%06d' $(( n % 1000000 ))
}
if [ ! -f "$CONF" ]; then
    PIN="${SET_PIN:-$(random_pin)}"
    # Pick up the camera's config.yaml and web port from the trellis-cam unit if installed.
    TRELLIS_CONFIG=""
    WEB_PORT="80"
    if [ -f "$CAM_UNIT" ]; then
        TRELLIS_CONFIG="$(sed -n 's/^ExecStart=.*--config[ =]\([^ ]*\).*/\1/p' "$CAM_UNIT" | head -n1)"
        p="$(sed -n 's/^ExecStart=.*--port[ =]\([0-9]*\).*/\1/p' "$CAM_UNIT" | head -n1)"
        [ -n "$p" ] && WEB_PORT="$p"
    fi
    if [ "$WEB_PORT" = "80" ]; then STATUS_URL="http://127.0.0.1/api/status"; else STATUS_URL="http://127.0.0.1:$WEB_PORT/api/status"; fi
    rm -f "$CONF.tmp"
    install -m 0600 /dev/null "$CONF.tmp"
    cat >"$CONF.tmp" <<CONF
# Trellis BLE hotspot toggle (device/ble). Root-only: contains the PIN.
# Restart after editing:  sudo systemctl restart trellis-ble
[ble]
# Required in every write: "<pin>:on" / "<pin>:off" / "<pin>:toggle". 4-16 letters/digits.
pin = $PIN
# Advertised/GAP name. Empty = Trellis-<hostname> (or the hostname if it starts with "trellis").
name =
# Turn the hotspot off after this many minutes with no Wi-Fi client associated (0 = never).
auto_off_minutes = 30
# How often hotspot state / clients are polled (seconds).
poll_seconds = 15
# Wrong-PIN rate limit: after max_failures wrong PINs, refuse ALL writes for lockout_seconds,
# doubling on each further lockout up to max_lockout_seconds. A correct PIN resets it.
max_failures = 5
lockout_seconds = 60
max_lockout_seconds = 3600
# Hotspot control. If the script exists it is used (it also manages autoconnect + captive DNS
# and restores Wi-Fi client mode on "down"); otherwise: nmcli connection up|down <connection>.
hotspot_script = /opt/trellis-cam/hotspot.sh
connection = trellis-hotspot
interface = wlan0
# Camera config.yaml, passed to hotspot.sh as TRELLIS_CONFIG (only matters for the default SSID).
trellis_config = $TRELLIS_CONFIG
# Web UI status endpoint: captures, storage alert, schedule and the newest photo (its thumbnail
# is fetched from the same server for the Bluetooth photo view). Empty = off.
status_url = $STATUS_URL
# yes = require an encrypted link (phone must pair, "Just Works"). See README before enabling.
encryption = no
# Minutes a phone may read the latest photo after sending "<pin>:auth" (also ends on disconnect).
photo_session_minutes = 30
# Set the Bluetooth adapter alias (GAP device name) to the name above.
set_alias = yes
adapter = hci0
CONF
    chmod 0600 "$CONF.tmp"
    mv "$CONF.tmp" "$CONF"
    echo "    created"
else
    if [ -n "$SET_PIN" ] || [ "$NEW_PIN" = 1 ]; then
        PIN="${SET_PIN:-$(random_pin)}"
        sed -i "s/^[[:space:]]*pin[[:space:]]*=.*/pin = $PIN/" "$CONF"
        echo "    PIN changed"
    else
        echo "    exists, left unchanged"
    fi
    chmod 0600 "$CONF"
fi
chown root:root "$CONF"
PIN="$(sed -n 's/^[[:space:]]*pin[[:space:]]*=[[:space:]]*\([0-9A-Za-z]*\).*/\1/p' "$CONF" | head -n1)"

/usr/bin/python3 "$APP_DIR/trellis_ble.py" --config "$CONF" --check-config | sed 's/^/    /'

echo "==> systemd unit $UNIT_DST"
install -m 0644 "$SCRIPT_DIR/trellis-ble.service" "$UNIT_DST.tmp"
mv "$UNIT_DST.tmp" "$UNIT_DST"
systemctl daemon-reload
systemctl enable trellis-ble.service >/dev/null
systemctl restart trellis-ble.service
sleep 2
STATE="$(systemctl is-active trellis-ble.service || true)"

NAME="$(sed -n 's/^[[:space:]]*name[[:space:]]*=[[:space:]]*\([^#;[:space:]]*\).*/\1/p' "$CONF" | head -n1)"
if [ -z "$NAME" ]; then
    H="$(hostname)"
    case "${H,,}" in trellis*) NAME="$H" ;; *) NAME="Trellis-$H" ;; esac
    NAME="${NAME:0:24}"
fi

echo
echo "Done. trellis-ble is: $STATE"
echo "  BLE name:  $NAME   (advertisements may show a shortened name, e.g. '${NAME:0:8}')"
echo "  PIN:       $PIN"
echo "  Write '$PIN:on' or '$PIN:off' to characteristic a5520002-27c6-44ee-8979-b973bc7a8973"
echo "  Logs:      journalctl -u trellis-ble -f"
echo "  Status:    sudo python3 $APP_DIR/trellis_ble.py --status"
echo "  New PIN:   sudo bash $SCRIPT_DIR/install_ble.sh --new-pin"
