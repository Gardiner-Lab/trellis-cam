#!/usr/bin/env bash
# Trellis Cam - installer for Raspberry Pi OS Bookworm (Pi 5 / Pi Zero 2 W / Pi 4, Camera Module 3).
#
# Usage (from a checkout of this repo on the Pi):
#   sudo bash device/install.sh                     # install / update, keep current Wi-Fi
#   sudo bash device/install.sh --hotspot [--ssid NAME] [--password PASS]
#                                                  # ...and switch the Pi to its own hotspot
#   sudo bash device/install.sh --user alice          # run the service as another user
#   sudo bash device/install.sh --rtc                 # RTC: Pi 5 = charge the official rechargeable RTC
#                                                  # battery; other Pis = enable a DS3231 add-on (reboot after)
#   sudo bash device/install.sh --no-ble              # skip the Bluetooth hotspot toggle (device/ble)
#   sudo bash device/install.sh --no-usb-storage       # SD card only: no USB-stick storage
#   sudo bash device/install.sh --usb-label LABEL      # (lab option) only use sticks with this volume label
#   sudo bash device/install.sh --pots                 # optional on-device pot identification runtime
#   sudo bash device/install.sh --timelapse            # ffmpeg for the timelapse MP4s (timelapse.enabled)
#                                                  # USB-stick storage is ON by default: plug in any
#                                                  # stick (exFAT recommended, formatting optional).
#                                                  # --usb-storage is still accepted (no-op).
#
# What it does (safe to run again - every step is idempotent; re-run it after `git pull`):
#   1. apt installs python3-picamera2 python3-flask python3-yaml python3-pil (system Python,
#      no venv: picamera2/libcamera are only packaged for the system interpreter).
#   2. COPIES the package device/trellis_cam to /opt/trellis-cam/trellis_cam. We install a copy
#      rather than running from the checkout so that editing / pulling the repo can never break
#      a running experiment; re-run this script to deploy a new version.
#   3. Creates /home/<user>/trellis/config.yaml if it does not exist (never overwrites it).
#      Photos go to /home/<user>/trellis-data (on the SD card).
#   4. Installs /etc/systemd/system/trellis-cam.service: runs
#      `python3 -m trellis_cam --config <config> --port 80` as <user> (port 80 via
#      AmbientCapabilities=CAP_NET_BIND_SERVICE, needed for the phone captive-portal popup),
#      Restart=always, enabled on boot.
#   5. Installs /usr/local/sbin/trellis-set-clock (root-owned wrapper that only accepts a
#      single integer epoch, refuses when NTP is synchronised, then runs `date -s @<epoch>`,
#      `hwclock -w` if an RTC is present, and `fake-hwclock save`) and /etc/sudoers.d/trellis-cam allowing <user> to run ONLY that
#      wrapper without a password. The web UI uses it to set the clock from a phone when there
#      is no NTP (the Pi has no RTC; in hotspot mode there is no internet). A wrapper is used
#      instead of a `date -s @*` sudoers wildcard because sudoers `*` also matches extra
#      arguments (e.g. `date -s @1 -f /etc/shadow` would leak file contents).
#   6. Optionally (--hotspot) runs hotspot.sh up.
#   7. USB-stick storage (default; skipped with --no-usb-storage): apt installs exfatprogs,
#      dosfstools, e2fsprogs and ntfs-3g (fsck tools; ntfsfix); installs device/usb_storage.sh as the
#      root-owned mount helper /usr/local/sbin/trellis-usb, /etc/trellis/usb.conf (label "any", mount
#      point /media/trellis-usb, service user), trellis-usb-mount.service + the udev rule
#      /etc/udev/rules.d/99-trellis-usb.rules (mounts ANY USB stick with exFAT/FAT32/NTFS/ext4 when it
#      is plugged in; boot never waits for it), /etc/sudoers.d/trellis-usb allowing <user> to run
#      EXACTLY "trellis-usb mount" and "trellis-usb umount" (web UI "Eject USB stick").
#      config.yaml: storage.usb is on by default. An older config.yaml (before plug-and-play) is
#      upgraded once: label TRELLIS (the old default) -> any; enabled: false -> true ONLY if USB
#      storage had never been installed (then "false" was just the old default, saved by the web
#      UI); if it had been installed, an explicit enabled: false is kept. Formatting a stick is
#      optional: sudo bash device/usb_storage.sh prepare /dev/sdX
#   8. Optionally (--pots) the pot-identification runtime (trellis_cam/pots.py; switched on with
#      pots.enabled in config.yaml): apt python3-opencv (classical detector), a venv
#      /opt/trellis-cam/venv created with --system-site-packages (picamera2/libcamera stay visible)
#      with onnxruntime from pip (aarch64 wheel; numpy pinned to the apt version so picamera2's
#      compiled modules keep working), and ~/trellis/models/ for pots.onnx. The classical detector
#      (trellis_cam/pots_classical.py, a vendored copy of desktop/trellis_pots/classical.py) only
#      needs python3-opencv.
#      Once the venv exists the service runs its python (re-runs keep it; rm -rf the venv to undo).
#      Memory on a 1 GB Pi 5: ~100-200 MB for a nano-class model; pots.max_threads (default 2).
#   9. Optionally (--timelapse) apt installs ffmpeg (software libx264: the Pi 5 has no hardware H.264
#      encoder). Switch the nightly build on with timelapse.enabled in config.yaml.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="/opt/trellis-cam"
UNIT_DST="/etc/systemd/system/trellis-cam.service"
SUDOERS_DST="/etc/sudoers.d/trellis-cam"
USB_HELPER="/usr/local/sbin/trellis-usb"
USB_CONF="/etc/trellis/usb.conf"
USB_UNIT_DST="/etc/systemd/system/trellis-usb-mount.service"
USB_RULE_DST="/etc/udev/rules.d/99-trellis-usb.rules"
USB_SUDOERS_DST="/etc/sudoers.d/trellis-usb"
USB_MOUNT_POINT="/media/trellis-usb"

