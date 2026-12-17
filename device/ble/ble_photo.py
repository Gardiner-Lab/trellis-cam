"""Latest photo over Bluetooth: pure logic (no D-Bus), unit-tested on any OS.

The camera app (trellis-cam, localhost web UI) already knows where photos live (USB stick or
SD fallback) and keeps a small thumbnail of every photo. So the BLE service never looks at the
data directory: every poll it gets ``/api/status`` anyway; ``last_capture.thumb_url`` names the
newest thumbnail, which is fetched from the same localhost server, shrunk to <= 320 px wide
(JPEG quality ~60, typically 5-15 KB) and cached until a newer photo appears. Full-resolution
photos are never loaded (the fetch is capped at ``SOURCE_MAX_BYTES``).

Work is only done while a phone holds an authenticated session (``<PIN>:auth``), so the
camera pays nothing when nobody looks.

GATT (same service as the hotspot toggle, see README "Latest photo"):

* ``a5520005`` Photo info, read/notify, compact JSON (<= ~200 bytes):
  ``{"state":"ok","id":"1a2b3c4d","taken":"20261216T201945Z","age":812,"bytes":7342,
  "w":320,"h":180,"chunk":492,"auth":1740}``
  ``state``: ``ok`` | ``none`` (no photo yet) | ``preparing`` | ``web_down`` (camera app not
  answering and nothing cached) | ``error`` (+ ``err``) | ``auth`` (this connection has not sent
  ``<PIN>:auth``: only ``taken``/``age`` are shown). ``web":0`` = the camera app is not answering
  (the cached photo is still served). ``auth`` = seconds left in this connection's session.
  A notification means "changed, re-read".
* ``a5520006`` Photo data, read/write, needs a session (else ATT "Insufficient Authorization").
  Write a 4-byte little-endian byte offset (normally 0), then read repeatedly: every read
  returns ``id(4, LE crc32 of the JPEG) + offset(4, LE) + data`` and advances this connection's
  offset by ``len(data)``. Empty data = end of file. A changed ``id`` = a newer photo replaced
  the cached one mid-transfer: start again. Values are sized to the negotiated ATT MTU
  (``mtu - 2``, max 500 bytes) so a read is a single ATT round trip.
"""

from __future__ import annotations

import io
import json
import re
import struct
import threading
import time
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, Optional, Tuple

PHOTO_INFO_CHAR_UUID = "a5520005-27c6-44ee-8979-b973bc7a8973"  # read / notify (JSON)
PHOTO_DATA_CHAR_UUID = "a5520006-27c6-44ee-8979-b973bc7a8973"  # write offset / read chunks

PHOTO_MAX_WIDTH = 320
PHOTO_QUALITY = 60
PHOTO_MAX_BYTES = 16 * 1024  # re-encode harder above this
SOURCE_MAX_BYTES = 1 << 20  # a thumbnail is ~15-60 KB; never pull a full-res photo into memory
CHUNK_HEADER = 8  # id (4) + offset (4)
CHUNK_VALUE_MAX = 500  # <= 512 (ATT max attribute length)
INFO_MAX_BYTES = 200
RETRY_SECONDS = 60.0  # a failed preparation is retried at most this often

THUMB_URL_RE = re.compile(r"^/thumbs/\d{4}-\d{2}-\d{2}/[A-Za-z0-9_.-]+\.jpg$")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.jpg$")
_STAMP_RE = re.compile(r"(\d{8}T\d{6}Z)")


class PhotoError(RuntimeError):
    pass


class PhotoAuthError(Exception):
    """Photo data asked for without a valid session (maps to ATT Insufficient Authorization)."""


class PhotoOffsetError(ValueError):
    """Malformed offset write (maps to ATT Invalid Attribute Value Length)."""


# --------------------------------------------------------------------------- sessions


class AuthSessions:
    """Per-connection photo access granted by a correct ``<PIN>:auth``.

    Keyed by the BlueZ device object path of the connection (``options["device"]``); a
    session ends after ``minutes`` or when that device disconnects. The PIN check and its
    rate limit/lockout are the hotspot toggle's (one shared ``PinGuard``).
    """

    def __init__(self, minutes: float = 30.0, clock: Callable[[], float] = time.monotonic):
        self.seconds = max(60.0, float(minutes) * 60.0)
        self._clock = clock
        self._until: Dict[str, float] = {}

    def grant(self, key: str) -> float:
        self._until[key] = self._clock() + self.seconds
        return self.seconds

    def remaining(self, key: str) -> float:
        until = self._until.get(key)
        if until is None:
            return 0.0
        left = until - self._clock()
        if left <= 0:
            self._until.pop(key, None)
            return 0.0
        return left

    def valid(self, key: str) -> bool:
        return self.remaining(key) > 0

    def revoke(self, key: str) -> None:
        self._until.pop(key, None)

    def any_active(self) -> bool:
        now = self._clock()
        for k in [k for k, t in self._until.items() if t <= now]:
            self._until.pop(k, None)
        return bool(self._until)


