"""Keep the device tests away from real hardware when they run ON a camera (a Pi with a stick in).

The CaptureService defaults have ``storage.usb.enabled: true`` and probe the real /proc/mounts,
lsblk and the root mount helper: a test run on a camera would then write test photos to the
user's USB stick. Device tests therefore (1) put ``NO_USB`` into their config and (2) call
``block_real_usb(self)`` in setUp, which replaces every usb_storage function that looks at or
changes real devices with an inert fake. USB behaviour itself is tested with fake mounts only
(test_device_usb_storage.py).
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

from trellis_cam import usb_storage  # noqa: E402

NO_USB = {"enabled": False}

_FAKES = {
    "list_sticks": lambda mount_root: [],
    "candidate_devices": lambda label, mount_root: {"eligible": [], "excluded": []},
    "helper_info": lambda key: {},
    "run_helper": lambda action, key=None: (False, "real USB helper disabled in tests"),
    "write_request": lambda kind, value: False,
    "sync_all": lambda: None,
    "read_mounts": lambda path="/proc/mounts": [],
    "lsblk_json": lambda: '{"blockdevices": []}',
}


def block_real_usb(testcase) -> None:
    for name, fake in _FAKES.items():
        p = mock.patch.object(usb_storage, name, fake)
        p.start()
        testcase.addCleanup(p.stop)
