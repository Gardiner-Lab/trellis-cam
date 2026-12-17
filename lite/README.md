# Trellis-CAM Lite (ESP32-CAM)

A low-cost timelapse camera built from an AI-Thinker-style **ESP32-CAM** (OV2640 camera,
microSD slot, 4 MB PSRAM) on an **ESP32-CAM-MB** micro-USB board. It takes scheduled photos to a
microSD card in the **same folder layout and CSV formats as the Pi camera**, makes its own
**Wi-Fi hotspot** with a phone web page (live view, status, settings, gallery, setup wizard), and
needs no network, app or computer once it is set up.

The Lite is an **equal build option** alongside the Raspberry Pi 5 Trellis Cam: build whichever
one fits the parts you have and what you need from the photos. Both use the same mounts and case
family ([`case/`](case/README.md)), and the desktop tools read both cameras' data.

## Which camera should I build?

| | **Trellis Cam** (Pi 5 1 GB + Camera Module 3) | **Trellis-CAM Lite** (ESP32-CAM + MB) |
|---|---|---|
| Image | 12 MP (4608 × 2592), optional RAW (DNG) and multi-frame averaging | 2 MP (1600 × 1200 UXGA) JPEG, small sensor: more noise, less dynamic range, softer corners |
| Focus | **Autofocus**, re-checked daily, focus-drift alerts | **Manual focus**: turn the lens by hand once, with a sharpness meter in the setup wizard |
| Exposure / white balance | Locked, with research-safe automatic adjustment options | Auto, or locked to the current values in the wizard |
| Storage | USB stick(s), exFAT recommended, plug-and-play; microSD fallback | microSD card only, **FAT32** (32 GB recommended; exFAT is not supported) |
| Clock | Built-in RTC (with the RTC battery it keeps the time through power cuts) | **No RTC**: set from the phone (or the internet on a client Wi-Fi). After a power cut, photos carry an *estimated* time until the phone sets it again |
| Cost | ≈ €158–224 per unit ([hardware/BOM.md](../hardware/BOM.md)) | Board + MB typically well under €20, plus a microSD card and a USB supply (check current prices) |
| Power | Official 15 W USB-C supply; a few watts in use | 5 V micro-USB, about 1 W; supply at least 1 A, and a solid **5 V 2 A** supply avoids brown-outs |
| Phone page | Setup wizard (10 steps), calibration wizard, live view, settings, gallery, day ZIPs | Setup wizard (8 steps), live view, status, settings, gallery, single-photo downloads |
| Pi-only features | Bluetooth hotspot toggle, quality checks (focus drift, zone sharpness), automatic exposure/WB adjustment, RAW, averaging, USB stick hand-over, on-camera calibration wizard | – |
| Data and desktop tools | `trellis-data/<camera id>/YYYY-MM-DD/…` + sidecars + `captures.csv` / `events.csv` / `skipped.csv` | **The same layout and CSV headers**: `trellis_render`, `trellis_dashboard` and `trellis_calib` read a Lite card folder directly. Columns the Lite cannot measure are left blank (see *Data*) |

Rule of thumb: for measurements, publications and long unattended runs, build the **Pi**. For many
cheap cameras, teaching, pilots and "is anything happening in this tray" monitoring, the **Lite**
does the job.

## Contents

| Path | What |
|---|---|
| [`firmware/`](firmware/) | PlatformIO project (Arduino-ESP32 on ESP-IDF). Web pages in `firmware/web/` are gzipped into the firmware at build time. |
| [`firmware/src/logic/`](firmware/src/logic/) | Pure C++ (schedule, clock rules, CSV rows, image stats, storage estimate) with native unit tests in `firmware/test/`. |
| [`tools/mock_server.py`](tools/mock_server.py) | Desktop mock of the camera (same pages, fake API, synthetic photos) for UI work and screenshots. |
| [`case/`](case/README.md) | 3D-printable case: 3 pieces (body, cap with the sunk lens hood, GoPro stem), all joints M3 screws into heat-set inserts, open microSD slot (same mounts as the Pi camera). |
| [`case/assembly_guide/`](case/assembly_guide/Trellis_CAM_Lite_Assembly_Guide.pdf) | Printable A4 assembly guide for the case (PDF). |

## Hardware

