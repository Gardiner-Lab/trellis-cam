"""Pure logic for the Trellis BLE hotspot toggle.

Nothing in this module imports D-Bus, GLib or BlueZ, so it can be unit-tested on any
OS (including Windows). The BlueZ/D-Bus glue lives in ``ble_dbus.py`` and is only
imported when the daemon actually starts on the Pi.

Contents:
  * UUIDs + wire protocol constants
  * ``BleConfig`` / ``load_config``   - /etc/trellis/ble.conf (INI)
  * ``parse_command``                 - "<PIN>:on|off|toggle" payload parsing
  * ``PinGuard``                      - constant-time PIN check + lockout rate limiting
  * ``AutoOffTimer``                  - "hotspot off after N idle minutes"
  * ``format_status``                 - compact JSON, hard size limit
  * ``extract_alert``                 - most severe storage alert from /api/status, short form
  * ``HotspotBackend`` / ``NmHotspot``- the only code that touches nmcli/iw/hotspot.sh
  * ``Controller``                    - ties it together; ``Worker`` runs it off the GLib loop
  * latest photo over BLE (sessions, small JPEG, chunks): ``ble_photo.py``
"""

from __future__ import annotations

import configparser
import hmac
import json
import logging
import os
import queue
import re
import socket
import subprocess
import threading
import time
import unicodedata
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from ble_photo import PHOTO_DATA_CHAR_UUID, PHOTO_INFO_CHAR_UUID, PhotoService  # noqa: F401 - re-exported

log = logging.getLogger("trellis-ble")

# --------------------------------------------------------------------------- protocol

# Custom 128-bit UUIDs (random v4 base a552xxxx-27c6-44ee-8979-b973bc7a8973).
SERVICE_UUID = "a5520001-27c6-44ee-8979-b973bc7a8973"
HOTSPOT_CHAR_UUID = "a5520002-27c6-44ee-8979-b973bc7a8973"  # read / write / notify
STATUS_CHAR_UUID = "a5520003-27c6-44ee-8979-b973bc7a8973"  # read (JSON)
RESULT_CHAR_UUID = "a5520004-27c6-44ee-8979-b973bc7a8973"  # read / notify (last command result)

COMMANDS = ("on", "off", "toggle")  # hotspot commands
AUTH_COMMAND = "auth"  # "<PIN>:auth": unlock the photo characteristics for this connection
PHOTO_JOB = "\x00photo"  # Worker job: fetch /api/status now and prepare the small JPEG
# Hotspot characteristic values.
STATE_ON = "on"
STATE_OFF = "off"
STATE_STARTING = "starting"
STATE_STOPPING = "stopping"
STATE_UNKNOWN = "unknown"

STATUS_MAX_BYTES = 180  # fits one ATT read at MTU 185 (iOS default); BlueZ also serves long reads
MAX_PAYLOAD_BYTES = 64
PIN_RE = re.compile(r"^[0-9A-Za-z]{4,16}$")
RESULT_MAX_BYTES = 64

DEFAULT_CONFIG_PATH = "/etc/trellis/ble.conf"
# Touched by trellis-net ("hotspot on" from the web UI), removed by its "hotspot off". A hotspot
# switched on from the web is persistent: Bluetooth auto-off never turns it off, even if a
# Bluetooth "on" started the current session. /run is a tmpfs, so a reboot clears it.
WEB_HOTSPOT_MARKER = "/run/trellis/hotspot-web-on"


def web_marker_mtime(path: str = WEB_HOTSPOT_MARKER) -> Optional[float]:
    """Wall-clock time the web UI last switched the hotspot on, or None."""
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


# --------------------------------------------------------------------------- config


class ConfigError(ValueError):
    pass


@dataclass
class BleConfig:
    pin: str
    name: str = ""  # empty -> derived from hostname
    adapter: str = "hci0"
    connection: str = "trellis-hotspot"
    interface: str = "wlan0"
    hotspot_script: str = "/opt/trellis-cam/hotspot.sh"  # empty or missing -> nmcli directly
    trellis_config: str = ""  # passed to hotspot.sh as TRELLIS_CONFIG (default SSID lookup)
    auto_off_minutes: float = 30.0  # 0 disables
    poll_seconds: float = 15.0
    max_failures: int = 5
    lockout_seconds: float = 60.0
    max_lockout_seconds: float = 3600.0
    status_url: str = "http://127.0.0.1/api/status"  # empty -> no capture count
    encryption: bool = False  # require an encrypted (Just Works paired) link
    set_alias: bool = True  # set the adapter Alias (GAP device name) to `name`
    photo_session_minutes: float = 30.0  # photo access after "<PIN>:auth" (ends on disconnect too)

    @property
    def advertised_name(self) -> str:
        return self.name or default_name()


def default_name(hostname: Optional[str] = None) -> str:
    host = (hostname if hostname is not None else socket.gethostname()).split(".")[0]
    host = re.sub(r"[^A-Za-z0-9_-]", "", host) or "cam"
    if host.lower().startswith("trellis"):
        return host[:24]
    return ("Trellis-" + host)[:24]


def _getbool(sec: configparser.SectionProxy, key: str, default: bool) -> bool:
    try:
        return sec.getboolean(key, fallback=default)
    except ValueError as exc:
        raise ConfigError(f"{key}: expected yes/no ({exc})") from None


