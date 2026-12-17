#!/usr/bin/env bash
# Trellis Cam - diagnostics + support bundle (Raspberry Pi OS Bookworm, Pi 5; Pi 4 / Zero 2 W also work).
#
# Usage:
#   sudo bash diagnose.sh [--out DIR] [--no-logs] [--quick]
#
#   --out DIR   write the support bundle to DIR (default: the invoking user's home directory)
#   --no-logs   do not put journal excerpts into the bundle
#   --quick     skip slow probes (camera listing, journal scans)
#
# Prints a PASS / WARN / FAIL summary (system, camera, service, data, USB stick storage, time,
# network, Bluetooth, install) and writes trellis-diag-<hostname>-<UTC timestamp>.tar.gz containing the summary,
# raw command outputs, journal excerpts and the relevant config files. Secrets (Wi-Fi PSKs,
# the BLE PIN, password/pin/secret/token values) are redacted; /etc/trellis/ble.conf is never
# copied. Read-only: it never stops, restarts or reconfigures anything (the USB stick check writes,
# fsyncs and deletes one small temp file on the stick).
# Runs without root too, with reduced information (the skipped checks are listed at the end).
# Exit code: 0 if nothing FAILed, 1 otherwise.
set -uo pipefail

DIAG_VERSION="1"
APP_DIR="/opt/trellis-cam"
SERVICE="trellis-cam.service"
BLE_SERVICE="trellis-ble.service"
BLE_CONF="/etc/trellis/ble.conf"
UNIT_FILE="/etc/systemd/system/trellis-cam.service"
CLOCK_HELPER="/usr/local/sbin/trellis-set-clock"
SUDOERS_FILE="/etc/sudoers.d/trellis-cam"
NET_HELPER="/usr/local/sbin/trellis-net"
NET_SUDOERS="/etc/sudoers.d/trellis-net"
HOTSPOT_CON="trellis-hotspot"
HOTSPOT_ADDR="10.42.0.1"
CAPTIVE_FILE="/etc/NetworkManager/dnsmasq-shared.d/trellis-captive.conf"
WIFI_IFACE="${WIFI_IFACE:-wlan0}"
PROBE_TIMEOUT=10

# ---------------------------------------------------------------------------------------------
# Pure helpers (sourced and tested by tests/test_diagnose.py)
# ---------------------------------------------------------------------------------------------

# redact: stdin -> stdout with secret values replaced by <REDACTED>.
#  1. A line whose key (optionally dotted/prefixed, e.g. 802-11-wireless-security.psk, wpa_psk,
#     wifi_password, "pin") names a secret: everything after ':' or '=' is replaced.
#  2. The same key=value / key: value anywhere inside a line (journal lines, "Password: x" printed
#     by hotspot.sh): the next token is replaced.
#  3. JSON "key": "value" pairs.
# Keys: psk, password, passwd, passphrase, pass, pin, pincode, secret, token, api_key, private_key,
# wep-key0..3, client_secret, ... (any key ending in one of those after '.', '_' or '-').
# "psk-flags" and similar (secret word followed by more key characters) are NOT redacted.
redact() {
    local words='psk|password|passwd|passphrase|pass|pin|pincode|secret|token|api[_-]?key|private[_-]?key|wep-key[0-9]'
    sed -E \
        -e "s/^([[:space:]]*(-[[:space:]]+)?[\"']?([A-Za-z0-9_.-]*[._-])?(${words})[\"']?[[:space:]]*[:=][[:space:]]*)[^[:space:]].*$/\\1<REDACTED>/I" \
        -e "s/(^|[^A-Za-z0-9_.-])(([A-Za-z0-9_.-]*[._-])?(${words})[[:space:]]*[:=][[:space:]]*)(\"[^\"]*\"|'[^']*'|[^[:space:]\"',;]+)/\\1\\2<REDACTED>/gI" \
        -e "s/(\"([A-Za-z0-9_.-]*[._-])?(${words})\"[[:space:]]*:[[:space:]]*)(\"[^\"]*\"|[0-9]+)/\\1\"<REDACTED>\"/gI" \
        -e 's/<REDACTED>(<REDACTED>)+/<REDACTED>/g'
}

# decode_throttled VALUE: decode `vcgencmd get_throttled` (e.g. 0x50005) into space-separated
# flag names, or "ok" when no bit is set. Bits: 0 under-voltage now, 1 ARM freq capped now,
# 2 throttled now, 3 soft temp limit now, 16-19 the same "has occurred since boot".
# estimate_days_left FREE_MB BYTES_TODAY SECS_SINCE_MIDNIGHT [MIN_FREE_MB]
#   -> "<days> <mb_per_day>" at today's rate of disk use (today's folder extrapolated to 24 h;
#   at least 1 h of the day is assumed). Prints nothing if nothing was written today or an
#   argument is not a non-negative integer. Rough: a partly dark / active-hours day differs.
estimate_days_left() {
    local free="$1" bytes="$2" secs="$3" minfree="${4:-0}"
    [[ "$free" =~ ^[0-9]+$ && "$bytes" =~ ^[0-9]+$ && "$secs" =~ ^[0-9]+$ && "$minfree" =~ ^[0-9]+$ ]] || return 0
    [ "$bytes" -gt 0 ] || return 0
    [ "$secs" -lt 3600 ] && secs=3600
    awk -v f="$free" -v b="$bytes" -v s="$secs" -v m="$minfree" 'BEGIN {
        d = b / 1048576 * 86400 / s; u = f - m; if (u < 0) u = 0
        printf "%d %.0f\n", u / d, d }'
}

# usb_current_limit_ma PSU_MAX_MA USB_MAX_CURRENT_ENABLE -> total current the Pi 5 USB ports may
# draw: 1600 if the supply negotiated >= 5000 mA (official 27 W USB-C PSU) or config.txt has
# usb_max_current_enable=1, otherwise 600. Empty/unknown PSU value counts as "not 5 A".
# avahi_published_name: avahi-daemon journal (stdin) -> the .local name it published last.
#   "Server startup complete. Host name is Trellis-CAM1.local. Local service cookie is 1." -> Trellis-CAM1.local
#   "Host name conflict, retrying with Trellis-CAM1-2"                                    -> Trellis-CAM1-2.local
avahi_published_name() {
    sed -n -e 's/.*Host name conflict, retrying with \([^ ]*\).*/\1.local/p' \
        -e 's/.*Host name is \([^ ]*\)\.\( .*\)\{0,1\}$/\1/p' | tail -n 1
}

# avahi_name_matches HOSTNAME PUBLISHED: true if PUBLISHED is HOSTNAME.local (case-insensitive).
avahi_name_matches() {
    [ -n "$2" ] && [ "$(printf '%s' "$1.local" | tr 'A-Z' 'a-z')" = "$(printf '%s' "$2" | tr 'A-Z' 'a-z')" ]
}

usb_current_limit_ma() {
    local psu="${1:-}" force="${2:-0}"
    if [ "$force" = 1 ]; then echo 1600; return 0; fi
    if [[ "$psu" =~ ^[0-9]+$ ]] && [ "$psu" -ge 5000 ]; then echo 1600; else echo 600; fi
}

decode_throttled() {
    local raw="${1#throttled=}" v flags=()
    [[ "$raw" =~ ^(0x[0-9a-fA-F]+|[0-9]+)$ ]] || { echo "unknown"; return 1; }
    v=$((raw))
    (( v & 0x1 ))     && flags+=("undervoltage-now")
    (( v & 0x2 ))     && flags+=("freq-capped-now")
    (( v & 0x4 ))     && flags+=("throttled-now")
    (( v & 0x8 ))     && flags+=("temp-limit-now")
    (( v & 0x10000 )) && flags+=("undervoltage-occurred")
    (( v & 0x20000 )) && flags+=("freq-capped-occurred")
    (( v & 0x40000 )) && flags+=("throttled-occurred")
    (( v & 0x80000 )) && flags+=("temp-limit-occurred")
    if [ "${#flags[@]}" -eq 0 ]; then echo "ok"; else echo "${flags[*]}"; fi
}

# ---------------------------------------------------------------------------------------------
# Output / probe helpers
# ---------------------------------------------------------------------------------------------

N_FAIL=0
N_WARN=0
SKIPPED=()
C_PASS="" C_WARN="" C_FAIL="" C_INFO="" C_BOLD="" C_OFF=""

setup_colours() {
    if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
        C_PASS=$'\e[32m' C_WARN=$'\e[33m' C_FAIL=$'\e[31m' C_INFO=$'\e[36m' C_BOLD=$'\e[1m' C_OFF=$'\e[0m'
    fi
}

have() { command -v "$1" >/dev/null 2>&1; }

# is_bcm2712: true on a Pi 5 (BCM2712). Its camera front end (rp1-cfe) and ISP (pisp_be) sit
# behind the IOMMU, so camera buffers don't come from CMA and a small CMA pool is normal there.
DT_COMPATIBLE="${DT_COMPATIBLE:-/proc/device-tree/compatible}"
is_bcm2712() { tr '\0' '\n' <"$DT_COMPATIBLE" 2>/dev/null | grep -q '^brcm,bcm2712'; }

# camera_error_lines: filter dmesg (stdin) down to camera lines that look like real errors.
# Excludes the normal Pi 5 boot lines "rp1-cfe ...: bcm2712_iommu_probe_device: MMU ..."
# (they match "probe" but report a successful IOMMU attach).
camera_error_lines() {
    grep -iE 'imx708|unicam|rp1-cfe|rp1_cfe|bcm2835-isp|pisp|camera|csi' \
        | grep -iE 'error|fail|timeout|timed out|probe' \
        | grep -viE 'probe.*success|iommu_probe_device' \
        | tail -n 5
    return 0
}

# out TEXT: terminal + summary.txt (plain)
out() {
    printf '%s\n' "$*"
    [ -n "${SUMMARY:-}" ] && printf '%s\n' "$*" >>"$SUMMARY"
    return 0
}

section() {
    printf '\n%s== %s ==%s\n' "$C_BOLD" "$1" "$C_OFF"
    [ -n "${SUMMARY:-}" ] && printf '\n== %s ==\n' "$1" >>"$SUMMARY"
    return 0
}

# report LEVEL LABEL DETAIL [HINT]   LEVEL = PASS | WARN | FAIL | INFO | SKIP
report() {
    local level="$1" label="$2" detail="${3:-}" hint="${4:-}" colour
    case "$level" in
        PASS) colour="$C_PASS" ;;
        WARN) colour="$C_WARN"; N_WARN=$((N_WARN + 1)) ;;
        FAIL) colour="$C_FAIL"; N_FAIL=$((N_FAIL + 1)) ;;
        *)    colour="$C_INFO" ;;
    esac
    printf '  %s[%s]%s %s: %s\n' "$colour" "$level" "$C_OFF" "$label" "$detail"
    [ -n "${SUMMARY:-}" ] && printf '  [%s] %s: %s\n' "$level" "$label" "$detail" >>"$SUMMARY"
    if [ -n "$hint" ] && { [ "$level" = WARN ] || [ "$level" = FAIL ] || [ "$level" = SKIP ]; }; then
        out "         -> $hint"
    fi
    return 0
}

