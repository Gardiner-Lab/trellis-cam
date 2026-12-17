# Trellis Cam: build and setup guide

This guide covers building one Trellis camera from parts, setting it up in the field with a phone, and turning the photos into a timelapse on a Windows PC. Each section is a list of numbered steps. Warnings marked **⚠** are the mistakes people make most often. Items marked **(unverified)** couldn't be confirmed and should be checked on your first unit.

You don't need to be a programmer. You will type a few commands, and each one is given in full.

Related documents:

| For | See |
|---|---|
| Day-to-day use of a finished camera (phone UI, experiments, getting data off) | [USER_MANUAL.md](USER_MANUAL.md) |
| Scale, colour, lens and dark-skip calibration for quantitative work | [CALIBRATION.md](CALIBRATION.md) |
| Fixing problems (in depth) | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| Parts list, prices, stock; ordering | [`hardware/BOM.md`](../hardware/BOM.md), [`hardware/ORDERING.md`](../hardware/ORDERING.md) |
| Pi 5 case: design, print and assembly details | [`hardware/case/README.md`](../hardware/case/README.md), [`hardware/case/PRINTING.md`](../hardware/case/PRINTING.md) |
| Printable illustrated assembly guide (insert map, step drawings, cheat sheet) | [`docs/assembly_guide/Trellis_Cam_Assembly_Guide.pdf`](assembly_guide/Trellis_Cam_Assembly_Guide.pdf) |
| Camera label (bio strip + hang tag) | [`hardware/label/README.md`](../hardware/label/README.md) |
| HQ Camera case variant (in progress) | [`hardware/case/hq/README.md`](../hardware/case/hq/README.md) |
| Pi Zero 2 W case (alternative build) | [`hardware/case/zero2w/README.md`](../hardware/case/zero2w/README.md) |
| Bluetooth hotspot toggle (protocol, configuration) | [`device/ble/README.md`](../device/ble/README.md) |

---

## 1. Overview and what you'll need

**How it works:** a **Raspberry Pi 5 (1 GB)** and a **Camera Module 3** (the prototype uses the **Wide**) sit in a 3D-printed case. The Pi takes a full-resolution photo (4608×2592) at a set interval. Each photo is saved, with a JSON metadata file (and, if you turn it on, a RAW `.dng`), to a **USB stick** in the lid, or to the microSD card when no stick is in. In the field the Pi broadcasts its own Wi-Fi hotspot, so you can set it up from a phone browser with the **setup wizard**, with no router, internet or app. Afterwards you copy the photos to a PC and render a stabilised, deflickered video there, review them in the dashboard and calibrate measurements.

- **Imaging a seedling tray?** Read section 11 (mounting). The prototype's CM3 Wide gives only ~1.9 px/mm at 1 m, so mount it **~30–40 cm above the tray** (~6 px/mm at 30 cm). A CM3 standard gives ~3.5 px/mm at 1 m (~6 px/mm at 55–60 cm). Section 10 is the **later upgrade to the HQ Camera + lens** for ~5–6 px/mm from 1 m. These heights are typical: any height from 0.35 to 2 m is supported, with the CM3 Wide (prototype) or the HQ (production); see [MOUNTING_DISTANCE.md](research/MOUNTING_DISTANCE.md) for the lens per height (8 / 12 / 16 mm for ~1 / 1.5 / 2 m) and for rigid mounting at 1–2 m.
- **Low-cost alternative: the [Trellis-CAM Lite](../lite/README.md)** (ESP32-CAM + OV2640, microSD, manual focus, ~€10 of electronics). It has its own firmware, case ([lite/case](../lite/case/README.md)) and setup steps; this guide covers the Pi 5. Pick by what you have: [lite/README.md](../lite/README.md) opens with a comparison.
- **The Pi Zero 2 W build** is still a documented alternative: case and assembly in [`hardware/case/zero2w/README.md`](../hardware/case/zero2w/README.md), parts in BOM section 7. This guide covers the Pi 5. For the Zero, follow the Zero case README for assembly and choose *Raspberry Pi Zero 2 W* in Imager. Software sections 5–9 apply to both.

### Parts: minimal build

Everything here is needed for the camera to work. Part numbers, prices and in-stock shops are in [`hardware/BOM.md`](../hardware/BOM.md), section 1.

| Part | Notes |
|---|---|
| Raspberry Pi 5, 1 GB | |
| Camera Module 3 **Wide** (prototype; 12 MP, autofocus, IR-cut, 102° × 67°) | The **standard** CM3 is a €10.92 cheaper alternative (narrower view, less distortion; it needs the `body_fold200` / `lid_fold200` classic case). Not NoIR unless you add IR lighting. The cable in the camera box doesn't fit the Pi 5. |
| Camera cable, official **Standard–Mini, 200 mm** (22-pin → 15-pin, SC1892) | **Folded** inside the case (3.2, 3.5). A 150 mm cable fits the same case. |
| Official **15 W USB-C** power supply (5.1 V 3 A) | Enough with a USB stick: a stick draws ~100–300 mA, below the Pi 5's 600 mA USB limit on this supply (BOM section 1c). Its plug (12 × 8.25 mm) fits the case's 13.5 × 8.5 mm side cutout. |
| High-endurance microSD, 128 GB | The OS, plus photos whenever no stick is in. |
| **USB stick, SanDisk Ultra Fit 256 GB** (low-profile) | Photo storage, needed for a 3-week run with RAW on every photo (~83–94 GB; BOM section 1c). Any stick works; no formatting or label needed. Technically optional: without one, photos go to the SD card. |
| Passive heatsink (≤ 10 mm tall) for the Pi 5 SoC | Needed: the Pi 5 idles ~65 °C uncooled and throttles at 85 °C, and this camera encodes JPEGs on the CPU. |
| Printed case, **bio style**: **`body_wide_fold200_usb_bio.stl` + `lid_wide_fold200_usb_bio.stl`** | Folded 200 mm cable, USB-A stick opening in the lid top, logo on the side, back GoPro mount. Section 2. |
| Case fixings | 4 × ruthex **M2 × 4** inserts + 4 × **M2 × 5** (camera); 4 × ruthex **M2.5 × 5.7** + 4 × **M2.5 × 6** (Pi); **3** × ruthex **M3 × 5.7** + **3** × **M3 × 8** button head (lid). Stainless A2. |
| M5 GoPro thumb screw (~20–25 mm) + nut | For the 2-prong GoPro mount on the case's back. |
| Labels | Bio strip (58 × 15 mm, lid top) + hang tag, printed with `hardware/label/make_labels.py --layout bio` (section 5.2). |

### Parts: optional

| Part | Why |
|---|---|
| **Raspberry Pi RTC battery** (official ML-2020, rechargeable) | Keeps the time through power cuts (3.6). Recommended for research timestamps. |
| Official Active Cooler | Instead of the heatsink, for hot sites (3.4). Needs the case re-exported with `cooling = "active"`. |
| Official 27 W USB-C PSU | Not needed for a USB stick. Only for power-hungry USB devices such as an SSD. |
| Ø15 × 1 mm acrylic/glass window + clear silicone | Protects the lens from spray. |
| Silica-gel sachet | Humid sites. |
| Colour card, printed scale bar and checkerboard (`docs/calibration/`) | Measurement calibration (section 6.1, CALIBRATION.md). |
| Grey card / PTFE tab + printed holder | Advanced, optional: permanent white-balance reference ([grey_reference/README.md](calibration/grey_reference/README.md)). |
| GoPro-style clamp/arm or 1/4"-20 adapter | Mounting (section 11). |
| **HQ Camera + lens** (later upgrade) | Replaces the CM3 for ~5–6 px/mm on a tray from ~1 m (section 10). Not in stock in the EU on 14-12-2026. |

The PiRTC/DS3231 board and a GPIO header are **not** needed on the Pi 5 (built-in RTC).

### Tools

- A 3D printer that can print PETG (or a printing service)
- A temperature-controlled soldering iron with heat-set insert tips (M2 / M2.5 / M3). No other soldering.
- PH0/PH1 screwdriver (M2, M2.5 pan heads) and a 2.0 mm hex key (M3 button heads)
- A hobby knife, to clean the vent slots and the lens bore
- A round former about 6 mm in diameter (a 6 mm drill shank, pencil or dowel) for folding the camera cable
- A small torch, to check the cable fold through the floor vents
- A Windows PC with a microSD card reader
- A phone with Wi-Fi and a web browser
- For the first install only: a Wi-Fi network with internet access that the Pi can join

---

## 2. Print the case

The design files are in [`hardware/case/`](../hardware/case/). The prototype print is the **bio-style** case for the CM3 Wide with the folded 200 mm cable and the USB stick opening:

- **`body_wide_fold200_usb_bio.stl`** + **`lid_wide_fold200_usb_bio.stl`**

Always print both parts from the same variant. `trellis_case.scad` (with `bio/`) is the editable OpenSCAD source; the other STL pairs (classic style, 38 mm stub cable, standard camera) are listed in [`hardware/case/README.md`](../hardware/case/README.md).

This pair has: the camera mounted **connector edge down** high on the front wall, a **Z-fold cage** for the 200 mm cable (case 11 mm deeper than the stub case), a **21 × 11 mm USB-A opening** in the lid top for a low-profile stick, the Trellis badge on the GPIO **side** wall, leaf-pattern vents, a **passive** heatsink envelope, the **back** 2-prong GoPro mount (`mount_hole_h = 13`, on a doubler pad with root ribs), a window pocket, a pin-hole power button and heat-set inserts everywhere. Outer size ≈ 53 × 68 × 94 mm (depth × width × height) plus ~24 mm for the back mount. For the Active Cooler, another mount or self-tapping screws, re-export from the `.scad` (the commands are in the case README).

