"""Camera abstraction: Picamera2 (Raspberry Pi Camera Module 3) and a synthetic mock.

All Picamera2 / libcamera imports are lazy so that this module imports fine on a
development machine without the camera stack (use ``make_camera(mock=True)``).

Design notes
------------
* The camera is configured once with a *still* configuration at full resolution
  (main stream, RGB) plus a small ``lores`` YUV420 stream that feeds the live view.
  The camera runs continuously, so captures are fast and the AE/AWB/AF algorithms
  stay converged.
* Every operation that talks to the camera (configure, capture, preview,
  calibrate, starting/stopping the live encoder) is serialized by one lock.
  The live view itself does not hold the lock: the encoder runs inside
  Picamera2's own thread and writes into a shared latest-frame buffer, from which
  any number of viewers read.
* ``capture()`` copies the full-resolution frame out of the camera buffer,
  releases the buffer immediately, then encodes the JPEG with Pillow - so the
  live view keeps flowing while the (slow) 12 MP JPEG encode happens.
* Frame averaging (``capture(frames=N)``): N consecutive full-resolution frames are summed
  into ONE uint16 accumulator straight from the mapped camera buffers (no per-frame copy;
  16 x 255 fits in uint16), then divided with rounding and converted to uint8. Peak extra
  RAM is therefore independent of N: accumulator (2 B/px/channel, 72 MB at 12 MP) + the
  uint8 result + Pillow's copy. The camera lock is held while the N requests are grabbed
  (they must be consecutive frames; the live view does not need the lock, only preview /
  focus / calibrate calls wait), each request is released right after it is added.
  The first frame is handed to ``check_first`` (dark-skip) BEFORE the remaining N-1 frames
  are grabbed, so a dark slot costs one frame, not N.
* RAW (``capture(raw_path=...)``): the raw stream buffer of the FIRST frame is copied out and
  written as a DNG after the lock is released (averaging raw Bayer data is out of scope:
  it would need demosaic-independent alignment and a float DNG writer).
"""

from __future__ import annotations

import contextlib
import copy
import io
import logging
import math
import os
import random
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Iterator

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import __version__

log = logging.getLogger(__name__)

# Metadata keys we especially care about (documented in the sidecar); all other
# JSON-safe metadata is kept as well.
KEY_METADATA = (
    "ExposureTime",
    "AnalogueGain",
    "DigitalGain",
    "ColourGains",
    "Lux",
    "ColourTemperature",
    "LensPosition",
    "SensorTemperature",
    "FocusFoM",
)

# Parts of the scene that "Calibrate & lock" can measure and lock independently.
CALIBRATE_PARTS = ("exposure", "white_balance", "focus")
# AE/AWB settle check during calibration: values must stay within SETTLE_TOLERANCE
# (relative) for SETTLE_WINDOW_S before they are locked; give up after SETTLE_TIMEOUT_S.
SETTLE_TOLERANCE = 0.02
SETTLE_WINDOW_S = 0.5
SETTLE_TIMEOUT_S = 5.0
FOCUS_CROP_SIZE = (640, 360)
MAX_AVERAGE_FRAMES = 16  # uint16 accumulator: 16 * 255 = 4080 fits comfortably
PREVIEW_MIN_INTERVAL_S = 0.3  # /api/preview.jpg: a JPEG this fresh is shared by all callers
# Bounded camera calls. libcamera can wedge ("Dequeue timer of 1000000.00us has expired!",
# "Camera frontend has timed out!"): capture_request() / capture_metadata() then never return.
# Every blocking camera call therefore runs in a worker thread with a deadline (Camera._bounded);
# on timeout the caller gets CameraTimeout (HTTP 503), the camera lock is released, and the
# CaptureService watchdog re-opens the camera or restarts the service.
FRAME_TIMEOUT_S = 5.0  # one frame / metadata request (a frame takes ~70 ms; libcamera's own timer is 1 s)
AF_TIMEOUT_S = 10.0  # one autofocus cycle (~1 s normally, up to ~3 s in dim light)
CAMERA_LOCK_WAIT_S = 10.0  # preview / quality grabs wait at most this long for the camera lock
CAPTURE_LOCK_WAIT_S = 120.0  # a scheduled capture waits longer (a focus sweep may hold the lock ~15 s)
PREVIEW_LOCK_TIMEOUT_S = CAMERA_LOCK_WAIT_S  # a preview request gives up after waiting this long
CLOSE_TIMEOUT_S = 5.0  # close() gives up on a wedged camera after this long (shutdown stays prompt)
LIVE_STALL_S = 10.0  # live view: no new encoder frame for this long = camera stalled, stream ends
CAMERA_NOT_RESPONDING = "Camera not responding — restarting camera"
CAMERA_BUSY = "Camera busy — try again in a few seconds"
# Hung-camera drill (see docs/TROUBLESHOOTING.md): while this file exists next to config.yaml,
# every camera call behaves like a wedged libcamera call (the watchdog path can be tested safely).
FAULT_FILE_NAME = "simulate-camera-hang"
PREVIEW_CACHE_WIDTHS = 4
# Picture-quality bursts (image_checks.py): small consecutive frames for flicker / vibration /
# noise analysis. Bounded so a burst never holds the camera lock for long or uses much RAM.
MAX_BURST_FRAMES = 16
MAX_BURST_WIDTH = 1280
MAX_BURST_EVERY = 4


def _luma_u8(rgb):
    """uint8 luma (H, W) of a uint8 (H, W, 3) array (BT.601 weights, integer maths)."""
    import numpy as np

    a = rgb.astype(np.uint16)
    return ((a[..., 0] * 77 + a[..., 1] * 150 + a[..., 2] * 29 + 128) >> 8).astype(np.uint8)


# Focus tools (focus_tools.py): temporary lens moves of the focus sweep, per-zone crops.
LENS_SETTLE_MAX_FRAMES = 10  # set_lens_override: frames to wait for the lens to reach the target
LENS_SETTLE_TOL_D = 0.05  # reported LensPosition within this many dioptres = arrived


def zone_boxes(width: int, height: int, grid: int, size: int) -> list:
    """grid x grid (x0, y0, x1, y1) crop boxes of side <= ``size`` centred in each cell."""
    out = []
    for i in range(grid):
        row = []
        for j in range(grid):
            cx0, cx1 = round(j * width / grid), round((j + 1) * width / grid)
            cy0, cy1 = round(i * height / grid), round((i + 1) * height / grid)
            s = max(1, min(int(size), cx1 - cx0, cy1 - cy0))
            x0, y0 = (cx0 + cx1 - s) // 2, (cy0 + cy1 - s) // 2
            row.append((x0, y0, x0 + s, y0 + s))
        out.append(row)
    return out


def _luma_crop_f32(view, box):
    """float32 luma (1/4 R + 1/2 G + 1/4 B: the same for BGR buffers) of one crop of an RGB view."""
    import numpy as np

    x0, y0, x1, y1 = box
    c = view[y0:y1, x0:x1, :3].astype(np.float32)
    return 0.25 * c[..., 0] + 0.5 * c[..., 1] + 0.25 * c[..., 2]


def _defocus_strips(img: Image.Image, strips) -> Image.Image:
    """Mock optics: Gaussian blur radius (720p px) per vertical strip, left to right."""
    strips = list(strips or ())
    if not strips or max(strips) <= 0.05:
        return img
    w, h = img.size
    s = h / 720.0
    out = img.copy()
    blurred = {}
    for k, b in enumerate(strips):
        r = round(b * s, 2)
        if r not in blurred:
            blurred[r] = img.filter(ImageFilter.GaussianBlur(radius=r)) if r > 0.05 else img
        x0, x1 = round(k * w / len(strips)), round((k + 1) * w / len(strips))
        out.paste(blurred[r].crop((x0, 0, x1, h)), (x0, 0))
    return out


class CameraTimeout(RuntimeError):
    """A camera call did not return within its deadline (wedged libcamera / camera frontend)."""

    def __init__(self, detail: str = ""):
        super().__init__(CAMERA_NOT_RESPONDING + (f" ({detail})" if detail else ""))
        self.detail = detail


class CameraBusy(RuntimeError):
    """The camera lock could not be taken in time (another operation is using the camera)."""

    def __init__(self, detail: str = ""):
        super().__init__(CAMERA_BUSY + (f" ({detail})" if detail else ""))


def camera_http_error(exc):
    """(message, flags) for an HTTP 503 reply when ``exc`` is a camera timeout / busy error,
    else None. Used by the web endpoints so they all say the same thing."""
    if isinstance(exc, CameraTimeout):
        return CAMERA_NOT_RESPONDING, {"camera_timeout": True}
    if isinstance(exc, CameraBusy):
        return CAMERA_BUSY, {"busy": True}
    return None


class CaptureAborted(Exception):
    """Raised by ``capture()`` when ``check_first`` rejected the first frame (e.g. too dark).
    Nothing is written; ``metadata`` / ``image`` describe the first frame."""

    def __init__(self, reason: str, metadata: dict, image=None):
        super().__init__(reason)
        self.reason = reason
        self.metadata = metadata
        self.image = image


def averaging_peak_mb(width: int, height: int, frames: int, raw: bool = False) -> float:
    """Rough peak extra RAM (MB) of one capture in this process: uint16 accumulator (only when
    averaging) + uint8 result + Pillow image copy (+ a 16-bit raw buffer copy for a DNG)."""
    px = int(width) * int(height)
    mb = px * 3 * (1 + 1) / 1e6  # uint8 frame copy + PIL image
    if int(frames) > 1:
        mb += px * 3 * 2 / 1e6
    if raw:
        mb += px * 2 / 1e6
    return round(mb, 1)


def _fsync_path(path: Path) -> None:
    with open(path, "rb+") as f:
        os.fsync(f.fileno())


def _finish_average(acc, n: int):
    """uint16 sum of ``n`` frames -> rounded uint8 mean (in place on ``acc``)."""
    import numpy as np

    if n > 1:
        acc += n // 2
        acc //= n
    return acc.astype(np.uint8)


