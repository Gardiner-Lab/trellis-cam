"""Timelapse video on the Pi: one full-frame MP4 for the whole experiment, built by ffmpeg.

Optional and off by default (``timelapse.enabled``); the desktop renderer (desktop/trellis_render)
is still the tool for stabilised, deflickered 4K research videos. This is a quick look at the
experiment that you can play or download from the camera page without a PC.

Layout (on the SD card's ``data_dir``, independent of which medium holds the photos)::

    <data_dir>/timelapse/<experiment>/full.mp4              whole experiment, full frame
    <data_dir>/timelapse/<experiment>/segments/YYYY-MM-DD.mp4   one per local day
    <data_dir>/timelapse/<experiment>/manifest.json         what each segment / video was made from

``<experiment>`` = the local start date (experiment.start_utc, else setup_utc) plus the experiment
name (e.g. ``2026-12-01_drought-trial``); ``all`` when neither is set (then every photo is used).

How it is built (cheap and incremental, sized for a Pi 5 with 1 GB RAM):

* Frames come from EVERY storage medium (all mounted USB sticks + the SD card; ``YYYY-MM-DD/`` day
  folders and flat ``<dir>/<camera_id>_YYYYMMDDTHHMMSSZ.jpg`` files), in timestamp order (parsed
  from the file name), grouped by LOCAL day, from the experiment's start day to today. A photo
  present on two media (mid-move) counts once. Photos whose sidecar says the scene was dark
  (schedule.skip_dark thresholds) are left out.
* Each day is encoded once as a segment with fixed settings (same size, fps, yuv420p, x264 high
  profile, GOP = 2 s, no scene-cut keyframes), so segments can be joined without re-encoding. A
  segment is re-encoded only when its frame list (names + sizes) or the settings change.
* The experiment video is the segments joined with ffmpeg's concat demuxer and ``-c copy``.
* Every output is written to a ``.part`` file and renamed, so a half-written video never replaces
  a good one. ffmpeg runs as ``nice -n 19`` (and ``ionice -c 3`` when available) with 2 threads,
  reads the frames as an image2 sequence (a temporary folder of numbered symlinks: no frames are
  buffered in Python) and decodes the 12 MP JPEGs at reduced size (the JPEG decoder's ``lowres``:
  1/2 or 1/4 scale straight from the DCT), which cuts decoding time and memory ~4x.
* A build is cancelled (ffmpeg is stopped) when the USB stick is ejected or the service stops, so
  it never keeps a stick busy; the next run picks up where it stopped.

When: nightly at ``timelapse.schedule`` (local HH:MM; one background thread in the capture service)
when ``timelapse.enabled``, and on demand (POST /api/timelapse/build, "Build video now" in the
gallery). Captures never wait for it. The Pi 5 has no H.264 hardware encoder: libx264 in software.

Python 3.9 compatible; stdlib only at import time.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

CONFIG_DEFAULTS = {
    "enabled": False,
    "fps": 24,
    "full_height": 1080,  # 240-2160; 1080 recommended on a 1 GB Pi 5 (2160 is ~4x slower)
    "schedule": "02:30",  # local time of the nightly run; null = on demand only
}
FULL_HEIGHTS = (720, 1080, 1440, 2160)  # offered in the web UI (any even 240-2160 is accepted)
ENCODER_VERSION = 1  # bump when the encoder settings below change: every segment is re-encoded
CRF = 23
PRESET = "veryfast"
THREADS = 2
SEGMENT_TIMEOUT_S = 3 * 3600
FFMPEG_ENV = "TRELLIS_FFMPEG"  # optional path of the ffmpeg binary (default: ffmpeg on PATH)
TL_DIR = "timelapse"
STATE_NAME = ".timelapse_state.json"  # in the config folder: date of the last nightly run
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*_(\d{8}T\d{6}Z)(?:_\d+)?$")
HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
EXP_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


class Cancelled(RuntimeError):
    """The build was cancelled (USB eject, service stop)."""


# --------------------------------------------------------------------------- config


def validate_config(t) -> dict:
    if t is None:
        t = {}
    if not isinstance(t, dict):
        raise ValueError("timelapse must be a mapping like {enabled: false, fps: 24}")
    unknown = set(t) - set(CONFIG_DEFAULTS)
    if unknown:
        raise ValueError(f"timelapse: unknown key(s) {', '.join(sorted(unknown))}")
    out = dict(CONFIG_DEFAULTS, **t)
    if not isinstance(out["enabled"], bool):
        raise ValueError("timelapse.enabled must be true or false")
    for key, lo, hi in (("fps", 1, 60), ("full_height", 240, 2160)):
        v = out[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v) or not lo <= v <= hi:
            raise ValueError(f"timelapse.{key} must be a whole number from {lo} to {hi}; got {v!r}")
        out[key] = int(v)
    if out["full_height"] % 2:
        raise ValueError("timelapse.full_height must be even (H.264 with yuv420p)")
    sch = out["schedule"]
    if sch in (None, "", False):
        out["schedule"] = None
    elif not isinstance(sch, str) or not HHMM_RE.match(sch.strip()):
        raise ValueError(f"timelapse.schedule must be a local time HH:MM or null; got {sch!r}")
    else:
        h, m = HHMM_RE.match(sch.strip()).groups()
        out["schedule"] = f"{int(h):02d}:{m}"
    return out


# --------------------------------------------------------------------------- frames


def stem_utc(stem: str):
    """UTC unix time from a photo stem (<camera_id>_YYYYMMDDTHHMMSSZ[_n]); None if not a photo."""
    m = STEM_RE.match(stem)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def local_day(ts: float) -> str:
    """Local date (system time zone, like the day-folder names) of a unix time."""
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d")


def _scan_jpgs(folder: Path):
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name.endswith(".jpg") and not e.name.startswith(".") and e.is_file():
                    yield e
    except OSError:
        return


def collect_frames(roots) -> dict:
    """{local day: [(ts, stem, Path, size)]} of every photo on every medium (YYYY-MM-DD/ day folders
    and flat files), timestamp order; a stem found on several media is used once (first root)."""
    seen, out = set(), {}
    for _medium, root in roots:
        root = Path(root)
        folders = [root]
        try:
            folders += sorted(Path(e.path) for e in os.scandir(root) if e.is_dir() and DAY_RE.match(e.name))
        except OSError:
            continue
        for folder in folders:
            for e in _scan_jpgs(folder):
                stem = e.name[:-4]
                ts = stem_utc(stem)
                if ts is None or stem in seen:
                    continue
                seen.add(stem)
                try:
                    size = e.stat().st_size
                except OSError:
                    continue
                out.setdefault(local_day(ts), []).append((ts, stem, Path(e.path), size))
    for v in out.values():
        v.sort(key=lambda t: (t[0], t[1]))
    return out


def is_dark(photo: Path, skip_cfg) -> bool:
    """True if the photo's sidecar says the frame is dark by the schedule.skip_dark thresholds."""
    if not skip_cfg or not skip_cfg.get("enabled"):
        return False
    try:
        with open(photo.with_suffix(".json"), "r", encoding="utf-8") as f:
            md = (json.load(f) or {}).get("metadata") or {}
    except (OSError, ValueError, AttributeError):
        return False
    b, lux = md.get("MeanBrightness"), md.get("Lux")
    if isinstance(b, (int, float)) and b < float(skip_cfg.get("min_brightness", 0)):
        return True
    return isinstance(lux, (int, float)) and lux < float(skip_cfg.get("min_lux", 0))


