"""Tests for the lab notebook add-on (desktop/trellis_notebook); run from the repo root:

    .venv/bin/python -m unittest discover -s tests -p "test_notebook_addon.py"

The suite is played by a fake that answers as Trellis Tools does (portal/addons.py and the notebook's
app/addons.py). TRELLIS_NOTEBOOK_E2E=https://host:port runs one more test against a real suite.
"""
from __future__ import annotations

import email.parser
import email.policy
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent / "desktop"
sys.path.insert(0, str(DESKTOP))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
from trellis_app import settings  # noqa: E402
from trellis_dashboard.app import create_app  # noqa: E402
from trellis_notebook import items, suite  # noqa: E402

TOKEN = "trl_" + "k" * 43


class FakeSuite:
    """Answers the requests the add-on makes, as Trellis Tools does, and keeps what was sent."""

    def __init__(self, polls_before_connect: int = 1):
        self.polls_left = polls_before_connect
        self.entries = []
        self.requests = []

    def __call__(self, req):
        path = req.full_url.split("://", 1)[1].split("/", 1)[1]
        path = "/" + path
        self.requests.append((req.get_method(), path, dict(req.header_items())))
        auth = req.get_header("Authorization")
        if path == "/account/api/addons/pair/start":
            body = json.loads(req.data)
            assert body["addon"] == "trellis-cam" and body["device"]
            return 201, json.dumps({"pairing": "secret-1", "code": "KX4Q-7MZP", "expires_in": 600, "interval": 1,
                                    "connect_url": "/account/addons/connect?code=KX4Q-7MZP"}).encode()
        if path == "/account/api/addons/pair/poll":
            if self.polls_left > 0:
                self.polls_left -= 1
                return 202, b'{"status": "pending"}'
            return 200, json.dumps({"status": "connected", "token": TOKEN, "username": "ana",
                                    "device_id": "d1"}).encode()
        if auth != f"Bearer {TOKEN}":
            return 401, b'{"error": "reconnect", "reconnect": true}'
        if path == "/notebook/api/addons/hello":
            return 200, b'{"username": "ana", "addon": {"id": "trellis-cam", "name": "Trellis Cam"}}'
        if path.startswith("/notebook/api/addons/targets"):
            return 200, b'{"today": {"date": "2026-12-19"}, "pages": [{"id": "p1", "title": "Growth", "type": "page", "where": "", "updated_at": ""}]}'
        if path == "/notebook/api/addons/entries":
            head = f"Content-Type: {req.get_header('Content-type')}\r\n\r\n".encode()
            message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + req.data)
            entry, files = None, {}
            for part in message.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if name == "entry":
                    entry = json.loads(part.get_payload(decode=True))
                elif name == "file":
                    files[part.get_filename()] = part.get_payload(decode=True)
            self.entries.append({"entry": entry, "files": files})
            return 201, b'{"page": "day1", "how_made": "h1", "files": []}'
        return 404, b'{"error": "no such route"}'