# skip_note TEXT: remember something that was not checked (listed at the end)
skip_note() { SKIPPED+=("$1"); }

is_root() { [ "$(id -u)" -eq 0 ]; }

# probe CMD...: run with a time limit, stdout+stderr merged; returns the command's status
probe() { timeout "$PROBE_TIMEOUT" "$@" 2>&1; }

# probe_q CMD...: like probe, but stderr is dropped (for reading a single value)
probe_q() { timeout "$PROBE_TIMEOUT" "$@" 2>/dev/null; }

# can_read_journal: root, or member of adm / systemd-journal (otherwise journalctl silently
# shows only the user's own entries)
can_read_journal() { is_root || id -nG 2>/dev/null | grep -qwE 'adm|systemd-journal'; }

# save_raw NAME: redacted stdin -> raw/NAME.txt in the bundle
save_raw() {
    [ -n "${STAGE:-}" ] || { cat >/dev/null; return 0; }
    mkdir -p "$STAGE/raw"
    redact >"$STAGE/raw/$1.txt"
}

# capture NAME CMD...: probe CMD, store "$ CMD" + output in raw/NAME.txt, print output
capture() {
    local name="$1" output rc
    shift
    output="$(probe "$@")"
    rc=$?
    { printf '$ %s\n' "$*"; printf '%s\n' "$output"; printf '[exit %s]\n' "$rc"; } | save_raw "$name"
    printf '%s' "$output"
    return "$rc"
}

# copy_file SRC DEST_NAME [tail_lines]: redacted copy (or tail) into files/
copy_file() {
    local src="$1" dst="$STAGE/files/$2" lines="${3:-}"
    [ -n "${STAGE:-}" ] || return 0
    mkdir -p "$STAGE/files"
    if [ ! -e "$src" ]; then echo "(missing: $src)" >"$dst"; return 1; fi
    if [ ! -r "$src" ]; then echo "(not readable without root: $src)" >"$dst"; return 1; fi
    if [ -n "$lines" ]; then
        { head -n 1 "$src"; tail -n "$lines" "$src" | tail -n +2; } | redact >"$dst"
    else
        redact <"$src" >"$dst"
    fi
}

# unit_prop UNIT PROPERTY: systemctl show value ("" if unknown)
unit_prop() { probe_q systemctl show -p "$2" --value "$1" | head -n 1; }

unit_installed() {
    local st
    st="$(unit_prop "$1" LoadState)"
    [ "$st" = "loaded" ]
}

# journal_errors UNIT: last 20 error-looking lines from the unit's last 500 journal lines
journal_errors() {
    probe_q journalctl -u "$1" -n 500 --no-pager -o short-iso \
        | grep -Ei 'error|traceback|exception|failed|critical|denied' \
        | grep -v -- '-- No entries --' | tail -n 20
}

# http_get URL: body on stdout (curl, else python3 urllib)
http_get() {
    if have curl; then
        curl -fsS -m "$PROBE_TIMEOUT" "$1" 2>/dev/null
    elif have python3; then
        timeout "$PROBE_TIMEOUT" python3 -c 'import sys, urllib.request
sys.stdout.write(urllib.request.urlopen(sys.argv[1], timeout=8).read().decode("utf-8", "replace"))' "$1" 2>/dev/null
    else
        return 127
    fi
}

human_age() {
    local s="${1%.*}"
    [[ "$s" =~ ^-?[0-9]+$ ]] || { echo "?"; return; }
    if [ "$s" -lt 0 ]; then echo "${s}s (in the future!)"
    elif [ "$s" -lt 120 ]; then echo "${s}s"
    elif [ "$s" -lt 7200 ]; then echo "$((s / 60)) min"
    elif [ "$s" -lt 172800 ]; then echo "$((s / 3600)) h"
    else echo "$((s / 86400)) days"
    fi
}

# ---------------------------------------------------------------------------------------------
# Context: who runs the service, where config and data live
# ---------------------------------------------------------------------------------------------

SVC_USER="" USER_HOME="" CONFIG="" DATA_DIR="" WEB_PORT=80 SVC_ACTIVE="" SVC_PID=0
CFG_INTERVAL=600 CFG_ENABLED="True" CFG_ACTIVE_HOURS="None" CFG_MIN_FREE=500 CFG_CAMERA_ID=""
CFG_RAW="False" CFG_RAW_EVERY=1 CFG_AVG_FRAMES=1
CFG_USB_ENABLED="True" CFG_USB_LABEL="any" CFG_USB_MOUNT="/media/trellis-usb" CFG_USB_FALLBACK="sd"
CFG_USB_REQUIRED="False"
USB_HELPER="/usr/local/sbin/trellis-usb"
USB_SUDOERS="/etc/sudoers.d/trellis-usb"
USB_UNIT="trellis-usb-mount.service"
declare -A API_STORAGE=()
API_VERSION="" API_OK=0

load_context() {
    local execstart
    SVC_USER="$(unit_prop "$SERVICE" User)"
    [ -n "$SVC_USER" ] || SVC_USER="${SUDO_USER:-}"
    [ -n "$SVC_USER" ] && [ "$SVC_USER" != "root" ] || SVC_USER="$(id -un)"
    USER_HOME="$(getent passwd "$SVC_USER" 2>/dev/null | cut -d: -f6)"
    [ -n "$USER_HOME" ] || USER_HOME="$HOME"

    execstart="$(unit_prop "$SERVICE" ExecStart)"
    [ -z "$execstart" ] && [ -r "$UNIT_FILE" ] && execstart="$(grep -m1 '^ExecStart=' "$UNIT_FILE")"
    CONFIG="$(sed -nE 's/.*--config[ =]([^ ;]+).*/\1/p' <<<"$execstart" | head -n 1)"
    [ -n "$CONFIG" ] || CONFIG="$USER_HOME/trellis/config.yaml"
    local port
    port="$(sed -nE 's/.*--port[ =]([0-9]+).*/\1/p' <<<"$execstart" | head -n 1)"
    [ -n "$port" ] && WEB_PORT="$port"

    DATA_DIR="$USER_HOME/trellis-data"
    if [ -r "$CONFIG" ] && have python3; then
        local k v
        while IFS='=' read -r k v; do
            v="${v%$'\r'}"
            case "$k" in
                data_dir) [ -n "$v" ] && DATA_DIR="$v" ;;
                interval) [[ "$v" =~ ^[0-9]+$ ]] && CFG_INTERVAL="$v" ;;
                enabled) CFG_ENABLED="$v" ;;
                active_hours) CFG_ACTIVE_HOURS="$v" ;;
                min_free_mb) [[ "$v" =~ ^[0-9]+$ ]] && CFG_MIN_FREE="$v" ;;
                camera_id) CFG_CAMERA_ID="$v" ;;
                raw_enabled) CFG_RAW="$v" ;;
                raw_every_n) [[ "$v" =~ ^[0-9]+$ ]] && CFG_RAW_EVERY="$v" ;;
                avg_frames) [[ "$v" =~ ^[0-9]+$ ]] && CFG_AVG_FRAMES="$v" ;;
                usb_enabled) CFG_USB_ENABLED="$v" ;;
                usb_label) [[ "$v" == any || "$v" =~ ^[A-Za-z0-9_-]{1,11}$ ]] && CFG_USB_LABEL="$v" ;;
                usb_mount) [[ "$v" =~ ^/[A-Za-z0-9._/-]+$ ]] && CFG_USB_MOUNT="$v" ;;
                usb_fallback) CFG_USB_FALLBACK="$v" ;;
                usb_required) CFG_USB_REQUIRED="$v" ;;
            esac
        done < <(timeout "$PROBE_TIMEOUT" python3 - "$CONFIG" "$USER_HOME" <<'PY' 2>/dev/null
import sys
try:
    import yaml
    c = yaml.safe_load(open(sys.argv[1], encoding="utf-8")) or {}
except Exception:
    sys.exit(0)
home = sys.argv[2]
def g(*keys, default=None):
    d = c
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d
dd = str(g("data_dir", default="~/trellis-data"))
if dd == "~" or dd.startswith("~/"):
    dd = home + dd[1:]          # expand for the service user, not root
def clean(v):
    return str(v).replace("\n", " ")
print("data_dir=" + clean(dd))
print("interval=" + clean(int(g("schedule", "interval_seconds", default=600))))
print("enabled=" + clean(g("schedule", "enabled", default=True)))
print("active_hours=" + clean(g("schedule", "active_hours", default=None)))
print("min_free_mb=" + clean(int(g("storage", "min_free_mb", default=500))))
print("camera_id=" + clean(g("camera_id", default="")))
print("raw_enabled=" + clean(bool(g("camera", "raw", "enabled", default=False))))
try:
    print("raw_every_n=" + clean(int(g("camera", "raw", "every_n", default=1))))
    print("avg_frames=" + clean(int(g("camera", "averaging", "frames", default=1))))
except (TypeError, ValueError):
    pass
print("usb_enabled=" + clean(bool(g("storage", "usb", "enabled", default=True))))
_lab = g("storage", "usb", "label", default="any")
if str(_lab).upper() == "TRELLIS" and g("storage", "usb", "auto_migrate", default=None) is None:
    _lab = "any"  # pre plug-and-play default, migrated by the service on load
print("usb_label=" + clean(_lab))
print("usb_mount=" + clean(g("storage", "usb", "mount_point", default="/media/trellis-usb")))
print("usb_fallback=" + clean(g("storage", "usb", "fallback", default="sd")))
print("usb_required=" + clean(bool(g("storage", "usb", "required", default=False))))
PY
        )
    fi

    SVC_ACTIVE="$(probe_q systemctl is-active "$SERVICE" 2>/dev/null | head -n 1)"
    SVC_PID="$(unit_prop "$SERVICE" MainPID)"
    [[ "$SVC_PID" =~ ^[0-9]+$ ]] || SVC_PID=0
}

# ---------------------------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------------------------

DMESG=""

load_dmesg() {
    if DMESG="$(probe dmesg)"; then
        printf '%s\n' "$DMESG" | tail -n 500 | save_raw dmesg-tail
    elif can_read_journal && DMESG="$(probe_q journalctl -k -b --no-pager -n 2000)" && [ -n "$DMESG" ]; then
        printf '%s\n' "$DMESG" | tail -n 500 | save_raw dmesg-tail
    else
        DMESG=""
        skip_note "kernel log (dmesg) - needs root"
    fi
}

