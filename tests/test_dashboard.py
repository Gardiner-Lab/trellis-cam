"""Tests for the review dashboard (unittest + Flask test client; run from the repo root):

    .venv/Scripts/python -m unittest discover -s tests -p "test_dashboard*.py"
"""
from __future__ import annotations

import csv
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

from _optional import require_modules  # noqa: E402

require_modules("cv2", "trellis_dashboard.app")  # desktop-only: skipped on the Pi

import make_synthetic  # noqa: E402
from trellis_dashboard.app import create_app  # noqa: E402
from trellis_dashboard.library import detect_gaps, safe_join, PathError  # noqa: E402

SIZE = (320, 180)


def add_metadata(data_dir: Path) -> None:
    """Give synthetic sidecars device-style camera metadata."""
    for k, p in enumerate(sorted(data_dir.glob("2026-*/*.json"))):
        side = json.loads(p.read_text(encoding="utf-8"))
        side["trigger"] = "schedule"
        side["resolution"] = list(SIZE)
        side["settings"] = {"awb_mode": "auto"}
        side["metadata"] = {"ExposureTime": 10000 + 100 * k, "AnalogueGain": 1.0 + k / 10,
                            "ColourGains": [1.8, 1.5], "Lux": 300.0 + k, "ColourTemperature": 5000 + k,
                            "SensorTemperature": 30.5, "LensPosition": 1.25, "MeanBrightness": 100 + k}
        p.write_text(json.dumps(side), encoding="utf-8")


