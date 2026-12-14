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
| Pi 5 case: design, print and assembly details | [`hardware/case/README.md`](../hardware/case/README.md) |
| HQ Camera case variant (in progress) | [`hardware/case/hq/README.md`](../hardware/case/hq/README.md) |
| Pi Zero 2 W case (alternative build) | [`hardware/case/zero2w/README.md`](../hardware/case/zero2w/README.md) |
| Bluetooth hotspot toggle (protocol, configuration) | [`device/ble/README.md`](../device/ble/README.md) |

---

## 1. Overview and what you'll need

**How it works:** a **Raspberry Pi 5 (1 GB)** and a **Camera Module 3** (the prototype uses the **Wide**) sit in a 3D-printed case. The Pi takes a full-resolution photo (4608×2592) at a set interval. Each photo is saved to the microSD card along with a JSON metadata file. In the field the Pi broadcasts its own Wi-Fi hotspot, so you can aim, focus and configure it from a phone browser, with no router, internet or app. Afterwards you copy the photos to a PC and render a stabilised, deflickered video there.

- **Imaging a seedling tray?** Read section 11 (mounting). The prototype's CM3 Wide gives only ~1.9 px/mm at 1 m, so mount it **~30–40 cm above the tray** (~6 px/mm at 30 cm). A CM3 standard gives ~3.5 px/mm at 1 m (~6 px/mm at 55–60 cm). Section 10 is the **later upgrade to the HQ Camera + lens** for ~5–6 px/mm from 1 m.
- **The Pi Zero 2 W build** is still a documented alternative: case and assembly in [`hardware/case/zero2w/README.md`](../hardware/case/zero2w/README.md), parts in BOM section 7. This guide covers the Pi 5. For the Zero, follow the Zero case README for assembly and choose *Raspberry Pi Zero 2 W* in Imager. Software sections 5–9 apply to both.

### Parts: minimal build

Everything here is needed for the camera to work. Part numbers, prices and in-stock shops are in [`hardware/BOM.md`](../hardware/BOM.md), section 1.

| Part | Notes |
|---|---|
| Raspberry Pi 5, 1 GB | |
| Camera Module 3 **Wide** (prototype; 12 MP, autofocus, IR-cut, 102° × 67°) | The **standard** CM3 is a €10.92 cheaper alternative (narrower view, less distortion). Not NoIR unless you add IR lighting. The Wide box's 15 cm cables are too long for the case. |
| Camera cable **22-pin → 15-pin, 38 mm** ("Pi Zero stub" cable, official SC0004) | The case takes ~25–60 mm. The official Pi 5 cables (200/300/500 mm) are far too long. See 3.2 for the open issues. |
| Official **15 W USB-C** power supply (5.1 V 3 A) | Its plug (12 × 8.25 mm) fits the case's 13.5 × 8.5 mm side cutout. |
| High-endurance microSD, 64 GB | 128 GB for runs longer than ~2.5 months. |
| Passive heatsink (≤ 10 mm tall) for the Pi 5 SoC | Needed: the Pi 5 idles ~65 °C uncooled and throttles at 85 °C, and this camera encodes JPEGs on the CPU. |
| Printed case: **`body_wide.stl` + `lid_wide.stl`** for the Wide (or `body.stl` + `lid.stl` for the standard) | Section 2. |
| Case fixings | 4 × ruthex **M2 × 4** inserts + 4 × **M2 × 5** (camera); 4 × ruthex **M2.5 × 5.7** + 4 × **M2.5 × 6** (Pi); **3** × ruthex **M3 × 5.7** + **3** × **M3 × 8** button head (lid). Stainless A2. |
| M5 GoPro thumb screw (~20–25 mm) + nut | For the 2-prong mount on the case. |

### Parts: optional

| Part | Why |
|---|---|
| **Raspberry Pi RTC battery** (official ML-2020, rechargeable) | Keeps the time through power cuts (3.6). Recommended for research timestamps. |
| Official Active Cooler | Instead of the heatsink, for hot sites (3.4). Needs the case re-exported with `cooling = "active"`. |
| Official 27 W USB-C PSU | Only if you'll add USB devices. |
| Ø15 × 1 mm acrylic/glass window + clear silicone | Protects the lens from spray. |
| Silica-gel sachet | Humid sites. |
| Colour card, printed scale bar (`docs/calibration/`) | Quantitative work (section 11, CALIBRATION.md). |
| GoPro-style clamp/arm or 1/4"-20 adapter | Mounting (section 11). |
| **HQ Camera + lens** (later upgrade) | Replaces the CM3 for ~5–6 px/mm on a tray from ~1 m (section 10). Not in stock in the EU on 14-12-2026. |

The PiRTC/DS3231 board and a GPIO header are **not** needed on the Pi 5 (built-in RTC).

### Tools

- A 3D printer that can print PETG (or a printing service)
- A temperature-controlled soldering iron with heat-set insert tips (M2 / M2.5 / M3). No other soldering.
- PH0/PH1 screwdriver (M2, M2.5 pan heads) and a 2.0 mm hex key (M3 button heads)
- A hobby knife, to clean the vent slots and the lens bore
- A Windows PC with a microSD card reader
- A phone with Wi-Fi and a web browser
- For the first install only: a Wi-Fi network with internet access that the Pi can join

---

## 2. Print the case

The design files are in [`hardware/case/`](../hardware/case/). For the **CM3 Wide** (prototype) use **`body_wide.stl` + `lid_wide.stl`**: both parts differ (camera 1.32 mm further back, wider lens bore, case 1.3 mm deeper). For the standard CM3 use `body.stl` + `lid.stl`. Always print both parts from the same variant. `trellis_case.scad` is the editable OpenSCAD source. The full notes are in [`hardware/case/README.md`](../hardware/case/README.md).

