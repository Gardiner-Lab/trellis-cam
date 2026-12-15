"""Tests for USB-stick photo storage (device/trellis_cam/usb_storage.py + CaptureService + web).

Sticks are simulated with temp dirs: usb_storage.list_sticks / candidate_devices / helper_info /
run_helper / probe_stick (and capture._disk_free_mb) are patched, so everything runs on Windows. Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_usb*.py"
"""

from __future__ import annotations

import csv
import errno
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))

import yaml  # noqa: E402

from trellis_cam import capture as capture_mod  # noqa: E402
from trellis_cam import config as config_mod  # noqa: E402
from trellis_cam import usb_storage  # noqa: E402
from trellis_cam import web  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402
from trellis_cam.capture import CaptureService, validate_config  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from test_diagnose import BASH  # Git Bash finder shared with the diagnose tests
except ImportError:  # pragma: no cover
    BASH = None


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()



def photo_rels(root) -> set:
    """Photo paths relative to a medium dir (flat "name.jpg" + legacy "YYYY-MM-DD/name.jpg")."""
    return {p.rel for p in usb_storage.iter_photos(root)}


def jpgs(root) -> list:
    return [Path(root) / p.rel for p in usb_storage.iter_photos(root)]

def rows(path: Path) -> list:
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class FakeStick:
    """One simulated stick: a temp dir under the mount root, 'mounted' while ``mounted`` is True."""

    def __init__(self, root: Path, key: str, label="TRELLIS", uuid="AB12-CD34", device="/dev/sda1",
                 fstype="exfat", free_mb=None, size_mb=None):
        self.root, self.key, self.label, self.uuid, self.device, self.fstype = root, key, label, uuid, device, fstype
        self.free_mb, self.size_mb = free_mb, size_mb
        self.mounted = True
        self._present = True
        self.read_only = False
        self.ejected = False  # the helper's "ejected" record: not remounted until re-plugged
        (root / key).mkdir(parents=True, exist_ok=True)

    @property
    def present(self):
        return self._present

    @present.setter
    def present(self, value):
        if value and not self._present:
            self.ejected = False  # re-plugged
        self._present = value

    @property
    def dir(self) -> Path:
        return self.root / self.key


class FakeUsb:
    """Simulated sticks + root helper. Attribute access without a stick (``mounted``, ``present``,
    ``read_only``, ``label``, ``uuid``) goes to the first stick (the single-stick tests)."""

    def __init__(self, root: Path):
        self.root = root
        self.sticks = []
        self.calls = []
        self.umount_ok = True
        self.extra_candidates = []

    def add(self, key, **kw) -> FakeStick:
        s = FakeStick(self.root, key, **kw)
        self.sticks.append(s)
        return s

    def stick(self, key) -> FakeStick:
        return next(s for s in self.sticks if s.key == key)

    def __getattr__(self, name):
        if name in ("mounted", "present", "read_only", "label", "uuid", "free_mb", "size_mb"):
            return getattr(self.__dict__["sticks"][0], name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        if name in ("mounted", "present", "read_only", "label", "uuid", "free_mb", "size_mb"):
            setattr(self.sticks[0], name, value)
        else:
            object.__setattr__(self, name, value)

    # -- patched usb_storage functions
    def list_sticks(self, mount_root):
        return [{"key": s.key, "mount_point": str(s.dir), "device": s.device, "device_present": s.present,
                 "fstype": s.fstype, "options": ["ro" if s.read_only else "rw", "noatime"], "label": s.label,
                 "uuid": s.uuid} for s in self.sticks if s.mounted]

    def candidate_devices(self, label, mount_root):
        el, ex = [], []
        for s in self.sticks:
            if not s.present:
                continue
            c = {"path": s.device, "disk": s.device.rstrip("0123456789"), "key": s.key, "fstype": s.fstype,
                 "label": s.label, "uuid": s.uuid, "size": 64 * 10 ** 9, "ro": False, "rw_ok": True, "ro_reason": None,
                 "mounted_at": str(s.dir) if s.mounted else None}
            (el if usb_storage.label_matches(label, s.label) else ex).append(c)
        return {"eligible": el + list(self.extra_candidates), "excluded": ex}

    def helper_info(self, key):
        s = next((x for x in self.sticks if x.key == key), None)
        return {"REASON": f"USB stick, {s.fstype}, 59.6 GB, " + (f"label {s.label}" if s.label else "unnamed")} if s else {}

    def probe_stick(self, stick, label):
        st = REAL_PROBE(stick, label)
        s = next((x for x in self.sticks if x.key == stick["key"]), None)
        if s is not None and not st["stale"]:
            if s.free_mb is not None:
                st["free_mb"] = float(s.free_mb)
            if s.size_mb is not None:
                st["size_mb"] = float(s.size_mb)
        return st

    def disk_free(self, path):
        p = str(Path(path).resolve())
        for s in self.sticks:
            if s.free_mb is not None and p.startswith(str(s.dir.resolve())):
                return float(s.free_mb)
        return REAL_DISK_FREE(path)

    def run_helper(self, action, key=None):
        self.calls.append(action)
        if action == "umount":
            if not self.umount_ok:
                return False, "target is busy"
            for s in self.sticks:
                if s.mounted and key in (None, "all", s.key):
                    s.mounted = False
                    s.ejected = s.present
            return True, "unmounted"
        if action == "mount":
            n = 0
            for s in self.sticks:
                if s.mounted and not s.present:
                    s.mounted = False  # dead mount detached
                elif not s.mounted and s.present and (not s.ejected or key == "all"):
                    s.mounted, s.ejected = True, False
                    n += 1
            return (True, "mounted") if n or any(s.mounted for s in self.sticks) else (False, "no stick")
        raise ValueError(action)


REAL_PROBE = usb_storage.probe_stick
REAL_DISK_FREE = capture_mod._disk_free_mb


class UsbTestCase(unittest.TestCase):
    fallback = "sd"
    raw = False
    auto_migrate = False  # the default (true) is tested in TestAutoMigrate; off here so tests stay deterministic
    usb_extra = {}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-usb-"))
        self.sd = self.tmp / "sd"
        self.mnt = self.tmp / "usbmnt"
        self.mnt.mkdir()
        self.usb = FakeUsb(self.mnt)
        self.add_sticks()
        for name in ("list_sticks", "candidate_devices", "helper_info", "run_helper", "probe_stick"):
            p = mock.patch.object(usb_storage, name, getattr(self.usb, name))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(capture_mod, "_disk_free_mb", self.usb.disk_free)
        p.start()
        self.addCleanup(p.stop)
        # Windows temp paths are not /media/...: relax the mount-point whitelist for the tests.
        p = mock.patch.object(usb_storage, "MOUNT_POINT_RE", re.compile(r".+"))
        p.start()
        self.addCleanup(p.stop)
        self.config_path = self.tmp / "config.yaml"
        usb_cfg = {"enabled": True, "mount_point": str(self.mnt), "fallback": self.fallback, "sd_reserve_mb": 0,
                   "auto_migrate": self.auto_migrate}
        usb_cfg.update(self.usb_extra)
        user_cfg = {
            "camera_id": "test-cam",
            "data_dir": str(self.sd),
            "schedule": {"interval_seconds": 600, "skip_dark": {"enabled": False}},
            "camera": {"resolution": [640, 360], "jpeg_quality": 85, "raw": {"enabled": self.raw}},
            "storage": {"min_free_mb": 0, "raw_reserve_mb": 0, "thumbnail_width": 160, "usb": usb_cfg},
            "live": {"width": 320, "height": 180},
        }
        self.write_config(user_cfg)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)

    def add_sticks(self):
        self.usb.add("AB12-CD34")

    def write_config(self, user_cfg):
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(user_cfg, f)

    def tearDown(self):
        self.service.stop()
        for t in (self.service._auto_mig_thread, self.service._mig_thread):
            if t is not None:
                t.join(30)
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stick_dir(self, key) -> Path:
        return self.mnt / key / "trellis-data" / "test-cam"

    @property
    def usb_dir(self) -> Path:
        return self.stick_dir(self.usb.sticks[0].key)

    def events(self, root: Path) -> list:
        return [r["event"] for r in rows(root / "events.csv")]

    def event_rows(self, root: Path, name: str) -> list:
        return [json.loads(r["details"]) for r in rows(root / "events.csv") if r["event"] == name]

    def sidecar(self, root: Path, rec: dict) -> dict:
        with open(root / rec["path"].replace(".jpg", ".json"), encoding="utf-8") as f:
            return json.load(f)

    def wait_migration(self):
        for _ in range(300):
            t = self.service._auto_mig_thread
            if t is not None:
                t.join(30)
            m = self.service._mig_thread
            if m is not None:
                m.join(30)
            if not self.service.migration_status().get("running"):
                return self.service.migration_status()
            time.sleep(0.05)
        self.fail("migration did not finish")


# --------------------------------------------------------------------------- selection


class TestStorageSelection(UsbTestCase):
    def test_capture_goes_to_usb_with_storage_fields(self):
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "usb")
        self.assertTrue((self.usb_dir / rec["path"]).is_file())
        self.assertTrue((self.usb_dir / ".thumbs" / Path(rec["file"]).name).is_file())
        self.assertFalse((self.sd / rec["path"]).exists())
        sc = self.sidecar(self.usb_dir, rec)
        self.assertEqual(sc["storage"], "usb")
        self.assertEqual(sc["volume"], {"label": "TRELLIS", "uuid": "AB12-CD34"})
        r = rows(self.usb_dir / "captures.csv")
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["storage"], r[0]["volume_label"], r[0]["volume_uuid"], r[0]["migrated_utc"]),
                         ("usb", "TRELLIS", "AB12-CD34", ""))
        # the marker is written on first mount; same layout as data_dir on the stick
        self.assertIn("camera_id=test-cam", (self.usb.sticks[0].dir / usb_storage.MARKER_NAME).read_text(encoding="utf-8"))
        self.assertIn("usb_ready", self.events(self.usb_dir))
        st = self.service.status()
        self.assertEqual(st["storage"]["active"], "usb")
        self.assertEqual(st["storage_medium"], "usb")
        self.assertIsNone(st["storage"]["warning"])

    def test_fallback_sd_when_missing(self):
        self.usb.mounted = self.usb.present = False
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        self.assertTrue((self.sd / rec["path"]).is_file())
        self.assertEqual(self.sidecar(self.sd, rec)["storage"], "sd")
        self.assertEqual(rows(self.sd / "captures.csv")[0]["storage"], "sd")
        st = self.service.status()
        self.assertEqual(st["storage"]["active"], "sd")
        self.assertEqual(st["storage"]["warning"], "USB stick missing, saving to SD")
        self.assertEqual(st["storage_warning"], "USB stick missing, saving to SD")
        self.assertIn("usb_lost", self.events(self.sd))  # it was mounted when the service started
        self.assertIsNone(st["error"])  # not required -> a warning only

    def test_required_missing_is_an_error(self):
        self.service.update_config({"storage": {"usb": {"required": True}}})
        self.usb.mounted = self.usb.present = False
        st = self.service.status()
        self.assertIn("required", st["storage"]["error"])
        self.assertEqual(st["error"], st["storage"]["error"])

    def test_read_only_stick_falls_back(self):
        self.usb.read_only = True
        self.service._refresh_usb(force=True)
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        self.assertEqual(self.service.status()["storage"]["warning"], "USB stick read-only, saving to SD")

    def test_explicit_label_restricts(self):
        self.service.update_config({"storage": {"usb": {"label": "LAB1"}}})
        rec = self.service.capture_now("manual")  # the mounted stick is labelled TRELLIS
        self.assertEqual(rec["stored_on"], "sd")
        self.assertIn("is not LAB1", self.service.status()["storage"]["usb"]["reason"])
        self.service.update_config({"storage": {"usb": {"label": "trellis"}}})
        self.assertEqual(self.service.capture_now("manual")["stored_on"], "usb")

    def test_stick_lost_mid_run_logs_event_and_falls_back(self):
        self.service.capture_now("manual")
        self.usb.present = False  # pulled out without eject: stale mount, device gone
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        ev = rows(self.sd / "events.csv")
        lost = [e for e in ev if e["event"] == "usb_lost"]
        self.assertEqual(len(lost), 1)
        self.assertIn("removed without eject", lost[0]["details"])
        # the poller has the helper detach the dead mount (its "mount" also cleans up)
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.assertEqual(self.usb.calls, ["mount"])
        self.assertFalse(self.usb.mounted)

    def test_io_error_on_usb_retries_on_sd(self):
        real = self.service._store
        calls = []

        def failing_store(cfg, ddir, *a, **kw):
            calls.append(kw.get("target", {}).get("medium"))
            if kw.get("target", {}).get("medium") == "usb":
                raise OSError(5, "Input/output error")
            return real(cfg, ddir, *a, **kw)

        with mock.patch.object(self.service, "_store", failing_store):
            rec = self.service.capture_now("manual")
        self.assertEqual(calls, ["usb", "sd"])
        self.assertEqual(rec["stored_on"], "sd")
        self.assertIn("usb_io_error", self.events(self.sd))
        self.assertIn("I/O error", self.service.status()["storage"]["warning"])

    def test_usb_disabled_keeps_old_behaviour(self):
        self.service.update_config({"storage": {"usb": {"enabled": False}}})
        rec = self.service.capture_now("manual")
        self.assertTrue((self.sd / rec["path"]).is_file())
        st = self.service.status()
        self.assertIsNone(st["storage"]["usb"])
        self.assertEqual(st["storage"]["active"], "sd")
        self.assertEqual(st["storage"]["sd"]["pending_migration"], 0)


