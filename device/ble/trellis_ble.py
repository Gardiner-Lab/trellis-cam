#!/usr/bin/env python3
"""Trellis BLE hotspot toggle - BLE GATT peripheral for BlueZ.

Lets a phone switch the camera's Wi-Fi hotspot (NetworkManager connection
"trellis-hotspot") on and off over Bluetooth Low Energy. See README.md.

    trellis_ble.py [--config /etc/trellis/ble.conf] [-v]   run the daemon (root)
    trellis_ble.py --status                                print status JSON (+ storage alert on stderr) and exit
    trellis_ble.py --check-config                          validate the config and exit

D-Bus/GLib are imported lazily (only when the daemon starts), so this file and
ble_logic.py can be imported and tested on machines without BlueZ.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ble_logic as L  # noqa: E402

log = logging.getLogger("trellis-ble")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Trellis BLE hotspot toggle")
    p.add_argument("--config", default=os.environ.get("TRELLIS_BLE_CONFIG", L.DEFAULT_CONFIG_PATH))
    p.add_argument("--status", action="store_true", help="print the status JSON once and exit")
    p.add_argument("--check-config", action="store_true", help="validate the config file and exit")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",  # journald adds timestamps
    )
    try:
        cfg = L.load_config(args.config)
    except L.ConfigError as exc:
        log.error("config error: %s", exc)
        return 2

    if args.check_config:
        print(f"config OK: name={cfg.advertised_name} connection={cfg.connection} "
              f"script={cfg.hotspot_script or '(nmcli)'} auto_off={cfg.auto_off_minutes:g} min "
              f"encryption={'yes' if cfg.encryption else 'no'}")
        return 0

    if args.status:
        ctl = L.build_controller(cfg)
        ctl.poll()
        print(ctl.status_bytes().decode("utf-8"))
        # Human-readable alert line on stderr, so stdout stays pure JSON (e.g. for `| jq`).
        if ctl.alert is not None:
            more = f" (+{ctl.alert.count - 1} more)" if ctl.alert.count > 1 else ""
            print(f"storage alert [{ctl.alert.level}]: {ctl.alert.text}{more}"
                  + (f" - {ctl.alert.message}" if ctl.alert.message else ""), file=sys.stderr)
        else:
            print("storage alert: none", file=sys.stderr)
        return 0

    if hasattr(os, "geteuid") and os.geteuid() != 0:
        log.warning("not running as root; BlueZ/NetworkManager calls may be denied")

    try:
        import ble_dbus  # noqa: WPS433 - lazy: needs python3-dbus + python3-gi
    except ImportError as exc:
        log.error("missing D-Bus bindings (%s); run: sudo apt install python3-dbus python3-gi", exc)
        return 3
    return ble_dbus.run(cfg)


if __name__ == "__main__":
    sys.exit(main())
