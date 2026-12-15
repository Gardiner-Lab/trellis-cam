#!/usr/bin/env bash
# Trellis Cam - USB-stick photo storage helper (Raspberry Pi OS Bookworm, Pi 5 / Pi 4).
#
# Plug-and-play: ANY USB stick with exFAT (recommended), FAT32, NTFS or ext4 is used as it is -
# no label, no formatting. Every eligible stick is mounted at /media/trellis-usb/<UUID>; the camera
# service picks the one with the most free space. Existing files are never touched: the camera only
# writes trellis-data/<camera_id>/ and (if missing) TRELLIS_CAMERA.txt.
#
# Usage:
#   sudo trellis-usb mount     mount every eligible USB stick (fsck first; read-only if the check
#                              fails); also detaches dead mounts of sticks pulled out without eject
#   sudo trellis-usb umount    sync + unmount ("safe to remove"): the stick the web UI asked for, or
#                              all sticks. An ejected stick is not mounted again until re-plugged.
#   trellis-usb status         sticks mounted / detected / skipped and why
#   sudo bash device/usb_storage.sh prepare /dev/sdX [--label TRELLIS] [--camera-id ID] [--yes]
#       OPTIONAL formatter - never needed. ERASES the whole stick /dev/sdX: one MBR partition,
#       exFAT, volume label TRELLIS, a TRELLIS_CAMERA.txt marker and an empty trellis-data/<id>/.
#       Refuses anything that is not a USB mass-storage disk, the disk the Pi booted from, and
#       disks with mounted partitions. You must type the device name to confirm (--yes skips that).
#
# Eligible: a partition (or unpartitioned stick) on a USB-bus disk, >= 1 GB, filesystem exfat /
# vfat / ntfs / ext4 (ext2/3), not the boot/root disk (also when the Pi boots from USB or NVMe),
# not mounted elsewhere, not swap or encrypted, and - only if storage.usb.label is not "any" -
# with that volume label. The rules live in trellis_cam/usb_storage.py (evaluate_devices), run as
# "python3 -I usb_storage.py select" on lsblk -J / blkid output (see list_candidates).
#
# install.sh installs this script as /usr/local/sbin/trellis-usb, writes /etc/trellis/usb.conf
# (LABEL, MOUNT_POINT, SVC_USER, SVC_GROUP, CONFIG), a udev rule that starts
# trellis-usb-mount.service when a USB partition with a supported filesystem appears, and a sudoers
# rule that lets the service user run exactly "trellis-usb mount" and "trellis-usb umount". Which
# stick to eject is passed in /run/trellis-usb/req/eject (validated: a UUID-like key or "all").
#
# Mount options: rw,nosuid,nodev,noexec,noatime plus exfat: uid,gid,umask=0022,errors=remount-ro;
#   vfat: the same + flush; ntfs3: uid,gid,umask=0022; ext4: errors=remount-ro (no uid options;
#   trellis-data/ is created owned by the service user). No "sync": the camera service fsyncs every
#   photo, sidecar and CSV row (and the directory after each rename) and "Eject" syncs + unmounts,
#   so at most the photo being written is lost on a power cut.
# Checks before mounting: fsck.exfat -p, fsck.vfat -a, e2fsck -p, ntfsfix -n (check only). A failed
#   check mounts the stick READ-ONLY (photos then go to another stick or the SD card).
#
# Exit codes: 0 ok, 1 error, 2 usage, 3 no eligible stick present (mount), 4 refused
# (not a USB disk / boot disk / mounted).
set -uo pipefail

CONF="${TRELLIS_USB_CONF:-/etc/trellis/usb.conf}"
RUN_DIR="${TRELLIS_USB_RUN:-/run/trellis-usb}"
PYTHON="${TRELLIS_USB_PYTHON:-/usr/bin/python3}"
SELECTOR="${TRELLIS_USB_SELECTOR:-}"
LABEL="any"
MOUNT_POINT="/media/trellis-usb"
SVC_USER=""
SVC_GROUP=""
CONFIG=""
WAIT_S=5
MARKER="TRELLIS_CAMERA.txt"
SVC_UID=0
SVC_GID=0
FSCK_MSG=""