* **ESP32-CAM** (AI-Thinker pinout, ESP32-D0WD, 4 MB flash, 4 MB PSRAM, OV2640) plus **ESP32-CAM-MB** USB board.
* **microSD card**, 4–32 GB, formatted **FAT32** (most cards up to 32 GB come that way). Larger cards must be reformatted to FAT32 (e.g. with a FAT32 formatter); exFAT is not supported.
* **5 V USB supply**, at least 1 A, 2 A recommended, and a good micro-USB cable. Weak supplies and thin cables cause brown-out restarts when the Wi-Fi and the camera draw current at the same moment (the Status page shows a *brown-out* alert when that happened).
* **Start-up: press RST once after plugging in.** Many ESP32-CAM boards don't start by themselves at power-up; one press of the ESP32-CAM's RST button (in the case: a paper clip in the hole marked **RST** on the vent wall) starts them, and the hotspot appears about 10 s later. See *Troubleshooting: no start at power-up*.
* The white **flash LED** (GPIO4) stays off unless you turn on *Fill light* in Settings. The printed case boxes the LED in (no opening), so leave *Fill light* off when the camera is in the case. The small red LED on the back (GPIO33) blinks once per photo and twice when something is wrong (can be turned off).

## Build and flash

Requirements: [PlatformIO Core](https://platformio.org/install/cli) (`pip install platformio`).
The first build downloads the ESP32 toolchain and takes ~10 minutes; later builds take under a minute.

```
cd lite/firmware
pio run                          # build
pio run -t upload --upload-port COM18
pio device monitor -p COM18      # serial log at 115200 (Ctrl+C to quit)
```

### Flashing: IO0 + replug (or IO0 + RST)

On many ESP32-CAM-MB boards the automatic reset into download mode **does not work** (esptool
reports *"Failed to connect to ESP32: No serial data received"*), and the MB's RST button does
nothing. Put the board into download mode by hand (this also works with the case closed, through
the IO0 pin hole on the vent wall, and the CAM's RST through the angled channel next to it, see [`case/README.md`](case/README.md)):

1. **Unplug** the USB cable.
2. **Hold the IO0 button** (on the MB board; in the case: a straightened paper clip in the IO0 pin hole).
3. **Plug the USB in** while still holding IO0, then **release** it. The board now waits for the
   flasher (the serial log shows `waiting for download`). If your board doesn't start at power-up
   (see *Troubleshooting*), replugging does nothing: use the IO0 + RST way below instead.
4. Run `pio run -t upload --upload-port COM18` (or press Upload).
5. When it says *Hard resetting via RTS pin…*, **press RST** (in the case: the angled RST channel) to start the new firmware. Replugging the USB also works on boards that start by themselves at power-up (see *Troubleshooting*).

Without unplugging: hold IO0, tap the ESP32-CAM's own **RST** button, release IO0, upload, then tap
RST again. RST is on the back of the ESP32-CAM, by the 5V pin, between the boards; in the case a
second straightened paper clip reaches it through the **angled RST channel** next to the IO0 hole on
the vent wall (push it all the way down until it clicks). That is also the reset button in daily use.

Updates after the first flash can be installed from the phone page instead
(Settings → *Firmware update*, using `firmware/.pio/build/esp32cam/firmware.bin`).

**Boards flashed before the rename to "Lite".** Earlier firmware called the camera
*Trellis-CAM Light* and named boards `Trellis-LIGHT1`, `Trellis-LIGHT2`, … The first boot of this
firmware renames a stored camera ID (and an explicitly set hotspot name) that starts with
`Trellis-LIGHT` to `Trellis-LITE…`, once, and logs a `camera_renamed` event. All other settings and
both passwords are kept. Afterwards the hotspot is `Trellis-LITE<n>`, the page is
`http://trellis-lite<n>.local/` (still also `http://192.168.4.1/`), and new photos go to
`trellis-data/Trellis-LITE<n>/` on the card; photos taken before stay in `trellis-data/Trellis-LIGHT<n>/` (copy them off the card; the camera page only shows the current camera ID's folder).
Phones that remembered the old hotspot need to join the new name (same password).

### Hotspot password (secrets.ini)

Each camera's hotspot is WPA2-protected. On first boot the firmware creates a **random
password per board** (10 characters, no look-alike characters), stores it in the board's flash
(NVS) and prints it **once** on the serial log. To use your own password instead, put it in a
local, git-ignored file before building:

```
cp secrets.ini.example secrets.ini     # in lite/firmware/
# edit secrets.ini:  [secrets]  ap_password = <8-63 characters>
```

It is used **only on a board's first boot** (no password stored yet). Afterwards the password is
changed in Settings → *Hotspot*, or over USB with the serial command `set appass <new password>`.
**Never commit `secrets.ini`**, put the password on a label or in a photo; keep it in the lab's
password store.

Forgot the password? Connect USB, open the serial monitor and type `show setup`: it prints the
hotspot name and password.

### Serial commands (115200 baud)

| Command | What |
|---|---|
| `help` | List the commands |
| `status` | Status summary (photos, clock, card, Wi-Fi, memory, reset reason) |
| `show setup` | Hotspot name, **password**, address, client Wi-Fi |
| `set id <name>` | Rename the camera (e.g. `set id Trellis-LITE3`): the camera ID, hotspot name and `<name>.local` address follow; Wi-Fi restarts in 2 s |
| `set appass <pw>` | Set a new hotspot password (8–63 characters) and restart the hotspot |
| `forget wifi` | Remove the client Wi-Fi network; hotspot only |
| `capture` | Take a photo now (saved like a scheduled one, trigger `manual`) |
| `snap` | Print a small JPEG as base64 between markers (for checking the camera without Wi-Fi) |
| `restart` | Restart the camera |
| `factory-reset YES` | Erase all settings, the stored password and the clock (photos on the card are kept). Also clears foreign NVS data from earlier firmware |

## Set up a camera (phone)

1. **Insert the microSD card**, plug in the USB, then **press RST once** (paper clip in the hole marked
   **RST** on the case's vent wall, until it clicks). The hotspot appears about 10 s later.
2. On the phone, join the Wi-Fi **`Trellis-LITE1`** (the camera name) with the hotspot password.
   The sign-in page usually opens by itself and goes to the camera page. If not, open
   **http://trellis-lite1.local/** (the camera name in lower case, other characters become `-`),
   or **http://192.168.4.1/** if your phone cannot open `.local` addresses (some Android phones,
   e.g. with *Private DNS* on).
3. A new camera opens the **setup wizard** (8 steps):
   1. **Clock**: tap *Set clock*: the phone's time and time zone are copied to the camera.
   2. **Name**: the camera ID used in file names and the photo folder (e.g. `Trellis-LITE1`).
   3. **Storage**: checks the card with a test write and shows free space and days left.
   4. **Framing**: live view with a grid: point the camera at the tray.
   5. **Focus**: **turn the lens slowly by hand** (a quarter turn at a time) and stop where the
      sharpness bar is highest; the brown mark shows the best so far. On a new board the lens may
      be glued: grip it with the lens tool or pliers and break the glue with a firm first turn.
   6. **Exposure & colour**: keep *Auto*, or *Lock* the current exposure and white balance (best
      under constant growth lights).
   7. **Schedule**: interval (default 10 min, minimum 30 s), optional active hours, dark-photo skip.
   8. **Start**: a checklist; *Start photos* begins the timelapse and saves `setup_report.json` on the card.
4. Close the page and leave the hotspot. Photos keep being taken without a phone.

To pause photos (to swap the card, move the camera…), use **Pause photos** on the Live tab and
confirm; a banner shows that photos are paused until you resume.

## How it works

### Clock

The ESP32 has no clock battery. The camera time comes from:

* **the phone**: the wizard and the camera page set it (with the phone's time zone, including
  daylight-saving rules) whenever it is off by more than a few seconds;
* **the internet (NTP)**: only when the camera is on a client Wi-Fi.

Until the clock has been set **once**, photos do not start (Status: *Clock not set*). The time is
saved to flash every 10 minutes and at every photo. After a power cut the camera continues from
the saved time (slightly behind) and marks those photos `time_source = estimated` in the sidecar,
and the Status page asks you to set the clock again. A soft restart (watchdog, update) keeps the
real time.

### Data

The card holds the same layout as the Pi camera's USB stick:

```
trellis-data/
  TRELLIS_CAMERA.txt
  Trellis-LITE1/
    captures.csv  events.csv  skipped.csv  setup_report.json
    2026-12-17/
      Trellis-LITE1_20261217T101000Z.jpg     # UTC time in the name
      Trellis-LITE1_20261217T101000Z.json    # sidecar (time_source, timezone, settings, brightness…)
    .thumbs/2026-12-17/…jpg                   # 400×300 previews for the gallery
```

The CSV headers are the Pi's. In `captures.csv` the Lite fills `timestamp_utc`,
`timestamp_local`, `file`, `trigger`, `clipped_high_pct`, `storage` (`sd`), `wb_mode`,
`exposure_mode` and `focus_mode` (`manual`); the other columns (exposure time, gain, colour
gains, lens position, focus measures, auto-adjust fields) are left blank because the OV2640 does
not report them in the Pi's units. `skipped.csv` lists dark-skipped slots, `events.csv` the same
kinds of events as the Pi (clock set, settings changed, card inserted/removed, camera errors,
restarts with the reset reason).

To copy photos, pause, power off, and read the card on a computer, then point the desktop tools
at the `trellis-data/<camera id>` folder. The gallery also downloads single photos and the CSVs
over Wi-Fi (slow for many photos).

### Robustness

* **Task watchdog** (60 s) on the capture task; frames are checked for a complete JPEG.
* The camera is re-initialised after 3 failed photos in a row; after 6 the board restarts (at most
  once per hour).
* The reset reason is logged in `events.csv` at every start (`brownout` means the supply sagged).
* The card is checked every few seconds: removal, re-insertion, a full card (photos stop at
  20 MB free) and write errors (the card is remounted) are shown on the Status page and logged.
  Events from times without a card are kept in memory and written when the card is back.
* **OTA updates with rollback**: a new firmware that does not start properly (crashes before it
  has run 60 s) is rolled back to the previous one at the next restart.

### Network

* The camera page is **http://<camera name>.local/** (e.g. `http://trellis-lite1.local/`), or
  **http://192.168.4.1/** on the hotspot. The name follows the camera name (renaming changes the
  address; the page says so and moves there). It is announced by mDNS and also answered by the
  hotspot's captive DNS, which sends every other name to the camera. The phone's sign-in window
  goes to the `.local` address when the phone can open it, else to the IP; the IP always works.
  Up to 4 phones; channel and hotspot name can be changed in Settings.
* Optional **client Wi-Fi** (Settings → *Client Wi-Fi*): the camera joins a 2.4 GHz network at
  start-up (and gets the time by NTP); open `http://<camera name>.local/` or the IP the router
  gave it (Status page, serial `show setup`). If it cannot join within 20 s, or loses the network for a
  minute, it goes back to its own hotspot.
* Live view: MJPEG on port 81 for one phone at a time (~8 frames/s); other phones get a picture
  per second. Live view stops after 10 minutes or when you leave the tab.

### Flash and memory

* Partition table `min_spiffs.csv`: two **1.875 MB OTA app slots** (needed for updates from the
  phone) and NVS; the web pages are compiled into the firmware, so no SPIFFS/LittleFS is used.
  The firmware uses ~70 % of a slot and ~25 % of internal RAM; camera frame buffers live in PSRAM.

## Troubleshooting: no start at power-up (press RST once after plugging in)

**Symptom:** after plugging in the USB, nothing happens: no hotspot, no serial output at all, not
in download mode either. Pressing the ESP32-CAM's own **RST** button (on its back, right by the 5V
pin) starts it every time, and the log then shows the reset reason `power_on` and no brown-out
loop. Seen on two ESP32-CAM boards on the same ESP32-CAM-MB, with old and new firmware and with two
different supplies, so it is not the firmware or the supply.

**Cause:** the ESP32's enable line (EN, the RST button) rises before the 3.3 V rail is stable, so
the chip misses its power-on reset. This is a known weakness of these boards (the RC delay on EN is
too short for the slow 3.3 V regulator start).

**What to do: press RST once after every plug-in.** This is the standard start-up for the Lite:
plug in the USB, then push a straightened paper clip down the angled hole marked **RST** on the
vent wall (next to the IO0 hole) until it clicks; the hotspot appears about 10 s later (see
[`case/README.md`](case/README.md)). After a power cut the camera stays off until someone presses
RST, so check it after any outage.

(A 10 µF ceramic capacitor soldered across the RST button pads, EN to GND, can make a board start
by itself. It is optional and not needed.)

## Known limits

* Image quality is that of a 2 MP OV2640: fine for growth monitoring, not for fine measurements
  or colour work. There is no RAW, no autofocus and no averaging.
* Exposure and gain values are not available in the Pi's units, so those CSV columns are blank.
* No clock battery: after a power cut timestamps are estimated until a phone sets the clock.
* Many boards don't start by themselves after a power cut: press RST once after power returns (see *Troubleshooting*).
* 2.4 GHz Wi-Fi only; the web page has no login beyond the hotspot password (as on the Pi).
* FAT32 only (cards up to 32 GB as formatted; larger cards need reformatting to FAT32).
* One smooth live viewer at a time; downloading whole days over Wi-Fi is slow.
* Hot-removing the card while a photo is being written can lose that photo (it is logged).

## Development

* **Unit tests (native, on the PC):** `pio test -e native` in `lite/firmware/` runs the C++ unit
  tests of `src/logic/` (Unity). It needs a host `g++` on the PATH (on Windows e.g. MSYS2 UCRT64
  or the Ruby DevKit's `msys64\ucrt64\bin`).
* **Mock server:** `python lite/tools/mock_server.py --port 8765 --state fresh|running|problems`,
  then open http://127.0.0.1:8765/ (needs Pillow). `GET /_phone?u=/setup` shows a page in a
  390 px frame for screenshots. Data compatibility with the desktop tools is tested in
  `tests/test_lite_mock.py`.
* Web pages: edit `firmware/web/*` (the shared `trellis.css`, `cam.css` and `icons.svg` come from
  `device/trellis_cam/static/`); `pio run` regenerates the embedded copies.