ORIG_ARGS=("$@")
TARGET_USER="${SUDO_USER:-}"
HOTSPOT=0
RTC=0
BLE=1
USB_STORAGE=1
POTS=0
TIMELAPSE=0
USB_LABEL=""   # empty: keep storage.usb.label from config.yaml (default "any")
SSID=""
PASSWORD=""

while [ $# -gt 0 ]; do
    case "$1" in
        --hotspot) HOTSPOT=1 ;;
        --rtc) RTC=1 ;;
        --no-ble) BLE=0 ;;
        --usb-storage) USB_STORAGE=1 ;;   # default since plug-and-play USB storage; kept for old docs
        --no-usb-storage) USB_STORAGE=0 ;;
        --pots) POTS=1 ;;
        --timelapse) TIMELAPSE=1 ;;
        --usb-label) USB_LABEL="${2:?--usb-label needs a value}"; shift ;;
        --ssid) SSID="${2:?--ssid needs a value}"; shift ;;
        --password) PASSWORD="${2:?--password needs a value}"; shift ;;
        --user) TARGET_USER="${2:?--user needs a value}"; shift ;;
        -h|--help) sed -n '2,61p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 1 ;;
    esac
    shift
done

[ -z "$USB_LABEL" ] || [ "$USB_LABEL" = any ] || [[ "$USB_LABEL" =~ ^[A-Za-z0-9_-]{1,11}$ ]] \
    || { echo "error: --usb-label must be 'any' or 1-11 letters, digits, '_' or '-'" >&2; exit 1; }

if [ "$(id -u)" -ne 0 ]; then
    echo "Re-running with sudo..."
    exec sudo bash "$0" "${ORIG_ARGS[@]}"
fi

[ -n "$TARGET_USER" ] && [ "$TARGET_USER" != "root" ] || {
    echo "error: run as your normal user via sudo (or pass --user NAME); the service must not run as root" >&2
    exit 1
}
id "$TARGET_USER" >/dev/null 2>&1 || { echo "error: no such user: $TARGET_USER" >&2; exit 1; }
USER_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
USER_GROUP="$(id -gn "$TARGET_USER")"
CONFIG="$USER_HOME/trellis/config.yaml"
DATA_DIR="$USER_HOME/trellis-data"

[ -d "$SCRIPT_DIR/trellis_cam" ] || { echo "error: $SCRIPT_DIR/trellis_cam not found" >&2; exit 1; }

