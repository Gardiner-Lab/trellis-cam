# Trellis Cam

An open, research-grade **4K plant timelapse camera** built from a Raspberry Pi 5 (1 GB, USB-C
power, built-in real-time clock) and a Raspberry Pi Camera Module 3, in a 3D-printed case with an
action-cam (GoPro-style) mount. A more compact Pi Zero 2 W variant is documented as an
alternative.

- **Consistent data:** exposure, white balance and focus can be locked, captures are aligned
  to the wall clock, every photo gets a JSON metadata sidecar, and each capture adds a row to a
  CSV log.
- **No network needed:** the camera broadcasts its own Wi-Fi hotspot. Join it with a phone to see
  a live view for aiming and focusing, change settings, sync the clock and download photos. An
  optional Bluetooth toggle switches the hotspot on and off.
- **Skips the dark:** scheduled shots are skipped when the lights are off, and every skip is
  logged.
- **Plug-and-play USB storage:** plug in any USB stick (exFAT recommended, formatting optional)
  and photos go to it; with several sticks the one with the most free space is used and the next
  takes over when it is full. Photos taken while no stick was in move to a stick by themselves,
  and a banner warns before a stick fills up. Without a stick, photos go to the SD card.
- **Photos stay with the camera.** You render the timelapse later on a desktop: stabilised,
  deflickered 4K (3840×2160) H.264 or H.265, with optional frame interpolation and a per-frame
  report.
- **Review dashboard:** a local web app for scrubbing through frames, viewing metadata charts,
  spotting gaps, comparing frames, adding notes and starting renders.

```
 ┌───────────── Trellis Cam (Pi 5 1GB + Camera Module 3) ──────────────┐
 │ scheduled 12 MP JPEG + JSON sidecar ──► USB stick(s) or microSD      │
 │ Wi-Fi hotspot 10.42.0.1 ──► phone: live view · settings · gallery    │
 │ Bluetooth (PIN) ──► hotspot on/off                                   │
 └──────────────────────────────────────────────────────────────────────┘
            │ day ZIPs / scp / SD card
            ▼
 Desktop: trellis_render (4K video) · trellis_dashboard (review)
```

## Documentation

| Read this | For |
|---|---|
| [hardware/BOM.md](hardware/BOM.md) | Parts, prices, storage maths, alternatives |
| [hardware/ORDERING.md](hardware/ORDERING.md) | Shop-by-shop order checklist (plus [order_list.csv](hardware/order_list.csv)) |
| [hardware/case/README.md](hardware/case/README.md) | 3D-printed case (Pi 5): print settings, hardware, assembly. Pi Zero 2 W variant: [hardware/case/zero2w/](hardware/case/zero2w/README.md) |
| [docs/BUILD.md](docs/BUILD.md) | Assembly, flashing, install, first setup |
| [docs/USER_MANUAL.md](docs/USER_MANUAL.md) | Day-to-day use, settings reference, data formats |
| [docs/CALIBRATION.md](docs/CALIBRATION.md) | Focus, exposure/WB lock, colour card, scale, multi-camera consistency |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Symptom → cause → fix, diagnostics |
| [device/ble/README.md](device/ble/README.md) | Bluetooth hotspot toggle (nRF Connect / `toggle.html`) |

## Repository layout

```
device/                 runs on the Pi
  trellis_cam/          capture service + web UI (python3 -m trellis_cam)
  ble/                  Bluetooth hotspot toggle (BlueZ GATT)
  install.sh            installer (--hotspot, --rtc, --no-ble)
  hotspot.sh            Wi-Fi hotspot up/down/status (NetworkManager)
  diagnose.sh           health check + redacted support bundle
  config.example.yaml   all settings, commented
desktop/                runs on your PC
  trellis_render/       4K timelapse renderer (python -m trellis_render)
  trellis_dashboard/    review dashboard (python -m trellis_dashboard)
hardware/               BOM, ordering checklist, OpenSCAD case + STLs
docs/                   build, user manual, calibration, troubleshooting
tests/                  unit/integration tests (mock camera, synthetic frames)
```

## Quick start

**On the Pi** (Raspberry Pi OS Lite 64-bit, Bookworm; see [BUILD.md](docs/BUILD.md)):

```bash
git clone <this repo> ~/trellis-cam && cd ~/trellis-cam
sudo bash device/install.sh --hotspot            # add --rtc if the RTC battery (Pi 5) or a DS3231 (Zero) is fitted
```

Join the `Trellis-<camera_id>` Wi-Fi network with a phone; the camera page opens automatically
(or browse to `http://10.42.0.1`). Aim and focus in **Live**, press **Calibrate & lock**, set the
interval, then leave it running. Health check: `sudo bash /opt/trellis-cam/diagnose.sh`.

**On the desktop** (Windows, PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r desktop\requirements.txt
cd desktop
..\.venv\Scripts\python -m trellis_render D:\trellis\exp01 -o exp01.mp4 --fps 30 --overlay --report exp01.csv
..\.venv\Scripts\python -m trellis_dashboard D:\trellis
```

## Development

Everything except the Pi-only parts runs on a normal PC: `--mock` gives a synthetic camera.

```bash
cd device && ../.venv/Scripts/python -m trellis_cam --config ../scratch/config.yaml --mock --port 8080
.venv/Scripts/python -m unittest discover -s tests -p "test_*.py"     # from the repo root
python tests/make_synthetic.py OUT_DIR --count 30 --size 960x540      # fake capture data
```

## Status

Version 0.1.0. Not yet tested on real hardware. Everything below has only run against the mock
camera, synthetic frames and fake system commands. Check these on the first build:

- Picamera2 / libcamera behaviour on the Pi 5 (and Pi Zero 2 W), including colour channel order,
  the live-view encoder and Pi 5 thermals in the closed case.
- The NetworkManager hotspot and captive portal on iOS and Android.
- The BlueZ Bluetooth service.
- The real-time clock: the Pi 5's built-in clock with its battery, or a DS3231 module on the Zero.
- Case fit: Wi-Fi antenna clearance, SD-card slot, USB-C plug clearance, GoPro-style fingers.
- RIFE frame interpolation.
- The dark-skip lux thresholds with real grow lights.