def wait_for(fn, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.library = self.root / "library"
        self.library.mkdir()
        self.home = self.root / "home"
        patch = mock.patch.dict(os.environ, {settings.HOME_ENV: str(self.home), "TRELLIS_NOTEBOOK_NO_KEYRING": "1"})
        patch.start()
        self.addCleanup(patch.stop)
        self.fake = FakeSuite()
        self.opened = []
        self.conn = suite.Connection(suite.Store(self.home / "notebook"), opener=self.fake, browser=self.opened.append)

    def app(self):
        app = create_app(self.library, warm=False, addons=[])
        app.config["NOTEBOOK_CONNECTION"] = self.conn
        import trellis_notebook
        trellis_notebook.register(app)
        return app, app.test_client()

    def connect(self, client):
        r = client.post("/api/notebook/connect", json={"suite": "trellis.lab.example"})
        self.assertEqual(r.status_code, 200, r.get_json())
        wait_for(lambda: client.get("/api/notebook/status").get_json()["connected"])

    def dataset(self, name="camA"):
        make_synthetic.generate(self.library / name, count=3, size=(160, 90))
        return self.library / name


class AddressTest(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(suite.normalise_url("trellis.lab.example"), "https://trellis.lab.example")
        self.assertEqual(suite.normalise_url(" https://trellis.lab.example:8443/notebook/ "), "https://trellis.lab.example:8443")
        self.assertEqual(suite.normalise_url("http://localhost:8080"), "http://localhost:8080")
        for bad in ("", "http://trellis.lab.example", "ftp://x", "https://", "not a url ::", "https://a b.example",
                    "https://host:port", "https://ex\u0000ample.org"):
            with self.assertRaises(suite.SuiteError, msg=bad):
                suite.normalise_url(bad)


class PairingTest(Base):
    def test_connecting_shows_a_code_then_keeps_a_token_only_this_user_can_read(self):
        app, c = self.app()
        self.fake.polls_left = 2
        r = c.post("/api/notebook/connect", json={"suite": "trellis.lab.example"}).get_json()
        self.assertEqual(r["pairing"]["code"], "KX4Q-7MZP")
        self.assertEqual(r["pairing"]["connect_url"], "https://trellis.lab.example/account/addons/connect?code=KX4Q-7MZP")
        self.assertNotIn("secret", json.dumps(r))                  # the pairing secret stays in Python
        self.assertEqual(c.post("/api/notebook/open-connect-page", json={}).status_code, 200)
        self.assertEqual(self.opened, ["https://trellis.lab.example/account/addons/connect?code=KX4Q-7MZP"])
        status = wait_for(lambda: (lambda s: s if s["connected"] else None)(c.get("/api/notebook/status").get_json()))
        self.assertEqual((status["username"], status["suite"], status["token_kept_in"]),
                         ("ana", "https://trellis.lab.example", "file"))
        token_file = self.home / "notebook" / "token"
        self.assertEqual(token_file.read_text(), TOKEN)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(token_file.stat().st_mode), 0o600)
        # The token never reaches the page.
        for path in ("/api/notebook/status", "/api/notebook/targets"):
            self.assertNotIn(TOKEN, c.get(path).get_data(as_text=True))
        self.assertEqual(self.conn.hello()["username"], "ana")

    def test_a_refused_pairing_says_so(self):
        app, c = self.app()
        fake = self.fake

        def refuse(req):
            if req.full_url.endswith("/pair/poll"):
                return 403, b'{"status": "denied"}'
            return fake(req)
        self.conn.opener = refuse
        c.post("/api/notebook/connect", json={"suite": "trellis.lab.example"})
        status = wait_for(lambda: (lambda s: s if s["pairing"]["status"] != "waiting" else None)(
            c.get("/api/notebook/status").get_json()))
        self.assertFalse(status["connected"])
        self.assertIn("refused", status["pairing"]["error"])

    def test_a_wrong_address_says_what_to_check_and_never_errors(self):
        app, c = self.app()
        self.conn.opener = None
        for address in ("not a url ::", "https://127.0.0.1:1"):
            r = c.post("/api/notebook/connect", json={"suite": address})
            self.assertEqual(r.status_code, 502, address)
            self.assertIn("address", r.get_json()["error"])

    def test_disconnecting_forgets_the_token_here(self):
        app, c = self.app()
        self.connect(c)
        c.post("/api/notebook/disconnect", json={})
        self.assertFalse((self.home / "notebook" / "token").exists())
        s = c.get("/api/notebook/status").get_json()
        self.assertFalse(s["connected"])
        self.assertEqual(s["suite"], "https://trellis.lab.example")     # remembered, to connect again
        self.assertEqual(c.get("/api/notebook/targets").status_code, 409)

    def test_a_key_the_suite_no_longer_takes_is_forgotten_and_the_box_says_so(self):
        app, c = self.app()
        self.connect(c)
        fake = self.fake

        def revoked(req):
            if "/notebook/" in req.full_url:
                return 401, b'{"error": "reconnect", "reconnect": true}'
            return fake(req)
        self.conn.opener = revoked
        r = c.get("/api/notebook/targets")
        self.assertEqual(r.status_code, 409)
        s = c.get("/api/notebook/status").get_json()
        self.assertFalse(s["connected"])
        self.assertIn("no longer accepts this computer", s["lost"])
        self.assertFalse((self.home / "notebook" / "token").exists())
        self.conn.opener = fake
        self.fake.polls_left = 0
        self.connect(c)
        self.assertIsNone(c.get("/api/notebook/status").get_json()["lost"])

    def test_turned_off_for_the_lab_keeps_the_key_and_says_why(self):
        app, c = self.app()
        self.connect(c)
        fake = self.fake

        def off(req):
            if "/notebook/" in req.full_url:
                return 401, b'{"error": "Trellis Cam is turned off for this lab by an administrator.", "reconnect": false}'
            return fake(req)
        self.conn.opener = off
        r = c.get("/api/notebook/targets")
        self.assertEqual((r.status_code, r.get_json()["error"]), (502, "Trellis Cam is turned off for this lab by an administrator."))
        self.assertTrue(c.get("/api/notebook/status").get_json()["connected"])
        self.assertTrue((self.home / "notebook" / "token").exists())

    def test_a_lab_certificate_is_trusted_only_when_the_person_says_so(self):
        app, c = self.app()
        pem = Path(self.tmp.name, "ca.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", os.devnull,
                        "-out", str(pem), "-days", "1", "-subj", "/CN=Lab CA"], check=True, capture_output=True)
        ca = pem.read_bytes()
        calls = {"n": 0}
        fake = self.fake

        def untrusted_once(req):
            calls["n"] += 1
            if calls["n"] == 1:
                raise suite.Untrusted(ca, suite.fingerprint_of(ca))
            return fake(req)
        self.conn.opener = untrusted_once
        s = c.post("/api/notebook/connect", json={"suite": "trellis.lab.example"}).get_json()
        self.assertEqual(s["untrusted"]["fingerprint"], suite.fingerprint_of(ca))
        self.assertNotIn("pairing", s)
        self.assertEqual(c.post("/api/notebook/trust", json={"fingerprint": "AB:CD"}).status_code, 502)
        self.assertFalse((self.home / "notebook" / "suite-ca.pem").exists())
        s = c.post("/api/notebook/trust", json={"fingerprint": suite.fingerprint_of(ca)}).get_json()
        self.assertEqual(s["pairing"]["code"], "KX4Q-7MZP")
        self.assertEqual((self.home / "notebook" / "suite-ca.pem").read_bytes(), ca)
        self.assertEqual(self.conn.store.ca_for("https://trellis.lab.example"), self.home / "notebook" / "suite-ca.pem")
        self.assertIsNone(self.conn.store.ca_for("https://elsewhere.example"))

    def test_the_page_cannot_post_from_elsewhere(self):
        app, c = self.app()
        r = c.post("/api/notebook/connect", json={"suite": "x"}, headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)
        r = c.post("/api/notebook/connect", data="suite=x", content_type="application/x-www-form-urlencoded")
        self.assertIn(r.status_code, (400, 415))


