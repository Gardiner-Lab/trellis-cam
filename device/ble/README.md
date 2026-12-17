# Trellis BLE hotspot toggle

Switch the Trellis Cam's Wi-Fi hotspot on and off over Bluetooth Low Energy while you
stand next to the camera. The hotspot can stay **off** most of the time (less power, less
RF, nothing to attack over Wi-Fi), and you only bring it up when you want the live view or
settings.

```
phone ──BLE──> trellis-ble (root, BlueZ D-Bus) ──> nmcli connection up|down trellis-hotspot
```

The toggle only switches an **existing** hotspot connection. Create it once over SSH with
`sudo /opt/trellis-cam/hotspot.sh up [ssid] [password]` (or `install.sh --hotspot`); until
then `on` fails with `err:hotspot not set up (run hotspot.sh up)`.
`off` never disables autoconnect, so a reboot or power cycle always brings back a hotspot
that is set to start at boot: Bluetooth can't make the camera permanently unreachable.

Two ways to run it:

- **Hotspot on at boot** (`install.sh --hotspot`): BLE is a convenience to switch it off
  and on; auto-off never touches a hotspot that came up at boot.
- **Hotspot off by default:** set it up once with `hotspot.sh up`, then `hotspot.sh down`
  (disables autoconnect). BLE `on` still starts it (`nmcli connection up` ignores
  autoconnect) and auto-off switches it off again after `auto_off_minutes` without clients.
  After a reboot it stays off; turn it on over BLE.

`device/install.sh` installs the toggle by default (`--no-ble` skips it) and prints the PIN.

