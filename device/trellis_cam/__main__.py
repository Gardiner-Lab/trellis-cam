"""Entry point: ``python -m trellis_cam --config PATH [--mock] [--host HOST] [--port PORT]``."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import __version__
from . import config as config_mod
from .camera import make_camera
from .capture import CaptureService, sd_notify, watchdog_enabled_by_systemd

log = logging.getLogger("trellis_cam")

DEFAULT_CONFIG = os.environ.get("TRELLIS_CONFIG", "~/trellis/config.yaml")


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="trellis_cam", description="Trellis Cam timelapse capture service")
    p.add_argument("--config", default=DEFAULT_CONFIG,
                   help="path to config.yaml (created from defaults if missing; default: %(default)s)")
    p.add_argument("--mock", action="store_true", help="use a synthetic camera (no Raspberry Pi needed)")
    p.add_argument("--host", default=None, help="web server bind address (default: config web.host)")
    p.add_argument("--port", type=int, default=None, help="web server port (default: config web.port)")
    p.add_argument("--log-level", default=os.environ.get("TRELLIS_LOG_LEVEL", "INFO"))
    p.add_argument("--version", action="version", version=f"trellis_cam {__version__}")
    return p.parse_args(argv)


STARTUP_HEARTBEAT_S = 900.0  # systemd heartbeats are sent at most this long while starting up


def _startup_heartbeat(done: threading.Event) -> None:
    """Keep systemd's WatchdogSec= satisfied while the service starts (scanning a stick with
    many photos, configuring the camera), but only for STARTUP_HEARTBEAT_S: a camera that hangs
    during start-up then gets the process killed and restarted. The CaptureService watchdog
    takes over once it is armed."""
    if not watchdog_enabled_by_systemd():
        return
    t0 = time.monotonic()

    def loop():
        while not done.wait(10.0) and time.monotonic() - t0 < STARTUP_HEARTBEAT_S:
            sd_notify("WATCHDOG=1")

    sd_notify("WATCHDOG=1")
    threading.Thread(target=loop, name="startup-heartbeat", daemon=True).start()


SHUTDOWN_DEADLINE_S = 12.0  # stop must finish well inside the unit's TimeoutStopSec=20
SHUTDOWN_JOIN_S = 5.0  # per background thread while stopping


def _arm_shutdown_guard(deadline_s: float = SHUTDOWN_DEADLINE_S) -> None:
    """End the process after ``deadline_s`` no matter what: a camera wedged inside libcamera
    (or a non-daemon thread stuck in it) must not keep `systemctl stop` waiting until SIGKILL."""
    if getattr(_arm_shutdown_guard, "armed", False):
        return
    _arm_shutdown_guard.armed = True

    def guard():
        time.sleep(deadline_s)
        log.error("shutdown did not finish within %.0f s (camera wedged?) - exiting now", deadline_s)
        for h in logging.getLogger().handlers:
            try:
                h.flush()
            except Exception:
                pass
        os._exit(0)

    threading.Thread(target=guard, name="shutdown-guard", daemon=True).start()


def _on_sigterm(signum, frame):
    # Turn SIGTERM (systemctl stop) into the same clean path as Ctrl-C, with a hard deadline.
    _arm_shutdown_guard()
    raise KeyboardInterrupt


def main(argv=None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=getattr(logging, str(args.log_level).upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    config_path = Path(os.path.expanduser(args.config))
    if not config_path.exists():
        log.info("config %s not found, creating it from defaults", config_path)
        config_mod.save(config_path, config_mod.load(config_path))
    cfg = config_mod.load(config_path)

    try:
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError, AttributeError):  # pragma: no cover
        pass

    started = threading.Event()
    _startup_heartbeat(started)
    camera = make_camera(args.mock)
    service = None
    try:
        service = CaptureService(config_path, camera, mock=args.mock)
        service.start()
        # Hung / dead camera -> log watchdog_restart + exit non-zero -> systemd restarts us.
        service.start_watchdog()
        started.set()
        host = args.host or cfg.get("web", {}).get("host", "0.0.0.0")
        port = args.port or int(cfg.get("web", {}).get("port", 8080))
        log.info("trellis_cam %s: camera=%s data_dir=%s web=http://%s:%d",
                 __version__, "mock" if args.mock else "picamera2", service.data_dir, host, port)

        from .web import create_app

        app = create_app(service)
        app.run(host=host, port=port, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        log.info("shutting down")
    finally:
        # Ignore further signals while cleaning up.
        try:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        except (ValueError, OSError, AttributeError):  # pragma: no cover
            pass
        _arm_shutdown_guard()
        if service is not None:
            service.stop(join_timeout=SHUTDOWN_JOIN_S)
        try:
            if camera.close() is False:  # bounded: gave up on a wedged camera
                log.error("camera did not close cleanly")
        except Exception:
            log.exception("closing camera failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
