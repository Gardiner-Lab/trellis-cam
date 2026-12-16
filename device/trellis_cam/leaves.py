"""Leaf check: show which pots' leaf results a person should look at.

The leaf model (desktop/trellis_leaves) outlines every leaf on the per-pot crops. This module does
not run a model; it reads a results file and decides which pots look unreliable, so the web page
can show them with the outlines drawn on the crop. Standard library only.

Results file: ``<medium dir>/leaves/leaves.json`` on any storage medium (the newest one is used),
written by desktop/trellis_leaves/to_device.py or uploaded on the camera page:

    {"version": 1, "model": "...", "created_utc": "...",
     "crops": [{"pot": "A1", "stem": "<photo stem>", "group": "<experiment>", "time": "<sortable>",
                "leaves": [{"points": [x, y, ...], "score": 0.97}]}]}

``points`` are fractions of the crop (0-1), so they fit the crop at any size. The crop itself is
the per-pot crop the camera already saves: ``<medium dir>/pots/<pot>/<stem>.jpg``.

Rules per crop (the same as desktop/trellis_leaves/flag.py; tests keep the two in step):
  no_plant     no leaf found
  few_leaves   at least FEW fewer leaves than the median of the tray in the same photo
  tiny_plant   leaf area below TINY of the crop
  count_drop   fewer leaves than the median of the pot's previous three photos
  count_spike  more leaves than both the previous and the next photo of the pot
A pot is flagged when at least POT_SHARE of its crops carry a flag. The model's own confidence is
not used: on tiny seedlings it is confidently wrong.

A person's verdict per pot ("ok" / "wrong") is kept in ``<data_dir>/leaves/review.json`` and
belongs to one results file (its created_utc); new results start with a clean sheet.
"""
from __future__ import annotations

import json
import logging
import os
import re
import statistics
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("trellis_cam.leaves")

LEAVES_DIR = "leaves"
RESULTS_NAME = "leaves.json"
REVIEW_NAME = "review.json"
CROPS_DIR = "pots"  # as in pots.py
POT_ID_RE = re.compile(r"^[A-Z]{1,3}[0-9]{1,3}$")
STEM_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
FEW, TINY, POT_SHARE = 2, 0.0015, 0.5
MAX_IMPORT_BYTES = 30 * 1024 * 1024
MAX_LEAVES_PER_CROP = 200
EXAMPLES_PER_POT = 3
REASON_TEXT = {
    "no_plant": "no leaf found",
    "few_leaves": "fewer leaves than the rest of the tray",
    "tiny_plant": "plant too small to resolve",
    "count_drop": "leaf count drops between photos",
    "count_spike": "leaf count jumps for one photo",
}


def polygon_area(pts) -> float:
    xs, ys = pts[0::2], pts[1::2]
    return abs(sum(xs[i] * ys[i - 1] - xs[i - 1] * ys[i] for i in range(len(xs)))) / 2


def validate(doc) -> dict:
    """The results document, checked and trimmed to the known fields; ValueError says what is wrong."""
    if not isinstance(doc, dict) or not isinstance(doc.get("crops"), list):
        raise ValueError('expected {"crops": [...]}')
    crops, seen = [], set()
    for i, c in enumerate(doc["crops"]):
        if not isinstance(c, dict):
            raise ValueError(f"crops[{i}] is not an object")
        pot, stem = str(c.get("pot", "")), str(c.get("stem", ""))
        if not POT_ID_RE.match(pot):
            raise ValueError(f"crops[{i}]: pot id {pot!r} is not like A1 or P12")
        if not STEM_RE.match(stem) or ".." in stem:
            raise ValueError(f"crops[{i}]: bad photo name {stem!r}")
        if (pot, stem) in seen:
            raise ValueError(f"crops[{i}]: {pot}/{stem} is listed twice")
        seen.add((pot, stem))
        leaves = c.get("leaves")
        if not isinstance(leaves, list) or len(leaves) > MAX_LEAVES_PER_CROP:
            raise ValueError(f"crops[{i}]: leaves must be a list of at most {MAX_LEAVES_PER_CROP}")
        out = []
        for lf in leaves:
            pts = lf.get("points") if isinstance(lf, dict) else None
            if (not isinstance(pts, list) or len(pts) < 6 or len(pts) % 2 or len(pts) > 2000
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and -0.01 <= v <= 1.01 for v in pts)):
                raise ValueError(f"crops[{i}]: leaf points must be x, y pairs as fractions of the crop (0-1)")
            score = lf.get("score")
            out.append({"points": [round(float(v), 4) for v in pts],
                        "score": round(float(score), 3) if isinstance(score, (int, float)) else None})
        crops.append({"pot": pot, "stem": stem, "group": str(c.get("group", ""))[:80],
                      "time": str(c.get("time", stem))[:80], "leaves": out})
    return {"version": 1, "model": str(doc.get("model", ""))[:120],
            "created_utc": str(doc.get("created_utc", ""))[:40], "crops": crops}


