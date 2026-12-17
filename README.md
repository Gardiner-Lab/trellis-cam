# Trellis Cam

An open, research-grade **4K plant timelapse camera** built from a Raspberry Pi 5 (1 GB, USB-C
power, built-in real-time clock) and a Raspberry Pi Camera Module 3 **Wide**, in a 3D-printed
**bio-style** case with a GoPro-style mount and a USB stick for the photos. The prototype hangs
top-down, typically **30–40 cm** above a seedling tray; an HQ Camera + lens matched to the
height is the production camera. Any height from **0.35 to 2 m** works with either camera; see
[docs/research/MOUNTING_DISTANCE.md](docs/research/MOUNTING_DISTANCE.md) for pixels per seedling
and the lens per height. A more compact Pi Zero 2 W variant is documented as an alternative.

**Two cameras, pick what you have.** The **Pi 5 Trellis Cam** above is the full research camera.
The **[Trellis-CAM Light](light/README.md)** is a low-cost alternative on an **ESP32-CAM**
(OV2640, 2 MP, manual focus, photos on a microSD card) in a matching bio-style case
([light/case](light/case/README.md)), with its own hotspot, phone page and setup wizard. Both use
the same mounts and write the same folder and CSV layout, so the desktop tools read either. See
the comparison table at the top of [light/README.md](light/README.md).

- **Guided setup:** a 10-step **setup wizard** on the phone (`/setup`) takes a new camera from
  "just powered on" to "experiment running": clock, camera ID, storage check, tray framing, focus,
  lights on/off (dark-skip), **Set colour & lock**, image quality, schedule, test photo.
- **Consistent data:** exposure, white balance and focus are locked, captures are aligned to the
  wall clock, every photo gets a JSON metadata sidecar and a row in a CSV log, and every change
  is logged in `events.csv`.
- **Image quality:** optional **multi-frame averaging** (noise ÷ √N) and **RAW (DNG) on every
  photo**, so white balance can be redone later without loss.
- **Automatic adjustment, research-safe:** white balance and exposure locked by default (daily,
  bounded or a permanent grey-card reference as options), focus re-checked once a day after
  lights-on, focus-drift warnings. Every change is logged and goes into the next sidecar.
- **Measurement calibration:** a phone **calibration wizard** (`/calibrate`: scale bar,
  checkerboard, colour chart, flat field, optional reference patch) and a desktop tool
  (`python -m trellis_calib`) that computes px/mm, lens distortion and a colour correction,
  writes `report.html`, and checks that the profile is still valid (camera moved, refocused).
- **No network needed:** the camera broadcasts its own Wi-Fi hotspot; the captive portal opens
  the camera page (or the setup wizard on a new camera). Live view, settings, gallery, day ZIPs.
  An optional Bluetooth toggle switches the hotspot on and off and reports storage alerts.
- **Skips the dark:** scheduled shots are skipped when the lights are off, and every skip is
  logged.
- **Plug-and-play USB storage:** plug in any USB stick (any name or none, exFAT recommended,
  formatting optional), on by default. With several sticks the one with the most free space is
  used and the next takes over when it is full or removed. Photos taken while no stick was in
  move from the SD card to a stick by themselves. **Nearly full / full** alerts appear in the web
  UI and in the Bluetooth status.
- **Desktop tools:** a stabilised, deflickered 4K timelapse renderer (optionally undistorted and
  colour-corrected with the calibration profile), a review dashboard (charts, compare, notes,
  renders, plant results, calibration page) and plant segmentation with **SAM 3.1** or a simple
  colour backend.

```
 ┌──────── Trellis Cam (Pi 5 1GB + Camera Module 3 Wide, bio case) ────────┐
 │ scheduled 12 MP JPEG (+ DNG) + JSON sidecar ──► USB stick(s) or microSD │
 │ Wi-Fi hotspot 10.42.0.1 ──► phone: setup wizard · live · settings ·     │
 │                              gallery · calibration wizard                │
 │ Bluetooth (PIN) ──► hotspot on/off, storage alerts                      │
 └─────────────────────────────────────────────────────────────────────────┘
            │ USB stick / day ZIPs / scp / SD card
            ▼
 Desktop: trellis_render (4K video) · trellis_dashboard (review) ·
          trellis_calib (measurement profile) · trellis_segment (plants, SAM 3.1)
```

## Hardware summary