echo "==> Installing packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends \
    python3-picamera2 python3-flask python3-yaml python3-pil

echo "==> Installing application to $APP_DIR"
install -d -m 0755 "$APP_DIR"
rm -rf "$APP_DIR/trellis_cam.new"
cp -r "$SCRIPT_DIR/trellis_cam" "$APP_DIR/trellis_cam.new"
find "$APP_DIR/trellis_cam.new" -name '__pycache__' -type d -prune -exec rm -rf {} +
rm -rf "$APP_DIR/trellis_cam.old"
[ -d "$APP_DIR/trellis_cam" ] && mv "$APP_DIR/trellis_cam" "$APP_DIR/trellis_cam.old"
mv "$APP_DIR/trellis_cam.new" "$APP_DIR/trellis_cam"
rm -rf "$APP_DIR/trellis_cam.old"
install -m 0755 "$SCRIPT_DIR/hotspot.sh" "$APP_DIR/hotspot.sh"
install -m 0755 "$SCRIPT_DIR/diagnose.sh" "$APP_DIR/diagnose.sh"
install -m 0755 "$SCRIPT_DIR/usb_storage.sh" "$APP_DIR/usb_storage.sh"
chown -R root:root "$APP_DIR"
chmod -R a+rX "$APP_DIR"

VENV="$APP_DIR/venv"
if [ "$POTS" = 1 ]; then
    echo "==> Pot identification runtime (optional; enable with pots.enabled in config.yaml)"
    apt-get install -y -q --no-install-recommends python3-opencv python3-venv python3-pip \
        || echo "warning: could not install python3-opencv: the classical pot detector will be unavailable" >&2
    [ -x "$VENV/bin/python3" ] || python3 -m venv --system-site-packages "$VENV"
    NUMPY_VER="$(python3 -c 'import numpy; print(numpy.__version__)' 2>/dev/null || true)"
    # Keep apt's numpy: picamera2 / simplejpeg are compiled against it (a pip numpy 2.x breaks them).
    "$VENV/bin/pip" install -q --no-cache-dir "onnxruntime>=1.16" ${NUMPY_VER:+"numpy==$NUMPY_VER"} \
        || echo "warning: onnxruntime not installed: only the classical (OpenCV) pot detector will work" >&2
    chmod -R a+rX "$VENV"
fi

if [ "$TIMELAPSE" = 1 ]; then
    echo "==> ffmpeg for timelapse videos (enable with timelapse.enabled in config.yaml)"
    apt-get install -y -q --no-install-recommends ffmpeg \
        || echo "warning: could not install ffmpeg: timelapse videos will not be built" >&2
fi

echo "==> Camera access for $TARGET_USER"
usermod -aG video "$TARGET_USER"

echo "==> Config: $CONFIG"
install -d -o "$TARGET_USER" -g "$USER_GROUP" "$USER_HOME/trellis" "$DATA_DIR"
if [ ! -f "$CONFIG" ]; then
    CAMERA_ID="$(hostname | tr -c 'A-Za-z0-9_-\n' '-')"
    cat >"$CONFIG" <<EOF
# Trellis Cam configuration. Edit here or in the web UI (http://<pi>/ or http://10.42.0.1/).
# Any key not listed uses the built-in default (see trellis_cam/config.py).
camera_id: $CAMERA_ID
data_dir: $DATA_DIR
schedule:
  enabled: true
  interval_seconds: 600
  active_hours: null
web:
  host: 0.0.0.0
  port: 80
EOF
    chown "$TARGET_USER:$USER_GROUP" "$CONFIG"
    echo "    created (camera_id: $CAMERA_ID)"
else
    echo "    exists, left unchanged"
fi
if [ "$POTS" = 1 ]; then
    install -d -o "$TARGET_USER" -g "$USER_GROUP" "$USER_HOME/trellis/models"
    echo "    pot model: copy pots.onnx to $USER_HOME/trellis/models/ (pots.model_path)"
fi

