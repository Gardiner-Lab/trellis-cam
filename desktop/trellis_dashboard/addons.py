"""Add-ons: optional extra pages and API routes for the dashboard, kept outside this package.

An add-on is an importable Python module with a ``register(app)`` function. It may add routes to
the Flask app and may return a description of what it adds to the page::

    def register(app):
        ...                                   # app.get("/myaddon/")(...), app.post("/api/...")(...)
        return {"name": "My add-on", "version": "1.0",
                "nav": [{"label": "Leaves", "href": "/myaddon/", "title": "Count leaves"}],
                "scripts": ["/myaddon/static/addon.js"]}   # loaded by the main page, same origin only

A script of an add-on, loaded by the main page, can add to it through ``window.TrellisDashboard``:
``addDatasetTab({id, label, title, render(body, dataset)})`` adds a tab to every dataset, and
``addCardNote(fn)`` adds a line to a dataset's card in the library (``fn(dataset)`` returns the text).

Which add-ons are loaded is decided by whoever starts the dashboard: ``create_app(..., addons=[...])``
and the ``TRELLIS_ADDONS`` environment variable (module names separated by commas). Nothing is
loaded by default, and nothing is ever downloaded. An add-on that fails to load is reported in
``GET /api/addons`` and the dashboard carries on without it.
"""
from __future__ import annotations

import importlib
import os
import re
from typing import Iterable, List, Optional

from flask import Flask, jsonify

ENV = "TRELLIS_ADDONS"
_MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_LOCAL_URL_RE = re.compile(r"^/(?!/)[A-Za-z0-9_./-]*$")  # same-origin paths only: never another site (no //host)


def wanted(extra: Optional[Iterable[str]] = None) -> List[str]:
    """Module names from ``extra`` and $TRELLIS_ADDONS, in order, without repeats."""
    names = list(extra or []) + [n.strip() for n in os.environ.get(ENV, "").split(",")]
    out: List[str] = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out


def _clean(name: str, info) -> dict:
    info = info if isinstance(info, dict) else {}
    nav = [{"label": str(n.get("label", ""))[:40], "href": n["href"], "title": str(n.get("title", ""))[:200]}
           for n in info.get("nav") or []
           if isinstance(n, dict) and isinstance(n.get("href"), str) and _LOCAL_URL_RE.match(n["href"])]
    scripts = [s for s in info.get("scripts") or [] if isinstance(s, str) and _LOCAL_URL_RE.match(s)]
    return {"module": name, "name": str(info.get("name") or name)[:80], "version": str(info.get("version") or "")[:40],
            "nav": nav, "scripts": scripts, "error": None}


def load(app: Flask, names: Optional[Iterable[str]] = None) -> List[dict]:
    """Import and register each add-on; add ``GET /api/addons``. Returns what was loaded."""
    loaded: List[dict] = []
    for name in wanted(names):
        if not _MODULE_RE.match(name):
            loaded.append({"module": name, "name": name, "version": "", "nav": [], "scripts": [],
                           "error": "not a module name"})
            continue
        try:
            module = importlib.import_module(name)
            loaded.append(_clean(name, module.register(app)))
        except Exception as e:  # noqa: BLE001 - a broken add-on must not take the dashboard down
            loaded.append({"module": name, "name": name, "version": "", "nav": [], "scripts": [],
                           "error": f"{type(e).__name__}: {e}"})
    app.config["ADDONS"] = loaded

    @app.get("/api/addons")
    def api_addons():
        return jsonify(addons=loaded)

    return loaded
