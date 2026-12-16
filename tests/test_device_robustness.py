"""Unattended-run robustness of the capture service: wall-clock steps, hung / failing camera
(watchdog), preview grabs shared between callers.

Run from the repo root:
    .venv/Scripts/python -m unittest tests.test_device_robustness
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from trellis_cam import autoadjust  # noqa: E402
from trellis_cam import capture as capture_mod  # noqa: E402
from trellis_cam.camera import MockCamera  # noqa: E402
from trellis_cam.capture import CaptureService  # noqa: E402
from _device_isolation import NO_USB, block_real_usb  # noqa: E402


def event_rows(ddir: Path, name: str) -> list:
    path = ddir / "events.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [json.loads(r["details"]) for r in csv.DictReader(f) if r["event"] == name]


class Base(unittest.TestCase):
    interval = 600

    def make_camera(self):
        return MockCamera()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-robust-"))
        block_real_usb(self)
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({
                "camera_id": "test-cam", "data_dir": str(self.data),
                "schedule": {"interval_seconds": self.interval, "skip_dark": {"enabled": False}},
                "camera": {"resolution": [320, 180], "jpeg_quality": 85},
                "storage": {"min_free_mb": 0, "thumbnail_width": 80, "usb": NO_USB},
                "live": {"width": 160, "height": 90},
            }, f)
        self.camera = self.make_camera()
        self.service = CaptureService(self.config_path, self.camera, mock=True)

    def tearDown(self):
        self.service.stop()
        try:
            self.camera.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)


# --------------------------------------------------------------------------- clock steps


class TestFrameNameWait(Base):
    def test_backwards_step_does_not_stall_capture(self):
        """Clock stepped back 2 h after the last frame: the next capture must not sleep 2 h."""
        self.service.capture_now("manual")
        self.service._last_frame_ts = time.time() + 7195
        slept = []
        with mock.patch.object(capture_mod.time, "sleep", side_effect=lambda s: slept.append(s)):
            t0 = time.monotonic()
            rec = self.service.capture_now("manual")
        self.assertLess(time.monotonic() - t0, 30)
        self.assertTrue(all(s <= 1.2 for s in slept), slept)
        self.assertTrue((self.data / rec["path"]).is_file())

    def test_same_second_still_waits_for_next_second(self):
        self.service._last_frame_ts = time.time()
        slept = []
        with mock.patch.object(capture_mod.time, "sleep", side_effect=lambda s: slept.append(s)):
            self.service.capture_now("manual")
        self.assertEqual(len(slept), 1)
        self.assertTrue(0 < slept[0] <= 1.2)


class FakeClock:
    def __init__(self, wall: float):
        self.wall, self.mono = float(wall), 1000.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def advance(self, dt: float):
        self.wall += dt
        self.mono += dt


class FakeWake:
    """Stands in for the scheduler's threading.Event: wait(t) advances the fake clock."""

    def __init__(self, clock, on_wait):
        self.clock, self.on_wait = clock, on_wait

    def wait(self, timeout=None):
        self.clock.advance(timeout or 0)
        self.on_wait()
        return False

    def clear(self):
        pass

    def set(self):
        pass

    def is_set(self):
        return False


class TestSchedulerClockSteps(Base):
    interval = 600

    def run_scheduler(self, step_at_mono: float, step: float, captures: int = 3, limit_s: float = 20000):
        """Run _run() on a fake clock; step the wall clock by ``step`` once the monotonic clock passes
        ``step_at_mono`` (relative). Returns [(mono, wall)] of the captures."""
        clock = FakeClock(1_800_000_000.0 + 17)  # not slot aligned
        start = clock.mono
        shots, stepped = [], []

        def on_wait():
            if not stepped and clock.mono - start >= step_at_mono:
                clock.wall += step
                stepped.append(clock.mono)
            if clock.mono - start > limit_s:
                self.service._stop.set()

        def fake_capture(trigger="manual"):
            shots.append((clock.mono - start, clock.wall))
            if len(shots) >= captures:
                self.service._stop.set()
            return {}

        fake_time = types.SimpleNamespace(time=clock.time, monotonic=clock.monotonic, sleep=clock.advance)
        self.service._wake = FakeWake(clock, on_wait)
        with mock.patch.object(capture_mod, "time", fake_time), \
                mock.patch.object(self.service, "capture_now", fake_capture):
            self.service._run()
        return shots

    def test_backwards_step_while_waiting(self):
        shots = self.run_scheduler(step_at_mono=900, step=-7200)
        self.assertEqual(len(shots), 3)
        gaps = [b[0] - a[0] for a, b in zip(shots, shots[1:])]
        self.assertTrue(all(g <= self.interval + 60 for g in gaps), gaps)  # never a 2 h hole
        for _, wall in shots:
            self.assertAlmostEqual(wall % self.interval, 0, delta=1)  # still slot aligned

    def test_forward_step_while_waiting(self):
        shots = self.run_scheduler(step_at_mono=900, step=3 * 86400)
        self.assertEqual(len(shots), 3)
        gaps = [b[0] - a[0] for a, b in zip(shots, shots[1:])]
        self.assertTrue(all(g <= self.interval + 60 for g in gaps), gaps)
        self.assertGreater(shots[-1][1], 1_800_000_000 + 3 * 86400)


