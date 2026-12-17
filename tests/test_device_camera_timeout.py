"""Hung camera: bounded camera calls, 503 replies, watchdog re-open / restart, prompt shutdown.

On the Pi, libcamera can wedge ("Dequeue timer ... has expired!", "Camera frontend has timed
out!"): capture_request() then never returns. These tests simulate that with MockCamera.hang
(every camera call blocks like the wedged call), the hung-camera drill file and a fake
picamera2 whose capture_request() / stop() block, and check that nothing hangs:
endpoints answer 503 within the frame deadline, the watchdog re-opens the camera (schedule OFF),
escalates to an exit (os._exit patched) when that does not help, and close() is bounded.

Run from the repo root:
    .venv/Scripts/python -m unittest discover -s tests -p "test_device_camera_timeout.py"
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from _device_isolation import NO_USB, block_real_usb  # noqa: E402
from trellis_cam import __main__ as main_mod  # noqa: E402
from trellis_cam import camera as camera_mod  # noqa: E402
from trellis_cam import capture as capture_mod  # noqa: E402
from trellis_cam import web  # noqa: E402
from trellis_cam.camera import CAMERA_NOT_RESPONDING, CameraBusy, CameraTimeout, MockCamera  # noqa: E402
from trellis_cam.capture import CaptureService  # noqa: E402

T = 0.3  # frame deadline used in these tests (the real one is camera.FRAME_TIMEOUT_S = 5 s)
BOUND = 3.0  # an endpoint must answer within this (well above T, far below "hangs")


def event_rows(ddir: Path, name: str) -> list:
    path = ddir / "events.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [json.loads(r["details"]) for r in csv.DictReader(f) if r["event"] == name]


def fast(cam):
    cam.frame_timeout_s = T
    cam.af_timeout_s = T
    cam.lock_wait_s = 1.0
    cam.live_stall_s = 0.5
    return cam


class ServiceCase(unittest.TestCase):
    """A CaptureService with the schedule OFF (the setup wizard situation) on a MockCamera."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-hang-"))
        block_real_usb(self)
        self.data = self.tmp / "data"
        self.config_path = self.tmp / "config.yaml"
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump({
                "camera_id": "test-cam", "data_dir": str(self.data),
                "schedule": {"enabled": False, "interval_seconds": 600, "skip_dark": {"enabled": False}},
                "camera": {"resolution": [320, 180], "jpeg_quality": 85},
                "storage": {"min_free_mb": 0, "thumbnail_width": 80, "usb": NO_USB},
                "live": {"width": 160, "height": 90},
            }, f)
        self.camera = fast(MockCamera())
        self.service = CaptureService(self.config_path, self.camera, mock=True)
        self.service.camera_reopen_timeout_s = 3.0
        self.exits = []
        self.service._wd_exit = self.exits.append
        self.app = web.create_app(self.service)
        self.app.testing = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.camera.hang = False
        self.service.stop(join_timeout=2)
        self.camera.close(timeout=1)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def timed(self, fn):
        t0 = time.monotonic()
        r = fn()
        return r, time.monotonic() - t0


