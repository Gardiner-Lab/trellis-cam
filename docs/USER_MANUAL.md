# Trellis Cam: user manual

This manual is for researchers and technicians who receive a Trellis Cam that is **already built and installed**. It covers day-to-day operation: setting the camera up from a phone, running an experiment, getting the photos off, and making timelapse videos.

Other documents:

| If you need to… | Read |
|---|---|
| Build a camera or (re)install the software | [BUILD.md](BUILD.md) |
| Calibrate for measurements (scale, colour, lens) | [CALIBRATION.md](CALIBRATION.md) |
| Fix a problem | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| Order parts | [../hardware/BOM.md](../hardware/BOM.md), [../hardware/ORDERING.md](../hardware/ORDERING.md) |
| Print or modify the case | [../hardware/case/README.md](../hardware/case/README.md) |

## Contents

1. [About Trellis Cam](#1-about-trellis-cam)
2. [Quick start](#2-quick-start)
3. [Connecting with a phone](#3-connecting-with-a-phone)
4. [Web interface tour](#4-web-interface-tour)
5. [Settings reference](#5-settings-reference)
6. [Running an experiment](#6-running-an-experiment)
7. [Getting photos off the camera](#7-getting-photos-off-the-camera)
8. [Making timelapses on the desktop](#8-making-timelapses-on-the-desktop)
9. [Data reference](#9-data-reference)
10. [Maintenance](#10-maintenance)
11. [FAQ](#11-faq)
12. [Glossary](#12-glossary)

---

## 1. About Trellis Cam

Trellis Cam is a small research camera for plant timelapses. It's a Raspberry Pi with a Camera Module 3 (12 MP, autofocus) in a 3D-printed case. It takes a full-resolution photo (4608 × 2592 JPEG) at a fixed interval, every 10 minutes by default, and saves it to its microSD card with a metadata file that records the time and the exact camera settings. It doesn't need a network: the camera can create its own Wi-Fi hotspot, so you can aim, focus and configure it from a phone browser. You then copy the photos to a computer and use the desktop tools to make stabilised, deflickered timelapse videos and review the data.

```
 ┌──────────────┐  Wi-Fi hotspot "Trellis-…"  ┌────────────┐
 │  Trellis Cam │ ◄─────────────────────────► │   Phone    │  live view, settings,
 │  (Pi + cam)  │     http://10.42.0.1/       │  browser   │  test shots, day ZIPs
 │              │ ◄── Bluetooth (optional) ── │            │  (turns hotspot on/off)
 └──────┬───────┘                             └────────────┘
        │ photos + JSON sidecars + captures.csv on the microSD card
        ▼
 ┌──────────────┐   ZIP download / scp / card reader
 │  microSD     │ ─────────────────────────────────────────┐
 └──────────────┘                                          ▼
                                                 ┌──────────────────────┐
                                                 │ Desktop / data library│
                                                 │  trellis_render → MP4 │
                                                 │  trellis_dashboard    │
                                                 └──────────────────────┘
```

### What's in the box

The exact contents depend on how your unit was built (see [../hardware/BOM.md](../hardware/BOM.md)). Typically:

- the camera: a Raspberry Pi Zero 2 W and a Camera Module 3 in a printed case, with the microSD card already inserted
- the power supply (5.1 V micro-USB, indoor use)
- a mount (for example a GoPro-style mount)
- optionally, a DS3231 real-time clock (RTC) fitted inside the case. It keeps the time correct after power cuts.
- the **hotspot name** (printed on the camera's label) and access to the **lab password store** entry with the hotspot password, the **Bluetooth PIN** if the Bluetooth toggle is installed, and the **SSH username**. Passwords and PINs are never written on the camera. If you don't have access, ask whoever built the camera.

### Safety and care

- **Indoor and greenhouse use only.** The case isn't waterproof and the power supply is an indoor type. Keep both out of spray, drips and irrigation. Don't mount the camera directly above wet benches.
- **Humidity and condensation.** If you move the camera from a cool room into a warm, humid greenhouse or growth chamber, water can condense on and inside the lens. Let it warm up in a closed bag for about 30 minutes before unpacking it. If you see a foggy image in the live view, wait until it clears before calibrating.
- **Heat.** Don't block the case's vents and don't cover the case. Avoid direct sun on the case. A printed case in full sun can get hot enough to soften.
- **Power off before removing the SD card.** Never pull the card or the power while the camera is running, because this can corrupt the card. See [7.4](#74-removing-the-microsd-card).
- **Lens cleaning.** Use a blower first, then a microfibre lens cloth, lightly. Don't use solvents. Don't touch the lens with your fingers. Pressing on the lens can shift the focus; recalibrate after cleaning.
- **Cables.** Don't bend or pull the camera's ribbon cable. Strain-relieve the power cable so a tug doesn't move the camera.
- **Mounting.** Mount the camera firmly. Anything that moves the camera between frames (a bumped mount, a vibrating shelf, a door) shows up as jumps in the timelapse.

---

## 2. Quick start

This is the short version. Each step links to more detail.

1. **Mount and power on.** Point the camera at the plants and plug in the power. Wait about 1 minute for it to start.
2. **Hotspot off? Turn it on over Bluetooth.** If the camera's Wi-Fi network doesn't appear on your phone, the hotspot is probably switched off (a hotspot switched on over Bluetooth turns itself off after 30 minutes without a phone connected). Turn it on with nRF Connect or the toggle page ([3.3](#33-turning-the-hotspot-on-with-bluetooth)). A restart also brings it back (see [3.3](#33-turning-the-hotspot-on-with-bluetooth)).
3. **Join the Wi-Fi.** On your phone, join the network `Trellis-<camera-id>` with the hotspot password. If the phone says "no internet", choose to **stay connected** ([3.1](#31-joining-the-hotspot)).
4. **Open the page.** A sign-in page should pop up with the camera interface. If it doesn't, open a browser and go to **`http://10.42.0.1`** (`http`, not `https`). Check for clock notices at the top ([4.1](#41-header-and-notices)).
5. **Aim and focus.** On **Live**, tap **Start live view**. Use **Grid** and **Full screen** to frame the plants. Leave room for growth.
6. **Set the lights** as they will be during the experiment (grow lights on).
7. **Calibrate & lock.** On **Status**, tap **Calibrate & lock** and confirm. This fixes exposure, white balance and focus so that every frame matches ([4.3](#43-status-tab)).
8. **Set the schedule.** On **Settings**, set **Interval (seconds)**, optionally **Only capture between these local times**, and check **Skip scheduled photos when it's dark (lights off)**. Set a **Camera ID**. Tap **Save settings** ([5](#5-settings-reference)).
9. **Test photo.** Tap **Capture now**. Open it under **Status → Last capture** or in **Gallery** and check the focus, colour and framing.
10. **Leave it running.** Check that the header dot is green and shows "next in …", and that the button says **Pause schedule** (not **Resume schedule**). You can now disconnect. The camera keeps capturing on its own.

---

## 3. Connecting with a phone

### 3.1 Joining the hotspot

| | |
|---|---|
| Network name (SSID) | `Trellis-<camera_id>` by default, for example `Trellis-trellis-01`. The builder may have chosen another name. |
| Password | Set when the hotspot was created. If no password was given, a random 12-character one was generated (and printed at the time). It's in the lab password store (never on the label); otherwise ask the builder. |
| Camera address | **`http://10.42.0.1/`** |
| Band | 2.4 GHz (works with every phone) |

How to find the name and password on the camera itself (needs SSH access, see [section 10](#10-maintenance)):

```bash
sudo /opt/trellis-cam/hotspot.sh status
```

The hotspot has no internet. While your phone is joined to it, it can't reach the internet over Wi-Fi.

### 3.2 Opening the camera page

**Captive portal popup.** The camera answers every web address with its own page. Most phones notice this after joining and show a "Sign in to network" sheet or notification with the camera page in it. This is the quickest way in.

**Typing the address.** If nothing pops up, open your normal browser and type `http://10.42.0.1`. Type the `http://` part. Many browsers try `https://` first, which the camera doesn't support.

**iPhone / iPad (iOS)**
- The pop-up sheet is a cut-down browser. It's fine for live view and settings, but downloads (ZIP, captures.csv, full-size photos) may not work there. For downloads, open Safari and go to `http://10.42.0.1`.
- If you close the sheet, iOS may ask whether to use the network without internet. Choose the option that keeps you connected, otherwise iOS drops the Wi-Fi.

**Android**
- Tap the "Sign in to Wi-Fi network" notification to open the page.
- When Android warns that the network "has no internet access", choose **Stay connected** / **Keep Wi-Fi connection**. Otherwise some phones quietly send traffic over mobile data and the camera page won't load.
- If the page still won't load, **turn off mobile data** while you work with the camera.

**Live view in the pop-up sheet.** Some pop-up or in-app browsers can't show the live video stream. The page then switches to refreshed still images automatically and says *"Live stream unavailable in this browser — showing refreshed snapshots instead."* This is normal. Use the full browser if you want smooth video.

One or two phones at a time is fine.

**On a normal network.** When the hotspot is off, the camera goes back to being a normal Wi-Fi client and joins any Wi-Fi network it was set up with (for example the lab network used during installation). If it's on the same network as you, open `http://<hostname>.local/` (for example `http://trellis-01.local/`). This also gives the camera an internet time sync.

### 3.3 Turning the hotspot on with Bluetooth

Many cameras have a **Bluetooth hotspot toggle** installed (it's installed by default; the builder can skip it with `--no-ble`). It lets the hotspot stay off most of the time and only come on when you need it.

**What Bluetooth can and can't do.** Bluetooth only switches an existing hotspot on and off. The builder must have set the hotspot up once (`install.sh --hotspot` or `hotspot.sh up`); otherwise `on` fails with `err:hotspot not set up (run hotspot.sh up)`.

**Auto-off.** A hotspot that you switched on **over Bluetooth** switches itself off again after **30 minutes with no phone connected**. A hotspot that is on because the camera started up with it (the usual field setup) is never switched off automatically. Switching off over Bluetooth, by hand or by auto-off, only lasts until the next restart: **after a reboot or power cut, a hotspot that was set up to start at boot always comes back on**, so the camera can't become unreachable because of Bluetooth. (A hotspot switched off over SSH with `hotspot.sh down` stays off.) Photo capture isn't affected: the camera keeps taking photos with the hotspot off.

You'll need the **Bluetooth PIN** (4–16 letters/digits, usually 6 digits). The camera's Bluetooth name starts with `Trellis-`.

#### Option A: nRF Connect app (iPhone and Android)

nRF Connect for Mobile is a free app by Nordic Semiconductor.

1. Stand near the camera. Open nRF Connect and go to **Scanner**. Pull down to scan.
2. Find the device whose name starts with `Trellis-`. The name may be shortened, for example `Trellis-` or `Trellis-r`. If the list is long, filter by name "Trellis". Tap **Connect**.
3. Open the service starting with `a5520001-…`. It's shown as *Unknown Service*.
4. Find the characteristic `a5520002-…` (description "Hotspot …"). Tap the **single down-arrow** to read the current state (`on` / `off`). Optionally tap the **triple down-arrow** to get live updates.
5. Tap the **up-arrow** (write) on `a5520002-…`:
   - **Android:** choose type **TEXT** (UTF-8), enter `<PIN>:on` (for example `123456:on`), keep write type *Request*, tap **Send**.
   - **iPhone:** choose format **UTF8** (not "Byte Array"), enter `<PIN>:on`, tap **Write**.
6. Read characteristic `a5520004-…` (the result). It shows `pending:on`, then `ok:on` after about 5–15 seconds. Characteristic `a5520003-…` shows a short status text with the Wi-Fi name; set its display format to UTF-8/Text.
7. Disconnect from Bluetooth, then join the Wi-Fi ([3.1](#31-joining-the-hotspot)).

To switch the hotspot off, write `<PIN>:off`. `<PIN>:toggle` also works. Tip: nRF Connect can save a write value so you don't have to type it each time.

Result messages you might see:

| Result | Meaning |
|---|---|
| `pending:on`, then `ok:on` | Switching, then done |
| `ok:off` | Switched off |
| `auto-ok:off` | Switched off automatically (no phone connected) |
| `err:pin (N left)` | Wrong PIN. N tries left before a lockout. |
| `err:locked 57s` | Too many wrong PINs. All writes are refused for this long. The lockout doubles each time, up to 1 hour. |
| `err:busy` | A switch is already in progress. Wait and try again. |
| `err:format` | The text wasn't `PIN:on`, `PIN:off` or `PIN:toggle`. |
| `err:hotspot not set up (run hotspot.sh up)` | The hotspot was never set up on this camera. Ask the builder to run `sudo /opt/trellis-cam/hotspot.sh up` once. |

Sending `on` while the hotspot is already on doesn't restart it (connected phones stay connected). If the hotspot was switched on over Bluetooth, it restarts the 30-minute auto-off countdown.

#### Option B: toggle page (Chrome on Android, or a desktop browser)

`toggle.html` is a one-page web app for the same job. It only works in browsers with Web Bluetooth: Chrome or Edge on Android, Windows, macOS, Linux or ChromeOS. **iOS Safari doesn't support it**; on iPhone use nRF Connect, or the *Bluefy* browser.

The page must be opened over `https://` (or from `localhost` / a local file on a desktop). Your lab needs to host it somewhere; ask the builder for the link. It can't be served by the camera itself.

1. Open the toggle page in Chrome. On Android, allow the Location / Nearby devices permission if asked. You need mobile data the first time to load the page.
2. Tap **Connect to camera** and pick the `Trellis-…` device in Chrome's list.
3. Enter the **PIN**. Tick **Remember PIN on this device** if you want this browser to keep it.
4. Tap **Turn ON**. After about 10 seconds the **Hotspot** state shows `on` and the Wi-Fi name appears.
5. Join that Wi-Fi network. The camera page usually opens by itself; otherwise go to `http://10.42.0.1/`.

**Turn OFF** switches the hotspot off. **Refresh** re-reads the state.

---

## 4. Web interface tour

The page has a green header, four tabs (**Live**, **Status**, **Settings**, **Gallery**) and an area for notices below the tabs. It refreshes the status every 10 seconds while it's open.

All times on the page are shown in **your phone's** time zone and format, except the "Pi local time" field. If your phone and the camera use the same time zone, they match.

### 4.1 Header and notices

**Header:** `Trellis · <camera_id>` and a coloured dot.

| Dot | Meaning |
|---|---|
| Green | Schedule running. The header shows when the next photo is due, for example "next in 4 min". |
| Yellow | Schedule paused. The header says "paused". |
| Red | The last capture failed. See the error notice. |

If the title says `(mock)`, the software is running without camera hardware (a test mode). Real photos aren't being taken.

**Notices.** Persistent notices stay until the problem is gone. Short confirmations disappear after about 6 seconds.

| Notice | Colour | What it means / what to do |
|---|---|---|
| Camera error: … | Red | The last capture or save failed. The message says why. It clears after the next successful capture. If it repeats, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md). |
| Low disk space: N MB free on the SD card. | Yellow | Shown below 1 GB free. Below the reserve (`storage.min_free_mb`, 500 MB by default) the camera **stops taking photos** and shows a red error "Low disk space: … capture skipped". Download and clear data ([6.7](#67-starting-the-next-experiment)). |
| The Pi clock is not NTP-synced, but it agrees with this phone (within 5 s). | Yellow | Fine. The camera has no internet time, but its clock is correct. |
| The Pi clock was off by N s and has been set from this phone's clock. Check your phone shows the correct time. | Yellow | The camera's clock was wrong, for example after a power cut without an RTC, and the page corrected it from your phone. Check that your phone's time is right. Photos taken before this moment may have wrong timestamps; write down the period. |
| Pi clock is not NTP-synced and differs from this phone by N s. … | Yellow | The clock differs but wasn't changed. The reason is appended. |
| Pi clock is off by N s and could not be corrected: … Photo timestamps will be wrong. | Red | Fix this before starting an experiment. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md). |
| Cannot reach the camera: … | Red | The phone lost contact. Check that you're still on the camera's Wi-Fi. |

The clock check runs **once each time the page loads**. It only changes the camera's clock when the camera has no internet time sync and the difference is more than 5 seconds. It won't accept a phone clock that is obviously wrong (before 2024).

### 4.2 Live tab

| Control | What it does |
|---|---|
| **Start live view** / **Stop live view** | Starts or stops a low-resolution (1280 × 720) live image for aiming and focusing. |
| **Grid** | Shows or hides a rule-of-thirds grid. The grid isn't saved in photos. |
| **Full screen** | Fills the screen with the live view. Tap the image to exit. |
| **Capture now** | Takes a full-resolution photo immediately. It's saved like a scheduled photo, with trigger `manual`. It is **never** skipped as dark. |
| **Pause schedule** / **Resume schedule** | Stops or restarts scheduled photos. This is saved, so a paused camera stays paused after a restart. |

Below the quick actions: "Last capture … ago · N total".

**Live view time limits.** Live view stops automatically:
- when you switch to another tab, lock the phone or switch apps (it restarts when you come back to the Live tab)
- after **10 minutes**, with the message *"Live view stopped after 10 minutes."* Tap **Start live view** to continue.
- on the camera's side, after **15 minutes** per stream, as a safety net if a phone is forgotten

Scheduled photos keep being taken while live view is on.

The live view isn't exactly what the photo looks like (lower resolution, preview processing). Use **Capture now** and the full-size photo to judge sharpness.

### 4.3 Status tab

**Last capture**: a thumbnail (tap it for the full-size photo) and:

| Field | Meaning |
|---|---|
| Time | When the photo was taken (your phone's time zone), and how long ago |
| Pi local time | The same moment in the camera's own time zone, with UTC offset |
| File | File name |
| Exposure | Exposure time in microseconds (µs) |
| Gain | Analogue gain |
| Colour gains | White-balance red and blue gains |
| Lens position | Focus setting in dioptres |
| Lux | The camera's estimate of scene brightness |

**Status:**

| Field | Meaning |
|---|---|
| Schedule | `running` or `PAUSED` |
| Interval | Time between photos |
| Active hours | `always`, or the time window with "(now active)" / "(outside window)" |
| Next capture | When the next scheduled photo is due |
| Captures | Number of photos in the data folder |
| Light (last frame) | Mean brightness (0–255) and lux of the most recent frame, including frames skipped as dark. Use it to choose dark-skip thresholds. |
| Skipped (dark) | `off`, or the number of scheduled photos skipped as dark **since the camera software last started**, and when the last one was skipped. The full history is in `skipped.csv`. |
| Disk free | Free space on the microSD card |
| Pi clock | The camera's current time, and "(NTP synced)" or "(not NTP synced)" |
| Camera | `Camera Module`, or `mock (no camera hardware)` |
| Version | Software version |
| Error | The last error, if any |

**Actions:**

- **Capture now**, **Pause schedule** / **Resume schedule**: as on the Live tab.
- **Calibrate & lock**: after you confirm, the camera runs its automatic exposure, white balance and autofocus once (a few seconds), then copies the measured values into the **manual** settings. Every later photo uses exactly those values, so changes you see in the data come from the plants, not the camera. Before you tap it, make sure the scene is lit as it will be during the experiment, and that nothing is between the camera and the plants. The result is shown in the Settings tab. You can undo it by setting the modes back to `auto`.
- **Download captures.csv**: the log of all photos ([9.4](#94-capturescsv)). The **events.csv** link next to it downloads the event log ([9.5](#95-skippedcsv)).

### 4.4 Settings tab

The form has five groups: **Schedule**, **Exposure**, **White balance**, **Focus** and **Image**. Every field is described in [section 5](#5-settings-reference).

- **Save settings** saves the whole form. Changes take effect immediately, including the schedule. If a value is invalid, the message under the buttons says "Not saved: …" and why, and nothing is changed.
- **Reset** throws away unsaved edits and reloads the settings from the camera.
- The hint under the interval shows it in minutes/hours. The hint under the lens position shows the focus distance (≈ cm). The hint under the dark-skip thresholds shows the brightness and lux of the last frame.
- The line at the bottom, "Last photo used: exposure … µs, gain …, colour gains …, lens …", shows the values the camera actually used for the last photo. In auto mode, this is what auto chose.

### 4.5 Gallery tab

- **Days** lists every day folder, newest first, with the number of photos. Each has a **ZIP** button that downloads that day's photos and JSON sidecars as `<camera_id>_<YYYY-MM-DD>.zip`.
- Tap a day to see its thumbnails, labelled with the time. Use **← Days** to go back, and **ZIP** for that day.
- Tap a thumbnail to open the viewer: full-size photo, **←** / **→** (or swipe) for the previous/next photo, **Download** for the original JPEG, and **Close**. The caption shows the file name, time, position, and exposure, gain, lens position and lux.

The day folders use the **camera's local date** ([9.2](#92-file-naming-and-time-zones)). There's no delete button. To remove photos, see [6.7](#67-starting-the-next-experiment).

---

## 5. Settings reference

Settings are stored in `~/trellis/config.yaml` on the camera (the home folder of the camera's user, for example `/home/pi/trellis/config.yaml`). Most can be changed in the **Settings** tab. Some can only be changed in the file ([5.2](#52-file-only-settings)).

### 5.1 Settings in the web interface

| UI label | Config key | Default | Valid values | Effect | Research advice |
|---|---|---|---|---|---|
| Scheduled capture enabled | `schedule.enabled` | `true` | on / off | Turns scheduled photos on or off. Same as **Pause/Resume schedule**. | Leave on. Pause only for maintenance, and note when. |
| Interval (seconds) | `schedule.interval_seconds` | `600` (10 min) | ≥ 10 | Time between photos. Photos are aligned to the clock (UTC): with 600 they're taken at hh:00, hh:10, hh:20 … | Use a value that divides an hour or a day evenly (60, 300, 600, 900, 1800, 3600) so the times stay regular. 10 min suits most growth studies; 1–5 min for fast movements (circumnutation, leaf movement). Check storage ([6.1](#61-plan)). |
| Only capture between these local times — From / Until | `schedule.active_hours` | off (`null`) | Two `HH:MM` times in the camera's local time. The window can run past midnight (e.g. 20:00 → 06:00). "Until" is exclusive. Equal times = always. | Outside the window, no photos are taken. When off, the form shows 06:00 / 22:00 as a starting point. | Match it to the photoperiod if you don't need night frames. It saves space and avoids dark frames. |
| Skip scheduled photos when it's dark (lights off) | `schedule.skip_dark.enabled` | `true` | on / off | Before saving a scheduled photo, the camera checks whether it's dark. If so, the photo is thrown away and a line is added to `skipped.csv`. **Capture now** is never skipped. | Keep on for day/night lighting. Turn **off** if you image at night with IR light or very dim light, or if you need every slot for timing analysis. |
| Min. brightness (0–255) | `schedule.skip_dark.min_brightness` | `10` | 0–255 | A photo counts as dark if its mean brightness is below this. Works when exposure is locked (manual). | Look at "Light (last frame)" with the lights on and off, and pick a value between them. |
| Min. light (lux) | `schedule.skip_dark.min_lux` | `5` | 0–100000 | …or if the camera's lux estimate is below this. Works when exposure is auto, which would otherwise brighten a dark scene. | As above. A photo is dark if it's below **either** threshold. |
| Exposure → Mode | `camera.exposure.mode` | `auto` | `auto`, `manual` | `auto` lets the camera choose for each photo; `manual` uses the two values below. | Use `manual` for research, via **Calibrate & lock**. |
| Exposure time (µs) | `camera.exposure.exposure_time_us` | `20000` (1/50 s) | ≥ 1 | Shutter time, used in manual mode. | Under LED grow lights, flicker can cause banding. Multiples of 10000 µs (50 Hz mains) or 8333 µs (60 Hz) help. |
| Analogue gain | `camera.exposure.analogue_gain` | `1.0` | ≥ 1.0 (the sensor's useful range is about 1–16) | Sensor amplification, used in manual mode. Higher = brighter but noisier. | Keep it low (1–2). Prefer a longer exposure over more gain. |
| White balance → Mode | `camera.white_balance.mode` | `auto` | `auto`, `manual` | `auto` adjusts colour per photo; `manual` uses the gains below. | Use `manual` so colours are comparable between frames. |
| Red gain / Blue gain | `camera.white_balance.colour_gains` | `2.0` / `1.6` | > 0 | White-balance gains for manual mode. | Set them with **Calibrate & lock**, ideally with a grey card in view ([CALIBRATION.md](CALIBRATION.md)). |
| Focus → Mode | `camera.focus.mode` | `auto` | `auto` (focus before each shot), `continuous`, `manual` | `auto` runs one autofocus cycle before every photo; `continuous` keeps refocusing; `manual` holds the lens at a fixed position. | Use `manual` once focused. Autofocus can shift focus (and slightly the image scale) between frames, for example onto a different leaf. |
| Lens position (dioptres = 1 / distance in m) | `camera.focus.lens_position` | `2.0` (50 cm) | 0–15 in the form (0 = infinity) | Focus distance in manual mode. The hint shows ≈ cm. | Set it by calibrating, then fine-tune in steps of 0.05–0.1 while checking a full-size test photo. |
| Camera ID (used in file names) | `camera_id` | `trellis-01` (the installer sets it to the camera's hostname) | 1–64 letters, digits, `.`, `_`, `-`; must start with a letter or digit | Appears at the start of every file name and in the ZIP name. Doesn't rename existing files or the hotspot. | One ID per physical camera, for example `trellis-03`. Don't use it as the only separation between experiments ([6.7](#67-starting-the-next-experiment)). |
| JPEG quality (1–100) | `camera.jpeg_quality` | `93` | 1–100 | Compression quality. Higher = better quality and larger files. | Keep 90–95. Below about 85, compression artefacts can affect image analysis. |
| Flip horizontally / Flip vertically | `camera.hflip` / `camera.vflip` | on / on | on / off | Mirrors or flips the image. Both on = rotated 180°. That is the default, because the Trellis Cam case mounts the camera upside down (ribbon connector at the top). | Leave both on for a camera in the case; turn both off for an upright camera (for example without the case). Set it before the experiment; don't change it mid-run. |

**Exposure, white balance and focus: auto vs manual.** In manual mode the values in the form are used exactly. In auto mode they're ignored, and the actual values for each photo are recorded in its sidecar and in `captures.csv`.

### 5.2 File-only settings

These aren't in the web interface. To change them, edit `~/trellis/config.yaml` over SSH and restart the service:

```bash
nano ~/trellis/config.yaml
sudo systemctl restart trellis-cam
```

Restart right after editing. The web interface rewrites this file when you save settings, so an edit made while the service is running is overwritten by the next save in the web interface. Saving also removes comments from the file.

| Config key | Default | Valid values | Effect |
|---|---|---|---|
| `data_dir` | `~/trellis-data` (installer: `/home/<user>/trellis-data`) | Any folder path | Where photos are stored. The folder is created if it doesn't exist. |
| `camera.resolution` | `[4608, 2592]` | 64–16384 per side | Photo size in pixels. The full sensor is 4608 × 2592. |
| `storage.min_free_mb` | `500` | ≥ 0 | Free-space reserve. Below this, captures stop with an error. |
| `storage.thumbnail_width` | `480` | 32–4096 | Width of the thumbnails used by the web interface. |
| `live.width` / `live.height` | `1280` / `720` | 64–4096 | Size of the live view. |
| `web.host` | `0.0.0.0` | Address | Network address the web interface listens on. |
| `web.port` | `8080` (installer: `80`) | 1–65535 | Ignored on an installed camera: the service always uses port 80, which the phone pop-up needs. |

Unknown keys are rejected. See `device/config.example.yaml` in the project for an annotated example.

---

## 6. Running an experiment

Use this as a checklist.

### 6.1 Plan

**Storage.** A full-resolution photo is about **3–5 MB** (it depends on the scene and JPEG quality). Estimate:

```
photos per day  = active hours per day × 3600 ÷ interval_seconds
MB per day      ≈ photos per day × 4
days on card    ≈ (free MB on card − 500) ÷ MB per day
```

Rough figures at 4 MB per photo, capturing 24 h a day, with about 55 GB free on a 64 GB card and about 112 GB on a 128 GB card:

| Interval | Photos/day | Per day | 64 GB card | 128 GB card |
|---|---|---|---|---|
| 1 min (60) | 1440 | ~5.6 GB | ~10 days | ~20 days |
| 5 min (300) | 288 | ~1.1 GB | ~50 days | ~100 days |
| 10 min (600) | 144 | ~0.56 GB | ~100 days | ~200 days |
| 15 min (900) | 96 | ~0.38 GB | ~150 days | ~300 days |
| 30 min (1800) | 48 | ~0.19 GB | ~300 days | ~600 days |

Active hours and dark-skip reduce this. For example, 14 hours of light per day uses about 60% of the figures above. After the first day, check the real usage: compare **Disk free** on the Status tab with the day before.

**Video length.** A timelapse's length is frames ÷ fps. 30 days at 10 min = 4320 frames = 144 s at 30 fps ([8.3](#83-choosing-fps-and-video-length)).

**Write down** the camera ID, position, plant IDs, treatment and planned start/end in your lab notebook.

### 6.2 Set up

1. Mount the camera firmly at the planned distance. Check that the plants will still fit in the frame **at the end** of the experiment.
2. If you need measurements, put a scale bar or ruler in the plant plane and a grey card or colour chart in a corner of the frame ([CALIBRATION.md](CALIBRATION.md)).
3. Connect from a phone ([3](#3-connecting-with-a-phone)) and check the clock notices.
4. Decide where this experiment's data will go. If the camera still holds data from a previous experiment, archive and clear it first ([6.7](#67-starting-the-next-experiment)).

### 6.3 Calibrate

1. Switch the lights to their experiment state.
2. Frame and focus in **Live**.
3. On **Status**, tap **Calibrate & lock**.
4. Tap **Capture now** and inspect the full-size photo: sharp where it matters, not over-exposed, colours plausible.
5. If needed, adjust the **Lens position** or **Exposure time** by hand in **Settings**, save, and test again.

For scale, colour and lens calibration for quantitative work, follow [CALIBRATION.md](CALIBRATION.md).

**Don't recalibrate during an experiment.** If you must, write down the date and time; frames before and after won't match exactly.

### 6.4 Start

1. In **Settings**, set **Camera ID**, **Interval (seconds)**, active hours and dark-skip. Tap **Save settings**.
2. Make sure **Scheduled capture enabled** is ticked and the header dot is green.
3. Wait for the first scheduled photo ("Next capture" on Status) and check it in **Gallery**.
4. Note the start time. You can now leave. If you switched the hotspot on over Bluetooth, it switches itself off after 30 minutes without a phone connected; a hotspot that came on at start-up stays on.

### 6.5 Mid-experiment checks

Check every few days, or after any power cut or disturbance:

- [ ] Header dot green, Schedule `running`, **Next capture** in the future
- [ ] **Captures** count has gone up by about the expected number
- [ ] No red **Camera error** notice
- [ ] **Pi clock** correct (no red clock notice)
- [ ] **Disk free** comfortably above what the rest of the experiment needs
- [ ] **Skipped (dark)** plausible for your light schedule
- [ ] Latest photos in **Gallery**: in focus, plants in frame, camera not moved, lens not fogged or dirty
- [ ] Optional: download `captures.csv` and check that `exposure_time_us`, `analogue_gain` and `lens_position` stay constant (manual lock)

Write down anything unusual (a bumped mount, a lights failure, maintenance) with the date and time.

### 6.6 Ending

1. Take a final **Capture now** if useful.
2. Tap **Pause schedule**.
3. Copy the data off ([7](#7-getting-photos-off-the-camera)) and also copy `~/trellis/config.yaml` and `skipped.csv`.
4. **Verify the copy.** The number of `.jpg` files on the desktop should match the Gallery counts and the number of rows in `captures.csv`, unless you deleted photos.
5. Archive ([7.5](#75-recommended-folder-layout-on-the-desktop)): keep the originals unchanged and read-only, add your notes, and store a second copy (for example on a network drive).
6. If you're storing the camera, shut it down properly ([7.4](#74-removing-the-microsd-card)).

### 6.7 Starting the next experiment

Keep each experiment's photos in their own folder. The desktop tools take **every** photo they find in a folder, so if two experiments share a data folder they get mixed together. Changing only the **Camera ID** doesn't separate them, because new photos go into the same day folders.

Choose one of these, after you've **verified the backup** (6.6):

**A. Move the old data aside (recommended).** Over SSH ([section 10](#10-maintenance) explains how to connect):
```bash
sudo systemctl stop trellis-cam
mkdir -p ~/archive
mv ~/trellis-data ~/archive/exp-07
sudo systemctl start trellis-cam      # creates a new, empty ~/trellis-data
```
This keeps the old data on the card as an extra copy until you need the space.

**B. Use a new data folder.** Set `data_dir` in `~/trellis/config.yaml`, for example `data_dir: /home/<user>/trellis-data-exp08`, then `sudo systemctl restart trellis-cam`.

**C. Delete the old data** when the card is full and you have two verified copies:
```bash
sudo systemctl stop trellis-cam
rm -rf ~/trellis-data
sudo systemctl start trellis-cam
```
Deleted photos can't be recovered. Double-check the path before pressing Enter.

Or swap in a fresh, prepared microSD card (the builder needs to set it up; see [BUILD.md](BUILD.md)).

Then recalibrate ([6.3](#63-calibrate)), because the scene, lights and distance are probably different. If the camera ID should change, change it in **Settings**.

---

## 7. Getting photos off the camera

### 7.1 Day ZIPs and captures.csv from the web interface

Good for a few days of data. No need to stop the camera.

1. Join the hotspot and open `http://10.42.0.1` **in your full browser** (not the pop-up sheet). A laptop works too.
2. **Gallery** → **ZIP** next to each day. You get `<camera_id>_<YYYY-MM-DD>.zip` with a `YYYY-MM-DD/` folder holding that day's `.jpg` and `.json` files. ZIPs aren't compressed (JPEGs don't compress further), so a day can be several hundred MB to over 1 GB.
3. **Status** → **Download captures.csv**.
4. Extract all ZIPs into one folder per experiment ([7.5](#75-recommended-folder-layout-on-the-desktop)).

`skipped.csv` has no link in the web interface, but you can download it at `http://10.42.0.1/download/skipped.csv` (or use 7.2). `events.csv` is linked next to **Download captures.csv**. A ZIP of today contains the photos up to the moment you download it.

### 7.2 Copying everything over the hotspot (scp)

Faster for weeks of data, and gets every file including `skipped.csv`. You need the camera's SSH username and password. Windows 10/11 has `scp` in PowerShell.

1. Join the laptop to the camera's hotspot.
2. In PowerShell:
   ```powershell
   scp -r <username>@10.42.0.1:trellis-data D:\plantcam\exp-07_trellis-01
   ```
   If `D:\plantcam\exp-07_trellis-01` doesn't exist yet, it's created and becomes the copy of `trellis-data`. If it already exists, a `trellis-data` subfolder is created inside it.
3. Also copy the settings:
   ```powershell
   scp <username>@10.42.0.1:trellis/config.yaml D:\plantcam\exp-07_trellis-01\
   ```

The camera keeps taking photos while you copy. The copy also includes `.thumbs/` (small previews). You can delete that folder on the desktop; the desktop tools ignore it.

### 7.3 On the same network

If the camera's hotspot is off and it's on your lab network, the same downloads work at `http://<hostname>.local/` and the same scp command works with `<username>@<hostname>.local` instead of `10.42.0.1`.

### 7.4 Removing the microSD card

**Shut down first.** There's no shutdown button in the web interface. Shut down over SSH:

1. `ssh <username>@10.42.0.1`, then `sudo shutdown -h now`.
2. Wait until the green activity LED has stayed **off** for at least 10 seconds. Then unplug the power.
3. Remove the card.

If you can't log in: tap **Pause schedule**, wait at least 30 seconds after the last photo, then unplug. This lowers the risk of corruption but doesn't remove it.

**Reading the card on Windows.** The photos are on the card's Linux (ext4) partition, which Windows can't open. Windows only shows the small `bootfs` partition. **If Windows offers to format the card, click Cancel.** Options:
- Use a Linux computer, or a Linux live USB.
- On Windows 11, use WSL (`wsl --mount`, needs administrator rights). Not every card reader works with it.
- Use a read-only ext4 reader tool for Windows.
- Simplest: put the card back in the camera and copy the data over the network (7.2).

### 7.5 Recommended folder layout on the desktop

Keep one folder per camera per experiment, all under one **library** folder. The dashboard ([8.5](#85-the-dashboard)) expects this layout:

```
D:\plantcam\                         ← library
  exp-07_trellis-01\                 ← one dataset = a copy of the camera's trellis-data
    2026-05-01\
      trellis-01_20260501T070000Z.jpg
      trellis-01_20260501T070000Z.json
      …
    2026-05-02\ …
    captures.csv
    skipped.csv
    config.yaml                      ← copied from the camera
    NOTES.txt                        ← your notes: plants, treatment, events
    renders\                         ← videos made by the dashboard (created automatically)
  exp-07_trellis-02\ …
  exp-08_trellis-01\ …
```

Keep the original photos unchanged. Put videos, crops and analysis outputs next to them, not over them.

---

## 8. Making timelapses on the desktop

### 8.1 Setup

The desktop tools run on Windows (and also Linux/macOS) with Python. The one-time setup (create `.venv` in the project folder, install `desktop\requirements.txt`) is described in [BUILD.md, section 8.1](BUILD.md). `ffmpeg` is included through the `imageio-ffmpeg` package.

The commands below run from the project's `desktop` folder in PowerShell. Set this once per window:

```powershell
cd "<project folder>\desktop"
$py = "..\.venv\Scripts\python.exe"
```

Input folder = the dataset folder that contains the `YYYY-MM-DD` day folders. It's searched recursively; hidden folders such as `.thumbs` are skipped.

### 8.2 Recipes

By default, `trellis_render` makes a **3840 × 2160 (4K), H.264, 30 fps** video. It **stabilises** small camera movements, **deflickers** in `smooth` mode, and **drops dark frames** (mean brightness below 10 out of 255).

| Goal | Command |
|---|---|
| Check what would be included, without rendering | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 --dry-run` |
| Default 4K timelapse | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07.mp4` |
| Daytime only | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_day.mp4 --hours 07:00-21:00` |
| One part of the experiment | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o week2.mp4 --start 2026-05-08 --end 2026-05-14` |
| Constant brightness, for comparison or analysis, with report | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_flat.mp4 --deflicker flat --report exp07_frames.csv` |
| Crop to one plant | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o plant3.mp4 --crop 1200,400,1920,1080` |
| Smooth slow motion (4× more frames, 4× longer) | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_smooth.mp4 --interpolate 4` |
| Date/time burned into each frame | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_ts.mp4 --overlay` |
| Per-frame report CSV | add `--report frames.csv` to any command |
| Shorter video from a long run | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_fast.mp4 --every 3` |
| Smaller file | add `--codec h265` |
| Full HD instead of 4K | add `--size 1920x1080` |

Notes:
- `--crop x,y,w,h` is in full-resolution pixels (the 4608 × 2592 photo), measured from the top-left. It's applied after stabilisation and then trimmed to the output aspect ratio (16:9 by default). Find the coordinates in any image viewer that shows pixel positions, or with the dashboard's crop tool.
- `--hours`, `--start` and `--end` use the camera's local time, as recorded in each photo's sidecar.
- `--interpolate N` invents in-between frames (ffmpeg motion interpolation). It looks smooth, but the extra frames aren't real data. Don't use interpolated videos for measurements.
- If a night still shows up, raise `--min-brightness`. If dim real frames are being dropped, lower it (`--min-brightness 0` keeps everything).

All options:

| Option | Default | Meaning |
|---|---|---|
| `input_dir` | — | Dataset folder |
| `-o`, `--output` | `timelapse.mp4` | Output video |
| `--fps` | `30` | Output frame rate |
| `--start`, `--end` | — | First/last local date to include (`YYYY-MM-DD`, inclusive) |
| `--hours` | — | Local time window `HH:MM-HH:MM` (may wrap midnight) |
| `--every` | `1` | Keep every Nth frame after the date/hour filters |
| `--min-brightness` | `10` | Drop frames with mean brightness below this (0–255) |
| `--deflicker` | `smooth` | `smooth` (rolling median, keeps slow changes), `flat` (same brightness and colour for every frame), `off` |
| `--deflicker-window` | `15` | Frames in the rolling median (smooth mode) |
| `--no-stabilize` | stabilise on | Turn stabilisation off |
| `--crop` | — | `x,y,w,h` in full-resolution pixels |
| `--size` | `3840x2160` | Output `WxH` (even numbers) |
| `--codec` | `h264` | `h264` or `h265` |
| `--crf` | `18` | Quality: lower = better and larger |
| `--interpolate N` | `1` | Generate N× frames (video N× longer) |
| `--rife EXE` | — | Experimental: use an external `rife-ncnn-vulkan` for interpolation |
| `--overlay` | off | Burn the local date and time into each frame |
| `--report FILE` | — | Write a per-frame CSV report ([9.6](#96-render-report-csv)) |
| `--save-frames DIR` | — | Also save the processed frames as PNG |
| `--dry-run` | off | List and filter frames only |
| `--workers` | up to 8 | Parallel worker count |

### 8.3 Choosing fps and video length

```
video length (s) = frames ÷ fps
with --interpolate N:  ((frames − 1) × N + 1) ÷ fps
```

`--dry-run` prints the frame count and estimated length (before dark frames are removed).

| Data | Frames | 24 fps | 30 fps | 60 fps |
|---|---|---|---|---|
| 7 days, 10 min, 24 h | 1008 | 42 s | 34 s | 17 s |
| 30 days, 10 min, 24 h | 4320 | 180 s | 144 s | 72 s |
| 30 days, 10 min, 14 h light | 2520 | 105 s | 84 s | 42 s |
| 3 days, 1 min, 24 h | 4320 | 180 s | 144 s | 72 s |

To make a long experiment shorter, use `--every N` or a higher `--fps`. To make a short one longer and smoother, use a lower `--fps`, or `--interpolate` if the result is only for viewing.

### 8.4 Videos and analysis

The video is rescaled, colour-adjusted and compressed. **For measurements** (leaf area, colour indices, angles), **analyse the original JPEGs**, not the video. Use `--report` to document the processing for your methods section and to trace a video frame back to its original photo.

### 8.5 The dashboard

`trellis_dashboard` is a local web page for reviewing datasets and starting renders. It runs on your computer only and doesn't connect to the camera.

```powershell
& $py -m trellis_dashboard D:\plantcam
```

It opens `http://127.0.0.1:8090/` in your browser. Press Ctrl+C in PowerShell to stop it.

| Option | Default | Meaning |
|---|---|---|
| `library` | — | Library folder holding one or more datasets ([7.5](#75-recommended-folder-layout-on-the-desktop)) |
| `--port` | `8090` | Port |
| `--host` | `127.0.0.1` | Address to listen on. Anything else exposes your data, without a password, to anyone on the network. |
| `--allow-host NAME` | — | Extra host name to accept (needed only with `--host`) |
| `--no-browser` | off | Don't open a browser tab |
| `--no-warm` | off | Don't pre-generate thumbnails in the background |

A folder counts as a dataset if it contains `captures.csv` or `YYYY-MM-DD` day folders with photos. The library page lists the datasets (**Rescan** re-reads the folder). Each dataset has these tabs:

- **Review**: step through frames, with charts of camera metadata over time (brightness, exposure, gain, colour temperature, lux, sensor temperature, lens position, colour gains), gaps in the data, and each frame's sidecar.
- **Compare**: two frames side by side, or with swipe, blend or difference views.
- **Videos**: videos already rendered into the dataset's `renders\` folder.
- **Render**: a form for the `trellis_render` options above. Output goes to `renders\<name>.mp4` with a report CSV next to it. One render runs at a time.
- **Notes**: notes and tags attached to frames, saved in the dataset's `annotations.json`. **Export CSV** exports them.

The dashboard also creates a `.dashboard_cache\` folder in each dataset for thumbnails; you can delete it at any time. It doesn't change your photos.

The dashboard is new. If what you see differs from this description, the dashboard is right.

---

## 9. Data reference

### 9.1 Folder layout on the camera

```
<data_dir>/                                   default ~/trellis-data
  YYYY-MM-DD/                                 one folder per day (camera's LOCAL date)
    <camera_id>_YYYYMMDDTHHMMSSZ.jpg          photo (UTC time in the name)
    <camera_id>_YYYYMMDDTHHMMSSZ.json         metadata sidecar
  .thumbs/YYYY-MM-DD/<same name>.jpg          small previews for the web interface
  captures.csv                                one row per saved photo
  skipped.csv                                 one row per scheduled photo skipped as dark
  events.csv                                  service starts/stops, pause/resume, settings changes, calibrations
```

### 9.2 File naming and time zones

- **File names use UTC**, marked by the trailing `Z`: `trellis-01_20260501T070000Z.jpg` was taken at 07:00:00 UTC on 1 May 2026.
- **Day folders use the camera's local date** (its time zone, set when the SD card was prepared). A photo taken at 23:30 local time in UTC+2 has a UTC time of 21:30 the same day; a photo taken at 00:30 local time goes into the new day's folder even though its UTC name has the previous date.
- The sidecar and CSV contain both `timestamp_utc` and `timestamp_local` (with the UTC offset, e.g. `2026-05-01T09:00:00+02:00`). Daylight-saving changes show up in the offset.
- **Active hours** use the camera's local time. The **interval** alignment uses UTC; with intervals that divide an hour evenly, this makes no difference.
- The time comes from the camera's clock. Without internet or an RTC, this clock can be wrong after a power cut until a phone corrects it ([4.1](#41-header-and-notices)). The sidecar field `ntp_synced` records whether the clock was synced to internet time when the photo was taken.
- If two photos would get the same name (only possible if the clock jumps backwards), the second gets a suffix: `…Z_2.jpg`.
- The JPEG's EXIF `DateTime` is the camera's local time; Make/Model/Software are set to Raspberry Pi / Camera Module 3 (IMX708) / trellis-cam version.
- The web interface and the desktop tools show times in the time zone of the device you're using (except fields marked "local" from the sidecar). If you analyse data in another time zone, use `timestamp_local` or `timestamp_utc` from the sidecar or CSV, not your computer's clock.

### 9.3 Sidecar JSON

One `.json` per photo, same name:

| Field | Meaning |
|---|---|
| `camera_id` | Camera ID at the time of capture |
| `file` | Photo file name |
| `trigger` | `schedule` or `manual` (**Capture now**) |
| `timestamp_utc` | Capture time, UTC, `YYYY-MM-DDTHH:MM:SSZ` |
| `timestamp_local` | Capture time, camera local time with offset |
| `timestamp_unix` | Seconds since 1970-01-01 UTC (3 decimals) |
| `ntp_synced` | `true` / `false` if the clock was synced to internet time; `null` if unknown |
| `hostname` | The camera's network name |
| `software_version` | Camera software version |
| `resolution` | `[width, height]` of the photo |
| `settings` | The complete `camera` settings block at capture time (exposure, white balance and focus modes and values, JPEG quality, flips, resolution) |
| `metadata` | What the camera actually used and measured, including `ExposureTime` (µs), `AnalogueGain`, `DigitalGain`, `ColourGains` [red, blue], `Lux`, `ColourTemperature` (K), `LensPosition` (dioptres), `SensorTemperature` (°C), `FocusFoM` (focus sharpness score), `MeanBrightness` (0–255, computed by Trellis Cam), plus other camera fields |
| `mock` | Only present (`true`) for test-mode photos without camera hardware |

The photo time is the sensor's frame time when the camera provides it, otherwise the time the photo was requested.

### 9.4 captures.csv

One row per saved photo, added at capture time.

| Column | Meaning |
|---|---|
| `timestamp_utc` | UTC time |
| `timestamp_local` | Local time with offset |
| `file` | Path relative to the data folder, e.g. `2026-05-01/trellis-01_20260501T070000Z.jpg` |
| `trigger` | `schedule` or `manual` |
| `exposure_time_us` | Exposure time (µs) |
| `analogue_gain` | Analogue gain |
| `colour_gain_r`, `colour_gain_b` | White-balance gains |
| `lens_position` | Focus (dioptres) |
| `lux` | Scene brightness estimate |
| `colour_temperature` | Estimated colour temperature (K) |
| `sensor_temperature` | Sensor temperature (°C); blank if not reported |
| `clipped_high_pct` | Percentage of pixels clipped at white (overexposed). Added in a later version: a `captures.csv` started by an older version keeps its original columns. |

### 9.5 skipped.csv

One row per scheduled photo that was skipped as dark. Use it to explain gaps.

| Column | Meaning |
|---|---|
| `timestamp_utc`, `timestamp_local` | When the slot was due |
| `reason` | e.g. `brightness 3.2 < 10` or `lux 0.80 < 5` |
| `brightness` | Mean brightness (0–255) |
| `lux` | Lux estimate |
| `exposure_time_us`, `analogue_gain` | Exposure used for the test frame |

**events.csv** records things that can cause a discontinuity in the data, one row each, with columns `timestamp_utc`, `timestamp_local`, `event` and `details` (JSON). Events include `service_start`, `service_stop`, `schedule_paused`, `schedule_resumed`, `config_change`, `calibrate`, `config_import` and `clock_set` (the web page set the clock from a phone); `details` lists what changed.

Other reasons for gaps aren't logged in these files: outside active hours, camera without power, low disk space (shown as an error), and slots more than 60 seconds late because the clock jumped (for example when the time was corrected). Pauses and restarts can be read from `events.csv`.

### 9.6 Render report CSV

Written by `trellis_render --report FILE`. One row per photo found, including dropped ones.

| Column | Meaning |
|---|---|
| `index` | Position in the video (before interpolation); blank for dropped frames |
| `file` | Path relative to the input folder |
| `timestamp_utc`, `timestamp_local` | Photo time |
| `ts_source` | Where the time came from: `sidecar`, `filename` or `mtime` (file date; least reliable) |
| `status` | `kept`, or `dropped:date`, `dropped:hours`, `dropped:every`, `dropped:dark`, `dropped:unreadable` |
| `luma` | Mean brightness (0–255) |
| `mean_b`, `mean_g`, `mean_r` | Mean of each colour channel |
| `gain_b`, `gain_g`, `gain_r` | Deflicker gain applied to each channel (0.5–2) |
| `luma_corrected` | Brightness after deflicker |
| `dx`, `dy`, `angle_deg` | Stabilisation shift (full-resolution pixels) and rotation |
| `ecc` | Alignment match score (1 = perfect) |
| `align` | `reference` (first frame), `key`, `rekey` (scene changed; new reference), `failed` (previous shift reused), `off` |

With `--interpolate N`, video frame ≈ `index × N`. Large or sudden `dx`/`dy`, or `failed` alignments, point to a bumped camera.

---

## 10. Maintenance

Most maintenance needs SSH access. Connect from a laptop on the camera's hotspot with `ssh <username>@10.42.0.1` (or `<hostname>.local` on the same network). Ask the builder for the username and password.

### 10.1 Updating the software

Updates need internet, so the camera must be on a normal network (switch the hotspot off) or connected by Ethernet. Updating restarts the camera service, which interrupts capture for a few seconds; your settings and photos are kept.

1. If possible, update between experiments. If not, write down the time of the update.
2. Connect over SSH, note the hotspot name (`sudo /opt/trellis-cam/hotspot.sh status`), then switch the hotspot off so the camera can join the lab Wi-Fi (this drops your connection):
   ```bash
   sudo /opt/trellis-cam/hotspot.sh down
   ```
3. Reconnect at `<username>@<hostname>.local` on the lab network, then update and reinstall:
   ```bash
   cd ~/trellis-plant-cam
   git pull
   sudo bash device/install.sh
   ```
   If the project was copied rather than cloned, copy the new `device` folder over instead of `git pull` (see [BUILD.md](BUILD.md)). Add `--no-ble` if Bluetooth was skipped at installation. The installer never overwrites `~/trellis/config.yaml` or the Bluetooth PIN.
4. Turn the hotspot back on. The existing password is kept, but without arguments the name is set to the default `Trellis-<camera_id>`. If your camera uses a different name (check with `status` before step 2), give it again:
   ```bash
   sudo /opt/trellis-cam/hotspot.sh up              # default name
   sudo /opt/trellis-cam/hotspot.sh up <name>       # keep a custom name
   ```
5. Join the hotspot from a phone, check the version on **Status**, and check that photos are still being taken.

### 10.2 Changing the hotspot password

```bash
sudo /opt/trellis-cam/hotspot.sh status                    # current name, password, connected phones
sudo /opt/trellis-cam/hotspot.sh up <name> <new-password>  # 8–63 characters
```

`up` restarts the hotspot, so all phones are disconnected; rejoin with the new password. Give the name again (from `status`), or use `""` to get the default name: `up "" <new-password>`. Changing the Camera ID doesn't rename the hotspot; run `up` with the new name if you want that.

### 10.3 New Bluetooth PIN

From the project folder on the camera:

```bash
sudo bash ~/trellis-plant-cam/device/ble/install_ble.sh --new-pin    # random 6-digit PIN, printed at the end
sudo bash ~/trellis-plant-cam/device/ble/install_ble.sh --pin 4711   # a PIN of your choice (4–16 letters/digits)
```

The PIN is stored in `/etc/trellis/ble.conf` (readable by root only). To see it: `sudo grep '^pin' /etc/trellis/ble.conf`. You can also change `auto_off_minutes` there (0 = a hotspot switched on over Bluetooth never switches itself off; a hotspot that is on at start-up is never switched off anyway), then run `sudo systemctl restart trellis-ble`.

Change the PIN if it may have leaked, and update the lab password store entry. Restarting the Bluetooth service (`sudo systemctl restart trellis-ble`) also clears a wrong-PIN lockout.

### 10.4 microSD card health and replacement

- Use **high-endurance** cards; they're designed for continuous writing.
- Replace the card if you see repeated save errors, the camera fails to start, or files are corrupted. As a precaution, consider replacing it after a year of continuous use.
- Keep at least the reserve (500 MB) free; better, clear data between experiments.
- A replacement card must be prepared with the software ([BUILD.md](BUILD.md), sections 4–5). Copy all data off the old card first.

### 10.5 Diagnostics

The diagnostics script (installed by `install.sh` as `/opt/trellis-cam/diagnose.sh`) checks the system, camera, service, data, clock, network/hotspot, Bluetooth and the installation, and prints a PASS/WARN/FAIL summary. It only reads; it never changes or restarts anything. It also writes a support bundle, `trellis-diag-<hostname>-<UTC timestamp>.tar.gz`, to your home folder, with logs and configuration and with passwords and PINs removed, to send to whoever maintains the camera. Look through it before you share it.

```bash
sudo bash /opt/trellis-cam/diagnose.sh                # full check + support bundle
sudo bash /opt/trellis-cam/diagnose.sh --quick        # quick check only
sudo bash /opt/trellis-cam/diagnose.sh --no-logs      # leave logs out of the bundle
sudo bash /opt/trellis-cam/diagnose.sh --out DIR      # write the bundle to DIR
```

If `/opt/trellis-cam/diagnose.sh` doesn't exist on your camera, the software is older than the script: update it ([10.1](#101-updating-the-software)) or run it from the project folder instead: `sudo bash ~/trellis-plant-cam/device/diagnose.sh`. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for how to read the results.

Useful commands:
```bash
systemctl status trellis-cam          # is the camera service running?
journalctl -u trellis-cam -f          # live log (Ctrl+C to stop)
journalctl -u trellis-ble -f          # Bluetooth toggle log
timedatectl                           # clock, time zone, NTP status
df -h ~                               # free space
```

### 10.6 Backing up the configuration

Keep a copy of the settings with each experiment's data, and before any update:

```powershell
scp <username>@10.42.0.1:trellis/config.yaml D:\plantcam\exp-07_trellis-01\
```

`/etc/trellis/ble.conf` contains the Bluetooth PIN; if you back it up, store it somewhere private.

To restore: copy the file back to `~/trellis/config.yaml` and run `sudo systemctl restart trellis-cam`.

---

## 11. FAQ

**Does the camera need my phone to keep running?**
No. Once the schedule is running, it captures on its own, with or without the hotspot.

**Why can't I see the camera's Wi-Fi?**
The hotspot is probably off (someone switched it off over Bluetooth, or it was switched on over Bluetooth and turned itself off after 30 minutes without a phone). Turn it on with Bluetooth ([3.3](#33-turning-the-hotspot-on-with-bluetooth)). If you can't, a restart of the camera brings a boot-time hotspot back ([3.3](#33-turning-the-hotspot-on-with-bluetooth)); shut it down properly if you can ([7.4](#74-removing-the-microsd-card)). Also stand closer; the range is limited.

**What happens after a power cut?**
The camera restarts and resumes the schedule automatically. Without an RTC, its clock may be wrong until you open the web interface from a phone with the correct time. Check the clock notice and write down the affected period.

**Why are there gaps in my photos?**
Dark frames skipped (see `skipped.csv`), outside active hours, schedule paused, a power cut or restart, a full card, or a clock correction. See [9.5](#95-skippedcsv).

**Does "Capture now" respect dark-skip and active hours?**
No. Manual photos are always saved. They're marked `manual` in the sidecar and CSV, so you can exclude them.

**Can I change the interval during an experiment?**
Yes, it takes effect immediately. Write down when you changed it.

**Can I delete photos or shut the camera down from the web interface?**
No. Use SSH ([6.7](#67-starting-the-next-experiment), [7.4](#74-removing-the-microsd-card)).

**Why did "Skipped (dark)" go back to 0?**
It counts since the camera software last started. `skipped.csv` keeps the full history.

**Can two people connect at once?**
Yes, one or two phones is fine. Live view on several phones at once is slower.

**The live view is jerky or shows still images.**
In the pop-up sign-in sheet, the page falls back to refreshed snapshots. Open `http://10.42.0.1` in your full browser. On the Pi Zero 2 W, an active Bluetooth connection also slows Wi-Fi; disconnect Bluetooth once the hotspot is on.

**Is it safe to unplug the camera?**
Shut it down first if you can ([7.4](#74-removing-the-microsd-card)).

For anything else, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

---

## 12. Glossary

| Term | Meaning |
|---|---|
| **Exposure (time)** | How long the sensor collects light for one photo, in microseconds (µs). 20000 µs = 1/50 s. Longer = brighter, but moving leaves blur. |
| **Gain (analogue gain)** | Amplification of the sensor signal. Brightens the image but adds noise. 1.0 = no amplification. |
| **White balance** | Correction that makes white and grey objects look neutral under a given light. Set by red and blue **colour gains**. Auto white balance changes from frame to frame; manual keeps colours comparable. |
| **Dioptres / lens position** | Focus distance expressed as 1 ÷ distance in metres. 2.0 = 50 cm, 4.0 = 25 cm, 0 = infinity. |
| **Calibrate & lock** | Run auto exposure, white balance and focus once and keep the result as fixed manual settings. |
| **Lux** | Unit of illuminance. The camera's lux value is an estimate, useful for telling light from dark, not a calibrated light meter reading. |
| **Deflicker** | Desktop correction that evens out brightness and colour jumps between frames. `smooth` keeps slow changes such as day/night; `flat` makes every frame the same overall brightness and colour. |
| **Stabilisation** | Desktop correction that aligns each frame to the previous ones, removing small camera shifts and rotations. |
| **Interpolation** | Creating artificial in-between frames for smoother slow motion. For viewing only, not for measurements. |
| **fps** | Frames per second of the output video. |
| **Sidecar** | The `.json` file stored next to each photo with its time and camera settings. |
| **UTC** | Coordinated Universal Time; time zone–independent. File names use UTC (the `Z`). |
| **RTC** | Real-time clock: a small battery-powered clock board that keeps the time while the camera is unpowered. Optional on Trellis Cam. |
| **NTP** | Network Time Protocol: how computers set their clock from the internet. Not available while the camera runs its own hotspot. |
| **Hotspot** | The camera's own Wi-Fi network, for connecting a phone without a router. |
| **Captive portal** | The "sign in to network" page phones show after joining some Wi-Fi networks. Trellis Cam uses it to open its own page automatically. |
| **BLE** | Bluetooth Low Energy. Used here only to switch the hotspot on and off. |
| **SSH / scp** | Secure remote login (SSH) and file copying (scp) to the camera, from a computer. |
| **ext4** | The Linux file system on the microSD card. Windows can't read it without extra tools. |

<!--
Notes for maintainers (things in this manual I could not confirm from the code, or that deserve a check):

1. diagnose.sh: resolved. install.sh installs it to /opt/trellis-cam/diagnose.sh; section 10.5 matches
   device/diagnose.sh (options --out/--no-logs/--quick, bundle trellis-diag-<hostname>-<UTC timestamp>.tar.gz).
2. "What's in the box" is generic (based on hardware/BOM.md and BUILD.md: Pi Zero 2 W, Camera Module 3, PSU,
   microSD, optional DS3231, GoPro-style mount). Adjust to what is actually shipped.
3. Case: resolved. hardware/case/README.md confirms floor and side vents and PETG; "can soften in sun" is general advice.
4. Photo size 3-5 MB is an estimate (BUILD.md says 3-6 MB). Storage table assumes ~55 GB / ~112 GB free on 64/128 GB cards.
5. iOS captive-sheet behaviour (downloads not working, "use without internet" prompt) and the WSL card-reader caveat
   are based on general platform behaviour, not tested with this camera.
6. Lens cleaning: "pressing the lens can shift focus" is general advice for the Camera Module 3, not tested.
7. Exposure-time flicker advice (multiples of 10000/8333 µs) is general advice, not tested with this camera.
8. Dashboard (desktop/trellis_dashboard) was being written concurrently; section 8.5 describes the code as found
   (CLI options, tabs Review/Compare/Videos/Render/Notes, renders/, annotations.json, .dashboard_cache). Re-check labels.
9. toggle.html hosting: no hosted URL exists in the repo; the manual tells users to ask the builder.
10. Update procedure assumes the checkout is at ~/trellis-plant-cam (as in BUILD.md) and that it is a git clone.
11. The FrameWallTime metadata key is used for the photo timestamp if present; whether Picamera2 provides it on all
    versions was not verified.
12. "Replace the SD card after a year" is a precaution, not a measured lifetime.
-->