class ItemsTest(Base):
    def test_what_can_be_sent_is_found_where_the_app_and_its_add_ons_write_it(self):
        root = self.dataset()
        (root / "renders").mkdir()
        (root / "renders" / "night.mp4").write_bytes(b"x")
        (root / "renders" / "night.json").write_text("{}")
        chart = root / "_analysis" / "stats" / "charts" / "growth_area_20261219"
        chart.mkdir(parents=True)
        (chart / "chart.R").write_text("library(ggplot2)")
        run = root / "_analysis" / "stats" / "growth_20261219-140200"
        run.mkdir(parents=True)
        (run / "run.json").write_text(json.dumps({"label": "Growth per group", "made_utc": "2026-12-19T14:02:00Z"}))
        (root / "_analysis" / "tracks" / "videos").mkdir(parents=True)
        (root / "_analysis" / "tracks" / "videos" / "pot1_outlines_10fps.mp4").write_bytes(b"x")
        found = {i["id"]: i["kind"] for i in items.find(root)}
        self.assertEqual(found, {"renders/night.mp4": "video", "_analysis/tracks/videos/pot1_outlines_10fps.mp4": "video",
                                 "_analysis/stats/charts/growth_area_20261219": "graph",
                                 "_analysis/stats/growth_20261219-140200": "statistics"})
        self.assertEqual(next(i for i in items.find(root) if i["kind"] == "statistics")["title"], "Growth per group")
        for bad in ("../camA/renders/night.mp4", "renders/../renders/night.mp4", "captures.csv", "/etc/passwd"):
            with self.assertRaises(ValueError, msg=bad):
                items.resolve(root, bad)