def _averaging_metadata(mds: list, times: list) -> dict:
    """Metadata of an averaged capture: the middle frame's metadata, FrameWallTime = midpoint
    of the first and last frame times (= the middle frame's time for odd N)."""
    n = len(mds)
    md = json_safe(dict(mds[n // 2] if n > 1 else mds[0]))
    md["FrameWallTime"] = (times[0] + times[-1]) / 2.0
    md["AveragedFrames"] = n
    if n > 1:
        md["AveragingSpanS"] = round(times[-1] - times[0], 3)
        evs = []
        for m in mds:
            et, ag = m.get("ExposureTime"), m.get("AnalogueGain")
            if isinstance(et, (int, float)) and isinstance(ag, (int, float)):
                evs.append(float(et) * float(ag))
        if len(evs) == n and max(evs) > 0:
            # >~1 % means exposure changed between the averaged frames (auto exposure hunting)
            md["AveragingEvSpreadPct"] = round((max(evs) - min(evs)) * 100.0 / max(evs), 2)
    return md


def save_mock_raw(img: Image.Image, path: Path) -> None:
    """MockCamera stand-in for a DNG: a 16-bit greyscale TIFF (luma scaled to 12 bits) written
    under the .dng name (no DNG writer is available without extra dependencies). The sidecar
    marks it with ``"mock_raw": true``."""
    import numpy as np

    luma = np.asarray(img.convert("L"), dtype=np.uint16) * 16
    with open(path, "wb") as f:
        Image.fromarray(luma).save(f, format="TIFF")
        f.flush()
        os.fsync(f.fileno())


def make_camera(mock: bool) -> "Camera":
    if mock:
        return MockCamera()
    return Picamera2Camera()


# ---------------------------------------------------------------------------
# helpers


def json_safe(value):
    """Convert camera metadata values into JSON-serializable data (tuples -> lists)."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    # numpy scalars / arrays, libcamera Rectangles, enums, ...
    if hasattr(value, "tolist"):
        try:
            return json_safe(value.tolist())
        except Exception:
            pass
    try:
        return int(value)
    except Exception:
        pass
    return str(value)


def _settle_values(md: dict, parts) -> dict:
    """Quantities that must be stable before calibration values are locked."""
    out = {}
    if "exposure" in parts:
        et, ag = md.get("ExposureTime"), md.get("AnalogueGain")
        if isinstance(et, (int, float)) and isinstance(ag, (int, float)):
            out["ev"] = float(et) * float(ag)
    if "white_balance" in parts:
        g = md.get("ColourGains")
        try:
            out["gain_r"], out["gain_b"] = float(g[0]), float(g[1])
        except (TypeError, IndexError, ValueError):
            pass
    return out


def wait_settled(sample, parts, tol: float = SETTLE_TOLERANCE, window_s: float = SETTLE_WINDOW_S,
                 timeout_s: float = SETTLE_TIMEOUT_S, min_samples: int = 3, clock=time.monotonic):
    """Sample metadata (``sample()`` returns one frame's metadata dict, blocking for about a
    frame) until ExposureTime*AnalogueGain and/or ColourGains vary by less than ``tol``
    (relative) over the last ``window_s`` seconds, or ``timeout_s`` passes.

    Returns ``(last_metadata, settled, elapsed_s)``. With nothing to check (e.g. focus only)
    the first sample counts as settled."""
    start = clock()
    hist = []
    md = {}
    while True:
        md = sample() or {}
        now = clock()
        vals = _settle_values(md, parts)
        if not vals:
            return md, True, round(now - start, 3)
        hist.append((now, vals))
        recent = [v for t, v in hist if t >= now - window_s]
        if now - start >= window_s and len(recent) >= min_samples:
            stable = True
            for key in vals:
                series = [v[key] for v in recent if key in v]
                if len(series) < min_samples:
                    stable = False
                    break
                ref = max(abs(sum(series) / len(series)), 1e-9)
                if (max(series) - min(series)) / ref >= tol:
                    stable = False
                    break
            if stable:
                return md, True, round(now - start, 3)
        if now - start >= timeout_s:
            return md, False, round(now - start, 3)


def normalize_parts(parts) -> tuple:
    """Validate a calibration parts list; None/empty -> all parts. Raises ValueError."""
    if parts is None:
        return CALIBRATE_PARTS
    if isinstance(parts, str):
        parts = [p.strip() for p in parts.split(",") if p.strip()]
    if not isinstance(parts, (list, tuple, set)):
        raise ValueError("parts must be a list of: " + ", ".join(CALIBRATE_PARTS))
    bad = [p for p in parts if p not in CALIBRATE_PARTS]
    if bad:
        raise ValueError(f"unknown calibration part(s) {bad!r}; allowed: {', '.join(CALIBRATE_PARTS)}")
    if not parts:
        return CALIBRATE_PARTS
    return tuple(p for p in CALIBRATE_PARTS if p in parts)


def _even(n: int) -> int:
    n = int(n)
    return max(2, n - (n % 2))


def save_jpeg(img: Image.Image, path: Path, quality: int, description: str = "") -> None:
    """Encode ``img`` as JPEG at ``path`` (written to a temp file then renamed)."""
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    exif = None
    try:
        exif = Image.Exif()
        exif[0x010F] = "Raspberry Pi"  # Make
        exif[0x0110] = "Camera Module 3 (IMX708)"  # Model
        exif[0x0131] = f"trellis-cam {__version__}"  # Software
        exif[0x0132] = datetime.now().strftime("%Y:%m:%d %H:%M:%S")  # DateTime (local)
        if description:
            exif[0x010E] = description  # ImageDescription
    except Exception:  # pragma: no cover - very old Pillow
        exif = None
    kwargs = {"format": "JPEG", "quality": int(quality)}
    if exif is not None:
        kwargs["exif"] = exif.tobytes()
    if img.mode != "RGB":
        img = img.convert("RGB")
    with open(tmp, "wb") as f:
        img.save(f, **kwargs)
        f.flush()
        os.fsync(f.fileno())  # durable across power cuts, not just atomic
    os.replace(tmp, path)


def _encode_jpeg(img: Image.Image, quality: int = 80) -> bytes:
    buf = io.BytesIO()
    if img.mode != "RGB":
        img = img.convert("RGB")
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _resize_to_width(img: Image.Image, width: int) -> Image.Image:
    width = max(16, int(width))
    if img.width <= width:
        return img.copy()
    height = max(1, round(img.height * width / img.width))
    return img.resize((width, height), Image.BILINEAR if img.width > 4 * width else Image.LANCZOS)


class _FrameBuffer(io.BufferedIOBase):
    """Latest-frame buffer shared by all live viewers.

    Picamera2's FileOutput calls ``write(frame)`` (and ``flush()``) once per encoded
    frame; the mock camera's generator thread calls ``write`` too.
    """

    def __init__(self):
        super().__init__()
        self.cond = threading.Condition()
        self.frame = None
        self.seq = 0
        self.t_write = None  # monotonic time of the newest frame (camera health: live view alive)

    def writable(self):
        return True

    def write(self, buf):
        data = bytes(buf)  # copy: the encoder may reuse / unmap its buffer
        with self.cond:
            self.frame = data
            self.seq += 1
            self.t_write = time.monotonic()
            self.cond.notify_all()
        return len(data)

    def reset(self):
        with self.cond:
            self.frame = None
            self.cond.notify_all()


# ---------------------------------------------------------------------------
# base class


class Camera:
    """Common functionality: locking and the multi-viewer live stream."""

    mock = False

    def __init__(self):
        self._lock = threading.RLock()
        self._frames = _FrameBuffer()
        self._viewers = 0
        self._stream_active = False
        self._closed = False
        self._cam_cfg: dict | None = None
        self._live_cfg: dict | None = None
        self._preview_lock = threading.Lock()  # one preview grab at a time (see preview_jpeg)
        self._preview_cache = {}  # width -> (monotonic t, JPEG bytes)
        self.preview_min_interval_s = PREVIEW_MIN_INTERVAL_S
        # Bounded calls + health (see _bounded / health). Tests shorten the timeouts.
        self.frame_timeout_s = FRAME_TIMEOUT_S
        self.af_timeout_s = AF_TIMEOUT_S
        self.lock_wait_s = CAMERA_LOCK_WAIT_S
        self.capture_lock_wait_s = CAPTURE_LOCK_WAIT_S
        self.live_stall_s = LIVE_STALL_S
        self.hang = False  # tests: every camera call behaves like a wedged libcamera call
        self.fault_file = None  # Path: the same while this file exists (CaptureService sets it)
        self._health_lock = threading.Lock()
        self._gen = 0  # bumped by reset_health(): late returns of calls on an old camera are ignored
        self._last_ok = None  # monotonic time of the last call that delivered a frame / metadata
        self._last_attempt = None
        self._pending_since = None  # first attempt after the last success (None = nothing failing)
        self._consecutive_timeouts = 0
        self._timeouts_total = 0
        self._last_timeout = None  # (monotonic t, message)
        self._stuck = 0  # calls that timed out and are still inside the camera stack
        self._stream_started = None  # monotonic time the live encoder started
        self._busy_since = None  # first failed camera-lock wait since the lock was last taken

    # -- bounded camera calls + health -----------------------------------------
    @contextlib.contextmanager
    def _locked(self, timeout=None):
        """The camera lock, waiting at most ``timeout`` s (default lock_wait_s) -> CameraBusy."""
        timeout = self.lock_wait_s if timeout is None else timeout
        if not self._lock.acquire(timeout=max(0.0, float(timeout))):
            with self._health_lock:
                if self._busy_since is None:
                    self._busy_since = time.monotonic()
            raise CameraBusy("waited %.0f s for the camera" % timeout)
        if self._busy_since is not None:
            with self._health_lock:
                self._busy_since = None
        try:
            yield
        finally:
            self._lock.release()

    def _simulating_hang(self) -> bool:
        if self.hang:
            return True
        ff = self.fault_file
        try:
            return ff is not None and os.path.exists(ff)
        except OSError:
            return False

    def _frame_timeout(self) -> float:
        """Deadline for one frame: frame_timeout_s, longer for very long manual exposures."""
        t = float(self.frame_timeout_s)
        exp = (self._cam_cfg or {}).get("exposure") or {}
        if exp.get("mode") == "manual":
            with contextlib.suppress(TypeError, ValueError):
                t = max(t, 3.0 * float(exp.get("exposure_time_us") or 0) / 1e6 + 2.0)
        return t

    def _note_ok(self) -> None:
        with self._health_lock:
            self._last_ok = time.monotonic()
            self._pending_since = None
            self._consecutive_timeouts = 0

    def _note_timeout(self, message: str) -> None:
        with self._health_lock:
            self._note_timeout_locked(message)

    def _note_timeout_locked(self, message: str) -> None:
        now = time.monotonic()
        self._consecutive_timeouts += 1
        self._timeouts_total += 1
        self._last_timeout = (now, message)
        if self._pending_since is None:
            self._pending_since = now

    def _bounded(self, fn, *args, timeout=None, what: str = "frame", late=None):
        """Run the blocking camera call ``fn(*args)`` in a worker thread and wait at most
        ``timeout`` s (default: _frame_timeout()). On timeout: CameraTimeout (the caller's locks
        are released as the exception unwinds), the call counts as stuck until it returns, and
        if it ever returns its result is passed to ``late`` (e.g. request.release()). While a
        call is stuck, further calls fail at once instead of piling up more stuck threads."""
        timeout = self._frame_timeout() if timeout is None else float(timeout)
        with self._health_lock:
            now = time.monotonic()
            self._last_attempt = now
            if self._pending_since is None:
                self._pending_since = now
            if self._stuck:
                self._note_timeout_locked(f"{what}: an earlier camera call is still stuck")
                raise CameraTimeout(f"{what}: an earlier camera call is still stuck")
            gen = self._gen
        call = fn
        if self._simulating_hang():
            def call(*a):  # noqa: E306 - the drill: block like a wedged libcamera call
                while self._simulating_hang() and not self._closed:
                    time.sleep(0.02)
                return fn(*a)
        box = {}
        done = threading.Event()
        guard = threading.Lock()
        state = {"abandoned": False}

        def work():
            try:
                box["result"] = call(*args)
            except BaseException as e:  # noqa: BLE001 - re-raised in the caller
                box["error"] = e
            with guard:
                done.set()
                abandoned = state["abandoned"]
            if abandoned:
                with self._health_lock:
                    if gen == self._gen and self._stuck > 0:
                        self._stuck -= 1
                log.warning("camera call %s returned late (after its %.1f s deadline)", what, timeout)
                if late is not None and "result" in box:
                    with contextlib.suppress(Exception):
                        late(box["result"])

        t = threading.Thread(target=work, name=f"camera-{what}", daemon=True)
        t.start()
        done.wait(timeout)
        with guard:
            if not done.is_set():
                state["abandoned"] = True
                with self._health_lock:
                    self._stuck += 1
                    self._note_timeout_locked(f"{what} took longer than {timeout:g} s")
        if state["abandoned"]:
            log.error("camera call %s did not return within %.1f s: camera not responding", what, timeout)
            raise CameraTimeout(f"{what} took longer than {timeout:g} s")
        if "error" in box:
            raise box["error"]
        self._note_ok()
        return box["result"]

    def health(self) -> dict:
        """Camera health for the watchdog and /api/status (monotonic ages in seconds)."""
        now = time.monotonic()
        with self._health_lock:
            last_ok, attempt, pending = self._last_ok, self._last_attempt, self._pending_since
            consecutive, total, stuck = self._consecutive_timeouts, self._timeouts_total, self._stuck
            last_to = self._last_timeout
            busy_since = self._busy_since
        fb_t = self._frames.t_write
        if fb_t is not None and (last_ok is None or fb_t > last_ok):
            last_ok = fb_t
        live_stalled = None
        if self._viewers > 0 and self._stream_started is not None:
            ref = max(t for t in (fb_t, self._stream_started) if t is not None)
            live_stalled = round(now - ref, 1)
        age = (lambda t: None if t is None else round(now - t, 1))
        failing = stuck > 0 or consecutive > 0 or (live_stalled is not None and live_stalled > self.live_stall_s)
        return {
            "state": "not_responding" if failing else "ok",
            "last_ok_age_s": age(last_ok),
            "last_attempt_age_s": age(attempt),
            "failing_for_s": age(pending) if failing or pending is not None else None,
            "consecutive_timeouts": consecutive,
            "timeouts_total": total,
            "stuck_calls": stuck,
            "last_timeout": None if last_to is None else last_to[1],
            "last_timeout_age_s": None if last_to is None else age(last_to[0]),
            "live_viewers": self._viewers,
            "live_stalled_s": live_stalled,
            "busy_for_s": age(busy_since),
        }

    def reset_health(self) -> None:
        """Forget failures (after a successful re-open): stuck calls belong to the old camera."""
        with self._health_lock:
            self._gen += 1
            self._stuck = 0
            self._consecutive_timeouts = 0
            self._pending_since = None
            self._busy_since = None
            self._last_ok = time.monotonic()
        if self._stream_started is not None:
            self._stream_started = time.monotonic()

    # -- interface -----------------------------------------------------------
    def configure(self, cam_cfg: dict, live_cfg: dict) -> None:
        raise NotImplementedError

    def capture(self, path: Path, quality: int, frames: int = 1, raw_path=None, check_first=None) -> tuple:
        """Take one photo, save it as JPEG at ``path``; return (metadata, small PIL image).

        ``frames`` > 1 averages that many consecutive frames. ``raw_path``: also write the
        first frame's raw data there as a DNG (metadata gets ``RawSaved`` True/False and
        ``RawError`` on failure). ``check_first(preview_image, metadata)`` is called on the
        first frame before anything else is grabbed or written; a truthy return value (a
        reason string) aborts the capture with :class:`CaptureAborted`."""
        raise NotImplementedError

    @property
    def raw_supported(self) -> bool:
        """True if the current configuration includes a raw stream (camera.raw.enabled)."""
        return False

    def preview_jpeg(self, width: int) -> bytes:
        """JPEG of the current frame, ``width`` px wide (the /api/preview.jpg snapshot).

        Polled by every open page (a snapshot fallback for the live view can mean several
        requests per second per phone), so grabs are serialised and a JPEG younger than
        ``preview_min_interval_s`` is shared: N clients cost one small grab, not N."""
        width = max(16, int(width))
        if not self._preview_lock.acquire(timeout=self.lock_wait_s):
            raise CameraBusy("another preview is waiting for the camera")
        try:
            hit = self._preview_cache.get(width)
            if hit is not None and time.monotonic() - hit[0] < self.preview_min_interval_s:
                return hit[1]
            data = self._grab_preview_jpeg(width)
            if len(self._preview_cache) >= PREVIEW_CACHE_WIDTHS and width not in self._preview_cache:
                self._preview_cache.pop(min(self._preview_cache, key=lambda k: self._preview_cache[k][0]))
            self._preview_cache[width] = (time.monotonic(), data)
            return data
        finally:
            self._preview_lock.release()

    def _grab_preview_jpeg(self, width: int) -> bytes:
        raise NotImplementedError

    def recover(self, cam_cfg: dict, live_cfg: dict) -> None:
        """Re-open the camera after repeated errors (CaptureService watchdog). Default: configure."""
        self.configure(cam_cfg, live_cfg)
        self.reset_health()

    def calibrate(self, parts=None) -> dict:
        raise NotImplementedError

    def preview_image(self, width: int) -> tuple:
        """(small PIL RGB image of the current main-stream frame, metadata) - no file is saved."""
        raise NotImplementedError

    def focus_crop(self, width: int = FOCUS_CROP_SIZE[0], height: int = FOCUS_CROP_SIZE[1]) -> tuple:
        """(JPEG bytes of a 1:1 full-resolution centre crop, metadata) for judging focus."""
        raise NotImplementedError

    def burst(self, n: int, width: int = 640, luma: bool = True, every: int = 1) -> list:
        """[(small frame array, metadata)] of ``n`` frames for picture-quality checks (nothing is
        saved). ``luma``: uint8 (H, W) luma, else uint8 (H, W, 3) RGB; at most ``width`` px wide
        (<= MAX_BURST_WIDTH). ``every``: keep every k-th camera frame (spreads a burst over more
        time). Generic fallback: repeated preview_image() calls (not strictly consecutive);
        Picamera2Camera / MockCamera override it with real consecutive frames."""
        import numpy as np

        n = max(1, min(int(n), MAX_BURST_FRAMES))
        width = max(16, min(int(width), MAX_BURST_WIDTH))
        out = []
        for _ in range(n):
            img, md = self.preview_image(width)
            arr = np.asarray(img.convert("RGB"))
            out.append((_luma_u8(arr) if luma else arr, md))
        return out

    def zone_crops(self, grid: int = 3, size: int = 384) -> tuple:
        """(grid x grid list of float32 luma arrays, metadata): a 1:1 full-resolution crop of side
        <= ``size`` from the centre of each grid cell (focus_tools). Only the crops are copied."""
        raise NotImplementedError

    def lens_range(self):
        """(min, max) lens position in dioptres, or None if the lens has no focus motor."""
        return None

    def set_lens_override(self, lens_position) -> None:
        """Temporarily move the lens to ``lens_position`` dioptres (manual focus) without changing
        the configuration; None returns to the configured focus. The focus sweep holds
        ``self._lock`` around a series of moves."""
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    # -- streaming hooks for subclasses (called with self._lock held) ---------
    def _start_stream(self) -> None:
        raise NotImplementedError

    def _stop_stream(self) -> None:
        raise NotImplementedError

    # -- live view -----------------------------------------------------------
    @contextlib.contextmanager
    def live_stream(self):
        """Context manager yielding an iterator of JPEG frames (bytes).

        The encoder starts when the first viewer enters and stops when the last
        one leaves. Viewers always receive the newest frame (slow clients skip
        frames). If no new frame arrives within 2 s the previous one is repeated,
        so a disconnected HTTP client is still detected by the web server.
        """
        with self._locked():
            if self._closed:
                raise RuntimeError("camera is closed")
            self._viewers += 1
            if self._viewers == 1:
                try:
                    self._frames.reset()
                    self._start_stream()
                    self._stream_active = True
                    self._stream_started = time.monotonic()
                except Exception:
                    self._viewers -= 1
                    raise
        try:
            yield self._iter_frames()
        finally:
            with self._lock:
                self._viewers -= 1
                if self._viewers == 0 and self._stream_active:
                    self._stream_active = False
                    self._stream_started = None
                    try:
                        self._stop_stream()
                    except Exception:
                        log.exception("stopping live stream failed")

    def _iter_frames(self) -> Iterator[bytes]:
        """Newest frames for one viewer. Ends (after noting a camera timeout) when the encoder
        delivers nothing new for live_stall_s: a wedged camera must not keep a viewer (and its
        HTTP thread) waiting forever on an empty or frozen stream."""
        fb = self._frames
        last_seq = -1
        last_frame = None
        t_new = time.monotonic()
        while not self._closed:
            with fb.cond:
                if fb.seq == last_seq or fb.frame is None:
                    fb.cond.wait(timeout=min(2.0, max(0.05, self.live_stall_s / 2)))
                if fb.frame is not None and fb.seq != last_seq:
                    last_seq = fb.seq
                    last_frame = fb.frame
                    frame = last_frame
                    t_new = time.monotonic()
                elif time.monotonic() - t_new > self.live_stall_s:
                    frame = None
                elif last_frame is not None:
                    frame = last_frame  # keep-alive repeat
                else:
                    continue
            if frame is None:
                log.error("live view: no new frame for %.0f s - camera not responding", self.live_stall_s)
                self._note_timeout(f"live view: no frame for {self.live_stall_s:g} s")
                return
            yield frame

    @property
    def viewer_count(self) -> int:
        return self._viewers


# ---------------------------------------------------------------------------
# Picamera2 implementation


class Picamera2Camera(Camera):
    """Raspberry Pi camera via Picamera2 (tested target: Camera Module 3 / IMX708)."""

    SETTLE_FRAMES_CONTROLS = 6  # frames to drop after set_controls()
    SETTLE_FRAMES_START = 15  # frames to drop after (re)starting the camera
    CALIBRATE_SETTLE_S = 2.0

    def __init__(self):
        super().__init__()
        from picamera2 import Picamera2  # lazy: only available on the Pi

        self.picam2 = Picamera2()
        self._started = False
        self._config_key = None
        self._settle = 0
        self._encoder = None
        self._output = None
        self._lores_size = None
        self._raw_active = False  # the running configuration has a raw stream
        self.sensor_resolution = tuple(self.picam2.camera_properties.get("PixelArraySize", (4608, 2592)))
        self.model = self.picam2.camera_properties.get("Model", "unknown")

    @property
    def raw_supported(self) -> bool:
        return self._raw_active

    # -- configuration -------------------------------------------------------
    def configure(self, cam_cfg: dict, live_cfg: dict) -> None:
        with self._lock:
            res = cam_cfg.get("resolution") or list(self.sensor_resolution)
            sw, sh = self.sensor_resolution
            if res[0] > sw or res[1] > sh:
                # e.g. the Camera Module 3 default (4608x2592) on an HQ Camera (IMX477, 4056x3040):
                # use the connected sensor's full resolution instead of failing.
                log.warning("resolution %sx%s exceeds the %s sensor (%sx%s); using full sensor resolution",
                            res[0], res[1], self.model, sw, sh)
                res = [sw, sh]
            main_size = (_even(res[0]), _even(res[1]))
            lw = min(_even(live_cfg.get("width", 1280)), main_size[0])
            # Keep the live view at the photo's aspect ratio (16:9 on CM3, 4:3 on the HQ Camera)
            # so it isn't stretched; live.height is only an upper bound.
            lh = min(_even(lw * main_size[1] / main_size[0]), _even(live_cfg.get("height", 720) * 4 // 3), main_size[1])
            if lh < lw * main_size[1] / main_size[0] - 2:
                lw = _even(lh * main_size[0] / main_size[1])
            want_raw = bool((cam_cfg.get("raw") or {}).get("enabled"))
            key = (main_size, bool(cam_cfg.get("hflip")), bool(cam_cfg.get("vflip")), (lw, lh), want_raw)
            if key != self._config_key or not self._started:
                self._reconfigure(main_size, (lw, lh), key[1], key[2], want_raw)
                self._config_key = key
            self._cam_cfg = copy.deepcopy(cam_cfg)
            self._live_cfg = copy.deepcopy(live_cfg)
            self._apply_controls(cam_cfg)

    def _raw_candidates(self) -> list:
        """raw= stream requests to try, best first. The full sensor resolution selects the
        sensor's full-resolution raw mode. On the Pi 5 the default raw format may be the
        PiSP-compressed one, so an unpacked Bayer format (e.g. SRGGB10 from SRGGB10_CSI2P) is
        requested first; DNG writing handles unpacked and CSI2-packed formats."""
        size = tuple(int(v) for v in self.sensor_resolution)
        out = []
        fmt = None
        with contextlib.suppress(Exception):
            fmt = str(self.picam2.sensor_format or "")
        if fmt and self._is_pi5():
            out.append({"size": size, "format": fmt.split("_")[0]})
        out.append({"size": size})
        out.append({})
        return out

    def _reconfigure(self, main_size, lores_size, hflip: bool, vflip: bool, want_raw: bool = False) -> None:
        from libcamera import Transform

        restart_stream = self._encoder is not None
        if restart_stream:
            self._stop_encoder()
        if self._started:
            self.picam2.stop()
            self._started = False

        last_err = None
        # raw=None -> keep Picamera2's default for still configurations (no explicit raw request)
        raw_options = self._raw_candidates() + [None] if want_raw else [None]
        self._raw_active = False
        for raw in raw_options:
            for buffer_count in (2, 1):  # 2 keeps the live view smooth; 1 if CMA memory is tight (Zero 2 W)
                try:
                    kwargs = dict(
                        main={"size": main_size, "format": "BGR888"},  # BGR888 = [R,G,B] byte order
                        lores={"size": lores_size, "format": "YUV420"},
                        transform=Transform(hflip=int(hflip), vflip=int(vflip)),
                        buffer_count=buffer_count,
                        queue=False,  # capture_request() returns a frame produced after the call
                    )
                    if raw is not None:
                        kwargs["raw"] = raw
                    config = self.picam2.create_still_configuration(**kwargs)
                    self.picam2.configure(config)
                    self.picam2.start()
                    self._started = True
                    self._raw_active = raw is not None and "raw" in (self.picam2.camera_config or {}) \
                        and bool(self.picam2.camera_config.get("raw"))
                    log.info("camera configured: main=%s lores=%s raw=%s hflip=%s vflip=%s buffers=%d",
                             main_size, lores_size, (self.picam2.camera_config or {}).get("raw") if raw is not None
                             else "default", hflip, vflip, buffer_count)
                    break
                except Exception as e:  # pragma: no cover - hardware path
                    last_err = e
                    log.warning("camera configuration (raw=%s, buffer_count=%d) failed: %s", raw, buffer_count, e)
                    with contextlib.suppress(Exception):
                        self.picam2.stop()
            if self._started:
                break
        if want_raw and self._started and not self._raw_active:
            log.error("RAW capture requested but no raw stream could be configured; saving JPEG only")
        if not self._started:
            raise RuntimeError(f"could not configure camera: {last_err}")

        self._lores_size = lores_size
        self._settle = max(self._settle, self.SETTLE_FRAMES_START)
        if restart_stream:
            self._start_encoder()

    def _controls_for(self, cam_cfg: dict) -> dict:
        cc = self.picam2.camera_controls
        ctrls = {}

        exp = cam_cfg.get("exposure", {})
        manual_exp = exp.get("mode") == "manual"
        if "AeEnable" in cc:
            ctrls["AeEnable"] = not manual_exp
        if "ExposureTimeMode" in cc:  # newer libcamera (>= 0.5) split AE enable into modes
            ctrls["ExposureTimeMode"] = 1 if manual_exp else 0
        if "AnalogueGainMode" in cc:
            ctrls["AnalogueGainMode"] = 1 if manual_exp else 0
        if manual_exp:
            ctrls["ExposureTime"] = int(exp.get("exposure_time_us", 20000))
            ctrls["AnalogueGain"] = float(exp.get("analogue_gain", 1.0))

        wb = cam_cfg.get("white_balance", {})
        manual_wb = wb.get("mode") == "manual"
        if "AwbEnable" in cc:
            ctrls["AwbEnable"] = not manual_wb
        if manual_wb:
            gains = wb.get("colour_gains", [2.0, 1.6])
            ctrls["ColourGains"] = (float(gains[0]), float(gains[1]))

        if "AfMode" in cc:
            from libcamera import controls as lc

            focus = cam_cfg.get("focus", {})
            mode = focus.get("mode", "auto")
            if mode == "manual":
                ctrls["AfMode"] = lc.AfModeEnum.Manual
                ctrls["LensPosition"] = float(focus.get("lens_position", 2.0))
            elif mode == "continuous":
                ctrls["AfMode"] = lc.AfModeEnum.Continuous
            else:
                ctrls["AfMode"] = lc.AfModeEnum.Auto
        return ctrls

    def _apply_controls(self, cam_cfg: dict) -> None:
        ctrls = self._controls_for(cam_cfg)
        if ctrls:
            self.picam2.set_controls(ctrls)
        self._settle = max(self._settle, self.SETTLE_FRAMES_CONTROLS)

    def _drop_frames(self) -> None:
        """Let pending control changes take effect before using a frame."""
        n, self._settle = self._settle, 0
        for _ in range(n):
            self._bounded(self.picam2.capture_metadata, what="metadata")

    def _request(self, what: str = "frame"):
        """capture_request() with a deadline; a request that arrives after it is released."""
        return self._bounded(self.picam2.capture_request, what=what, late=lambda r: r.release())

    def _af_cycle_if_needed(self) -> bool | None:
        focus = (self._cam_cfg or {}).get("focus", {})
        if focus.get("mode", "auto") == "auto" and "AfMode" in self.picam2.camera_controls:
            try:
                return bool(self._bounded(self.picam2.autofocus_cycle, timeout=self.af_timeout_s, what="autofocus"))
            except CameraTimeout:
                raise
            except Exception as e:  # pragma: no cover - hardware path
                log.warning("autofocus cycle failed: %s", e)
                return False
        return None

    # -- capture -------------------------------------------------------------
    @contextlib.contextmanager
    def _main_view(self, request):
        """Read-only numpy view (H, W, 3) of a request's main buffer, without stride padding.
        Valid only inside the ``with`` block and before ``request.release()``."""
        try:
            from picamera2 import MappedArray
        except ImportError:  # pragma: no cover - very old Picamera2: fall back to a copy
            MappedArray = None
        if MappedArray is None:  # pragma: no cover
            yield request.make_array("main")[:, :, :3]
            return
        with MappedArray(request, "main") as m:
            view = m.array
            if view.ndim == 3:
                try:
                    w = int(self.picam2.camera_config["main"]["size"][0])
                except Exception:
                    w = view.shape[1]
                view = view[:, :w, :3]
            yield view

    def _copy_raw(self, request) -> tuple:
        """(raw buffer copy, raw stream config) of the request, for writing a DNG after the
        request is released. Mirrors what CompletedRequest.save_dng() does internally:
        helpers.save_dng(make_buffer("raw"), metadata, config["raw"], filename)."""
        buf = request.make_buffer("raw")  # a copy (~18-24 MB at 12 MP)
        cfg = None
        with contextlib.suppress(Exception):
            cfg = request.config["raw"]
        if cfg is None:
            cfg = self.picam2.camera_config["raw"]
        return buf, cfg

    def _write_dng(self, raw_path: Path, request=None, buf=None, raw_cfg=None, metadata=None) -> None:
        """Write a DNG to ``raw_path`` (must end in .dng: pidng appends .dng otherwise) and
        fsync it. Uses the copied buffer via Picamera2's helpers when available, else
        ``request.save_dng(path, name="raw")`` (request still held)."""
        raw_path = Path(raw_path)
        if buf is not None:
            self.picam2.helpers.save_dng(buf, metadata, raw_cfg, str(raw_path))
        else:
            request.save_dng(str(raw_path), name="raw")
        if not raw_path.exists() and Path(str(raw_path) + ".dng").exists():  # pragma: no cover
            os.replace(str(raw_path) + ".dng", raw_path)
        _fsync_path(raw_path)

    def capture(self, path: Path, quality: int, frames: int = 1, raw_path=None, check_first=None):
        import numpy as np

        frames = max(1, min(int(frames), MAX_AVERAGE_FRAMES))
        mds, times = [], []
        raw_buf = raw_cfg = raw_md = None
        raw_state = None  # None = not requested, True = saved, str = error
        acc = array = None
        with self._locked(self.capture_lock_wait_s):
            if not self._started:
                raise RuntimeError("camera not configured")
            self._drop_frames()
            af_ok = self._af_cycle_if_needed()
            want_raw = raw_path is not None
            if want_raw and not self._raw_active:
                raw_state = "raw stream not configured"
                want_raw = False

            # -- first frame: dark check before anything else is grabbed or written
            request = self._request()
            times.append(time.time())
            try:
                mds.append(dict(request.get_metadata()))
                if frames == 1:
                    array = request.make_array("main")  # a copy, safe after release()
                    view = array
                    first_preview = None
                    if check_first is not None:
                        first_preview = Image.fromarray(np.ascontiguousarray(view[::8, ::8, :3]))
                else:
                    with self._main_view(request) as view:
                        acc = view.astype(np.uint16)  # the accumulator IS the first frame's copy
                    first_preview = None
                    if check_first is not None:
                        first_preview = Image.fromarray(np.ascontiguousarray(acc[::8, ::8, :]).astype(np.uint8))
                if check_first is not None:
                    md0 = json_safe(mds[0])
                    md0["FrameWallTime"] = times[0]
                    reason = check_first(first_preview, md0)
                    if reason:
                        raise CaptureAborted(reason, md0, first_preview)
                if want_raw:
                    try:
                        if hasattr(getattr(self.picam2, "helpers", None), "save_dng"):
                            raw_buf, raw_cfg = self._copy_raw(request)
                            raw_md = mds[0]
                        else:  # pragma: no cover - older Picamera2: write while the request is held
                            self._write_dng(raw_path, request=request)
                            raw_state = True
                    except Exception as e:  # pragma: no cover - hardware path
                        log.exception("raw capture failed")
                        raw_state = f"raw capture failed: {e}"
            finally:
                request.release()

            # -- remaining frames, accumulated in place (one buffer at a time)
            for _ in range(frames - 1):
                request = self._request()
                times.append(time.time())
                try:
                    mds.append(dict(request.get_metadata()))
                    with self._main_view(request) as view:
                        np.add(acc, view, out=acc)
                finally:
                    request.release()

        # Everything below runs outside the lock: the live view and other callers keep running.
        if raw_buf is not None:
            try:
                self._write_dng(raw_path, buf=raw_buf, raw_cfg=raw_cfg, metadata=raw_md)
                raw_state = True
            except Exception as e:  # pragma: no cover - hardware path
                log.exception("writing DNG failed")
                raw_state = f"writing DNG failed: {e}"
            del raw_buf
        if acc is not None:
            array = _finish_average(acc, frames)
            del acc
        else:
            array = np.ascontiguousarray(array[:, :, :3])
        full = Image.fromarray(array)  # BGR888 in libcamera terms is R,G,B in memory
        del array
        save_jpeg(full, path, quality)
        small = full.reduce(2) if full.width >= 2000 else full.copy()
        del full

        md = _averaging_metadata(mds, times)
        if af_ok is not None:
            md["AfCycleSuccess"] = af_ok
        if raw_state is not None:
            md["RawSaved"] = raw_state is True
            if raw_state is not True:
                md["RawError"] = str(raw_state)
        return md, small

    def _grab_preview_jpeg(self, width: int) -> bytes:
        # Subsample straight from the mapped main buffer (like preview_image): capture_array("main")
        # would copy the whole 12 MP frame (36 MB) per request. ~2x oversampling, then a
        # proper resize, keeps the snapshot sharp.
        import numpy as np

        width = max(16, int(width))

        def sub(view):
            step = max(1, view.shape[1] // (2 * width))
            return np.ascontiguousarray(view[::step, ::step, :3])

        arr, _md = self._grab_main(sub)
        return _encode_jpeg(_resize_to_width(Image.fromarray(arr), width), 85)

    def recover(self, cam_cfg: dict, live_cfg: dict, lock_timeout: float = 10.0) -> None:
        """Close Picamera2 and open a fresh instance, then configure it again. Raises if the
        camera lock cannot be taken (another call is stuck inside libcamera: only a process
        restart helps then) or the camera still cannot be configured."""
        if not self._lock.acquire(timeout=lock_timeout):
            raise RuntimeError("camera lock held by a stuck call; cannot re-open in-process")
        try:
            streaming = self._encoder is not None
            with contextlib.suppress(Exception):
                self._stop_encoder()
            self._encoder = None
            with contextlib.suppress(Exception):
                self.picam2.stop()
            with contextlib.suppress(Exception):
                self.picam2.close()
            self._started = False
            self._config_key = None
            from picamera2 import Picamera2

            self.picam2 = Picamera2()
            self.configure(cam_cfg, live_cfg)
            self.reset_health()
            if streaming and self._stream_active:
                self._start_encoder()
            log.warning("camera re-opened in-process")
        finally:
            self._lock.release()

    def _grab_main(self, fn):
        """Run ``fn(view)`` on a read-only numpy view of one fresh main-stream frame and return
        its result. ``fn`` must copy what it keeps: the buffer is released afterwards. This
        avoids copying the whole 12 MP frame (36 MB) when only a crop/subsample is needed,
        which matters on the 512 MB Pi Zero 2 W. Falls back to capture_array() (full copy) if
        MappedArray is unavailable. Returns (result, metadata)."""
        import numpy as np

        with self._locked():
            if not self._started:
                raise RuntimeError("camera not configured")
            self._drop_frames()
            try:
                from picamera2 import MappedArray
            except ImportError:  # pragma: no cover - very old Picamera2
                MappedArray = None
            if MappedArray is not None:
                request = self._request()
                try:
                    metadata = dict(request.get_metadata())
                    with MappedArray(request, "main") as m:
                        view = m.array
                        if view.ndim == 3:
                            try:
                                w = int(self.picam2.camera_config["main"]["size"][0])
                            except Exception:
                                w = view.shape[1]
                            view = view[:, :w, :3]  # drop stride padding / alpha
                        return fn(view), json_safe(metadata)
                finally:
                    request.release()
            array = self._bounded(self.picam2.capture_array, "main")  # pragma: no cover - fallback path
            metadata = self._bounded(self.picam2.capture_metadata, what="metadata")
        return fn(np.ascontiguousarray(array[:, :, :3])), json_safe(dict(metadata))

    def preview_image(self, width: int):
        import numpy as np

        width = max(16, int(width))

        def sub(view):
            step = max(1, view.shape[1] // width)
            return np.ascontiguousarray(view[::step, ::step, :3])  # nearest-neighbour subsample (copy)

        arr, md = self._grab_main(sub)
        return Image.fromarray(arr), md

    def focus_crop(self, width: int = FOCUS_CROP_SIZE[0], height: int = FOCUS_CROP_SIZE[1]):
        import numpy as np

        def crop(view):
            h, w = view.shape[:2]
            cw, ch = min(int(width), w), min(int(height), h)
            x0, y0 = (w - cw) // 2, (h - ch) // 2
            return np.ascontiguousarray(view[y0:y0 + ch, x0:x0 + cw, :3])

        arr, md = self._grab_main(crop)
        return _encode_jpeg(Image.fromarray(arr), 92), md

    def burst(self, n: int, width: int = 640, luma: bool = True, every: int = 1) -> list:
        """Consecutive frames (see Camera.burst): the camera lock is held for the whole burst
        (live view keeps running; preview / capture calls wait at most ~n x every frames), one
        request is held at a time and only a strided subsample of each mapped main buffer is
        copied (never the 12 MP frame)."""
        import numpy as np

        n = max(1, min(int(n), MAX_BURST_FRAMES))
        width = max(16, min(int(width), MAX_BURST_WIDTH))
        every = max(1, min(int(every), MAX_BURST_EVERY))
        out = []
        with self._locked():
            if not self._started:
                raise RuntimeError("camera not configured")
            self._drop_frames()
            for _ in range(n):
                for _skip in range(every - 1):
                    self._bounded(self.picam2.capture_metadata, what="metadata")
                request = self._request()
                try:
                    md = dict(request.get_metadata())
                    with self._main_view(request) as view:
                        step = max(1, -(-view.shape[1] // width))  # ceil: result <= width
                        small = np.ascontiguousarray(view[::step, ::step, :3])
                finally:
                    request.release()
                out.append((_luma_u8(small) if luma else small, json_safe(md)))
        return out

    def zone_crops(self, grid: int = 3, size: int = 384):
        grid = max(1, int(grid))

        def crops(view):
            h, w = view.shape[:2]
            return [[_luma_crop_f32(view, b) for b in row] for row in zone_boxes(w, h, grid, size)]

        return self._grab_main(crops)

    def lens_range(self):
        try:
            r = self.picam2.camera_controls.get("LensPosition")
        except Exception:
            return None
        if not r:
            return None
        return float(r[0]), float(r[1])

    def set_lens_override(self, lens_position) -> None:
        with self._locked():
            if not self._started:
                raise RuntimeError("camera not configured")
            if lens_position is None:
                if self._cam_cfg is not None:
                    self._apply_controls(self._cam_cfg)
                return
            if "LensPosition" not in self.picam2.camera_controls:
                raise RuntimeError("this camera has no focus motor")
            from libcamera import controls as lc

            target = float(lens_position)
            self.picam2.set_controls({"AfMode": lc.AfModeEnum.Manual, "LensPosition": target})
            # Wait until the reported position arrives (the VCM moves within a few frames), then
            # one more frame so the next grab is exposed entirely at the new position.
            arrived = False
            for i in range(LENS_SETTLE_MAX_FRAMES):
                lp = self._bounded(self.picam2.capture_metadata, what="metadata").get("LensPosition")
                if i >= 1 and lp is not None and abs(float(lp) - target) <= LENS_SETTLE_TOL_D:
                    arrived = True
                    break
            if arrived:
                self._bounded(self.picam2.capture_metadata, what="metadata")
            self._settle = 0

    def calibrate(self, parts=None) -> dict:
        parts = normalize_parts(parts)
        af_ok = None
        with self._locked():
            if not self._started:
                raise RuntimeError("camera not configured")
            auto_cfg = copy.deepcopy(self._cam_cfg or {})
            for part in parts:  # only the requested parts run automatically; the rest stay as configured
                auto_cfg.setdefault(part, {})["mode"] = "auto"
            self._apply_controls(auto_cfg)
            self._drop_frames()
            if "focus" in parts and "AfMode" in self.picam2.camera_controls:
                try:
                    af_ok = bool(self._bounded(self.picam2.autofocus_cycle, timeout=self.af_timeout_s,
                                               what="autofocus"))
                except CameraTimeout:
                    if self._cam_cfg:
                        with contextlib.suppress(Exception):
                            self._apply_controls(self._cam_cfg)
                    raise
                except Exception as e:  # pragma: no cover
                    af_ok = False
                    log.warning("autofocus cycle failed during calibration: %s", e)
            try:
                metadata, settled, elapsed = wait_settled(
                    lambda: self._bounded(self.picam2.capture_metadata, what="metadata"), parts)
            finally:
                # restore the previously configured controls; the service applies the results
                if self._cam_cfg:
                    self._apply_controls(self._cam_cfg)
        if not settled:
            log.warning("calibration: AE/AWB did not settle within %.1f s", elapsed)
        gains = metadata.get("ColourGains")
        return {
            "parts": list(parts),
            "exposure_time_us": metadata.get("ExposureTime"),
            "analogue_gain": metadata.get("AnalogueGain"),
            "colour_gains": [float(gains[0]), float(gains[1])] if gains else None,
            "lens_position": metadata.get("LensPosition"),
            "focus_fom": metadata.get("FocusFoM"),
            "af_success": af_ok,
            "settled": settled,
            "settle_s": elapsed,
        }

    # -- live view -----------------------------------------------------------
    def _start_stream(self) -> None:
        self._start_encoder()

    def _stop_stream(self) -> None:
        self._stop_encoder()

    @staticmethod
    def _is_pi5() -> bool:
        try:
            with open("/proc/device-tree/model", "rb") as f:
                return b"Raspberry Pi 5" in f.read()
        except OSError:
            return False

    def _start_encoder(self) -> None:
        from picamera2.outputs import FileOutput

        candidates = []
        if not self._is_pi5():  # Pi 5 has no hardware JPEG/H.264 encoder
            candidates.append("mjpeg")
        candidates.append("jpeg")
        last_err = None
        for kind in candidates:
            try:
                if kind == "mjpeg":
                    from picamera2.encoders import MJPEGEncoder

                    encoder = MJPEGEncoder()
                else:
                    from picamera2.encoders import JpegEncoder

                    encoder = JpegEncoder(q=70)
                output = FileOutput(self._frames)
                self.picam2.start_encoder(encoder, output, name="lores")
                self._encoder, self._output = encoder, output
                log.info("live view started (%s encoder on lores %s)", kind, self._lores_size)
                return
            except Exception as e:  # pragma: no cover - hardware path
                last_err = e
                log.warning("live encoder %s failed to start: %s", kind, e)
        raise RuntimeError(f"could not start live view encoder: {last_err}")

    def _stop_encoder(self) -> None:
        encoder, self._encoder = self._encoder, None
        if encoder is None:
            return
        try:
            self.picam2.stop_encoder(encoder)
        except TypeError:  # older Picamera2: single encoder, no argument
            self.picam2.stop_encoder()
        log.info("live view stopped")

    def close(self, timeout: float = CLOSE_TIMEOUT_S) -> bool:
        """Stop and close the camera, giving up after ``timeout`` s: on a wedged camera
        picam2.stop() / close() can block forever, and shutdown must stay prompt. Returns False
        if it gave up (the caller then exits the process anyway)."""
        self._closed = True

        def work():
            got = self._lock.acquire(timeout=timeout)
            try:
                with contextlib.suppress(Exception):
                    self._stop_encoder()
                with contextlib.suppress(Exception):
                    if self._started:
                        self.picam2.stop()
                self._started = False
                with contextlib.suppress(Exception):
                    self.picam2.close()
            finally:
                if got:
                    self._lock.release()

        t = threading.Thread(target=work, name="camera-close", daemon=True)
        t.start()
        t.join(timeout)
        self._frames.reset()
        if t.is_alive():
            log.error("closing the camera did not finish within %.0f s (camera wedged); giving up", timeout)
            return False
        return True


# ---------------------------------------------------------------------------
# Mock implementation


def _load_font(size: int):
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:
        pass
    for name in ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_plant(width: int, height: int, t: float, brightness: float = 1.0,
                 gains: tuple = (1.0, 1.0), blur: float = 0.0, noise: bool = True,
                 label: str | None = None) -> Image.Image:
    """Synthetic scene: a potted plant that grows over a 4-hour cycle."""
    import numpy as np

    bw = min(width, 1280)
    bh = max(1, round(height * bw / width))
    # background: wall gradient
    y = np.linspace(0.0, 1.0, bh)[:, None]
    top = np.array([205.0, 214.0, 224.0])
    bottom = np.array([150.0, 140.0, 125.0])
    grad = top * (1 - y) + bottom * y
    arr = np.repeat(grad[:, None, :], bw, axis=1).astype(np.uint8)
    img = Image.fromarray(arr)
    d = ImageDraw.Draw(img)

    s = bh / 720.0
    cx = bw / 2
    # table
    d.rectangle([0, bh * 0.86, bw, bh], fill=(120, 90, 60))
    # pot
    pot_top, pot_bot = bh * 0.68, bh * 0.88
    d.polygon([(cx - 90 * s, pot_top), (cx + 90 * s, pot_top), (cx + 65 * s, pot_bot), (cx - 65 * s, pot_bot)],
              fill=(176, 92, 58))
    d.rectangle([cx - 98 * s, pot_top - 14 * s, cx + 98 * s, pot_top + 6 * s], fill=(190, 104, 66))
    d.ellipse([cx - 88 * s, pot_top - 22 * s, cx + 88 * s, pot_top - 2 * s], fill=(70, 50, 35))

    growth = ((t / 60.0) % 240.0) / 240.0  # 0..1 over 4 hours
    sway = math.sin(t / 7.0) * 4 * s
    stem_h = (40 + 380 * growth) * s
    base = (cx, pot_top - 12 * s)
    tip = (cx + sway, base[1] - stem_h)
    d.line([base, tip], fill=(60, 120, 40), width=max(2, int(7 * s)))
    n_leaves = 2 + int(growth * 10)
    for i in range(n_leaves):
        f = (i + 1) / (n_leaves + 1)
        px = base[0] + (tip[0] - base[0]) * f
        py = base[1] + (tip[1] - base[1]) * f
        side = -1 if i % 2 == 0 else 1
        age = 1.0 - f * 0.6
        length = (35 + 90 * growth * age) * s
        width_l = length * 0.42
        ang = math.radians(-25 if side > 0 else 205) + math.sin(t / 5.0 + i) * 0.05
        lcx = px + math.cos(ang) * length / 2
        lcy = py + math.sin(ang) * length / 2
        pts = []
        for k in range(24):
            th = 2 * math.pi * k / 24
            ex, ey = math.cos(th) * length / 2, math.sin(th) * width_l / 2
            pts.append((lcx + ex * math.cos(ang) - ey * math.sin(ang), lcy + ex * math.sin(ang) + ey * math.cos(ang)))
        shade = 30 + (i * 13) % 50
        d.polygon(pts, fill=(40 + shade // 3, 130 + shade, 45))
        d.line([(px, py), (lcx + math.cos(ang) * length / 2, lcy + math.sin(ang) * length / 2)],
               fill=(70, 150, 60), width=max(1, int(2 * s)))

    if blur > 0.05:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur * s))
    if (bw, bh) != (width, height):
        img = img.resize((width, height), Image.BICUBIC)

    arr = np.asarray(img).astype(np.int16)
    if brightness != 1.0 or gains != (1.0, 1.0):
        mul = np.array([brightness * gains[0], brightness, brightness * gains[1]], dtype=np.float32)
        arr = (arr * mul).astype(np.int16)
    if noise:
        rng = np.random.default_rng()
        arr += rng.integers(-5, 6, size=(height, width, 1), dtype=np.int16)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    if label:
        d = ImageDraw.Draw(img)
        fs = max(10, height // 30)
        font = _load_font(fs)
        # dark grey / off-white (not pure black / white) so a normal mock frame has no clipping
        d.rectangle([0, 0, width, int(fs * 1.6)], fill=(24, 24, 24))
        d.text((fs // 2, fs // 4), label, fill=(235, 235, 235), font=font)
    return img


# -- synthetic picture-quality problems for MockCamera (image_checks.py tests / demos) ------
MOCK_SCENE_DEFAULTS = {
    "glare": [[0.62, 0.20, 0.08, 0.06], [0.18, 0.70, 0.05, 0.04]],  # saturated boxes x, y, w, h (0-1)
    "gradient": {"side": "right", "drop": 0.35},  # side: left|right|top|bottom|top-left|...; drop 0-1
    "flicker": {"hz": 100.0, "depth": 0.5, "readout_s": 0.03},  # PWM-dimmed LEDs on 50 Hz mains
    "shake": 3.0,  # random whole-frame shift per frame, +-px of the rendered frame
    "noise": 6.0,  # Gaussian sensor noise sigma (0-255); replaces render_plant's +-5 noise
    "base": "tray",  # evenly coloured seedling tray instead of the plant on a wall gradient
}


def parse_mock_scene(spec) -> dict:
    """``"tray,glare,flicker,noise=4,shake=2"`` -> quality_scene dict (defaults for bare names).
    Unknown names are ignored. A dict is copied through."""
    if isinstance(spec, dict):
        return copy.deepcopy(spec)
    out = {}
    for part in str(spec or "").split(","):
        name, _, val = part.strip().partition("=")
        name = name.strip().lower()
        if name == "tray":
            name, val = "base", ""
        if name not in MOCK_SCENE_DEFAULTS:
            continue
        default = copy.deepcopy(MOCK_SCENE_DEFAULTS[name])
        if val and isinstance(default, float):
            with contextlib.suppress(ValueError):
                default = float(val)
        elif val and name == "flicker":
            with contextlib.suppress(ValueError):
                default["depth"] = float(val)
        elif val and name == "gradient":
            default["side"] = val.strip()
        out[name] = default
    return out


_TRAY_CACHE = {}


def _render_tray(width: int, height: int, brightness: float = 1.0, gains: tuple = (1.0, 1.0)) -> Image.Image:
    """Static, evenly lit seedling tray: dark soil with fixed fine texture + a grid of seedlings."""
    import numpy as np

    key = (int(width), int(height))
    base = _TRAY_CACHE.get(key)
    if base is None:
        rng = np.random.default_rng(1234)  # fixed texture: identical in every frame
        tex = rng.normal(0.0, 6.0, size=(height, width, 1))
        soil = np.array([96.0, 78.0, 62.0]) + tex
        img = Image.fromarray(np.clip(soil, 0, 255).astype(np.uint8))
        d = ImageDraw.Draw(img)
        nx, ny = 8, 5
        r = max(2.0, min(width / nx, height / ny) * 0.18)
        for j in range(ny):
            for i in range(nx):
                cx, cy = (i + 0.5) * width / nx, (j + 0.5) * height / ny
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(70, 150, 55))
        base = np.asarray(img).astype(np.float32)
        if len(_TRAY_CACHE) > 8:
            _TRAY_CACHE.clear()
        _TRAY_CACHE[key] = base
    mul = np.array([brightness * gains[0], brightness, brightness * gains[1]], dtype=np.float32)
    return Image.fromarray(np.clip(base * mul, 0, 255).astype(np.uint8))


def _apply_mock_scene(img: Image.Image, scene: dict, cam_cfg: dict, t: float) -> Image.Image:
    """Uneven light, grow-light flicker banding, glare spots, sensor noise and frame shake."""
    import numpy as np

    w, h = img.size
    a = np.asarray(img).astype(np.float32)
    g = scene.get("gradient")
    if g:
        side, drop = str(g.get("side", "right")), float(g.get("drop", 0.35))
        x = np.linspace(0.0, 1.0, w)[None, :]
        y = np.linspace(0.0, 1.0, h)[:, None]
        ramp = np.zeros((h, w), np.float32)
        parts = 0
        for word, r in (("right", x), ("left", 1 - x), ("bottom", y), ("top", 1 - y)):
            if word in side:
                ramp = ramp + r
                parts += 1
        if parts:
            a *= (1.0 - drop * ramp / parts)[..., None]
    f = scene.get("flicker")
    if f:
        exp = cam_cfg.get("exposure", {})
        e_s = (float(exp.get("exposure_time_us", 20000)) if exp.get("mode") == "manual" else 15000.0) / 1e6
        hz, depth = float(f.get("hz", 100.0)), float(f.get("depth", 0.5))
        t_row = t + np.arange(h, dtype=np.float64) / h * float(f.get("readout_s", 0.03))
        # each row integrates the light over its exposure: amplitude * sinc(hz * exposure)
        m = 1.0 + depth * np.sinc(hz * e_s) * np.sin(2 * np.pi * hz * (t_row + e_s / 2))
        a *= m.astype(np.float32)[:, None, None]
    for box in scene.get("glare") or ():
        x0, y0, bw, bh = (float(v) for v in box)
        a[int(y0 * h):int(round((y0 + bh) * h)), int(x0 * w):int(round((x0 + bw) * w))] = 255.0
    sigma = scene.get("noise", 3.0 if scene.get("base") == "tray" else 0)  # tray: plant-like noise
    rng = np.random.default_rng()
    if sigma:
        a += rng.normal(0.0, float(sigma), size=(h, w, 1)).astype(np.float32)
    out = np.clip(np.rint(a), 0, 255).astype(np.uint8)
    shake = scene.get("shake")
    if shake:
        amp = int(round(float(shake)))
        dy, dx = (int(v) for v in rng.integers(-amp, amp + 1, size=2))
        out = np.roll(out, (dy, dx), axis=(0, 1))
    return Image.fromarray(out)


class MockCamera(Camera):
    """Synthetic camera for development and tests (no hardware needed)."""

    mock = True
    LIVE_FPS = 10.0
    # Calibration settle simulation (short, so tests stay fast).
    FRAME_S = 0.01
    SETTLE_WINDOW_S = 0.1
    SETTLE_TIMEOUT_S = 0.6

    def __init__(self):
        super().__init__()
        self._stream_thread = None
        self._stream_stop = threading.Event()
        self._af_lens = 2.1  # simulated true focus distance of the plant (dioptres)
        # Simulated room light (1.0 = lights on, ~0.02 = lights off). Tests/dev can change it;
        # TRELLIS_MOCK_LIGHT sets the start value.
        self.scene_light = float(os.environ.get("TRELLIS_MOCK_LIGHT", "1.0"))
        # A blown-out lamp / reflection in the frame (tests the clipping warning);
        # TRELLIS_MOCK_HOT=1 turns it on at start.
        self.hot_spot = os.environ.get("TRELLIS_MOCK_HOT", "") not in ("", "0")
        # AE/AWB convergence during calibration: time constant of the simulated settling, or
        # never_settle=True for a flickering light where AE/AWB keep hunting.
        self.settle_tau_s = 0.02
        self.never_settle = False
        self.configure_count = 0
        self.reconfigure_count = 0
        self._config_key = None
        # Extra per-frame Gaussian sensor noise (sigma, 0-255 scale) added to captured frames,
        # on top of render_plant's +-5 noise. Tests raise it to measure frame averaging.
        self.noise_sigma = float(os.environ.get("TRELLIS_MOCK_NOISE", "0") or 0)
        self.frames_grabbed = 0  # full-resolution frames produced by capture() (tests)
        self._raw_active = False
        # Synthetic picture-quality problems for image_checks.py (tests / dev demos), see
        # parse_mock_scene(); TRELLIS_MOCK_SCENE="tray,glare,gradient,flicker,shake,noise=6".
        self.quality_scene = parse_mock_scene(os.environ.get("TRELLIS_MOCK_SCENE", ""))
        # Focus tools: simulated mount tilt (the in-focus lens position changes by this many
        # dioptres from the left edge to the right edge; shown on the "tray" scene), a camera
        # without focus motor (HQ Camera) and the focus sweep's temporary lens position.
        self.focus_tilt = 0.0
        self.lens_motor = True
        self._lens_override = None
        # Rendering a simulated 12 MP frame can take seconds on a slow machine: a generous frame
        # deadline so --mock never reports a fake camera timeout (tests set short ones + .hang).
        self.frame_timeout_s = 60.0

    @property
    def raw_supported(self) -> bool:
        return self._raw_active

    def configure(self, cam_cfg: dict, live_cfg: dict) -> None:
        with self._lock:
            self._raw_active = bool((cam_cfg.get("raw") or {}).get("enabled"))
            key = (tuple(cam_cfg.get("resolution", (4608, 2592))), bool(cam_cfg.get("hflip")),
                   bool(cam_cfg.get("vflip")), (live_cfg.get("width"), live_cfg.get("height")),
                   self._raw_active)
            if key != self._config_key:
                self.reconfigure_count += 1
                self._config_key = key
            self._cam_cfg = copy.deepcopy(cam_cfg)
            self._live_cfg = copy.deepcopy(live_cfg)
            self.configure_count += 1

    # -- simulated scene / metadata --------------------------------------------
    def _scene_params(self, cam_cfg: dict):
        exp = cam_cfg.get("exposure", {})
        wb = cam_cfg.get("white_balance", {})
        focus = cam_cfg.get("focus", {})
        brightness = 1.0
        if exp.get("mode") == "manual":
            ev = float(exp.get("exposure_time_us", 20000)) * float(exp.get("analogue_gain", 1.0))
            brightness = max(0.1, min(3.0, ev / 15000.0))
        gains = (1.0, 1.0)
        if wb.get("mode") == "manual":
            g = wb.get("colour_gains", [2.0, 1.6])
            gains = (float(g[0]) / 2.05, float(g[1]) / 1.58)
        blur = 0.0
        lens = self._lens_now(cam_cfg)
        if lens is not None:
            blur = abs(lens - self._af_lens) * 3.0
        # Auto exposure compensates for dim light (up to a limit); locked exposure does not.
        light = self.scene_light if exp.get("mode") == "manual" else min(1.0, self.scene_light * 8)
        return brightness * light, gains, blur

    def _metadata(self, cam_cfg: dict, frame_time: float) -> dict:
        exp = cam_cfg.get("exposure", {})
        wb = cam_cfg.get("white_balance", {})
        focus = cam_cfg.get("focus", {})
        jitter = random.uniform(-0.02, 0.02)
        if exp.get("mode") == "manual":
            et, ag = int(exp.get("exposure_time_us", 20000)), float(exp.get("analogue_gain", 1.0))
        else:
            et, ag = int(15000 * (1 + jitter)), round(1.25 * (1 + jitter), 4)
        if wb.get("mode") == "manual":
            cg = [float(x) for x in wb.get("colour_gains", [2.0, 1.6])]
        else:
            cg = [round(2.05 + jitter, 4), round(1.58 - jitter, 4)]
        lens = self._lens_now(cam_cfg)
        lens = lens if lens is not None else round(self._af_lens + jitter, 4)
        # Focus figure of merit (contrast): peaks at the true focus, falls off with the error.
        err = abs(lens - self._af_lens)
        fom = int((150 + 1650 * math.exp(-((err / 0.25) ** 2))) * (1 + jitter))
        return {
            "SensorTimestamp": time.monotonic_ns(),
            "ExposureTime": et,
            "AnalogueGain": ag,
            "DigitalGain": 1.0,
            "ColourGains": cg,
            "ColourTemperature": int(4800 * (1 - jitter)),
            "Lux": round(420.0 * self.scene_light * (1 + jitter), 2),
            "LensPosition": lens,
            "AfState": 2,
            "FocusFoM": fom,
            "SensorTemperature": round(38.0 + jitter * 50, 1),
            "FrameDuration": 69669,
            "ScalerCrop": [0, 0, 4608, 2592],
            "FrameWallTime": frame_time,
        }

    def _lens_now(self, cam_cfg: dict):
        """Lens position of the simulated optics: the focus sweep's override, a locked (manual)
        lens, or None (autofocus: sharp at the centre)."""
        if self._lens_override is not None:
            return float(self._lens_override)
        focus = cam_cfg.get("focus", {})
        if focus.get("mode") == "manual":
            return float(focus.get("lens_position", 2.0))
        return None

    def _focus_blur_strips(self, cam_cfg: dict, n: int = 8) -> list:
        lens = self._lens_now(cam_cfg)
        lens = self._af_lens if lens is None else lens
        return [abs(lens - (self._af_lens + self.focus_tilt * ((k + 0.5) / n - 0.5))) * 3.0 for k in range(n)]

    def _render(self, width: int, height: int, cam_cfg: dict, noise: bool = True, t=None) -> Image.Image:
        brightness, gains, blur = self._scene_params(cam_cfg)
        t = time.time() if t is None else t
        label = "MOCK  " + datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
        scene = self.quality_scene or {}
        if scene.get("base") == "tray":
            img = _defocus_strips(_render_tray(width, height, brightness, gains), self._focus_blur_strips(cam_cfg))
        else:
            img = render_plant(width, height, t, brightness, gains, blur, noise and "noise" not in scene, label)
        if scene:
            img = _apply_mock_scene(img, scene, cam_cfg, t)
        if self.hot_spot:  # saturated lamp / reflection, ~6% of the frame
            d = ImageDraw.Draw(img)
            d.ellipse([width * 0.70, height * 0.12, width * 0.92, height * 0.47], fill=(255, 255, 255))
        if cam_cfg.get("hflip"):
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if cam_cfg.get("vflip"):
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
        return img

    # -- interface -------------------------------------------------------------
    def _frame_array(self, w: int, h: int, cam_cfg: dict):
        """One simulated full-resolution frame as a uint8 (H, W, 3) array."""
        import numpy as np

        self.frames_grabbed += 1
        arr = np.asarray(self._render(w, h, cam_cfg))
        if self.noise_sigma > 0:
            rng = np.random.default_rng()
            noisy = arr.astype(np.float32) + rng.normal(0.0, self.noise_sigma, size=(h, w, 1)).astype(np.float32)
            arr = np.clip(np.rint(noisy), 0, 255).astype(np.uint8)
        return arr

    def capture(self, path: Path, quality: int, frames: int = 1, raw_path=None, check_first=None):
        import numpy as np

        frames = max(1, min(int(frames), MAX_AVERAGE_FRAMES))
        mds, times = [], []
        with self._locked(self.capture_lock_wait_s):
            if self._cam_cfg is None:
                raise RuntimeError("camera not configured")
            cam_cfg = copy.deepcopy(self._cam_cfg)
            w, h = (int(v) for v in cam_cfg.get("resolution", [4608, 2592]))
            times.append(time.time())
            mds.append(self._metadata(cam_cfg, times[0]))
            first = self._bounded(self._frame_array, w, h, cam_cfg)
            if check_first is not None:
                preview = Image.fromarray(np.ascontiguousarray(first[::8, ::8]))
                md0 = json_safe(mds[0])
                reason = check_first(preview, md0)
                if reason:
                    raise CaptureAborted(reason, md0, preview)
            raw_img = Image.fromarray(first) if raw_path is not None and self._raw_active else None
            if frames == 1:
                array = first
            else:
                acc = first.astype(np.uint16)
                del first
                for _ in range(frames - 1):
                    time.sleep(self.FRAME_S)  # simulated frame interval
                    times.append(time.time())
                    mds.append(self._metadata(cam_cfg, times[-1]))
                    np.add(acc, self._bounded(self._frame_array, w, h, cam_cfg), out=acc)
                array = _finish_average(acc, frames)
                del acc
        raw_state = None
        if raw_path is not None:
            if raw_img is None:
                raw_state = "raw stream not configured"
            else:
                try:
                    save_mock_raw(raw_img, Path(raw_path))
                    raw_state = True
                except Exception as e:
                    log.exception("writing mock raw failed")
                    raw_state = f"writing DNG failed: {e}"
        img = Image.fromarray(array)
        save_jpeg(img, path, quality)
        small = img.reduce(2) if img.width >= 2000 else img
        md = _averaging_metadata(mds, times)
        if raw_state is not None:
            md["RawSaved"] = raw_state is True
            if raw_state is not True:
                md["RawError"] = str(raw_state)
        return md, small

    def _grab_preview_jpeg(self, width: int) -> bytes:
        with self._locked():
            if self._cam_cfg is None:
                raise RuntimeError("camera not configured")
            cam_cfg = copy.deepcopy(self._cam_cfg)
            w, h = cam_cfg.get("resolution", [4608, 2592])
            width = min(int(width), int(w))
            img = self._bounded(self._render, width, max(1, round(int(h) * width / int(w))), cam_cfg)
        return _encode_jpeg(img, 85)

    def preview_image(self, width: int):
        with self._locked():
            if self._cam_cfg is None:
                raise RuntimeError("camera not configured")
            cam_cfg = copy.deepcopy(self._cam_cfg)
            w, h = cam_cfg.get("resolution", [4608, 2592])
            width = max(16, min(int(width), int(w)))
            img = self._bounded(self._render, width, max(1, round(int(h) * width / int(w))), cam_cfg)
            md = self._metadata(cam_cfg, time.time())
        return img, json_safe(md)

    def burst(self, n: int, width: int = 640, luma: bool = True, every: int = 1) -> list:
        """Consecutive simulated frames (see Camera.burst), FrameDuration apart in simulated
        sensor time, so quality_scene flicker / shake behave like a real burst."""
        import numpy as np

        n = max(1, min(int(n), MAX_BURST_FRAMES))
        width = max(16, min(int(width), MAX_BURST_WIDTH))
        every = max(1, min(int(every), MAX_BURST_EVERY))
        out = []
        with self._locked():
            if self._cam_cfg is None:
                raise RuntimeError("camera not configured")
            cam_cfg = copy.deepcopy(self._cam_cfg)
            w, h = cam_cfg.get("resolution", [4608, 2592])
            width = min(width, int(w))
            height = max(1, round(int(h) * width / int(w)))
            t0, ns0 = time.time(), time.monotonic_ns()
            for k in range(n):
                md = self._metadata(cam_cfg, t0)
                dt = k * every * md["FrameDuration"] / 1e6
                md["SensorTimestamp"] = ns0 + int(dt * 1e9)
                md["FrameWallTime"] = t0 + dt
                arr = np.asarray(self._bounded(lambda: self._render(width, height, cam_cfg, t=t0 + dt)))
                out.append((_luma_u8(arr) if luma else np.array(arr), json_safe(md)))
                time.sleep(self.FRAME_S)
        return out

    def zone_crops(self, grid: int = 3, size: int = 384):
        import numpy as np

        grid = max(1, int(grid))
        with self._locked():
            if self._cam_cfg is None:
                raise RuntimeError("camera not configured")
            cam_cfg = copy.deepcopy(self._cam_cfg)
            w, h = (int(v) for v in cam_cfg.get("resolution", [4608, 2592]))
            # render at <= 1920 px wide (a 12 MP mock frame takes seconds); crops scale with it
            k = min(1.0, 1920.0 / w)
            w, h, size = max(1, round(w * k)), max(1, round(h * k)), max(8, round(int(size) * k))
            view = np.asarray(self._bounded(self._render, w, h, cam_cfg))
            md = self._metadata(cam_cfg, time.time())
        return [[_luma_crop_f32(view, b) for b in row] for row in zone_boxes(w, h, grid, size)], json_safe(md)

    def lens_range(self):
        return (0.0, 15.0) if self.lens_motor else None

    def set_lens_override(self, lens_position) -> None:
        with self._locked():
            if lens_position is not None and not self.lens_motor:
                raise RuntimeError("this camera has no focus motor")
            self._lens_override = None if lens_position is None else float(lens_position)

    def focus_crop(self, width: int = FOCUS_CROP_SIZE[0], height: int = FOCUS_CROP_SIZE[1]):
        with self._locked():
            if self._cam_cfg is None:
                raise RuntimeError("camera not configured")
            cam_cfg = copy.deepcopy(self._cam_cfg)
            w, h = (int(v) for v in cam_cfg.get("resolution", [4608, 2592]))
            img = self._bounded(self._render, w, h, cam_cfg)
            md = self._metadata(cam_cfg, time.time())
        cw, ch = min(int(width), w), min(int(height), h)
        x0, y0 = (w - cw) // 2, (h - ch) // 2
        return _encode_jpeg(img.crop((x0, y0, x0 + cw, y0 + ch)), 92), json_safe(md)

    def calibrate(self, parts=None) -> dict:
        parts = normalize_parts(parts)
        with self._locked():
            if self._cam_cfg is None:
                raise RuntimeError("camera not configured")
            et_target = 15000 * random.uniform(0.95, 1.05)
            ag = round(random.uniform(1.1, 1.4), 3)
            r_target, b_target = random.uniform(1.9, 2.2), random.uniform(1.4, 1.7)
            lens = round(self._af_lens + random.uniform(-0.02, 0.02), 3) if "focus" in parts else None
            t0 = time.monotonic()

            def sample():
                self._bounded(time.sleep, self.FRAME_S, what="metadata")
                dt = time.monotonic() - t0
                if self.never_settle:
                    k = 0.1 * math.sin(dt * 40.0)  # flickering light: AE/AWB keep hunting
                else:
                    k = 0.3 * math.exp(-dt / max(1e-3, self.settle_tau_s))
                return {"ExposureTime": int(et_target * (1 + k)), "AnalogueGain": ag,
                        "ColourGains": [r_target * (1 + k), b_target * (1 - k)], "LensPosition": lens}

            md, settled, elapsed = wait_settled(sample, parts, window_s=self.SETTLE_WINDOW_S,
                                                timeout_s=self.SETTLE_TIMEOUT_S)
            gains = md["ColourGains"]
            return {
                "parts": list(parts),
                "exposure_time_us": md["ExposureTime"],
                "analogue_gain": md["AnalogueGain"],
                "colour_gains": [round(gains[0], 4), round(gains[1], 4)],
                "lens_position": lens,
                "focus_fom": 1800 if lens is not None else None,
                "af_success": True if lens is not None else None,
                "settled": settled,
                "settle_s": elapsed,
            }

    def _start_stream(self) -> None:
        self._stream_stop.clear()
        self._stream_thread = threading.Thread(target=self._stream_loop, name="mock-live", daemon=True)
        self._stream_thread.start()

    def _stop_stream(self) -> None:
        self._stream_stop.set()
        thread, self._stream_thread = self._stream_thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def _stream_loop(self) -> None:
        period = 1.0 / self.LIVE_FPS
        while not self._stream_stop.is_set():
            t0 = time.monotonic()
            try:
                if self._simulating_hang():  # a wedged camera delivers no live frames either
                    self._stream_stop.wait(period)
                    continue
                cam_cfg = copy.deepcopy(self._cam_cfg or {})
                live = self._live_cfg or {"width": 1280, "height": 720}
                img = self._render(int(live.get("width", 1280)), int(live.get("height", 720)), cam_cfg, noise=False)
                self._frames.write(_encode_jpeg(img, 70))
            except Exception:
                log.exception("mock live frame failed")
            self._stream_stop.wait(max(0.0, period - (time.monotonic() - t0)))

    def close(self, timeout: float = CLOSE_TIMEOUT_S) -> bool:
        self._closed = True
        self._stream_stop.set()
        got = self._lock.acquire(timeout=timeout)  # bounded, like Picamera2Camera.close()
        if got:
            self._lock.release()
        self._frames.reset()
        return got


__all__ = ["Camera", "Picamera2Camera", "MockCamera", "make_camera", "json_safe", "KEY_METADATA", "render_plant",
           "save_jpeg", "wait_settled", "normalize_parts", "CALIBRATE_PARTS", "FOCUS_CROP_SIZE",
           "CameraTimeout", "CameraBusy", "camera_http_error", "CAMERA_NOT_RESPONDING", "FAULT_FILE_NAME",
           "CaptureAborted", "MAX_AVERAGE_FRAMES", "averaging_peak_mb", "save_mock_raw",
           "MAX_BURST_FRAMES", "MAX_BURST_WIDTH", "parse_mock_scene"]