def _getnum(sec: configparser.SectionProxy, key: str, default, cast=float, minimum=0):
    raw = sec.get(key, fallback=None)
    if raw is None or raw.strip() == "":
        return default
    try:
        val = cast(raw)
    except ValueError:
        raise ConfigError(f"{key}: not a number: {raw!r}") from None
    if val < minimum:
        raise ConfigError(f"{key}: must be >= {minimum}")
    return val


def parse_config_text(text: str) -> BleConfig:
    cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"), interpolation=None)
    try:
        cp.read_string(text)
    except configparser.Error as exc:
        raise ConfigError(f"cannot parse config: {exc}") from None
    if not cp.has_section("ble"):
        raise ConfigError("missing [ble] section")
    s = cp["ble"]
    pin = s.get("pin", fallback="").strip()
    if not PIN_RE.match(pin):
        raise ConfigError("pin must be 4-16 letters/digits")
    return BleConfig(
        pin=pin,
        name=s.get("name", fallback="").strip()[:24],
        adapter=s.get("adapter", fallback="hci0").strip() or "hci0",
        connection=s.get("connection", fallback="trellis-hotspot").strip() or "trellis-hotspot",
        interface=s.get("interface", fallback="wlan0").strip() or "wlan0",
        hotspot_script=s.get("hotspot_script", fallback="/opt/trellis-cam/hotspot.sh").strip(),
        trellis_config=s.get("trellis_config", fallback="").strip(),
        auto_off_minutes=_getnum(s, "auto_off_minutes", 30.0),
        poll_seconds=_getnum(s, "poll_seconds", 15.0, minimum=2),
        max_failures=_getnum(s, "max_failures", 5, cast=int, minimum=1),
        lockout_seconds=_getnum(s, "lockout_seconds", 60.0, minimum=1),
        max_lockout_seconds=_getnum(s, "max_lockout_seconds", 3600.0, minimum=1),
        status_url=s.get("status_url", fallback="http://127.0.0.1/api/status").strip(),
        encryption=_getbool(s, "encryption", False),
        set_alias=_getbool(s, "set_alias", True),
        photo_session_minutes=_getnum(s, "photo_session_minutes", 30.0, minimum=1),
    )


def load_config(path: str = DEFAULT_CONFIG_PATH) -> BleConfig:
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from None
    return parse_config_text(text)


# --------------------------------------------------------------------------- commands


class CommandError(Exception):
    """A rejected write. ``kind`` maps to a BlueZ error in ble_dbus."""

    FORMAT = "format"
    PIN = "pin"
    LOCKED = "locked"
    BUSY = "busy"

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


def to_bytes(value) -> bytes:
    """Accept bytes, bytearray, str or a sequence of ints (dbus.Array of dbus.Byte)."""
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("utf-8")
    return bytes(bytearray(int(b) for b in value))


def parse_command(payload) -> Tuple[str, str]:
    """Parse ``b"<PIN>:<cmd>"`` -> (pin, cmd). Raises CommandError(FORMAT).

    Tolerates surrounding whitespace, trailing NULs / newlines (some apps add them) and
    upper-case commands. The PIN is NOT checked here.
    """
    raw = to_bytes(payload)
    if not raw or len(raw) > MAX_PAYLOAD_BYTES:
        raise CommandError(CommandError.FORMAT, "expected '<PIN>:on|off|toggle'")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise CommandError(CommandError.FORMAT, "payload is not UTF-8 text") from None
    text = text.strip().strip("\x00").strip()
    if ":" not in text:
        raise CommandError(CommandError.FORMAT, "expected '<PIN>:on|off|toggle'")
    pin, cmd = text.split(":", 1)
    pin, cmd = pin.strip(), cmd.strip().lower()
    if cmd not in COMMANDS and cmd != AUTH_COMMAND:
        raise CommandError(CommandError.FORMAT, f"unknown command {cmd[:10]!r}")
    if not pin:
        raise CommandError(CommandError.FORMAT, "missing PIN")
    return pin, cmd