| Setting | Value |
|---|---|
| Material | PETG, opaque black or dark grey. PLA softens in warm greenhouses. |
| Layer height | 0.2 mm |
| Walls / perimeters | 4 (the 2–3 mm walls end up solid, which grips the inserts) |
| Infill | 25–30 % |
| Supports | **None** |
| Brim | ~4 mm on the **lid** only (it stands 93.7 mm tall); the body lies flat and needs none. |
| Orientation | As exported: body **front face down**, lid **top down**. Don't rotate them. |
| Print time / filament | **~10.6 h and ~96 g** for the bio pair (PrusaSlicer, [`PRINTING.md`](../hardware/case/PRINTING.md) §7 and §9.1). Print `test_coupon.stl` (~1 h) first to check insert holes and the GoPro fit. |

1. Print `body_wide_fold200_usb_bio.stl` and `lid_wide_fold200_usb_bio.stl`. **Cases printed before 2026-12-17** mount the camera connector edge up, which doesn't match the official cable (3.2): reprint both parts (the lid changed too: the case is deeper and one lid screw block moved).
2. PETG strings: clear the vents, the lens bore, the microSD slot and the pin hole in the floor, the **USB-A opening** in the lid top, and the **USB-C cutout** in the side wall with a hobby knife. The USB-C cutout leaves only 0.25 mm of play around the 15 W plug. **Deburr the cable-cage fences** on the body: the folded cable rests against them.
3. **Fit check:** the lid should drop over the body with light friction, and the front wall's top edge should slip in front of the rib under the lid top. If it's tight, raise `tol` to 0.3–0.35 in the `.scad` and re-print.
4. Test-fit the GoPro fingers on your clamp before assembling. If they're too tight, reduce `prong_t` to 2.9.

---

## 3. Prepare the hardware

**⚠ Handle the boards by their edges. Touch something earthed first to discharge static.**

### 3.1 Heat-set inserts

The default case takes **11** ruthex brass inserts:

| Where | Qty | Insert | Hole in the print | Screw that goes in later |
|---|---|---|---|---|
| Camera bosses (body, front wall) | 4 | M2 × 4 (RX-M2x4) | Ø3.2 × 5.0 mm deep | M2 × 5 pan/cheese head |
| Pi standoffs (lid back wall, horizontal) | 4 | M2.5 × 5.7 (RX-M2.5x5.7) | Ø4.0 × 6.7 mm deep | M2.5 × 6 pan head |
| Lid screw blocks (front GPIO side; mid and back on the USB-C side) | **3** | M3 × 5.7 (RX-M3x5.7) | Ø4.0 × 6.7 mm deep | M3 × 8 button head, from under the floor |

There are only three lid screws on purpose: the fourth corner is next to the Pi 5's Wi-Fi antenna, and the case keeps all metal out of that zone.

1. Heat the iron with an insert tip to about 230 °C for PETG (220–240 °C).
2. Place each insert on its hole and press it in gently and straight, letting the heat do the work. Stop when it's flush.
3. Let the case cool completely before you put in screws.

**Self-tapping alternative:** set `cam_fix`, `pi_fix` and `lid_fix` to `"selftap"` in `trellis_case.scad`, re-export (pilot holes M2 1.7, M2.5 2.2, M3 2.6 mm), skip the inserts, and use M2 × 6, M2.5 × 6 and M3 × 8 self-tapping screws for plastics. Drive them slowly so the bosses don't strip.

### 3.2 The camera ribbon (the #1 mistake)

The Pi 5 has two narrow **22-pin** "CAM/DISP" connectors on the USB-C edge, between the micro-HDMI ports and the Ethernet jack. The Camera Module 3 has a wider **15-pin** connector. The official 200 mm **Standard–Mini** cable has one narrow and one wide end, so it only fits one way round. Each connector has a small latch (flap) that you lift gently to open and press down to lock.

- **Check the cable first:** lay it flat with both ends' gold contacts facing up. The Standard–Mini cable is a **same-side-contact** cable (contacts on the same face at both ends). Note which face is the contact face, and handle the cable by its edges.
- **Use the CAM/DISP connector nearer the Ethernet jack** (the case is modelled for it; `mipi_port = "eth"`). Either connector works for a camera, and the software auto-detects it.
- **Pi 5 end (22-pin):** lift the latch, insert the cable with the **metal contacts facing away from the latch flap** (Raspberry Pi docs). Push it in straight and fully, then close the latch.
- **Camera end (15-pin):** open the latch, insert with the **contacts toward the camera PCB**, close the latch.
- **Then the camera's connector edge points DOWN** (toward the microSD end) when the camera hangs from the cable with its lens facing forward. That's how the case mounts it, and the image needs no flip. This was found on the prototype build (2026-12-17); the first case design mounted the camera the other way up, which this cable can't do without a twist.
- **Why there is no way round it:** all the bends in the case lie in one plane, and bends in one plane never change which way the camera ends up facing. Only an opposite-side cable or a half twist would, and neither is used.
- **Check:** with both ends seated, hold the camera at the end of the cable in front of the Pi, lens forward. **Connector edge down = right.** If it comes out connector edge **up**, your cable is the opposite-side type: get a same-side Standard–Mini cable (this case needs one).

**⚠ Fold, never crease.** Every 180° fold goes round a ~6 mm former (bend radius ≥ 3 mm). A sharp crease can crack the traces and fail weeks later, not on the bench. Don't re-fold the same spots more than a handful of times.

Always connect or disconnect the ribbon **with the power off**. A reversed cable is normally harmless (the camera just isn't detected).

### 3.3 Peel the lens film

The Camera Module 3 ships with a thin protective film over the lens. **Peel it off now.** If you leave it on, every photo looks soft and hazy.

### 3.4 Cooling: heatsink or Active Cooler

- **Default: the passive heatsink** (≤ 10 mm tall). Stick it on the **SoC**, the large metal-lidded chip in the middle of the board (not the RP1 or the RAM). It's silent, with no fan to clog or pull damp air through. It's fine for time-lapse with occasional live view up to about 30 °C ambient.
- **Active Cooler** (optional): for hot greenhouses, direct sun or long live-view sessions. Re-export the case with `cooling = "active"` (extra side vents; same depth). **Connect the ribbon to the Pi before fitting the cooler** (the connectors are hard to reach afterwards), and plug the fan lead into the FAN connector.
- In the pilot, check `vcgencmd measure_temp` and `vcgencmd get_throttled` during a long live view on a warm day. `throttled=0x0` is the target. Thermals in this case are **estimated, not measured**.

### 3.5 Assemble the Pi 5, fold the cable and test before closing

The layout: the **Pi stands upright** on four standoffs on the **lid's back wall**, **microSD end down**, **component side facing the camera**. The camera sits high on the inside of the **front wall** (body), in front of the USB/Ethernet stack, **connector edge down** (its natural, upright orientation). The 200 mm cable leaves the Pi forward, bends **up**, and is stored as a **Z of three vertical runs** (up in front of the Ethernet jack, down behind the camera, up into the camera's connector **from below**); a printed cage on the body's USB-C side holds the lower part (see the diagram in [`hardware/case/README.md`, *Ribbon path*](../hardware/case/README.md#ribbon-path)). The image needs **no flip**: the software default is `camera.hflip: false` and `camera.vflip: false`. **If you are reusing an older install** whose `config.yaml` sets both flips to `true` (for example after tapping **Turn picture 180°**, or copied from the old example), turn both flips off in the setup wizard (**Turn picture 180°**) or in Settings. A `config.yaml` without flip keys (as the installer writes it) follows the new default by itself.

1. **Window (optional):** glue the Ø15 × 1 mm disc into the pocket on the outer front face with a thin bead of clear neutral-cure silicone or UV glue. Let it cure before fitting the camera, so vapour doesn't fog the lens.
2. **Cooling:** fit the heatsink to the SoC (or the Active Cooler, after step 3).
3. **Ribbon on the Pi:** connect the 22-pin end to the CAM/DISP connector **nearer the Ethernet jack**, contacts away from the flap (3.2). Tug gently to check the latch holds.
4. **Pi:** turn the lid upside down. Lay the Pi on the standoffs with its component side facing you, the **microSD end toward the open bottom**, and the **USB-C edge toward the side wall with the USB-C cutout**. Fasten it with 4 × M2.5 × 6 (heads on the component side). Fit the RTC battery now if you have one (3.6).
5. **Camera:** fit the 15-pin end to the camera, contacts toward the camera PCB. Do the check in 3.2: lens forward, **connector edge down**. With the lid lying next to the body (the cable is long enough), **slide the camera in from behind**, **connector edge down**, just above the cage fences, onto the bosses, lens through the bore. Fasten with 4 × M2 × 5. Don't overtighten: the PCB is thin.
6. **⚠ Test before folding.** Flash a card first (section 4, steps 1–3), push it into the Pi's microSD socket, plug in USB-C power with the case still open, and wait 2–3 minutes. Log in (section 4, step 6) and run:
   ```bash
   rpicam-hello --list-cameras      # expect: imx708_wide (CM3 Wide) or imx708 (CM3 standard)
   rpicam-still -o test.jpg         # takes a photo without errors (no screen needed)
   ```
   If no camera is listed: shut down (`sudo shutdown -h now`), unplug, and check the contact side at both ends (3.2). Only fold and close once the camera is found.