Both STL pairs use: **passive** heatsink, bottom 2-prong GoPro mount, window pocket, pin-hole power button, heat-set inserts everywhere. Outer size 35.6 × 66 × 93.7 mm (depth × width × height), plus 16.5 mm for the mount. For the Active Cooler, a back mount or self-tapping screws, re-export from the `.scad` (the commands are in the case README).

| Setting | Value |
|---|---|
| Material | PETG, opaque black or dark grey. PLA softens in warm greenhouses. |
| Layer height | 0.2 mm |
| Walls / perimeters | 4 (the 2–3 mm walls end up solid, which grips the inserts) |
| Infill | 25–30 % |
| Supports | **None** |
| Brim | ~4 mm on the **lid** only (it stands 93.7 mm tall); the body lies flat and needs none. Print time ≈ 6 h (MK3S/Ender-class) or ≈ 4.5 h (MK4/Bambu) for the pair, ~63 g. Full guide: [`hardware/case/PRINTING.md`](../hardware/case/PRINTING.md); print `test_coupon.stl` (~1 h) first to check insert holes and GoPro fit. |
| Orientation | As exported: body **front face down**, lid **top down**. Don't rotate them. |
| Filament | ~55–70 g per case (estimate from the STL volumes) |

1. Print `body_wide.stl` and `lid_wide.stl` (Wide) or `body.stl` and `lid.stl` (standard).
2. PETG strings: clear the vent slots, the lens bore, the microSD slot and the pin hole in the floor, and the **USB-C cutout** in the side wall with a hobby knife. The cutout leaves only 0.25 mm of play around the 15 W plug.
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
| Lid screw blocks (2 front, 1 back) | **3** | M3 × 5.7 (RX-M3x5.7) | Ø4.0 × 6.7 mm deep | M3 × 8 button head, from under the floor |

There are only three lid screws on purpose: the fourth corner is next to the Pi 5's Wi-Fi antenna, and the case keeps all metal out of that zone.

1. Heat the iron with an insert tip to about 230 °C for PETG (220–240 °C).
2. Place each insert on its hole and press it in gently and straight, letting the heat do the work. Stop when it's flush.
3. Let the case cool completely before you put in screws.

**Self-tapping alternative:** set `cam_fix`, `pi_fix` and `lid_fix` to `"selftap"` in `trellis_case.scad`, re-export (pilot holes M2 1.7, M2.5 2.2, M3 2.6 mm), skip the inserts, and use M2 × 6, M2.5 × 6 and M3 × 8 self-tapping screws for plastics. Drive them slowly so the bosses don't strip.

### 3.2 The camera ribbon (the #1 mistake)

The Pi 5 has two narrow **22-pin** "CAM/DISP" connectors on the USB-C edge, between the micro-HDMI ports and the Ethernet jack. The Camera Module 3 has a wider **15-pin** connector. The 38 mm cable has one narrow and one wide end, so it only fits one way round. Each connector has a small latch (flap) that you lift gently to open and press down to lock.

- **Use the CAM/DISP connector nearer the Ethernet jack** (the case is modelled for it; `mipi_port = "eth"`). Either connector works for a camera, and the software auto-detects it.
- **Pi 5 end (22-pin):** lift the latch, insert the cable with the **metal contacts facing away from the latch flap** (Raspberry Pi docs). On this board that should be **toward the Ethernet jack**. Push it in straight and fully, then close the latch.
- **Camera end (15-pin):** open the latch, insert with the **contacts toward the camera PCB**, close the latch.

**⚠ Open issues for the 38 mm cable (from the case README):**
1. The case assumes a **same-side-contact** cable, based on the Pi 5's flap being on the HDMI side (read from the official board photo). **Check it on your real board before you order cables for all units.** If the contacts would have to face the HDMI ports instead, you need an **opposite-side** 22→15 cable of the same length; the case doesn't change.
2. I found **no published test of the 38 mm Zero stub cable on a Pi 5.** The connector and pinout are the same (Raspberry Pi uses one Standard–Mini cable type for the Pi 5 and the Zero), but **test it with `rpicam-hello` before closing the case** (3.5, step 6).

