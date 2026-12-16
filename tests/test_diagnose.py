"""Tests for device/diagnose.sh (syntax, line endings, redaction, throttle decoding).

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_diagnose*.py"

Needs a bash (Git Bash on Windows). The script is sourced, not executed: its main() only runs
when it is invoked directly, so the pure helpers (redact, decode_throttled) can be tested here.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "device" / "diagnose.sh"


def _find_bash():
    # On Windows prefer Git Bash: C:\Windows\System32\bash.exe is the WSL launcher, which
    # cannot see Windows paths the same way (and may not have a distro installed).
    candidates = []
    if os.name == "nt":
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     os.path.expandvars(r"%LOCALAPPDATA%\Programs")):
            candidates.append(os.path.join(root, "Git", "bin", "bash.exe"))
        git = shutil.which("git")
        if git:
            candidates.append(str(Path(git).resolve().parent.parent / "bin" / "bash.exe"))
    found = shutil.which("bash")
    if found and not (os.name == "nt" and "system32" in found.lower()):
        candidates.append(found)
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


BASH = _find_bash()
SCRIPT_ARG = SCRIPT.as_posix()  # Git Bash understands C:/... paths


def run_bash(code: str, stdin: str = "") -> subprocess.CompletedProcess:
    """Source diagnose.sh, then run CODE. The script path is passed as $1."""
    return subprocess.run(
        [BASH, "-c", 'source "$1" || exit 99\n' + code, "bash", SCRIPT_ARG],
        input=stdin.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )


class FileTests(unittest.TestCase):
    def test_no_cr_characters(self):
        self.assertNotIn(b"\r", SCRIPT.read_bytes(), "diagnose.sh must have LF line endings")

    def test_shebang_and_strict_mode(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("set -uo pipefail", text)
        self.assertNotIn("set -e", text)  # diagnostics must continue past failures
        self.assertIn('if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then', text)

    def test_never_reads_ble_conf(self):
        # The PIN file may only be stat'ed, never cat'ed / copied.
        text = SCRIPT.read_text(encoding="utf-8")
        for bad in ('cat "$BLE_CONF"', '<"$BLE_CONF"', 'copy_file "$BLE_CONF"', "--show-secrets", " -s -g "):
            self.assertFalse(bad in text, f"diagnose.sh contains {bad!r}")


@unittest.skipUnless(BASH, "bash (Git Bash) not found")
class BashTests(unittest.TestCase):
    def test_syntax(self):
        r = subprocess.run([BASH, "-n", SCRIPT_ARG], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))

    def test_sourcing_does_not_run_main(self):
        r = run_bash("echo sourced-ok")
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertEqual(r.stdout.decode().strip(), "sourced-ok")

    def redact(self, text: str) -> str:
        r = run_bash("redact", stdin=text)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return r.stdout.decode("utf-8")

    def test_redacts_secrets(self):
        secrets = ["hunter2pass", "123456", "s3cr3tPSK", "abcdef0123", "tok-9999", "sekrit",
                   "two words here", "77665544", "jsonpin42", "wpapass1"]
        sample = "\n".join([
            # nmcli -f all connection show trellis-hotspot (as if secrets were shown)
            "802-11-wireless-security.psk:            hunter2pass",
            "802-11-wireless-security.wep-key0:       abcdef0123",
            "802-11-wireless-security.leap-password:  sekrit",
            # nmcli -t (terse) form
            "802-11-wireless-security.psk:s3cr3tPSK",
            # wpa_supplicant / hostapd
            '\tpsk="wpapass1"',
            "wpa_passphrase=77665544",
            # YAML / INI
            "password: x-hunter2pass",
            "  api_token: tok-9999",
            "pin = 123456",
            "secret: two words here",
            # JSON
            '{"camera_id": "cam1", "pin": "jsonpin42"}',
            # journal line containing hotspot.sh output
            "Dec 14 10:00:01 trellis trellis-ble[812]:   Password:      hunter2pass",
        ]) + "\n"
        out = self.redact(sample)
        for s in secrets:
            self.assertNotIn(s, out, f"secret {s!r} leaked:\n{out}")
        self.assertEqual(len(out.splitlines()), len(sample.splitlines()))
        self.assertGreaterEqual(out.count("<REDACTED>"), 12)
        # keys and surrounding structure survive
        self.assertIn("802-11-wireless-security.psk:", out)
        self.assertIn("pin = <REDACTED>", out)
        self.assertIn('"camera_id": "cam1"', out)
        self.assertIn("trellis-ble[812]:   Password:", out)

    def test_keeps_ordinary_lines(self):
        keep = "\n".join([
            "802-11-wireless-security.key-mgmt:       wpa-psk",
            "802-11-wireless-security.psk-flags:      0 (none)",
            "802-11-wireless.ssid:                    Trellis-cam1",
            "ipv4.addresses:                          10.42.0.1/24",
            "camera_id: trellis-01",
            "  interval_seconds: 600",
            "  min_free_mb: 500",
            "dtoverlay=i2c-rtc,ds3231",
            "dtparam=i2c_arm=on",
            "camera_auto_detect=1",
            "[    3.141] pinctrl-bcm2835 3f200000.gpio: initialized",
            "Dec 14 10:00:01 trellis trellis-cam[700]: captured 2026-12-14/cam_20261214T100000Z.jpg (schedule)",
            "throttled=0x0",
            "bypass the spinner; tokens are fine in prose",
        ]) + "\n"
        self.assertEqual(self.redact(keep), keep)

    def test_redact_is_idempotent(self):
        once = self.redact("pin = 123456\npassword: abc\n")
        self.assertEqual(self.redact(once), once)

    def decode(self, value: str) -> str:
        r = run_bash('decode_throttled "$2"'.replace("$2", value))
        return r.stdout.decode().strip()

    def test_decode_throttled(self):
        self.assertEqual(self.decode("throttled=0x0"), "ok")
        self.assertEqual(self.decode("0x0"), "ok")
        self.assertEqual(self.decode("throttled=0x50000"), "undervoltage-occurred throttled-occurred")
        self.assertEqual(self.decode("throttled=0x50005"),
                         "undervoltage-now throttled-now undervoltage-occurred throttled-occurred")
        self.assertEqual(self.decode("0x80008"), "temp-limit-now temp-limit-occurred")
        self.assertEqual(self.decode("0xF000F"),
                         "undervoltage-now freq-capped-now throttled-now temp-limit-now "
                         "undervoltage-occurred freq-capped-occurred throttled-occurred temp-limit-occurred")
        self.assertEqual(self.decode("garbage"), "unknown")

    def days_left(self, *args) -> str:
        r = run_bash("estimate_days_left " + " ".join(f"'{a}'" for a in args))
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return r.stdout.decode().strip()

    def test_estimate_days_left(self):
        gib = 1024 * 1024 * 1024
        # 1.75 GiB written in the first 12 h -> 3584 MB/day; 20000 MB free, 500 MB reserve -> 5 days
        self.assertEqual(self.days_left(20000, int(1.75 * gib), 12 * 3600, 500), "5 3584")
        # whole day: 3.5 GiB/day, 100 GB free -> 27 days
        self.assertEqual(self.days_left(100000, int(3.5 * gib), 86400, 0), "27 3584")
        # very early in the day: at least 1 h is assumed
        self.assertEqual(self.days_left(86400, 1024 * 1024, 60, 0), "3600 24")
        # below the reserve -> 0 days
        self.assertEqual(self.days_left(400, gib, 86400, 500), "0 1024")
        # nothing written today / bad input -> no estimate
        self.assertEqual(self.days_left(20000, 0, 3600, 500), "")
        self.assertEqual(self.days_left("?", gib, 3600, 500), "")
        self.assertEqual(self.days_left(20000, gib, "", 500), "")

    def test_data_section_reports_dng(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for needle in ("-name '*.dng'", "camera.raw.enabled=$CFG_RAW", "Disk days left (RAW on)",
                       'raw_enabled=" + clean(bool(g("camera", "raw", "enabled"', "-lt 14"):
            self.assertIn(needle, text)

    def test_camera_error_lines_ignores_pi5_iommu_attach(self):
        dmesg = "\n".join([
            # normal Pi 5 boot lines (seen on a working CM3 Wide, 6.12 kernel)
            "[    2.454428] rp1-cfe 1f00110000.csi: bcm2712_iommu_probe_device: MMU 1000005280.iommu",
            "[    2.464336] pispbe 1000880000.pisp_be: bcm2712_iommu_probe_device: MMU 1000005100.iommu",
            "[    2.500000] imx708 6-001a: camera module ID 0x0301",
            # a real fault
            "[    3.100000] imx708 6-001a: failed to read chip id 708, with error -5",
        ]) + "\n"
        r = run_bash("camera_error_lines", stdin=dmesg)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        lines = r.stdout.decode("utf-8").splitlines()
        self.assertEqual(lines, ["[    3.100000] imx708 6-001a: failed to read chip id 708, with error -5"])

    def test_camera_error_lines_empty_is_ok(self):
        r = run_bash("camera_error_lines", stdin="[    1.0] usb 1-1: new device\n")
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertEqual(r.stdout.decode("utf-8").strip(), "")

    def test_is_bcm2712(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            pi5 = Path(d) / "pi5"
            pi4 = Path(d) / "pi4"
            pi5.write_bytes(b"raspberrypi,5-model-b\0brcm,bcm2712\0")
            pi4.write_bytes(b"raspberrypi,4-model-b\0brcm,bcm2711\0")
            for path, expect in ((pi5, "yes"), (pi4, "no"), (Path(d) / "missing", "no")):
                r = run_bash(f'DT_COMPATIBLE="{path.as_posix()}"; is_bcm2712 && echo yes || echo no')
                self.assertEqual(r.stdout.decode().strip(), expect, path.name)

    def published(self, journal: str) -> str:
        r = run_bash("avahi_published_name", stdin=journal)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return r.stdout.decode("utf-8").strip()

    def test_avahi_published_name(self):
        ok = "Server startup complete. Host name is Trellis-CAM1.local. Local service cookie is 3141592.\n"
        self.assertEqual(self.published(ok), "Trellis-CAM1.local")
        # After a hotspot -> Wi-Fi switch (seen on a real Pi 5): the conflict renames the host.
        conflict = ok + "Joining mDNS multicast group on interface wlan0.IPv4 with address 192.168.1.20.\n" \
                        "Host name conflict, retrying with Trellis-CAM1-2\n"
        self.assertEqual(self.published(conflict), "Trellis-CAM1-2.local")
        renamed = conflict + "Server startup complete. Host name is Trellis-CAM1-2.local. Local service cookie is 1.\n"
        self.assertEqual(self.published(renamed), "Trellis-CAM1-2.local")
        # Restarted avahi-daemon: the real name again.
        self.assertEqual(self.published(renamed + ok), "Trellis-CAM1.local")
        self.assertEqual(self.published("Network interface enumeration completed.\n"), "")

    def test_avahi_name_matches(self):
        def m(host, pub):
            return run_bash(f'avahi_name_matches "{host}" "{pub}" && echo y || echo n').stdout.decode().strip()
        self.assertEqual(m("Trellis-CAM1", "Trellis-CAM1.local"), "y")
        self.assertEqual(m("Trellis-CAM1", "trellis-cam1.local"), "y")
        self.assertEqual(m("Trellis-CAM1", "Trellis-CAM1-2.local"), "n")
        self.assertEqual(m("Trellis-CAM1", ""), "n")

    def test_checks_network_helper_and_avahi(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for needle in ('NET_HELPER="/usr/local/sbin/trellis-net"', 'NET_SUDOERS="/etc/sudoers.d/trellis-net"',
                       '"Network helper"', '"Network sudoers rule"', "sudo systemctl restart avahi-daemon",
                       "journalctl -u avahi-daemon -b"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