The same service also shows the **latest photo** over Bluetooth (a 320 px preview, PIN-protected)
plus a short camera status, so `toggle.html` ("Trellis Cam — Bluetooth") lets someone at the
camera see that it is working without any Wi-Fi. See [Latest photo](#latest-photo).

## Files

| File | What it is |
|---|---|
| `trellis_ble.py` | Entry point / CLI. Imports D-Bus lazily. |
| `ble_logic.py` | Pure logic, no D-Bus: config, PIN parsing, rate limiting, auto-off timer, status JSON, nmcli/iw backend, controller + worker thread. Unit-tested on any OS. |
| `ble_photo.py` | Pure logic for the latest photo: auth sessions, `/api/status` parsing, thumbnail fetch + re-encode (Pillow), chunking. |
| `ble_dbus.py` | BlueZ glue: GATT application, advertisement, optional pairing agent. |
| `trellis-ble.service` | systemd unit (runs as root). |
| `install_ble.sh` | Installer (idempotent). |
| `toggle.html` | Single-file Web Bluetooth page (no CDNs): hotspot switch, latest photo, status. Also served by the camera at `/ble` (download copy). |
| `../../tests/test_ble_logic.py`, `../../tests/test_ble_photo.py` | Unit tests. |

## Install

```bash
sudo bash device/ble/install_ble.sh            # prints the BLE name and PIN at the end
sudo bash device/ble/install_ble.sh --new-pin  # generate a new random PIN
sudo bash device/ble/install_ble.sh --pin 4711 # set a PIN of your choice
journalctl -u trellis-ble -f                   # logs
sudo python3 /opt/trellis-cam/ble/trellis_ble.py --status   # current status JSON, no BLE
```

The installer copies the code to `/opt/trellis-cam/ble/`, installs `python3-dbus python3-gi
python3-pil bluez iw rfkill` from apt (no pip), unblocks and enables Bluetooth, creates
`/etc/trellis/ble.conf` (0600, root) with a random 6-digit PIN if it is missing, and
enables `trellis-ble.service`. Re-run it after `git pull` to deploy a new version.

**No `bluetoothd --experimental` needed.** `GattManager1` and `LEAdvertisingManager1` are
stable since BlueZ 5.48; Bookworm ships 5.66. The only advertisement properties that are
experimental in some versions (`MinInterval`/`MaxInterval`, `TxPower`) are not used.

## Configuration: `/etc/trellis/ble.conf`

The PIN lives in a root-only INI file, **not** in `~/trellis/config.yaml`, on purpose: the
web UI serves `config.yaml` via `GET /api/config` to anyone on the hotspot, so a PIN there
would leak to every Wi-Fi client. Edit, then `sudo systemctl restart trellis-ble`.

```ini
[ble]
pin = 123456                 # required, 4-16 letters/digits
name =                       # empty = Trellis-<hostname> (or hostname if it starts with "trellis")
auto_off_minutes = 30        # hotspot off after N min with no Wi-Fi client (0 = never)
poll_seconds = 15
max_failures = 5             # wrong PINs before lockout
lockout_seconds = 60         # first lockout; doubles each time, up to max_lockout_seconds
max_lockout_seconds = 3600
hotspot_script = /opt/trellis-cam/hotspot.sh   # currently unused: on/off always use plain nmcli
connection = trellis-hotspot
interface = wlan0
trellis_config = /home/USER/trellis/config.yaml  # currently unused (was for hotspot.sh)
status_url = http://127.0.0.1/api/status       # captures, storage alert, schedule, newest photo; empty = off
photo_session_minutes = 30   # photo access after "<PIN>:auth" (also ends on disconnect)
encryption = no              # see "Security"
set_alias = yes              # set the adapter alias (GAP device name) to `name`
adapter = hci0
```

## GATT protocol

Service UUID **`a5520001-27c6-44ee-8979-b973bc7a8973`** (advertised, plus the local name).

| Characteristic | UUID | Props | Value |
|---|---|---|---|
| Hotspot | `a5520002-27c6-44ee-8979-b973bc7a8973` | read, write, notify | Read/notify: `on`, `off`, `starting`, `stopping`, `unknown`. Write: `<PIN>:on`, `<PIN>:off`, `<PIN>:toggle` (UTF-8 text); `<PIN>:auth` unlocks the photo for this connection (never touches the hotspot). |
| Status | `a5520003-27c6-44ee-8979-b973bc7a8973` | read, notify | Compact JSON, always <= 180 bytes, e.g. `{"hotspot":"on","alert":"!:USB full>SD 3d RAW off","ssid":"Trellis-01","ip":"10.42.0.1","clients":1,"captures":1234,"off_in":1500}` |
| Result | `a5520004-27c6-44ee-8979-b973bc7a8973` | read, notify | Outcome of the last write: `pending:on`, `ok:on`, `ok:off`, `auto-ok:off`, `err:pin (4 left)`, `err:locked 57s`, `err:busy`, `err:format`, `err:hotspot not set up (run hotspot.sh up)`, `err:<nmcli error>` (max 64 bytes); `ok:auth 30m` after an unlock |
| Photo info | `a5520005-27c6-44ee-8979-b973bc7a8973` | read, notify | JSON about the latest photo, see [Latest photo](#latest-photo). Notify = "changed, re-read". |
| Photo data | `a5520006-27c6-44ee-8979-b973bc7a8973` | read, write | Needs `<PIN>:auth` on this connection. Write a 4-byte LE offset, read chunks `id(4) + offset(4) + data`. |

Each characteristic has a 0x2901 *User Description* descriptor, so nRF Connect shows names.

Status keys: `hotspot` state; `ssid` of the trellis-hotspot connection; `ip` (only when
on); `clients` = associated Wi-Fi stations (`iw dev wlan0 station dump`); `captures` from
the web UI's `/api/status` (first integer found under `capture_count`, `captures_total`,
`total_captures`, `captures`, `count`, `captures_today`; omitted if none); `off_in` =
seconds until auto-off (only while the idle countdown runs); `alert` / `alerts` = storage
alert (see below); `web: 0` = the camera app (`/api/status`) is not answering; `photo` = time of
the newest photo (`20261216T201945Z`, UTC) and `photo_age` its age in seconds; `sched` =
`run` / `paused` (schedule off) / `hours` (outside the active hours); `next` = seconds to the
next photo; `days` = storage days left on the active medium. Typical:
`{"hotspot":"off","ssid":"Trellis-CAM1","clients":0,"captures":7,"photo":"20261216T201945Z","photo_age":812,"sched":"run","next":460,"days":8}`
(~140 bytes). If the JSON would exceed 180 bytes, `alerts`, `off_in`, `days`, `next`, `sched`,
`photo_age`, `captures`, `photo`, `clients`, `ip`, `web` are dropped in that order, then the SSID is truncated (down to `""`), and
only then - never at 180 bytes, which always fits - the alert text, keeping its level
letter. 180 bytes fits a single read at iOS's default MTU (185); smaller MTUs work too
because the server honours long reads (BlueZ passes the `offset`, we serve every chunk
from one snapshot). **Notifications** are cut to MTU-3 by BlueZ, so treat a Status
notification as "changed" and re-read it (toggle.html does this).

Write semantics: the write is validated synchronously (format, lockout, PIN, busy) and
answered with an ATT error if rejected; otherwise it is acknowledged immediately and the
hotspot is switched in a worker thread (`nmcli connection up` takes ~5-15 s). Follow progress
via Hotspot (`starting` -> `on`) and Result (`pending:on` -> `ok:on`) notifications.
"on" while already on does **not** restart the AP (that would kick connected phones), it
only restarts the auto-off countdown (if the hotspot was switched on over BLE). ATT errors: wrong PIN -> `NotAuthorized` (0x08
Insufficient Authorization), locked -> `NotPermitted` (0x03 Write Not Permitted), bad
format -> `InvalidValueLength` (0x0D), busy -> `InProgress`. Browsers and apps tend to show
these generically; read the Result characteristic for the reason.

### Storage alert (`alert` key)

So someone without the hotspot can see that the USB stick is (nearly) full, the Status
JSON carries the single most severe active storage alert:

```
{"hotspot":"off","alert":"!:USB full>SD 3d RAW off","alerts":2,"ssid":"Trellis-01","clients":0}
```

- **Format:** `"<level>:<short text>"`, plain ASCII, at most 40 bytes. Level letter `!` =
  critical, `w` = warning. The key is **absent** when there is no alert (and when the web
  UI can't be reached). `alerts` = number of active alerts, only present when there is more
  than one (and it fits).
- **Placement:** `alert` comes right after `hotspot`, so even a notification cut to MTU-3
  bytes usually shows it (e.g. 182 bytes at iOS's MTU 185, 244 at MTU 247).
- **Source:** `storage.alerts` from the web UI's `/api/status` (`[{level, code, message,
  since, ...}]`), fetched with the **same single request** that gives `captures`, every
  `poll_seconds` (15 s default, 2 s timeout). Selection: `critical` beats `warning`; within
  a level `all_full` > `sd_full`/`sd_reserve` > `usb_full` > `usb_required` >
  `usb_missing` > `sd_nearly_full` > `usb_nearly_full` > `raw_paused` > other codes;
  then list order. Alerts with level `info` or `active: false` are ignored.
- **Older web UI** (no `alerts` list): falls back to `storage.error` (critical),
  `storage.warning` (critical when `storage.active` is `none`, else warning),
  `storage.raw_warning` and the top-level `storage_warning`. An `alerts` list that is
  present but empty means "no alert" (legacy fields are then ignored).
- **Robustness:** a timeout, HTTP error, bad JSON or an unexpected shape just means no
  `alert` key (and no `captures`); hotspot control and the rest of the status are
  unaffected.
- **Notifications:** a Status notification is sent when the alert appears, changes (text
  or level) or clears, even if nothing else changed. Worst-case delay after the web UI
  raises it is one poll (15 s); lower `poll_seconds` if you want it faster (each poll is
  one localhost HTTP request plus a few nmcli/iw calls).

Code to text (days/hours come from the alert's `days_left`/`days_remaining`/
`hours_left`/`hours_remaining`, also inside `details`, else from the message, else from
`storage.sd.days_remaining`; under 48 h it is shown in hours):

| `code` | Short text | toggle.html shows |
|---|---|---|
| `usb_nearly_full` | `w:USB ~9h left`, `w:USB ~3d left`, `w:USB nearly full` | USB stick nearly full: about 9 hours left |
| `usb_full`, saving to SD | `!:USB full>SD 3d RAW off` (`3d` = SD time left, `RAW off` = RAW paused) | USB stick full: saving to the SD card (about 3 days left), RAW (DNG) paused |
| `usb_full`, switched stick | `!:USB full>next stick` | USB stick full: switched to the next stick |
| `usb_full`, skipping | `!:USB full, skipping` | USB stick full: photos are NOT being saved |
| `all_full` | `!:all full, skipping` | All storage is full: photos are NOT being saved |
| `sd_reserve` / `sd_reserve_reached` | `!:SD reserve, skipping` or `w:SD at reserve` | SD card is down to its reserve: photos are NOT being saved |
| `sd_full` | `!:SD full, skipping` / `!:SD full` | SD card full: photos are NOT being saved |
| `sd_nearly_full` / `sd_low` | `w:SD ~3d left` / `w:SD nearly full` | SD card nearly full: about 3 days left |
| `raw_paused` | `w:RAW paused, low space` | RAW (DNG) paused: low free space; JPEGs continue |
| legacy `USB stick X, saving to SD` | `w:USB X>SD` | USB stick X, saving to SD |
| legacy `USB stick X: photos are NOT being saved` | `!:USB X, skipping` | USB stick X: photos are NOT being saved |
| legacy `USB stick required but X` | `!:USB X (required)` | USB stick required but X |
| anything else | `<letter>:<message as ASCII, cut to 40 bytes>` | the same text |

What the camera did (switched stick / to SD / skipping, RAW paused) is taken from the
alert's `action` (`sd`, `switch...`, `skip...`) and `raw_paused` fields if present, else
from its message, else from `storage.active` / `storage.raw_paused`.

**Reading it in nRF Connect:** open `a5520003-...` and set the value display to **UTF-8 /
Text** in the value's format options (it shows hex / byte array by default), then read it.
Look for `"alert":"!:...` near the start; no `alert` key = no storage problem. If you
subscribed to notifications, the value shown may be cut off (MTU): tap read again for the
full JSON. The full message is on the camera page or via
`sudo python3 /opt/trellis-cam/ble/trellis_ble.py --status` (alert line on stderr).

### Latest photo

Lets someone at the camera check that it is working, without Wi-Fi.

- **Source.** The BLE service never reads the data directory. Every poll it already gets the
  camera app's `/api/status`; `last_capture.thumb_url` (`/thumbs/<day>/<name>.jpg`, the
  thumbnail trellis-cam keeps for every photo) names the newest one, wherever it is stored (USB
  stick or the SD fallback). It is fetched from the same localhost server (capped at 1 MB, so a
  full-resolution photo is never loaded), re-encoded with Pillow to <= 320 px wide, JPEG quality
  60 (lower if needed to stay <= 16 KB; a real thumbnail gives ~5 KB), EXIF dropped, and cached
  until `/api/status` names a newer photo. Nothing is fetched or encoded unless a phone holds a
  photo session; a failed preparation is retried at most once a minute. If trellis-cam is
  down, Photo info says `web_down` (or keeps serving the cached photo with `"web":0`) and the
  Status JSON carries `"web":0`; the hotspot side is unaffected.