Always connect or disconnect the ribbon **with the power off**. A reversed cable is normally harmless (the camera just isn't detected). Don't crease the ribbon; one gentle bend is fine.

### 3.3 Peel the lens film

The Camera Module 3 ships with a thin protective film over the lens. **Peel it off now.** If you leave it on, every photo looks soft and hazy.

### 3.4 Cooling: heatsink or Active Cooler

- **Default: the passive heatsink** (≤ 10 mm tall). Stick it on the **SoC**, the large metal-lidded chip in the middle of the board (not the RP1 or the RAM). It's silent, with no fan to clog or pull damp air through. It's fine for time-lapse with occasional live view up to about 30 °C ambient.
- **Active Cooler** (optional): for hot greenhouses, direct sun or long live-view sessions. Re-export the case with `cooling = "active"` (1 mm deeper, extra side vents). **Connect the ribbon to the Pi before fitting the cooler** (the connectors are hard to reach afterwards), and plug the fan lead into the FAN connector.
- In the pilot, check `vcgencmd measure_temp` and `vcgencmd get_throttled` during a long live view on a warm day. `throttled=0x0` is the target. Thermals in this case are **estimated, not measured**.

### 3.5 Assemble the Pi 5 and test the camera before closing

The layout: the **Pi stands upright** on four standoffs on the **lid's back wall**, **microSD end down**, **component side facing the camera**. The camera sits on the inside of the **front wall** (body), **rotated 180°** (connector edge up). The ribbon makes one gentle 90° bend down into the camera. The software rotates the image 180° by default (`camera.hflip: true` and `camera.vflip: true`), so you don't need to change anything. For a camera used **outside** the case, upright, turn both flips off.

1. **Window (optional):** glue the Ø15 × 1 mm disc into the pocket on the outer front face with a thin bead of clear neutral-cure silicone or UV glue. Let it cure before fitting the camera, so vapour doesn't fog the lens.
2. **Cooling:** fit the heatsink (or the Active Cooler, after step 3).
3. **Ribbon on the Pi:** connect the 22-pin end to the CAM/DISP connector **nearer the Ethernet jack**, contacts away from the flap (3.2).
4. **Pi:** turn the lid upside down. Lay the Pi on the standoffs with its component side facing you, the **microSD end toward the open bottom**, and the **USB-C edge toward the side wall with the USB-C cutout**. Fasten it with 4 × M2.5 × 6 (heads on the component side).
5. **Camera:** fit the 15-pin end to the camera, contacts toward the camera PCB. Place the camera on the front wall **connector edge up**, lens through the bore, and fasten with 4 × M2 × 5. Don't overtighten: the PCB is thin.
6. **⚠ Test before closing.** Flash a card first (section 4, steps 1–3), push it into the Pi's microSD socket, plug in USB-C power with the case still open, and wait 2–3 minutes. Log in (section 4, step 6) and run:
   ```bash
   rpicam-hello --list-cameras      # expect: imx708_wide (CM3 Wide) or imx708 (CM3 standard)
   rpicam-hello -t 5000             # runs 5 s without errors (no screen needed)
   ```
   If no camera is listed: shut down (`sudo shutdown -h now`), unplug, and check the contact side at both ends (3.2). Only close the case once the camera is found.

### 3.6 Optional: RTC battery (keeps the time through power cuts)

The Pi 5 has a **built-in real-time clock**, but without a backup cell it loses the time whenever the power goes off. In hotspot mode there's no internet to fix it. The web UI sets the clock from your phone each time you open it (section 6), but every frame taken between a power cut and the next phone visit gets a wrong timestamp. **For research timelapses, where timestamps are the data, fit the battery** (€5.43, BOM section 3). Without it the camera works, but you have to open the web UI after every power cut, and the sidecar's `ntp_synced` field tells you which frames to distrust.

**Hardware:** the official **Raspberry Pi RTC battery** (Panasonic ML-2020 **rechargeable**, JST plug). Peel the pad and stick the cell inside the ring on the inside of the **USB-C side wall**, lead toward the bottom, then plug it into **J5 "BAT"** (to the right of the USB-C socket). Do this before closing the case.

**Software:** run the installer with `--rtc` (section 5.1). On a Pi 5 this adds `dtparam=rtc_bbat_vchg=3000000` to `/boot/firmware/config.txt`, which turns on trickle charging (off by default; without it the cell slowly runs flat). It also installs `hwclock`. No I2C overlay or DS3231 setup is needed. After the install:

1. `sudo reboot`, then check:
   ```bash
   cat /sys/devices/platform/soc/soc:rpi_rtc/rtc/rtc0/charging_voltage   # expect 3000000
   sudo hwclock -r
   ```
2. While the Pi has the correct time (internet during setup), write it to the RTC: `sudo hwclock -w`. Later, whenever the web UI sets the clock from a phone, the clock helper also writes it to the RTC.

**⚠ Never use `--rtc` with a non-rechargeable cell** (e.g. a CR2032): charging a primary cell can make it leak or burst.

An RTC-backed clock still counts as "not NTP-synced", so the web UI keeps comparing it with the phone. That's harmless: if the difference is 5 s or less, it does nothing.

### 3.7 Close the case: what's where

1. Hold the lid above the body and lower it on. The ribbon should fall into a single downward bend in front of the heatsink, with the slack bowing toward the front wall. Check that it isn't pinched, and that the front wall's top edge sits in front of the rib under the lid top.
2. Fasten from underneath with **3 × M3 × 8** button-head screws.
3. **microSD card (floor slot):** push the card in through the slot in the floor until it seats. To remove it, grip the card's tail in the scoop around the slot with a fingernail and pull. **(Unverified:** the grip depends on the real socket position; see case README open issue 3.)
4. **USB-C power (side cutout):** plug in through the cutout low on the right-hand side wall (seen from the front). Lead the cable downward to make a drip loop.
5. **Power button (pin hole in the floor, next to the microSD slot):** press once with a paper clip for a **clean shutdown**. On Raspberry Pi OS Lite a single press shuts down. Pressing again while halted restarts the Pi. **Holding** the button is a hard power cut: don't. *Check once on your unit that one press gives a clean shutdown on Pi OS Bookworm Lite (unverified on this exact image; it's documented by Raspberry Pi for Lite).*
6. **Status LED (hole in the floor, next to the button):** the STAT/PWR LEDs shine down through it. Before unplugging, wait until the **green** activity LED has stopped for at least 10 seconds.
7. **Mounting:** attach a GoPro-style clamp or arm to the fingers under the case with the M5 thumb screw. See section 11 for a top-down camera. In wet sites keep the side vents and the USB-C plug facing sideways or down, never up. The case isn't sealed; see the case README for humid sites.

---

## 4. Flash the microSD card

