"""Tests for device/trellis_cam/timelapse.py: per-day segments joined into one experiment video.

A fake ffmpeg runner records the commands and writes JSON "videos" ({frames: n}) so frame counts can
be checked without ffmpeg; one test runs a real tiny encode when an ffmpeg binary is available
(PATH, $TRELLIS_FFMPEG or the imageio-ffmpeg wheel).

Run from the repo root:
    .venv/bin/python -m pytest -q tests/test_device_pots_timelapse.py
"""

from __future__ import annotations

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
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

from PIL import Image  # noqa: E402

from trellis_cam import timelapse as tl  # noqa: E402
from trellis_cam.config import DEFAULTS, deep_merge  # noqa: E402

# Noon UTC on three consecutive days: the same local date in every time zone from UTC-11 to UTC+11.
DAY0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


def stem_at(dt, cam="cam1"):
    return f"{cam}_{dt:%Y%m%dT%H%M%SZ}"


def write_jpg(path: Path, colour=(40, 120, 40), size=(64, 36), brightness=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path, format="JPEG", quality=80)
    if brightness is not None:
        path.with_suffix(".json").write_text(json.dumps({"metadata": {"MeanBrightness": brightness, "Lux": 100}}))


class FakeFfmpeg:
    """Stands in for run_ffmpeg: segment 'videos' are JSON {frames}; a join sums its inputs."""

    def __init__(self):
        self.cmds = []
        self.fail_on = None
        self.gate = None

    def __call__(self, cmd):
        self.cmds.append(cmd)
        if self.gate is not None:
            self.gate.wait(20)
        out = Path(cmd[-1])
        if self.fail_on and self.fail_on in " ".join(cmd):
            out.write_text("half-written")
            raise RuntimeError("ffmpeg failed (1): boom")
        src = cmd[cmd.index("-i") + 1]
        if "concat" in cmd:
            files = re.findall(r"^file '(.*)'$", Path(src).read_text(), re.M)
            total = sum(json.loads(Path(f).read_text())["frames"] for f in files)
            out.write_text(json.dumps({"frames": total, "joined": len(files)}))
        else:
            n = len([p for p in Path(src).parent.iterdir() if p.name.endswith(".jpg")])
            out.write_text(json.dumps({"frames": n}))

    def encodes(self):
        return [c for c in self.cmds if "concat" not in c]


class TimelapseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-tl-"))
        self.sd = self.tmp / "sd"
        self.usb = self.tmp / "usb"
        self.out = self.sd / "timelapse"
        self.cfg = deep_merge(DEFAULTS, {"camera_id": "cam1", "data_dir": str(self.sd),
                                         "camera": {"resolution": [640, 360]},
                                         "experiment": {"name": "drought trial",
                                                        "start_utc": DAY0.strftime("%Y-%m-%dT%H:%M:%SZ")},
                                         "pots": {"crops": {"size": 64}}})
        self.ff = FakeFfmpeg()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def roots(self):
        return [("usb", self.usb), ("sd", self.sd)]

    def make_days(self, counts=(3, 4, 5), pots=("A1", "B1")):
        """counts[i] photos on day i, spread over USB (flat), SD (flat) and a legacy SD day folder."""
        for i, n in enumerate(counts):
            for k in range(n):
                dt = DAY0 + timedelta(days=i, minutes=10 * k)
                stem = stem_at(dt)
                if i == 0:
                    write_jpg(self.sd / tl.local_day(dt.timestamp()) / f"{stem}.jpg")  # legacy day folder
                else:
                    write_jpg((self.usb if k % 2 else self.sd) / f"{stem}.jpg")
                for pid in pots:
                    write_jpg((self.usb if k % 2 else self.sd) / "pots" / pid / f"{stem}.jpg", size=(64, 64))

    def build(self, **kw):
        return tl.build(self.cfg, self.roots(), self.out, ffmpeg="ffmpeg", runner=self.ff, today="2099-01-01", **kw)


