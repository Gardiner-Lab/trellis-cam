"""Lab notebook: send timelapses, graphs and statistics, with the code behind them, to Trellis Tools.

A dashboard add-on (trellis_dashboard/addons.py) that the desktop app loads itself. It does nothing
until the person connects it to their lab's Trellis Tools (suite.py): then each dataset gets a
"Lab notebook" tab listing what can be sent (items.py), and an entry goes to their notebook with
where the full data is kept - this dataset's folder, on this computer - and how it was made.

The page never sees the token and never talks to the suite itself (the dashboard allows the page
to reach this app alone): it asks these routes, and they talk to the suite.

    GET  /api/notebook/status                 connected? to which suite, as whom; a pairing under way
    POST /api/notebook/connect                {"suite": address}: ask the suite for a code
    POST /api/notebook/trust                  {"fingerprint"}: trust the lab authority shown, and connect
    POST /api/notebook/open-connect-page      open the suite's page to confirm the code, in the browser
    POST /api/notebook/cancel                 stop connecting
    POST /api/notebook/disconnect             forget the connection on this computer
    GET  /api/notebook/targets?q=             today, and the person's pages (titles only)
    GET  /api/notebook/items/<dataset>        what in a dataset can be sent
    POST /api/notebook/send                   {"dataset", "item", "title", "summary", "target"}: start sending
    GET  /api/notebook/sends/<id>             how a send is going
    POST /api/notebook/open-page              {"page"}: open a notebook page in the browser
"""
from __future__ import annotations

import threading
import time
import uuid
import webbrowser
from pathlib import Path
from typing import Dict

from flask import abort, jsonify, request, send_from_directory

from . import items, suite

__version__ = "0.1.0"
STATIC = Path(__file__).resolve().parent / "static"


def _app_version() -> str:
    try:
        from trellis_app import __version__ as v
        return v
    except Exception:  # noqa: BLE001 - the plain dashboard, without the app
        return ""


def _settings_folder() -> Path:
    try:
        from trellis_app import settings
        return settings.home() / "notebook"
    except Exception:  # noqa: BLE001
        return Path.home() / ".trellis-cam-notebook"


def register(app):
    conn = app.config.get("NOTEBOOK_CONNECTION") or suite.Connection(
        suite.Store(_settings_folder()), browser=lambda url: webbrowser.open(url, new=2))
    app.config["NOTEBOOK_CONNECTION"] = conn
    sends: Dict[str, dict] = {}
    lock = threading.Lock()

    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            abort(400, "JSON object body required")
        return data

    def answer(fn):
        try:
            return jsonify(fn())
        except suite.NotConnected as e:
            return jsonify(error=str(e), connect=True), 409
        except suite.SuiteError as e:
            return jsonify(error=str(e)), 502 if not isinstance(e, suite.Untrusted) else 409
        except ValueError as e:
            return jsonify(error=str(e)), 400

    def dataset(ds_id: str):
        lib = app.config["LIBRARY"]
        ds = lib.get(ds_id) if isinstance(ds_id, str) and len(ds_id) == 10 else None
        if ds is None:
            abort(404, "unknown dataset")
        return ds

    @app.get("/notebook-addon/static/<path:name>")
    def notebook_static(name):
        return send_from_directory(STATIC, name, max_age=0)

    @app.get("/api/notebook/status")
    def notebook_status():
        return jsonify(conn.status())

    @app.post("/api/notebook/connect")
    def notebook_connect():
        address = str(body().get("suite") or "")
        return answer(lambda: conn.start(address))

    @app.post("/api/notebook/trust")
    def notebook_trust():
        fingerprint = str(body().get("fingerprint") or "")
        return answer(lambda: conn.trust(fingerprint))

    @app.post("/api/notebook/open-connect-page")
    def notebook_open_connect():
        body()
        return answer(lambda: (conn.open_connect_page(), {"ok": True})[1])

    @app.post("/api/notebook/cancel")
    def notebook_cancel():
        body()
        conn.cancel()
        return jsonify(conn.status())

    @app.post("/api/notebook/disconnect")
    def notebook_disconnect():
        body()
        conn.disconnect()
        return jsonify(conn.status())

    @app.get("/api/notebook/targets")
    def notebook_targets():
        return answer(lambda: conn.targets(request.args.get("q", "")[:100]))

    @app.get("/api/notebook/items/<ds_id>")
    def notebook_items(ds_id):
        ds = dataset(ds_id)
        return jsonify(items=items.find(ds.root), dataset=ds.name, path=str(ds.root), computer=suite.computer_name())

    @app.post("/api/notebook/send")
    def notebook_send():
        data = body()
        ds = dataset(str(data.get("dataset") or ""))
        item_id = str(data.get("item") or "")
        try:
            items.resolve(ds.root, item_id)
        except ValueError as e:
            abort(400, str(e))
        if not conn.status()["connected"]:
            return jsonify(error="Connect to your lab notebook first", connect=True), 409
        target = data.get("target") if isinstance(data.get("target"), dict) else {}
        target = {k: str(v) for k, v in target.items() if k in ("day", "note") and v}
        job = {"id": uuid.uuid4().hex[:12], "status": "preparing", "error": None, "result": None,
               "item": item_id, "dataset": ds.id, "started": time.time()}
        with lock:
            if any(s["status"] in ("preparing", "sending") for s in sends.values()):
                abort(409, "Something is being sent already: wait for it to finish")
            sends[job["id"]] = job

        def run():
            try:
                entry, files = items.build(ds.root, ds.name, item_id, title=str(data.get("title") or ""),
                                           summary=str(data.get("summary") or ""), target=target,
                                           computer=suite.computer_name(), app_version=_app_version(),
                                           ffmpeg=app.config.get("NOTEBOOK_FFMPEG"))
                job["status"] = "sending"
                job["result"] = conn.send(entry, files)
                job["status"] = "sent"
            except (suite.SuiteError, ValueError, RuntimeError, OSError) as e:
                job["status"], job["error"] = "failed", str(e)

        threading.Thread(target=run, name=f"notebook-send-{job['id']}", daemon=True).start()
        return jsonify(job), 202

    @app.get("/api/notebook/sends/<send_id>")
    def notebook_send_status(send_id):
        job = sends.get(send_id)
        if job is None:
            abort(404, "no such send")
        return jsonify(job)

    @app.post("/api/notebook/open-page")
    def notebook_open_page():
        page = str(body().get("page") or "")
        if not page.isalnum():
            abort(400, "not a notebook page")
        return answer(lambda: (conn.browser(conn.page_url(page)) if conn.browser else None, {"ok": True})[1])

    return {"name": "Lab notebook", "version": __version__, "scripts": ["/notebook-addon/static/notebook.js"]}
