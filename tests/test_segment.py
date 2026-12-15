"""Tests for trellis_segment with the colour backend (main .venv; must not import torch):

    .venv/Scripts/python -m unittest tests.test_segment
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_render.frames import discover  # noqa: E402
from trellis_segment import cli as seg_cli  # noqa: E402
from trellis_segment.core import (Detection, from_full_mask, rle_decode, rle_encode,  # noqa: E402
                                  split_by_seeds)
from trellis_segment.layout import TrayLayout, detect_tray  # noqa: E402
from trellis_segment.measure import PLANT_COLUMNS, SUMMARY_COLUMNS  # noqa: E402
from trellis_segment.pipeline import SegmentError, read_image, run, segment_dir  # noqa: E402
from trellis_segment.tracking import Tracker  # noqa: E402

SIZE = (800, 600)
COUNT = 10
DARK = (6,)
MM_PER_PX = 0.2
CELLS = {"A1": {"plant_id": "WT-1", "genotype": "Col-0", "treatment": "control"},
         "B3": {"genotype": "mutant", "treatment": "drought"}}


def quiet(_msg):
    pass


def read_csv(p: Path):
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def nearest_cell(truth_frame: dict, x: float, y: float):
    best, bd = None, 1e18
    for cell, p in truth_frame["plants"].items():
        d = (p["cx"] - x) ** 2 + (p["cy"] - y) ** 2
        if d < bd:
            best, bd = cell, d
    return best


class SegmentPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_seg_"))
        # dataset 1: free tracking (no layout, no scale)
        cls.free = cls.tmp / "lib" / "free"
        cls.truth = make_synthetic.generate_tray(cls.free, COUNT, SIZE, dark_frames=DARK)
        # dataset 2: same scene with tray.yaml + scale.json
        cls.tray = cls.tmp / "lib" / "tray"
        make_synthetic.generate_tray(cls.tray, COUNT, SIZE, dark_frames=DARK)
        make_synthetic.write_tray_layout(cls.tray, cls.truth, CELLS)
        (cls.tray / "scale.json").write_text(json.dumps({"version": 1, "mm_per_px": MM_PER_PX,
                                                          "image_size": list(SIZE)}), encoding="utf-8")
        cls.free_info = run(cls.free, overlays=3, log=quiet)
        cls.tray_info = run(cls.tray, overlays=3, log=quiet)
        cls.free_rows = read_csv(segment_dir(cls.free) / "plants.csv")
        cls.tray_rows = read_csv(segment_dir(cls.tray) / "plants.csv")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def frames_by_time(self, rows):
        out = {}
        for r in rows:
            out.setdefault(r["timestamp_utc"], []).append(r)
        return out

    def truth_by_time(self):
        from datetime import datetime, timezone
        return {datetime.fromtimestamp(f["t"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"): f
                for f in self.truth["frames"]}

    # -- basics -----------------------------------------------------------------------------

    def test_no_torch(self):
        self.assertNotIn("torch", sys.modules)

    def test_run_info(self):
        for info in (self.free_info, self.tray_info):
            self.assertEqual(info["status"], "done")
            self.assertEqual(info["n_processed"], COUNT - len(DARK))
            self.assertEqual(info["n_dark"], len(DARK))
        rj = json.loads((segment_dir(self.tray) / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(rj["model"]["backend"], "color")
        self.assertIn("version", rj)
        self.assertIn("config", rj)
        self.assertTrue(rj["config"]["layout"].endswith("tray.yaml"))

    def test_csv_schema(self):
        for ds in (self.free, self.tray):
            with open(segment_dir(ds) / "plants.csv", encoding="utf-8") as fh:
                self.assertEqual(fh.readline().strip().split(","), PLANT_COLUMNS)
            with open(segment_dir(ds) / "summary.csv", encoding="utf-8") as fh:
                self.assertEqual(fh.readline().strip().split(","), SUMMARY_COLUMNS)

    def test_outputs_present(self):
        out = segment_dir(self.tray)
        self.assertEqual(len(list((out / "masks").rglob("*.png"))), COUNT - len(DARK))
        self.assertEqual(len(list((out / "frames").rglob("*.json"))), COUNT)  # dark frames recorded too
        # every 3rd frame slot (1, 4, 7, 10); slot 7 is the dark frame, which gets no overlay
        self.assertEqual(len(list((out / "overlays").rglob("*.jpg"))), 3)
        self.assertTrue((out / "tracks.json").is_file())
        self.assertTrue((out / "layout_resolved.json").is_file())

    def test_analysis_outputs_are_not_frames(self):
        n = len(discover(self.tray))
        self.assertEqual(n, COUNT)

    # -- detection & tracking -------------------------------------------------------------------

    def test_detection_count(self):
        truth = self.truth_by_time()
        got = self.frames_by_time(self.free_rows)
        for ts, f in truth.items():
            if f["dark"]:
                self.assertNotIn(ts, got)
                continue
            self.assertEqual(len(got[ts]), len(f["plants"]), ts)

    def test_tracking_ids_stable_without_layout(self):
        truth = self.truth_by_time()
        cell_to_ids = {}
        for r in self.free_rows:
            cell = nearest_cell(truth[r["timestamp_utc"]], float(r["centroid_x"]), float(r["centroid_y"]))
            cell_to_ids.setdefault(cell, set()).add(r["plant_id"])
        for cell, ids in cell_to_ids.items():
            self.assertEqual(len(ids), 1, f"{cell}: {ids}")
        n_true = len({c for f in self.truth["frames"] for c in f["plants"]})
        self.assertEqual(len({r["plant_id"] for r in self.free_rows}), n_true)

    def test_touching_plants_are_flagged_not_merged(self):
        late = self.frames_by_time(self.free_rows)
        last_ts = max(late)
        ids = {r["plant_id"]: r for r in late[last_ts]}
        flagged = [r for r in late[last_ts] if r["flags"].startswith("merged:")]
        self.assertEqual(len(flagged), 2, [r["flags"] for r in late[last_ts]])
        a, b = flagged
        self.assertIn(b["plant_id"], a["flags"])
        self.assertEqual(len(ids), len(self.truth["frames"][-1]["plants"]))
        # with a layout: flagged as touching, cells kept apart
        tl = [r for r in self.tray_rows if r["timestamp_utc"] == last_ts]
        touching = {r["cell"]: r["flags"] for r in tl if "touching" in r["flags"]}
        self.assertEqual(set(touching), {"A1", "A2"})

    def test_cell_assignment_and_layout_metadata(self):
        truth = self.truth_by_time()
        for r in self.tray_rows:
            cell = nearest_cell(truth[r["timestamp_utc"]], float(r["centroid_x"]), float(r["centroid_y"]))
            if cell in ("A1", "A2"):  # touching pair: split at the wall, centroids shift
                self.assertIn(r["cell"], ("A1", "A2"))
                continue
            self.assertEqual(r["cell"], cell)
        a1 = [r for r in self.tray_rows if r["cell"] == "A1"]
        self.assertTrue(a1 and all(r["plant_id"] == "WT-1" and r["genotype"] == "Col-0" for r in a1))
        b3 = [r for r in self.tray_rows if r["cell"] == "B3"]
        self.assertTrue(b3 and all(r["plant_id"] == "B3" and r["treatment"] == "drought" for r in b3))
        self.assertFalse([r for r in self.tray_rows if r["cell"] == "C1"])  # never emerged

    def test_area_and_mm2(self):
        truth = self.truth_by_time()
        for r in self.tray_rows:
            px = float(r["area_px"])
            self.assertAlmostEqual(float(r["area_mm2"]), px * MM_PER_PX ** 2, places=2)
            if r["cell"] in ("A1", "A2"):
                continue
            true_a = truth[r["timestamp_utc"]]["plants"][r["cell"]]["area"]
            # the colour backend adds a ~1.5 px rim (JPEG chroma bleed): large relative error on tiny blobs
            tol = 0.25 if true_a > 900 else 0.75
            self.assertLess(abs(px - true_a) / true_a, tol, (r["cell"], px, true_a))
            self.assertGreater(float(r["solidity"]), 0.4)
            self.assertGreater(float(r["exg_mean"]), 0.1)
        self.assertEqual({r["area_mm2"] for r in self.free_rows}, {""})  # no scale.json -> blank

    def test_summary_emergence_and_growth(self):
        rows = read_csv(segment_dir(self.tray) / "summary.csv")
        by = {}
        for r in rows:
            by.setdefault(r["cell"], []).append(r)
        fr = self.truth["frames"]
        from datetime import datetime, timezone
        ts = lambda k: datetime.fromtimestamp(fr[k]["t"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        self.assertEqual(by["B2"][0]["emergence_utc"], ts(3))
        self.assertEqual(by["B2"][0]["emerged_before_start"], "0")
        self.assertEqual(by["C4"][0]["emergence_utc"], ts(5))
        self.assertEqual(by["A3"][0]["emerged_before_start"], "1")
        a3 = by["A3"]
        self.assertGreaterEqual(len(a3), 2)
        self.assertGreater(float(a3[1]["rgr_per_day"]), 0)  # growing
        self.assertGreater(float(a3[-1]["area_mm2_median"]), float(a3[0]["area_mm2_median"]))
        self.assertNotIn("C1", by)

    # -- resume / idempotency -----------------------------------------------------------------

    def test_resume_matches_single_run(self):
        ds = self.tmp / "resume"
        make_synthetic.generate_tray(ds, COUNT, SIZE, dark_frames=DARK)
        r1 = run(ds, limit=4, log=quiet)
        self.assertEqual(r1["n_processed"] + r1["n_dark"], 4)
        r2 = run(ds, log=quiet)
        self.assertEqual(r2["n_processed"] + r2["n_dark"], COUNT - 4)
        self.assertEqual(r2["n_replayed"], 4)
        a = (segment_dir(ds) / "plants.csv").read_bytes()
        self.assertEqual(a, (segment_dir(self.free) / "plants.csv").read_bytes())
        r3 = run(ds, log=quiet)  # nothing left: idempotent, the backend is not even loaded
        self.assertEqual(r3["n_processed"], 0)
        self.assertEqual(r3["status"], "up_to_date")
        self.assertEqual((segment_dir(ds) / "plants.csv").read_bytes(), a)
        # changed parameters on existing results are refused unless --force
        with self.assertRaises(SegmentError):
            run(ds, backend_opts={"exg_threshold": 0.2}, log=quiet)
        r4 = run(ds, backend_opts={"exg_threshold": 0.2}, force=True, log=quiet)
        self.assertEqual(r4["n_processed"], COUNT - len(DARK))
        self.assertEqual(len(r4["history"]), 2)  # r1, r2; r3 had nothing to do, the refused run wrote nothing

    def test_dry_run_and_cli(self):
        ds = self.tmp / "cli"
        make_synthetic.generate_tray(ds, 4, SIZE)
        self.assertEqual(seg_cli.main([str(ds), "--dry-run"]), 0)
        self.assertFalse(segment_dir(ds).exists())
        self.assertEqual(seg_cli.main([str(ds), "--every", "2", "--overlays", "1"]), 0)
        self.assertTrue(read_csv(segment_dir(ds) / "plants.csv"))
        self.assertEqual(len(list((segment_dir(ds) / "masks").rglob("*.png"))), 2)
        for bad in (["--tile", "banana"], ["--backend", "nope"], ["--every", "0"]):
            with self.assertRaises(SystemExit):
                seg_cli.main([str(ds)] + bad)
        self.assertEqual(seg_cli.main([str(self.tmp / "missing")]), 2)


class SegmentUnitTests(unittest.TestCase):
    def test_rle_roundtrip(self):
        rng = np.random.default_rng(0)
        for shape in ((5, 7), (40, 33)):
            m = rng.random(shape) > 0.6
            self.assertTrue((rle_decode(rle_encode(m)) == m).all())
        m = np.ones((3, 3), bool)
        self.assertEqual(rle_encode(m)["counts"], [0, 9])

    def test_split_by_seeds(self):
        full = np.zeros((40, 80), bool)
        full[10:30, 5:75] = True
        det = from_full_mask(full)
        a = np.zeros_like(full); a[12:28, 5:20] = True
        b = np.zeros_like(full); b[12:28, 60:75] = True
        pa, pb = split_by_seeds(det, [from_full_mask(a), from_full_mask(b)])
        self.assertEqual(pa.area + pb.area, det.area)
        self.assertLess(pa.centroid()[0], 40)
        self.assertGreater(pb.centroid()[0], 40)

    def test_tracker_emergence_disappearance(self):
        def blob(x, y, r=6):
            m = np.zeros((2 * r + 1, 2 * r + 1), bool)
            yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
            m[xx ** 2 + yy ** 2 <= r * r] = True
            return Detection(x - r, y - r, m)
        tr = Tracker(gate_px=20, max_missed=2)
        o = tr.update([blob(50, 50), blob(150, 50)], 0)
        ids = {round(x.det.centroid()[0]): x.track.plant_id for x in o}
        self.assertTrue(all("new" in x.flags for x in o))
        o = tr.update([blob(152, 51), blob(52, 49), blob(250, 250)], 1)  # moved slightly + emergence
        got = {round(x.det.centroid()[0], -1): x.track.plant_id for x in o}
        self.assertEqual(got[50], ids[50])
        self.assertEqual(got[150], ids[150])
        self.assertEqual(len(tr.tracks), 3)
        tr.update([blob(150, 50)], 2)  # two plants vanish
        s = {d["plant_id"]: d["status"] for d in tr.summary()}
        self.assertEqual(s[ids[50]], "missing")
        o = tr.update([blob(150, 50), blob(51, 50)], 3)  # re-acquired within max_missed
        self.assertIn(ids[50], {x.track.plant_id for x in o})
        self.assertEqual(len(tr.tracks), 3)

    def test_layout_cells_and_autodetect(self):
        tmp = Path(tempfile.mkdtemp(prefix="trellis_lay_"))
        try:
            truth = make_synthetic.generate_tray(tmp, 1, SIZE)
            p = make_synthetic.write_tray_layout(tmp, truth, CELLS)
            lay = TrayLayout.load(p)
            self.assertEqual(lay.cell_names()[:5], ["A1", "A2", "A3", "A4", "B1"])
            (x0, y0), (x1, y1) = truth["corners"][0], truth["corners"][2]
            cw, ch = (x1 - x0) / 4, (y1 - y0) / 3
            idx = lay.cell_index(np.array([x0 + 0.5 * cw, x0 + 3.5 * cw, 5.0]), np.array([y0 + 0.5 * ch, y0 + 2.5 * ch, 5.0]))
            self.assertEqual([lay.flat_name(int(i)) for i in idx], ["A1", "C4", ""])
            self.assertEqual(lay.meta("A1")["plant_id"], "WT-1")
            self.assertEqual(lay.meta("C2")["plant_id"], "C2")
            img = read_image(next(tmp.rglob("*.jpg")))
            got = detect_tray(img)
            self.assertLess(np.abs(got - np.array(truth["corners"])).max(), 0.02 * SIZE[0])
            # CSV layout with geometry rows
            c = tmp / "tray.csv"
            flat = [v for pt in truth["corners"] for v in pt]
            c.write_text("#grid,3,4\n#corners," + ",".join(f"{v:.1f}" for v in flat) +
                         "\ncell,plant_id,genotype,treatment\nA1,X1,g1,t1\n", encoding="utf-8")
            lay2 = TrayLayout.load(c)
            self.assertEqual(lay2.meta("A1"), {"plant_id": "X1", "genotype": "g1", "treatment": "t1"})
            with self.assertRaises(ValueError):
                TrayLayout(3, 4, truth["corners"], cells={"Z9": {}})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def fake_hub(behaviour: dict):
    """A stand-in ``huggingface_hub`` package (no network): behaviour maps repo -> exception or path."""
    import types
    hub = types.ModuleType("huggingface_hub")
    errors = types.ModuleType("huggingface_hub.errors")

    class HfHubHTTPError(OSError):
        def __init__(self, msg, status=None):
            super().__init__(msg)
            self.response = types.SimpleNamespace(status_code=status)

    class RepositoryNotFoundError(HfHubHTTPError):
        pass

    class GatedRepoError(RepositoryNotFoundError):
        pass
    errors.HfHubHTTPError, errors.RepositoryNotFoundError, errors.GatedRepoError = \
        HfHubHTTPError, RepositoryNotFoundError, GatedRepoError
    calls = []

    def hf_hub_download(repo, filename):
        calls.append((repo, filename))
        b = behaviour[repo]
        if isinstance(b, Exception):
            raise b
        return f"{b}/{filename}"
    hub.hf_hub_download = hf_hub_download
    hub.errors = errors
    hub.calls = calls
    return hub, errors


class SegmentLayoutTests(unittest.TestCase):
    """Flat + legacy day-folder frames (mixed); pots/ and timelapse/ are never segmented."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis_seg_layout_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_mixed_layout_and_date_selection(self):
        from trellis_segment.pipeline import select_frames
        ds = self.tmp / "ds"
        truth = make_synthetic.generate_tray(ds, 6, (400, 300), layout="mixed")  # 07:00 local + 4 h steps
        self.assertEqual([("/" in f["file"]) for f in truth["frames"]], [True] * 3 + [False] * 3)
        first = ds / truth["frames"][0]["file"]
        for sub in ("pots/A1", "timelapse"):
            (ds / sub).mkdir(parents=True)
            shutil.copy(first, ds / sub / first.name)
        frames = select_frames(ds)
        self.assertEqual([f.rel for f in frames], [f["file"] for f in truth["frames"]])
        self.assertEqual([f.rel for f in select_frames(ds, start="2026-12-02", end="2026-12-02")],
                         [truth["frames"][5]["file"]])  # 03:00 local on the next day, a flat file
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(seg_cli.main([str(ds / "2026-12-02"), "--dry-run"]), 0)  # old day-folder argument
            self.assertEqual(seg_cli.main([str(ds), "--date", "2026-12-01", "--dry-run"]), 0)
        self.assertFalse((ds / "2026-12-02").exists())