class TestConfig(unittest.TestCase):
    def test_defaults_and_validation(self):
        self.assertEqual(tl.validate_config(None), {"enabled": False, "fps": 24, "full_height": 1080, "schedule": "02:30"})
        self.assertEqual(DEFAULTS["timelapse"], tl.CONFIG_DEFAULTS)
        self.assertEqual(tl.validate_config({"schedule": "3:05", "full_height": 2160})["schedule"], "03:05")
        self.assertIsNone(tl.validate_config({"schedule": None})["schedule"])
        for bad in ({"fps": 0}, {"fps": 61}, {"full_height": 1081}, {"full_height": 4320}, {"schedule": "25:00"},
                    {"enabled": 1}, {"x": 1}, []):
            with self.assertRaises(ValueError, msg=bad):
                tl.validate_config(bad)


class TestCommands(unittest.TestCase):
    def test_encode_cmd(self):
        st = tl.encode_settings(24, tl.full_size({"camera": {"resolution": [4608, 2592]}}, 1080))
        self.assertEqual(st["size"], [1920, 1080])
        cmd = tl.encode_cmd("/usr/bin/ffmpeg", "/tmp/x/%06d.jpg", "/out/seg.mp4.part", st)
        if shutil.which("nice"):
            self.assertEqual(cmd[:3], ["nice", "-n", "19"])
        s = " ".join(cmd)
        for part in ("-f image2 -framerate 24 -start_number 0 -i /tmp/x/%06d.jpg", "-c:v libx264", "-preset veryfast",
                     "-threads 2", "-pix_fmt yuv420p", "-profile:v high", "-g 48 -keyint_min 48 -sc_threshold 0",
                     "-r 24", "-an", "-f mp4 /out/seg.mp4.part"):
            self.assertIn(part, s)
        self.assertIn("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080", s)

    def test_concat_cmd_copies(self):
        s = " ".join(tl.concat_cmd("ffmpeg", "/o/list.txt", "/o/full.mp4.part"))
        self.assertIn("-f concat -safe 0 -i /o/list.txt -c copy", s)
        self.assertNotIn("libx264", s)

    def test_experiment_key(self):
        cfg = {"experiment": {"name": "Drought trial #2", "start_utc": "2026-12-01T12:00:00Z"}}
        key, first = tl.experiment_key(cfg)
        self.assertEqual(first, tl.local_day(DAY0.timestamp()))
        self.assertEqual(key, f"{first}_Drought-trial-2")
        self.assertEqual(tl.experiment_key({"experiment": {"setup_utc": "2026-12-01T12:00:00Z"}})[0], first)
        self.assertEqual(tl.experiment_key({}), ("all", None))