- **Access control.** Write `<PIN>:auth` to the Hotspot characteristic: same PIN check, same
  rate limit and lockout as `on`/`off` (one shared counter). It opens a session for that
  connection only (BlueZ device path from the `device` option), for `photo_session_minutes`
  (30) or until that phone disconnects. Without a session, Photo info shows only
  `{"state":"auth","taken":...,"age":...}` (the time is in the Status JSON anyway) and Photo
  data answers ATT error 0x08 *Insufficient Authorization*.
- **Photo info** (`a5520005`), e.g.
  `{"state":"ok","taken":"20261216T201945Z","age":812,"id":"8f9b136c","bytes":5313,"w":320,"h":180,"chunk":492,"auth":1799}`.
  `state`: `ok`, `none` (no photo yet), `preparing`, `web_down`, `error` (+ `err`), `auth`.
  `id` = CRC-32 of the JPEG (hex), `auth` = session seconds left, `chunk` = data bytes per read.
  A notification is sent when the photo or the state changes; it is a hint, re-read the value.
- **Photo data** (`a5520006`): write the start offset as 4 bytes little-endian (normally 0),
  then read repeatedly. Each read returns `crc32 (4, LE) + offset (4, LE) + data` and advances
  this connection's offset; empty data = end. Each value is sized to the negotiated ATT MTU
  (`mtu - 2` when BlueZ passes `mtu`, max 500 bytes), so a read is one ATT round trip; without
  the MTU it is 500 bytes and BlueZ long reads (served from one snapshot) fill in. If the `id`
  changes mid-transfer, a newer photo replaced it: start again. If the offset is not where the
  client expected (lost read), write the offset again. Check the CRC at the end.
