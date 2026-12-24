"""``python -m trellis_app``: the Trellis Cam desktop app.

Starts the review dashboard on this computer only (127.0.0.1) and shows it in a window of its own
(pywebview). The port is the same at every start (one is chosen the first time and kept in the
settings), because the pages keep their settings (theme, views) per address: on a new port each
time they would be forgotten. When that port is taken, this run uses any free one. With ``--browser``, or when pywebview is not installed, it opens the
default browser instead.

The packaged app is one program, so it also stands in for ``python -m <module>``: the dashboard
starts its render jobs as ``<this program> -u -m trellis_render ...`` and that is run here.
"""
from __future__ import annotations

import argparse
import os
import runpy
import socket
import sys
import threading
import webbrowser
from pathlib import Path
from typing import List, Optional

from . import __version__, settings
from .shell import Shell

# Modules the packaged app may run as ``-m``: the command-line tools that are packed into it.
RUNNABLE = ("trellis_render", "trellis_calib", "trellis_dashboard", "trellis_byom")
BUNDLED_ENV = "TRELLIS_BUNDLED_ADDONS"  # add-on modules packed into this build (set at start-up by the build)


def run_module(argv: List[str]) -> Optional[int]:
    """``[-u] -m module args...`` -> run that module as a script and give its exit code; else None."""
    args = [a for a in argv if a != "-u"] if argv[:1] == ["-u"] or argv[:1] == ["-m"] else argv
    if len(args) < 2 or args[0] != "-m":
        return None
    module = args[1]
    if module.split(".")[0] not in RUNNABLE + tuple(bundled_addons()):
        print(f"error: {module} is not part of this app", file=sys.stderr)
        return 2
    sys.argv = [module] + args[2:]
    for name, fd in (("stdout", 1), ("stderr", 2)):
        if getattr(sys, name) is None:  # a windowed program has no console: use the pipe it was started with
            try:
                setattr(sys, name, os.fdopen(fd, "w", buffering=1, encoding="utf-8", errors="replace"))
            except OSError:
                setattr(sys, name, open(os.devnull, "w"))
    try:
        runpy.run_module(module, run_name="__main__", alter_sys=True)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    return 0


def bundled_addons() -> List[str]:
    """Add-on modules packed into this build: the build names them in the environment at start-up."""
    names = [n.strip() for n in os.environ.get(BUNDLED_ENV, "").split(",") if n.strip()]
    return list(dict.fromkeys(names))


def addons() -> List[str]:
    """The app's own add-on, those packed into the build, then those installed in the settings folder."""
    names = ["trellis_app.shell"] + bundled_addons()
    for module, folder in settings.addon_folders():
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
        # render jobs and add-on jobs run as subprocesses: they need the add-on folders too
        paths = os.environ.get("PYTHONPATH", "").split(os.pathsep)
        if str(folder) not in paths:
            os.environ["PYTHONPATH"] = os.pathsep.join([str(folder)] + [p for p in paths if p])
        if module not in names:
            names.append(module)
    return names


PORTS = range(8765, 8790)  # where the port that is kept is chosen from, the first time


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def port_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def port_key() -> str:
    """The setting that keeps the port: one per build, so that two builds (with and without
    add-ons packed in) can run at the same time and each keeps its own address."""
    names = sorted(bundled_addons())
    return "port" if not names else "port:" + ",".join(names)


def stable_port() -> int:
    """The port kept in the settings; the first time, a free one is chosen and kept. When it is
    taken (the app is open already, or another program uses it) any free port, for this run only."""
    key = port_key()
    saved = settings.read().get(key)
    if isinstance(saved, int) and 0 < saved < 65536:
        return saved if port_free(saved) else free_port()
    for port in PORTS:
        if port_free(port):
            try:
                settings.write(**{key: port})
            except OSError:
                pass
            return port
    return free_port()


def window_icon() -> str | None:
    """The PNG for the window's icon on Linux; macOS and Windows take theirs from the packaged program."""
    if not sys.platform.startswith("linux"):
        return None
    here = Path(getattr(sys, "_MEIPASS", "")) / "icon" if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent / "packaging" / "icon"
    png = here / "trellis-cam.png"
    return str(png) if png.is_file() else None


def window_options(icon: Optional[str] = None) -> dict:
    """Arguments for ``webview.start``. pywebview starts in private mode unless told otherwise, and
    then forgets what the pages keep (theme, views) at every start: keep it, in the settings folder
    where the platform lets us choose (Windows, Linux; macOS keeps it with the app)."""
    options = {"private_mode": False}
    folder = settings.home() / "webview"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if os.access(folder, os.W_OK):
            options["storage_path"] = str(folder)
    except OSError:
        pass
    if icon:
        options["icon"] = icon
    return options


