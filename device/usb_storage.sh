#!/usr/bin/env bash
# Trellis Cam - USB-stick photo storage helper (Raspberry Pi OS Bookworm, Pi 5 / Pi 4).
#
# Usage:
#   sudo bash device/usb_storage.sh prepare /dev/sdX [--label TRELLIS] [--camera-id ID] [--yes]
#       ERASES the whole stick /dev/sdX: one MBR partition, exFAT, volume label TRELLIS, plus a
#       TRELLIS_CAMERA.txt marker with the camera_id and an empty trellis-data/<camera_id>/ folder.
#       Refuses anything that is not a USB mass-storage disk, the disk the Pi booted from, and
#       disks with mounted partitions. You must type the device name to confirm (--yes skips that).
#   sudo trellis-usb mount     mount the stick with the configured label at the mount point
#   sudo trellis-usb umount    sync + unmount it ("safe to remove"); cleans up the dead mount of a
#                              stick that was pulled out without ejecting
#   trellis-usb status         show what is mounted / plugged in
#
# install.sh --usb-storage installs this script as /usr/local/sbin/trellis-usb, writes
# /etc/trellis/usb.conf (LABEL, MOUNT_POINT, SVC_USER, SVC_GROUP, CONFIG), a udev rule that
# starts trellis-usb-mount.service when a USB partition with that label appears, and a sudoers
# rule that lets the service user run exactly "trellis-usb mount" and "trellis-usb umount".
#
# Mount options (exFAT): rw,nosuid,nodev,noexec,noatime,uid=<svc>,gid=<svc>,umask=0022,errors=remount-ro
#   No "sync": with sync every write() becomes a synchronous FAT/bitmap update, which multiplies
#   flash writes (wear) and makes 25-30 MB DNGs very slow on cheap sticks. Instead the camera
#   service fsyncs every photo, sidecar and CSV row (and the directory after each rename) and
#   "Eject" syncs + unmounts, so at most the photo being written is lost on a power cut.
#   ("flush" is a vfat-only option; it is used if the stick is FAT32.)
#
# Formatting on Windows instead: File Explorer -> right-click the stick -> Format... ->
#   File system "exFAT", Allocation unit size "Default", Volume label "TRELLIS", Quick Format -> Start.
#   (Or PowerShell: Format-Volume -DriveLetter E -FileSystem exFAT -NewFileSystemLabel TRELLIS)
#   The camera writes TRELLIS_CAMERA.txt itself the first time it mounts the stick.
#   macOS: Disk Utility -> Erase -> Name TRELLIS, Format ExFAT, Scheme Master Boot Record.
#
# Exit codes: 0 ok, 1 error, 2 usage, 3 no stick with the label present (mount), 4 refused
# (not a USB disk / boot disk / mounted), 5 something else is mounted at the mount point.
set -uo pipefail

CONF="${TRELLIS_USB_CONF:-/etc/trellis/usb.conf}"
LABEL="TRELLIS"
MOUNT_POINT="/media/trellis-usb"
SVC_USER=""
SVC_GROUP=""
CONFIG=""
WAIT_S=5

die() { echo "error: $*" >&2; exit "${2:-1}"; }

# valid_label LABEL: 1-11 characters of letters, digits, '_' or '-' (exFAT max 11)
valid_label() { [[ "$1" =~ ^[A-Za-z0-9_-]{1,11}$ ]]; }

# valid_mount_point PATH: absolute, safe characters, no '..', not a system directory
valid_mount_point() {
    [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ ]] || return 1
    [[ "/$1/" == *"/../"* || "/$1/" == *"/./"* ]] && return 1
    case "${1%/}" in /|/media|/mnt|/boot|/boot/firmware|/home|/root|/etc|/usr|/var|/opt|/tmp) return 1 ;; esac
    return 0
}

# part_name DISK: first partition of a whole-disk node (/dev/sda -> /dev/sda1, /dev/nvme0n1 -> ...p1)
part_name() { if [[ "$1" =~ [0-9]$ ]]; then echo "${1}p1"; else echo "${1}1"; fi; }

# mount_opts FSTYPE UID GID: the mount options used for the photo stick
mount_opts() {
    local base="rw,nosuid,nodev,noexec,noatime"
    case "$1" in
        exfat) echo "$base,uid=$2,gid=$3,umask=0022,errors=remount-ro" ;;
        vfat)  echo "$base,uid=$2,gid=$3,umask=0022,flush,errors=remount-ro" ;;
        *)     echo "$base" ;;
    esac
}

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
    valid_label "$LABEL" || die "invalid LABEL in $CONF: $LABEL"
    valid_mount_point "$MOUNT_POINT" || die "invalid MOUNT_POINT in $CONF: $MOUNT_POINT"
}

need_root() { [ "$(id -u)" -eq 0 ] || die "run as root (sudo)"; }

# parent_disk DEV: whole-disk name (sda) of a partition or disk node
parent_disk() {
    local pk
    pk="$(lsblk -ndo PKNAME "$1" 2>/dev/null | head -n 1)"
    if [ -n "$pk" ]; then echo "$pk"; else lsblk -ndo NAME "$1" 2>/dev/null | head -n 1; fi
}