1. On your PC, install **Raspberry Pi Imager** from <https://www.raspberrypi.com/software/>.
2. Insert the microSD card. In Imager, choose:
   - **Device:** Raspberry Pi 5
   - **OS:** *Raspberry Pi OS (other)* → **Raspberry Pi OS Lite (64-bit)**, the **Bookworm**-based release, no desktop. The installer and scripts are written for Bookworm. If Imager's default Lite image is a newer release, pick the Bookworm one (Imager may list it under a "Legacy" entry) **(unverified whether newer releases work)**.
   - **Storage:** your microSD card. **⚠** Double-check this: the selected drive is erased.
3. When Imager asks, choose **Edit settings** (OS customisation) and set:
   - **Hostname:** a unique name per camera, for example `trellis-01`
   - **Username and password:** choose your own and write them down
   - **Wireless LAN:** your lab or home Wi-Fi name and password, and the Wi-Fi country. This is **temporary**: the install step needs internet to download packages.
   - **Locale settings:** set the **time zone where the camera will be used**. Active hours and local timestamps depend on it.
   - **Services tab:** enable **SSH** with password authentication.
4. Write the card, eject it and push it into the Pi (through the floor slot once the case is closed).
5. Power on and wait 2–3 minutes. The first boot is slow.
6. From Windows, open **PowerShell** and log in (SSH is built into Windows 10 and 11):
   ```powershell
   ssh <username>@trellis-01.local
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
   In the case this photo is **upside down**, because the camera is mounted rotated 180° (add `--rotation 180` to see it the right way up). The capture service corrects this automatically. To look at it on the PC, run this in PowerShell on the PC:
   ```powershell
   scp <username>@trellis-01.local:test.jpg .
   ```

---

## 5. Install the software

### 5.1 Copy the project to the Pi and install

You end up with `~/trellis-plant-cam/device/` on the Pi.

**Option A: copy from the PC.** Run this in PowerShell, in the project folder:
```powershell
ssh <username>@trellis-01.local "mkdir -p ~/trellis-plant-cam"
scp -r device <username>@trellis-01.local:~/trellis-plant-cam/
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
| `--rtc` | **Pi 5:** enables trickle charging for the official rechargeable RTC battery (`dtparam=rtc_bbat_vchg=3000000`). **Other Pis (Zero 2 W):** enables a DS3231 add-on (`i2c_arm` + `i2c-rtc,ds3231`). Installs `hwclock`. **Reboot afterwards.** |
| `--no-ble` | Skips the Bluetooth hotspot toggle (5.3). |
| `--hotspot [--ssid NAME] [--password PASS]` | Also switches the Pi to its own hotspot at the end. Leave this out for now and do it in 5.2, after checking that everything works. |
| `--user NAME` | Runs the service as another user (default: the user who ran `sudo`). |

The installer does the following. Your internet connection must still be working. It's safe to run again: re-run it after every software update.
- installs `python3-picamera2`, `python3-flask`, `python3-yaml` and `python3-pil` with apt, and adds your user to the `video` group
- copies the application to `/opt/trellis-cam/` (a copy, so editing the checkout never breaks a running experiment), together with `hotspot.sh` and the health check `diagnose.sh`
- creates a minimal config file `~/trellis/config.yaml` if it doesn't exist yet (it never overwrites it): `camera_id` = the Pi's hostname, `data_dir` = `~/trellis-data`, schedule on, every 600 s, no active hours, web port 80. Everything else uses the built-in defaults.
- installs and starts the systemd service `trellis-cam`, which runs `python3 -m trellis_cam --config ~/trellis/config.yaml --port 80` and starts at boot
- installs the clock helper `/usr/local/sbin/trellis-set-clock` with a narrow sudoers rule, so the web UI can set the system clock from your phone (and write it to the RTC, if one is present)
- with `--rtc`: the RTC step in the table above
- unless `--no-ble`: installs the Bluetooth hotspot toggle and **prints its PIN** at the end (5.3)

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
The important keys are `camera_id`, `data_dir` (default `~/trellis-data`), `schedule.interval_seconds` (default 600 = 10 min, minimum 10), `schedule.active_hours` and `schedule.skip_dark` (on by default: scheduled photos darker than brightness 10 or 5 lux aren't saved). [`device/config.example.yaml`](../device/config.example.yaml) lists every key with comments. Copy only the keys you need: any key you leave out uses the built-in default. Its `web.port: 8080` doesn't matter on an installed camera, because the service always runs with `--port 80`. The camera image is rotated 180° by default (`camera.hflip` and `camera.vflip` both `true`) to suit the case.

### 5.2 Turn on the hotspot

**⚠ Read this before you run the command.** Turning on the hotspot **replaces the Pi's normal Wi-Fi connection** (one radio; the Pi can't reliably be an access point and a Wi-Fi client at once). Your SSH session over the lab Wi-Fi will drop, and the Pi stops appearing as `trellis-01.local` on that network.

Make sure everything in 5.1 works first. Then run:
```bash
sudo /opt/trellis-cam/hotspot.sh up Trellis-trellis-01 <a-password-of-8-to-63-characters>
```
- The first argument is the network name (SSID) and the second is the password. Use a different SSID for each camera.
- If you leave out the SSID, it defaults to `Trellis-<camera_id>` (for example `Trellis-trellis-01`). To set only a password, use `up "" <password>`. If you leave out the password, the existing one is kept, or a random 12-character password is generated and printed. **Store the password in the lab password store** — never on the camera. The camera's label (see [`hardware/label/README.md`](../hardware/label/README.md)) shows only the SSID and a QR code to the phone page.
- The hotspot is **2.4 GHz** (works with every phone), WPA2.
- It's permanent: it starts automatically at every boot until you run `hotspot.sh down`.
- `sudo /opt/trellis-cam/hotspot.sh status` shows whether it's on, the SSID and password, and connected phones.
- If the hotspot doesn't appear, the Wi-Fi country may not be set: `sudo raspi-config nonint do_wifi_country NL` (your two-letter code), then run `up` again.

