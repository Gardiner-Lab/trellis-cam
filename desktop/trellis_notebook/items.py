"""What in a dataset can go to the notebook, and the entry each becomes.

Found by where the app and its add-ons write them:

    renders/<name>.mp4 (+ .json, .csv)                timelapses rendered here; the .json says how
    _analysis/tracks/videos/<name>.mp4 (+ .json)      timelapses of tracked leaves (models add-on)
    _analysis/stats/charts/<name>/                    an exported graph: figure, chart.R, its data
    _analysis/stats/<name>/run.json                   a statistics run: analysis.R, data, figures, results

An entry carries its files, each with a role the notebook understands (figure, video, data, code,
log, other); where the full data is (this dataset's folder, on this computer); and what made it (the
program, the command, the settings). A video goes as a preview, made here with the app's own
ffmpeg: H.264, which every browser plays, and small enough for the notebook. The full video stays
in the dataset, and the entry says where.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

MAX_FILES = 12                      # the notebook takes at most 12 files in one entry
MAX_FILE_BYTES = 20 * 1024 * 1024   # a data file larger than this stays with the data (the notebook allows 50 MB)
PREVIEW_BYTES = 24 * 1024 * 1024    # the notebook takes previews up to 25 MB
# Tried in order until the preview is small enough: (longest side, quality: higher is smaller).
PREVIEW_STEPS = [(1280, 26), (960, 30), (640, 34), (480, 38)]

FIGURES = (".png", ".jpg", ".jpeg")
CODE = (".r", ".py", ".sh", ".m", ".ipynb")
DATA = (".csv", ".tsv", ".txt", ".json", ".xlsx")
LOGS = ("log.txt", "sessioninfo.txt")


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(p: Path) -> Optional[dict]:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _role(p: Path) -> str:
    name, ext = p.name.lower(), p.suffix.lower()
    if name in LOGS:
        return "log"
    if name.startswith("readme"):
        return "other"
    if ext in FIGURES:
        return "figure"
    if ext in CODE:
        return "code"
    if ext in DATA:
        return "data"
    return "other"


def find(root: Path) -> List[dict]:
    """Everything in this dataset that can be sent, newest first: {id, kind, title, made, size}."""
    root = Path(root)
    out: List[dict] = []
    for folder, kind in ((root / "renders", "video"), (root / "_analysis" / "tracks" / "videos", "video")):
        if folder.is_dir():
            for p in folder.glob("*.mp4"):
                if p.name.startswith("."):
                    continue
                out.append({"id": p.relative_to(root).as_posix(), "kind": kind, "title": p.stem,
                            "made": _iso(p.stat().st_mtime), "size": p.stat().st_size,
                            "has_settings": p.with_suffix(".json").is_file()})
    charts = root / "_analysis" / "stats" / "charts"
    if charts.is_dir():
        for d in charts.iterdir():
            if d.is_dir() and any((d / n).is_file() for n in ("chart.R", "figure.png", "chart_data.csv")):
                out.append({"id": d.relative_to(root).as_posix(), "kind": "graph", "title": d.name,
                            "made": _iso(d.stat().st_mtime), "size": None,
                            "has_figure": (d / "figure.png").is_file()})
    stats = root / "_analysis" / "stats"
    if stats.is_dir():
        for d in stats.iterdir():
            if d.is_dir() and d.name != "charts" and (d / "run.json").is_file():
                run = _read_json(d / "run.json") or {}
                out.append({"id": d.relative_to(root).as_posix(), "kind": "statistics",
                            "title": str(run.get("label") or d.name), "made": run.get("made_utc") or _iso(d.stat().st_mtime),
                            "size": None, "has_figure": (d / "figure.png").is_file()})
    out.sort(key=lambda i: i["made"] or "", reverse=True)
    return out


def resolve(root: Path, item_id: str) -> Tuple[Path, str]:
    """The file or folder an item id names, inside the dataset, and its kind; ValueError otherwise."""
    root = Path(root).resolve()
    found = next((i for i in find(root) if i["id"] == item_id), None)
    if found is None:
        raise ValueError("That is not something in this dataset that can be sent")
    path = (root / item_id).resolve()
    if root not in path.parents:
        raise ValueError("That is not something in this dataset that can be sent")
    return path, found["kind"]


def make_preview(src: Path, ffmpeg: str, limit: int = PREVIEW_BYTES) -> bytes:
    """A small H.264 MP4 of a video, for the notebook: smaller steps until it fits under ``limit``."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "preview.mp4"
        for side, crf in PREVIEW_STEPS:
            scale = f"scale='if(gt(iw,ih),min({side},iw),-2)':'if(gt(iw,ih),-2,min({side},ih))'"
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-vf", scale,
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p",
                   "-an", "-movflags", "+faststart", str(out)]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            done = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=900,
                                  creationflags=flags)
            if done.returncode != 0:
                raise RuntimeError(f"ffmpeg could not make a preview: {done.stderr.strip()[-300:]}")
            if out.stat().st_size <= limit:
                return out.read_bytes()
        raise RuntimeError("The video is too long for a preview the notebook takes, even small: "
                           "render a shorter one (fewer frames, or a higher speed) and send that")