die() { echo "error: $*" >&2; exit "${2:-1}"; }

# valid_label LABEL: "any" or 1-11 characters of letters, digits, '_' or '-' (exFAT max 11)
valid_label() { [ "$1" = any ] || [[ "$1" =~ ^[A-Za-z0-9_-]{1,11}$ ]]; }

# valid_key KEY: mount-directory name of a stick (sanitized UUID or kernel name)
valid_key() { [[ "$1" =~ ^[A-Za-z0-9_-]{1,64}$ ]]; }

# valid_dev PATH: a plain /dev node path (no '..', no spaces)
valid_dev() { [[ "$1" =~ ^/dev/[A-Za-z0-9_][A-Za-z0-9_./-]{0,62}$ ]] && [[ "$1" != *..* ]]; }

# valid_mount_point PATH: absolute, safe characters, no '..', not a system directory
valid_mount_point() {
    [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ ]] || return 1
    [[ "/$1/" == *"/../"* || "/$1/" == *"/./"* ]] && return 1
    case "${1%/}" in /|/media|/mnt|/boot|/boot/firmware|/home|/root|/etc|/usr|/var|/opt|/tmp|/run) return 1 ;; esac
    return 0
}

# part_name DISK: first partition of a whole-disk node (/dev/sda -> /dev/sda1, /dev/nvme0n1 -> ...p1)
part_name() { if [[ "$1" =~ [0-9]$ ]]; then echo "${1}p1"; else echo "${1}1"; fi; }

# mount_opts FSTYPE UID GID [rw|ro]: the mount options used for a photo stick
mount_opts() {
    local base="${4:-rw},nosuid,nodev,noexec,noatime"
    case "$1" in
        exfat) echo "$base,uid=$2,gid=$3,umask=0022,errors=remount-ro" ;;
        vfat)  echo "$base,uid=$2,gid=$3,umask=0022,flush,errors=remount-ro" ;;
        ntfs|ntfs3) echo "$base,uid=$2,gid=$3,umask=0022" ;;
        ext2|ext3|ext4) echo "$base,errors=remount-ro" ;;
        *)     echo "$base" ;;
    esac
}

# fsck_cmd FSTYPE: the check run before mounting (prints nothing for unknown types)
fsck_cmd() {
    case "$1" in
        exfat) echo "fsck.exfat -p" ;;
        vfat) echo "fsck.vfat -a" ;;
        ext2|ext3|ext4) echo "e2fsck -p" ;;
        ntfs|ntfs3) echo "ntfsfix -n" ;;
    esac
}

# fsck_ok FSTYPE RC: did the check pass? (exit 1 = errors corrected; e2fsck 2 = corrected too)
fsck_ok() {
    case "$1" in
        ext2|ext3|ext4) [ "$2" -le 2 ] ;;
        ntfs|ntfs3) [ "$2" -eq 0 ] ;;
        *) [ "$2" -le 1 ] ;;
    esac
}

# human_size BYTES -> "59.6 GB"
human_size() { awk -v b="${1:-0}" 'BEGIN { if (b >= 1073741824) printf "%.1f GB", b / 1073741824; else printf "%d MB", b / 1048576 }'; }