def flag_crops(crops: list, few: int = FEW, tiny: float = TINY) -> list:
    """One row per crop: pot, stem, group, time, leaves (count), area_frac, reasons (list)."""
    rows = [{"pot": c["pot"], "stem": c["stem"], "group": c.get("group", ""), "time": c.get("time", c["stem"]),
             "leaves": len(c["leaves"]),
             "area_frac": round(sum(polygon_area(lf["points"]) for lf in c["leaves"]), 5), "reasons": []}
            for c in crops]
    by_photo, by_pot = defaultdict(list), defaultdict(list)
    for r in rows:
        by_photo[(r["group"], r["time"])].append(r)
        by_pot[(r["group"], r["pot"])].append(r)
    for group in by_photo.values():
        typical = statistics.median(r["leaves"] for r in group)
        for r in group:
            if r["leaves"] == 0:
                r["reasons"].append("no_plant")
            else:
                if r["leaves"] <= typical - few:
                    r["reasons"].append("few_leaves")
                if r["area_frac"] < tiny:
                    r["reasons"].append("tiny_plant")
    for group in by_pot.values():
        group.sort(key=lambda r: r["time"])
        n = [r["leaves"] for r in group]
        for i, r in enumerate(group):
            if i >= 1 and n[i] < statistics.median(n[max(0, i - 3):i]):
                r["reasons"].append("count_drop")
            if 0 < i < len(n) - 1 and n[i] > n[i - 1] and n[i] > n[i + 1]:
                r["reasons"].append("count_spike")
    return rows


def flag_pots(rows: list, share: float = POT_SHARE) -> list:
    """One row per pot (all groups together), flagged pots first, most flagged crops first."""
    by_pot = defaultdict(list)
    for r in rows:
        by_pot[r["pot"]].append(r)
    out = []
    for pot, g in by_pot.items():
        flagged = [r for r in g if r["reasons"]]
        kinds = defaultdict(int)
        for r in flagged:
            for k in r["reasons"]:
                kinds[k] += 1
        out.append({"pot": pot, "crops": len(g), "flagged_crops": len(flagged),
                    "flagged": len(flagged) >= share * len(g) and bool(flagged),
                    "median_leaves": statistics.median(r["leaves"] for r in g),
                    "reasons": [k for k, _ in sorted(kinds.items(), key=lambda kv: -kv[1])]})
    out.sort(key=lambda p: (not p["flagged"], -p["flagged_crops"] / max(p["crops"], 1), p["pot"]))
    return out


def _spread(items: list, n: int) -> list:
    if len(items) <= n:
        return items
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)] if n > 1 else items[:1]