class TestDailyTriggerClockSteps(unittest.TestCase):
    P = {"settle_minutes": 10, "min_gap_hours": 12, "min_dark_minutes": 30}

    def test_future_last_done_is_clamped(self):
        now = 1_800_000_000.0
        d = autoadjust.DailyTrigger(self.P, last_done=now + 30 * 86400)  # clock was a month ahead
        d.observe(now - 3600, True)
        d.due(now)
        self.assertLessEqual(d.last_done, now)
        # due again 24 h later instead of in a month
        self.assertTrue(d.due(now + 24 * 3600 + 1))

    def test_future_light_since_is_clamped(self):
        now = 1_800_000_000.0
        d = autoadjust.DailyTrigger(self.P)
        d.observe(now + 7200, True)  # lights on, stamped before the clock was stepped back 2 h
        self.assertFalse(d.due(now))
        self.assertTrue(d.due(now + 11 * 60))  # settles 10 min after the step, not 2 h 10 min

    def test_load_state_clamps(self):
        aa = autoadjust.AutoAdjuster({}, af_capable=False, state={"daily_last_done": time.time() + 10 ** 7})
        self.assertLessEqual(aa.daily.last_done, time.time())


# --------------------------------------------------------------------------- watchdog


class HangingCamera(MockCamera):
    def __init__(self):
        super().__init__()
        self.release = threading.Event()
        self.entered = threading.Event()
        self.hang = True

    def capture(self, *a, **kw):
        if self.hang:
            self.entered.set()
            self.release.wait(30)
        return super().capture(*a, **kw)


class TestWatchdogHang(Base):
    def make_camera(self):
        return HangingCamera()

    def tearDown(self):
        self.camera.release.set()
        super().tearDown()

    def test_hung_capture_restarts(self):
        self.service.watchdog_hung_s = 0.2
        exits = []
        self.service._wd_exit = exits.append
        t = threading.Thread(target=self.service.capture_now, args=("schedule",), daemon=True)
        t.start()
        self.assertTrue(self.camera.entered.wait(10))
        self.assertIsNone(self.service.watchdog_check())  # not yet: within the limit
        time.sleep(0.35)
        problem = self.service.watchdog_check()
        self.assertEqual(problem["reason"], "camera_hung")
        self.assertEqual(problem["operation"], "capture:schedule")
        self.assertFalse(self.service.watchdog_tick())
        self.assertEqual(exits, [capture_mod.WATCHDOG_EXIT_CODE])
        ev = event_rows(self.data, "watchdog_restart")
        self.assertEqual(ev[-1]["reason"], "camera_hung")
        self.camera.release.set()
        t.join(10)

    def test_long_legit_capture_does_not_trip_default_limits(self):
        self.assertGreaterEqual(capture_mod.WATCHDOG_HUNG_S, 600)  # 8 frames + RAW + AF take < 1 min
        self.camera.hang = False
        self.service._wd_exit = lambda code: self.fail("watchdog fired")
        with self.service._wd_busy_op("capture:schedule"):
            # pretend the op has been running 5 minutes
            tok = next(iter(self.service._wd_busy))
            op, _ = self.service._wd_busy[tok]
            self.service._wd_busy[tok] = (op, time.monotonic() - 300)
            self.assertIsNone(self.service.watchdog_check())
            self.assertTrue(self.service.watchdog_tick())


class FailingCamera(MockCamera):
    def __init__(self):
        super().__init__()
        self.fail = True
        self.recovered = 0
        self.fix_on_recover = False

    def capture(self, *a, **kw):
        if self.fail:
            raise RuntimeError("camera not configured")
        return super().capture(*a, **kw)

    def recover(self, cam_cfg, live_cfg):
        self.recovered += 1
        if self.fix_on_recover:
            self.fail = False
        self.configure(cam_cfg, live_cfg)


class TestWatchdogErrors(Base):
    def make_camera(self):
        return FailingCamera()

    def fail_n(self, n):
        for _ in range(n):
            with self.assertRaises(RuntimeError):
                self.service.capture_now("schedule")

    def test_reopen_once_then_restart(self):
        exits = []
        self.service._wd_exit = exits.append
        self.fail_n(2)
        self.assertEqual(self.camera.recovered, 0)
        self.assertIsNone(self.service.watchdog_check())
        self.fail_n(1)
        self.assertEqual(self.camera.recovered, 1)  # one in-process re-open after 3 errors
        self.assertEqual(event_rows(self.data, "camera_reopen")[-1]["ok"], True)
        self.fail_n(1)
        self.assertEqual(self.camera.recovered, 1)  # only once per streak
        self.assertIsNone(self.service.watchdog_check())
        self.fail_n(1)
        problem = self.service.watchdog_check()
        self.assertEqual(problem["reason"], "camera_errors")
        self.assertEqual(problem["consecutive_errors"], 5)
        self.assertFalse(self.service.watchdog_tick())
        self.assertEqual(exits, [capture_mod.WATCHDOG_EXIT_CODE])
        self.assertEqual(event_rows(self.data, "watchdog_restart")[-1]["reason"], "camera_errors")

    def test_successful_reopen_resets(self):
        self.camera.fix_on_recover = True
        self.fail_n(3)
        self.assertEqual(self.camera.recovered, 1)
        self.service.capture_now("schedule")
        self.assertEqual(self.service._wd_errors, 0)
        self.assertIsNone(self.service.watchdog_check())

    def test_thread_fires_exit(self):
        exits = []
        done = threading.Event()

        def fake_exit(code):
            exits.append(code)
            done.set()

        self.service.watchdog_poll_s = 0.05
        self.service.start_watchdog(exit_fn=fake_exit)
        self.fail_n(5)
        self.assertTrue(done.wait(5))
        self.assertEqual(exits[0], capture_mod.WATCHDOG_EXIT_CODE)


