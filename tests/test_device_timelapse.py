"""Tests for device/trellis_cam/timelapse.py: per-day segments joined into one experiment video.

A fake ffmpeg runner records the commands and writes JSON "videos" ({frames: n}) so frame counts can
be checked without ffmpeg; one test runs a real tiny encode when an ffmpeg binary is available
(PATH, $TRELLIS_FFMPEG or the imageio-ffmpeg wheel from desktop/requirements.txt).

Run from the repo root:
    .venv/Scripts/python -m unittest tests.test_device_timelapse
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))

import yaml  # noqa: E402
from PIL import Image  # noqa: E402

from trellis_cam import timelapse as tl  # noqa: E402
from trellis_cam.config import DEFAULTS, deep_merge  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _device_isolation import NO_USB, block_real_usb  # noqa: E402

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
                                                        "start_utc": DAY0.strftime("%Y-%m-%dT%H:%M:%SZ")}})
        self.ff = FakeFfmpeg()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def roots(self):
        return [("usb", self.usb), ("sd", self.sd)]

    def make_days(self, counts=(3, 4, 5)):
        """counts[i] photos on day i in YYYY-MM-DD/ day folders, alternating USB and SD; day 0 also
        has flat files (photos straight in the medium folder are read too)."""
        for i, n in enumerate(counts):
            for k in range(n):
                dt = DAY0 + timedelta(days=i, minutes=10 * k)
                stem = stem_at(dt)
                if i == 0 and k % 2:
                    write_jpg(self.sd / f"{stem}.jpg")  # flat
                else:
                    write_jpg((self.usb if k % 2 else self.sd) / tl.local_day(dt.timestamp()) / f"{stem}.jpg")

    def build(self, **kw):
        return tl.build(self.cfg, self.roots(), self.out, ffmpeg="ffmpeg", runner=self.ff, today="2099-01-01", **kw)


class TestConfig(unittest.TestCase):
    def test_defaults_and_validation(self):
        self.assertEqual(tl.validate_config(None), {"enabled": False, "fps": 24, "full_height": 1080, "schedule": "02:30"})
        self.assertEqual(DEFAULTS["timelapse"], tl.CONFIG_DEFAULTS)
        self.assertEqual(tl.validate_config({"schedule": "3:05", "full_height": 2160})["schedule"], "03:05")
        self.assertIsNone(tl.validate_config({"schedule": None})["schedule"])
        self.assertIsNone(tl.validate_config({"schedule": ""})["schedule"])  # empty time field in the web UI
        for bad in ({"fps": 0}, {"fps": 61}, {"full_height": 1081}, {"full_height": 4320}, {"schedule": "25:00"},
                    {"enabled": 1}, {"x": 1}, {"crops": {}}, []):
            with self.assertRaises(ValueError, msg=bad):
                tl.validate_config(bad)

    def test_example_yaml_matches_defaults(self):
        doc = yaml.safe_load((ROOT / "device" / "config.example.yaml").read_text(encoding="utf-8"))
        self.assertEqual(tl.validate_config(doc["timelapse"]), tl.CONFIG_DEFAULTS)


class TestCommands(unittest.TestCase):
    def test_encode_cmd(self):
        cfg = {"camera": {"resolution": [4608, 2592]}}
        st = tl.encode_settings(24, tl.full_size(cfg, 1080), tl.lowres_factor(cfg, 1080))
        self.assertEqual(st["size"], [1920, 1080])
        self.assertEqual(st["lowres"], 1)  # 12 MP decoded at 2304x1296: still >= 1080 rows
        cmd = tl.encode_cmd("/usr/bin/ffmpeg", "/tmp/x/%06d.jpg", "/out/seg.mp4.part", st)
        if shutil.which("nice"):
            self.assertEqual(cmd[:3], ["nice", "-n", "19"])
        s = " ".join(cmd)
        for part in ("-threads 2 -lowres 1 -f image2 -framerate 24 -start_number 0 -i /tmp/x/%06d.jpg",
                     "-c:v libx264", "-preset veryfast", "-pix_fmt yuv420p", "-profile:v high",
                     "-g 48 -keyint_min 48 -sc_threshold 0", "-r 24", "-an", "-f mp4 /out/seg.mp4.part"):
            self.assertIn(part, s)
        self.assertIn("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080", s)
        self.assertEqual(s.count("-threads 2"), 2)  # decoder and encoder: few frames in memory

    def test_lowres_factor(self):
        cam = {"camera": {"resolution": [4608, 2592]}}
        self.assertEqual([tl.lowres_factor(cam, h) for h in (2160, 1440, 1080, 720, 480, 240)], [0, 0, 1, 1, 2, 3])
        self.assertNotIn("-lowres", tl.encode_cmd("ffmpeg", "x", "y", tl.encode_settings(24, (3840, 2160), 0)))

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

    @unittest.skipUnless(sys.executable and Path(sys.executable).exists(), "needs a Python to stand in for ffmpeg")
    def test_run_ffmpeg_cancel_kills_the_process(self):
        cancel = threading.Event()
        threading.Timer(0.3, cancel.set).start()
        t0 = time.monotonic()
        with self.assertRaises(tl.Cancelled):
            tl.run_ffmpeg([sys.executable, "-c", "import time; time.sleep(30)"], cancel=cancel)
        self.assertLess(time.monotonic() - t0, 5)
        with self.assertRaisesRegex(RuntimeError, "ffmpeg failed \\(3\\): bad"):
            tl.run_ffmpeg([sys.executable, "-c", "import sys; sys.stderr.write('x\\nbad\\n'); sys.exit(3)"])


class TestBuild(TimelapseCase):
    def test_three_days_join_to_one_video_with_all_frames(self):
        self.make_days((3, 4, 5))
        res = self.build()
        exp = self.out / res["experiment"]
        self.assertEqual(res["experiment"], f"{tl.local_day(DAY0.timestamp())}_drought-trial")
        days = sorted(p.stem for p in (exp / "segments").glob("*.mp4"))
        self.assertEqual(len(days), 3)
        segs = [json.loads((exp / "segments" / f"{d}.mp4").read_text())["frames"] for d in days]
        self.assertEqual(segs, [3, 4, 5])
        self.assertEqual(json.loads((exp / "full.mp4").read_text()), {"frames": 12, "joined": 3})
        self.assertEqual(len(self.ff.encodes()), 3)
        self.assertEqual(res["failed"], [])
        vids = tl.list_videos(self.out)
        self.assertEqual(len(vids), 1)
        self.assertEqual((vids[0]["frames"], vids[0]["segments"], vids[0]["path"]),
                         (12, 3, f"{res['experiment']}/full.mp4"))
        self.assertFalse(list(exp.rglob("*.part")))
        self.assertFalse(list(exp.rglob("*.list.txt")))

    def test_frames_in_timestamp_order_across_media_once(self):
        self.make_days((1, 4, 1))
        day1 = DAY0 + timedelta(days=1)
        dup = self.usb / f"{stem_at(day1)}.jpg"  # also on the stick, flat (mid-move)
        write_jpg(dup)
        days = tl.collect_frames(self.roots())
        d1 = days[tl.local_day(day1.timestamp())]
        self.assertEqual(len(d1), 4)
        self.assertEqual([f[0] for f in d1], sorted(f[0] for f in d1))
        self.assertTrue(any(self.usb in f[2].parents for f in d1))
        self.assertTrue(any(self.sd in f[2].parents for f in d1))

    def test_ignores_non_photos(self):
        self.make_days((2, 0, 0))
        write_jpg(self.sd / "notes.jpg")
        write_jpg(self.sd / ".thumbs" / tl.local_day(DAY0.timestamp()) / f"{stem_at(DAY0)}.jpg")
        write_jpg(self.sd / "_calibration" / "s1" / f"{stem_at(DAY0, 'cal')}.jpg")
        self.assertEqual(sum(len(v) for v in tl.collect_frames(self.roots()).values()), 2)

    def test_incremental_only_changed_day(self):
        self.make_days((3, 4, 5))
        self.build()
        n0 = len(self.ff.cmds)
        res = self.build()
        self.assertEqual(len(self.ff.cmds), n0)  # nothing changed: no ffmpeg at all
        self.assertEqual((res["built"], res["joined"], res["unchanged"]), ([], [], 3))
        day3 = DAY0 + timedelta(days=2, hours=3)
        write_jpg(self.sd / tl.local_day(day3.timestamp()) / f"{stem_at(day3)}.jpg")  # one more photo on day 3
        res = self.build()
        self.assertEqual(res["built"], [tl.local_day(day3.timestamp())])
        self.assertEqual(res["joined"], ["full"])
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 13)

    def test_moving_a_photo_to_the_stick_does_not_reencode(self):
        self.make_days((2, 2, 2))
        self.build()
        day = tl.local_day(DAY0.timestamp())
        src = next((self.sd / day).glob("*.jpg"))
        (self.usb / day).mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(self.usb / day / src.name))
        res = self.build()
        self.assertEqual(res["built"], [])

    def test_settings_change_reencodes_everything(self):
        self.make_days((2, 2, 2))
        self.build()
        self.cfg["timelapse"]["fps"] = 12
        res = self.build()
        self.assertEqual(len(res["built"]), 3)
        self.assertIn("-framerate 12", " ".join(self.ff.encodes()[-1]))

    def test_dark_frames_skipped(self):
        self.make_days((0, 3, 0))
        when = DAY0 + timedelta(days=1, hours=5)
        write_jpg(self.sd / tl.local_day(when.timestamp()) / f"{stem_at(when)}.jpg", brightness=2.0)
        res = self.build()
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 3)
        self.cfg["schedule"]["skip_dark"]["enabled"] = False
        res = self.build()
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 4)

    def test_days_before_experiment_start_left_out(self):
        self.make_days((2, 2, 2))
        early = DAY0 - timedelta(days=5)
        write_jpg(self.sd / tl.local_day(early.timestamp()) / f"{stem_at(early)}.jpg")
        res = self.build()
        self.assertEqual(json.loads((self.out / res["experiment"] / "full.mp4").read_text())["frames"], 6)

    def test_no_experiment_uses_every_photo(self):
        self.make_days((1, 1, 0))
        early = DAY0 - timedelta(days=5)
        write_jpg(self.sd / tl.local_day(early.timestamp()) / f"{stem_at(early)}.jpg")
        self.cfg["experiment"]["start_utc"] = None
        res = self.build()
        self.assertEqual(res["experiment"], "all")
        self.assertEqual(json.loads((self.out / "all" / "full.mp4").read_text())["frames"], 3)

    def test_failed_encode_never_replaces_good_video(self):
        self.make_days((2, 2, 2))
        res = self.build()
        full = self.out / res["experiment"] / "full.mp4"
        good = full.read_text()
        when = DAY0 + timedelta(days=2, hours=4)
        write_jpg(self.sd / tl.local_day(when.timestamp()) / f"{stem_at(when)}.jpg")
        self.ff.fail_on = "concat"
        res = self.build()
        self.assertEqual(full.read_text(), good)
        self.assertTrue(res["failed"])
        self.assertFalse(list(full.parent.rglob("*.part")))
        self.ff.fail_on = None
        self.build()
        self.assertEqual(json.loads(full.read_text())["frames"], 7)

    def test_stop_between_segments_keeps_finished_ones(self):
        self.make_days((2, 2, 2))
        stop = threading.Event()
        real = self.ff

        def runner(cmd):
            real(cmd)
            stop.set()  # "eject" right after the first segment

        res = tl.build(self.cfg, self.roots(), self.out, ffmpeg="ffmpeg", runner=runner, today="2099-01-01",
                       stop=stop)
        self.assertTrue(res["cancelled"])
        self.assertEqual(len(res["built"]), 1)
        self.assertEqual(res["removed"], [])
        self.assertFalse((self.out / res["experiment"] / "full.mp4").exists())
        res = self.build()  # the next run continues
        self.assertEqual((len(res["built"]), res["unchanged"], res["joined"]), (2, 1, ["full"]))

    def test_no_ffmpeg(self):
        old = tl.ffmpeg_path
        tl.ffmpeg_path = lambda: None
        try:
            with self.assertRaisesRegex(RuntimeError, "ffmpeg is not installed"):
                tl.build(self.cfg, self.roots(), self.out, ffmpeg=None, runner=self.ff)
        finally:
            tl.ffmpeg_path = old

    def test_day_segments_for_zip(self):
        self.make_days((1, 1, 1))
        res = self.build()
        day = tl.local_day(DAY0.timestamp())
        self.assertEqual([a for _p, a in tl.day_segments(self.out, day)],
                         [f"timelapse/{res['experiment']}/full_{day}.mp4"])
        self.assertEqual(tl.day_segments(self.out, "../x"), [])


class TestService(TimelapseCase):
    def service(self):
        return tl.TimelapseService(lambda: self.cfg, self.roots, lambda: self.out, self.tmp / "state",
                                   runner=self.ff)

    def test_build_now_runs_in_background(self):
        self.make_days((2, 2, 2))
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
        self.assertTrue(st["last"]["joined"])

    def test_cancel_stops_a_running_build(self):
        self.make_days((2, 2, 2))
        self.ff.gate = threading.Event()
        svc = self.service()
        old = tl.ffmpeg_path
        tl.ffmpeg_path = lambda: "ffmpeg"
        self.addCleanup(setattr, tl, "ffmpeg_path", old)
        svc.build_now()
        for _ in range(200):
            if self.ff.cmds:
                break
            time.sleep(0.01)
        threading.Timer(0.2, self.ff.gate.set).start()  # the fake ffmpeg finishes its segment
        self.assertTrue(svc.cancel(timeout=10))
        st = svc.status()
        self.assertFalse(st["running"])
        self.assertTrue(st["last"]["cancelled"])
        self.assertEqual(st["last"]["built"], 1)
        self.assertTrue(svc.cancel())  # nothing running: no-op
        svc.stop()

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
    """The capture service + web app: endpoints, background builds, day ZIP contents, settings."""

    def setUp(self):
        from trellis_cam.camera import MockCamera
        from trellis_cam.capture import CaptureService
        from trellis_cam import web

        self.tmp = Path(tempfile.mkdtemp(prefix="trellis-tlsvc-"))
        block_real_usb(self)
        self.data = self.tmp / "data"
        cfgp = self.tmp / "config.yaml"
        cfgp.write_text(yaml.safe_dump({
            "camera_id": "test-cam", "data_dir": str(self.data),
            "camera": {"resolution": [640, 360], "jpeg_quality": 85},
            "storage": {"min_free_mb": 0, "thumbnail_width": 160, "usb": NO_USB},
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
        self.assertEqual(len(st["videos"]), 1)
        v = st["videos"][0]
        self.assertEqual(v["frames"], 2)
        self.assertEqual(v["url"], "/timelapse/all/full.mp4")
        resp = self.client.get(v["url"])
        self.assertEqual((resp.status_code, resp.mimetype), (200, "video/mp4"))
        resp.close()
        resp = self.client.get(v["url"] + "?dl=1")
        self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
        resp.close()
        for bad in ("/timelapse/../config.yaml", "/timelapse/all/manifest.json", "/timelapse/all/x.mp4"):
            self.assertEqual(self.client.get(bad).status_code, 404, bad)
        seg = self.client.get(f"/timelapse/all/segments/{r1['day']}.mp4")
        self.assertEqual(seg.status_code, 200)
        seg.close()
        # the day's segment is in the day ZIP, next to the photos
        z = zipfile.ZipFile(io.BytesIO(self.client.get(f"/download/{r1['day']}.zip").get_data()))
        names = z.namelist()
        self.assertIn(f"timelapse/all/full_{r1['day']}.mp4", names)
        self.assertIn(f"{r1['day']}/{Path(r1['file']).name}", names)

    def test_static_card_and_settings_on_the_camera_page(self):
        html = self.client.get("/?nosetup=1").get_data(as_text=True)
        for needle in ('id="tl-card"', 'data-path="timelapse.enabled"', 'data-path="timelapse.schedule"',
                       'data-path="timelapse.fps"', 'data-path="timelapse.full_height"', "/static/timelapse.js"):
            self.assertIn(needle, html)
        js = self.client.get("/static/timelapse.js")
        self.assertEqual(js.status_code, 200)
        js.close()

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
        self.assertFalse(self.client.get("/api/timelapse").get_json()["ffmpeg"])

    def test_config_validated(self):
        with self.assertRaises(ValueError):
            self.service.update_config({"timelapse": {"full_height": 1081}})
        self.service.update_config({"timelapse": {"enabled": True, "schedule": "03:15"}})
        self.assertEqual(self.service.timelapse.status()["schedule"], "03:15")
        # what the settings form posts (an empty time field = on demand only)
        r = self.client.post("/api/config", json={"timelapse": {"enabled": False, "schedule": "", "fps": 12,
                                                                "full_height": 720}})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.service.cfg["timelapse"],
                         {"enabled": False, "schedule": None, "fps": 12, "full_height": 720})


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
        # 1/2-size JPEG decoding (lowres 1) as on the Pi: 1280x720 photos -> 240p video
        self.cfg["camera"]["resolution"] = [1280, 720]
        self.cfg["timelapse"]["full_height"] = 240
        self.cfg["timelapse"]["fps"] = 12
        for i, n in enumerate((3, 4, 5)):
            for k in range(n):
                dt = DAY0 + timedelta(days=i, minutes=10 * k)
                write_jpg(self.sd / tl.local_day(dt.timestamp()) / f"{stem_at(dt)}.jpg", size=(1280, 720),
                          colour=(20 * k, 100, 40))
        self.assertEqual(tl.lowres_factor(self.cfg, 240), 1)
        res = tl.build(self.cfg, self.roots(), self.out, ffmpeg=ffmpeg, today="2099-01-01")
        self.assertEqual(res["failed"], [])
        exp = self.out / res["experiment"]
        self.assertEqual(_count_frames(ffmpeg, exp / "full.mp4"), 12)
        self.assertFalse(list(exp.rglob("*.part")))


if __name__ == "__main__":
    unittest.main()