def remove_frames(data_dir: Path, idx) -> list:
    files = sorted(data_dir.glob("2026-*/*.jpg"))
    gone = []
    for i in idx:
        side = json.loads(files[i].with_suffix(".json").read_text(encoding="utf-8"))
        gone.append(side)
        files[i].unlink()
        files[i].with_suffix(".json").unlink()
    return gone


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_dash_"))
        cls.lib = cls.tmp / "library"
        # 1) healthy dataset with 2 dark frames at the end
        cls.a = cls.lib / "experiment1" / "camA"
        make_synthetic.generate(cls.a, 16, SIZE, dark=2, seed=3)
        add_metadata(cls.a)
        # 2) dataset with an unexplained gap (4 frames missing)
        cls.b = cls.lib / "camB"
        make_synthetic.generate(cls.b, 20, SIZE, seed=4)
        remove_frames(cls.b, range(8, 12))
        # 3) dataset whose gap is explained by skipped.csv (lights off)
        cls.c = cls.lib / "camC"
        make_synthetic.generate(cls.c, 20, SIZE, seed=5)
        gone = remove_frames(cls.c, range(5, 10))
        with open(cls.c / "skipped.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["timestamp_utc", "timestamp_local", "reason", "brightness", "lux", "exposure_time_us", "analogue_gain"])
            for s in gone:
                w.writerow([s["timestamp_utc"], s["timestamp_local"], "dark", 2.5, 0.4, 200000, 8.0])
        (cls.lib / "notes.txt").write_text("not a dataset", encoding="utf-8")
        (cls.tmp / "secret.txt").write_text("outside the library", encoding="utf-8")
        cls.app = create_app(cls.lib, warm=False)
        cls.app.testing = True
        cls.client = cls.app.test_client()
        cls.ids = {d["name"]: d["id"] for d in cls.client.get("/api/library").get_json()["datasets"]}

    @classmethod
    def tearDownClass(cls):
        jobs = cls.app.config["JOBS"]
        jobs.cancel()
        for _ in range(50):
            if not jobs.busy():
                break
            time.sleep(0.2)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def ds(self, name):
        return self.app.config["LIBRARY"].get(self.ids[name])

    # -- overview -------------------------------------------------------------------------------

    def test_index_page(self):
        with self.client.get("/") as r:
            self.assertEqual(r.status_code, 200)
            self.assertIn(b"/static/app.js", r.data)
            self.assertNotIn(b"http", r.data)  # no CDNs / external resources
        with self.client.get("/static/app.js") as r:
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(b"https://", r.data)

    def test_top_bar_has_pages_actions_and_the_menu_script(self):
        # pages (nav) and actions (buttons other scripts add before #jobPill) are kept apart, and
        # the drop-down menu's script, which add-on pages may load too, is served
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="topNav"', html)
        self.assertLess(html.index('id="topActions"'), html.index('id="jobPill"'))
        self.assertLess(html.index("/static/topnav.js"), html.index("/static/app.js"))
        with self.client.get("/static/topnav.js") as r:
            self.assertEqual(r.status_code, 200)
            self.assertIn(b"TrellisTopNav", r.data)

    def test_overview(self):
        self.ds("experiment1/camA").warm()  # brightness known -> latest thumbnail skips dark frames
        data = self.client.get("/api/library").get_json()
        by = {d["name"]: d for d in data["datasets"]}
        self.assertEqual(set(by), {"experiment1/camA", "camB", "camC"})
        a, b, c = by["experiment1/camA"], by["camB"], by["camC"]
        self.assertEqual((a["count"], b["count"], c["count"]), (16, 16, 15))
        self.assertEqual(a["camera_id"], "synthcam")
        self.assertAlmostEqual(a["interval_s"], 600)
        self.assertEqual(a["n_flagged_gaps"], 0)
        self.assertEqual((b["n_flagged_gaps"], b["missed"]), (1, 4))
        self.assertEqual((c["n_flagged_gaps"], c["n_dark_gaps"], c["n_skipped"]), (0, 1, 5))
        self.assertTrue(a["first"].startswith("2026-12-01T09:00"))
        self.assertTrue(a["latest_thumb"].endswith("/thumb/13"), a["latest_thumb"])
        self.assertEqual(a["n_dark"], 2)
        self.assertEqual(a["n_videos"], 0)

    def test_dataset_detail_gaps(self):
        d = self.client.get(f"/api/ds/{self.ids['camB']}").get_json()
        self.assertEqual(len(d["gaps"]), 1)
        g = d["gaps"][0]
        self.assertEqual((g["after"], g["missed"], g["kind"]), (7, 4, "missed"))
        self.assertAlmostEqual(g["duration_s"], 3000)
        g = self.client.get(f"/api/ds/{self.ids['camC']}").get_json()["gaps"][0]
        self.assertEqual((g["kind"], g["skipped"]), ("dark", 5))

    # -- frames & series --------------------------------------------------------------------------

    def test_frames_and_series(self):
        ds_id = self.ids["experiment1/camA"]
        self.ds("experiment1/camA").warm()
        d = self.client.get(f"/api/ds/{ds_id}/frames").get_json()
        self.assertEqual(d["n"], 16)
        self.assertEqual(d["t"], sorted(d["t"]))
        self.assertTrue(d["rel"][0].startswith("2026-12-01/synthcam_20261201T080000Z"))
        series = {s["key"]: s["values"] for s in d["series"]}
        for key in ("luma", "mean_brightness", "exposure_ms", "analogue_gain", "colour_temperature", "lux",
                    "sensor_temperature", "lens_position", "colour_gain_r", "colour_gain_b"):
            self.assertIn(key, series)
            self.assertEqual(len(series[key]), 16)
        self.assertAlmostEqual(series["exposure_ms"][1], 10.1)
        self.assertEqual(series["colour_gain_b"][0], 1.5)
        self.assertEqual(series["mean_brightness"][3], 103)
        self.assertEqual(d["luma_pending"], 0)
        luma = series["luma"]
        self.assertTrue(all(v < 10 for v in luma[-2:]), luma)
        self.assertTrue(all(v > 50 for v in luma[:-2]), luma)
        self.assertIsNone(d["report"])
        # overview now counts the dark frames
        lib = self.client.get("/api/library").get_json()
        self.assertEqual({x["name"]: x["n_dark"] for x in lib["datasets"]}["experiment1/camA"], 2)
        # plain dataset without metadata only has luma
        d = self.client.get(f"/api/ds/{self.ids['camB']}/frames").get_json()
        self.assertEqual([s["key"] for s in d["series"]], ["luma"])
        d = self.client.get(f"/api/ds/{self.ids['camC']}/frames").get_json()
        self.assertEqual(len(d["skipped"]), 5)

    def test_frame_metadata(self):
        ds_id = self.ids["experiment1/camA"]
        m = self.client.get(f"/api/ds/{ds_id}/frame/2").get_json()
        self.assertEqual(m["sidecar"]["metadata"]["Lux"], 302.0)
        self.assertEqual((m["w"], m["h"]), SIZE)
        self.assertEqual(self.client.get(f"/api/ds/{ds_id}/frame/99").status_code, 404)

    def test_thumbnails_and_images(self):
        ds_id = self.ids["camB"]
        with self.client.get(f"/api/ds/{ds_id}/thumb/0") as r:  # device-style .thumbs exists for frame 0
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.data[:2], b"\xff\xd8")
        with self.client.get(f"/api/ds/{ds_id}/thumb/5") as r:  # generated into .dashboard_cache
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.mimetype, "image/jpeg")
        self.assertTrue(list((self.b / ".dashboard_cache" / "thumbs").rglob("*.jpg")))
        r = self.client.get(f"/api/ds/{ds_id}/image/5")
        self.assertEqual(r.status_code, 200)
        self.assertGreater(len(r.data), 1000)
        self.assertEqual(self.client.get(f"/api/ds/{ds_id}/thumb/500").status_code, 404)
        r.close()

    # -- security ---------------------------------------------------------------------------------

    def test_traversal_rejected(self):
        ds_id = self.ids["camB"]
        ok = self.client.get(f"/api/ds/{ds_id}/file?path=captures.csv")
        self.assertEqual(ok.status_code, 200)
        ok.close()
        for bad in ("../../secret.txt", "..\\..\\secret.txt", "2026-12-01/../../../secret.txt",
                    "/etc/passwd", "C:/Windows/win.ini", "C:secret.txt", "\\\\server\\share\\x", ""):
            r = self.client.get(f"/api/ds/{ds_id}/file", query_string={"path": bad})
            self.assertIn(r.status_code, (400, 404), bad)
            self.assertNotIn(b"outside the library", r.data)
        for bad in ("..%2F..%2F..%2Fsecret.mp4", "..%5C..%5Csecret.mp4", "x.txt"):
            r = self.client.get(f"/api/ds/{ds_id}/video/{bad}")
            self.assertIn(r.status_code, (400, 404), bad)
        self.assertEqual(self.client.get("/api/ds/..%2F..%2F/frames").status_code, 404)
        self.assertEqual(self.client.get("/api/ds/0123456789/frames").status_code, 404)
        self.assertEqual(self.client.get("/static/../app.py").status_code, 404)
        with self.assertRaises(PathError):
            safe_join(self.lib, "a/../../b")

    def test_host_and_origin_guard(self):
        self.assertEqual(self.client.get("/api/library", headers={"Host": "evil.example"}).status_code, 403)
        r = self.client.post(f"/api/ds/{self.ids['camB']}/annotations", json={"frame": 0, "text": "x"},
                             headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        r = self.client.post(f"/api/ds/{self.ids['camB']}/annotations", data="frame=0&text=x",
                             content_type="application/x-www-form-urlencoded")
        self.assertEqual(r.status_code, 415)

    # -- annotations ------------------------------------------------------------------------------

    def test_annotation_crud(self):
        ds_id = self.ids["camB"]
        base = f"/api/ds/{ds_id}/annotations"
        r = self.client.post(base, json={"frame": 3, "text": "first true leaf", "tags": "leaf, growth"})
        self.assertEqual(r.status_code, 201, r.data)
        a = r.get_json()
        self.assertEqual(a["tags"], ["leaf", "growth"])
        self.assertTrue(a["file"].endswith(".jpg"))
        t2 = self.client.get(f"/api/ds/{ds_id}/frames").get_json()["t"][10]
        b = self.client.post(base, json={"t": t2, "text": "watered"}).get_json()
        self.assertEqual(self.client.post(base, json={"frame": 3, "text": "  "}).status_code, 400)
        self.assertEqual(self.client.post(base, json={"frame": 999, "text": "x"}).status_code, 400)
        items = self.client.get(base).get_json()["annotations"]
        self.assertEqual([x["id"] for x in items], [a["id"], b["id"]])
        self.assertTrue((self.b / "annotations.json").is_file())
        r = self.client.put(f"{base}/{a['id']}", json={"text": "first true leaves"})
        self.assertEqual(r.get_json()["text"], "first true leaves")
        self.assertEqual(self.client.put(f"{base}/nope", json={"text": "x"}).status_code, 404)
        csv_text = self.client.get(f"/api/ds/{ds_id}/annotations.csv").data.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual([r["text"] for r in rows], ["first true leaves", "watered"])
        self.assertEqual(rows[0]["tags"], "leaf;growth")
        self.assertEqual(self.client.delete(f"{base}/{b['id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"{base}/{b['id']}").status_code, 404)
        self.assertEqual(len(self.client.get(base).get_json()["annotations"]), 1)

    # -- render job -------------------------------------------------------------------------------

    def test_render_job_end_to_end(self):
        ds_id = self.ids["experiment1/camA"]
        bad = self.client.post(f"/api/ds/{ds_id}/render", json={"name": "../x", "size": "320x180"})
        self.assertEqual(bad.status_code, 400)
        bad = self.client.post(f"/api/ds/{ds_id}/render", json={"name": "x", "size": "321x180"})
        self.assertEqual(bad.status_code, 400)
        r = self.client.post(f"/api/ds/{ds_id}/render", json={
            "name": "tiny", "size": "320x180", "fps": 10, "deflicker": "smooth", "stabilize": True,
            "crop": [10, 10, 300, 160], "overlay": True, "codec": "h264", "crf": 28})
        self.assertEqual(r.status_code, 202, r.data)
        busy = self.client.post(f"/api/ds/{ds_id}/render", json={"name": "tiny2", "size": "320x180"})
        self.assertEqual(busy.status_code, 409)
        deadline = time.time() + 240
        job = None
        while time.time() < deadline:
            job = self.client.get("/api/job").get_json()["job"]
            if job["status"] not in ("queued", "running"):
                break
            time.sleep(0.5)
        self.assertEqual(job["status"], "done", job)
        out = self.a / "renders" / "tiny.mp4"
        self.assertTrue(out.is_file())
        self.assertGreater(out.stat().st_size, 1000)
        params = json.loads((self.a / "renders" / "tiny.json").read_text(encoding="utf-8"))
        self.assertEqual(params["status"], "done")
        self.assertEqual(params["options"]["size"], "320x180")
        self.assertEqual(params["options"]["crop"], [10, 10, 300, 160])
        self.assertTrue((self.a / "renders" / "tiny.csv").is_file())
        vids = self.client.get(f"/api/ds/{ds_id}/videos").get_json()["videos"]
        self.assertEqual([v["name"] for v in vids], ["tiny.mp4"])
        v = vids[0]
        self.assertEqual((v["width"], v["height"]), (320, 180))
        self.assertIn("--size 320x180", v["comment"] or "")  # render args embedded in the mp4
        self.assertEqual(v["report"], "tiny.csv")
        r = self.client.get(f"/api/ds/{ds_id}/video/tiny.mp4", headers={"Range": "bytes=0-99"})
        self.assertEqual(r.status_code, 206)
        self.assertEqual(len(r.data), 100)
        r.close()
        d = self.client.get(f"/api/ds/{ds_id}/frames?report=tiny.csv").get_json()
        self.assertEqual(d["report"]["name"], "tiny.csv")
        self.assertEqual(d["report"]["matched"], 16)
        self.assertEqual(d["report"]["status"][-1], "dropped:dark")
        self.assertIsNotNone(d["report"]["series"]["dx"][3])
        dup = self.client.post(f"/api/ds/{ds_id}/render", json={"name": "tiny", "size": "320x180"})
        self.assertEqual(dup.status_code, 409)
        # renders/ must not be picked up as frames
        self.assertEqual(self.client.get(f"/api/ds/{ds_id}?refresh=1").get_json()["count"], 16)


class GapUnits(unittest.TestCase):
    def test_nightly_schedule_not_flagged(self):
        t0 = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)
        ts = []
        for day in range(3):  # captures 07:00-20:50 every 10 min, three days
            for k in range(84):
                ts.append(t0 + timedelta(days=day, minutes=10 * k))
        ts = [x for x in ts if not (x.day == 2 and 12 <= x.hour < 13)]  # an unexpected 1 h outage
        t = [x.timestamp() for x in ts]
        mins = [x.hour * 60 + x.minute for x in ts]
        g = detect_gaps(t, mins)
        self.assertEqual(g["interval_s"], 600)
        self.assertEqual(g["n_gaps"], 3)
        self.assertEqual(g["n_scheduled"], 2)
        self.assertEqual(g["n_flagged"], 1)
        self.assertEqual(g["missed"], 6)

    def test_too_few_frames(self):
        self.assertEqual(detect_gaps([1.0, 2.0], [0, 0])["gaps"], [])


class GuardsAndErrors(unittest.TestCase):
    """Who may change things, what an error looks like, and the library's list of removed folders."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis_guard_"))
        self.lib = self.tmp / "lib"
        for name in ("camA", "camB", "camC"):
            make_synthetic.generate(self.lib / name, 3, (64, 36), seed=len(name))
        self.app = create_app(self.lib, warm=False)
        self.client = self.app.test_client()

    def tearDown(self):
        self.app.config["LIBRARY"].stop()
        self.lib.chmod(0o755)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ids(self):
        return {d["name"]: d["id"] for d in self.client.get("/api/library").get_json()["datasets"]}

    def test_only_a_page_of_this_server_may_post(self):
        def post(origin, host="127.0.0.1:8765"):
            headers = {"Host": host}
            if origin is not None:
                headers["Origin"] = origin
            return self.client.post("/api/job/cancel", headers=headers).status_code
        self.assertEqual(post("http://127.0.0.1:8765"), 200)                    # the window itself
        self.assertEqual(post(None), 200)                                       # no Origin: curl, scripts
        self.assertEqual(post("http://localhost:8765"), 200)                    # another name for this computer
        for other in ("http://127.0.0.1:8888", "http://localhost:3000", "http://127.0.0.1",
                      "https://127.0.0.1:8765", "null", "http://evil.example:8765", "http://127.0.0.1:8765.evil"):
            self.assertEqual(post(other), 403, other)                           # Jupyter, dev servers, other sites
        self.assertEqual(post("http://localhost", host="localhost"), 200)
        self.assertEqual(post("http://[::1]:8765", host="[::1]:8765"), 200)
        self.assertEqual(post("http://[::1]:9999", host="[::1]:8765"), 403)

    def test_errors_of_the_api_are_sentences_not_pages(self):
        from flask import abort

        @self.app.get("/api/test-boom")
        def boom():
            raise RuntimeError("the disk said no")

        @self.app.get("/api/test-said")
        def said():
            abort(500, "the model file could not be read")

        @self.app.get("/api/test-big")
        def big():
            abort(413, "that file is too large to upload")
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.app.logger.disabled = True  # the traceback is expected here
        r = self.client.get("/api/test-boom")                                   # an exception nobody caught
        self.assertEqual((r.status_code, r.is_json), (500, True))
        self.assertIn("the disk said no", r.get_json()["error"])
        r = self.client.get("/api/test-said")                                   # a route's own sentence
        self.assertEqual((r.status_code, r.get_json()), (500, {"error": "the model file could not be read"}))
        r = self.client.get("/api/test-big")
        self.assertEqual((r.status_code, r.get_json()), (413, {"error": "that file is too large to upload"}))
        self.app.config["MAX_CONTENT_LENGTH"] = 10
        r = self.client.post("/api/library/put-back", json={"rel": "x" * 100})
        self.assertEqual((r.status_code, r.is_json), (413, True))

    def test_removing_at_the_same_time_loses_nothing(self):
        import threading
        ids = self.ids()
        lib = self.app.config["LIBRARY"]
        sets = [lib.get(i) for i in ids.values()]
        threads = [threading.Thread(target=lib.remove, args=(ds,)) for ds in sets for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(lib.removed(), ["camA", "camB", "camC"])
        self.assertEqual([p.name for p in self.lib.iterdir() if p.name.endswith(".part")], [])

    def test_a_read_only_library_says_so(self):
        ids = self.ids()
        self.lib.chmod(0o555)
        r = self.client.post(f"/api/ds/{ids['camA']}/remove")
        self.assertEqual(r.status_code, 400)
        self.assertIn("read-only", r.get_json()["error"])
        self.assertEqual(sorted(self.ids()), ["camA", "camB", "camC"])


if __name__ == "__main__":
    unittest.main()