| Part | Prototype |
|---|---|
| Computer | Raspberry Pi 5, 1 GB, passive heatsink |
| Camera | Camera Module 3 **Wide** (102° × 67°), top-down, typically at 30–40 cm (~6.2 px/mm at 30 cm). HQ Camera (production) with an 8 / 12 / 16 mm lens for ~1 / 1.5 / 2 m. Supported 0.35–2 m: [MOUNTING_DISTANCE.md](docs/research/MOUNTING_DISTANCE.md). |
| Cable | Official Standard–Mini **200 mm**, folded (Z-fold) inside the case |
| Case | Bio style: [`body_wide_fold200_usb_bio.stl` + `lid_wide_fold200_usb_bio.stl`](hardware/case/README.md): fold cage, USB-A stick opening in the lid top, logo on the side, back GoPro mount (`mount_hole_h` 13; tighten finger-tight + ¼ turn). PETG, ~95 g, no supports. |
| Storage | High-endurance microSD 128 GB (OS) + **SanDisk Ultra Fit 256 GB** USB stick (photos) |
| Power | Official **15 W** USB-C PSU (5.1 V 3 A). The Pi 5 then limits USB devices to 600 mA in total; a stick draws ~100–300 mA, so this is enough. The 27 W PSU is only for power-hungry USB devices such as an SSD. |
| Labels | Bio strip (58 × 15 mm, lid top) + hang tag, with a QR code to the camera page. **Never** the Wi-Fi password or the Bluetooth PIN. |

**Storage for a 3-week run with RAW on every photo:** 10-minute interval = 3,024 photos,
~83–94 GB (JPEG + ~24 MB DNG each): use a **256 GB** stick (128 GB is the bare minimum).
JPEG-only is ~0.5–1 GB/day. See [BOM §6](hardware/BOM.md).

## Documentation

| Read this | For |
|---|---|
| [docs/quickstart/](docs/quickstart/README.md) | Laminated quick start card ([PDF](docs/quickstart/quickstart-card.pdf)) |
| [docs/USER_MANUAL.md](docs/USER_MANUAL.md) | Day-to-day use: setup wizard, settings, USB stick, data formats, desktop tools ([PDF user guide](docs/user_guide/Trellis_Cam_User_Guide.pdf)) |
| [docs/BUILD.md](docs/BUILD.md) | Printing, assembly (cable fold, USB stick), flashing, install, field setup, rendering |
| [docs/CALIBRATION.md](docs/CALIBRATION.md) | Locking, auto-adjust modes, white-balance options, calibration wizard, `trellis_calib`, validity |
| [docs/calibration/](docs/calibration/TARGETS.md) | Printable checkerboard and scale bars; [grey / PTFE reference (advanced)](docs/calibration/grey_reference/README.md) |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Symptom → cause → fix, diagnostics ([PDF](docs/troubleshooting/TROUBLESHOOTING.pdf)) |
| [hardware/BOM.md](hardware/BOM.md) | Parts, prices, storage maths, alternatives |
| [hardware/ORDERING.md](hardware/ORDERING.md) | Shop-by-shop order checklist (plus [order_list.csv](hardware/order_list.csv)) |
| [hardware/case/README.md](hardware/case/README.md) | 3D-printed case: variants, cable fold, mount, assembly; [PRINTING.md](hardware/case/PRINTING.md) for slicer settings; [FEA](hardware/case/fea/README.md); HQ variant [hq/](hardware/case/hq/README.md); Pi Zero 2 W variant [zero2w/](hardware/case/zero2w/README.md) |
| [hardware/label/README.md](hardware/label/README.md) | Camera labels (bio strip + hang tag) |
| [hardware/grey_card_holder/README.md](hardware/grey_card_holder/README.md) | Printed holder for a permanent grey card / PTFE tab (optional) |
| [docs/reports/STRESS_TEST_REPORT.md](docs/reports/STRESS_TEST_REPORT.md) | GoPro mount stress test (FEA) report ([PDF](docs/reports/STRESS_TEST_REPORT.pdf)) |
| [docs/prototype/TEST_PLAN.md](docs/prototype/TEST_PLAN.md) | Prototype hardware test plan ([results template](docs/prototype/results_template.csv)) |
| [desktop/trellis_segment/README.md](desktop/trellis_segment/README.md) | Plant segmentation and tracking (SAM 3.1 / colour) |
| [desktop/trellis_calib/INTEGRATION.md](desktop/trellis_calib/INTEGRATION.md) | Using a calibration profile from code |
| [device/ble/README.md](device/ble/README.md) | Bluetooth hotspot toggle (nRF Connect / `toggle.html`) |
| [docs/ideas/PI5_FEATURES.md](docs/ideas/PI5_FEATURES.md) | Ideas for later Pi 5 features |

## Repository layout

