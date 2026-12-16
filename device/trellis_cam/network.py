"""Hotspot / Bluetooth switches for the web UI: GET /api/network, POST /api/network/hotspot|ble.

Everything privileged goes through the root helper /usr/local/sbin/trellis-net (device/trellis-net.sh),
run as ``sudo -n /usr/local/sbin/trellis-net <args>``; /etc/sudoers.d/trellis-net allows exactly
``status``, ``hotspot on|off`` and ``ble on|off``. The command runner is injectable (tests, --mock):
without the helper (Windows, mock camera, not installed) the API answers ``{"available": false}``.

Safety rule (enforced by the helper, mirrored here so the UI gets a clear 409 without a round trip):
after any change at least one way back in must survive a power cycle - the hotspot starting at boot
(autoconnect) or the Bluetooth toggle service (trellis-ble) enabled.
"""

from __future__ import annotations

import ipaddress
import json
import os
import platform
import subprocess
from typing import Callable, Optional

from flask import Blueprint, current_app, jsonify, request

HELPER = "/usr/local/sbin/trellis-net"  # installed by install.sh
TIMEOUT_S = 20
HOTSPOT_NET = ipaddress.ip_network("10.42.0.0/24")
EXT_KEY = "trellis_net"

# Exit codes of trellis-net.sh
RC_NOT_SET_UP = 3
RC_REFUSED = 4

Runner = Callable[[list, float], "subprocess.CompletedProcess"]


def _sudo_runner(args: list, timeout: float):
    return subprocess.run(["sudo", "-n", HELPER, *args], capture_output=True, text=True, timeout=timeout)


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

    def run(self, *args: str):
        """(returncode, stdout, stderr); OSError / timeout -> rc 1."""
        runner = self.runner or _sudo_runner
        try:
            cp = runner(list(args), self.timeout)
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

    return bp