check_system() {
    section "System"
    local model os kernel up
    model="$(tr -d '\0' 2>/dev/null </proc/device-tree/model)"
    report INFO "Model" "${model:-unknown}"

    os="$( . /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}|${VERSION_CODENAME:-}")"
    case "${os#*|}" in
        buster|bullseye|stretch)
            report WARN "OS" "${os%|*}" "Trellis targets Raspberry Pi OS Bookworm (64-bit); reflash with a current image" ;;
        *) report INFO "OS" "${os%|*}" ;;
    esac
    kernel="$(uname -r)"
    up="$(uptime -p 2>/dev/null || awk '{printf "up %d min\n", $1 / 60}' /proc/uptime 2>/dev/null)"
    report INFO "Kernel / uptime" "$kernel / $up"
    capture os-release cat /etc/os-release >/dev/null

    local mem_avail cma_total cma_free
    mem_avail="$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)"
    cma_total="$(awk '/^CmaTotal:/ {print int($2/1024)}' /proc/meminfo)"
    cma_free="$(awk '/^CmaFree:/ {print int($2/1024)}' /proc/meminfo)"
    capture meminfo cat /proc/meminfo >/dev/null
    if [ -z "$mem_avail" ]; then
        report INFO "Free RAM" "unknown"
    elif [ "$mem_avail" -lt 50 ]; then
        report WARN "Free RAM" "${mem_avail:-?} MB available" "very low memory (the Pi 5 1 GB has little to spare) - stop other programs"
    else
        report PASS "Free RAM" "${mem_avail} MB available"
    fi
    if [ -z "$cma_total" ]; then
        report INFO "CMA" "not reported in /proc/meminfo"
    elif is_bcm2712; then
        report INFO "CMA" "total ${cma_total} MB, free ${cma_free} MB (Pi 5: camera buffers use the IOMMU, not CMA; a real shortage shows as 'CMA allocation' below)"
    elif [ "$cma_total" -lt 128 ]; then
        report WARN "CMA" "total ${cma_total} MB, free ${cma_free} MB" "12 MP still buffers need ~100 MB of CMA; try dtoverlay=vc4-kms-v3d,cma-256 in /boot/firmware/config.txt"
    elif [ "${cma_free:-0}" -lt 16 ]; then
        report WARN "CMA" "total ${cma_total} MB, only ${cma_free} MB free" "camera buffer allocation may fail (heuristic: the running service holds its buffers)"
    else
        report PASS "CMA" "total ${cma_total} MB, free ${cma_free} MB"
    fi
    if [ -n "$DMESG" ] && grep -qiE 'cma_alloc.*fail|cma: .*failed' <<<"$DMESG"; then
        report WARN "CMA allocation" "kernel log shows failed CMA allocations" "increase CMA (cma-256) or lower camera.resolution"
    fi

    if have vcgencmd; then
        local thr flags temp t
        thr="$(capture vcgencmd-throttled vcgencmd get_throttled)"
        flags="$(decode_throttled "$thr")"
        case "$flags" in
            ok) report PASS "Power/throttling" "$thr (no under-voltage or throttling)" ;;
            unknown) report INFO "Power/throttling" "could not read (${thr:-no output})" ;;
            *undervoltage-now*)
                report FAIL "Power/throttling" "$thr: $flags" "under-voltage NOW: use the official 5 V supply and a short, thick USB cable" ;;
            *undervoltage-occurred*)
                report WARN "Power/throttling" "$thr: $flags" "under-voltage happened since boot: power supply or cable is marginal (SD corruption risk)" ;;
            *)
                report WARN "Power/throttling" "$thr: $flags" "CPU throttled / temperature limit hit: improve cooling or ventilation" ;;
        esac
        temp="$(capture vcgencmd-temp vcgencmd measure_temp)"
        t="$(sed -nE "s/^temp=([0-9]+)(\.[0-9]+)?'C.*/\1/p" <<<"$temp")"
        if [ -z "$t" ]; then report INFO "SoC temperature" "${temp:-unknown}"
        elif [ "$t" -ge 80 ]; then report FAIL "SoC temperature" "${temp#temp=}" "overheating: add a heatsink / airflow, keep out of direct sun"
        elif [ "$t" -ge 70 ]; then report WARN "SoC temperature" "${temp#temp=}" "running hot: add a heatsink or ventilation"
        else report PASS "SoC temperature" "${temp#temp=}"
        fi
    else
        report SKIP "Power/temperature" "vcgencmd not available"
    fi

    # Disk space on the data directory (or its nearest existing parent)
    local d="$DATA_DIR" free
    while [ ! -d "$d" ] && [ "$d" != "/" ]; do d="$(dirname "$d")"; done
    capture df df -h >/dev/null
    free="$(df -Pm "$d" 2>/dev/null | awk 'NR==2 {print $4}')"
    if ! [[ "$free" =~ ^[0-9]+$ ]]; then
        report INFO "Disk free" "could not determine for $d"
    elif [ "$free" -lt "$CFG_MIN_FREE" ]; then
        report WARN "Disk free" "${free} MB on $d (below storage.min_free_mb=${CFG_MIN_FREE}: captures are being SKIPPED)" "copy photos off and delete old day folders"
    elif [ "$free" -lt $((CFG_MIN_FREE * 3)) ]; then
        report WARN "Disk free" "${free} MB on $d (min_free_mb=${CFG_MIN_FREE})" "running low: copy photos off soon"
    else
        report PASS "Disk free" "${free} MB on $d (min_free_mb=${CFG_MIN_FREE})"
    fi

    # Read-only remount (the kernel remounts on SD card errors)
    local ro_mounts
    capture mounts cat /proc/mounts >/dev/null
    ro_mounts="$(awk '($2=="/" || $2=="/boot/firmware" || $2=="/home") && ($4 ~ /(^|,)ro(,|$)/) {print $2}' /proc/mounts | tr '\n' ' ')"
    if [ -d "$d" ] && [ -z "$ro_mounts" ]; then
        local m
        m="$(df -P "$d" 2>/dev/null | awk 'NR==2 {print $6}')"
        [ -n "$m" ] && ro_mounts="$(awk -v m="$m" '$2==m && $4 ~ /(^|,)ro(,|$)/ {print $2}' /proc/mounts)"
    fi
    if [ -n "$ro_mounts" ]; then
        report FAIL "Filesystem" "mounted READ-ONLY: $ro_mounts" "the SD card had errors; back up the data, then reboot (fsck runs at boot) or replace the card"
    else
        report PASS "Filesystem" "root and data filesystems are read-write"
    fi

    if [ -n "$DMESG" ]; then
        local fs_err
        fs_err="$(grep -iE 'EXT4-fs (error|warning)|remounting filesystem read-only|I/O error|mmc[0-9]+: .*(error|timeout|timed out)|FAT-fs .*error|blk_update_request|Buffer I/O error' <<<"$DMESG" | tail -n 5)"
        if [ -n "$fs_err" ]; then
            report WARN "Storage errors (dmesg)" "$(wc -l <<<"$fs_err") recent line(s)" "possible SD card failure; back up data and consider a new card (A1/A2, endurance)"
            sed 's/^/           /' <<<"$fs_err" | redact | while IFS= read -r l; do out "$l"; done
        else
            report PASS "Storage errors (dmesg)" "none"
        fi
    else
        report SKIP "Storage errors (dmesg)" "kernel log not readable" "run with sudo"
    fi
}

check_camera() {
    section "Camera"
    local holds=0 others=""
    # Who has the camera open? (/proc/<pid>/fd links to /dev/media* or /dev/video*; root only)
    if is_root; then
        local p link comm
        for p in /proc/[0-9]*; do
            for link in "$p"/fd/*; do
                case "$(readlink "$link" 2>/dev/null)" in
                    /dev/media*|/dev/video*|/dev/dma_heap/*)
                        if [ "${p#/proc/}" = "$SVC_PID" ]; then holds=1
                        else comm="$(cat "$p/comm" 2>/dev/null)"; others="$others ${comm:-?}(${p#/proc/})"
                        fi
                        break ;;
                esac
            done
        done
        # dedupe + ignore kernel/daemons that keep the device nodes open harmlessly
        others="$(tr ' ' '\n' <<<"$others" | grep -vE '^(|pipewire.*|wireplumber.*|systemd-udevd.*)$' | sort -u | tr '\n' ' ')"
        if [ "$holds" = 1 ]; then
            report PASS "Camera owner" "trellis-cam (pid $SVC_PID) holds the camera - expected while it runs"
        elif [ "$SVC_ACTIVE" = "active" ]; then
            report WARN "Camera owner" "trellis-cam is running but does not hold a camera device" "it may be in mock mode or failed to open the camera: see the Service section / journal"
        fi
        if [ -n "${others// /}" ]; then
            report WARN "Other camera users" "$others" "another program (rpicam-*, a Python script) may block the camera; stop it"
        fi
    else
        skip_note "which process holds the camera - needs root"
    fi

    if [ "$QUICK" = 1 ]; then
        report SKIP "Camera detection" "skipped (--quick)"
    else
        local lister="" listing
        if have rpicam-hello; then lister=rpicam-hello; elif have libcamera-hello; then lister=libcamera-hello; fi
        if [ -z "$lister" ]; then
            report WARN "Camera detection" "rpicam-hello / libcamera-hello not installed" "sudo apt install rpicam-apps (optional; only used for diagnostics)"
        else
            listing="$(capture camera-list "$lister" --list-cameras)"
            if grep -qi 'imx708' <<<"$listing"; then
                report PASS "Camera detection" "$(grep -m1 -i 'imx708' <<<"$listing" | sed 's/^[[:space:]]*//')"
            elif grep -qE '^[[:space:]]*[0-9]+ : ' <<<"$listing"; then
                report WARN "Camera detection" "$(grep -m1 -E '^[[:space:]]*[0-9]+ : ' <<<"$listing" | sed 's/^[[:space:]]*//')" "not a Camera Module 3 (imx708); autofocus/resolution settings assume one"
            elif [ "$SVC_ACTIVE" = "active" ]; then
                report INFO "Camera detection" "no camera listed, but trellis-cam is running and holds it (busy is expected; not stopping the service)"
            else
                report FAIL "Camera detection" "no camera found" "power off, reseat the ribbon cable at both ends (Pi 5: contacts away from the latch flap, toward the Ethernet jack; camera: contacts toward the camera PCB), check camera_auto_detect=1 in config.txt"
            fi
        fi
    fi

    if [ -n "$DMESG" ]; then
        local cam_err
        cam_err="$(camera_error_lines <<<"$DMESG")"
        if [ -n "$cam_err" ]; then
            report WARN "Camera kernel messages" "$(wc -l <<<"$cam_err") error line(s)" "usually a loose / damaged / over-creased ribbon cable, or a cable without the 22-pin Pi 5 end (use the Standard-Mini cable)"
            sed 's/^/           /' <<<"$cam_err" | redact | while IFS= read -r l; do out "$l"; done
        else
            report PASS "Camera kernel messages" "no camera errors"
        fi
    fi
}

