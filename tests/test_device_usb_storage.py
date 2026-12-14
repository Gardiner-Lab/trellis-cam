"""Tests for USB-stick photo storage (device/trellis_cam/usb_storage.py + CaptureService + web).

Mounts are simulated with temp dirs: usb_storage.mount_state / label_device / run_helper are
patched, so everything runs on Windows. Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_usb*.py"
"""

from __future__ import annotations

import csv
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


def rows(path: Path) -> list:
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class FakeUsb:
    """Simulated stick: a temp dir 'mounted' at mount_point while ``mounted`` is True."""

    def __init__(self):
        self.mounted = True
        self.present = True
        self.read_only = False
        self.label = "TRELLIS"
        self.uuid = "AB12-CD34"
        self.calls = []
        self.umount_ok = True

    def mount_state(self, mount_point):
        if not self.mounted:
            return None
        return {"device": "/dev/sda1", "device_present": self.present, "fstype": "exfat",
                "options": ["ro" if self.read_only else "rw", "noatime"], "label": self.label, "uuid": self.uuid}

    def label_device(self, label):
        return "/dev/sda1" if self.present and label == self.label else None

    def run_helper(self, action):
        self.calls.append(action)
        if action == "umount":
            if not self.umount_ok:
                return False, "target is busy"
            self.mounted = False
            return True, "unmounted"
        if action == "mount":
            if not self.present:
                return False, "no stick"
            self.mounted = True
            return True, "mounted"
        raise ValueError(action)


class UsbTestCase(unittest.TestCase):
    fallback = "sd"
    raw = False

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-usb-"))
        self.sd = self.tmp / "sd"
        self.mnt = self.tmp / "usbmnt"
        self.mnt.mkdir()
        self.usb = FakeUsb()
        for name, obj in (("mount_state", self.usb.mount_state), ("label_device", self.usb.label_device),
                          ("run_helper", self.usb.run_helper)):
            p = mock.patch.object(usb_storage, name, obj)
            p.start()
            self.addCleanup(p.stop)
        # Windows temp paths are not /media/...: relax the mount-point whitelist for the tests.
        p = mock.patch.object(usb_storage, "MOUNT_POINT_RE", re.compile(r".+"))
        p.start()
        self.addCleanup(p.stop)
        self.config_path = self.tmp / "config.yaml"
        user_cfg = {
            "camera_id": "test-cam",
            "data_dir": str(self.sd),
            "schedule": {"interval_seconds": 600, "skip_dark": {"enabled": False}},
            "camera": {"resolution": [640, 360], "jpeg_quality": 85, "raw": {"enabled": self.raw}},
            "storage": {"min_free_mb": 0, "raw_reserve_mb": 0, "thumbnail_width": 160,
                        "usb": {"enabled": True, "mount_point": str(self.mnt), "fallback": self.fallback,
                                "sd_reserve_mb": 0}},
            "live": {"width": 320, "height": 180},
        }
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(user_cfg, f)
        self.camera = MockCamera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)

    def tearDown(self):
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    @property
    def usb_dir(self) -> Path:
        return self.mnt / "trellis-data" / "test-cam"

    def events(self, root: Path) -> list:
        return [r["event"] for r in rows(root / "events.csv")]

    def sidecar(self, root: Path, rec: dict) -> dict:
        with open(root / rec["path"].replace(".jpg", ".json"), encoding="utf-8") as f:
            return json.load(f)


# --------------------------------------------------------------------------- selection


class TestStorageSelection(UsbTestCase):
    def test_capture_goes_to_usb_with_storage_fields(self):
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "usb")
        self.assertTrue((self.usb_dir / rec["path"]).is_file())
        self.assertTrue((self.usb_dir / ".thumbs" / rec["day"] / Path(rec["file"]).name).is_file())
        self.assertFalse((self.sd / rec["path"]).exists())
        sc = self.sidecar(self.usb_dir, rec)
        self.assertEqual(sc["storage"], "usb")
        self.assertEqual(sc["volume"], {"label": "TRELLIS", "uuid": "AB12-CD34"})
        r = rows(self.usb_dir / "captures.csv")
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["storage"], r[0]["volume_label"], r[0]["volume_uuid"], r[0]["migrated_utc"]),
                         ("usb", "TRELLIS", "AB12-CD34", ""))
        # the marker is written on first mount; same layout as data_dir on the stick
        self.assertIn("camera_id=test-cam", (self.mnt / usb_storage.MARKER_NAME).read_text(encoding="utf-8"))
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

    def test_wrong_label_is_not_used(self):
        self.usb.label = "OTHER"
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        self.assertIn("wrong label", self.service.status()["storage"]["usb"]["reason"])

    def test_stick_lost_mid_run_logs_event_and_falls_back(self):
        self.service.capture_now("manual")
        self.usb.present = False  # pulled out without eject: stale mount, device gone
        rec = self.service.capture_now("manual")
        self.assertEqual(rec["stored_on"], "sd")
        ev = rows(self.sd / "events.csv")
        lost = [e for e in ev if e["event"] == "usb_lost"]
        self.assertEqual(len(lost), 1)
        self.assertIn("removed without eject", lost[0]["details"])
        # the poller cleans up the dead mount
        self.service._usb_mount_try = 0
        self.service._usb_tick()
        self.assertIn("umount", self.usb.calls)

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
        self.assertEqual(list(self.sd.glob("*/*.jpg")), [])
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

        def helper(action):
            order.append(action)
            return real_helper(action)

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
        sd_files = {f"{p.parent.name}/{p.name}" for p in self.sd.glob("????-??-??/*.jpg")}
        usb_files = {f"{p.parent.name}/{p.name}" for p in self.usb_dir.glob("????-??-??/*.jpg")}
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
        # empty day folders are removed from the SD card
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
        # A: copied, then "power cut" before the CSV commit (files on both media)
        self.service._migrate_one(self.sd, self.usb_dir, a["day"], Path(a["file"]).stem, vol)
        # B: copied and deleted from SD, but the CSV rows were never moved
        self.service._migrate_one(self.sd, self.usb_dir, b["day"], Path(b["file"]).stem, vol)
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
        self.assertFalse(usb["enabled"])  # generic defaults: USB off, RAW off
        self.assertFalse(cfg["camera"]["raw"]["enabled"])
        self.assertEqual((usb["label"], usb["mount_point"], usb["fallback"]), ("TRELLIS", "/media/trellis-usb", "sd"))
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
                      {"sd_reserve_mb": -1}):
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
        out = r.stdout.decode()
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        for tok in ("L1", "L2", "L3", "M1", "M2", "M3", "M4", "/dev/sda1", "/dev/nvme0n1p1"):
            self.assertIn(tok, out)
        self.assertIn("rw,nosuid,nodev,noexec,noatime,uid=1000,gid=1000,umask=0022,errors=remount-ro", out)
        self.assertIn("flush", out.splitlines()[-1])
        self.assertNotIn(",sync", out)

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


if __name__ == "__main__":
    unittest.main()