def experiment_key(cfg: dict) -> tuple:
    """(folder name, first local day or None) of the current experiment."""
    exp = cfg.get("experiment") or {}
    start = None
    for k in ("start_utc", "setup_utc"):
        v = exp.get(k)
        if isinstance(v, str) and v:
            try:
                start = datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
                break
            except ValueError:
                continue
    if start is None:
        return "all", None
    day = local_day(start)
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", str(exp.get("name") or "")).strip("-._")[:60]
    key = f"{day}_{slug}" if slug else day
    return (key if EXP_KEY_RE.match(key) else day), day


def frames_signature(frames, settings: dict) -> str:
    """Names + sizes (not mtimes or media: moving a photo SD -> USB does not re-encode)."""
    h = hashlib.sha1(json.dumps(settings, sort_keys=True).encode())
    for _ts, stem, _p, size in frames:
        h.update(f"{stem}:{size};".encode())
    return h.hexdigest()


def files_signature(paths) -> str:
    h = hashlib.sha1()
    for p in paths:
        try:
            st = Path(p).stat()
            h.update(f"{Path(p).name}:{st.st_size}:{st.st_mtime_ns};".encode())
        except OSError:
            h.update(f"{Path(p).name}:missing;".encode())
    return h.hexdigest()


# --------------------------------------------------------------------------- ffmpeg