check_service() {
    section "Service ($SERVICE)"
    if ! unit_installed "$SERVICE"; then
        report FAIL "Installed" "not installed" "run: sudo bash device/install.sh"
        return
    fi
    local enabled restarts since
    enabled="$(probe_q systemctl is-enabled "$SERVICE" 2>/dev/null | head -n 1)"
    restarts="$(unit_prop "$SERVICE" NRestarts)"
    since="$(unit_prop "$SERVICE" ActiveEnterTimestamp)"
    capture systemctl-status-trellis-cam systemctl status --no-pager -l "$SERVICE" >/dev/null
    capture unit-trellis-cam systemctl cat "$SERVICE" >/dev/null

    if [ "$SVC_ACTIVE" = "active" ]; then
        report PASS "Active" "active since ${since:-?} (user $SVC_USER, config $CONFIG)"
    else
        report FAIL "Active" "${SVC_ACTIVE:-unknown}" "see: journalctl -u trellis-cam -n 50"
    fi
    if [ "$enabled" = "enabled" ]; then report PASS "Enabled on boot" "$enabled"
    else report WARN "Enabled on boot" "${enabled:-unknown}" "sudo systemctl enable trellis-cam"
    fi
    if [[ "$restarts" =~ ^[0-9]+$ ]] && [ "$restarts" -gt 0 ]; then
        report WARN "Restarts" "$restarts automatic restart(s) since it was started" "the service crashed; look at the journal errors below"
    else
        report PASS "Restarts" "${restarts:-0}"
    fi

    if [ "$QUICK" = 1 ]; then
        report SKIP "Journal errors" "skipped (--quick)"
    elif ! can_read_journal; then
        report SKIP "Journal errors" "journal not readable as $(id -un)" "run with sudo"
        skip_note "journal error scan - needs root (or the adm group)"
    else
        local errs
        errs="$(journal_errors "$SERVICE" | redact)"
        if [ -n "$errs" ]; then
            report WARN "Journal errors" "$(wc -l <<<"$errs") recent error line(s) (last 20)" "full log: journalctl -u trellis-cam -n 200"
            sed 's/^/           /' <<<"$errs" | while IFS= read -r l; do out "$l"; done
        else
            report PASS "Journal errors" "none in the last 500 lines"
        fi
    fi

    check_api
}

check_api() {
    local url="http://127.0.0.1:${WEB_PORT}/api/status" body parsed
    body="$(http_get "$url")"
    if [ -z "$body" ]; then
        if [ "$SVC_ACTIVE" = "active" ]; then
            report FAIL "Web API" "no response from $url" "the service runs but the web server is not answering; check the journal"
        else
            report FAIL "Web API" "no response from $url (service not running)"
        fi
        return
    fi
    printf '%s\n' "$body" | save_raw api-status
    if ! have python3; then
        report INFO "Web API" "responded (python3 missing, cannot parse)"; return
    fi
    parsed="$(printf '%s' "$body" | timeout "$PROBE_TIMEOUT" python3 -c '
import json, sys, time
from datetime import datetime, timezone
try:
    s = json.load(sys.stdin)
except Exception as e:
    print("parse_error=%s" % e); sys.exit(0)
def iso(t):
    try:
        return datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except Exception:
        return None
def put(k, v):
    print("%s=%s" % (k, str(v).replace("\n", " ")))
now = time.time()
for k in ("version", "camera_id", "capture_count", "skipped_dark_count", "disk_free_mb",
          "time_synced", "enabled", "in_active_hours", "interval_seconds", "mock", "next_capture_utc"):
    put(k, s.get(k))
put("error", s.get("error") or "")
last = s.get("last_capture") or {}
ts = last.get("timestamp_unix") or iso(last.get("timestamp_utc") or "")
put("last_utc", last.get("timestamp_utc") or "")
put("last_age", int(now - ts) if ts else "")
light = s.get("last_light") or {}
put("light", "brightness %s, lux %s at %s" % (light.get("brightness"), light.get("lux"), light.get("timestamp_utc")) if light else "")
skip = s.get("last_skip") or {}
st = iso(skip.get("timestamp_utc") or "")
put("skip_age", int(now - st) if st else "")
put("skip_reason", skip.get("reason") or "")
sto = s.get("storage") or {}
usb = sto.get("usb") or {}
sd = sto.get("sd") or {}
put("sto_active", sto.get("active") or "")
put("sto_warning", sto.get("warning") or "")
put("sto_raw_warning", sto.get("raw_warning") or "")
put("sto_usb_photos", usb.get("photo_count") if usb.get("photo_count") is not None else "")
put("sto_usb_days", usb.get("days_remaining") if usb.get("days_remaining") is not None else "")
put("sto_usb_reason", usb.get("reason") or "")
put("sto_usb_safe", usb.get("safe_to_remove") or "")
put("sto_sd_days", sd.get("days_remaining") if sd.get("days_remaining") is not None else "")
put("sto_sd_pending", sd.get("pending_migration") or 0)
put("sto_no_storage", sto.get("skipped_no_storage_count") or 0)
put("sto_alerts", " | ".join("%s %s: %s" % (a.get("level"), a.get("code"), a.get("message"))
                             for a in sto.get("alerts") or [] if a.get("level") in ("critical", "warning")))
put("sto_alerts_critical", sum(1 for a in sto.get("alerts") or [] if a.get("level") == "critical"))
put("sto_usb_active", usb.get("active_key") or "")
put("sto_usb_chosen", usb.get("chosen_because") or "")
' 2>&1)"
    local k v
    declare -A A=()
    while IFS='=' read -r k v; do [ -n "$k" ] && A["$k"]="${v%$'\r'}"; done <<<"$parsed"
    if [ -n "${A[parse_error]:-}" ]; then
        report FAIL "Web API" "invalid JSON from $url: ${A[parse_error]}"; return
    fi
    API_OK=1
    API_VERSION="${A[version]:-}"
    for k in "${!A[@]}"; do
        [[ "$k" == sto_* ]] && API_STORAGE["${k#sto_}"]="${A[$k]}"
    done
    report PASS "Web API" "responding on port $WEB_PORT (version ${API_VERSION:-?}, camera_id ${A[camera_id]:-?})"
    [ "${A[mock]:-}" = "True" ] && report FAIL "Mock camera" "the service is running with --mock (fake images)" "remove --mock from ExecStart / re-run install.sh"
    if [ -n "${A[error]:-}" ]; then
        report FAIL "Service error" "${A[error]}" "see the journal; for camera errors reseat the cable and restart: sudo systemctl restart trellis-cam"
    else
        report PASS "Service error" "none"
    fi
    report INFO "Captures since start" "${A[capture_count]:-?} (dark skips: ${A[skipped_dark_count]:-0})"

    local interval="${A[interval_seconds]:-$CFG_INTERVAL}" age="${A[last_age]:-}"
    [[ "$interval" =~ ^[0-9]+$ ]] || interval="$CFG_INTERVAL"
    if [ "${A[enabled]:-}" != "True" ]; then
        report INFO "Schedule" "DISABLED in config (only manual captures)"
    elif [ "${A[in_active_hours]:-True}" != "True" ]; then
        report INFO "Schedule" "outside active hours ($CFG_ACTIVE_HOURS); next ${A[next_capture_utc]:-?}"
    elif [ -z "$age" ]; then
        report WARN "Last capture" "none yet (interval ${interval}s, next ${A[next_capture_utc]:-?})" "if the service has been up longer than ${interval}s, check the journal"
    elif [ "$age" -gt $((interval * 3)) ]; then
        local skip_age="${A[skip_age]:-}"
        if [[ "$skip_age" =~ ^[0-9]+$ ]] && [ "$skip_age" -le $((interval * 3)) ]; then
            report PASS "Last capture" "${A[last_utc]} ($(human_age "$age") ago) - recent slots skipped as dark (${A[skip_reason]}), lights are off"
        else
            report WARN "Last capture" "${A[last_utc]} ($(human_age "$age") ago, interval ${interval}s)" "captures have stopped: check Service error / journal / camera"
        fi
    elif [ "$age" -lt -60 ]; then
        report WARN "Last capture" "${A[last_utc]} is in the FUTURE" "the clock jumped backwards; see the Time section"
    else
        report PASS "Last capture" "${A[last_utc]} ($(human_age "$age") ago, interval ${interval}s)"
    fi
    [ -n "${A[light]:-}" ] && report INFO "Last light reading" "${A[light]}"
    report INFO "Disk free (service)" "${A[disk_free_mb]:-?} MB; time synced: ${A[time_synced]:-?}"
}