class LeafCheck:
    """Reads the newest results file from the storage media and keeps the review verdicts."""

    def __init__(self, roots, data_dir):
        self._roots, self._data_dir = roots, data_dir  # callables: [(medium, Path)], Path
        self._lock = threading.Lock()
        self._cache = (None, None, None)  # (path, mtime, doc)

    def _dirs(self) -> list:
        dirs = []
        try:
            dirs = [Path(root) for _m, root in (self._roots() or [])]
        except Exception:  # pragma: no cover
            log.exception("storage roots failed")
        sd = Path(self._data_dir())
        return dirs + ([sd] if sd not in dirs else [])

    def results(self):
        """The newest valid results document, or None."""
        best = None
        for d in self._dirs():
            p = d / LEAVES_DIR / RESULTS_NAME
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if best is None or m > best[1]:
                best = (p, m)
        if best is None:
            return None
        with self._lock:
            if self._cache[:2] == best:
                return self._cache[2]
            try:
                doc = validate(json.loads(best[0].read_text()))
            except (OSError, ValueError) as e:
                log.warning("leaf results %s are not usable: %s", best[0], e)
                doc = None
            self._cache = (best[0], best[1], doc)
            return doc

    def crop_path(self, pot: str, stem: str):
        if not POT_ID_RE.match(pot) or not STEM_RE.match(stem) or ".." in stem:
            return None
        for d in self._dirs():
            p = d / CROPS_DIR / pot / f"{stem}.jpg"
            if p.is_file():
                return p
        return None

    def _review_path(self) -> Path:
        return Path(self._data_dir()) / LEAVES_DIR / REVIEW_NAME

    def reviews(self, doc) -> dict:
        try:
            rv = json.loads(self._review_path().read_text())
        except (OSError, ValueError):
            return {}
        if not isinstance(rv, dict) or rv.get("results") != doc.get("created_utc"):
            return {}
        return {k: v for k, v in (rv.get("pots") or {}).items() if isinstance(v, dict)}

    def set_review(self, pot: str, status):
        doc = self.results()
        if doc is None:
            raise ValueError("there are no leaf results")
        if pot not in {c["pot"] for c in doc["crops"]}:
            raise ValueError(f"pot {pot!r} is not in the leaf results")
        if status not in ("ok", "wrong", None):
            raise ValueError('status must be "ok", "wrong" or null')
        with self._lock:
            pots = self.reviews(doc)
            if status is None:
                pots.pop(pot, None)
            else:
                pots[pot] = {"status": status, "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            self._write(self._review_path(), {"results": doc.get("created_utc"), "pots": pots})
        return pots.get(pot)

    def save_results(self, doc: dict) -> dict:
        doc = validate(doc)
        if not doc["created_utc"]:
            doc["created_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock:
            self._write(Path(self._data_dir()) / LEAVES_DIR / RESULTS_NAME, doc)
            self._cache = (None, None, None)
        return doc

    @staticmethod
    def _write(path: Path, obj) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(json.dumps(obj))
        os.replace(tmp, path)

    def status(self) -> dict:
        doc = self.results()
        if doc is None:
            return {"available": False}
        rows = flag_crops(doc["crops"])
        pots = flag_pots(rows)
        rv = self.reviews(doc)
        leaves = {(c["pot"], c["stem"]): c["leaves"] for c in doc["crops"]}
        by_pot = defaultdict(list)
        for r in rows:
            by_pot[r["pot"]].append(r)
        for p in pots:
            p["review"] = rv.get(p["pot"])
            p["reason_text"] = [REASON_TEXT.get(k, k) for k in p["reasons"]]
            p["examples"] = []
            if p["flagged"]:
                cand = sorted((r for r in by_pot[p["pot"]] if r["reasons"]), key=lambda r: (r["group"], r["time"]))
                for r in _spread(cand, EXAMPLES_PER_POT):
                    p["examples"].append({
                        "stem": r["stem"], "leaves": r["leaves"], "reasons": [REASON_TEXT.get(k, k) for k in r["reasons"]],
                        "has_crop": self.crop_path(r["pot"], r["stem"]) is not None,
                        "url": f"/leaves/crop/{r['pot']}/{r['stem']}.jpg",
                        "outlines": [lf["points"] for lf in leaves[(r["pot"], r["stem"])]]})
        flagged = [p for p in pots if p["flagged"]]
        return {"available": True, "model": doc["model"], "created_utc": doc["created_utc"],
                "crops": len(rows), "pots": pots, "n_pots": len(pots), "n_flagged": len(flagged),
                "n_unchecked": sum(1 for p in flagged if not p["review"])}


def make_blueprint(service):
    """GET /api/leaves (flags + examples), POST /api/leaves/review ({pot, status}),
    POST /api/leaves/import (a results file), GET /leaves/crop/<pot>/<stem>.jpg, GET /leaves.js."""
    from flask import Blueprint, abort, jsonify, request, send_from_directory

    bp = Blueprint("leaves", __name__)
    static_dir = Path(__file__).resolve().parent / "static"

    def check():
        return getattr(service, "leaves", None)

    def reply(payload, status=200):
        resp = jsonify(payload)
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @bp.get("/api/leaves")
    def leaves_status():
        lc = check()
        if lc is None:
            return reply({"ok": False, "error": "leaf check is not available in this build"}, 404)
        return reply(dict(lc.status(), ok=True))

    @bp.post("/api/leaves/review")
    def leaves_review():
        lc = check()
        if lc is None:
            return reply({"ok": False, "error": "leaf check is not available in this build"}, 404)
        body = request.get_json(silent=True) or {}
        try:
            rv = lc.set_review(str(body.get("pot", "")), body.get("status"))
        except ValueError as e:
            return reply({"ok": False, "error": str(e)}, 400)
        return reply({"ok": True, "pot": body.get("pot"), "review": rv})

    @bp.post("/api/leaves/import")
    def leaves_import():
        lc = check()
        if lc is None:
            return reply({"ok": False, "error": "leaf check is not available in this build"}, 404)
        if (request.content_length or 0) > MAX_IMPORT_BYTES:
            return reply({"ok": False, "error": "the file is larger than 30 MB"}, 413)
        try:
            doc = lc.save_results(json.loads(request.get_data(cache=False)))
        except ValueError as e:
            return reply({"ok": False, "error": f"not a leaf results file: {e}"}, 400)
        return reply({"ok": True, "crops": len(doc["crops"]), "created_utc": doc["created_utc"]})

    @bp.get("/leaves/crop/<pot>/<name>")
    def leaves_crop(pot, name):
        lc = check()
        if lc is None or not name.endswith(".jpg"):
            abort(404)
        p = lc.crop_path(pot, name[:-4])
        if p is None:
            abort(404)
        return send_from_directory(p.parent, p.name, mimetype="image/jpeg", max_age=3600)

    @bp.get("/leaves.js")
    def leaves_js():
        resp = send_from_directory(static_dir, "leaves.js", mimetype="application/javascript", max_age=0)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    return bp