class SendTest(Base):
    def chart(self, root):
        chart = root / "_analysis" / "stats" / "charts" / "growth_area"
        chart.mkdir(parents=True)
        (chart / "chart.R").write_text("library(ggplot2)\nggplot(d, aes(night, area)) + geom_line()\n")
        (chart / "chart_data.csv").write_text("night,area\n3,1.2\n")
        (chart / "figure.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        (chart / "figure.svg").write_text("<svg/>")
        (chart / "README.txt").write_text("How to draw it again")
        (chart / "log.txt").write_text("done")
        return chart

    def send(self, c, ds_id, item, **extra):
        r = c.post("/api/notebook/send", json={"dataset": ds_id, "item": item, "title": "Leaf area",
                                               "summary": "Rises each night", **extra})
        self.assertEqual(r.status_code, 202, r.get_json())
        job = r.get_json()
        return wait_for(lambda: (lambda j: j if j["status"] in ("sent", "failed") else None)(
            c.get(f"/api/notebook/sends/{job['id']}").get_json()), 60)

    def test_a_graph_goes_with_its_figure_code_data_and_where_the_data_is(self):
        root = self.dataset()
        self.chart(root)
        app, c = self.app()
        self.connect(c)
        ds_id = c.get("/api/library").get_json()["datasets"][0]["id"]
        listed = c.get(f"/api/notebook/items/{ds_id}").get_json()
        self.assertEqual([i["id"] for i in listed["items"]], ["_analysis/stats/charts/growth_area"])
        self.assertEqual(listed["path"], str(root))
        job = self.send(c, ds_id, "_analysis/stats/charts/growth_area", target={"note": "p1", "evil": "x"})
        self.assertEqual(job["status"], "sent", job)
        self.assertEqual(job["result"]["page_url"], "https://trellis.lab.example/notebook/#note=day1")
        sent = self.fake.entries[-1]
        entry = sent["entry"]
        self.assertEqual(entry["target"], {"note": "p1"})
        self.assertEqual(entry["data"], {"computer": suite.computer_name(), "path": str(root), "dataset": "camA"})
        roles = {f["name"]: f["role"] for f in entry["files"]}
        self.assertEqual(roles, {"figure.png": "figure", "chart.R": "code", "chart_data.csv": "data", "log.txt": "log"})
        self.assertEqual(set(sent["files"]), set(roles))
        self.assertIn("Rscript chart.R", entry["made_with"]["command"])
        self.assertEqual(entry["made_with"]["parameters"]["folder"], "_analysis/stats/charts/growth_area")
        self.assertEqual(entry["title"], "Leaf area")

    def test_a_timelapse_goes_as_a_small_h264_preview_with_how_it_was_rendered(self):
        from trellis_render.encode import ffmpeg_exe
        root = self.dataset()
        (root / "renders").mkdir()
        src = root / "renders" / "night.mp4"
        subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc=duration=2:size=1920x1080:rate=10", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)],
                       check=True)
        (root / "renders" / "night.json").write_text(json.dumps({
            "command": "python -m trellis_render . -o renders/night.mp4 --fps 10", "options": {"fps": 10},
            "created": "2026-12-19T14:02:00Z", "trellis_render_version": "0.4.1"}))
        (root / "renders" / "night.csv").write_text("file,status,dx\n")
        app, c = self.app()
        self.connect(c)
        ds_id = c.get("/api/library").get_json()["datasets"][0]["id"]
        job = self.send(c, ds_id, "renders/night.mp4")
        self.assertEqual(job["status"], "sent", job)
        sent = self.fake.entries[-1]
        entry = sent["entry"]
        preview = sent["files"]["night_preview.mp4"]
        probe = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", "-"], input=preview, capture_output=True).stderr.decode()
        self.assertIn("h264", probe)
        self.assertIn("1280x720", probe)                        # made smaller for the notebook
        self.assertLess(len(preview), items.PREVIEW_BYTES)
        self.assertEqual(entry["made_with"]["command"], "python -m trellis_render . -o renders/night.mp4 --fps 10")
        self.assertEqual(entry["made_with"]["parameters"], {"fps": 10, "full_video": "renders/night.mp4"})
        self.assertIn("trellis_render 0.4.1", entry["made_with"]["program"])
        self.assertIn("renders/night.mp4", next(f for f in entry["files"] if f["role"] == "video")["caption"])
        self.assertEqual(entry["data"]["path"], str(root))

    def test_a_failed_send_says_why_and_the_next_one_can_go(self):
        root = self.dataset()
        self.chart(root)
        app, c = self.app()
        ds_id = c.get("/api/library").get_json()["datasets"][0]["id"]
        r = c.post("/api/notebook/send", json={"dataset": ds_id, "item": "_analysis/stats/charts/growth_area"})
        self.assertEqual((r.status_code, r.get_json()["connect"]), (409, True))     # not connected
        self.assertEqual(c.get("/api/notebook/targets").status_code, 409)
        self.connect(c)
        self.fake.polls_left = 0
        broken = self.fake

        def refuse_entries(req):
            if req.full_url.endswith("/entries"):
                return 400, b'{"error": "That page cannot take entries"}'
            return broken(req)
        self.conn.opener = refuse_entries
        job = self.send(c, ds_id, "_analysis/stats/charts/growth_area")
        self.assertEqual((job["status"], job["error"]), ("failed", "That page cannot take entries"))
        self.conn.opener = broken
        self.assertEqual(self.send(c, ds_id, "_analysis/stats/charts/growth_area")["status"], "sent")
        self.assertEqual(c.post("/api/notebook/send", json={"dataset": ds_id, "item": "captures.csv"}).status_code, 400)
        self.assertEqual(c.post("/api/notebook/send", json={"dataset": "0000000000", "item": "x"}).status_code, 404)