class TestBoundedCalls(ServiceCase):
    def test_preview_endpoint_503_quickly(self):
        self.camera.hang = True
        r, dt = self.timed(lambda: self.client.get("/api/preview.jpg?w=320"))
        self.assertEqual(r.status_code, 503)
        self.assertLess(dt, BOUND)
        j = r.get_json()
        self.assertFalse(j["ok"])
        self.assertEqual(j["error"], CAMERA_NOT_RESPONDING)
        self.assertTrue(j["camera_timeout"])
        self.assertEqual(r.headers.get("Retry-After"), "5")
        # the camera lock was released by the timeout
        self.assertTrue(self.camera._lock.acquire(timeout=0.5))
        self.camera._lock.release()

    def test_further_calls_fail_fast_while_stuck(self):
        self.camera.hang = True
        with self.assertRaises(CameraTimeout):
            self.camera.preview_image(160)
        t0 = time.monotonic()
        with self.assertRaises(CameraTimeout):
            self.camera.preview_image(160)
        self.assertLess(time.monotonic() - t0, T)  # no second stuck thread, no second wait
        h = self.camera.health()
        self.assertEqual(h["state"], "not_responding")
        self.assertEqual(h["stuck_calls"], 1)
        self.assertGreaterEqual(h["consecutive_timeouts"], 2)
        # the wedged call returns late (camera came back by itself): stuck count drops, frames flow
        self.camera.hang = False
        deadline = time.monotonic() + 2
        while self.camera.health()["stuck_calls"] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.camera.health()["stuck_calls"], 0)
        img, _md = self.camera.preview_image(160)
        self.assertEqual(img.width, 160)
        h = self.camera.health()
        self.assertEqual(h["consecutive_timeouts"], 0)
        self.assertEqual(h["state"], "ok")

    def test_quality_endpoints_503_quickly(self):
        self.camera.hang = True
        for method, url in (("get", "/api/quality/zones"), ("get", "/api/quality/quick"),
                            ("get", "/api/quality/peaking.png?w=320"), ("post", "/api/quality/flicker"),
                            ("get", "/api/focus_crop.jpg"), ("get", "/api/preview_stats")):
            r, dt = self.timed(lambda: getattr(self.client, method)(url, **({"json": {}} if method == "post" else {})))
            self.assertEqual(r.status_code, 503, (url, r.get_data(as_text=True)))
            self.assertLess(dt, BOUND, url)
            self.assertIn("Camera not responding", r.get_json()["error"], url)

    def test_focus_sweep_503_no_config_change(self):
        before = self.service.cfg["camera"]["focus"]
        self.camera.hang = True
        r, dt = self.timed(lambda: self.client.post("/api/quality/focus_sweep", json={"plant_height_mm": 30}))
        self.assertEqual(r.status_code, 503, r.get_data(as_text=True))
        self.assertLess(dt, BOUND)
        self.assertEqual(self.service.cfg["camera"]["focus"], before)
        self.assertIsNone(self.camera._lens_override)

    def test_busy_lock_503(self):
        held, release = threading.Event(), threading.Event()

        def holder():
            with self.camera._lock:
                held.set()
                release.wait(5)

        threading.Thread(target=holder, daemon=True).start()
        held.wait(2)
        try:
            r, dt = self.timed(lambda: self.client.get("/api/preview.jpg"))
            self.assertEqual(r.status_code, 503)
            self.assertTrue(r.get_json()["busy"])
            self.assertLess(dt, BOUND)
            with self.assertRaises(CameraBusy):
                self.camera.preview_image(160)
        finally:
            release.set()

    def test_capture_timeout_is_a_camera_error(self):
        self.camera.hang = True
        with self.assertRaises(RuntimeError) as cm:
            self.service.capture_now("manual")
        self.assertIn("Camera not responding", str(cm.exception))
        self.assertEqual(self.service._wd_errors, 1)

    def test_live_stream_ends_when_frames_stop(self):
        self.camera.hang = True  # the mock encoder delivers nothing either
        t0 = time.monotonic()
        with self.camera.live_stream() as frames:
            got = list(frames)
        self.assertEqual(got, [])
        self.assertLess(time.monotonic() - t0, BOUND)
        self.assertGreaterEqual(self.camera.health()["consecutive_timeouts"], 1)

    def test_live_endpoint_503_while_stuck(self):
        self.camera.hang = True
        self.client.get("/api/preview.jpg")  # leaves one stuck call
        r, dt = self.timed(lambda: self.client.get("/live.mjpg"))
        self.assertEqual(r.status_code, 503)
        self.assertLess(dt, BOUND)
        self.assertEqual(r.get_json()["error"], CAMERA_NOT_RESPONDING)

    def test_fault_file_drill(self):
        ff = self.config_path.parent / camera_mod.FAULT_FILE_NAME
        self.assertEqual(Path(self.camera.fault_file), ff)
        ff.write_text("")
        try:
            with self.assertRaises(CameraTimeout):
                self.camera.preview_image(160)
        finally:
            ff.unlink()