- **Speed.** Measured from a Windows PC (MTU 517): a 5.3 KB photo in 12 reads, 0.43 s. A
  15 KB photo at iOS's MTU 185 is ~90 reads, roughly 2-4 s.
- **Cost.** Pillow is imported only when a photo is prepared: one ~480 px decode per new photo
  while someone is looking. No extra polling: it rides on the existing `poll_seconds` poll.

### Auto-off

Every `poll_seconds` the service reads the hotspot state from nmcli and the number of
associated stations from `iw`. Auto-off applies **only to a hotspot that was switched on
over BLE** in this session: when such a hotspot is on with zero clients for
`auto_off_minutes`, the service runs `nmcli connection down trellis-hotspot`, exactly like
a manual `off`. Autoconnect stays enabled, so the hotspot comes back at the next boot, and
NetworkManager may meanwhile join a known Wi-Fi network. Any associated client resets the
countdown; an unknown count (iw failing) never triggers auto-off. Turning the hotspot "on"
over BLE restarts the countdown. A hotspot that is on at boot (`install.sh --hotspot`,
`hotspot.sh up`) or that was started over SSH is never switched off automatically; if it
goes down by any other means, the BLE session ends. `auto_off_minutes = 0` disables
auto-off entirely.

A hotspot switched **on from the web UI** (Settings → Connectivity, root helper
`/usr/local/sbin/trellis-net`) is persistent: trellis-net touches `/run/trellis/hotspot-web-on`
(`WEB_HOTSPOT_MARKER`) and, when that marker is newer than the start of the current BLE session,
the session ends and auto-off is cancelled. A later BLE off/on starts a fresh session (the old
marker is then older), so auto-off applies again. The web UI "hotspot off" removes the marker.