class TestFallbackSkip(UsbTestCase):
    fallback = "skip"

    def test_skip_logs_no_storage(self):
        self.usb.mounted = self.usb.present = False
        res = self.service.capture_now("schedule")
        self.assertTrue(res["skipped"])
        self.assertEqual(res["reason"], "no_storage")
        r = rows(self.sd / "skipped.csv")
        self.assertEqual([x["reason"] for x in r], ["no_storage"])
        self.assertEqual(jpgs(self.sd), [])
        with self.assertRaises(RuntimeError):
            self.service.capture_now("manual")
        st = self.service.status()
        self.assertEqual(st["storage"]["active"], "none")
        self.assertIn("NOT being saved", st["storage"]["warning"])
        self.assertEqual(st["storage"]["skipped_no_storage_count"], 1)
        self.assertEqual(st["skipped_dark_count"], 0)  # not counted as a dark skip

    def test_usb_present_still_captures(self):
        rec = self.service.capture_now("schedule")
        self.assertEqual(rec["stored_on"], "usb")


# --------------------------------------------------------------------------- eject / resume


class TestEject(UsbTestCase):
    def test_eject_waits_for_capture_and_resumes_on_reinsert(self):
        self.service.capture_now("manual")
        order = []
        started = threading.Event()
        real_capture = self.camera.capture

        def slow_capture(*a, **kw):
            started.set()
            time.sleep(0.6)
            out = real_capture(*a, **kw)
            order.append("capture_done")
            return out

        real_helper = self.usb.run_helper

        def helper(action, key=None):
            order.append(action)
            return real_helper(action, key)

        with mock.patch.object(self.camera, "capture", slow_capture), \
                mock.patch.object(usb_storage, "run_helper", helper):
            t = threading.Thread(target=self.service.capture_now, args=("schedule",))
            t.start()
            self.assertTrue(started.wait(10))
            res = self.service.eject_usb()
            t.join(10)
        self.assertEqual(order, ["capture_done", "umount"])  # in-progress capture finished first
        self.assertTrue(res["safe_to_remove"])
        self.assertEqual(res["photo_count"], 2)
        self.assertTrue(res["last_frame"].endswith(".jpg"))
        ej = [r for r in rows(self.usb_dir / "events.csv") if r["event"] == "usb_eject"]
        self.assertEqual(len(ej), 1)
        self.assertEqual(json.loads(ej[0]["details"])["photo_count"], 2)
        self.assertIn("Safe to remove USB stick 'TRELLIS'", res["message"])
        self.assertIn("usb_eject", self.events(self.sd))  # also recorded on the SD card

        st = self.service.status()["storage"]
        self.assertTrue(st["usb"]["safe_to_remove"])
        self.assertEqual(st["warning"], "USB stick ejected, saving to SD")
        # still plugged in: the poller must NOT remount the ejected stick
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.assertNotIn("mount", self.usb.calls)
        self.assertEqual(self.service.capture_now("manual")["stored_on"], "sd")

        # pulled out, then a stick is inserted again -> mounted by the poller, capture resumes
        self.usb.present = False
        self.service._usb_tick()
        self.assertIn("usb_removed", self.events(self.sd))
        self.usb.present = True
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.assertIn("mount", self.usb.calls)
        ready = [r for r in rows(self.usb_dir / "events.csv") if r["event"] == "usb_ready"]
        self.assertTrue(json.loads(ready[-1]["details"])["resumed"])
        self.assertEqual(self.service.capture_now("manual")["stored_on"], "usb")
        self.assertEqual(self.service.status()["storage"]["sd"]["pending_migration"], 1)

    def test_eject_failure_keeps_using_stick(self):
        self.usb.umount_ok = False
        with self.assertRaises(RuntimeError):
            self.service.eject_usb()
        self.assertTrue(self.service.status()["storage"]["usb"]["usable"])
        self.assertIn("usb_eject_failed", self.events(self.usb_dir))

    def test_mount_after_eject_without_pulling(self):
        self.service.eject_usb()
        self.service.mount_usb()
        self.assertEqual(self.service.capture_now("manual")["stored_on"], "usb")

    def test_eject_when_disabled(self):
        self.service.update_config({"storage": {"usb": {"enabled": False}}})
        with self.assertRaises(ValueError):
            self.service.eject_usb()


# --------------------------------------------------------------------------- migration