check_data() {
    section "Data ($DATA_DIR)"
    if [ ! -d "$DATA_DIR" ]; then
        report FAIL "Data directory" "missing" "re-run install.sh, or check data_dir in $CONFIG"
        return
    fi
    if [ ! -r "$DATA_DIR" ] || [ ! -x "$DATA_DIR" ]; then
        report SKIP "Data directory" "not readable as $(id -un)" "run with sudo"
        skip_note "data folder contents - needs root or the service user"
        return
    fi
    local days jpgs newest_day newest
    days="$(find "$DATA_DIR" -mindepth 1 -maxdepth 1 -type d -name '????-??-??' 2>/dev/null | wc -l)"
    jpgs="$(timeout 60 find "$DATA_DIR" -mindepth 2 -maxdepth 2 -path "$DATA_DIR/????-??-??/*" -name '*.jpg' 2>/dev/null | wc -l)"
    report INFO "Photos" "$jpgs JPEG(s) in $days day folder(s)"
    newest_day="$(find "$DATA_DIR" -mindepth 1 -maxdepth 1 -type d -name '????-??-??' 2>/dev/null | sort | tail -n 1)"
    if [ -n "$newest_day" ]; then
        newest="$(find "$newest_day" -maxdepth 1 -name '*.jpg' 2>/dev/null | sort | tail -n 1)"
        if [ -n "$newest" ]; then
            local mt
            mt="$(stat -c %Y "$newest" 2>/dev/null || echo 0)"
            report INFO "Newest photo" "${newest#"$DATA_DIR"/} (written $(human_age $(( $(date +%s) - mt ))) ago)"
            local sidecar="${newest%.jpg}.json"
            [ -f "$sidecar" ] && copy_file "$sidecar" newest-sidecar.json
        fi
    fi

    # Gaps today (local date folder; file names carry the UTC time)
    local today="$DATA_DIR/$(date +%F)"
    if [ -d "$today" ] && have python3; then
        local gaps
        gaps="$(timeout "$PROBE_TIMEOUT" python3 - "$today" "$CFG_INTERVAL" <<'PY' 2>/dev/null
import os, re, sys
from datetime import datetime, timezone
d, interval = sys.argv[1], int(sys.argv[2])
ts = []
for n in os.listdir(d):
    m = re.search(r"_(\d{8}T\d{6})Z(_\d+)?\.jpg$", n)
    if m:
        ts.append(datetime.strptime(m.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc).timestamp())
ts.sort()
gaps = [(b - a) for a, b in zip(ts, ts[1:]) if b - a > 1.5 * interval]
print(len(ts), len(gaps), int(max(gaps)) if gaps else 0)
PY
)"
        local n g big
        read -r n g big <<<"${gaps:-0 0 0}"
        if [ "${g:-0}" -gt 0 ]; then
            report WARN "Gaps today" "$n photo(s), $g gap(s) longer than 1.5x interval (largest $(human_age "$big"))" "gaps are normal outside active_hours or when dark frames are skipped (see skipped.csv)"
        else
            report PASS "Gaps today" "$n photo(s), no gaps"
        fi
    else
        report INFO "Gaps today" "no folder for today ($(date +%F))"
    fi

    if [ -f "$DATA_DIR/captures.csv" ]; then
        report PASS "captures.csv" "present ($(($(wc -l <"$DATA_DIR/captures.csv") - 1)) rows)"
        copy_file "$DATA_DIR/captures.csv" captures-tail.csv 200
    else
        report WARN "captures.csv" "missing" "no photo has been stored yet (or the file was deleted)"
    fi
    if [ -f "$DATA_DIR/skipped.csv" ]; then
        report INFO "skipped.csv" "present ($(($(wc -l <"$DATA_DIR/skipped.csv") - 1)) dark slots skipped)"
        copy_file "$DATA_DIR/skipped.csv" skipped-tail.csv 200
    else
        report INFO "skipped.csv" "not present (no dark frames skipped)"
    fi

    local tmp="$DATA_DIR/.capture-tmp.jpg"
    if [ -e "$tmp" ] && [ $(( $(date +%s) - $(stat -c %Y "$tmp" 2>/dev/null || echo 0) )) -gt 120 ]; then
        report WARN "Leftover temp file" ".capture-tmp.jpg ($(human_age $(( $(date +%s) - $(stat -c %Y "$tmp") ))) old)" "a capture was interrupted (crash or power loss); harmless, will be overwritten"
    else
        report PASS "Leftover temp file" "none (or a capture is in progress)"
    fi
    local rtmp="$DATA_DIR/.capture-tmp.dng"
    if [ -e "$rtmp" ] && [ $(( $(date +%s) - $(stat -c %Y "$rtmp" 2>/dev/null || echo 0) )) -gt 120 ]; then
        report WARN "Leftover RAW temp file" ".capture-tmp.dng ($(( $(stat -c %s "$rtmp" 2>/dev/null || echo 0) / 1048576 )) MB)" "a RAW capture was interrupted; harmless, will be overwritten (or delete it)"
    fi

    local dup
    dup="$(find "$DATA_DIR" -mindepth 2 -maxdepth 2 -path "$DATA_DIR/????-??-??/*" -regex '.*Z_[0-9]+\.jpg' 2>/dev/null | wc -l)"
    if [ "$dup" -gt 0 ]; then
        report WARN "Duplicate timestamps" "$dup file(s) with a _2/_3... suffix" "the clock went backwards (no NTP/RTC after a reboot); timestamps around them are unreliable"
    else
        report PASS "Duplicate timestamps" "none"
    fi

    # Frame averaging / RAW (DNG) files (camera.averaging / camera.raw)
    [ "${CFG_AVG_FRAMES:-1}" -gt 1 ] && report INFO "Noise reduction" "averaging $CFG_AVG_FRAMES frames per photo (camera.averaging.frames)"
    local dng_n dng_mb
    read -r dng_n dng_mb < <(timeout 60 find "$DATA_DIR" -mindepth 2 -maxdepth 2 -path "$DATA_DIR/????-??-??/*" -name '*.dng' -printf '%s\n' 2>/dev/null \
        | awk '{n++; s+=$1} END {printf "%d %d\n", n, s / 1048576}')
    if [ "${dng_n:-0}" -gt 0 ] || [ "$CFG_RAW" = "True" ]; then
        report INFO "RAW files" "${dng_n:-0} DNG(s), ${dng_mb:-0} MB (camera.raw.enabled=$CFG_RAW, every_n=$CFG_RAW_EVERY)"
    fi
    if [ "$CFG_RAW" = "True" ]; then
        local today_bytes secs free_now est days mbday
        today_bytes="$(find "$today" -maxdepth 1 -type f -printf '%s\n' 2>/dev/null | awk '{s+=$1} END {printf "%d\n", s}')"
        secs=$(( $(date +%s) - $(date -d "$(date +%F)" +%s 2>/dev/null || date +%s) ))
        free_now="$(df -Pm "$DATA_DIR" 2>/dev/null | awk 'NR==2 {print $4}')"
        est="$(estimate_days_left "$free_now" "${today_bytes:-0}" "$secs" "$CFG_MIN_FREE")"
        read -r days mbday <<<"$est"
        if [ -z "$est" ]; then
            report INFO "Disk days left (RAW on)" "cannot estimate: nothing written today yet"
        elif [ "$days" -lt 14 ]; then
            report WARN "Disk days left (RAW on)" "~$days day(s) at today's rate (~$mbday MB/day incl. DNGs; ${free_now} MB free)" "copy the DNGs off, raise camera.raw.every_n, or turn RAW off"
        else
            report PASS "Disk days left (RAW on)" "~$days days at today's rate (~$mbday MB/day; ${free_now} MB free)"
        fi
    fi
    { ls -la "$DATA_DIR"; echo; find "$DATA_DIR" -mindepth 1 -maxdepth 1 -type d -name '????-??-??' -exec sh -c 'printf "%s %s\n" "$(basename "$1")" "$(find "$1" -maxdepth 1 -name "*.jpg" | wc -l)"' _ {} \; | sort; } 2>&1 | save_raw data-listing
}

check_usb_storage() {
    section "USB stick storage"
    if [ "$CFG_USB_ENABLED" != "True" ]; then
        report INFO "USB storage" "disabled (storage.usb.enabled: false) - photos go to $DATA_DIR"
        return
    fi
    local label="$CFG_USB_LABEL" mp="$CFG_USB_MOUNT" src="" fstype="" opts="" free size n
    report INFO "Config" "sticks: $([ "$label" = any ] && echo "any USB stick" || echo "label $label only"), mounted under $mp/<UUID>, fallback ${CFG_USB_FALLBACK}, required ${CFG_USB_REQUIRED}"

    if [ -x "$USB_HELPER" ] && [ "$(stat -c %U "$USB_HELPER" 2>/dev/null)" = "root" ]; then
        report PASS "Mount helper" "$USB_HELPER"
    else
        report FAIL "Mount helper" "$USB_HELPER missing or not root-owned" "sudo bash device/install.sh"
    fi
    if [ ! -e "$USB_SUDOERS" ]; then
        report WARN "USB sudoers rule" "$USB_SUDOERS missing" "re-run install.sh (needed for Eject / Mount in the web UI)"
    elif is_root && ! probe visudo -cf "$USB_SUDOERS" >/dev/null; then
        report FAIL "USB sudoers rule" "$USB_SUDOERS INVALID" "re-run install.sh"
    else
        report PASS "USB sudoers rule" "$USB_SUDOERS"
    fi
    [ "$(probe_q systemctl is-enabled "$USB_UNIT" | head -n 1)" = "enabled" ] \
        && report PASS "Automount" "$USB_UNIT enabled (+ /etc/udev/rules.d/99-trellis-usb.rules)" \
        || report WARN "Automount" "$USB_UNIT not enabled" "re-run install.sh"
    local t miss=""
    for t in fsck.exfat fsck.vfat e2fsck ntfsfix; do have "$t" || miss="$miss $t"; done
    if [ -z "$miss" ]; then report PASS "fsck tools" "fsck.exfat, fsck.vfat, e2fsck, ntfsfix"
    else report WARN "fsck tools" "missing:$miss (sticks are mounted without a check)" "sudo apt install exfatprogs dosfstools e2fsprogs ntfs-3g"
    fi
    if grep -qw ntfs3 /proc/filesystems 2>/dev/null || [ -n "$(find /lib/modules/"$(uname -r)" -name 'ntfs3.ko*' 2>/dev/null | head -n 1)" ]; then
        report PASS "NTFS driver" "ntfs3 available (NTFS sticks are writable)"
    else
        report INFO "NTFS driver" "kernel ntfs3 missing: NTFS sticks are mounted read-only (exFAT recommended)"
    fi

    # Detected sticks (plug-and-play: any USB stick, no label needed) and why others are skipped.
    local status_out line mounted_any=0 skipped
    if [ -x "$USB_HELPER" ]; then
        status_out="$(probe_q "$USB_HELPER" status)"
        printf '%s\n' "$status_out" | save_raw usb-status
        while IFS= read -r line; do
            case "$line" in
                *"skip "*"unsupported filesystem"*|*"skip "*"encrypted"*)
                    report WARN "Unsupported stick" "${line#*skip }" "copy its files off and format it exFAT (any PC), or use another stick" ;;
                *"skip "*"smaller than 1 GB"*)
                    report WARN "Stick too small" "${line#*skip }" "use a stick of 1 GB or more (64-256 GB recommended)" ;;
                *"skip "*"already mounted"*)
                    report WARN "Stick in use elsewhere" "${line#*skip }" "unmount it (desktop automount?) - the camera only uses sticks nobody else has mounted" ;;
                *"skip "*"is not "*"storage.usb.label"*)
                    report INFO "Stick ignored" "${line#*skip } - set storage.usb.label: any to use every stick" ;;
                *"skip "*": ejected"*)
                    report INFO "Stick ejected" "${line#*skip } " ;;
            esac
        done <<<"$status_out"
    fi
    [ "$label" = any ] || report INFO "Label filter" "only sticks labelled $label are used (storage.usb.label)"
    lsblk -o NAME,SIZE,FSTYPE,LABEL,UUID,MODEL,TRAN,MOUNTPOINT 2>&1 | save_raw usb-lsblk

    local mps=() m
    while IFS= read -r m; do [ -n "$m" ] && mps+=("$m"); done < <(findmnt -rn -o TARGET 2>/dev/null \
        | awk -v r="$mp/" 'index($0, r) == 1 && substr($0, length(r) + 1) ~ /^[A-Za-z0-9_-]+$/')
    mountpoint -q "$mp" 2>/dev/null && mps+=("$mp")   # old single-stick layout
    if [ "${#mps[@]}" -eq 0 ]; then
        local lvl=WARN
        [ "$CFG_USB_REQUIRED" = "True" ] && lvl=FAIL
        if [ "${API_STORAGE[usb_safe]:-}" = "True" ]; then
            report INFO "Stick" "ejected from the web UI, safe to remove (re-plug or press Mount USB stick)"
        else
            report "$lvl" "Stick" "no USB stick mounted" \
                "plug in any USB stick (exFAT recommended; formatting optional); meanwhile photos follow the fallback (${CFG_USB_FALLBACK}); journalctl -u $USB_UNIT"
        fi
    fi
    for m in "${mps[@]}"; do
        mounted_any=1
        src="$(findmnt -no SOURCE "$m" | head -n 1)"
        fstype="$(findmnt -no FSTYPE "$m" | head -n 1)"
        opts="$(findmnt -no OPTIONS "$m" | head -n 1)"
        findmnt "$m" 2>&1 | save_raw "usb-findmnt-${m##*/}"
        if [ -n "$src" ] && [ ! -e "$src" ]; then
            report FAIL "Stick ${m##*/}" "$m still mounted but $src is gone (pulled out without Eject)" "sudo trellis-usb mount (detaches it); re-insert the stick; check it on a PC"
            continue
        fi
        local why="" role="standby"
        [ -r "/run/trellis-usb/${m##*/}.info" ] && why="$(sed -n 's/^REASON=//p' "/run/trellis-usb/${m##*/}.info" | head -n 1)"
        [ "${m##*/}" = "${API_STORAGE[usb_active]:-}" ] && role="ACTIVE (photos go here${API_STORAGE[usb_chosen]:+, chosen because ${API_STORAGE[usb_chosen]}})"
        report PASS "Stick ${m##*/}" "$src on $m - detected: ${why:-USB stick, $fstype}; $role"
        case "$fstype" in
            exfat) report PASS "Filesystem" "exfat ($opts)" ;;
            vfat) report WARN "Filesystem" "vfat (FAT32: 4 GB file limit - fine for photos/DNGs; exFAT recommended)" "optional: copy files off, then reformat exFAT on any PC or with: sudo bash /opt/trellis-cam/usb_storage.sh prepare /dev/sdX" ;;
            ntfs3|ntfs|fuseblk) report INFO "Filesystem" "$fstype (works; exFAT recommended)" ;;
            *) report INFO "Filesystem" "$fstype (not readable on Windows/macOS without drivers; exFAT recommended)" ;;
        esac
        if [[ ",$opts," == *,ro,* ]]; then
            local ror=""
            [ -r "/run/trellis-usb/${m##*/}.info" ] && ror="$(sed -n 's/^RO_REASON=//p' "/run/trellis-usb/${m##*/}.info" | head -n 1)"
            report FAIL "Read-only" "${m##*/} is mounted READ-ONLY${ror:+: $ror}" "Eject, check it on a PC (chkdsk / First Aid) or use another stick; photos go to another stick / the fallback meanwhile"
        fi
        free="$(df -Pm "$m" 2>/dev/null | awk 'NR==2 {print $4}')"
        size="$(df -Pm "$m" 2>/dev/null | awk 'NR==2 {print $2}')"
        if [[ "$free" =~ ^[0-9]+$ ]]; then
            if [ "$free" -lt "$CFG_MIN_FREE" ]; then
                report FAIL "Stick free space" "${free} MB of ${size} MB (below min_free_mb=${CFG_MIN_FREE}: the stick is treated as FULL)" "plug in another stick or swap this one (Eject first)"
            else
                report PASS "Stick free space" "${free} MB of ${size} MB"
            fi
        fi
        # Write test: temp file + fsync + delete, as the service user.
        local tdir="$m/trellis-data" tfile
        [ -d "$tdir" ] || tdir="$m"
        tfile="$tdir/.diag-write-test.$$"
        local wcmd=(sh -c 'dd if=/dev/zero of="$1" bs=64k count=16 conv=fsync status=none && rm -f "$1"' sh "$tfile")
        if is_root && [ -n "$SVC_USER" ] && id "$SVC_USER" >/dev/null 2>&1; then
            wcmd=(runuser -u "$SVC_USER" -- "${wcmd[@]}")
        fi
        if [[ ",$opts," == *,ro,* ]]; then
            :
        elif probe "${wcmd[@]}" >/dev/null; then
            report PASS "Write test" "1 MB written + fsynced + deleted on ${m##*/}"
        else
            rm -f "$tfile" 2>/dev/null
            report FAIL "Write test" "could not write to $tdir" "check the mount options / ownership (uid=$SVC_USER) or re-insert the stick"
        fi
        if [ -r "$m/TRELLIS_CAMERA.txt" ]; then
            report INFO "Marker" "$(grep -m1 '^camera_id=' "$m/TRELLIS_CAMERA.txt" 2>/dev/null || echo 'TRELLIS_CAMERA.txt (no camera_id)')"
        fi
    done
    local days="${API_STORAGE[usb_days]:-}"
    if [ "$mounted_any" = 1 ] && [[ "$days" =~ ^[0-9.]+$ ]] && [ "${days%.*}" -lt 3 ]; then
        report WARN "Active stick" "~${days} days left at the current settings" "plug in a second stick or swap it soon"
    fi
    if [ -n "${API_STORAGE[alerts]:-}" ]; then
        local alvl=WARN
        [ "${API_STORAGE[alerts_critical]:-0}" != "0" ] && alvl=FAIL
        report "$alvl" "Storage alerts" "${API_STORAGE[alerts]}" "see the banner on the camera page; plug in a stick with free space"
    fi

    [ -n "${API_STORAGE[active]:-}" ] && report INFO "Saving to" "${API_STORAGE[active]}${API_STORAGE[warning]:+ - ${API_STORAGE[warning]}}"
    [ -n "${API_STORAGE[raw_warning]:-}" ] && report WARN "RAW" "${API_STORAGE[raw_warning]}" "free space on the active medium is low: swap the stick / move photos off"
    [ "${API_STORAGE[no_storage]:-0}" != "0" ] && report WARN "Skipped (no storage)" "${API_STORAGE[no_storage]} slot(s) since start" "fallback is 'skip': insert the stick"
    [[ "${API_STORAGE[sd_days]:-}" =~ ^[0-9.]+$ ]] && report INFO "SD fallback room" "~${API_STORAGE[sd_days]} days at the current settings (RAW included)"

    n="$(find "$DATA_DIR" -mindepth 2 -maxdepth 2 -path "$DATA_DIR/????-??-??/*" -name '*.jpg' 2>/dev/null | wc -l)"
    if [ "${n:-0}" -gt 0 ]; then
        report WARN "Pending migration" "$n photo(s) on the SD card ($DATA_DIR) not yet on a stick" "moved automatically when a stick with room is plugged in (storage.usb.auto_migrate), or web UI Status -> 'Move $n photos from SD to USB'"
    else
        report PASS "Pending migration" "no photos left on the SD card"
    fi

    if [ -n "$DMESG" ]; then
        local disk="" usb_err
        [ -n "$src" ] && [ -b "$src" ] && disk="$(lsblk -ndo PKNAME "$src" 2>/dev/null | head -n 1)"
        local pat='usb [0-9.-]+: .*(error|reset|over-current|descriptor read)|over-current|uas_eh|exfat.*(error|corrupt)|FAT-fs .*error'
        [ -n "$disk" ] && pat="$pat|(^|[^a-z])${disk}[0-9]*[]:, ].*(error|fail)"
        usb_err="$(grep -iE "$pat" <<<"$DMESG" | tail -n 5)"
        if [ -n "$usb_err" ]; then
            report WARN "USB errors (dmesg)" "$(wc -l <<<"$usb_err") recent line(s)" "re-seat the stick; try another stick; check the power supply"
            sed 's/^/           /' <<<"$usb_err" | redact | while IFS= read -r l; do out "$l"; done
        else
            report PASS "USB errors (dmesg)" "none"
        fi
    else
        report SKIP "USB errors (dmesg)" "kernel log not readable" "run with sudo"
    fi

    if have vcgencmd; then
        local flags
        flags="$(decode_throttled "$(probe_q vcgencmd get_throttled)")"
        if [ "$mounted_any" = 1 ] && [[ "$flags" == *undervoltage-now* ]]; then
            report FAIL "Power with stick" "under-voltage NOW with the stick attached" "use the official 5 V 5 A (27 W) supply; a failing stick write can corrupt data"
        elif [ "$mounted_any" = 1 ] && [[ "$flags" == *undervoltage-occurred* ]]; then
            report WARN "Power with stick" "under-voltage occurred since boot (stick attached)" "use the official 27 W supply and a short cable"
        elif [ "$mounted_any" = 1 ]; then
            report PASS "Power with stick" "no under-voltage"
        fi
        local psu="" force=0 limit
        if [ -r /proc/device-tree/chosen/power/max_current ]; then
            psu="$(od -An -tu4 --endian=big /proc/device-tree/chosen/power/max_current 2>/dev/null | tr -d ' ')"
        fi
        if probe_q vcgencmd get_config usb_max_current_enable | grep -q '=1'; then force=1; fi
        limit="$(usb_current_limit_ma "$psu" "$force")"
        report INFO "USB current limit" "${limit} mA total for all USB ports (supply reports ${psu:-?} mA${force:+, usb_max_current_enable=$force}); a USB stick draws ~100-300 mA, well within either limit"
    fi
}

check_time() {
    section "Time"
    local year synced tz ntp_svc
    year="$(date +%Y)"
    if have timedatectl; then
        capture timedatectl timedatectl >/dev/null
        synced="$(probe_q timedatectl show -p NTPSynchronized --value | head -n 1)"
        tz="$(probe_q timedatectl show -p Timezone --value | head -n 1)"
        ntp_svc="$(probe_q timedatectl show -p NTP --value | head -n 1)"
    fi
    report INFO "Clock" "$(date '+%Y-%m-%d %H:%M:%S %Z') (timezone ${tz:-?})"
    if [ "$year" -lt 2025 ]; then
        report WARN "Clock plausibility" "year is $year - the clock is wrong" "open the web UI from a phone (it sets the clock) or connect to the internet; consider an RTC (install.sh --rtc)"
    else
        report PASS "Clock plausibility" "year $year"
    fi
    if [ "${synced:-}" = "yes" ]; then
        report PASS "NTP" "synchronised"
    else
        report WARN "NTP" "not synchronised (NTP service: ${ntp_svc:-?})" "normal in hotspot mode (no internet): the web UI sets the clock from your phone; an RTC keeps it across reboots"
    fi

    local boot_cfg=/boot/firmware/config.txt overlay=""
    [ -f "$boot_cfg" ] || boot_cfg=/boot/config.txt
    [ -f "$boot_cfg" ] && overlay="$(grep -E '^[[:space:]]*dtoverlay=i2c-rtc' "$boot_cfg" | head -n 1)"
    if [ -e /dev/rtc0 ]; then
        local hw=""
        if is_root && have hwclock; then hw="$(capture hwclock hwclock -r)"
        elif ! is_root; then skip_note "hwclock -r (RTC time) - needs root"
        fi
        report PASS "RTC" "/dev/rtc0 present${overlay:+ ($overlay)}${hw:+; RTC time: $hw}"
    elif [ -n "$overlay" ]; then
        report WARN "RTC" "$overlay is configured but /dev/rtc0 is missing" "reboot after install.sh --rtc; check the module sits on header pins 1-6 (sudo i2cdetect -y 1 should show 68/UU)"
    else
        report INFO "RTC" "none (the clock is lost on power-off unless NTP or the web UI sets it)"
    fi
    if have fake-hwclock || [ -e /etc/fake-hwclock.data ]; then
        report PASS "fake-hwclock" "installed (restores the last saved time at boot)"
    elif [ ! -e /dev/rtc0 ]; then
        report WARN "fake-hwclock" "not installed and no RTC" "sudo apt install fake-hwclock (otherwise the clock starts in 1970 after a reboot)"
    else
        report INFO "fake-hwclock" "not installed (RTC present)"
    fi
}

check_network() {
    section "Network / hotspot"
    local nm
    nm="$(probe_q systemctl is-active NetworkManager 2>/dev/null | head -n 1)"
    if [ "$nm" = "active" ]; then report PASS "NetworkManager" "active"
    else report FAIL "NetworkManager" "${nm:-unknown}" "the hotspot needs NetworkManager (default on Bookworm)"
    fi
    capture ip-addr ip addr >/dev/null
    if ! have nmcli; then
        report FAIL "nmcli" "not found" "install network-manager"
    else
        capture nmcli-device nmcli device status >/dev/null
        capture nmcli-connections nmcli connection show >/dev/null
        local con_exists=0 con_active=0 ssid autoconnect
        probe_q nmcli -t -f NAME connection show 2>/dev/null | grep -Fxq "$HOTSPOT_CON" && con_exists=1
        probe_q nmcli -t -f NAME connection show --active 2>/dev/null | grep -Fxq "$HOTSPOT_CON" && con_active=1
        if [ "$con_exists" = 1 ]; then
            # Secrets are not requested: NetworkManager prints <hidden>; redaction is a second safety net.
            capture nmcli-hotspot nmcli -f all connection show "$HOTSPOT_CON" >/dev/null
            ssid="$(probe_q nmcli -g 802-11-wireless.ssid connection show "$HOTSPOT_CON" | head -n 1)"
            autoconnect="$(probe_q nmcli -g connection.autoconnect connection show "$HOTSPOT_CON" | head -n 1)"
            if [ "$con_active" = 1 ]; then
                report PASS "Hotspot" "'$HOTSPOT_CON' ACTIVE, SSID '${ssid:-?}'"
            elif [ "$autoconnect" = "yes" ]; then
                report WARN "Hotspot" "'$HOTSPOT_CON' configured (SSID '${ssid:-?}', autoconnect on) but NOT active" "check the Wi-Fi country and journal: journalctl -u NetworkManager -n 50; retry: sudo $APP_DIR/hotspot.sh up"
            else
                report INFO "Hotspot" "'$HOTSPOT_CON' configured but off (Wi-Fi client mode)"
            fi
        else
            report INFO "Hotspot" "not configured (Wi-Fi client mode; enable with: sudo $APP_DIR/hotspot.sh up)"
        fi
        local wl
        wl="$(probe_q nmcli -t -f DEVICE,STATE,CONNECTION device status | grep "^$WIFI_IFACE:" | head -n 1)"
        report INFO "$WIFI_IFACE" "${wl:-not present}"

        if [ "$con_active" = 1 ]; then
            if ip -4 addr show "$WIFI_IFACE" 2>/dev/null | grep -q "inet $HOTSPOT_ADDR/"; then
                report PASS "Hotspot address" "$HOTSPOT_ADDR on $WIFI_IFACE"
            else
                report FAIL "Hotspot address" "$HOTSPOT_ADDR not on $WIFI_IFACE" "phones will not reach http://$HOTSPOT_ADDR/; re-run: sudo $APP_DIR/hotspot.sh up"
            fi
            if [ -f "$CAPTIVE_FILE" ]; then report PASS "Captive-portal DNS" "$CAPTIVE_FILE present"
            else report WARN "Captive-portal DNS" "missing" "phones will not pop up the camera page automatically; re-run hotspot.sh up"
            fi
            if have iw; then
                local stations
                stations="$(probe_q iw dev "$WIFI_IFACE" station dump | grep -c '^Station')"
                report INFO "Connected phones" "${stations:-0}"
            fi
        fi
    fi

    local cc=""
    if have iw; then
        capture iw-reg iw reg get >/dev/null
        cc="$(probe_q iw reg get | awk '/^country/ {sub(":", "", $2); print $2; exit}')"
    fi
    if { [ -z "$cc" ] || [ "$cc" = "00" ]; } && have raspi-config && is_root; then
        cc="$(probe_q raspi-config nonint get_wifi_country | head -n 1)"
    fi
    if [ -n "$cc" ] && [ "$cc" != "00" ]; then
        report PASS "Wi-Fi country" "$cc"
    else
        report WARN "Wi-Fi country" "not set" "sudo raspi-config nonint do_wifi_country <CC> (e.g. GB, US, DE); the hotspot may not start without it"
    fi
    if have rfkill && probe_q rfkill list wifi | grep -q 'Soft blocked: yes'; then
        report WARN "Wi-Fi radio" "soft-blocked (rfkill)" "sudo rfkill unblock wifi"
    fi

    # mDNS: after a Wi-Fi <-> hotspot switch avahi can report "Host name conflict" and publish
    # <name>-2.local, so http://<hostname>.local stops working until avahi-daemon is restarted.
    local avahi host pub
    avahi="$(probe_q systemctl is-active avahi-daemon 2>/dev/null | head -n 1)"
    host="$(hostname 2>/dev/null)"
    if [ "$avahi" != "active" ]; then
        report WARN "avahi-daemon" "${avahi:-unknown}" "sudo systemctl enable --now avahi-daemon (needed for http://$host.local)"
    elif ! can_read_journal; then
        report SKIP ".local name" "reading the avahi-daemon journal needs root"
        skip_note "published .local name (journalctl -u avahi-daemon) - needs root or the adm group"
    else
        pub="$(probe_q journalctl -u avahi-daemon -b --no-pager -o cat | avahi_published_name)"
        if [ -z "$pub" ]; then
            report INFO ".local name" "not found in the avahi-daemon journal (expected $host.local)"
        elif avahi_name_matches "$host" "$pub"; then
            report PASS ".local name" "$pub"
        else
            report WARN ".local name" "avahi publishes $pub, not $host.local (name conflict after a network switch)" "sudo systemctl restart avahi-daemon"
        fi
    fi

    if have ss; then
        local listen
        listen="$(capture ss-listen ss -ltnp | awk -v p=":$WEB_PORT" '$4 ~ p"$"')"
        if [ -n "$listen" ]; then report PASS "Port $WEB_PORT" "listening"
        elif [ "$SVC_ACTIVE" = "active" ]; then report FAIL "Port $WEB_PORT" "nothing listening" "the web server failed to bind (port in use or missing CAP_NET_BIND_SERVICE); check the journal"
        else report WARN "Port $WEB_PORT" "nothing listening (service not running)"
        fi
    fi
}

check_bluetooth() {
    section "Bluetooth"
    local bt
    bt="$(probe_q systemctl is-active bluetooth 2>/dev/null | head -n 1)"
    if ! unit_installed "$BLE_SERVICE"; then
        report INFO "$BLE_SERVICE" "not installed (optional; install.sh adds it unless --no-ble)"
        [ "$bt" = "active" ] && report INFO "bluetooth.service" "active"
        return
    fi
    if [ "$bt" = "active" ]; then report PASS "bluetooth.service" "active"
    else report FAIL "bluetooth.service" "${bt:-unknown}" "sudo systemctl enable --now bluetooth"
    fi
    local ble restarts
    ble="$(probe_q systemctl is-active "$BLE_SERVICE" 2>/dev/null | head -n 1)"
    restarts="$(unit_prop "$BLE_SERVICE" NRestarts)"
    capture systemctl-status-trellis-ble systemctl status --no-pager -l "$BLE_SERVICE" >/dev/null
    if [ "$ble" = "active" ]; then report PASS "$BLE_SERVICE" "active (restarts: ${restarts:-0})"
    else report FAIL "$BLE_SERVICE" "${ble:-unknown}" "journalctl -u trellis-ble -n 50"
    fi
    if [[ "$restarts" =~ ^[0-9]+$ ]] && [ "$restarts" -gt 0 ]; then
        report WARN "BLE restarts" "$restarts" "the BLE service crashed; check its journal"
    fi

    # Never read the PIN file - only report that it exists and its permissions.
    if [ -e "$BLE_CONF" ]; then
        local perm
        perm="$(stat -c '%a %U:%G' "$BLE_CONF" 2>/dev/null)"
        echo "$BLE_CONF exists, mode/owner: $perm (contents not collected: contains the PIN)" | save_raw ble-conf-stat
        if [ "$perm" = "600 root:root" ]; then report PASS "BLE PIN file" "$BLE_CONF ($perm)"
        else report WARN "BLE PIN file" "$BLE_CONF ($perm)" "should be 600 root:root: sudo chmod 600 $BLE_CONF; sudo chown root:root $BLE_CONF"
        fi
    else
        report FAIL "BLE PIN file" "$BLE_CONF missing" "sudo bash device/ble/install_ble.sh"
    fi

    if have bluetoothctl; then
        local show
        show="$(capture bluetoothctl-show bluetoothctl show)"
        if grep -q 'Powered: yes' <<<"$show"; then report PASS "Adapter" "powered"
        elif [ -z "$show" ] || grep -qi 'no default controller' <<<"$show"; then
            report WARN "Adapter" "no Bluetooth controller" "rfkill unblock bluetooth; check dtoverlay=disable-bt is not in config.txt"
        else report WARN "Adapter" "not powered" "bluetoothctl power on (trellis-ble normally does this)"
        fi
    fi

    if [ "$QUICK" != 1 ] && can_read_journal; then
        local errs
        errs="$(journal_errors "$BLE_SERVICE" | redact | tail -n 10)"
        if [ -n "$errs" ]; then
            report WARN "BLE journal errors" "$(wc -l <<<"$errs") recent line(s)" "journalctl -u trellis-ble -n 100"
            sed 's/^/           /' <<<"$errs" | while IFS= read -r l; do out "$l"; done
        else
            report PASS "BLE journal errors" "none"
        fi
    fi
}

check_install() {
    section "Install integrity"
    if [ -f "$APP_DIR/trellis_cam/__init__.py" ]; then
        local ver
        ver="$(cd / && probe env PYTHONPATH="$APP_DIR" python3 -c 'import trellis_cam; print(trellis_cam.__version__)' | tail -n 1)"
        report PASS "Application" "$APP_DIR/trellis_cam (version ${ver:-?})"
        if [ -n "$API_VERSION" ] && [ -n "$ver" ] && [ "$ver" != "$API_VERSION" ]; then
            report WARN "Version mismatch" "installed $ver, running $API_VERSION" "sudo systemctl restart trellis-cam"
        fi
    else
        report FAIL "Application" "$APP_DIR/trellis_cam missing" "run: sudo bash device/install.sh"
    fi
    [ -x "$APP_DIR/hotspot.sh" ] && report PASS "hotspot.sh" "$APP_DIR/hotspot.sh" \
        || report WARN "hotspot.sh" "missing from $APP_DIR" "re-run install.sh"

    if have dpkg-query; then
        local p st missing=()
        for p in python3-picamera2 python3-flask python3-yaml python3-pil; do
            st="$(dpkg-query -W -f='${Status} ${Version}' "$p" 2>/dev/null)"
            [[ "$st" == "install ok installed"* ]] || missing+=("$p")
        done
        dpkg-query -W 'python3-picamera2' 'python3-libcamera' 'libcamera*' 'rpicam-apps*' 'python3-flask' 'python3-yaml' 'python3-pil' 2>&1 | save_raw packages
        if [ "${#missing[@]}" -eq 0 ]; then report PASS "Packages" "python3-picamera2 python3-flask python3-yaml python3-pil installed"
        else report FAIL "Packages" "missing: ${missing[*]}" "sudo apt install ${missing[*]}"
        fi
    fi

    if [ -f "$UNIT_FILE" ]; then
        if grep -q '@USER@\|@CONFIG@\|@APPDIR@' "$UNIT_FILE"; then
            report FAIL "Unit file" "$UNIT_FILE still contains @PLACEHOLDERS@" "re-run install.sh (do not copy the template by hand)"
        else
            report PASS "Unit file" "$UNIT_FILE"
        fi
    fi

    if [ -x "$CLOCK_HELPER" ] && [ "$(stat -c %U "$CLOCK_HELPER" 2>/dev/null)" = "root" ]; then
        report PASS "Clock helper" "$CLOCK_HELPER"
    else
        report WARN "Clock helper" "$CLOCK_HELPER missing or not root-owned/executable" "re-run install.sh (needed to set the clock from the web UI)"
    fi
    if [ -x "$NET_HELPER" ] && [ "$(stat -c %U "$NET_HELPER" 2>/dev/null)" = "root" ]; then
        report PASS "Network helper" "$NET_HELPER"
    else
        report WARN "Network helper" "$NET_HELPER missing or not root-owned/executable" "re-run install.sh (needed for the Hotspot / Bluetooth switches in the web UI)"
    fi
    if [ ! -e "$NET_SUDOERS" ]; then
        report WARN "Network sudoers rule" "$NET_SUDOERS missing" "re-run install.sh (needed for the Hotspot / Bluetooth switches in the web UI)"
    elif is_root && ! probe visudo -cf "$NET_SUDOERS" >/dev/null; then
        report FAIL "Network sudoers rule" "$NET_SUDOERS INVALID" "re-run install.sh"
    elif is_root && ! grep -q "$NET_HELPER wifi add" "$NET_SUDOERS" 2>/dev/null; then
        report WARN "Network sudoers rule" "$NET_SUDOERS has no Wi-Fi settings entries (older install)" "re-run install.sh (needed for Settings > Connectivity > Wi-Fi networks / Hotspot name & password)"
    else
        report PASS "Network sudoers rule" "$NET_SUDOERS"
    fi
    if [ -r /var/lib/trellis-net/last-change.json ]; then
        report INFO "Last network change" "$(head -c 300 /var/lib/trellis-net/last-change.json | tr -d '\n')"
    fi
    if [ ! -e "$SUDOERS_FILE" ]; then
        report WARN "sudoers rule" "$SUDOERS_FILE missing" "re-run install.sh (needed to set the clock from the web UI)"
    elif ! is_root; then
        report SKIP "sudoers rule" "present; validation needs root"
        skip_note "visudo -cf $SUDOERS_FILE - needs root"
    elif probe visudo -cf "$SUDOERS_FILE" >/dev/null; then
        report PASS "sudoers rule" "$SUDOERS_FILE valid"
    else
        report FAIL "sudoers rule" "$SUDOERS_FILE INVALID" "sudo visudo -cf $SUDOERS_FILE; re-run install.sh"
    fi
}

# ---------------------------------------------------------------------------------------------
# Bundle
# ---------------------------------------------------------------------------------------------

collect_logs() {
    mkdir -p "$STAGE/logs"
    if [ "$NO_LOGS" = 1 ]; then echo "journal excerpts omitted (--no-logs)" >"$STAGE/logs/README.txt"; return; fi
    if [ "$QUICK" = 1 ]; then echo "journal excerpts omitted (--quick)" >"$STAGE/logs/README.txt"; return; fi
    can_read_journal || skip_note "journal excerpts in the bundle - needs root (or the adm group)"
    local u
    for u in trellis-cam trellis-ble NetworkManager bluetooth; do
        probe journalctl -u "$u" -n 500 --no-pager -o short-iso | redact >"$STAGE/logs/journal-$u.txt"
    done
    probe journalctl -b 0 -n 500 --no-pager -o short-iso | redact >"$STAGE/logs/journal-this-boot.txt"
    probe journalctl -b -1 -n 500 --no-pager -o short-iso | redact >"$STAGE/logs/journal-previous-boot.txt"
    probe journalctl --list-boots --no-pager | tail -n 20 | redact >"$STAGE/logs/boots.txt"
}

collect_files() {
    mkdir -p "$STAGE/files"
    copy_file "$CONFIG" config.yaml
    local boot_cfg=/boot/firmware/config.txt
    [ -f "$boot_cfg" ] || boot_cfg=/boot/config.txt
    copy_file "$boot_cfg" boot-config.txt
    [ -f /boot/firmware/cmdline.txt ] && copy_file /boot/firmware/cmdline.txt boot-cmdline.txt
    [ -f "$CAPTIVE_FILE" ] && copy_file "$CAPTIVE_FILE" trellis-captive.conf
    [ -f "$UNIT_FILE" ] && copy_file "$UNIT_FILE" trellis-cam.service
    {
        echo "diagnose.sh version: $DIAG_VERSION"
        echo "date (UTC): $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
        echo "hostname: $(hostname)"
        echo "run as: $(id -un) (root: $(is_root && echo yes || echo no))"
        echo "options: quick=$QUICK no_logs=$NO_LOGS"
        echo "service user: $SVC_USER; config: $CONFIG; data: $DATA_DIR; port: $WEB_PORT"
    } | redact >"$STAGE/meta.txt"
}

write_bundle() {
    local name="$1" dest="$2" tarball
    tarball="$dest/$name.tar.gz"
    if ! tar -czf "$tarball" -C "$WORK" "$name" 2>/dev/null; then
        report FAIL "Support bundle" "could not write $tarball" "use --out DIR with a writable directory"
        return 1
    fi
    chmod 0600 "$tarball"
    if is_root && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
        chown "$SUDO_USER:$(id -gn "$SUDO_USER")" "$tarball" 2>/dev/null
    fi
    local who="${SUDO_USER:-$(id -un)}" host
    host="$(hostname)"
    printf '\n%sSupport bundle:%s %s (%s)\n' "$C_BOLD" "$C_OFF" "$tarball" "$(du -h "$tarball" | cut -f1)"
    echo "  Copy it to your computer (run this ON your computer):"
    echo "    scp $who@$HOTSPOT_ADDR:$tarball .        # when connected to the camera's hotspot"
    echo "    scp $who@$host.local:$tarball .   # when on the same Wi-Fi network"
    echo "  (SSH must be enabled on the Pi: sudo raspi-config nonint do_ssh 0)"
    echo "  Secrets were redacted (Wi-Fi passwords, BLE PIN, password/pin/secret/token values),"
    echo "  but please look through it before sharing: tar -tzf $tarball ; tar -xzf ... and read summary.txt"
}

# ---------------------------------------------------------------------------------------------

usage() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

main() {
    OUT_DIR="" NO_LOGS=0 QUICK=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --out) OUT_DIR="${2:-}"; [ -n "$OUT_DIR" ] || { echo "--out needs a directory" >&2; exit 2; }; shift ;;
            --out=*) OUT_DIR="${1#--out=}" ;;
            --no-logs) NO_LOGS=1 ;;
            --quick) QUICK=1 ;;
            -h|--help) usage 0 ;;
            *) echo "unknown option: $1" >&2; usage 2 ;;
        esac
        shift
    done
    setup_colours

    local host stamp name
    host="$(hostname 2>/dev/null || cat /etc/hostname)"
    host="${host//[^A-Za-z0-9._-]/-}"
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    name="trellis-diag-$host-$stamp"
    WORK="$(mktemp -d "${TMPDIR:-/tmp}/trellis-diag.XXXXXX")" || { echo "cannot create temp dir" >&2; exit 2; }
    chmod 0700 "$WORK"
    trap 'rm -rf "$WORK"' EXIT
    STAGE="$WORK/$name"
    mkdir -p "$STAGE/raw" "$STAGE/files" "$STAGE/logs"
    SUMMARY="$STAGE/summary.txt"
    : >"$SUMMARY"

    if [ -z "$OUT_DIR" ]; then
        if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
            OUT_DIR="$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6)"
        fi
        [ -n "$OUT_DIR" ] || OUT_DIR="$HOME"
    fi

    out "Trellis Cam diagnostics - $(hostname) - $(date -u '+%Y-%m-%d %H:%M:%SZ')"
    if ! is_root; then
        out "Not running as root: some checks are reduced (re-run with: sudo bash $0)"
    fi
    load_context
    load_dmesg

    check_system
    check_camera
    check_service
    check_data
    check_usb_storage
    check_time
    check_network
    check_bluetooth
    check_install
    collect_files
    collect_logs

    section "Result"
    if [ "${#SKIPPED[@]}" -gt 0 ]; then
        out "  Not checked:"
        local s
        for s in "${SKIPPED[@]}"; do out "    - $s"; done
    fi
    out "  $N_FAIL FAIL, $N_WARN WARN"

    mkdir -p "$OUT_DIR" 2>/dev/null
    write_bundle "$name" "$OUT_DIR"

    [ "$N_FAIL" -eq 0 ]
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
    exit $?
fi
