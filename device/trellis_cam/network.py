"""Hotspot / Bluetooth switches and Wi-Fi settings for the web UI.

    GET    /api/network                    state (hotspot, Wi-Fi, saved networks, Bluetooth)
    POST   /api/network/hotspot|ble        {"on": bool}
    GET    /api/network/wifi               saved client networks + hotspot settings + last change result
    POST   /api/network/wifi/scan          nearby networks (not while the hotspot is on)
    POST   /api/network/wifi               {"ssid", "password" | "open": true, "hidden"?}: save a network
    DELETE /api/network/wifi/<name>        forget a saved network
    POST   /api/network/wifi/join          {"name"}: switch to it now (falls back after 45 s)
    POST   /api/network/hotspot/settings   {"ssid", "password"?, "channel"?}: rename / re-key the hotspot

Everything privileged goes through the root helper /usr/local/sbin/trellis-net (device/trellis-net.sh),
run as ``sudo -n /usr/local/sbin/trellis-net <args>``; /etc/sudoers.d/trellis-net allows exactly
``status``, ``hotspot on|off|settings``, ``ble on|off`` and ``wifi list|scan|add|forget|join`` (no
free arguments). Names and passwords go to the helper as JSON on stdin, never on its command line.
Passwords are never returned, logged or written to events.csv. The command runner is injectable
(tests, --mock): without the helper (Windows, mock camera, not installed) the API answers
``{"available": false}``.

Mutating Wi-Fi requests must be ``Content-Type: application/json`` (a plain HTML form on another
site can't send that without CORS); requests whose Origin names another host are refused (403).

Safety rule (enforced by the helper, mirrored here so the UI gets a clear 409 without a round trip):
after any change at least one way back in must survive a power cycle - the hotspot starting at boot
(autoconnect) or the Bluetooth toggle service (trellis-ble) enabled.
"""

from __future__ import annotations

import ipaddress
import json
import os
import platform
import re
import subprocess
from typing import Callable, Optional
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, request

HELPER = "/usr/local/sbin/trellis-net"  # installed by install.sh
TIMEOUT_S = 20
HOTSPOT_NET = ipaddress.ip_network("10.42.0.0/24")
EXT_KEY = "trellis_net"

# Exit codes of trellis-net.sh
RC_BAD_REQUEST = 2
RC_NOT_SET_UP = 3
RC_REFUSED = 4
RC_NOT_FOUND = 5

HOTSPOT_CHANNELS = (1, 6, 11)  # 2.4 GHz, non-overlapping
SCAN_TIMEOUT_S = 40            # helper rescans + waits a few seconds

# runner(args, timeout) or runner(args, timeout, input_text) -> CompletedProcess-like
Runner = Callable[..., "subprocess.CompletedProcess"]


def _sudo_runner(args: list, timeout: float, input: Optional[str] = None):
    return subprocess.run(["sudo", "-n", HELPER, *args], capture_output=True, text=True, timeout=timeout,
                          input=input if input is not None else "")


# ---- request validation (mirrors the VALIDATOR in trellis-net.sh; the helper checks again) ----

def _plain(s: str) -> bool:
    return not any(ord(c) < 32 or 127 <= ord(c) < 160 for c in s)


def validate_ssid(value, what: str = "The network name") -> str:
    """Return the SSID or raise ValueError with a plain-language message."""
    if not isinstance(value, str) or value == "":
        raise ValueError(f"{what} is missing.")
    if not _plain(value):
        raise ValueError(f"{what} must not contain control characters.")
    if len(value.encode("utf-8")) > 32:
        raise ValueError(f"{what} is too long (at most 32 bytes).")
    return value


def validate_password(value) -> str:
    """WPA2 passphrase (8-63 printable ASCII) or a 64-hex-digit key; ValueError otherwise.
    The message never contains the password."""
    if not isinstance(value, str):
        raise ValueError("The password must be text.")
    if re.fullmatch(r"[0-9A-Fa-f]{64}", value):
        return value
    if not 8 <= len(value) <= 63:
        raise ValueError("The password must be 8 to 63 characters long.")
    if any(not 32 <= ord(c) <= 126 for c in value):
        raise ValueError("The password may only contain letters A-Z, digits, spaces and ASCII symbols.")
    return value


