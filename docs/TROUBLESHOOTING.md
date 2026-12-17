# Trellis Cam: troubleshooting guide

This is the full troubleshooting reference for the Trellis camera: a **Raspberry Pi 5** (1 GB) with a **Camera Module 3** (Wide in the prototype) running Raspberry Pi OS Bookworm Lite (64-bit). It also covers the phone web UI, the setup and calibration wizards, the USB-stick storage, the Bluetooth hotspot toggle and the Windows desktop tools (renderer, dashboard, calibration, SAM 3.1 segmentation). The older **Pi Zero 2 W** build is still covered where it behaves differently; those places are labelled *Zero 2 W*.

The short table in [`BUILD.md` section 9](BUILD.md#9-troubleshooting) covers the most common problems. This guide covers the same ones in more depth, plus many more.

**How to use this guide**

1. Start with the [quick triage](#quick-triage) flowchart. Work down it and stop at the first "no".
2. Run the health check, `sudo bash /opt/trellis-cam/diagnose.sh` ([§13](#diagnose)). Every WARN and FAIL line it prints is mapped to a section in [§13.3](#diagnose-checks).
3. Search this page (Ctrl+F) for the exact message you see. Messages are quoted exactly as the software prints them; `<N>` or `…` stands for a value that changes.

Most entries follow the same pattern: **Symptom → Likely causes (most likely first) → Checks → Fix → When to escalate.** "Escalate" means: stop, collect a support bundle ([§12](#bug-report)) and hand it to the person who maintains the cameras in your lab.

**Labels used in this guide**

- **(unverified)**: written from documentation or code, not yet tested on the prototype hardware.
- **(being finalised — verify against the device)**: the feature was still being finished when this guide was written. The text follows the design; check the wording on your camera.
- **Secrets.** This guide never asks you to print, paste or share a password or PIN. The hotspot password and the Bluetooth PIN live in the **lab password store**. Before you share any log or screenshot, check it for secrets ([§13.2](#diagnose-bundle)).

**Contents**

- [Quick triage](#quick-triage)
- [0. First steps: get a shell and look around](#ts-first-steps)
- [0.5 Locked out: recovering access to the Pi](#lockout-recovery)
- [1. Power and boot](#power-boot) (Pi 5 status LED and power button: [§1.3](#led-patterns))
- [2. Camera](#camera)
- [3. Hotspot and phone connection](#hotspot)
- [4. Bluetooth hotspot toggle](#bluetooth)
- [5. Web UI and live view](#web-ui)
- [6. Capture and schedule](#capture-schedule)
- [7. Time and timestamps](#time)
- [8. Storage and copying photos (SD card)](#sd-storage)
- [9. Desktop rendering (`trellis_render`)](#render)
- [10. Review dashboard (`trellis_dashboard`)](#dashboard)
- [11. Case and hardware](#case-hardware)
- [12. Collecting diagnostics for a bug report](#bug-report)
- [13. `diagnose.sh`: health check and support bundle](#diagnose)
- [14. USB stick storage](#usb-stick)
- [15. RAW (DNG) and frame averaging](#raw-averaging)
- [16. Automatic adjustment (auto-adjust)](#auto-adjust)
- [17. Setup wizard and calibration wizard](#wizards)
- [18. SAM 3.1 segmentation on the desktop (`trellis_segment`)](#sam3)
- [19. Reading the logs](#reading-logs)
- [20. Research data integrity](#data-integrity)
- [Appendix: anchors and moved sections](#anchors)

**Where things live on the Pi** (`<user>` is the username you chose in Raspberry Pi Imager):

| What | Where |
|---|---|
| Installed application (a copy, not the git checkout) | `/opt/trellis-cam/trellis_cam/` |
| Hotspot script, health check, USB helper source (installed copies) | `/opt/trellis-cam/hotspot.sh`, `/opt/trellis-cam/diagnose.sh`, `/opt/trellis-cam/usb_storage.sh` |
| Capture service unit | `/etc/systemd/system/trellis-cam.service` (runs `python3 -m trellis_cam --config /home/<user>/trellis/config.yaml --port 80`) |
| Configuration | `/home/<user>/trellis/config.yaml` |
| Photos on the SD card: day folders, sidecars, `captures.csv`, `skipped.csv`, `events.csv` | `/home/<user>/trellis-data/` (or whatever `data_dir` says) |
| Photos on a USB stick (plug-and-play, any stick) | `/media/trellis-usb/<UUID>/trellis-data/<camera_id>/` (same layout, its own CSVs) |
| USB mount helper, its config, unit, udev rule, sudoers rule | `/usr/local/sbin/trellis-usb`, `/etc/trellis/usb.conf`, `/etc/systemd/system/trellis-usb-mount.service`, `/etc/udev/rules.d/99-trellis-usb.rules`, `/etc/sudoers.d/trellis-usb` |
| Setup wizard report; auto-adjust state | `setup_report.json` in the data folder; `.auto_adjust_state.json` in `data_dir` (SD card) |
| Calibration-wizard sessions | `_calibration/<session_id>/` on the active medium (USB stick or SD card) |
| Clock-setting helper and its sudoers rule | `/usr/local/sbin/trellis-set-clock`, `/etc/sudoers.d/trellis-cam` |
| Bluetooth toggle code, config (holds the PIN, root-only), unit | `/opt/trellis-cam/ble/`, `/etc/trellis/ble.conf`, `/etc/systemd/system/trellis-ble.service` |
| Hotspot NetworkManager connection | `trellis-hotspot` (file: `/etc/NetworkManager/system-connections/trellis-hotspot.nmconnection`) |
| Captive-portal DNS rule | `/etc/NetworkManager/dnsmasq-shared.d/trellis-captive.conf` |
| Boot configuration | `/boot/firmware/config.txt` |

**Remember:** `install.sh` *copies* the code to `/opt/trellis-cam`. If you edit or `git pull` the checkout, nothing changes until you re-run `sudo bash device/install.sh` (USB-stick storage is installed by default; add `--no-usb-storage` again if you opted out; the options are not remembered). Editing files in `/opt/trellis-cam` by hand works, but the next install run overwrites them.

---

<a id="quick-triage"></a>
## Quick triage

Work down the chart. At the first **no**, go to the sections on the right. Start at the top even if you think you know the problem: a camera that reboots from under-voltage (step 1) can look like a hotspot problem (step 2) or missing photos (step 5).

![Quick triage flowchart](troubleshooting/triage.svg)

The same chart as text:

| # | Question | If **no** |
|---|---|---|
| 1 | **Power:** is the status LED lit? (Pi 5: green while running; red means powered but halted. Zero 2 W: green flickers.) | [§1.1](#undervoltage) power supply, [§1.3](#led-patterns) LED, flash codes and power button, [§1.2](#sd-corruption) SD card |
| 2 | **Hotspot:** does the camera's Wi-Fi (`Trellis-<camera_id>`) show on the phone? Wait 2 minutes after power-on. | [§3.1](#hotspot-not-visible), [§4](#bluetooth) Bluetooth toggle, [§0.5](#lockout-recovery) locked out |
| 3 | **Page:** after joining, does `http://10.42.0.1/` open? | [§3.2–3.5](#captive-portal), [§5.1](#cannot-reach-service), [§2.1](#camera-not-detected) (the service crashes before the web server starts if the camera is missing) |
| 4 | **Live view:** does **Start live view** show a picture? | [§5.2](#live-view), [§2.1–2.2](#camera-not-detected), [§5.3](#preview-errors), [§2.8](#camera-timeout) camera not responding |
| 5 | **Photos:** does **Status → Last capture** show a recent photo? | [§6](#capture-schedule), [§19.3](#skipped-csv) skip reasons, [§14.6](#usb-photos-on-sd) |
| 6 | **Image:** are the photos sharp, correctly coloured and exposed? | [§2.3–2.7](#colour-swap), [§15](#raw-averaging), [§16](#auto-adjust) |
| 7 | **Storage:** is the stick mounted, is there space, are the files where you expect them? | [§14](#usb-stick), [§6.4](#low-disk), [§8](#sd-storage) |
| 8 | **Desktop:** do the renderer, dashboard, calibration and segmentation run? | [§9](#render), [§10](#dashboard), [§17.3](#desktop-calibration), [§18](#sam3) |
| – | All yes, but something is still odd | `diagnose.sh` ([§13](#diagnose)), dataset check ([§20](#data-integrity)), bundle ([§12](#bug-report)) |

---

<a id="ts-first-steps"></a>
## 0. First steps: get a shell and look around

<a id="ts-health-check"></a>
### 0.1 Run the health check first

`install.sh` installs the health-check script as `/opt/trellis-cam/diagnose.sh`. Run it before anything else:

```bash
sudo bash /opt/trellis-cam/diagnose.sh            # full check + support bundle
sudo bash /opt/trellis-cam/diagnose.sh --quick    # skips the camera listing and journal scans
sudo bash /opt/trellis-cam/diagnose.sh --no-logs  # leaves journal excerpts out of the bundle
sudo bash /opt/trellis-cam/diagnose.sh --out /tmp # writes the bundle somewhere else
```

It prints a **PASS / WARN / FAIL** summary and writes a redacted support bundle. It exits with code 0 if nothing FAILed, 1 otherwise. Start with the FAIL lines, then look each one up in the table in [§13.3](#diagnose-checks).

If `/opt/trellis-cam/diagnose.sh` doesn't exist, your install is older than the script. Run it from the checkout instead (`sudo bash ~/trellis-plant-cam/device/diagnose.sh`), or re-run `install.sh` to update. The manual commands in [§0.3](#ts-basic-checks) give you the same information.

<a id="ts-shell"></a>
### 0.2 Getting a shell on the Pi

On the Pi 5 build all the ports except USB-C power are **inside the case**: the USB and Ethernet stack faces the lid top, and the micro-HDMI ports face a side wall. So the network is the normal way in.

**Option A: over the camera's hotspot (normal field case).**
1. Join the camera's Wi-Fi (default name `Trellis-<camera_id>`) from a laptop. The password is in the lab password store.
2. In PowerShell (Windows) or Terminal (macOS/Linux):
   ```powershell
   ssh <user>@10.42.0.1
   ```
   In hotspot mode the Pi is **always** `10.42.0.1`. `<hostname>.local` usually doesn't resolve over the hotspot, so use the IP.
3. If SSH reports `REMOTE HOST IDENTIFICATION HAS CHANGED` (after re-flashing, or because several cameras all use 10.42.0.1), remove the old key and retry:
   ```powershell
   ssh-keygen -R 10.42.0.1
   ```
   Several cameras sharing 10.42.0.1 is normal.

**Option B: on your normal network** (before the hotspot is enabled, or after `hotspot.sh down`): `ssh <user>@<hostname>.local`, or use the IP address from your router's client list.

**Option C: Ethernet, keyboard or screen (open the case).** The Pi 5 has Ethernet, USB-A and micro-HDMI, but you can only reach them with the case open. See [§0.5, "SSH and console access with the ports inside the case"](#lockout-ports). Ethernet works alongside the hotspot.

**Option D: the microSD card in a PC.** Push the card out through the floor slot ([§8.1](#sd-card-windows)). Good for reading data; useless for fixing a running system.

*Zero 2 W:* keyboard and screen need a mini-HDMI cable and a micro-USB OTG adapter on the port marked **USB** (not PWR IN). A USB-Ethernet adapter on the same port also works.

<a id="ts-basic-checks"></a>
### 0.3 The basic checks

Run these on the Pi. Add `sudo` to the `journalctl` commands if you see "No journal files were opened due to insufficient permissions".

| Command | What it tells you |
|---|---|
| `systemctl status trellis-cam` | Should say `active (running)`. `activating (auto-restart)` means the service is crashing and systemd restarts it every 5 s (see [§2.1](#camera-not-detected) and [§5.1](#cannot-reach-service)). |
| `journalctl -u trellis-cam -n 100 --no-pager` | The last 100 log lines of the capture service. How to read them: [§19.1](#journal). |
| `journalctl -u trellis-cam -f` | Follow the log live (Ctrl+C to stop). Useful while you press buttons in the web UI. |
| `journalctl -u trellis-cam -b -1` | Log from the **previous** boot, for example after an unexpected reboot. Only works if the journal is persistent (`journalctl --list-boots` shows more than one boot). |
| `systemctl status trellis-ble` / `journalctl -u trellis-ble -n 100 --no-pager` | Bluetooth toggle service and its log. |
| `rpicam-hello --list-cameras` | Should list `imx708_wide` (CM3 Wide) or `imx708` (CM3 standard). Usually works while the service runs, because it only lists. |
| `nmcli device status` / `nmcli connection show --active` | Is `wlan0` connected, and to `trellis-hotspot` (hotspot) or your normal Wi-Fi? |
| `sudo /opt/trellis-cam/hotspot.sh status \| grep -v Password` | Hotspot active yes/no, autoconnect, SSID, captive DNS, connected phones, without putting the password on the screen. |
| `vcgencmd get_throttled` | `throttled=0x0` is healthy. Anything else: [§1.1](#undervoltage) and [§11.1](#overheating). |
| `vcgencmd measure_temp` | SoC temperature. |
| `vcgencmd pmic_read_adc EXT5V_V` | *Pi 5 only:* the 5 V input voltage measured by the power-management chip. Below about 4.8 V under load is marginal. |
| `df -h ~/trellis-data /media/trellis-usb` | Free space on the SD card and on the USB stick. |
| `trellis-usb status` | USB sticks: mounted sticks with free space, detected devices and why others are skipped ([§14](#usb-stick)). |
| `timedatectl` | Local time, time zone, `System clock synchronized: yes/no`, and `RTC time`. |
| `curl -s http://127.0.0.1/api/status` | The status JSON the web UI shows, fetched on the Pi itself. If this works but the phone can't load the page, the problem is the network, not the service. |

<a id="ts-restart"></a>
### 0.4 Restarting things

```bash
sudo systemctl restart trellis-cam     # capture service + web UI (safe; the schedule resumes)
sudo systemctl restart trellis-ble     # Bluetooth toggle (also clears a PIN lockout)
sudo reboot                            # whole Pi
sudo shutdown -h now                   # before unplugging
```

Without a shell: press the **power button** once through the pin hole in the case floor with a paper clip. That is a clean shutdown on Raspberry Pi OS Lite ([§1.3.2](#power-button-pi5)). Unplug only when the status LED shows the halted state (Pi 5: steady red; Zero 2 W: green off for 10 s). Restarting the service writes `service_stop` and `service_start` rows to `events.csv` ([§19.2](#events-csv)).

---

<a id="lockout-recovery"></a>
## 0.5 Locked out: recovering access to the Pi

Work through these in order. Each one is less convenient than the one before.

<a id="lockout-hotspot-down"></a><a id="you-cant-reach-the-pi-on-any-network"></a>
### Hotspot down: you can't reach the Pi on any network

**Symptom:** no `Trellis-…` network on any phone; SSH to `10.42.0.1` times out.

**Likely causes:** the hotspot was switched off over Bluetooth, or by the Bluetooth **auto-off** 30 minutes after a Bluetooth-started session with no phone joined ([§4.3](#ble-auto-off)); `hotspot.sh down` was run; the Pi is not booted ([§1](#power-boot)); no Wi-Fi country ([§3.1](#hotspot-not-visible)).

**Fix, in order:**
1. Turn the hotspot **on** over Bluetooth ([§4](#bluetooth); the PIN is in the lab password store).
2. **Power-cycle the camera** (power button, wait for the halted LED, unplug, plug in). A Bluetooth "off" only lasts until the next boot; it never disables the hotspot. This does **not** help after `hotspot.sh down`, which turns off autoconnect.
3. If the Pi's normal Wi-Fi network (set in Imager) is in range, the Pi joins it while the hotspot is down: SSH in at `<hostname>.local`.
4. Ethernet or a screen and keyboard ([below](#lockout-ports)).
5. Last resort: re-flash. Copy the photos off first ([§8.1](#sd-card-windows), [§14](#usb-stick)), then repeat BUILD.md sections 4 and 5.

**Escalate** if the hotspot never comes up after a power cycle and `journalctl -u NetworkManager -b` shows errors for `trellis-hotspot`.

<a id="lockout-ble"></a>
### Bluetooth lockout: `err:pin, locked …` or `err:locked …`

**Symptom:** the Bluetooth result reads `err:pin, locked 61s` or `err:locked 57s`, and every command is refused, even with the right PIN.

**Cause:** 5 wrong PINs in a row. The first lockout lasts 60 s and each further lockout doubles it (120 s, 240 s, …) up to 1 hour. A correct PIN resets the counter. The lockout is for the whole camera, not per phone, because phones change their Bluetooth address.

**Fix:**
- Wait the number of seconds shown, then write the correct PIN once. Don't retry blindly: each wrong PIN during the next window doubles the lockout again.
- With a shell, clear it at once: `sudo systemctl restart trellis-ble`.
- Check the PIN in the lab password store. Typical mistakes: writing as "Byte Array" instead of text ([§4.2](#ble-pin-lockout)), a trailing space, the wrong camera.
- **Forgotten PIN:** don't read it off the camera. Set a new one with `sudo bash device/ble/install_ble.sh --new-pin` (prints the new PIN once) or `--pin <your-PIN>` (4–16 letters or digits), and store it in the lab password store straight away.

**Escalate** if lockouts keep happening when nobody is using the camera: someone in Bluetooth range may be guessing PINs. Disable Bluetooth on that camera (`sudo systemctl disable --now trellis-ble`) and report it.

<a id="lockout-password"></a><a id="the-hotspot-is-on-but-you-forgot-the-password"></a>
### Forgotten hotspot password

The hotspot password lives in the **lab password store**. Look there first.

If it's not there, or doesn't work, **set a new password** rather than recovering the old one. You need a shell (hotspot from a laptop that is still joined, normal Wi-Fi, Ethernet or a screen):

```bash
sudo /opt/trellis-cam/hotspot.sh up Trellis-trellis-01 '<new-password>'
```

- The password must be 8–63 characters (`error: WPA2 password must be 8-63 characters` otherwise).
- Give the SSID too. An empty SSID resets the name to the default `Trellis-<camera_id>`, and a changed name no longer matches the printed label.
- `up` restarts the hotspot, so every joined device (including your SSH session over it) drops. Reconnect with the new password.
- Put the new password in the lab password store. Never write it on the camera label ([§11.10](#labels)).

The Bluetooth status never shows the Wi-Fi password. If you have no shell at all, use the [hotspot-down](#lockout-hotspot-down) steps to get onto the Pi's normal Wi-Fi, or open the case for Ethernet.

<a id="lockout-ports"></a>
### SSH and console access with the ports inside the case (Pi 5)

**(unverified on the prototype: try it on a bench unit first)**

The Pi 5 stands on the lid's back wall with its USB/Ethernet stack facing the lid top and its micro-HDMI ports facing the USB-C side wall. None of them can be reached with the case closed.

1. Shut down (power button), wait for the halted LED, unplug USB-C.
2. Undo the **3 × M3 × 8** screws under the floor and lift the lid off the body. The Pi comes with the lid; the camera stays on the body.
   - **Folded 200 mm cable:** the cable is long enough to lay the lid next to the body.
   - **38 mm stub cable:** the lid can only move a few centimetres. Disconnect the ribbon at the Pi (power off) if you need more room, and re-test the camera afterwards ([§2.1](#camera-not-detected)).
3. To reach Ethernet, USB-A or micro-HDMI, undo the 4 × M2.5 × 6 screws holding the Pi to the lid standoffs and tilt the board out.
4. Connect Ethernet (the Pi gets an address from your router alongside the hotspot), or a USB keyboard plus a micro-HDMI screen (the port next to USB-C is HDMI0). Plug in USB-C power with the boards lying on an insulating surface.
5. Reassemble in the reverse order; re-dress the folded cable as in [§11.6](#folded-cable).

### Going back to normal Wi-Fi (client mode)

```bash
sudo /opt/trellis-cam/hotspot.sh down
```

This disables the hotspot's autoconnect, removes the captive-portal DNS rule, and asks NetworkManager to reconnect `wlan0` to a known Wi-Fi network. **Your SSH session over the hotspot drops.** Reconnect at `<hostname>.local` on that network. To see which Wi-Fi networks the Pi knows: `nmcli connection show`. To add one: `sudo nmcli device wifi connect "<SSID>" password "<password>"`.

To bring the hotspot back: `sudo /opt/trellis-cam/hotspot.sh up` (the password is kept; the SSID is reset to the default `Trellis-<camera_id>` unless you pass it as the first argument). The hotspot has autoconnect priority 100, so while it is enabled it wins over any known Wi-Fi network at boot.

---

<a id="power-boot"></a>
## 1. Power and boot

<a id="undervoltage"></a>
### 1.1 Under-voltage (lightning bolt), throttling, random reboots

**Symptom:** random reboots; the hotspot disappears and reappears; captures stop for a while; SD-card or USB-stick errors; `diagnose.sh` shows `[FAIL] Power/throttling: …: undervoltage-now` or `[WARN] … undervoltage-occurred`.

**Likely causes (most likely first):**
1. A phone charger or a USB-C supply that can't hold 5 V under load. The Pi 5 needs a supply that talks to it properly; the official 15 W (5.1 V 3 A) or 27 W (5.1 V 5 A) supply is expected.
2. A thin or long USB-C cable, an extension, or a hub in the path.
3. A USB stick plus the 15 W supply on a marginal mains socket ([§14.8](#usb-power)).
4. Heat, not power: the same bits are set by the temperature limit ([§11.1](#overheating)).

**Checks:**
```bash
vcgencmd get_throttled
vcgencmd pmic_read_adc EXT5V_V          # Pi 5: input voltage
journalctl -k | grep -i -E "voltage|throttl"
```
The kernel logs `Undervoltage detected!` (and `Voltage normalised` when it recovers). `get_throttled` returns a bit field. `diagnose.sh` decodes it into the names in the last column:

| Bit (hex) | Meaning | `diagnose.sh` name |
|---|---|---|
| `0x1` | Under-voltage **now** | `undervoltage-now` |
| `0x2` | ARM frequency capped **now** | `freq-capped-now` |
| `0x4` | Throttled **now** | `throttled-now` |
| `0x8` | Soft temperature limit active **now** | `temp-limit-now` |
| `0x10000` | Under-voltage has occurred since boot | `undervoltage-occurred` |
| `0x20000` | Frequency capping has occurred since boot | `freq-capped-occurred` |
| `0x40000` | Throttling has occurred since boot | `throttled-occurred` |
| `0x80000` | Soft temperature limit has occurred since boot | `temp-limit-occurred` |

For example, `0x50000` means under-voltage and throttling have both happened since boot. A non-zero last hex digit (`0x…1` to `0x…f`) means the problem is happening right now.

**Fix:** use the official Raspberry Pi USB-C supply with its fixed cable, no extension, plugged straight into the wall. The official **15 W** supply is enough with a USB stick (BOM §1c); if under-voltage appears only with the stick attached, swap the stick and the cable first, then try the **27 W** supply. Power-hungry USB devices (an SSD) need the 27 W. If the bits point to temperature rather than voltage, see [§11.1](#overheating).

**When to escalate:** under-voltage with an official supply (15 W or 27 W) and nothing else plugged in. Swap the supply first; if it persists, the board or the USB-C plug fit ([§11.7](#usb-c-plug)) is suspect.

*Zero 2 W:* use the official 5.1 V 2.5 A micro-USB supply in **PWR IN**.

<a id="sd-corruption"></a>
### 1.2 SD card corruption after a power cut

**Symptom:** the Pi doesn't boot, or boots to an emergency shell; the service fails with `Read-only file system`; `diagnose.sh` shows `[FAIL] Filesystem: mounted READ-ONLY`; files in `trellis-data` are zero bytes or unreadable; the last line of `captures.csv` is cut short.

**Likely causes:** power was removed while the card was being written; repeated power cuts; a worn-out or fake card ([§8.3](#card-wear)).

How the camera protects data: each JPEG and sidecar is written to a temporary file, `fsync`'ed, then renamed into place, and the folder is `fsync`'ed after the rename. A file that has its final name therefore survives a power cut. A power cut can still cut the last line of a CSV, leave a temporary file behind, or damage the filesystem itself. See [§20.1](#integrity-power-cut).

**Checks:**
```bash
journalctl -k | grep -i -E "mmc|ext4|i/o error"
mount | grep " / "            # "ro," = mounted read-only after errors
find ~/trellis-data -name "*.jpg" -size 0
```

**Fix:**
- **Copy the data off first** if you can ([§8.1](#sd-card-windows)).
- Raspberry Pi OS checks and repairs the root filesystem at boot. If it keeps failing, shut down, put the card in a Linux machine and run `sudo fsck.ext4 -f /dev/sdX2` (replace `sdX2` with the card's second partition; **double-check the device name**).
- Delete zero-byte JPEGs together with their `.json` sidecars. The renderer reports unreadable images as `dropped:unreadable`.
- Leftover `.capture-tmp.jpg`, `.capture-tmp.dng` or `*.part` files come from an interrupted capture. They're safe to delete.
- Prevention: shut down with the power button or `sudo shutdown -h now` before unplugging; use a high-endurance card; save photos to a USB stick so the system card is written less ([§14](#usb-stick)); fit the RTC battery so the clock survives ([§7.3](#rtc)).

**When to escalate:** the card goes read-only again within days of a re-flash: replace the card and report the model.

<a id="led-patterns"></a><a id="13-green-led-patterns"></a>
### 1.3 Status LED and power button

*Moved here: the old "1.3 Green LED patterns" (Zero 2 W only) is now [§1.3.3](#led-zero2w).*

In the Pi 5 case the status LED and the power button are both in the **floor**: the LED shines down through a small hole next to the microSD slot, and the button is pressed through a pin hole next to it, with a paper clip.

<a id="led-pi5"></a>
#### 1.3.1 Raspberry Pi 5: the status LED

The Pi 5 has **one bi-colour (red/green) status LED**. According to the Raspberry Pi documentation it lights **red at power-on**, turns **green** as the firmware starts, **stays green while running**, and **flashes off briefly during microSD activity**.

| What you see | Meaning | What to do |
|---|---|---|
| No light at all | No power reaches the board: supply off, plug not seated ([§11.7](#usb-c-plug)), cable broken. | Check the supply and the USB-C plug. Try another official supply. |
| Steady **red**, does not turn green | The board is powered but halted: after a clean shutdown (power button or `shutdown`), or it never started. **(unverified: confirm the halted colour on the prototype, TEST_PLAN PWR-04)** | After a shutdown this is the "safe to unplug" state. To start it again, press the power button once. |
| Red, then green; green with brief flickers off | Normal. The flickers are SD card activity, so a burst every capture interval is expected. | – |
| Green, steady, but no hotspot or SSH after 3 minutes | The OS probably hung during boot, or the hotspot failed. | [§3.1](#hotspot-not-visible). Connect a screen if you can ([§0.5](#lockout-ports)). |
| Green **flashes in a repeating pattern** of long and short flashes | A firmware or bootloader error code. | Count the long, then the short flashes and look them up in [§1.3.4](#led-flash-codes). |

<a id="power-button-pi5"></a>
#### 1.3.2 Raspberry Pi 5: the power button

Behaviour on Raspberry Pi OS Bookworm, from the Raspberry Pi documentation:

| Action | Raspberry Pi OS **Lite** (the camera's OS) | With a desktop (not used on the camera) |
|---|---|---|
| **One short press** while running | Starts a **clean shutdown**. | Shows a shutdown/reboot/logout menu. |
| **Two quick presses** while running | – | Shuts down. |
| **One press** while shut down but still powered | **Starts the Pi** again. | Same. |
| **Press and hold** | **Hard power-off** (like pulling the plug). **Don't**: it can corrupt the SD card or the USB stick. | Same. |

The camera service turns the shutdown signal into a clean stop, so a clean shutdown writes a `service_stop` row to `events.csv` ([§19.2](#events-csv)).

**The button does nothing:**
- **Likely causes:** the paper clip doesn't reach the button through the pin hole (print or position issue, case README open issue 7 for the `flex` variant); the OS is hung (then only a hold, or unplugging, works); you're holding instead of pressing.
- **Checks:** look through the pin hole with a torch; after a press, run `journalctl -b -1 | tail -20` on the next boot to see whether a shutdown started.
- **Fix:** clean stringing out of the pin hole ([§11.8](#print-fit)); use a straight paper clip; press once, briefly. If the OS is hung, unplug and check [§1.2](#sd-corruption) afterwards.

**One press shut it down, but you meant to restart:** press once more while the LED shows halted. The Pi starts again.

<a id="led-zero2w"></a>
#### 1.3.3 Raspberry Pi Zero 2 W: the green ACT LED

The Pi Zero 2 W has a single green LED for power and SD activity, and no power button.

| What you see | Meaning |
|---|---|
| LED never lights | No power (check PWR IN, the supply and the cable), or the card has no readable boot partition. |
| Irregular flicker, then mostly on | Normal: by default the LED flashes off briefly during SD card activity. |
| Repeating pattern of long and short flashes | Firmware error code: [§1.3.4](#led-flash-codes). |
| Steady, no hotspot or SSH after several minutes | The OS probably hung during boot. Connect a screen (mini-HDMI) to see where. |

On the Zero 2 W, wait until the LED has stopped flickering for 10 s after `sudo shutdown -h now` before unplugging.

<a id="led-flash-codes"></a>
#### 1.3.4 LED warning flash codes (all models)

Count the **long** flashes, then the **short** ones. Long flashes always come first; sometimes there are none. The pattern repeats after a pause. From the Raspberry Pi documentation (*LED warning flash codes*):

| Long | Short | Meaning | Likely fix for Trellis |
|---|---|---|---|
| 0 | 3 | Generic failure to boot | Re-flash the card. |
| 0 | 4 | `start*.elf` not found | Bad or incomplete image: re-flash. |
| 0 | 7 | Kernel image not found | Bad or incomplete image: re-flash. |
| 0 | 8 | SDRAM failure | Hardware: escalate. |
| 0 | 9 | Insufficient SDRAM | Wrong image or hardware: escalate. |
| 0 | 10 | In HALT state | The board halted. Press the power button (Pi 5). |
| 1 | 2 | SD card overcurrent | Bad card: try another. |
| 2 | 1 | Partition not FAT | Card not flashed with Raspberry Pi Imager: re-flash. |
| 2 | 2 | Failed to read from the partition | Bad card or bad contact: reseat or replace the card. |
| 2 | 3 | Extended partition not FAT | Re-flash. |
| 2 | 4 | File signature or hash mismatch (Pi 4 and 5) | Re-flash. |
| 3 | 1 | SPI EEPROM error (Pi 4 and 5) | Bootloader EEPROM: escalate (recovery image). |
| 3 | 2 | SPI EEPROM write-protected (Pi 4 and 5) | Escalate. |
| 3 | 3 | I2C error (Pi 4 and 5) | Escalate. |
| 3 | 4 | Invalid secure-boot configuration | Escalate. |
| 4 | 3 | RP1 not found (Pi 5) | Hardware: escalate. |
| 4 | 4 | Unsupported board type | **Image too old for a Pi 5**: flash a current Bookworm (64-bit) image. |
| 4 | 5 | Fatal firmware error | Re-flash; then escalate. |
| 4 | 6 | Power failure type A | Supply: [§1.1](#undervoltage). |
| 4 | 7 | Power failure type B | Supply: [§1.1](#undervoltage). |

<a id="slow-boot"></a>
### 1.4 Slow boot, or the web page takes minutes to appear

**Symptom:** the hotspot appears, but `http://10.42.0.1/` doesn't answer for several minutes after power-on.

**Likely causes:**
1. **First boot after flashing:** 2–3 minutes. Later boots take about 1 minute.
2. **A dirty USB stick being repaired.** `trellis-usb-mount.service` runs `fsck.exfat` on the stick before mounting it, and the capture service waits for it (up to 6 minutes for a large stick that was pulled out without **Eject**).
3. The service is crash-looping ([§2.1](#camera-not-detected), [§5.1](#cannot-reach-service)).

**Checks:** `systemctl status trellis-usb-mount trellis-cam`; `journalctl -u trellis-usb-mount -b`.

**Fix:** wait for the stick check to finish. Always **Eject** the stick before pulling it ([§14](#usb-stick)). If the stick check fails every boot, take the stick out and repair it on a PC ([§14.5](#usb-repair-drive)).

---

<a id="camera"></a>
## 2. Camera

**Only one program can use the camera at a time.** While `trellis-cam` is running, `rpicam-still`, `rpicam-hello` (preview) or your own Picamera2 scripts fail with "camera in use" or "pipeline handler in use" errors. Stop the service before testing by hand, then start it again:
```bash
sudo systemctl stop trellis-cam
rpicam-still -o test.jpg --rotation 180
sudo systemctl start trellis-cam
```
`rpicam-hello --list-cameras` only lists the cameras, so it usually works while the service runs. `diagnose.sh` reports `Camera owner` / `Other camera users` if something else holds the camera.

<a id="camera-not-detected"></a>
### 2.1 Camera not detected / service crash-loops at start-up

**Symptom:** `rpicam-hello --list-cameras` says **No cameras available!**; `systemctl status trellis-cam` shows `activating (auto-restart)`; the hotspot is visible but `http://10.42.0.1/` never loads; `diagnose.sh` shows `[FAIL] Camera detection: no camera found`.

The last point matters: the service opens the camera **before** it starts the web server. If the camera can't be opened, there is **no web UI at all**. Only the log shows the reason (`could not configure camera: …`).

**Likely causes (most likely first):**
1. Ribbon not fully seated at one end, or a latch not closed.
2. Contacts on the wrong side. At the **Pi 5** end: contacts **away from the flap** (toward the Ethernet jack in this case). At the **camera** end: contacts **toward the camera PCB**.
3. **Folded 200 mm cable:** disturbed while folding or closing the lid, or creased ([§11.6](#folded-cable)).
4. Wrong cable: the Pi 5 (like the Zero) has the narrow **22-pin** connector, so it needs a 22-pin to 15-pin "Standard–Mini" cable. The 15-to-15 cable in some camera boxes doesn't fit.
5. Ribbon or connector damaged; a sharp crease ([§11.5](#ribbon-stub)).
6. `camera_auto_detect=1` removed from `/boot/firmware/config.txt`, or a wrong `dtoverlay=` for another sensor.
7. An old OS image.

**Checks:**
```bash
rpicam-hello --list-cameras
journalctl -u trellis-cam -n 50 --no-pager
dmesg | grep -i -E "imx708|rp1-cfe|csi|unicam"
grep -E "camera_auto_detect|dtoverlay" /boot/firmware/config.txt
```
`diagnose.sh` collects the same kernel lines under `Camera kernel messages`.

**Fix:**
- **Power off first** (never plug or unplug the ribbon with power on). Reseat both ends: lift the latch, push the cable in square and fully, close the latch until it clicks, tug gently. No gold should show at the edge of the latch on the contact side.
- Either CAM/DISP connector works on the Pi 5; the case is designed for the one **nearer the Ethernet jack**, and the software auto-detects it.
- Make sure `camera_auto_detect=1` is in `/boot/firmware/config.txt` (the default). For a manual overlay use `dtoverlay=imx708` (and `camera_auto_detect=0`).
- `sudo apt update && sudo apt full-upgrade -y && sudo reboot`.
- Try another cable. If both ends are seated correctly and it still fails, the cable may have **opposite-side** contacts ([§11.6](#folded-cable), case README open issue 1).

**When to escalate:** two known-good cables fail on the same board, or `dmesg` shows repeated `timeout` errors on a correctly seated cable.

<a id="camera-config-memory"></a><a id="22-could-not-configure-camera--cma-memory-errors-pi-zero-2-w"></a>
### 2.2 `could not configure camera`, memory errors and automatic fallbacks

*Renamed from "`could not configure camera` / CMA memory errors (Pi Zero 2 W)"; it now covers the Pi 5 fallbacks too.*

**Background:** the service configures the camera once with a full-resolution RGB stream (4608×2592, about 36 MB per buffer) plus a small YUV stream for live view, and a raw stream when RAW is on. These buffers come from the kernel's contiguous memory (CMA). When something doesn't fit, the code tries simpler configurations in this order and logs each failure:

1. With RAW on: the raw stream in the Pi 5's unpacked format, then the sensor's default raw format, then Picamera2's default; **then without a raw stream**.
2. For each of those: **2 buffers** (smoother live view), then **1 buffer**.

**What the log shows, and what it means:**

| Log line (`journalctl -u trellis-cam`) | Meaning |
|---|---|
| `resolution 4608x2592 exceeds the imx477 sensor (4056x3040); using full sensor resolution` | The configured resolution is bigger than the connected sensor (typically the HQ Camera with the CM3 default). Harmless: the full sensor size is used. |
| `camera configuration (raw=…, buffer_count=2) failed: …` followed by `camera configured: main=(4608, 2592) lores=(…) raw=… hflip=True vflip=True buffers=1` | Fine. The fallback worked. Live view may be a little less smooth during captures. |
| `RAW capture requested but no raw stream could be configured; saving JPEG only` | RAW is on, but no raw stream fitted. JPEGs continue; every sidecar gets `"RawError": "raw stream not configured"`. See [§15.1](#raw-not-written). |
| `could not configure camera: …` | Every configuration failed. The service crash-loops and there is no web UI. The error usually mentions memory allocation (`Cannot allocate memory`) or the camera itself ([§2.1](#camera-not-detected)). |
| `Out of memory: Killed process … (python3)` (in `journalctl -k`) | Ordinary RAM ran out during a capture. See [§15.2](#raw-memory). |

**Checks:** `grep -i cma /proc/meminfo`; `dmesg | grep -i cma`; `free -m`. `diagnose.sh` reports `CMA` and `CMA allocation`.

**Fix (try in order):**
1. Reboot. Fragmented CMA after a long uptime or a crashed camera process is a common cause.
2. Make sure nothing else uses the camera (no `rpicam-*` running).
3. Turn RAW off, or averaging down, if the failures started after you turned them on ([§15](#raw-averaging)).
4. Increase the CMA pool: `dtoverlay=vc4-kms-v3d,cma-256` in `/boot/firmware/config.txt`, then reboot **(unverified for this project)**. A bigger pool leaves less RAM for everything else.
5. As a last resort lower `camera.resolution` in `~/trellis/config.yaml` (for example `[2304, 1296]`) and `sudo systemctl restart trellis-cam`. This costs detail.

If a settings change in the web UI triggers this (changing flips, live-view size or RAW reconfigures the camera), the UI shows `Not saved: camera rejected the new settings: …` and the service restores the previous settings.

*Zero 2 W:* with 512 MB the CMA pool is tight; 1 buffer is normal there, and RAW is refused ([§15.1](#raw-not-written)).

<a id="colour-swap"></a>
### 2.3 Blue tint or red/blue swapped

**Symptom:** green plants look teal or blue, terracotta looks blue, a red object appears blue.

**Likely causes (most likely first):**
1. **White balance**, not a swap: purple or magenta horticultural LEDs, a white balance locked under different light, wrong manual gains, or auto-adjust changing the colour ([§16.1](#aa-colour-changed)). Colours are *shifted*, but red stays reddish.
2. **NoIR camera variant**: a pink or magenta cast in daylight, not a swap.
3. **Channel order.** The capture code configures the full-resolution stream as Picamera2 format `BGR888` and hands the array to Pillow as RGB. That relies on Picamera2 storing `BGR888` as `[R, G, B]` in memory. If a Picamera2 or libcamera version behaved differently, red and blue would be swapped in **saved photos** (TEST_PLAN CAM-02).

**How to tell them apart:** the **live view** uses a different path (the YUV stream through a JPEG encoder), so it isn't affected by the channel-order issue. Saved photos, snapshots and thumbnails are. Put something clearly red in front of the camera:
- Red in live view **and** in a captured photo, but with an overall tint → white balance. Use **Set colour & lock** (Status tab) under the real lighting, ideally with a grey card ([§5.6](#calibrate-lock)). Use white or high-CRI light where possible.
- Red in live view but **blue** in the captured photo → a genuine channel swap. Report it with the Picamera2 version (`dpkg -l python3-picamera2`) and a sample JPEG ([§12](#bug-report)). There is no config switch for it. Captures made in this state can be fixed afterwards by swapping the R and B channels; with RAW on, the DNGs are unaffected.

<a id="blurry"></a>
### 2.4 Blurry or soft photos

**Likely causes (most likely first):** the protective lens film is still on (everything hazy); focus locked at the wrong distance; plants grew towards the camera; condensation on the lens or window ([§11.2](#fogging)); the camera was bumped or the mount sagged ([§11.3](#gopro-mount)); averaging while plants moved ([§15.2](#raw-memory)).

**Checks:**
- Open a full-resolution photo from the **Gallery** and zoom in, or use **Focus check** on the Live tab (a 1:1 centre crop with a focus score).
- In the sidecars of a sharp and a blurry frame, compare `metadata.LensPosition` (dioptres = 1 / distance in metres, so 2.0 = 50 cm) and, with focus mode auto, `metadata.AfCycleSuccess`. `false` means autofocus failed for that frame (the log shows `autofocus cycle failed: …`).
- With auto-adjust, a `focus_drift` row in `events.csv` and the `sharpness_drop_pct` column of `captures.csv` show when the sharpness fell ([§16.4](#aa-focus-drift)).

**Fix:**
- Peel off the lens film.
- For research use, **lock focus** with the plants in place: the setup wizard's **Autofocus & lock** step ([§17.1](#setup-wizard)), **Calibrate & lock**, or *Focus → manual* with a **Lens position** in Settings. The −0.1 / +0.1 buttons in **Focus check** move the lens by 0.1 dioptre and switch focus to manual.
- Focus `auto` runs an autofocus cycle before every photo. Over weeks it can hunt onto a leaf or the background, making frames inconsistent. `continuous` behaves similarly. The auto-adjust focus mode `daily` runs autofocus once per day after lights-on instead ([§16](#auto-adjust)).
- If the plants will grow a lot towards the camera, focus slightly closer than the current canopy, or mount the camera higher. CALIBRATION.md §3.4 explains where to focus.
- *HQ Camera:* refocus by hand and tighten the ring's lock screw.

<a id="noisy-dark"></a>
### 2.5 Noisy, grainy or dark images

**Likely cause:** low light with auto exposure raises the analogue gain (noise), or manual exposure was locked when the scene was darker than during the experiment.

**Checks:** sidecar `metadata.AnalogueGain` and `metadata.ExposureTime` (µs). Gain above about 4 means visible noise. The **Status** tab shows **Light (last frame)**: mean brightness (0–255) and the lux estimate. **Check exposure** (Live tab) shows a histogram and warns `Shadows clipped (N% of pixels black) - raise the exposure or add light`.

**Fix:**
- Add light. That's the best fix.
- **Noise reduction: average N frames** (Settings → *Noise reduction & RAW*): 4 frames halve the noise. Lock the exposure first ([§15.3](#averaging-auto-exposure)).
- In manual exposure, use a longer exposure and lower gain (gain 1.0–2.0). Plants don't move fast, so 50–100 ms exposures are fine.
- Under mains-powered or PWM LED lighting, bands or frame-to-frame flicker can appear at short exposures. Use an exposure time that is a multiple of **10 000 µs** for 50 Hz mains or **8 333 µs** for 60 Hz **(unverified advice, TEST_PLAN IMG-08)**. With auto-adjust `bounded` exposure, set `bounded_exposure.flicker_period_us` to the same value.
- Re-run **Calibrate & lock** or **Set colour & lock** under the real experiment lighting.

<a id="slow-captures"></a>
### 2.6 Slow captures

**Expected on a Pi 5:** about 1–3 s per photo. After a capture request the code drops frames so settings settle (15 frames after a camera restart, 6 after a settings change), runs an autofocus cycle if focus is `auto`, grabs 1 frame (or N with averaging), then encodes a quality-93 JPEG **in software** (the Pi 5 has no hardware JPEG encoder) plus a thumbnail. A DNG adds about 24 MB of writing.

**Slower than usual? Likely causes:**
- **Averaging** adds about one frame time per extra frame ([§15.2](#raw-memory)).
- **RAW** on a slow SD card or cheap USB stick ([§15.2](#raw-memory)).
- Focus `auto` adds an autofocus cycle to **every** photo. Locked (`manual`) focus is faster and more consistent.
- Live view running at the same time: on the Pi 5 the live stream is also encoded in software and competes for CPU.
- Throttling ([§1.1](#undervoltage), [§11.1](#overheating)).
- A slow or worn card or stick: `journalctl -k` for `mmc` or `usb` errors.

Captures never overlap: the service waits until the previous one is stored. File names have 1-second resolution, and the service always waits at least until the next whole second between two captures.

<a id="image-orientation"></a>
### 2.7 Image upside down or mirrored

**Cause:** the Trellis case mounts the camera upside down (connector edge up), so the software rotates every image 180° **by default** (`camera.hflip: true` and `camera.vflip: true`). A camera outside the case (bench test) gives upside-down photos; a camera in the case gives upside-down photos if both flips were turned off.

**Fix:** in **Settings → Image**, set **Flip horizontally** and **Flip vertically** to match your mounting: both on for the case, both off for an upright camera. Only one of them on gives a mirror image. The setup wizard's **Framing** step has a **Turn picture 180°** button that does the same. Photos already taken keep their orientation; the renderer doesn't rotate them.

Changing the flips **clears a drawn auto-adjust reference patch** (it pointed at the old image position): `events.csv` gets an `auto_adjust_roi` row with the reason `image flip changed: reference patch cleared, draw it again`. Draw it again ([§16.3](#aa-patch)). It also invalidates a measurement calibration ([§17.4](#profile-invalidated)).

For manual tests with `rpicam-still`, add `--rotation 180`.

<a id="camera-timeout"></a>
### 2.8 "Camera not responding — restarting camera" (camera freeze recovery)

**Symptom:** the live view goes black or freezes, the wizard's checks and **Focus for the whole tray** answer *"Camera not responding — restarting camera"*, a red **Camera not responding** banner appears on every page, and `journalctl -u trellis-cam` shows libcamera errors such as `Dequeue timer of 1000000.00us has expired!` or `Camera frontend has timed out!` followed by `camera call frame did not return within 5.0 s: camera not responding`.

**Cause:** the camera stack (libcamera / the Pi's camera frontend) stopped delivering frames. Usual triggers: a loose or folded ribbon cable ([§11.6](#folded-cable)), under-voltage ([§1.1](#undervoltage)), overheating ([§11.1](#overheating)), or a rare libcamera fault.

**What the camera does by itself (no action needed in most cases):**

| Time | What happens |
|---|---|
| 0-5 s | Every camera call has a deadline (5 s per frame, 10 s for an autofocus cycle, longer for very long manual exposures). The waiting request gets HTTP 503 *"Camera not responding — restarting camera"* instead of hanging; further requests fail at once while the frozen call is still stuck. The live view ends after 10 s without a new frame. |
| ≤ 10 s | `/api/status` shows `camera_state: "not_responding"`, `error: "Camera not responding — restarting camera"` and the `camera_not_responding` alert. This works with the **schedule off** (setup wizard), because previews, picture checks and the live view count as camera use too. |
| 10-20 s | After 3 timed-out calls in a row (or 30 s of camera use without a single good frame) the watchdog closes the camera and opens it again inside the service, then takes one test frame. events.csv: `camera_not_responding`, then `camera_reopen` with `"ok": true`. Pages work again; the banner clears (`camera_recovered`). |
| ~30-60 s | If the re-open or its test frame fails or takes more than 30 s, or the camera freezes again within 3 minutes of a re-open, the service logs `watchdog_restart` (`reason: camera_not_responding`) and exits; systemd starts it again 10 s later with a fresh camera stack. |

Stopping the service is bounded too: `systemctl stop trellis-cam` finishes within about 12 s even with a frozen camera (the camera is closed with a 5 s limit, then the process exits), so systemd no longer has to kill it.

**If it keeps happening:** reseat the camera ribbon cable at both ends (power off first), check `vcgencmd get_throttled` (should be `0x0`), and check the case temperature. `grep -c camera_not_responding events.csv` shows how often it happened. A camera that never comes back after the service restart needs a reboot (`sudo reboot`) and then [§2.1](#camera-not-detected).

**Testing the recovery safely (hung-camera drill).** Without touching the camera hardware, you can make the service behave as if the camera froze:
```bash
touch ~/trellis/simulate-camera-hang     # next to config.yaml (the --config folder)
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' http://localhost/api/preview.jpg   # 503 after ~5 s
curl -s http://localhost/api/status | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["camera_state"], d["error"])'
journalctl -u trellis-cam -f             # within ~20 s: re-open, then watchdog_restart and a service restart
```
While the file exists every camera call blocks like a frozen libcamera call, so the in-process re-open cannot help and the watchdog restarts the service; it deletes the file just before it exits, so the restarted service comes back healthy. To stop the drill earlier, `rm ~/trellis/simulate-camera-hang`.

---

<a id="hotspot"></a>
## 3. Hotspot and phone connection

<a id="hotspot-not-visible"></a>
### 3.1 Hotspot SSID not visible

| Likely cause (most likely first) | Check | Fix |
|---|---|---|
| Pi still booting | Wait 2 minutes after power-on (3 on the first boot). | – |
| Hotspot switched off over Bluetooth (manually, or by the **auto-off** 30 min after a Bluetooth-started session with no phone, [§4.3](#ble-auto-off)), or with `hotspot.sh down` | `sudo /opt/trellis-cam/hotspot.sh status \| grep -v Password` → `Hotspot active: no`. `Autoconnect: no` means `hotspot.sh down` was used; after a Bluetooth off it stays `yes`. `journalctl -u trellis-ble \| grep -E "auto-off\|command"` | Turn it on over Bluetooth, power-cycle the camera (after a Bluetooth off), or `sudo /opt/trellis-cam/hotspot.sh up`. |
| **Wi-Fi country not set.** An access point won't start (or only uses a restricted channel set) without one. `hotspot.sh up` warns: `warning: Wi-Fi country is not set (iw reg: '00'). If the hotspot does not appear, run: sudo raspi-config nonint do_wifi_country <CC> …`; `diagnose.sh`: `[WARN] Wi-Fi country: not set` | `iw reg get` (look for `country 00` or none) | `sudo raspi-config nonint do_wifi_country NL` (your two-letter code), or `HOTSPOT_COUNTRY=NL /opt/trellis-cam/hotspot.sh up`. Run the second one **without** `sudo`: the script re-runs itself with sudo and passes `HOTSPOT_COUNTRY` through. Then reboot. |
| Wi-Fi blocked | `rfkill list` shows `Soft blocked: yes` for wlan; `diagnose.sh`: `[WARN] Wi-Fi radio: soft-blocked (rfkill)` | `sudo rfkill unblock wifi` (`hotspot.sh up` also does this). |
| Phone set to 5 GHz only, or an odd Wi-Fi setting | The hotspot is **2.4 GHz only** (band bg, channel 6, WPA2-PSK/CCMP), even on the Pi 5. | Let the phone use 2.4 GHz. Test with another phone or laptop. |
| Under-voltage reboot loop | [§1.1](#undervoltage) | Better supply. |
| Case on a metal bracket next to the antenna corner | The Pi 5's only antenna is at the bottom GPIO-side corner of the case. | Mount with plastic there (case README, *Wi-Fi*). |
| NetworkManager failed to start the AP | `journalctl -u NetworkManager -b \| grep -i -E "trellis-hotspot\|ap\|fail"` and `nmcli connection up trellis-hotspot` (prints the reason); `diagnose.sh`: `Hotspot … configured … but NOT active` | Re-run `sudo /opt/trellis-cam/hotspot.sh up`. It re-applies every setting. |

<a id="captive-portal"></a>
### 3.2 Joined the hotspot, but the captive-portal page doesn't pop up

**How it works:** the hotspot's DNS answers **every** name with 10.42.0.1. Phones check for internet by fetching a known URL (Apple `/hotspot-detect.html`, Android `/generate_204`, Windows `/connecttest.txt`, and so on). The camera's web server redirects these to `http://10.42.0.1/`, so the phone shows its "sign in to network" sheet with the camera page.

**Why it might not pop up (unverified: behaviour varies by OS version and vendor):**
- The phone already remembers this network as "no internet" or "don't check".
- Android **Private DNS** set to a specific provider bypasses the Pi's DNS. Set it to *Automatic* or *Off* while setting up.
- A VPN app or iCloud Private Relay is active.
- The phone checks over HTTPS. The camera only serves HTTP, so the check simply fails.
- The trellis-cam service isn't running ([§2.1](#camera-not-detected)).
- The captive-portal DNS rule is missing (`diagnose.sh`: `[WARN] Captive-portal DNS: missing`): re-run `sudo /opt/trellis-cam/hotspot.sh up`.

**Fix:** open a browser and type **`http://10.42.0.1/`** in full, including `http://`. Some browsers upgrade to `https://` on their own ("HTTPS-Only" / "Always use secure connections"), which fails. Allow the HTTP page when the browser asks, or turn that setting off for this site.

<a id="android-no-internet"></a>
### 3.3 Android: "No internet", page won't load, or it uses mobile data

**Symptom:** Android shows "Connected, no internet", and the page times out or loads something from the internet instead.

**Cause:** the hotspot has no internet by design. Android may prefer mobile data, or disconnect from a network without internet.

**Fix:** when Android asks, choose **keep the Wi-Fi connection / use this network without internet** (wording varies). If it doesn't ask, **turn mobile data off** while you use the camera. Use `http://10.42.0.1/`, not a host name.

<a id="ios-captive-sheet"></a>
### 3.4 iPhone / iPad: "No Internet Connection" and the captive sheet

The iOS captive-portal sheet is a limited mini-browser:
- **Downloads** (ZIP, CSV, full-size images) generally don't work inside it.
- The live stream may not display. The page then switches to refreshed snapshots automatically ([§5.2](#live-view)).
- If you tap **Cancel** in the sheet, iOS may offer to use the network without internet. Choose that to stay joined (wording varies by iOS version, unverified on all versions).

**Fix:** after joining, open **Safari** and go to `http://10.42.0.1/`. Use Safari for the setup wizard (`http://10.42.0.1/setup`) too.

<a id="page-wont-load"></a>
### 3.5 Page won't load at 10.42.0.1

Work through this list:
1. Are you actually on the camera's Wi-Fi? Phones often silently rejoin a known network with internet.
2. Is the address exactly `http://10.42.0.1/`? Not https, and no `:8080`. The service is started with `--port 80`; the `web.port: 8080` in `config.example.yaml` only applies when you run `python3 -m trellis_cam` by hand.
3. Is the service running? Over SSH: `systemctl status trellis-cam` and `curl -s http://127.0.0.1/api/status`. If it's crash-looping, read the log ([§2.1](#camera-not-detected), [§2.2](#camera-config-memory), [§5.1](#cannot-reach-service)).
4. Is the service still waiting for a USB stick check ([§1.4](#slow-boot))?
5. Did the phone get an address? `sudo /opt/trellis-cam/hotspot.sh status | grep -v Password` lists DHCP leases under "Connected clients". The phone's Wi-Fi details should show `10.42.0.x`.
6. Mobile data or VPN interference ([§3.3](#android-no-internet)).
7. Is something else on port 80? `sudo ss -ltnp | grep ':80 '`. Only `python3` should be listening. `diagnose.sh`: `[FAIL] Port 80: nothing listening` means the web server failed to bind.

<a id="hotspot-and-wifi"></a>
### 3.6 Hotspot and normal Wi-Fi at the same time

**Not supported.** The Pi has one Wi-Fi radio (`wlan0`), and running an access point plus a client connection on it isn't reliable. Hotspot mode **replaces** client mode. While the hotspot is up the Pi has **no internet and no NTP** (which is why the web UI sets the clock from your phone, [§7](#time)).

To get internet temporarily (for `apt` updates or `git pull`): `sudo /opt/trellis-cam/hotspot.sh down` → update over your normal Wi-Fi → `sudo /opt/trellis-cam/hotspot.sh up`. Ethernet works alongside the hotspot, but on the Pi 5 build the port is inside the case ([§0.5](#lockout-ports)).

<a id="local-name-conflict"></a>
### 3.6a `.local` name stops working after switching the hotspot

**Symptom:** after switching from the hotspot back to normal Wi-Fi (or the other way), `http://<hostname>.local` (for example `http://trellis-cam1.local`) doesn't load, but the camera is on the network (its IP address works). `journalctl -u avahi-daemon -b` shows `Host name conflict, retrying with Trellis-CAM1-2`, and the camera is now `Trellis-CAM1-2.local`. `diagnose.sh`: `[WARN] .local name: avahi publishes Trellis-CAM1-2.local, not Trellis-CAM1.local`.

**Cause:** avahi-daemon saw its own earlier announcement on the new network and picked a new name.

**Fix:** `sudo systemctl restart avahi-daemon`. `hotspot.sh up|down` (and the web UI Hotspot switch, which uses them) now restart avahi after every switch; if you still see `-2`, update the camera (`git pull`, then `sudo bash device/install.sh`). Meanwhile `http://<hostname>-2.local` or the IP address work.


<a id="join-fallback"></a>
### 3.6b "Join now" failed and the hotspot came back

**Symptom:** after **Settings → Connectivity → Join now**, the camera never appeared on that Wi-Fi network; a minute later its hotspot was back, and the page shows "Last network change: Couldn't join '…' within 45 s … The camera went back to the hotspot".

**Cause:** the camera tried the network for 45 seconds and didn't get connected with an address, so it went back (to the previous network, else the hotspot) on purpose, to stay reachable. Usual reasons: wrong password; the network is out of range or 5 GHz-only on a channel the Pi can't use; a network with a sign-in page (guest/captive portal); a network that needs a username (eduroam, WPA2-Enterprise: not supported from the page); MAC address registration required by the lab IT.

**Fix:** check the name and password (Forget the network, then Add it again with the right password) and try again close to the access point. `sudo journalctl -u 'trellis-net-wifi-join-*' -b` and `cat /var/lib/trellis-net/last-change.json` show what happened. If the page says the hotspot did **not** come back either, power-cycle the camera (the hotspot starts at boot) or switch the hotspot on over Bluetooth (4.4).

If changing the **hotspot name/password** fails the same way, the camera restores the previous name and password after 30 seconds: rejoin the old hotspot.

### 3.7 Live view or downloads are slow over the hotspot

The hotspot is 2.4 GHz with a small on-board antenna inside a plastic case. Expect a few MB/s at best. Stand close to the camera, keep the case away from metal, stop live view while downloading, and disconnect any Bluetooth connection once the hotspot is up ([§4.6](#ble-wifi-coexistence)). For weeks of data, use the USB stick instead ([§14](#usb-stick)).

---

<a id="bluetooth"></a>
## 4. Bluetooth hotspot toggle

The `trellis-ble` service (installed by default; `install.sh --no-ble` skips it) lets a phone turn the hotspot on and off over Bluetooth Low Energy. Full protocol details are in [`device/ble/README.md`](../device/ble/README.md).

<a id="ble-not-advertising"></a>
### 4.1 The camera isn't advertising / nRF Connect can't find it

**Checks:**
```bash
systemctl status trellis-ble
journalctl -u trellis-ble -n 100 --no-pager
sudo bluetoothctl show                     # controller present? "Powered: yes"?
rfkill list                                 # Bluetooth soft/hard blocked?
sudo python3 /opt/trellis-cam/ble/trellis_ble.py --config /etc/trellis/ble.conf --check-config
```

| Log line | Meaning / fix |
|---|---|
| `advertising as 'Trellis-...', service a5520001-...` | Working. Look for that name, possibly shortened (see below). |
| `no BLE adapter with GattManager1 + LEAdvertisingManager1 found` | No Bluetooth controller. Check `sudo bluetoothctl show`, make sure `/boot/firmware/config.txt` has **no** `dtoverlay=disable-bt`, run `sudo systemctl enable --now bluetooth`, then `sudo systemctl restart trellis-ble`. |
| `RegisterAdvertisement failed (...); retrying without LocalName` | BlueZ rejected the name; the device shows as unnamed with service `a5520001-...`. In nRF Connect, filter by that UUID. |
| `RegisterAdvertisement failed: ...` / `RegisterApplication failed: ...` | BlueZ refused. Try `sudo systemctl restart bluetooth trellis-ble`. |
| `bluetoothd went away; exiting so systemd restarts us` | Bluetooth restarted. The service restarts on its own after 5 s. |
| `config error: ...` (for example `pin must be 4-16 letters/digits`, `missing [ble] section`) | Fix `/etc/trellis/ble.conf` (root-only), then `sudo systemctl restart trellis-ble`. |
| `missing D-Bus bindings (...); run: sudo apt install python3-dbus python3-gi` | Re-run `sudo bash device/ble/install_ble.sh`. |

**The name looks wrong:** a BLE advertisement only has 31 bytes. The 128-bit service UUID uses most of them, so BlueZ shortens the name, for example to `Trellis-`. The full name (`Trellis-<hostname>`, or the hostname if it already starts with "trellis") appears after you connect.

**Phone side:** Android needs Bluetooth **and** Location / "Nearby devices" permission for the app or Chrome. Stand within a few metres.

<a id="ble-pin-lockout"></a><a id="42-wrong-pin-lockout-and-finding-the-pin"></a>
### 4.2 Wrong PIN, lockout, and the result codes

- The PIN is in the **lab password store**. On the camera it is only in `/etc/trellis/ble.conf` (root-only), never in `config.yaml`, because the web UI serves that file to every hotspot client. Forgotten PIN: set a new one ([§0.5](#lockout-ble)).
- Write format: `<PIN>:on`, `<PIN>:off` or `<PIN>:toggle`, as **UTF-8 text**, to characteristic `a5520002-27c6-44ee-8979-b973bc7a8973`. In nRF Connect choose **TEXT** (Android) or **UTF8** (iOS), not "Byte Array". At most 64 bytes.
- Read the **Result** characteristic `a5520004-...` to see what happened. Every result fits in 64 bytes. The write itself only returns a generic error.

| Result | Meaning |
|---|---|
| `pending:on` → `ok:on` | Accepted. The hotspot starts within about 5–15 s. |
| `err:pin (4 left)` | Wrong PIN, 4 tries left before a lockout. |
| `err:pin, locked 61s` / `err:locked 57s` | Locked out ([§0.5](#lockout-ble)). |
| `err:format` | Not `<PIN>:on/off/toggle`, or not UTF-8 text. |
| `err:busy` | A previous command is still running. Wait about 15 s. |
| `err:hotspot not set up (run hotspot.sh up)` | The `trellis-hotspot` connection doesn't exist. Bluetooth only switches an existing hotspot on and off ([§4.5](#ble-on-fails)). |
| `err:still off` / `err:still on` / `err:<message>` | `nmcli connection up/down trellis-hotspot` failed. See `journalctl -u trellis-ble` (`hotspot on failed: ...`) and [§3.1](#hotspot-not-visible). |
| `auto-ok:off` | The auto-off timer turned the hotspot off ([§4.3](#ble-auto-off)). |

<a id="ble-auto-off"></a>
### 4.3 The hotspot turns itself off ("auto-off")

**This is by design.** With the default `auto_off_minutes = 30` in `/etc/trellis/ble.conf`, the Bluetooth service turns the hotspot off after **30 minutes with no Wi-Fi client**, but **only if the hotspot was switched on over Bluetooth**. A hotspot that is on at boot is never switched off automatically. Auto-off does **not** disable autoconnect, so the next boot brings the hotspot back.

**Check:** `journalctl -u trellis-ble | grep -E "auto-off|command"` shows lines such as `auto-off: no Wi-Fi clients for 30 min` and `command off -> ok:off`.

**Fix:** turn it on again over Bluetooth, or power-cycle. To stop Bluetooth-started hotspots switching off, set `auto_off_minutes = 0` in `/etc/trellis/ble.conf` and `sudo systemctl restart trellis-ble`. Capturing isn't affected: photos are taken whether the hotspot is on or off.

<a id="ble-toggle-page"></a>
### 4.4 Web Bluetooth page (`toggle.html`) doesn't work

| Symptom | Cause / fix |
|---|---|
| "**Web Bluetooth is not available in this browser.**" | iOS Safari and Firefox don't support Web Bluetooth. On iPhone use nRF Connect (or the *Bluefy* browser). On Android and desktop use Chrome or Edge. |
| Same message in Chrome on Android, or **Connect** does nothing | Web Bluetooth needs a **secure context**: `https://`, `http://localhost`, or a local file on desktop. Host `toggle.html` on an HTTPS static host and bookmark it. |
| "**Bluetooth can't be used from this address.**" | You opened the copy the camera serves (`http://10.42.0.1/ble` or `http://<camera>/ble`). Plain `http://` can't use Bluetooth: download the page and open the saved file (desktop), or use your lab's `https://` link. |
| Can't load the page in the field | It isn't an offline app. It needs mobile data or an already-open tab. The camera's own `http://10.42.0.1/` serves only a download copy (no Bluetooth from there). |
| Photo: "Enter the PIN to see the photo." / photo stays empty | The photo needs the PIN (Unlock). The unlock ends after 30 minutes or when Bluetooth disconnects; the page unlocks again by itself if the PIN is remembered. |
| Photo: "The camera app is not responding" | The `trellis-cam` service is down or restarting. The hotspot switch still works. Turn the hotspot on and open the camera page, or check `systemctl status trellis-cam`. |
| Photo: "No photo yet." | The camera has not taken a photo since it was set up (or the schedule never ran). |
| Photo: "Could not prepare the photo (...)" | The newest thumbnail couldn't be read (for example the USB stick was just pulled). It retries every minute. |
| "This camera's software has no Bluetooth photo yet" | The camera runs older software without the photo characteristics. Update it (re-run `install.sh`). |
| "No camera selected." | You closed Chrome's device chooser. Tap Connect again and pick `Trellis-...`. |
| "Connection failed: ..." | Out of range, Bluetooth off, missing permission, or another phone is connected. |
| "Enter the PIN first (printed by install_ble.sh)." | The PIN field is empty or not 4–16 letters/digits. Take the PIN from the lab password store. |

<a id="ble-on-fails"></a><a id="45-ble-on-fails-or-you-dont-know-the-hotspot-password"></a>
### 4.5 Bluetooth "on" fails because the hotspot was never set up

Bluetooth never creates the hotspot or changes its password: it only starts the existing `trellis-hotspot` connection. If it was never set up (`install.sh` without `--hotspot`), `on` fails with `err:hotspot not set up (run hotspot.sh up)`. Set it up once over SSH with `sudo /opt/trellis-cam/hotspot.sh up <ssid> '<password>'` before going into the field (this turns the hotspot on and replaces normal Wi-Fi straight away), and store the password in the lab password store.

<a id="ble-wifi-coexistence"></a>
### 4.6 Bluetooth and Wi-Fi share one radio

On the Pi 5 (and the Zero 2 W), Wi-Fi and Bluetooth share one 2.4 GHz chip and antenna. An active Bluetooth connection can reduce Wi-Fi throughput and make both links flakier at range. **Disconnect Bluetooth once the hotspot is on.** If the phone drops the Bluetooth link while the hotspot switches, just reconnect: the command still completes on the Pi.

---

<a id="web-ui"></a>
## 5. Web UI and live view

<a id="cannot-reach-service"></a>
### 5.1 "Cannot reach the camera: …" / service won't start

- `Cannot reach the camera: …` in the UI (or in the setup wizard) means the phone can't reach the web server at all. See [§3.5](#page-wont-load).
- **The service refuses to start with a bad config.** The log shows `invalid configuration in /home/<user>/trellis/config.yaml: <reason>` (the same messages as in [§5.4](#settings-rejected)), or a YAML parse error after a hand edit. Fix the file (spaces, not tabs), or move it aside to get defaults back: `mv ~/trellis/config.yaml ~/trellis/config.yaml.bad && sudo systemctl restart trellis-cam`. A missing config is recreated from defaults (you lose your settings, not your photos; USB-stick storage is on by default again).
- **Camera error: …** (red banner) / the **Error** line on the Status tab shows the **last** capture error, for example `Capture failed: …`, `Saving capture failed: …`, `Low disk space on SD card: …` or `USB stick required but missing`. It clears after the next successful capture.
- `diagnose.sh`: `[FAIL] Active`, `[WARN] Restarts`, `[FAIL] Web API: no response from …`.

**Escalate** if the service restarts in a loop with a Python traceback that doesn't mention the camera or the config: attach the log ([§12](#bug-report)).

<a id="live-view"></a>
### 5.2 Live view: frozen, slow, or stops

| Symptom | Cause / fix |
|---|---|
| "**Live view stopped after 10 minutes.** Tap Start live view to continue." | Deliberate: a forgotten phone shouldn't keep the camera busy and the Pi warm. The server also cuts any stream after 15 minutes. Tap the button again. |
| Stops when you switch tabs or lock the phone | Deliberate. It resumes when you come back to the Live tab. |
| "Live stream unavailable in this browser — showing refreshed snapshots instead." | The browser (often the iOS captive sheet or an in-app browser) can't show the MJPEG stream, so the page polls single snapshots. Open the page in a normal browser ([§3.4](#ios-captive-sheet)). |
| Very low frame rate or long lag | 2.4 GHz link at range, Bluetooth connected at the same time ([§4.6](#ble-wifi-coexistence)), a capture in progress (live view pauses briefly while a full frame is captured, longer with averaging), or CPU load: on the **Pi 5** the stream is always encoded in software (log: `live view started (jpeg encoder on lores …)`). *Zero 2 W:* `live encoder mjpeg failed to start: …` followed by the jpeg encoder means the hardware encoder failed; a restart usually fixes it. |
| `could not start live view encoder: …` | Both encoders failed. `sudo systemctl restart trellis-cam`; if it repeats, [§2.2](#camera-config-memory). |
| Image freezes on one frame, or the live view goes blank | When no new frame arrives for 2 s, the server repeats the last one; after 10 s without a new frame it ends the stream and the camera counts as not responding. The service re-opens the camera by itself, or restarts ([§2.8](#camera-timeout)). Tap **Start live view** again after a few seconds. |
| Live view and photo framing differ slightly | Live view is a scaled stream of the same field of view, at the photo's aspect ratio (16:9 on the CM3, 4:3 on the HQ Camera). If it doesn't match, report it. |

Live view doesn't stop scheduled captures. They still run while you watch.

<a id="preview-errors"></a><a id="53-preview-errors"></a>
### 5.3 Preview, exposure-check and focus-check errors

*Renamed from "Preview errors".*

| Message | Where | Cause / fix |
|---|---|---|
| `Camera not responding — restarting camera` (HTTP 503, `camera_timeout: true`) | Preview, live view, picture checks, focus sweep, focus check | A camera call missed its deadline (5 s per frame). The camera is re-opened or the service restarts by itself within about a minute ([§2.8](#camera-timeout)). Try again then. |
| `Camera busy — try again in a few seconds` (HTTP 503, `busy: true`) | Same | Another camera operation (a photo with averaging, a focus sweep, a calibration) held the camera for more than 10 s. Wait and retry. |
| `Preview failed: <message>` (HTTP 503) | Snapshot fallback of the live view (`/api/preview.jpg`) | `camera not configured` means the camera failed to start ([§2.1](#camera-not-detected), [§2.2](#camera-config-memory)). Other messages come from Picamera2: check the log. |
| `Exposure check failed: <message>` | **Check exposure** | Same causes as above. |
| `Focus crop failed: <message>` | **Focus check** (Live tab) and the wizard's focus step | Same causes. The crop is a 1:1 centre crop of a full-resolution frame, so it is slower than live view; wait for it. |
| `Highlights clipped (N% of pixels) - lower the exposure` / `Shadows clipped (N% of pixels black) - raise the exposure or add light` | Exposure check result | Not an error: more than 1% of pixels white, or more than 5% black. Adjust exposure or light ([§2.5](#noisy-dark)). |

The exposure check in Settings checks the **saved** settings: save first.

<a id="settings-rejected"></a>
### 5.4 Settings rejected

The settings page shows **"Not saved: <message>"**. The messages come from the service's validation and are the same ones the log shows at start-up ([§5.1](#cannot-reach-service)). Common ones:

| Message | Fix |
|---|---|
| `Please fill in: <field>` | A number field is empty (checked in the browser). |
| `camera_id must be 1-64 characters of letters, digits, '.', '_' or '-' (it is used in file names); got '...'` | No spaces or other special characters; it can't start with `.`, `_` or `-`. Keep it ≤ 17 characters so it fits the label ([§17.1](#setup-wizard)). |
| `schedule.interval_seconds must be >= 10, got 5` | Minimum interval is 10 s. |
| `schedule.active_hours: invalid time '...', expected HH:MM` | Use 24-hour `HH:MM`. |
| `camera.jpeg_quality must be <= 100, got ...` | Range 1–100. |
| `camera.exposure.analogue_gain must be >= 1.0, got ...` | Range 1.0–64 (the IMX708 sensor itself tops out around 16). |
| `camera.white_balance.colour_gains must be > 0` | Both gains must be positive. |
| `camera.focus.lens_position must be <= 32.0, got ...` | Dioptres, 0 = infinity. Realistic values are 0–10. |
| `camera.averaging.frames must be <= 16, got 20 (number of frames to average: 1 = off, up to 16; 4-8 recommended)` | Use 1–16 ([§15](#raw-averaging)). |
| `camera.raw.enabled: RAW (DNG) capture needs a board with at least 1 GB RAM (this one has N MB); …` | Only on a board with less than about 700 MB (Zero 2 W). Turn RAW off. |
| `camera.raw.every_n must be >= 1, got 0` | 1 = a DNG with every photo. |
| `storage.usb.label must be 'any' (use any USB stick) or a volume label of 1-11 letters, digits, '_' or '-' (only sticks with that label are used); got '...'` | Use `any` (the default) unless you want to restrict the camera to one label ([§14](#usb-stick)). |
| `storage.usb.fallback must be one of sd, skip; got '...'` | `sd` (default) or `skip`. |
| `unknown setting '...'` | A hand-written API call, a stale page, or an auto-adjust key that doesn't exist (`unknown setting 'camera.auto_adjust.…'`). Reload the page. |
| `camera rejected the new settings: ...` | The camera couldn't apply them (often memory after a resolution, flip or RAW change, [§2.2](#camera-config-memory)). The old settings are restored. |

Settings saved from the UI are written to `~/trellis/config.yaml`. Comments you added to that file by hand are **lost** when the UI saves it. Every change is logged as a `config_change` row in `events.csv` ([§19.2](#events-csv)).

<a id="zip-download"></a>
### 5.5 ZIP download problems

The **ZIP** button on a day in the **Gallery** streams that day's photos and sidecars as an uncompressed ZIP named `<camera_id>_<YYYY-MM-DD>.zip`, with the logs (`captures.csv`, `skipped.csv`, `events.csv`) under `_meta/`. With RAW on, **ZIP + RAW** includes the DNGs. It's built on the fly, so:
- **There's no total size or progress percentage.** A full day can be several hundred MB (several GB with DNGs) and take minutes over the hotspot.
- **If the download is interrupted** (phone sleeps, you walk out of range), the file is truncated and won't open. Download it again and keep the phone awake and close. For many days of data, use the USB stick ([§14](#usb-stick)) or `scp` ([§8.1](#sd-card-windows)).
- **It doesn't work inside the iOS captive sheet.** Use Safari ([§3.4](#ios-captive-sheet)).
- **macOS Archive Utility** sometimes fails on large streamed ZIPs (unverified). Use `unzip <file>.zip` in Terminal. Windows Explorer and 7-Zip handle them.
- The ZIP serves the day from the **active medium**. Photos that are still on the other medium (for example on the SD card during a fallback) are not in it: move them first ([§14.6](#usb-photos-on-sd)).

<a id="calibrate-lock"></a>
### 5.6 Calibrate & lock and Set colour & lock problems

*New section. TEST_PLAN CAM-07 should point here (it currently says §5.2).*

**Calibrate & lock** (Status → *Actions*) lets the camera auto-adjust once, then copies the measured exposure, white balance and focus into manual settings. **Lock only** re-measures one of them. **Set colour & lock** (Status → *Automatic adjustment*, Settings, and the setup wizard's colour step) measures colour and brightness and locks them, using a grey or white card if one is in view.

| Message | Cause / fix |
|---|---|
| `Locked, but the camera was still adjusting after N s (flickering or changing light?). Check the light is steady and calibrate again.` | The automatic exposure or white balance didn't settle within 5 s. The values are locked anyway. Wait for the lights to warm up, stop flicker ([§2.5](#noisy-dark)), keep people and shadows out of the frame, and repeat. |
| `Locked, but the camera was still adjusting (flickering or changing light?). Try again with steady light.` | The same for **Set colour & lock**. |
| `No grey/white card was recognised in the frame: the camera's own white balance was locked instead. Hold the card flat, filling the middle of the picture, and try again - or keep this result.` | You ticked "a grey or white card is under the camera" but none was found. Hold it flat, at plant height, in the middle of the picture, without glare. |
| `Calibration failed: calibration returned no usable values` | The camera returned no exposure, white balance or focus data. Check the log; try again after the camera has been running for a few seconds. |
| `Setting colour failed: white balance calibration returned no colour gains` | The same for **Set colour & lock**. |
| `Calibration failed: <message>` (other) | Usually a camera error: [§2.1](#camera-not-detected), [§2.2](#camera-config-memory). |

Each successful run writes a row to `events.csv` (`calibrate` or `set_colour_lock`), with the locked values and whether they settled. **A recalibration is a discontinuity in the data:** note it, and see [§17.4](#profile-invalidated) for its effect on a measurement calibration.

<a id="settings-import"></a>
### 5.7 Copying settings to another camera (export / import)

- **Export settings** (Settings tab) downloads the camera and schedule settings as YAML (or JSON).
- **Import** applies only the camera and schedule sections. The camera ID, storage and network settings are **not** changed.
- Errors: `Settings file too large`, `Empty settings file`, `Cannot read settings file: …`, `settings file must contain a mapping (JSON object / YAML document)`, `no 'camera' or 'schedule' section found in the settings file`, plus any validation message from [§5.4](#settings-rejected).
- The import is logged as `config_import` in `events.csv`. White balance and exposure values are camera-specific: run **Set colour & lock** on the new camera afterwards.

---

<a id="capture-schedule"></a>
## 6. Capture and schedule

<a id="no-photos"></a>
### 6.1 No photos are being taken

Open the **Status** tab and check these in order:

| Status line | What to look for |
|---|---|
| **Schedule** | `PAUSED` → press **Resume schedule** (the button says "Pause schedule" when it's running). The setup wizard may have paused it ([§17.1](#setup-wizard)). In config: `schedule.enabled: true`. |
| **Active hours** | `06:00–22:00 (outside window)` → no captures until the window opens. Active hours use the **Pi's local time zone** ([§7.4](#timezone)). |
| **Next capture** | At most one interval away. Much further: [§6.3](#clock-jump-slots). |
| **Skipped (dark)** | A rising count means frames were **discarded as dark** ([§6.2](#dark-skip)). |
| **Saving to** | `nowhere (skipping)` means the USB stick is missing and the fallback is `skip` ([§14.6](#usb-photos-on-sd)). |
| **Disk free** | Captures stop below `storage.min_free_mb` (default 500 MB) on the active medium ([§6.4](#low-disk)). |
| **Error** | The last capture error ([§5.1](#cannot-reach-service)). |

Also check the log: `journalctl -u trellis-cam -n 100 --no-pager | grep -E "captured|skipped|failed|skipping|slot"`.

Scheduled times are aligned to the clock: with a 600 s interval, photos are taken at hh:00, hh:10, hh:20 and so on. Alignment counts from the Unix epoch in UTC, so intervals that don't divide an hour evenly give irregular-looking clock times. That's expected.

<a id="dark-skip"></a>
### 6.2 Dark-frame skipping too aggressive (or not aggressive enough)

**How it works:** for every **scheduled** shot (never for **Capture now**), the camera looks at the **first** frame before anything is written. The slot is **skipped** if the mean brightness (0–255) is below `min_brightness` (default 10) **or** the camera's lux estimate is below `min_lux` (default 5). With averaging, the final averaged image is checked again (the lights may go off mid-capture). Nothing is stored; the skip goes to `skipped.csv` ([§19.3](#skipped-csv)) and the journal as `skipped dark frame (lux 3.20 < 5)`.

**Symptom:** frames missing while the lights were on; gaps in the timeline; **Skipped (dark)** rising during the day; the wizard's test photo shows `The test photo would count as DARK and be skipped: check the lights / thresholds`.

**Checks:**
- Status → **Light (last frame)**: for example `brightness 42.5, 3.1 lux`. Compare with the thresholds.
- `tail ~/trellis-data/skipped.csv` (or on the stick): was the `reason` brightness or lux?
- **Capture now** with the lights on and off; compare the values.

**Fix:**
- Easiest: the setup wizard's **Lights & dark-skip** step measures lights ON and OFF and sets thresholds between them ([§17.1](#setup-wizard)).
- By hand (Settings → *Skip scheduled photos when it's dark (lights off)*): a dim scene where **lux** fires with the lights on → set **Min. light (lux)** to `0` and rely on brightness. The lux figure is the camera's estimate, not a calibrated meter.
- A deliberately dark scene: lower **Min. brightness**.
- Night frames still kept: raise the thresholds slightly. Under **auto** exposure the camera brightens a dark scene, so the lux test is the one that catches darkness there.
- No skipping at all: untick the checkbox. You can still drop dark frames later with `--min-brightness`.

The dark-skip thresholds also drive the **lights-on detection** of auto-adjust's daily mode ([§16.2](#aa-daily)). The **Skipped (dark)** counter resets when the service restarts; `skipped.csv` is the permanent record.

<a id="clock-jump-slots"></a>
### 6.3 Missed slots after a clock jump

**Symptom:** the log shows `skipping slot 2026-05-01T07:10:00Z: 312 s late (clock jump?)`.

**Cause:** the system clock jumped **forward** while the scheduler was waiting, typically when the phone sets the clock ([§7.2](#phone-time-sync)) or NTP syncs after boot. A slot more than 60 s late is skipped rather than taken at the wrong moment. Capturing resumes at the next slot. Expected and harmless; it is not written to `skipped.csv`.

**The clock jumps backwards** (the Pi was ahead and gets corrected): the log shows `clock moved backwards by N s; rescheduling` or `clock moved backwards while waiting; rescheduling`, and the scheduler plans the next slot from the new time. Photos taken in the repeated period can collide with existing names ([§6.5](#duplicate-suffix)). See also [§20.2](#integrity-clock).

<a id="low-disk"></a>
### 6.4 Low disk space

These limits apply to the **active medium** (the USB stick when it is in use, otherwise the SD card):

- At under 1 GB free, the UI shows **"Low disk space: N MB free on the SD card."** (or "…on the USB stick."). Captures continue.
- With RAW on, DNGs stop first: **"RAW (DNG) paused: N MB free on the SD card (DNGs need more than M MB); JPEGs continue down to K MB"** ([§15.1](#raw-not-written)).
- Below `storage.min_free_mb` (default 500 MB) every capture is refused with **"Low disk space on SD card: N MB free (minimum 500 MB) - capture skipped"** (or `on USB stick <name>`). **Nothing is deleted automatically.**
- While the camera **falls back** from a missing stick to the SD card, it keeps `storage.usb.sd_reserve_mb` (default 2048 MB) **more** free on the SD card, because the OS runs from it. So SD-card captures stop at 2.5 GB free in that case.

**Fix:** copy the data off ([§8.1](#sd-card-windows), [§14](#usb-stick)), check the copy ([§20.3](#integrity-verify)), then delete old day folders, for example `rm -r ~/trellis-data/2026-05-0[1-9] ~/trellis-data/.thumbs/2026-05-0[1-9]`. Longer term: a USB stick, a larger card, a longer interval, active hours, a lower JPEG quality, or RAW less often. `diagnose.sh` estimates the days left (`Disk days left (RAW on)`, `Stick free space`).

<a id="duplicate-suffix"></a>
### 6.5 What `_2` at the end of a filename means

Files are named `<camera_id>_YYYYMMDDTHHMMSSZ.jpg` (UTC). Because the service never takes two frames in the same second, a name only exists already if the **clock went backwards**, for example after a power cut without the RTC battery ([§7.1](#wrong-time-power-cut)). The new photo is saved as `…_2.jpg` (`_3`, …) instead of overwriting, and the log shows `file <name> exists; using suffix _2`. `diagnose.sh` reports `[WARN] Duplicate timestamps`.

`_2` files mark a period when the **timestamps are wrong**. Note it in your lab notebook and see [§20.2](#integrity-clock).

<a id="storage-layout"></a>
### 6.6 Where things are stored

```
trellis-data/                                   # SD card: ~/trellis-data
                                                # USB stick: /media/trellis-usb/trellis-data/<camera_id>/
  2026-05-01/                                   # folder = Pi's LOCAL date
    trellis-01_20260501T070000Z.jpg             # name = UTC time
    trellis-01_20260501T070000Z.json            # sidecar (section 19.5)
    trellis-01_20260501T070000Z.dng             # RAW, if on (section 15)
  .thumbs/2026-05-01/...                        # web-UI thumbnails
  captures.csv                                  # one row per kept photo ON THIS MEDIUM
  skipped.csv                                   # one row per skipped slot (dark / no_storage)
  events.csv                                    # calibrations, settings changes, USB events ...
  setup_report.json                             # last setup-wizard report
  _calibration/<session>/...                    # calibration-wizard shots (not in the gallery)
  _analysis/segment/...                         # desktop segmentation results (after copying)
```

Because the folder uses the local date and the name uses UTC, a photo taken at 00:30 local time in UTC+2 sits in the `05-01` folder but has `20260430T223000Z` in its name. That's expected.

Each medium keeps **its own** CSVs next to its photos. **Move photos from SD to USB** moves the photos and their CSV rows to the stick ([§14.7](#usb-migration)).

---

<a id="time"></a>
## 7. Time and timestamps

<a id="wrong-time-power-cut"></a><a id="71-wrong-dates-or-times-after-a-power-cut-no-rtc"></a>
### 7.1 Wrong dates or times after a power cut

**Cause:** in hotspot mode the Pi has no internet for NTP. The Pi 5 has a built-in real-time clock, but **without the RTC battery** it loses the time when power is cut, and restarts from the time `fake-hwclock` last saved (roughly hourly and at a clean shutdown). The clock is then **behind** by about the length of the outage until someone opens the web UI from a phone.

**Checks:**
- Status → **Pi clock**: `… (not NTP synced)` with a time that doesn't match your phone. **Real-time clock** shows whether an RTC is present.
- On the Pi: `timedatectl`, `date`, `sudo hwclock -r`.
- Afterwards: sidecars have `"ntp_synced": false`. In hotspot mode that's **always** the case, so on its own it doesn't prove the time was wrong. Look for jumps in `captures.csv` and for `_2` filenames ([§6.5](#duplicate-suffix)), and `clock_set` rows in `events.csv`.

**Fix:** open the web UI (or the setup wizard's first step) from a phone whose clock is correct. It sets the Pi clock ([§7.2](#phone-time-sync)). For unattended experiments, fit the **RTC battery** ([§7.3](#rtc)). Frames taken while the clock was wrong **keep** their wrong timestamps: see [§20.2](#integrity-clock).

<a id="phone-time-sync"></a>
### 7.2 Phone time sync didn't apply

When the page loads (and every 5 minutes while it stays open), it compares the Pi's clock with the phone's. It only sets the Pi's clock if the Pi is **not NTP-synced** and differs by **more than 5 s**. Possible notices:

| Notice | Meaning |
|---|---|
| "The Pi clock was off by N s and has been set from this phone's clock. Check your phone shows the correct time." | Worked. `events.csv` gets a `clock_set` row. |
| "The Pi clock is not NTP-synced, but it agrees with this phone (within 5 s)." | Nothing to do. |
| "Pi clock is not NTP-synced and differs from this phone by N s. Clock is NTP-synchronised; not changed." | NTP synced in between. The NTP time is used. |
| "… Clock setting skipped (mock camera or non-Linux host)." | You're running the service in `--mock` mode or not on a Pi. |
| "Pi clock is off by N s and could not be corrected: Phone clock looks wrong; refusing to set. Photo timestamps will be wrong." | The phone's clock is before 2024-01-01. Fix the phone's date. |
| "… could not be corrected: Could not set clock: sudo: a password is required …" | The sudoers rule is missing (`install.sh` printed `warning: sudoers rule failed validation; clock setting from the UI will not work`; `diagnose.sh`: `sudoers rule` / `Clock helper`). Re-run `sudo bash device/install.sh`, then `sudo visudo -cf /etc/sudoers.d/trellis-cam`. |
| "… could not be corrected: Could not set clock: clock is NTP-synchronised; not changing it" | The helper refuses to override NTP. Correct behaviour. |
| "… could not be corrected: Could not set clock: implausible epoch" / "epoch must be an integer" | The helper's input check. Shouldn't happen from the UI. Report it. |

In the setup wizard the same check is the **Welcome & clock** step: `Camera clock differs from this phone by N s and could not be set: <msg>`, with a **Set camera clock from this phone** button. Don't add `NoNewPrivileges=` to `trellis-cam.service`: that blocks the `sudo` call.

**Set the clock by hand from a Windows PC** joined to the hotspot (PowerShell; the `$(...)` part runs on the PC):
```powershell
ssh <user>@10.42.0.1 "sudo /usr/local/sbin/trellis-set-clock $([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())"
```

<a id="rtc"></a><a id="73-rtc-ds3231-not-detected-or-not-used"></a>
### 7.3 RTC battery (Pi 5) or DS3231 (Zero 2 W) not keeping time

*Renamed from "RTC (DS3231) not detected or not used". The DS3231 part is now [7.3.2](#rtc-ds3231).*

<a id="rtc-pi5"></a>
#### 7.3.1 Pi 5: built-in RTC with the official battery

**Setup:** plug the official **rechargeable** RTC battery (ML-2020) into **J5 "BAT"** and run `sudo bash device/install.sh --rtc`. On a Pi 5 this adds `dtparam=rtc_bbat_vchg=3000000` to `/boot/firmware/config.txt` (trickle charging, off by default) and installs `hwclock`. **A reboot is needed.** Never use `--rtc` with a non-rechargeable cell such as a CR2032.

**Symptom:** the time is still wrong after a power cut, although the battery is fitted.

**Likely causes (most likely first):** the RTC was never set after the battery was fitted; charging not enabled, so the cell ran flat; the battery lead isn't plugged into J5; the cell is a fresh, uncharged one (it needs some hours on power).

**Checks:**
```bash
cat /sys/class/rtc/rtc0/charging_voltage   # expect 3000000
grep rtc_bbat_vchg /boot/firmware/config.txt
sudo hwclock -r
timedatectl                                                           # "RTC time"
```
`diagnose.sh` reports `RTC` and `fake-hwclock`.

**Fix:** set the correct time once (phone sync or NTP), then `sudo hwclock -w`. Afterwards every phone sync writes the RTC too. If `charging_voltage` is `0`, re-run `install.sh --rtc` and reboot. Test it: power off for a few minutes, boot without network, compare `date` with your phone (TEST_PLAN PWR-02).

<a id="rtc-ds3231"></a>
#### 7.3.2 Zero 2 W: DS3231 add-on

**Setup:** `sudo bash device/install.sh --rtc` adds `dtparam=i2c_arm=on` and `dtoverlay=i2c-rtc,ds3231` to `/boot/firmware/config.txt` and installs `hwclock`. **Reboot.** Wiring: 3.3 V (pin 1), SDA (pin 3), SCL (pin 5), GND (pin 6).

```bash
ls /dev/rtc*                               # expect /dev/rtc0
dmesg | grep -i rtc                        # expect "rtc-ds1307 1-0068: registered as rtc0"
sudo apt install -y i2c-tools && sudo i2cdetect -y 1   # 68 = chip found, UU = claimed by the driver
```

| Finding | Fix |
|---|---|
| No `/dev/rtc0`, nothing at 0x68 | Wiring (SDA and SCL swapped, loose header), or the module is unpowered. Use 3.3 V. |
| `0x68` but not `UU`, no `/dev/rtc0` | Overlay not loaded. Check both lines and reboot. (`diagnose.sh`: `… is configured but /dev/rtc0 is missing`.) |
| `hwclock -r` gives an error or a date in 2000 | RTC never set, or the coin cell is flat. Set the time, then `sudo hwclock -w`. |

An RTC-backed clock still counts as **not NTP-synced**, so the web UI keeps checking it against the phone. That's harmless: within 5 s it does nothing.

<a id="timezone"></a>
### 7.4 Times are off by whole hours

**Cause:** the Pi's **time zone** is wrong (often UTC because it wasn't set in Imager). File names are always UTC, so they're fine. But active hours, day-folder names, `timestamp_local` and the desktop tools' `--hours` use the Pi's local time. The setup wizard warns `The camera and this phone are in different time zones (UTC+1 vs UTC+2). Folder dates use the camera's zone.`

**Fix:** `sudo timedatectl set-timezone Europe/Amsterdam` (your zone; list them with `timedatectl list-timezones`), then `sudo systemctl restart trellis-cam`. Frames taken before the change keep their old local times.

---

<a id="sd-storage"></a><a id="8-storage-and-copying-photos"></a>
## 8. Storage and copying photos (SD card)

For the USB stick, see [§14](#usb-stick). With a stick you rarely need to touch the SD card.

<a id="sd-card-windows"></a>
### 8.1 Windows can't read the SD card

**Symptom:** Windows only shows a small `bootfs` drive, or offers to **format** the card. **Click Cancel. Never format it.**

**Cause:** the photos are on the Linux **ext4** partition, which Windows can't read natively. (The USB stick is exFAT precisely so that Windows *can* read it.)

**Options (best first):**
1. **Use a USB stick** for photo storage ([§14](#usb-stick)), and move the SD-card photos to it with **Move photos from SD to USB**.
2. **Don't remove the card.** Copy over the hotspot from a laptop:
   ```powershell
   scp -r <user>@10.42.0.1:trellis-data "D:\plantcam\exp-07"
   ```
   This includes `.thumbs` and the CSVs. Over 2.4 GHz it can take a long time.
3. **Web UI ZIP per day** ([§5.5](#zip-download)): fine for a few days.
4. **WSL on Windows 11:** `wsl --mount \\.\PHYSICALDRIVE<N> --partition 2` (find N with `Get-Disk` in an admin PowerShell), then copy from `/mnt/wsl/PHYSICALDRIVE<N>p2/home/<user>/trellis-data`. Some USB card readers can't be attached this way (unverified). `wsl --unmount` before removing the card.
5. Any Linux machine (or a Linux live USB) mounts the card directly.

**Removing the card from the case:** shut down first. Push the card in through the floor slot until it seats; to remove it, grip its tail in the scoop around the slot and pull (case README open issue 3: unverified on a real socket).

<a id="card-full"></a>
### 8.2 Card full

See [§6.4](#low-disk). Roughly 0.5 GB/day at 10-minute intervals for 14 h/day without RAW; with a DNG every photo, about 2 GB/day more. The setup wizard's **Storage** step and `diagnose.sh` estimate the days left.

<a id="card-wear"></a><a id="83-card-wear-and-failing-cards"></a>
### 8.3 Card wear, fake and failing cards

**Symptoms:** I/O errors in `journalctl -k` (`mmc0: …`, `EXT4-fs error`), the root filesystem remounted read-only, `Saving capture failed: [Errno 30] Read-only file system`, increasingly slow captures; `diagnose.sh`: `[WARN] Storage errors (dmesg)`, `[FAIL] Filesystem`.

**Likely causes:** a worn card (DNGs and averaging write a lot); a **fake card** that reports more capacity than it has and corrupts data once "full" (TEST_PLAN INC-02).

**Fix:** copy the data off immediately, then replace the card with a **high-endurance** model from a reputable shop. Check a new card with a full-capacity test (for example H2testw on Windows) before use, and return it if it fails. Re-flash and re-install. Don't keep using a card that has gone read-only. Keep the photos on a USB stick to reduce wear ([§14](#usb-stick)).

---

<a id="render"></a>
## 9. Desktop rendering (`trellis_render`)

Run all commands from the `desktop` folder with the main venv's Python (BUILD.md section 8):
```powershell
cd "C:\Users\<you>\Documents\trellis plant cam\desktop"
..\.venv\Scripts\python.exe -m trellis_render "D:\plantcam\exp-07" -o exp07.mp4 --report exp07.csv
```
Point it at the folder that **contains** the day folders: `trellis-data` from the SD card, or `trellis-data\<camera_id>` from the USB stick. The renderer only reads JPEGs; DNGs are ignored.

<a id="render-python"></a>
### 9.1 Python, venv and PowerShell problems

| Error | Cause / fix |
|---|---|
| `py : The term 'py' is not recognized` / `python` opens the Microsoft Store | Python isn't installed, or the Store alias is in the way. Install from python.org with **"Add python.exe to PATH"** ticked. Turn off the `python.exe` "App execution alias" under Settings → Apps → Advanced app settings. |
| `...Activate.ps1 cannot be loaded because running scripts is disabled on this system` | PowerShell execution policy. You don't need to activate: call `..\.venv\Scripts\python.exe` directly. Or run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |
| `No module named trellis_render` | You aren't in the `desktop` folder. `cd` into it first. |
| `No module named cv2` / `numpy` / `imageio_ffmpeg` | Requirements not installed into **this** venv: `..\.venv\Scripts\python.exe -m pip install -r requirements.txt`. |
| `No module named torch` while rendering | You're using `.venv-sam`'s Python for the renderer, or the main venv for SAM. Rendering uses `.venv`; SAM uses `.venv-sam` ([§18](#sam3)). |
| Path errors with spaces | Put paths in quotes: `"C:\Users\...\trellis plant cam"`. |

<a id="render-ffmpeg"></a>
### 9.2 ffmpeg / encoder errors

| Message | Fix |
|---|---|
| `error: ffmpeg not found: install imageio-ffmpeg (pip) or put ffmpeg on PATH` | `pip install imageio-ffmpeg` into the venv (it bundles ffmpeg). |
| `error: <path>\ffmpeg... has no libx265 encoder (needed for --codec h265); use another --codec or an ffmpeg build with libx265` | Use `--codec h264` (the default), or a full ffmpeg build (below). |
| `error: <path> lacks the minterpolate filter needed for --interpolate` | Use a full build, or drop `--interpolate`. |
| `error: ffmpeg exited early (code N): <command>` / `error: ffmpeg failed (code N): <command>` | ffmpeg's own error is printed just above. Common causes: output disk full, output file open in a video player, an invalid `--size`. |
| `error: --interpolate, --every must be >= 1 and --fps > 0` | Fix the option values. |

**Using a different ffmpeg:** imageio-ffmpeg uses the executable named in `IMAGEIO_FFMPEG_EXE` if set: `$env:IMAGEIO_FFMPEG_EXE = "C:\tools\ffmpeg\bin\ffmpeg.exe"`.

<a id="render-memory"></a>
### 9.3 Out of memory or very slow at 4K

- Every worker decodes full 12 MP photos (about 36 MB each), up to 8 workers by default. On a PC with 8 GB of RAM or less, use `--workers 2` or `--workers 4`.
- `--codec h265` and `--interpolate` are **much** slower than the default H.264.
- `--save-frames` writes a PNG per frame: slow and very large.
- Test first with `--dry-run` (no image processing), or with `--every 10`, `--start`/`--end`, or `--size 1920x1080`.
- The **analyse** pass (quarter resolution) is fast; the **render** pass is slow. Progress shows as `analyse: i/n (x fr/s)` and `render: i/n (x fr/s)`.

<a id="render-flicker"></a>
### 9.4 Flicker still visible

The deflicker scales each frame's average brightness and colour (gains limited to 0.5–2×). It can't fix **partial** flicker: moving shadows, one light switching, banding.

| Mode | Use |
|---|---|
| `--deflicker smooth` (default) | Removes frame-to-frame jumps but keeps slow changes, using a rolling median over `--deflicker-window` frames (default 15). Try `--deflicker-window 31` for flicker spanning several frames. |
| `--deflicker flat` | Every frame gets the same brightness and colour. Strongest, but removes real slow changes. |
| `--deflicker off` | No correction. Use it to judge the raw data. |

The best fix is at capture time: locked exposure and white balance ([§5.6](#calibrate-lock)), constant lighting, averaging for noise ([§15](#raw-averaging)). If auto-adjust is on, its corrections are deliberate steps; find them in `events.csv` (`auto_adjust` rows, [§16.1](#aa-colour-changed)). Use `--hours` to skip lights-on/off transitions. The report CSV shows `luma`, the `gain_*` values and `luma_corrected` per frame.

<a id="render-stabilise"></a>
### 9.5 Stabilisation: wobble, jumps, failures

The console prints `kept N frames (D dark dropped); alignment: R re-keys, F failures`. Each report row has `dx`, `dy` (px, full resolution), `angle_deg`, `ecc` (match quality 0–1) and `align`:

| `align` | Meaning |
|---|---|
| `reference` | First kept frame. |
| `key` | Matched the current keyframe well (ecc ≥ 0.85). |
| `rekey` | Matched the previous frame instead (ecc ≥ 0.5) and became the new keyframe. Normal as plants grow; many in a row can accumulate drift. |
| `failed` | No good match: the previous correction was reused. |
| `off` | `--no-stabilize`. |

Alignment masks out strongly green pixels so it locks onto the static background. It works poorly with **little texture** in the background, when **green dominates** (over 70% of the frame, then no mask is used), or when the lighting changes a lot.

**Fixes:** wobble with nothing actually moving → `--no-stabilize`. A real bump (sudden `dx`/`dy` jump) → render before and after separately with `--start` / `--end`, and check the mount ([§11.3](#gopro-mount)). Give the aligner texture: a fixed scale bar or printed target in the frame ([CALIBRATION.md](CALIBRATION.md)). Failures at night or at transitions → drop those frames with `--hours` or `--min-brightness`. A slow, steady `dy` drift over days means the mount is sagging ([§11.3](#gopro-mount)).

<a id="render-dropped"></a>
### 9.6 Frames dropped unexpectedly

Run `--dry-run --report check.csv` (only date, hour and every-N filters) or a full render with `--report`, and read the `status` column:

| `status` | Cause / fix |
|---|---|
| `dropped:dark` | Mean brightness below `--min-brightness` (default 10). Use `--min-brightness 0` to keep everything. |
| `dropped:hours` / `dropped:date` | Outside `--hours` / `--start` / `--end` ([§9.7](#render-time-filter)). |
| `dropped:every` | Thinned out by `--every N`. |
| `dropped:unreadable` | OpenCV couldn't read the JPEG (truncated or corrupt, [§20](#data-integrity)). |

`error: no frames to render` = the filters removed everything. `error: all frames dropped` = every remaining frame was dark or unreadable. `error: <dir> is not a directory` = wrong path. Frames that were **never saved** (dark-skipped on the camera) are not in the folder at all: see `skipped.csv` ([§19.3](#skipped-csv)).

<a id="render-time-filter"></a>
### 9.7 Time filtering is wrong (`--hours`, `--start`, `--end`)

- These use the **camera's local time** from each sidecar's `timestamp_local`. If the Pi's time zone was wrong ([§7.4](#timezone)), filter in the zone the Pi *thought* it was in.
- **No sidecar** (photos only): the time comes from the UTC filename, converted to **this PC's** time zone; without a time in the name, from the file date. The report's `ts_source` column (`sidecar`, `filename`, `mtime`) shows which. Copy the `.json` files with the photos.
- `--hours 20:00-06:00` wraps past midnight. The end time is exclusive.
- Frames taken while the Pi's clock was wrong are filtered by their wrong time ([§20.2](#integrity-clock)).

<a id="render-rife"></a>
### 9.8 RIFE interpolation (experimental)

`--rife C:\path\rife-ncnn-vulkan.exe --interpolate 4` runs an external RIFE build instead of ffmpeg's minterpolate.
- `rife-ncnn-vulkan failed (code N, M frames written)`: wrong path, no Vulkan-capable GPU or driver, or model files missing next to the exe. Run the exe by hand to see its error.
- `warning: RIFE wrote X frames, expected Y`: the video is made, but length or timing differs slightly.
- RIFE needs temporary disk space for all intermediate frames.

---

<a id="dashboard"></a>
## 10. Review dashboard (`trellis_dashboard`)

Start it from the `desktop` folder:
```powershell
..\.venv\Scripts\python.exe -m trellis_dashboard "D:\plantcam"     # opens http://127.0.0.1:8090/
```
Options: `--port`, `--host`, `--allow-host`, `--no-browser`, `--no-warm`.

| Symptom / message | Cause / fix |
|---|---|
| `No module named flask` | Requirements not installed into this venv: `..\.venv\Scripts\python.exe -m pip install -r requirements.txt`. |
| `error: <path> is not a directory` | Wrong library path. |
| `... (0 dataset(s))` | A dataset is recognised by `captures.csv` or by `YYYY-MM-DD` folders with photos, up to 4 levels below the library. Point at the **parent** of your experiment folders. |
| Address already in use / page shows something else | Port 8090 is taken: `--port 8091`. |
| `host not allowed` (403) from another computer | By default it only accepts `127.0.0.1` / `localhost`. To share it on a network (no authentication: anyone who can reach it can browse the data and start jobs): `--host 0.0.0.0 --allow-host <your-pc-name-or-ip>`. |
| `cross-origin request rejected` | Open the dashboard via the URL it prints. |
| `unknown dataset` | The library was rescanned or the folder moved. Use **Rescan** (the button titled "Rescan the library folder") or reload. |
| Thumbnails slow the first time | Without the camera's `.thumbs` folder (ZIP downloads don't include it), thumbnails are generated in the background into `<dataset>\.dashboard_cache\`. `--no-warm` turns this off. |
| `a render job is already running` / `a job is already running` | One job at a time. Wait, or cancel the running one. |
| `<name> already exists` | Choose another name, or tick overwrite. |
| `hours must be HH:MM-HH:MM`, `triggers must be …`, `backend must be color or sam3` | Fix the form value. |
| Render or segmentation job **failed** | The dashboard shows the job's last error line; these are the renderer's ([§9](#render)) or segmenter's ([§18](#sam3)) own messages. Failed renders delete their partial `.mp4`. |
| `no scale stored` | No `scale.json` yet. Use **Measure scale** in Review (click both ends of a scale bar, enter its length). Without it, areas are in px only ([§18.4](#sam3-wrong-area)). |
| `no plant masks for this frame` / "No plant segmentation yet" | Segmentation hasn't run on this frame. Use **Run segmentation** on the Plants page. |
| `the sam3 backend needs the .venv-sam environment (see trellis_segment/README.md)` | The SAM job needs `.venv-sam` at the repo root, or `TRELLIS_SAM_PYTHON` pointing to its `python.exe` ([§18.1](#sam3-install)). |
| Calibration page (`/calib/`) errors | **(being finalised — verify against the device)** See [§17.3](#desktop-calibration). |

---

<a id="case-hardware"></a>
## 11. Case and hardware

The case README ([`hardware/case/README.md`](../hardware/case/README.md)) and the printing guide ([`hardware/case/PRINTING.md`](../hardware/case/PRINTING.md)) are the authoritative sources for dimensions, screws and print settings.

<a id="overheating"></a>
### 11.1 Overheating in the enclosure

**Symptom:** throttling bits in `vcgencmd get_throttled` (`0x8`/`0x80000` soft temperature limit, `0x4`/`0x40000` throttled, [§1.1](#undervoltage)); `diagnose.sh`: `[WARN] SoC temperature` (≥ 70 °C) or `[FAIL]` (≥ 80 °C); slow captures, laggy live view, crashes in sun or a warm greenhouse.

**Likely causes:** sun on the case (especially behind glass); no heatsink; long live-view sessions (software JPEG encoding on the Pi 5); averaging or RAW at short intervals; blocked vents; a PLA case softening.

**Checks:**
```bash
vcgencmd measure_temp
vcgencmd get_throttled
```
For history: `SensorTemperature` in the sidecars and `captures.csv` (the camera sensor, which follows the case temperature), or the dashboard's sensor-temperature chart.

**Fix:**
- Shade the case; don't point it into direct sun.
- **Passive** (default): the small stick-on heatsink on the SoC, vents clear. Enough for indoor growth rooms (case README, thermals table).
- **Active Cooler:** for a warm greenhouse, direct sun or frequent live view, fit the official Pi 5 Active Cooler and print the case with `cooling="active"` (it adds the fan vents). The fan is controlled by the firmware; no setting in Trellis.
- Print in **PETG or ASA**, not PLA.
- Keep live view short; let the Bluetooth auto-off stop the hotspot.
- A weak supply makes heat problems worse ([§1.1](#undervoltage)).

**When to escalate:** above 80 °C with the Active Cooler fitted and running in shade.

<a id="fogging"></a>
### 11.2 Lens or window fogging in humid rooms

**Symptom:** hazy, low-contrast photos in the morning or after watering; they clear later. With auto-adjust a `focus_drift` event may fire ([§16.4](#aa-focus-drift)).

**Fix:** a silica gel pack in the case (replace or regenerate it); let the camera warm up before moving it into a humid room; mount above, not inside, the spray zone; keep the protective window clean or leave it out in a dry room; for persistently condensing rooms consider conformal coating (mask lens, sensor, connectors and the microSD slot, `hardware/BOM.md`).

<a id="gopro-mount"></a>
### 11.3 GoPro-style mount loosening or sagging

**Symptom:** framing slowly droops over days (steady `dy` drift in the render report); the camera turns when touched; a crack or white stress marks at the root of a finger.

**Likely causes (most likely first):** the thumb screw not tight enough, or loosened by vibration; the mating mount's fingers are thinner than the case's 3.2 mm gaps (GoPro fit varies by brand, case README open issue 10); creep of the plastic under constant load in the heat; a cracked finger.

**Checks:** wiggle the camera gently; look at the finger roots in good light for whitening or cracks; measure the mating fingers (should be about 3.0 mm thick).

**Fix:**
- Tighten the M5 thumb screw **finger-tight plus about ¼ turn**. No tools, don't force it.
- If the joint still slips, the mating fingers are too thin: use a thin rubber or nylon washer between fingers, a different mating mount, or print the case with a tighter `prong_gap` (case README).
- Mount so the weight doesn't twist the joint (pivot axis horizontal).
- Print in PETG or ASA with the walls and infill in PRINTING.md; PLA creeps.
- **Inspect monthly**: screw tight, no sag, no cracks, tether in place (USER_MANUAL maintenance table).
- **Replace** a case whose finger roots show whitening or cracks: don't glue it.

**Strengthened mount.** The case now has the strengthened back mount: a doubler pad, root fillets and longer fingers (case README *GoPro mount*; FEA in `hardware/case/fea/RECOMMENDATIONS.md`). On the **HQ case** tighten the thumb screw **firmly** (not just ¼ turn), or use the `quarter20` mount. The written report (`docs/reports/STRESS_TEST_REPORT.md`) is still a draft, and the physical checks still apply: hang about 5× the camera's weight for 24 h, twist by hand, tighten the clamp with a thin mating mount, then check the roots for whitening (tests MNT-01…04 in `docs/prototype/TEST_PLAN.md`).

<a id="heat-set-inserts"></a>
### 11.4 Heat-set insert problems

| Problem | Fix |
|---|---|
| Insert goes in crooked or sinks too deep | Press slowly and straight, letting the heat do the work; stop when flush. A hole that's too big lets it sink: print the test coupon first ([§11.8](#print-fit)). |
| Insert spins when tightening the screw | Too much melted plastic, or the hole is too big. Re-seat it with a little heat, or use the self-tapping option (`*_fix = "selftap"` in the `.scad`). |
| Plastic bulges or cracks around it | Iron too hot or pressed too fast. Start at **230 °C** (range 220–245 °C, about 220 °C for the small M2 bosses; PRINTING.md §5). Print with 3–4 perimeters. |
| Inserts come loose after weeks | Creep in a warm room: PETG or ASA, not PLA; don't over-tighten (PRINTING.md §8). |
| Screw bottoms out or doesn't grip | Wrong screw length; see the case README's screw table. Don't over-tighten the camera PCB. |

The default holes fit ruthex inserts: M2 × 4 (Ø3.2 × 5.0 mm deep), M2.5 × 5.7 and M3 × 5.7 (Ø4.0 × 6.7 mm deep).

<a id="ribbon-stub"></a><a id="115-ribbon-damage-after-assembly"></a>
### 11.5 Ribbon damage after assembly

If the camera worked on the bench but not after closing the case, the ribbon is probably pinched under the lid or a screw, folded too sharply, or pulled out of a connector. Open the case ([§0.5](#lockout-ports)), check the routing and reseat both ends ([§2.1](#camera-not-detected)). The **38 mm stub cable** has no slack: if a connector is pulled at an angle, the lid isn't sitting square. For the folded 200 mm cable, see [§11.6](#folded-cable). A ribbon with a **sharp crease** or white line across the traces is damaged: replace it.

<a id="folded-cable"></a>
### 11.6 Folded 200 mm cable: camera not detected, or the lid won't close

The `*_fold200.stl` case variant (12 mm deeper) takes the official 150 or 200 mm Standard–Mini cable, folded in a Z over a printed former (fold radius 3 mm). Case README, "fold variant", has the assembly steps with a re-seat check after each.

**Camera not detected after folding**

**Likely causes (most likely first):**
1. A connector was pulled half-out while folding (the fold puts tension on both ends).
2. **Contact side wrong.** Pi end: contacts **away from the flap** (towards the Ethernet jack). Camera end: contacts **towards the camera PCB**. With an **opposite-side** cable (contacts on opposite faces at the two ends) one end ends up wrong: the fix is **one half-twist**, spread along the long middle run (run 2), never a sharp twist at a connector.
3. **Crease damage:** folded tighter than the former's radius, pressed flat with a fingernail, or folded more than once at the same place.
4. A sharp edge on the cable fences cut the insulation (deburr the fences before fitting the cable).

**Checks:** power off; open the case; look at both connectors square-on (no gold showing at the latch edge on the contact side); hold the folded cable against light and look for white lines or kinks; `dmesg | grep -i imx708` after reseating.

**Fix:** reseat both ends with power off; redo the folds over the former, never creasing; apply the half-twist if the contacts end up on the wrong side; replace a creased cable. **Never** connect or disconnect the ribbon with power on.

**The lid won't close: the cable bunches up**

**Likely causes:** the folds aren't lying in the former, so the slack collects in one place; a 200 mm cable in a former sized for 150 mm (or the reverse); the ribbon springs back from the folds; the ribbon is wider than the slot (`fpc_w`, at least 14 mm; case README open issue 12).

**Fix:** don't force the lid: re-dress the cable so each run lies flat in its channel, then close the lid slowly while watching the cable. Check the case was printed for your cable length. A drop of tape on the middle run can stop spring-back. **(Closing with the folded cable is not yet verified on the prototype, case README open issue 12.)**

**When to escalate:** the camera fails after every fold with two known-good cables: report it with photos of both ends.

<a id="usb-c-plug"></a>
### 11.7 USB-C plug doesn't seat in the case

**Symptom:** the plug stops short of the socket; the Pi doesn't power, or only powers when you push the plug; under-voltage warnings ([§1.1](#undervoltage)).

**Likely cause:** the plug's **overmold** (the moulded plastic around the metal) is too big or too short for the opening.
- **Pi 5 case:** the cutout is **13.5 × 8.5 mm**. The BOM's official 15 W supply's plug (12 × 8.25 mm, 19.2 mm long) fits with only 0.25 mm to spare in thickness, so clear any PETG stringing from the cutout; the 27 W supply's plug (12 × 7 mm) fits easily.
- **HQ case:** the socket face is **14.1 mm** inside the wall, so the overmold must also be **at least 14 mm long**; short-boot plugs and right-angle plugs won't reach (`hardware/case/hq/README.md`).

**Fix:** use the official Raspberry Pi supply; don't trim the plug or the case. If a print is slightly undersized, check hole compensation and elephant foot ([§11.8](#print-fit)).

<a id="print-fit"></a>
### 11.8 The print doesn't fit (holes, slots, lid)

**Print the test coupon first** (`test_coupon.stl`, PRINTING.md §4): it has the insert holes, screw holes, the lid fit, the microSD slot and the button pin hole as small samples.

| Symptom | Likely cause | Fix |
|---|---|---|
| Lid doesn't slide or press on; bottom edge flares out | **Elephant foot** (first layers squashed) | Elephant-foot compensation 0.2–0.3 mm in the slicer, or lower the first-layer squish. |
| Holes too small (screws bind, inserts crack the boss) | Slicer hole shrinkage | Enable hole compensation / "XY hole compensation", or check the hole table in PRINTING.md §4. |
| Holes too large (inserts sink or spin) | Over-compensation, or over-extrusion | Reduce compensation; calibrate flow. |
| Warping, corners lifting | Bed adhesion, draughts (ASA) | PRINTING.md §8: clean bed, brim, enclosure for ASA. |
| Stringing in the pin hole or slots | Retraction, wet filament | Dry PETG; clear the holes with a drill bit by hand. |
| Sagging bridges, layer splitting | Cooling, temperature | PRINTING.md §8 table. |

<a id="logo-artefacts"></a>
### 11.9 Logo print artefacts

The lid top has a shallow **0.4 mm deboss** of the 28 mm logo (lines 0.85 mm, gaps 0.65 mm).

| Symptom | Fix |
|---|---|
| PrusaSlicer warns "Long bridging extrusions" | Harmless for the logo. |
| Logo lines merge or fill in | Nozzle larger than 0.4 mm, or over-extrusion. Use a 0.4 mm nozzle; calibrate flow; or print without the logo (`branding="none"`). |
| Rough or stringy logo on the top surface | Ironing off, wet filament. Slow the top layer; dry the filament. |
| Logo in the way (the `usb_a_cutout` opening is on the lid top) | Move the logo to the side: `branding_face=side`. |
| Two-colour inlay doesn't line up | Use the inlay option in the case README; check the colour change height in the slicer. |

<a id="labels"></a>
### 11.10 Label problems

- The label never carries secrets: **no Wi-Fi password, no PIN**. They live in the lab password store. Some older instructions said to print the password on the label: don't.
- The label generator limits the SSID to 25 characters and the camera ID to 17. The setup wizard enforces the 17 (`Camera ID is N characters; at most 17 fit on the camera label`).
- Print at **100 %** (no "fit to page") and check the 100 mm ruler on the sheet (`hardware/label/README.md`).
- The classic 62 × 35 mm case label doesn't fit the bio lid: print `--layout bio` (58 × 15 mm strip for the lid top + 50 × 85 mm hang tag). `bio-strip-back` (10 × 58 mm, no QR) is for the back between the roots.

<a id="usb-a-access"></a>
### 11.11 Getting at the USB stick in the case

By default (`usb_a_cutout = false`) the Pi 5's USB-A ports are **inside** the case, so the stick stays in for the whole experiment and you must open the case to swap it ([§0.5](#lockout-ports)). The `usb_a_cutout` option opens the lid top above the USB-A ports so a stick can be swapped without opening the case; the logo then goes on the side wall (`branding_face = "side"`, [§11.9](#logo-artefacts)). The opening is 15 × 8.5 mm (21 × 11 mm with rounded, flared edges on the bio-style lid). Stick access through it has not yet been tested on a printed case.

---

<a id="bug-report"></a>
## 12. Collecting diagnostics for a bug report

<a id="bug-report-bundle"></a>
### 12.1 Easiest: the support bundle

```bash
sudo bash /opt/trellis-cam/diagnose.sh
```
Details, sharing and redaction: [§13](#diagnose). Attach the `trellis-diag-<hostname>-<UTC timestamp>.tar.gz`.

<a id="bug-report-manual"></a>
### 12.2 Manual collection

If `diagnose.sh` isn't available, run these and copy the output into the report:

```bash
cat /proc/device-tree/model; echo
head -4 /etc/os-release
uname -a
dpkg -l python3-picamera2 python3-libcamera bluez network-manager exfatprogs 2>/dev/null | grep ^ii
grep -m1 __version__ /opt/trellis-cam/trellis_cam/__init__.py
rpicam-hello --list-cameras
vcgencmd get_throttled; vcgencmd measure_temp
df -h ~/trellis-data /media/trellis-usb; free -m
trellis-usb status
timedatectl
systemctl status trellis-cam trellis-ble trellis-usb-mount --no-pager
journalctl -u trellis-cam -n 300 --no-pager > ~/trellis-cam.log
journalctl -u trellis-ble -n 200 --no-pager > ~/trellis-ble.log
journalctl -k -b --no-pager | grep -i -E "voltage|mmc|ext4|exfat|usb|imx708|cfe|cma|oom|rtc" > ~/kernel-excerpt.log
nmcli device status; sudo /opt/trellis-cam/hotspot.sh status | grep -v Password
curl -s http://127.0.0.1/api/status > ~/status.json
```

**Files to attach:**
- `~/trellis/config.yaml` (normally no secrets; remove anything you consider private). **Never attach `/etc/trellis/ble.conf`**: it holds the PIN.
- The `.log` files and `status.json`. Check for SSIDs or host names you don't want to share.
- One sidecar JSON from a problem frame and one from a good frame, plus the matching JPEGs for image problems.
- `captures.csv`, `skipped.csv` and `events.csv` (or the relevant rows), from the medium that holds the photos.
- For desktop problems: the full console output, the exact command line, the report CSV or `_analysis/segment/run.json`, `pip list` and `python --version` of the venv you used (`.venv` or `.venv-sam`).

Describe **what you expected, what happened, when it started**, and what changed just before (power cut, settings change, update, moved camera, new stick).

---

<a id="diagnose"></a>
## 13. `diagnose.sh`: health check and support bundle

<a id="diagnose-run"></a>
### 13.1 Running it

```bash
sudo bash /opt/trellis-cam/diagnose.sh [--out DIR] [--no-logs] [--quick]
```

| Option | Effect |
|---|---|
| (none) | All checks, plus a support bundle in the home folder of the user who ran `sudo`. |
| `--quick` | Skips the slow probes (camera listing, journal scans). Camera detection shows as SKIP. |
| `--no-logs` | Leaves journal excerpts out of the bundle. |
| `--out DIR` | Writes the bundle to `DIR` instead (use it if the home folder is full: `[FAIL] Support bundle`). |
| `-h`, `--help` | Usage. |

It **only reads**: it never restarts or changes anything. One exception: with USB storage enabled it writes, syncs and deletes a 1 MB test file on the stick (`Write test`). Exit code: 0 if nothing FAILed, 1 otherwise. Each line is `[PASS]`, `[WARN]`, `[FAIL]`, `[SKIP]` or `[INFO]`, followed by a check name, a result and, for WARN/FAIL, a hint.

<a id="diagnose-bundle"></a>
### 13.2 Sharing the redacted bundle

At the end it prints the bundle path (`trellis-diag-<hostname>-<UTC>.tar.gz`, readable only by you) and a ready-made copy command such as `scp <user>@10.42.0.1:<path> .`. Run that on your PC (PowerShell or Terminal) while joined to the hotspot.

What the bundle contains: the summary, system and camera information, the service status, the config, the CSV tails, network state and, unless `--no-logs`, journal excerpts. **Redaction:** Wi-Fi passwords and keys are replaced, and `/etc/trellis/ble.conf` (the PIN) is never copied. Still, **open it and check before sharing**: look for passwords, the PIN, user names, host names, SSIDs or locations you don't want to publish. Send it to the camera maintainer directly, not to a public issue tracker.

<a id="diagnose-checks"></a>
### 13.3 Every check and where to look

| Area | Check name (as printed) | Typical WARN / FAIL | Section |
|---|---|---|---|
| System | `OS` | WARN: old release (buster/bullseye) | [§1.3.4](#led-flash-codes), re-flash Bookworm |
| System | `Free RAM` | WARN below 50 MB | [§2.2](#camera-config-memory), [§15.2](#raw-memory) |
| System | `CMA`, `CMA allocation` | WARN: pool small / allocation failures | [§2.2](#camera-config-memory) |
| System | `Power/throttling` | FAIL under-voltage now; WARN occurred / throttled | [§1.1](#undervoltage), [§11.1](#overheating) |
| System | `SoC temperature` | WARN ≥ 70 °C, FAIL ≥ 80 °C | [§11.1](#overheating) |
| System | `Disk free` | WARN below the reserve ("captures are being SKIPPED") or below 3× it | [§6.4](#low-disk), [§8.2](#card-full) |
| System | `Filesystem` | FAIL: read-only | [§1.2](#sd-corruption), [§8.3](#card-wear) |
| System | `Storage errors (dmesg)` | WARN | [§8.3](#card-wear) |
| Camera | `Camera owner`, `Other camera users` | WARN | [§2](#camera) (only one program at a time) |
| Camera | `Camera detection` | FAIL no camera; WARN not imx708 (normal with the HQ Camera); SKIP with `--quick` | [§2.1](#camera-not-detected) |
| Camera | `Camera kernel messages` | WARN | [§2.1](#camera-not-detected), [§11.6](#folded-cable) |
| Service | `Installed`, `Active`, `Enabled on boot`, `Restarts`, `Journal errors` | FAIL / WARN | [§5.1](#cannot-reach-service), [§19.1](#journal) |
| Web API | `Web API` | FAIL: no response / invalid JSON | [§3.5](#page-wont-load), [§5.1](#cannot-reach-service) |
| Web API | `Mock camera` | FAIL: running with `--mock` | Re-run `install.sh` |
| Web API | `Service error` | FAIL: the service reports an error | [§5.1](#cannot-reach-service) |
| Web API | `Last capture` | WARN: none yet / older than 3 intervals ("captures have stopped") / in the FUTURE | [§6.1](#no-photos), [§7.1](#wrong-time-power-cut) |
| Data | `Data directory`, `captures.csv` | FAIL / WARN missing | [§6.6](#storage-layout) |
| Data | `Gaps today` | WARN | [§6.1](#no-photos), [§20.3](#integrity-verify) |
| Data | `Leftover temp file`, `Leftover RAW temp file` | WARN | [§1.2](#sd-corruption), [§20.1](#integrity-power-cut) |
| Data | `Duplicate timestamps` | WARN (`_2` files) | [§6.5](#duplicate-suffix), [§20.2](#integrity-clock) |
| Data | `Disk days left (RAW on)` | WARN | [§15.1](#raw-not-written) |
| USB | `Mount helper`, `USB sudoers rule`, `Automount`, `fsck tools`, `NTFS driver` | FAIL / WARN: install incomplete | [§14.1](#usb-not-mounting) |
| USB | `Stick <UUID>` (detected, why chosen, ACTIVE / standby), `Unsupported stick`, `Stick too small`, `Stick in use elsewhere`, `Storage alerts` | WARN: a stick is skipped and why; FAIL: a critical alert | [§14.1](#usb-not-mounting), [§14.10](#usb-full-alert) |
| USB | `Stick present` | WARN, or FAIL if the stick is required | [§14.1](#usb-not-mounting) |
| USB | `Mounted` | FAIL stale (pulled out without Eject); WARN plugged in, not mounted | [§14.2](#usb-pulled), [§14.1](#usb-not-mounting) |
| USB | `Filesystem` | WARN vfat | [§14.3](#usb-wrong-fs) |
| USB | `Read-only` | FAIL | [§14.5](#usb-repair-drive) |
| USB | `Stick free space` | FAIL below the reserve ("treated as FULL"); WARN < 3 days left | [§14.4](#usb-full) |
| USB | `Write test` | FAIL | [§14.5](#usb-repair-drive) |
| USB | `RAW` | WARN: RAW paused | [§15.1](#raw-not-written) |
| USB | `Skipped (no storage)` | WARN | [§14.6](#usb-photos-on-sd) |
| USB | `Pending migration` | WARN: photos still on the SD card | [§14.7](#usb-migration) |
| USB | `USB errors (dmesg)` | WARN | [§14.5](#usb-repair-drive), [§14.8](#usb-power) |
| USB | `Power with stick` | FAIL under-voltage now; WARN occurred | [§14.8](#usb-power) |
| USB | INFO: USB current limit, Saving to, Marker, SD fallback room | – | [§14](#usb-stick) |
| Time | `Clock plausibility` | WARN | [§7.1](#wrong-time-power-cut) |
| Time | `NTP` | WARN (normal in hotspot mode) | [§7](#time) |
| Time | `RTC`, `fake-hwclock` | WARN | [§7.3](#rtc) |
| Network | `NetworkManager`, `nmcli` | FAIL | [§3.1](#hotspot-not-visible) |
| Network | `Hotspot` | WARN configured but not active | [§3.1](#hotspot-not-visible), [§4.3](#ble-auto-off) |
| Network | `Hotspot address` | FAIL | [§3.5](#page-wont-load) |
| Network | `Captive-portal DNS` | WARN | [§3.2](#captive-portal) |
| Network | `Wi-Fi country`, `Wi-Fi radio` | WARN | [§3.1](#hotspot-not-visible) |
| Network | `Port 80` | FAIL nothing listening | [§3.5](#page-wont-load) |
| Bluetooth | `bluetooth.service`, `trellis-ble.service`, `Adapter` | FAIL / WARN | [§4.1](#ble-not-advertising) |
| Bluetooth | `BLE restarts`, `BLE journal errors` | WARN | [§4.1](#ble-not-advertising) |
| Bluetooth | `BLE PIN file` | WARN wrong permissions (should be 600 root:root); FAIL missing | [§0.5](#lockout-ble) |
| Install | `Application`, `Version mismatch`, `hotspot.sh`, `Packages`, `Unit file` | FAIL / WARN | Re-run `sudo bash device/install.sh` (with your usual options) |
| Install | `Clock helper`, `sudoers rule` | WARN / FAIL | [§7.2](#phone-time-sync) |
| Install | `Support bundle` | FAIL: could not write | `--out DIR` |

---

<a id="usb-stick"></a>
## 14. USB stick storage

USB-stick storage is **plug-and-play and on by default** (`install.sh` installs it unless you pass `--no-usb-storage`; the old `--usb-storage` flag is still accepted and does nothing). **Plug in any USB stick**: exFAT is recommended (readable on Windows and macOS without drivers), FAT32, NTFS and ext4 work too, and **formatting is optional**. No volume label is needed. Files already on the stick are never touched: the camera only writes `trellis-data/<camera_id>/` and, if it isn't there yet, `TRELLIS_CAMERA.txt` in the stick's root. Every eligible stick is mounted at `/media/trellis-usb/<UUID>`; photos go to `<stick>/trellis-data/<camera_id>/` from the next shot. The SD card then only holds the system and, if no stick is usable, fallback photos.

The Status tab's **USB stick** card shows **State**, **Detected** (`USB stick detected: <label or 'unnamed'> (<size>, <fs>): saving photos here`), **Size / free**, **Photos on stick**, **Days left (stick)**, with several sticks **Days left (all sticks)** and one line per stick (★ = the active one, each with its own **Eject** button), plus **Filesystem** and **Capacity** warnings and the **Eject USB stick**, **Mount USB stick** and **Move N photos from SD to USB** buttons. A red badge on the card and a banner on every page warn when a stick is nearly full or full ([§14.10](#usb-full-alert)).

Rules that prevent nearly all problems:
1. Always **Eject USB stick** and wait for "**Safe to remove**" before pulling the stick.
2. Use exFAT sticks of 64–256 GB; formatting is optional ([§14.3](#usb-wrong-fs)).
3. The official 15 W supply is enough for one or two low-power sticks; use the 27 W only for power-hungry devices or if `diagnose.sh` flags under-voltage with the stick ([§14.8](#usb-power)).

**What is never used:** sticks under 1 GB, the disk the Pi boots from (also when it boots from USB or NVMe), partitions already mounted elsewhere (e.g. by a desktop automounter), swap, encrypted (LUKS, BitLocker) and unsupported filesystems (e.g. HFS+, btrfs). With `storage.usb.label` set to a name (default `any`), only sticks with that volume label are used; `TRELLIS` is just an optional lab convention.

**Upgrading an older camera:** re-running `install.sh` upgrades an old `config.yaml` once: `label: TRELLIS` (the old default) becomes `any`; `enabled: false` becomes `true` only if USB storage had never been installed (then `false` was only the old default). If it had been installed and you switched it off, it stays off.

<a id="usb-not-mounting"></a>
### 14.1 Stick not detected or not mounted

**Symptom:** State `not inserted` or `plugged in, not mounted`; **Saving to** says SD card; the banner `USB stick missing, saving to SD`.

**Likely causes (most likely first):**
1. Not fully inserted; the port is inside the case ([§11.11](#usb-a-access)).
2. The stick is skipped on purpose: `trellis-usb status` and `diagnose.sh` say why (`smaller than 1 GB`, `unsupported filesystem hfsplus (use exFAT, FAT32, NTFS or ext4)`, `encrypted (crypto_LUKS)`, `already mounted at /media/pi/…`, `swap`, `no filesystem`).
3. A label filter: `storage.usb.label` isn't `any`. The reason reads `label X is not LAB1 (storage.usb.label)`. Set it to `any`, or label the stick.
4. The stick was ejected and not re-plugged ([§14.6](#usb-photos-on-sd)).
5. USB storage was switched off (`--no-usb-storage`, or `storage.usb.enabled: false`) or the install is incomplete (`diagnose.sh`: `Mount helper`, `USB sudoers rule`, `Automount`, `fsck tools`).
6. A failing stick or not enough power ([§14.8](#usb-power)).

**Checks:**
```bash
trellis-usb status                         # mounted sticks, detected devices, why others are skipped
lsblk -o NAME,SIZE,FSTYPE,LABEL,MODEL,TRAN
journalctl -u trellis-usb-mount.service -b
```

**Fix:**
- Press **Mount USB stick** in the web UI, or `sudo trellis-usb mount`. It checks each stick first (`fsck.exfat -p`, `fsck.vfat -a`, `e2fsck -p`, `ntfsfix -n`), then mounts every eligible stick and prints e.g. `mounted /dev/sda1 on /media/trellis-usb/AB12-CD34 (USB stick, exfat, 59.6 GB, unnamed)`, or `no supported USB stick present` (exit code 3).
- Re-run the install: `sudo bash device/install.sh` (add `--usb-label NAME` only if you want to restrict the camera to sticks with that label).
- In the web UI, `Could not mount the USB stick: …` shows the helper's message.

<a id="usb-pulled"></a>
### 14.2 Stick pulled out without Eject

**Symptom:** State reason `removed without eject`; `diagnose.sh`: `[FAIL] Stick <UUID>: … still mounted but /dev/sda1 is gone (pulled out without Eject)`; `events.csv` has `usb_lost` or `usb_switched` (reason `removed without eject`); files from the last minutes are missing or damaged on the stick.

**What the camera does:** the next photo goes to the next stick with the most free space, else to the fallback (SD card, or nowhere with fallback `skip`, [§14.6](#usb-photos-on-sd)). A photo being written at that moment is retried once on the new target (`usb_io_error` event). The service detaches the dead mount by itself within about 30 s.

**Fix:**
1. Optional: `sudo trellis-usb mount` (also detaches dead mounts: `detached the dead mount of /dev/sda1 …`).
2. Check the stick on a PC: Windows offers **Scan and fix**; accept it (or `chkdsk E: /f`, with the stick's drive letter). **(unverified on the prototype)**
3. Re-insert it in the camera. The helper checks it before mounting; if the check fails the stick is mounted **read-only** and not used ([§14.5](#usb-repair-drive)). A big stick can take minutes ([§1.4](#slow-boot)).
4. Check the dataset ([§20.3](#integrity-verify)).

<a id="usb-wrong-fs"></a>
### 14.3 Filesystems, labels and (optional) formatting

| Filesystem | Works? | Notes |
|---|---|---|
| exFAT | yes, **recommended** | Readable on Windows and macOS; no 4 GB file limit. |
| FAT32 (vfat) | yes | Status shows `FAT32 stick: files over 4 GB cannot be stored (fine for photos and DNGs); exFAT is recommended`. |
| NTFS | yes, with the kernel `ntfs3` driver | Without it the stick is mounted **read-only**: `NTFS needs the kernel ntfs3 driver, which is missing: mounted read-only`. `diagnose.sh` reports `NTFS driver`. |
| ext4 | yes | Not readable on Windows/macOS without drivers. `trellis-data/` is created owned by the camera's user. |
| others (HFS+, btrfs, …), encrypted | no | Skipped: `unsupported filesystem …` / `encrypted (…)`. Copy the files off and format it exFAT. |

**Formatting is optional.** If you want a clean stick, `usb_storage.sh prepare` erases it and makes one exFAT partition with the label `TRELLIS` (the label is only a lab convention):
```bash
lsblk -o NAME,SIZE,FSTYPE,LABEL,MODEL       # find the stick, e.g. /dev/sda
sudo bash /opt/trellis-cam/usb_storage.sh prepare /dev/sda --label TRELLIS --camera-id trellis-01
```
It shows the model and size and asks you to type the device name (`sda`) to confirm. It refuses anything that isn't a USB stick:

| Message | Meaning |
|---|---|
| `REFUSED: /dev/mmcblk0 is an SD card / eMMC, not a USB stick` / `REFUSED: … is on /dev/…, the disk the Pi runs from` | Safety stop: wrong device. |
| `REFUSED: /dev/sdX is not a USB mass-storage device (…)` | Not a USB device. |
| `give the WHOLE stick (e.g. /dev/sda), not a partition` | Use `/dev/sda`, not `/dev/sda1`. |
| `a partition of /dev/sda is mounted - eject it first (web UI 'Eject USB stick' or: sudo trellis-usb umount)` | Eject first. |
| `mkfs.exfat missing: sudo apt install exfatprogs` | Install it. |
| `aborted, nothing changed` | You typed something other than the device name. |

**On Windows:** File Explorer → right-click the stick → **Format** → File system **exFAT** (any volume label) → **Quick Format**. **macOS:** Disk Utility → Erase → Format **ExFAT**, Scheme **Master Boot Record**.

**Marker warning:** `this stick was first used by camera 'X'; photos go to its trellis-data/<id>/ folder`. The stick's `TRELLIS_CAMERA.txt` names another camera. Harmless: each camera writes to its own `trellis-data/<camera_id>/` folder, and an existing `TRELLIS_CAMERA.txt` is never overwritten.

<a id="usb-full"></a>
### 14.4 Stick full

A stick counts as **full** below `storage.min_free_mb` (default 500 MB), reason `full`, or after a write failed with "no space left on device", reason `full (no space left on the stick)` (it is used again once about 100 MB more is free). The camera switches to the next stick with the most free space at once, else falls back as in [§14.6](#usb-photos-on-sd). With RAW on, DNGs pause earlier ([§15.1](#raw-not-written)). The banner warns a day ahead ([§14.10](#usb-full-alert)); **Days left (stick)** on the Status tab and `diagnose.sh` (`Active stick`, WARN under 3 days) give warning too. **Fix:** plug in a second stick (it takes over when this one is full), or Eject, copy the data off on a PC ([§20.3](#integrity-verify)), delete old day folders from `trellis-data\<camera_id>\` on the stick or use another stick, re-insert.

<a id="usb-repair-drive"></a>
### 14.5 Stick read-only, I/O errors, or the write test fails

**Symptom:** reason `read-only: <why>` (e.g. `filesystem check failed (fsck.exfat -p: exit 4) - repair it on a PC`, `write-protected (read-only device)` or the NTFS message in [§14.3](#usb-wrong-fs)), `not writable`, `I/O error: …` or `write test failed: …`; `diagnose.sh`: `[FAIL] Read-only` / `[FAIL] Write test` / `[WARN] USB errors (dmesg)`.

**Likely causes:** the filesystem was damaged by a pull without Eject or a power cut (the check before mounting failed, or the kernel remounted it read-only with `errors=remount-ro`); a write-protect switch; a worn or fake stick; under-voltage ([§14.8](#usb-power)).

**What the camera does:** it stops using that stick and switches to the next one (most free space), else to the fallback.

**Fix:** Eject (Status → the stick's **Eject**, or `sudo trellis-usb umount`), repair on a PC (Windows **Scan and fix** / `chkdsk E: /f`), copy the data off, re-insert (or format it, [§14.3](#usb-wrong-fs)). A stick that fails again: replace it, and test the new one at full capacity (H2testw) before use.

<a id="usb-photos-on-sd"></a>
### 14.6 Photos went to the SD card, or were not saved at all

The SD card is used only when **no** stick qualifies. `storage.usb.fallback` (Settings → *USB stick storage* → "When the stick is missing / ejected / full") decides what happens then:

| Fallback | What you see | Effect |
|---|---|---|
| `sd` (default) | Banner `USB stick <reason>, saving to SD` | Photos go to the SD card, which keeps an extra `storage.usb.sd_reserve_mb` (2 GB) free for the OS. They move to a stick by themselves later ([§14.7](#usb-migration)). |
| `skip` | Banner `USB stick <reason>: photos are NOT being saved (fallback: skip)`; Saving to `nowhere (skipping)` | Scheduled slots are logged in `skipped.csv` with reason `no_storage`; **Capture now** says `Not saved: USB stick …`. |

**"Stick required: show a missing stick as an error"** only changes the display (`USB stick required but <reason>` as an error); it doesn't stop captures.

`<reason>` is one of: `missing`, `removed without eject`, `label X is not LAB1 (storage.usb.label)`, `I/O error: …`, `read-only` / `read-only: <why>`, `not writable`, `write test failed: …`, `full`, `full (no space left on the stick)`, `ejected`.

**Ejected and forgot to re-insert:** after **Eject USB stick** the UI says `Safe to remove USB stick '<name>' (N photos on it).` followed by where new photos go. An ejected stick that stays plugged in is **not** mounted again until you re-plug it (or press **Mount USB stick**); a different stick plugged in is used at once.

<a id="usb-migration"></a>
### 14.7 Moving photos from the SD card to a stick

**Automatic** (`storage.usb.auto_migrate: true`, the default): whenever a stick becomes usable (plugged in, remounted, or a failover target) and photos wait on the SD card, they are moved in the background to a stick with room: the active stick if it has space for all of them, else another stick that has. "Room" means the stick keeps `storage.min_free_mb` + the larger of `storage.usb.migrate_reserve_mb` (2048 MB) and about one day of capture free for new photos. If no stick has room for all, as many as fit are moved, **oldest first** (`usb_migrate_partial` event, Status note `N photos stay on the SD card: no USB stick has room for them …`); the rest move when a stick with more space appears. The move runs at low priority and pauses for captures, so scheduled shots stay on time (a capture that waited more than 1 s is logged as `capture_delayed`).

**Manual:** **Move N photos from SD to USB** (Status → USB stick) starts the same move.

Each photo, sidecar and DNG is copied, verified by SHA-256 checksum, its CSV rows are moved to the stick's CSVs, then it is deleted from the SD card. Nothing is ever overwritten. It works in batches of 25, so an interrupted move (stick pulled, power cut) leaves nothing half-done; it **continues where it stopped** the next time a stick becomes available (or press the button). Progress shows as **Moving photos**; the result as **Last move**. `events.csv` gets `usb_migrate_start`, then `usb_migrate_done` (count, bytes, duration) or `usb_migrate_failed`, and `usb_migrate_partial`. Moved rows get `migrated_utc` in `captures.csv` and a `migrated` block in the sidecar (source and destination volume).

| "stopped: …" message | Fix |
|---|---|
| `USB stick no longer usable (<reason>)` | [§14.1](#usb-not-mounting) / [§14.5](#usb-repair-drive); it resumes when a stick is back. |
| `USB stick full (reserve for new photos reached)` | [§14.4](#usb-full). |
| `<day>/<stem>.jpg already exists on the stick with different content` | Two different photos with the same name (clock went backwards, [§20.2](#integrity-clock)). Nothing is overwritten. Copy the SD-card file off by hand and keep both. |
| `verification failed for <file>` | The copy didn't match: a failing stick ([§14.5](#usb-repair-drive)). The SD copy is kept. |
| `commit failed` / `merging logs failed` | Check `journalctl -u trellis-cam`; run again. Escalate if it repeats. |

To switch the automatic move off: Settings, or `storage.usb.auto_migrate: false` in `config.yaml`.

<a id="usb-power"></a>
### 14.8 Power problems with a stick

The Pi 5 limits USB ports to 600 mA in total unless it has a 5 A supply (then 1.6 A). A normal stick draws ~100–300 mA, so the BOM's official **15 W** supply is enough. A stick drawing more, a USB SSD or hub, or a weak non-official supply gives under-voltage, USB resets (`USB errors (dmesg)`) and `I/O error` reasons. **Fix:** use a low-power stick (avoid USB SSDs and hubs) and the official supply with its own cable; if `diagnose.sh` still flags `Power with stick`, use the **official 27 W (5.1 V 5 A)** supply. `diagnose.sh` prints the current limit as INFO and flags `Power with stick`. Setting `usb_max_current_enable=1` without a 5 A supply is not recommended.

<a id="usb-several"></a>
### 14.9 Several sticks

All eligible sticks are mounted. Photos go to the **active** stick: the one with the **most free space** when a stick is first needed. It stays active until it is **removed**, **fails** (I/O error, read-only), is **ejected** or is **full**; then the stick with the next-most free space takes over at once, and the SD card is used only when no stick qualifies. A bigger stick plugged in later does **not** take over (so a run doesn't hop between sticks), unless you set `storage.usb.prefer_new_larger: true`. `events.csv` logs `usb_detected` (each new stick), `usb_selected` (all candidates with their free space and why one was chosen) and `usb_switched` (from, to, reason). Each photo's sidecar and `captures.csv` row records the volume label and UUID, so a dataset split across sticks stays traceable. **Eject USB stick** ejects the active stick; each other stick has its own **Eject** button in its line on the Status card.

<a id="usb-full-alert"></a>
### 14.10 USB full alerts

A banner at the top of every page (camera page tabs, setup wizard, calibration wizard) warns about storage. The page title gets a "⚠" prefix and the Status tab's USB card a red badge while an alert is on.

| Banner | When | Can be dismissed? |
|---|---|---|
| Amber **USB stick nearly full**: `USB stick '<name>' nearly full: about N h left. Plug in another stick or swap it.` | The active stick has less than **1 day** of capture left at the current settings (RAW and averaging included), or less than **5 %** free. | Yes, for this browser session (it shows again in a new episode). |
| Red **USB stick full**: `USB stick '<name>' full: <what the camera did>.` | A stick reached `min_free_mb`, or a write failed with "no space left". The text says `switched to stick '<other>' (X GB free)`, `saving to the SD card: about N days left there, RAW paused` or `photos are being skipped (fallback: skip)`, plus how many photos wait on the SD card. | No; it clears by itself when solved, then a green **Resolved** notice shows once. |
| Red **Storage full**: `All USB sticks are full and the SD card reached its reserve: photos are NOT being saved.` | Every stick full and the SD card at its reserve (or fallback `skip`). | No. |

**Fix:** plug in a stick with free space (it is used at once and the waiting SD photos are moved to it), or Eject the full stick, copy the data off and re-insert it ([§14.4](#usb-full)).

`events.csv` gets `usb_nearly_full`, `usb_full` or `all_full` **once per episode** (not every poll), and `usb_full_resolved` when a full condition clears. The same list is in `/api/status` → `storage.alerts`: `[{level, code, message, since, active, action, raw_paused, target, days_left, hours_left}]` with `level` `critical` / `warning` / `info` and `code` one of `usb_nearly_full`, `usb_full`, `all_full`, `usb_required`, `sd_reserve`, `sd_nearly_full`, `raw_paused`, `usb_missing` (info). `diagnose.sh` reports them as `Storage alerts`; the Bluetooth status uses them too.

<a id="usb-other"></a>
### 14.11 Other USB stick messages

| Message | Cause / fix |
|---|---|
| `Could not unmount the USB stick: umount failed (busy?); open files: …` | A shell or program has a file open on the stick (often an SSH session `cd`'ed into `/media/trellis-usb/<UUID>`). Close it, try again. |
| State `ejecting…` for a long time | A capture or move is finishing first ("Eject the USB stick? A photo in progress is finished first."). Wait. |
| State `mounted but not used: <reason>` | The stick is mounted but failed a check; see the reason above. |
| `no USB stick '<key>' is mounted` | The stick in an eject request is gone; refresh the page. |
| `USB storage is not enabled (storage.usb.enabled)` | USB storage was switched off (`install.sh --no-usb-storage` or Settings). Tick *Save photos to a USB stick when one is plugged in*, and re-run `sudo bash device/install.sh` if the helper is missing. |

---


<a id="raw-averaging"></a>
## 15. RAW (DNG) and frame averaging

Settings → *Noise reduction & RAW*: **Noise reduction: average N frames** (1 = off, up to 16; 4–8 recommended), **Save RAW (DNG) as well** and **Save a DNG on every Nth photo (1 = every photo)**.

<a id="raw-not-written"></a>
### 15.1 No DNG files, or DNGs stopped

| What you see | Cause / fix |
|---|---|
| `RAW (DNG) paused: N MB free on the USB stick (DNGs need more than X MB); JPEGs continue down to M MB` | Space: a DNG (about 24 MB) is only written when free space stays above `storage.min_free_mb` + `storage.raw_reserve_mb` (2 GB). Free up space ([§6.4](#low-disk), [§14.4](#usb-full)); the log shows `DNG skipped: …`. |
| Banner "RAW is on: the SD card is full in about N days …" / `diagnose.sh`: `Disk days left (RAW on)` | Plan ahead: use a stick, or a DNG every Nth photo. |
| Sidecar `"RawError": "raw stream not configured"`; log `RAW capture requested but no raw stream could be configured; saving JPEG only` | The camera couldn't fit a raw stream ([§2.2](#camera-config-memory)). Reboot; turn averaging down. |
| `"RawError": "raw capture failed: …"` / `"writing DNG failed: …"`; log `storing DNG … failed: …` | Camera or storage error at that moment; check the log and the medium. |
| DNG only on some photos | Expected with **every Nth photo** > 1. |
| Settings: `camera.raw.enabled: RAW (DNG) capture needs a board with at least 1 GB RAM …`; log `camera.raw.enabled is set but this board has only N MB RAM; RAW (DNG) capture needs >= 1 GB - disabled` | Zero 2 W (512 MB): RAW isn't supported. |
| Wizard: `RAW needs a board with at least 1 GB RAM.` | Same. |

The ZIP of a day only includes DNGs with the **ZIP + RAW** button (or **+RAW** in the day list) ([§5.5](#zip-download)).

<a id="raw-memory"></a>
### 15.2 Averaging: slow, blurry or ghosted frames, memory

- **Slow:** each extra frame adds about one frame time; 8 frames add a few seconds per photo, and live view pauses meanwhile ([§2.6](#slow-captures)).
- **Ghosting or soft leaves:** the frames are taken over `AveragingSpanS` seconds (in the sidecar). Leaves moving in a fan's airflow blur. Use fewer frames, or turn the fan away from the plants during captures.
- **Memory:** the log shows `averaging capped at 4 frames (requested N): this board has only N MB RAM` on small boards. Out-of-memory kills (`journalctl -k | grep -i "out of memory"`) with RAW plus 16 frames on a 1 GB Pi 5: use 4–8 frames.
- Sidecar `AveragedFrames` (frames actually averaged) and `AveragingRequestedFrames` show whether averaging was reduced.

<a id="averaging-auto-exposure"></a>
### 15.3 "Averaging with AUTO exposure"

The banner `Averaging with AUTO exposure: frames may differ in brightness - lock the exposure (Calibrate & lock)` means averaging is on while the exposure is automatic. The averaged frames can differ in brightness (`AveragingEvSpreadPct` in the sidecar; `AveragingWithAutoExposure: true`). **Fix:** **Calibrate & lock**, or lock the exposure in the setup wizard.

---

<a id="auto-adjust"></a>
## 16. Automatic adjustment (auto-adjust)

Settings → *Automatic adjustment (colour, brightness, focus)* sets one mode each for **White balance (colour)** (`locked (recommended)`, `daily: for changing light`, `reference: advanced, grey card in view`, `auto: not for research`), **Exposure (brightness)** (`locked (recommended)`, `daily`, `bounded: small steps toward a target`) and **Focus** (`daily (recommended)`, `locked`). The Status tab's **Automatic adjustment** card shows **Last daily run**, **Reference patch**, **Reading**, **Patch error**, **Focus score (FoM)** and the buttons **Recalibrate now**, **Set reference patch**, **Read patch now**, **Clear patch**. Every change is logged ([§19.2](#events-csv)), so nothing changes silently.

<a id="aa-colour-changed"></a>
### 16.1 The colour or brightness changed

**Symptom:** a step change in colour or brightness in the timelapse; the render report's `gain_*` jumps.

**Checks:** find what changed and when:
```bash
grep -E "auto_adjust|calibrate|set_colour_lock|config_change" ~/trellis-data/events.csv | tail -20
```
(on the stick: `/media/trellis-usb/trellis-data/<camera_id>/events.csv`). Or the dashboard's events list. In `captures.csv`, the columns `wb_mode`, `exposure_mode`, `patch_error_pct`, `wb_referenced` and `auto_adjust_changes` show the state per photo.

| Event | Meaning |
|---|---|
| `auto_adjust` | A `reference` or `bounded` loop changed a setting; `details.adjustments` lists old and new values and the reason. |
| `auto_adjust_daily` | The daily re-lock after lights-on ([§16.2](#aa-daily)). |
| `auto_adjust_daily_failed` / `auto_adjust_failed` | The adjustment failed; the old values stay. See `error`. |
| `auto_adjust_recalibrate` | **Recalibrate now** was pressed. |
| `calibrate`, `set_colour_lock`, `config_change` | Someone locked, re-locked or edited settings by hand. |

**Fix:** if the change is unwanted, switch the part to `locked` and lock it again under the experiment light. Mark the change time as a discontinuity in the analysis. `auto: not for research` changes colour every frame: don't use it for measurements.

<a id="aa-daily"></a>
### 16.2 Daily recalibration ran twice, or never

**How it decides:** a new **light period** starts once the scene has been dark (by the dark-skip thresholds, [§6.2](#dark-skip)) for at least **60 minutes**. The daily run happens on the first scheduled photo after the lights have been on for **5 minutes**, if the last run was before this light period and at least **12 hours** ago. It never runs while the latest frame is dark. If the lights never go off, it runs again after 24 hours. **Recalibrate now** runs it at once. A failed run waits for the next light period.

| Symptom | Likely cause | Fix |
|---|---|---|
| **Never** runs | No part set to `daily`. / The dark-skip thresholds are too low, so lights-off is never detected (and too high: every frame counts as dark). / Lights-off is shorter than 60 min. / No scheduled photos (paused, outside active hours). / Focus `daily` on a camera without autofocus (`This camera has no autofocus: daily focus is ignored (focus stays locked).`). / The run failed (`auto_adjust_daily_failed`). | Measure lights ON/OFF in the setup wizard ([§17.1](#setup-wizard)); check **Last daily run**; check `events.csv`. |
| Runs **twice** a day | Two light periods separated by more than 60 min of dark and more than 12 h apart (for example a long photoperiod with a dark break). / **Recalibrate now** pressed. / A cloud or shadow over a daylight-lit tray counts as dark for 60+ min. | Shorten the dark break below 60 min, or switch the part to `locked`. In a daylit greenhouse use `locked`. |
| Runs at the wrong time of day | The run waits 5 min after lights-on, then for the next scheduled photo; with long intervals that's later. | Expected. |

`.auto_adjust_state.json` in `data_dir` remembers the last run across restarts. Deleting it allows an extra run.

<a id="aa-patch"></a>
### 16.3 The reference patch is read badly

With white balance `reference`, a grey or white card in the frame (drawn with **Set reference patch**) is measured on every photo. If the reading isn't trustworthy, the frame is skipped for correction and the Status card's **Reading** shows why:

| Reason (as shown) | Cause / fix |
|---|---|
| `patch N% occluded (leaf, shadow or dirt)` | A leaf has grown over the card, or a shadow. Move the card or redraw the patch on a clear part. |
| `glare on N% of the patch` | Specular reflection from the lights. Tilt the card slightly, use a matte card. |
| `channel(s) R clipped in most of the patch - lower the exposure, or angle/shade the white reference` / `patch clipped …` | Card too bright: lower exposure or use a grey (not white) card. |
| `patch too dark (lowest channel N/255)` | Card in shadow or exposure too low. |
| `patch unevenly lit (N% across it)` / `light colour varies across the patch (N%): mixed light` | Half the card in shadow, or mixed light sources. |
| `only N% of the patch is clean (glare …, occluded …, clipped …)` | Several of the above. |
| `patch too small (N px)` / `patch outside the image` / `patch is black` | Redraw a bigger patch on the card. |
| `patch quality flagged (…) - reading skipped` | The frame was skipped for correction. |
| Flags `occluded`, `glare`, `nonuniform`, `mixed_light`, `clipping`, `noisy`, `small` | **Marginal**: the reading is used but watch it. |
| `White balance is set to 'reference' but no reference patch is set: …` | Draw one (**Set reference patch**) or switch to `locked`. |
| `auto_adjust_roi` event: `image flip changed: reference patch cleared, draw it again` | The flips changed ([§2.7](#image-orientation)). Redraw. |

**Escalate** if `patch_error_pct` in `captures.csv` keeps growing with a clean card: the light colour may be drifting (ageing LEDs).

<a id="aa-focus-drift"></a>
### 16.4 Focus-drift alert

`events.csv` gets a `focus_drift` row with the hint `sharpness fell well below the reference: check focus / lens / condensation` when sharpness (`FocusFoM`, or an image measure) falls more than **30 %** below the reference for **3** photos in a row. The reference is the first photo after start-up or after a lock. `captures.csv` column `sharpness_drop_pct` shows the trend.

**Likely causes:** condensation ([§11.2](#fogging)); the camera moved or the mount sagged ([§11.3](#gopro-mount)); plants grew towards the lens; dust; a much darker or emptier scene (fewer edges). **Fix:** check the latest photo with **Focus check**, clean or dry the lens, re-focus and lock ([§2.4](#blurry)). A re-focus invalidates a measurement calibration ([§17.4](#profile-invalidated)).

---

<a id="wizards"></a>
## 17. Setup wizard and calibration wizard

<a id="setup-wizard"></a>
### 17.1 Setup wizard (`http://10.42.0.1/setup`)

Open it from the **Setup wizard** link, or **Re-run setup**. It **pauses the schedule** while it runs ("Scheduled photos paused for the setup.") and restarts it in the last step. If you leave mid-way, press **Resume schedule** on the Status tab.

| Step | Typical problem / message | Fix |
|---|---|---|
| Any | `Cannot reach the camera: …` | Network or service: [§3.5](#page-wont-load). Press **Retry**. |
| Welcome & clock | `Camera clock differs from this phone by N s and could not be set: …` | [§7.2](#phone-time-sync). Use **Set camera clock from this phone**. Time-zone warning: [§7.4](#timezone). |
| Experiment | `Camera ID is N characters; at most 17 fit on the camera label` | Shorten it ([§5.4](#settings-rejected)). |
| Storage | `WILL NOT FIT: …` / `Fix: use a bigger USB stick, a longer interval, turn RAW off …` | The estimate exceeds free space. Follow the fix line, or [§14](#usb-stick). |
| Framing | Upside down / mirrored | **Turn picture 180°** ([§2.7](#image-orientation)). `Corners crossed: keep the order top-left, top-right, bottom-right, bottom-left.` / `tray_roi: the corners must form a convex outline …` / `… too small (less than 2% of the frame)`: redraw the tray outline. |
| Any picture check (Framing, Focus, Lights, Image quality, report card) | **Too dark to check — turn the grow lights on first.** (grey **Too dark — turn lights on** label; JSON `status: "dark"`, `mean_luma`) | The picture is too dark to judge (average brightness below 12 of 255, or the brightest 5% below 40): with the lights off, sensor noise would give wrong advice (fake flicker, fake light falloff, a random focus). Turn the grow lights on and tap **Check again** / **Re-check** / **Run**. On the report card "dark" counts as *not checked*, not as a problem. |
| Focus | **Too dark to set the focus — turn the grow lights on, then run it again. Nothing was changed.** | The focus sweep checks the light *before* it moves the lens; in the dark it neither moves the lens nor locks anything. Lights on, run it again. |
| Focus | `Too little detail to set the focus: only N of 9 parts of the picture change with focus. …` | Fewer than 4 of the 9 squares get sharper and softer as the lens moves (blank card, lens cap, very flat scene): the focus is **not** changed. Put the tray, plants or a printed page under the camera and run it again. |
| Focus | `Best focus is at the end of the lens range: check the camera height.` | The sharpest position is at the far (infinity) or near end of what the sweep looked at. Without a camera height (step 2's notes / `experiment.camera_height_mm`) the sweep searches the whole 0.25 m - infinity range in 8 coarse steps and then finely around the best; with a wrong height it falls back to that full search. Check the height and the mount. |
| Focus | `Autofocus did not report success: check with the meter.` / `Focus crop failed: …` / `Focus failed: …` / `lens_position must be 0-15 dioptres` | Put texture (a plant, a printed target) at plant height, light it, try **Autofocus & lock** again, or set the lens by hand ([§2.4](#blurry)). |
| Lights & dark-skip | `a lights-ON brightness reading is required` / `Light measurement failed: …` | Measure with the lights on first. If you can't switch the lights off, use **I can't switch them off now**; the thresholds are then estimated. |
| Colour & exposure | `The camera was still adjusting (flickering or changing light?). …` / `Setting colour failed: …` / `Reference mode needs a grey-card area (reference ROI): set it in Settings first` | [§5.6](#calibrate-lock), [§16.3](#aa-patch). |
| Image quality | `RAW needs a board with at least 1 GB RAM.` | [§15.1](#raw-not-written). |
| Test & start | `Take a test photo first.` / `Test capture failed: …` / the checklist warnings (`Clipping: …`, `Exposure is on AUTO: brightness can drift between photos`, `The test photo would count as DARK and be skipped: check the lights / thresholds`, `RAW is on but no DNG was saved`, `Saved to the SD card, NOT the USB stick`, `Camera clock differs from this phone by N s: go back to step 1 and sync it`) | Go back to the step named. Each item links to its fix. |
| Test & start | `Pick a start time in the future.` / `start_at must be in the future` / `… at most 30 days ahead` / `Enter both times, or untick the timer box.` | Fix the start time or the timer. |

The wizard's USB text says "tap Eject USB"; the button is called **Eject USB stick**. The report is saved as `setup_report.json` (`no setup report yet` until the first finish).

<a id="calibration-wizard"></a>
### 17.2 Measurement calibration wizard (`http://10.42.0.1/calibrate`)

Open it with **Measurement calibration** on the Status tab. It takes shots in 6 steps (1. Scale (mm per pixel), 2. Lens distortion (checkerboard), 3. Colour chart, 4. Flat field (vignetting + uneven light) with a dark frame, 5. Reference patch (optional), 6. Summary) into `_calibration/<session_id>/` on the active medium. Each shot gets a quick on-camera sanity check:

| Sanity warning | Fix |
|---|---|
| `no checkerboard found in the preview: is the whole board in the frame and sharp?` | All 9 × 6 inner corners must be visible, flat and in focus; avoid glare. |
| `the board touches the frame edge: all 9 x 6 inner corners must be visible` | Move it inwards slightly. |
| `N% of the frame is clipped white: lower the exposure or tilt the target …` | Lower exposure or tilt. |
| `very dark frame: are the grow lights on?` | Lights on. |
| `little black-and-white contrast: is the scale bar in the frame?` | Put the scale bar in view. |
| `few saturated colours in the frame: is the colour chart visible?` | Show the whole chart. |
| `parts of the frame are much darker: does the sheet cover the whole tray?` | The flat-field sheet must cover the frame. |
| `not dark (mean N/255): cover the lens completely` | For the dark frame, cover the lens fully. |
| `no DNG saved: …` | Turn RAW on (**Turn RAW on**) if you want DNGs. |

| Error | Fix |
|---|---|
| `Start a session first.` | Press **Start new session** (or **Resume** an unfinished one). |
| `not enough free space (N MB) for a calibration shot` | Free space ([§6.4](#low-disk)). |
| `already N <step> shots in this session` | Limit per step reached; delete bad ones (**Delete this shot**) or finish. |
| `this session is finished; start a new one` | Start a new session. |
| `cannot create the session folder: …` / `Capture failed: …` | Storage or camera problem: [§14](#usb-stick), [§2](#camera). |

**Lock focus before calibrating.** A calibration is only valid for the lens position it was taken at.

<a id="desktop-calibration"></a>
### 17.3 Computing the profile on the PC (`trellis_calib`)

**(being finalised — verify against the device:** the code landed while this guide was written.)

Copy `_calibration/<session>/` **into the dataset folder** next to the day folders and `events.csv`, then from the `desktop` folder:
```powershell
..\.venv\Scripts\python.exe -m trellis_calib "D:\plantcam\exp-07\_calibration\<session>"
..\.venv\Scripts\python.exe -m trellis_calib --status "D:\plantcam\exp-07"
```
It writes `calibration_profile.json` and `report.html` in the session folder (options `--out`, `--square-mm`, `--bar-mm`, `--alpha`, `--model`, `--events`, `--no-report`, `--workers`). Exit code 1 if a step failed, 2 for a bad path or option.

| Message | Cause / fix |
|---|---|
| `distortion: the 9x6 checkerboard was not found in any shot` / `only N usable checkerboard view(s); need >= 3 (10-20 recommended)` | **Checkerboard not detected.** Print it flat (glued to card), matte, with a white border; shots sharp and fully in frame; avoid glare. Take 10–20 shots. If your board has another pattern, it must be 9 × 6 inner corners. |
| `reprojection RMS x px > 1.0 px: blurred or badly detected shots?` / `reprojection RMS x px is above the 0.5 px target` | **High reprojection error.** Motion blur (hold the board still), a warped board, wrong focus. Delete blurred shots and recompute; give the measured `--square-mm`. |
| `the board covered only N% of the frame; take more shots near the edges and corners` / `only N views used (10-20 recommended)` | Use the zone checklist: cover every zone, including corners, with some tilt. |
| `scale: scale bar not found in any shot` / `px/mm did not grow with height: check the heights entered for the scale shots` / `scale shots at the same height disagree by x%: tray tilted or bar not flat?` | Retake the scale shots; enter correct heights; give `--bar-mm` (measured length of the printed bar). |
| `colour: colour chart not found; click the centres of patches 1, 6, 24 and 19 …` / `only N unclipped patches could be measured (need >= 10)` | Show the full chart without glare; lower exposure. |
| `flat_field: no flat-field shots` / `only N% of the frame looks like the sheet …` / `dark frame is not dark …` | Retake with the sheet covering everything, lens fully covered for the dark frame. |
| `focus was not locked (manual) during the session: …` | Lock focus and recalibrate. |
| `camera settings changed during the calibration session (see events.csv)` | Someone changed settings mid-session. Recalibrate. |
| `no calibration_profile.json found for … (run python -m trellis_calib on the _calibration/<session> folder first)` | Compute the profile first. |

<a id="profile-invalidated"></a>
### 17.4 Profile invalidated after the camera moved

A profile is **valid until the camera is moved, refocused or its resolution / flips change** (checked from `events.csv`); colour also until exposure or white balance change; and it warns after 90 days. `--status` shows `validity: valid`, `warn` or `invalid`, with lines such as `camera moved or refocused at <time> (<reason>): the calibration is not valid for later frames; run the calibration wizard again`.

**Events that invalidate the geometry** (distortion, scale): a move, a refocus (focus `calibrate`, a lens-position change, a daily autofocus), a flip or resolution `config_change`. **Fix:** frames before the event can use the old profile; run the calibration wizard again for frames after it. To avoid it: lock focus (focus mode `locked`, not `daily`), don't touch the flips, and don't move the camera during the experiment.

---

<a id="sam3"></a>
## 18. SAM 3.1 segmentation on the desktop (`trellis_segment`)

`python -m trellis_segment DATA_DIR` segments plants and tracks them per tray cell. The default `--backend color` runs in the main `.venv`. `--backend sam3` (SAM 3.1 / SAM 3) runs in a **separate** `.venv-sam` at the repo root. Results go to `DATA_DIR\_analysis\segment\`; `run.json` records the model actually used and any `load_notes`. Exit codes: 2 for a segmentation error, 3 for a missing package.

<a id="sam3-install"></a>
### 18.1 Installing `.venv-sam`: Python 3.12, CUDA not available

SAM needs **Python ≥ 3.12**, PyTorch ≥ 2.7 and CUDA ≥ 12.6. From the repo root (Command Prompt; see `desktop\trellis_segment\README.md`):
```bat
pyenv install 3.12.9
%USERPROFILE%\.pyenv\pyenv-win\versions\3.12.9\python.exe -m venv .venv-sam
.venv-sam\Scripts\python -m pip install torch==2.10.0 torchvision --index-url https://download.pytorch.org/whl/cu128
.venv-sam\Scripts\python -m pip install -r desktop\requirements-sam.txt
.venv-sam\Scripts\python -c "import torch; print(torch.cuda.is_available())"
```
In PowerShell write the second line as `& "$env:USERPROFILE\.pyenv\pyenv-win\versions\3.12.9\python.exe" -m venv .venv-sam`.

| Problem | Cause / fix |
|---|---|
| `pyenv` not recognised | Install pyenv-win (user-level), open a new terminal. |
| `the sam3 backend needs the .venv-sam environment …` (exit 3) | You ran `--backend sam3` with the main `.venv`. Use `..\.venv-sam\Scripts\python -m trellis_segment …` from `desktop`. |
| Last check prints `False`; the run says `CUDA not available; using the CPU` | PyTorch from the default index (CPU-only), or an old NVIDIA driver. Reinstall torch with the `--index-url …/cu128` line; update the NVIDIA driver (570 or newer). |
| `pip` can't build `sam3` | Git missing (the requirement is a git URL), or Python < 3.12 in the venv. |

<a id="sam3-memory"></a>
### 18.2 GTX 1650 out of memory, CPU fallback

On a 4 GB GPU (GTX 1650) the model is kept in fp16 (~1.7 GB). On a CUDA out-of-memory error the frame is retried at a smaller working size, down to about 800 px: `WARNING: CUDA out of memory; retrying at working size Npx`. If that still fails: `WARNING: falling back to the CPU (fp32) for the rest of this run - this is slow`. If the model doesn't fit at load: `model does not fit on the GPU; using the CPU (slow)`.

**Fix:** close other GPU programs (browsers with hardware acceleration, games, the dashboard's video); don't use `--fp32`; drop `--tile` or use fewer tiles; run `--every 6` (hourly) for long experiments. CPU runs work but are slow.

<a id="sam3-weights"></a>
### 18.3 Gated weights: 401 / 403

**(being finalised — verify against the device:** the weight-download code was changing when this guide was written.)

The SAM checkpoints on Hugging Face are **gated**. A 401 or 403 error means you're not logged in or haven't been granted access.

1. Sign in at huggingface.co, open `https://huggingface.co/facebook/sam3.1` **and** `https://huggingface.co/facebook/sam3`, accept the licence on both and wait until access shows as granted.
2. Create a *read* access token (Settings → Access Tokens).
3. `.venv-sam\Scripts\hf auth login` from the repo root and paste the token. **Don't paste the token into chat, tickets or scripts.**
4. Run on 3 frames: `..\.venv-sam\Scripts\python -m trellis_segment D:\plantcam\camA --backend sam3 --limit 3 --overlays 1` (from `desktop`).

`--checkpoint auto` tries SAM 3.1, then SAM 3; `run.json` → `model.load_notes` says why it fell back. `checkpoint file not found: …` means a wrong `--checkpoint` path.

<a id="sam3-tracking"></a><a id="sam3-wrong-area"></a>
### 18.4 Plants merged or not tracked; wrong mm²

| Symptom | Cause / fix |
|---|---|
| Two plants get one ID; flag `merged:<id>` or `touching:<cell>` | Touching plants. Use a tray layout (`--layout tray.yaml`) so plants are assigned per cell. Treat those frames as approximate. |
| A plant loses its ID | Missed for more than `--max-missed` frames (night, occlusion). Raise `--max-missed`; exclude dark frames with `--min-brightness`. |
| Several IDs for one plant; flag `multi_part` | Part prompts (`leaf`, `cotyledon`) return parts: use `--prompts seedling` or `plant`, and a layout. |
| Seedlings missed early on | Too small at the model's 1008 px: `--tile auto`. Tune `--score` (default 0.4). |
| Soil, algae or green labels counted (colour backend) | Anything green counts: use `--backend sam3`, or `--color-method hsv` with tuned limits. |
| `area_mm2` empty | No scale: **Measure scale** in the dashboard first ([§10](#dashboard)). |
| mm² wrong by 5–15 % | Scale measured at a different height than the canopy (a 2 cm difference at 30–40 cm is 10–14 % in area), or no lens-distortion correction. Measure the scale at plant height; use a measurement calibration ([§17](#wizards)). |
| `existing results … were made with different … settings; re-run with --force …` | Keep the old results, or `--force`. |
| `no frames selected` | Filters (`--start`, `--end`, `--hours`, `--triggers`) removed everything. |

---

<a id="reading-logs"></a>
## 19. Reading the logs

<a id="journal"></a>
### 19.1 The service journal: `journalctl -u trellis-cam`

```bash
journalctl -u trellis-cam -n 200 --no-pager     # last 200 lines
journalctl -u trellis-cam -f                     # follow live
journalctl -u trellis-cam --since "2026-05-01 06:00" --until "2026-05-01 09:00"
journalctl -u trellis-cam -p warning -b          # warnings and errors since boot
```
Each line is `<time> <LEVEL> <module>: <message>`. Lines to know:

| Line | Meaning | Section |
|---|---|---|
| `trellis_cam <version>: camera=picamera2 data_dir=… web=http://0.0.0.0:80` | Started | – |
| `camera configured: main=… lores=… raw=… hflip=… vflip=… buffers=N` | Camera OK | [§2.2](#camera-config-memory) |
| `could not configure camera: …` | Start-up failure | [§2.1](#camera-not-detected) |
| `invalid configuration in …: …` | Bad config | [§5.1](#cannot-reach-service) |
| `skipped dark frame (lux 3.20 < 5)` | Dark skip | [§6.2](#dark-skip) |
| `skipping slot …: N s late (clock jump?)`, `clock moved backwards …` | Clock jump | [§6.3](#clock-jump-slots) |
| `scheduled capture failed: …`, `Capture failed: …`, `Saving capture failed: …` | Capture error | [§5.1](#cannot-reach-service) |
| `Low disk space on …` | Space | [§6.4](#low-disk) |
| `file … exists; using suffix _2` | Clock went backwards | [§6.5](#duplicate-suffix) |
| `USB stick not ready (<reason>)`, `slot skipped: … (storage.usb.fallback = skip)`, `trellis-usb mount: …` | USB | [§14](#usb-stick) |
| `DNG skipped: …`, `storing DNG … failed: …`, `averaging capped at 4 frames …` | RAW / averaging | [§15](#raw-averaging) |
| `system clock set from client: drift 312.0s` | Phone set the clock | [§7.2](#phone-time-sync) |
| `daily auto_adjust calibration failed` | Auto-adjust | [§16.2](#aa-daily) |
| `live view started (jpeg encoder …)`, `live encoder … failed to start: …` | Live view | [§5.2](#live-view) |

<a id="events-csv"></a>
### 19.2 `events.csv`

Columns: `timestamp_utc`, `timestamp_local`, `event`, `details` (JSON). One row per event that matters for the data:

| Event(s) | Written when |
|---|---|
| `service_start`, `service_stop` | Service starts or stops cleanly. A `service_start` without a `service_stop` before it = crash or power cut ([§20.1](#integrity-power-cut)). |
| `config_change`, `config_import` | Settings saved or imported (`details` lists the changed keys). |
| `schedule_paused`, `schedule_resumed` | Pause / Resume schedule (also by the setup wizard). |
| `calibrate`, `set_colour_lock` | Calibrate & lock / Set colour & lock ([§5.6](#calibrate-lock)). |
| `auto_adjust`, `auto_adjust_daily`, `auto_adjust_daily_failed`, `auto_adjust_failed`, `auto_adjust_roi`, `auto_adjust_recalibrate`, `focus_drift` | Auto-adjust ([§16](#auto-adjust)). |
| `usb_detected`, `usb_selected`, `usb_switched`, `usb_ready`, `usb_lost`, `usb_removed`, `usb_unavailable`, `usb_eject`, `usb_eject_failed`, `usb_io_error`, `usb_migrate_start`, `usb_migrate_done`, `usb_migrate_partial`, `usb_migrate_failed`, `capture_delayed` | USB sticks ([§14](#usb-stick)). Older logs say `usb_migration_start` / `usb_migration_done`. |
| `usb_nearly_full`, `usb_full`, `all_full`, `usb_full_resolved` | Storage alerts, once per episode ([§14.10](#usb-full-alert)). |
| `clock_set` | Clock set from a phone (`old_utc`, `new_utc`) ([§7.2](#phone-time-sync)). |
| `setup` | Setup wizard finished. |
| `calibration_session_start`, `calibration_session` | Calibration wizard ([§17.2](#calibration-wizard)). |

Each medium has its own `events.csv`; a USB event is written to the medium in use at the time.

<a id="skipped-csv"></a>
### 19.3 `skipped.csv`: skip reasons

Columns: `timestamp_utc`, `timestamp_local`, `reason`, `brightness`, `lux`, `exposure_time_us`, `analogue_gain`. One row per **scheduled** slot that produced no photo for a known reason:

| `reason` (exact text) | Meaning | Section |
|---|---|---|
| `brightness 4.2 < 10` | Mean brightness of the first frame below **Min. brightness** | [§6.2](#dark-skip) |
| `lux 3.20 < 5` | Lux estimate below **Min. light (lux)** | [§6.2](#dark-skip) |
| `no_storage` | The USB stick was unusable and the fallback is `skip` | [§14.6](#usb-photos-on-sd) |

Slots that are **not** in `skipped.csv`: outside active hours, schedule paused, service not running (crash, power cut), `skipping slot … (clock jump?)`, low disk space (`Low disk space …` in the journal), capture errors. Find those as gaps ([§20.3](#integrity-verify)).

<a id="captures-csv"></a>
### 19.4 `captures.csv`

One row per **kept** photo on that medium: `timestamp_utc`, `timestamp_local`, `file` (`YYYY-MM-DD/<name>.jpg`), `trigger` (`schedule` or `manual`), `exposure_time_us`, `analogue_gain`, `colour_gain_r`, `colour_gain_b`, `lens_position`, `lux`, `colour_temperature`, `sensor_temperature`, `clipped_high_pct`, `storage`, `volume_label`, `volume_uuid`, `migrated_utc`, then the auto-adjust columns `wb_mode`, `exposure_mode`, `focus_mode`, `patch_r`, `patch_g`, `patch_b`, `patch_error_pct`, `asshot_neutral_r`, `asshot_neutral_b`, `sharpness_drop_pct`, `wb_referenced`, `auto_adjust_changes`. An older file keeps its original header; new columns only appear in new files.

<a id="sidecar-fields"></a>
### 19.5 Sidecar JSON fields

Every photo has a `<name>.json` next to it:

| Field | Meaning |
|---|---|
| `camera_id`, `hostname`, `software_version` | Which camera and software. |
| `file`, `raw_file` | The JPEG and its DNG (if any). |
| `trigger` | `schedule` or `manual`. |
| `timestamp_utc`, `timestamp_local`, `timestamp_unix` | Capture time. |
| `ntp_synced` | `false` in hotspot mode, always. Not proof of a wrong time ([§20.2](#integrity-clock)). |
| `resolution`, `settings` | Image size and the camera settings in force. |
| `metadata` | Camera metadata: `ExposureTime`, `AnalogueGain`, `ColourGains`, `LensPosition`, `Lux`, `SensorTemperature`, `FocusFoM`, `AfCycleSuccess`, `MeanBrightness`, `Histogram`, `ClippedHighPct`/`ClippedLowPct`, `AveragedFrames`, `AveragingRequestedFrames`, `AveragingWithAutoExposure`, `AveragingEvSpreadPct`, `AveragingSpanS`, `RawError`, … |
| `storage`, `volume` (`label`, `uuid`) | Where it was written (`usb` or `sd`). |
| `auto_adjust` | Auto-adjust state and decisions for this frame. |
| `migrated` | Present after a move from SD to USB. |
| `mock` | `true` only with the synthetic camera. |

---

<a id="data-integrity"></a>
## 20. Research data integrity

<a id="integrity-power-cut"></a>
### 20.1 Power cut during a capture

**What is safe:** a JPEG, sidecar or DNG that has its final name was written completely (temp file, `fsync`, rename, folder `fsync`). **What can happen:** the photo being taken is lost; a `.capture-tmp.jpg`, `.capture-tmp.dng` or `*.part` file remains; the last line of a CSV is cut short; a USB stick pulled or unpowered without Eject can lose recent files or need a repair ([§14.2](#usb-pulled)); without the RTC battery, the clock restarts behind ([§7.1](#wrong-time-power-cut)).

**After a power cut:** open the web UI from a phone (sets the clock), run `diagnose.sh` (`Leftover temp file`, `Duplicate timestamps`, `Gaps today`), then check the dataset ([§20.3](#integrity-verify)). In `events.csv`, a `service_start` without a `service_stop` before it marks the outage.

<a id="integrity-clock"></a>
### 20.2 Clock jumps

**Signs:** `clock_set` rows in `events.csv` (`old_utc` → `new_utc`, the size of the jump); timestamps going backwards in `captures.csv`; `_2` files; `skipping slot … (clock jump?)` in the journal; a `Last capture` in the FUTURE.

**What it means for the data:** photos between the power-up and the `clock_set` have timestamps that are off by the jump. The **order** of photos is still right (they were taken one after the other). **Fix:** don't rename files. Record the affected period and the offset (from `clock_set`) in your lab notebook, and correct in the analysis. Prevent it with the RTC battery ([§7.3](#rtc)).

<a id="integrity-verify"></a>
### 20.3 Verifying a dataset against `captures.csv`

After copying data off (and before deleting it from the camera), run the checker in this folder on the copy:
```powershell
python "C:\Users\<you>\Documents\trellis plant cam\docs\troubleshooting\verify_dataset.py" "D:\plantcam\exp-07" --decode
```
It needs only Python (Pillow for `--decode`) and never changes files. It reports: rows whose JPEG is missing; JPEGs not in `captures.csv`; files listed twice; JPEGs without a sidecar and sidecars without a JPEG; zero-byte files and DNGs under 20 MB; leftover temp files; `_2` files; invalid sidecar JSON; JPEGs that don't decode (`--decode`); duplicate or backwards timestamps; and gaps between scheduled photos **not** explained by `skipped.csv` (`--interval SECONDS` if the median is wrong). Exit code 0 = clean.

Also compare counts on the camera and the copy: `find ~/trellis-data -name '*.jpg' -not -path '*/.thumbs/*' | wc -l` on the Pi (on the stick: `/media/trellis-usb/trellis-data/<camera_id>`), and the checker's JPEG count.

Run it on **each medium separately**: SD-card fallback photos are in the SD card's `captures.csv` until they're moved ([§14.7](#usb-migration)).

<a id="integrity-duplicates"></a>
### 20.4 Duplicate or missing timestamps

| Finding | Cause | What to do |
|---|---|---|
| `_2` files / duplicate `timestamp_utc` | Clock went backwards ([§6.5](#duplicate-suffix)) | Keep both; use the order in `captures.csv` and the `clock_set` row to correct times. |
| Gaps fully explained by `skipped.csv` | Dark skips or `no_storage` | Normal. |
| Unexplained gaps | Outside active hours, schedule paused (`schedule_paused`), service down or power cut (`service_start` without `service_stop`), clock jump, low disk space | Match the gap with `events.csv` and the journal. |
| Rows without a JPEG | Copy incomplete, or files deleted | Copy again from the camera. |
| JPEGs without a row | Moved from another medium, or a CSV line lost to a power cut | Check the other medium's `captures.csv`; the sidecar has the same data as the row. |

---

<a id="anchors"></a>
## Appendix: anchors and moved sections

Stable link targets (use `TROUBLESHOOTING.md#<anchor>`): `quick-triage`, `ts-first-steps`, `ts-health-check`, `lockout-recovery` (and `05-locked-out-recovering-access-to-the-pi`), `lockout-hotspot-down`, `lockout-ble`, `lockout-password`, `lockout-ports`, `power-boot`, `undervoltage`, `sd-corruption`, `led-patterns`, `led-pi5`, `power-button-pi5`, `led-zero2w`, `led-flash-codes`, `slow-boot`, `camera-not-detected`, `camera-config-memory`, `colour-swap`, `blurry`, `noisy-dark`, `image-orientation`, `camera-timeout`, `hotspot-not-visible`, `captive-portal`, `page-wont-load`, `bluetooth`, `ble-pin-lockout`, `ble-auto-off`, `live-view`, `preview-errors`, `settings-rejected`, `zip-download`, `calibrate-lock`, `no-photos`, `dark-skip`, `low-disk`, `duplicate-suffix`, `storage-layout`, `wrong-time-power-cut`, `phone-time-sync`, `rtc`, `timezone`, `sd-card-windows`, `card-wear`, `render`, `dashboard`, `overheating`, `fogging`, `gopro-mount`, `heat-set-inserts`, `folded-cable`, `usb-c-plug`, `print-fit`, `logo-artefacts`, `labels`, `usb-a-access`, `bug-report`, `diagnose`, `diagnose-bundle`, `diagnose-checks`, `usb-stick`, `usb-not-mounting`, `usb-pulled`, `usb-wrong-fs`, `usb-full`, `usb-photos-on-sd`, `usb-migration`, `usb-power`, `raw-averaging`, `raw-not-written`, `averaging-auto-exposure`, `auto-adjust`, `aa-colour-changed`, `aa-daily`, `aa-patch`, `aa-focus-drift`, `wizards`, `setup-wizard`, `calibration-wizard`, `desktop-calibration`, `profile-invalidated`, `sam3`, `sam3-install`, `sam3-memory`, `sam3-weights`, `sam3-tracking`, `reading-logs`, `journal`, `events-csv`, `skipped-csv`, `captures-csv`, `sidecar-fields`, `data-integrity`, `integrity-power-cut`, `integrity-clock`, `integrity-verify`, `integrity-duplicates`.

**Moved or renamed (old number → new place):**
- §1.3 "Green LED patterns" (Zero 2 W only) → §1.3 "Status LED and power button": Pi 5 in [§1.3.1](#led-pi5)–[§1.3.2](#power-button-pi5), Zero 2 W in [§1.3.3](#led-zero2w), flash codes in [§1.3.4](#led-flash-codes).
- §2.2 "CMA memory errors (Pi Zero 2 W)" → [§2.2](#camera-config-memory), now for all boards.
- §5.3 "Preview errors" → [§5.3](#preview-errors), now also exposure and focus checks.
- §7.3 "RTC (DS3231)" → [§7.3](#rtc): Pi 5 battery in 7.3.1, DS3231 in 7.3.2.
- §12.1 support bundle details → [§13](#diagnose).
- Calibrate & lock problems (previously nowhere; TEST_PLAN CAM-07 pointed at §5.2) → [§5.6](#calibrate-lock).
- New: §0.5 subsections, §1.4, §2.8, §5.6–5.7, §11.6–11.11, §13–20.