```
device/                 runs on the Pi
  trellis_cam/          capture service, web UI, setup + calibration wizards (python3 -m trellis_cam)
  ble/                  Bluetooth hotspot toggle (BlueZ GATT)
  install.sh            installer (--hotspot, --rtc, --no-ble, --no-usb-storage)
  usb_storage.sh        USB-stick mount helper (installed as trellis-usb)
  hotspot.sh            Wi-Fi hotspot up/down/status (NetworkManager)
  diagnose.sh           health check + redacted support bundle
  config.example.yaml   all settings, commented
desktop/                runs on your PC
  trellis_render/       4K timelapse renderer (python -m trellis_render)
  trellis_dashboard/    review dashboard (python -m trellis_dashboard)
  trellis_calib/        measurement calibration: profile + report.html (python -m trellis_calib)
  trellis_segment/      plant segmentation + tracking (python -m trellis_segment)
hardware/               BOM, ordering checklist, OpenSCAD case + STLs, labels, grey-card holder
docs/                   build, user manual, calibration, troubleshooting, quick start, reports
tests/                  unit/integration tests (mock camera, synthetic frames)
```

## Quick start

**On the Pi** (Raspberry Pi OS Lite 64-bit, Bookworm; see [BUILD.md](docs/BUILD.md)):

```bash
git clone <this repo> ~/trellis-cam && cd ~/trellis-cam
sudo bash device/install.sh --hotspot            # add --rtc if the RTC battery (Pi 5) or a DS3231 (Zero) is fitted
```

USB-stick storage is installed and on by default (`--no-usb-storage` opts out). Plug in a stick,
join the `Trellis-<camera_id>` Wi-Fi network with a phone: the **setup wizard** opens by itself
(or browse to `http://10.42.0.1/setup`). Work through the 10 steps and tap **Start experiment**.
For measurements in mm, run the calibration wizard (`http://10.42.0.1/calibrate`) next.
Health check: `sudo bash /opt/trellis-cam/diagnose.sh`.

**On the desktop** (Windows, PowerShell; Python 3.9+):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r desktop\requirements.txt     # numpy, opencv, pillow, imageio-ffmpeg, flask, scipy, pyyaml
cd desktop
..\.venv\Scripts\python -m trellis_render D:\trellis\exp01 -o exp01.mp4 --fps 30 --overlay --report exp01.csv
..\.venv\Scripts\python -m trellis_calib D:\trellis\exp01\_calibration\<session>   # profile + report.html
..\.venv\Scripts\python -m trellis_dashboard D:\trellis                             # http://127.0.0.1:8090/ (and /calib/)
```

**SAM 3.1 segmentation (optional)** needs its own environment, **`.venv-sam` with Python 3.12**,
PyTorch with CUDA and `desktop\requirements-sam.txt`. The SAM 3.1 weights are **gated** on
Hugging Face: accept Meta's licence and log in yourself (`hf auth login` in `.venv-sam`).
Without it, `trellis_segment` uses the colour backend. Steps:
[desktop/trellis_segment/README.md](desktop/trellis_segment/README.md).

## Development

Everything except the Pi-only parts runs on a normal PC: `--mock` gives a synthetic camera.

```bash
cd device && ../.venv/Scripts/python -m trellis_cam --config ../scratch/config.yaml --mock --port 8080
.venv/Scripts/python -m unittest discover -s tests                    # from the repo root
python tests/make_synthetic.py OUT_DIR --count 30 --size 960x540      # fake capture data
```

## Status

Version 0.1.0. Not yet tested on real hardware. Everything below has only run against the mock
camera, synthetic frames and fake system commands. The checks are in the
[prototype test plan](docs/prototype/TEST_PLAN.md):

- Picamera2 / libcamera behaviour on the Pi 5 (and Pi Zero 2 W), including colour channel order,
  the live-view encoder, auto-adjust apply latency, DNG `AsShotNeutral` and Pi 5 thermals in the
  closed bio case with the folded cable.
- The folded 200 mm cable: contact side and fit in the cage.
- USB-stick storage with real sticks: failover, migration, alerts.
- The NetworkManager hotspot and captive portal (landing on `/setup`) on iOS and Android.
- The BlueZ Bluetooth service.
- The real-time clock: the Pi 5's built-in clock with its battery, or a DS3231 module on the Zero.
- Case fit: Wi-Fi antenna clearance, SD-card slot, USB-C plug and USB stick clearance,
  GoPro-style fingers.
- The calibration wizard and SAM 3.1 on a real tray.
- RIFE frame interpolation.
- The dark-skip lux thresholds with real grow lights.

## License

[MIT](LICENSE): the software, firmware, case designs (SCAD/STL) and documentation in this repository. Third-party models and tools keep their own licences (for example SAM, see above).