# boot_disks: whole-disk names holding / and /boot/firmware (never touched)
boot_disks() {
    local m src
    for m in / /boot/firmware /boot; do
        src="$(findmnt -no SOURCE "$m" 2>/dev/null | head -n 1)"
        [ -n "$src" ] && [ -b "$src" ] && parent_disk "$src"
    done | sort -u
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

find_dev() {
    local i link="/dev/disk/by-label/$LABEL"
    udevadm settle --timeout="$WAIT_S" >/dev/null 2>&1 || true
    for ((i = 0; i < WAIT_S; i++)); do
        [ -e "$link" ] && { readlink -f "$link"; return 0; }
        sleep 1
    done
    [ -e "$link" ] && { readlink -f "$link"; return 0; }
    return 1
}

cmd_mount() {
    need_root
    load_conf
    local dev cur fstype uid gid opts
    dev="$(find_dev)" || { echo "no USB stick with label $LABEL present"; exit 3; }
    check_usb "$dev" || exit 4
    if mountpoint -q "$MOUNT_POINT"; then
        cur="$(readlink -f "$(findmnt -no SOURCE "$MOUNT_POINT" | head -n 1)")"
        if [ "$cur" = "$dev" ]; then echo "already mounted: $dev on $MOUNT_POINT"; exit 0; fi
        if [ ! -e "$cur" ]; then
            umount -l "$MOUNT_POINT" 2>/dev/null || true   # dead mount of a stick pulled out without eject
        else
            die "$MOUNT_POINT already has $cur mounted" 5
        fi
    fi
    fstype="$(blkid -o value -s TYPE "$dev" 2>/dev/null)"
    [ -n "$fstype" ] || die "cannot read the filesystem type of $dev"
    case "$fstype" in exfat|vfat|ext4|ext3|ext2) ;; *) die "unsupported filesystem $fstype on $dev (format it exFAT)" ;; esac
    uid=0 gid=0
    if [ -n "$SVC_USER" ]; then
        uid="$(id -u "$SVC_USER" 2>/dev/null)" || die "no such user $SVC_USER"
        gid="$(getent group "${SVC_GROUP:-$SVC_USER}" | cut -d: -f3)"
        [ -n "$gid" ] || gid="$(id -g "$SVC_USER")"
    fi
    # Quick automatic repair first: exFAT has no journal, a power cut can leave it dirty.
    case "$fstype" in
        exfat) command -v fsck.exfat >/dev/null && timeout 300 fsck.exfat -p "$dev" ;;
        vfat)  command -v fsck.vfat >/dev/null && timeout 300 fsck.vfat -a "$dev" ;;
        ext*)  timeout 300 fsck -p "$dev" ;;
    esac
    rc=$?
    [ "$rc" -le 1 ] || echo "warning: fsck of $dev exited with $rc (mounting anyway)" >&2
    opts="$(mount_opts "$fstype" "$uid" "$gid")"
    install -d -m 0755 -o root -g root "$MOUNT_POINT"
    mount -t "$fstype" -o "$opts" "$dev" "$MOUNT_POINT" || die "mount $dev failed"
    if [[ "$fstype" == ext* ]] && [ -n "$SVC_USER" ]; then
        install -d -o "$uid" -g "$gid" "$MOUNT_POINT/trellis-data"
    fi
    echo "mounted $dev ($fstype, label $LABEL) on $MOUNT_POINT"
}

cmd_umount() {
    need_root
    load_conf
    local src
    if ! mountpoint -q "$MOUNT_POINT"; then echo "nothing mounted on $MOUNT_POINT"; exit 0; fi
    src="$(findmnt -no SOURCE "$MOUNT_POINT" | head -n 1)"
    sync
    if umount "$MOUNT_POINT"; then
        sync
        echo "unmounted $src - safe to remove"
    elif [ ! -e "$src" ]; then
        umount -l "$MOUNT_POINT" && echo "stick $src was already removed; detached the dead mount"
    else
        echo "umount failed (busy?); open files:" >&2
        command -v fuser >/dev/null && fuser -vm "$MOUNT_POINT" >&2
        exit 1
    fi
}

cmd_status() {
    load_conf
    echo "label: $LABEL  mount point: $MOUNT_POINT  config: $CONF"
    if [ -e "/dev/disk/by-label/$LABEL" ]; then
        echo "device with label $LABEL: $(readlink -f "/dev/disk/by-label/$LABEL")"
    else
        echo "no device with label $LABEL plugged in"
    fi
    if mountpoint -q "$MOUNT_POINT"; then
        findmnt -no SOURCE,FSTYPE,OPTIONS "$MOUNT_POINT"
        df -h "$MOUNT_POINT" | tail -n 1
    else
        echo "not mounted"
    fi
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
    valid_label "$LABEL" || die "label must be 1-11 letters, digits, '_' or '-'" 2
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
    echo "If USB storage is installed (install.sh --usb-storage) the camera mounts it within a few seconds;"
    echo "otherwise: sudo trellis-usb mount"
}

main() {
    local cmd="${1:-}"
    [ $# -gt 0 ] && shift
    case "$cmd" in
        prepare) cmd_prepare "$@" ;;
        mount) [ $# -eq 0 ] || die "mount takes no arguments" 2; cmd_mount ;;
        umount|unmount|eject) [ $# -eq 0 ] || die "umount takes no arguments" 2; cmd_umount ;;
        status) cmd_status ;;
        -h|--help|help|"") sed -n '2,34p' "$0" | sed 's/^# \{0,1\}//'; [ -n "$cmd" ] ;;
        *) die "unknown command: $cmd (prepare | mount | umount | status)" 2 ;;
    esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
    exit $?
fi