# --------------------------------------------------------------------------- /api/status


@dataclass(frozen=True)
class PhotoMeta:
    url: str  # "/thumbs/<day>/<name>.jpg" on the camera web UI
    stamp: str  # "20261216T201945Z" (UTC)
    unix: Optional[float]  # capture time, epoch seconds


def _stamp_from_iso(iso: str) -> Optional[str]:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})", iso or "")
    return "".join(m.groups()[:3]) + "T" + "".join(m.groups()[3:]) + "Z" if m else None


def stamp_to_unix(stamp: str) -> Optional[float]:
    try:
        return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def extract_photo_meta(data) -> Optional[PhotoMeta]:
    """Newest photo from a /api/status object (``last_capture``), or None. Never raises."""
    try:
        rec = data.get("last_capture") if isinstance(data, dict) else None
        if not isinstance(rec, dict):
            return None
        url = rec.get("thumb_url")
        if not (isinstance(url, str) and THUMB_URL_RE.match(url)):
            day, name = str(rec.get("day") or ""), str(rec.get("file") or "").rsplit("/", 1)[-1]
            if not (_DAY_RE.match(day) and _NAME_RE.match(name)):
                return None
            url = f"/thumbs/{day}/{name}"
        if ".." in url:
            return None
        m = _STAMP_RE.search(url)
        stamp = m.group(1) if m else _stamp_from_iso(str(rec.get("timestamp_utc") or ""))
        unix = rec.get("timestamp_unix")
        if isinstance(unix, bool) or not isinstance(unix, (int, float)):
            unix = stamp_to_unix(stamp) if stamp else None
        return PhotoMeta(url=url, stamp=stamp or "", unix=float(unix) if unix is not None else None)
    except Exception:
        return None


def _parse_utc(s) -> Optional[float]:
    if not isinstance(s, str) or not s:
        return None
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def extract_schedule(data, now: float) -> Dict[str, object]:
    """Compact schedule/storage keys for the Status JSON. Never raises.

    ``sched``: ``run`` (taking photos), ``paused`` (schedule off), ``hours`` (outside the active
    hours); ``next``: seconds to the next photo; ``days``: storage days left on the active medium.
    """
    out: Dict[str, object] = {}
    try:
        if not isinstance(data, dict):
            return out
        enabled = data.get("enabled")
        if isinstance(enabled, bool):
            if not enabled:
                out["sched"] = "paused"
            elif data.get("in_active_hours") is False:
                out["sched"] = "hours"
            else:
                out["sched"] = "run"
            nxt = _parse_utc(data.get("next_capture_utc"))
            if enabled and nxt is not None:
                out["next"] = max(0, int(round(nxt - now)))
        storage = data.get("storage") if isinstance(data.get("storage"), dict) else {}
        active = storage.get("active")
        med = storage.get(active) if isinstance(active, str) else None
        days = med.get("days_remaining") if isinstance(med, dict) else None
        if isinstance(days, (int, float)) and not isinstance(days, bool) and days >= 0:
            out["days"] = int(days) if days < 999 else 999
    except Exception:
        return {}
    return out


# --------------------------------------------------------------------------- image


