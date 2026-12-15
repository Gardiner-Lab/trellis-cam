"""Tests for the side-view height correction (trellis_segment.heights + the /heights/ dashboard page):

    .venv/Scripts/python -m unittest tests.test_heights
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop"))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_calib.profile import FORMAT, Profile  # noqa: E402
from trellis_calib.scale import height_model  # noqa: E402
from trellis_render.frames import discover  # noqa: E402
from trellis_segment import heights as H  # noqa: E402
from trellis_segment.measure import PLANT_COLUMNS, SUMMARY_COLUMNS  # noqa: E402
from trellis_segment.pipeline import rebuild_tables, run, segment_dir  # noqa: E402

SIZE = (800, 600)
MM_PER_PX = 0.2
CELLS = {"A1": {"plant_id": "WT-1", "genotype": "Col-0", "treatment": "control"},
         "A3": {"genotype": "Col-0"}, "B3": {"genotype": "mutant", "treatment": "drought"}}
OLD_PLANT_COLUMNS = ["timestamp_utc", "timestamp_local", "t", "frame", "plant_id", "label", "cell", "genotype",
                     "treatment", "area_px", "area_mm2", "bbox_x", "bbox_y", "bbox_w", "bbox_h", "centroid_x",
                     "centroid_y", "mean_r", "mean_g", "mean_b", "exg_mean", "perimeter_px", "perimeter_mm",
                     "hull_area_px", "solidity", "score", "flags"]
# sensors: (name, full width x height px, sensor width mm, focal mm)
SENSORS = [("cm3_wide", (4608, 2592), H.SENSOR_WIDTH_MM["cm3_wide"], 2.75),
           ("hq_8mm", (4056, 3040), H.SENSOR_WIDTH_MM["hq"], 8.0),
           ("hq_16mm", (4056, 3040), H.SENSOR_WIDTH_MM["hq"], 16.0)]
DISTANCES = (350.0, 1000.0, 2000.0)


def quiet(_msg):
    pass


def read_csv(p: Path):
    with open(p, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def profile_for(size, sensor_w, focal, D, heights=(0.0, 60.0)) -> Profile:
    """A trellis_calib profile whose two-height scale model is the exact pinhole for this camera."""
    f_px = focal * size[0] / sensor_w
    meas = [{"height_mm": h, "px_per_mm": f_px / (D - h)} for h in heights]
    hm = height_model(meas)
    data = {"format": FORMAT, "resolution": list(size),
            "scale": {"status": "pass", "px_per_mm": meas[-1]["px_per_mm"], "height_model": hm}}
    return Profile(data, {})


def write_jpeg_with_exif(path: Path, when: str, size=(640, 480)):
    from PIL import Image
    im = Image.new("RGB", size, (200, 210, 190))
    ex = Image.Exif()
    ex[306] = when
    ex.get_ifd(0x8769)[36867] = when
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "JPEG", exif=ex.tobytes())


# ---------------------------------------------------------------------------------------------


class GeometryTests(unittest.TestCase):
    def test_ruler_scale_and_height(self):
        self.assertAlmostEqual(H.ruler_scale([100, 900], [100, 400], 100), 5.0)
        self.assertAlmostEqual(H.ruler_scale([0, 0], [30, 40], 10), 5.0)
        up = H.ruler_up([100, 400], [100, 900])  # either click order
        self.assertEqual(up, (0.0, -1.0))
        self.assertAlmostEqual(H.height_from_clicks([100, 950], [300, 700], up, 5.0), 50.0)
        r = H.measure_photo({"ruler": {"p1": [100, 900], "p2": [100, 400], "mm": 100}, "soil": [100, 950],
                             "plants": [{"cell": "A1", "top": [300, 700]}, {"plant_id": "WT-1", "top": [180, 890]}]})
        self.assertEqual(r["px_per_mm"], 5.0)
        self.assertEqual([p["height_mm"] for p in r["plants"]], [50.0, 12.0])
        self.assertEqual(r["warnings"], [])

    def test_tilted_ruler_measures_along_the_ruler(self):
        import math
        a = math.radians(10)
        p1, p2 = [500, 1000], [500 + 500 * math.sin(a), 1000 - 500 * math.cos(a)]  # 100 mm, 5 px/mm
        up = H.ruler_up(p1, p2)
        top = [500 + 250 * math.sin(a), 1000 - 250 * math.cos(a)]
        self.assertAlmostEqual(H.height_from_clicks(p1, top, up, 5.0), 50.0, places=6)
        r = H.measure_photo({"ruler": {"p1": p1, "p2": p2, "mm": 100}, "soil": p1, "plants": [{"cell": "A1", "top": top}]})
        self.assertTrue(any("from vertical" in w for w in r["warnings"]))

    def test_perspective_warnings_and_second_ruler(self):
        base = {"ruler": {"p1": [100, 900], "p2": [100, 400], "mm": 100}, "soil": [100, 950]}
        far = H.measure_photo(dict(base, plants=[{"cell": "A1", "top": [1700, 700]}]))  # 320 mm sideways
        self.assertTrue(any("sideways" in w for w in far["plants"][0]["warnings"]))
        off = H.measure_photo(dict(base, plants=[{"cell": "A1", "top": [300, 700], "base": [300, 900]}]))
        self.assertAlmostEqual(off["plants"][0]["height_mm"], 40.0)  # from its own base
        self.assertTrue(any("not in the ruler's plane" in w for w in off["plants"][0]["warnings"]))
        # ruler 2 (farther away): 4 px/mm; depth 0.5 -> mm/px halfway (0.2 + 0.25) / 2
        two = H.measure_photo(dict(base, ruler2={"p1": [900, 900], "p2": [900, 500], "mm": 100},
                                   plants=[{"cell": "A1", "top": [300, 700], "depth": 0.5}]))
        self.assertAlmostEqual(two["plants"][0]["height_mm"], 250 * 0.225, places=6)
        self.assertTrue(any("differ by" in w for w in two["warnings"]))

    def test_bad_clicks(self):
        base = {"ruler": {"p1": [100, 900], "p2": [100, 400], "mm": 100}, "soil": [100, 950]}
        for clicks, msg in [
            (dict(base, ruler={"p1": [1, 1], "p2": [1, 1], "mm": 100}, plants=[]), "same point"),
            (dict(base, ruler={"p1": [1, 1], "p2": [1, 100], "mm": 0}, plants=[]), "> 0"),
            (dict(base, plants=[{"cell": "A1", "top": [100, 990]}]), "not above"),
            (dict(base, plants=[{"top": [100, 500]}]), "choose a plant"),
            (dict(base, plants=[{"cell": "A1", "top": [100, 500], "depth": 0.5}]), "second ruler"),
            (dict(base, soil=None, plants=[]), "soil"),
        ]:
            with self.assertRaises(H.HeightError) as cm:
                H.measure_photo(clicks)
            self.assertIn(msg, str(cm.exception))


class ImportExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trellis_hts_"))
        truth = {"corners": [[0, 0], [400, 0], [400, 300], [0, 300]], "rows": 3, "cols": 4}
        make_synthetic.write_tray_layout(self.tmp, truth, CELLS)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_round_trip(self):
        src = self.tmp / "hand.csv"
        src.write_text("date,plant_id,height_mm,note\n2026-12-02,WT-1,12.5,first\n2026-12-02,b2,8,\n"
                       "2026-12-05 09:30,A3,20.25,\n", encoding="utf-8")
        n, errors = H.import_csv(self.tmp, src)
        self.assertEqual((n, errors), (3, []))
        rows = H.read_heights(H.heights_csv(self.tmp))
        got = {(r["date"], r["plant_id"], r["cell"], float(r["height_mm"])) for r in rows}
        self.assertEqual(got, {("2026-12-02", "WT-1", "A1", 12.5), ("2026-12-02", "B2", "B2", 8.0),
                               ("2026-12-05", "A3", "A3", 20.25)})
        self.assertEqual({r["time_local"] for r in rows}, {"", "09:30:00"})
        exported = H.export_csv(self.tmp)
        other = Path(tempfile.mkdtemp(prefix="trellis_hts2_"))
        try:
            shutil.copy(self.tmp / "tray.yaml", other / "tray.yaml")
            n2, e2 = H.import_csv(other, exported)
            self.assertEqual((n2, e2), (3, []))
            again = H.export_csv(other)
            strip = lambda t: sorted(l.rsplit(",", 4)[0] for l in t.splitlines()[1:])  # noqa: E731
            self.assertEqual(strip(exported), strip(again))
        finally:
            shutil.rmtree(other, ignore_errors=True)
        # re-importing a corrected value replaces the earlier hand value (no duplicates)
        H.import_csv(self.tmp, "2026-12-02,WT-1,13.0\n")
        rows = H.read_heights(H.heights_csv(self.tmp))
        self.assertEqual([float(r["height_mm"]) for r in rows if r["plant_id"] == "WT-1"], [13.0])

    def test_bad_rows_rejected(self):
        text = ("date,cell,height_mm\n"
                "2026-12-02,A1,10\n"         # ok
                "02/12/2026,A2,10\n"         # bad date
                "2026-13-02,A2,10\n"         # impossible date
                "2026-12-02,A2,ten\n"        # not a number
                "2026-12-02,A2,-3\n"         # negative
                "2026-12-02,Z9,10\n"         # unknown cell
                "2026-12-02,,10\n"           # missing key
                "2026-12-02,A2,\n"           # missing height
                "2026-12-02,=cmd(),10\n")    # formula injection
        n, errors = H.import_csv(self.tmp, text)
        self.assertEqual(n, 1)
        self.assertEqual(len(errors), 8, errors)
        joined = "\n".join(errors)
        for frag in ("line 3: date", "line 4: date", "line 5: height_mm 'ten'", "line 6: height_mm '-3'",
                     "line 7: unknown plant_id / cell 'Z9'", "line 8: missing", "line 9: height_mm is empty",
                     "line 10: invalid"):
            self.assertIn(frag, joined)
        self.assertEqual(H.parse_import("foo,bar\n1,2\n")[1], ["header must have date, plant_id (or cell) and height_mm columns"])
        # headerless files work too
        self.assertEqual(len(H.parse_import("2026-12-02,A1,10,note\n", H.known_plants(self.tmp))[0]), 1)

    def test_atomic_write_leaves_no_temp_files(self):
        H.import_csv(self.tmp, "2026-12-02,A1,10\n")
        self.assertEqual([p.name for p in H.heights_dir(self.tmp).iterdir()], ["heights.csv"])


class ModelTests(unittest.TestCase):
    T0 = H.local_days(datetime(2026, 12, 1, 0, 0))

    def rows(self, items):
        return [{"date": d, "time_local": "", "plant_id": pid, "cell": cell, "height_mm": str(v)} for d, pid, cell, v in items]

    def test_monotone_ramp_and_hold(self):
        for method in ("linear", "pchip"):
            m = H.HeightModel(self.rows([("2026-12-03", "P", "", 10), ("2026-12-06", "P", "", 8),
                                         ("2026-12-09", "P", "", 30)]), {"P": {}}, t_start=self.T0, method=method)
            vals = [m.height("P", self.T0 + k / 4)[0] for k in range(0, 60)]
            self.assertTrue(all(b >= a - 1e-9 for a, b in zip(vals, vals[1:])), (method, vals))
            self.assertEqual(m.height("P", self.T0), (0.0, "interpolated", ""))
            h, src, _ = m.height("P", self.T0 + 1.25)  # before the first measurement: ramp from 0
            self.assertTrue(0 < h < 9 and src == "interpolated", (h, src))
            self.assertEqual(m.height("P", H.local_days(datetime(2026, 12, 3, 12))), (9.0, "measured", ""))  # 10 & 8 pooled
            self.assertEqual(m.height("P", H.local_days(datetime(2026, 12, 15)))[:2], (30.0, "extrapolated"))
        self.assertEqual(H.pava([1, 3, 2, 4], [1, 1, 1, 1]), [1, 2.5, 2.5, 4])

    def test_extrapolate_is_capped_and_flagged(self):
        rows = self.rows([("2026-12-03", "P", "", 10), ("2026-12-05", "P", "", 20)])  # 5 mm/day
        m = H.HeightModel(rows, {"P": {}}, t_start=self.T0, method="linear", extrapolate_days=2)
        last = H.local_days(datetime(2026, 12, 5, 12))
        self.assertAlmostEqual(m.height("P", last + 1)[0], 25.0)
        self.assertEqual(m.height("P", last + 1)[1], "extrapolated")
        self.assertAlmostEqual(m.height("P", last + 10)[0], 30.0)  # at most 2 days
        self.assertEqual(m.height("P", last + 0.2)[1], "measured")  # same day

    def test_group_median_fallback(self):
        plants = {"a": {"cell": "A1", "genotype": "g1"}, "b": {"cell": "A2", "genotype": "g1"},
                  "c": {"cell": "A3", "genotype": "g2"}, "d": {"cell": "B1", "genotype": "g1"},
                  "e": {"cell": "B2", "genotype": "g3"}, "f": {"cell": "C1", "genotype": "g9"},
                  "f2": {"cell": "C1", "genotype": "g9"}}
        rows = self.rows([("2026-12-04", "a", "", 10), ("2026-12-04", "b", "", 20), ("2026-12-04", "c", "", 60),
                          ("2026-12-04", "", "C1", 44)])
        m = H.HeightModel(rows, plants, t_start=self.T0, method="linear")
        t = H.local_days(datetime(2026, 12, 4, 12))
        self.assertEqual(m.height("a", t), (10.0, "measured", ""))
        self.assertEqual(m.height("d", t), (15.0, "group_median", "genotype:g1"))
        self.assertEqual(m.height("e", t), (32.0, "group_median", "tray"))  # median of 10, 20, 60, 44
        self.assertEqual(m.height("f", t), (44.0, "group_median", "cell:C1"))  # two plants share C1
        # a cell-only row with exactly one plant in that cell is that plant's own measurement
        m2 = H.HeightModel(self.rows([("2026-12-04", "", "B2", 7)]), plants, t_start=self.T0)
        self.assertEqual(m2.height("e", t)[:2], (7.0, "measured"))
        self.assertEqual(H.HeightModel([], plants).height("a", t), (None, "none", ""))


class CorrectionTests(unittest.TestCase):
    def test_pinhole_factor_matches_inflation(self):
        for D in DISTANCES:
            sm = H.ScaleModel("pinhole", D=D)
            for h in (0, 5, 20, 50, 80, 150):
                k = sm.factor(h)
                self.assertLess(abs(1 / (k * k) / H.area_inflation(h, D) - 1), 1e-3, (D, h))
                self.assertAlmostEqual(1 / (k * k), (D / (D - h)) ** 2, places=9)
        # the numbers quoted in the docs
        self.assertAlmostEqual(H.area_inflation(50, 350), 1.36, places=2)
        self.assertAlmostEqual(H.area_inflation(50, 1000), 1.108, places=3)
        self.assertAlmostEqual(H.area_inflation(50, 2000), 1.0519, places=3)

    def test_clearance_is_the_only_limit(self):
        sm = H.ScaleModel("pinhole", D=3000.0)  # no hard-coded distance range
        self.assertIsNotNone(sm.factor(100))
        sm = H.ScaleModel("pinhole", D=200.0)
        self.assertIsNotNone(sm.factor(179))
        self.assertIsNone(sm.factor(180))  # D must exceed h + 20 mm

    def test_profile_and_pinhole_agree_for_both_sensors(self):
        for name, size, sw, focal in SENSORS:
            for D in DISTANCES:
                prof = profile_for(size, sw, focal, D)
                self.assertAlmostEqual(prof.step("scale")["height_model"]["lens_to_soil_mm"], D, delta=0.01)
                pm = H.ScaleModel("profile", D=D, profile=prof)
                ph = H.ScaleModel("pinhole", D=D, focal_mm=focal, sensor_width_mm=sw)
                for frame_w in (size[0], size[0] // 4):  # full res and a downscaled frame
                    fsize = (frame_w, round(size[1] * frame_w / size[0]))
                    for h in (0, 10, 50, 120):
                        a, b = pm.factor(h, 0, fsize), ph.factor(h, 0, fsize)
                        self.assertLess(abs(a / b - 1), 1e-3, (name, D, h))
                        # --focal-mm fallback gives the same absolute scale as the profile
                        self.assertLess(abs(pm.mm_per_px(h, fsize) / ph.mm_per_px(h, fsize) - 1), 1e-3, (name, D, h))

    def test_corrector_rows(self):
        T0 = H.local_days(datetime(2026, 12, 1))
        model = H.HeightModel([{"date": "2026-12-02", "time_local": "12:00:00", "plant_id": "P", "cell": "",
                                "height_mm": "50"}], {"P": {}}, t_start=T0)
        frame = {"timestamp_local": "2026-12-02T12:00:00+01:00", "size": [4608, 2592]}
        for D in DISTANCES:
            c = H.Corrector(model, H.ScaleModel("pinhole", D=D))
            out = c.apply(frame, {"plant_id": "P", "area_px": 1000, "area_mm2": 100.0, "perimeter_px": 50, "perimeter_mm": 10.0})
            self.assertEqual((out["height_mm"], out["height_source"]), (50.0, "measured"))
            self.assertAlmostEqual(out["area_mm2_corrected"], 100.0 / H.area_inflation(50, D), places=3)
            self.assertAlmostEqual(out["perimeter_mm_corrected"], 10.0 * (D - 50) / D, places=3)
            self.assertAlmostEqual(out["area_correction_factor"], ((D - 50) / D) ** 2, places=5)
            # scale bar 30 mm above the soil: the reference height moves
            c2 = H.Corrector(model, H.ScaleModel("pinhole", D=D), scale_height_mm=30)
            o2 = c2.apply(frame, {"plant_id": "P", "area_px": 1000, "area_mm2": 100.0})
            self.assertAlmostEqual(o2["area_correction_factor"], ((D - 50) / (D - 30)) ** 2, places=5)
        # no scale.json (area_mm2 None): absolute mm from --focal-mm, HQ 8 mm at 1 m
        c3 = H.Corrector(model, H.ScaleModel("pinhole", D=1000.0, focal_mm=8.0, sensor_width_mm=6.287))
        o3 = c3.apply(dict(frame, size=[4056, 3040]), {"plant_id": "P", "area_px": 10000, "area_mm2": None})
        m0 = 1000.0 * 6.287 / (8.0 * 4056)
        self.assertAlmostEqual(o3["area_mm2_corrected"], 10000 * (m0 * 950 / 1000) ** 2, places=3)
        # D unknown: height only
        o4 = H.Corrector(model, None).apply(frame, {"plant_id": "P", "area_px": 1000, "area_mm2": 100.0})
        self.assertEqual((o4["height_mm"], o4["area_mm2_corrected"]), (50.0, None))


class PipelineHeightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_hpipe_"))
        cls.ds = cls.tmp / "lib" / "tray"
        cls.truth = make_synthetic.generate_tray(cls.ds, 6, SIZE, interval_min=720)  # 1-3 Dec
        make_synthetic.write_tray_layout(cls.ds, cls.truth, CELLS)
        (cls.ds / "scale.json").write_text(json.dumps({"version": 1, "mm_per_px": MM_PER_PX,
                                                       "image_size": list(SIZE)}), encoding="utf-8")
        run(cls.ds, heights="off", log=quiet)
        cls.plain_rows = read_csv(segment_dir(cls.ds) / "plants.csv")
        H.import_csv(cls.ds, "date,plant_id,height_mm\n2026-12-01,WT-1,5\n2026-12-03,WT-1,25\n"
                             "2026-12-02,A3,30\n2026-12-03,B3,40\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_off_has_empty_columns_and_old_columns_in_place(self):
        with open(segment_dir(self.ds) / "plants.csv", encoding="utf-8") as fh:
            head = fh.readline().strip().split(",")
        self.assertEqual(head, PLANT_COLUMNS)
        self.assertEqual(head[:len(OLD_PLANT_COLUMNS)], OLD_PLANT_COLUMNS)
        self.assertEqual(head[len(OLD_PLANT_COLUMNS):], ["height_mm", "height_source", "area_mm2_corrected",
                                                         "area_correction_factor", "perimeter_mm_corrected",
                                                         "resolution_flag"])  # newer columns appended at the end
        self.assertEqual({r["height_mm"] for r in self.plain_rows}, {""})

    def test_pinhole_correction_in_plants_and_summary(self):
        for D in DISTANCES:
            info = rebuild_tables(self.ds, camera_height_mm=D, log=quiet)
            self.assertEqual(info["heights"]["status"], "ok")
            self.assertEqual(info["heights"]["scale"]["kind"], "pinhole")
            rows = read_csv(segment_dir(self.ds) / "plants.csv")
            self.assertEqual(len(rows), len(self.plain_rows))
            srcs = {r["height_source"] for r in rows}
            self.assertTrue({"measured", "group_median"} <= srcs, srcs)
            for r, old in zip(rows, self.plain_rows):
                for c in OLD_PLANT_COLUMNS:
                    self.assertEqual(r[c], old[c])  # traceability: raw columns untouched
                h = float(r["height_mm"])
                self.assertAlmostEqual(float(r["area_mm2_corrected"]), float(r["area_mm2"]) * ((D - h) / D) ** 2,
                                       delta=1e-3 + 1e-4 * float(r["area_mm2"]))
                self.assertAlmostEqual(float(r["perimeter_mm_corrected"]), float(r["perimeter_mm"]) * (D - h) / D, delta=2e-3)
            wt = [r for r in rows if r["plant_id"] == "WT-1"]
            self.assertTrue(all(float(b["height_mm"]) >= float(a["height_mm"]) for a, b in zip(wt, wt[1:])))
            summ = read_csv(segment_dir(self.ds) / "summary.csv")
            self.assertEqual(list(summ[0].keys()), SUMMARY_COLUMNS)
            col0 = [s for s in summ if s["genotype"] == "Col-0" and s["date"] == "2026-12-03"]
            self.assertTrue(col0 and col0[0]["genotype_mean_height_mm"] != "")
            self.assertTrue(all(s["area_mm2_corrected_median"] != "" for s in summ))
        run_info = json.loads((segment_dir(self.ds) / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run_info["heights"]["scale"]["lens_to_soil_mm"], 2000.0)

    def test_profile_path_matches_pinhole_path(self):
        D = 1000.0
        rebuild_tables(self.ds, camera_height_mm=D, log=quiet)
        pin = read_csv(segment_dir(self.ds) / "plants.csv")
        prof = profile_for(SIZE, 6.287, 3.0, D)
        p = self.ds / "calibration_profile.json"
        p.write_text(json.dumps(prof.data), encoding="utf-8")
        try:
            info = rebuild_tables(self.ds, log=quiet)
            self.assertEqual(info["heights"]["scale"]["kind"], "profile")
            pro = read_csv(segment_dir(self.ds) / "plants.csv")
            for a, b in zip(pin, pro):
                self.assertLess(abs(float(a["area_mm2_corrected"]) / float(b["area_mm2_corrected"]) - 1), 1e-3)
        finally:
            p.unlink()

    def test_unknown_distance_warns_and_up_to_date_run_rebuilds(self):
        msgs = []
        res = run(self.ds, log=msgs.append)  # nothing new to segment, but the tables are rebuilt
        self.assertEqual(res["status"], "up_to_date")
        self.assertTrue(any("camera-to-soil distance is unknown" in m for m in msgs), msgs)
        rows = read_csv(segment_dir(self.ds) / "plants.csv")
        self.assertTrue(all(r["height_mm"] != "" and r["area_mm2_corrected"] == "" for r in rows))
        H.write_settings(self.ds, {"camera_height_mm": 350})
        try:
            rebuild_tables(self.ds, log=quiet)
            self.assertTrue(all(r["area_mm2_corrected"] != "" for r in read_csv(segment_dir(self.ds) / "plants.csv")))
        finally:
            H.write_settings(self.ds, {"camera_height_mm": None})

    def test_cli_heights(self):
        from trellis_segment import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["heights", str(self.ds), "--export"]), 0)
        self.assertTrue(out.getvalue().startswith("date,time_local,plant_id,cell,height_mm"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["heights", str(self.ds), "--import", str(self.tmp / "missing.csv")]), 2)
            bad = self.tmp / "bad.csv"
            bad.write_text("2026-12-02,NOPE,3\n", encoding="utf-8")
            self.assertEqual(cli.main(["heights", str(self.ds), "--import", str(bad)]), 1)
        self.assertIn("unknown plant_id / cell 'NOPE'", err.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["heights", str(self.ds), "--report"]), 0)
        html = (H.heights_dir(self.ds) / "height_report.html").read_text(encoding="utf-8")
        self.assertIn("<svg", html)
        self.assertIn("WT-1", html)
        self.assertTrue((H.heights_dir(self.ds) / "height_report.png").stat().st_size > 1000)


class HeightsDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from trellis_dashboard.app import create_app
        cls.tmp = Path(tempfile.mkdtemp(prefix="trellis_hdash_"))
        cls.lib = cls.tmp / "lib"
        cls.ds = cls.lib / "tray"
        truth = make_synthetic.generate_tray(cls.ds, 4, SIZE, interval_min=720)
        make_synthetic.write_tray_layout(cls.ds, truth, CELLS)
        (cls.ds / "scale.json").write_text(json.dumps({"version": 1, "mm_per_px": MM_PER_PX}), encoding="utf-8")
        run(cls.ds, heights="off", log=quiet)
        cls.photo = cls.ds / "_sideview" / "2026-12-02" / "IMG_20261202_101500.jpg"
        write_jpeg_with_exif(cls.photo, "2026:12:02 10:15:00")
        cls.photo_bytes = cls.photo.read_bytes()
        (cls.lib / "secret.jpg").write_bytes(cls.photo_bytes)
        cls.app = create_app(cls.lib, warm=False)
        cls.app.testing = True
        cls.c = cls.app.test_client()
        cls.id = {d["name"]: d["id"] for d in cls.c.get("/api/library").get_json()["datasets"]}["tray"]

    @classmethod
    def tearDownClass(cls):
        cls.app.config["LIBRARY"].stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_sideview_photos_are_not_frames(self):
        self.assertEqual(len(discover(self.ds)), 4)
        self.assertEqual(self.c.get(f"/api/ds/{self.id}").get_json()["count"], 4)

    def test_page_and_overview(self):
        r = self.c.get("/heights/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"heights.js", r.data)
        r.close()
        lib = self.c.get("/api/heights/library").get_json()["datasets"]
        self.assertEqual(lib[0]["n_photos"], 1)
        j = self.c.get(f"/api/ds/{self.id}/heights").get_json()
        self.assertEqual(j["photos"][0]["rel"], "2026-12-02/IMG_20261202_101500.jpg")
        self.assertEqual((j["photos"][0]["date"], j["photos"][0]["date_source"]), ("2026-12-02", "exif"))
        self.assertIn("WT-1", j["plants"]["plant_ids"])
        self.assertIn("B3", j["plants"]["cells"])
        r = self.c.get(f"/api/ds/{self.id}/heights/photo?w=200&path=2026-12-02/IMG_20261202_101500.jpg")
        self.assertEqual((r.status_code, r.mimetype, r.headers["X-Full-Size"]), (200, "image/jpeg", "640x480"))
        r.close()

    def test_path_traversal_rejected(self):
        base = f"/api/ds/{self.id}/heights"
        for bad in ("../../secret.jpg", "..\\..\\secret.jpg", "/etc/passwd.jpg", "C:/Windows/win.jpg",
                    "2026-12-02/../../../secret.jpg", "%2e%2e/%2e%2e/secret.jpg", "../tray.yaml", ""):
            for url in (f"{base}/photo?path={bad}", f"{base}/clicks?path={bad}"):
                r = self.c.get(url)
                self.assertIn(r.status_code, (400, 404), (url, r.status_code))
                r.close()
            r = self.c.put(f"{base}/photo", json={"path": bad, "clicks": {}})
            self.assertIn(r.status_code, (400, 404), bad)
        self.assertEqual(self.c.get(f"{base}/photo?path=2026-12-02/nothere.jpg").status_code, 404)
        self.assertEqual(self.c.get("/api/ds/0123456789/heights").status_code, 404)
        self.assertEqual(self.c.delete(f"{base}/row/..%2f..").status_code, 404)
        self.assertEqual(self.photo.read_bytes(), self.photo_bytes)

    def test_save_clicks_persists_and_apply(self):
        base = f"/api/ds/{self.id}/heights"
        rel = "2026-12-02/IMG_20261202_101500.jpg"
        clicks = {"ruler": {"p1": [50, 400], "p2": [50, 200], "mm": 100}, "soil": [50, 420],
                  "plants": [{"plant_id": "WT-1", "top": [120, 380]}, {"plant_id": "b3", "top": [300, 300], "base": [300, 421]}]}
        prev = self.c.post(f"{base}/preview", json={"clicks": clicks}).get_json()
        self.assertEqual([p["height_mm"] for p in prev["plants"]], [20.0, 60.5])
        bad = self.c.put(f"{base}/photo", json={"path": rel, "clicks": dict(clicks, plants=[{"plant_id": "ZZ", "top": [1, 1]}])})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("unknown plant_id", bad.get_json()["error"])
        r = self.c.put(f"{base}/photo", json={"path": rel, "clicks": clicks, "operator": "JB"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["date"], "2026-12-02")
        rows = H.read_heights(H.heights_csv(self.ds))
        mine = [x for x in rows if x["image"] == "_sideview/" + rel]
        self.assertEqual(len(mine), 2)
        b3 = next(x for x in mine if x["cell"] == "B3")
        self.assertEqual((b3["top_x"], b3["top_y"], b3["base_y"], b3["px_per_mm"], b3["operator"], b3["time_local"]),
                         ("300", "300", "421", "2", "JB", "10:15:00"))
        self.assertEqual((float(b3["ruler_x1"]), float(b3["ruler_mm"]), float(b3["soil_y"])), (50.0, 100.0, 420.0))
        back = self.c.get(f"{base}/clicks?path={rel}").get_json()["clicks"]
        self.assertEqual(len(back["plants"]), 2)
        self.assertEqual(back["ruler"]["p2"], [50.0, 200.0])
        # saving again replaces that photo's rows (no duplicates)
        self.c.put(f"{base}/photo", json={"path": rel, "clicks": dict(clicks, plants=clicks["plants"][:1])})
        self.assertEqual(len([x for x in H.read_heights(H.heights_csv(self.ds)) if x["image"]]), 1)
        # typed + imported values, then a bad one
        self.assertEqual(self.c.post(f"{base}/manual", json={"date": "2026-12-03", "key": "A3", "height_mm": 33}).status_code, 201)
        self.assertEqual(self.c.post(f"{base}/manual", json={"date": "2026-12-03", "key": "A3", "height_mm": "x"}).status_code, 400)
        imp = self.c.post(f"{base}/import", json={"csv": "2026-12-03,WT-1,30\n2026-12-03,Q7,1\n"}).get_json()
        self.assertEqual((imp["imported"], len(imp["errors"])), (1, 1))
        self.assertEqual(self.c.put(f"{base}/settings", json={"camera_height_mm": 1000}).status_code, 200)
        self.assertEqual(self.c.put(f"{base}/settings", json={"camera_height_mm": "far"}).status_code, 400)
        a = self.c.post(f"{base}/apply", json={}).get_json()
        self.assertEqual(a["heights"]["status"], "ok")
        P = self.c.get(f"/api/ds/{self.id}/plants").get_json()
        self.assertTrue(P["has_corrected"] and P["has_heights"])
        self.assertIn("2026-12-02", P["heights"]["days"])
        wt = next(p for p in P["plants"] if p["plant_id"] == "WT-1")
        self.assertEqual(len(wt["area_mm2_corrected"]), len(wt["t"]))
        self.assertLess(wt["last_area_corrected"], wt["last_area"])
        exp = self.c.get(f"{base}/export.csv")
        self.assertTrue(exp.data.startswith(b"date,time_local,plant_id"))
        exp.close()
        rid = H.read_heights(H.heights_csv(self.ds))[0]["id"]
        self.assertEqual(self.c.delete(f"{base}/row/{rid}").status_code, 200)
        self.assertEqual(self.c.delete(f"{base}/row/{rid}").status_code, 404)
        self.assertEqual(self.photo.read_bytes(), self.photo_bytes)  # never touched


class JsSyntaxTests(unittest.TestCase):
    def test_node_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        static = HERE.parent / "desktop" / "trellis_dashboard" / "static"
        for name in ("heights.js", "app.js"):
            r = subprocess.run([node, "--check", str(static / name)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
