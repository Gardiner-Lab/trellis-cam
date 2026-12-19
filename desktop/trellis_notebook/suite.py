"""The connection to a Trellis Tools suite: pairing this computer, and talking to its notebook.

Pairing (the suite's portal/addons.py): this app asks the suite for a code, the person confirms it
in their browser, signed in, and the app is given a token for this computer alone. The token can
only add entries to that person's notebook; it is kept in the system's keychain when the
``keyring`` package is there, else in a file only this user can read, in the app's settings folder.

The suite usually has a certificate from the lab's own certificate authority, which Python does not
know. When the suite's certificate is not trusted, the app fetches the lab's authority from the
suite (``/lab-suite-ca.crt``, public) and shows its fingerprint; only once the person trusts it is
it kept and used, for that suite alone.

Nothing here runs unless the person connects. The app talks to no other address.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import platform
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ADDON_ID = "trellis-cam"
KEYRING_SERVICE = "Trellis Cam: lab notebook"
TIMEOUT = 30


class SuiteError(Exception):
    """Something the person should be told, in words."""


class NotConnected(SuiteError):
    """This computer is not connected (or no longer has its key)."""


class Untrusted(SuiteError):
    """The suite's certificate is not trusted: its lab authority could be, once the person says so."""

    def __init__(self, ca_pem: Optional[bytes], fingerprint: Optional[str]):
        super().__init__("This suite's certificate is not trusted yet")
        self.ca_pem = ca_pem
        self.fingerprint = fingerprint


def computer_name() -> str:
    """This computer's name as people know it: macOS's Computer Name, Windows' name, else the host name."""
    if sys.platform == "darwin":
        try:
            name = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True,
                                  timeout=5).stdout.strip()
            if name:
                return name
        except (OSError, subprocess.SubprocessError):
            pass
    return os.environ.get("COMPUTERNAME") or platform.node() or socket.gethostname() or "this computer"


def normalise_url(text: str) -> str:
    """https://host[:port], from whatever was typed: a bare host gets https; a path is dropped."""
    text = (text or "").strip()
    if not text:
        raise SuiteError("Type the address of your lab's Trellis Tools, as in your browser")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urllib.parse.urlsplit(text)
        host, port = parts.hostname, parts.port          # port raises ValueError when it is not a number
    except ValueError:
        raise SuiteError("That is not a web address") from None
    if parts.scheme not in ("https", "http") or not host or not all(c.isalnum() or c in ".-:[]" for c in host):
        raise SuiteError("That is not a web address")
    local = host in ("localhost", "127.0.0.1", "::1")
    if parts.scheme == "http" and not local:
        raise SuiteError("Use the https address: the connection carries your notebook's key")
    return f"{parts.scheme}://{parts.netloc}"


def fingerprint_of(pem: bytes) -> str:
    """SHA-256 of a certificate, as browsers show it: AB:CD:..."""
    der = ssl.PEM_cert_to_DER_cert(pem.decode("ascii", errors="replace"))
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