class TestWatchdog(ServiceCase):
    def make_timeouts(self, n=3):
        for _ in range(n):
            self.client.get("/api/preview.jpg?w=%d" % (200 + _))

    def test_healthy_camera_no_action(self):
        self.client.get("/api/preview.jpg")
        self.assertIsNone(self.service._wd_camera_step())
        self.assertTrue(self.service.watchdog_tick())
        self.assertEqual(self.exits, [])
        self.assertEqual(self.client.get("/api/status").get_json()["camera_state"], "ok")

    def test_status_shows_not_responding_and_alert(self):
        self.camera.hang = True
        self.make_timeouts()
        st = self.client.get("/api/status").get_json()
        self.assertEqual(st["camera_state"], "not_responding")
        self.assertEqual(st["error"], CAMERA_NOT_RESPONDING)
        codes = [a["code"] for a in st["storage"]["alerts"]]
        self.assertIn(capture_mod.CAMERA_ALERT_CODE, codes)
        self.assertGreaterEqual(st["camera"]["health"]["consecutive_timeouts"], 3)

    def test_reopen_recovers_with_schedule_off(self):
        self.assertFalse(self.service.cfg["schedule"]["enabled"])
        self.camera.hang = True
        self.make_timeouts()
        orig = self.camera.recover
        calls = []

        def recover(cam_cfg, live_cfg):  # a fresh Picamera2 works again
            calls.append(1)
            self.camera.hang = False
            orig(cam_cfg, live_cfg)

        self.camera.recover = recover
        self.assertTrue(self.service.watchdog_tick())  # heartbeat continues: recovered in-process
        self.assertEqual(calls, [1])
        self.assertEqual(self.exits, [])
        self.assertEqual(event_rows(self.data, "camera_not_responding")[-1]["why"], "timeouts")
        self.assertTrue(event_rows(self.data, "camera_reopen")[-1]["ok"])
        st = self.client.get("/api/status").get_json()
        self.assertEqual(st["camera_state"], "ok")
        self.assertIsNone(st["error"])
        self.assertEqual(self.client.get("/api/preview.jpg").status_code, 200)

    def test_reopen_fails_then_exit(self):
        self.camera.hang = True  # re-open does not help: the test frame times out too
        ff = self.config_path.parent / camera_mod.FAULT_FILE_NAME
        ff.write_text("")  # the drill file is removed before the exit
        self.make_timeouts()
        t0 = time.monotonic()
        self.assertFalse(self.service.watchdog_tick())
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(self.exits, [capture_mod.WATCHDOG_EXIT_CODE])
        self.assertFalse(ff.exists())
        row = event_rows(self.data, "watchdog_restart")[-1]
        self.assertEqual(row["reason"], "camera_not_responding")
        self.assertIn("reopen_error", row)
        self.assertFalse(event_rows(self.data, "camera_reopen")[-1]["ok"])

    def test_not_responding_again_after_reopen_exits(self):
        self.camera.hang = True
        self.make_timeouts()
        orig = self.camera.recover

        def recover(cam_cfg, live_cfg):
            self.camera.hang = False
            orig(cam_cfg, live_cfg)

        self.camera.recover = recover
        self.assertTrue(self.service.watchdog_tick())
        self.camera.hang = True  # wedges again a minute later
        self.make_timeouts()
        self.assertFalse(self.service.watchdog_tick())
        self.assertEqual(self.exits, [capture_mod.WATCHDOG_EXIT_CODE])
        self.assertTrue(event_rows(self.data, "watchdog_restart")[-1]["after_reopen"])

    def test_reopen_that_hangs_is_bounded(self):
        self.camera.hang = True
        self.make_timeouts()
        self.service.camera_reopen_timeout_s = 0.5
        block = threading.Event()
        self.camera.recover = lambda c, l: block.wait(10)  # picam2.stop()/close() wedged
        t0 = time.monotonic()
        self.assertFalse(self.service.watchdog_tick())
        self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(self.exits, [capture_mod.WATCHDOG_EXIT_CODE])
        block.set()

    def test_stall_without_timeouts(self):
        # attempts keep failing (not timing out) for longer than camera_stall_s -> re-open
        self.service.camera_stall_s = 0.2
        orig = self.camera._render

        def broken(*a, **k):
            raise RuntimeError("frontend error")

        self.camera._render = broken
        for _ in range(2):
            self.client.get("/api/preview.jpg?w=%d" % (300 + _))
            time.sleep(0.15)
        self.client.get("/api/preview.jpg?w=400")
        problem = self.service._camera_problem(self.camera.health())
        self.assertEqual(problem["why"], "no_frame")
        self.camera._render = orig
        self.assertTrue(self.service.watchdog_tick())  # re-open + test frame succeed
        self.assertTrue(event_rows(self.data, "camera_reopen")[-1]["ok"])


