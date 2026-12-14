# Trellis Cam: what else could the Raspberry Pi 5 do?

> **Status: ideas only (14-12-2026).** Nothing in this file is implemented. It lists options for you
> to choose from. Facts are linked to sources. Prices are rough EUR estimates that I did **not**
> check against live EU shop stock. Every price in this file is **(unverified)** unless it comes from
> [hardware/BOM.md](../../hardware/BOM.md), which was stock-checked on 14-12-2026. Times, RAM figures and
> power figures marked *(est.)* are my own estimates. Measure them on the first real unit.

**Baseline assumed:** the current build: a Pi 5 **1 GB**, a Camera Module 3 on the CAM/DISP port nearer
the Ethernet jack (`mipi_port = "eth"` in `hardware/case/trellis_case.scad`), a 15 W USB-C PSU, the RTC
battery and a passive heatsink. The Pi stands upright in a closed PETG case with its component side
facing the camera, and the Ethernet and USB ports are enclosed. The device runs Raspberry Pi OS
Bookworm Lite, a 2.4 GHz hotspot on channel 6 (`device/hotspot.sh`), and a Flask web UI with a
software-JPEG live view on Pi 5 (`camera.py::_start_encoder`). Data stays on the microSD.

---

## Summary table

Legend: **Effort** S = days, M = 1-3 weeks, L = more than a month. **RAM**: does it fit in 1 GB?
**Case**: does it need a case change?