class Store:
    """Where the connection is kept: <settings>/notebook/ (and the token in the keychain when there is one)."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    @property
    def info_path(self) -> Path:
        return self.folder / "connection.json"

    @property
    def ca_path(self) -> Path:
        return self.folder / "suite-ca.pem"

    def info(self) -> dict:
        try:
            data = json.loads(self.info_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_info(self, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.info_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.info_path)

    def trust(self, suite: str, pem: bytes) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.ca_path.write_bytes(pem)
        info = self.info()
        info["trusted_ca"] = {"suite": suite, "fingerprint": fingerprint_of(pem)}
        self.save_info(info)

    def ca_for(self, suite: str) -> Optional[Path]:
        trusted = self.info().get("trusted_ca") or {}
        return self.ca_path if trusted.get("suite") == suite and self.ca_path.is_file() else None

    # -- the token --------------------------------------------------------------------------

    def _keyring(self):
        if os.environ.get("TRELLIS_NOTEBOOK_NO_KEYRING"):
            return None
        try:
            import keyring  # optional: the system keychain
            keyring.get_keyring()
            return keyring
        except Exception:  # noqa: BLE001 - no keychain here: the file below
            return None

    def save_token(self, account: str, token: str) -> str:
        kr = self._keyring()
        if kr is not None:
            try:
                kr.set_password(KEYRING_SERVICE, account, token)
                return "keychain"
            except Exception:  # noqa: BLE001
                pass
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "token"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return "file"

    def token(self, account: str) -> Optional[str]:
        kr = self._keyring()
        if kr is not None:
            try:
                found = kr.get_password(KEYRING_SERVICE, account)
                if found:
                    return found
            except Exception:  # noqa: BLE001
                pass
        try:
            return (self.folder / "token").read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def forget(self) -> None:
        info = self.info()
        account = info.get("account")
        kr = self._keyring()
        if kr is not None and account:
            try:
                kr.delete_password(KEYRING_SERVICE, account)
            except Exception:  # noqa: BLE001
                pass
        for name in ("token",):
            try:
                (self.folder / name).unlink()
            except OSError:
                pass
        keep = {k: info[k] for k in ("trusted_ca", "last_suite") if k in info}      # and no "lost": a fresh start
        self.save_info(keep)


class Client:
    """HTTP to one suite, trusting its lab authority if the person did."""

    def __init__(self, suite: str, store: Store, opener=None):
        self.suite = suite
        self.store = store
        self._opener = opener          # tests: a function(request, context) -> (status, headers, body)

    def _context(self) -> ssl.SSLContext:
        ctx = ssl.create_default_context()
        ca = self.store.ca_for(self.suite)
        if ca is not None:
            ctx.load_verify_locations(cafile=str(ca))
        return ctx

    def request(self, method: str, path: str, *, json_body=None, body: Optional[bytes] = None,
                content_type: Optional[str] = None, token: Optional[str] = None) -> Tuple[int, dict]:
        headers = {"Accept": "application/json", "User-Agent": "TrellisCam-notebook-addon"}
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            content_type = "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.suite + path, data=body, method=method, headers=headers)
        try:
            if self._opener is not None:
                status, raw = self._opener(req)
            else:
                with urllib.request.urlopen(req, timeout=TIMEOUT, context=self._context()) as resp:
                    status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except urllib.error.URLError as e:
            reason = e.reason
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise self._untrusted() from None
            raise self._unreachable(reason) from None
        except ssl.SSLCertVerificationError:
            raise self._untrusted() from None
        except (OSError, TimeoutError, ValueError, http.client.HTTPException) as e:
            raise self._unreachable(e) from None
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            data = {}
        return status, data if isinstance(data, dict) else {}

    def _unreachable(self, reason) -> SuiteError:
        """Why the suite could not be reached, in words; the technical reason after."""
        if isinstance(reason, ssl.SSLError):
            why = "it does not answer as Trellis Tools does: check the address"
        elif isinstance(reason, ConnectionRefusedError):
            why = "nothing answers there: check the address, and that you are on the lab's network"
        elif isinstance(reason, socket.gaierror):
            why = "that name is not known: check the address, and that you are on the lab's network"
        elif isinstance(reason, (TimeoutError, socket.timeout)):
            why = "it did not answer in time: are you on the lab's network?"
        else:
            why = "check the address, and that you are on the lab's network"
        return SuiteError(f"Could not reach {self.suite}: {why}. ({reason})")

    def _untrusted(self) -> Untrusted:
        """The suite's certificate is not trusted: fetch its lab authority (public) for the person to decide on."""
        try:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE       # only to fetch the authority the person is then asked to trust
            with urllib.request.urlopen(self.suite + "/lab-suite-ca.crt", timeout=TIMEOUT, context=ctx) as resp:
                pem = resp.read()
            return Untrusted(pem, fingerprint_of(pem))
        except Exception:  # noqa: BLE001 - not a Trellis suite, or no authority to offer
            return Untrusted(None, None)