load_conf() {
    if [ -r "$CONF" ]; then
        local k v
        while IFS='=' read -r k v; do
            v="${v%$'\r'}"; v="${v#\"}"; v="${v%\"}"
            case "$k" in
                LABEL) LABEL="$v" ;;
                MOUNT_POINT) MOUNT_POINT="$v" ;;
                SVC_USER) SVC_USER="$v" ;;
                SVC_GROUP) SVC_GROUP="$v" ;;
                CONFIG) CONFIG="$v" ;;
            esac
        done < <(grep -E '^[A-Z_]+=' "$CONF")
    fi
    valid_label "$LABEL" || die "invalid LABEL in $CONF: $LABEL (any, or 1-11 letters/digits/_/-)"
    valid_mount_point "$MOUNT_POINT" || die "invalid MOUNT_POINT in $CONF: $MOUNT_POINT"
    MOUNT_POINT="${MOUNT_POINT%/}"
}

need_root() { [ "$(id -u)" -eq 0 ] || die "run as root (sudo)"; }

svc_ids() {
    SVC_UID=0 SVC_GID=0
    if [ -n "$SVC_USER" ]; then
        SVC_UID="$(id -u "$SVC_USER" 2>/dev/null)" || die "no such user $SVC_USER"
        SVC_GID="$(getent group "${SVC_GROUP:-$SVC_USER}" | cut -d: -f3)"
        [ -n "$SVC_GID" ] || SVC_GID="$(id -g "$SVC_USER")"
    fi
}

# parent_disk DEV: whole-disk name (sda) of a partition or disk node
parent_disk() {
    local pk
    pk="$(lsblk -ndo PKNAME "$1" 2>/dev/null | head -n 1)"
    if [ -n "$pk" ]; then echo "$pk"; else lsblk -ndo NAME "$1" 2>/dev/null | head -n 1; fi
}

# boot_sources: devices holding /, /boot/firmware, /boot, plus everything they sit on (partition,
# disk; also through LVM / dm-crypt) - none of these is ever mounted or formatted
boot_sources() {
    local m src
    for m in / /boot/firmware /boot; do
        src="$(findmnt -no SOURCE "$m" 2>/dev/null | head -n 1)"
        [ -n "$src" ] || continue
        echo "$src"
        [ -b "$src" ] && lsblk -nslpo PATH "$src" 2>/dev/null
    done | sort -u
}

# boot_disks: whole-disk names holding / and /boot/firmware (never touched)
boot_disks() {
    local s
    boot_sources | while IFS= read -r s; do [ -b "$s" ] && parent_disk "$s"; done | sort -u
}

# check_usb DEV: refuse anything that is not on a USB mass-storage disk, or is a boot disk
check_usb() {
    local dev="$1" disk bus tran
    [ -b "$dev" ] || { echo "$dev is not a block device" >&2; return 4; }
    disk="$(parent_disk "$dev")"
    [ -n "$disk" ] || { echo "cannot determine the disk of $dev" >&2; return 4; }
    if boot_disks | grep -qx "$disk"; then
        echo "REFUSED: $dev is on /dev/$disk, the disk the Pi runs from" >&2; return 4
    fi
    case "$disk" in mmcblk*) echo "REFUSED: /dev/$disk is an SD card / eMMC, not a USB stick" >&2; return 4 ;; esac
    bus="$(udevadm info -q property -n "$dev" 2>/dev/null | sed -n 's/^ID_BUS=//p' | head -n 1)"
    tran="$(lsblk -ndo TRAN "/dev/$disk" 2>/dev/null | head -n 1 | tr -d ' ')"
    if [ "$bus" != "usb" ] && [ "$tran" != "usb" ]; then
        echo "REFUSED: $dev is not a USB mass-storage device (ID_BUS=${bus:-?}, TRAN=${tran:-?})" >&2; return 4
    fi
    return 0
}

ntfs3_available() {
    grep -qw ntfs3 /proc/filesystems 2>/dev/null && return 0
    modprobe -q ntfs3 2>/dev/null && grep -qw ntfs3 /proc/filesystems 2>/dev/null
}

selector_path() {
    local p
    for p in "$SELECTOR" /opt/trellis-cam/trellis_cam/usb_storage.py \
             "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/trellis_cam/usb_storage.py"; do
        [ -n "$p" ] && [ -r "$p" ] && { echo "$p"; return 0; }
    done
    return 1
}

