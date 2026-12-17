# Trellis Cam user guide

For researchers and technicians who **run experiments** with a Trellis Cam that has already been built and installed. It covers connecting from a phone, setting up an experiment, keeping it running for weeks, getting the photos off, and turning them into videos and plant measurements on a PC. You don't need to be a programmer. Every command is given in full; copy it exactly.

Printable version: [user_guide/Trellis_Cam_User_Guide.pdf](user_guide/Trellis_Cam_User_Guide.pdf) (rebuilt from this file, see [Building the PDF](#building-the-pdf)).

| If you need to… | Read |
|---|---|
| Build a camera, print the case, (re)install the software | [BUILD.md](BUILD.md), the [assembly video](assembly_video/README.md) |
| Calibrate for measurements in depth (scale, colour, lens, dark-skip) | [CALIBRATION.md](CALIBRATION.md) |
| Fix a problem | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| A one-page card to keep next to the camera | [Quick start card](quickstart/quickstart-card.pdf) ([notes](quickstart/README.md)) |
| Print camera labels | [hardware/label/README.md](../hardware/label/README.md) |
| Order parts | [hardware/BOM.md](../hardware/BOM.md), [hardware/ORDERING.md](../hardware/ORDERING.md) |
| The case (variants, mounting) | [hardware/case/README.md](../hardware/case/README.md) |

> **Sections marked "(being finalised — verify against the device UI)"** describe features that were still being merged when this guide was written. The feature exists in the plan, but button names, defaults or commands may still change. If the camera page differs, the camera page is right.

## Contents

1. [What Trellis Cam is](#1-what-trellis-cam-is)
2. [Safety and care](#2-safety-and-care)
3. [Quick start](#3-quick-start)
4. [Connecting to the camera](#4-connecting-to-the-camera)
5. [First-time setup with the setup wizard](#5-first-time-setup-with-the-setup-wizard)
6. [Planning an experiment](#6-planning-an-experiment)
7. [Running an experiment day to day](#7-running-an-experiment-day-to-day)
8. [Settings reference](#8-settings-reference)
9. [Getting the data out](#9-getting-the-data-out)
10. [Measurement calibration](#10-measurement-calibration)
11. [On the desktop: videos, dashboard, plant analysis](#11-on-the-desktop-videos-dashboard-plant-analysis)
12. [Ending an experiment and good research practice](#12-ending-an-experiment-and-good-research-practice)
13. [Maintenance](#13-maintenance)
14. [Troubleshooting summary](#14-troubleshooting-summary)
15. [Glossary and FAQ](#15-glossary-and-faq)

**Old links.** This guide replaces the earlier "user manual". Links to its old section numbers still land in the right place for the three sections other documents link to (old 3.3 → [4.4](#44-turning-the-hotspot-on-with-bluetooth), old 8.5 → [11.3](#113-the-review-dashboard), old 9 → [9.5](#95-folder-layout-and-file-names)). Other old numbers moved: Quick start 2 → 3; Connecting 3 → 4; Web interface tour 4 → [7.1](#71-the-camera-page-at-a-glance); Settings 5 → 8; Running an experiment 6 → 6/7/12; Getting photos off 7 → 9; Timelapses 8 → 11; Data reference 9 → 9.5–9.7; Maintenance 10 → 13; FAQ 11 and Glossary 12 → 15.

---

## 1. What Trellis Cam is

Trellis Cam is a small research camera for plant timelapses. A **Raspberry Pi 5** and a **Camera Module 3** (12 MP, autofocus; the prototype uses the Wide version) sit in a 3D-printed case that hangs lens-down above a seedling tray. It takes a full-resolution photo (4608 × 2592) at a fixed interval, every 10 minutes by default, and stores it with a metadata file that records the exact time and camera settings.

- **No network needed.** The camera makes its own Wi-Fi hotspot. You aim, focus and configure it from a phone browser.
- **Removable storage.** Photos go to a USB stick (the recommended setup for 3-week runs) or to the microSD card inside the camera.
- **The Pi only captures.** All analysis (timelapse videos, plant measurements, calibration) runs on a desktop PC with the tools in the `desktop` folder.

```
 ┌──────────────┐  Wi-Fi hotspot "Trellis-…"  ┌────────────┐
 │  Trellis Cam │ ◄─────────────────────────► │   Phone    │  setup wizard, live view,
 │  (Pi 5 + cam)│     http://10.42.0.1/       │  browser   │  settings, day ZIPs
 │              │ ◄── Bluetooth (optional) ── │            │  (hotspot on/off)
 └──────┬───────┘                             └────────────┘
        │ photos + JSON sidecars + CSV logs
        ▼
 ┌──────────────┐   unplug stick (after Eject) / ZIP / scp
 │ USB stick or │ ─────────────────────────────────────────┐
 │ microSD card │                                          ▼
 └──────────────┘                              ┌────────────────────────┐
                                               │ Desktop PC             │
                                               │  trellis_render  → MP4 │
                                               │  trellis_dashboard     │
                                               │  trellis_segment → CSV │
                                               │  trellis_calib → mm    │
                                               └────────────────────────┘
```

### What's in the box

What you get depends on how your unit was built (see [hardware/BOM.md](../hardware/BOM.md)). Typically:

| Item | Notes |
|---|---|
| The camera | Raspberry Pi 5 (1 GB) and a Camera Module 3 (standard or Wide) in a printed case, microSD card inside. Some units use the long-cable "fold" case, which is 12 mm deeper. |
| Power supply | Official USB-C supply, 5.1 V 3 A (15 W) or 5 A (27 W). Indoor use only. |
| Mount | GoPro-style clamp or arm and an M5 thumb screw. |
| USB stick | Any USB stick; exFAT recommended, formatting optional; a low-profile 256 GB stick is recommended. See [6.4](#64-storage-how-long-will-it-last). |
| Label on the case | Camera ID, Wi-Fi name and a QR code to the camera page ([4.3](#43-the-qr-label)). |
| Access details | The **hotspot password**, the **Bluetooth PIN** and the **SSH username/password** are in the **lab password store**. They are never written on the camera, the label or the quick start card. Ask whoever maintains the cameras if you don't have access. |
| Optional | RTC battery inside the case (keeps the time through power cuts), quick start card, printed scale bar and checkerboard, a grey card or PTFE reference holder. |

![The Trellis Cam case (standard version)](../hardware/case/preview.png)

*The case. The camera looks out of the front face; the Pi sits on the lid. Case variants are described in [hardware/case/README.md](../hardware/case/README.md).*

---

## 2. Safety and care

> **⚠ Indoor and greenhouse use only.** The case is not waterproof and the power supply is an indoor type. Keep both out of irrigation spray, misting and drips. Lead the power cable downward with a drip loop.

- **Humidity and condensation.** A camera moved from a cool room into a warm, humid growth room fogs up, inside and out. Let it warm up in a closed bag for about 30 minutes before unpacking it. If the live view looks foggy, wait until it clears before calibrating.
- **Heat.** Don't cover the case or block its vents, and keep it out of direct sun. PETG softens in a hot greenhouse in full sun.
- **Power.** Use the official USB-C supply. Never pull the power, the microSD card or the USB stick while the camera is writing: shut down first ([9.4](#94-taking-out-the-microsd-card)), or for the stick use **Eject USB stick** ([7.5](#75-swapping-the-usb-stick-safely)).
- **The hot iron is for building only.** Heat-set inserts are fitted with a soldering iron during the build ([BUILD.md](BUILD.md)). There is no hot work in normal use. Don't try to re-seat inserts on a finished camera.
- **The lens.** Don't touch it. Clean it with a blower first, then lightly with a microfibre lens cloth. No solvents. Pressing on the lens can shift the focus: re-check focus after cleaning ([13.1](#131-routine-checks-and-cleaning)).
- **Cables.** Don't open the case. Inside is a thin ribbon cable that cracks if it is creased.
- **Mounting over plants.** Mount the camera firmly and add a safety tether over plants. Anything that moves the camera (a bumped mount, a vibrating shelf, a door) shows up as jumps in the data and invalidates a measurement calibration.
- **Bright light.** Don't point the camera at the sun or straight into a grow lamp for long periods.

---

## 3. Quick start

The short version for a camera that is already installed. The laminated [quick start card](quickstart/quickstart-card.pdf) has the same steps plus a rescue table. Each step links to more detail.

1. **Mount and power on.** Hang the camera lens-down above the tray at the height for your camera model ([6.1](#61-mounting-height)). Plug in USB-C power. Wait about 1 minute.
2. **Join the Wi-Fi.** On your phone, join `Trellis-<camera-id>` (the name is on the label) with the password from the lab password store. If the phone says "no internet", choose **stay connected**. No Trellis network? Switch the hotspot on over Bluetooth ([4.4](#44-turning-the-hotspot-on-with-bluetooth)).
3. **Open the page.** It usually pops up by itself. If not, scan the QR code on the label, or type **`http://10.42.0.1`** (http, not https).
4. **Run the setup wizard.** On a new camera it opens by itself; otherwise tap **Status → Setup wizard**. Ten short steps: clock, names, storage, framing, focus, lights, colour, image quality, schedule, test photo ([5](#5-first-time-setup-with-the-setup-wizard)).
5. **Tap Start experiment** on the last step.
6. **Check it's running.** The dot in the header is green and shows "next in …"; the Status tab says **Schedule: running**. You can now disconnect: the camera keeps working on its own.
7. **Check every few days** with the checklist in [7.3](#73-routine-check-every-few-days).

---

## 4. Connecting to the camera

### 4.1 The camera's hotspot

| | |
|---|---|
| Network name (SSID) | `Trellis-<camera_id>` by default, for example `Trellis-trellis-01`. It is printed on the label. The builder may have chosen another name. |
| Password | In the **lab password store**. Never on the label. |
| Camera page | **`http://10.42.0.1/`** |
| Band | 2.4 GHz, WPA2 (works with every phone) |

The hotspot has **no internet**. While your phone is joined to it, it can't reach the internet over Wi-Fi. The hotspot starts automatically when the camera boots, unless someone switched it off over SSH.

### 4.2 Opening the camera page

**The sign-in pop-up (captive page).** The camera answers every web address with its own page, so most phones show a "Sign in to network" sheet or notification right after joining. Tap it: that is the camera page.

**Typing the address.** If nothing pops up, open your normal browser and type `http://10.42.0.1`. Type the `http://`: many browsers try `https://` first, which the camera doesn't support.

| Phone | Tips |
|---|---|
| **iPhone / iPad** | The pop-up sheet is a cut-down browser. It's fine for the wizard, live view and settings, but **downloads** (ZIPs, CSVs, full-size photos) may not work in it: open Safari and go to `http://10.42.0.1`. If iOS asks whether to keep using a network without internet, choose the option that keeps you connected. |
| **Android** | Tap the "Sign in to Wi-Fi network" notification. When Android warns the network "has no internet access", choose **Stay connected** / **Keep Wi-Fi connection**. If the page still won't load, turn off **mobile data**, and any VPN or Private DNS. |

**Live view in the pop-up sheet.** Some pop-up browsers can't show the live video stream. The page then switches to refreshed still images and says *"Live stream unavailable in this browser — showing refreshed snapshots instead."* That's normal.

One or two phones at a time is fine.

### 4.3 The QR label

The label on the case shows the **Camera ID**, the **Wi-Fi name**, the line "Password: see lab password store" and a **QR code** that opens `http://10.42.0.1/`. The QR code only works **after** your phone has joined the camera's Wi-Fi ("Join Wi-Fi, scan"). There is deliberately no Wi-Fi-join QR code, because it would have to contain the password.

![Example case label](../hardware/label/examples/labels/trellis-cam-01_case.png)

*Example case label (58 × 31 mm). Labels are made with `hardware/label/make_labels.py`; see [13.5](#135-labels).*

### 4.4 Turning the hotspot on with Bluetooth

<a id="33-turning-the-hotspot-on-with-bluetooth"></a>

Most cameras have a **Bluetooth hotspot toggle**: you can switch the hotspot on and off from a phone without touching the camera. You need the **Bluetooth PIN** from the lab password store. The camera's Bluetooth name starts with `Trellis-`.

How it behaves:

- A hotspot switched **on over Bluetooth** switches itself **off after 30 minutes with no phone connected**.
- A hotspot that came on when the camera started is never switched off automatically.
- Switching **off** over Bluetooth only lasts until the next restart. After a reboot or power cut, the hotspot comes back on. So Bluetooth can never make the camera unreachable for good.
- Photos are taken whether the hotspot is on or off.
- A hotspot switched on from the camera page ([4.4a](#44a-hotspot-and-bluetooth-switches-on-the-camera-page)) stays on; Bluetooth auto-off leaves it alone.

#### With the nRF Connect app (iPhone and Android)

nRF Connect for Mobile is a free app by Nordic Semiconductor.

1. Stand near the camera. In nRF Connect, open **Scanner** and pull down to scan.
2. Find the device whose name starts with `Trellis-` (it may be shortened). Tap **Connect**.
3. Open the service starting with `a5520001-…` (shown as *Unknown Service*).
4. On the characteristic `a5520002-…`, tap the **up-arrow** (write):
   - **Android:** choose type **TEXT**, enter `<PIN>:on` (for example `123456:on`), tap **Send**.
   - **iPhone:** choose format **UTF8** (not "Byte Array"), enter `<PIN>:on`, tap **Write**.
5. Read characteristic `a5520004-…` (the result). It shows `pending:on`, then `ok:on` after about 5–15 seconds.
6. Disconnect Bluetooth, then join the Wi-Fi ([4.1](#41-the-cameras-hotspot)).

`<PIN>:off` switches the hotspot off; `<PIN>:toggle` switches it over.

| Result | Meaning |
|---|---|
| `pending:on`, then `ok:on` | Switching, then done |
| `ok:off` / `auto-ok:off` | Switched off (by you / automatically, no phone connected) |
| `err:pin (N left)` | Wrong PIN. N tries left before a lockout. |
| `err:locked 57s` | Too many wrong PINs. Wait. The lockout doubles each time, up to 1 hour. |
| `err:busy` | A switch is already in progress. Wait and try again. |
| `err:format` | Use `PIN:on`, `PIN:off` or `PIN:toggle`, sent as TEXT/UTF8. |
| `err:hotspot not set up (run hotspot.sh up)` | The hotspot was never set up on this camera. Ask the maintainer. |

#### With the Bluetooth page: hotspot switch and latest photo

The **Trellis Cam — Bluetooth** page (`toggle.html`) shows, without any Wi-Fi:

- the **hotspot** with a big on/off switch (after switching on: the Wi-Fi name and the `http://10.42.0.1` link),
- the **latest photo** the camera took, with its time ("Taken 12 min ago, 14:05"). It refreshes by itself when a newer photo is taken (or tap **Refresh photo**). It is a small preview (320 pixels wide, about 5–15 KB, loads in about a second), not the full photo,
- a status line: next photo, schedule running or paused, storage alerts, storage days left.

Use it:

1. Open the page (see below for where), tap **Connect to camera** and pick the `Trellis-…` device.
2. Enter the Bluetooth PIN and tap **Unlock** (tick *Remember PIN* to skip this next time). The PIN unlocks the hotspot switch **and** the photo: nobody nearby can see the photo without it. The unlock lasts 30 minutes or until you disconnect.
3. The photo loads (progress bar). Flip the **Hotspot** switch to turn the hotspot on or off.

Where to open the page:

| Phone / computer | How |
|---|---|
| **Android** (Chrome) | Open the `https://` link your lab gives you (bookmark it or *Add to Home screen*). Chrome needs the *Nearby devices* permission. |
| **iPhone / iPad** | Safari and Chrome on iPhone have no Bluetooth for web pages. Install the free **Bluefy** browser (or **WebBLE**) and open the same `https://` link there. Or use nRF Connect above (hotspot only, no photo). |
| **Windows / Mac / Linux** (Chrome or Edge) | The `https://` link, or a saved copy of the page: open the downloaded file (double-click) and it works. |

You can download the page from the camera itself: camera page → **Settings → Connectivity → Bluetooth page: download it** (or `http://10.42.0.1/ble`). Opened straight from the camera (plain `http://`) it **can't** use Bluetooth: browsers allow Bluetooth only on `https://` pages or saved files. That copy is for saving or sharing.

### 4.4a Hotspot and Bluetooth switches on the camera page

**Settings → Connectivity** on the camera page shows the hotspot (name, phones connected), the Wi-Fi network the camera has joined, the saved Wi-Fi networks and whether Bluetooth is on, with two switches. The Status tab shows a one-line summary.

- **Hotspot on** (while the camera is on your normal Wi-Fi): the camera leaves that network about 3 seconds after you confirm. Join the camera's hotspot and open `http://10.42.0.1`. The hotspot then starts at every boot and is not switched off by the Bluetooth 30-minute auto-off.
- **Hotspot off** (while you are on the hotspot): your phone disconnects. The camera joins a saved Wi-Fi network (the page names it): connect your phone to that network and open `http://<camera name>.local` (for example `http://trellis-cam1.local`). If no Wi-Fi network is saved, the page warns you that the camera will be reachable only over Bluetooth.
- **Bluetooth on/off** switches the Bluetooth hotspot toggle (4.4).
- **Safety rule:** the hotspot-at-boot and Bluetooth can't both be off. The page refuses with a message (for example "Turn Bluetooth on first"), so after a power cut there is always a way back in.
- The switch only works once the hotspot has been set up by the builder; otherwise it shows "Not set up yet".

**Wi-Fi networks and the hotspot name & password** are in the same card, below the switches. The camera normally runs its **hotspot from power-up**; a normal Wi-Fi network is only for setup and testing (for example software updates over the lab Wi-Fi).

- **Adding the lab Wi-Fi for setup:** tap **Add network**. While the hotspot is on, the camera can't look for networks ("Scan isn't available while the hotspot is on; type the network name"), so type the exact network name; when the camera is on a normal Wi-Fi, **Scan for networks** lists the networks nearby and you can tap one. Enter the password (8 to 63 characters; **Show** reveals only what you are typing), tick **Open network** for a network without a password or **Hidden network** if its name isn't broadcast, and tap **Save network**. Saving only stores the network: nothing disconnects, and the hotspot still starts at every power-up (networks added here always rank below the hotspot). Networks that need a username as well as a password (eduroam, WPA2-Enterprise) can't be added here; the builder adds them over SSH.
- **Join now** switches the camera to that network about 3 seconds after you confirm. Your phone loses the hotspot: connect the phone or computer to that network and open `http://<camera name>.local` (for example `http://trellis-cam1.local`). **If the camera can't join within 45 seconds** (wrong password, out of range, or a network with a sign-in page) it goes back by itself, to the network it was on before or else to the hotspot, so it never ends up unreachable. Rejoin the hotspot and open the page: a box at the top of the Wi-Fi section says what happened ("Last network change: Couldn't join … The camera went back to the hotspot"). Joining is temporary: the hotspot comes back when you switch it on, and at the next power-up when it is set to start at boot.
- **Forget** deletes a saved network and its password from the camera. The camera refuses to forget the network it is using right now, and the last saved network when neither the hotspot-at-boot nor Bluetooth is on (the safety rule).
- **Changing the hotspot name or password:** under **Hotspot name & password**, edit the name and/or type a new password (leave it empty to keep the current one; the current password is never shown), optionally pick the 2.4 GHz channel (1, 6 or 11), and tap **Apply hotspot settings**. After you confirm, the hotspot restarts in about 3 seconds and **your phone disconnects: rejoin the new name with the new password**. If the hotspot doesn't come back within 30 seconds, the camera restores the previous name and password automatically (rejoin the old one; the box at the top says so).
- **After changing the hotspot password, update it in the lab password store**. If you renamed the hotspot, also update the Wi-Fi name on the case label (4.3).
- Passwords are never shown by the page, never sent back by the camera and never written to `events.csv`, which only records for example `wifi_network_added` with the network name.



A laptop can join the hotspot like a phone and open `http://10.42.0.1/`. For downloads of weeks of data, maintenance and diagnostics you also need **SSH** (a remote command line). Windows 10/11 has `ssh` and `scp` built into PowerShell.

```powershell
ssh <username>@10.42.0.1
```

The username and password are in the lab password store. Type `exit` to leave.

**On the lab network instead of the hotspot.** If the camera's hotspot is off, the camera joins the lab Wi-Fi it was installed with. Then use `http://<hostname>.local/` and `ssh <username>@<hostname>.local` (for example `trellis-01.local`) instead of `10.42.0.1`.

---

## 5. First-time setup with the setup wizard

The **setup wizard** takes a camera from "just powered on above a tray" to "experiment running, settings locked" in about 5 minutes. It lives at **`http://10.42.0.1/setup`**.

- **Opens by itself when no experiment is running:** the camera page goes to the wizard while the camera has never been set up (even if the default schedule already took photos) or the schedule is paused or the experiment has ended. A camera running an experiment (or waiting for a set start time) opens the normal camera page. **Expert mode** (or `http://10.42.0.1/?nosetup=1`) always opens the camera page.
- **Later:** tap **Status → Setup wizard**, or open `http://10.42.0.1/setup`. A re-run starts with your current settings filled in; change only what you need.
- **Expert mode** (top right) leads to the full camera page with every setting ([8](#8-settings-reference)).

Each screen has **Back**, **Skip** and **Next**, and shows a check result: ✓ (OK) or ⚠ (needs attention). Skipping asks for confirmation and tells you what you lose. You can come back later with **Re-run setup**.

**Before you start:** mount the camera in its final place above the tray, at the right height ([6.1](#61-mounting-height)), with the grow lights at their normal level.

**Keep the grow lights on** for the picture checks and the focus sweep: in the dark they show a grey **Too dark — turn lights on** instead of a result (counted as *not checked* on the report card), and the focus sweep moves and locks nothing. Turn the lights on and tap **Check again** (step 6 still asks you to switch them off once, for the dark-skip reading).

| | |
|---|---|
| ![Setup wizard, step 1](user_guide/img/setup_welcome.png) | ![Setup wizard, storage step](user_guide/img/setup_storage.png) |
| *Step 1: Welcome & clock* | *Step 3: Storage, with the days-left estimate* |

### 5.1 The ten steps

| Step | What you do | What the camera checks or sets |
|---|---|---|
| **1. Welcome & clock** | Read the clock panel. Tap **Set camera clock from this phone** if asked. If scheduled photos are running, the wizard offers to pause them while you set up. | Camera clock vs your phone, camera and phone time zone, whether a real-time clock is fitted. The camera has no internet on its hotspot, so a wrong clock means wrong time stamps on every photo. |
| **2. Experiment** | Enter the **Camera ID** (letters, digits, `-`, `_`, `.`; at most 17 characters so it fits the label, e.g. `trellis-cam-03`), optionally **Experiment name**, **Notes** and **Operator initials** (initials only, no names). | The ID goes into every file name. Don't enter passwords in the notes. |
| **3. Storage** | Enter the **Planned duration (days)** and **Photo every**. | Shows the USB stick and SD card, MB per day, and whether the whole experiment fits: "Fits: about N days…" or "WILL NOT FIT…" with fixes. It also tells you what happens if the stick goes missing. |
| **4. Framing** | Point the camera straight down. Drag the 4 yellow corners onto the tray corners. Tap **Turn picture 180°** if the picture is upside down. The **Picture check** runs by itself (about 5 s); tap **Check again** after moving the camera or the lights. **Show on the picture**: **Sharpness**, **Light** or **Off**. | Saves the tray outline (`tray_roi`) for analysis. If the outline is a trapezoid, the camera is tilted: the longer edge is closer to the lens. Shows the suggested height for your camera model. The picture check lays a 3 × 3 grid over the preview: **sharpness** of each square compared with the sharpest (green good, amber soft, red very soft, grey = too little detail to judge) with a tilt message ("Left edge is 45% softer than the right…"), or **light** in each square compared with the brightest ("Top gets 30% less light"); bright **reflections** are drawn as dashed boxes, each with what to do. |
| **5. Focus** | Camera Module 3: enter **How tall will the plants get? (cm)** (taken from your notes if they say e.g. "up to 8 cm tall", else 5 cm) and tap **Focus for the whole tray** ("Testing focus positions from far to near… about 15 s"). **Autofocus & lock** (middle of the picture only) and **Closer +0.1** / **Further −0.1** stay as the quick alternative. Switch on **Focus peaking** to see sharp edges turn green on the preview. HQ camera: follow **Focus by hand**: tap **Start live sharpness**, turn the focus ring until most squares are green, then tighten the lock screw. | The sweep tries about 10-20 focus positions (with no camera height entered it first looks over the whole range from about 25 cm to infinity, then finely around the sharpest), scores all 9 squares at each, and picks the position where the *softest* square is sharpest, shifted up so the leaves at the planted height stay sharp. It shows where the focus was set, one sentence such as **"Sharp from the soil up to 15.5 cm above it."**, a small curve (sharpness of the softest part at each focus position; **The numbers** opens a table) and the square grid again. Locks the focus for the experiment. A red **"The picture looks hazy everywhere"** box means lens film still on, condensation or a fingerprint. |
| **6. Lights & dark-skip** | **1. Measure with lights ON**, then switch the lights off and **2. Switch the lights OFF, then measure**. Optionally tick **The lights are on a timer** and enter **Lights on at** / **Lights off at**. Tap **Check grow lights for flicker** (about 2 s); if it offers **Use flicker-safe exposure (10 ms)**, tap it. | Sets the dark-skip thresholds halfway between the two readings, so photos with the lights off are not saved ([7.6](#76-what-dark-skip-does)). The timer sets the active hours. Can't switch the lights off? Tap **I can't switch them off now**. The flicker check looks for dark bands and brightness jumps from LED drivers; the flicker-safe exposure is a whole number of mains flicker periods (10 ms on 50 Hz), with the gain raised so the picture stays as bright. |
| **7. Colour & exposure** | Tap **Set colour & lock** with the lights at their normal level. Optional: hold a grey or white card flat under the camera at plant height while you tap (tick **I am holding a grey/white card under the camera**). Choose what happens **When the light changes during the experiment**: **Locked (recommended)**, **Daily**, or **Reference card (advanced)**. | Measures and locks white balance and exposure, and checks for clipping. If you chose the flicker-safe exposure in step 6, it keeps that exposure time ("Keeps the flicker-safe exposure of 10 ms from step 6") and only adjusts the gain. See [6.6](#66-grey-card-or-not) for which mode to pick. |
| **8. Image quality** | **Noise reduction (average frames per photo)**: Off, 2, 4 (recommended on the Pi 5) or 8 frames. **Save RAW (DNG) with every photo (recommended)**. **JPEG quality** (93 is the default). Optional: **Check for camera shake** ("Hold still — checking for camera shake, 2 s"). | Measures the grain and pre-selects the recommended number of frames (never more than the board's memory allows; your own choice is kept). The shake check measures how far the picture moves between frames: averaging smears if the camera shakes (fans, pumps, doors). Shows the storage impact for your planned days. |
| **9. Schedule** | **Take a photo every** (10 min is typical), optionally **Only between these times**, and **Start now (after the test photo)** or **Start at a set time**. | Shows the planned end date and the total number of photos and gigabytes. |
| **10. Test & start** | Read the **Picture quality report**. Tap **Fix** next to anything amber or red (it opens the step; **Back to the report card** returns), or **Run** for a check that was skipped. Tap **Take test photo** and check it: sharp, not too bright, plants in frame. Then tap **Start experiment** (or **Start experiment at …**). Nothing on the card blocks the start. | The report card shows one traffic light per check: **Focus**, **Tilt**, **Haze**, **Exposure** (clipping), **Reflections**, **Light evenness**, **Flicker**, **Camera shake**, **Grain & averaging**, each with its one-line action, plus a summary ("All good" / "2 things to look at"). The test photo lists every check with ✓ or ⚠. Writes a setup report (`setup_report.json`, including the report card under `quality_report` and a sharpness baseline) next to the data, and logs each step and the report card to events.csv. |

After **Start experiment** the page says *"Scheduled photos are running. You can close this page; the camera keeps working without a phone."* It also reminds you how to swap the USB stick safely and how to print a label.

**"Pictures are getting blurry".** After **Start experiment** the camera measures the sharpness of a saved photo's thumbnail about once an hour (no extra photo, photos with the lights off are ignored) and compares it with its first 3 photos after setup. If it is more than 25% lower in 3 checks in a row, an amber banner appears on every page, on **Status → Picture sharpness** and in the Bluetooth status: *"Pictures are getting blurry (−32% sharpness since setup) — condensation, a bump, or the lens moved?"* with a **Re-run Focus in the setup wizard** link. It clears by itself when the sharpness is back within 15% (both changes are logged in events.csv as `sharpness_drift` / `sharpness_recovered`). Finishing the wizard again starts a new reference.

**Focus peaking on the Live tab.** Next to **Grid** and **Full screen**, **Peaking** paints the sharp edges green over the live view (refreshed about once a second), handy when refocusing by hand.

> **Note on steps 7 and 8.** The wizard adapts to the software on the camera: if a feature (USB stick, auto-adjust modes, averaging, RAW) isn't available, the step says so and skips it. On a camera without the auto-adjust feature, step 7 always uses **Locked**.

### 5.2 Setting up by hand (Expert mode)

Everything the wizard does can also be done on the normal camera page. Use this when you only need to change one thing.

| Task | Where |
|---|---|
| Aim and frame | **Live** tab → **Start live view**, **Grid**, **Full screen** |
| Judge exposure | **Live** → **Exposure check** → **Check exposure** (no photo is saved). There should be no "Highlights clipped" warning. |
| Judge focus | **Live** → **Focus check** → **Focus check** shows a 1:1 crop of the image centre and a **Focus score (FoM)**: higher = sharper, for the same scene only. **−0.1** / **+0.1** move the lens and switch focus to manual. |
| Lock everything | **Status** → **Calibrate & lock**: the camera auto-adjusts exposure, white balance and focus once, then copies the values into manual settings. **Lock only:** **Exposure**, **White balance** or **Focus** re-measures just one. |
| Lock colour and brightness only | **Settings** → **Automatic adjustment** → **Set colour & lock** |
| Schedule, dark-skip, quality, storage | **Settings** tab ([8](#8-settings-reference)), then **Save settings** |
| Test photo | **Capture now** (Live or Status tab) |

> **Calibrate & lock vs Set colour & lock.** **Calibrate & lock** (Status tab) locks exposure, white balance *and* focus. **Set colour & lock** (auto-adjust) locks white balance and exposure only. Do either with the lights as they will be during the experiment, and nothing between the camera and the plants.

---

## 6. Planning an experiment

Plan before the plants go in. Write the plan in your lab notebook: camera ID, position, height, plant IDs and tray layout, treatment, interval, planned start and end.

### 6.1 Mounting height

The camera looks straight down at the tray. The right height depends on the camera model, so that a ~50–60 × 30–40 cm tray fills the frame with ~5–6 pixels per mm:

| Camera | Height (lens to tray) | Covers | px/mm on the tray |
|---|---|---|---|
| Camera Module 3 **Wide** (prototype) | **30–40 cm** | ~74 × 40 cm at 30 cm; ~99 × 53 cm at 40 cm | ~6.2 / ~4.7 |
| Camera Module 3 (standard) | **55–60 cm** | ~71–78 × 41–45 cm | ~6 |
| HQ Camera + 8 mm lens | **about 1 m** (0.9–1.0 m) | ~70–79 × 52–59 cm | ~5.2–5.8 |
| HQ Camera + 12 mm / 16 mm lens | about 1.5 m / 2 m | ~79 × 59 cm | ~5.2 |

These are **typical** heights. Any height from **0.35 to 2 m** works with the CM3 Wide (prototype) or the HQ (production). Higher up, seedlings get fewer pixels (CM3 Wide: a 1 cm seedling is ~19 px across at 1 m, ~9 px at 2 m), and bigger calibration targets are needed. [MOUNTING_DISTANCE.md](research/MOUNTING_DISTANCE.md) has the tables and the lens for each height.

The setup wizard's framing step shows the suggested height for the camera it detects. Enter the measured camera height there (optional): it is saved as `experiment.camera_height_mm` for the desktop analysis, and the calibration wizard uses it to suggest target sizes. Mounting details (spirit level, tether, glare, keeping drips off) are in [BUILD.md, "Mounting above a seedling tray"](BUILD.md#11-mounting-above-a-seedling-tray-all-cameras).

- **Measure and record** the height from the front of the lens to the soil surface.
- **Mark the tray corners** on the bench with tape, so the tray goes back in the same place after watering.
- **Check the end of the experiment, not just the start:** seedlings grow toward the camera, and at 30 cm a 5–10 cm plant is a big change in distance.
- **Wide camera at 30–40 cm:** straight edges bow outward (barrel distortion) and plants at the edges are seen slightly from the side. For measurements, calibrate the lens ([10](#10-measurement-calibration)).

### 6.2 Tray layout file

For per-plant analysis on the desktop ([11.4](#114-plant-analysis-with-sam-31)) you tell the software which tray cell holds which plant. Put a file called `tray.yaml` in the dataset folder on the PC (next to the day folders):

```yaml
corners: auto        # or the 4 tray corners in full-resolution pixels: [[x,y],[x,y],[x,y],[x,y]] (TL, TR, BR, BL)
rows: 4
cols: 5
row_labels: ABCD     # optional; columns are numbered 1..cols
cells:               # optional; cells you leave out get plant_id = cell name (A1, A2, ...)
  A1: {plant_id: WT-1, genotype: Col-0, treatment: control}
  A2: {plant_id: WT-2, genotype: Col-0, treatment: drought}
```

You can keep the cell list in a spreadsheet instead: add `cells_csv: tray_cells.csv` with the columns `cell,plant_id,genotype,treatment`. The tray outline from the setup wizard's framing step is saved on the camera as `tray_roi`; `corners: auto` detects the tray on the first frame.

### 6.3 Interval

| Interval | Photos per day (24 h) | Good for |
|---|---|---|
| 1–5 min (60–300 s) | 288–1440 | Fast movements: circumnutation, leaf movement, germination timing |
| **10 min (600 s)** | 144 | Most growth studies (default) |
| 15–30 min (900–1800 s) | 48–96 | Long runs, slow growth, smaller storage |

Photos are taken on the clock: with 10 minutes at hh:00, hh:10, hh:20, … Use intervals that divide an hour evenly (60, 300, 600, 900, 1800, 3600 s). The minimum is 10 s.

### 6.4 Storage: how long will it last?

Approximate sizes: **JPEG ≈ 3.5–7 MB** (say 4.5 MB), **RAW (DNG) ≈ 24 MB**. Averaging doesn't change the file size. At a **10-minute interval, 24 hours a day** (144 photos/day):

| What is saved | Per day | 3 weeks | SD card 64 GB (~55 GB free) | Stick 64 GB | Stick 128 GB | **Stick 256 GB** |
|---|---|---|---|---|---|---|
| JPEG only | ~0.65 GB | ~14 GB | ~85 days | ~94 days | ~190 days | ~370 days |
| JPEG + RAW every 6th photo | ~1.2 GB | ~26 GB | ~45 days | ~50 days | ~100 days | ~200 days |
| JPEG + RAW every photo | ~4.1 GB | **~83–94 GB** (3,024 photos) | ~13 days | ~15 days | ~30 days | **~59 days** |

- **The 3-week run with RAW on every photo needs a 256 GB stick.** A 128 GB stick is the bare minimum (about 70–75 % full after 3 weeks, no margin for a longer run).
- **Fewer photos, less space.** With active hours or dark-skip, multiply by the fraction of the day that is photographed (16 h of light ≈ ⅔ of the figures above). A 5-minute interval doubles them.
- **The camera shows its own estimate:** the wizard's storage step, **Status → Disk use (estimate)** ("… /day · about N days left"; under 2 days it counts in hours, "about N h", and below 1 h "less than 1 h"), and the **USB stick** card on the Status tab. After the first day, compare with reality.
- **When space runs low**, RAW stops first (the JPEGs continue), then photos stop entirely when the reserve is reached (500 MB by default). The camera never deletes photos to make room.
- **Recommended stick:** the **SanDisk Ultra Fit 256 GB** ([BOM §1c](../hardware/BOM.md)), or another **low-profile** USB 3 stick of **256 GB** (it plugs into the Pi inside a case with a USB opening, so it must be short), ideally **exFAT** (FAT32, NTFS and ext4 work too; no label or formatting needed, [7.5](#75-swapping-the-usb-stick-safely)).

> **USB stick storage is plug-and-play.** `install.sh` sets it up by default (`--no-usb-storage` opts out); the bio case `body_wide_fold200_usb_bio.stl` / `lid_wide_fold200_usb_bio.stl` has the USB-A opening in the lid top (and the logo on the side wall). Plug in any stick and photos go to it from the next shot. If **Settings** has no **USB stick storage** section, or the Status tab has no **USB stick** card, the camera saves to its microSD card only. The case with the USB opening is described in [hardware/case/README.md](../hardware/case/README.md).

### 6.5 Image quality: averaging and RAW

| Option | What it does | Recommendation |
|---|---|---|
| **Noise reduction: average N frames** | Takes N full-resolution frames in a row and averages them into one photo. Noise falls by √N (4 frames = half the noise). Each photo takes ~N frame times (~0.1 s each). | **4** on the Pi 5 for still seedlings. Lock the exposure first (wizard step 7 or **Calibrate & lock**). Plants must not move during the burst. |
| **Save RAW (DNG)** | Also saves the sensor's raw data as a `.dng` next to the JPEG. The DNG is the **first frame** of the burst, **not averaged**. | **Every photo** if the storage allows (keeps colour correctable later, [6.6](#66-grey-card-or-not)); otherwise **every 6th photo**. Needs a board with at least 1 GB RAM (not a Pi Zero 2 W). |
| **JPEG quality** | Compression. | Keep **93** (90–95). Below ~85, artefacts can affect image analysis. |

### 6.6 Grey card or not?

How to keep colours comparable. Pick one in wizard step 7 or **Settings → Automatic adjustment**:

| Situation | Choose | What's in the frame |
|---|---|---|
| Grow lights on a timer, you compare plants within one experiment | **Locked** (default): **Set colour & lock** once | Nothing. Optional: hold a grey/white card under the camera for that one shot, for a true neutral and so several cameras match. |
| Daylight greenhouse, mixed light, lamp ageing | **Daily**: colour re-measured once a day after lights-on, then fixed for the day | Nothing |
| You **measure colour** under mixed or changing light | **Reference** (advanced): a permanent grey card or white PTFE tab stays in view and the camera keeps it neutral | A spectrally flat card in a printed holder, in every photo ([10.4](#104-permanent-grey-card-or-ptfe-reference-advanced)) |
| — | **auto** | Not for research: colour changes on every photo. The UI warns. |

**Because RAW is saved on every photo, white balance can always be fixed later on the PC.** That's why **Locked** is enough for most experiments.

---

## 7. Running an experiment day to day

### 7.1 The camera page at a glance

<a id="4-web-interface-tour"></a>

The camera page has a green header, four tabs (**Live**, **Status**, **Settings**, **Gallery**) and a notice area. It refreshes every 10 seconds while open. Times are shown in your **phone's** time zone, except "Pi local time".

**Header:** `Trellis · <camera_id>` and a dot: **green** = schedule running (with "next in …"), **yellow** = paused, **red** = the last capture failed. `(mock)` after the name means a test mode without camera hardware.

| | | |
|---|---|---|
| ![Live tab](user_guide/img/live.png) | ![Status tab](user_guide/img/status.png) | ![Gallery, one day](user_guide/img/gallery.png) |
| *Live: aim, exposure and focus checks* | *Status: last capture and state* | *Gallery: thumbnails with SD and DNG badges* |

*Screenshots from the test mode (mock camera); your camera shows real photos.*

| Tab | What's on it |
|---|---|
| **Live** | **Start live view** / **Stop live view**, **Grid**, **Full screen**; **Quick actions**: **Capture now**, **Pause schedule** / **Resume schedule**; **Exposure check**; **Focus check** with **−0.1** / **+0.1**. Live view stops when you leave the tab or lock the phone, and after 10 minutes. Scheduled photos still run. |
| **Status** | **Last capture** (thumbnail, values, histogram), **Status**, **Automatic adjustment**, **USB stick** (if installed), **Actions** (**Capture now**, **Calibrate & lock**, **Pause schedule**, **Setup wizard**, **Measurement calibration**, **Lock only**), links to **Download captures.csv** and **events.csv**, and the **Event log**. |
| **Settings** | Every setting ([8](#8-settings-reference)), **Save settings**, **Reset**, and **Copy settings to another camera**. |
| **Gallery** | **Days** (newest first) with **ZIP** / **+RAW** buttons, links to the three log files; tap a day for thumbnails, tap a thumbnail for the viewer (**←**, **→**, **Download**, **DNG**, **Close**). |

**Status fields:**

| Field | Meaning |
|---|---|
| Schedule | `running` or `PAUSED` |
| Interval / Active hours / Next capture | The schedule; "(outside window)" means you're outside the active hours. |
| Captures | Number of photos stored |
| Light (last frame) | Brightness (0–255) and lux of the latest frame, including frames skipped as dark |
| Skipped (dark) | Photos skipped as dark since the software last started (full history in `skipped.csv`) |
| Noise reduction | "average N frames", or "off" |
| RAW (DNG) | "every photo" / "every Nth photo" and how many were saved since the start |
| Disk use (estimate) | MB per day and "about N days left" (hours under 2 days) |
| Disk free / Saving to | Free space, and whether photos go to the **USB stick** or the **SD card** |
| Pi clock / Pi time zone / Real-time clock | The camera's clock, whether it's NTP-synced, and whether an RTC is fitted |
| Camera / Version / Error | Camera type, software version, last error |

**Notices** at the top of the page:

| Notice | What to do |
|---|---|
| **Camera error: …** (red) | The last capture failed. It clears after the next good capture. If it repeats, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md). |
| **Low disk space: N MB free on the …** (yellow) | Shown below 1 GB free. Copy data off or swap the stick. |
| **RAW is on: the SD card is full in about N days …** | Swap or empty the storage, or save DNGs less often. |
| **USB stick missing, saving to SD** (or similar) | The stick is missing, ejected, read-only or full. Photos go to the SD card (or are skipped, if set so). Insert a stick ([7.5](#75-swapping-the-usb-stick-safely)). |
| **USB stick nearly full** (amber banner at the top of every page) | Less than about 1 day of photos (or 5 %) left on the stick. Plug in another stick or swap it ([7.5](#75-swapping-the-usb-stick-safely)). You can dismiss it for this session. |
| **USB stick full** / **Storage full** (red banner, ⚠ in the page title) | The stick is full. The banner says what the camera did: switched to another stick, saving to the SD card (RAW paused), or skipping photos. It can't be dismissed; it clears by itself, with a green **Resolved** notice, once there is space again. |
| **The Pi clock is not NTP-synced, but it agrees with this phone (within 5 s).** | Fine. |
| **The Pi clock was off by N s and has been set from this phone's clock.** | The clock was wrong (e.g. after a power cut without an RTC) and the page fixed it. Check your phone's time; note the period in your log. |
| **Pi clock is off by N s and could not be corrected: … Photo timestamps will be wrong.** (red) | Fix before you go on ([TROUBLESHOOTING.md](TROUBLESHOOTING.md)). |
| **Cannot reach the camera: …** | You left the camera's Wi-Fi, or the camera is restarting. |

### 7.2 The event log

**Status → Event log** lists the latest events; the full list is in `events.csv`. Anything that can cause a jump in the data is logged: calibrations, settings changes, pauses, clock corrections, restarts, USB stick changes and automatic adjustments. You don't need to write these down yourself, but do note **why** in your lab log (for example "bumped the mount while watering").

### 7.3 Routine check (every few days)

On the **Status** tab:

- [ ] Dot green, **Schedule** `running`, **Next capture** in the future
- [ ] **Last capture** recent; **Captures** went up by about the expected number
- [ ] No red **Camera error** notice
- [ ] **Saving to: USB stick** (if you use one) and enough **days left** for the rest of the run
- [ ] **Pi clock** matches your phone
- [ ] **Skipped (dark)** plausible for the light schedule
- [ ] Latest photos in **Gallery**: sharp, plants in frame, framing as on day 1, lens not fogged or dirty
- [ ] Event log: no unexpected entries (e.g. focus-drift warnings, `usb_lost`)

Write anything unusual (a bump, a lights failure, maintenance) with date and time in the lab log.

### 7.4 Automatic adjustment

![Status tab, Automatic adjustment card](user_guide/img/status_aa.png)

The **Automatic adjustment** card on the Status tab shows the current white balance, exposure and focus modes and has two buttons:

- **Set colour & lock**: measure colour and brightness now and lock them (lights on, as during the experiment).
- **Recalibrate now**: re-run the daily measurement now (lights must be on).

What runs by itself, depending on the modes ([8.2](#82-automatic-adjustment)):

- **Daily** white balance or exposure: re-measured once a day, a few minutes after the lights come on, then fixed for the day.
- **Daily focus** (default on the Camera Module 3): one autofocus run after lights-on, then fixed.
- **Focus-drift alert:** if the photos get noticeably less sharp than the reference (about 30 % for 3 photos in a row), a `focus_drift` event is logged. Check that the camera hasn't moved or fogged.
- **Bounded** exposure: brightness is nudged toward a target in small, logged steps.

Every change is written to `events.csv` and to the next photo's sidecar, so you can always see which photos were taken with which settings.

### 7.5 Swapping the USB stick safely

![USB stick card on the Status tab](user_guide/img/status_usb.png)

**Plug in any USB stick:** exFAT is recommended (readable on Windows and macOS), FAT32, NTFS and ext4 work too. **Formatting is optional** and no volume label is needed. The camera never formats a stick or touches files already on it: it only adds a `trellis-data/<camera_id>/` folder (and a `TRELLIS_CAMERA.txt` note, if there isn't one). Status then shows "USB stick detected: <label or 'unnamed'> (<size>, <fs>): saving photos here". Sticks under 1 GB, encrypted sticks and unsupported filesystems are ignored, with the reason shown in `diagnose.sh`.

The **USB stick** card on the Status tab shows the **State** (`in use (photos are saved here)`, `not inserted`, `plugged in, not mounted`, `ejecting…`, **Safe to remove**), the label, size and free space, photos and **Days left (stick)**, and the same for the SD card. A red badge on the card and a banner at the top of every page warn when the stick is nearly full or full. While a banner is showing, the Live tab doesn't repeat it with its own notices; only extra detail (for example "RAW (DNG) paused" with the free-space threshold) stays. A "cannot hold the rest of the run" notice appears only when the sticks together can't hold the days still to come.

> **⚠ Always tap Eject USB stick before pulling the stick out.** Pulling a stick while a photo is being written can lose that photo and corrupt the stick.

To swap the stick:

1. On the **Status** tab, tap **Eject USB stick** and confirm. The camera finishes a photo in progress, writes everything to the stick and unmounts it.
2. Wait until **State** says **Safe to remove**. Pull the stick out.
3. Insert the new stick. The camera mounts it and **resumes saving to it by itself** within a few seconds. No button needed.
4. Photos taken while no stick was in went to the SD card (shown with an **SD** badge in the Gallery). They **move to the stick by themselves** in the background (each file is copied, checked by SHA-256 and only then deleted from the SD card; progress shows under **Moving photos**). Scheduled photos keep priority. You can also tap **Move N photos from SD to USB**. If the stick doesn't have room for all of them plus about a day of new photos, the oldest are moved and the rest wait on the SD card (Status says so).

An ejected stick that stays plugged in is not used again until you re-plug it; if you ejected by mistake, tap **Mount USB stick**.

**Several sticks.** You can plug in more than one stick (e.g. through both USB ports). Photos go to the stick with the **most free space**; it stays in use until it is removed, fails, is ejected or is full, and then the stick with the next-most free space takes over at once. A bigger stick plugged in later doesn't take over mid-run. The Status card lists every stick with its free space (★ = in use) and its own **Eject** button, plus **Days left (all sticks)**. The SD card is used only when no stick is usable.

**Formatting a stick (optional).** To start from an empty stick, on Windows right-click the stick in File Explorer → **Format…** → File system **exFAT** → **Quick Format** → **Start** (this erases it). A volume label such as `TRELLIS` is only a lab convention for recognising your sticks; the camera doesn't need it. Label the stick physically with the camera ID and the date range.

**If no stick is usable:** by default photos fall back to the SD card, with a yellow warning, and RAW stops first if the card gets full. In **Settings → USB stick storage** you can instead skip photos while no stick is in (each skipped slot is logged as `no_storage` in `skipped.csv`), mark the stick as required (a missing stick then shows as a red error), and switch the automatic move from the SD card off.

### 7.6 What dark-skip does

With **Skip scheduled photos when it's dark (lights off)** on (the default), the camera checks each scheduled photo before saving it. If it's dark (mean brightness below **Min. brightness (0–255)** *or* the camera's light estimate below **Min. light (lux)**), the photo is not saved and a line is added to `skipped.csv`. This saves space and keeps night frames out of your videos.

- The wizard's lights step sets the thresholds from a lights-on and a lights-off measurement. To tune them by hand, look at **Status → Light (last frame)** with the lights on and off and pick values in between ([CALIBRATION.md, "Dark-skip thresholds"](CALIBRATION.md#7-dark-skip-thresholds)).
- **Capture now** is never skipped.
- Turn dark-skip **off** if you image at night with IR or dim light, or need every slot for timing analysis.

### 7.7 Power cuts

The camera restarts by itself and resumes the schedule; settings are kept. After a power cut:

1. Open the camera page from a phone **with the correct time**. Without a real-time clock battery, the camera's clock may be wrong until a phone corrects it (notice "The Pi clock was off by N s…"). Photos taken before that have wrong time stamps: note the period.
2. Check **Saving to** and the **USB stick** card: the stick is mounted again automatically.
3. Note the outage in the lab log. `events.csv` shows `service_stop` / `service_start`, and missing slots appear as a gap.

At most the photo being written at the moment of the cut is lost: every photo, sidecar and CSV row is flushed to the storage as it's written.

### 7.8 Pausing and changing things mid-run

- **Pause schedule** / **Resume schedule** stops and restarts scheduled photos; a paused camera stays paused after a restart. It's logged.
- You **can** change the interval or other settings during a run. Every change is logged in `events.csv`, but frames before and after may not be comparable. Avoid re-locking colour or focus mid-run unless something went wrong.

---

## 8. Settings reference

Settings are stored in `~/trellis/config.yaml` on the camera. Most can be changed on the **Settings** tab; tap **Save settings** to apply (it takes effect immediately). If a value is invalid you see "Not saved: …" and nothing changes. **Reset** throws away unsaved edits. The line at the bottom, "Last photo used: …", shows the values the camera really used for the last photo.

![Settings: noise reduction, RAW and USB stick](user_guide/img/settings_raw.png)

### 8.1 Settings tab

| UI label | Default | Valid values | When to change it |
|---|---|---|---|
| **Schedule** | | | |
| Scheduled capture enabled | on | on / off | Same as **Pause/Resume schedule**. |
| Interval (seconds) | 600 (10 min) | ≥ 10 | See [6.3](#63-interval). |
| Only capture between these local times — From / Until | off (form shows 06:00 / 22:00) | two `HH:MM` local times; may wrap midnight; "Until" excluded | If you don't need night frames. |
| Skip scheduled photos when it's dark (lights off) | on | on / off | Off for IR/night imaging ([7.6](#76-what-dark-skip-does)). |
| Min. brightness (0–255) | 10 | 0–255 | Set by the wizard's lights step. A photo is dark if below **either** threshold. |
| Min. light (lux) | 5 | ≥ 0 | As above. |
| **Automatic adjustment (colour, brightness, focus)** | | | See [8.2](#82-automatic-adjustment). |
| **Exposure** — Mode | auto (locked by the wizard / **Calibrate & lock**) | auto, manual | Use manual (locked) for research. |
| Exposure time (µs) | 20000 | ≥ 1 | Under LED lights, multiples of 10000 µs (50 Hz mains) or 8333 µs (60 Hz) avoid banding. |
| Analogue gain | 1.0 | ≥ 1.0 | Keep low (1–2); prefer longer exposure. |
| **White balance** — Mode | auto (locked by the wizard) | auto, manual | Manual keeps colours comparable. |
| Red gain / Blue gain | 2.0 / 1.6 | > 0 | Set by **Set colour & lock** or **Calibrate & lock**. |
| **Focus** — Mode | auto (focus before each shot) | auto, continuous, manual | Manual once focused (the wizard does this). |
| Lens position (dioptres = 1 / distance in m) | 2.0 (50 cm) | 0–15 (0 = infinity) | Fine-tune in steps of 0.05–0.1 with **Focus check**. |
| **Image** — Camera ID (used in file names) | the hostname, e.g. `trellis-01` | letters, digits, `.`, `_`, `-` | One ID per camera. Doesn't rename the hotspot or old files. |
| JPEG quality (1–100) | 93 | 1–100 | Keep 90–95. |
| Flip horizontally / Flip vertically | on / on | on / off | Both on = the camera is upside down in the case (normal). Both off for an upright camera. Don't change mid-run. |
| **Noise reduction & RAW** — Noise reduction: average N frames | 1 (off) | 1, 2, 4, 8, 16 | 4 (or 8) for still plants, with exposure locked. A warning appears if exposure is on auto. |
| Save RAW (DNG) as well | off | on / off | On for colour work and long runs, if storage allows ([6.4](#64-storage-how-long-will-it-last)). |
| Save a DNG on every Nth photo (1 = every photo) | 1 | ≥ 1 | 6 to save space. |
| **USB stick storage** — Save photos to a USB stick when one is plugged in | on | on / off | Keep on. |
| When the stick is missing / ejected / full | save to the SD card (default) | save to the SD card / skip the photo (logged as no_storage) | "skip" protects the SD card in very long runs with RAW. |
| Stick required: show a missing stick as an error | off | on / off | On if a missing stick must never go unnoticed. |
| Move photos from the SD card to a stick automatically | on | on / off | Keep on. |

**Copy settings to another camera.** **Export settings** (or **JSON**) downloads the camera and schedule settings; on another camera, choose the file under "Import a settings file". The camera ID, storage and network settings are not copied. The import is logged.

### 8.2 Automatic adjustment

![Settings: Automatic adjustment](user_guide/img/settings_aa.png)

**Settings → Automatic adjustment (colour, brightness, focus)**:

| Control | Choices (default first) | Meaning |
|---|---|---|
| **Set colour & lock** + "A grey or white card is under the camera" | — | One tap: measure colour and brightness, then lock them. For a neutral result, hold a grey or white card flat under the camera during this step, tick the box, then remove the card. |
| **White balance (colour)** | **locked (recommended)**, daily: for changing light, reference: advanced, grey card in view, auto: not for research | See [6.6](#66-grey-card-or-not). **reference** shows **Set reference patch** (draw a box round the card), **Read patch now** and **Clear patch**. |
| **Exposure (brightness)** | **locked (recommended)**, daily, bounded: small steps toward a target | **bounded** is for daylight; normalise brightness afterwards with exposure time × gain from the CSV. |
| **Focus** | **daily (recommended)**, locked | Daily = one autofocus after lights-on. Hidden on cameras without autofocus (HQ). |
| **Recalibrate now** | — | Re-runs the daily measurement now. |

> **Measurement calibration and daily focus.** A lens calibration ([10](#10-measurement-calibration)) is only valid while the focus stays where it was. If you calibrate for mm measurements, set **Focus** to **locked**.

Advanced limits (deadband, step size, bounds, the daily timing) are in `camera.auto_adjust` in the config file; see `device/config.example.yaml` and the comments in `device/trellis_cam/autoadjust.py`.

### 8.3 Settings only in the config file

Change these over SSH ([4.5](#45-from-a-laptop-and-ssh)), then restart the service. Restart straight after editing, because saving in the web page rewrites the file.

```bash
nano ~/trellis/config.yaml
sudo systemctl restart trellis-cam
```

| Key | Default | Meaning |
|---|---|---|
| `data_dir` | `~/trellis-data` | Folder on the SD card for photos (and for the fallback when the stick is missing) |
| `camera.resolution` | `[4608, 2592]` | Photo size. The HQ Camera uses `[4056, 3040]`. |
| `storage.min_free_mb` | `500` | Reserve: below it, photos stop with an error. |
| `storage.raw_reserve_mb` | `2048` | Extra reserve for RAW: DNGs stop first when space runs low. |
| `storage.usb.label` / `storage.usb.mount_point` | `any` / `/media/trellis-usb` | `any` uses any stick; a volume label (e.g. `TRELLIS`) restricts the camera to sticks with that label. Sticks are mounted under the mount point, one folder per stick. |
| `storage.usb.auto_migrate` / `storage.usb.migrate_reserve_mb` | `true` / `2048` | Move SD-card photos to a stick automatically, keeping at least this much (or about a day of photos, whichever is larger) free on the stick |
| `storage.usb.prefer_new_larger` | `false` | `true`: switch to a newly plugged stick with more free space instead of staying on the current one |
| `storage.usb.sd_reserve_mb` | `2048` | Extra space kept free on the SD card while falling back to it |
| `storage.thumbnail_width` | `480` | Gallery thumbnail width |
| `live.width` / `live.height` | `1280` / `720` | Live-view size |
| `experiment.*`, `tray_roi`, `setup_completed` | set by the wizard | Experiment name/notes/operator/planned days, the tray outline, and whether setup was finished |
| `web.port` | `8080` | Ignored on an installed camera (the service always uses port 80) |

`device/config.example.yaml` in the project lists every key with comments.

---

## 9. Getting the data out

<a id="7-getting-photos-off-the-camera"></a>

| Method | Best for | Camera keeps running? |
|---|---|---|
| **USB stick → PC** | Every experiment with stick storage. Fastest. | Yes (photos go to the SD card while the stick is out) |
| **Day ZIPs** in the Gallery | A few days of data, from a phone or laptop | Yes |
| **scp over the hotspot** | Weeks of data on the SD card | Yes |
| **microSD card** | Last resort | No: shut down first |

### 9.1 USB stick → PC

1. **Eject** the stick on the Status tab and wait for **Safe to remove** ([7.5](#75-swapping-the-usb-stick-safely)). Insert a fresh stick if the run continues.
2. Plug the stick into the PC. Windows, macOS and Linux all read exFAT without extra software.
3. The photos are in `trellis-data\<camera_id>\` on the stick, for example `E:\trellis-data\trellis-01\`, with the same layout as on the SD card ([9.5](#95-folder-layout-and-file-names)).
4. Copy that folder into your library on the PC ([9.7](#97-folder-layout-on-the-pc)), for example to `D:\plantcam\exp-07_trellis-01\`. **Check the copy** (same number of `.jpg` files) before you wipe the stick.

**If photos went to the SD card meanwhile**, move them to the stick first (**Move N photos from SD to USB**), or copy them separately (9.3). Each medium keeps its own `captures.csv`, `skipped.csv` and `events.csv`; moving photos merges their CSV rows into the stick's files.

### 9.2 Day ZIPs from the Gallery

1. Join the hotspot and open `http://10.42.0.1` **in a full browser** (not the pop-up sheet). A laptop works too.
2. **Gallery** → **ZIP** next to a day: `<camera_id>_<YYYY-MM-DD>.zip` with the day's JPEGs and sidecars. **+RAW** (or **ZIP + RAW** inside a day) gives `<camera_id>_<YYYY-MM-DD>_with_raw.zip` including the DNGs (large: up to ~3.5 GB per day).
3. Every day ZIP also contains the log files under `_meta/` (`captures.csv`, `skipped.csv`, `events.csv`), so it describes itself.
4. Extract all ZIPs into one dataset folder per experiment.

ZIPs aren't compressed (JPEGs don't compress further); a day of JPEGs is several hundred MB. A ZIP of today contains the photos up to the moment you download it. The three log files can also be downloaded on their own from the Gallery's **Logs:** line.

### 9.3 Copying everything over the hotspot (scp)

Faster for weeks of data on the SD card, and gets every file. Join the laptop to the hotspot, then in PowerShell:

```powershell
scp -r <username>@10.42.0.1:trellis-data D:\plantcam\exp-07_trellis-01
scp <username>@10.42.0.1:trellis/config.yaml D:\plantcam\exp-07_trellis-01\
```

If `D:\plantcam\exp-07_trellis-01` doesn't exist yet, it becomes the copy of `trellis-data`; if it does, a `trellis-data` subfolder is created inside it. A stick that is still in the camera can be copied the same way from `/media/trellis-usb/<UUID>/trellis-data/<camera_id>`. On the lab network use `<username>@<hostname>.local` instead of `10.42.0.1`.

### 9.4 Taking out the microSD card

<a id="74-removing-the-microsd-card"></a>

Only when you have to (the photos are on the card's Linux partition, which Windows can't read without extra tools).

1. **Shut down:** press the power button once through the pin hole in the floor of the case (a paper clip), **or** run `ssh <username>@10.42.0.1` and then `sudo shutdown -h now`.
2. Wait until the LED (visible through the floor) has stopped flashing green for at least 10 seconds (on the Pi 5 it turns red once shutdown is complete). Then unplug the power.
3. Remove the card through the floor slot. **If Windows offers to format the card, click Cancel.**

To read the card, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md) ("Windows can't read the SD card"); usually it's simpler to put the card back and use scp (9.3).

### 9.5 Folder layout and file names

<a id="9-data-reference"></a>

On the stick the data is in `<stick>/trellis-data/<camera_id>/`; on the SD card in `~/trellis-data/`. The layout is the same:

```
<data folder>/
  YYYY-MM-DD/                               one folder per day (camera's LOCAL date)
    <camera_id>_YYYYMMDDTHHMMSSZ.jpg        photo (UTC time in the name)
    <camera_id>_YYYYMMDDTHHMMSSZ.json       sidecar: time, settings, metadata
    <camera_id>_YYYYMMDDTHHMMSSZ.dng        RAW, if saved for this photo
  .thumbs/YYYY-MM-DD/…                      small previews for the web page (not needed for analysis)
  _calibration/<session>/…                  measurement-calibration shots (section 10), if any
  captures.csv                              one row per saved photo
  skipped.csv                               one row per scheduled photo that was not saved
  events.csv                                anything that can cause a jump in the data
  setup_report.json                         written by the setup wizard
  TRELLIS_CAMERA.txt                        (stick only) which camera the stick belongs to
```

- **File names use UTC** (the `Z`): `trellis-01_20260501T070000Z.jpg` was taken at 07:00:00 UTC on 1 May 2026.
- **Day folders use the camera's local date.** A photo taken at 00:30 local time goes into the new day's folder even though its UTC name may have the previous date.
- Sidecars and CSVs contain both `timestamp_utc` and `timestamp_local` (with the UTC offset); daylight-saving changes show in the offset. For analysis, use these rather than your PC's clock.
- With noise reduction on, the time is the **middle** of the burst.
- If two photos would get the same name (only if the clock jumps back), the second gets `_2`.

### 9.6 Data dictionary

**Sidecar JSON** (one per photo, same name as the JPEG):

| Key | Meaning |
|---|---|
| `camera_id`, `file`, `hostname`, `software_version`, `resolution` | Which camera, file, software and size |
| `trigger` | `schedule`, `manual` (**Capture now**), or `calibration` (calibration shots, only in `_calibration/`) |
| `timestamp_utc`, `timestamp_local`, `timestamp_unix` | Capture time (UTC; local with offset; seconds since 1970) |
| `ntp_synced` | `true` if the clock was synced to internet time; `false`; `null` if unknown |
| `settings` | The complete camera settings at capture time (modes, values, flips, JPEG quality, `averaging`, `raw`, `auto_adjust`) |
| `metadata` | What the camera actually used and measured: `ExposureTime` (µs), `AnalogueGain`, `DigitalGain`, `ColourGains` [red, blue], `Lux`, `ColourTemperature` (K), `LensPosition` (dioptres), `SensorTemperature` (°C), `FocusFoM` (sharpness score), `MeanBrightness` (0–255), `Histogram` (64 bins, % of pixels), `ClippedHighPct`, `ClippedLowPct`, `FrameWallTime`, and more |
| `metadata.AveragedFrames` | Frames averaged into this photo (1 = off) |
| `metadata.AveragingSpanS` | Seconds from the first to the last frame of the burst |
| `metadata.AveragingEvSpreadPct` | How much exposure differed between the frames (> ~1 % means auto exposure was hunting) |
| `metadata.AveragingWithAutoExposure` | `true` if averaging ran with exposure on auto (not recommended) |
| `metadata.AveragingRequestedFrames` | Present if fewer frames were used than requested (e.g. capped on a small board) |
| `metadata.RawError` | Why a DNG was not saved (e.g. low space) |
| `raw_file` | Name of the `.dng` saved with this photo (first frame, not averaged), or `null` |
| `storage` | Where the photo was **written**: `usb` or `sd` |
| `volume` | `{label, uuid}` of the stick (or the SD card) it was written to |
| `migrated` | Only for photos moved from SD to USB: `{from, to, utc, volume_label, volume_uuid, size, sha256}` |
| `auto_adjust` | Auto-adjust record: `modes` (white balance/exposure/focus), `applied` (gains, exposure, lens actually used), `wb_lock` (how colour was locked, incl. whether a card was used), `reference_patch` (patch colour, `error_pct`, as-shot neutral, quality), `focus` (sharpness drop), `changes_after_this_frame` |
| `calib_step`, `calib_session`, `calib_index`, `calib_params` | Only on calibration shots |
| `mock`, `mock_raw` | Only in test mode without camera hardware |

**captures.csv** (one row per saved photo):

| Column | Meaning |
|---|---|
| `timestamp_utc`, `timestamp_local` | Capture time |
| `file` | Path relative to the data folder, e.g. `2026-05-01/trellis-01_20260501T070000Z.jpg` |
| `trigger` | `schedule` or `manual` |
| `exposure_time_us`, `analogue_gain` | Exposure used |
| `colour_gain_r`, `colour_gain_b` | White-balance gains used |
| `lens_position` | Focus (dioptres) |
| `lux`, `colour_temperature`, `sensor_temperature` | Camera estimates (sensor temperature blank if not reported) |
| `clipped_high_pct` | % of pixels clipped white |
| `storage`, `volume_label`, `volume_uuid` | Medium and volume the photo was written to |
| `migrated_utc` | When it was moved from SD to USB (empty if never) |
| `wb_mode`, `exposure_mode`, `focus_mode` | Auto-adjust modes at capture time |
| `patch_r`, `patch_g`, `patch_b`, `patch_error_pct` | Reference patch colour and its error from neutral (reference mode) |
| `asshot_neutral_r`, `asshot_neutral_b` | As-shot neutral, for re-doing white balance from RAW |
| `sharpness_drop_pct` | Sharpness drop vs the focus reference |
| `wb_referenced` | Whether the colour lock used a card |
| `auto_adjust_changes` | Parts changed after this frame (e.g. `white_balance;exposure`) |

A `captures.csv` started by an older software version keeps its original columns; newer columns are only added to new files.

**skipped.csv** (one row per scheduled photo that was not saved):

| Column | Meaning |
|---|---|
| `timestamp_utc`, `timestamp_local` | When the slot was due |
| `reason` | e.g. `brightness 3.2 < 10`, `lux 0.80 < 5`, or `no_storage` (no stick and fallback "skip") |
| `brightness`, `lux` | Measured on the test frame |
| `exposure_time_us`, `analogue_gain` | Exposure of the test frame |

**events.csv** (columns `timestamp_utc`, `timestamp_local`, `event`, `details` as JSON):

| Event | Meaning |
|---|---|
| `service_start`, `service_stop` | Camera software started/stopped (restart, power cut, update) |
| `schedule_paused`, `schedule_resumed` | **Pause/Resume schedule** |
| `config_change`, `config_import` | Settings changed / imported (`details.changes` lists old → new) |
| `calibrate` | **Calibrate & lock** or **Lock only** (parts, values, whether the camera had settled) |
| `set_colour_lock` | **Set colour & lock** |
| `auto_adjust`, `auto_adjust_daily`, `auto_adjust_roi`, `auto_adjust_recalibrate` | Automatic changes, the daily run, a new reference patch, **Recalibrate now** |
| `auto_adjust_failed`, `auto_adjust_daily_failed` | An automatic step failed (reason in details) |
| `focus_drift` | Sharpness dropped: check the camera hasn't moved or fogged |
| `clock_set` | The page set the clock from a phone (old and new time) |
| `setup` | One per setup wizard step (step, result, values) |
| `usb_detected`, `usb_selected`, `usb_switched` | New stick plugged in / stick chosen (all candidates and their free space) / switched to another stick (from, to, reason) |
| `usb_ready`, `usb_lost`, `usb_unavailable`, `usb_removed` | Stick in use / lost / not available at start / removed |
| `usb_eject`, `usb_eject_failed`, `usb_io_error` | **Eject USB stick**, or a write error on the stick |
| `usb_migrate_start`, `usb_migrate_done`, `usb_migrate_partial`, `usb_migrate_failed` | Photos moved from the SD card to a stick (automatic or the button); `partial` = not all fit |
| `usb_nearly_full`, `usb_full`, `all_full`, `usb_full_resolved` | Storage alerts (once per episode) and their end |
| `capture_delayed` | A photo waited more than 1 s (e.g. for a move in progress) |
| `calibration_session_start`, `calibration_session` | Measurement-calibration session started / finished |

Gaps that are **not** in these files: outside the active hours, no power, the reserve reached (shown as an error), and slots more than 60 s late after a clock jump.

**Render report CSV** (`trellis_render --report FILE`): one row per photo found: `index` (position in the video), `file`, `timestamp_utc`, `timestamp_local`, `ts_source` (`sidecar`, `filename` or `mtime`), `status` (`kept` or `dropped:date|hours|every|dark|unreadable`), `luma`, `mean_b/g/r`, `gain_b/g/r` (deflicker gains), `luma_corrected`, `dx`, `dy`, `angle_deg` (stabilisation shift), `ecc` (alignment score, 1 = perfect), `align` (`reference`, `key`, `rekey`, `failed`, `off`). Large `dx`/`dy` or `failed` point to a bumped camera.

**Plant analysis CSVs** ([11.4](#114-plant-analysis-with-sam-31)): `plants.csv` has one row per plant per frame (`plant_id`, `cell`, `genotype`, `treatment`, `area_px`, `area_mm2`, bounding box, centroid, mean colour, `exg_mean`, perimeter, solidity, `score`, `flags`); `summary.csv` has one row per plant per day (`area_px_median`, `area_mm2_median`, `area_mm2_max`, `rgr_per_day`, `emergence_utc`, …).

### 9.7 Folder layout on the PC

Keep one folder per camera per experiment, all under one **library** folder. The dashboard and the analysis tools expect this:

```
D:\plantcam\                         ← library
  exp-07_trellis-01\                 ← dataset = a copy of the camera's data folder
    2026-05-01\ …                    day folders (photos, sidecars, DNGs)
    captures.csv  skipped.csv  events.csv
    config.yaml                      copied from the camera (9.3)
    tray.yaml                        your tray layout (6.2)
    NOTES.txt                        your notes: plants, treatment, incidents
    _calibration\<session>\          calibration session + profile (section 10)
    _analysis\segment\               plant analysis results (created by trellis_segment)
    renders\                         videos made by the dashboard
  exp-07_trellis-02\ …
```

Keep the original photos unchanged and read-only. Put videos, crops and analysis next to them, never over them.

---

## 10. Measurement calibration

"Calibrate & lock" makes frames **consistent**. **Measurement calibration** turns pixels into **millimetres** and comparable **colour**: scale (mm per pixel), lens distortion, a colour chart, a flat field and, optionally, a reference patch. The camera only takes tagged calibration photos; the desktop computes the profile. The background and the manual method (ImageJ, scale bars) are in [CALIBRATION.md](CALIBRATION.md).

**When you need it:** when you report sizes in mm², compare cameras, or measure colour. **Do it once per installation** (per camera, height and focus), after the setup wizard and before the experiment starts.

> **The profile is invalidated when the camera is moved or refocused.** If anything changes the geometry (a bump, a new height, **Calibrate & lock** with focus, a changed lens position or flip), take a new calibration session. The desktop tool checks `events.csv` and reports the profile as `valid`, `warn` or `invalid`.

### 10.1 The calibration wizard on the phone

![Measurement calibration wizard](user_guide/img/calibrate.png)

Tap **Status → Measurement calibration**, or open **`http://10.42.0.1/calibrate`**. (This page is new: if your camera doesn't have the button, update the software, [13.3](#133-updating-the-software).) You need: the printed scale bar (`docs/calibration/scale_bars_120mm_A4.svg`), the printed checkerboard (`docs/calibration/checkerboard_9x6_25mm_A4.svg`, glued flat on rigid board), and optionally a colour chart, a matte white or grey sheet that covers the tray, and the lens cap or a black cloth. Print both targets at **100 % / Actual size** and measure them with a steel ruler ([docs/calibration/TARGETS.md](calibration/TARGETS.md)). Turn RAW on (the page offers **Turn RAW on**).

Optionally enter a **Note for this session** (e.g. "tray A, after remount"), then **Start new session**. Every step can be skipped (**Skip step**).

| Step | What to do |
|---|---|
| **1. Scale (mm per pixel)** | Enter the **Measured bar length (mm)**. Lay the bar flat on the tray, facing up, at **canopy height** (on a block as high as the leaves), near the centre. **Take scale shot.** For parallax correction take a second one at **Soil level** (**Bar position**, **Height of the bar above the soil (mm)**). |
| **2. Lens distortion (checkerboard)** | Enter the **Measured square size (mm)** (10 squares must measure 250 mm). Hold the board at plant distance; take **10–20 shots**, covering every zone of the frame including the corners, tilted up to 30–45°. All 9 × 6 inner corners must be visible and sharp. The **Zone checklist** shows which zones are covered. |
| **3. Colour chart** | Place the chart at plant height, lit like the plants, tilted 10–20° so lamp reflections miss the lens. Choose the **Chart**. **Take chart shot.** The white patch must not clip. |
| **4. Flat field (vignetting + uneven light)** | Cover the tray with a uniform matte white or light-grey sheet; take 2–3 **sheet shots**, shifting it a little each time. Optional: **Take dark frame** with the lens covered. |
| **5. Reference patch (optional)** | If a permanent grey card or PTFE tab stays in view ([10.4](#104-permanent-grey-card-or-ptfe-reference-advanced)): **Get snapshot**, drag a box over the patch, **Take reference shot**, and optionally **Use as auto-adjust reference**. |
| **6. Summary** | **Finish session**, then download the session ZIP. |

Calibration photos go to a separate `_calibration/<session>/` folder. They never appear in the gallery, the day ZIPs, the timelapse or the analysis.

> **Under red/blue LED grow lights** a colour-chart correction is only exact for colours like the chart's. Calibrate under the experiment's light; broad-spectrum white light is best for colour work.

### 10.2 Computing the profile on the desktop

1. Copy the session to the PC, so you get `<dataset>\_calibration\<session>\` next to the day folders and `events.csv` (unzip the session ZIP there, or copy the whole data folder from the stick).
2. From the `desktop` folder ([11.1](#111-one-time-setup)):

   ```powershell
   & $py -m trellis_calib "D:\plantcam\exp-07_trellis-01\_calibration\<session>"
   ```

3. Open the `report.html` it writes in the session folder. Check every step's result and the validity.

The review dashboard ([11.3](#113-the-review-dashboard)) also has a calibration page at `http://127.0.0.1:8090/calib/`, where you can look through the shots, click scale points and exclude bad shots.

The profile is `calibration_profile.json` (+ `.npz`) in the session folder. Useful options: `--square-mm` / `--bar-mm` (override the measured sizes), `--status` (list sessions and whether each profile is still valid), `--no-report`. `& $py -m trellis_calib --help` lists them all.

### 10.3 Using the profile

- **Timelapse:** `trellis_render` takes `--calibration auto` (the newest profile in the dataset's `_calibration` folder) or a path, plus `--undistort`, `--colour-correct` and `--flat-field` ([11.2](#112-rendering-a-4k-timelapse)).
- **Plant areas in mm²:** see [11.4](#114-plant-analysis-with-sam-31). Without a profile or scale, areas are in pixels.

### 10.4 Permanent grey card or PTFE reference (advanced)

**Most experiments don't need this.** Use it only if you **measure colour** under **mixed or changing light** (daylight plus LEDs, dimming), or want per-frame colour correction later from RAW. It goes with the **reference** white-balance mode ([6.6](#66-grey-card-or-not)).

- **What:** a spectrally flat reference in **every** photo: a commercial 18 % grey card, or a printed tab wrapped in 8+ layers of **white PTFE thread-seal tape** (a few euros). **Printed or painted grey is not neutral** under grow lights; don't use it.
- **Holder:** a printed matte-black holder with ArUco markers, so the camera finds the patch automatically: **clip** (tray rim), **stake** (spare cell) or **stand** (height-adjustable, keeps it at canopy height). Files and print notes: [hardware/grey_card_holder/README.md](../hardware/grey_card_holder/README.md); marker stickers: `docs/calibration/grey_reference/markers.pdf` (print at 100 %).
- **Placement:** at canopy height, in a corner of the frame, lit like the plants, clear of leaves and lamp reflections. Raise it as the plants grow.
- **Set up:** **Settings → Automatic adjustment → White balance (colour): reference**, then **Set reference patch** (or step 5 of the calibration wizard).
- **Care:** wipe weekly; re-wrap the PTFE tab at the start of every experiment.

![Grey card holder variants](../hardware/grey_card_holder/preview.png)

*Clip, stake and stand holders. Full guide: [docs/calibration/grey_reference/README.md](calibration/grey_reference/README.md).*

---

## 11. On the desktop: videos, dashboard, plant analysis

<a id="8-making-timelapses-on-the-desktop"></a>

### 11.1 One-time setup

The desktop tools run on Windows (and Linux/macOS) with Python. The one-time install (Python, the `.venv` folder, `desktop\requirements.txt`) is in [BUILD.md, "Render the timelapse on Windows"](BUILD.md#8-render-the-timelapse-on-windows). `ffmpeg` comes with the `imageio-ffmpeg` package.

Run all commands in PowerShell **from the project's `desktop` folder**. Set this once per window:

```powershell
cd "C:\Users\<you>\Documents\trellis plant cam\desktop"
$py = "..\.venv\Scripts\python.exe"
```

The input is always a **dataset folder** (the one with the `YYYY-MM-DD` day folders).

### 11.2 Rendering a 4K timelapse

By default `trellis_render` makes a **3840 × 2160 (4K), H.264, 30 fps** video. It **stabilises** small camera movements, **deflickers** (`smooth`) and **drops dark frames** (mean brightness below 10).

| Goal | Command |
|---|---|
| See what would be included | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 --dry-run` |
| Default 4K timelapse | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07.mp4` |
| Scheduled photos only (no test shots) | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07.mp4 --triggers schedule` |
| Daytime only | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_day.mp4 --hours 07:00-21:00` |
| One week | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o week2.mp4 --start 2026-05-08 --end 2026-05-14` |
| Constant brightness + report | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_flat.mp4 --deflicker flat --report exp07_frames.csv` |
| Crop to one plant | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o plant3.mp4 --crop 1200,400,1920,1080` |
| Date and time burned in | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_ts.mp4 --overlay` |
| Shorter video | add `--every 3` (every 3rd frame) or a higher `--fps` |
| Smaller file / Full HD | add `--codec h265` / `--size 1920x1080` |
| HQ Camera (4:3), full frame | add `--size 2880x2160` |
| With the calibration profile | `& $py -m trellis_render D:\plantcam\exp-07_trellis-01 -o exp07_cal.mp4 --calibration auto --undistort --colour-correct --flat-field` |

Notes:

- `--crop x,y,w,h` is in full-resolution pixels from the top-left, applied after stabilisation.
- `--hours`, `--start` and `--end` use the camera's local time from the sidecars.
- `--interpolate N` invents in-between frames for smooth slow motion. **Not for measurements.**
- Video length = frames ÷ fps. 30 days at 10 min = 4320 frames = 144 s at 30 fps. `--dry-run` prints the frame count and length.
- `& $py -m trellis_render --help` lists every option (also `--min-brightness`, `--deflicker-window`, `--no-stabilize`, `--crf`, `--save-frames`, `--workers`).
- The renderer skips the `_analysis/` (plant-analysis masks and overlays) and `_calibration/` (calibration-wizard shots) folders, hidden folders and `.dng` files, so they never end up in a timelapse.
- **Calibration options:** `--calibration auto|PROFILE` (a `calibration_profile.json`, its session folder, or `auto` = the newest profile in `<dataset>\_calibration\`), `--undistort`, `--colour-correct` (alias `--color-correct`) and `--flat-field`; the last three need `--calibration`. There is no `--wb-from-sidecar` option (not implemented); to re-balance RAW files, use a RAW processor with the DNG's `AsShotNeutral` ([CALIBRATION.md §4.6](CALIBRATION.md#46-automatic-adjustment-modes)).

**Measure from the original photos, never from the video:** the video is rescaled, colour-adjusted and compressed. Use `--report` to document the processing for your methods section.

### 11.3 The review dashboard

<a id="85-the-dashboard"></a>

`trellis_dashboard` is a local web page for reviewing datasets, starting renders and looking at plant results. It runs on your PC only and never connects to the camera.

```powershell
& $py -m trellis_dashboard D:\plantcam
```

It opens `http://127.0.0.1:8090/`. Press Ctrl+C in PowerShell to stop it. Options: `--port` (default 8090), `--no-browser`, `--no-warm` (don't pre-make thumbnails). Keep the default `--host 127.0.0.1`: anything else shows your data, without a password, to the whole network.

A folder counts as a dataset if it has `captures.csv` or day folders with photos. Each dataset has these tabs:

| Tab | What it does |
|---|---|
| **Review** | Step through frames with charts of the camera metadata over time (brightness, exposure, gain, colour, lux, temperature, focus), gaps, and each sidecar. Also where you set a scale (`scale.json`) by clicking a known length. |
| **Compare** | Two frames side by side, or swipe/blend/difference |
| **Videos** | Videos in the dataset's `renders\` folder |
| **Render** | A form for the `trellis_render` options; output goes to `renders\<name>.mp4` with a report CSV |
| **Notes** | Notes and tags on frames, saved in `annotations.json`; **Export CSV** |
| **Plants** | Results of the plant analysis (11.4): plants per tray cell, area over time, masks over the photos |

**Calibration page:** `http://127.0.0.1:8090/calib/` lists every dataset's calibration sessions with their validity, shots, report and profile, and lets you click scale points or chart corners, exclude shots and recompute ([10.2](#102-computing-the-profile-on-the-desktop)). The **Render** tab does not offer the calibration options yet; run `trellis_render` from the command line for `--undistort`, `--colour-correct` or `--flat-field`.

**Routes** (for scripts; all local): pages `/` and `/calib/`; library and frames `/api/library`, `/api/ds/<id>`, `/api/ds/<id>/frames`, `.../frame/<i>`, `.../thumb/<i>`, `.../image/<i>`, `.../file`; `.../videos`, `.../video/<name>`, `.../events`; `.../scale` (GET/PUT/DELETE); `.../annotations` (+ `.../annotations.csv`); plants `.../plants`, `.../plants/mask/<i>`, POST `.../segment`; jobs POST `.../render`, `/api/job`, POST `/api/job/cancel`; calibration `/api/calib/library`, `.../calibration[/<sid>[/shot/<name>|/report|/profile|/manual|/compute]]`.

The dashboard adds a `.dashboard_cache\` folder (thumbnails) to each dataset; you can delete it at any time. It never changes your photos.

### 11.4 Plant analysis with SAM 3.1

`trellis_segment` finds each plant in every photo, follows it over time, matches it to a tray cell (and so to a genotype and treatment from `tray.yaml`, [6.2](#62-tray-layout-file)) and measures it. It has two backends:

| Backend | How | Needs |
|---|---|---|
| `color` (default, fallback) | Fast green-pixel threshold (ExG or HSV) | The normal `.venv` |
| `sam3` | Meta's **SAM 3 / SAM 3.1** text-prompted segmentation ("seedling", "plant") — better with touching plants and soil algae | A separate `.venv-sam`, an NVIDIA GPU (CPU works, slowly), and the licence-gated model weights |

**One-time setup for SAM** (Windows, from the project folder; needs Python 3.12 via pyenv):

```powershell
pyenv install 3.12.9
& "$env:USERPROFILE\.pyenv\pyenv-win\versions\3.12.9\python.exe" -m venv .venv-sam
.venv-sam\Scripts\python -m pip install torch==2.10.0 torchvision --index-url https://download.pytorch.org/whl/cu128
.venv-sam\Scripts\python -m pip install -r desktop\requirements-sam.txt
```

**The weights are licence-gated.** You must do this yourself, with your own account:

1. Create a free Hugging Face account, open <https://huggingface.co/facebook/sam3.1> (and <https://huggingface.co/facebook/sam3>), read the licence and accept it.
2. Log in on the PC (paste a read token from your Hugging Face settings when asked):

   ```powershell
   .venv-sam\Scripts\hf auth login
   ```

Never share your token or put it in project files. If the weights aren't accessible, the tool tells you why (not accepted, not logged in). The first run downloads the checkpoint (~3.4 GB); try it on 3 frames first by adding `--limit 3`. Full details, speed and accuracy notes: [desktop/trellis_segment/README.md](../desktop/trellis_segment/README.md).

**Running it** (from the `desktop` folder; results go to `<dataset>\_analysis\segment\`; it can be stopped and resumed):

```powershell
$sam = "..\.venv-sam\Scripts\python.exe"
& $sam -m trellis_segment D:\plantcam\exp-07_trellis-01 --backend sam3 --triggers schedule --overlays 50
& $py  -m trellis_segment D:\plantcam\exp-07_trellis-01 --triggers schedule          # colour backend
```

| Output | What |
|---|---|
| `plants.csv` | One row per plant per frame: cell, plant ID, genotype, treatment, area (px and mm²), colour, shape, flags, and `resolution_flag` (ok / blocky / count_only / too_small: is the plant big enough in pixels to measure?) |
| `summary.csv` | One row per plant per day: median area, maximum, relative growth rate, emergence time |
| `tracks.json`, `masks\`, `frames\` | Plant registry, per-frame masks and results |
| `overlays\`, `overlays.mp4` | QC images every N frames (`--overlays N`, `--video`) |

Useful options: `--dry-run`, `--limit N` (process N frames now, the rest later), `--start`/`--end`/`--hours`/`--every`, `--layout FILE`, `--force` (start over), `--prompts "seedling,plant"`. **Areas are in mm²** only if a scale is known (a calibration profile, or `scale.json` from the dashboard); otherwise they're in pixels. If neither exists but you entered the camera height in the setup wizard (and the lens for the HQ), the scale is worked out from that. Check the overlays before you trust the numbers. Open the **Plants** tab in the dashboard to browse the results.

**Camera height and small seedlings.** The tool adapts to how high the camera hangs (0.35–2 m), using the scale:

- It analyses only the tray (the outline you drew in the setup wizard, or the corners in `tray.yaml`, or the tray it finds), not the whole room. `--crop off` turns this off.
- With SAM, it splits the tray into tiles when a 1 cm seedling would otherwise be too small for the model (`--tile auto`, now the default; `--tile off` for one pass).
- Specks smaller than `--min-area-mm2` (default 2.5 mm² for the colour backend, 2 mm² for SAM) are ignored. `--gate-mm` sets how far a plant may move between photos and keep its ID (default 40 % of a cell, or 11 mm). `--min-area PX` and `--gate PX` still work in pixels.
- With a valid calibration profile, the lens distortion is removed first (`--undistort auto`, the default; `on` / `off`).
- If a 1 cm seedling has fewer than ~20 px, the run, the log and the **Plants** tab warn that seedlings below a certain size can't be measured reliably at this height, and suggest an HQ lens or a lower mount. See [MOUNTING_DISTANCE.md](research/MOUNTING_DISTANCE.md) for what each camera and lens gives at each height.

### 11.5 The calibration profile on the desktop

See [10.2](#102-computing-the-profile-on-the-desktop) and [10.3](#103-using-the-profile). `& $py -m trellis_calib D:\plantcam\exp-07_trellis-01 --status` shows which profile belongs to the dataset and whether it is still valid for the whole run.

### 11.6 Measuring plant height

Seen from above, a taller plant is closer to the lens and looks bigger. A 5 cm plant reads about **+36 % too large in area at 35 cm** (Camera Module 3 Wide), **+10.8 % at 1 m** and **+5.1 % at 2 m** (HQ camera). Plant height is also worth recording for its own sake. It costs nothing to measure:

1. **Twice a week**, stand a ruler upright at the soil line beside the plants (in the same row). Hold your phone level at mid-plant height, square to the row, and take a photo. Do one photo per row.
2. Copy the photos into `<dataset>\_sideview\<YYYY-MM-DD>\`. The photos are never changed.
3. In the dashboard, click **Heights** (top bar). Choose the dataset and a photo, then click two ruler marks a known distance apart, the soil at the ruler, and the top of each plant, choosing each plant's ID or tray cell. Click **Save heights**. If you measured by hand, type the values in, or import a CSV with the columns `date, plant_id (or cell), height_mm[, note]`.
4. Set **Lens to soil D (mm)** under *Correction settings*, for example 350, 1000 or 2000. You can skip this if your calibration profile was made with the scale bar at two heights ([10](#10-measurement-calibration)). Then click **Apply to plant areas**.

`plants.csv` then gains `height_mm`, `height_source` (measured / interpolated / extrapolated / group_median), `area_mm2_corrected` and `area_correction_factor`. `area_mm2` itself is kept unchanged. Between photos, heights are interpolated and never go down. Plants that were never measured get the median of their cell, then their genotype, then the tray. The Plants tab has a **height-corrected area** switch and a **height** view. Expect about ±2–5 mm of height error with the ruler beside the plants. That is about ±3 % in area at 35 cm and ±1 % at 1 m. Details, command-line use (`python -m trellis_segment heights ...`) and the full error budget are in [desktop/trellis_segment/README.md](../desktop/trellis_segment/README.md#height-correction-side-view-photos).

---

## 12. Ending an experiment and good research practice

<a id="6-running-an-experiment"></a>

### 12.1 Ending

1. Take a final **Capture now** if useful, then tap **Pause schedule**.
2. **Eject** the stick and copy it to the PC ([9.1](#91-usb-stick--pc)); copy any SD-card photos and `config.yaml` too (9.3).
3. **Verify the copy:** the number of `.jpg` files matches the Gallery counts and the rows in `captures.csv` (on every medium used).
4. **Archive:** keep the originals unchanged and read-only, add `NOTES.txt` and your lab log, and store a second copy (e.g. a network drive).
5. Only then wipe the stick (reformat, [7.5](#75-swapping-the-usb-stick-safely)) and clear the SD card for the next run.
6. Shut the camera down properly if you store it ([9.4](#94-taking-out-the-microsd-card)).

### 12.2 Starting the next experiment

Keep each experiment in its own folder: the desktop tools take **every** photo in a dataset folder. With a USB stick, simply use a **fresh (or freshly formatted) stick** per experiment. Then re-run the **setup wizard** (the scene, lights and height are probably different), and take a new measurement calibration if you need one.

To clear old data from the SD card (after **two verified copies**), over SSH:

```bash
sudo systemctl stop trellis-cam
mkdir -p ~/archive
mv ~/trellis-data ~/archive/exp-07
sudo systemctl start trellis-cam
```

This keeps the old data on the card as an extra copy until you need the space. To delete it instead, replace the `mv` line with `rm -rf ~/trellis-data` (it can't be undone: check the path before you press Enter).

### 12.3 Good research practice

- **Lock settings before collecting data** (setup wizard), and don't re-lock mid-run unless something went wrong.
- **Log every change**: the camera logs *what* changed in `events.csv`; you log *why* in the lab log (a bump, a lights failure, watering, maintenance).
- **Calibrate per installation**: a new height, camera, lens or focus needs a new measurement calibration ([10](#10-measurement-calibration)).
- **Keep RAW** if storage allows: it lets you redo white balance and exposure later without loss.
- **Keep the light constant** (timer-controlled grow lights). Daylight changes colour and brightness through the day.
- **Exclude test shots** in analysis: use `--triggers schedule` (they're marked `manual` in the sidecars and CSV).
- **Analyse the original photos**, not videos.
- **Report** camera model, height, px/mm, interval, settings (from `config.yaml`) and software version in your methods.

---

## 13. Maintenance

<a id="10-maintenance"></a>

### 13.1 Routine checks and cleaning

| When | What |
|---|---|
| Every few days | The routine check ([7.3](#73-routine-check-every-few-days)) |
| Weekly | Wipe the grey card or reference (if used): dry, then lightly damp microfibre with distilled water |
| **Monthly** | **Inspect the mount:** GoPro thumb screw tight, no sag or creep, tether in place, case not cracked, label still stuck. Tighten the GoPro screw **finger-tight plus about ¼ turn** — no tools, don't force it. Check the lens for dust and condensation. |
| Between experiments | Clean the lens (blower, then microfibre, no solvents); re-check focus afterwards. Re-wrap the PTFE tab. Replace or reformat the stick. |

> **Mount tightening:** finger-tight + ¼ turn applies to the main case's back GoPro mount. On the HQ-camera case, tighten the thumb screw **firmly** and re-check it monthly, or print it with the `quarter20` mount. Details: [hardware/case/README.md](../hardware/case/README.md), *Mount tightening*.

### 13.2 microSD card and USB stick

- **microSD:** use a high-endurance card. Replace it after repeated save errors, a failed start or corrupted files; as a precaution after about a year of continuous use. A replacement must be prepared with the software ([BUILD.md](BUILD.md), sections 4–5).
- **USB stick:** use one stick per experiment and keep it as the raw-data archive until it's copied twice. Replace a stick that showed `usb_io_error` events or a "read-only" state. exFAT is recommended ([7.5](#75-swapping-the-usb-stick-safely)).

### 13.3 Updating the software

Updates need internet, so the camera must be on the lab network (hotspot off) or on Ethernet. Updating restarts the camera software (a few seconds without capture); settings and photos are kept. **Update between experiments** if you can; otherwise note the time.

1. Connect over SSH ([4.5](#45-from-a-laptop-and-ssh)) and note the hotspot name: `sudo /opt/trellis-cam/hotspot.sh status`
2. Switch the hotspot off (this drops your connection): `sudo /opt/trellis-cam/hotspot.sh down`
3. Reconnect with `ssh <username>@<hostname>.local` on the lab network, then **re-run the installer** with the same options as the first installation (add `--no-usb-storage` or `--no-ble` if you used them):

   ```bash
   cd ~/trellis-plant-cam
   git pull
   sudo bash device/install.sh
   ```

   The installer never overwrites `~/trellis/config.yaml` or the Bluetooth PIN.
4. Turn the hotspot back on, with its name if it isn't the default: `sudo /opt/trellis-cam/hotspot.sh up` or `sudo /opt/trellis-cam/hotspot.sh up <name>`
5. Join the hotspot, check **Status → Version**, and that photos are being taken.

Changing the hotspot password or the Bluetooth PIN is a maintainer task ([BUILD.md](BUILD.md), "Turn on the hotspot" and "Bluetooth hotspot toggle"). Update the lab password store afterwards.

### 13.4 Backing up the settings

```powershell
scp <username>@10.42.0.1:trellis/config.yaml D:\plantcam\exp-07_trellis-01\
```

Or **Settings → Export settings**. To restore over SSH: copy the file back to `~/trellis/config.yaml` and run `sudo systemctl restart trellis-cam`.

### 13.5 Labels

`hardware/label/make_labels.py` prints the labels for each camera. For the bio case that is two pieces: a **58 × 15 mm strip** for the lid top (camera ID, Wi-Fi name, "Password: see lab password store" and a QR code to `http://10.42.0.1/`), stuck between the USB-A opening and the lens edge, and a **50 × 85 mm hang tag** (QR code, setup-wizard hint, Bluetooth name, power, safe shutdown, write-in lines). It **never** prints the password or PIN (it refuses secret-looking columns). From the project folder on the PC:

```powershell
.venv\Scripts\python hardware\label\make_labels.py my_cams.csv -o labels_out --layout bio
```

`my_cams.csv` needs at least a `camera_id` column; see [hardware/label/README.md](../hardware/label/README.md) for the other columns, label sizes, materials for humid rooms and where to stick it.

### 13.6 The case

The case variants (standard and Wide camera, short or folded 200 mm cable, the Trellis logo on the lid top or side wall, a USB-stick opening, back or bottom GoPro mount, and a bio-inspired style option) are described in [hardware/case/README.md](../hardware/case/README.md). Assembly is shown in the [assembly video](assembly_video/README.md).


![Assembly video contact sheet](assembly_video/contact_sheet.png)

*Frames from the assembly video ([docs/assembly_video/](assembly_video/README.md)).*

---

## 14. Troubleshooting summary

The full, symptom-first guide is [TROUBLESHOOTING.md](TROUBLESHOOTING.md). The most common problems:

| Symptom | First thing to try |
|---|---|
| No Trellis Wi-Fi | Wait 1–2 minutes after power-on. Switch the hotspot on over Bluetooth ([4.4](#44-turning-the-hotspot-on-with-bluetooth)), or power-cycle the camera. Stand closer. |
| Page won't open | Type `http://10.42.0.1` (not https). Turn off mobile data, VPN and Private DNS. Check you're still on the Trellis Wi-Fi. |
| Photos missing | **PAUSED** → **Resume schedule**. "(outside window)" → active hours. **Skipped (dark)** rising with lights on → dark-skip thresholds ([7.6](#76-what-dark-skip-does)). |
| "USB stick missing, saving to SD" | Insert a stick (any stick; exFAT recommended). If it's in: **Mount USB stick**; `diagnose.sh` says why a stick isn't used. |
| "USB stick full" (red banner) | Plug in another stick or swap it; waiting SD photos move to it by themselves. |
| Stick "mounted but not used" / read-only | The stick is full, has errors or the wrong file system. Eject, check it on a PC, reformat or replace. |
| Wrong time | Open the page from a phone with the right time; note the affected period. |
| Blurry photos | **Focus check**; re-lock focus; clean the lens; check for fog and for `focus_drift` events. |
| Colours or brightness jump | Look at `events.csv` for `calibrate` / `auto_adjust` entries; check the modes ([8.2](#82-automatic-adjustment)). |
| Disk full | Swap the stick, or copy data off and clear the card. Capture stops at the reserve; nothing is deleted. |

### 14.1 The health check and the support bundle

For anything else, run the health check over SSH. It never stops the camera or changes settings (it only writes one test file to the USB stick and deletes it again) and prints a PASS / WARN / FAIL summary of the system, camera, service, data, USB stick storage, time, network, Bluetooth and installation:

```bash
sudo bash /opt/trellis-cam/diagnose.sh
```

Options: `--quick` (skip slow checks), `--no-logs` (leave logs out of the bundle), `--out DIR` (write the bundle elsewhere).

It also writes a **support bundle**, `trellis-diag-<hostname>-<UTC timestamp>.tar.gz`, in your home folder on the camera. Passwords, Wi-Fi keys and the Bluetooth PIN are removed from it. To share it:

1. Copy it to your laptop (in PowerShell, on the hotspot):

   ```powershell
   scp "<username>@10.42.0.1:trellis-diag-*.tar.gz" .
   ```

2. Look through it before you send it (7-Zip or `tar -xzf` opens it).
3. Send it to the maintainer with a short description: what you saw, when, and what you already tried.

---

## 15. Glossary and FAQ

<a id="12-glossary"></a>

### 15.1 Glossary

| Term | Meaning |
|---|---|
| **Averaging (noise reduction)** | Combining N frames into one photo; noise falls by √N. |
| **Calibrate & lock** | Run auto exposure, white balance and focus once and keep the result as fixed settings. |
| **Captive page** | The "sign in to network" pop-up phones show after joining some Wi-Fi networks. Trellis uses it to open its page. |
| **Dark-skip** | Not saving scheduled photos taken while the lights are off. |
| **Deflicker** | Desktop correction that evens out brightness and colour jumps between video frames. |
| **Dioptres / lens position** | Focus distance as 1 ÷ distance in metres: 2.0 = 50 cm, 0 = infinity. |
| **DNG / RAW** | The sensor's unprocessed data. Lets you redo white balance and exposure later. |
| **events.csv** | The camera's log of anything that can cause a jump in the data. |
| **exFAT** | The file system of the USB stick; readable on Windows and macOS without extra software. |
| **Exposure / gain** | How long the sensor collects light (µs) / how much the signal is amplified. |
| **Flat field** | A photo of a uniform sheet, used to correct darker corners and uneven light. |
| **Hotspot** | The camera's own Wi-Fi network. |
| **Lux** | Light level. The camera's lux value is an estimate, good for telling light from dark. |
| **Mock** | Test mode without camera hardware. |
| **NTP / RTC** | Internet time sync / a battery-backed clock that keeps time during power cuts. |
| **PTFE tape** | White thread-seal tape; a cheap, spectrally neutral white reference. |
| **px/mm** | Pixels per millimetre on the tray: the image's resolution on the plants. |
| **SAM 3.1** | Meta's "Segment Anything" model, used on the desktop to find plants. |
| **Sidecar** | The `.json` file next to each photo with its time and settings. |
| **SSH / scp** | Remote command line / file copying to the camera from a computer. |
| **UTC** | Time-zone-independent time. File names use UTC (the `Z`). |
| **White balance** | The red/blue gains that make grey look grey under a given light. |

### 15.2 FAQ

<a id="11-faq"></a>

**Does the camera need my phone to keep running?** No. Once the experiment is started it captures on its own, with or without the hotspot.

**Why isn't the analysis done on the camera?** The Pi only captures. Segmenting plants (SAM 3.1), calibrating lenses and rendering 4K video need far more computing power (a GPU) than the Pi has, and doing it on the camera could delay or disturb photos. Keeping the camera simple also keeps the raw data untouched: every analysis can be redone later, with better tools.

**Why did a photo go to the SD card when I use a USB stick?** No stick was usable at that moment (missing, ejected, read-only or full). The photo has an **SD** badge in the Gallery; it moves to a stick by itself once one has room (or tap **Move N photos from SD to USB**).

**Does the stick need a special name or format?** No. Any USB stick works; exFAT is recommended, formatting is optional. Existing files on it are left alone.

**Can I pull the USB stick without ejecting?** Don't. Always tap **Eject USB stick** and wait for **Safe to remove**.

**What happens after a power cut?** The camera restarts and resumes by itself. Without an RTC battery, open the page from a phone so the clock gets corrected ([7.7](#77-power-cuts)).

**Why are there gaps in my photos?** Dark-skip (`skipped.csv`), active hours, a pause, a power cut or restart (`events.csv`), a full disk, or no stick with fallback "skip" (`no_storage` in `skipped.csv`).

**Does "Capture now" respect dark-skip and active hours?** No. Manual photos are always saved and marked `manual`.

**Can I change the interval during an experiment?** Yes; it takes effect immediately and is logged.

**Do I need a grey card?** Usually not: **Set colour & lock** once, keep RAW, and you can correct colour later. See [6.6](#66-grey-card-or-not).

**Can I delete photos or shut the camera down from the web page?** No. Shut down with the power button through the pin hole, or over SSH ([9.4](#94-taking-out-the-microsd-card)). Delete data over SSH ([12.2](#122-starting-the-next-experiment)).

**Can two people connect at once?** Yes, one or two phones is fine. Live view on several phones is slower.

**Where are the hotspot password and the Bluetooth PIN?** In the lab password store. Never on the camera, the label or the quick start card.

---

### Building the PDF

The printable guide `docs/user_guide/Trellis_Cam_User_Guide.pdf` is built from this file. From the project folder on Windows:

```powershell
python docs\user_guide\md2html.py docs\USER_MANUAL.md docs\user_guide\Trellis_Cam_User_Guide.pdf
```

It uses headless Microsoft Edge. The phone screenshots in `docs/user_guide/img/` were taken from the camera software in test mode (`python -m trellis_cam --mock`) at 390 × 844.
