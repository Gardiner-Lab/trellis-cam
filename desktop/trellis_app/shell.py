"""What the desktop app adds to the dashboard, as a dashboard add-on (trellis_dashboard/addons.py):
"Import photos" from a USB stick or folder, and choosing the library folder.

    GET  /api/app/info             version, library folder, whether a folder chooser is there
    GET  /api/app/sources          camera data folders on the removable drives
    POST /api/app/sources/folder   {"path": ...} or {} (ask with the folder chooser): describe one
    POST /api/app/import           {"path": ..., "volume": ...}: start copying into the library
                                   ("keep": true: separate photos, sub-folders and names kept)
    GET  /api/app/import           the import running or last run
    POST /api/app/import/cancel
    POST /api/app/library          {"path": ...} or {} (ask): use another library folder

The launcher (main.py) puts a ``Shell`` in ``app.config["APP_SHELL"]``: how to ask for a folder
and how to switch library. Without one (the plain dashboard), the folder chooser is absent and the
library cannot be switched; importing still works.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from flask import abort, jsonify, request, send_from_directory

from trellis_dashboard.library import LibraryWriteError

from . import __version__, importer, settings

STATIC = Path(__file__).resolve().parent / "static"


class Shell:
    """The launcher's side of the app, as the routes see it."""

    def __init__(self, choose_folder: Optional[Callable[[str], Optional[str]]] = None,
                 switch_library: Optional[Callable[[Path], None]] = None,
                 choose_file: Optional[Callable[[str], Optional[str]]] = None):
        self.choose_folder = choose_folder
        self.switch_library = switch_library
        self.choose_file = choose_file      # a .zip (My models: a model sent as one file)


def register(app):
    imp = importer.Importer()
    app.config["APP_IMPORTER"] = imp

    def lib_root() -> Path:
        return app.config["LIBRARY"].root

    def shell() -> Shell:
        return app.config.get("APP_SHELL") or Shell()

    def body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def folder_from(data: dict, title: str) -> Optional[Path]:
        """The folder named in the request, else the one the person picks; None when they cancel."""
        path = data.get("path")
        if not path:
            if shell().choose_folder is None:
                abort(400, "type the folder's path: this window has no folder chooser")
            path = shell().choose_folder(title)
            if not path:
                return None
        folder = Path(str(path)).expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            abort(400, "that folder was not found")
        return folder

    @app.get("/app/static/<path:name>")
    def app_static(name):
        return send_from_directory(STATIC, name, max_age=0)

    @app.get("/api/app/info")
    def app_info():
        return jsonify(version=__version__, library=str(lib_root()), default_library=str(settings.default_library()),
                       can_choose=shell().choose_folder is not None, can_switch=shell().switch_library is not None,
                       addons=[a for a in app.config.get("ADDONS", []) if a["module"] != __name__])

    @app.get("/api/app/sources")
    def app_sources():
        skipped = []
        found = importer.sources(lib_root(), skipped=skipped)
        return jsonify(sources=found, volumes=[str(v) for v in importer.volumes()], skipped=skipped)

    @app.post("/api/app/sources/folder")
    def app_source_folder():
        folder = folder_from(body(), "Choose the folder with the camera's photos")
        if folder is None:
            return jsonify(sources=[], cancelled=True)
        skipped = []
        found = importer.sources(lib_root(), extra=[folder], skipped=skipped, sticks=False)
        found = [s for s in found if Path(s["path"]) == folder.resolve() or folder.resolve() in Path(s["path"]).parents]
        return jsonify(sources=found, folder=str(folder), skipped=skipped)

    @app.post("/api/app/link")
    def app_link():
        """Use a folder where it is: it is listed in the library, nothing is copied, and what the app
        makes of it (results, thumbnails, videos) is written in that folder."""
        folder = folder_from(body(), "Choose the folder with the photos")
        if folder is None:
            return jsonify(cancelled=True)
        try:
            ds = app.config["LIBRARY"].link(folder)
        except (LibraryWriteError, ValueError) as e:
            abort(400, str(e))
        return jsonify(id=ds.id, name=ds.name, path=str(ds.root))

    @app.post("/api/app/import")
    def app_import():
        data = body()
        if not data.get("path"):
            abort(400, "path required")
        volume = Path(str(data["volume"])) if data.get("volume") else None
        try:
            job = imp.start(Path(str(data["path"])), lib_root(), volume, keep=bool(data.get("keep")))
        except ValueError as e:
            abort(400, str(e))
        except RuntimeError as e:
            abort(409, str(e))
        return jsonify(job=job.to_dict()), 202

    @app.get("/api/app/import")
    def app_import_state():
        return jsonify(job=imp.job.to_dict() if imp.job else None)

    @app.post("/api/app/import/cancel")
    def app_import_cancel():
        return jsonify(cancelled=imp.cancel())

    @app.post("/api/app/library/put-back")
    def app_library_put_back():
        """Choose a folder (the uppermost one of a tray, with its photos and results): what was
        removed from the library there is listed again. Nothing is copied or moved."""
        folder = folder_from(body(), "Choose the folder to put back in the library")
        if folder is None:
            return jsonify(cancelled=True, back=[])
        try:
            back = app.config["LIBRARY"].put_back(folder)
        except LibraryWriteError as e:
            abort(400, str(e))
        except ValueError as e:
            abort(400, str(e) + ". Use Import photos to copy photos into the library.")
        return jsonify(back=back, folder=str(folder))

    @app.post("/api/app/library")
    def app_library():
        if shell().switch_library is None:
            abort(400, "the library folder is set when the dashboard is started")
        if imp.busy() or app.config["JOBS"].busy():
            abort(409, "wait for the running import or render to finish first")
        folder = folder_from(body(), "Choose the library folder")
        if folder is None:
            return jsonify(cancelled=True)
        settings.write(library=str(folder))
        shell().switch_library(folder)
        return jsonify(library=str(folder), restarting=True)

    return {"name": "Trellis Cam desktop app", "version": __version__, "scripts": ["/app/static/shell.js"]}