def _files_of(folder: Path) -> List[Tuple[Path, str]]:
    """A folder's files with their roles: one figure (PNG first), code, data, logs; at most MAX_FILES."""
    files = sorted((p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")), key=lambda p: p.name)
    figures = [p for p in files if _role(p) == "figure"]
    figure = next((p for p in figures if p.name.lower() == "figure.png"), figures[0] if figures else None)
    chosen: List[Tuple[Path, str]] = [(figure, "figure")] if figure else []
    for role in ("code", "data", "log"):
        chosen += [(p, role) for p in files if _role(p) == role and p.stat().st_size <= MAX_FILE_BYTES]
    return chosen[:MAX_FILES]


def build(ds_root: Path, ds_name: str, item_id: str, *, title: str, summary: str, target: dict,
          computer: str, app_version: str, ffmpeg: Optional[str] = None) -> Tuple[dict, List[Tuple[str, bytes]]]:
    """The entry for one item, and its files as (name, bytes)."""
    path, kind = resolve(ds_root, item_id)
    root = Path(ds_root).resolve()
    data_loc = {"computer": computer, "path": str(root), "dataset": ds_name}
    files: List[Tuple[str, bytes]] = []
    roles: List[dict] = []
    made_with: Dict = {"program": f"Trellis Cam {app_version}".strip()}

    if kind == "video":
        if ffmpeg is None:
            from trellis_render.encode import ffmpeg_exe
            ffmpeg = ffmpeg_exe()
        preview_name = f"{path.stem}_preview.mp4"
        files.append((preview_name, make_preview(path, ffmpeg)))
        roles.append({"name": preview_name, "role": "video",
                      "caption": f"Preview. The full video is {path.relative_to(root).as_posix()} in the dataset."})
        params = _read_json(path.with_suffix(".json"))
        if params:
            if params.get("command"):
                made_with["command"] = str(params["command"])
            made_with["parameters"] = params.get("options") or params
            if params.get("created"):
                made_with["made_at"] = params["created"]
            if params.get("trellis_render_version"):
                made_with["program"] += f", trellis_render {params['trellis_render_version']}"
            files.append((path.with_suffix(".json").name, path.with_suffix(".json").read_bytes()))
            roles.append({"name": path.with_suffix(".json").name, "role": "other"})
        report = path.with_suffix(".csv")
        if report.is_file() and report.stat().st_size <= MAX_FILE_BYTES:
            files.append((report.name, report.read_bytes()))
            roles.append({"name": report.name, "role": "data", "caption": "What happened to each frame"})
        made_with.setdefault("made_at", _iso(path.stat().st_mtime))
        made_with.setdefault("parameters", {})
        made_with["parameters"] = dict(made_with["parameters"], full_video=path.relative_to(root).as_posix())
    else:
        for p, role in _files_of(path):
            files.append((p.name, p.read_bytes()))
            roles.append({"name": p.name, "role": role})
        script = next((p.name for p, role in _files_of(path) if role == "code" and p.suffix.lower() == ".r"), None)
        if script:
            made_with["program"] += ", R"
            made_with["command"] = f"Rscript {script}   (in {path.relative_to(root).as_posix()})"
        run = _read_json(path / "run.json")
        if run:
            made_with["parameters"] = run
            if run.get("made_utc"):
                made_with["made_at"] = run["made_utc"]
        made_with.setdefault("made_at", _iso(path.stat().st_mtime))
        made_with["parameters"] = dict(made_with.get("parameters") or {}, folder=path.relative_to(root).as_posix())

    entry = {"title": title.strip()[:200] or path.stem, "summary": summary.strip()[:2000],
             "target": target or {}, "data": data_loc, "made_with": made_with, "files": roles}
    return entry, files