def shrink_jpeg(raw: bytes, max_width: int = PHOTO_MAX_WIDTH, quality: int = PHOTO_QUALITY,
                max_bytes: int = PHOTO_MAX_BYTES) -> Tuple[bytes, int, int]:
    """Re-encode a thumbnail to <= max_width px wide, aiming at <= max_bytes.

    Lowers the quality (then the size) until it fits. EXIF is dropped. Raises PhotoError if
    Pillow is missing and the source is too big to send as it is, or the image can't be read.
    """
    try:
        from PIL import Image
    except ImportError:
        if len(raw) <= max_bytes:
            return raw, 0, 0  # send the camera's thumbnail unchanged
        raise PhotoError("python3-pil missing") from None
    try:
        with Image.open(io.BytesIO(raw)) as src:
            src.draft("RGB", (max_width, max_width))  # cheap DCT downscale for big sources
            im = src.convert("RGB")
    except Exception as exc:
        raise PhotoError(f"bad image: {exc}") from None
    width = min(max_width, im.width)
    out = b""
    for scale in (1.0, 0.75, 0.5):
        w = max(16, int(width * scale))
        h = max(1, int(round(im.height * w / im.width)))
        small = im if (w, h) == im.size else im.resize((w, h), Image.LANCZOS)
        for q in (quality, 50, 40, 30):
            buf = io.BytesIO()
            small.save(buf, "JPEG", quality=q, optimize=True)
            out = buf.getvalue()
            if len(out) <= max_bytes:
                return out, w, h
    return out, w, h  # smallest we could make (still sent; only extreme images get here)


def fetch_bytes(url: str, max_bytes: int = SOURCE_MAX_BYTES, timeout: float = 3.0) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - localhost only
            data = resp.read(max_bytes + 1)
    except Exception as exc:
        raise PhotoError(f"fetch failed: {exc}") from None
    if len(data) > max_bytes:
        raise PhotoError("thumbnail too large")
    return data


def origin_of(status_url: str) -> str:
    """"http://127.0.0.1:8080/api/status" -> "http://127.0.0.1:8080"."""
    p = urllib.parse.urlsplit(status_url or "")
    return f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else ""


@dataclass(frozen=True)
class PreparedPhoto:
    source: str
    data: bytes
    crc: int
    width: int
    height: int
    stamp: str
    unix: Optional[float]

    @property
    def id(self) -> str:
        return f"{self.crc:08x}"


def chunk_size(mtu) -> int:
    """Data bytes per read: the whole value fits one ATT read response (<= MTU-2)."""
    try:
        mtu = int(mtu)
    except (TypeError, ValueError):
        mtu = 0
    value = min(CHUNK_VALUE_MAX, mtu - 2) if mtu >= 100 else CHUNK_VALUE_MAX
    return value - CHUNK_HEADER


def make_chunk(photo: Optional[PreparedPhoto], offset: int, mtu=None) -> bytes:
    if photo is None:
        return struct.pack("<II", 0, 0)
    offset = max(0, min(int(offset), len(photo.data)))
    data = photo.data[offset:offset + chunk_size(mtu)]
    return struct.pack("<II", photo.crc, offset) + data


def parse_offset(payload: bytes) -> int:
    if len(payload) != 4:
        raise PhotoOffsetError("expected a 4-byte little-endian offset")
    return struct.unpack("<I", payload)[0]


# --------------------------------------------------------------------------- service