class SamWeightsTests(unittest.TestCase):
    """The gated-weights path of the sam3 backend, with a mocked hub (no network, no torch)."""

    def patched(self, behaviour):
        from unittest import mock
        hub, errors = fake_hub(behaviour)
        return mock.patch.dict(sys.modules, {"huggingface_hub": hub, "huggingface_hub.errors": errors}), hub, errors

    def test_fetch_ok(self):
        from trellis_segment.backends.sam3 import fetch_checkpoint
        ctx, hub, _e = self.patched({"facebook/sam3.1": "/cache/s31"})
        with ctx:
            self.assertEqual(fetch_checkpoint("sam3.1"), "/cache/s31/sam3.1_multiplex.pt")
        self.assertEqual(hub.calls, [("facebook/sam3.1", "config.json"), ("facebook/sam3.1", "sam3.1_multiplex.pt")])

    def test_gated_401_403_messages(self):
        from trellis_segment.backends.sam3 import WeightsUnavailable, fetch_checkpoint
        beh = {}
        ctx, _hub, E = self.patched(beh)
        with ctx:
            for exc in (E.GatedRepoError("gated", 403), E.RepositoryNotFoundError("401 Client Error", 401),
                        E.HfHubHTTPError("forbidden", 403)):
                beh["facebook/sam3"] = exc
                with self.assertRaises(WeightsUnavailable) as cm:
                    fetch_checkpoint("sam3")
                msg = str(cm.exception)
                self.assertIn("https://huggingface.co/facebook/sam3", msg)
                self.assertIn("hf auth login", msg)
                self.assertIn("licence", msg)
            beh["facebook/sam3"] = E.HfHubHTTPError("server error", 500)
            with self.assertRaises(WeightsUnavailable) as cm:
                fetch_checkpoint("sam3")
            self.assertIn("download failed", str(cm.exception))

    def test_auto_falls_back_to_sam3_and_reports_both(self):
        import types
        from trellis_segment.backends.sam3 import Sam3Backend, WeightsUnavailable
        beh = {}
        ctx, _hub, E = self.patched(beh)
        with ctx:
            beh.update({"facebook/sam3.1": E.GatedRepoError("gated", 403), "facebook/sam3": "/c/s3"})
            got = Sam3Backend._resolve_weights(types.SimpleNamespace(checkpoint="auto"))
            self.assertEqual(got, ("sam3", "/c/s3/sam3.pt"))
            beh["facebook/sam3"] = E.GatedRepoError("gated", 403)
            with self.assertRaises(WeightsUnavailable) as cm:
                Sam3Backend._resolve_weights(types.SimpleNamespace(checkpoint="auto"))
        msg = str(cm.exception)
        self.assertIn("huggingface.co/facebook/sam3.1", msg)
        self.assertIn("huggingface.co/facebook/sam3 ", msg)

    def test_cli_reports_user_steps(self):
        import contextlib
        import io
        from unittest import mock
        from trellis_segment.backends.sam3 import WeightsUnavailable
        tmp = Path(tempfile.mkdtemp(prefix="trellis_w_"))
        try:
            make_synthetic.generate_tray(tmp, 2, SIZE)
            err = io.StringIO()
            with mock.patch("trellis_segment.backends.get_backend",
                            side_effect=WeightsUnavailable("facebook/sam3.1 is gated")), \
                    contextlib.redirect_stderr(err):
                rc = seg_cli.main([str(tmp), "--backend", "sam3"])
            self.assertEqual(rc, 4)
            self.assertIn("hf auth login", err.getvalue())
            self.assertIn("accept the licence", err.getvalue())
            self.assertFalse((segment_dir(tmp) / "run.json").exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertNotIn("torch", sys.modules)


class SegmentDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from trellis_dashboard.app import create_app
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_segdash_"))
        cls.lib = cls.tmp / "lib"
        cls.ds = cls.lib / "tray"
        truth = make_synthetic.generate_tray(cls.ds, 6, SIZE, dark_frames=(2,))
        make_synthetic.write_tray_layout(cls.ds, truth, CELLS)
        (cls.ds / "scale.json").write_text(json.dumps({"version": 1, "mm_per_px": MM_PER_PX}), encoding="utf-8")
        cls.plain = cls.lib / "plain"
        make_synthetic.generate_tray(cls.plain, 3, SIZE)
        run(cls.ds, overlays=1, log=quiet)
        cls.app = create_app(cls.lib, warm=False)
        cls.app.testing = True
        cls.c = cls.app.test_client()
        cls.ids = {d["name"]: d["id"] for d in cls.c.get("/api/library").get_json()["datasets"]}

    @classmethod
    def tearDownClass(cls):
        cls.app.config["LIBRARY"].stop()
        cls.app.config["JOBS"].cancel()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_dataset_flags_and_frames(self):
        self.assertEqual(set(self.ids), {"tray", "plain"})  # _analysis is not a dataset
        d = self.c.get(f"/api/ds/{self.ids['tray']}").get_json()
        self.assertTrue(d["has_segment"])
        self.assertEqual(d["count"], 6)  # masks/overlays are not frames
        self.assertFalse(self.c.get(f"/api/ds/{self.ids['plain']}").get_json()["has_segment"])

    def test_plants_api(self):
        r = self.c.get(f"/api/ds/{self.ids['tray']}/plants")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j["available"])
        self.assertEqual(j["unit"], "mm2")
        self.assertIn("sam3_available", j)
        cells = {p["cell"]: p for p in j["plants"]}
        self.assertEqual(cells["A1"]["plant_id"], "WT-1")
        self.assertEqual(cells["A1"]["genotype"], "Col-0")
        p = cells["A3"]
        self.assertEqual(len(p["t"]), len(p["area_mm2"]))
        self.assertEqual(p["n"], 5)
        self.assertNotIn(2, p["i"])  # dark frame
        self.assertGreater(p["area_mm2"][-1], p["area_mm2"][0])
        self.assertEqual(j["frames_with_masks"], [0, 1, 3, 4, 5])
        self.assertIn("plants.csv", j["files"])
        self.assertTrue(j["summary"])
        f = self.c.get(f"/api/ds/{self.ids['tray']}/file?path=" + j["files"]["plants.csv"])
        self.assertEqual(f.status_code, 200)
        self.assertTrue(f.data.startswith(b"timestamp_utc,"))
        f.close()
        e = self.c.get(f"/api/ds/{self.ids['plain']}/plants").get_json()
        self.assertFalse(e["available"])
        self.assertEqual(self.c.get("/api/ds/0123456789/plants").status_code, 404)

    def test_mask_png(self):
        import cv2
        r = self.c.get(f"/api/ds/{self.ids['tray']}/plants/mask/0?w=400")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "image/png")
        img = cv2.imdecode(np.frombuffer(r.data, np.uint8), cv2.IMREAD_UNCHANGED)
        self.assertEqual(img.shape, (300, 400, 4))
        self.assertGreater((img[..., 3] > 0).sum(), 100)
        self.assertEqual((img[0, 0, 3]), 0)
        r.close()
        self.assertEqual(self.c.get(f"/api/ds/{self.ids['tray']}/plants/mask/2").status_code, 404)  # dark
        self.assertEqual(self.c.get(f"/api/ds/{self.ids['tray']}/plants/mask/99").status_code, 404)
        self.assertEqual(self.c.get(f"/api/ds/{self.ids['plain']}/plants/mask/0").status_code, 404)
        self.assertEqual(self.c.get(f"/api/ds/{self.ids['tray']}/plants/mask/0?w=x").status_code, 400)

    def test_segment_job(self):
        bad = self.c.post(f"/api/ds/{self.ids['plain']}/segment", json={"backend": "yolo"})
        self.assertEqual(bad.status_code, 400)
        bad = self.c.post(f"/api/ds/{self.ids['plain']}/segment", json={"backend": "sam3", "prompts": "a;rm -rf"})
        self.assertEqual(bad.status_code, 400)
        r = self.c.post(f"/api/ds/{self.ids['plain']}/segment", json={"backend": "color", "overlays": 1})
        self.assertEqual(r.status_code, 202, r.get_json())
        self.assertEqual(r.get_json()["kind"], "segment")
        deadline = time.time() + 120
        job = None
        while time.time() < deadline:
            job = self.c.get("/api/job").get_json()["job"]
            if job["status"] not in ("queued", "running"):
                break
            time.sleep(0.3)
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["progress"], 1.0)
        self.assertTrue((segment_dir(self.plain) / "plants.csv").is_file())
        j = self.c.get(f"/api/ds/{self.ids['plain']}/plants").get_json()
        self.assertTrue(j["available"])
        self.assertEqual(j["unit"], "px")


if __name__ == "__main__":
    unittest.main()