def ffmpeg_path():
    env = os.environ.get(FFMPEG_ENV)
    if env and Path(env).is_file():
        return env
    return shutil.which("ffmpeg")


def _nice() -> list:
    """Lowest CPU priority, and idle I/O class so captures always get the SD card / stick first."""
    out = ["nice", "-n", "19"] if shutil.which("nice") else []
    if shutil.which("ionice"):
        out += ["ionice", "-c", "3"]
    return out


def full_size(cfg: dict, height: int) -> tuple:
    """Output (w, h) of the full-frame video: height from the config, width from the camera's
    aspect ratio, both even. Fixed for the whole experiment, so segments join without re-encoding."""
    w0, h0 = (cfg.get("camera") or {}).get("resolution") or (4608, 2592)
    w = int(round(height * float(w0) / float(h0) / 2.0)) * 2
    return max(2, w), int(height)


def lowres_factor(cfg: dict, height: int) -> int:
    """JPEG decode scale (ffmpeg mjpeg ``-lowres``: 0 = full, 1 = 1/2, 2 = 1/4, 3 = 1/8): the
    smallest decode that is still at least the output height. 12 MP (2592 rows) -> 1080p: 1."""
    _w0, h0 = (cfg.get("camera") or {}).get("resolution") or (4608, 2592)
    k = 0
    while k < 3 and float(h0) / (2 ** (k + 1)) >= height:
        k += 1
    return k


def encode_settings(fps: int, size: tuple, lowres: int = 0) -> dict:
    return {"v": ENCODER_VERSION, "fps": int(fps), "size": [int(size[0]), int(size[1])], "crf": CRF,
            "preset": PRESET, "pix_fmt": "yuv420p", "profile": "high", "gop": 2 * int(fps),
            "lowres": int(lowres)}


def encode_cmd(ffmpeg: str, seq_pattern: str, out: str, settings: dict) -> list:
    """ffmpeg command for one segment from an image2 sequence (<dir>/%06d.jpg)."""
    fps, (w, h), gop = settings["fps"], settings["size"], settings["gop"]
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p")
    dec = ["-threads", str(THREADS)]  # decoder threads: frames in flight = memory
    if settings.get("lowres"):
        dec += ["-lowres", str(settings["lowres"])]
    return _nice() + [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        *dec, "-f", "image2", "-framerate", str(fps), "-start_number", "0", "-i", seq_pattern,
        "-vf", vf, "-r", str(fps),
        "-c:v", "libx264", "-preset", settings["preset"], "-crf", str(settings["crf"]),
        "-profile:v", settings["profile"], "-pix_fmt", settings["pix_fmt"],
        "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
        "-threads", str(THREADS), "-video_track_timescale", "90000", "-an",
        "-movflags", "+faststart", "-f", "mp4", out,
    ]


def concat_cmd(ffmpeg: str, list_file: str, out: str) -> list:
    """Join segments without re-encoding (concat demuxer, stream copy)."""
    return _nice() + [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                      "-f", "concat", "-safe", "0", "-i", list_file,
                      "-c", "copy", "-movflags", "+faststart", "-f", "mp4", out]