def invariant_refusal(action: str, st: dict) -> Optional[str]:
    """Message if ``action`` ("hotspot-off" / "ble-off") would leave the camera unreachable after a
    power cycle, else None. ``st`` is the helper's status JSON. Mirrors invariant_refusal in
    trellis-net.sh (keep the wording in step)."""
    hs = st.get("hotspot") or {}
    ble = st.get("ble") or {}
    if action == "hotspot-off":
        if ble.get("installed"):
            if not ble.get("enabled"):
                return ("Refused: Bluetooth is off. Turn Bluetooth on first, so you can still switch the hotspot "
                        "back on after a power cut wherever the camera is.")
        elif not st.get("known_wifi_saved"):
            return ("Refused: Bluetooth is not installed and no Wi-Fi network is saved on the camera, so it would "
                    "be unreachable. Add a Wi-Fi network first (sudo nmtui) or install Bluetooth "
                    "(install.sh without --no-ble).")
    elif action == "ble-off":
        if not (hs.get("configured") and hs.get("autoconnect")):
            return ("Refused: the hotspot is not set to start at boot. Turn the hotspot on first, so the camera "
                    "stays reachable after a power cut.")
    elif action == "wifi-forget-last":
        if not (hs.get("configured") and hs.get("autoconnect")) and not (ble.get("installed") and ble.get("enabled")):
            return ("Refused: this is the last saved Wi-Fi network and neither the hotspot-at-boot nor Bluetooth "
                    "is on, so the camera could become unreachable. Turn the hotspot on first.")
    return None


class NetHelper:
    """Runs trellis-net. ``runner(args, timeout)`` returns a CompletedProcess-like object."""

    def __init__(self, service=None, runner: Optional[Runner] = None, helper: str = HELPER,
                 timeout: float = TIMEOUT_S):
        self.service = service
        self.runner = runner
        self.helper = helper
        self.timeout = timeout

    def unavailable_reason(self) -> Optional[str]:
        if self.runner is not None:
            return None  # injected (tests)
        if platform.system() != "Linux":
            return "Network controls only work on the camera (Raspberry Pi)."
        if getattr(self.service, "mock", False):
            return "Network controls are disabled with the mock camera."
        if not os.path.exists(self.helper):
            return f"{self.helper} is not installed (re-run install.sh)."
        return None

    def run(self, *args: str, input: Optional[str] = None, timeout: Optional[float] = None):
        """(returncode, stdout, stderr); OSError / timeout -> rc 1. ``input`` goes to the helper's stdin
        (JSON requests: names, passwords), never to its command line."""
        runner = self.runner or _sudo_runner
        tmo = timeout or self.timeout
        try:
            cp = runner(list(args), tmo) if input is None else runner(list(args), tmo, input)
        except subprocess.TimeoutExpired:
            return 1, "", "trellis-net timed out"
        except (OSError, subprocess.SubprocessError) as exc:
            return 1, "", str(exc)
        return cp.returncode, (cp.stdout or "").strip(), (cp.stderr or "").strip()

    def status(self) -> dict:
        reason = self.unavailable_reason()
        if reason:
            return {"available": False, "reason": reason}
        rc, out, err = self.run("status")
        if rc != 0:
            msg = err or out or f"exit {rc}"
            if "password is required" in msg or "not allowed" in msg or "sudo" in msg.lower():
                msg = "Not permitted (sudoers rule /etc/sudoers.d/trellis-net missing; re-run install.sh)."
            return {"available": False, "reason": msg}
        try:
            st = json.loads(out)
        except ValueError:
            return {"available": False, "reason": "trellis-net status returned invalid JSON"}
        if not isinstance(st, dict):
            return {"available": False, "reason": "trellis-net status returned invalid JSON"}
        st["available"] = True
        return st


def _no_store(resp, status=200):
    resp.status_code = status
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _err(message: str, status: int, **extra):
    return _no_store(jsonify(dict({"ok": False, "error": message}, **extra)), status)


def _log(service, event: str, details: dict) -> None:
    fn = getattr(service, "log_event", None)
    if callable(fn):
        try:
            fn(event, details)
        except Exception:  # pragma: no cover - log_event never raises
            pass