class TestBuild(TimelapseCase):
    def test_three_days_join_to_one_video_with_all_frames(self):
        self.make_days((3, 4, 5))
        res = self.build()
        key = res["experiment"]
        exp = self.out / key
        days = sorted(p.stem for p in (exp / "segments").glob("*.mp4"))
        self.assertEqual(len(days), 3)
        segs = [json.loads((exp / "segments" / f"{d}.mp4").read_text())["frames"] for d in days]
        self.assertEqual(segs, [3, 4, 5])
        full = json.loads((exp / "full.mp4").read_text())
        self.assertEqual(full, {"frames": 12, "joined": 3})
        for pid in ("A1", "B1"):
            self.assertEqual(json.loads((exp / "pots" / f"{pid}.mp4").read_text())["frames"], 12)
            self.assertEqual(len(list((exp / "segments" / "pots" / pid).glob("*.mp4"))), 3)
        self.assertEqual(len(self.ff.encodes()), 9)  # 3 days x (full + 2 pots)
        self.assertEqual(res["failed"], [])
        vids = tl.list_videos(self.out)
        self.assertEqual({(v["kind"], v["pot_id"]) for v in vids}, {("full", None), ("pot", "A1"), ("pot", "B1")})
        self.assertEqual([v["frames"] for v in vids if v["kind"] == "full"], [12])
        self.assertFalse(list(exp.rglob("*.part")))

    def test_frames_in_timestamp_order_across_media_once(self):
        self.make_days((1, 4, 1), pots=())
        dup = self.usb / f"{stem_at(DAY0 + timedelta(days=1))}.jpg"  # also on the stick (mid-move)
        write_jpg(dup)
        days = tl.collect_frames(self.roots())
        d1 = days[tl.local_day((DAY0 + timedelta(days=1)).timestamp())]
        self.assertEqual(len(d1), 4)
        self.assertEqual([f[0] for f in d1], sorted(f[0] for f in d1))
        self.assertEqual({f[2].parent for f in d1}, {self.usb, self.sd})

    def test_incremental_only_changed_day(self):
        self.make_days((3, 4, 5), pots=("A1",))
        self.build()
        n0 = len(self.ff.cmds)
        res = self.build()
        self.assertEqual(len(self.ff.cmds), n0)  # nothing changed: no ffmpeg at all
        self.assertEqual((res["built"], res["joined"], res["unchanged"]), ([], [], 6))
        write_jpg(self.sd / f"{stem_at(DAY0 + timedelta(days=2, hours=3))}.jpg")  # one more photo on day 3
        res = self.build()
        day3 = tl.local_day((DAY0 + timedelta(days=2)).timestamp())
        self.assertEqual(res["built"], [f"full/{day3}"])
        self.assertEqual(res["joined"], ["full"])
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 13)

    def test_settings_change_reencodes_everything(self):
        self.make_days((2, 2, 2), pots=())
        self.build()
        self.cfg["timelapse"]["fps"] = 12
        res = self.build()
        self.assertEqual(len(res["built"]), 3)
        self.assertIn("-framerate 12", " ".join(self.ff.encodes()[-1]))

    def test_dark_frames_skipped(self):
        self.make_days((0, 3, 0), pots=())
        dark = self.sd / f"{stem_at(DAY0 + timedelta(days=1, hours=5))}.jpg"
        write_jpg(dark, brightness=2.0)
        res = self.build()
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 3)
        self.cfg["schedule"]["skip_dark"]["enabled"] = False
        res = self.build()
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 4)

    def test_days_before_experiment_start_left_out(self):
        self.make_days((2, 2, 2), pots=())
        write_jpg(self.sd / f"{stem_at(DAY0 - timedelta(days=5))}.jpg")
        res = self.build()
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 6)

    def test_failed_encode_never_replaces_good_video(self):
        self.make_days((2, 2, 2), pots=())
        res = self.build()
        full = self.out / res["experiment"] / "full.mp4"
        good = full.read_text()
        write_jpg(self.sd / f"{stem_at(DAY0 + timedelta(days=2, hours=4))}.jpg")
        self.ff.fail_on = "concat"
        res = self.build()
        self.assertEqual(full.read_text(), good)
        self.assertTrue(res["failed"])
        self.assertFalse(list(full.parent.rglob("*.part")))
        self.ff.fail_on = None
        self.build()
        self.assertEqual(json.loads(full.read_text())["frames"], 7)

    def test_no_ffmpeg(self):
        old = tl.ffmpeg_path
        tl.ffmpeg_path = lambda: None
        try:
            with self.assertRaisesRegex(RuntimeError, "ffmpeg is not installed"):
                tl.build(self.cfg, self.roots(), self.out, ffmpeg=None, runner=self.ff)
        finally:
            tl.ffmpeg_path = old

    def test_day_segments_for_zip(self):
        self.make_days((1, 1, 1), pots=("A1",))
        res = self.build()
        day = tl.local_day(DAY0.timestamp())
        arcs = [a for _p, a in tl.day_segments(self.out, day)]
        self.assertEqual(arcs, [f"timelapse/{res['experiment']}/full_{day}.mp4",
                                f"timelapse/{res['experiment']}/pots/A1_{day}.mp4"])