class PhotoService:
    """Sessions, the cached small JPEG and per-connection read offsets.

    Thread model: ``update_from_status`` / ``prepare`` run on the Worker thread (HTTP + Pillow);
    everything else on the GLib thread. One lock guards the shared state; the slow work is done
    outside it.
    """

    def __init__(
        self,
        status_url: str = "",
        session_minutes: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        fetch: Optional[Callable[[str], bytes]] = None,
        encode: Callable[[bytes], Tuple[bytes, int, int]] = shrink_jpeg,
    ):
        self.origin = origin_of(status_url)
        self.sessions = AuthSessions(session_minutes, clock)
        self._clock = clock
        self._wall = wall_clock
        self._fetch = fetch or fetch_bytes
        self._encode = encode
        self._lock = threading.Lock()
        self.meta: Optional[PhotoMeta] = None
        self.web_ok: Optional[bool] = None  # None = never asked
        self.schedule: Dict[str, object] = {}
        self._sched_at = 0.0  # wall clock when ``schedule`` was computed
        self.photo: Optional[PreparedPhoto] = None
        self.error: Optional[str] = None
        self._error_source: Optional[str] = None
        self._error_at = -1e18
        self._offsets: Dict[str, int] = {}
        self._wanted = False  # an auth asked for a fresh photo before the next poll

    # ---- worker side
    def update_from_status(self, data: Optional[dict]) -> bool:
        """Take the newest photo + schedule from one /api/status result; prepare the small
        JPEG if someone is authenticated. Returns True if the photo info changed."""
        now = self._wall()
        meta = extract_photo_meta(data)
        sched = extract_schedule(data, now)
        with self._lock:
            before = self._info_key()
            self.web_ok = data is not None
            if data is not None:  # web UI down: keep the last known photo
                self.meta = meta
                self.schedule, self._sched_at = sched, now
            changed = self._info_key() != before
        if self.sessions.any_active() or self._wanted:
            changed = self.prepare() or changed
        return changed

    def prepare(self) -> bool:
        """Make the cached small JPEG match ``meta``. Returns True if the info changed."""
        with self._lock:
            self._wanted = False
            meta = self.meta
            if meta is None or not self.origin:
                return False
            if self.photo is not None and self.photo.source == meta.url:
                return False
            if self._error_source == meta.url and self._clock() - self._error_at < RETRY_SECONDS:
                return False
            before = self._info_key()
        try:
            raw = self._fetch(self.origin + meta.url)
            data, w, h = self._encode(raw)
            photo = PreparedPhoto(meta.url, data, zlib.crc32(data) & 0xFFFFFFFF, w, h, meta.stamp, meta.unix)
            err = None
        except Exception as exc:  # PhotoError or anything unexpected: never break BLE
            photo, err = None, str(exc)
        with self._lock:
            if photo is not None:
                self.photo, self.error, self._error_source = photo, None, None
            else:
                self.error, self._error_source, self._error_at = err, meta.url, self._clock()
            return self._info_key() != before

    def want_photo(self) -> None:
        self._wanted = True

    # ---- GLib side
    def grant(self, device: str) -> float:
        with self._lock:
            self._offsets[device] = 0
            return self.sessions.grant(device)

    def forget(self, device: str) -> None:
        """The connection went away: end its session."""
        with self._lock:
            self.sessions.revoke(device)
            self._offsets.pop(device, None)

    def set_offset(self, device: str, payload: bytes) -> None:
        with self._lock:
            if not self.sessions.valid(device):
                raise PhotoAuthError("send <PIN>:auth first")
            self._offsets[device] = parse_offset(payload)

    def chunk(self, device: str, mtu=None) -> bytes:
        with self._lock:
            if not self.sessions.valid(device):
                raise PhotoAuthError("send <PIN>:auth first")
            off = self._offsets.get(device, 0)
            value = make_chunk(self.photo, off, mtu)
            self._offsets[device] = off + len(value) - CHUNK_HEADER
            return value

    def _state(self) -> str:
        photo, meta = self.photo, self.meta
        if meta is None:
            if photo is not None:
                return "ok"
            return "web_down" if self.web_ok is False else "none"
        if photo is not None and (photo.source == meta.url or self.web_ok is False):
            return "ok"
        if self.error and self._error_source == meta.url:
            return "error"
        return "preparing"

    def _info_key(self):
        return (self._state(), self.photo.crc if self.photo else None, self.meta, self.web_ok, self.error)

    def info_bytes(self, device: Optional[str] = None, mtu=None) -> bytes:
        with self._lock:
            authed = device is not None and self.sessions.valid(device)
            now = self._wall()
            state = self._state()
            d: Dict[str, object] = {"state": state if authed else "auth"}
            shown = self.photo if (authed and state == "ok") else None
            stamp = shown.stamp if shown else (self.meta.stamp if self.meta else None)
            unix = shown.unix if shown else (self.meta.unix if self.meta else None)
            if stamp:
                d["taken"] = stamp
            if unix is not None:
                d["age"] = max(0, int(round(now - unix)))
            if shown is not None:
                d.update({"id": shown.id, "bytes": len(shown.data), "w": shown.width, "h": shown.height,
                          "chunk": chunk_size(mtu)})
            if authed:
                d["auth"] = int(self.sessions.remaining(device))
                if state == "error" and self.error:
                    d["err"] = self.error[:40]
            if self.web_ok is False:
                d["web"] = 0
            out = json.dumps(d, separators=(",", ":")).encode("utf-8")
            if len(out) > INFO_MAX_BYTES:
                d.pop("err", None)
                out = json.dumps(d, separators=(",", ":")).encode("utf-8")
            return out

    def status_fields(self) -> Dict[str, object]:
        """Keys for the 180-byte Status JSON (format_status drops them first when short)."""
        with self._lock:
            d: Dict[str, object] = {}
            if self.web_ok is False:
                d["web"] = 0
            if self.meta is not None and self.meta.stamp:
                d["photo"] = self.meta.stamp
                if self.meta.unix is not None:
                    d["photo_age"] = max(0, int(round(self._wall() - self.meta.unix)))
            d.update(self.schedule)
            if "next" in d:  # count down between polls
                d["next"] = max(0, int(d["next"]) - int(self._wall() - self._sched_at))
            return d