echo "==> Clock-setting helper + sudoers rule (web UI sets the clock from a phone)"
cat >/usr/local/sbin/trellis-set-clock.tmp <<'EOF'
#!/bin/sh
# Installed by trellis-cam install.sh. Usage: trellis-set-clock <unix-epoch-seconds>
# Sets the system clock, but only when NTP has not synchronised it.
set -eu
[ "$#" -eq 1 ] || { echo "usage: $0 <epoch-seconds>" >&2; exit 2; }
case "$1" in ''|*[!0-9]*) echo "epoch must be an integer" >&2; exit 2 ;; esac
[ "${#1}" -ge 10 ] && [ "${#1}" -le 11 ] || { echo "implausible epoch" >&2; exit 2; }
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || echo no)" = "yes" ]; then
    echo "clock is NTP-synchronised; not changing it" >&2; exit 3
fi
/usr/bin/date -u -s "@$1"
# Persist: write to a hardware RTC if present (DS3231 add-on / Pi 5), else fake-hwclock.
if [ -e /dev/rtc0 ] && command -v hwclock >/dev/null 2>&1; then hwclock -w -u >/dev/null 2>&1 || true; fi
if command -v fake-hwclock >/dev/null 2>&1; then fake-hwclock save force >/dev/null 2>&1 || true; fi
EOF
chown root:root /usr/local/sbin/trellis-set-clock.tmp
chmod 0755 /usr/local/sbin/trellis-set-clock.tmp
mv /usr/local/sbin/trellis-set-clock.tmp /usr/local/sbin/trellis-set-clock
SUDOERS_TMP="$(mktemp)"
cat >"$SUDOERS_TMP" <<EOF
# Installed by trellis-cam install.sh: lets the web UI set the system clock from a phone
# when the Pi is not NTP-synchronised (no RTC, no internet in hotspot mode).
$TARGET_USER ALL=(root) NOPASSWD: /usr/local/sbin/trellis-set-clock
EOF
if visudo -cqf "$SUDOERS_TMP"; then
    install -m 0440 -o root -g root "$SUDOERS_TMP" "$SUDOERS_DST"
else
    echo "warning: sudoers rule failed validation; clock setting from the UI will not work" >&2
fi
rm -f "$SUDOERS_TMP"

# storage.usb in config.yaml: one-time upgrade of a pre-plug-and-play file, --usb-label,
# --no-usb-storage. Prints the effective label. Other keys are untouched.
USB_CONF_EXISTED=0
[ -e "$USB_CONF" ] && USB_CONF_EXISTED=1
if USB_EFFECTIVE_LABEL="$(python3 - "$CONFIG" "$USB_STORAGE" "$USB_LABEL" "$USB_CONF_EXISTED" <<'USBPY'
import sys, yaml
path, want, label, conf_existed = sys.argv[1], sys.argv[2] == "1", sys.argv[3], sys.argv[4] == "1"
with open(path, encoding="utf-8") as f:
    cfg = yaml.safe_load(f) or {}
st = cfg.get("storage") if isinstance(cfg.get("storage"), dict) else None
usb = st.get("usb") if st is not None and isinstance(st.get("usb"), dict) else None
changed = False
if usb is not None and "auto_migrate" not in usb:  # written before plug-and-play USB storage
    if str(usb.get("label", "")).strip().upper() == "TRELLIS":
        usb["label"] = "any"  # the old default, never a deliberate restriction
    if usb.get("enabled") is False and not conf_existed:
        usb["enabled"] = True  # USB was never installed: "false" was only the old default
    usb["auto_migrate"] = True
    changed = True
if label or not want:
    usb = cfg.setdefault("storage", {}).setdefault("usb", {})
    if label and usb.get("label") != label:
        usb["label"], changed = label, True
    if not want and usb.get("enabled") is not False:
        usb["enabled"], changed = False, True
if changed:
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)
print(((usb or {}).get("label") or "any") if changed or usb else "any")
print("changed" if changed else "unchanged")
USBPY
)"; then
    if [ "$(sed -n 2p <<<"$USB_EFFECTIVE_LABEL")" = changed ]; then
        mv "$CONFIG.tmp" "$CONFIG"
        chown "$TARGET_USER:$USER_GROUP" "$CONFIG"
        echo "    storage.usb updated in $CONFIG"
    fi
    USB_EFFECTIVE_LABEL="$(sed -n 1p <<<"$USB_EFFECTIVE_LABEL")"