class TestService(TimelapseCase):
    def service(self):
        return tl.TimelapseService(lambda: self.cfg, self.roots, lambda: self.out, self.tmp / "state",
                                   runner=self.ff)

    def test_build_now_runs_in_background(self):
        self.make_days((2, 2, 2), pots=())
        self.ff.gate = threading.Event()
        svc = self.service()
        old = tl.ffmpeg_path
        tl.ffmpeg_path = lambda: "ffmpeg"
        try:
            t0 = time.monotonic()
            st = svc.build_now()
            self.assertLess(time.monotonic() - t0, 1.0)  # ffmpeg is blocked, the caller is not
            self.assertTrue(st["running"])
            self.assertTrue(svc.build_now()["running"])  # a second request joins the running build
            self.ff.gate.set()
            svc.build_now(wait=True)
            for _ in range(200):
                if not svc.status()["running"]:
                    break
                time.sleep(0.01)
            st = svc.status()
        finally:
            tl.ffmpeg_path = old
            svc.stop()
        self.assertFalse(st["running"])
        self.assertEqual(st["last"]["built"], 3)

    def test_nightly_due(self):
        svc = self.service()
        at = datetime(2026, 12, 2, 3, 0).timestamp()  # local 03:00
        self.assertFalse(svc.due(at))  # disabled by default
        self.cfg["timelapse"]["enabled"] = True
        self.assertTrue(svc.due(at))
        self.assertFalse(svc.due(datetime(2026, 12, 2, 2, 0).timestamp()))  # before 02:30
        (self.tmp / "state").mkdir()
        (self.tmp / "state" / tl.STATE_NAME).write_text(json.dumps({"last_nightly_day": "2026-12-02"}))
        self.assertFalse(svc.due(at))
        self.cfg["timelapse"]["schedule"] = None
        self.assertFalse(svc.due(datetime(2026, 12, 3, 3, 0).timestamp()))