### Web UI switches

The camera page has **Hotspot** and **Bluetooth** switches (Settings → Connectivity). The
Bluetooth switch runs `systemctl enable|disable --now trellis-ble` through trellis-net (sudoers:
`trellis-net status`, `hotspot on|off`, `ble on|off` only). Safety rule: Bluetooth can only be
switched off while the hotspot starts at boot, and the hotspot only off while Bluetooth is
enabled, so a power cycle always leaves a way back in. Without this service installed
(`install.sh --no-ble`) the Bluetooth switch shows "Not installed".

## Using it

### toggle.html: "Trellis Cam — Bluetooth"

One file, no external resources, Trellis style, phone-sized (>= 44 px targets), dark mode.

1. Tap **Connect to camera** -> pick `Trellis-...` in the browser's device chooser.
2. Enter the PIN, tap **Unlock** (sends `<PIN>:auth`; tick *Remember* to keep the PIN in this
   browser's localStorage and unlock automatically next time).
3. The page shows the **hotspot** with a big switch (pending -> on, then the Wi-Fi name, the
   `http://10.42.0.1/` link and the auto-off countdown), the **latest photo** with "Taken 12 min
   ago, 14:05", a progress bar while it loads and **Refresh photo** (re-sends the unlock, which
   also makes the camera look for a newer photo right away), and a **status line** (next photo,
   schedule running/paused, storage alerts, storage days left, photo count).
4. It reloads the photo when the camera announces a newer one (Photo info notification) and
   re-checks every 60 s. A lost connection is retried 3 times, then shows a **Reconnect** button.

A storage alert shows as a banner (amber = warning, red = critical) with the camera page's
wording. Messages cover: no Web Bluetooth (iPhone -> Bluefy/WebBLE or the hotspot), opened over
plain http, wrong PIN / lockout, camera app down, no photo yet, older camera software.

#### Where to open the page

Web Bluetooth only works in a **secure context**: `https://`, `http://localhost`, or a file
opened from disk (`file://` counts as secure in Chromium).