else
    rm -f "$CONFIG.tmp"
    USB_EFFECTIVE_LABEL="${USB_LABEL:-any}"
    echo "warning: could not read/update storage.usb in $CONFIG" >&2
fi
[ "$USB_EFFECTIVE_LABEL" = any ] || [[ "$USB_EFFECTIVE_LABEL" =~ ^[A-Za-z0-9_-]{1,11}$ ]] || USB_EFFECTIVE_LABEL=any

if [ "$USB_STORAGE" = 1 ]; then
    echo "==> USB-stick photo storage (any stick${USB_EFFECTIVE_LABEL:+, label $USB_EFFECTIVE_LABEL}; mounted under $USB_MOUNT_POINT/<UUID>)"
    apt-get install -y -q --no-install-recommends exfatprogs dosfstools e2fsprogs \
        || echo "warning: could not install the exFAT/FAT tools" >&2
    apt-get install -y -q --no-install-recommends ntfs-3g \
        || echo "warning: ntfs-3g (ntfsfix) not installed: NTFS sticks are mounted without a check" >&2
    install -m 0755 -o root -g root "$SCRIPT_DIR/usb_storage.sh" "$USB_HELPER.tmp"
    mv "$USB_HELPER.tmp" "$USB_HELPER"
    install -d -m 0755 /etc/trellis
    cat >"$USB_CONF.tmp" <<USBCONF
# Installed by trellis-cam install.sh; read by $USB_HELPER (root).
# LABEL=any: every USB stick is used. Keep LABEL / MOUNT_POINT equal to storage.usb.label /
# storage.usb.mount_point in $CONFIG (re-run install.sh after changing them).
LABEL=$USB_EFFECTIVE_LABEL
MOUNT_POINT=$USB_MOUNT_POINT
SVC_USER=$TARGET_USER
SVC_GROUP=$USER_GROUP
CONFIG=$CONFIG
USBCONF
    chmod 0644 "$USB_CONF.tmp"
    mv "$USB_CONF.tmp" "$USB_CONF"
    # Root-owned: the service cannot write photos onto the SD card under the mount point by mistake.
    install -d -m 0755 -o root -g root "$USB_MOUNT_POINT"
    install -m 0644 "$SCRIPT_DIR/systemd/trellis-usb-mount.service" "$USB_UNIT_DST"
    install -m 0644 "$SCRIPT_DIR/systemd/99-trellis-usb.rules" "$USB_RULE_DST.tmp"
    mv "$USB_RULE_DST.tmp" "$USB_RULE_DST"
    USB_SUDOERS_TMP="$(mktemp)"
    cat >"$USB_SUDOERS_TMP" <<USBSUDO
# Installed by trellis-cam install.sh: the web UI mounts / safely ejects the USB photo
# sticks. Exact argument lists only (no wildcards).
$TARGET_USER ALL=(root) NOPASSWD: $USB_HELPER mount, $USB_HELPER umount
USBSUDO
    if visudo -cqf "$USB_SUDOERS_TMP"; then
        install -m 0440 -o root -g root "$USB_SUDOERS_TMP" "$USB_SUDOERS_DST"
    else
        echo "warning: USB sudoers rule failed validation; Eject/Mount from the UI will not work" >&2
    fi
    rm -f "$USB_SUDOERS_TMP"
    udevadm control --reload-rules 2>/dev/null || true
    systemctl daemon-reload
    systemctl enable trellis-usb-mount.service >/dev/null
    "$USB_HELPER" mount || true   # mounts sticks that are already plugged in (exit 3 = none)
else
    echo "==> USB-stick storage disabled (--no-usb-storage): storage.usb.enabled: false"
    rm -f "$USB_RULE_DST"
    systemctl disable trellis-usb-mount.service >/dev/null 2>&1 || true
    udevadm control --reload-rules 2>/dev/null || true
fi