# list_candidates: one line per eligible stick, largest writable first, fields separated by TABs
# (empty = "-"): KEY DEV DISK FSTYPE SIZE_BYTES RW_OK LABEL UUID RO_REASON MOUNTED_AT.
# Skipped devices go to stderr as "skip DEV: reason". Reads lsblk -J + blkid -o export; the
# rules are trellis_cam/usb_storage.py evaluate_devices (also used by the camera service).
list_candidates() {
    local sel s args=(select --label "$LABEL" --mount-root "$MOUNT_POINT")
    sel="$(selector_path)" || { echo "error: trellis_cam/usb_storage.py not found (re-run install.sh)" >&2; return 1; }
    while IFS= read -r s; do [ -n "$s" ] && args+=(--boot-source "$s"); done < <(boot_sources)
    ntfs3_available || args+=(--no-ntfs3)
    { lsblk -J -b -o NAME,PATH,TYPE,FSTYPE,LABEL,UUID,SIZE,RO,RM,TRAN,MOUNTPOINT 2>/dev/null
      echo '#BLKID'
      blkid -o export 2>/dev/null
    } | "$PYTHON" -I "$sel" "${args[@]}"
}

ensure_run_dirs() {
    install -d -m 0755 -o root -g root "$RUN_DIR"
    if [ -n "$SVC_USER" ] && id "$SVC_USER" >/dev/null 2>&1; then
        install -d -m 0700 -o "$SVC_USER" -g "${SVC_GROUP:-$SVC_USER}" "$RUN_DIR/req"
    fi
}

# read_request KIND: the validated value of $RUN_DIR/req/KIND ("all" or a stick key), then removes it
read_request() {
    local f="$RUN_DIR/req/$1" v
    [ -f "$f" ] && [ ! -L "$f" ] || return 1
    v="$(head -c 80 "$f" 2>/dev/null | head -n 1 | tr -d '\r\n')"
    rm -f "$f"
    if [ "$v" = all ] || valid_key "$v"; then echo "$v"; return 0; fi
    echo "warning: ignored an invalid $1 request" >&2
    return 1
}

disk_seq() { cat "/sys/class/block/${1#/dev/}/diskseq" 2>/dev/null || true; }

# is_ejected DISK UUID: was this stick ejected and not re-plugged since? (diskseq changes on
# every re-plug; kernels without diskseq fall back to disk name + filesystem UUID)
is_ejected() {
    local f="$RUN_DIR/ejected" d s u k seq
    [ -f "$f" ] || return 1
    seq="$(disk_seq "$1")"
    while read -r d s u k; do
        [ "$d" = "$1" ] || continue
        if [ -n "$seq" ] && [ "$s" != "-" ]; then
            [ "$s" = "$seq" ] && return 0
        elif [ "$u" = "${2:--}" ]; then
            return 0
        fi
    done <"$f"
    return 1
}

record_ejected() {
    local disk uuid seq
    disk="/dev/$(parent_disk "$1")"
    uuid="$(blkid -o value -s UUID "$1" 2>/dev/null | head -n 1)"
    seq="$(disk_seq "$disk")"
    echo "$disk ${seq:--} ${uuid:--} $2" >>"$RUN_DIR/ejected"
}

# our_mounts: the stick mounts directly under MOUNT_POINT
our_mounts() {
    findmnt -rn -o TARGET 2>/dev/null | awk -v r="$MOUNT_POINT/" \
        'index($0, r) == 1 && substr($0, length(r) + 1) ~ /^[A-Za-z0-9_-]+$/' | sort -u
}