class Server:
    """The dashboard for one library folder, served in a background thread."""

    def __init__(self, library: Path, shell: Shell, port: int = 0, warm: bool = True):
        from werkzeug.serving import make_server

        from trellis_dashboard.app import create_app
        self.app = create_app(library, warm=warm, addons=addons())
        self.app.config["APP_SHELL"] = shell
        self.port = port or free_port()
        try:
            self.httpd = make_server("127.0.0.1", self.port, self.app, threaded=True)
        except (OSError, SystemExit):  # werkzeug exits when the port is taken
            if not port:
                raise
            self.port = free_port()  # taken since it was chosen: any free port this time
            self.httpd = make_server("127.0.0.1", self.port, self.app, threaded=True)
        self.url = f"http://127.0.0.1:{self.port}/"
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="dashboard", daemon=True)

    def start(self) -> "Server":
        self.app.config["LIBRARY"].scan(force=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()  # free the port: the next library is served on it
        self.app.config["LIBRARY"].stop()
        self.app.config["JOBS"].cancel()
        self.app.config["APP_IMPORTER"].cancel()


class App:
    def __init__(self, library: Path, port: int = 0, warm: bool = True):
        self.window = None
        self.warm = warm
        self.shell = Shell(switch_library=self.switch_library)
        self.server = Server(library, self.shell, port or stable_port(), warm).start()

    def choose_folder(self, title: str) -> Optional[str]:
        import webview
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
        if kind is None:
            kind = webview.FOLDER_DIALOG  # pywebview < 6
        picked = self.window.create_file_dialog(kind)
        return str(picked[0]) if picked else None

    def choose_file(self, title: str) -> Optional[str]:
        """A .zip file, for My models (a model folder sent as one file)."""
        import webview
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None)
        if kind is None:
            kind = webview.OPEN_DIALOG  # pywebview < 6
        picked = self.window.create_file_dialog(kind, file_types=("Zip archives (*.zip)",))
        return str(picked[0]) if picked else None

    def switch_library(self, folder: Path) -> None:
        """Serve another library folder and show it, once the reply is out. It is served on the
        same port, so that the pages keep their settings."""
        old = self.server

        def swap():
            old.stop()
            try:
                self.server = Server(folder, self.shell, old.port, self.warm).start()
            except Exception:  # noqa: BLE001 - keep showing the library that was open
                self.server = Server(old.app.config["LIBRARY"].root, self.shell, old.port, self.warm).start()
            if self.window is not None:
                self.window.load_url(self.server.url)
            else:
                webbrowser.open(self.server.url)
        threading.Timer(0.4, swap).start()

    def run_window(self) -> None:
        import webview
        self.shell.choose_folder = self.choose_folder
        self.shell.choose_file = self.choose_file
        try:
            webview.settings["ALLOW_DOWNLOADS"] = True  # the CSV and video download links
        except (AttributeError, KeyError, TypeError):
            pass
        self.window = webview.create_window(settings.APP_NAME, self.server.url, width=1440, height=920,
                                            min_size=(900, 600))
        options = window_options(window_icon())
        try:
            webview.start(**options)
        except TypeError:  # an older pywebview without some of these arguments
            webview.start()

    def run_browser(self, open_browser: bool = True) -> None:
        print(f"{settings.APP_NAME} {__version__}: library {self.server.app.config['LIBRARY'].root}")
        print(f"open {self.server.url}  (Ctrl+C to stop)", flush=True)
        if open_browser:
            webbrowser.open(self.server.url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    code = run_module(argv)
    if code is not None:
        return code
    p = argparse.ArgumentParser(prog="trellis_app", description="Trellis Cam desktop app: review photos, import "
                                "them from the camera's USB stick, render timelapse videos.")
    p.add_argument("library", nargs="?", type=Path,
                   help=f"library folder to open (default: the one used last, else {settings.default_library()})")
    p.add_argument("--browser", action="store_true", help="use the default browser instead of the app's own window")
    p.add_argument("--no-open", action="store_true", help="with --browser: do not open the browser, just serve")
    p.add_argument("--port", type=int, default=0,
                   help="port on 127.0.0.1 (default: the one used last time, chosen the first time)")
    p.add_argument("--no-warm", action="store_true", help="don't pre-generate thumbnails in the background")
    p.add_argument("--version", action="version", version=__version__)
    args = p.parse_args(argv)

    if args.library is not None:
        if not args.library.is_dir():
            print(f"error: {args.library} is not a folder", file=sys.stderr)
            return 2
        library = args.library.resolve()
        settings.write(library=str(library))
    else:
        library = settings.library()

    app = App(library, args.port, warm=not args.no_warm)
    try:
        if not args.browser:
            try:
                import webview  # noqa: F401
            except ImportError:
                print("pywebview is not installed: using the browser (pip install -r requirements-app.txt)",
                      file=sys.stderr)
                args.browser = True
        if args.browser:
            app.run_browser(not args.no_open)
        else:
            app.run_window()
    finally:
        app.server.stop()
    return 0