class TestWatchdogStall(Base):
    def test_no_capture_outcome_restarts_only_when_scheduled(self):
        self.service._wd_last_ok = time.monotonic() - 10_000
        problem = self.service.watchdog_check()
        self.assertEqual(problem["reason"], "no_capture")
        self.assertEqual(problem["limit_s"], max(3 * self.interval, 600))
        self.service.update_config({"schedule": {"enabled": False}})
        self.assertIsNone(self.service.watchdog_check())

    def test_outcomes_reset_the_stall_clock(self):
        self.service._wd_last_ok = time.monotonic() - 10_000
        self.service.capture_now("schedule")
        self.assertIsNone(self.service.watchdog_check())

    def test_heartbeat_only_when_healthy(self):
        sent = []
        self.service._wd_systemd = True
        with mock.patch.object(capture_mod, "sd_notify", side_effect=lambda m: sent.append(m) or True):
            self.assertTrue(self.service.watchdog_tick())
            self.assertEqual(sent, ["WATCHDOG=1"])
            self.service._wd_last_ok = time.monotonic() - 10_000
            self.service._wd_exit = lambda code: None
            self.assertFalse(self.service.watchdog_tick())
        self.assertEqual(sent, ["WATCHDOG=1"])


class TestSdNotify(unittest.TestCase):
    def test_sends_datagram_to_notify_socket(self):
        sent = []

        class FakeSock:
            def __init__(self, family, kind):
                self.family = family

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def settimeout(self, t):
                pass

            def sendto(self, data, addr):
                sent.append((data, addr))

        with mock.patch.dict("os.environ", {"NOTIFY_SOCKET": "@/org/freedesktop/systemd1/notify"}), \
                mock.patch.object(capture_mod.socket, "AF_UNIX", 1, create=True), \
                mock.patch.object(capture_mod.socket, "socket", FakeSock):
            self.assertTrue(capture_mod.sd_notify("WATCHDOG=1"))
        self.assertEqual(sent, [(b"WATCHDOG=1", "\0/org/freedesktop/systemd1/notify")])

    def test_noop_without_systemd(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertFalse(capture_mod.sd_notify("WATCHDOG=1"))
            self.assertFalse(capture_mod.watchdog_enabled_by_systemd())

    def test_unit_file_has_watchdog_and_restart(self):
        unit = (ROOT / "device" / "systemd" / "trellis-cam.service").read_text(encoding="utf-8")
        for line in ("Restart=always", "WatchdogSec=", "NotifyAccess=main", "StartLimitIntervalSec=0"):
            self.assertIn(line, unit)


# --------------------------------------------------------------------------- preview


class TestPreviewShared(unittest.TestCase):
    def setUp(self):
        self.cam = MockCamera()
        self.cam.configure({"resolution": [320, 180]}, {"width": 160, "height": 90})

    def tearDown(self):
        self.cam.close()

    def test_concurrent_callers_share_one_grab(self):
        calls = []
        real = self.cam._grab_preview_jpeg

        def slow(width):
            calls.append(width)
            time.sleep(0.05)
            return real(width)

        self.cam._grab_preview_jpeg = slow
        out = []
        threads = [threading.Thread(target=lambda: out.append(self.cam.preview_jpeg(200))) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(len(out), 8)
        self.assertEqual(calls, [200])
        self.assertTrue(all(o == out[0] for o in out))
        self.cam.preview_jpeg(100)  # another size: its own grab
        self.assertEqual(calls, [200, 100])
        time.sleep(self.cam.preview_min_interval_s + 0.05)
        self.cam.preview_jpeg(200)  # stale: a fresh grab
        self.assertEqual(calls, [200, 100, 200])

    def test_busy_camera_times_out(self):
        from trellis_cam import camera as camera_mod

        self.cam._preview_lock.acquire()
        try:
            with mock.patch.object(camera_mod, "PREVIEW_LOCK_TIMEOUT_S", 0.05):
                with self.assertRaises(RuntimeError):
                    self.cam.preview_jpeg(200)
        finally:
            self.cam._preview_lock.release()


if __name__ == "__main__":
    unittest.main()