def run_ffmpeg(cmd: list, cancel=None) -> None:
    """Run ffmpeg; ``cancel`` (threading.Event) stops it (USB eject / service stop)."""
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        raise RuntimeError(f"ffmpeg could not start: {e}") from None
    err = []
    reader = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
    reader.start()
    t0 = time.monotonic()
    while True:
        try:
            proc.wait(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            pass
        if (cancel is not None and cancel.is_set()) or time.monotonic() - t0 > SEGMENT_TIMEOUT_S:
            proc.kill()
            proc.wait()
            reader.join(timeout=5)
            proc.stderr.close()
            if cancel is not None and cancel.is_set():
                raise Cancelled("cancelled")
            raise RuntimeError("ffmpeg timed out")
    reader.join(timeout=5)
    proc.stderr.close()
    if proc.returncode != 0:
        msg = (err[0] if err else b"").decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {msg[-1] if msg else ''}")


def _link(src: Path, dst: Path) -> None:
    try:
        os.symlink(src, dst)
    except OSError:
        try:
            os.link(src, dst)
        except OSError:
            shutil.copyfile(src, dst)


def encode_segment(frames, out: Path, settings: dict, ffmpeg: str, runner=run_ffmpeg) -> None:
    """Encode frames [(ts, stem, Path, size)] to ``out`` (via out.part, then rename)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    with tempfile.TemporaryDirectory(prefix="trellis-tl-") as tmp:
        for i, (_ts, _stem, p, _size) in enumerate(frames):
            _link(Path(p), Path(tmp) / f"{i:06d}.jpg")
        try:
            runner(encode_cmd(ffmpeg, str(Path(tmp) / "%06d.jpg"), str(part), settings))
            os.replace(part, out)
        finally:
            if part.exists():
                part.unlink()


def _concat_quote(p: Path) -> str:
    return "'" + str(p).replace("'", "'\\''") + "'"


def join_segments(segments, out: Path, ffmpeg: str, runner=run_ffmpeg) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    lst = out.with_name(out.name + ".list.txt")
    try:
        lst.write_text("ffconcat version 1.0\n" + "".join(f"file {_concat_quote(Path(s).resolve())}\n"
                                                          for s in segments), encoding="utf-8")
        runner(concat_cmd(ffmpeg, str(lst), str(part)))
        os.replace(part, out)
    finally:
        for p in (part, lst):
            if p.exists():
                p.unlink()


# --------------------------------------------------------------------------- builder


def build(cfg: dict, roots, out_root: Path, ffmpeg: str = None, runner=run_ffmpeg, today=None, stop=None) -> dict:
    """Bring the experiment's segments and joined video up to date. Returns a summary.
    ``roots``: [(medium, dir)] every storage medium; ``out_root``: <data_dir>/timelapse;
    ``stop``: threading.Event checked between segments."""
    t0 = time.monotonic()
    tcfg = validate_config(cfg.get("timelapse"))
    ffmpeg = ffmpeg or ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed (sudo apt install ffmpeg, or install.sh --timelapse)")
    key, first_day = experiment_key(cfg)
    today = today or local_day(time.time())
    exp_dir = Path(out_root) / key
    seg_dir = exp_dir / "segments"
    out_file = exp_dir / "full.mp4"
    man_path = exp_dir / "manifest.json"
    try:
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    segs_m = manifest.setdefault("segments", {})
    joined_m = manifest.setdefault("joined", {})
    skip_cfg = (cfg.get("schedule") or {}).get("skip_dark")
    height = tcfg["full_height"]
    settings = encode_settings(tcfg["fps"], full_size(cfg, height), lowres_factor(cfg, height))
    summary = {"experiment": key, "dir": str(exp_dir), "built": [], "unchanged": 0, "removed": [], "joined": [],
               "failed": [], "frames": 0, "cancelled": False}

    def stopped():
        return stop is not None and stop.is_set()

    if manifest.get("settings") != settings:
        segs_m.clear()  # new settings: every segment is re-encoded (the joined video follows)
        joined_m.clear()
        manifest["settings"] = settings

    wanted = {}
    for day, frames in sorted(collect_frames(list(roots)).items()):
        if (first_day is not None and day < first_day) or day > today:
            continue
        frames = [f for f in frames if not is_dark(f[2], skip_cfg)]
        if frames:
            wanted[day] = frames
    for day, frames in wanted.items():
        if stopped():
            summary["cancelled"] = True
            break
        seg = seg_dir / f"{day}.mp4"
        sig = frames_signature(frames, settings)
        if seg.is_file() and (segs_m.get(day) or {}).get("sig") == sig:
            summary["unchanged"] += 1
            continue
        try:
            encode_segment(frames, seg, settings, ffmpeg, runner)
            segs_m[day] = {"sig": sig, "frames": len(frames), "utc": _utc_iso(time.time())}
            summary["built"].append(day)
            summary["frames"] += len(frames)
        except Cancelled:
            summary["cancelled"] = True
            break
        except Exception as e:
            log.warning("timelapse segment %s failed: %s", day, e)
            summary["failed"].append({"segment": day, "error": str(e)})
    if not summary["cancelled"]:
        for old in sorted(seg_dir.glob("*.mp4")) if seg_dir.is_dir() else []:
            if old.stem not in wanted:  # day out of range / photos gone
                old.unlink()
                segs_m.pop(old.stem, None)
                summary["removed"].append(old.stem)
        segments = [seg_dir / f"{d}.mp4" for d in sorted(wanted) if (seg_dir / f"{d}.mp4").is_file()]
        jsig = files_signature(segments) if segments else None
        if segments and not (out_file.is_file() and (joined_m.get("full") or {}).get("sig") == jsig):
            try:
                join_segments(segments, out_file, ffmpeg, runner)
                joined_m["full"] = {"sig": jsig, "segments": len(segments),
                                    "frames": sum((segs_m.get(s.stem) or {}).get("frames", 0) for s in segments),
                                    "utc": _utc_iso(time.time())}
                summary["joined"].append("full")
            except Cancelled:
                summary["cancelled"] = True
            except Exception as e:
                log.warning("joining the timelapse failed: %s", e)
                summary["failed"].append({"video": "full", "error": str(e)})
    if summary["built"] or summary["joined"] or summary["removed"] or not man_path.exists():
        exp_dir.mkdir(parents=True, exist_ok=True)
        manifest.update(experiment=key, first_day=first_day, updated_utc=_utc_iso(time.time()))
        _write_json_atomic(man_path, manifest)
    summary["seconds"] = round(time.monotonic() - t0, 1)
    return summary


def list_videos(out_root: Path) -> list:
    """[{experiment, path (relative to out_root), size_mb, frames, segments, modified_utc}], newest
    experiment first (one full-frame video per experiment)."""
    out = []
    out_root = Path(out_root)
    try:
        exps = sorted((e.name for e in os.scandir(out_root) if e.is_dir() and EXP_KEY_RE.match(e.name)), reverse=True)
    except OSError:
        return out
    for key in exps:
        p = out_root / key / "full.mp4"
        try:
            st = p.stat()
        except OSError:
            continue
        try:
            joined = (json.loads((out_root / key / "manifest.json").read_text(encoding="utf-8")).get("joined")
                      or {}).get("full") or {}
        except (OSError, ValueError, AttributeError):
            joined = {}
        out.append({"experiment": key, "path": p.relative_to(out_root).as_posix(),
                    "size_mb": round(st.st_size / 1e6, 2), "frames": joined.get("frames"),
                    "segments": joined.get("segments"), "modified_utc": _utc_iso(st.st_mtime)})
    return out


def day_segments(out_root: Path, day: str) -> list:
    """[(Path, arcname)] of the full-frame segment(s) of local ``day`` (for the day ZIP)."""
    out = []
    if not DAY_RE.match(day or ""):
        return out
    out_root = Path(out_root)
    try:
        exps = [e.name for e in os.scandir(out_root) if e.is_dir() and EXP_KEY_RE.match(e.name)]
    except OSError:
        return out
    for key in sorted(exps):
        p = out_root / key / "segments" / f"{day}.mp4"
        if p.is_file():
            out.append((p, f"timelapse/{key}/full_{day}.mp4"))
    return out


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class TimelapseService:
    """Nightly + on-demand builds in ONE background thread (captures never wait for it)."""

    def __init__(self, get_cfg, roots, out_root, state_dir, log_event=None, runner=None):
        self._get_cfg = get_cfg
        self._roots = roots  # callable -> [(medium, dir)]
        self._out_root = out_root  # callable -> Path (<data_dir>/timelapse)
        self.state_dir = Path(state_dir)
        self._log_event = log_event or (lambda e, d=None: None)
        self._lock = threading.Lock()
        self._stop = threading.Event()  # service stopping: ends the scheduler
        self._cancel = threading.Event()  # cancels the running build (eject / stop)
        self.runner = runner or (lambda cmd: run_ffmpeg(cmd, cancel=self._cancel))
        self._build_thread = None
        self._sched_thread = None
        self._running = False
        self._last = None
        self._errors_logged = set()

    @property
    def out_root(self) -> Path:
        return Path(self._out_root())

    def config(self) -> dict:
        try:
            return validate_config(self._get_cfg().get("timelapse"))
        except ValueError:
            return dict(CONFIG_DEFAULTS)

    # -- building ---------------------------------------------------------------
    def build_now(self, wait: bool = False, reason: str = "manual") -> dict:
        """Start a build in the background (no-op if one is running). ``wait``: block (tests)."""
        with self._lock:
            if not self._running:
                self._running = True
                self._cancel.clear()
                self._build_thread = threading.Thread(target=self._build, args=(reason,), name="timelapse-build",
                                                      daemon=True)
                self._build_thread.start()
            t = self._build_thread
        if wait and t is not None:
            t.join()
        return self.status()

    def cancel(self, timeout: float = 10.0) -> bool:
        """Stop a running build (kills ffmpeg) and wait for it; True if none is running now.
        Called before a USB stick is unmounted, so a build never keeps the stick busy."""
        with self._lock:
            t = self._build_thread if self._running else None
        if t is None:
            return True
        self._cancel.set()
        if t is not threading.current_thread():
            t.join(timeout=timeout)
        return not t.is_alive()

    def _build(self, reason: str) -> None:
        try:
            from .capture import _lower_thread_priority  # lazy: capture imports this module

            _lower_thread_priority()
        except Exception:  # pragma: no cover
            pass
        started = _utc_iso(time.time())
        try:
            res = build(self._get_cfg(), self._roots(), self.out_root, runner=self.runner, stop=self._cancel)
            res.update(reason=reason, started_utc=started, finished_utc=_utc_iso(time.time()), error=None)
            if res["built"] or res["joined"] or res["failed"] or res["removed"]:
                self._log_event("timelapse_built", {k: res[k] for k in ("experiment", "reason", "seconds", "frames",
                                                                         "cancelled")} |
                                {"segments": len(res["built"]), "joined": bool(res["joined"]),
                                 "failed": res["failed"][:10]})
        except Exception as e:
            log.warning("timelapse build failed: %s", e)
            res = {"reason": reason, "started_utc": started, "finished_utc": _utc_iso(time.time()), "error": str(e)}
            if str(e) not in self._errors_logged:
                self._errors_logged.add(str(e))
                self._log_event("timelapse_error", {"error": str(e), "reason": reason})
        with self._lock:
            self._last = res
            self._running = False

    # -- nightly ----------------------------------------------------------------
    def start(self) -> None:
        if self._sched_thread is not None and self._sched_thread.is_alive():
            return
        self._stop.clear()
        self._sched_thread = threading.Thread(target=self._scheduler, name="timelapse-scheduler", daemon=True)
        self._sched_thread.start()

    def _state(self) -> dict:
        try:
            return json.loads((self.state_dir / STATE_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def due(self, now=None) -> bool:
        """Nightly run due: enabled, past today's HH:MM (local) and not yet run today."""
        tcfg = self.config()
        if not tcfg["enabled"] or not tcfg["schedule"]:
            return False
        now = datetime.fromtimestamp(now if now is not None else time.time()).astimezone()
        h, m = (int(x) for x in tcfg["schedule"].split(":"))
        if (now.hour, now.minute) < (h, m):
            return False
        return self._state().get("last_nightly_day") != now.strftime("%Y-%m-%d")

    def _scheduler(self) -> None:
        while not self._stop.wait(30.0):
            try:
                if self.due():
                    day = local_day(time.time())
                    self.state_dir.mkdir(parents=True, exist_ok=True)
                    _write_json_atomic(self.state_dir / STATE_NAME, dict(self._state(), last_nightly_day=day))
                    self.build_now(reason="nightly")
            except Exception:
                log.exception("timelapse scheduler")

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._cancel.set()
        for t in (self._sched_thread, self._build_thread):
            if t is not None and t is not threading.current_thread() and t.is_alive():
                t.join(timeout=timeout)
        self._sched_thread = None

    # -- status -----------------------------------------------------------------
    def status(self) -> dict:
        tcfg = self.config()
        with self._lock:
            running, last = self._running, copy.deepcopy(self._last)
        if last:
            last = {k: last.get(k) for k in ("reason", "started_utc", "finished_utc", "error", "experiment", "seconds",
                                             "frames", "unchanged", "cancelled")} | {
                "built": len(last.get("built") or []), "joined": bool(last.get("joined")),
                "failed": (last.get("failed") or [])[:10]}
        return {"enabled": tcfg["enabled"], "schedule": tcfg["schedule"], "fps": tcfg["fps"],
                "full_height": tcfg["full_height"], "running": running, "last": last,
                "ffmpeg": bool(ffmpeg_path())}


# --------------------------------------------------------------------------- web API


def make_blueprint(service):
    """GET /api/timelapse (status + videos), POST /api/timelapse/build, GET /timelapse/<path>.mp4."""
    from flask import Blueprint, abort, jsonify, request, send_from_directory

    bp = Blueprint("timelapse", __name__)
    rel_re = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}/(full|segments/\d{4}-\d{2}-\d{2})\.mp4$")

    def tl():
        return getattr(service, "timelapse", None)

    @bp.get("/api/timelapse")
    def tl_status():
        t = tl()
        if t is None:
            return jsonify({"ok": False, "error": "timelapse is not available in this build"}), 404
        vids = list_videos(t.out_root)
        for v in vids:
            v["url"] = f"/timelapse/{v['path']}"
        resp = jsonify(dict(t.status(), ok=True, videos=vids))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @bp.post("/api/timelapse/build")
    def tl_build():
        t = tl()
        if t is None:
            return jsonify({"ok": False, "error": "timelapse is not available in this build"}), 404
        if not ffmpeg_path():
            return jsonify({"ok": False, "error": "ffmpeg is not installed (sudo apt install ffmpeg)"}), 503
        resp = jsonify(dict(t.build_now(reason="manual"), ok=True))
        resp.status_code = 202
        return resp

    @bp.get("/timelapse/<path:rel>")
    def tl_file(rel):
        t = tl()
        if t is None or ".." in rel or not rel_re.match(rel):
            abort(404)
        root = t.out_root
        p = root / rel
        try:
            if not p.is_file() or root.resolve() not in p.resolve().parents:
                abort(404)
        except OSError:
            abort(404)
        dl = rel.replace("/", "_") if "dl" in request.args else None
        return send_from_directory(root, rel, mimetype="video/mp4", max_age=0, conditional=True,
                                   as_attachment=bool(dl), download_name=dl)

    return bp
