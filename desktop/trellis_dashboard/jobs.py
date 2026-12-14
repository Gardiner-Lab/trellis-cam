"""Background render jobs: run ``python -m trellis_render`` in a subprocess (one job at a time)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import date, datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

import trellis_render
from trellis_render.cli import build_parser

from .library import Dataset, write_json_atomic

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
HOURS_RE = re.compile(r"^\d{1,2}:\d{2}-\d{1,2}:\d{2}$")
TRIGGERS_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}(,[a-z][a-z0-9_-]{0,31}){0,7}$")
PROGRESS_RE = re.compile(r"(analyse|render):\s*(\d+)/(\d+)")
SEGMENT_PROGRESS_RE = re.compile(r"segment:\s*(\d+)/(\d+)")
PROMPTS_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 _-]{0,39}(,\s*[A-Za-z][A-Za-z0-9 _-]{0,39}){0,7}$")
RENDER_PKG_PARENT = Path(trellis_render.__file__).resolve().parent.parent
REPO_ROOT = RENDER_PKG_PARENT.parent


class JobError(ValueError):
    pass


def _int(opts: dict, key: str, lo: int, hi: int, default=None) -> Optional[int]:
    v = opts.get(key, default)
    if v in (None, ""):
        return None
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise JobError(f"{key} must be an integer")
    if not lo <= v <= hi:
        raise JobError(f"{key} must be between {lo} and {hi}")
    return v


def _float(opts: dict, key: str, lo: float, hi: float) -> Optional[float]:
    v = opts.get(key)
    if v in (None, ""):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise JobError(f"{key} must be a number")
    if not lo <= v <= hi:
        raise JobError(f"{key} must be between {lo:g} and {hi:g}")
    return v


def build_render_args(opts: dict) -> Tuple[List[str], dict]:
    """Validate dashboard form options -> (trellis_render CLI options, normalised params)."""
    args: List[str] = []
    p: dict = {}
    fps = _float(opts, "fps", 0.1, 240)
    if fps is not None:
        args += ["--fps", f"{fps:g}"]
        p["fps"] = fps
    for key in ("start", "end"):
        v = opts.get(key)
        if v:
            try:
                date.fromisoformat(str(v))
            except ValueError:
                raise JobError(f"{key} must be YYYY-MM-DD")
            args += [f"--{key}", str(v)]
            p[key] = str(v)
    hours = (opts.get("hours") or "").strip()
    if hours:
        if not HOURS_RE.match(hours):
            raise JobError("hours must be HH:MM-HH:MM")
        args += ["--hours", hours]
        p["hours"] = hours
    every = _int(opts, "every", 1, 100000)
    if every and every > 1:
        args += ["--every", str(every)]
        p["every"] = every
    trig = opts.get("triggers")
    if isinstance(trig, (list, tuple)):
        trig = ",".join(str(t) for t in trig)
    trig = (trig or "").strip().lower()
    if trig:
        if not TRIGGERS_RE.match(trig):
            raise JobError("triggers must be a comma separated list, e.g. 'schedule'")
        args += ["--triggers", trig]
        p["triggers"] = trig
    mb = _float(opts, "min_brightness", 0, 255)
    if mb is not None:
        args += ["--min-brightness", f"{mb:g}"]
        p["min_brightness"] = mb
    defl = opts.get("deflicker") or "smooth"
    if defl not in ("smooth", "flat", "off"):
        raise JobError("deflicker must be smooth, flat or off")
    args += ["--deflicker", defl]
    p["deflicker"] = defl
    win = _int(opts, "deflicker_window", 1, 999)
    if win:
        args += ["--deflicker-window", str(win)]
        p["deflicker_window"] = win
    stab = opts.get("stabilize", True)
    stab = stab if isinstance(stab, bool) else str(stab).lower() in ("1", "true", "on", "yes")
    if not stab:
        args.append("--no-stabilize")
    p["stabilize"] = stab
    crop = opts.get("crop")
    if crop:
        if isinstance(crop, str):
            crop = crop.split(",")
        try:
            c = [int(round(float(v))) for v in crop]
        except (TypeError, ValueError):
            raise JobError("crop must be x,y,w,h")
        if len(c) != 4 or c[0] < 0 or c[1] < 0 or c[2] < 2 or c[3] < 2:
            raise JobError("crop must be x,y,w,h with w,h >= 2")
        args += ["--crop", ",".join(map(str, c))]
        p["crop"] = c
    size = str(opts.get("size") or "3840x2160").lower()
    m = re.match(r"^(\d{2,5})x(\d{2,5})$", size)
    if not m or int(m.group(1)) % 2 or int(m.group(2)) % 2 or int(m.group(1)) > 8192 or int(m.group(2)) > 8192:
        raise JobError("size must be even WxH, e.g. 3840x2160")
    args += ["--size", size]
    p["size"] = size
    codec = opts.get("codec") or "h264"
    if codec not in ("h264", "h265"):
        raise JobError("codec must be h264 or h265")
    args += ["--codec", codec]
    p["codec"] = codec
    crf = _int(opts, "crf", 0, 51)
    if crf is not None:
        args += ["--crf", str(crf)]
        p["crf"] = crf
    interp = _int(opts, "interpolate", 1, 8)
    if interp and interp > 1:
        args += ["--interpolate", str(interp)]
        p["interpolate"] = interp
    overlay = opts.get("overlay", False)
    overlay = overlay if isinstance(overlay, bool) else str(overlay).lower() in ("1", "true", "on", "yes")
    if overlay:
        args.append("--overlay")
    p["overlay"] = overlay
    build_parser().parse_args(["x"] + args)  # final sanity check against the real CLI (raises SystemExit)
    return args, p


def sam_python() -> Optional[Path]:
    """Interpreter of the separate SAM environment (.venv-sam at the repo root, or $TRELLIS_SAM_PYTHON)."""
    env = os.environ.get("TRELLIS_SAM_PYTHON")
    cands = [Path(env)] if env else []
    cands += [REPO_ROOT / ".venv-sam" / "Scripts" / "python.exe", REPO_ROOT / ".venv-sam" / "bin" / "python"]
    return next((c for c in cands if c.is_file()), None)


def build_segment_args(opts: dict) -> Tuple[List[str], dict]:
    """Validate dashboard options -> (trellis_segment CLI options, normalised params)."""
    backend = opts.get("backend") or "color"
    if backend not in ("color", "sam3"):
        raise JobError("backend must be color or sam3")
    args = ["--backend", backend]
    p: dict = {"backend": backend}
    if backend == "sam3":
        prompts = (opts.get("prompts") or "").strip()
        if prompts:
            if not PROMPTS_RE.match(prompts):
                raise JobError("prompts must be a comma separated list of words, e.g. 'seedling,plant'")
            args += ["--prompts", prompts]
            p["prompts"] = prompts
        score = _float(opts, "score", 0.05, 0.99)
        if score is not None:
            args += ["--score", f"{score:g}"]
            p["score"] = score
        dev = opts.get("device") or "auto"
        if dev not in ("auto", "cuda", "cpu"):
            raise JobError("device must be auto, cuda or cpu")
        args += ["--device", dev]
        p["device"] = dev
    for key in ("start", "end"):
        v = opts.get(key)
        if v:
            try:
                date.fromisoformat(str(v))
            except ValueError:
                raise JobError(f"{key} must be YYYY-MM-DD")
            args += [f"--{key}", str(v)]
            p[key] = str(v)
    every = _int(opts, "every", 1, 100000)
    if every and every > 1:
        args += ["--every", str(every)]
        p["every"] = every
    limit = _int(opts, "limit", 1, 1000000)
    if limit:
        args += ["--limit", str(limit)]
        p["limit"] = limit
    ov = _int(opts, "overlays", 0, 100000)
    if ov:
        args += ["--overlays", str(ov)]
        p["overlays"] = ov
    force = opts.get("force", False)
    force = force if isinstance(force, bool) else str(force).lower() in ("1", "true", "on", "yes")
    if force:
        args.append("--force")
    p["force"] = force
    return args, p


class Job:
    def __init__(self, ds: Dataset, name: str, argv: List[str], params: dict, out: Path,
                 kind: str = "render", python: Optional[str] = None):
        self.id = f"{int(time.time() * 1000):x}"
        self.kind = kind
        self.python = python or sys.executable
        self.ds = ds
        self.name = name
        self.argv = argv
        self.params = params
        self.out = out
        self.report = out.with_suffix(".csv")
        self.params_path = out.with_suffix(".json")
        self.status = "queued"
        self.phase = "starting"
        self.progress = 0.0
        self.log: deque = deque(maxlen=200)
        self.started = time.time()
        self.finished: Optional[float] = None
        self.rc: Optional[int] = None
        self.error: Optional[str] = None
        self.proc: Optional[subprocess.Popen] = None
        self.cancelled = False

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "dataset": self.ds.id, "dataset_name": self.ds.name, "name": self.name,
                "output": self.out.name, "status": self.status, "phase": self.phase,
                "progress": round(self.progress, 4), "log": list(self.log)[-40:], "rc": self.rc,
                "error": self.error, "params": self.params,
                "elapsed_s": round((self.finished or time.time()) - self.started, 1)}


class JobManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.current: Optional[Job] = None

    def busy(self) -> bool:
        return self.current is not None and self.current.status in ("queued", "running")

    def start(self, ds: Dataset, opts: dict) -> Job:
        name = (opts.get("name") or "").strip() or datetime.now().strftime("render_%Y%m%d_%H%M%S")
        if name.lower().endswith(".mp4"):
            name = name[:-4]
        if not NAME_RE.match(name):
            raise JobError("name may only contain letters, digits, '_', '-', '.' (max 80)")
        try:
            cli_args, params = build_render_args(opts)
        except SystemExit:
            raise JobError("invalid render options")
        out = ds.renders_dir / f"{name}.mp4"
        with self.lock:
            if self.busy():
                raise RuntimeError("a render job is already running")
            if out.exists() and not opts.get("overwrite"):
                raise FileExistsError(f"{out.name} already exists")
            ds.renders_dir.mkdir(parents=True, exist_ok=True)
            # run inside the dataset with relative paths: keeps the mp4 comment short and portable
            argv = [".", "-o", f"renders/{out.name}", "--report", f"renders/{out.stem}.csv"] + cli_args
            job = Job(ds, name, argv, params, out)
            self.current = job
        threading.Thread(target=self._run, args=(job,), name=f"render-{name}", daemon=True).start()
        return job

    def start_segment(self, ds: Dataset, opts: dict) -> Job:
        """Run ``python -m trellis_segment`` on the dataset (color: this interpreter; sam3: .venv-sam)."""
        cli_args, params = build_segment_args(opts)
        if params["backend"] == "sam3":
            py = sam_python()
            if py is None:
                raise JobError("the sam3 backend needs the .venv-sam environment (see trellis_segment/README.md)")
        else:
            py = Path(sys.executable)
        out = ds.root / "_analysis" / "segment" / "run.json"
        with self.lock:
            if self.busy():
                raise RuntimeError("a job is already running")
            job = Job(ds, "segment_" + params["backend"], ["."] + cli_args, params, out, kind="segment",
                      python=str(py))
            self.current = job
        threading.Thread(target=self._run, args=(job,), name="segment", daemon=True).start()
        return job

    def cancel(self) -> bool:
        job = self.current
        if not job or job.status not in ("queued", "running"):
            return False
        job.cancelled = True
        if job.proc and job.proc.poll() is None:
            job.proc.terminate()
        return True

    def _write_params(self, job: Job, status: str) -> None:
        rel_args = job.argv
        write_json_atomic(job.params_path, {
            "name": job.name, "output": job.out.name, "report": job.report.name, "status": status,
            "dataset": job.ds.name, "camera_id": job.ds.camera_id,
            "created": datetime.fromtimestamp(job.started, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "duration_s": round((job.finished or time.time()) - job.started, 1),
            "options": job.params, "command": "python -m trellis_render " + " ".join(rel_args),
            "cwd": "<dataset>",
            "trellis_render_version": trellis_render.__version__,
        })

    def _run(self, job: Job) -> None:
        job.status = "running"
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONPATH"] = str(RENDER_PKG_PARENT) + os.pathsep + env.get("PYTHONPATH", "")
        cmd = [job.python, "-u", "-m", "trellis_segment" if job.kind == "segment" else "trellis_render"] + job.argv
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            if job.kind == "render":
                self._write_params(job, "running")
            job.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        cwd=str(job.ds.root), env=env, creationflags=flags)
            buf = b""
            while True:
                chunk = job.proc.stdout.read1(4096) if hasattr(job.proc.stdout, "read1") else job.proc.stdout.read(256)
                if not chunk:
                    break
                buf += chunk
                parts = re.split(rb"[\r\n]", buf)
                buf = parts.pop()
                for raw in parts:
                    self._line(job, raw.decode("utf-8", "replace").strip())
            if buf:
                self._line(job, buf.decode("utf-8", "replace").strip())
            job.rc = job.proc.wait()
        except Exception as e:  # pragma: no cover - surfaced in the UI
            job.error = str(e)
            job.rc = -1
        job.finished = time.time()
        if job.cancelled:
            job.status = "cancelled"
        elif job.rc == 0 and (job.kind == "segment" or job.out.is_file()):
            job.status, job.progress, job.phase = "done", 1.0, "done"
        else:
            job.status = "failed"
            job.error = job.error or next((ln for ln in reversed(job.log) if "error" in ln.lower()),
                                          f"renderer exited with code {job.rc}")
        if job.kind == "segment":
            return  # trellis_segment keeps partial results (resumable) and writes its own run.json
        if job.status == "done":
            self._write_params(job, "done")
        else:
            for p in (job.out, job.params_path):
                try:
                    p.unlink()
                except OSError:
                    pass

    @staticmethod
    def _line(job: Job, line: str) -> None:
        if not line:
            return
        m = SEGMENT_PROGRESS_RE.search(line) if job.kind == "segment" else None
        if m:
            job.phase = "segment"
            job.progress = int(m.group(1)) / max(1, int(m.group(2)))
            if job.log and SEGMENT_PROGRESS_RE.search(job.log[-1] or ""):
                job.log[-1] = line
                return
            job.log.append(line)
            return
        m = PROGRESS_RE.search(line)
        if m:
            phase, i, n = m.group(1), int(m.group(2)), max(1, int(m.group(3)))
            job.phase = phase
            job.progress = 0.45 * i / n if phase == "analyse" else 0.45 + 0.52 * i / n
            if job.log and PROGRESS_RE.search(job.log[-1] or "") and job.log[-1].startswith(phase):
                job.log[-1] = line
                return
        elif line.startswith("finalising"):
            job.phase, job.progress = "encoding", max(job.progress, 0.97)
        job.log.append(line)