class TestFakePicamera2Hang(unittest.TestCase):
    """The real Picamera2Camera code against a fake picamera2 whose calls block."""

    def setUp(self):
        from test_device_picamera2_fake import H, W, fake_modules

        self.mods = mock.patch.dict(sys.modules, fake_modules())
        self.mods.start()
        from trellis_cam.camera import Picamera2Camera

        self.cam = fast(Picamera2Camera())
        self.cam._is_pi5 = lambda: True
        self.pc = self.cam.picam2
        self.cam.configure({"resolution": [W, H], "focus": {"mode": "manual"}}, {"width": 32, "height": 24})
        self.cam._settle = 0
        self.gate = threading.Event()
        orig = self.pc.capture_request

        def blocking_request():
            self.gate.wait(10)  # "Camera frontend has timed out!": no frame arrives
            return orig()

        self.pc.capture_request = blocking_request

    def tearDown(self):
        self.gate.set()
        self.mods.stop()

    def test_grab_times_out_releases_lock_and_late_request(self):
        t0 = time.monotonic()
        with self.assertRaises(CameraTimeout):
            self.cam.preview_image(32)
        self.assertLess(time.monotonic() - t0, BOUND)
        self.assertTrue(self.cam._lock.acquire(timeout=0.5))
        self.cam._lock.release()
        self.assertEqual(self.cam.health()["stuck_calls"], 1)
        self.gate.set()  # the request arrives after all: it must be released, not leaked
        deadline = time.monotonic() + 2
        while (self.pc.grabbed < 1 or self.pc.held or self.cam.health()["stuck_calls"]) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.pc.grabbed, 1)
        self.assertEqual(self.pc.held, 0)
        self.assertEqual(self.cam.health()["stuck_calls"], 0)

    def test_burst_and_capture_time_out(self):
        with self.assertRaises(CameraTimeout):
            self.cam.burst(4, width=32)
        self.gate.set()
        time.sleep(0.1)
        self.gate.clear()
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(CameraTimeout):
                self.cam.capture(Path(d) / "x.jpg", 90)

    def test_metadata_wait_times_out(self):
        self.pc.capture_metadata = lambda: self.gate.wait(10) or {}
        self.cam._settle = 3
        with self.assertRaises(CameraTimeout):
            self.cam.zone_crops(3, 8)

    def test_close_is_bounded(self):
        self.pc.stop = lambda: self.gate.wait(10)  # picam2.stop() wedged
        self.cam._started = True
        t0 = time.monotonic()
        self.assertFalse(self.cam.close(timeout=0.3))
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_recover_resets_health(self):
        with self.assertRaises(CameraTimeout):
            self.cam.preview_image(32)
        self.gate.set()
        self.cam.recover({"resolution": [64, 48], "focus": {"mode": "manual"}}, {"width": 32, "height": 24})
        h = self.cam.health()
        self.assertEqual((h["stuck_calls"], h["consecutive_timeouts"], h["state"]), (0, 0, "ok"))


class TestShutdown(unittest.TestCase):
    def test_guard_exits_after_deadline(self):
        exits = []
        with mock.patch.object(main_mod.os, "_exit", exits.append), \
                mock.patch.object(main_mod._arm_shutdown_guard, "armed", False, create=True):
            main_mod._arm_shutdown_guard(0.1)
            main_mod._arm_shutdown_guard(0.1)  # armed once only
            deadline = time.monotonic() + 2
            while not exits and time.monotonic() < deadline:
                time.sleep(0.02)
        self.assertEqual(exits, [0])

    def test_sigterm_handler_arms_guard(self):
        with mock.patch.object(main_mod, "_arm_shutdown_guard") as arm:
            with self.assertRaises(KeyboardInterrupt):
                main_mod._on_sigterm(15, None)
        arm.assert_called_once()

    def test_mock_close_bounded_with_lock_held(self):
        cam = MockCamera()
        held = threading.Event()
        threading.Thread(target=lambda: (cam._lock.acquire(), held.set()), daemon=True).start()
        held.wait(2)
        t0 = time.monotonic()
        self.assertFalse(cam.close(timeout=0.2))
        self.assertLess(time.monotonic() - t0, 1.0)


if __name__ == "__main__":
    unittest.main()
