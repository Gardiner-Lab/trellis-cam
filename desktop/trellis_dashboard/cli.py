"""``python -m trellis_dashboard LIBRARY_DIR [--port 8090]``"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path
from typing import List, Optional

from . import __version__


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m trellis_dashboard",
                                description="Local web dashboard for reviewing plant-cam timelapse datasets.")
    p.add_argument("library", type=Path, help="library directory containing one or more camera data folders")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--host", default="127.0.0.1",
                   help="bind address (default 127.0.0.1 = this computer only). Binding elsewhere exposes "
                        "your data and the render API to the network.")
    p.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                   help="extra Host header value to accept (DNS-rebinding protection allows only localhost)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    p.add_argument("--no-warm", action="store_true", help="don't pre-generate thumbnails in the background")
    p.add_argument("--tz", metavar="ZONE",
                   help="time zone for photos whose sidecar has no local time, used to group them by day "
                        "(e.g. Europe/Berlin or +01:00; default TRELLIS_TZ, else this computer's)")
    p.add_argument("--version", action="version", version=__version__)
    args = p.parse_args(argv)
    if args.tz:
        from trellis_render.frames import TZ_ENV, set_default_tz
        try:
            set_default_tz(args.tz)
        except ValueError as e:
            p.error(str(e))
        os.environ[TZ_ENV] = args.tz  # render / segment jobs run as subprocesses

    if not args.library.is_dir():
        print(f"error: {args.library} is not a directory", file=sys.stderr)
        return 2
    from .app import create_app

    allowed = list(args.allow_host)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"WARNING: binding to {args.host} - anyone who can reach this port can browse the library "
              f"and start renders. There is no authentication.", file=sys.stderr)
        if args.host not in ("0.0.0.0", "::"):
            allowed.append(args.host)
    app = create_app(args.library, allowed_hosts=allowed, warm=not args.no_warm)
    lib = app.config["LIBRARY"]
    sets = lib.scan(force=True)
    url_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{url_host}:{args.port}/"
    print(f"trellis_dashboard {__version__}: library {lib.root} ({len(sets)} dataset(s))")
    print(f"serving on {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)
    except KeyboardInterrupt:
        pass
    finally:
        lib.stop()
        app.config["JOBS"].cancel()
    return 0