cleanup_dead_mounts() {
    local mp src
    while IFS= read -r mp; do
        [ -n "$mp" ] || continue
        src="$(findmnt -no SOURCE "$mp" 2>/dev/null | head -n 1)"
        if [ -n "$src" ] && [ ! -e "$src" ]; then
            umount -l "$mp" 2>/dev/null && echo "detached the dead mount of $src ($mp, pulled out without eject)"
            rmdir "$mp" 2>/dev/null
            rm -f "$RUN_DIR/${mp##*/}.info"
        fi
    done < <(our_mounts)
}

# ext_prepare DIR: ext4 has no uid= option - create trellis-data/ owned by the service user and
# the marker (only if missing). Refuses symlinks: root must never follow links on a stick.
ext_prepare() {
    local d="$1/trellis-data" id
    if [ -L "$d" ] || { [ -e "$d" ] && [ ! -d "$d" ]; }; then
        echo "warning: $d is not a plain directory - left alone (photos go elsewhere)" >&2; return 1
    fi
    [ -d "$d" ] || install -d -m 0755 -o "$SVC_UID" -g "$SVC_GID" "$d"
    [ "$(stat -c %u "$d")" = "$SVC_UID" ] || chown "$SVC_UID:$SVC_GID" "$d"   # this one directory only
    if [ ! -e "$1/$MARKER" ] && [ ! -L "$1/$MARKER" ]; then
        id="$(camera_id_default)"
        (set -C; printf 'Trellis Cam photo stick. Photos: trellis-data/<camera_id>/YYYY-MM-DD/\nEject it from the web UI (Status -> Eject USB stick) before pulling it out.\ncamera_id=%s\n' \
            "$id" >"$1/$MARKER") 2>/dev/null || true
    fi
}

# mount_one KEY DEV FSTYPE SIZE LABEL UUID RO_REASON: fsck, mount at MOUNT_POINT/KEY, record why
mount_one() {
    local key="$1" dev="$2" fstype="$3" size="$4" label="$5" uuid="$6" ro_reason="$7"
    local dir="$MOUNT_POINT/$key" rw=rw mtype="$3" opts fcmd rc why
    valid_key "$key" && valid_dev "$dev" || { echo "skip $dev: invalid device name" >&2; return 1; }
    check_usb "$dev" || return 1   # re-checked here: USB bus, not the boot disk
    FSCK_MSG="not checked"
    fcmd="$(fsck_cmd "$fstype")"
    if [ -n "$fcmd" ]; then
        if command -v "${fcmd%% *}" >/dev/null 2>&1; then
            # shellcheck disable=SC2086
            timeout 300 $fcmd "$dev" >&2
            rc=$?
            if fsck_ok "$fstype" "$rc"; then
                FSCK_MSG="$fcmd: ok (exit $rc)"
            else
                FSCK_MSG="$fcmd: exit $rc"
                ro_reason="filesystem check failed ($FSCK_MSG) - repair it on a PC"
                echo "warning: $dev: $ro_reason; mounting read-only" >&2
            fi
        else
            FSCK_MSG="${fcmd%% *} missing (not checked)"
            echo "warning: $dev: $FSCK_MSG" >&2
        fi
    fi
    [ -n "$ro_reason" ] && rw=ro
    case "$fstype" in ntfs|ntfs3) mtype=ntfs3 ;; esac
    opts="$(mount_opts "$fstype" "$SVC_UID" "$SVC_GID" "$rw")"
    install -d -m 0755 -o root -g root "$dir"
    if ! mount -t "$mtype" -o "$opts" "$dev" "$dir"; then
        if [ "$mtype" = ntfs3 ]; then
            ro_reason="NTFS: the kernel ntfs3 driver is not available - mounted read-only"
            opts="$(mount_opts ntfs "$SVC_UID" "$SVC_GID" ro)"
            mount -t ntfs -o "$opts" "$dev" "$dir" 2>/dev/null || mount -t ntfs-3g -o "$opts" "$dev" "$dir" \
                || { rmdir "$dir" 2>/dev/null; echo "error: mount $dev ($fstype) failed" >&2; return 1; }
        else
            rmdir "$dir" 2>/dev/null
            echo "error: mount $dev ($fstype) failed" >&2
            return 1
        fi
    fi
    if [[ "$fstype" == ext* ]] && [ -z "$ro_reason" ] && [ -n "$SVC_USER" ]; then
        ext_prepare "$dir"
    fi
    label="$(printf '%s' "$label" | tr -cd '[:print:]' | tr '=' '_')"
    why="USB stick, $fstype, $(human_size "$size"), $([ -n "$label" ] && echo "label $label" || echo unnamed)"
    {
        echo "DEVICE=$dev"; echo "FSTYPE=$fstype"; echo "LABEL=$label"; echo "UUID=$uuid"; echo "SIZE=$size"
        echo "REASON=$why"; echo "RO_REASON=$ro_reason"; echo "FSCK=$FSCK_MSG"
    } >"$RUN_DIR/$key.info.tmp" && mv -f "$RUN_DIR/$key.info.tmp" "$RUN_DIR/$key.info"
    echo "mounted $dev on $dir ($why)${ro_reason:+ READ-ONLY: $ro_reason}"
}