class TestMigration(UsbTestCase):
    raw = True

    def make_sd_photos(self, n: int) -> list:
        self.usb.mounted = self.usb.present = False
        self.service._refresh_usb(force=True)
        recs = [self.service.capture_now("manual") for _ in range(n)]
        self.service.log_event("test_marker_event", {"n": n})
        self.usb.mounted = self.usb.present = True
        self.service._refresh_usb(force=True)
        return recs

    def check_consistent(self):
        """Every photo is in exactly one place, and its row is in that medium's captures.csv once."""
        sd_rows = [r["file"] for r in rows(self.sd / "captures.csv")]
        usb_rows = [r["file"] for r in rows(self.usb_dir / "captures.csv")]
        self.assertEqual(len(sd_rows), len(set(sd_rows)))
        self.assertEqual(len(usb_rows), len(set(usb_rows)))
        sd_files = photo_rels(self.sd)
        usb_files = photo_rels(self.usb_dir)
        self.assertEqual(set(sd_rows), sd_files)
        self.assertEqual(set(usb_rows), usb_files)
        self.assertFalse(sd_files & usb_files)
        return sd_files, usb_files

    def test_migration_moves_verifies_and_keeps_csv_consistent(self):
        recs = self.make_sd_photos(3)
        hashes = {r["path"]: sha(self.sd / r["path"]) for r in recs}
        st = self.service.status()["storage"]
        self.assertEqual(st["sd"]["pending_migration"], 3)
        res = self.service.migrate_to_usb()
        self.assertIsNone(res["error"])
        self.assertEqual((res["done"], res["total"]), (3, 3))
        sd_files, usb_files = self.check_consistent()
        self.assertEqual(sd_files, set())
        self.assertEqual(len(usb_files), 3)
        for r in recs:
            self.assertEqual(sha(self.usb_dir / r["path"]), hashes[r["path"]])
            sc = self.sidecar(self.usb_dir, r)
            self.assertEqual(sc["storage"], "sd")  # where it was written
            self.assertEqual(sc["migrated"]["to"], "usb")
            self.assertEqual(sc["migrated"]["sha256"], hashes[r["path"]])
            self.assertEqual(sc["migrated"]["volume_label"], "TRELLIS")
            self.assertTrue((self.usb_dir / r["path"].replace(".jpg", ".dng")).is_file())
            self.assertEqual(sc["migrated"]["dng_sha256"], sha(self.usb_dir / r["path"].replace(".jpg", ".dng")))
        for row in rows(self.usb_dir / "captures.csv"):
            self.assertEqual(row["storage"], "sd")
            self.assertRegex(row["migrated_utc"], r"^\d{4}-\d\d-\d\dT")
        # the small logs follow the photos
        self.assertIn("test_marker_event", self.events(self.usb_dir))
        self.assertFalse((self.sd / "events.csv").exists() and "test_marker_event" in self.events(self.sd))
        self.assertEqual(self.service.status()["storage"]["sd"]["pending_migration"], 0)
        # every photo left the SD card (flat layout: no day folders to clean up)
        self.assertEqual(jpgs(self.sd), [])
        self.assertEqual(list(self.sd.glob("????-??-??")), [])

    def test_interrupted_migration_is_consistent_and_resumable(self):
        self.make_sd_photos(4)
        real = usb_storage.copy_verified
        n = {"jpg": 0}

        def flaky(src, dst):
            if Path(src).suffix == ".jpg" and ".thumbs" not in Path(src).parts:
                n["jpg"] += 1
                if n["jpg"] == 3:
                    raise OSError(28, "No space left on device")
            return real(src, dst)

        with mock.patch.object(usb_storage, "copy_verified", flaky):
            res = self.service.migrate_to_usb()
        self.assertIn("No space left", res["error"])
        self.assertEqual(res["done"], 2)
        sd_files, usb_files = self.check_consistent()
        self.assertEqual((len(sd_files), len(usb_files)), (2, 2))
        self.assertEqual(list(self.usb_dir.rglob("*.part")), [])  # no half-written files left
        res = self.service.migrate_to_usb()
        self.assertIsNone(res["error"])
        sd_files, usb_files = self.check_consistent()
        self.assertEqual((len(sd_files), len(usb_files)), (0, 4))

    def test_crash_between_copy_and_commit_recovers(self):
        recs = self.make_sd_photos(3)
        vol = {"label": "TRELLIS", "uuid": "AB12-CD34"}
        a, b = recs[0], recs[1]
        # A: copied, then "power cut" before the CSV commit (files on both media). The folder
        # argument is "" for flat photos (else a legacy day folder).
        self.service._migrate_one(self.sd, self.usb_dir, os.path.dirname(a["path"]), Path(a["file"]).stem, vol)
        # B: copied and deleted from SD, but the CSV rows were never moved
        self.service._migrate_one(self.sd, self.usb_dir, os.path.dirname(b["path"]), Path(b["file"]).stem, vol)
        for ext in (".jpg", ".dng", ".json"):
            (self.sd / b["path"].replace(".jpg", ext)).unlink()
        res = self.service.migrate_to_usb()
        self.assertIsNone(res["error"])
        sd_files, usb_files = self.check_consistent()
        self.assertEqual((len(sd_files), len(usb_files)), (0, 3))

    def test_conflicting_file_on_stick_is_never_overwritten(self):
        recs = self.make_sd_photos(1)
        dst = self.usb_dir / recs[0]["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"different")
        res = self.service.migrate_to_usb()
        self.assertIn("different content", res["error"])
        self.assertTrue((self.sd / recs[0]["path"]).is_file())  # kept on the SD card
        self.assertEqual(dst.read_bytes(), b"different")

    def test_migration_refused_without_stick(self):
        self.usb.mounted = self.usb.present = False
        with self.assertRaises(RuntimeError):
            self.service.start_migration()


class TestMigrationLayouts(UsbTestCase):
    make_sd_photos = TestMigration.make_sd_photos
    """Flat photos go to the stick's flat folder; legacy day-folder photos keep their day folder
    (old files are never renamed); pot crops (<medium>/pots/<id>/<stem>.jpg) move with them."""

    def test_legacy_day_folder_keeps_its_folder_and_crops_move(self):
        from PIL import Image

        recs = self.make_sd_photos(1)
        flat_stem = Path(recs[0]["file"]).stem
        legacy_stem = "test-cam_20260105T120000Z"
        (self.sd / "2026-01-05").mkdir()
        Image.new("RGB", (32, 18)).save(self.sd / "2026-01-05" / f"{legacy_stem}.jpg")
        (self.sd / "2026-01-05" / f"{legacy_stem}.json").write_text("{}", encoding="utf-8")
        with open(self.sd / "captures.csv", "a", newline="", encoding="utf-8") as f:
            f.write(f"2026-01-05T12:00:00Z,,2026-01-05/{legacy_stem}.jpg,manual\n")
        crops = [self.sd / "pots" / "A1" / f"{flat_stem}.jpg", self.sd / "pots" / "B2" / f"{flat_stem}.jpg"]
        for c in crops:
            c.parent.mkdir(parents=True, exist_ok=True)
            c.write_bytes(b"crop-" + c.parent.name.encode())
        self.assertEqual(usb_storage.list_photos(self.sd), [("2026-01-05", legacy_stem), ("", flat_stem)])
        res = self.service.migrate_to_usb()
        self.assertIsNone(res["error"])
        self.assertEqual(photo_rels(self.usb_dir), {f"{flat_stem}.jpg", f"2026-01-05/{legacy_stem}.jpg"})
        self.assertTrue((self.usb_dir / "2026-01-05" / f"{legacy_stem}.json").is_file())
        for c in crops:
            self.assertFalse(c.exists())
            self.assertEqual((self.usb_dir / c.relative_to(self.sd)).read_bytes(), b"crop-" + c.parent.name.encode())
        self.assertFalse((self.sd / "pots").exists())  # empty pot folders removed
        self.assertFalse((self.sd / "2026-01-05").exists())  # emptied legacy folder removed
        self.assertTrue(self.sd.is_dir())  # never the medium dir itself
        usb_rows = {r["file"] for r in rows(self.usb_dir / "captures.csv")}
        self.assertIn(f"2026-01-05/{legacy_stem}.jpg", usb_rows)
        self.assertIn(f"{flat_stem}.jpg", usb_rows)


class TestPhotoLayoutHelpers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-layout-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stem_utc_and_local_day(self):
        from datetime import datetime, timedelta, timezone

        ts = usb_storage.stem_utc("cam_20261202T233000Z")
        self.assertEqual(ts, datetime(2026, 12, 2, 23, 30, tzinfo=timezone.utc).timestamp())
        self.assertEqual(usb_storage.stem_utc("cam_20261202T233000Z_2"), ts)
        self.assertIsNone(usb_storage.stem_utc("holiday"))
        self.assertEqual(usb_storage.local_day("cam_20261202T233000Z"),
                         datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d"))
        self.assertEqual(usb_storage.local_day("cam_20261202T233000Z", timezone(timedelta(hours=2))), "2026-12-03")
        self.assertEqual(usb_storage.local_day("cam_20261202T233000Z", timezone(timedelta(hours=-5))), "2026-12-02")

    def test_iter_photos_flat_and_legacy(self):
        for name in ("cam_20261202T080000Z.jpg", "cam_20261202T080000Z.json", "cam_20261202T080000Z.dng",
                     "cam_20261201T235900Z_2.jpg", "stray.jpg", "notes.txt"):
            (self.tmp / name).write_bytes(b"x")
        (self.tmp / "2026-11-30").mkdir()
        (self.tmp / "2026-11-30" / "cam_20261130T120000Z.jpg").write_bytes(b"x")
        (self.tmp / "2026-11-30" / "old-name.jpg").write_bytes(b"x")  # legacy: any photo name
        (self.tmp / ".thumbs").mkdir()
        (self.tmp / ".thumbs" / "cam_20261202T080000Z.jpg").write_bytes(b"x")
        (self.tmp / "pots" / "A1").mkdir(parents=True)
        (self.tmp / "pots" / "A1" / "cam_20261202T080000Z.jpg").write_bytes(b"x")
        ps = usb_storage.iter_photos(self.tmp)
        rels = [p.rel for p in ps]
        self.assertEqual(rels, ["2026-11-30/old-name.jpg", "2026-11-30/cam_20261130T120000Z.jpg",
                                "cam_20261201T235900Z_2.jpg", "cam_20261202T080000Z.jpg"])
        flat = ps[-1]
        self.assertEqual((flat.folder, flat.stem, flat.has_json, flat.has_dng), ("", "cam_20261202T080000Z", True, True))
        self.assertEqual(flat.day, usb_storage.local_day(flat.stem))
        self.assertEqual(ps[0].day, "2026-11-30")  # legacy: the folder name
        self.assertEqual(usb_storage.count_photos(self.tmp), 4)
        self.assertEqual(usb_storage.list_photos(self.tmp)[0], ("2026-11-30", "old-name"))
        self.assertEqual([p.rel for p in usb_storage.iter_photos(self.tmp, "2026-11-30")],
                         ["2026-11-30/old-name.jpg", "2026-11-30/cam_20261130T120000Z.jpg"])
        self.assertEqual(usb_storage.photo_rel("", "a", ".json"), "a.json")
        self.assertEqual(usb_storage.photo_rel("2026-11-30", "a"), "2026-11-30/a.jpg")
        self.assertEqual(usb_storage.iter_photos(self.tmp / "missing"), [])


class TestCopyVerified(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_copy_and_verify(self):
        src = self.tmp / "a.bin"
        src.write_bytes(os.urandom(3 * 1024 * 1024 + 17))
        r = usb_storage.copy_verified(src, self.tmp / "out" / "a.bin")
        self.assertTrue(r["copied"])
        self.assertEqual(r["sha256"], sha(src))
        r = usb_storage.copy_verified(src, self.tmp / "out" / "a.bin")  # idempotent
        self.assertFalse(r["copied"])

    def test_verify_failure_leaves_no_file(self):
        src = self.tmp / "a.bin"
        src.write_bytes(b"x" * 1000)
        with mock.patch.object(usb_storage, "sha256_file", return_value=(1000, "0" * 64)):
            with self.assertRaises(usb_storage.VerifyError):
                usb_storage.copy_verified(src, self.tmp / "b.bin")
        self.assertFalse((self.tmp / "b.bin").exists())
        self.assertFalse((self.tmp / "b.bin.part").exists())

    def test_merge_log_csv_is_idempotent(self):
        a, b = self.tmp / "a.csv", self.tmp / "b.csv"
        a.write_text("x,y\n1,2\n3,4\n", encoding="utf-8")
        b.write_text("x,y\n1,2\n", encoding="utf-8")
        self.assertEqual(usb_storage.merge_log_csv(a, b, ["x", "y"]), 1)
        self.assertFalse(a.exists())
        self.assertEqual(rows(b), [{"x": "1", "y": "2"}, {"x": "3", "y": "4"}])

    def test_proc_mounts_parsing(self):
        p = self.tmp / "mounts"
        p.write_text("/dev/sda1 /media/trellis\\040usb exfat rw,noatime,uid=1000 0 0\n", encoding="utf-8")
        m = usb_storage.read_mounts(str(p))
        self.assertEqual(m[0]["mount_point"], "/media/trellis usb")
        self.assertEqual(m[0]["fstype"], "exfat")
        self.assertIn("noatime", m[0]["options"])


# --------------------------------------------------------------------------- status / RAW low disk


class TestStatusAndRaw(UsbTestCase):
    raw = True

    def test_status_fields(self):
        self.service.capture_now("manual")
        st = self.service.status()
        u = st["storage"]["usb"]
        for k in ("label", "uuid", "size_mb", "free_mb", "photo_count", "days_remaining", "fstype",
                  "mounted", "usable", "safe_to_remove", "mount_point", "fallback", "required"):
            self.assertIn(k, u)
        self.assertEqual(u["label"], "TRELLIS")
        self.assertEqual(u["photo_count"], 1)
        self.assertIsNotNone(u["days_remaining"])
        sd = st["storage"]["sd"]
        for k in ("free_mb", "photo_count", "pending_migration", "days_remaining", "min_free_mb"):
            self.assertIn(k, sd)
        # existing fields kept
        for k in ("disk_free_mb", "storage_estimate", "capture_count", "last_capture", "error"):
            self.assertIn(k, st)
        self.assertEqual(st["disk_free_mb"], u["free_mb"])

    def test_days_left_include_raw(self):
        with_raw = self.service.status()["storage"]["sd"]["mb_per_day"]
        self.service.update_config({"camera": {"raw": {"enabled": False}}})
        without = self.service.status()["storage"]["sd"]["mb_per_day"]
        self.assertGreater(with_raw, without)

    def test_raw_dropped_first_on_low_sd_fallback(self):
        self.service.update_config({"storage": {"min_free_mb": 100, "raw_reserve_mb": 1000,
                                                "usb": {"sd_reserve_mb": 400}}})
        self.usb.mounted = self.usb.present = False
        # floor on the SD fallback = 100 + 400 = 500 MB; DNG needs > 500 + 1000 + ~0.5 MB
        with mock.patch.object(capture_mod, "_disk_free_mb", return_value=1200.0):
            rec = self.service.capture_now("manual")
            self.assertIsNone(rec["raw_file"])
            self.assertIn("raw_reserve_mb", self.sidecar(self.sd, rec)["metadata"]["RawError"])
            st = self.service.status()
            self.assertTrue(st["storage"]["raw_paused"])
            self.assertIn("RAW (DNG) paused", st["storage"]["raw_warning"])
            self.assertEqual(st["storage"]["sd"]["min_free_mb"], 500)
        with mock.patch.object(capture_mod, "_disk_free_mb", return_value=450.0):  # below the OS floor
            with self.assertRaises(RuntimeError):
                self.service.capture_now("manual")
        with mock.patch.object(capture_mod, "_disk_free_mb", return_value=5000.0):
            self.assertIsNotNone(self.service.capture_now("manual")["raw_file"])


# --------------------------------------------------------------------------- web


class TestWeb(UsbTestCase):
    def setUp(self):
        super().setUp()
        self.usb.mounted = self.usb.present = False
        self.service._refresh_usb(force=True)
        self.sd_rec = self.service.capture_now("manual")
        self.usb.mounted = self.usb.present = True
        self.service._refresh_usb(force=True)
        self.usb_rec = self.service.capture_now("manual")
        (self.tmp / "secret.txt").write_text("nope")
        self.app = web.create_app(self.service)
        self.app.testing = True
        self.client = self.app.test_client()

    def get(self, url):
        r = self.client.get(url)
        data = r.get_data()
        r.close()
        return r.status_code, data

    def test_serves_photos_from_both_media(self):
        for rec, root in ((self.sd_rec, self.sd), (self.usb_rec, self.usb_dir)):
            code, data = self.get(f"/frames/{rec['day']}/{Path(rec['file']).name}")
            self.assertEqual(code, 200)
            self.assertEqual(data, (root / rec["path"]).read_bytes())
            code, _ = self.get(f"/thumbs/{rec['day']}/{Path(rec['file']).name}")
            self.assertEqual(code, 200)

    def test_gallery_shows_medium(self):
        day = self.usb_rec["day"]
        r = json.loads(self.get("/api/days")[1])
        d = [x for x in r["days"] if x["day"] == day][0]
        self.assertEqual(d["count"], 2 if self.sd_rec["day"] == day else 1)
        self.assertIn("usb", d["media"])
        r = json.loads(self.get(f"/api/days/{day}")[1])
        media = {f["name"]: f["storage"] for f in r["frames"]}
        self.assertEqual(media[Path(self.usb_rec["file"]).name], "usb")
        if self.sd_rec["day"] == day:
            self.assertEqual(media[Path(self.sd_rec["file"]).name], "sd")

    def test_day_zip_merges_media(self):
        day = self.usb_rec["day"]
        code, data = self.get(f"/download/{day}.zip")
        self.assertEqual(code, 200)
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertIn(f"{day}/{Path(self.usb_rec['file']).name}", names)
        if self.sd_rec["day"] == day:
            self.assertIn(f"{day}/{Path(self.sd_rec['file']).name}", names)
            self.assertIn("_meta/sd/captures.csv", names)
        self.assertIn("_meta/captures.csv", names)

    def test_csv_download_per_medium(self):
        code, data = self.get("/download/captures.csv")
        self.assertEqual(code, 200)
        self.assertIn(b",usb,", data)
        code, data = self.get("/download/captures.csv?medium=sd")
        self.assertEqual(code, 200)
        self.assertIn(b",sd,", data)
        self.assertEqual(self.get("/download/captures.csv?medium=../../x")[0], 404)

    def test_path_traversal_is_refused(self):
        day = self.usb_rec["day"]
        for url in (f"/frames/{day}/..%2f..%2fsecret.txt", f"/frames/{day}/../../secret.txt",
                    "/frames/..%2f..%2f/secret.txt", f"/frames/{day}/%2e%2e%2fconfig.yaml",
                    f"/frames/{day}/..\\..\\secret.jpg", f"/thumbs/{day}/..%2f..%2fsecret.jpg",
                    "/frames/2026-13-99x/a.jpg", f"/frames/{day}/.hidden.jpg", f"/frames/{day}/a.txt",
                    "/download/..%2fsecret.zip", f"/frames/{day}/TRELLIS_CAMERA.txt"):
            self.assertIn(self.get(url)[0], (404, 308), url)

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_symlink_out_of_root_is_refused(self):  # pragma: no cover - POSIX only
        day = self.usb_rec["day"]
        os.symlink(self.tmp / "secret.txt", self.usb_dir / "leak.jpg")  # flat
        self.assertEqual(self.get(f"/frames/{day}/leak.jpg")[0], 404)
        (self.usb_dir / day).mkdir(exist_ok=True)  # legacy day folder
        os.symlink(self.tmp / "secret.txt", self.usb_dir / day / "leak.jpg")
        self.assertEqual(self.get(f"/frames/{day}/leak.jpg")[0], 404)

    def test_usb_api(self):
        r = self.client.get("/api/usb")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["active"], "usb")
        st = self.client.get("/api/status").get_json()
        self.assertEqual(st["storage"]["sd"]["pending_migration"], 1)
        r = self.client.post("/api/usb/migrate")
        self.assertEqual(r.status_code, 200)
        self.service._mig_thread.join(30)
        self.assertEqual(self.client.get("/api/usb/migrate").get_json()["done"], 1)
        r = self.client.post("/api/usb/eject")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["safe_to_remove"])
        self.assertTrue(self.client.get("/api/status").get_json()["storage"]["usb"]["safe_to_remove"])
        r = self.client.post("/api/usb/mount")
        self.assertEqual(r.status_code, 200)
        self.service.update_config({"storage": {"usb": {"enabled": False}}})
        self.assertEqual(self.client.post("/api/usb/eject").status_code, 400)


# --------------------------------------------------------------------------- config / scripts


class TestConfig(unittest.TestCase):
    def test_example_config_validates(self):
        with open(ROOT / "device" / "config.example.yaml", encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        cfg = validate_config(config_mod.deep_merge(config_mod.DEFAULTS, doc))
        usb = cfg["storage"]["usb"]
        self.assertEqual(set(usb), set(config_mod.DEFAULTS["storage"]["usb"]))
        self.assertTrue(usb["enabled"])  # generic defaults: USB on (plug-and-play), RAW off
        self.assertFalse(cfg["camera"]["raw"]["enabled"])
        self.assertEqual((usb["label"], usb["mount_point"], usb["fallback"]), ("any", "/media/trellis-usb", "sd"))
        self.assertEqual(doc["storage"]["usb"], config_mod.DEFAULTS["storage"]["usb"])

    def test_example_raw_run_snippet_validates(self):
        text = (ROOT / "device" / "config.example.yaml").read_text(encoding="utf-8")
        block = text.split("# --- Example: 3-week research run", 1)[1].split("\n# schedule:", 1)[1]
        lines = ["schedule:"]
        for line in block.splitlines()[1:]:
            if not line.startswith("#"):
                break
            lines.append(line[2:])
        doc = yaml.safe_load("\n".join(lines))
        self.assertTrue(doc["camera"]["raw"]["enabled"])
        cfg = validate_config(config_mod.deep_merge(config_mod.DEFAULTS, doc))
        self.assertTrue(cfg["storage"]["usb"]["enabled"])
        self.assertEqual(cfg["camera"]["raw"]["every_n"], 1)

    def test_bad_values_rejected(self):
        for patch in ({"label": "WAY_TOO_LONG_LABEL"}, {"label": "a b"}, {"label": ""},
                      {"mount_point": "relative/path"}, {"mount_point": "/media/../etc"}, {"mount_point": "/media"},
                      {"mount_point": "/media/x;rm"}, {"fallback": "cloud"}, {"enabled": "maybe"},
                      {"sd_reserve_mb": -1}, {"migrate_reserve_mb": -5}, {"auto_migrate": "yes please"},
                      {"prefer_new_larger": 3}):
            cfg = config_mod.deep_merge(config_mod.DEFAULTS, {"storage": {"usb": patch}})
            with self.assertRaises(ValueError, msg=str(patch)):
                validate_config(cfg)

    def test_unknown_usb_key_rejected(self):
        with self.assertRaises(ValueError):
            capture_mod._check_known_keys({"storage": {"usb": {"bogus": 1}}}, config_mod.DEFAULTS)


SHELL = ROOT / "device" / "usb_storage.sh"


class TestShellScripts(unittest.TestCase):
    def test_no_cr_and_shebang(self):
        for p in (SHELL, ROOT / "device" / "install.sh", ROOT / "device" / "systemd" / "trellis-usb-mount.service",
                  ROOT / "device" / "systemd" / "99-trellis-usb.rules"):
            self.assertNotIn(b"\r", p.read_bytes(), p.name)
        self.assertTrue(SHELL.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash\n"))

    def test_sudoers_rule_is_exact(self):
        text = (ROOT / "device" / "install.sh").read_text(encoding="utf-8")
        self.assertIn("NOPASSWD: $USB_HELPER mount, $USB_HELPER umount\n", text)
        self.assertNotIn("trellis-usb *", text)
        self.assertNotIn("prepare", re.findall(r"NOPASSWD:.*", text)[-1])

    def test_no_fstab_and_no_sync_option(self):
        text = SHELL.read_text(encoding="utf-8") + (ROOT / "device" / "install.sh").read_text(encoding="utf-8")
        self.assertNotIn("/etc/fstab", text.replace("no /etc/fstab", ""))
        self.assertNotIn(",sync", text)

    @unittest.skipUnless(BASH, "bash (Git Bash) not found")
    def test_bash_syntax(self):
        for p in (SHELL, ROOT / "device" / "install.sh", ROOT / "device" / "diagnose.sh"):
            r = subprocess.run([BASH, "-n", p.as_posix()], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))

    def bash(self, script: Path, code: str) -> subprocess.CompletedProcess:
        return subprocess.run([BASH, "-c", 'source "$1" || exit 99\n' + code, "bash", script.as_posix()],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)

    @unittest.skipUnless(BASH, "bash (Git Bash) not found")
    def test_helper_functions(self):
        r = self.bash(SHELL, """
valid_label TRELLIS && echo L1
valid_label "TOO_LONG_LABEL" || echo L2
valid_label 'a;b' || echo L3
valid_mount_point /media/trellis-usb && echo M1
valid_mount_point /media || echo M2
valid_mount_point /media/../etc || echo M3
valid_mount_point 'relative' || echo M4
part_name /dev/sda; part_name /dev/nvme0n1
mount_opts exfat 1000 1000
mount_opts vfat 1000 1000
""")
        r2 = self.bash(SHELL, """
valid_label any && echo A1
valid_key AB12-CD34 && echo K1
valid_key '../etc' || echo K2
valid_key 'a b' || echo K3
valid_dev /dev/sda1 && echo D1
valid_dev /dev/../etc/shadow || echo D2
valid_dev '/dev/sda1;rm' || echo D3
mount_opts ntfs3 1000 1000
mount_opts ext4 1000 1000
mount_opts exfat 1000 1000 ro
fsck_cmd exfat; fsck_cmd vfat; fsck_cmd ext4; fsck_cmd ntfs
fsck_ok exfat 1 && echo F1
fsck_ok exfat 4 || echo F2
fsck_ok ntfs 1 || echo F3
fsck_ok ext4 2 && echo F4
""")
        out2 = r2.stdout.decode()
        self.assertEqual(r2.returncode, 0, r2.stderr.decode())
        for tok in ("A1", "K1", "K2", "K3", "D1", "D2", "D3", "F1", "F2", "F3", "F4",
                    "rw,nosuid,nodev,noexec,noatime,uid=1000,gid=1000,umask=0022\n",
                    "rw,nosuid,nodev,noexec,noatime,errors=remount-ro\n",
                    "ro,nosuid,nodev,noexec,noatime,uid=1000",
                    "fsck.exfat -p\nfsck.vfat -a\ne2fsck -p\nntfsfix -n\n"):
            self.assertIn(tok.replace("\\n", "\n"), out2.replace("\r", ""))
        self.assertNotIn("uid=", [l for l in out2.splitlines() if "errors=remount-ro" in l and "umask" not in l][0])
        out = r.stdout.decode()
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        for tok in ("L1", "L2", "L3", "M1", "M2", "M3", "M4", "/dev/sda1", "/dev/nvme0n1p1"):
            self.assertIn(tok, out)
        self.assertIn("rw,nosuid,nodev,noexec,noatime,uid=1000,gid=1000,umask=0022,errors=remount-ro", out)
        self.assertIn("flush", out.splitlines()[-1])
        self.assertNotIn(",sync", out)

    @unittest.skipUnless(BASH, "bash (Git Bash) not found")
    def test_list_candidates_with_fake_lsblk_and_blkid(self):
        """The helper's candidate listing (lsblk -J + blkid -> usb_storage.py select), with fakes."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "lsblk.json").write_text(lsblk_doc(
            SD_BOOT,
            disk("sda", children=[part("sda1", label=None, uuid="AB12-CD34", size=32 * 10 ** 9)]),
            disk("sdb", children=[part("sdb1", "ntfs", "BIG", uuid="0011223344556677", size=500 * 10 ** 9)]),
            dict(disk("sdc", children=[dict(part("sdc1", fstype=None, size=16 * 10 ** 9), uuid=None)])),
            disk("sdd", children=[part("sdd1", "crypto_LUKS")])), encoding="utf-8")
        (tmp / "blkid.txt").write_text("DEVNAME=/dev/sdc1\nTYPE=vfat\nLABEL=CAM 2\nUUID=C0DE-0001\n\n", encoding="utf-8")
        env = dict(os.environ, MSYS2_ARG_CONV_EXCL="*", TRELLIS_USB_PYTHON=sys.executable,
                   TRELLIS_USB_SELECTOR=str(ROOT / "device" / "trellis_cam" / "usb_storage.py"),
                   TRELLIS_USB_RUN=(tmp / "run").as_posix(), FAKE=tmp.as_posix())
        code = r'''
lsblk() { cat "$FAKE/lsblk.json"; }
blkid() { cat "$FAKE/blkid.txt"; }
findmnt() { [ "$*" = "-no SOURCE /" ] && echo /dev/mmcblk0p2; return 0; }
ntfs3_available() { return 1; }
list_candidates
echo "rc=$?"
mkdir -p "$RUN_DIR/req"
echo 'AB12-CD34' >"$RUN_DIR/req/eject"; read_request eject; [ -e "$RUN_DIR/req/eject" ] || echo GONE
printf '../../etc\n' >"$RUN_DIR/req/eject"; read_request eject || echo BAD
echo all >"$RUN_DIR/req/mount"; read_request mount
echo "/dev/sda - AB12-CD34 AB12-CD34" >"$RUN_DIR/ejected"
is_ejected /dev/sda AB12-CD34 && echo EJ1
is_ejected /dev/sdb 0011 || echo EJ2
'''
        r = subprocess.run([BASH, "-c", 'source "$1" || exit 99\n' + code, "bash", SHELL.as_posix()],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, env=env)
        out, err = r.stdout.decode().replace("\r", ""), r.stderr.decode()
        self.assertEqual(r.returncode, 0, err)
        lines = [l.split("\t") for l in out.splitlines() if "\t" in l]
        self.assertEqual([l[1] for l in lines], ["/dev/sda1", "/dev/sdc1", "/dev/sdb1"])  # writable, largest first
        self.assertEqual(lines[0][6], "-")  # unnamed
        self.assertEqual((lines[1][3], lines[1][6], lines[1][0]), ("vfat", "CAM 2", "C0DE-0001"))  # from blkid
        self.assertEqual((lines[2][5], lines[2][3]), ("0", "ntfs"))  # no ntfs3: read-only
        self.assertIn("ntfs3", lines[2][8])
        self.assertIn("rc=0", out)
        self.assertIn("skip /dev/mmcblk0p2: boot/system disk", err)
        self.assertIn("skip /dev/sdd1: encrypted", err)
        for tok in ("AB12-CD34\nGONE", "BAD", "\nall\n", "EJ1", "EJ2"):
            self.assertIn(tok, out)
        self.assertIn("ignored an invalid eject request", err)

    @unittest.skipUnless(BASH, "bash (Git Bash) not found")
    def test_mount_takes_no_arguments(self):
        r = subprocess.run([BASH, SHELL.as_posix(), "mount", "/dev/sda1"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(r.returncode, 2)

    @unittest.skipUnless(BASH, "bash (Git Bash) not found")
    def test_diagnose_usb_current_limit(self):
        r = self.bash(ROOT / "device" / "diagnose.sh",
                      "usb_current_limit_ma 5000 0; usb_current_limit_ma 3000 0; usb_current_limit_ma '' 1; "
                      "usb_current_limit_ma '' 0")
        self.assertEqual(r.stdout.decode().split(), ["1600", "600", "1600", "600"])


# --------------------------------------------------------------------------- plug-and-play detection rules


def lsblk_doc(*disks) -> str:
    return json.dumps({"blockdevices": list(disks)})


def disk(name, tran="usb", size=64 * 10 ** 9, children=(), fstype=None, label=None, uuid=None, mountpoint=None, ro=False):
    return {"name": name, "path": f"/dev/{name}", "type": "disk", "fstype": fstype, "label": label, "uuid": uuid,
            "size": size, "ro": ro, "rm": True, "tran": tran, "mountpoint": mountpoint, "children": list(children) or None}


def part(name, fstype="exfat", label=None, uuid=None, size=64 * 10 ** 9, mountpoint=None, ro=False):
    return {"name": name, "path": f"/dev/{name}", "type": "part", "fstype": fstype, "label": label,
            "uuid": uuid or name.upper(), "size": size, "ro": ro, "rm": True, "tran": None, "mountpoint": mountpoint}


SD_BOOT = disk("mmcblk0", tran=None, size=32 * 10 ** 9, children=[
    part("mmcblk0p1", "vfat", "bootfs", size=512 * 2 ** 20, mountpoint="/boot/firmware"),
    part("mmcblk0p2", "ext4", "rootfs", size=31 * 10 ** 9, mountpoint="/")])


class TestCandidateRules(unittest.TestCase):
    def evaluate(self, *disks, label="any", boot=(), ntfs3=True, blkid=None):
        el, ex = usb_storage.evaluate_devices(usb_storage.parse_lsblk_json(lsblk_doc(*disks)), label, boot,
                                              blkid, ntfs3, "/media/trellis-usb")
        return el, {x["path"]: x["reason"] for x in ex}

    def test_any_stick_unnamed_and_named(self):
        el, ex = self.evaluate(SD_BOOT, disk("sda", children=[part("sda1", label=None)]),
                               disk("sdb", children=[part("sdb1", "vfat", "SANDISK", size=16 * 10 ** 9)]))
        self.assertEqual([c["path"] for c in el], ["/dev/sda1", "/dev/sdb1"])  # largest first
        self.assertIsNone(el[0]["label"])
        self.assertTrue(all(c["rw_ok"] for c in el))
        self.assertEqual(ex, {"/dev/mmcblk0p1": "boot/system disk (the Pi runs from it)",
                              "/dev/mmcblk0p2": "boot/system disk (the Pi runs from it)"})

    def test_all_supported_filesystems(self):
        el, _ = self.evaluate(*[disk(f"sd{c}", children=[part(f"sd{c}1", fs)]) for c, fs in
                                zip("abcd", ("exfat", "vfat", "ntfs", "ext4"))])
        self.assertEqual(sorted(c["fstype"] for c in el), ["exfat", "ext4", "ntfs", "vfat"])

    def test_boot_from_usb_or_nvme_is_excluded(self):
        usb_boot = disk("sda", children=[part("sda1", "vfat", "bootfs", size=2 * 10 ** 9, mountpoint="/boot/firmware"),
                                         part("sda2", "ext4", "rootfs", mountpoint="/")])
        el, ex = self.evaluate(usb_boot, disk("sdb", children=[part("sdb1")]))
        self.assertEqual([c["path"] for c in el], ["/dev/sdb1"])
        self.assertIn("boot/system disk", ex["/dev/sda1"])
        # the root seen only through the mount SOURCE (e.g. lsblk without mount points): still excluded,
        # including the disk's other (unmounted) partitions
        usb_boot2 = disk("sdc", children=[part("sdc1", "vfat", size=2 * 10 ** 9), part("sdc2", "ext4"),
                                          part("sdc3", "exfat", "DATA")])
        el, ex = self.evaluate(usb_boot2, boot=["/dev/sdc2"])
        self.assertEqual(el, [])
        self.assertIn("boot/system disk", ex["/dev/sdc3"])
        nvme_boot = disk("nvme0n1", tran="nvme", children=[part("nvme0n1p2", "ext4", mountpoint="/")])
        el, ex = self.evaluate(nvme_boot, disk("sda", children=[part("sda1")]))
        self.assertEqual([c["path"] for c in el], ["/dev/sda1"])

    def test_exclusions(self):
        el, ex = self.evaluate(
            disk("sda", children=[part("sda1", "exfat", size=512 * 2 ** 20)]),           # too small
            disk("sdb", children=[part("sdb1", "swap")]),
            disk("sdc", children=[part("sdc1", "crypto_LUKS")]),
            disk("sdd", children=[part("sdd1", "BitLocker")]),
            disk("sde", children=[part("sde1", "hfsplus")]),
            disk("sdf", children=[part("sdf1", "exfat", mountpoint="/media/pi/STICK")]),  # desktop automount
            disk("sdg", children=[part("sdg1", "")]),
            disk("nvme1n1", tran="nvme", children=[part("nvme1n1p1", "ext4")]),             # not USB: ignored
        )
        self.assertEqual(el, [])
        self.assertIn("smaller than 1 GB", ex["/dev/sda1"])
        self.assertEqual(ex["/dev/sdb1"], "swap")
        self.assertIn("encrypted", ex["/dev/sdc1"])
        self.assertIn("encrypted", ex["/dev/sdd1"])
        self.assertIn("unsupported filesystem hfsplus", ex["/dev/sde1"])
        self.assertIn("already mounted at /media/pi/STICK", ex["/dev/sdf1"])
        self.assertEqual(ex["/dev/sdg1"], "no filesystem")
        self.assertNotIn("/dev/nvme1n1p1", ex)

    def test_our_own_mount_is_eligible_and_marked(self):
        el, _ = self.evaluate(disk("sda", children=[part("sda1", mountpoint="/media/trellis-usb/SDA1")]))
        self.assertEqual(el[0]["mounted_at"], "/media/trellis-usb/SDA1")

    def test_ntfs_without_ntfs3_is_read_only(self):
        el, _ = self.evaluate(disk("sda", children=[part("sda1", "ntfs", size=100 * 10 ** 9)]),
                              disk("sdb", children=[part("sdb1", "exfat", size=8 * 10 ** 9)]), ntfs3=False)
        self.assertEqual([c["path"] for c in el], ["/dev/sdb1", "/dev/sda1"])  # writable before read-only
        self.assertFalse(el[1]["rw_ok"])
        self.assertIn("ntfs3", el[1]["ro_reason"])
        el, _ = self.evaluate(disk("sda", children=[part("sda1", "ntfs")]), ntfs3=True)
        self.assertTrue(el[0]["rw_ok"])

    def test_write_protected_stick_is_read_only(self):
        el, _ = self.evaluate(disk("sda", children=[part("sda1", ro=True)]))
        self.assertFalse(el[0]["rw_ok"])

    def test_explicit_label_restricts(self):
        sticks = (disk("sda", children=[part("sda1", label="TRELLIS")]), disk("sdb", children=[part("sdb1", label="SANDISK")]),
                  disk("sdc", children=[part("sdc1", label=None)]))
        el, ex = self.evaluate(*sticks, label="TRELLIS")
        self.assertEqual([c["path"] for c in el], ["/dev/sda1"])
        self.assertIn("is not TRELLIS", ex["/dev/sdb1"])
        self.assertIn("unnamed", ex["/dev/sdc1"])
        el, _ = self.evaluate(*sticks, label="trellis")  # case-insensitive (FAT labels are upper case)
        self.assertEqual(len(el), 1)
        el, _ = self.evaluate(*sticks, label="any")
        self.assertEqual(len(el), 3)

    def test_blkid_fills_missing_udev_data_and_superfloppy(self):
        stick = disk("sda", children=[part("sda1", fstype=None, uuid=None)])
        stick["children"][0]["uuid"] = None
        blkid = usb_storage.parse_blkid_export("DEVNAME=/dev/sda1\nLABEL=MY STICK\nUUID=1234-ABCD\nTYPE=exfat\n\n")
        el, _ = self.evaluate(stick, blkid=blkid)
        self.assertEqual((el[0]["fstype"], el[0]["label"], el[0]["key"]), ("exfat", "MY STICK", "1234-ABCD"))
        el, _ = self.evaluate(disk("sdb", fstype="vfat", uuid="AAAA-BBBB", size=8 * 10 ** 9))  # no partition table
        self.assertEqual((el[0]["path"], el[0]["key"]), ("/dev/sdb", "AAAA-BBBB"))

    def test_stick_key_and_label_rules(self):
        self.assertEqual(usb_storage.stick_key("AB12-CD34", "sda1"), "AB12-CD34")
        self.assertEqual(usb_storage.stick_key(None, "sda1"), "sda1")
        self.assertEqual(usb_storage.stick_key("../x y", "sda1"), "xy")
        self.assertTrue(usb_storage.label_matches("any", None))
        self.assertFalse(usb_storage.label_matches("LAB1", None))

    def test_selector_command_line(self):
        doc = lsblk_doc(SD_BOOT, disk("sda", children=[part("sda1", label=None, uuid="AB12-CD34")]),
                        disk("sdb", children=[part("sdb1", "swap")]))
        r = subprocess.run([sys.executable, "-I", str(ROOT / "device" / "trellis_cam" / "usb_storage.py"), "select",
                            "--boot-source", "/dev/mmcblk0p2"], input=(doc + "\n#BLKID\n").encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.decode().splitlines(),
                         ["AB12-CD34\t/dev/sda1\t/dev/sda\texfat\t64000000000\t1\t-\tAB12-CD34\t-\t-"])
        self.assertNotIn(b"\r", r.stdout)
        self.assertIn("skip /dev/sdb1: swap", r.stderr.decode())


# --------------------------------------------------------------------------- config defaults / upgrade


class TestConfigDefaults(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def load(self, user):
        p = self.tmp / "config.yaml"
        with open(p, "w", encoding="utf-8") as f:
            yaml.safe_dump(user, f)
        return validate_config(config_mod.load(p))["storage"]["usb"]

    def test_defaults_are_plug_and_play(self):
        u = config_mod.DEFAULTS["storage"]["usb"]
        self.assertEqual((u["enabled"], u["label"], u["auto_migrate"], u["prefer_new_larger"]), (True, "any", True, False))
        self.assertEqual(self.load({})["enabled"], True)

    def test_explicit_false_is_kept(self):
        self.assertFalse(self.load({"storage": {"usb": {"enabled": False}}})["enabled"])
        self.assertFalse(self.load({"storage": {"usb": {"enabled": False, "auto_migrate": True}}})["enabled"])

    def test_old_trellis_label_becomes_any(self):
        old = {"storage": {"usb": {"enabled": True, "label": "TRELLIS", "mount_point": "/media/trellis-usb"}}}
        self.assertEqual(self.load(old)["label"], "any")
        # a label chosen in the new format is a deliberate restriction
        new = {"storage": {"usb": {"label": "TRELLIS", "auto_migrate": False}}}
        self.assertEqual(self.load(new)["label"], "TRELLIS")
        self.assertEqual(self.load({"storage": {"usb": {"label": "LAB1"}}})["label"], "LAB1")
        self.assertEqual(self.load({"storage": {"usb": {"label": "ANY"}}})["label"], "any")

    def test_install_sh_defaults(self):
        text = (ROOT / "device" / "install.sh").read_text(encoding="utf-8")
        self.assertIn("USB_STORAGE=1\n", text)
        self.assertIn("--no-usb-storage) USB_STORAGE=0", text)
        self.assertIn("--usb-storage) USB_STORAGE=1", text)  # old flag accepted (no-op)
        self.assertIn('usb["label"] = "any"', text)
        self.assertIn("not conf_existed", text)
        rule = (ROOT / "device" / "systemd" / "99-trellis-usb.rules").read_text(encoding="utf-8")
        self.assertNotIn("ID_FS_LABEL", rule)
        self.assertIn('ENV{ID_BUS}=="usb"', rule)


# --------------------------------------------------------------------------- unnamed / upgraded single stick


class TestUnnamedStick(UsbTestCase):
    def add_sticks(self):
        self.usb.add("1234-ABCD", label=None, uuid="1234-ABCD")

    def test_unnamed_stick_is_used(self):
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "usb")
        self.assertEqual(self.sidecar(self.usb_dir, rec)["volume"], {"label": None, "uuid": "1234-ABCD"})
        u = self.service.status()["storage"]["usb"]
        self.assertTrue(u["detected_message"].startswith("USB stick detected: unnamed ("))
        self.assertIn("saving photos here", u["detected_message"])
        ready = self.event_rows(self.usb_dir, "usb_ready")[0]
        self.assertEqual((ready["label"], ready["fstype"]), ("unnamed", "exfat"))
        self.assertIn("chosen_because", ready)
        self.assertIn("usb_detected", self.events(self.usb_dir))
        self.assertIn("camera_id=test-cam", (self.usb.sticks[0].dir / usb_storage.MARKER_NAME).read_text(encoding="utf-8"))


class TestNeverHadStick(UsbTestCase):
    """USB is on by default: a camera that never had a stick must behave like an SD-only camera
    (no 'stick missing' warning, no extra SD reserve), until a stick has been used once."""

    def add_sticks(self):
        pass

    def test_plain_sd_until_a_stick_was_used(self):
        cfg = self.service._cfg
        cfg["storage"]["usb"]["sd_reserve_mb"] = 2048
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        st = self.service.status()["storage"]
        self.assertFalse(st.get("warning"))
        self.assertNotIn("usb_missing", [a["code"] for a in st["alerts"]])
        self.assertNotIn("usb_unavailable", self.events(self.sd))
        self.assertEqual(self.service._select_storage(cfg)["min_free_mb"], cfg["storage"]["min_free_mb"])
        # A stick is plugged in and used once: from now on a missing stick is worth a warning.
        stick = self.usb.add("AB12-CD34")
        self.service._refresh_usb(force=True)
        self.assertEqual(self.service.capture_now("manual")["stored_on"], "usb")
        self.assertTrue((self.sd / capture_mod.USB_USED_MARKER).exists())
        stick.present = stick.mounted = False
        self.service._refresh_usb(force=True)
        sel = self.service._select_storage(cfg)
        self.assertEqual((sel["medium"], sel["min_free_mb"]), ("sd", 2048))
        self.assertIn("saving to SD", sel["warning"])


class TestUpgradedConfigArbitraryLabel(UsbTestCase):
    """A config.yaml written by the old installer (label TRELLIS, no auto_migrate) + a stick named SANDISK."""

    def add_sticks(self):
        self.usb.add("5678-EF90", label="SANDISK", uuid="5678-EF90")

    def write_config(self, user_cfg):
        user_cfg["storage"]["usb"].pop("auto_migrate")
        user_cfg["storage"]["usb"]["label"] = "TRELLIS"
        super().write_config(user_cfg)

    def test_used_after_upgrade(self):
        self.assertEqual(self.service.cfg["storage"]["usb"]["label"], "any")
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "usb")
        self.assertEqual(self.sidecar(self.usb_dir, rec)["volume"]["label"], "SANDISK")


class TestMarkerNeverOverwritten(UsbTestCase):
    def add_sticks(self):
        s = self.usb.add("AB12-CD34")
        (s.dir / usb_storage.MARKER_NAME).write_text("someone else's file\n", encoding="utf-8")
        (s.dir / "holiday.jpg").write_bytes(b"x")

    def test_existing_files_untouched(self):
        self.service.capture_now("manual")
        s = self.usb.sticks[0]
        self.assertEqual((s.dir / usb_storage.MARKER_NAME).read_text(encoding="utf-8"), "someone else's file\n")
        self.assertEqual((s.dir / "holiday.jpg").read_bytes(), b"x")
        self.assertEqual(sorted(p.name for p in s.dir.iterdir()),
                         sorted([usb_storage.MARKER_NAME, "holiday.jpg", "trellis-data"]))


# --------------------------------------------------------------------------- several sticks


class MultiStickCase(UsbTestCase):
    def add_sticks(self):
        self.usb.add("AAAA-0001", label="SMALL", uuid="AAAA-0001", device="/dev/sda1", free_mb=1000, size_mb=8000)
        self.usb.add("BBBB-0002", label=None, uuid="BBBB-0002", device="/dev/sdb1", free_mb=30000, size_mb=64000)
        self.usb.add("CCCC-0003", label="MID", uuid="CCCC-0003", device="/dev/sdc1", free_mb=9000, size_mb=16000)

    def active(self):
        return self.service.status()["storage"]["usb"]["active_key"]


class TestMultiStick(MultiStickCase):
    def test_most_free_space_wins_and_selection_logged(self):
        self.assertEqual(self.active(), "BBBB-0002")
        sel = self.event_rows(self.stick_dir("BBBB-0002"), "usb_selected")[0]
        self.assertEqual(sel["active"], "BBBB-0002")
        self.assertEqual({c["key"]: c["free_mb"] for c in sel["candidates"]},
                         {"AAAA-0001": 1000.0, "BBBB-0002": 30000.0, "CCCC-0003": 9000.0})
        self.assertIn("most free space", sel["reason"])
        st = self.service.status()["storage"]["usb"]
        self.assertEqual([s["key"] for s in st["sticks"] if s["active"]], ["BBBB-0002"])
        self.assertEqual(len(st["sticks"]), 3)
        self.assertEqual(st["total_free_mb"], 40000.0)
        self.assertIsNotNone(st["days_remaining_total"])

    def test_removed_failed_full_then_sd(self):
        rec1 = self.service.capture_now("manual")
        self.assertEqual(self.sidecar(self.stick_dir("BBBB-0002"), rec1)["volume"]["uuid"], "BBBB-0002")
        # removed without eject -> next most free (MID)
        self.usb.stick("BBBB-0002").present = False
        rec2 = self.service.capture_now("manual")
        self.assertEqual(self.sidecar(self.stick_dir("CCCC-0003"), rec2)["volume"], {"label": "MID", "uuid": "CCCC-0003"})
        sw = self.event_rows(self.stick_dir("CCCC-0003"), "usb_switched")[-1]
        self.assertEqual((sw["from"]["key"], sw["to"]["key"], sw["reason"]), ("BBBB-0002", "CCCC-0003", "removed without eject"))
        self.assertTrue((self.stick_dir("CCCC-0003") / rec2["path"]).is_file())
        # every remaining stick below min_free_mb (full) -> SD card
        self.service.update_config({"storage": {"min_free_mb": 10000}})
        rec3 = self.service.capture_now("manual")
        self.assertEqual(rec3["stored_on"], "sd")
        self.assertIsNone(self.active())

    def test_full_switches_to_next(self):
        self.service.capture_now("manual")
        self.usb.stick("BBBB-0002").free_mb = 100
        self.service.update_config({"storage": {"min_free_mb": 500}})
        rec = self.service.capture_now("manual")
        self.assertEqual(self.sidecar(self.stick_dir("CCCC-0003"), rec)["volume"]["uuid"], "CCCC-0003")
        sw = self.event_rows(self.stick_dir("CCCC-0003"), "usb_switched")[-1]
        self.assertEqual(sw["reason"], "full")

    def test_io_error_retries_on_next_stick(self):
        real = self.service._store
        targets = []

        def failing_store(cfg, ddir, *a, **kw):
            targets.append(kw["target"].get("key"))
            if kw["target"].get("key") == "BBBB-0002":
                raise OSError(5, "Input/output error")
            return real(cfg, ddir, *a, **kw)

        with mock.patch.object(self.service, "_store", failing_store):
            rec = self.service.capture_now("manual")
        self.assertEqual(targets, ["BBBB-0002", "CCCC-0003"])
        self.assertEqual(self.sidecar(self.stick_dir("CCCC-0003"), rec)["volume"]["uuid"], "CCCC-0003")
        self.assertEqual(self.event_rows(self.stick_dir("CCCC-0003"), "usb_switched")[-1]["reason"],
                         "I/O error: [Errno 5] Input/output error")

    def test_all_removed_goes_to_sd(self):
        for s in self.usb.sticks:
            s.present = s.mounted = False
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        self.assertEqual(self.service.status()["storage"]["warning"], "USB stick missing, saving to SD")

    def test_no_switch_when_a_bigger_stick_is_added(self):
        self.usb.add("DDDD-0004", label="HUGE", uuid="DDDD-0004", device="/dev/sdd1", free_mb=200000, size_mb=256000)
        self.service._refresh_usb(force=True)
        self.assertEqual(self.active(), "BBBB-0002")
        self.assertEqual(self.service.capture_now("manual")["volume"]["uuid"], "BBBB-0002")

    def test_eject_active_and_specific(self):
        res = self.service.eject_usb()
        self.assertEqual(res["key"], "BBBB-0002")
        self.assertTrue(res["safe_to_remove"])
        self.assertIn("New photos go to USB stick 'MID'", res["message"])
        self.assertEqual(self.active(), "CCCC-0003")
        self.assertEqual(self.event_rows(self.stick_dir("CCCC-0003"), "usb_switched")[-1]["reason"], "ejected")
        # the ejected stick stays plugged in: not remounted by the poller
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.assertFalse(self.usb.stick("BBBB-0002").mounted)
        # eject a specific (non-active) stick
        res = self.service.eject_usb("AAAA-0001")
        self.assertEqual(res["key"], "AAAA-0001")
        self.assertEqual(self.active(), "CCCC-0003")
        with self.assertRaises(ValueError):
            self.service.eject_usb("NOPE")
        # a different stick plugged in is detected right away
        self.usb.add("EEEE-0005", label="NEW", uuid="EEEE-0005", device="/dev/sde1", free_mb=5000)
        self.usb.stick("EEEE-0005").mounted = False
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.assertTrue(self.usb.stick("EEEE-0005").mounted)
        self.assertFalse(self.usb.stick("BBBB-0002").mounted)

    def test_web_eject_with_key(self):
        client = web.create_app(self.service).test_client()
        r = client.post("/api/usb/eject", json={"key": "CCCC-0003"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["key"], "CCCC-0003")
        self.assertEqual(client.post("/api/usb/eject", json={"key": "../x"}).status_code, 400)


class TestPreferNewLarger(MultiStickCase):
    usb_extra = {"prefer_new_larger": True}

    def test_switches_to_new_bigger_stick(self):
        self.assertEqual(self.active(), "BBBB-0002")
        self.usb.add("DDDD-0004", label="HUGE", uuid="DDDD-0004", device="/dev/sdd1", free_mb=200000)
        self.service._refresh_usb(force=True)
        self.assertEqual(self.active(), "DDDD-0004")
        sw = self.event_rows(self.stick_dir("DDDD-0004"), "usb_switched")[-1]
        self.assertIn("prefer_new_larger", sw["reason"])
        # existing sticks whose free space changes do not cause hopping
        self.usb.stick("BBBB-0002").free_mb = 900000
        self.service._refresh_usb(force=True)
        self.assertEqual(self.active(), "DDDD-0004")


# --------------------------------------------------------------------------- automatic migration


class TestAutoMigrate(UsbTestCase):
    auto_migrate = True

    def sd_photos(self, n):
        for s in self.usb.sticks:
            s.mounted = s.present = False
        self.service._refresh_usb(force=True)
        recs = [self.service.capture_now("manual") for _ in range(n)]
        self.assertTrue(all(r["stored_on"] == "sd" for r in recs))
        return recs

    def test_auto_start_on_plug_in(self):
        recs = self.sd_photos(3)
        self.usb.present = True
        self.service._usb_mount_try = 0
        self.service._usb_tick()  # poller mounts it -> usable -> background migration
        res = self.wait_migration()
        self.assertIsNone(res["error"])
        self.assertTrue(res["auto"])
        for r in recs:
            self.assertTrue((self.usb_dir / r["path"]).is_file())
            self.assertFalse((self.sd / r["path"]).exists())
        done = self.event_rows(self.usb_dir, "usb_migrate_done")[-1]
        self.assertEqual((done["count"], done["remaining_on_sd"]), (3, 0))
        self.assertIn("duration_s", done)
        self.assertIn("usb_migrate_start", self.events(self.usb_dir))
        self.assertEqual(self.service.status()["storage"]["sd"]["pending_migration"], 0)

    def test_opt_out(self):
        self.service.update_config({"storage": {"usb": {"auto_migrate": False}}})
        self.sd_photos(2)
        self.usb.present = True
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.assertIsNone(self.service._auto_mig_thread)
        self.assertEqual(self.service.status()["storage"]["sd"]["pending_migration"], 2)

    def test_partial_oldest_first_and_reserve_kept(self):
        recs = self.sd_photos(4)
        items = usb_storage.list_photos(self.sd)
        sizes = []
        for day, stem in items:
            sizes.append(sum(p.stat().st_size for p in (self.sd / day / f"{stem}.jpg", self.sd / day / f"{stem}.json",
                                                         self.sd / ".thumbs" / day / f"{stem}.jpg") if p.exists()))
        st = self.service.status()["storage"]
        reserve = 0 + max(2048, st["sd"]["mb_per_day"])
        self.usb.free_mb = reserve + (sizes[0] + sizes[1] + sizes[2] / 2) / 1048576.0
        self.usb.present = True
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        res = self.wait_migration()
        self.assertIsNone(res["error"])
        moved = {usb_storage.photo_rel(d, s) for d, s in items[:2]}
        self.assertEqual(photo_rels(self.usb_dir), moved)
        self.assertEqual(len(jpgs(self.sd)), 2)  # the newest stay on the SD card
        part = self.event_rows(self.usb_dir, "usb_migrate_partial")[-1]
        self.assertEqual((part["planned"], part["remaining"]), (2, 2))
        self.assertGreaterEqual(part["reserve_mb"], 2048)
        sto = self.service.status()["storage"]
        self.assertIn("2 photos stay on the SD card", sto["migration_warning"])
        self.assertEqual(len(recs), 4)

    def test_removed_mid_migration_then_resumes(self):
        self.sd_photos(4)
        real = usb_storage.copy_verified
        n = {"jpg": 0}

        def pulled(src, dst):
            if Path(src).suffix == ".jpg" and ".thumbs" not in Path(src).parts:
                n["jpg"] += 1
                if n["jpg"] == 3:
                    self.usb.present = False  # pulled out mid-copy
                    raise OSError(5, "Input/output error")
            return real(src, dst)

        self.usb.present = True
        self.service._usb_mount_try = 0
        with mock.patch.object(usb_storage, "copy_verified", pulled):
            self.service._usb_tick()
            res = self.wait_migration()
        self.assertIn("Input/output error", res["error"])
        self.assertIn("usb_migrate_failed", self.events(self.sd))
        self.assertEqual(len(jpgs(self.sd)), 2)
        self.assertEqual(list(self.usb_dir.rglob("*.part")), [])
        # re-plugged: mounted again by the poller, the move resumes and completes
        self.service._usb_tick()  # notices the stale mount
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.usb.present = True
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        res = self.wait_migration()
        self.assertIsNone(res["error"])
        self.assertEqual(len(jpgs(self.sd)), 0)
        self.assertEqual(len(jpgs(self.usb_dir)), 4)
        self.assertEqual(len(rows(self.usb_dir / "captures.csv")), 4)

    def test_capture_during_migration_is_on_time(self):
        self.sd_photos(5)
        real = usb_storage.copy_verified
        copying = threading.Event()

        def slow(src, dst):
            copying.set()
            time.sleep(0.25)
            return real(src, dst)

        self.usb.present = True
        self.service._usb_mount_try = 0
        with mock.patch.object(usb_storage, "copy_verified", slow):
            self.service._usb_tick()
            self.assertTrue(copying.wait(10))
            t0 = time.monotonic()
            rec = self.service.capture_now("schedule")
            took = time.monotonic() - t0
            self.assertTrue(self.service.migration_status()["running"])
            self.wait_migration()
        self.assertEqual(rec["stored_on"], "usb")
        self.assertLess(took, 5.0)
        self.assertNotIn("capture_delayed", self.events(self.usb_dir) + self.events(self.sd))


class TestAutoMigrateTwoSticks(UsbTestCase):
    auto_migrate = True

    def add_sticks(self):
        self.usb.add("AAAA-0001", label="ACTIVE", uuid="AAAA-0001", device="/dev/sda1")
        self.usb.add("BBBB-0002", label="ROOMY", uuid="BBBB-0002", device="/dev/sdb1")

    def test_moves_to_the_stick_with_room(self):
        for s in self.usb.sticks:
            s.mounted = s.present = False
        self.service._refresh_usb(force=True)
        for _ in range(2):
            self.service.capture_now("manual")
        reserve = max(2048, self.service.status()["storage"]["sd"]["mb_per_day"])
        a, b = self.usb.stick("AAAA-0001"), self.usb.stick("BBBB-0002")
        # A alone, with no room above the reserve: it becomes the active stick, nothing is moved
        a.free_mb = reserve + 0.001
        a.present = True
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.wait_migration()
        self.assertEqual(self.service.status()["storage"]["usb"]["active_key"], "AAAA-0001")
        self.assertEqual(len(jpgs(self.sd)), 2)
        part = self.event_rows(self.sd, "usb_migrate_partial")[-1]
        self.assertEqual((part["planned"], part["remaining"]), (0, 2))
        self.assertIn("2 photos stay on the SD card", self.service.status()["storage"]["migration_warning"])
        # B (with room) is plugged in later: captures stay on A (no hopping), the SD photos go to B
        b.free_mb = reserve + 500
        b.present = True
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        res = self.wait_migration()
        self.assertIsNone(res["error"])
        self.assertEqual(res["target"], "BBBB-0002")
        self.assertEqual(self.service.status()["storage"]["usb"]["active_key"], "AAAA-0001")
        self.assertEqual(len(jpgs(self.sd)), 0)
        self.assertEqual(len(jpgs(self.stick_dir("BBBB-0002"))), 2)
        sc = json.loads(next(self.stick_dir("BBBB-0002").glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(sc["migrated"]["to_volume"]["uuid"], "BBBB-0002")
        self.assertIn("from_volume", sc["migrated"])
        self.assertEqual(self.service.capture_now("manual")["volume"]["uuid"], "AAAA-0001")


# --------------------------------------------------------------------------- storage alerts


class TestAlerts(UsbTestCase):
    def add_sticks(self):
        self.usb.add("AAAA-0001", label="ONE", uuid="AAAA-0001", device="/dev/sda1", free_mb=50000, size_mb=64000)

    def alerts(self):
        self.service._refresh_usb(force=True)  # status() re-probes every USB_POLL_S; don't wait in tests
        return {a["code"]: a for a in self.service.status()["storage"]["alerts"]}

    def per_day(self):
        return self.service.status()["storage"]["sd"]["mb_per_day"]

    def test_nearly_full_by_days_and_by_percent_logged_once(self):
        self.assertEqual(self.alerts(), {})
        self.usb.free_mb = 0.5 * self.per_day()  # half a day of capture left (run estimate)
        self.usb.size_mb = 64000
        a = self.alerts()
        self.assertEqual(a["usb_nearly_full"]["level"], "warning")
        self.assertRegex(a["usb_nearly_full"]["message"],
                         r"^USB stick 'ONE' nearly full: about \d+ h left\. Plug in another stick or swap it\.$")
        for _ in range(3):
            self.service.status()
        self.assertEqual(self.events(self.usb_dir).count("usb_nearly_full"), 1)
        self.usb.free_mb = 40 * self.per_day()  # many days, but < 5 % of a big stick
        self.usb.size_mb = 100 * 40 * self.per_day()
        self.assertIn("usb_nearly_full", self.alerts())
        self.usb.free_mb = 50000
        self.usb.size_mb = 64000
        self.assertEqual(self.alerts(), {})
        self.assertNotIn("usb_full_resolved", self.events(self.usb_dir))  # only full episodes "resolve"

    def test_full_falls_back_to_sd_then_resolves(self):
        self.service.update_config({"camera": {"raw": {"enabled": False}}, "storage": {"min_free_mb": 1000}})
        self.usb.free_mb = 500
        a = self.alerts()
        self.assertEqual(a["usb_full"]["level"], "critical")
        self.assertIn("USB stick 'ONE' full: saving to the SD card: about", a["usb_full"]["message"])
        self.assertEqual(a["usb_full"]["action"], "sd")
        self.assertIn("days_left", a["usb_full"])
        self.service.status()
        self.assertEqual(self.events(self.sd).count("usb_full"), 1)
        self.usb.free_mb = 50000
        self.service._refresh_usb(force=True)
        self.assertEqual(self.alerts(), {})
        self.assertEqual(self.events(self.sd).count("usb_full_resolved") + self.events(self.usb_dir).count("usb_full_resolved"), 2)

    def test_enospc_critical_and_all_full(self):
        real = self.service._store

        def nospace(cfg, ddir, *a, **kw):
            if kw["target"].get("medium") == "usb":
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(cfg, ddir, *a, **kw)

        with mock.patch.object(self.service, "_store", nospace):
            rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        a = self.alerts()
        self.assertIn("full: saving to the SD card", a["usb_full"]["message"])
        self.assertIn("1 photo on the SD card wait", a["usb_full"]["message"])
        # the SD card reaches its reserve too -> all_full
        self.service.update_config({"storage": {"usb": {"sd_reserve_mb": 10 ** 9}}})
        self.assertEqual(self.alerts()["all_full"]["level"], "critical")


class TestAlertsSwitch(MultiStickCase):
    def test_enospc_switches_and_says_so(self):
        real = self.service._store

        def nospace(cfg, ddir, *a, **kw):
            if kw["target"].get("key") == "BBBB-0002":
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(cfg, ddir, *a, **kw)

        with mock.patch.object(self.service, "_store", nospace):
            rec = self.service.capture_now("manual")
        self.assertEqual(rec["volume"]["uuid"], "CCCC-0003")
        a = {a["code"]: a for a in self.service.status()["storage"]["alerts"]}["usb_full"]
        self.assertIn("USB stick 'unnamed' full: switched to stick 'MID' (8.8 GB free)", a["message"])
        self.assertEqual((a["level"], a["action"], a["target"], a["active"]), ("critical", "switched", "MID", True))
        self.assertIsInstance(a["days_left"], float)
        self.assertIsInstance(a["hours_left"], int)
        self.assertIs(a["raw_paused"], False)
        self.assertRegex(a["since"], r"^\d{4}-\d\d-\d\dT")


class TestAlertBanner(unittest.TestCase):
    def test_banner_script_on_every_page(self):
        tpl = ROOT / "device" / "trellis_cam" / "templates"
        for name in ("index.html", "setup.html", "calibrate_wizard.html"):
            self.assertIn('<script src="/static/alerts.js"></script>', (tpl / name).read_text(encoding="utf-8"), name)
        js = (ROOT / "device" / "trellis_cam" / "static" / "alerts.js").read_text(encoding="utf-8")
        for tok in ("sessionStorage", "\u26a0", "usb-badge", "Resolved", "/api/status"):
            self.assertIn(tok, js)

    def test_served(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "c.yaml").write_text(yaml.safe_dump({"data_dir": str(tmp / "sd"), "storage": {"usb": {"enabled": False}}}),
                                    encoding="utf-8")
        cam = MockCamera()
        self.addCleanup(cam.close)
        svc = CaptureService(tmp / "c.yaml", cam, mock=True)
        self.addCleanup(svc.stop)
        r = web.create_app(svc).test_client().get("/static/alerts.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"TrellisAlerts", r.get_data())
        r.close()

    @unittest.skipUnless(shutil.which("node"), "node not found")
    def test_node_check(self):
        for p in (ROOT / "device" / "trellis_cam" / "static" / "alerts.js", ROOT / "device" / "trellis_cam" / "static" / "setup.js"):
            r = subprocess.run(["node", "--check", str(p)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr.decode())


class TestAlertsSkip(UsbTestCase):
    fallback = "skip"

    def test_full_with_skip_fallback(self):
        self.service.update_config({"storage": {"min_free_mb": 1000}})
        self.usb.free_mb = 10
        self.service._refresh_usb(force=True)
        a = {x["code"]: x for x in self.service.status()["storage"]["alerts"]}
        self.assertIn("all_full", a)
        self.assertIn("NOT being saved", a["all_full"]["message"])
        self.assertEqual(a["all_full"]["action"], "skip")


if __name__ == "__main__":
    unittest.main()


class TestWizardChecklistUsb(unittest.TestCase):
    """USB is on by default: the setup wizard only checks 'Saved to the USB stick' when a stick is in."""

    def ids(self, sto, required=False):
        from trellis_cam import setup_wizard
        cfg = {"camera": {}, "storage": {"usb": {"enabled": True, "required": required}}}
        out = setup_wizard.checklist({"stored_on": sto.get("active")}, cfg, {"storage": sto}, {"usb_enabled": True})
        return {c["id"]: c["ok"] for c in out}

    def test_no_stick_no_check(self):
        self.assertNotIn("usb", self.ids({"active": "sd", "usb": {"mounted": False, "sticks": []}}))

    def test_stick_in_is_checked(self):
        self.assertTrue(self.ids({"active": "usb", "usb": {"mounted": True, "sticks": [{"key": "A"}]}})["usb"])
        self.assertFalse(self.ids({"active": "sd", "usb": {"mounted": True, "sticks": [{"key": "A"}]}})["usb"])

    def test_required_is_checked(self):
        self.assertFalse(self.ids({"active": "sd", "usb": {"mounted": False, "sticks": []}}, required=True)["usb"])


def _js_functions(text: str, names) -> str:
    """The source of the named ``function x(...) {...}`` declarations in ``text`` (brace matching)."""
    out = []
    for name in names:
        i = text.index(f"function {name}(")
        j = text.index("{", i)
        depth = 0
        for k in range(j, len(text)):
            depth += {"{": 1, "}": -1}.get(text[k], 0)
            if depth == 0:
                out.append(text[i:k + 1])
                break
    return "\n".join(out)


class TestTimeLeftFormat(unittest.TestCase):
    """Under 1 h "less than 1 h", under 2 days "about N h", else "about N days" - Python and every page."""

    CASES = [(0.0, "less than 1 h"), (0.03, "less than 1 h"), (0.1, "about 2 h"), (1.5, "about 36 h"),
             (1.99, "about 48 h"), (2.0, "about 2 days"), (14.2, "about 14 days")]

    def test_python(self):
        for days, text in self.CASES:
            self.assertEqual(capture_mod.fmt_left(days), text, days)
        self.assertIsNone(capture_mod.fmt_left(None))

    @unittest.skipUnless(shutil.which("node"), "node not found")
    def test_pages(self):
        static = ROOT / "device" / "trellis_cam" / "static"
        srcs = {"index.html": _js_functions((ROOT / "device" / "trellis_cam" / "templates" / "index.html")
                                            .read_text(encoding="utf-8"), ["fmtLeft"]),
                "alerts.js": _js_functions((static / "alerts.js").read_text(encoding="utf-8"), ["fmtLeft"]),
                "setup.js": "var T = {none: '-'};\n" + _js_functions((static / "setup.js").read_text(encoding="utf-8"),
                                                                     ["fmtLeft"])}
        for name, src in srcs.items():
            js = src + "\nconsole.log(JSON.stringify(%s.map(fmtLeft)));" % json.dumps([d for d, _ in self.CASES])
            r = subprocess.run(["node", "-e", js], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            self.assertEqual(json.loads(r.stdout), [t for _, t in self.CASES], name)

    def test_alert_messages_use_hours(self):
        self.assertNotRegex((ROOT / "device" / "trellis_cam" / "capture.py").read_text(encoding="utf-8"),
                            r"about \{[a-z_]+:\.0f\} days")


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestLiveNotices(unittest.TestCase):
    """The Live tab's storage notices: each problem once, the ACTIVE medium named."""

    def notices(self, st):
        html = (ROOT / "device" / "trellis_cam" / "templates" / "index.html").read_text(encoding="utf-8")
        js = (_js_functions(html, ["fmtLeft", "storageNotices", "mediumName", "fmtMb"])
              + "\nconsole.log(JSON.stringify(storageNotices(%s)));" % json.dumps(st))
        r = subprocess.run(["node", "-e", js], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        return {k: v["msg"] for k, v in json.loads(r.stdout).items()}

    def base(self, **sto):
        st = {"raw_enabled": True, "disk_free_mb": 900, "storage_medium": "usb",
              "storage_estimate": {"days_remaining": 0.1, "mb_per_day": 4096},
              "storage": dict({"active": "usb", "active_name": "USB stick 'LAB-A'", "alerts": [],
                               "usb": {"capacity_warning": "USB stick 'LAB-A' (31.2 GB) cannot hold the rest"}}, **sto)}
        return st

    def test_banner_hides_generic_notices(self):
        st = self.base(raw_paused=True, raw_warning="RAW (DNG) paused: 900 MB free on the USB stick 'LAB-A'",
                       warning="x", alerts=[{"level": "critical", "code": "usb_full", "message": "m"},
                                            {"level": "warning", "code": "raw_paused", "message": "r"}])
        self.assertEqual(set(self.notices(st)), {"rawpause"})

    def test_raw_estimate_names_active_stick_in_hours(self):
        st = self.base()
        st["storage"]["usb"]["capacity_warning"] = None
        n = self.notices(st)
        self.assertEqual(set(n), {"rawdisk"})
        self.assertIn("the USB stick 'LAB-A' is full in about 2 h", n["rawdisk"])
        self.assertNotIn("SD card", n["rawdisk"])

    def test_sd_named_when_saving_to_sd(self):
        st = self.base(active="sd", active_name="SD card")
        st["storage"]["usb"]["capacity_warning"] = None
        st["storage_estimate"]["days_remaining"] = 5
        self.assertIn("the SD card is full in about 5 days", self.notices(st)["rawdisk"])

    def test_one_notice_per_problem(self):
        n = self.notices(self.base())  # capacity warning covers the RAW estimate and low disk space
        self.assertEqual(set(n), {"capacity"})


class TestActiveNameAndCapacity(MultiStickCase):
    def test_active_name_and_raw_warning_name_the_stick(self):
        st = self.service.status()["storage"]
        self.assertEqual(st["active"], "usb")
        self.assertEqual(st["active_name"], f"USB stick '{st['usb']['label'] or 'unnamed'}'")

    def test_capacity_warning_only_when_run_does_not_fit(self):
        def warn(planned, free_each):
            cfg = self.service._cfg
            cfg["experiment"]["planned_days"] = planned
            cfg["experiment"]["start_utc"] = None
            for s in self.usb.sticks:
                s.free_mb = free_each
            self.service._refresh_usb(force=True)
            return self.service.status()["storage"]["usb"]["capacity_warning"]

        per_day = self.service.status()["storage"]["usb"]["mb_per_day"]
        self.assertIsNone(warn(1, per_day * 5))                 # fits easily
        self.assertIsNone(warn(8, per_day * 5))                 # one stick is short, all sticks together fit
        w = warn(100, per_day * 5)
        self.assertIn("cannot hold the rest of the run", w)
        self.assertIn("about 5 days left on it", w)
        self.assertNotIn("about 0 days", w)

    def test_remaining_run_counts_elapsed_days(self):
        cfg = {"experiment": {"planned_days": 21, "start_utc": "2026-01-01T00:00:00Z"}}
        now = capture_mod._parse_utc("2026-01-11T00:00:00Z")
        self.assertAlmostEqual(capture_mod.remaining_run_days(cfg, now), 11.0)
        self.assertEqual(capture_mod.remaining_run_days(cfg, capture_mod._parse_utc("2026-03-01T00:00:00Z")), 0.0)
        self.assertEqual(capture_mod.remaining_run_days({"experiment": {"planned_days": 21}}), 21.0)