| # | Idea | Research value | Extra hardware (≈ EUR) | Effort | 1 GB OK? | Case change? | Tier |
|---|---|---|---|---|---|---|---|
| 1 | **On-device canopy cover / green-area index per frame** + growth curve in phone UI | ★★★ | none | S-M | Yes | No | **Quick win** |
| 2 | **System health per frame** (PMIC input voltage, power, SoC temp, throttling) in sidecar/CSV | ★★ | none | S | Yes | No | **Quick win** |
| 3 | **Daily preview timelapse / flipbook** on the Pi | ★★ | none | S | Yes | No | **Quick win** |
| 4 | **Power button = safe shutdown** (document it, plus an event-log entry) | ★★ | none (already reachable via pin hole) | S | Yes | No | **Quick win** |
| 5 | **5 GHz hotspot option** (faster day-ZIP downloads) | ★ | none | S | Yes | No | **Quick win** |
| 6 | **Exposure bracketing / RAW (DNG) on selected frames** | ★★ | none (bigger SD helps) | S-M | Yes | No | Quick win (optional) |
| 7 | **Environment sensors** (T/RH, CO₂, light) logged into every sidecar | ★★★ | €15-60 | M | Yes | Small: cable gland | **Next** |
| 8 | **USB auto-offload** of day folders to a USB stick | ★★ | €10-25 stick | S-M | Yes | Small (optional USB opening exists) | **Next** |
| 9 | **GPIO fill-light / flash at capture time** | ★★★ | €10-30 | S-M | Yes | Small: cable gland | **Next** |
| 10 | **Lens/window anti-fog heater** driven by dew point | ★★ | €5-15 (+ #7) | S | Yes | Small | **Next** |
| 11 | **Wired Ethernet + NAS sync + NTP + MQTT + fleet dashboard** | ★★★ | €0-5 cable (+ PoE: see 12) | M | Yes | **Yes**: RJ45 opening | Next / Later |
| 12 | **PoE+ (one cable for power and data)** | ★★ | €25-40 HAT + €25 injector | S (sw) | Yes | **Yes**: HAT height + RJ45 | Later |
| 13 | **Second camera** (top + side, NoIR night, stereo) | ★★★ (top+side) / ★ (stereo) | €29 per CM3 + cable | M (top+side), L (stereo) | Tight but OK *(est.)* | **Yes** | Later |
| 14 | **NoIR + 940 nm IR night imaging** | ★★ | €28 NoIR + €10-20 IR | S-M | Yes | Small/Yes | Later |
| 15 | **RTC wake / halt, or suspend-to-RAM between shots** (battery/solar) | ★★ (field) / ★ (mains labs) | battery/solar kit | M-L | Yes | Depends | Later / experimental |
| 16 | **NVMe storage** (M.2 HAT+ Compact) | ★ (★★ if RAW or two cameras) | €15 HAT + €30-60 SSD | S | Yes | **Yes** | Later |
| 17 | **CPU-based ML** (leaf counting, segmentation, disease flags) | ★★ | none | L | Small models only *(est.)* | No | Later / experimental |
| 18 | **AI accelerators** (AI HAT+, AI HAT+ 2, AI Camera) | ★ | €70-200+ | L | AI HAT+: tight; HAT+ 2: OK | **Yes** | Experimental, probably skip |
| 19 | **Sensor HDR / Pi 5 ISP HDR** | ★ (often harmful to quant. work) | none | S | Yes | No | Experimental |
| 20 | **Run the review dashboard on the Pi** | ★ | none | M | Browse yes, render no | No | Experimental |
| 21 | **PTP / software frame sync across Pis** | ★ (only for stereo across units) | none | M | Yes | Needs Ethernet | Experimental |

**Needs a 2/4 GB Pi 5:** none of the recommended items. These are the borderline cases on 1 GB:
running OpenCV-heavy rendering or stabilisation on the Pi (#20), mid-size ML models on the CPU (#17),
and the original AI HAT+, which uses host RAM for the model (#18). Two full-resolution cameras
streaming live at the same time (#13) is tight. Capturing from them one after the other fits.

**Needs a case change:** #11, #12, #13 and #16 always. #18 always. #14 if the NoIR is a second camera.
#7, #9 and #10 only need a small cable gland or grommet.

---

## Why the Pi 5 (and not the Zero 2 W) makes these possible

- **CPU:** 4× Cortex-A76 at 2.4 GHz against the Zero 2 W's 4× Cortex-A53 at 1 GHz with 512 MB RAM.
  Per-frame image analysis at useful resolutions takes milliseconds to a second on a Pi 5, and
  noticeably longer on a Zero *(est.)*.
- **I/O the Zero doesn't have:** two CAM/DISP (MIPI) connectors, PCIe 2.0 ×1 (Gen 3 optional,
  uncertified), Gigabit Ethernet with PoE+ support through a HAT, USB 3, a power button, a built-in RTC
  with wake alarm, and a PMIC with ADC readout
  ([Pi 5 hardware docs](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)).
- **Caveat:** the Pi 5 has **no hardware H.264/JPEG encoder**. It uses software encoders
  ([camera software docs](https://www.raspberrypi.com/documentation/computers/camera_software.html)).
  Trellis already handles this for the live view (`camera.py` skips `MJPEGEncoder` on Pi 5).
- **Price context:** the 1 GB Pi 5 launched at $45 on 1-12-2025 and was protected from the
  memory-driven price rises. Every model with more RAM has gone up several times since
  ([Raspberry Pi news](https://www.raspberrypi.com/news/1gb-raspberry-pi-5-now-available-at-45-and-memory-driven-price-rises/),
  [Feb 2026 rises](https://www.raspberrypi.com/news/more-memory-driven-price-rises/),
  [Tom's Hardware](https://www.tomshardware.com/raspberry-pi/component-shortages-drive-raspberry-pi-prices-up-by-up-to-23-percent-escalating-lpddr4-lpddr5-costs-trigger-the-third-price-hike-of-the-year)).
  That is a strong reason to keep every feature **1 GB-compatible**.

---

## 1. On-device plant analysis: canopy cover / green-area index (quick win)

**What it enables.** For every frame: projected green leaf area (in pixels, or in mm² after scale
calibration), canopy cover %, mean greenness (ExG = 2g−r−b on chromatic coordinates, or an HSV hue
band), and optionally width, height and convex hull of the largest blob. You get a **live growth
curve in the phone UI** during the experiment, early warning when a plant wilts or collapses (sudden
area drop), and a ready-made CSV column for analysis. This is the standard low-cost phenotyping
pipeline. PlantCV has been used on exactly this kind of Raspberry Pi timelapse imagery
([Tovar et al., Appl. Plant Sci. 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC5895192/);
[bioRxiv preprint](https://www.biorxiv.org/content/10.1101/183822v1.full.pdf)).

**Pi 5 reason.** At 4608×2592 the frame is 12 Mpx. Computing an index on a 1152×648 downsample
(1/4 scale) with numpy takes tens of ms on an A76 *(est.)*. The Zero 2 W could only do it on tiny
thumbnails without delaying the schedule.

**Hardware.** None. It works much better with the existing manual WB/exposure lock and the colour card
(`docs/CALIBRATION.md`).

**Software (S-M).**
- `capture.py`: there is already an exposure-check step on a ≤320 px subsample (`STATS_WIDTH`,
  histogram, clipping). Add a `plant` block next to it at a configurable width (default ~1152 px).
  Write it to the sidecar `metadata` and append CSV columns (`green_px`, `canopy_pct`, `exg_mean`).
  Append them **at the end** of `CSV_FIELDS`, as `clipped_high_pct` was.
- `config.py`: `analysis: {enabled, width, method: exg|hsv, threshold, roi: [x,y,w,h], mm_per_px}`.
  An **ROI** is important so pots, labels and the colour card are excluded.
- `web.py` + UI: an `/api/growth` endpoint reading `captures.csv`, a sparkline on Status, and a mask
  overlay on the Live tab for tuning the threshold.
- Desktop: `trellis_render --report` and the dashboard charts can read the new columns as-is.
- Prefer plain numpy over PlantCV on the device. PlantCV pulls in OpenCV, matplotlib and others, and
  isn't packaged for the system Python that Picamera2 needs. OpenCV `python3-opencv` from apt is fine
  if needed for morphology.

**1 GB / thermal / case.** A 1152×648×3 float32 working set is about 9 MB. Negligible CPU load once
per interval.

**Risks.** Thresholds break under purple/magenta grow LEDs and when exposure isn't locked. Overlapping
leaves mean *projected* area understates true leaf area. Report it as "projected green area", not LAI.
Soil algae and moss count as green, which the ROI and a minimum blob size mitigate.

---

## 2. Per-frame system health from the PMIC (quick win)

**What it enables.** It adds data-quality provenance to every frame: input voltage (detects a failing
PSU or undervoltage), estimated board power, SoC temperature, and `get_throttled` flags. A reviewer can
tell whether a gap or a soft frame happened during throttling or a brown-out. The sidecar already has
`sensor_temperature`. Adding SoC temperature and humidity (#7) gives a full picture of the case
microclimate.

**Pi 5 reason.** The Pi 5 PMIC exposes per-rail voltage and current ADCs via
`vcgencmd pmic_read_adc`, including `EXT5V_V` at the USB-C input
([Raspberry Pi PMIC whitepaper](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-004340-WP-2-Extra%20PMIC%20features%20on%20Raspberry%20Pi%204%20and%20Compute%20Module%204.pdf);
[Arm learning path on reading the Pi 5 PMIC](https://learn.arm.com/learning-paths/cross-platform/rpi5-energy-per-token/read-the-pmic/)).
The summed rail power under-reads total board power. One user's calibration is
`real ≈ 1.1451 × pmic + 0.5879 W` ([jfikar/RPi5-power](https://github.com/jfikar/RPi5-power)).
Store the raw values and treat power as **approximate**. Newer kernels also have a
`raspberrypi-pmic-hwmon` driver ([kernel docs](https://docs.kernel.org/next/hwmon/raspberrypi-pmic-hwmon.html)).
The Zero 2 W has no such PMIC readout.

**Hardware.** None.

**Software (S).** Add a `system` block in `capture.py`'s sidecar (`soc_temp_c`, `throttled`,
`ext5v_v`, `pmic_power_w_est`) plus CSV columns. Cache the values and refresh at most once per
capture, because each `vcgencmd` call takes noticeable time. `diagnose.sh` could print the same.
The service user is already in the `video` group, which `vcgencmd` needs.

**Risks.** `vcgencmd` output format can change between firmware versions, so parse defensively and
never fail a capture over it.

---

## 3. Daily preview timelapse / flipbook on the Pi (quick win)

**What it enables.** You can check yesterday's growth on the phone without copying 70+ GB. It catches
drift, focus loss, a fallen label or a dead plant days earlier.

**Two options:**
- **(a) Flipbook, no encoding (recommended first):** the web UI already has 480 px thumbnails in
  `.thumbs/YYYY-MM-DD/`. Add a "Play day / Play last 7 days" button that preloads thumbnails and steps
  through them in the browser. Zero CPU on the Pi, no new dependencies.
- **(b) Real MP4:** a nightly job, run with `nice`/`ionice`, uses `ffmpeg -c:v libx264` (software,
  since the Pi 5 has no hardware encoder) on the thumbnails or on 1280×720 downscales. 144 frames at
  720p encode in seconds on a Pi 5 *(est.)*, and memory stays well under 200 MB *(est.)*. Keep it
  **720p or less** on the device. 4K, stabilised and deflickered output stays on the desktop.

**Software (S).** (a) touches `web.py` and the static UI only. (b) adds an `ffmpeg` apt dependency in
`install.sh`, a systemd timer, and `<data_dir>/.previews/`. Skip a day's encode if a capture is due
within N seconds, so it never collides with the schedule.

**Risks.** (b) adds SD writes (a few MB/day, trivial) and CPU heat at night (seconds per day,
trivial).

---

## 4. Power button as safe shutdown (quick win, mostly documentation)

**What it enables.** A technician can shut a camera down cleanly at the end of an experiment or
before moving it: no phone, no SSH, no SD corruption.

**Pi 5 facts.** On Raspberry Pi OS Lite, **a single press starts a clean shutdown**. Holding the button
forces a hard power-off, and a press on a halted-but-powered board starts it again
([Pi 5 docs, power button section](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)).
The case already provides access through `pwr_button = "pin"` (paper-clip hole) or `"flex"`
(printed flexure) in `trellis_case.scad`. `trellis_cam/__main__.py` already turns SIGTERM into a clean
stop.

**Software (S).**
- Log a `shutdown` event to `events.csv` from the SIGTERM path, so shutdowns appear as data
  discontinuities. Check whether it already does.
- Document "press once, wait for the green LED to stop, then unplug" in `USER_MANUAL.md`
  (sections 6.6 and 10). Optionally, the Status page could show "last shutdown: clean/unclean".
- Optional: make an accidental press harder, for example by having logind ignore a short press and
  using a long-press handler. That's probably unnecessary with a recessed pin hole.

**Risks.** Warn users that **holding** the button is a hard power cut.

---

## 5. 5 GHz hotspot option (quick win)

**What it enables.** Faster day-ZIP downloads over the hotspot. A day at 0.4-0.7 GB takes minutes on
2.4 GHz.

**Pi 5 reason.** The Pi 5's Wi-Fi is dual-band 802.11ac. The Zero 2 W is 2.4 GHz only, which is why
`hotspot.sh` hard-codes `band bg`, `channel 6`.

**Software (S).** Add `--band a|bg` to `hotspot.sh` and a config field. Choose a **non-DFS channel**
(36-48 in the EU) so the AP comes up immediately.

**Risks.** Shorter range and worse penetration through metal racks, walls and water-filled plant
canopies. Some older phones don't do 5 GHz. Keep 2.4 GHz as the default.

---

## 6. Exposure bracketing and RAW/DNG on selected frames (quick win, optional)

**What it enables.**
- **RAW (DNG):** linear sensor data for radiometric work, such as colour indices computed before tone
  mapping, re-processing with a better colour matrix later, and recovering clipped highlights. The
  JPEG pipeline (gamma, tone curve, sharpening) is not linear.
- **Bracketing:** two or three locked exposures per slot, for example normal and −2 EV. That covers
  scenes with bright grow lights and deep canopy shadow. It's deterministic, unlike HDR (#19).

**Feasibility on 1 GB.** One raw buffer is small: 12 Mpx at 16 bit is about 24 MB *(est.)*. The Pi 5
camera pipeline stores raw frames compressed at 8 bit/pixel internally, and unpacked to 16 bit when
an application asks for it
([camera software docs](https://www.raspberrypi.com/documentation/computers/camera_software.html)).
The real limit is **storage**: a DNG is about 24 MB against 3-5 MB for a JPEG *(est.)*. At 144
shots/day that's about 3.5 GB/day, so a 128 GB card holds about a month. Write time to a high-endurance
microSD is around 1 s per frame *(est.)*.

**Recommended shape.** `camera.raw: off | calibration_only | every_n: 6` means "one DNG per hour" or
"only when calibrating / with the colour card". That keeps storage near today's numbers.

**Software (S-M).** `camera.py::capture` needs a raw stream in the still configuration and
`picam2.capture_request()` → `request.save_dng()`. `capture.py` handles naming (same stem, `.dng`),
the sidecar flag, and storage-maths warnings in the UI. The desktop renderer ignores `.dng` (verify in
`frames.py`).

**Risks.** Check Picamera2 DNG support on Pi 5 for the IMX708, and the raw format names, against the
current [Picamera2 manual](https://pip-assets.raspberrypi.com/categories/786-raspberry-pi-camera-module-3/documents/RP-008156-DS-2-picamera2-manual.pdf)
**(unverified)**. Free-space checks (`min_free_mb`) must account for 24 MB frames.

---

## 7. Environment sensors in every sidecar (next)

**What it enables.** This is probably the single biggest research upgrade. Every image is paired with
**air temperature, RH, VPD (computed), CO₂ and light** at the plant, time-aligned to the frame. Growth
rate can then be related to microclimate without a separate logger, and different benches and cameras
become comparable. It also enables #10 (anti-fog).

**Pi 5 reason.** Any Pi can read I2C, but the Pi 5 has the CPU headroom to poll sensors continuously,
log a 1-min environment CSV alongside the 10-min images, and run the web UI at the same time.
Pi 5-specific **gotcha**: the GPIO is behind the RP1 chip, so the legacy `RPi.GPIO` library does
not work. Use `gpiozero`/`lgpio`/libgpiod for GPIO, and standard `smbus2` for I2C.

**Hardware (≈ EUR, unverified):**

| Sensor | Measures | ≈ € | Note |
|---|---|---|---|
| Sensirion **SHT45** breakout (Adafruit, STEMMA QT/Qwiic), PTFE-membrane version for humid rooms | T, RH (±1-2 % RH) | 13-20 | [Pi Hut listing, £12](https://thepihut.com/collections/new-products-maker/products/adafruit-sensirion-sht45-precision-temperature-humidity-sensor-stemma-qt-qwiic) |
| Sensirion **SCD41** breakout (Pimoroni PIM587) | CO₂ (photoacoustic), T, RH | 43-50 | [Pimoroni EU €42.95](https://shop.pimoroni.com/en-eu/products/scd41-co2-sensor-breakout) (out of stock when checked) |
| VEML7700 / BH1750 lux breakout | Illuminance (lux) | 5-8 | Lux isn't PAR; fine for "lights on/off" and relative intensity |
| AS7341 11-channel spectral breakout | Rough spectrum → approximate PPFD after calibration | 15-20 | **Experimental**: needs calibration against a real quantum sensor |
| A real PAR quantum sensor (e.g. Apogee SQ-500 series USB/analog) | PPFD (µmol m⁻² s⁻¹) | 300-500 | Research-grade. Analog versions need an ADC (e.g. ADS1115, ~€10) |
| Qwiic/STEMMA QT cable 200-500 mm + Pi-to-Qwiic adapter | — | 3-6 | |

**Software (M).** A `sensors.py` module with a background poller thread and a pluggable driver
registry (`sht4x`, `scd4x`, `veml7700`). It needs `config.py: sensors: [...]`, an `environment` block
in each sidecar (nearest reading plus its age in seconds), new CSV columns, `<data_dir>/environment.csv`
at 1-min resolution, and a Status-tab readout. The dashboard can chart the columns.

**Case / humidity.** The sensor must sit **outside** the case. The Pi 5 heats the inside by several
°C, which would bias T and RH badly. Route a Qwiic cable through a **cable gland or grommet** in the
lid, and mount the sensor in a small shaded, ventilated radiation shield near canopy height. Choose
membrane-protected sensors for condensing rooms. The SCD41 needs occasional forced recalibration and
draws peaks of a few tens of mA, which is fine on 3.3 V.

**Risks.** I2C cables longer than about 1 m become unreliable. Keep them short or use a differential
I2C extender. Sensor drift: log the serial number and calibration date in the sidecar.

---

## 8. USB auto-offload of day folders (next)

**What it enables.** Field-friendly data retrieval: plug in a USB stick and every completed day folder
plus the CSVs are copied and verified. The LED blinks, or the UI shows "safe to remove". No phone,
no laptop. It also gives a second copy while the experiment is still running.

**Pi 5 reason.** USB 3 ports and fast SHA-256 hashing on the A76 make verified copies of tens of GB
practical. The Zero has one micro-USB OTG port and is far slower.

**Hardware.** A USB 3 stick or a small USB SSD, €10-25 for a 64-128 GB stick *(unverified)*.
**Power caveat:** with the 15 W (3 A) PSU, the Pi 5 limits **all USB ports to 600 mA in total**
(`hardware/BOM.md` §1b). A USB stick is fine. A USB SSD may need the **27 W PSU**.

**Software (S-M).** A udev rule triggers a systemd service, `trellis-offload`. It mounts read-write,
runs `rsync` (or Python with hash verification) for completed days only, writes a manifest with
hashes, syncs, unmounts, and logs an `offload` event. It never deletes from the SD automatically. At
most it offers "free space: delete days already verified on stick X" in the UI.

**Case.** `trellis_case.scad` already has `usb_a_cutout = false`, an opening over the outer USB 3
port, flagged "sheltered sites only". Alternatively, run a short USB extension out through a gland.

**Risks.** exFAT/NTFS sticks need extra packages (`exfatprogs`). Pulling the stick early: the
"safe to remove" indication must be clear. Copy I/O must not delay a capture, so use `ionice` and
pause the copy around capture slots.

---

## 9. GPIO-controlled fill light / flash at capture time (next)

**What it enables.** **Consistent illumination in every frame**, independent of the grow-light
spectrum, the day/night cycle and the greenhouse sun. It's the biggest single fix for colour-index
noise under purple/magenta horticultural LEDs (`hardware/BOM.md` §4 already recommends white light).
With a short flash, the camera can also image during the dark period, as long as the flash is too
short and dim to affect photoperiod. Check that for your species.

**How.** Locked exposure. Switch a high-CRI white LED panel on via MOSFET, wait 2-3 frames, capture,
switch off. The total light pulse is under 1 s. For night imaging with no photobiological effect, use
940 nm IR (#14).

**Pi 5 reason.** Precise, low-latency GPIO through RP1 plus fast capture keeps the pulse short. Not
unique to the Pi 5, but straightforward on it.

**Hardware (≈ €10-30, unverified).** A logic-level N-MOSFET module (e.g. IRLZ44N or AO3400 board),
a 5 V or 12 V high-CRI LED strip or panel, and a separate PSU for anything over ~1 A. Don't power
big LEDs from the Pi's 15 W supply.

**Software (S-M).** `camera.py::capture` gets `pre_capture`/`post_capture` hooks. `config.py`
gets `lighting: {gpio, warmup_ms, mode: always|dark_only|never}`. `capture.py` records
`fill_light: true` in the sidecar. The dark-skip logic (`skip_dark`) must evaluate **before** the
light is switched on, or be disabled when `mode = dark_only`.

**Case.** A cable gland for the 2-wire LED lead. Keep the MOSFET outside or on a small daughterboard.

**Risks.** Grow-light sync: if the room lights are on, the fill light only adds, so frames under
"lights on" and "lights off" still differ. Pick one regime per experiment. Optionally read the room
light state from a lux sensor (#7) or a contact or relay input.

---

## 10. Anti-fog heater for the lens window (next)

**What it enables.** Fewer foggy frames in humid growth rooms after irrigation or lights-on
transitions. Fogged frames are currently only caught afterwards, by the focus check and in review.

**How.** Use the SHT45 (#7) to compute the dew point. Turn a small heater on when window temperature
minus dew point drops below ~2 °C. The window temperature can come from a second small sensor or be
approximated from case temperature. The heater is a 5 V ring of SMD resistors or a small polyimide
heater pad (0.5-1 W) around the window pocket (`window_d = 15` in the SCAD), switched by a MOSFET.

**Hardware.** €5-15 *(unverified)* plus the sensor from #7.

**Software (S).** Hysteresis control in `sensors.py`, a `heater_on` field in the sidecar, an event log
entry.

**Thermal / power.** 0.5-1 W fits within the 15 W PSU budget. It warms the case slightly.

**Risks.** Heating the window can create a small heat shimmer or convection near the lens. Keep the
power low. Put it in the case window, not on the CM3 lens, because the AF voice coil is sensitive.

---

## 11. Wired Ethernet: NAS sync, NTP, remote access, MQTT, fleet dashboard (next / later)

**What it enables.**
- **Automatic sync** of finished day folders to a lab server or NAS (rsync over SSH, or an SMB mount)
  as soon as a network is present. That's off-site backup during long experiments.
- **NTP time:** removes reliance on phone clock sync. Every sidecar already records `ntp_synced`.
- **Remote access** to the web UI and the dashboard from the office. Watch the security implications:
  the UI has no login today.
- **MQTT** status and telemetry, such as last capture, free space, throttling and environment, into
  existing lab monitoring (Home Assistant, Grafana, Node-RED).
- **Fleet dashboard:** the desktop `trellis_dashboard` polls `/api/status` of N cameras found via
  mDNS/Avahi and shows a grid: last thumbnail, next shot, free disk, alerts.

**Pi 5 reason.** True Gigabit Ethernet. The Zero 2 W has no Ethernet at all. Wired also avoids the
Pi 5's single Wi-Fi radio having to choose between hotspot and lab Wi-Fi client, and many institutional
networks forbid self-made Wi-Fi access points but allow registered wired devices.

**Hardware.** A Cat6 cable, €2-5.

**Software (M).** NetworkManager profile for `eth0` that coexists with the hotspot on `wlan0`.
A `trellis-sync` systemd timer: rsync only completed days, with a bandwidth limit and resumable
transfers. An optional `mqtt` section (paho-mqtt from apt). Basic auth or token for the web UI when not
in hotspot-only mode. Fleet view in `desktop/trellis_dashboard`.

**Case: change required.** The Ethernet jack is currently enclosed (top of the upright Pi). That needs
an RJ45 opening in the lid top. Because the top faces up toward drips, use a **sealed RJ45
feed-through** or a short pigtail through a gland.

**Risks.** Security: SSH keys, no default passwords, and the web UI exposed on a lab LAN. Sync I/O
contending with capture: use `ionice` and rsync `--bwlimit`.

---

## 12. PoE+ (one cable for power and data) (later)

**What it enables.** One cable per camera through ceiling trays. No mains sockets inside humid growth
chambers, and central power-cycling from a managed PoE switch.

**Pi 5 facts.** The Pi 5 Ethernet jack supports **PoE+ (IEEE 802.3at) via a PoE+ HAT**
([Pi 5 docs](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)). The Pi 5's PoE
header moved, so Pi 4 PoE HATs don't fit
([Tom's Hardware](https://www.tomshardware.com/raspberry-pi/pineboards-poe-hat-brings-power-and-nvme-to-your-raspberry-pi-5)).
I found **no official Raspberry Pi PoE+ HAT for the Pi 5** in my search. One was described as "in final
stages" in 2025
([Tom's Hardware](https://www.tomshardware.com/raspberry-pi/raspberry-pis-new-poe-injector-supports-all-generations-of-poe-hats)),
so check raspberrypi.com before buying. Third-party options: Waveshare PoE HAT (H) slim
([Hackster](https://www.hackster.io/news/waveshare-s-new-raspberry-pi-5-power-over-ethernet-hat-drops-the-size-to-boost-compatibility-eb49e2bdd3fe)),
Waveshare PoE M.2 HAT+ with NVMe
([Pi Hut](https://thepihut.com/products/poe-m-2-hat-for-raspberry-pi-5)),
52Pi PoE+ with NVMe, which warns against also plugging in USB-C power
([Pi Hut](https://thepihut.com/collections/raspberry-pi-store/products/52pi-m-2-nvme-m-key-poe-hat-for-raspberry-pi-5)),
Argon Industria PoE+ (May 2026)
([LinuxGizmos](https://linuxgizmos.com/argon-industria-poe-hats-add-25w-ethernet-power-and-optional-nvme-to-raspberry-pi-5/)),
and Pineboards HatDrive! PoE+.
The official Raspberry Pi PoE+ Injector costs $25
([Raspberry Pi news](https://www.raspberrypi.com/news/raspberry-pi-poe-injector-on-sale-now-at-25/)).

**Hardware (≈ €25-40 HAT + €25 injector or a PoE switch port, unverified).**

**Software (S).** None beyond #11. Log the power source in the sidecar.

**Case: change required.** HAT height on the component side, which faces the camera in the current
upright layout, plus the RJ45 opening, plus heat from the HAT's DC-DC converter in a closed passive
case. A **combined PoE + M.2 HAT** would let one case redesign cover #11, #12 and #16.

**Risks.** Thermal: PoE converters run warm, so re-check `get_throttled` in summer. Never connect
USB-C power and PoE at the same time unless the HAT explicitly supports it.

---

## 13. Second camera on the second MIPI port (later)

**Variants, ranked by research value:**
1. **Top + side view** (★★★): rosette area from the top, plus height and stem elongation from the
   side. These are complementary phenotypes from one unit with shared timestamps.
2. **RGB + NoIR pair** (★★): RGB by day, NoIR plus 940 nm IR at night (#14). Continuous imaging
   without switching filters. True NDVI also needs a band-pass filter and calibration, so treat it
   as experimental.
3. **Stereo depth / 3D height** (★): a rigid known baseline, stereo calibration and disparity
   processing. Accuracy is limited at these baselines. Treat it as a research project in its own
   right.

**Pi 5 facts.** Two cameras connect directly to the Pi 5's dual MIPI connectors. **libcamera has no
stereoscopic support**, so the two cameras run independently, with no shared 3A
([camera software docs](https://www.raspberrypi.com/documentation/computers/camera_software.html)).
For Trellis that's fine, because exposure, WB and focus are locked per camera anyway. Picamera2 opens
them as `Picamera2(0)` and `Picamera2(1)`
([Tom's Hardware dual-camera guide](https://www.tomshardware.com/raspberry-pi/how-to-use-dual-cameras-on-the-raspberry-pi-5)).
The Zero 2 W has only one camera port.

**Hardware.** A second Camera Module 3 (€27.79 at DigiKey NL per BOM) plus a second 22-to-15-pin
cable (200/300/500 mm, €1-3). For side view on a separate arm, a 500 mm cable (price
**(unverified)**).

**Software (M for top+side; L for stereo).** `camera.py`: `make_camera()` returns a list. Each
`Picamera2Camera` takes an index. `config.py`: `cameras: [{id: top, port: 0, …}, {id: side, port: 1,
…}]` with per-camera calibration. `capture.py`: capture **one after the other** within the same
slot, then file names `<camera_id>-<view>_<UTC>.jpg` and per-view sidecars. `web.py`: a view
selector in Live, Gallery and Calibrate. Desktop: the renderer and dashboard need a "view" filter.
Not a big change, but it touches nearly every module.

**1 GB RAM.** One full-resolution still config holds a few buffers of ~18 MB (YUV420) to ~36 MB
(RGB888) per frame, plus raw buffers *(est.)*. Two cameras configured at once might use
~150-250 MB of buffers *(est.)*. Next to the OS (~150-250 MB), Flask and numpy, that should fit,
but **test with `free -m`**. Safer: keep only one camera streaming the live view (lores), and capture
the other one only on demand. Two live views at once over the hotspot would double the software-JPEG
CPU load.

**Case: change required.** A second camera boss and window, routing for the second ribbon, and for
side view a separate small camera pod on an arm. The second MIPI connector is at the HDMI side
(`mipi_port = "hdmi"` exists as a parameter).

**Risks.** Cable length and EMI at 500 mm. Two cameras double data volume and halve SD lifetime in
days. Mounting rigidity matters for stereo.

---

## 14. NoIR + 940 nm IR night imaging (later)

**What it enables.** Imaging through the dark period: nyctinastic leaf movement, circadian
growth (hypocotyl elongation peaks at night in many species), and pest activity. Today the dark is
skipped (`skip_dark`).

**Hardware.** Camera Module 3 NoIR (~€28, **(unverified)** stock) and a 940 nm IR LED board (€10-20)
via MOSFET (#9). BOM §2 explains why 940 nm and why NoIR is bad for daytime colour.

**Pi 5 reason.** On its own this works on any Pi. On the Pi 5 it can be a **second** camera (#13), so
daytime RGB colour data stays intact.

**Software (S-M).** Shares the lighting hooks from #9, plus `skip_dark` replaced by a
"switch to IR mode" schedule with separate locked exposure for IR frames, and a sidecar field
`illumination: ir940`.

**Risks.** Check that 940 nm is photobiologically inert for your species and protocol. Some black
PETG is IR-transparent, so test it (BOM §5). IR frames are monochrome-ish and need separate
processing and thresholds.

---

## 15. Low-power operation: RTC wake + halt, or suspend-to-RAM (later / experimental)

**What it enables.** Battery or solar deployments (field plots, unpowered greenhouses), and lower
heat inside the case.

**Pi 5 facts.**
- **Halt + RTC wake (stable today):** set `POWER_OFF_ON_HALT=1` and `WAKE_ON_GPIO=0` in the
  bootloader config, then `echo +600 | sudo tee /sys/class/rtc/rtc0/wakealarm` and `sudo halt`. The
  board drops to **about 3 mA** and powers on at the alarm
  ([Pi 5 docs](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)).
  Geerling measured halted draw going from ~1.2 W to ~0.01 W
  ([jeffgeerling.com](https://www.jeffgeerling.com/blog/2023/reducing-raspberry-pi-5s-power-consumption-140x/)).
  The RTC battery (already in the BOM) keeps time.
- **Suspend-to-RAM (preview, announced 9-12-2026):** 230-370 mW in suspend. The CPU resumes in
  ~1 s and the camera stack is ready in **2-3 s**. Wake sources are the RTC alarm and the power
  button. **No** Wake-on-LAN, USB or arbitrary-GPIO wake. It needs **64-bit Raspberry Pi OS Trixie**,
  kernel 6.18.66 or later, and a bootloader from 2-12-2026 or later installed via the recovery image
  ([CNX Software](https://www.cnx-software.com/2026/12/09/raspberry-pi-5-suspend-to-ram-support-lowers-power-consumption-to-230mw/)).
  **Trellis targets Bookworm today, so this would mean an OS migration.**

**Rough energy maths *(est.)*:** always-on at ~2.5-3.5 W is about 60-85 Wh/day. Halt + wake with
~20-40 s awake per shot at ~4 W and 144 shots/day is about 3-6 Wh/day. Suspend + wake with ~5 s awake
plus 0.3 W of suspend is roughly 8-10 Wh/day. Measure boot-to-capture time with
`systemd-analyze` on the real image. Stock Raspberry Pi OS boot time varies widely, and Raspberry Pi's
[boot-time whitepaper](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-010196-WP-1-Optimising%20boot%20time%20on%20Raspberry%20Pi%20single-board%20computers.pdf)
covers how to trim it.

**Camera warm-up.** With **locked** exposure, WB and focus, very few settle frames are needed.
`camera.py::_drop_frames` and the AF cycle would be skipped. With auto modes, add AE/AWB convergence
time. Calibration must be done once while awake.

**Software (M-L).** A "sleep mode" in `capture.py`: after a capture, if the next slot is more than N s
away and no web clients are present, set `wakealarm` and halt or suspend. A **maintenance window** is
essential, because the hotspot, web UI and BLE are unavailable while asleep: for example, stay awake
for 30 min after a power-button press or at a fixed time each day. Persist schedule state across
boots. The boot path must go straight to capture.

**Risks.** Little benefit for mains-powered labs, which are the main users. Boots wear the SD (minor
with a read-only root). Missed slots if boot fails. The UX is a big change. Battery and solar hardware
in hot greenhouses (lithium ageing, fire risk; see BOM §4). **Recommend only as a separate "field
edition".**

---

## 16. NVMe storage via M.2 HAT+ (later)

**What it enables.** Far higher write endurance and capacity than microSD: 256 GB-1 TB, with TBW in
the hundreds of TB. Booting from NVMe also removes the SD-corruption failure mode. It's only really
needed for **RAW** (#6), **two cameras** (#13) or **multi-month high-frequency** schedules. Today's
<1 GB/day is well within a high-endurance microSD's capability (BOM §3).

**Pi 5 facts.** A PCIe 2.0 ×1 FPC connector, auto-enabled for HAT+ devices, Gen 3 optional but not
certified ([Pi 5 docs](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)).
The **M.2 HAT+ Compact** ($15, 2230 SSDs only) fits inside the official case
([LinuxGizmos](https://linuxgizmos.com/raspberry-pi-m-2-hat-compact-released-with-2230-nvme-support/),
[Hackster](https://www.hackster.io/news/the-raspberry-pi-5-can-breathe-easy-thanks-to-a-cooler-friendly-new-m-2-hat-compact-board-96676cc77045)).

**Hardware (≈ €15 HAT + €30-60 2230 SSD at 256 GB, unverified given 2026 memory prices).**

**Software (S).** Point `data_dir` at an NVMe mount, or boot from NVMe (`BOOT_ORDER`). Add free-space
and SMART health to Status and `diagnose.sh`.

**Case: change required.** The HAT stacks on the component side, which faces the camera in the
upright layout. That means more depth between the Pi and the front wall, plus ribbon routing.

**Risks.** Extra power (NVMe peaks of a few W) and heat in a closed passive case. Some SSDs don't
behave well with the Pi 5 PCIe. Use the Raspberry Pi SSD or a known-good list.

---

## 17. On-device ML on the CPU (later / experimental)

**What it enables.** Leaf counting, per-plant instance segmentation in multi-pot trays, flower or
fruit detection, early disease or pest flags (chlorosis, necrosis, powdery mildew). Per-plant time
series go straight into the CSV.

**Key insight: Trellis takes one frame every 10 minutes.** Even a 1-5 s CPU inference per frame on the
Pi 5's A76 cores is completely adequate *(est.)*. An accelerator (#18) buys speed this workload doesn't
need. Run small models (YOLO-nano-class detectors or segmenters at 640 px, exported to ONNX or
TFLite) with ONNX Runtime or LiteRT for aarch64.

**1 GB RAM.** Small models (<20 MB weights) plus runtime should fit in ~100-300 MB *(est.)*. Test
with `free -m`. Mid-size models and anything transformer-based: **needs 2-4 GB**.

**Software (L).** Mostly not code but **training data**. Models must be trained or fine-tuned on
your species, growth stages and lighting, and validated against manual counts. Run asynchronously
after capture (a queue in `capture.py`), with results in the sidecar and a separate CSV. A model
version is recorded per result.

**Risks.** Garbage-in from changing light. Domain shift between rooms. Researchers may trust
numbers that are wrong. Often better done on the desktop with the full image set, which also allows
re-running when the model improves. **Do canopy cover (#1) first.** It covers most needs with no ML.

---

## 18. AI accelerators: AI HAT+, AI HAT+ 2, AI Camera (experimental, probably skip)

| Option | Facts | Fit for Trellis |
|---|---|---|
| **AI HAT+ 13/26 TOPS** (Hailo-8L/8) | $70 / $110 at launch ([Tom's Hardware](https://www.tomshardware.com/raspberry-pi/raspberry-pi-release-higher-performance-ai-hat-13-and-26-tops-variants)). Pi 5 only (PCIe). **Uses the Pi 5's own RAM** ([Pi docs](https://www.raspberrypi.com/documentation/accessories/ai-hat-plus.html)). Active Cooler recommended. | 1 GB is tight *(unverified)*. Needs a case redesign (HAT on the camera-facing side) and likely a fan. Overkill for 1 frame / 10 min. |
| **AI HAT+ 2** (Hailo-10H, 40 TOPS INT4, 8 GB on-board) | Launched at $130 (Jan 2026). The official page now lists **$200** ([Raspberry Pi](https://raspberrypi.com/products/ai-hat-plus-2), [news](https://www.raspberrypi.com/news/introducing-the-raspberry-pi-ai-hat-plus-2-generative-ai-on-raspberry-pi/)). Has its own 8 GB, so it doesn't eat host RAM. ~14 mm with heatsink pins ([Pi docs](https://www.raspberrypi.com/documentation/accessories/ai-hat-plus.html)). | Works with 1 GB, but costs more than the whole camera. Interesting only for on-device VLM "describe this plant" experiments. |
| **AI Camera** (Sony IMX500, 12.3 MP, on-sensor NPU with ~8 MB for the model) | $70, works on all Pis ([Raspberry Pi](https://raspberrypi.com/products/ai-camera/), [Hackster](https://hackster.io/news/raspberry-pi-s-ai-eye-hands-on-with-the-raspberry-pi-ai-camera-module-383fb34afcf7)) | Not Pi 5-specific. Different sensor with a manual-focus lens, and lower image quality than CM3 for phenotyping. Model-size limits. Possible as a **second** camera for real-time detection, but no clear plant-research win. |

**Recommendation:** skip accelerators for now. Do #1 and then #17 on the CPU. Revisit only if a
use case needs real-time video inference, such as insect-visit detection at 10+ fps.

---

## 19. Camera Module 3 HDR / Pi 5 ISP HDR (experimental)

**Facts.** The IMX708's **sensor HDR** mode drops output to **2304×1296 (3 MP)**
([Tom's Hardware](https://www.tomshardware.com/how-to/raspberry-pi-camera-module-3-python-picamera-2)).
That's below the 3840×2160 render target. The Pi 5 adds an **on-board (ISP) HDR** mode
(`--hdr single-exp`), available "on Raspberry Pi 5 and later devices"
([camera software docs](https://www.raspberrypi.com/documentation/computers/camera_software.html)).
It works by accumulating or tone-mapping frames in the ISP. Whether it works at full resolution in
Picamera2 stills is **(unverified)**.

**Why it's mostly a bad fit.** HDR tone mapping is scene-adaptive. The same leaf can get different
pixel values from frame to frame, which defeats the point of locked exposure and WB for quantitative
colour or area work. It also complicates the desktop deflicker.

**If at all:** offer it as an explicit "visual timelapse" mode, logged in the sidecar, for
high-contrast greenhouse scenes. For quantitative work use **bracketing or RAW** (#6) instead.
Effort S (a `camera.hdr` config key and a pre-start control in `camera.py::_reconfigure`).

---

## 20. Running the review dashboard on the Pi (experimental)

**What it enables.** Small experiments with no desktop step: scrub, compare and annotate frames
straight from a laptop or tablet on the hotspot.

**Feasibility on 1 GB.** *Browsing* (frame list, metadata charts, thumbnails, notes) is light and
would fit *(est.)*. Much of it overlaps the existing phone UI's Gallery and Status. *Rendering*
(`trellis_render`: ECC stabilisation, deflicker, 4K encode, RIFE) is CPU- and RAM-heavy. It
**needs a 4 GB+ Pi** for anything beyond a short 1080p preview, and would heat the passive case for
hours. RIFE needs Vulkan or a GPU, so it's not realistic.

**Recommendation.** Don't port `desktop/trellis_dashboard` wholesale. Instead pull its two most useful
views into the device UI: the metadata/growth charts (with #1) and a side-by-side frame compare.
Keep rendering on the desktop.

---

## 21. Cross-camera synchronisation: NTP, PTP, software frame sync (experimental)

**Facts.**
- For **timelapse at minute intervals**, NTP (millisecond accuracy) plus the existing wall-clock
  slot alignment (`next_slot()`) is more than enough to make cameras fire within ~tens of ms of each
  other. That only needs a network (#11).
- **PTP:** the Pi 5 Ethernet supports hardware timestamping with linuxptp
  ([Canonical guide](https://canonical-industrial-documentation.readthedocs-hosted.com/en/latest/iot-communication-protocols/how-to/rpi5-ptp-time-sync)),
  giving sub-µs clock sync. That's only needed for **stereo across two Pis** or moving subjects.
- **Software camera sync:** rpicam-apps `--sync server|client` aligns frame start times across
  cameras, even on different Pis on the same network, to "within several tens of microseconds" with
  the same sensor ([camera software docs](https://www.raspberrypi.com/documentation/computers/camera_software.html)).
  Picamera2 support for it is **(unverified)**.

**Recommendation.** Not needed for timelapse. Document "cameras on one network with NTP fire within
the same second". Use PTP or frame sync only if stereo across units ever becomes a goal.

---

## Prioritised roadmap

### Quick wins (software only, high value, 1 GB, no case change)
1. **Canopy cover / green-area index per frame + growth sparkline** (#1). The biggest research payoff
   per hour of work.
2. **System health per frame** (PMIC voltage and power, SoC temp, throttling) (#2). Cheap provenance
   for every image.
3. **Daily flipbook in the phone UI from existing thumbnails** (#3a). Optional nightly 720p MP4 (#3b).
4. **Power-button shutdown**: log it as an event and document it (#4).
5. **5 GHz hotspot option** (#5), and **RAW every Nth frame / at calibration** (#6) as opt-in settings.

### Next (small add-on hardware, gland-level case tweak)
6. **Environment sensors** SHT45 (+ SCD41, + lux) outside the case, in every sidecar (#7).
7. **GPIO fill light at capture time** (#9) for illumination-independent colour data.
8. **USB auto-offload** with verification (#8). Check the 15 W PSU's 600 mA USB limit.
9. **Anti-fog window heater** driven by dew point (#10), once #7 exists.
10. **Ethernet + NAS sync + NTP + MQTT + fleet view** (#11). This needs the RJ45 opening, so pair it
    with the next case revision.

### Later / experimental (case redesign, bigger effort, or uncertain value)
- **Case v2 "lab edition"**: RJ45 feed-through, a PoE+ HAT (ideally PoE + M.2 combined), and room for
  a HAT on the camera-facing side (#11, #12, #16).
- **Second camera**: top + side first, NoIR night second, stereo last (#13, #14).
- **CPU ML models** trained on your own species (#17). Accelerators only if real-time video ever
  matters (#18).
- **Field edition** with halt or suspend between shots and battery/solar (#15). Suspend-to-RAM
  needs the move from Bookworm to Trixie.
- HDR (#19), the dashboard on the Pi (#20), PTP or frame sync (#21): only for specific needs.

### Hardware flags at a glance
- **Needs 2/4 GB Pi 5:** on-device rendering or stabilisation (#20), mid-size or large ML models
  (#17), and comfortably running the original AI HAT+ (#18, unverified). Nothing in Quick wins or
  Next needs it.
- **Needs a case change:** Ethernet/PoE (#11/#12), NVMe (#16), second camera (#13), any HAT (#18).
  A gland or grommet only: sensors (#7), fill light (#9), heater (#10). USB offload can use the
  existing optional `usb_a_cutout` (#8).
- **Needs the 27 W PSU:** USB SSD offload (#8), and possibly NVMe with a HAT plus heater plus lights
  all at once. Size the budget per build.

---

## Sources

- Raspberry Pi 5 hardware documentation (power button, RTC wake alarm, POWER_OFF_ON_HALT, PoE+, PCIe):
  <https://www.raspberrypi.com/documentation/computers/raspberry-pi.html>
- Raspberry Pi camera software documentation (Pi 5 software encoders, dual cameras, no stereo support
  in libcamera, `--hdr` modes, raw formats, software sync):
  <https://www.raspberrypi.com/documentation/computers/camera_software.html>
- Picamera2 manual (PDF): <https://pip-assets.raspberrypi.com/categories/786-raspberry-pi-camera-module-3/documents/RP-008156-DS-2-picamera2-manual.pdf>
- Dual cameras on Pi 5 with Picamera2 (Tom's Hardware): <https://www.tomshardware.com/raspberry-pi/how-to-use-dual-cameras-on-the-raspberry-pi-5>
- Camera Module 3 HDR resolution (Tom's Hardware): <https://www.tomshardware.com/how-to/raspberry-pi-camera-module-3-python-picamera-2>
- Pi 5 suspend-to-RAM preview (CNX Software, 9-12-2026): <https://www.cnx-software.com/2026/12/09/raspberry-pi-5-suspend-to-ram-support-lowers-power-consumption-to-230mw/>
- Pi 5 halted power with POWER_OFF_ON_HALT (Jeff Geerling): <https://www.jeffgeerling.com/blog/2023/reducing-raspberry-pi-5s-power-consumption-140x/>
- Raspberry Pi boot-time whitepaper: <https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-010196-WP-1-Optimising%20boot%20time%20on%20Raspberry%20Pi%20single-board%20computers.pdf>
- PMIC features whitepaper: <https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-004340-WP-2-Extra%20PMIC%20features%20on%20Raspberry%20Pi%204%20and%20Compute%20Module%204.pdf>
- Reading the Pi 5 PMIC (Arm learning path): <https://learn.arm.com/learning-paths/cross-platform/rpi5-energy-per-token/read-the-pmic/>
- PMIC power calibration (jfikar): <https://github.com/jfikar/RPi5-power>
- raspberrypi-pmic-hwmon driver: <https://docs.kernel.org/next/hwmon/raspberrypi-pmic-hwmon.html>
- AI HAT+ / AI HAT+ 2 documentation: <https://www.raspberrypi.com/documentation/accessories/ai-hat-plus.html>
- AI HAT+ 2 product page and launch: <https://raspberrypi.com/products/ai-hat-plus-2>, <https://www.raspberrypi.com/news/introducing-the-raspberry-pi-ai-hat-plus-2-generative-ai-on-raspberry-pi/>
- AI HAT+ 13/26 TOPS pricing (Tom's Hardware): <https://www.tomshardware.com/raspberry-pi/raspberry-pi-release-higher-performance-ai-hat-13-and-26-tops-variants>
- AI Camera: <https://raspberrypi.com/products/ai-camera/>, <https://hackster.io/news/raspberry-pi-s-ai-eye-hands-on-with-the-raspberry-pi-ai-camera-module-383fb34afcf7>
- M.2 HAT+ Compact: <https://linuxgizmos.com/raspberry-pi-m-2-hat-compact-released-with-2230-nvme-support/>, <https://www.hackster.io/news/the-raspberry-pi-5-can-breathe-easy-thanks-to-a-cooler-friendly-new-m-2-hat-compact-board-96676cc77045>
- PoE for Pi 5: <https://www.tomshardware.com/raspberry-pi/raspberry-pis-new-poe-injector-supports-all-generations-of-poe-hats>, <https://www.raspberrypi.com/news/raspberry-pi-poe-injector-on-sale-now-at-25/>, <https://www.tomshardware.com/raspberry-pi/pineboards-poe-hat-brings-power-and-nvme-to-your-raspberry-pi-5>, <https://linuxgizmos.com/argon-industria-poe-hats-add-25w-ethernet-power-and-optional-nvme-to-raspberry-pi-5/>, <https://thepihut.com/products/poe-m-2-hat-for-raspberry-pi-5>, <https://thepihut.com/collections/raspberry-pi-store/products/52pi-m-2-nvme-m-key-poe-hat-for-raspberry-pi-5>, <https://www.hackster.io/news/waveshare-s-new-raspberry-pi-5-power-over-ethernet-hat-drops-the-size-to-boost-compatibility-eb49e2bdd3fe>
- PTP on Pi 5 (Canonical): <https://canonical-industrial-documentation.readthedocs-hosted.com/en/latest/iot-communication-protocols/how-to/rpi5-ptp-time-sync>
- Pi 5 pricing: <https://www.raspberrypi.com/news/1gb-raspberry-pi-5-now-available-at-45-and-memory-driven-price-rises/>, <https://www.raspberrypi.com/news/more-memory-driven-price-rises/>, <https://www.tomshardware.com/raspberry-pi/component-shortages-drive-raspberry-pi-prices-up-by-up-to-23-percent-escalating-lpddr4-lpddr5-costs-trigger-the-third-price-hike-of-the-year>
- Sensors: <https://thepihut.com/collections/new-products-maker/products/adafruit-sensirion-sht45-precision-temperature-humidity-sensor-stemma-qt-qwiic>, <https://shop.pimoroni.com/en-eu/products/scd41-co2-sensor-breakout>
- Raspberry Pi + PlantCV phenotyping: <https://pmc.ncbi.nlm.nih.gov/articles/PMC5895192/>, <https://www.biorxiv.org/content/10.1101/183822v1.full.pdf>