cmd_mount() {
    need_root
    load_conf
    svc_ids
    ensure_run_dirs
    local req lines i n_new=0 n_have=0 key dev disk fstype size rwok label uuid ror mat src
    if req="$(read_request mount)" && [ "$req" = all ]; then
        rm -f "$RUN_DIR/ejected"   # "Mount" pressed in the web UI: ejected sticks may come back
    fi
    install -d -m 0755 -o root -g root "$MOUNT_POINT"
    if mountpoint -q "$MOUNT_POINT"; then
        # A single stick mounted directly at MOUNT_POINT by an older version: move it to MOUNT_POINT/<key>.
        src="$(findmnt -no SOURCE "$MOUNT_POINT" | head -n 1)"
        sync
        umount "$MOUNT_POINT" 2>/dev/null || umount -l "$MOUNT_POINT"
        echo "unmounted the old single-stick mount of $src at $MOUNT_POINT"
    fi
    cleanup_dead_mounts
    udevadm settle --timeout="$WAIT_S" >/dev/null 2>&1 || true
    for ((i = 0; i <= WAIT_S; i++)); do
        lines="$(list_candidates)" || exit 1
        [ -n "$lines" ] && break
        [ "$i" -lt "$WAIT_S" ] && sleep 1
    done
    [ -n "$lines" ] || { echo "no supported USB stick present"; exit 3; }
    while IFS=$'\t' read -r key dev disk fstype size rwok label uuid ror mat; do
        [ -n "$key" ] || continue
        [ "$label" = - ] && label=""
        [ "$uuid" = - ] && uuid=""
        [ "$ror" = - ] && ror=""
        if [ "$mat" != - ]; then n_have=$((n_have + 1)); continue; fi
        if is_ejected "$disk" "$uuid"; then
            echo "skip $dev: ejected - re-plug it (or press Mount USB stick in the web UI)"; continue
        fi
        mountpoint -q "$MOUNT_POINT/$key" 2>/dev/null && key="${key}-${dev##*/}"   # cloned stick, same UUID
        mount_one "$key" "$dev" "$fstype" "$size" "$label" "$uuid" "$ror" && n_new=$((n_new + 1))
    done <<<"$lines"
    [ $((n_new + n_have)) -gt 0 ] || { echo "no USB stick mounted"; exit 3; }
    echo "$n_new stick(s) mounted now, $n_have already mounted under $MOUNT_POINT"
}