def multipart(fields: Dict[str, str], files: List[Tuple[str, str, bytes]]) -> Tuple[bytes, str]:
    """A multipart/form-data body: fields, then files as (field, filename, bytes)."""
    boundary = "----trellis" + uuid.uuid4().hex
    out: List[bytes] = []
    for name, value in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        out.append(value.encode("utf-8") + b"\r\n")
    for field, filename, data in files:
        safe = filename.replace('"', "_").replace("\r", "_").replace("\n", "_")
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{safe}"\r\n'
                   f"Content-Type: application/octet-stream\r\n\r\n".encode())
        out.append(data + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


class Connection:
    """This app's link to a person's notebook: pairing, and sending entries."""

    def __init__(self, store: Store, opener=None, browser=None):
        self.store = store
        self.opener = opener
        self.browser = browser               # how to open a page in the person's browser (webbrowser.open)
        self.lock = threading.Lock()
        self.pairing: Optional[dict] = None   # {suite, code, connect_url, secret, status, error, expires}
        self.pending_ca: Optional[Tuple[str, bytes]] = None

    def client(self, suite: str) -> Client:
        return Client(suite, self.store, self.opener)

    # -- state ------------------------------------------------------------------------------

    def status(self) -> dict:
        info = self.store.info()
        out = {"connected": bool(info.get("suite") and info.get("account")),
               "suite": info.get("suite") or info.get("last_suite"), "username": info.get("username"),
               "device": info.get("device"), "connected_at": info.get("connected_at"),
               "token_kept_in": info.get("token_kept_in"), "computer": computer_name(), "lost": info.get("lost")}
        with self.lock:
            p = self.pairing
            if p:
                out["pairing"] = {k: p[k] for k in ("suite", "code", "connect_url", "status", "error", "expires")}
        if self.pending_ca:
            out["untrusted"] = {"suite": self.pending_ca[0], "fingerprint": fingerprint_of(self.pending_ca[1])}
        return out

    # -- pairing ----------------------------------------------------------------------------

    def start(self, address: str) -> dict:
        """Ask the suite for a code; then wait, in the background, for the person to confirm it."""
        suite = normalise_url(address)
        self.pending_ca = None
        client = self.client(suite)
        try:
            status, data = client.request("POST", "/account/api/addons/pair/start",
                                          json_body={"addon": ADDON_ID, "device": computer_name()})
        except Untrusted as e:
            if e.ca_pem:
                self.pending_ca = (suite, e.ca_pem)
                return self.status()
            raise SuiteError(f"{suite} has a certificate this computer does not trust, and offers no lab "
                             "certificate authority to trust instead. Is this your lab's Trellis Tools?") from None
        if status == 404 and "error" not in data:
            raise SuiteError(f"{suite} does not offer add-ons: is it Trellis Tools, and up to date?")
        if status != 201:
            raise SuiteError(data.get("error") or f"The suite answered {status}")
        info = self.store.info()
        info["last_suite"] = suite
        self.store.save_info(info)
        pairing = {"suite": suite, "code": data["code"], "connect_url": suite + data["connect_url"],
                   "secret": data["pairing"], "status": "waiting", "error": None,
                   "expires": time.time() + int(data.get("expires_in") or 600),
                   "interval": max(1, int(data.get("interval") or 3))}
        with self.lock:
            self.pairing = pairing
        threading.Thread(target=self._wait, args=(pairing,), name="notebook-pairing", daemon=True).start()
        return self.status()

    def trust(self, fingerprint: str) -> dict:
        """The person trusts the lab authority whose fingerprint they were shown: keep it, and connect."""
        if not self.pending_ca:
            raise SuiteError("There is no certificate waiting to be trusted")
        suite, pem = self.pending_ca
        if fingerprint_of(pem) != (fingerprint or "").strip().upper():
            raise SuiteError("That is not the certificate you were shown")
        self.store.trust(suite, pem)
        self.pending_ca = None
        return self.start(suite)

    def open_connect_page(self) -> None:
        with self.lock:
            p = self.pairing
        if not p or p["status"] != "waiting":
            raise SuiteError("Start connecting first")
        if self.browser is None:
            raise SuiteError(f"Open {p['connect_url']} in your browser")
        self.browser(p["connect_url"])

    def cancel(self) -> None:
        with self.lock:
            if self.pairing:
                self.pairing["status"] = "cancelled"
            self.pairing = None
        self.pending_ca = None

    def _wait(self, pairing: dict) -> None:
        client = self.client(pairing["suite"])
        while True:
            with self.lock:
                if self.pairing is not pairing or pairing["status"] != "waiting":
                    return
            if time.time() > pairing["expires"]:
                self._end(pairing, "expired", "The code expired before it was confirmed. Start again.")
                return
            try:
                status, data = client.request("POST", "/account/api/addons/pair/poll",
                                              json_body={"pairing": pairing["secret"]})
            except SuiteError as e:
                self._end(pairing, "failed", str(e))
                return
            if status == 202:
                time.sleep(pairing["interval"])
                continue
            if status == 200 and data.get("token"):
                account = f"{data.get('username')}@{pairing['suite']}"
                kept = self.store.save_token(account, data["token"])
                info = self.store.info()
                info.pop("lost", None)
                info.update({"suite": pairing["suite"], "last_suite": pairing["suite"], "account": account,
                             "username": data.get("username"), "device": computer_name(),
                             "device_id": data.get("device_id"), "token_kept_in": kept,
                             "connected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
                self.store.save_info(info)
                self._end(pairing, "connected", None)
                return
            reason = {403: "It was refused in the browser.", 410: "The code expired. Start again.",
                      404: "The suite no longer knows this code. Start again."}.get(status, f"The suite answered {status}.")
            self._end(pairing, "failed", reason)
            return

    def _end(self, pairing: dict, status: str, error: Optional[str]) -> None:
        with self.lock:
            pairing["status"], pairing["error"] = status, error
            pairing.pop("secret", None)

    def disconnect(self) -> None:
        """Forget the token here. (Disconnecting on the suite's dashboard also stops it there.)"""
        self.cancel()
        self.store.forget()

    # -- the notebook -----------------------------------------------------------------------

    def _connected(self) -> Tuple[Client, str]:
        info = self.store.info()
        token = self.store.token(info.get("account") or "") if info.get("account") else None
        if not info.get("suite") or not token:
            raise NotConnected("Connect to your lab notebook first")
        return self.client(info["suite"]), token

    def _answer(self, status: int, data: dict, ok=(200,)) -> dict:
        if status in ok:
            return data
        if status == 401 and data.get("reconnect") is False and data.get("error"):
            raise SuiteError(data["error"])          # turned off for the lab: the key is still good
        if status == 401:
            # Disconnected on the suite (or the password changed): the key here is no use any more.
            self.cancel()
            self.store.forget()
            info = self.store.info()
            info["lost"] = "Your notebook no longer accepts this computer (it was disconnected, or your password changed): connect again."
            self.store.save_info(info)
            raise NotConnected(info["lost"])
        raise SuiteError(data.get("error") or f"The notebook answered {status}")

    def hello(self) -> dict:
        client, token = self._connected()
        return self._answer(*client.request("GET", "/notebook/api/addons/hello", token=token))

    def targets(self, query: str = "") -> dict:
        client, token = self._connected()
        path = "/notebook/api/addons/targets" + (f"?q={urllib.parse.quote(query)}" if query else "")
        return self._answer(*client.request("GET", path, token=token))

    def send(self, entry: dict, files: List[Tuple[str, bytes]]) -> dict:
        client, token = self._connected()
        body, ctype = multipart({"entry": json.dumps(entry)}, [("file", name, data) for name, data in files])
        data = self._answer(*client.request("POST", "/notebook/api/addons/entries", body=body,
                                            content_type=ctype, token=token), ok=(201,))
        data["page_url"] = f"{client.suite}/notebook/#note={data.get('page')}"
        return data

    def page_url(self, page: str) -> str:
        info = self.store.info()
        if not info.get("suite"):
            raise NotConnected("Connect to your lab notebook first")
        return f"{info['suite']}/notebook/#note={urllib.parse.quote(page)}"