7. **Form the Z by hand**, working from the camera toward the back, every fold round the 6 mm former:
   1. **Run 3:** lead the cable straight **down** from the camera's connector, along the camera's back, between the cage fences.
   2. **Bottom fold:** bend it **backward and up** over the former (180°), near the floor (with a 150 mm cable, about a third of the way up). Slide the former out.
   3. **Run 2:** **up**, behind run 3 and **in front of the lips** (the lips are on the heatsink side of run 2), its edges between the side fences, to ~3 mm below the front wall's top edge.
   4. **Top fold:** 180° over the former, backward and down.
   5. **Run 1:** **down** in front of the Ethernet jack, curving into the Pi connector at its lower end.

   The three runs lie parallel, about 6 mm apart, inside the cage's 16 mm band, with no kinks. Don't press the folds flat, and don't crease the cable against a fence edge.

### 3.6 Optional: RTC battery (keeps the time through power cuts)

The Pi 5 has a **built-in real-time clock**, but without a backup cell it loses the time whenever the power goes off. In hotspot mode there's no internet to fix it. The web UI sets the clock from your phone each time you open it (section 6), but every frame taken between a power cut and the next phone visit gets a wrong timestamp. **For research timelapses, where timestamps are the data, fit the battery** (€5.43, BOM section 3). Without it the camera works, but you have to open the web UI after every power cut, and the sidecar's `ntp_synced` field tells you which frames to distrust.

**Hardware:** the official **Raspberry Pi RTC battery** (Panasonic ML-2020 **rechargeable**, JST plug). Peel the pad and stick the cell inside the ring on the inside of the **USB-C side wall**, lead toward the bottom, then plug it into **J5 "BAT"** (to the right of the USB-C socket). Do this before closing the case.

**Software:** run the installer with `--rtc` (section 5.1). On a Pi 5 this adds `dtparam=rtc_bbat_vchg=3000000` to `/boot/firmware/config.txt`, which turns on trickle charging (off by default; without it the cell slowly runs flat). It also installs `hwclock`. No I2C overlay or DS3231 setup is needed. After the install:

1. `sudo reboot`, then check:
   ```bash
   cat /sys/class/rtc/rtc0/charging_voltage   # expect 3000000
   sudo hwclock -r
   ```
2. While the Pi has the correct time (internet during setup), write it to the RTC: `sudo hwclock -w`. Later, whenever the web UI sets the clock from a phone, the clock helper also writes it to the RTC.

**⚠ Never use `--rtc` with a non-rechargeable cell** (e.g. a CR2032): charging a primary cell can make it leak or burst.

An RTC-backed clock still counts as "not NTP-synced", so the web UI keeps comparing it with the phone. That's harmless: if the difference is 5 s or less, it does nothing.

### 3.7 Close the case: what's where

1. **Close:** hold the lid over the body, Pi facing the camera, and **lower it slowly and straight**. The bottom fold rolls down as the lid comes down, and the bend out of the Pi connector ends up just below the camera's height, curving gently up into run 1. **If anything resists, stop**, lift the lid and re-dress the folds; never force it. Check that the front wall's top edge sits in front of the rib under the lid top.
2. **Test again before screwing:** with the lid resting on (USB-C reachable), repeat `rpicam-hello --list-cameras` and `rpicam-still -o test.jpg`. **Torch check:** shine a torch up through the floor vents: you should see the bottom fold, round and not flattened.
3. Fasten from underneath with **3 × M3 × 8** button-head screws (front GPIO side, and the mid and back blocks on the USB-C side).
4. **microSD card (floor slot):** push the card in through the slot in the floor until it seats. To remove it, grip the card's tail in the scoop around the slot with a fingernail and pull. **(Unverified:** the grip depends on the real socket position; see case README open issues.)
5. **USB-C power (side cutout):** plug in through the cutout low on the right-hand side wall (seen from the front). Lead the cable downward to make a drip loop.
6. **USB stick (lid top):** push a low-profile stick (SanDisk Ultra Fit) through the **USB-A opening** in the lid top into the Pi's **outer USB 3.0 port** (the upper port of the blue stack) until it seats. It stands ~13 mm proud, enough to pinch. Any stick works, with any name or none: it is used automatically (section 6). **Always tap Eject USB stick in the web UI before pulling it out.**
7. **Power button (pin hole in the floor, next to the microSD slot):** press once with a paper clip for a **clean shutdown**. On Raspberry Pi OS Lite a single press shuts down. Pressing again while halted restarts the Pi. **Holding** the button is a hard power cut: don't. *Check once on your unit that one press gives a clean shutdown on Pi OS Bookworm Lite (unverified on this exact image; it's documented by Raspberry Pi for Lite).*
8. **Status LED (hole in the floor, next to the button):** the Pi 5's LED shines down through it: **green** (flickering) while running, **steady red** once shut down (power still connected). Before unplugging, wait until it is **red** (or the green has stopped for at least 10 seconds).
9. **Mounting:** attach a GoPro-style clamp or arm to the fingers on the case's **back** with the M5 thumb screw, **finger-tight plus ¼ turn, no more** (never pliers; a joint that still slips means a worn or wrong-size arm: shim or replace it). With the lens down the case then hangs plumb. See section 11. In wet sites keep the side vents and the USB-C plug facing sideways or down, never up. The case isn't sealed; see the case README for humid sites.
10. **Thermal re-check after closing:** the folded cable sits in front of the heatsink. On the first unit, run a 30-minute live view in the closed case and check `vcgencmd measure_temp` and `vcgencmd get_throttled` (target `throttled=0x0`; test plan THM-05).

---

## 4. Flash the microSD card

1. On your PC, install **Raspberry Pi Imager** from <https://www.raspberrypi.com/software/>.
2. Insert the microSD card. In Imager, choose:
   - **Device:** Raspberry Pi 5
   - **OS:** *Raspberry Pi OS (other)* → **Raspberry Pi OS Lite (64-bit)**, the **Bookworm**-based release, no desktop. The installer and scripts are written for Bookworm. If Imager's default Lite image is a newer release, pick the Bookworm one (Imager may list it under a "Legacy" entry) **(unverified whether newer releases work)**.
   - **Storage:** your microSD card. **⚠** Double-check this: the selected drive is erased.
3. When Imager asks, choose **Edit settings** (OS customisation) and set:
   - **Hostname:** a unique name per camera, for example `trellis-01`
   - **Username and password:** choose your own and write them down. In this guide, replace `USER` in every command with your username.
   - **Wireless LAN:** your lab or home Wi-Fi name and password, and the Wi-Fi country. This is **temporary**: the install step needs internet to download packages.
   - **Locale settings:** set the **time zone where the camera will be used**. Active hours and local timestamps depend on it.
   - **Services tab:** enable **SSH** with password authentication.
4. Write the card, eject it and push it into the Pi (through the floor slot once the case is closed).
5. Power on and wait 2–3 minutes. The first boot is slow.
6. From Windows, open **PowerShell** and log in (SSH is built into Windows 10 and 11):
   ```powershell
   ssh USER@trellis-01.local
   ```
   Type `yes` to accept the key, then enter your password. If `trellis-01.local` isn't found, look up the Pi's IP address in your router's client list and use that instead.
7. Update the system:
   ```bash
   sudo apt update && sudo apt full-upgrade -y
   sudo reboot
   ```
8. Log in again and check the camera:
   ```bash
   rpicam-hello --list-cameras
   ```
   You should see `imx708_wide` (CM3 Wide, the prototype), `imx708` (CM3 standard), or `imx477` (HQ Camera). The software picks the matching tuning automatically; no config change is needed for the Wide. If it says **no cameras available**, power off and recheck the ribbon (3.2).
9. Take a test photo:
   ```bash
   rpicam-still -o test.jpg
   ```
   In the case this photo is the right way up (the camera is mounted connector edge down, its natural orientation; no `--rotation` needed). In a case printed before 2026-12-17 (camera connector edge up) it is upside down: add `--rotation 180`, and leave both flips on in the settings. To look at it on the PC, run this in PowerShell on the PC:
   ```powershell
   scp USER@trellis-01.local:test.jpg .
   ```

---

## 5. Install the software

### 5.1 Copy the project to the Pi and install

You end up with `~/trellis-plant-cam/device/` on the Pi.

**Option A: copy from the PC.** Run this in PowerShell, in the project folder:
```powershell
ssh USER@trellis-01.local "mkdir -p ~/trellis-plant-cam"
scp -r device USER@trellis-01.local:~/trellis-plant-cam/
```

**Option B: git clone on the Pi:**
```bash
sudo apt install -y git
git clone <repository-url> ~/trellis-plant-cam
```

Then, on the Pi, run the installer with `sudo` as your normal user (not as root):
```bash
cd ~/trellis-plant-cam/device
sudo bash install.sh            # add --rtc if you fitted the RTC battery (3.6)
```

Options (combine as needed):

| Option | What it does |
|---|---|
| *(none)* | Installs or updates everything below and keeps the Pi on your current Wi-Fi. |
| `--no-usb-storage` | SD card only: skips the USB-stick storage (sets `storage.usb.enabled: false`). Without it, plug-and-play USB storage is installed and **on by default** (`--usb-storage` is still accepted, as a no-op). |
| `--rtc` | **Pi 5:** enables trickle charging for the official rechargeable RTC battery (`dtparam=rtc_bbat_vchg=3000000`). **Other Pis (Zero 2 W):** enables a DS3231 add-on (`i2c_arm` + `i2c-rtc,ds3231`). Installs `hwclock`. **Reboot afterwards.** |
| `--no-ble` | Skips the Bluetooth hotspot toggle (5.3). |
| `--timelapse` | Installs `ffmpeg`, so the camera can build its own quick-look timelapse video (USER_MANUAL 9.2a). Optional: without it the camera works as before, and the desktop renderer (section 8) needs no ffmpeg on the Pi. |
| `--hotspot [--ssid NAME] [--password PASS]` | Also switches the Pi to its own hotspot at the end. Leave this out for now and do it in 5.2, after checking that everything works. |
| `--user NAME` | Runs the service as another user (default: the user who ran `sudo`). |