# umount_one DIR: sync + unmount one stick; remember it as ejected (until it is re-plugged)
umount_one() {
    local mp="$1" src key="${1##*/}"
    src="$(findmnt -no SOURCE "$mp" 2>/dev/null | head -n 1)"
    sync
    if umount "$mp"; then
        sync
        [ -n "$src" ] && [ -b "$src" ] && record_ejected "$src" "$key"
        echo "unmounted $src ($key) - safe to remove"
    elif [ -n "$src" ] && [ ! -e "$src" ]; then
        umount -l "$mp" && echo "stick $src was already removed; detached the dead mount"
    else
        echo "umount of $mp failed (busy?); open files:" >&2
        command -v fuser >/dev/null && fuser -vm "$mp" >&2
        return 1
    fi
    rmdir "$mp" 2>/dev/null
    rm -f "$RUN_DIR/$key.info"
    return 0
}

cmd_umount() {
    need_root
    load_conf
    svc_ids
    ensure_run_dirs
    local req mp n=0 rc=0
    req="$(read_request eject)" || req=all
    sync
    if [ "$req" = all ] && mountpoint -q "$MOUNT_POINT"; then   # old single-stick mount
        umount "$MOUNT_POINT" && n=$((n + 1)) || rc=1
    fi
    while IFS= read -r mp; do
        [ -n "$mp" ] || continue
        [ "$req" = all ] || [ "${mp##*/}" = "$req" ] || continue
        n=$((n + 1))
        umount_one "$mp" || rc=1
    done < <(our_mounts)
    [ "$n" -gt 0 ] || echo "nothing mounted under $MOUNT_POINT$([ "$req" != all ] && echo " for stick $req")"
    exit "$rc"
}

cmd_status() {
    load_conf
    local mp
    echo "label: $LABEL  mount point: $MOUNT_POINT/<stick>  config: $CONF"
    echo "mounted sticks:"
    while IFS= read -r mp; do
        [ -n "$mp" ] || continue
        echo "  $(findmnt -no SOURCE,FSTYPE,OPTIONS "$mp" | head -n 1)  ->  $mp"
        df -h "$mp" | tail -n 1 | sed 's/^/    /'
        [ -r "$RUN_DIR/${mp##*/}.info" ] && grep -E '^(REASON|RO_REASON|FSCK)=.' "$RUN_DIR/${mp##*/}.info" | sed 's/^/    /'
    done < <(our_mounts)
    echo "detected USB devices (eligible: KEY DEV DISK FSTYPE BYTES RW LABEL UUID RO_REASON MOUNTED_AT):"
    list_candidates 2>&1 | sed 's/^/  /'
    [ -s "$RUN_DIR/ejected" ] && { echo "ejected (not remounted until re-plugged):"; sed 's/^/  /' "$RUN_DIR/ejected"; }
    return 0
}

camera_id_default() {
    local id=""
    if [ -n "$CONFIG" ] && [ -r "$CONFIG" ]; then
        id="$(sed -nE 's/^camera_id:[[:space:]]*["'\'']?([A-Za-z0-9._-]+).*/\1/p' "$CONFIG" | head -n 1)"
    fi
    [ -n "$id" ] || id="$(hostname | tr -c 'A-Za-z0-9_-\n' '-')"
    echo "$id"
}