You can also do this in one go with `sudo bash install.sh --hotspot --ssid Trellis-trellis-01 --password <password>`.

Once it's on, the Pi always has the address **10.42.0.1** on its own network.

**Getting back to normal Wi-Fi** (for example, to update software):

- **From a laptop:** join the camera's hotspot, then run `ssh <username>@10.42.0.1` and:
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

### 5.3 Bluetooth hotspot toggle

The installer sets up the `trellis-ble` service (skip it with `--no-ble`). With it, a phone can switch the hotspot on and off over Bluetooth Low Energy, using nRF Connect or the `toggle.html` page. How to use it is in [USER_MANUAL.md, section 3.3](USER_MANUAL.md#33-turning-the-hotspot-on-with-bluetooth); protocol and configuration are in [`device/ble/README.md`](../device/ble/README.md).

1. Note the **PIN** that the installer printed at the end. To see it again: `sudo grep '^pin' /etc/trellis/ble.conf`. To set a new one: `sudo bash ~/trellis-plant-cam/device/ble/install_ble.sh --new-pin` (random) or `--pin 4711` (your own, 4–16 letters/digits).
2. Store the PIN in the lab password store next to the hotspot password. Don't put it on the camera's label.
3. If you want to use `toggle.html`, host it on any HTTPS static host (the camera can't serve it) and give your users the link.

How it behaves:
- Bluetooth only switches an **existing** hotspot. Set the hotspot up first (5.2); otherwise `on` fails with `err:hotspot not set up (run hotspot.sh up)`.
- `off` takes the hotspot down until the next boot. It never disables it, so a power cycle always brings the hotspot back.
- A hotspot switched on over Bluetooth switches itself off again after 30 minutes with no phone connected (`auto_off_minutes` in `/etc/trellis/ble.conf`, 0 = never). A hotspot that came on at boot is never switched off automatically.

### 5.4 Health check

Run the health check once everything is installed (and again whenever something seems wrong):
```bash
sudo bash /opt/trellis-cam/diagnose.sh
```
It prints a PASS / WARN / FAIL summary for the system (power, temperature, OS), camera, service, data, time and RTC, network and hotspot, Bluetooth and the installation itself. It only reads: it never restarts or changes anything. Options: `--quick` skips the slow probes, `--no-logs` leaves journal excerpts out of the bundle, `--out DIR` writes the bundle somewhere else. Fix any FAIL lines before you deploy (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md)). Normal WARNs: "not NTP-synced" in hotspot mode, and "not a Camera Module 3 (imx708)" with the HQ Camera.

It also writes a redacted support bundle, `trellis-diag-<hostname>-<UTC timestamp>.tar.gz`, to your home folder. Send it along with any bug report, after checking its contents.

---

## 6. Field setup with a phone

1. Mount the camera on its GoPro-style mount, pointing at the plants (for a tray seen from above, see section 11). Connect power.
2. Wait about 1 minute for it to boot. On your phone, open the Wi-Fi settings and join the camera's hotspot, for example `Trellis-trellis-01`. If it doesn't appear and it was switched off over Bluetooth, switch it on over Bluetooth (5.3) or restart the camera.
3. A sign-in or captive-portal page should open automatically and show the Trellis web UI. If it doesn't, open a browser and go to **`http://10.42.0.1`**. Make sure it's `http`, not `https`.
   - The phone may warn that the network has **"no internet"**. Choose **stay connected** or **keep using this network**. Some Android phones otherwise switch back to mobile data, and the page won't load.
   - Turning mobile data off while setting up can help.
4. **Clock check:** when the page loads, it compares the Pi's clock with your phone's clock. If the Pi isn't NTP-synced, the page sets the Pi's clock from the phone and shows a notice. **Make sure your phone's time is correct.** If the page shows a red clock error, photo timestamps will be wrong. Fix the clock before you start the experiment (see Troubleshooting).
5. **Aim and focus:** on the **Live** tab, tap **Start live view**. Use **Grid** to help frame the shot and **Full screen** to check the detail. Adjust the mount until the plants fill the frame, leaving room for growth. The image should be the right way up: **Flip horizontally** and **Flip vertically** in **Settings** are both on by default to undo the upside-down camera in the case. If the image is upside down (for example a camera used without the case), turn both off; if it's mirrored, only one of them is on. Use **Focus check** for a 1:1 crop to judge sharpness.
   - Live view stops when you leave the tab or lock the phone, and after 10 minutes (the camera also ends any stream after 15 minutes as a safety limit). Tap **Start live view** again if it stops.
6. **Set the lighting as it will be during the experiment**, for example with the grow lights on. Then go to the **Status** tab and tap **Calibrate & lock**. The camera auto-adjusts exposure, white balance and focus once, then copies those values into **manual** settings. From then on, every frame is taken with identical settings, so brightness, colour and focus changes in your data come from the plants, not the camera. (HQ Camera: there's no autofocus, so focus is set by hand, section 10.)
7. In **Settings**, set:
   - **Camera ID.** It appears in every filename, so use one ID per camera per experiment, for example `trellis-01`.
   - **Interval (seconds)**, for example 600 for every 10 minutes (minimum 10)
   - **Only capture between these local times** (active hours), for example from 07:00 until 21:00, if you don't need night frames
   - **Skip scheduled photos when it's dark (lights off)**, on by default. Check the thresholds against the **Light (last frame)** reading with the lights on and off (see [CALIBRATION.md, section 7](CALIBRATION.md#7-dark-skip-thresholds)). Skipped photos aren't saved; they're listed in `skipped.csv`.
   - **JPEG quality.** The default is 93. Higher means larger files.

   Then tap **Save settings**.
8. **Test capture:** tap **Capture now** on the Live or Status tab. Check the result under **Last capture** and in the **Gallery**. Open the full image to check sharpness and colour.
9. Make sure the schedule is running. The button should say **Pause schedule**, not resume, and **Scheduled capture enabled** should be on. You can disconnect the phone now. The camera keeps capturing on its own.

For everyday use after this (experiments, checks, getting data off), see [USER_MANUAL.md](USER_MANUAL.md). For quantitative work, calibrate scale and colour as described in [CALIBRATION.md](CALIBRATION.md).

### Research tips

- **Always calibrate and lock** before collecting data, and don't re-calibrate during an experiment. If you must re-calibrate, write down the date and time, because frames before and after won't match exactly.
- **Keep the lighting constant.** Grow lights on a timer are best. Daylight changes colour and brightness through the day. The desktop deflicker step can smooth this out for viewing, but it can't make the raw data consistent.
- **Put a colour reference card** (a grey card or a ColorChecker-style target) in a corner of the frame. It lets you check or correct colour and exposure later.
- **Don't bump the camera or the mount.** The desktop renderer can correct small shifts (stabilisation), but large movements break comparisons between frames. Put a scale bar in the plant plane if you need to measure things.
- **Record the camera ID, position, plant IDs and start time** in your lab notebook for each experiment. Set a new Camera ID (or use a fresh SD card) for each new experiment so the datasets stay separate.
- Check that the plants fit in the frame **at the end** of the experiment, not just at the start.
- **Without the RTC battery:** after any power cut, open the web UI from a phone as soon as possible, and note the period in your notebook.

---

## 7. Collecting the photos

### Where the photos are

Photos are stored on the Pi's microSD card under `data_dir` (default `~/trellis-data`):
```
trellis-data/
  2026-05-01/                           # day folder: the camera's LOCAL date
    trellis-01_20260501T070000Z.jpg     # the photo (file name = UTC time, hence the Z)
    trellis-01_20260501T070000Z.json    # metadata sidecar (timestamps, camera settings, camera metadata)
    ...
  captures.csv                          # one row per capture
  skipped.csv                           # one row per scheduled photo skipped as dark
  events.csv                            # calibrations, settings changes, pause/resume, clock sets, restarts
  .thumbs/YYYY-MM-DD/                   # small preview images for the web UI (not needed for analysis)
```
The day folder uses the **local** date and the file name the **UTC** time, so a photo taken shortly after local midnight can have the previous UTC date in its name. The fields of the sidecar, `captures.csv`, `skipped.csv` and `events.csv` are described in [USER_MANUAL.md, section 9](USER_MANUAL.md#9-data-reference). Photos and sidecars are written to a temporary file, `fsync`'ed and then renamed, so a power cut never leaves a half-written photo under its final name.

### Option A: download from the web UI (no downtime)

1. Join the hotspot and open `http://10.42.0.1`.
2. On the **Gallery** tab, tap **ZIP** next to a day. You get a file named `<camera_id>_<YYYY-MM-DD>.zip` containing that day's photos and sidecars. On the **Status** tab you can also download **captures.csv**.
3. Copy the ZIP files to the PC and extract them all into one folder per experiment, for example `D:\plantcam\exp-07\`. Each ZIP contains a `YYYY-MM-DD\` folder.

This is convenient for a few days of data. A full day is several hundred MB, so for weeks of data Option B is much faster.

### Option B: pull the microSD card

**⚠ Never pull the card or the power while the Pi is running.** Doing so can corrupt the card and lose data.

1. Shut the Pi down cleanly, either way:
   - **Power button:** press once through the pin hole in the floor (3.7, step 5), **or**
   - join the hotspot from a laptop, run `ssh <username>@10.42.0.1`, then on the Pi `sudo shutdown -h now`.
2. Wait until the green activity LED (visible through the floor hole) stays **off** for at least 10 seconds. Then unplug the power.
3. Remove the microSD card through the floor slot.
4. Put the card in the PC. **⚠** Windows can only read the small `bootfs` partition. The photos are on the Linux (ext4) partition, which Windows can't open natively. Do one of the following:
   - Use a Linux machine, or a Windows tool that can read ext4 (for example, WSL with `wsl --mount` on Windows 11 Pro), **or**
   - Without removing the card, copy the folder over the network from a laptop joined to the hotspot:
     ```powershell
     scp -r <username>@10.42.0.1:trellis-data D:\plantcam\exp-07
     ```
     If you use this method, step 1 isn't needed.
5. If Windows offers to **format** the card when you insert it, click **Cancel**.

If you can't shut down cleanly, use the **Pause schedule** button in the web UI first. Then wait until no capture is in progress (at least 30 seconds after the last capture) before you unplug. This reduces, but doesn't remove, the risk of corruption. The web UI has no shutdown button.

### Storage planning

A full-resolution photo is roughly 3–6 MB, depending on the scene and JPEG quality. At a 10-minute interval for 14 hours a day, that's about 85 photos per day, or roughly 0.5 GB per day. A 64 GB card holds several months. The service keeps a free-space reserve on the card (`storage.min_free_mb`, default 500 MB): below 1 GB free the web UI shows a warning, and below the reserve the camera **stops capturing** and shows the error "Low disk space: … capture skipped". It **never deletes** photos to make room, so copy data off and clear the card between experiments (see [USER_MANUAL.md](USER_MANUAL.md), section 6.7).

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
   This installs NumPy, OpenCV, Pillow, **imageio-ffmpeg** (which bundles its own copy of ffmpeg, so you don't need to install ffmpeg separately) and **Flask** for the review dashboard (`python -m trellis_dashboard`, see [USER_MANUAL.md, section 8.5](USER_MANUAL.md#85-the-dashboard)).

   The commands call `.venv\Scripts\python.exe` directly, so you don't need to "activate" the environment. Activating it can be blocked by the PowerShell execution policy.

### 8.2 Render

Run the renderer from the `desktop` folder:
```powershell
cd desktop
..\.venv\Scripts\python.exe -m trellis_render "D:\plantcam\exp-07" -o "D:\plantcam\exp-07.mp4"
```
The desktop tools aren't a pip-installable package, so always run them from the `desktop` folder (where the `trellis_render` and `trellis_dashboard` folders are).

`INPUT_DIR` is the folder that contains the `YYYY-MM-DD` day folders. It's searched recursively, and `.thumbs` is ignored. By default the renderer:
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

Notes on the options:
- **`--hours HH:MM-HH:MM`** uses the camera's local time from the sidecar files. `--start` and `--end YYYY-MM-DD` limit the date range, and `--every N` keeps every Nth frame.
- **`--deflicker`** has three modes:
  - `smooth` (the default) is best for presentation videos.
  - `flat` normalises every frame to the same overall brightness and colour.
  - `off` leaves the frames untouched.
- **`--no-stabilize`** turns off alignment, for example if the scene has too little static detail to lock onto.
- **`--crop x,y,w,h`** is in **full-resolution photo pixels** (4608×2592 for the CM3, 4056×3040 for the HQ Camera). The crop is applied after stabilisation, then centre-trimmed to the output aspect ratio and scaled to the output size. To find the coordinates, open a photo in an image editor that shows pixel positions. For the sharpest result, use a crop at least as large as the output size.
- **`--size WxH`** changes the output resolution (default `3840x2160`). The frame is centre-cropped to the output's aspect ratio, so **HQ photos (4:3) lose about a quarter of their height in a 16:9 video**. Use `--size 2880x2160` to keep the whole 4:3 frame, or `--crop` to choose which 16:9 band to keep. `--crf` controls quality: lower is better and makes larger files (default 18).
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
| `rpicam-hello --list-cameras` shows **no cameras** | Ribbon reversed or not fully seated; wrong contact side for the 38 mm cable; wrong (15→15) cable | Power off. Reseat both ends (3.2): at the Pi 5, contacts away from the flap; at the camera, contacts toward the PCB; both latches closed. If it still fails, the cable may need opposite-side contacts (3.2, open issue 1). Check the ribbon isn't creased. Run `sudo apt full-upgrade` and reboot. |
| Web UI says the camera isn't available, or the service won't start | Service crashed or the camera is in use | `systemctl status trellis-cam` and `journalctl -u trellis-cam -n 50`. Don't run `rpicam-*` commands while the service is running: only one program can use the camera at a time. Stop it first with `sudo systemctl stop trellis-cam`. |
| **Hotspot not visible** on the phone | Pi not booted yet; hotspot never set up or switched off (`hotspot.sh down`, or over Bluetooth); Wi-Fi country not set | Wait 1–2 minutes after power-on. Switch it on over Bluetooth (5.3), or restart the camera: a Bluetooth "off" only lasts until the next boot. The hotspot is **2.4 GHz** only. Check the power supply: brown-outs cause reboot loops. |
| Bluetooth `on` gives `err:hotspot not set up` | The hotspot was never created | Run `sudo /opt/trellis-cam/hotspot.sh up <ssid> <password>` once (5.2). |
| Photos are **upside down** or mirrored | Flip settings don't match the mounting | In the Pi 5 case, both **Flip horizontally** and **Flip vertically** must be on (the default); for an upright camera without the case, both off (section 6, step 5). |
| Joined the hotspot but no page opens | The phone switched to mobile data or blocked the "no internet" network | Go to `http://10.42.0.1` manually (http, not https). Choose "stay connected" when the phone warns about no internet, or turn mobile data off. |
| **Wrong timestamps** or dates in 1970/last month | No RTC battery and no internet after a power cut; phone clock wrong | Open the web UI from a phone with the correct time. It sets the Pi's clock and shows a notice. For unattended runs, fit the RTC battery and run `install.sh --rtc` (3.6). Check that the time zone was set in Imager (`timedatectl` on the Pi). Frames taken while the clock was wrong keep their wrong timestamps, so write down the affected period. |
| **Flicker** in the video | Auto exposure or white balance still on; changing daylight; lights switching | Run **Calibrate & lock** and keep the lighting constant. Render with `--deflicker smooth` (the default) or `flat`. Use `--hours` to skip dawn and dusk or lights-off periods. |
| **Blurry** photos | Lens film still on; focus locked at the wrong distance; plants grew closer; HQ lens ring drifted | Peel the film off (3.3). Re-aim with live view, then **Calibrate & lock** with the plants in place. On the CM3 you can set Focus to *manual* and adjust **Lens position**: dioptres = 1 / distance in m, so 1.0 = 1 m and 2.0 = 50 cm. On the HQ, refocus by hand and lock the ring (section 10). Wipe condensation off the window. |
| **SD card full**, or captures stopped | Card filled up; below the free-space reserve (`storage.min_free_mb`, 500 MB) the camera stops capturing with a "Low disk space" error and never deletes anything | Download or copy the data, then free up space. Use a larger card, a longer interval, active hours or lower JPEG quality. Check free space with `df -h`. |
| **Overheating**, throttling or random reboots | Closed case in sun or a hot greenhouse; no heatsink; weak power supply | Shade the case. Check `vcgencmd measure_temp` and `vcgencmd get_throttled` (anything other than `throttled=0x0` means trouble). Use the official USB-C supply. Long live-view sessions add heat. If it still throttles, fit the Active Cooler (3.4). |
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
- **Reuse:** the Pi 5, PSU, microSD card (and its data), heatsink, RTC battery, M2.5/M3 screws and inserts, M5 thumb screw and mount, and the 38 mm 22→15-pin cable (the HQ also has a **15-pin** connector; the draft HQ case uses 38 mm).
- **No reinstall:** the software auto-detects the sensor.

### Procedure

1. **Start a new experiment** (new Camera ID or a fresh card) or note the date: frames before and after the swap aren't comparable.
2. **Shut down** (one press of the power button through the floor pin hole), wait for the green LED to stay off, and unplug.
3. **Print the HQ case variant** from [`hardware/case/hq/`](../hardware/case/hq/) and follow [`hardware/case/hq/README.md`](../hardware/case/hq/README.md). In short:
   - the HQ board goes on the inside of the front wall, **connector edge up** (rotated 180°, like the CM3), so `hflip`/`vflip` stay `true`;
   - it's fixed with 4 × M2.5 × 16 pan-head screws through the front face + 4 × M2.5 nuts with a drop of threadlocker (or M2.5 inserts + M2.5 × 6);
   - the case is 8.5 mm wider on the USB-C side, so the socket sits 14.1 mm inside the wall: the USB-C plug's moulded boot must be **at least 14 mm long** (the official 27 W PSU fits; check the 15 W PSU's plug before relying on it);
   - the lid keeps 3 × M3 screws (one now horizontal through the USB-C side wall);
   - the default GoPro mount is on the back (`mount_pos = "back"`; also `bottom` or `quarter20`);
   - a `lens_preset` matches the lens barrel.

   The HQ board is 38 × 38 mm with 4 × Ø2.5 mm holes on a 30 × 30 mm pattern (official drawing RP-008200-DS-1).
4. **Move the Pi 5** (with its heatsink and RTC battery) to the new lid, as in 3.5. Connect the 38 mm cable: Pi 5 end contacts away from the flap; HQ end contacts toward the PCB **(check on your board)**.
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
- **Noise:** multi-frame averaging (`camera.averaging.frames`, off by default) reduces noise by about √N, with exposure locked. Optional RAW/DNG (`camera.raw.enabled`, `every_n`) needs a bigger card (BOM section 6).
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
- **Barrel distortion.** Straight tray edges bow outward, and plants at the edges look smaller. For measurements, photograph the checkerboard (`docs/calibration/checkerboard_9x6_25mm_A4.svg`) once at the working height and undistort (see [CALIBRATION.md](CALIBRATION.md)).
- **Oblique view at the tray edges.** At 30 cm, plants near the edges are seen from the side: leaves overlap neighbours, and taller plants look bigger. Keep the camera centred and the scale bar at plant height.
- The software uses the `imx708_wide` tuning automatically, so no config change is needed. The Wide focuses down to 5 cm.

**For every camera:**
1. **Top-down and centred.** Put the lens directly above the tray centre, with the lens axis perpendicular to the tray. Use a phone spirit-level app on the tray and on the case's front (lens) face until both read level. Centre the tray on the **Grid** in live view. A tilted camera makes the far side smaller and ruins per-pixel measurements.
2. **Measure and record the height** from the front of the lens to the soil surface. You need it to compare runs and to reproduce the framing.
3. **Rigid mount.** Use a GoPro-style clamp on a fixed bar or shelf above the tray, with a short, stiff arm. The case's bottom fingers sit under the lens, so a 90° GoPro joint lets the lens point down. For a hanging mount, re-export with `mount_pos = "back"` (fingers on the lid's back wall). Avoid goosenecks and suction cups (they creep), and add a **safety tether** over plants. Don't clamp metal around the case's bottom corner on the GPIO side (the Wi-Fi antenna is there).
4. **Water.** Facing down, the case's side vents no longer shed drips as designed. Keep it out of irrigation spray, or add a small shield above it. Keep the USB-C plug and cable sideways or down with a drip loop. At 30–40 cm the case is close to the plants, so watering cans and misting will reach it.
5. **Fix the tray position.** Mark the tray corners on the bench with tape, so the tray goes back in exactly the same place after watering.
6. **Scale bar on the tray.** Lay a printed scale bar (`docs/calibration/scale_bars_120mm_A4.svg`) flat on the tray edge **at plant height**, inside the frame, and leave it there for the whole run. Add a colour card in a corner if you compare colour. See [CALIBRATION.md](CALIBRATION.md).
7. **Avoid glare.**
   - **Humidity domes and lids** reflect the lights straight into the lens. Remove them before captures, use active hours to capture when they're off, or angle the lights so their reflection falls outside the frame.
   - **Wet soil and water films** glisten. Use diffuse light (a diffuser, or lights to the sides rather than in line with the camera), and water just after a capture rather than just before.
   - Keep bright fixtures out of the frame and out of the "mirror" position relative to the camera. With the Wide's 102° view at 30 cm, this is harder: check the whole frame.
   - A lens window adds its own reflections. Skip it in a dry room, or use a short matte-black hood.
8. **Check at the end of growth.** Seedlings grow toward the camera, and at 30 cm a 5–10 cm plant is a big change in distance. Check framing and sharpness for the tallest expected plants, and allow for it when you lock focus (focus slightly above the soil).
