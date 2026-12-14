# Trellis Cam: troubleshooting guide

This is the full troubleshooting reference for the Trellis camera (Raspberry Pi Zero 2 W + Camera Module 3, Raspberry Pi OS Bookworm), the phone web UI, the Bluetooth hotspot toggle and the Windows desktop tools. The short table in [`BUILD.md` section 9](BUILD.md#9-troubleshooting) covers the most common problems. This guide covers the same ones in more depth, plus many more.

Most sections follow the same pattern: **symptom → likely cause → how to check → fix**. Error messages are quoted exactly as the software prints them, so you can search this page (Ctrl+F) for the text you see.

Some behaviour on the Pi hasn't been tested on every phone, OS version or hardware revision. Those places are marked **(unverified)**.

**Contents**

- [0. First steps: get a shell and look around](#0-first-steps-get-a-shell-and-look-around)
- [0.5 Locked out: recovering access to the Pi](#05-locked-out-recovering-access-to-the-pi)
- [1. Power and boot](#1-power-and-boot)
- [2. Camera](#2-camera)
- [3. Hotspot and phone connection](#3-hotspot-and-phone-connection)
- [4. Bluetooth hotspot toggle](#4-bluetooth-hotspot-toggle)
- [5. Web UI and live view](#5-web-ui-and-live-view)
- [6. Capture and schedule](#6-capture-and-schedule)
- [7. Time and timestamps](#7-time-and-timestamps)
- [8. Storage and copying photos](#8-storage-and-copying-photos)
- [9. Desktop rendering (`trellis_render`)](#9-desktop-rendering-trellis_render)
- [10. Review dashboard (`trellis_dashboard`)](#10-review-dashboard-trellis_dashboard)
- [11. Case and hardware](#11-case-and-hardware)
- [12. Collecting diagnostics for a bug report](#12-collecting-diagnostics-for-a-bug-report)

**Where things live on the Pi** (`<user>` is the username you chose in Raspberry Pi Imager):

| What | Where |
|---|---|
| Installed application (a copy, not the git checkout) | `/opt/trellis-cam/trellis_cam/` |
| Hotspot script (installed copy) | `/opt/trellis-cam/hotspot.sh` |
| Health check / support bundle script | `/opt/trellis-cam/diagnose.sh` (see 0.1) |
| Capture service unit | `/etc/systemd/system/trellis-cam.service` (runs `python3 -m trellis_cam --config /home/<user>/trellis/config.yaml --port 80`) |
| Configuration | `/home/<user>/trellis/config.yaml` |
| Photos, sidecars, `captures.csv`, `skipped.csv` | `/home/<user>/trellis-data/` (or whatever `data_dir` says) |
| Clock-setting helper and its sudoers rule | `/usr/local/sbin/trellis-set-clock`, `/etc/sudoers.d/trellis-cam` |
| Bluetooth toggle code, config (with PIN), unit | `/opt/trellis-cam/ble/`, `/etc/trellis/ble.conf`, `/etc/systemd/system/trellis-ble.service` |
| Hotspot NetworkManager connection | `trellis-hotspot` (file: `/etc/NetworkManager/system-connections/trellis-hotspot.nmconnection`) |
| Captive-portal DNS rule | `/etc/NetworkManager/dnsmasq-shared.d/trellis-captive.conf` |
| Boot configuration | `/boot/firmware/config.txt` |

> **Remember:** `install.sh` *copies* the code to `/opt/trellis-cam`. If you edit or `git pull` the checkout, nothing changes until you re-run `sudo bash device/install.sh`. Editing files in `/opt/trellis-cam` by hand works, but the next install run overwrites them.

---

## 0. First steps: get a shell and look around

### 0.1 Run the health check first

`install.sh` installs the health-check script as `/opt/trellis-cam/diagnose.sh`. Run it before anything else:

```bash
sudo bash /opt/trellis-cam/diagnose.sh            # full check + support bundle
sudo bash /opt/trellis-cam/diagnose.sh --quick    # faster, fewer checks
sudo bash /opt/trellis-cam/diagnose.sh --no-logs  # leave journal excerpts out of the bundle
sudo bash /opt/trellis-cam/diagnose.sh --out /tmp # write the bundle somewhere else
```

It prints a **PASS / WARN / FAIL** summary covering power and throttling, camera, the service and `/api/status`, data and captures, time and RTC, hotspot, Bluetooth and install integrity. It also writes a redacted support bundle, `trellis-diag-<hostname>-<UTC timestamp>.tar.gz`, to your home folder (the invoking user's home when run with `sudo`). The script is read-only: it never restarts or reconfigures anything. It also runs without `sudo`, with fewer checks. It exits with code 0 if nothing FAILed, 1 otherwise. Start with the FAIL lines, then look up the matching section below.

If `/opt/trellis-cam/diagnose.sh` doesn't exist, your install is older than the script. Run it from the checkout instead (`sudo bash ~/trellis-plant-cam/device/diagnose.sh`), or re-run `install.sh` to update. The manual commands in 0.3 give you the same information.

### 0.2 Getting a shell on the Pi

**Option A: over the camera's hotspot (normal field case).**
1. Join the camera's Wi-Fi (default name `Trellis-<camera_id>`) from a laptop.
2. In PowerShell (Windows) or Terminal (macOS/Linux):
   ```powershell
   ssh <user>@10.42.0.1
   ```
   In hotspot mode the Pi is **always** `10.42.0.1`. `<hostname>.local` usually doesn't resolve over the hotspot, so use the IP.
3. If SSH reports `REMOTE HOST IDENTIFICATION HAS CHANGED` (for example after re-flashing, or because several cameras all use 10.42.0.1), remove the old key and retry:
   ```powershell
   ssh-keygen -R 10.42.0.1
   ```
   Several cameras sharing 10.42.0.1 is normal. Every camera's hotspot uses the same address.

**Option B: on your normal network** (before the hotspot is enabled, or after `hotspot.sh down`): `ssh <user>@<hostname>.local`, or use the IP address from your router's client list.

**Option C: keyboard and screen.** The Pi Zero 2 W needs a **mini-HDMI** cable or adapter and a **USB OTG adapter** (micro-USB to USB-A) for the keyboard. The keyboard goes in the port marked **USB**, not PWR IN. Raspberry Pi OS Lite boots to a text login. This works even when every network is broken.

**Option D: USB Ethernet.** A USB-Ethernet adapter on the **USB** port (via an OTG adapter), plugged into your router. The Ethernet connection works alongside the hotspot. Find the Pi's IP in your router's client list.

### 0.3 The basic checks

Run these on the Pi. Add `sudo` to the `journalctl` commands if you see "No journal files were opened due to insufficient permissions".

| Command | What it tells you |
|---|---|
| `systemctl status trellis-cam` | Should say `active (running)`. `activating (auto-restart)` means the service is crashing and systemd restarts it every 5 s (see 2.1 and 5.1). |
| `journalctl -u trellis-cam -n 100 --no-pager` | The last 100 log lines of the capture service. Errors include `capture failed`, `scheduled capture failed: ...`, `Low disk space: ...` and `skipping slot ...`. |
| `journalctl -u trellis-cam -f` | Follow the log live (Ctrl+C to stop). Useful while you press buttons in the web UI. |
| `journalctl -u trellis-cam -b -1` | Log from the **previous** boot, for example after an unexpected reboot. Only works if the journal is persistent (`journalctl --list-boots` shows more than one boot). |
| `systemctl status trellis-ble` / `journalctl -u trellis-ble -n 100 --no-pager` | Bluetooth toggle service and its log. |
| `rpicam-hello --list-cameras` | Should list `imx708` (the Camera Module 3 sensor). See 2.1. |
| `nmcli device status` / `nmcli connection show --active` | Is `wlan0` connected, and to `trellis-hotspot` (hotspot) or your normal Wi-Fi? |
| `sudo /opt/trellis-cam/hotspot.sh status` | Hotspot active yes/no, autoconnect, SSID, **password** (only shown with `sudo`), captive DNS, connected phones. |
| `vcgencmd get_throttled` | `throttled=0x0` is healthy. Anything else means under-voltage or overheating, now or since boot (see 1.1). |
| `vcgencmd measure_temp` | SoC temperature. |
| `df -h ~/trellis-data` | Free space on the SD card. |
| `timedatectl` | Local time, time zone, `System clock synchronized: yes/no`, and `RTC time` if an RTC is fitted. |
| `curl -s http://127.0.0.1/api/status` | The same status JSON the web UI shows, fetched on the Pi itself. If this works but your phone can't load the page, the problem is the network, not the service. |

### 0.4 Restarting things

```bash
sudo systemctl restart trellis-cam     # capture service + web UI (safe; the schedule resumes)
sudo systemctl restart trellis-ble     # Bluetooth toggle (also clears a PIN lockout)
sudo reboot                            # whole Pi
sudo shutdown -h now                   # before unplugging; wait until the green LED stays off
```

---

## 0.5 Locked out: recovering access to the Pi

### The hotspot is on, but you forgot the password

- **If you can still reach a shell** (keyboard/HDMI, USB Ethernet, or a laptop that's still joined):
  ```bash
  sudo /opt/trellis-cam/hotspot.sh status
  ```
  This prints the password. Without `sudo` it shows "(run with sudo to show)". You can also get it with `sudo nmcli -s -g 802-11-wireless-security.psk connection show trellis-hotspot`.
- **To set a new password**, run `hotspot.sh up` with the SSID **and** the new password (8–63 characters):
  ```bash
  sudo /opt/trellis-cam/hotspot.sh up Trellis-trellis-01 my-new-password
  ```
  Don't pass an empty SSID to keep the old one: an empty SSID resets it to the default `Trellis-<camera_id>`.
- **Using the Bluetooth toggle**: write `<PIN>:off` (section 4). The Pi takes the hotspot down (`nmcli connection down trellis-hotspot`), and NetworkManager can then join a known Wi-Fi network. If the Wi-Fi network you configured in Imager is in range, you can then SSH in at `<hostname>.local` and read the password. The hotspot stays enabled for autoconnect, so it comes back at the next boot. The BLE status never shows the Wi-Fi password.
- **Reading it from the SD card on another computer**: shut down, take out the card, and open the Linux (ext4) partition on a Linux machine or with WSL (see 8.1). The password is the `psk=` line in `etc/NetworkManager/system-connections/trellis-hotspot.nmconnection` (needs root to read). Windows Explorer can't open this partition.

### You can't reach the Pi on any network

Typical cause: the hotspot is off (switched off over Bluetooth, or by the Bluetooth auto-off, see 4.3) and the Pi's normal Wi-Fi network isn't in range.

1. Use the Bluetooth toggle to turn the hotspot **on** (section 4).
2. Or **power-cycle the camera**. Bluetooth only takes the hotspot down until the next boot; it never disables it, so a hotspot that was set up with `hotspot.sh up` (or `install.sh --hotspot`) comes back after a reboot. This does not apply after `hotspot.sh down`, which disables autoconnect.
3. Otherwise use a keyboard and screen, or USB Ethernet (0.2, options C and D).
4. As a last resort, re-flash. Copy the photos off the card first (section 8), then repeat BUILD.md sections 4 and 5.

### Going back to normal Wi-Fi (client mode)

```bash
sudo /opt/trellis-cam/hotspot.sh down
```

This disables the hotspot's autoconnect, removes the captive-portal DNS rule, and asks NetworkManager to reconnect `wlan0` to a known Wi-Fi network. **Your SSH session over the hotspot drops.** Reconnect at `<hostname>.local` on that network. To check which Wi-Fi networks the Pi knows: `nmcli connection show`. To add one: `sudo nmcli device wifi connect "<SSID>" password "<password>"`.

To bring the hotspot back: `sudo /opt/trellis-cam/hotspot.sh up` (the password is kept; the SSID is reset to the default `Trellis-<camera_id>` unless you pass it as the first argument). The hotspot has autoconnect priority 100, so while it is enabled it wins over any known Wi-Fi network at boot.

---

## 1. Power and boot

### 1.1 Under-voltage (lightning bolt), throttling, random reboots

**Symptom:** a lightning-bolt icon on an HDMI screen; random reboots; the hotspot disappears and reappears; captures stop for a while; SD-card errors.

**Likely cause:** a weak power supply, a thin or long USB cable, or a bad micro-USB contact. The Zero 2 W draws more current during 12 MP captures and while streaming live view.

**How to check:**
```bash
vcgencmd get_throttled
journalctl -k | grep -i -E "voltage|throttl"
```
The kernel logs `Undervoltage detected!` (and `Voltage normalised` when it recovers). `get_throttled` returns a bit field:

| Bit (hex) | Meaning |
|---|---|
| `0x1` | Under-voltage **now** |
| `0x2` | ARM frequency capped **now** |
| `0x4` | Throttled **now** |
| `0x8` | Soft temperature limit active **now** |
| `0x10000` | Under-voltage has occurred since boot |
| `0x20000` | Frequency capping has occurred since boot |
| `0x40000` | Throttling has occurred since boot |
| `0x80000` | Soft temperature limit has occurred since boot |

For example, `0x50000` means under-voltage and throttling have both happened since boot. A non-zero low digit (`0x...1`–`0x...f`) means the problem is happening right now.

**Fix:** use the official 5.1 V 2.5 A micro-USB supply (`hardware/BOM.md`), with its fixed cable and no extension. Plug it into **PWR IN**. Avoid phone chargers and USB hubs. If the bits point to temperature rather than voltage, see 11.1.

### 1.2 SD card corruption after a power cut

**Symptom:** the Pi doesn't boot, or boots to an emergency shell; the service fails with `Read-only file system`; files in `trellis-data` are zero bytes or unreadable; the last line of `captures.csv` is cut short.

**Likely cause:** power was removed while the card was being written. The capture service writes each JPEG and JSON to a temporary `.part` file and renames it into place, so you shouldn't get a *half-written file under the final name*. Photos and sidecars are also `fsync`'ed before the rename, so a file that has its final name survives a power cut. A power cut can still hit `captures.csv` mid-line or the thumbnail of the latest photo, and repeated power cuts can damage the filesystem itself.

**How to check:**
```bash
journalctl -k | grep -i -E "mmc|ext4|i/o error"
mount | grep " / "            # look for "ro," = mounted read-only after errors
find ~/trellis-data -name "*.jpg" -size 0
```

**Fix:**
- Raspberry Pi OS checks and repairs the root filesystem at boot. If it keeps failing, shut down, put the card in a Linux machine and run `sudo fsck.ext4 -f /dev/sdX2` (replace `sdX2` with the card's second partition; **double-check the device name**).
- Copy the data off **first** if you can (section 8).
- Delete zero-byte JPEGs together with their `.json` sidecars. The renderer reports unreadable images as `dropped:unreadable` in its report.
- Leftover `.capture-tmp.jpg` or `*.part` files in `trellis-data` come from an interrupted capture. They're safe to delete. The renderer ignores hidden files.
- Prevention: always `sudo shutdown -h now` and wait for the LED to go off before you unplug (BUILD.md 7). Use a high-endurance card. For sites with unreliable mains, consider the UPS option in `hardware/BOM.md`.

### 1.3 Green LED patterns

The Pi Zero 2 W has a single green ACT LED and no red power LED.

| What you see | Meaning |
|---|---|
| LED never lights, nothing happens | No power (check PWR IN, the supply and the cable), or the card has no readable boot partition. |
| Irregular flicker, then mostly off | Normal: the LED shows SD card activity. A burst every capture interval is normal. |
| Repeating pattern of long and short flashes | Firmware boot error code. Count the long, then the short flashes. Common codes: **0 long + 3 short** = generic boot failure; **0 + 4** / **0 + 7** = start file or kernel not found (bad or incomplete image: re-flash); **2 + x** = partition or boot-file read problems (bad card or reader); **4 + 6 / 4 + 7** = power failure. See the official *LED warning flash codes* table in the Raspberry Pi documentation for the full list. |
| Steady on, no hotspot, no SSH after several minutes | The OS probably hung during boot. Connect a screen (0.2, option C) to see where. |

The first boot after flashing takes 2–3 minutes. Later boots take about 1 minute before the hotspot appears.

---

## 2. Camera

> Only one program can use the camera at a time. While `trellis-cam` is running, `rpicam-still`, `rpicam-hello` (preview) or your own Picamera2 scripts will fail with "camera in use" or "pipeline handler in use" errors, and the service may fail if you start them first. Stop the service before testing by hand, then start it again:
> ```bash
> sudo systemctl stop trellis-cam
> rpicam-still -o test.jpg
> sudo systemctl start trellis-cam
> ```
> `rpicam-hello --list-cameras` only lists the cameras, so it usually works even while the service is running.

### 2.1 Camera not detected / service crash-loops at start-up

**Symptom:** `rpicam-hello --list-cameras` says **No cameras available!**; `systemctl status trellis-cam` shows `activating (auto-restart)`; the hotspot is visible but `http://10.42.0.1/` never loads.

The last point matters: the service opens the camera **before** it starts the web server. If the camera can't be opened, there is **no web UI at all**. Only the log shows the reason.

**Likely causes:**
1. Ribbon reversed or not fully seated at either end, or a latch left open.
2. Wrong cable. The Pi Zero has a **22-pin "mini"** connector, so it needs a 22-pin to 15-pin cable. The 15-to-15 cable that comes with some camera boxes doesn't fit.
3. Ribbon creased or damaged, or the camera connector damaged.
4. `camera_auto_detect=1` removed from `/boot/firmware/config.txt`, or a wrong `dtoverlay=` for another sensor.
5. An old OS image. Camera Module 3 needs a current Bookworm image.

**How to check:**
```bash
rpicam-hello --list-cameras
journalctl -u trellis-cam -n 50 --no-pager      # Picamera2's exception text; wording varies by version
dmesg | grep -i -E "imx708|unicam|csi"
grep -E "camera_auto_detect|dtoverlay" /boot/firmware/config.txt
```

**Fix:**
- **Power off first.** Reseat both ends (BUILD.md 3.2). On the Pi Zero end the contacts face **down, towards the board**. On the camera end they face the camera PCB. Both latches must be fully closed. Check that the cable is straight and no bare contacts show.
- Make sure `camera_auto_detect=1` is in `/boot/firmware/config.txt` (it is by default). If you need a manual overlay, use `dtoverlay=imx708` (add `camera_auto_detect=0` in that case).
- `sudo apt update && sudo apt full-upgrade -y && sudo reboot`.
- Try a different cable. The mini cables are cheap and fragile.

### 2.2 `could not configure camera` / CMA memory errors (Pi Zero 2 W)

**Background:** the service configures the camera once with a full-resolution 4608×2592 RGB stream (about 36 MB per buffer) plus a small 1280×720 YUV stream for live view. These buffers come from the kernel's contiguous memory pool (CMA), which is tight on the 512 MB Zero 2 W. The code tries **2 buffers** first (smoother live view) and falls back to **1 buffer** if that fails.

**What the log shows:**
- `camera configuration with buffer_count=2 failed: ...` followed by `camera configured: main=(4608, 2592) lores=(1280, 720) ... buffers=1`. This is **fine**. The fallback worked. Live view may be a little less smooth during captures.
- `camera configuration with buffer_count=1 failed: ...` and then `could not configure camera: ...`. The service crash-loops (as in 2.1, no web UI). The underlying error usually mentions memory allocation or `Cannot allocate memory`.
- The kernel log (`dmesg | grep -i cma`) may show CMA allocation failures.
- Separately, ordinary RAM can run out: each capture copies the frame into normal memory and encodes it with Pillow. Look for `Out of memory: Killed process ... (python3)` in `journalctl -k`.

**Fix (try in order):**
1. Reboot. Fragmented CMA after a long uptime or a crashed camera process is a common cause.
2. Make sure nothing else is using the camera or GPU memory (no `rpicam-*` running, no desktop session).
3. Lower the still resolution in `~/trellis/config.yaml`, for example the 2×2-binned mode, then `sudo systemctl restart trellis-cam`:
   ```yaml
   camera:
     resolution: [2304, 1296]
   ```
   This costs detail, so only do it if nothing else works.
4. **(unverified for this project)** Increase the CMA pool via the display overlay in `/boot/firmware/config.txt`, for example `dtoverlay=vc4-kms-v3d,cma-256`, then reboot. Check the current size with `grep -i cma /proc/meminfo`. A bigger CMA pool leaves less RAM for everything else, so don't overdo it on a 512 MB board.

If a settings change in the web UI triggers this (changing flips or live-view size reconfigures the camera), the UI shows `camera rejected the new settings: ...` and the service restores the previous settings.

### 2.3 Blue tint or red/blue swapped

**Symptom:** green plants look teal or blue, skin or terracotta looks blue, a red object appears blue.

**Likely causes, from most to least likely:**
1. **White balance**, not a swap. Purple or magenta horticultural LEDs, a manual WB locked under different light, or wrong manual `colour_gains`. Colours are *shifted*, but red stays reddish.
2. **NoIR camera variant**. This gives a pink or magenta cast in daylight, not a swap (see `hardware/BOM.md`).
3. **Channel order.** The capture code configures the full-resolution stream as Picamera2 format `BGR888` and hands the array to Pillow as RGB. That relies on Picamera2's documented convention that `BGR888` is stored as `[R, G, B]` in memory. If a Picamera2/libcamera version behaved differently, red and blue in **saved photos** would be swapped.

**How to tell them apart:** the **live view** uses a different path (the YUV stream through a JPEG encoder), so it isn't affected by the channel-order issue. Saved photos, the single-snapshot preview and thumbnails **are** affected. Put something clearly red in front of the camera:
- Red in live view **and** in a captured photo, but with an overall tint → white balance. Fix it with **Calibrate & lock** under the real lighting, or set WB to auto. Use white or high-CRI light where possible.
- Red in live view but **blue** in the captured photo → a genuine channel swap. Please report it with the Picamera2 version (`dpkg -l python3-picamera2`) and a sample JPEG (section 12). There is no config switch for it. Captures made in this state can be fixed afterwards by swapping the R and B channels.

### 2.4 Blurry or soft photos

**Likely causes:** the protective lens film is still on (everything looks hazy); focus locked at the wrong distance; plants grew towards or away from the camera; condensation on the lens or window (11.2); the camera was bumped.

**How to check:** open a full-resolution photo from the Gallery and zoom in. In the sidecar `.json` of a sharp and a blurry frame, compare `metadata.LensPosition` (dioptres = 1 / distance in metres, so 2.0 = 50 cm) and, with focus mode auto, `metadata.AfCycleSuccess`. A `false` value means autofocus failed for that frame (the log also shows `autofocus cycle failed: ...`).

**Fix:**
- Peel off the lens film.
- For research use, **lock focus**: aim with live view, then press **Calibrate & lock** with the plants in place. This sets focus to `manual` at the measured lens position. You can also set *Focus → manual* and type a **Lens position** in Settings. The hint shows the equivalent distance in cm.
- Focus `auto` runs an autofocus cycle before every photo. Over weeks it can hunt onto a leaf in the foreground or onto the background, which makes frames inconsistent. `continuous` behaves similarly.
- If the plants will grow a lot towards the camera, focus slightly closer than the current canopy, or use a smaller aperture equivalent (more distance between camera and plants).

### 2.5 Noisy, grainy or dark images

**Likely cause:** low light with auto exposure raises the analogue gain (noise), or manual exposure was locked when the scene was darker than during the experiment.

**How to check:** sidecar `metadata.AnalogueGain` and `metadata.ExposureTime` (µs). Gain above about 4 means visible noise. The **Status** tab shows "Light (last frame)", which is the mean brightness (0–255) and the lux estimate.

**Fix:**
- Add light. That's the best fix.
- In manual exposure, use a longer exposure and lower gain (for example gain 1.0–2.0). Plants don't move fast, so exposures of 50–100 ms are fine for most timelapses.
- Under mains-powered or PWM LED lighting, horizontal bands or frame-to-frame brightness flicker can appear at short exposures. Use an exposure time that is a multiple of the mains half-period: **10 000 µs** steps for 50 Hz mains, **8 333 µs** steps for 60 Hz.
- Re-run **Calibrate & lock** under the real experiment lighting.

### 2.6 Slow captures

**Expected:** a 12 MP capture on a Zero 2 W takes a few seconds. After a capture request, the code lets settings settle by dropping frames (15 frames after a camera restart, 6 after a settings change). With focus `auto` it also runs an autofocus cycle. It then copies the frame and encodes a quality-93 JPEG in software with Pillow, plus a thumbnail.

**Slower than usual?**
- Focus `auto` adds an autofocus cycle to **every** photo. Locked (`manual`) focus is faster and more consistent.
- Live view running at the same time competes for CPU and memory bandwidth.
- Throttling (1.1, 11.1) slows everything.
- A nearly worn-out or slow SD card. Check `journalctl -k` for `mmc` errors.

Captures never overlap: the service waits until the previous one is finished. Filenames have a 1-second resolution, and the service always waits at least until the next whole second between two captures.

### 2.7 Image upside down or mirrored

**Cause:** the Trellis Cam case mounts the camera upside down (ribbon connector at the top), so the software rotates every image 180° **by default** (`camera.hflip: true` and `camera.vflip: true`). A camera that isn't in the case (bench test, other enclosure) therefore gives upside-down photos, and a camera in the case gives upside-down photos if both flips were turned off.

**Fix:** in **Settings**, set **Flip horizontally** and **Flip vertically** to match your mounting: both on for the case, both off for an upright camera. Only one of them on gives a mirror image. Photos already taken keep their orientation; the renderer doesn't rotate them.

---

## 3. Hotspot and phone connection

### 3.1 Hotspot SSID not visible

**Likely causes and checks:**

| Cause | How to check | Fix |
|---|---|---|
| Pi still booting | Wait 1–2 minutes after power-on. | — |
| Hotspot not set up, switched off with `hotspot.sh down`, or switched off over Bluetooth (manually, or by the **auto-off** 30 min after it was switched on over Bluetooth with no phone connected, see 4.3) | `sudo /opt/trellis-cam/hotspot.sh status` → `Hotspot active: no`. `Autoconnect: no` means `hotspot.sh down` was used; after a Bluetooth off it stays `yes`. `journalctl -u trellis-ble \| grep -E "auto-off\|command"` | Turn it on over Bluetooth, power-cycle the camera (after a Bluetooth off), or `sudo /opt/trellis-cam/hotspot.sh up`. |
| **Wi-Fi country not set**. An access point won't start (or only uses a restricted channel set) without a regulatory country. `hotspot.sh up` warns: `warning: Wi-Fi country is not set (iw reg: '00'). If the hotspot does not appear, run: sudo raspi-config nonint do_wifi_country <CC> ...` | `iw reg get` (look for `country 00` or none) | `sudo raspi-config nonint do_wifi_country NL` (your two-letter code), or `HOTSPOT_COUNTRY=NL /opt/trellis-cam/hotspot.sh up`. Run it **without** `sudo`, because the script re-runs itself with sudo and passes `HOTSPOT_COUNTRY` through. Then reboot. |
| Wi-Fi blocked | `rfkill list` shows `Soft blocked: yes` for wlan | `sudo rfkill unblock wifi` (`hotspot.sh up` also does this). |
| Phone set to 5 GHz only, or an old or odd Wi-Fi setting | The hotspot is **2.4 GHz only** (band bg, channel 6, WPA2-PSK/CCMP). | Let the phone use 2.4 GHz. Test with another phone or laptop. |
| Under-voltage reboot loop | 1.1 | Better supply. |
| NetworkManager failed to start the AP | `journalctl -u NetworkManager -b \| grep -i -E "trellis-hotspot\|ap\|fail"` and `nmcli connection up trellis-hotspot` (prints the reason) | Re-run `sudo /opt/trellis-cam/hotspot.sh up`. It re-applies every setting. |

### 3.2 Joined the hotspot, but the captive-portal page doesn't pop up

**How it works:** the hotspot's DNS answers **every** name with 10.42.0.1. Phones check for internet by fetching a known URL (Apple `/hotspot-detect.html`, Android `/generate_204`, Windows `/connecttest.txt`, and so on). The camera's web server redirects these to `http://10.42.0.1/`, so the phone shows its "sign in to network" sheet with the camera page. Requests from the hotspot for any other host name are redirected to the UI as well.

**Why it might not pop up (unverified: behaviour varies by OS version and vendor):**
- The phone already remembers this network as "no internet" or "don't check".
- Android **Private DNS** (DNS-over-TLS) set to a specific provider bypasses the Pi's DNS. Set it to *Automatic* or *Off* while setting up.
- A VPN app or iCloud Private Relay is active.
- The phone checks over HTTPS. The camera only serves HTTP, so the check simply fails.
- The trellis-cam service isn't running (2.1). The captive check then gets no answer at all.

**Fix:** open a browser and type **`http://10.42.0.1/`** in full, including `http://`. Some browsers upgrade to `https://` on their own ("HTTPS-Only" / "Always use secure connections"), which fails because nothing listens on HTTPS. Allow the HTTP page when the browser asks, or turn that setting off for this site.

### 3.3 Android: "No internet", page won't load, or it uses mobile data

**Symptom:** Android shows "Wi-Fi has no internet access" or "Connected, no internet", and the page times out or loads something from the internet instead.

**Cause:** the hotspot has no internet by design. Android may prefer mobile data for traffic, or disconnect from a network without internet.

**Fix:** when Android asks, choose **keep the Wi-Fi connection / use this network without internet** (wording varies by vendor). If it doesn't ask, **turn mobile data off** while you use the camera. Use `http://10.42.0.1/`, not a host name.

### 3.4 iPhone / iPad: "No Internet Connection" and the captive sheet

The iOS captive-portal sheet is a limited mini-browser:
- **Downloads** (ZIP, captures.csv, full-size images) generally don't work inside it.
- The MJPEG live stream may not display. The UI then switches to refreshed snapshots automatically (5.2).
- If you tap **Cancel** in the sheet, iOS may offer to use the network without internet. Choose that option to stay joined (wording varies by iOS version) (unverified on all iOS versions).

**Fix:** after joining, open **Safari** and go to `http://10.42.0.1/` for full functionality.

### 3.5 Page won't load at 10.42.0.1

Work through this list:
1. Are you actually on the camera's Wi-Fi? Check the phone's Wi-Fi settings. Phones often silently rejoin a known network that has internet.
2. Is the address exactly `http://10.42.0.1/`? Not https, and no `:8080`. The service is started with `--port 80`. The `web.port: 8080` in `config.example.yaml` only applies when you run `python3 -m trellis_cam` by hand without `--port`.
3. Is the service running? Over SSH run `systemctl status trellis-cam` and `curl -s http://127.0.0.1/api/status`. If the service is crash-looping, read the log (2.1, 2.2, 5.1).
4. Did the phone get an address? `sudo /opt/trellis-cam/hotspot.sh status` lists DHCP leases under "Connected clients". The phone's Wi-Fi details should show an IP of `10.42.0.x`.
5. Mobile data or VPN interference (3.3).
6. Is something else on port 80? `sudo ss -ltnp | grep ':80 '`. Only `python3` (trellis_cam) should be listening. Another web server (nginx, lighttpd) blocks the service with `Address already in use`.

### 3.6 Hotspot and normal Wi-Fi at the same time

**Not supported on the Pi Zero 2 W.** It has one Wi-Fi radio (`wlan0`), and running an access point plus a client connection on it isn't reliable. Hotspot mode **replaces** client mode. While the hotspot is up the Pi has **no internet and no NTP time sync** (which is why the web UI sets the clock from your phone, section 7).

To get internet temporarily (for `apt` updates or `git pull`): `sudo /opt/trellis-cam/hotspot.sh down` → do the update over your normal Wi-Fi → `sudo /opt/trellis-cam/hotspot.sh up`. Alternatively, a USB-Ethernet adapter on the OTG port works alongside the hotspot.

### 3.7 Live view or downloads are slow over the hotspot

The hotspot is 2.4 GHz with a small on-board antenna inside a plastic case. Expect a few MB/s at best. Stand close to the camera, keep the case out of metal enclosures, stop live view while downloading, and disconnect any BLE connection once the hotspot is up (4.6).

---

## 4. Bluetooth hotspot toggle

The `trellis-ble` service (installed by default; `install.sh --no-ble` skips it) lets a phone turn the hotspot on and off over Bluetooth Low Energy. Full protocol details are in [`device/ble/README.md`](../device/ble/README.md).

### 4.1 The camera isn't advertising / nRF Connect can't find it

**How to check:**
```bash
systemctl status trellis-ble
journalctl -u trellis-ble -n 100 --no-pager
sudo bluetoothctl show                     # Controller present? "Powered: yes"?
rfkill list                                 # Bluetooth soft/hard blocked?
dmesg | grep -i blue
sudo python3 /opt/trellis-cam/ble/trellis_ble.py --config /etc/trellis/ble.conf --check-config
```

**Log messages and what they mean:**

| Log line | Meaning / fix |
|---|---|
| `advertising as 'Trellis-...', service a5520001-...` | Working. Look for that name, possibly shortened, for example `Trellis-` (see below). |
| `no BLE adapter with GattManager1 + LEAdvertisingManager1 found` | No Bluetooth controller. Check `sudo bluetoothctl show`, make sure `/boot/firmware/config.txt` has **no** `dtoverlay=disable-bt`, and run `sudo systemctl enable --now hciuart bluetooth`. Then `sudo systemctl restart trellis-ble`. |
| `RegisterAdvertisement failed (...); retrying without LocalName` | BlueZ rejected the name, and the advertisement is retried without it. The device then shows as an unnamed device with service `a5520001-...`. In nRF Connect, filter by that UUID. |
| `RegisterAdvertisement failed: ...` / `RegisterApplication failed: ...` | BlueZ refused. Try `sudo systemctl restart bluetooth trellis-ble`, and check that no other program registered too many advertisements. |
| `bluetoothd went away; exiting so systemd restarts us` | Bluetooth restarted. The service restarts on its own after 5 s. |
| `config error: ...` (for example `pin must be 4-16 letters/digits`, `missing [ble] section`) | Fix `/etc/trellis/ble.conf`, then `sudo systemctl restart trellis-ble`. |
| `missing D-Bus bindings (...); run: sudo apt install python3-dbus python3-gi` | Re-run `sudo bash device/ble/install_ble.sh`. |

**The name looks wrong:** a BLE advertisement only has 31 bytes. The 128-bit service UUID uses most of them, so BlueZ shortens the name, for example to `Trellis-` or `Trellis-t`. The full name (`Trellis-<hostname>`, or just the hostname if it already starts with "trellis") appears after you connect. In nRF Connect, filter the scanner by name "Trellis".

**Phone-side:** Android needs Bluetooth **and** Location / "Nearby devices" permission for the app or Chrome. Stand within a few metres. If the phone was paired before a re-flash (only with `encryption = yes`), "forget" the device on the phone.

### 4.2 Wrong PIN, lockout, and finding the PIN

- The PIN is in `/etc/trellis/ble.conf` (root-only): `sudo grep '^pin' /etc/trellis/ble.conf`. It's also printed at the end of `install.sh` / `install_ble.sh`. It is deliberately **not** in `config.yaml`, because the web UI serves that file to every hotspot client.
- New random PIN: `sudo bash device/ble/install_ble.sh --new-pin`. Your own PIN: `--pin 4711` (4–16 letters/digits).
- Write format: `<PIN>:on`, `<PIN>:off` or `<PIN>:toggle`, as **UTF-8 text**, to characteristic `a5520002-27c6-44ee-8979-b973bc7a8973`. In nRF Connect choose **TEXT** (Android) or **UTF8** (iOS), not "Byte Array".
- Read the **Result** characteristic `a5520004-...` to see what happened. The write itself only returns a generic error.

| Result | Meaning |
|---|---|
| `pending:on` → `ok:on` | Accepted. The hotspot starts within about 5–15 s. |
| `err:pin (4 left)` | Wrong PIN, 4 tries left before a lockout. |
| `err:pin, locked 61s` / `err:locked 57s` | Locked out. **All** writes are refused, even with the right PIN, until the time runs out. |
| `err:format` | Not `<PIN>:on/off/toggle`, or not UTF-8 text. |
| `err:busy` | A previous command is still running. Wait about 15 s. |
| `err:hotspot not set up (run hotspot.sh up)` | The `trellis-hotspot` connection doesn't exist yet. Bluetooth only switches an existing hotspot on and off; it never creates one. Set it up once over SSH (4.5). |
| `err:still off` / `err:<message>` | `nmcli connection up/down trellis-hotspot` failed. See `journalctl -u trellis-ble` (`hotspot on failed: ...`) and section 3.1. |
| `auto-ok:off` | The auto-off timer turned the hotspot off (4.3). |

**Lockout timing (defaults):** after **5** wrong PINs, all writes are refused for **60 s**. Each further lockout doubles the time (120 s, 240 s, ...) up to **1 hour**. A correct PIN resets the counter. The lockout is global, not per phone, because phones rotate their BLE addresses. Someone in range can therefore lock you out by spamming wrong PINs. To clear a lockout immediately: `sudo systemctl restart trellis-ble` (needs a shell).

### 4.3 The hotspot turns itself off ("auto-off")

**This is by design.** With the default `auto_off_minutes = 30` in `/etc/trellis/ble.conf`, the BLE service turns the hotspot off after **30 minutes with no Wi-Fi client connected**, but **only if the hotspot was switched on over Bluetooth**. A hotspot that is on at boot (`install.sh --hotspot` or `hotspot.sh up`) is never switched off automatically. Auto-off runs `nmcli connection down trellis-hotspot`, the same as a manual `off`. It does **not** disable autoconnect, so the next boot (or a power cycle) brings the hotspot back (unless autoconnect was already turned off with `hotspot.sh down`). Until then NetworkManager may join a known Wi-Fi network in range.

**How to check:** `journalctl -u trellis-ble | grep -E "auto-off|command"` shows lines such as `auto-off: no Wi-Fi clients for 30 min` and `command off -> ok:off`.

**Fix:**
- Turn the hotspot on again over BLE, or power-cycle the camera.
- To stop Bluetooth-started hotspots from switching off, set `auto_off_minutes = 0` in `/etc/trellis/ble.conf` and run `sudo systemctl restart trellis-ble`.
- If you don't use BLE at all: `sudo systemctl disable --now trellis-ble` (or install with `install.sh --no-ble`).

Capturing isn't affected: photos are taken whether the hotspot is on or off.

### 4.4 Web Bluetooth page (`toggle.html`) doesn't work

| Symptom | Cause / fix |
|---|---|
| "**Web Bluetooth is not available in this browser.**" | iOS Safari (and Firefox) don't support Web Bluetooth. On iPhone use the *Bluefy* browser or nRF Connect. On Android and desktop use Chrome or Edge. |
| Same message in Chrome on Android, or the Connect button does nothing | Web Bluetooth needs a **secure context**: `https://`, `http://localhost`, or a local file on desktop. A downloaded file opened on Android often goes through `content://`, which may not count. Host `toggle.html` on any HTTPS static host and bookmark it. |
| Can't load the page in the field | The page isn't an offline app. It needs mobile data or an already-open tab. The camera's own `http://10.42.0.1/` can't host it: that isn't HTTPS, and it's unreachable while the hotspot is off. |
| "No camera selected." | You closed Chrome's device chooser. Tap Connect again and pick `Trellis-...`. |
| "Connection failed: ..." | Out of range, Bluetooth off, missing Location / Nearby-devices permission, or another phone is already connected. Disconnect the other phone and retry. |
| "Enter the PIN first (printed by install_ble.sh)." | The PIN field is empty or not 4–16 letters/digits. |

### 4.5 BLE "on" fails, or you don't know the hotspot password

Bluetooth never creates the hotspot or changes its password: it only starts the existing `trellis-hotspot` connection. If the hotspot was never set up (for example `install.sh` without `--hotspot`), `on` fails with `err:hotspot not set up (run hotspot.sh up)`. Set it up once over SSH or a keyboard with `sudo /opt/trellis-cam/hotspot.sh up <ssid> <password>` before you go into the field (note: this turns the hotspot on and replaces normal Wi-Fi straight away). If you've forgotten the password, read it with `sudo /opt/trellis-cam/hotspot.sh status` or set a new one (0.5).

### 4.6 Bluetooth and Wi-Fi share one radio

On the Zero 2 W, Wi-Fi and Bluetooth share a single 2.4 GHz chip and antenna. They work together, but an active BLE connection can reduce Wi-Fi throughput (live view) and make both links flakier at range. **Disconnect BLE once the hotspot is on**, and stand near the camera. If the phone drops the BLE link while the hotspot switches, just reconnect. The command still completes on the Pi.

---

## 5. Web UI and live view

### 5.1 "Cannot reach the camera: ..." / service won't start

- `Cannot reach the camera: ...` in the UI means the phone can't reach the web server at all. See 3.5.
- The service refuses to start with a bad config. The log shows `invalid configuration in /home/<user>/trellis/config.yaml: <reason>` (the reasons are the same validation messages as in 5.4), or a YAML parse error if you broke the syntax while editing by hand. Fix the file (indentation uses spaces, not tabs), or move it aside to get defaults back: `mv ~/trellis/config.yaml ~/trellis/config.yaml.bad && sudo systemctl restart trellis-cam`. A missing config is recreated from defaults. Your photos aren't touched.
- `Camera error: <message>` (red banner) / the **Error** line on the Status tab shows the **last** capture error, for example `Capture failed: ...`, `Saving capture failed: ...` or `Low disk space: ...`. It clears after the next successful capture.

### 5.2 Live view: frozen, slow, or stops

| Symptom | Cause / fix |
|---|---|
| "**Live view stopped after 10 minutes.** Tap Start live view to continue." | Deliberate. The page stops the stream after 10 minutes so a forgotten phone doesn't keep the camera busy and the Pi warm. The server also cuts any stream after 15 minutes. Tap the button again. |
| Stops when you switch tabs or lock the phone | Deliberate. It resumes when you come back to the Live tab. |
| "Live stream unavailable in this browser — showing refreshed snapshots instead." | The browser (often the captive-portal sheet or an in-app browser) can't show the MJPEG stream, so the page polls single full-sensor snapshots. These are slower (each one waits for settling frames on the camera). Open the page in a normal browser (3.4). |
| Very low frame rate or long lag | 2.4 GHz link at range, BLE connected at the same time (4.6), the phone far away, or a capture in progress. Live view pauses briefly while a 12 MP frame is captured. If the log says `live encoder mjpeg failed to start: ...` and then `live view started (jpeg encoder ...)`, the hardware MJPEG encoder couldn't start and the much slower software JPEG encoder is in use. A service restart or reboot usually restores the hardware encoder. |
| Image freezes on one frame | When no new frame arrives for 2 s, the server repeats the last one to keep the connection alive. A frozen picture therefore means the camera stopped delivering frames. Check `journalctl -u trellis-cam` for camera errors. If needed, `sudo systemctl restart trellis-cam`. |
| Live view and photo framing differ slightly | Live view is a 1280×720 scaled stream of the same 16:9 field of view. It should match. If it doesn't, report it. |

Live view doesn't stop scheduled captures. They still run while you watch.

### 5.3 Preview errors

`Preview failed: <message>` (HTTP 503) comes from `/api/preview.jpg` (the snapshot fallback). `camera not configured` means the camera failed to start (2.1, 2.2). Other messages come from Picamera2. Check the log.

### 5.4 Settings rejected

The settings page shows **"Not saved: <message>"**. The messages come from the service's validation. Common ones:

| Message | Fix |
|---|---|
| `Please fill in: <field>` | A number field is empty (checked in the browser). |
| `camera_id must be 1-64 characters of letters, digits, '.', '_' or '-' (it is used in file names); got '...'` | No spaces or other special characters, and it can't start with `.`, `_` or `-`. |
| `schedule.interval_seconds must be >= 10, got 5` | Minimum interval is 10 s. |
| `schedule.active_hours: invalid time '...', expected HH:MM` | Use 24-hour `HH:MM`. |
| `camera.jpeg_quality must be <= 100, got ...` | Range 1–100. |
| `camera.exposure.analogue_gain must be >= 1.0, got ...` | Range 1.0–64 (the IMX708 sensor itself tops out around 16; higher values are digital gain). |
| `camera.white_balance.colour_gains must be > 0` | Both gains must be positive. |
| `camera.focus.lens_position must be <= 32.0, got ...` | Dioptres, 0 = infinity. Realistic values are 0–10. |
| `unknown setting '...'` | Only happens with hand-written API calls or a stale page. Reload the page. |
| `camera rejected the new settings: ...` | The camera couldn't apply them (often CMA memory after a resolution or flip change, see 2.2). The old settings are restored. |
| `Calibration failed: calibration returned no usable values` | The camera returned no exposure, WB or focus data. Check the log. Try again after the camera has been running for a few seconds. |

Settings saved from the UI are written to `~/trellis/config.yaml`. Comments you added to that file by hand are **lost** when the UI saves it, because the file is rewritten.

### 5.5 ZIP download problems

The **ZIP** button streams the day's photos and sidecars as an uncompressed (stored) ZIP named `<camera_id>_<YYYY-MM-DD>.zip`. It's built on the fly, so:
- **There's no total size or progress percentage** in the browser. A full day can be several hundred MB and take minutes over the hotspot.
- **If the download is interrupted** (phone sleeps, you walk out of range), the file is truncated and won't open ("invalid" / "unexpected end of archive"). Download it again and keep the phone awake and close to the camera. For many days of data, use `scp` or the SD card instead (section 8).
- **It doesn't work inside the iOS captive-portal sheet.** Use Safari (3.4).
- **macOS Archive Utility** (double-clicking the ZIP) sometimes fails on streamed ZIP files like these, especially large ones that use ZIP64 extensions (unverified: depends on macOS version and archive size). If it reports an error, extract in Terminal with `unzip <file>.zip` or use a third-party extractor. Windows Explorer and 7-Zip handle these files.
- The ZIP contains the `.jpg` and `.json` files of that day only. `captures.csv` is a separate download on the Status tab. `skipped.csv` and the thumbnails aren't included.

---

## 6. Capture and schedule

### 6.1 No photos are being taken

Open the **Status** tab and check these in order:

| Status line | What to look for |
|---|---|
| **Schedule** | `PAUSED` → press **Resume schedule** (the button says "Pause schedule" when it's running). In config: `schedule.enabled: true`. |
| **Active hours** | `06:00–22:00 (outside window)` → no captures until the window opens. Active hours use the **Pi's local time zone** (7.4). `start == end` means "always". |
| **Next capture** | Should be at most one interval away. If it is much further away than one interval, see 6.3. |
| **Skipped (dark)** | A rising count means frames were taken but **discarded as dark** (6.2). |
| **Disk free** | Captures stop below `storage.min_free_mb` (default 500 MB) (6.4). |
| **Error** | The last capture error (5.1). |

Also check the log: `journalctl -u trellis-cam -n 100 --no-pager | grep -E "captured|skipped|failed|skipping"`.

Scheduled times are aligned to the clock: with a 600 s interval, photos are taken at hh:00, hh:10, hh:20 and so on. Alignment counts from the Unix epoch in UTC, so intervals that don't divide evenly into an hour or a day (for example 7 minutes) give irregular-looking clock times. That's expected.

### 6.2 Dark-frame skipping too aggressive (or not aggressive enough)

**How it works:** for every **scheduled** shot (never for **Capture now**), the camera takes the photo, then measures its mean brightness (0–255) and reads the camera's lux estimate. The frame is **thrown away** if brightness < `min_brightness` (default 10) **or** lux < `min_lux` (default 5). The skip is logged in `trellis-data/skipped.csv` (columns `timestamp_utc, timestamp_local, reason, brightness, lux, exposure_time_us, analogue_gain`) and in the journal as `skipped dark frame (lux 3.20 < 5)`.

**Symptom:** frames missing while the lights were on; gaps in the timeline; the **Skipped (dark)** counter rising during the day.

**How to check:**
- Status tab → **Light (last frame)**: for example `brightness 42.5, 3.1 lux`. Compare it with the thresholds. The Settings page shows the same hint under the dark-skip fields: "*A photo counts as dark if it is below EITHER threshold.*"
- `tail ~/trellis-data/skipped.csv` and look at the `reason` column: was it brightness or lux?
- Take a **Capture now** with the lights on and with them off, and compare the brightness and lux values for each.

**Fix (Settings → "Skip scheduled photos when it's dark"):**
- Dim scene where the **lux** test fires while the lights are on: set **Min. light (lux)** to `0` (disables the lux test) and rely on brightness. The lux figure is the camera's estimate and isn't calibrated against a real lux meter.
- A deliberately dark scene (black background, locked low exposure): lower **Min. brightness**.
- Night frames still being kept: raise the thresholds slightly. Under **auto** exposure the camera brightens a dark scene, so the **lux** test is the one that catches darkness there.
- Don't want any skipping: untick the checkbox. You can still drop dark frames later on the desktop with `--min-brightness`.

The **Skipped (dark)** counter shown in the UI resets when the service restarts. `skipped.csv` is the permanent record.

### 6.3 Missed slots after a clock jump

**Symptom:** the log shows `skipping slot 2026-05-01T07:10:00Z: 312 s late (clock jump?)`.

**Cause:** the system clock jumped **forward** while the scheduler was waiting. This is typical when the phone sets the clock (7.2) or NTP syncs after boot. A slot that is more than 60 s late is skipped rather than taken at the wrong moment. Normal capturing resumes at the next slot. This is expected and harmless.

**The opposite case: the clock jumps *backwards*** (the Pi was ahead and gets corrected). The scheduler notices this (log: `clock moved backwards by N s; rescheduling` or `clock moved backwards while waiting; rescheduling`) and plans the next slot from the new time, so capturing carries on without a restart. Photos taken in the repeated period can collide with existing names (6.5).

### 6.4 Low disk space

- At under 1 GB free, the UI shows a yellow warning: **"Low disk space: N MB free on the SD card."** Captures continue.
- Below `storage.min_free_mb` (default 500 MB), every capture is refused with **"Low disk space: N MB free (minimum 500 MB) - capture skipped"** (UI error banner and journal). **Nothing is deleted automatically.**
- Fix: copy the data off (section 8), then delete old day folders on the Pi, for example `rm -r ~/trellis-data/2026-05-0[1-9] ~/trellis-data/.thumbs/2026-05-0[1-9]` after you've **checked the copy**. Longer term: a larger card, a longer interval, active hours, or a lower JPEG quality. See the storage table in `hardware/BOM.md`.

### 6.5 What `_2` at the end of a filename means

Files are named `<camera_id>_YYYYMMDDTHHMMSSZ.jpg` (UTC time). Because the service never takes two frames in the same second, a name only exists already if the **clock went backwards**, for example after a power cut without an RTC (the clock restarts from the last saved time, see 7.1). The new photo is then saved as `..._2.jpg` (`_3`, ...) instead of overwriting, and the log shows `file <name> exists; using suffix _2`.

`_2` files therefore mark a period when the **timestamps are wrong**. Note the period in your lab notebook. The renderer sorts by the sidecar timestamp, so such frames can end up in the wrong position in a video.

### 6.6 Where things are stored

```
trellis-data/
  2026-05-01/                                   # folder = Pi's LOCAL date
    trellis-01_20260501T070000Z.jpg             # name = UTC time
    trellis-01_20260501T070000Z.json            # sidecar: timestamps, ntp_synced, settings, camera metadata
  .thumbs/2026-05-01/...                        # web-UI thumbnails
  captures.csv                                  # one row per kept photo
  skipped.csv                                   # one row per dark-skipped slot
```

Because the folder uses the local date and the name uses UTC, a photo taken at 00:30 local time in UTC+2 sits in the `05-01` folder but has `20260430T223000Z` in its name. That's expected.

---

## 7. Time and timestamps

### 7.1 Wrong dates or times after a power cut (no RTC)

**Cause:** the Pi Zero 2 W has no clock battery. In hotspot mode it also has no internet for NTP. After a power cut it restarts from the time `fake-hwclock` last saved (roughly hourly and at a clean shutdown). The clock is then **behind** by about the length of the outage, until someone opens the web UI from a phone or the Pi gets NTP.

**How to check:**
- Status tab → **Pi clock**: `... (not NTP synced)` with a time that doesn't match your phone.
- On the Pi: `timedatectl`, `date`.
- Afterwards: sidecars have `"ntp_synced": false`. In hotspot mode that's **always** the case, so on its own it doesn't prove the time was wrong. Look for jumps in `captures.csv` timestamps, and for `_2` filenames (6.5).

**Fix:** open the web UI from a phone whose own clock is correct. It sets the Pi clock automatically (7.2). For unattended experiments, fit the **DS3231 RTC** (7.3). Frames taken while the clock was wrong **keep** their wrong timestamps. Write down the affected period.

### 7.2 Phone time sync didn't apply

Each time the page loads, it compares the Pi's clock with the phone's clock once. It only tries to set the Pi's clock if the Pi is **not NTP-synced** and differs by **more than 5 s**. Possible notices:

| Notice | Meaning |
|---|---|
| "The Pi clock was off by N s and has been set from this phone's clock. Check your phone shows the correct time." | Worked. |
| "The Pi clock is not NTP-synced, but it agrees with this phone (within 5 s)." | Nothing to do. |
| "Pi clock is not NTP-synced and differs from this phone by N s. Clock is NTP-synchronised; not changed." | NTP synced between the status check and the request. The NTP time is used. |
| "... Clock setting skipped (mock camera or non-Linux host)." | You're running the service in `--mock` mode or not on a Pi. |
| "Pi clock is off by N s and could not be corrected: Phone clock looks wrong; refusing to set.. Photo timestamps will be wrong." | The phone's clock is before 2024-01-01. Fix the phone's date. |
| "... could not be corrected: Could not set clock: sudo: a password is required ..." | The sudoers rule is missing. `install.sh` printed `warning: sudoers rule failed validation; clock setting from the UI will not work`, or the service runs as a different user than the rule allows. Re-run `sudo bash device/install.sh`, then check `sudo cat /etc/sudoers.d/trellis-cam`. |
| "... could not be corrected: Could not set clock: clock is NTP-synchronised; not changing it" | The helper refuses to override NTP. That's correct behaviour. |
| "... could not be corrected: Could not set clock: implausible epoch" / "epoch must be an integer" | The helper's input check. Shouldn't happen from the UI. Report it. |

The check only runs **once per page load**. Reload the page to retry. Don't add `NoNewPrivileges=` to `trellis-cam.service`: that would block the `sudo` call.

**Set the clock by hand from a Windows PC** joined to the hotspot (PowerShell; the `$(...)` part runs on the PC and inserts the PC's current time):
```powershell
ssh <user>@10.42.0.1 "sudo /usr/local/sbin/trellis-set-clock $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())"
```

### 7.3 RTC (DS3231) not detected or not used

**Setup:** `sudo bash device/install.sh --rtc` adds `dtparam=i2c_arm=on` and `dtoverlay=i2c-rtc,ds3231` to `/boot/firmware/config.txt` and installs `hwclock`. **A reboot is needed.** Wiring: 3.3 V (pin 1), SDA (pin 3), SCL (pin 5), GND (pin 6), see BUILD.md 3.6.

**How to check:**
```bash
ls /dev/rtc*                               # expect /dev/rtc0
dmesg | grep -i rtc                        # expect "rtc-ds1307 1-0068: registered as rtc0" (DS3231 uses the ds1307 driver)
sudo hwclock -r                            # read the RTC
timedatectl                                # shows "RTC time"
sudo apt install -y i2c-tools && sudo i2cdetect -y 1   # 68 = chip found, UU = chip found and claimed by the driver
```

| Finding | Fix |
|---|---|
| No `/dev/rtc0`, nothing at 0x68 | Wiring (SDA and SCL swapped, loose header contact), or the module is unpowered. Power off and check. Use 3.3 V, not 5 V. |
| `0x68` shown but not `UU`, no `/dev/rtc0` | Overlay not loaded. Check that both lines are in `/boot/firmware/config.txt` and that you rebooted. |
| `hwclock -r` gives an error or a date in 2000 | RTC never set, or the coin cell is flat or missing. Set the time (phone sync or NTP), then `sudo hwclock -w`. |
| RTC correct, but the system time after a power cut is still wrong | With the overlay loaded, the kernel RTC driver sets the system clock from the DS3231 at boot. `install.sh --rtc` leaves `fake-hwclock` installed as a fallback; it normally only moves the clock forward to its last saved time, so it shouldn't override a correct RTC **(unverified on this hardware)**. Test it: power off without network for a few minutes, boot, compare `date` with `sudo hwclock -r`. If they differ, `sudo hwclock -s` copies RTC → system; if it keeps happening, `sudo apt purge fake-hwclock` and test again. |

The phone sync writes the corrected time to the RTC too (`hwclock -w`), so the RTC stays right. An RTC-backed clock still counts as **not NTP-synced**, so the web UI keeps checking it against the phone. That's harmless: within 5 s it does nothing.

### 7.4 Times are off by whole hours

**Cause:** the Pi's **time zone** is wrong (often UTC because it wasn't set in Imager). Filenames are always UTC, so they're fine. But active hours, day-folder names, `timestamp_local` in sidecars and the renderer's `--hours` all use the Pi's local time.

**Fix:** `sudo timedatectl set-timezone Europe/Amsterdam` (your zone; list them with `timedatectl list-timezones`), then `sudo systemctl restart trellis-cam` so the service picks it up. Frames taken before the change keep their old local times.

---

## 8. Storage and copying photos

### 8.1 Windows can't read the SD card

**Symptom:** Windows only shows a small `bootfs` drive, or offers to **format** the card. **Click Cancel. Never format it.**

**Cause:** the photos are on the Linux **ext4** partition, which Windows can't read natively.

**Options (best first):**
1. **Don't remove the card.** Copy over the hotspot from a laptop:
   ```powershell
   scp -r <user>@10.42.0.1:trellis-data "D:\plantcam\exp-07"
   ```
   This includes `.thumbs`, `captures.csv` and `skipped.csv`. Over 2.4 GHz this can take a long time for weeks of data. Alternatively, run `hotspot.sh down` and copy over your faster normal network, using `<hostname>.local` instead of 10.42.0.1.
2. **Web UI ZIP per day** (5.5): fine for a few days.
3. **WSL on Windows 11:** `wsl --mount \\.\PHYSICALDRIVE<N> --partition 2` (find N with `wmic diskdrive list brief` or `Get-Disk` in an admin PowerShell), then copy from `/mnt/wsl/PHYSICALDRIVE<N>p2/home/<user>/trellis-data`. Some USB card readers can't be attached this way (unverified for specific readers). Unmount with `wsl --unmount` before removing the card.
4. Any Linux machine (or a Linux live USB) mounts the card directly.

### 8.2 Card full

See 6.4. Plan capacity with the storage table in `hardware/BOM.md` (roughly 0.5 GB/day at 10-minute intervals for 14 h/day).

### 8.3 Card wear and failing cards

**Symptoms:** I/O errors in `journalctl -k` (`mmc0: ...`, `EXT4-fs error`), the root filesystem remounted read-only, `Saving capture failed: [Errno 30] Read-only file system`, increasingly slow captures.

**Fix:** copy the data off immediately, then replace the card with a **high-endurance** model from a reputable shop (fake cards that report more capacity than they have are common, and they corrupt data once "full"). Re-flash, then re-install. Don't keep using a card that has gone read-only.

---

## 9. Desktop rendering (`trellis_render`)

Run all commands from the `desktop` folder, with the venv's Python, as in BUILD.md 8:
```powershell
cd "C:\Users\<you>\Documents\trellis plant cam\desktop"
..\.venv\Scripts\python.exe -m trellis_render "D:\plantcam\exp-07" -o exp07.mp4 --report exp07.csv
```

### 9.1 Python, venv and PowerShell problems

| Error | Cause / fix |
|---|---|
| `py : The term 'py' is not recognized` / `python` opens the Microsoft Store | Python isn't installed (or the Store alias is in the way). Install from python.org with **"Add python.exe to PATH"** ticked. Turn off the `python.exe` "App execution alias" under Settings → Apps → Advanced app settings. |
| `...Activate.ps1 cannot be loaded because running scripts is disabled on this system` | PowerShell execution policy. You don't need to activate: call `..\.venv\Scripts\python.exe` directly. If you want activation: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |
| `No module named trellis_render` | You aren't in the `desktop` folder. `cd` into it first. |
| `No module named cv2` / `numpy` / `imageio_ffmpeg` | The requirements weren't installed into **this** venv: `..\.venv\Scripts\python.exe -m pip install -r requirements.txt`. |
| Path errors with spaces | Put paths in quotes: `"C:\Users\...\trellis plant cam"`. |

### 9.2 ffmpeg / encoder errors

| Message | Fix |
|---|---|
| `error: ffmpeg not found: install imageio-ffmpeg (pip) or put ffmpeg on PATH` | `pip install imageio-ffmpeg` into the venv (it bundles ffmpeg). |
| `error: <path>\ffmpeg... has no libx265 encoder (needed for --codec h265); use another --codec or an ffmpeg build with libx265` | Use `--codec h264` (the default), or point to a full ffmpeg build (see below). |
| `error: <path> lacks the minterpolate filter needed for --interpolate` | Your ffmpeg build lacks the filter. Use a full build, or drop `--interpolate`. |
| `error: ffmpeg exited early (code N): <command>` / `error: ffmpeg failed (code N): <command>` | ffmpeg crashed or rejected the options. Its own error is printed just above. Common causes: the output disk is full, the output file is open in a video player, or an invalid `--size`. |

**Using a different ffmpeg:** imageio-ffmpeg uses the executable named in the environment variable `IMAGEIO_FFMPEG_EXE` if it's set:
```powershell
$env:IMAGEIO_FFMPEG_EXE = "C:\tools\ffmpeg\bin\ffmpeg.exe"
```

### 9.3 Out of memory or very slow at 4K

- Every worker decodes full 12 MP photos (about 36 MB each). By default there are up to 8 workers, plus a queue of rendered 4K frames. On a PC with 8 GB of RAM or less, use `--workers 2` or `--workers 4`.
- `--codec h265` and `--interpolate` (motion interpolation) are **much** slower than the default H.264. Try the default first.
- `--save-frames` writes a PNG per frame: slow and very large on disk.
- Test quickly first: `--dry-run` (no image processing), or `--every 10` / `--start` / `--end` / `--size 1920x1080` for a short preview render.
- The **analyse** pass runs at quarter resolution and is fast. The **render** pass is the slow part. Progress shows as `analyse: i/n (x fr/s)` and `render: i/n (x fr/s)`.

### 9.4 Flicker still visible

The deflicker scales each frame's average brightness and colour (gains limited to 0.5–2×). It can't fix **partial** flicker, such as shadows moving across part of the scene, one light switching, or rolling-shutter banding.

| Mode | Use |
|---|---|
| `--deflicker smooth` (default) | Removes frame-to-frame jumps but keeps slow changes (day/night) via a rolling median over `--deflicker-window` frames (default 15). If flicker spans several frames, try a wider window, for example `--deflicker-window 31`. |
| `--deflicker flat` | Every frame gets the same overall brightness and colour. Strongest effect, but it also removes real slow changes. |
| `--deflicker off` | No correction. Use it to judge the raw data. |

The best fix is at capture time: **Calibrate & lock** (manual exposure, white balance and focus) and constant lighting. Use `--hours` to skip dawn, dusk and lights-on/off transitions. For mains or LED banding, see 2.5. The report CSV shows `luma`, the `gain_*` values and `luma_corrected` per frame, so you can find the bad frames.

### 9.5 Stabilisation: wobble, jumps, failures

The console prints `kept N frames (D dark dropped); alignment: R re-keys, F failures`. Each frame's report row contains `dx`, `dy` (pixels, full resolution), `angle_deg`, `ecc` (match quality 0–1) and `align`:

| `align` | Meaning |
|---|---|
| `reference` | First kept frame: the reference. |
| `key` | Matched the current keyframe well (ecc ≥ 0.85). |
| `rekey` | Didn't match the keyframe, but matched the previous frame (ecc ≥ 0.5). The frame becomes the new keyframe. Normal as plants grow. Many re-keys in a row can slowly accumulate drift. |
| `failed` | No good match. The previous frame's correction was reused. |
| `off` | `--no-stabilize`. |

Alignment masks out strongly green pixels so it locks onto the static background rather than the growing plant. It works poorly when the background has **little texture** (a plain wall), when **green dominates** the frame (more than 70% green, in which case no mask is used), or when lighting changes a lot.

**Fixes:**
- Wobble or jitter with nothing actually moving: render with `--no-stabilize`.
- A real bump (a sudden jump in `dx`/`dy`): render before and after separately with `--start` / `--end`.
- Give the aligner texture: a fixed scale bar or a printed target in the frame (see `docs/calibration/` and [`CALIBRATION.md`](CALIBRATION.md)).
- Failures at night or lights-off transitions: drop those frames with `--hours` or `--min-brightness`.

### 9.6 Frames dropped unexpectedly

Run `--dry-run --report check.csv` (date, hour and every-N filters only) or a full render with `--report`, and read the `status` column:

| `status` | Cause / fix |
|---|---|
| `dropped:dark` | Mean brightness (0–255) below `--min-brightness` (default 10). A dark background or a low locked exposure can trigger this in daylight. Use `--min-brightness 0` to keep everything. |
| `dropped:hours` / `dropped:date` | Outside `--hours` / `--start` / `--end` (see 9.7). |
| `dropped:every` | Thinned out by `--every N`. |
| `dropped:unreadable` | OpenCV couldn't read the JPEG (truncated or corrupt file, see 1.2). |

`error: no frames to render` means the filters removed everything. `error: all frames dropped` means every remaining frame was dark or unreadable. `error: <dir> is not a directory` means the path is wrong. Point at the folder that **contains** the `YYYY-MM-DD` folders (subfolders are searched, and `.thumbs` and other hidden folders are skipped).

### 9.7 Time filtering is wrong (`--hours`, `--start`, `--end`)

- These use the **camera's local time** from each sidecar's `timestamp_local`. If the Pi's time zone was wrong (7.4), filter in the zone the Pi *thought* it was in, or fix the times first.
- **No sidecar** (photos only): the time is taken from the UTC filename and converted to **this PC's** time zone. Without a time in the name, the file's modification date is used. The report's `ts_source` column (`sidecar`, `filename`, `mtime`) shows which source was used. Make sure the `.json` files are copied together with the photos.
- `--hours 20:00-06:00` wraps past midnight. The end time is exclusive.
- Frames taken while the Pi's clock was wrong (7.1) are filtered by their wrong time.

### 9.8 RIFE interpolation (experimental)

`--rife C:\path\rife-ncnn-vulkan.exe --interpolate 4` runs an external RIFE build instead of ffmpeg's minterpolate. It is **experimental**:
- `rife-ncnn-vulkan failed (code N, M frames written)`: wrong path, no Vulkan-capable GPU or driver, or missing model files next to the exe. Run the exe by hand to see its own error.
- `warning: RIFE wrote X frames, expected Y`: the video is still made, but its length or timing differs slightly.
- RIFE needs temporary disk space for all intermediate frames (high-quality JPEGs in your temp folder).

---

## 10. Review dashboard (`trellis_dashboard`)

Start it from the `desktop` folder:
```powershell
..\.venv\Scripts\python.exe -m trellis_dashboard "D:\plantcam"     # opens http://127.0.0.1:8090/
```

| Symptom / message | Cause / fix |
|---|---|
| `No module named flask` | The requirements weren't installed into **this** venv (Flask is listed in `desktop/requirements.txt`): `..\.venv\Scripts\python.exe -m pip install -r requirements.txt`. |
| `error: <path> is not a directory` | Wrong library path. |
| `... (0 dataset(s))` | A dataset is recognised by `captures.csv` or by `YYYY-MM-DD` folders containing photos, up to 4 folder levels below the library. Point at the **parent** of your experiment folders. A day folder on its own isn't a dataset. |
| Address already in use / page shows something else | Port 8090 is taken. Use `--port 8091`. |
| `host not allowed` (403) when opened from another computer | By default it only listens on and accepts `127.0.0.1` / `localhost`. To share it on a network (no authentication, so anyone who can reach it can browse the data and start renders): `--host 0.0.0.0 --allow-host <your-pc-name-or-ip>`. |
| `cross-origin request rejected` | A request came from another site or host name. Open the dashboard via the URL it prints. |
| Thumbnails slow the first time | When the device's `.thumbs` folder is present (copied with `scp`), it's used. Otherwise thumbnails and brightness values are generated in the background and cached in `<dataset>\.dashboard_cache\`. ZIP downloads don't include `.thumbs`, so ZIP-copied datasets take longer. `--no-warm` turns off background generation (thumbnails are then made on demand). If the dataset folder is read-only, thumbnails are served from memory and regenerated each time. |
| Render job: `a render job is already running` | One render at a time. Wait, or cancel the running job. |
| Render job: `<name>.mp4 already exists` | Choose another name, or tick overwrite. |
| Render job: `name may only contain letters, digits, '_', '-', '.' (max 80)` / `invalid render options` / a field-specific message (for example `hours must be HH:MM-HH:MM`) | Fix the form value. |
| Render job **failed** | The dashboard shows the last log line containing "error". These are the renderer's own messages (section 9). Failed or cancelled jobs delete their partial `.mp4`. Finished renders and their report CSVs are in `<dataset>\renders\`. |

---

## 11. Case and hardware

### 11.1 Overheating in the enclosure

**Symptom:** throttling bits in `vcgencmd get_throttled` (`0x8` / `0x80000` soft temperature limit, `0x4` / `0x40000` throttling), slow captures, laggy live view, random crashes in sun or in a warm greenhouse.

**How to check:**
```bash
vcgencmd measure_temp
vcgencmd get_throttled
```
Also look at `SensorTemperature` (the camera sensor) in the sidecars and `captures.csv`, or the *Sensor temperature* chart in the dashboard, for a history over days.

**Fix:**
- Shade the case. Don't point it into direct sun, especially behind greenhouse glass.
- Fit the small stick-on heatsink on the SoC (`hardware/BOM.md`). Keep the case vents clear.
- Print in **PETG or ASA**, not PLA (PLA softens in a hot greenhouse and the case or mount can deform).
- Keep live-view sessions short, and stop the hotspot when you don't need it (the BLE auto-off helps).
- A weak supply makes heat-related problems worse (1.1).

### 11.2 Lens or window fogging in humid rooms

**Symptom:** hazy, low-contrast photos, often in the morning or after watering or misting. They clear up later in the day.

**Cause:** condensation on the lens or the protective window when the case is colder than humid air, or moisture trapped inside the case.

**Fix:**
- Put a silica gel pack in the case and replace or regenerate it periodically.
- Don't move the camera from a cold place into a warm, humid room just before an experiment. Let it warm up first.
- Avoid misting near the camera. Mount it above, not inside, the spray zone.
- For persistently condensing rooms, consider conformal coating (mask the lens, sensor, connectors and SD slot; see `hardware/BOM.md`).
- The protective window adds two surfaces that can fog and cause flare. Keep it clean, or leave it out in a dry room.

### 11.3 GoPro-style mount loosening or sagging

**Symptom:** the framing slowly droops over days (visible as a steady drift of `dy` in the render report), or the camera rotates after being touched.

**Fix:** tighten the M5 thumb screw firmly. A thin rubber or nylon washer between the fingers increases friction. Make sure the printed fingers aren't cracked. Mount the case so its weight doesn't twist the joint (pivot horizontal rather than carrying the full lever arm). PETG or ASA creeps less than PLA under constant load in the heat.

### 11.4 Heat-set insert problems

| Problem | Fix |
|---|---|
| Insert goes in crooked or sinks too deep | Press slowly and straight, letting the heat do the work. Stop when it's flush. A hole that's too large lets the insert sink. Check the hole size in `trellis_case.scad` (defaults: M2 ≈ 3.2 mm, M2.5 ≈ 4.0 mm, M3 ≈ 4.0 mm) against your insert's datasheet and re-print. |
| Insert spins when tightening the screw | Plastic melted too much, or the hole is too big. Re-seat it with a little heat, or move to the self-tapping option (`*_fix = "selftap"` in the `.scad`). |
| Plastic bulges or cracks around the insert | Iron too hot or pressed too fast. Use about 220–240 °C for PETG and 240–260 °C for ASA (`hardware/BOM.md`). Thin walls also bulge, so print with 3–4 perimeters. |
| Screw bottoms out or doesn't grip | Wrong screw length. Use about the insert length plus the part thickness. Don't over-tighten the thin camera PCB. |

The case README ([`hardware/case/README.md`](../hardware/case/README.md)) is the authoritative source for hole sizes, screw lengths and assembly order. The default holes are sized for ruthex inserts: M2 × 4 (Ø3.2 × 5.0 mm deep), M2.5 × 5.7 and M3 × 5.7 (Ø4.0 × 6.7 mm deep).

### 11.5 Ribbon damage after assembly

If the camera worked on the bench but not after closing the case, the ribbon is probably pinched under the lid or a screw, folded too sharply, or pulled out of a connector. Open the case, check the routing, and reseat both ends (2.1).

---

## 12. Collecting diagnostics for a bug report

### 12.1 Easiest: the support bundle

```bash
sudo bash /opt/trellis-cam/diagnose.sh
```
Attach the `trellis-diag-<hostname>-<UTC timestamp>.tar.gz` it writes to your home folder (or to `--out DIR`). Copy it to your PC with:
```powershell
scp <user>@10.42.0.1:trellis-diag-*.tar.gz .
```
The bundle is redacted, but **open it and check it before you share it**. Look for Wi-Fi passwords, the BLE PIN, user names, host names or locations that you don't want to publish. Use `--no-logs` to leave journal excerpts out.

### 12.2 Manual collection

If `diagnose.sh` isn't available (an install older than the script; re-running `install.sh` adds it), run these and copy the output into the report:

```bash
cat /proc/device-tree/model; echo
cat /etc/os-release | head -4
uname -a
dpkg -l python3-picamera2 python3-libcamera libcamera0* bluez network-manager 2>/dev/null | grep ^ii
python3 -c "import trellis_cam,sys; print(trellis_cam.__version__)" 2>/dev/null || grep -m1 __version__ /opt/trellis-cam/trellis_cam/__init__.py
rpicam-hello --list-cameras
vcgencmd get_throttled; vcgencmd measure_temp
df -h ~/trellis-data; free -m
timedatectl
systemctl status trellis-cam trellis-ble --no-pager
journalctl -u trellis-cam -n 300 --no-pager > ~/trellis-cam.log
journalctl -u trellis-ble -n 200 --no-pager > ~/trellis-ble.log
journalctl -k -b --no-pager | grep -i -E "voltage|mmc|ext4|imx708|unicam|cma|oom|rtc" > ~/kernel-excerpt.log
nmcli device status; sudo /opt/trellis-cam/hotspot.sh status | grep -v Password
curl -s http://127.0.0.1/api/status > ~/status.json
```

**Files to attach:**
- **`~/trellis/config.yaml`**. It normally holds no secrets, but remove anything you consider private (camera ID, paths). **Never attach `/etc/trellis/ble.conf`**: it contains the PIN. If you need to show it, remove the `pin =` line first.
- The `.log` files and `status.json` from above. Remove Wi-Fi SSIDs and passwords or host names if needed.
- **One sidecar JSON** from a problem frame (and one from a good frame for comparison), for example `~/trellis-data/2026-05-01/trellis-01_20260501T070000Z.json`. It records timestamps, `ntp_synced`, software version, settings and all camera metadata.
- The matching **JPEG** for image-quality problems (colour, focus, noise).
- `captures.csv` and `skipped.csv` (or the relevant rows) for schedule and gap problems.
- For desktop problems: the **full console output**, the exact command line, the **render report CSV** (`--report`), `..\.venv\Scripts\python.exe -m pip list`, and the Python version (`..\.venv\Scripts\python.exe --version`). For dashboard render jobs, the job's `.json` and `.csv` in `<dataset>\renders\` (successful jobs) and the log shown in the UI.

Describe **what you expected, what happened, when it started**, and anything that changed just before (power cut, settings change, update, moved camera).