def make_blueprint(service, runner: Optional[Runner] = None) -> Blueprint:
    bp = Blueprint("network", __name__)
    helper = NetHelper(service, runner)
    bp.record_once(lambda s: s.app.extensions.setdefault(EXT_KEY, helper))

    def net() -> NetHelper:
        return current_app.extensions.get(EXT_KEY, helper)

    def via_hotspot() -> bool:
        try:
            return ipaddress.ip_address(request.remote_addr or "") in HOTSPOT_NET
        except ValueError:
            return False

    def status_payload() -> dict:
        st = net().status()
        st["client_via_hotspot"] = via_hotspot()
        if not st.get("hostname"):
            try:
                st["hostname"] = service.status().get("hostname")
            except Exception:
                pass
        return st

    @bp.get("/api/network")
    def api_network():
        return _no_store(jsonify(status_payload()))

    def switch(kind: str):
        body = request.get_json(silent=True)
        on = body.get("on") if isinstance(body, dict) else None
        if not isinstance(on, bool):
            return _err('body must be {"on": true|false}', 400)
        st = net().status()
        if not st.get("available"):
            return _err(st.get("reason") or "network controls unavailable", 503, available=False)
        if not on:
            msg = invariant_refusal(f"{kind}-off", st)
            if msg:
                return _err(msg, 409, refused=True)
        rc, out, err = net().run("hotspot" if kind == "hotspot" else "ble", "on" if on else "off")
        if rc == RC_REFUSED:
            return _err(err or out or "refused", 409, refused=True)
        if rc == RC_NOT_SET_UP:
            return _err(err or out or "not set up", 409, not_set_up=True)
        if rc != 0:
            return _err(err or out or f"trellis-net exit {rc}", 500)
        try:
            res = json.loads(out.splitlines()[-1]) if out else {}
            if not isinstance(res, dict):
                res = {}
        except ValueError:
            res = {"message": out}
        res["ok"] = True
        res.setdefault("changed", True)
        if res.get("changed"):
            hs = st.get("hotspot") or {}
            details = {"via": "web", "client_via_hotspot": via_hotspot()}
            if kind == "hotspot":
                details["ssid"] = hs.get("ssid")
                details["scheduled_in_s"] = res.get("delay_s", 0)
            _log(service, f"{kind}_{'on' if on else 'off'}", details)
        return _no_store(jsonify(res))

    @bp.post("/api/network/hotspot")
    def api_network_hotspot():
        return switch("hotspot")

    @bp.post("/api/network/ble")
    def api_network_ble():
        return switch("ble")

    # ------------------------------------------------------------------ Wi-Fi settings

    @bp.before_request
    def _same_origin_only():
        """Mutating network requests: refuse other sites (Origin header naming another host) and,
        for the Wi-Fi settings, anything that is not JSON (HTML forms can't send that cross-site)."""
        if request.method not in ("POST", "DELETE", "PUT", "PATCH"):
            return None
        origin = request.headers.get("Origin")
        if origin and origin != "null":
            if urlsplit(origin).netloc.lower() != (request.host or "").lower():
                return _err("Refused: this request came from another web site.", 403)
        elif origin == "null":
            return _err("Refused: this request came from another web site.", 403)
        if request.path.startswith(("/api/network/wifi", "/api/network/hotspot/settings")) and not request.is_json:
            return _err("Send the request as JSON (Content-Type: application/json).", 415)
        return None

    def body_dict():
        body = request.get_json(silent=True)
        return body if isinstance(body, dict) else None

    def helper_error(rc: int, out: str, err: str):
        msg = err or out or f"trellis-net exit {rc}"
        if rc == RC_BAD_REQUEST:
            return _err(msg, 400)
        if rc == RC_NOT_SET_UP:
            return _err(msg, 409, not_set_up=True)
        if rc == RC_REFUSED:
            return _err(msg, 409, refused=True)
        if rc == RC_NOT_FOUND:
            return _err(msg, 404)
        return _err(msg, 500)

    def parse_result(out: str) -> dict:
        try:
            res = json.loads(out.splitlines()[-1]) if out else {}
        except ValueError:
            res = {"message": out}
        return res if isinstance(res, dict) else {}

    def need_available():
        reason = net().unavailable_reason()
        if reason:
            return _err(reason, 503, available=False)
        return None

    def run_json(args: tuple, payload: Optional[dict] = None, timeout: Optional[float] = None):
        """Run the helper; (result dict, None) or (None, error response)."""
        rc, out, err = net().run(*args, input=None if payload is None else json.dumps(payload), timeout=timeout)
        if rc != 0:
            low = (err or "").lower()
            if "password is required" in low or "not allowed" in low:
                return None, _err("Not permitted (sudoers rule /etc/sudoers.d/trellis-net is out of date; "
                                  "re-run install.sh).", 503, available=False)
            return None, helper_error(rc, out, err)
        res = parse_result(out)
        res["ok"] = True
        return res, None

    def clean_last_change(lc):
        if not isinstance(lc, dict):
            return None
        out = {k: lc.get(k) for k in ("action", "result", "message", "time") if k in lc}
        return out if isinstance(out.get("message"), str) else None

    @bp.get("/api/network/wifi")
    def api_wifi_list():
        reason = net().unavailable_reason()
        if reason:
            return _no_store(jsonify({"available": False, "reason": reason}))
        res, error = run_json(("wifi", "list"))
        if error is not None:
            body = error.get_json() or {}
            return _no_store(jsonify({"available": False, "reason": body.get("error") or "unavailable"}))
        if not isinstance(res.get("saved"), list):
            return _no_store(jsonify({"available": False, "reason": "trellis-net wifi list returned invalid JSON"}))
        res.pop("ok", None)
        res["available"] = True
        res["client_via_hotspot"] = via_hotspot()
        res["last_change"] = clean_last_change(res.get("last_change"))
        return _no_store(jsonify(res))

    @bp.post("/api/network/wifi/scan")
    def api_wifi_scan():
        unavailable = need_available()
        if unavailable is not None:
            return unavailable
        res, error = run_json(("wifi", "scan"), timeout=SCAN_TIMEOUT_S)
        if error is not None:
            return error
        res.setdefault("networks", [])
        res.setdefault("scan_available", True)
        return _no_store(jsonify(res))

    @bp.post("/api/network/wifi")
    def api_wifi_add():
        body = body_dict()
        if body is None:
            return _err('Body must be {"ssid": ..., "password": ...} or {"ssid": ..., "open": true}.', 400)
        unknown = sorted(set(body) - {"ssid", "password", "open", "hidden"})
        if unknown:
            return _err(f"Unknown field: {unknown[0]}", 400)
        try:
            ssid = validate_ssid(body.get("ssid"))
            is_open, hidden = body.get("open", False), body.get("hidden", False)
            if not isinstance(is_open, bool) or not isinstance(hidden, bool):
                raise ValueError("open and hidden must be true or false.")
            password = body.get("password")
            if is_open:
                if password not in (None, ""):
                    raise ValueError("An open network has no password; untick \"Open network\" to use one.")
                password = ""
            else:
                password = validate_password("" if password is None else password)
        except ValueError as exc:
            return _err(str(exc), 400)
        unavailable = need_available()
        if unavailable is not None:
            return unavailable
        req = {"ssid": ssid, "open": is_open, "hidden": hidden}
        if password:
            req["password"] = password
        res, error = run_json(("wifi", "add"), req)
        if error is not None:
            return error
        _log(service, "wifi_network_added", {"ssid": ssid, "hidden": hidden, "open": is_open, "via": "web"})
        return _no_store(jsonify(res))

    @bp.delete("/api/network/wifi/<path:name>")
    def api_wifi_forget(name):
        if not name or len(name) > 255 or not _plain(name):
            return _err("No such saved Wi-Fi network.", 404)
        unavailable = need_available()
        if unavailable is not None:
            return unavailable
        res, error = run_json(("wifi", "forget"), {"name": name})
        if error is not None:
            return error
        _log(service, "wifi_network_forgotten", {"name": name, "via": "web"})
        return _no_store(jsonify(res))

    @bp.post("/api/network/wifi/join")
    def api_wifi_join():
        body = body_dict()
        name = body.get("name") if body else None
        if not isinstance(name, str) or not name or len(name) > 255 or not _plain(name) or set(body) - {"name"}:
            return _err('Body must be {"name": "<saved network>"}.', 400)
        unavailable = need_available()
        if unavailable is not None:
            return unavailable
        res, error = run_json(("wifi", "join"), {"name": name})
        if error is not None:
            return error
        if res.get("changed", True):
            _log(service, "wifi_join", {"name": name, "via": "web", "client_via_hotspot": via_hotspot(),
                                        "scheduled_in_s": res.get("delay_s", 0)})
        return _no_store(jsonify(res))

    @bp.post("/api/network/hotspot/settings")
    def api_hotspot_settings():
        body = body_dict()
        if body is None:
            return _err('Body must be {"ssid": ..., "password": ... (optional), "channel": ... (optional)}.', 400)
        unknown = sorted(set(body) - {"ssid", "password", "channel"})
        if unknown:
            return _err(f"Unknown field: {unknown[0]}", 400)
        try:
            ssid = validate_ssid(body.get("ssid"), "The hotspot name")
            password = body.get("password")
            password = "" if password in (None, "") else validate_password(password)
            channel = body.get("channel")
            if channel is not None and (type(channel) is not int or channel not in HOTSPOT_CHANNELS):
                raise ValueError("The channel must be 1, 6 or 11.")
        except ValueError as exc:
            return _err(str(exc), 400)
        unavailable = need_available()
        if unavailable is not None:
            return unavailable
        st = net().status()
        old_ssid = (st.get("hotspot") or {}).get("ssid") if st.get("available") else None
        req = {"ssid": ssid}
        if password:
            req["password"] = password
        if channel is not None:
            req["channel"] = channel
        res, error = run_json(("hotspot", "settings"), req)
        if error is not None:
            return error
        if res.get("changed", True):
            _log(service, "hotspot_settings", {"ssid": ssid, "previous_ssid": old_ssid, "password_changed": bool(password),
                                               "channel": channel, "via": "web", "client_via_hotspot": via_hotspot()})
        return _no_store(jsonify(res))

    return bp