class TestWiredIntoService(unittest.TestCase):
    """The capture service + web app: endpoints, background builds, day ZIP contents."""

    def setUp(self):
        import yaml

        from trellis_cam.camera import MockCamera
        from trellis_cam.capture import CaptureService
        from trellis_cam import web

        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-tlsvc-"))
        self.data = self.tmp / "data"
        cfgp = self.tmp / "config.yaml"
        cfgp.write_text(yaml.safe_dump({
            "camera_id": "test-cam", "data_dir": str(self.data),
            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": {"enabled": False}},
            "live": {"width": 320, "height": 180}}))
        self.camera = MockCamera()
        self.service = CaptureService(cfgp, self.camera, mock=True)
        self.ff = FakeFfmpeg()
        self.service.timelapse.runner = self.ff
        self.client = web.create_app(self.service).test_client()
        self._old = tl.ffmpeg_path
        tl.ffmpeg_path = lambda: "ffmpeg"

    def tearDown(self):
        tl.ffmpeg_path = self._old
        self.service.stop()
        self.camera.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wait_idle(self):
        for _ in range(500):
            if not self.service.timelapse.status()["running"]:
                return
            time.sleep(0.01)
        self.fail("timelapse build did not finish")

    def test_build_endpoint_list_and_download(self):
        st = self.client.get("/api/timelapse").get_json()
        self.assertTrue(st["ok"])
        self.assertFalse(st["enabled"])
        self.assertEqual(st["videos"], [])
        self.assertIn("timelapse", self.service.status())
        r1 = self.service.capture_now("manual")
        self.service.capture_now("manual")
        r = self.client.post("/api/timelapse/build")
        self.assertEqual(r.status_code, 202)
        self.wait_idle()
        st = self.client.get("/api/timelapse").get_json()
        full = [v for v in st["videos"] if v["kind"] == "full"]
        self.assertEqual(len(full), 1)
        self.assertEqual(full[0]["frames"], 2)
        self.assertTrue(full[0]["url"].startswith("/timelapse/all/"))
        v = self.client.get(full[0]["url"])
        self.assertEqual((v.status_code, v.mimetype), (200, "video/mp4"))
        self.assertEqual(self.client.get("/timelapse/../config.yaml").status_code, 404)
        self.assertEqual(self.client.get("/timelapse.js").status_code, 200)
        # the day's segment is in the day ZIP; crops too (unless crops=0)
        stem = Path(r1["file"]).stem
        crop = self.data / "pots" / "A1" / f"{stem}.jpg"
        write_jpg(crop, size=(32, 32))
        import io
        import zipfile

        z = zipfile.ZipFile(io.BytesIO(self.client.get(f"/download/{r1['day']}.zip").get_data()))
        names = z.namelist()
        self.assertIn(f"{r1['day']}/pots/A1/{stem}.jpg", names)
        self.assertIn(f"timelapse/all/full_{r1['day']}.mp4", names)
        z = zipfile.ZipFile(io.BytesIO(self.client.get(f"/download/{r1['day']}.zip?crops=0").get_data()))
        self.assertNotIn(f"{r1['day']}/pots/A1/{stem}.jpg", z.namelist())

    def test_build_never_blocks_capture(self):
        self.service.capture_now("manual")
        self.ff.gate = threading.Event()
        try:
            self.assertEqual(self.client.post("/api/timelapse/build").status_code, 202)
            for _ in range(200):
                if self.ff.cmds:
                    break
                time.sleep(0.01)
            self.assertTrue(self.ff.cmds)  # ffmpeg "running" (blocked)
            t0 = time.monotonic()
            self.service.capture_now("manual")
            self.assertLess(time.monotonic() - t0, 3.0)
            self.assertTrue(self.service.timelapse.status()["running"])
        finally:
            self.ff.gate.set()
        self.wait_idle()

    def test_no_ffmpeg_is_503(self):
        tl.ffmpeg_path = lambda: None
        self.assertEqual(self.client.post("/api/timelapse/build").status_code, 503)

    def test_config_validated_and_example_yaml(self):
        import yaml

        with self.assertRaises(ValueError):
            self.service.update_config({"timelapse": {"full_height": 1081}})
        self.service.update_config({"timelapse": {"enabled": True, "schedule": "03:15"}})
        self.assertEqual(self.service.timelapse.status()["schedule"], "03:15")
        doc = yaml.safe_load((Path(__file__).resolve().parents[1] / "device" / "config.example.yaml").read_text())
        self.assertEqual(tl.validate_config(doc["timelapse"]), tl.CONFIG_DEFAULTS)


def _real_ffmpeg():
    p = tl.ffmpeg_path()
    if p:
        return p
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _count_frames(ffmpeg, video):
    proc = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(video), "-map", "0:v:0", "-c", "copy",
                           "-f", "null", "-"], capture_output=True, text=True, timeout=60)
    m = re.findall(r"frame=\s*(\d+)", proc.stderr)
    return int(m[-1]) if m else None


@unittest.skipUnless(_real_ffmpeg(), "no ffmpeg binary available")
class TestRealFfmpeg(TimelapseCase):
    def test_real_tiny_encode_and_copy_join(self):
        ffmpeg = _real_ffmpeg()
        try:
            probe = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30)
        except OSError as e:
            self.skipTest(f"ffmpeg not runnable: {e}")
        if "libx264" not in probe.stdout:
            self.skipTest("this ffmpeg has no libx264")
        self.cfg["timelapse"]["full_height"] = 240
        self.cfg["timelapse"]["fps"] = 12
        self.make_days((3, 4, 5), pots=("A1",))
        res = tl.build(self.cfg, self.roots(), self.out, ffmpeg=ffmpeg, today="2099-01-01")
        self.assertEqual(res["failed"], [])
        exp = self.out / res["experiment"]
        self.assertEqual(_count_frames(ffmpeg, exp / "full.mp4"), 12)
        self.assertEqual(_count_frames(ffmpeg, exp / "pots" / "A1.mp4"), 12)
        self.assertFalse(list(exp.rglob("*.part")))


if __name__ == "__main__":
    unittest.main()