if [ "$RTC" = 1 ]; then
    apt-get install -y -q --no-install-recommends util-linux-extra 2>/dev/null || true  # provides hwclock on Bookworm
    BOOT_CFG=/boot/firmware/config.txt
    [ -f "$BOOT_CFG" ] || BOOT_CFG=/boot/config.txt
    MODEL="$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)"
    case "$MODEL" in
        *"Raspberry Pi 5"*)
            # Pi 5: built-in RTC (/dev/rtc0) - nothing to enable. --rtc here means the official
            # RECHARGEABLE RTC battery (ML-2020, JST plug on "BAT") is fitted: enable trickle
            # charging. Never use this with a non-rechargeable (e.g. CR2032) cell.
            echo "==> Pi 5 built-in RTC: enabling trickle charging for the rechargeable RTC battery"
            grep -q '^dtparam=rtc_bbat_vchg=' "$BOOT_CFG" || echo 'dtparam=rtc_bbat_vchg=3000000' >>"$BOOT_CFG"
            ;;
        *)
            # DS3231 RTC add-on (e.g. Adafruit PiRTC on header pins 1-6). The kernel driver
            # loads the time from the RTC at boot; trellis-set-clock writes phone-synced time back.
            echo "==> Enabling DS3231 RTC"
            grep -q '^dtparam=i2c_arm=on' "$BOOT_CFG" || echo 'dtparam=i2c_arm=on' >>"$BOOT_CFG"
            grep -q '^dtoverlay=i2c-rtc,ds3231' "$BOOT_CFG" || echo 'dtoverlay=i2c-rtc,ds3231' >>"$BOOT_CFG"
            ;;
    esac
    REBOOT_NEEDED=1
fi

echo "==> systemd unit $UNIT_DST"
sed -e "s|@USER@|$TARGET_USER|g" \
    -e "s|@CONFIG@|$CONFIG|g" \
    -e "s|@APPDIR@|$APP_DIR|g" \
    "$SCRIPT_DIR/systemd/trellis-cam.service" >"$UNIT_DST.tmp"
sed -i "s|^Group=.*|Group=$USER_GROUP|" "$UNIT_DST.tmp"
if [ -x "$VENV/bin/python3" ]; then  # --pots (now or earlier): the venv sees apt packages + onnxruntime
    sed -i "s|^ExecStart=/usr/bin/python3 |ExecStart=$VENV/bin/python3 |" "$UNIT_DST.tmp"
fi
mv "$UNIT_DST.tmp" "$UNIT_DST"
chmod 0644 "$UNIT_DST"
systemctl daemon-reload
systemctl enable trellis-cam.service >/dev/null
systemctl restart trellis-cam.service

if [ "$HOTSPOT" = 1 ]; then
    echo "==> Enabling hotspot"
    args=(up)
    [ -n "$SSID" ] && args+=("$SSID")
    [ -n "$PASSWORD" ] && { [ -n "$SSID" ] || args+=(""); args+=("$PASSWORD"); }
    SUDO_USER="$TARGET_USER" TRELLIS_CONFIG="$CONFIG" bash "$SCRIPT_DIR/hotspot.sh" "${args[@]}"
fi

if [ "$BLE" = 1 ]; then
    # Runs after trellis-cam.service is installed: it reads the --config path and port from it.
    echo "==> Bluetooth hotspot toggle"
    bash "$SCRIPT_DIR/ble/install_ble.sh"
fi

echo
echo "Done. Service status: $(systemctl is-active trellis-cam.service || true)"
echo "  Logs:      journalctl -u trellis-cam -f"
echo "  Web UI:    http://$(hostname).local/  (same network)  or  http://10.42.0.1/  (hotspot)"
echo "  Hotspot:   sudo $APP_DIR/hotspot.sh up|down|status"
echo "  Health:    sudo bash $APP_DIR/diagnose.sh   (PASS/WARN/FAIL summary + support bundle)"
if [ "$BLE" = 1 ]; then
    echo "  Bluetooth: journalctl -u trellis-ble -f   (PIN in /etc/trellis/ble.conf; new PIN: sudo bash $SCRIPT_DIR/ble/install_ble.sh --new-pin)"
fi
if [ "${REBOOT_NEEDED:-0}" = 1 ]; then
    echo "  RTC:       reboot to load the RTC driver, then check with: sudo hwclock -r"
fi
echo "  Photos:    $DATA_DIR"
if [ "$USB_STORAGE" = 1 ]; then
    echo "  USB stick: plug in any stick (exFAT recommended; formatting optional) - photos go to"
    echo "             <stick>/trellis-data/<camera_id>/ (falls back to $DATA_DIR); status: trellis-usb status"
fi
