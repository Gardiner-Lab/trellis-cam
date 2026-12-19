"""Tests for the desktop app (trellis_app) and the dashboard's add-on hook; run from the repo root:

    .venv/bin/python -m unittest discover -s tests -p "test_desktop_app.py"
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent / "desktop"
sys.path.insert(0, str(DESKTOP))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_app import importer, main as app_main, settings  # noqa: E402
from trellis_app.shell import Shell  # noqa: E402
from trellis_dashboard import addons  # noqa: E402
from trellis_dashboard.app import create_app  # noqa: E402

SIZE = (160, 90)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.library = self.root / "library"
        self.library.mkdir()
        self.stick = self.root / "stick"
        self.home = self.root / "home"
        patch = mock.patch.dict(os.environ, {settings.HOME_ENV: str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def camera(self, folder: Path, count: int = 4) -> Path:
        make_synthetic.generate(folder, count=count, size=SIZE)
        return folder


class RemoveFromLibraryTest(Base):
    def tree(self):
        return sorted(p.relative_to(self.library).as_posix() for p in self.library.rglob("*")
                      if ".dashboard_cache" not in p.parts and p.name != ".trellis-library.json")

    def test_a_dataset_is_removed_from_the_list_and_put_back_without_touching_its_data(self):
        self.camera(self.library / "camA")
        self.camera(self.library / "trays" / "camB")
        (self.library / "camA" / "_analysis").mkdir()
        (self.library / "camA" / "_analysis" / "result.csv").write_text("kept")
        chosen = []
        app = create_app(self.library, warm=False, addons=["trellis_app.shell"])
        app.config["APP_SHELL"] = Shell(choose_folder=lambda title: chosen.pop(0) if chosen else None)
        self.addCleanup(app.config["LIBRARY"].stop)
        c = app.test_client()
        before = self.tree()
        sets = {d["name"]: d["id"] for d in c.get("/api/library").get_json()["datasets"]}
        self.assertEqual(sorted(sets), ["camA", "trays/camB"])
        for name in ("camA", "trays/camB"):
            self.assertEqual(c.post(f"/api/ds/{sets[name]}/remove").status_code, 200)
        lib = c.get("/api/library").get_json()
        self.assertEqual((lib["datasets"], [(r["rel"], r["exists"]) for r in lib["removed"]]),
                         ([], [("camA", True), ("trays/camB", True)]))
        self.assertEqual(c.get(f"/api/ds/{sets['camA']}").status_code, 404)
        self.assertEqual(self.tree(), before)                                    # nothing deleted, nothing moved
        # put back by name, and by choosing the uppermost folder in the app
        self.assertEqual(c.post("/api/library/put-back", json={"rel": "camA"}).get_json()["back"], ["camA"])
        chosen.append(str(self.library / "trays"))
        self.assertEqual(c.post("/api/app/library/put-back", json={}).get_json()["back"], ["trays/camB"])
        lib = c.get("/api/library").get_json()
        self.assertEqual((sorted(d["name"] for d in lib["datasets"]), lib["removed"]), (["camA", "trays/camB"], []))
        self.assertEqual(self.tree(), before)
        # a folder outside the library is refused; a cancelled chooser changes nothing
        self.assertEqual(c.post("/api/library/put-back", json={"path": str(self.root)}).status_code, 400)
        chosen.append(str(self.root))
        self.assertEqual(c.post("/api/app/library/put-back", json={}).status_code, 400)
        self.assertEqual(c.post("/api/app/library/put-back", json={}).get_json(), {"back": [], "cancelled": True})

    def test_what_was_removed_stays_removed_when_the_app_starts_again(self):
        self.camera(self.library / "camA")
        app = create_app(self.library, warm=False)
        self.addCleanup(app.config["LIBRARY"].stop)
        c = app.test_client()
        c.post(f"/api/ds/{c.get('/api/library').get_json()['datasets'][0]['id']}/remove")
        again = create_app(self.library, warm=False)
        self.addCleanup(again.config["LIBRARY"].stop)
        self.assertEqual(again.test_client().get("/api/library").get_json()["datasets"], [])


class ImporterTest(Base):
    def test_a_stick_is_copied_once_and_only_what_is_new_the_second_time(self):
        src = self.camera(self.stick / "camA")
        (src / ".dashboard_cache").mkdir()
        (src / ".dashboard_cache" / "thumb.jpg").write_bytes(b"x")
        (src / "._junk.jpg").write_bytes(b"x")
        before = importer.describe(src, self.library)
        self.assertEqual(before["name"], "camA")
        self.assertEqual(before["photos"], 4)
        self.assertEqual(before["new_files"], before["files"])
        job = importer.Importer().start(src, self.library, wait=True)
        self.assertEqual((job.status, job.problems), ("done", []))
        self.assertEqual(job.copied, before["files"])
        dest = self.library / "camA"
        self.assertEqual(sorted(p.relative_to(src).as_posix() for p, _ in importer._files(src)),
                         sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()))
        self.assertFalse((dest / ".dashboard_cache").exists())
        self.assertFalse(list(dest.rglob("*" + importer.TMP_SUFFIX)))
        self.assertEqual(importer.describe(src, self.library)["new_files"], 0)
        # one more photo on the stick: only that one is copied
        photo = sorted(src.rglob("synthcam_*.jpg"))[-1]
        extra = photo.with_name(photo.name.replace("synthcam", "synthcam2"))
        extra.write_bytes(photo.read_bytes())
        again = importer.Importer().start(src, self.library, wait=True)
        self.assertEqual((again.status, again.copied), ("done", 1))
        self.assertEqual(again.skipped, before["files"])

    def test_a_different_file_of_the_same_name_is_kept_and_reported(self):
        src = self.camera(self.stick / "camA", count=2)
        photo = sorted(src.rglob("synthcam_*.jpg"))[-1]
        mine = self.library / "camA" / photo.relative_to(src)
        mine.parent.mkdir(parents=True)
        mine.write_bytes(b"my own edit")
        job = importer.Importer().start(src, self.library, wait=True)
        self.assertEqual(job.status, "done")
        self.assertEqual(mine.read_bytes(), b"my own edit")
        self.assertEqual(len(job.problems), 1)
        self.assertIn(photo.name, job.problems[0])

    def test_photos_at_the_top_of_a_stick_go_under_the_camera_id(self):
        src = self.camera(self.stick)
        self.assertEqual(importer.dest_name(src, volume=src), make_synthetic.CAMERA_ID)

    def test_the_library_is_never_its_own_source(self):
        inside = self.camera(self.library / "camA", count=2)
        with self.assertRaises(ValueError):
            importer.Importer().start(inside, self.library, wait=True)
        with mock.patch.object(importer, "volumes", return_value=[self.root]):
            self.camera(self.stick / "camB", count=2)
            found = importer.sources(self.library)
        self.assertEqual([s["name"] for s in found], ["camB"])
        self.assertEqual(found[0]["volume_name"], self.root.name)

    def test_too_little_space_fails_before_anything_is_copied(self):
        src = self.camera(self.stick / "camA", count=2)
        with mock.patch.object(importer.shutil, "disk_usage", return_value=types.SimpleNamespace(free=10)):
            job = importer.Importer().start(src, self.library, wait=True)
        self.assertEqual(job.status, "failed")
        self.assertIn("not enough space", job.error)
        self.assertFalse((self.library / "camA").exists())


class OtherCameraTest(Base):
    """Photos named TIMELAPSE_0001.JPG: imported under names made from their capture time."""

    def card(self, n=3, exif=True):
        from PIL import Image
        folder = self.root / "card" / "DCIM" / "TIMELAPSE" / "001_0004"
        folder.mkdir(parents=True)
        for i in range(n):
            im = Image.new("RGB", (32, 24), (10 * i, 120, 60))
            if exif:
                e = Image.Exif()
                e[272] = "AC003"
                e[306] = f"2026:12:08 15:19:{55 if i < 2 else 56}"   # the first two in the same second
                im.save(folder / f"TIMELAPSE_{i + 1:04d}.JPG", exif=e)
            else:
                im.save(folder / f"TIMELAPSE_{i + 1:04d}.JPG")
        return folder

    def test_a_chosen_folder_of_another_camera_is_offered_and_renamed(self):
        folder = self.card()
        for chosen in (folder, self.root / "card"):
            found = [s for s in importer.sources(self.library, extra=[chosen]) if s["path"] == str(folder.resolve())]
            self.assertEqual([(s["name"], s["photos"], s["new_files"], s["rename"]) for s in found],
                             [("001_0004", 3, 3, True)])
        job = importer.Importer().start(folder, self.library, wait=True)
        self.assertEqual((job.status, job.copied, job.renamed, job.undated, job.problems), ("done", 3, 3, 0, []))
        names = sorted(p.name for p in (self.library / "001_0004").iterdir() if not p.name.startswith("."))
        self.assertEqual(names, ["AC003_20261208T151955.jpg", "AC003_20261208T151955_2.jpg", "AC003_20261208T151956.jpg"])
        self.assertEqual(sorted(p.name for p in folder.iterdir()),                    # the originals are untouched
                         ["TIMELAPSE_0001.JPG", "TIMELAPSE_0002.JPG", "TIMELAPSE_0003.JPG"])
        again = importer.Importer().start(folder, self.library, wait=True)               # nothing is copied twice
        self.assertEqual((again.copied, again.skipped), (0, 3))
        self.assertEqual(importer.describe(folder, self.library)["new_files"], 0)
        from trellis_dashboard.library import find_datasets
        self.assertIn("001_0004", [d.name for d in find_datasets(self.library)])          # the dashboard shows it

    def test_a_photo_without_a_capture_time_gets_the_files_date(self):
        folder = self.card(n=1, exif=False)
        os.utime(folder / "TIMELAPSE_0001.JPG", (1796742000, 1796742000))
        job = importer.Importer().start(folder, self.library, wait=True)
        self.assertEqual((job.copied, job.undated), (1, 1))
        (name,) = [p.name for p in (self.library / "001_0004").iterdir() if not p.name.startswith(".")]
        self.assertRegex(name, r"^001-0004_\d{8}T\d{6}\.jpg$")

    def test_trellis_cam_folders_are_not_renamed(self):
        self.assertFalse(importer.is_foreign(self.camera(self.stick / "camA")))


class RoutesTest(Base):
    def app(self, shell: Shell = None):
        app = create_app(self.library, warm=False, addons=["trellis_app.shell"])
        if shell is not None:
            app.config["APP_SHELL"] = shell
        self.addCleanup(app.config["LIBRARY"].stop)
        return app, app.test_client()

    def test_import_through_the_api_shows_up_in_the_library(self):
        src = self.camera(self.stick / "camA")
        app, c = self.app()
        info = c.get("/api/app/info").get_json()
        self.assertEqual(info["library"], str(self.library))
        self.assertFalse(info["can_choose"] or info["can_switch"])
        loaded = c.get("/api/addons").get_json()["addons"]
        self.assertEqual([(a["module"], a["error"], a["scripts"]) for a in loaded],
                         [("trellis_app.shell", None, ["/app/static/shell.js"])])
        self.assertEqual(c.get("/app/static/shell.js").status_code, 200)
        found = c.post("/api/app/sources/folder", json={"path": str(self.stick)}).get_json()["sources"]
        self.assertEqual([s["name"] for s in found], ["camA"])
        self.assertEqual(c.post("/api/app/import", json={"path": found[0]["path"]}).status_code, 202)
        for _ in range(200):
            job = c.get("/api/app/import").get_json()["job"]
            if job["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(job["status"], "done")
        sets = c.get("/api/library?refresh=1").get_json()["datasets"]
        self.assertEqual([(d["name"], d["count"]) for d in sets], [("camA", 4)])

    def test_refusals(self):
        app, c = self.app()
        self.assertEqual(c.post("/api/app/import", json={}).status_code, 400)
        self.assertEqual(c.post("/api/app/import", json={"path": str(self.root / "gone")}).status_code, 400)
        self.assertEqual(c.post("/api/app/sources/folder", json={}).status_code, 400)   # no chooser here
        self.assertEqual(c.post("/api/app/library", json={"path": str(self.root)}).status_code, 400)
        # a page on another site may not start an import
        r = c.post("/api/app/import", json={"path": str(self.root)}, headers={"Origin": "https://example.org"})
        self.assertEqual(r.status_code, 403)

    def test_the_library_folder_is_switched_and_remembered(self):
        switched = []
        other = self.root / "other"
        other.mkdir()
        app, c = self.app(Shell(choose_folder=lambda title: str(other), switch_library=switched.append))
        r = c.post("/api/app/library", json={})
        self.assertEqual((r.status_code, r.get_json()["library"]), (200, str(other)))
        self.assertEqual(switched, [other])
        self.assertEqual(settings.library(), other)
        app.config["APP_SHELL"].choose_folder = lambda title: None      # the chooser was cancelled
        self.assertTrue(c.post("/api/app/library", json={}).get_json()["cancelled"])


class AddonsTest(Base):
    def test_a_broken_or_badly_named_addon_is_reported_and_the_rest_loads(self):
        good = types.ModuleType("good_addon")
        good.register = lambda app: {"name": "Good", "nav": [{"label": "L", "href": "/good/"},
                                                              {"label": "Bad", "href": "https://example.org/"}],
                                     "scripts": ["/good/a.js", "//example.org/x.js", "https://example.org/y.js"]}
        broken = types.ModuleType("broken_addon")
        broken.register = lambda app: 1 / 0
        with mock.patch.dict(sys.modules, {"good_addon": good, "broken_addon": broken}), \
                mock.patch.dict(os.environ, {addons.ENV: "broken_addon, no_such_addon_x"}):
            app = create_app(self.library, warm=False, addons=["good_addon", "not a module"])
        self.addCleanup(app.config["LIBRARY"].stop)
        got = {a["module"]: a for a in app.test_client().get("/api/addons").get_json()["addons"]}
        self.assertEqual(list(got), ["good_addon", "not a module", "broken_addon", "no_such_addon_x"])
        self.assertEqual(got["good_addon"]["nav"], [{"label": "L", "href": "/good/", "title": ""}])
        self.assertEqual(got["good_addon"]["scripts"], ["/good/a.js"])           # other sites are dropped
        self.assertIn("ZeroDivisionError", got["broken_addon"]["error"])
        self.assertTrue(got["not a module"]["error"] and got["no_such_addon_x"]["error"])

    def test_no_addon_is_loaded_unless_asked_for(self):
        with mock.patch.dict(os.environ, {addons.ENV: ""}):
            app = create_app(self.library, warm=False)
        self.addCleanup(app.config["LIBRARY"].stop)
        self.assertEqual(app.test_client().get("/api/addons").get_json()["addons"], [])
        self.assertEqual(app.test_client().get("/api/app/info").status_code, 404)

    def test_addons_installed_in_the_settings_folder_are_found(self):
        folder = self.home / "addons" / "mine"
        folder.mkdir(parents=True)
        (folder / "addon.json").write_text(json.dumps({"module": "mine_addon"}))
        (self.home / "addons" / "not_one").mkdir()
        with mock.patch.dict(os.environ, {"PYTHONPATH": ""}), mock.patch.object(sys, "path", list(sys.path)):
            names = app_main.addons()
            self.assertIn(str(folder), sys.path)
            self.assertIn(str(folder), os.environ["PYTHONPATH"])
        self.assertEqual(names, ["trellis_app.shell", "trellis_notebook", "mine_addon"])


class LauncherTest(Base):
    def test_settings_remember_the_library_and_fall_back_when_it_is_gone(self):
        with mock.patch.object(settings, "default_library", return_value=self.root / "default"):
            self.assertEqual(settings.library(), self.root / "default")
            self.assertTrue((self.root / "default").is_dir())
            settings.write(library=str(self.library))
            self.assertEqual(settings.library(), self.library)
            settings.write(library=str(self.root / "unplugged"))
            self.assertEqual(settings.library(), self.root / "default")
            self.assertEqual(settings.read()["library"], str(self.root / "unplugged"))   # kept for when it is back

    def test_the_app_stands_in_for_python_dash_m(self):
        self.assertIsNone(app_main.run_module([]))
        self.assertIsNone(app_main.run_module(["some-library"]))
        self.assertEqual(app_main.run_module(["-m", "os"]), 2)                      # only the app's own tools
        env = dict(os.environ, PYTHONPATH=str(DESKTOP))
        out = subprocess.run([sys.executable, "-m", "trellis_app", "-u", "-m", "trellis_render", "--version"],
                             capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        import trellis_render
        self.assertIn(trellis_render.__version__, out.stdout + out.stderr)

    def test_the_app_serves_the_dashboard_with_its_addon(self):
        self.camera(self.library / "camA", count=2)
        server = app_main.Server(self.library, Shell(), warm=False).start()
        self.addCleanup(server.stop)
        with urllib.request.urlopen(server.url + "api/library", timeout=10) as r:
            self.assertEqual([d["name"] for d in json.load(r)["datasets"]], ["camA"])
        with urllib.request.urlopen(server.url + "api/app/info", timeout=10) as r:
            self.assertEqual(json.load(r)["library"], str(self.library))


class PublicCheckTest(Base):
    """packaging/check_public.py: a build with anything private in it is not published."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(DESKTOP / "packaging"))
        self.addCleanup(sys.path.remove, str(DESKTOP / "packaging"))
        import check_public
        self.check = check_public
        self.build = self.root / "dist" / "Trellis Cam"
        (self.build / "_internal" / "trellis_dashboard").mkdir(parents=True)
        (self.build / "_internal" / "BUILD_INFO.txt").write_text("name=Trellis Cam\nversion=0.1.0\naddons=\n")

    def test_a_plain_build_passes(self):
        self.assertEqual(self.check.problems(self.build), [])
        self.assertEqual(self.check.main([str(self.build)]), 0)

    def test_addons_models_and_private_packages_are_refused(self):
        (self.build / "_internal" / "BUILD_INFO.txt").write_text("name=Trellis Cam (lab)\naddons=some_addon\n")
        (self.build / "_internal" / "models").mkdir()
        (self.build / "_internal" / "models" / "leafnet.onnx").write_bytes(b"x")
        (self.build / "_internal" / "trellis_leaves").mkdir()
        found = "\n".join(self.check.problems(self.build))
        self.assertIn("add-ons packed in: some_addon", found)
        self.assertIn("model file: _internal/models/leafnet.onnx", found)
        self.assertIn("private package: _internal/trellis_leaves", found)
        self.assertEqual(self.check.main([str(self.build)]), 1)

    def test_something_that_is_not_one_of_our_builds_is_refused(self):
        (self.build / "_internal" / "BUILD_INFO.txt").unlink()
        self.assertEqual(self.check.main([str(self.build)]), 1)


if __name__ == "__main__":
    unittest.main()