cmd_prepare() {
    need_root
    load_conf
    local dev="" yes=0 camera_id="" disk size model part ans tmpmnt
    while [ $# -gt 0 ]; do
        case "$1" in
            --label) LABEL="${2:?--label needs a value}"; shift ;;
            --camera-id) camera_id="${2:?--camera-id needs a value}"; shift ;;
            --yes) yes=1 ;;
            /dev/*) dev="$1" ;;
            *) die "unknown argument: $1" 2 ;;
        esac
        shift
    done
    [ -n "$dev" ] || die "usage: usb_storage.sh prepare /dev/sdX [--label TRELLIS] [--camera-id ID] [--yes]" 2
    [ "$LABEL" = any ] && LABEL="TRELLIS"   # a volume label for the new filesystem (optional convention)
    [[ "$LABEL" =~ ^[A-Za-z0-9_-]{1,11}$ ]] || die "label must be 1-11 letters, digits, '_' or '-'" 2
    [ -n "$camera_id" ] || camera_id="$(camera_id_default)"
    [[ "$camera_id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] || die "invalid camera id: $camera_id" 2
    command -v mkfs.exfat >/dev/null || die "mkfs.exfat missing: sudo apt install exfatprogs"
    [ -b "$dev" ] || die "$dev is not a block device" 4
    [ "$(lsblk -ndo TYPE "$dev" 2>/dev/null)" = "disk" ] || die "give the WHOLE stick (e.g. /dev/sda), not a partition" 4
    check_usb "$dev" || exit 4
    disk="${dev#/dev/}"
    if lsblk -nro MOUNTPOINT "$dev" | grep -q .; then
        lsblk -o NAME,SIZE,MOUNTPOINT "$dev" >&2
        die "a partition of $dev is mounted - eject it first (web UI 'Eject USB stick' or: sudo trellis-usb umount)" 4
    fi
    size="$(lsblk -ndo SIZE "$dev")"
    model="$(lsblk -ndo VENDOR,MODEL "$dev" | xargs)"
    echo "======================================================================"
    echo "  ABOUT TO ERASE EVERYTHING ON $dev"
    echo "  ${model:-unknown model}, $size"
    echo "  New layout: 1 partition, exFAT, label $LABEL, camera_id $camera_id"
    echo "======================================================================"
    lsblk -o NAME,SIZE,FSTYPE,LABEL,MODEL "$dev"
    if [ "$yes" != 1 ]; then
        printf 'Type the device name (%s) to erase it, anything else aborts: ' "$disk"
        read -r ans || ans=""
        [ "$ans" = "$disk" ] || die "aborted, nothing changed"
    fi
    wipefs -a "$dev" >/dev/null || die "wipefs failed"
    printf 'label: dos\n,,7\n' | sfdisk -q "$dev" || die "partitioning failed"
    udevadm settle --timeout=10 >/dev/null 2>&1 || true
    partprobe "$dev" 2>/dev/null || true
    part="$(part_name "$dev")"
    for _ in 1 2 3 4 5; do [ -b "$part" ] && break; sleep 1; done
    [ -b "$part" ] || die "partition $part did not appear"
    mkfs.exfat -L "$LABEL" "$part" || die "mkfs.exfat failed"
    tmpmnt="$(mktemp -d)"
    mount -t exfat "$part" "$tmpmnt" || die "test mount failed"
    mkdir -p "$tmpmnt/trellis-data/$camera_id"
    printf 'Trellis Cam photo stick. Photos: trellis-data/<camera_id>/YYYY-MM-DD/\nEject it from the web UI (Status -> Eject USB stick) before pulling it out.\ncamera_id=%s\n' \
        "$camera_id" >"$tmpmnt/TRELLIS_CAMERA.txt"
    sync
    umount "$tmpmnt" && rmdir "$tmpmnt"
    udevadm trigger --action=add "$part" >/dev/null 2>&1 || true
    echo "Done: $part is exFAT, label $LABEL, marker TRELLIS_CAMERA.txt (camera_id=$camera_id)."
    echo "(Formatting is optional - the camera also uses sticks as they come.) It is mounted within a few"
    echo "seconds; otherwise: sudo trellis-usb mount"
}

main() {
    local cmd="${1:-}"
    [ $# -gt 0 ] && shift
    case "$cmd" in
        prepare) cmd_prepare "$@" ;;
        mount) [ $# -eq 0 ] || die "mount takes no arguments" 2; cmd_mount ;;
        umount|unmount|eject) [ $# -eq 0 ] || die "umount takes no arguments" 2; cmd_umount ;;
        status) cmd_status ;;
        -h|--help|help|"") sed -n '2,46p' "$0" | sed 's/^# \{0,1\}//'; [ -n "$cmd" ] ;;
        *) die "unknown command: $cmd (mount | umount | status | prepare)" 2 ;;
    esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
    exit $?
fi