class PinGuard:
    """Constant-time PIN comparison with lockout.

    After ``max_failures`` consecutive wrong PINs, all writes are refused for
    ``lockout_seconds``; each further lockout doubles (capped at ``max_lockout_seconds``).
    A correct PIN resets everything. The guard is global, not per BLE address, because
    LE centrals use random, rotating addresses.
    """

    OK = "ok"
    BAD_PIN = "bad_pin"
    LOCKED = "locked"

    def __init__(
        self,
        pin: str,
        max_failures: int = 5,
        lockout_seconds: float = 60.0,
        max_lockout_seconds: float = 3600.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._pin = pin.encode("utf-8")
        self.max_failures = max(1, int(max_failures))
        self.lockout_seconds = float(lockout_seconds)
        self.max_lockout_seconds = float(max_lockout_seconds)
        self._clock = clock
        self.failures = 0
        self._level = 0
        self._locked_until = 0.0

    def locked_for(self) -> float:
        return max(0.0, self._locked_until - self._clock())

    def attempts_left(self) -> int:
        return self.max_failures - self.failures

    def check(self, candidate: str) -> str:
        if self.locked_for() > 0:
            return self.LOCKED  # don't even compare while locked
        if hmac.compare_digest(candidate.encode("utf-8"), self._pin):
            self.failures = 0
            self._level = 0
            return self.OK
        self.failures += 1
        if self.failures >= self.max_failures:
            duration = min(self.lockout_seconds * (2 ** self._level), self.max_lockout_seconds)
            self._locked_until = self._clock() + duration
            self._level = min(self._level + 1, 30)
            self.failures = 0
            log.warning("too many wrong PINs; locked for %.0f s", duration)
        return self.BAD_PIN


# --------------------------------------------------------------------------- auto-off


class AutoOffTimer:
    """Decides when an idle hotspot should be turned off.

    ``update()`` is called on every poll. The idle countdown starts when the hotspot is on
    and has zero associated Wi-Fi clients; any client (or the hotspot being off) resets it.
    An unknown client count (``None``) is treated as "not idle" so a broken ``iw`` never
    strands a user. ``timeout_seconds <= 0`` disables auto-off.
    """

    def __init__(self, timeout_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.timeout = float(timeout_seconds)
        self._clock = clock
        self.idle_since: Optional[float] = None

    @property
    def enabled(self) -> bool:
        return self.timeout > 0

    def reset(self) -> None:
        self.idle_since = None

    def update(self, hotspot_on: bool, clients: Optional[int]) -> bool:
        """Return True exactly when the hotspot should be turned off now."""
        if not self.enabled or not hotspot_on or clients is None or clients > 0:
            self.idle_since = None
            return False
        now = self._clock()
        if self.idle_since is None:
            self.idle_since = now
        if now - self.idle_since >= self.timeout:
            self.idle_since = None
            return True
        return False

    def remaining(self) -> Optional[float]:
        if not self.enabled or self.idle_since is None:
            return None
        return max(0.0, self.timeout - (self._clock() - self.idle_since))


# --------------------------------------------------------------------------- status


@dataclass
class HotspotInfo:
    on: bool
    ssid: Optional[str] = None
    ip: Optional[str] = None
    clients: Optional[int] = None


def format_status(
    state: str,
    info: Optional[HotspotInfo],
    captures: Optional[int] = None,
    off_in: Optional[float] = None,
    max_bytes: int = STATUS_MAX_BYTES,
    alert: Optional["StorageAlert"] = None,
    extra: Optional[dict] = None,
) -> bytes:
    """Compact UTF-8 JSON, guaranteed <= max_bytes.

    Optional keys are dropped (least important first) and then the SSID is truncated if
    the payload would be too long. A storage ``alert`` outlives all of them: it sits right
    after ``hotspot`` (so it is also in a short, MTU-truncated notification) and is only
    shortened - never below its level letter - if even an empty SSID does not fit.

    ``extra`` (from ble_photo.PhotoService.status_fields): ``web`` (0 = camera app not
    answering), ``photo`` (newest photo, "20261216T201945Z" UTC), ``photo_age`` (s), ``sched``
    (run/paused/hours), ``next`` (s to the next photo), ``days`` (storage days left). They go
    first when space is short (``web`` last of them).
    """
    d = {"hotspot": state}
    if alert is not None and alert.text:
        d["alert"] = alert.text
        if alert.count > 1:
            d["alerts"] = int(alert.count)
    if info is not None:
        if info.ssid is not None:
            d["ssid"] = info.ssid
        if info.ip:
            d["ip"] = info.ip
        if info.clients is not None:
            d["clients"] = int(info.clients)
    if captures is not None:
        d["captures"] = int(captures)
    if off_in is not None:
        d["off_in"] = int(round(off_in))
    for key in ("web", "photo", "photo_age", "next", "sched", "days"):
        if extra and extra.get(key) is not None:
            d[key] = extra[key]

    def enc(obj) -> bytes:
        return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    out = enc(d)
    for key in ("alerts", "off_in", "days", "next", "sched", "photo_age", "captures", "photo", "clients", "ip",
                "web"):
        if len(out) <= max_bytes:
            return out
        d.pop(key, None)
        out = enc(d)
    while len(out) > max_bytes and d.get("ssid"):
        d["ssid"] = d["ssid"][:-1]
        out = enc(d)
    # Only for tiny max_bytes: shorten the alert text, but keep "<letter>:".
    while len(out) > max_bytes and len(d.get("alert", "")) > 2:
        d["alert"] = d["alert"][:-1]
        out = enc(d)
    if len(out) > max_bytes:  # absurdly small max_bytes
        out = enc({"hotspot": state})[:max_bytes]
    return out


def clip_result(text: str) -> bytes:
    return text.encode("utf-8")[:RESULT_MAX_BYTES]


# --------------------------------------------------------------------------- backend


class HotspotBackend:
    """Interface. Implementations may block (they are only called from the Worker)."""

    def info(self) -> HotspotInfo:  # pragma: no cover - interface
        raise NotImplementedError

    def up(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def down(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class BackendError(RuntimeError):
    pass


Runner = Callable[..., "subprocess.CompletedProcess"]


def _nm_unescape(s: str) -> str:
    return s.replace("\\:", ":").replace("\\\\", "\\")


def parse_active_connections(text: str) -> List[Tuple[str, str]]:
    """Parse ``nmcli -t -f NAME,STATE connection show --active`` -> [(name, state)]."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # NAME may contain escaped colons ("\:"); STATE never contains a colon.
        m = re.match(r"^(.*?)(?<!\\):([a-z-]+)$", line)
        if m:
            out.append((_nm_unescape(m.group(1)), m.group(2)))
    return out


def count_stations(iw_station_dump: str) -> int:
    return sum(1 for line in iw_station_dump.splitlines() if line.startswith("Station "))


def first_ipv4(nm_value: str) -> Optional[str]:
    """'10.42.0.1/24 | 10.0.0.2/8' -> '10.42.0.1'."""
    for part in re.split(r"[|,\s]+", nm_value.strip()):
        if part:
            return part.split("/")[0]
    return None


class NmHotspot(HotspotBackend):
    """Hotspot control via NetworkManager (optionally through device/hotspot.sh).

    State is always read from nmcli (so it also reflects changes made by the web UI or
    by hand). On/off is plain ``nmcli connection up|down <name>`` on a connection that
    ``hotspot.sh up`` (or ``install.sh --hotspot``) created beforehand: Bluetooth never
    creates or renames the hotspot, and "off" keeps autoconnect so a reboot restores it.
    ``script``/``trellis_config`` are accepted for config compatibility but unused.
    """

    def __init__(
        self,
        connection: str = "trellis-hotspot",
        interface: str = "wlan0",
        script: str = "",
        runner: Optional[Runner] = None,
        timeout: float = 90.0,
        trellis_config: str = "",
        exists: Callable[[str], bool] = os.path.isfile,
    ):
        self.connection = connection
        self.interface = interface
        self.script = script
        self.trellis_config = trellis_config
        self.timeout = timeout
        self._run = runner or subprocess.run
        self._exists = exists
        self._warned = False

    def _script(self) -> str:
        if self.script and self._exists(self.script):
            return self.script
        if self.script and not self._warned:
            log.warning("hotspot script %s not found; using nmcli directly", self.script)
            self._warned = True
        return ""

    def _env(self) -> Optional[dict]:
        env = dict(os.environ)
        env["WIFI_IFACE"] = self.interface
        if self.trellis_config:
            env["TRELLIS_CONFIG"] = self.trellis_config
        return env

    def _cmd(self, args: Sequence[str], check: bool = True, timeout: Optional[float] = None,
             env: Optional[dict] = None) -> str:
        kwargs = {"env": env} if env is not None else {}
        try:
            cp = self._run(
                list(args),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=timeout or self.timeout,
                **kwargs,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BackendError(f"{args[0]}: {exc}") from None
        if check and cp.returncode != 0:
            err = (cp.stderr or cp.stdout or "").strip().splitlines()
            raise BackendError(f"{os.path.basename(args[0])} exit {cp.returncode}: {err[-1] if err else ''}")
        return cp.stdout or ""

    def _state(self) -> Optional[str]:
        out = self._cmd(["nmcli", "-t", "-f", "NAME,STATE", "connection", "show", "--active"], timeout=10)
        for name, state in parse_active_connections(out):
            if name == self.connection:
                return state
        return None

    def _ssid(self) -> Optional[str]:
        try:
            return self._cmd(
                ["nmcli", "-g", "802-11-wireless.ssid", "connection", "show", self.connection], timeout=10
            ).strip() or None
        except BackendError:
            return None  # connection not created yet

    def info(self) -> HotspotInfo:
        state = self._state()
        on = state == "activated"
        ip = None
        clients: Optional[int] = None
        ssid = self._ssid()
        if on:
            try:
                ip = first_ipv4(
                    self._cmd(["nmcli", "-g", "IP4.ADDRESS", "connection", "show", self.connection], timeout=10)
                )
            except BackendError:
                pass
            try:
                clients = count_stations(
                    self._cmd(["iw", "dev", self.interface, "station", "dump"], timeout=10)
                )
            except BackendError as exc:
                log.warning("cannot count Wi-Fi clients: %s", exc)
        else:
            clients = 0
        return HotspotInfo(on=on, ssid=ssid, ip=ip, clients=clients)

    def up(self) -> None:
        # Only start a hotspot that was set up beforehand (install.sh --hotspot or
        # `hotspot.sh up` over SSH). Creating one here would generate a random Wi-Fi
        # password that nobody ever sees.
        if self._ssid() is None:
            raise BackendError("hotspot not set up (run hotspot.sh up)")  # fits the 64-byte result
        self._cmd(["nmcli", "connection", "up", self.connection])

    def down(self) -> None:
        if self._state() is None:
            return  # already down; `nmcli connection down` would fail
        # Plain `nmcli connection down` (not `hotspot.sh down`): the hotspot stays enabled
        # for autoconnect, so a power cycle always brings it back and the camera can never
        # become unreachable because of Bluetooth. NetworkManager will not auto-reconnect a
        # connection the user took down until the next boot.
        self._cmd(["nmcli", "connection", "down", self.connection])


STATUS_FETCH_MAX_BYTES = 1 << 20  # /api/status grew past 64 KiB-safe territory (storage, auto_adjust)


def fetch_status(url: str, timeout: float = 2.0) -> Optional[dict]:
    """Best-effort GET of the trellis web UI's /api/status (one request per poll).

    Returns the parsed JSON object, or None on any problem (no URL, web UI down, timeout,
    not JSON, not an object). Never raises: the BLE service must not care.
    """
    if not url:
        return None
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - localhost only
            data = json.loads(resp.read(STATUS_FETCH_MAX_BYTES).decode("utf-8"))
    except Exception:  # web UI down, timeout, not JSON, ...
        return None
    return data if isinstance(data, dict) else None


def fetch_capture_count(url: str, timeout: float = 2.0) -> Optional[int]:
    """Best-effort capture count from the trellis web UI's /api/status."""
    return extract_capture_count(fetch_status(url, timeout))


def extract_capture_count(data) -> Optional[int]:
    if not isinstance(data, dict):
        return None
    for key in ("capture_count", "captures_total", "total_captures", "captures", "count", "captures_today"):
        val = data.get(key)
        if isinstance(val, bool):
            continue
        if isinstance(val, int):
            return val
        if isinstance(val, dict):  # e.g. {"captures": {"total": 12, "today": 3}}
            for sub in ("total", "count", "today"):
                if isinstance(val.get(sub), int) and not isinstance(val.get(sub), bool):
                    return val[sub]
    return None


# --------------------------------------------------------------------------- storage alerts
#
# /api/status carries ``storage.alerts``: [{level: "warning"|"critical", code, message, since,
# ...details}]. BLE shows only the most severe one, as a short ASCII string
# "<letter>:<text>" (letter "!" = critical, "w" = warning), e.g. "!:USB full>SD 3d RAW off".
# Older web UIs without ``alerts`` are mapped from storage.error / storage.warning /
# storage.raw_warning / storage_warning.

ALERT_MAX_BYTES = 40
LEVEL_CRITICAL = "!"
LEVEL_WARNING = "w"

# Lower rank = more severe, for alerts of the same level.
_CODE_RANK = {
    "all_full": 0, "sd_full": 1, "sd_reserve": 1, "sd_reserve_reached": 1, "usb_full": 2,
    "usb_required": 3, "usb_missing": 4, "sd_nearly_full": 5, "sd_low": 5, "usb_nearly_full": 6,
    "raw_paused": 7,
}

_ASCII_MAP = {
    "—": "-", "–": "-", "−": "-", "→": ">", "…": "...", "≈": "~",
    "‘": "'", "’": "'", "“": "'", "”": "'", '"': "'", "\\": "/", "·": "-",
}


@dataclass(frozen=True)
class StorageAlert:
    text: str  # "<letter>:<short text>", ASCII, <= ALERT_MAX_BYTES
    count: int = 1  # active alerts in total
    message: str = ""  # full message of the selected alert (CLI only, never sent over BLE)
    level: str = "warning"

    @property
    def critical(self) -> bool:
        return self.text.startswith(LEVEL_CRITICAL + ":")


def to_ascii(text: str) -> str:
    """Plain printable ASCII, single spaces, no JSON-escaped characters."""
    s = "".join(_ASCII_MAP.get(ch, ch) for ch in str(text))
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _num(val) -> Optional[float]:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return float(val)


def _first_num(srcs, keys) -> Optional[float]:
    for src in srcs:
        for k in keys:
            v = _num(src.get(k))
            if v is not None:
                return v
    return None


def _first_str(srcs, keys) -> str:
    for src in srcs:
        for k in keys:
            v = src.get(k)
            if isinstance(v, str) and v:
                return v.lower()
    return ""


def _fmt_left(days: Optional[float], hours: Optional[float]) -> str:
    """Time left -> "9h" / "3d"."""
    if hours is None and days is not None:
        hours = days * 24
    if hours is None or hours < 0:
        return ""
    if hours < 48:
        return f"{max(0, int(round(hours)))}h"
    return f"{int(round(hours / 24))}d"


def _level_letter(level) -> str:
    return LEVEL_CRITICAL if str(level or "").lower() in ("critical", "error", "crit") else LEVEL_WARNING


def _short_alert_text(alert: dict, storage: dict) -> str:
    """The text after "<letter>:" for one alert dict (ASCII, not yet clipped)."""
    code = str(alert.get("code") or "").lower()
    message = to_ascii(alert.get("message") or "")
    low = message.lower()
    srcs = [s for s in (alert.get("details"), alert) if isinstance(s, dict)]
    days = _first_num(srcs, ("days_left", "days_remaining", "sd_days_left", "sd_days_remaining"))
    hours = _first_num(srcs, ("hours_left", "hours_remaining"))
    if days is None and hours is None:  # "about 3 days left" / "~9 h" in the message
        m = re.search(r"(\d+(?:\.\d+)?)\s*(days?|d|hours?|h)\b", low)
        if m:
            val = float(m.group(1))
            days, hours = (val, None) if m.group(2).startswith("d") else (None, val)
    action = _first_str(srcs, ("action", "fallback", "then", "now"))
    raw_flag = next((s.get("raw_paused") for s in srcs if isinstance(s.get("raw_paused"), bool)), None)
    raw_paused = raw_flag if raw_flag is not None else bool(re.search(r"raw[^.;]*paus", low))
    skipping = "skip" in action or bool(re.search(r"skipp|not being saved|not saved|no photos", low))
    switched = any(w in action for w in ("switch", "stick", "usb")) or bool(
        re.search(r"switch|other stick|next stick|second stick", low))
    to_sd = action in ("sd", "to_sd", "saving_to_sd", "sd_fallback") or "sd" in action.split("_") or bool(
        re.search(r"sav\w* to (the )?sd|fall\w* back to (the )?sd|on the sd", low))
    if not to_sd and code == "usb_full" and storage.get("active") == "sd":
        to_sd = True
    if not skipping and code in ("usb_full", "all_full") and storage.get("active") == "none":
        skipping = True
    if raw_flag is None and to_sd and storage.get("raw_paused") is True:
        raw_paused = True
    if to_sd and days is None and hours is None and isinstance(storage.get("sd"), dict):
        days = _num(storage["sd"].get("days_remaining"))
    left = _fmt_left(days, hours)

    if code == "usb_nearly_full":
        return f"USB ~{left} left" if left else "USB nearly full"
    if code in ("sd_nearly_full", "sd_low"):
        return f"SD ~{left} left" if left else "SD nearly full"
    if code == "usb_full":
        if skipping:
            return "USB full, skipping"
        if switched and not to_sd:
            return "USB full>next stick"
        if to_sd:
            return "USB full>SD" + (f" {left}" if left else "") + (" RAW off" if raw_paused else "")
        return "USB full"
    if code == "all_full":
        return "all full, skipping"
    if code == "sd_full":
        return "SD full, skipping" if skipping else "SD full"
    if code in ("sd_reserve", "sd_reserve_reached"):
        return "SD reserve, skipping" if skipping else "SD at reserve"
    if code == "raw_paused":
        return "RAW paused, low space"
    return _legacy_short(message) if message else (code.replace("_", " ") or "storage problem")


def _legacy_short(message: str) -> str:
    """Shorten an old-style storage warning/error sentence."""
    msg = to_ascii(message)
    m = re.match(r"USB stick (.+?), saving to SD", msg)
    if m:
        return f"USB {m.group(1)}>SD"
    m = re.match(r"USB stick (.+?): photos are NOT being saved", msg)
    if m:
        return f"USB {m.group(1)}, skipping"
    m = re.match(r"USB stick required but (.+)", msg)
    if m:
        return f"USB {m.group(1)} (required)"
    if re.match(r"RAW \(DNG\) paused", msg):
        return "RAW paused, low space"
    return msg


def clip_alert(text: str, max_bytes: int = ALERT_MAX_BYTES) -> str:
    text = to_ascii(text)
    if len(text) > max_bytes:
        text = text[:max_bytes].rstrip(" ,;:>-")
    return text


def _alert_list(data: dict, storage: dict):
    for src, key in ((storage, "alerts"), (data, "storage_alerts"), (data, "alerts")):
        val = src.get(key)
        if isinstance(val, list):
            return val
    return None


def extract_alert(data) -> Optional[StorageAlert]:
    """Most severe active storage alert from a /api/status object, or None.

    Never raises: anything unexpected in the input just means "no alert".
    """
    try:
        return _extract_alert(data)
    except Exception as exc:  # malformed status must never break BLE
        log.debug("cannot parse storage alerts: %s", exc)
        return None


def _extract_alert(data) -> Optional[StorageAlert]:
    if not isinstance(data, dict):
        return None
    storage = data.get("storage") if isinstance(data.get("storage"), dict) else {}
    alerts = _alert_list(data, storage)
    cands = []  # (sort key, letter, body, message, level)
    if alerts is not None:
        for i, a in enumerate(alerts):
            if not isinstance(a, dict) or a.get("active") is False or a.get("cleared"):
                continue
            level = str(a.get("level") or "warning").lower()
            if level in ("info", "ok", "none"):
                continue
            letter = _level_letter(level)
            code = str(a.get("code") or "").lower()
            body = _short_alert_text(a, storage)
            cands.append(((letter != LEVEL_CRITICAL, _CODE_RANK.get(code, 50), i), letter, body,
                          str(a.get("message") or ""), "critical" if letter == LEVEL_CRITICAL else "warning"))
    else:  # old web UI: no alerts list
        legacy = []
        if isinstance(storage.get("error"), str) and storage["error"]:
            legacy.append(("critical", storage["error"]))
        if isinstance(storage.get("warning"), str) and storage["warning"]:
            lvl = "critical" if storage.get("active") == "none" else "warning"
            legacy.append((lvl, storage["warning"]))
        if isinstance(storage.get("raw_warning"), str) and storage["raw_warning"]:
            legacy.append(("warning", storage["raw_warning"]))
        sw = data.get("storage_warning")
        if not legacy and isinstance(sw, str) and sw:
            legacy.append(("warning", sw))
        for i, (level, message) in enumerate(legacy):
            letter = _level_letter(level)
            cands.append(((letter != LEVEL_CRITICAL, 50, i), letter, _legacy_short(message), message, level))
    if not cands:
        return None
    cands.sort(key=lambda c: c[0])
    _, letter, body, message, level = cands[0]
    text = clip_alert(f"{letter}:{to_ascii(body) or 'storage problem'}")
    if len(text) < 3:  # body was only punctuation
        text = f"{letter}:storage problem"
    return StorageAlert(text=text, count=len(cands), message=to_ascii(message), level=level)


# --------------------------------------------------------------------------- controller


class Controller:
    """All decisions, no I/O scheduling.

    Thread model: ``authorize()`` runs on the GLib/D-Bus thread (fast, no I/O);
    ``execute()`` and ``poll()`` run on the Worker thread (they call the backend).
    ``on_change(what)`` is invoked with "state", "result", "status" or "alert" from either
    thread; the D-Bus layer marshals it back to the main loop ("alert" = the storage alert
    appeared, changed or cleared; it is a Status characteristic notification).

    ``status_fn`` returns the parsed web UI ``/api/status`` (or None); captures and the
    storage alert both come from that single request. ``captures_fn`` is the older,
    captures-only hook and is used only when ``status_fn`` is not given.
    """

    def __init__(
        self,
        backend: HotspotBackend,
        guard: PinGuard,
        auto_off: AutoOffTimer,
        captures_fn: Optional[Callable[[], Optional[int]]] = None,
        on_change: Optional[Callable[[str], None]] = None,
        status_fn: Optional[Callable[[], Optional[dict]]] = None,
        web_on_since_fn: Optional[Callable[[], Optional[float]]] = None,
        wall_clock: Callable[[], float] = time.time,
        photo: Optional[PhotoService] = None,
    ):
        self.backend = backend
        self.guard = guard
        self.auto_off = auto_off
        self.captures_fn = captures_fn
        self.status_fn = status_fn
        self.on_change = on_change or (lambda what: None)
        self._lock = threading.Lock()
        self._busy = False
        self.info: Optional[HotspotInfo] = None
        self.captures: Optional[int] = None
        self.alert: Optional[StorageAlert] = None
        self.state = STATE_UNKNOWN
        self.result = "ready"
        # Auto-off only applies to a hotspot that was switched on over Bluetooth; a hotspot
        # that is on at boot (install.sh --hotspot) or switched on from the web UI is left alone.
        self.ble_session = False
        self.ble_session_started: Optional[float] = None  # wall clock
        # web_on_since_fn(): when the web UI last switched the hotspot on (trellis-net marker).
        self.web_on_since_fn = web_on_since_fn or (lambda: None)
        self._wall = wall_clock
        # Latest photo (ble_photo.py). Without a status_fn there is no photo source.
        self.photo = photo if photo is not None else PhotoService("")

    # ---- read side
    def state_bytes(self) -> bytes:
        return self.state.encode("ascii")

    def result_bytes(self) -> bytes:
        return clip_result(self.result)

    def status_bytes(self) -> bytes:
        with self._lock:
            remaining = self.auto_off.remaining() if self.ble_session else None
            alert = self.alert
            state, info, captures = self.state, self.info, self.captures
        return format_status(state, info, captures, remaining, alert=alert, extra=self.photo.status_fields())

    # ---- helpers
    def _set_state(self, state: str) -> None:
        changed = state != self.state
        self.state = state
        if changed:
            self.on_change("state")

    def _set_result(self, text: str) -> None:
        self.result = text
        self.on_change("result")

    # ---- write side (main thread)
    def authorize(self, payload, device: Optional[str] = None) -> str:
        """Validate a write. Returns the command to queue, or raises CommandError.

        ``<PIN>:auth`` (same PIN check, rate limit and lockout as on/off) opens a photo session
        for ``device`` (the BlueZ device path of the connection) and returns ``AUTH_COMMAND``;
        queue ``PHOTO_JOB`` so the photo is ready right away. It never touches the hotspot.
        """
        try:
            pin, cmd = parse_command(payload)
        except CommandError as exc:
            self._set_result("err:format")
            raise exc
        verdict = self.guard.check(pin)
        if verdict == PinGuard.LOCKED:
            secs = int(self.guard.locked_for()) + 1
            self._set_result(f"err:locked {secs}s")
            raise CommandError(CommandError.LOCKED, f"locked for {secs} s")
        if verdict == PinGuard.BAD_PIN:
            if self.guard.locked_for() > 0:
                self._set_result(f"err:pin, locked {int(self.guard.locked_for()) + 1}s")
            else:
                self._set_result(f"err:pin ({self.guard.attempts_left()} left)")
            raise CommandError(CommandError.PIN, "wrong PIN")
        if cmd == AUTH_COMMAND:
            secs = self.photo.grant(device or "")
            self.photo.want_photo()
            self._set_result(f"ok:auth {int(secs // 60)}m")
            return AUTH_COMMAND
        with self._lock:
            if self._busy:
                self._set_result("err:busy")
                raise CommandError(CommandError.BUSY, "a command is already running")
            self._busy = True
        self._set_result(f"pending:{cmd}")
        return cmd

    # ---- worker side
    def execute(self, cmd: str) -> str:
        """Run an authorized command (blocking). Always clears the busy flag."""
        try:
            self._refresh()  # decide on fresh state, not the last poll
            is_on = self.info is not None and self.info.on
            if cmd == "toggle":
                cmd = "off" if is_on else "on"
            if (cmd == "on") == is_on:
                # Already in the requested state: don't restart the AP (that would drop
                # every connected phone). "on" just restarts the auto-off grace period.
                if cmd == "on":
                    self.auto_off.reset()
            elif cmd == "on":
                self._set_state(STATE_STARTING)
                self.backend.up()
                self.auto_off.reset()  # fresh grace period from "now"
                self.ble_session = True
                self.ble_session_started = self._wall()
            else:
                self._set_state(STATE_STOPPING)
                self.backend.down()
                self.ble_session = False
            self._refresh()
            want_on = cmd == "on"
            if self.info is not None and self.info.on == want_on:
                res = f"ok:{cmd}"
            else:
                res = f"err:still {self.state}"
        except Exception as exc:  # BackendError or anything unexpected
            log.error("hotspot %s failed: %s", cmd, exc)
            res = "err:" + str(exc)
            try:
                self._refresh()
            except Exception:
                self._set_state(STATE_UNKNOWN)
        finally:
            with self._lock:
                self._busy = False
        log.info("command %s -> %s", cmd, res)
        self._set_result(res)
        self.on_change("status")
        return res

    def _fetch_web_status(self) -> Tuple[Optional[int], Optional[StorageAlert], Optional[dict]]:
        """captures + storage alert (+ the raw object) from ONE /api/status request; never raises."""
        try:
            if self.status_fn is not None:
                data = self.status_fn()
                return extract_capture_count(data), extract_alert(data), data
            return (self.captures_fn() if self.captures_fn else None), None, None
        except Exception as exc:  # a broken web UI must never break BLE
            log.debug("web status fetch failed: %s", exc)
            return None, None, None

    def _update_photo(self, data: Optional[dict]) -> None:
        if self.status_fn is None:
            return  # no web UI configured: no photo
        try:
            if self.photo.update_from_status(data):
                self.on_change("photo")
        except Exception as exc:  # the photo must never break the hotspot side
            log.warning("photo update failed: %s", exc)

    def photo_job(self) -> None:
        """Worker: fetch /api/status now and prepare the photo (after a fresh "<PIN>:auth")."""
        _, _, data = self._fetch_web_status()
        self._update_photo(data)
        self.on_change("status")

    def _refresh(self) -> None:
        info = self.backend.info()
        captures, alert, data = self._fetch_web_status()
        self._update_photo(data)
        with self._lock:
            self.info = info
            self.captures = captures
            old, self.alert = self.alert, alert
        self._set_state(STATE_ON if info.on else STATE_OFF)
        old_text = old.text if old else None
        new_text = alert.text if alert else None
        if old_text != new_text:
            if new_text:
                log.info("storage alert: %s (%s)", new_text, alert.message or "-")
            else:
                log.info("storage alert cleared")
            self.on_change("alert")

    def _web_took_over(self) -> bool:
        """True if the web UI switched the hotspot on after this Bluetooth session started."""
        try:
            since = self.web_on_since_fn()
        except Exception:
            return False
        started = self.ble_session_started
        return since is not None and (started is None or since >= started)

    def poll(self) -> None:
        """Refresh state and apply auto-off. Blocking; worker thread only."""
        with self._lock:
            if self._busy:
                return
        try:
            self._refresh()
        except Exception as exc:
            log.warning("poll failed: %s", exc)
            self._set_state(STATE_UNKNOWN)
            return
        info = self.info
        if info is not None and not info.on:
            self.ble_session = False
        if self.ble_session and self._web_took_over():
            log.info("hotspot switched on from the web UI: persistent, auto-off cancelled")
            self.ble_session = False
        if not self.ble_session:
            self.auto_off.reset()
        elif info is not None and self.auto_off.update(info.on, info.clients):
            log.info("auto-off: no Wi-Fi clients for %.0f min", self.auto_off.timeout / 60)
            with self._lock:
                if self._busy:
                    return
                self._busy = True
            res = self.execute("off")
            self._set_result("auto-" + res)
        self.on_change("status")


class Worker(threading.Thread):
    """Serialises backend calls: queued commands first, otherwise a poll every N seconds."""

    def __init__(self, controller: Controller, poll_seconds: float):
        super().__init__(name="trellis-ble-worker", daemon=True)
        self.controller = controller
        self.poll_seconds = poll_seconds
        self._q: "queue.Queue[Optional[str]]" = queue.Queue()
        self._stop_evt = threading.Event()

    def submit(self, cmd: str) -> None:
        self._q.put(cmd)

    def stop(self) -> None:
        self._stop_evt.set()
        self._q.put(None)

    def run(self) -> None:
        while not self._stop_evt.is_set():
            try:
                cmd = self._q.get(timeout=self.poll_seconds)
            except queue.Empty:
                cmd = ""
            if self._stop_evt.is_set():
                break
            try:
                if cmd == PHOTO_JOB:
                    self.controller.photo_job()
                elif cmd:
                    self.controller.execute(cmd)
                else:
                    self.controller.poll()
            except Exception:  # never let the worker die
                log.exception("worker error")


def build_controller(cfg: BleConfig, on_change=None, runner: Optional[Runner] = None) -> Controller:
    backend = NmHotspot(cfg.connection, cfg.interface, cfg.hotspot_script, runner=runner,
                        trellis_config=cfg.trellis_config)
    guard = PinGuard(cfg.pin, cfg.max_failures, cfg.lockout_seconds, cfg.max_lockout_seconds)
    auto_off = AutoOffTimer(cfg.auto_off_minutes * 60)
    url = cfg.status_url
    photo = PhotoService(url, cfg.photo_session_minutes)
    return Controller(backend, guard, auto_off, on_change=on_change, status_fn=(lambda: fetch_status(url)),
                      web_on_since_fn=web_marker_mtime, photo=photo)