The installer does the following. Your internet connection must still be working. It's safe to run again: re-run it after every software update.
- installs `python3-picamera2`, `python3-flask`, `python3-yaml` and `python3-pil` with apt, and adds your user to the `video` group
- copies the application to `/opt/trellis-cam/` (a copy, so editing the checkout never breaks a running experiment), together with `hotspot.sh`, `usb_storage.sh` and the health check `diagnose.sh`
- unless `--no-usb-storage`: installs the filesystem tools (`exfatprogs`, `dosfstools`, `e2fsprogs`, `ntfs-3g`) and the USB-stick helper (`trellis-usb`, a root helper with a narrow sudoers rule), and turns on `storage.usb` in the config. Any stick is then mounted under `/media/trellis-usb/<UUID>/` and used automatically: no label or formatting needed
- creates a minimal config file `~/trellis/config.yaml` if it doesn't exist yet (it never overwrites it): `camera_id` = the Pi's hostname, `data_dir` = `~/trellis-data`, schedule on, every 600 s, no active hours, web port 80. Everything else uses the built-in defaults.
- installs and starts the systemd service `trellis-cam`, which runs `python3 -m trellis_cam --config ~/trellis/config.yaml --port 80` and starts at boot
- installs the clock helper `/usr/local/sbin/trellis-set-clock` with a narrow sudoers rule, so the web UI can set the system clock from your phone (and write it to the RTC, if one is present)
- with `--rtc`: the RTC step in the table above
- unless `--no-ble`: installs the Bluetooth hotspot toggle and **prints its PIN** at the end (5.3)
- with `--timelapse`: installs `ffmpeg` with apt (software H.264; the Pi 5 has no hardware video encoder). The nightly video stays off until you switch it on in **Settings → Timelapse video on the camera**

Check that it's running:
```bash
systemctl status trellis-cam
```
The output should say `active (running)`. While the Pi is still on your normal Wi-Fi, you can open `http://trellis-01.local/` in a PC browser to check the web UI.

**Edit settings before deploying (optional).** Most settings can be changed in the web UI. You can also edit the config file directly:
```bash
nano ~/trellis/config.yaml
sudo systemctl restart trellis-cam
```
Most of this is easier in the **setup wizard** (section 6). The important keys are `camera_id`, `data_dir` (default `~/trellis-data`, the SD-card location; with a stick, photos go to `<stick>/trellis-data/<camera_id>/`), `storage.usb`, `camera.raw`, `camera.averaging`, `camera.auto_adjust`, `schedule.interval_seconds` (default 600 = 10 min, minimum 10), `schedule.active_hours` and `schedule.skip_dark` (on by default: scheduled photos darker than brightness 10 or 5 lux aren't saved). [`device/config.example.yaml`](../device/config.example.yaml) lists every key with comments. Copy only the keys you need: any key you leave out uses the built-in default. Its `web.port: 8080` doesn't matter on an installed camera, because the service always runs with `--port 80`. The camera image is not flipped by default (`camera.hflip` and `camera.vflip` both `false`): the Pi 5 case mounts the camera upright, connector edge down. A config copied from the example before 2026-12-17 has both `true` (for the old connector-up case): set both to `false` if you rebuilt in the new case. A config without the keys follows the default.

### 5.2 Turn on the hotspot

**⚠ Read this before you run the command.** Turning on the hotspot **replaces the Pi's normal Wi-Fi connection** (one radio; the Pi can't reliably be an access point and a Wi-Fi client at once). Your SSH session over the lab Wi-Fi will drop, and the Pi stops appearing as `trellis-01.local` on that network.

Make sure everything in 5.1 works first. Then run:
```bash
sudo /opt/trellis-cam/hotspot.sh up Trellis-trellis-01 <a-password-of-8-to-63-characters>
```
- The first argument is the network name (SSID) and the second is the password. Use a different SSID for each camera.
- If you leave out the SSID, it defaults to `Trellis-<camera_id>` (for example `Trellis-trellis-01`). To set only a password, use `up "" <password>`. If you leave out the password, the existing one is kept, or a random 12-character password is generated and printed. **Store the password in the lab password store**, never on the camera or a label. The labels (see [`hardware/label/README.md`](../hardware/label/README.md)) show only the camera ID, the SSID and a QR code to the phone page; print them with `python hardware/label/make_labels.py --layout bio` (the 58 × 15 mm **bio strip** for the lid top, between the USB-A opening and the lens edge, plus the 50 × 85 mm **hang tag**).
- The hotspot is **2.4 GHz** (works with every phone), WPA2.
- It's permanent: it starts automatically at every boot until you run `hotspot.sh down`.
- `sudo /opt/trellis-cam/hotspot.sh status` shows whether it's on, the SSID and password, and connected phones.
- If the hotspot doesn't appear, the Wi-Fi country may not be set: `sudo raspi-config nonint do_wifi_country NL` (your two-letter code), then run `up` again.

You can also do this in one go with `sudo bash install.sh --hotspot --ssid Trellis-trellis-01 --password <password>`.

Once it's on, the Pi always has the address **10.42.0.1** on its own network.