| Option | Android (Chrome) | iPhone | Desktop Chrome/Edge |
|---|---|---|---|
| **https link** (GitHub Pages, lab web server, Netlify/Cloudflare Pages) | Works. Bookmark / Add to Home screen. | Works in the **Bluefy** (free) or **WebBLE** browser app, not in Safari/Chrome. | Works. |
| **Downloaded file** (`toggle.html`, or `/ble?download=1` from the camera) | Unreliable: Android opens downloads through `content://` URLs and blocks `file://` on recent versions; don't count on Web Bluetooth there. | Bluefy/WebBLE open URLs, not local files. | Works (double-click the file). |
| **Camera's own copy** `http://<camera>/ble` | No Bluetooth (plain http). Use it to download/share. | No. | No (download it, then open the file). |

**Recommendation:** host `toggle.html` once on an https URL (simplest: GitHub Pages or the
lab's web server) and hand out that link. Android: open it in Chrome and Add to Home screen.
iPhone: open the same link in Bluefy. Desktop: the link or the downloaded file. The page is
not an offline app: the phone needs mobile data (or an open tab) to load it. Android also
needs the Location / "Nearby devices" permission for Chrome.

### nRF Connect (iOS and Android, free, by Nordic Semiconductor)

1. Open nRF Connect -> **Scanner** -> pull to scan. Look for `Trellis-...` (the
   advertisement carries a shortened name such as `Trellis-` / `Trellis-r`; filter by name
   "Trellis" if the list is long) and tap **Connect**.
2. Open the service `a5520001-...` (shown as *Unknown Service*).
3. Characteristic `a5520002-...` ("Hotspot ..."): tap the single down-arrow (read) to see
   `on`/`off`; tap the triple-arrow to subscribe to notifications.
4. To switch: tap the up-arrow (write) on `a5520002-...`.
   - **Android:** choose type **TEXT** (UTF-8), enter `123456:on`, write type *Request*,
     tap **Send**.
   - **iOS:** select format **UTF8** (not "Byte Array"), enter `123456:on`, tap **Write**.
5. Read `a5520004-...` for the result (`pending:on`, then `ok:on`) and `a5520003-...` for
   the status JSON (set the display format to UTF-8 / Text in the value's options).
6. To save typing, nRF Connect lets you save a write value / macro for later reuse.

Any generic BLE app that can write UTF-8 text to a characteristic works the same way
(LightBlue, BLE Scanner, ...).

## Security notes

- **Access control is the PIN in the payload.** It works with every generic app and with
  Web Bluetooth without OS-level pairing. The PIN is compared in constant time; after 5
  wrong PINs all writes are refused for 60 s, doubling to at most 1 h (global, not per
  address, because phones use rotating random BLE addresses). 6 digits + this back-off
  make online guessing impractical. Downside: someone in range can lock you out for up to
  an hour by spamming wrong PINs (re-run `install_ble.sh` or restart the service to clear).
- **The photo needs the PIN too** (`<PIN>:auth`, same lockout), per connection, for 30 min
  or until disconnect. Only a 320 px preview of the newest photo is exposed; no other photo,
  no settings. Like the PIN itself, a preview read over an unencrypted link can be sniffed by
  someone with a BLE sniffer nearby; set `encryption = yes` if that matters.
- **Without pairing the link is not encrypted:** someone with a BLE sniffer near you while
  you toggle can capture the PIN and replay it later. What they gain is the ability
  to turn the hotspot on/off and see the latest photo preview; the hotspot itself is still WPA2-protected and the BLE
  service exposes nothing else (status shows SSID/IP/client count, never the password).
  Change the PIN (`--new-pin`) if you suspect it leaked.
- **Bonding (`encryption = yes`).** Characteristics then use `encrypt-read`/`encrypt-write`
  and the service registers a NoInputNoOutput agent, so the phone pairs with "Just Works"
  on first access (the OS shows a pairing prompt). That encrypts the link (with LE Secure
  Connections it defeats passive sniffing of the PIN) but does **not** authenticate
  anyone: the Pi has no display/keyboard, so there is no MITM protection and any phone can
  pair - the PIN stays the actual access control. Trade-offs: pairing prompts, stale bonds
  after re-flashing the Pi ("forget device" on the phone), and Web Bluetooth/nRF Connect
  pairing behaviour differs between platforms. Default is `no`.
- Proper alternatives (not implemented): passkey-entry pairing with a fixed passkey (BlueZ
  needs an agent returning the passkey, MITM-protected), or a challenge-response
  (nonce + HMAC(PIN)) which would stop replay but needs a custom client (fine for
  toggle.html, impossible in nRF Connect).
- The service runs as root (BlueZ's D-Bus policy and system NM connections need it) and
  only runs `nmcli` / `iw`. Config file is 0600 root.
- The adapter is never made classic-Bluetooth discoverable; only an LE advertisement is
  registered.

## Raspberry Pi Zero 2 W notes

- Wi-Fi and Bluetooth share the single **CYW43439** 2.4 GHz radio and antenna, time-
  sliced by the chip's coexistence logic. Running an NM access point on wlan0 while BlueZ
  advertises / holds an LE connection is supported, and the BLE traffic here is tiny
  (one advertisement every ~100 ms-1 s, a few short reads/writes).
- Expect somewhat lower Wi-Fi throughput (MJPEG live view) while a BLE connection is
  active; disconnect from BLE once the hotspot is up. Long-range Wi-Fi + BLE together
  can make either link flakier; stand near the camera.
- Switching the hotspot (`nmcli connection up/down`) reconfigures wlan0 only; the BLE link
  should stay up, but if your phone drops the BLE connection during the switch just
  reconnect - the command still completes on the Pi.
- In hotspot mode the Pi has no client Wi-Fi (single radio); after `off`, NetworkManager
  can join a known Wi-Fi network again.
- On the Pi, BT is attached over UART (`hciuart.service`). If no controller appears:
  `sudo bluetoothctl show`, `dmesg | grep -i blue`, and make sure `/boot/firmware/config.txt`
  has no `dtoverlay=disable-bt`.
- Advertising power cost is small (~a few mW at default intervals); stop the service
  (`sudo systemctl disable --now trellis-ble`) if you never use it.

## Implementation notes / BlueZ API used

- `org.bluez.GattManager1.RegisterApplication("/org/trellis/ble", {})` - our object
  implements `org.freedesktop.DBus.ObjectManager.GetManagedObjects`, returning the
  `GattService1`, `GattCharacteristic1` and `GattDescriptor1` objects.
- `GattCharacteristic1.ReadValue(a{sv})` (honours `offset`), `WriteValue(ay, a{sv})`,
  `StartNotify()`, `StopNotify()`; notifications are emitted as
  `org.freedesktop.DBus.Properties.PropertiesChanged("org.bluez.GattCharacteristic1",
  {"Value": ay}, [])` on the characteristic object.
- `org.bluez.LEAdvertisingManager1.RegisterAdvertisement("/org/trellis/ble/advertisement0", {})`
  with `Type=peripheral`, `ServiceUUIDs=[service]`, `LocalName`, `Discoverable=true`.
  A legacy advertisement is 31 bytes; flags + one 128-bit UUID use 21, so the name is
  shortened by BlueZ. The full name is the adapter `Alias` (GAP Device Name). If BlueZ
  rejects the advertisement with the name, it is re-registered without `LocalName`. After
  a central disconnects, the advertisement is re-registered as a safety net.
- If `bluetoothd` restarts, the service exits and systemd restarts it (re-registration).
- All nmcli / iw calls run on one worker thread; results are marshalled back
  to the GLib main loop with `GLib.idle_add`, so the D-Bus side never blocks.

## Tests

```
.venv/Scripts/python -m unittest discover -s tests -p "test_ble*.py"
```

Covers PIN parsing, lockout/back-off (fake clock), auto-off with a fake clock and fake
hotspot, status JSON size limit, storage alert formatting / selection / budget /
notifications / legacy and broken `/api/status`, `node --check` of toggle.html's script
and its alert wording (skipped without node), nmcli/iw output parsing, the controller state machine,
the photo feature (`test_ble_photo.py`: sessions, shared lockout, `/api/status` parsing, re-encode
size bound with Pillow, chunking/offsets incl. the JS downloader against Python-made chunks,
cache invalidation, no-photo / web-down cases, the `/ble` page),
the worker thread, and that `trellis_ble.py` imports without D-Bus. The BlueZ part
(`ble_dbus.py`) is only syntax-checked off-Pi.