@unittest.skipUnless(os.environ.get("TRELLIS_NOTEBOOK_E2E"), "set TRELLIS_NOTEBOOK_E2E to a running suite")
class RealSuiteTest(Base):
    """Against a real Trellis Tools (see the docstring): pairing is confirmed by TRELLIS_NOTEBOOK_E2E_APPROVE."""

    def test_pair_and_send_a_graph(self):
        self.conn = suite.Connection(suite.Store(self.home / "notebook"), browser=self.opened.append)
        root = self.dataset()
        SendTest.chart(self, root)
        app, c = self.app()
        s = c.post("/api/notebook/connect", json={"suite": os.environ["TRELLIS_NOTEBOOK_E2E"]}).get_json()
        if s.get("untrusted"):
            s = c.post("/api/notebook/trust", json={"fingerprint": s["untrusted"]["fingerprint"]}).get_json()
        code = s["pairing"]["code"]
        subprocess.run([os.environ["TRELLIS_NOTEBOOK_E2E_APPROVE"], code], check=True)
        wait_for(lambda: c.get("/api/notebook/status").get_json()["connected"], 30)
        ds_id = c.get("/api/library").get_json()["datasets"][0]["id"]
        job = SendTest.send(self, c, ds_id, "_analysis/stats/charts/growth_area")
        self.assertEqual(job["status"], "sent", job)
        print("E2E_RESULT", json.dumps(job["result"]))


if __name__ == "__main__":
    unittest.main()