**Switching from the web page.** After this one-time setup, **Settings → Connectivity** on the camera page has a **Hotspot** switch (and a **Bluetooth** switch, 5.3). The page tells you where to reconnect before it switches: hotspot on → join the hotspot and open `http://10.42.0.1`; hotspot off → the Pi joins a saved Wi-Fi network, open `http://<hostname>.local` there. The switch never renames the hotspot or changes its password (it can't create one either: run `hotspot.sh up` once first), and the change happens about 3 seconds after you confirm, so the page can answer before Wi-Fi drops. A hotspot switched on from the page starts at every boot and is never switched off by Bluetooth auto-off. **Safety rule:** the hotspot-at-boot and Bluetooth can't both be off (the page and `/usr/local/sbin/trellis-net` refuse it), so a power cycle always gives you a way back in; without Bluetooth installed, the hotspot can only be switched off when a client Wi-Fi network is saved. After each switch `hotspot.sh` restarts `avahi-daemon`, so `<hostname>.local` doesn't turn into `<hostname>-2.local`.

**Getting back to normal Wi-Fi** (for example, to update software):

- **From a laptop:** join the camera's hotspot, then run `ssh USER@10.42.0.1` and:
  ```bash
  sudo /opt/trellis-cam/hotspot.sh down
  ```
  This also stops the hotspot from starting at boot. The Pi reconnects to the Wi-Fi network it knew before. Your SSH session drops; reconnect at `trellis-01.local` on that network. Run `hotspot.sh up` again afterwards (give the SSID again if it isn't the default).
- **Over Bluetooth:** writing `<PIN>:off` (5.3) takes the hotspot down until the next boot, so the Pi can rejoin a known Wi-Fi network in range.
- **If you're locked out** (for example, a forgotten hotspot password): there's no switch on the boot partition that turns the hotspot off. In the Pi 5 case, the Ethernet, USB and micro-HDMI ports face **into** the closed case, so a cable rescue means unscrewing the Pi. Easier routes, in order:
  - **Bluetooth** `off` (above), then SSH in over your normal Wi-Fi and run `sudo /opt/trellis-cam/hotspot.sh status` (shows the password).
  - **Read the password from the card** on a Linux machine: see [TROUBLESHOOTING.md, section 0.5](TROUBLESHOOTING.md#05-locked-out-recovering-access-to-the-pi).
  - **Ethernet:** with the case open (Pi unscrewed from the lid), plug the Pi 5 into your network and SSH in over the cable. Ethernet keeps working alongside the hotspot.
  - **Re-flash:** as a last resort, back up the photos (section 7), then repeat sections 4 and 5.

**Wi-Fi settings from the web page.** The same card manages saved client Wi-Fi networks (list, add, forget, scan, **Join now**) and the hotspot's name, password and 2.4 GHz channel, through the same root helper. `install.sh` writes `/etc/sudoers.d/trellis-net` (checked with `visudo -c` before it is installed) with fixed argument lists only, no wildcards:

```
USER ALL=(root) NOPASSWD: /usr/local/sbin/trellis-net status, /usr/local/sbin/trellis-net hotspot on, /usr/local/sbin/trellis-net hotspot off, /usr/local/sbin/trellis-net ble on, /usr/local/sbin/trellis-net ble off
USER ALL=(root) NOPASSWD: /usr/local/sbin/trellis-net wifi list, /usr/local/sbin/trellis-net wifi scan, /usr/local/sbin/trellis-net wifi add, /usr/local/sbin/trellis-net wifi forget, /usr/local/sbin/trellis-net wifi join, /usr/local/sbin/trellis-net hotspot settings
```

Network names and passwords reach the helper as JSON on **stdin**, never as arguments (arguments are visible to every user in `ps`). The helper validates them (SSID 1 to 32 bytes without control characters; WPA2 password 8 to 63 printable ASCII characters or 64 hex digits; only existing client Wi-Fi profiles can be forgotten or joined) and writes passwords straight into NetworkManager keyfiles (`/etc/NetworkManager/system-connections/trellis-wifi-*.nmconnection`, root 0600). Networks added from the page get `autoconnect-priority 10`, below the hotspot's 100, so a hotspot that starts at boot always wins at boot; keep any network you add by hand (`nmtui`) below 100 too, or the page warns about it. **Join now** runs as a transient systemd unit: if the network isn't joined (connected with an IPv4 address) within 45 s, it reconnects the previous network or the hotspot. A hotspot name/password change restores the previous keyfile if the hotspot isn't back within 30 s. The outcome of either is written to `/var/lib/trellis-net/last-change.json` (no secrets; `diagnose.sh` prints it). Older installs need `install.sh` re-run for the new sudoers line (`diagnose.sh` warns).

### 5.3 Bluetooth hotspot toggle

The installer sets up the `trellis-ble` service (skip it with `--no-ble`). With it, a phone can switch the hotspot on and off over Bluetooth Low Energy, using nRF Connect or the `toggle.html` page. How to use it is in [USER_MANUAL.md, section 4.4](USER_MANUAL.md#44-turning-the-hotspot-on-with-bluetooth); protocol and configuration are in [`device/ble/README.md`](../device/ble/README.md).

1. Note the **PIN** that the installer printed at the end. To see it again: `sudo grep '^pin' /etc/trellis/ble.conf`. To set a new one: `sudo bash ~/trellis-plant-cam/device/ble/install_ble.sh --new-pin` (random) or `--pin 4711` (your own, 4–16 letters/digits).
2. Store the PIN in the lab password store next to the hotspot password. Don't put it on the camera's label.
3. If you want to use `toggle.html` (hotspot switch + latest photo + status), host it on an HTTPS static host (GitHub Pages, the lab web server, Netlify/Cloudflare Pages) and give your users the link; Android opens it in Chrome, iPhone in the free Bluefy (or WebBLE) browser. The camera serves a copy at `/ble` (and *Settings → Connectivity*) for downloading, but over plain `http://` that copy can't use Bluetooth itself. A downloaded copy opened from disk works in desktop Chrome/Edge. See [`device/ble/README.md`](../device/ble/README.md#where-to-open-the-page).

How it behaves:
- Bluetooth only switches an **existing** hotspot. Set the hotspot up first (5.2); otherwise `on` fails with `err:hotspot not set up (run hotspot.sh up)`.
- `off` takes the hotspot down until the next boot. It never disables it, so a power cycle always brings the hotspot back.
- The Bluetooth status also carries the most severe **storage alert** (for example USB stick full), so you can check it without joining the hotspot.
- A hotspot switched on over Bluetooth switches itself off again after 30 minutes with no phone connected (`auto_off_minutes` in `/etc/trellis/ble.conf`, 0 = never). A hotspot that came on at boot is never switched off automatically.
- The **Bluetooth** switch in **Settings → Connectivity** on the camera page enables/disables the `trellis-ble` service (`systemctl enable|disable --now`). It refuses to turn Bluetooth off unless the hotspot starts at boot, and the Hotspot switch refuses to turn the hotspot off while Bluetooth is off (the safety rule in 5.2). With `--no-ble` the switch shows "Not installed". Re-running `install.sh` enables Bluetooth again.

### 5.4 Health check

Run the health check once everything is installed (and again whenever something seems wrong):
```bash
sudo bash /opt/trellis-cam/diagnose.sh
```
It prints a PASS / WARN / FAIL summary for the system (power, temperature, OS), camera, service, data, USB stick (mount, filesystem, free space, I/O errors, USB current limit and under-voltage with the stick), time and RTC, network and hotspot, Bluetooth and the installation itself. It only reads: it never restarts or changes anything. Options: `--quick` skips the slow probes, `--no-logs` leaves journal excerpts out of the bundle, `--out DIR` writes the bundle somewhere else. Fix any FAIL lines before you deploy (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md)). Normal WARNs: "not NTP-synced" in hotspot mode, and "not a Camera Module 3 (imx708)" with the HQ Camera.

It also writes a redacted support bundle, `trellis-diag-<hostname>-<UTC timestamp>.tar.gz`, to your home folder. Send it along with any bug report, after checking its contents.

---

## 6. Field setup with a phone: the setup wizard

1. Mount the camera lens-down above the plants on its back GoPro mount (for a tray seen from above, see section 11). Plug in the USB stick (3.7, step 6) and connect power.
2. Wait about 1 minute for it to boot. On your phone, open the Wi-Fi settings and **join the camera's hotspot**, for example `Trellis-trellis-01`, with the password from the lab password store. If it doesn't appear and it was switched off over Bluetooth, switch it on over Bluetooth (5.3) or restart the camera.
3. **The wizard opens.** On a new camera the sign-in (captive-portal) page opens the **setup wizard** at `http://10.42.0.1/setup` by itself. If nothing pops up, scan the QR code on the label, or open a browser and go to **`http://10.42.0.1`** (`http`, not `https`); the camera page opens the wizard whenever no experiment is running (never set up, or the schedule is paused). **Expert mode** in the wizard opens the full camera page.
   - The phone may warn that the network has **"no internet"**. Choose **stay connected** or **keep using this network**. Some Android phones otherwise switch back to mobile data, and the page won't load. Turning mobile data off while setting up can help.
   - For a longer session, open the page in the full browser rather than the pop-up sheet.
4. **Work through the 10 steps** (each has **Back**, **Skip** and **Next**, and shows ✓ or ⚠). Details: [USER_MANUAL.md §5](USER_MANUAL.md#5-first-time-setup-with-the-setup-wizard).

   | Step | What you do |
   |---|---|
   | 1. Welcome & clock | **Set camera clock from this phone** if asked. Your phone's time must be correct. |
   | 2. Experiment | Camera ID (one per camera per experiment, ≤ 17 characters, e.g. `trellis-01`), experiment name, notes, operator initials. |
   | 3. Storage | Planned days and interval: shows the USB stick, the SD card and whether the run fits. |
   | 4. Framing | Point straight down; drag the 4 corners onto the tray corners; **Turn picture 180°** if needed. The **Picture check** shows sharpness per square, light evenness and reflections on the preview. |
   | 5. Focus | Enter the expected plant height and tap **Focus for the whole tray** (~15 s); **Autofocus & lock** is the quick alternative. **Focus peaking** shows sharp edges in green. HQ camera: **Focus by hand** with the live square grid. |
   | 6. Lights & dark-skip | Measure with the lights **on**, then **off**; optional light timer = active hours. **Check grow lights for flicker**; use the flicker-safe exposure if offered. |
   | 7. Colour & exposure | **Set colour & lock** with the lights at their normal level (optionally a grey/white card under the camera; keeps a flicker-safe exposure from step 6). Choose **Locked** (recommended), **Daily** or **Reference card (advanced)**. |
   | 8. Image quality | Averaging (pre-selected from the grain check; **4** frames typical on the Pi 5), **Save RAW (DNG) with every photo**, JPEG quality 93; optional **Check for camera shake**. |
   | 9. Schedule | Interval (10 min typical), active hours, start now or at a set time. |
   | 10. Test & start | Read the **Picture quality report** (traffic lights with **Fix** links), **Take test photo**, check it, then **Start experiment** (never blocked by the card). |

5. After **Start experiment** you can disconnect: the camera keeps capturing on its own. The header dot is green and the Status tab says **Schedule: running**. The wizard writes `setup_report.json` next to the data and logs each step in `events.csv`. Re-run it later from **Status → Setup wizard**; **Expert mode** (top right) opens the full camera page.
6. **USB stick:** the Status tab's **USB stick** card shows the stick in use, the free space and the days left. With two sticks, the one with the most free space is used, and the other takes over when it is full or removed. Photos taken while no stick was in go to the SD card and **move to the stick by themselves**. A **"USB stick nearly full"** (amber) or **"USB stick full"** (red) banner appears on every page and in the Bluetooth status. To swap: **Eject USB stick**, wait for **Safe to remove**, pull it, insert the new one ([USER_MANUAL.md §7.5](USER_MANUAL.md#75-swapping-the-usb-stick-safely)).
7. **Measurements in mm or comparable colour?** After the wizard, run the **calibration wizard** (`http://10.42.0.1/calibrate`, **Status → Measurement calibration**) and lock focus for measurement: [CALIBRATION.md §6](CALIBRATION.md#6-spatial-scale-and-lens-distortion).

**Without the wizard (Expert mode):** live view, **Calibrate & lock** on the Status tab, and the **Settings** tab do the same by hand ([USER_MANUAL.md §5.2](USER_MANUAL.md#52-setting-up-by-hand-expert-mode)). Flip settings: in the case both **Flip horizontally** and **Flip vertically** are on by default; for an upright camera without the case, turn both off.

For everyday use after this (experiments, checks, getting data off), see [USER_MANUAL.md](USER_MANUAL.md).

### Research tips

- **Always lock the settings** (wizard step 7 or **Calibrate & lock**) before collecting data, and don't re-calibrate during an experiment. If you must re-calibrate, write down the date and time, because frames before and after won't match exactly.
- **Keep the lighting constant.** Grow lights on a timer are best. Daylight changes colour and brightness through the day. The desktop deflicker step can smooth this out for viewing, but it can't make the raw data consistent.
- **Colour:** RAW on every photo keeps colour correctable later. A colour chart shot in the calibration wizard gives a colour correction; a permanent grey card is an advanced option ([CALIBRATION.md §5](CALIBRATION.md#5-colour-reference)).
- **Don't bump the camera or the mount.** The desktop renderer can correct small shifts (stabilisation), but large movements break comparisons between frames. For measurements, use the calibration wizard (scale bar and checkerboard at plant depth).
- **Record the camera ID, position, plant IDs and start time** in your lab notebook for each experiment. Set a new Camera ID (or use a fresh stick) for each new experiment so the datasets stay separate.
- Check that the plants fit in the frame **at the end** of the experiment, not just at the start.
- **Without the RTC battery:** after any power cut, open the web UI from a phone as soon as possible, and note the period in your notebook.

---

## 7. Collecting the photos

### Where the photos are

With a USB stick in, photos are on the stick under `trellis-data/<camera_id>/`; without one, on the microSD card under `data_dir` (default `~/trellis-data`). The layout is the same:
```
trellis-data/<camera_id>/               (on the SD card: ~/trellis-data/)
  2026-05-01/                           # day folder: the camera's LOCAL date
    trellis-01_20260501T070000Z.jpg     # the photo (file name = UTC time, hence the Z)
    trellis-01_20260501T070000Z.json    # metadata sidecar (timestamps, settings, camera metadata, auto-adjust)
    trellis-01_20260501T070000Z.dng     # RAW, if saved for this photo
    ...
  _calibration/<session>/               # measurement-calibration shots and, after trellis_calib, the profile + report.html
  captures.csv                          # one row per capture
  skipped.csv                           # one row per scheduled photo not saved (dark, no storage)
  events.csv                            # calibrations, settings changes, auto-adjust, USB, setup, pause/resume, clock sets, restarts
  setup_report.json                     # written by the setup wizard
  TRELLIS_CAMERA.txt                    # (stick only) which camera the stick belongs to
  .thumbs/YYYY-MM-DD/                   # small preview images for the web UI (not needed for analysis)
```
The day folder uses the **local** date and the file name the **UTC** time, so a photo taken shortly after local midnight can have the previous UTC date in its name. The fields of the sidecar and the CSV files are described in [USER_MANUAL.md, section 9](USER_MANUAL.md#9-data-reference). Photos and sidecars are written to a temporary file, `fsync`'ed and then renamed, so a power cut never leaves a half-written photo under its final name. The desktop tools skip `_calibration/` (and their own `_analysis/` output) when they look for frames.

### Option A: take the USB stick to the PC (fastest)

1. **Status** tab → **Eject USB stick** → confirm, and wait for **Safe to remove**. Pull the stick (insert a fresh one if the run continues; the camera uses it within seconds).
2. Plug it into the PC (exFAT is read by Windows and macOS without extra software) and copy `trellis-data\<camera_id>\` into your library, for example `D:\plantcam\exp-07_trellis-01\`. Check the copy (same number of `.jpg` files) before you wipe the stick.
3. Photos taken while the stick was out went to the SD card and move to the next stick by themselves.

### Option B: download day ZIPs from the web UI (no downtime)

1. Join the hotspot and open `http://10.42.0.1` in a full browser.
2. On the **Gallery** tab, tap **ZIP** next to a day: `<camera_id>_<YYYY-MM-DD>.zip` with that day's photos and sidecars. **+RAW** gives `<camera_id>_<YYYY-MM-DD>_with_raw.zip`, which also contains the DNGs (large: up to ~3.5 GB per day). Every day ZIP contains the log files under **`_meta/`** (`captures.csv`, `skipped.csv`, `events.csv`), so it describes itself.
3. Extract all ZIPs into one folder per experiment, for example `D:\plantcam\exp-07\`. Each ZIP contains a `YYYY-MM-DD\` folder.

A calibration session has its own ZIP (**Download ZIP (JPEG)** / **ZIP with DNG** at the end of the calibration wizard). Day ZIPs are convenient for a few days of data; for weeks, use the stick or Option C.

### Option C: copy over the hotspot, or pull the microSD card

**Copy without stopping the camera:** from a laptop joined to the hotspot:
```powershell
scp -r USER@10.42.0.1:trellis-data D:\plantcam\exp-07
```
(A stick still in the camera is at `/media/trellis-usb/<UUID>/trellis-data/<camera_id>`.)

**Pulling the microSD card.** **⚠ Never pull the card or the power while the Pi is running.** Doing so can corrupt the card and lose data.

1. Shut the Pi down cleanly, either way:
   - **Power button:** press once through the pin hole in the floor (3.7, step 7), **or**
   - join the hotspot from a laptop, run `ssh USER@10.42.0.1`, then on the Pi `sudo shutdown -h now`.
2. Wait until the LED (visible through the floor hole) turns **steady red** (the Pi 5's halted state; the green activity has stopped for at least 10 seconds). Then unplug the power.
3. Remove the microSD card through the floor slot.
4. Put the card in the PC. **⚠** Windows can only read the small `bootfs` partition. The photos are on the Linux (ext4) partition, which Windows can't open natively. Use a Linux machine or WSL (`wsl --mount` on Windows 11 Pro), or put the card back and use `scp`.
5. If Windows offers to **format** the card when you insert it, click **Cancel**.

If you can't shut down cleanly, use the **Pause schedule** button in the web UI first. Then wait until no capture is in progress (at least 30 seconds after the last capture) before you unplug. This reduces, but doesn't remove, the risk of corruption. The web UI has no shutdown button.

### Storage planning

At a 10-minute interval (144 photos/day, 3,024 photos in 3 weeks), a JPEG is ~3.5–7 MB and a DNG adds ~24 MB:

| Mode | Per day | Per 3-week run |
|---|---|---|
| JPEG only | 0.5–1.0 GB | 10.6–21.2 GB |
| + RAW every 6th photo | 1.1–1.6 GB | 22.7–33.3 GB |
| **+ RAW every photo** (recommended) | **4.0–4.5 GB** | **83–94 GB**: use a **256 GB** stick (128 GB is the bare minimum) |

Full tables: [`hardware/BOM.md`](../hardware/BOM.md) section 6. The camera **never deletes** photos to make room. RAW pauses first (~2 GB before full, `storage.raw_reserve_mb`), and below `storage.min_free_mb` (500 MB) the camera stops capturing with "Low disk space: … capture skipped". With two sticks it switches to the other one when the first is full. The web UI and the Bluetooth status show **nearly full** / **full** alerts. Copy data off and clear the stick between experiments ([USER_MANUAL.md §12](USER_MANUAL.md#12-ending-an-experiment-and-good-research-practice)).

---

## 8. Render the timelapse on Windows

### 8.1 One-time setup

1. Install **Python 3.9 or newer** from <https://www.python.org/downloads/windows/>. On the first installer screen, tick **"Add python.exe to PATH"**.
2. Open **PowerShell** and go to the project folder. Use quotes, because the path contains spaces:
   ```powershell
   cd "C:\Users\<you>\Documents\trellis plant cam"
   ```
3. Create a virtual environment (a private Python install for this project) and install the requirements:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --upgrade pip
   .\.venv\Scripts\python.exe -m pip install -r desktop\requirements.txt
   ```
   This installs NumPy, OpenCV, Pillow, **imageio-ffmpeg** (which bundles its own copy of ffmpeg, so you don't need to install ffmpeg separately), **Flask** for the review dashboard (`python -m trellis_dashboard`, see [USER_MANUAL.md, section 11.3](USER_MANUAL.md#113-the-review-dashboard)), and **SciPy** and **PyYAML** for the calibration tools (`trellis_calib`).

   The commands call `.venv\Scripts\python.exe` directly, so you don't need to "activate" the environment. Activating it can be blocked by the PowerShell execution policy.

### 8.2 Render

Run the renderer from the `desktop` folder:
```powershell
cd desktop
..\.venv\Scripts\python.exe -m trellis_render "D:\plantcam\exp-07" -o "D:\plantcam\exp-07.mp4"
```
The desktop tools aren't a pip-installable package, so always run them from the `desktop` folder (where the `trellis_render`, `trellis_dashboard` and `trellis_calib` folders are).

`INPUT_DIR` is the folder that contains the `YYYY-MM-DD` day folders. It's searched recursively; `.thumbs`, `_calibration/` (calibration shots) and `_analysis/` / `_sideview/` (output of separate analysis tools) are ignored, and so are `.dng` files. By default the renderer:
- outputs **3840×2160 (4K) H.264 at 30 fps**
- **stabilises** small camera movements
- **deflickers** in `smooth` mode, which evens out brightness and colour jumps while keeping slow changes such as day and night
- drops very dark frames, such as night frames with the lights off (`--min-brightness`, default 10 on a 0–255 scale)

Check what will be included first, without rendering anything:
```powershell
..\.venv\Scripts\python.exe -m trellis_render "D:\plantcam\exp-07" --dry-run
```

### 8.3 Example commands

Each example below runs from the `desktop` folder. Set this once per PowerShell window:
```powershell
$py = "..\.venv\Scripts\python.exe"
```

| Goal | Command |
|---|---|
| Basic 4K timelapse | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07.mp4 --fps 30` |
| Daytime frames only | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07_day.mp4 --hours 07:00-21:00` |
| Constant brightness, for visual comparison or analysis | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07_flat.mp4 --deflicker flat --report exp07_frames.csv` |
| Crop to one plant | `& $py -m trellis_render "D:\plantcam\exp-07" -o plant3.mp4 --crop 1200,400,1920,1080` |
| Full 4:3 frame from the **HQ Camera** | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07_43.mp4 --size 2880x2160` |
| Extra-smooth motion (4× more frames) | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07_smooth.mp4 --interpolate 4` |
| Timestamp burned into each frame | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07_ts.mp4 --overlay` |
| Smaller file (H.265) | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07_h265.mp4 --codec h265` |
| Undistorted, colour-corrected (calibration profile) | `& $py -m trellis_render "D:\plantcam\exp-07" -o exp07_cal.mp4 --calibration auto --undistort --colour-correct --flat-field` |

Notes on the options:
- **`--hours HH:MM-HH:MM`** uses the camera's local time from the sidecar files. `--start` and `--end YYYY-MM-DD` limit the date range, and `--every N` keeps every Nth frame.
- **`--deflicker`** has three modes:
  - `smooth` (the default) is best for presentation videos.
  - `flat` normalises every frame to the same overall brightness and colour.
  - `off` leaves the frames untouched.
- **`--no-stabilize`** turns off alignment, for example if the scene has too little static detail to lock onto.
- **`--crop x,y,w,h`** is in **full-resolution photo pixels** (4608×2592 for the CM3, 4056×3040 for the HQ Camera). The crop is applied after stabilisation, then centre-trimmed to the output aspect ratio and scaled to the output size. To find the coordinates, open a photo in an image editor that shows pixel positions. For the sharpest result, use a crop at least as large as the output size.
- **`--size WxH`** changes the output resolution (default `3840x2160`). The frame is centre-cropped to the output's aspect ratio, so **HQ photos (4:3) lose about a quarter of their height in a 16:9 video**. Use `--size 2880x2160` to keep the whole 4:3 frame, or `--crop` to choose which 16:9 band to keep. `--crf` controls quality: lower is better and makes larger files (default 18).
- **`--calibration auto|PATH`** loads a `trellis_calib` profile: `auto` = the newest one in `INPUT_DIR/_calibration/`, or a `calibration_profile.json` / session folder. `--undistort`, `--colour-correct` and `--flat-field` each need it. The renderer prints the profile's validity and flags frames shot at another lens position. Make the profile first with `& $py -m trellis_calib "D:\plantcam\exp-07\_calibration\<session>"`, which also writes **`report.html`** into the session folder ([CALIBRATION.md §6](CALIBRATION.md#6-spatial-scale-and-lens-distortion)). There is no option to re-white-balance from the sidecars or DNGs (`--wb-from-sidecar` is not implemented).
- **`--interpolate N`** creates in-between frames using ffmpeg motion interpolation. The video becomes N× longer at the same fps. Fast leaf movements can show warping artefacts. `--rife PATH` uses an external `rife-ncnn-vulkan` executable instead. This option is **experimental**.

### 8.4 What the report CSV is for

`--report frames.csv` writes one row per photo found. Each row includes:
- whether the photo was used or dropped, and why (`dark`, outside `hours`, and so on)
- its UTC and local timestamps, and where the timestamp came from (sidecar, filename or file date)
- its measured brightness and colour, and the deflicker gain applied
- the stabilisation shift and rotation (`dx`, `dy`, `angle_deg`) and whether alignment succeeded

Use the report to:
- find gaps, dropped frames or camera bumps
- document exactly what processing was applied to the video, for your methods section
- link a video frame back to its original photo

**⚠ For quantitative measurements** (leaf area, colour indices and so on), **analyse the original JPEGs, not the video.** The video is re-scaled, colour-adjusted and compressed.

---

## 9. Troubleshooting

Start with the health check, `sudo bash /opt/trellis-cam/diagnose.sh` (section 5.4). The table below covers the most common problems; [TROUBLESHOOTING.md](TROUBLESHOOTING.md) covers these and many more in depth.

| Problem | Likely cause | What to do |
|---|---|---|
| `rpicam-hello --list-cameras` shows **no cameras** | Ribbon reversed or not fully seated; cable creased in the fold; wrong (15→15) cable | Power off. Reseat both ends (3.2): at the Pi 5, contacts away from the flap; at the camera, contacts toward the PCB; both latches closed and level, no gold visible at the latch edge. If the camera, hanging from the seated cable lens forward, comes out connector edge **up**, the cable is the opposite-side type: use a same-side Standard–Mini cable (3.2). Check the folds are round, not creased (torch through the floor vents). Run `sudo apt full-upgrade` and reboot. |
| Web UI says the camera isn't available, or the service won't start | Service crashed or the camera is in use | `systemctl status trellis-cam` and `journalctl -u trellis-cam -n 50`. Don't run `rpicam-*` commands while the service is running: only one program can use the camera at a time. Stop it first with `sudo systemctl stop trellis-cam`. |
| **Hotspot not visible** on the phone | Pi not booted yet; hotspot never set up or switched off (`hotspot.sh down`, or over Bluetooth); Wi-Fi country not set | Wait 1–2 minutes after power-on. Switch it on over Bluetooth (5.3), or restart the camera: a Bluetooth "off" only lasts until the next boot. The hotspot is **2.4 GHz** only. Check the power supply: brown-outs cause reboot loops. |
| Bluetooth `on` gives `err:hotspot not set up` | The hotspot was never created | Run `sudo /opt/trellis-cam/hotspot.sh up <ssid> <password>` once (5.2). |
| Photos are **upside down** or mirrored | Flip settings don't match the mounting | In the Pi 5 case (camera connector edge down), both **Flip horizontally** and **Flip vertically** must be **off** (the default since 2026-12-17). An older install, or a case printed before 2026-12-17 (connector edge up), needs both **on**. Toggle both together with **Turn picture 180°** (section 6, step 5); never only one. |
| Joined the hotspot but no page opens | The phone switched to mobile data or blocked the "no internet" network | Go to `http://10.42.0.1` manually (http, not https). Choose "stay connected" when the phone warns about no internet, or turn mobile data off. |
| **Wrong timestamps** or dates in 1970/last month | No RTC battery and no internet after a power cut; phone clock wrong | Open the web UI from a phone with the correct time. It sets the Pi's clock and shows a notice. For unattended runs, fit the RTC battery and run `install.sh --rtc` (3.6). Check that the time zone was set in Imager (`timedatectl` on the Pi). Frames taken while the clock was wrong keep their wrong timestamps, so write down the affected period. |
| **Flicker** in the video | Auto exposure or white balance still on; changing daylight; lights switching | Run **Calibrate & lock** and keep the lighting constant. Render with `--deflicker smooth` (the default) or `flat`. Use `--hours` to skip dawn and dusk or lights-off periods. |
| **Blurry** photos | Lens film still on; focus locked at the wrong distance; plants grew closer; HQ lens ring drifted | Peel the film off (3.3). Re-aim with live view, then **Calibrate & lock** with the plants in place. On the CM3 you can set Focus to *manual* and adjust **Lens position**: dioptres = 1 / distance in m, so 1.0 = 1 m and 2.0 = 50 cm. On the HQ, refocus by hand and lock the ring (section 10). Wipe condensation off the window. |
| **USB stick full** / **Storage full** banner, or captures stopped | Stick (or SD card) filled up; below the free-space reserve (`storage.min_free_mb`, 500 MB) the camera stops capturing with a "Low disk space" error and never deletes anything | Eject and swap the stick (section 6, step 6), or plug in a second stick. Use a 256 GB stick for 3 weeks with RAW, a longer interval, active hours or RAW every 6th photo. |
| USB stick not used ("USB stick missing, saving to SD") | Stick not seated, encrypted, < 1 GB, unsupported filesystem, or ejected and not re-plugged | Re-seat it in the outer USB 3.0 port; tap **Mount USB stick** if you ejected it by mistake. `diagnose.sh` shows why a stick was ignored. The camera checks the filesystem (fsck) when it mounts a stick; if errors persist, copy the data off and reformat it (PC: exFAT; or `sudo bash /opt/trellis-cam/usb_storage.sh prepare /dev/sdX`, which erases it). |
| **Overheating**, throttling or random reboots | Closed case in sun or a hot greenhouse; no heatsink; weak power supply | Shade the case. Check `vcgencmd measure_temp` and `vcgencmd get_throttled` (anything other than `throttled=0x0` means trouble). Use the official USB-C supply (the 15 W is enough with a USB stick). Long live-view sessions add heat. If it still throttles, fit the Active Cooler (3.4). |
| Locked out after enabling the hotspot | Normal Wi-Fi was replaced by the hotspot | Section 5.2, "Getting back to normal Wi-Fi". |
| Renderer: `ffmpeg ... has no libx265 encoder` or `lacks the minterpolate filter` | The bundled ffmpeg build lacks the feature | Use `--codec h264`, or install a full ffmpeg build. |
| Renderer: `no frames to render` | Wrong input folder, or `--hours`/`--start`/`--end` exclude everything | Point at the folder that contains the date folders. Run with `--dry-run --report check.csv` and look at the `status` column. |
| Video "jumps" at one point | The camera was bumped | Check `dx`/`dy`/`align` in the report CSV around that time. Consider rendering the parts before and after separately. |

---

## 10. Upgrade: HQ Camera + lens (later)

The prototype is built with a Camera Module 3 (Wide). This section is the **upgrade procedure** for when you want more detail on a seedling tray from **~1 m** without moving the camera closer. Parts, prices and stock are in [`hardware/BOM.md`](../hardware/BOM.md), section 4. **On 14-12-2026 no EU shop had the HQ Camera in stock** (Welectron back-order: 11–13 business days).

### When it's worth it

Coverage = sensor size × distance / focal length (HQ sensor 6.287 × 4.712 mm, 4056 × 3040 px):

| Camera | Covers | px/mm on the tray |
|---|---|---|
| CM3 Wide (prototype) at 1 m | ~247 × 132 cm | ~1.9 |
| CM3 Wide at 30 cm | ~74 × 40 cm | ~6.2 (barrel distortion, oblique edges) |
| CM3 standard at 1 m / at 55–60 cm | ~130 × 75 cm / ~71–78 × 41–45 cm | ~3.5 / ~6 |
| HQ + 6 mm at 1 m | 105 × 79 cm | 3.9 (too wide) |
| **HQ + 8 mm at 0.9–1.0 m** | 71–79 × 53–59 cm | **~5.2–5.7** |
| HQ + ~9 mm (zoom) at 1 m | 70 × 52 cm | ~5.8 |
| HQ + 16 mm at 1 m | 39 × 29 cm | 10.3 (too narrow; fits at ~1.6–1.7 m) |

If the camera can sit at 30–60 cm, the CM3 already matches the HQ at 1 m, at no cost. Upgrade when it has to stay at ~1 m.

**Lens:** the recommended lens is the **Edatec 8 mm 10 MP C-mount** (fixed focal: frame the tray by setting the height to ~0.9–1.0 m). The budget option is an **8–50 mm 3 MP zoom** set to ~9 mm, which frames the tray at exactly 1 m, but its 3 MP rating limits the real gain. A lens rated ≥ 8–12 MP matters more than the sensor.

### What changes, what stays

- **Swap:** the camera (CM3 → HQ + lens) and the case (print the HQ variant).
- **Reuse:** the Pi 5, PSU, microSD card (and its data), USB stick, heatsink, RTC battery, M2.5/M3 screws and inserts, M5 thumb screw and mount. The HQ also has a **15-pin** connector, but the draft HQ case is laid out for a **38 mm** 22→15-pin stub cable, so the 200 mm cable becomes a spare unless the HQ case gets a fold variant (BOM section 4).
- **No reinstall:** the software auto-detects the sensor.

### Procedure

1. **Start a new experiment** (new Camera ID or a fresh card) or note the date: frames before and after the swap aren't comparable.
2. **Shut down** (one press of the power button through the floor pin hole), wait for the LED to turn steady red, and unplug.
3. **Print the HQ case variant** from [`hardware/case/hq/`](../hardware/case/hq/) and follow [`hardware/case/hq/README.md`](../hardware/case/hq/README.md). In short:
   - the HQ board goes on the inside of the front wall, **connector edge up** (rotated 180°), so set `hflip`/`vflip` to `true` (the default is now `false`, for the CM3 case). **Unverified:** the HQ case still has the first CM3 design's cable path, which the prototype build showed delivers the camera connector edge **down** with the official same-side cable; check the orientation with the cable seated before you print it (see the HQ README);
   - it's fixed with 4 × M2.5 × 16 pan-head screws through the front face + 4 × M2.5 nuts with a drop of threadlocker (or M2.5 inserts + M2.5 × 6);
   - the case is 8.5 mm wider on the USB-C side, so the socket sits 14.1 mm inside the wall: the USB-C plug's moulded boot must be **at least 14 mm long** (the official 27 W PSU fits; check the 15 W PSU's plug before relying on it);
   - the lid keeps 3 × M3 screws (one now horizontal through the USB-C side wall);
   - the default GoPro mount is on the back (`mount_pos = "back"`; also `bottom` or `quarter20`);
   - a `lens_preset` matches the lens barrel.

   The HQ board is 38 × 38 mm with 4 × Ø2.5 mm holes on a 30 × 30 mm pattern (official drawing RP-008200-DS-1).
4. **Move the Pi 5** (with its heatsink and RTC battery) to the new lid, as in 3.5. Connect the 38 mm stub cable: Pi 5 end contacts away from the flap; HQ end contacts toward the PCB **(check on your board)**.
5. **Fit the lens.** Remove the dust cap. For a **C-mount** lens (8 mm Edatec, 8–50 mm zoom, 16 mm), leave the **C→CS adapter** ring on the HQ mount and screw the lens in. For a CS-mount lens (6 mm), remove the adapter. Leave the HQ's back-focus ring alone unless you can't reach focus.
6. **Test before closing:** boot, SSH in, `sudo systemctl stop trellis-cam`, then `rpicam-hello --list-cameras` should show **`imx477`**. Start the service again (`sudo systemctl start trellis-cam`) and close the case.
7. **Mount** at the final height (section 11), with the tray, scale bar and lights in place.
8. **Set zoom, then focus, by hand** (the HQ has no autofocus):
   1. **Live** tab → **Start live view**, **Grid** on.
   2. Zoom lens: turn the zoom ring until the tray fills the frame with a small margin. With the fixed 8 mm, raise or lower the camera instead.
   3. Tap **Focus check** (1:1 crop of the centre) and turn the focus ring until leaf edges are sharpest. Varifocal lenses shift focus when you zoom, so refocus after any zoom change.
   4. Aperture: around f/4 gives more depth of field for seedlings growing upward and is usually sharper than wide open. Refocus after changing it.
   5. **Lock the rings:** tighten the lens's thumb/set screws and tape each ring, so they can't drift over weeks.
9. **Settings → Focus: manual.** The app skips lens control on the HQ (there's no lens motor); manual records that focus is fixed.
10. **Recalibrate:** set the experiment lighting, then **Status → Calibrate & lock** (exposure and white balance; the focus part is skipped on the HQ). Every calibration is **logged in `events.csv`**, so the upgrade and recalibration are on record. Also write the swap (date, lens, focal length, height) in your lab notebook.
11. **Health check:** `sudo bash /opt/trellis-cam/diagnose.sh` shows **WARN "not a Camera Module 3 (imx708)"**, which is expected for the HQ.

### Software notes for the HQ

- **Resolution:** the app captures at the HQ's full **4056 × 3040 (4:3)**. The CM3 default (4608 × 2592) doesn't fit the sensor, so it falls back automatically and logs a warning. To silence it, set `camera.resolution: [4056, 3040]` in `~/trellis/config.yaml`. Live view keeps the 4:3 shape.
- **Rendering:** the default 4K output (16:9) centre-crops the 4:3 frame, losing about a quarter of the height. Use `--size 2880x2160` for the full frame, or `--crop x,y,w,h` in 4056 × 3040 pixels (section 8.3).
- **Noise:** multi-frame averaging (`camera.averaging.frames`, off by default) reduces noise by about √N, with exposure locked. RAW/DNG (`camera.raw.enabled`, `every_n`) works the same; plan storage as in section 7.
- **Tripod alternative:** the HQ mount has a **1/4"-20 tripod thread**. You can hang the camera from a boom or tripod head and keep the Pi in its case nearby on a 200–300 mm 22→15 cable. The board is then exposed, so use this only in a dry place. If the camera is upright, set both flips to `false`.

---

## 11. Mounting above a seedling tray (all cameras)

**Height for each camera** (top-down over a ~50–60 × 30–40 cm tray; px/mm on the tray):

| Camera | Recommended height | Covers | px/mm | Focus (CM3: Lens position = 1/height in m) |
|---|---|---|---|---|
| **CM3 Wide (prototype)** | **~30–40 cm** | ~74 × 40 cm at 30 cm; ~99 × 53 cm at 40 cm | ~6.2 / ~4.7 | ~3.3 / ~2.5 dioptres, or **Calibrate & lock** |
| CM3 Wide at 1 m (not recommended) | 1 m | ~247 × 132 cm (tray ≈ ¼ of the frame width) | ~1.9 | 1.0 |
| CM3 standard | ~55–60 cm (or 1 m) | ~71–78 × 41–45 cm (~130 × 75 cm at 1 m) | ~6 (~3.5 at 1 m) | ~1.7–1.8 (1.0) |
| HQ + 8 mm / ~9 mm zoom | ~0.9–1.0 m | ~70–79 × 52–59 cm | ~5.2–5.8 | by hand (section 10) |

**CM3 Wide caveats** at 30–40 cm:
- **Barrel distortion.** Straight tray edges bow outward, and plants at the edges look smaller. For measurements, run the calibration wizard (checkerboard `docs/calibration/checkerboard_9x6_25mm_A4.svg` at the working height) and `trellis_calib`, then render with `--undistort` (see [CALIBRATION.md §6](CALIBRATION.md#6-spatial-scale-and-lens-distortion)). Lock focus for measurement first.
- **Oblique view at the tray edges.** At 30 cm, plants near the edges are seen from the side: leaves overlap neighbours, and taller plants look bigger. Keep the camera centred and the scale bar at plant height.
- The software uses the `imx708_wide` tuning automatically, so no config change is needed. The Wide focuses down to 5 cm.

**For every camera:**
1. **Top-down and centred.** Put the lens directly above the tray centre, with the lens axis perpendicular to the tray. Use a phone spirit-level app on the tray and on the case's front (lens) face until both read level. Centre the tray on the **Grid** in live view. A tilted camera makes the far side smaller and ruins per-pixel measurements.
2. **Measure and record the height** from the front of the lens to the soil surface. You need it to compare runs and to reproduce the framing.
3. **Rigid mount.** Use a GoPro-style clamp on a fixed bar or shelf above the tray, with a short, stiff arm. The fingers are on the case's **back**: with the lens pointing down the back faces up and the case hangs plumb under the M5 bolt. Tighten the thumb screw **finger-tight + ¼ turn**, no more. Avoid goosenecks and suction cups (they creep), and add a **safety tether** over plants. Don't clamp metal around the case's bottom corner on the GPIO side (the Wi-Fi antenna is there).
4. **Water.** Facing down, the case's side vents no longer shed drips as designed, and the USB stick in the lid top faces up toward drips. Keep it out of irrigation spray, or add a small shield above it. Keep the USB-C plug and cable sideways or down with a drip loop. At 30–40 cm the case is close to the plants, so watering cans and misting will reach it.
5. **Fix the tray position.** Mark the tray corners on the bench with tape, so the tray goes back in exactly the same place after watering.
6. **Scale.** Take the scale and checkerboard shots in the calibration wizard at plant height; optionally also leave a printed scale bar (`docs/calibration/scale_bars_120mm_A4.svg`) flat on the tray edge for the whole run as a check. See [CALIBRATION.md](CALIBRATION.md).
7. **Avoid glare.**
   - **Humidity domes and lids** reflect the lights straight into the lens. Remove them before captures, use active hours to capture when they're off, or angle the lights so their reflection falls outside the frame.
   - **Wet soil and water films** glisten. Use diffuse light (a diffuser, or lights to the sides rather than in line with the camera), and water just after a capture rather than just before.
   - Keep bright fixtures out of the frame and out of the "mirror" position relative to the camera. With the Wide's 102° view at 30 cm, this is harder: check the whole frame.
   - A lens window adds its own reflections. Skip it in a dry room, or use a short matte-black hood.
8. **Check at the end of growth.** Seedlings grow toward the camera, and at 30 cm a 5–10 cm plant is a big change in distance. Check framing and sharpness for the tallest expected plants, and allow for it when you lock focus (focus slightly above the soil). For mm measurements keep focus **locked** (automatic adjustment's daily autofocus would invalidate the calibration).
