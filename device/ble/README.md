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

## Files

| File | What it is |
|---|---|
| `trellis_ble.py` | Entry point / CLI. Imports D-Bus lazily. |
| `ble_logic.py` | Pure logic, no D-Bus: config, PIN parsing, rate limiting, auto-off timer, status JSON, nmcli/iw backend, controller + worker thread. Unit-tested on any OS. |
| `ble_dbus.py` | BlueZ glue: GATT application, advertisement, optional pairing agent. |
| `trellis-ble.service` | systemd unit (runs as root). |
| `install_ble.sh` | Installer (idempotent). |
| `toggle.html` | Single-file Web Bluetooth page (no CDNs). |
| `../../tests/test_ble_logic.py` | Unit tests. |

## Install

```bash
sudo bash device/ble/install_ble.sh            # prints the BLE name and PIN at the end
sudo bash device/ble/install_ble.sh --new-pin  # generate a new random PIN
sudo bash device/ble/install_ble.sh --pin 4711 # set a PIN of your choice
journalctl -u trellis-ble -f                   # logs
sudo python3 /opt/trellis-cam/ble/trellis_ble.py --status   # current status JSON, no BLE
```

The installer copies the code to `/opt/trellis-cam/ble/`, installs `python3-dbus python3-gi
bluez iw rfkill` from apt (no pip), unblocks and enables Bluetooth, creates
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
trellis_config = /home/pi/trellis/config.yaml  # currently unused (was for hotspot.sh)
status_url = http://127.0.0.1/api/status       # only for the "captures" number; empty = off
encryption = no              # see "Security"
set_alias = yes              # set the adapter alias (GAP device name) to `name`
adapter = hci0
```

## GATT protocol

Service UUID **`a5520001-27c6-44ee-8979-b973bc7a8973`** (advertised, plus the local name).

| Characteristic | UUID | Props | Value |
|---|---|---|---|
| Hotspot | `a5520002-27c6-44ee-8979-b973bc7a8973` | read, write, notify | Read/notify: `on`, `off`, `starting`, `stopping`, `unknown`. Write: `<PIN>:on`, `<PIN>:off`, `<PIN>:toggle` (UTF-8 text). |
| Status | `a5520003-27c6-44ee-8979-b973bc7a8973` | read, notify | Compact JSON, always <= 180 bytes, e.g. `{"hotspot":"on","ssid":"Trellis-01","ip":"10.42.0.1","clients":1,"captures":1234,"off_in":1500}` |
| Result | `a5520004-27c6-44ee-8979-b973bc7a8973` | read, notify | Outcome of the last write: `pending:on`, `ok:on`, `ok:off`, `auto-ok:off`, `err:pin (4 left)`, `err:locked 57s`, `err:busy`, `err:format`, `err:hotspot not set up (run hotspot.sh up)`, `err:<nmcli error>` (max 64 bytes) |

Each characteristic has a 0x2901 *User Description* descriptor, so nRF Connect shows names.

Status keys: `hotspot` state; `ssid` of the trellis-hotspot connection; `ip` (only when
on); `clients` = associated Wi-Fi stations (`iw dev wlan0 station dump`); `captures` from
the web UI's `/api/status` (first integer found under `capture_count`, `captures_total`,
`total_captures`, `captures`, `count`, `captures_today`; omitted if none); `off_in` =
seconds until auto-off (only while the idle countdown runs). If the JSON would exceed 180
bytes, `off_in`, `captures`, `clients`, `ip` are dropped in that order, then the SSID is
truncated. 180 bytes fits a single read at iOS's default MTU (185); smaller MTUs work too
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

## Using it

### toggle.html (Chrome on Android / desktop)

1. Host `toggle.html` on any HTTPS static host (GitHub Pages, Netlify Drop, Cloudflare
   Pages, your own server). It is one file with no external resources. Open it once in
   Chrome on your phone and bookmark / "Add to Home screen". (It is not an offline PWA:
   the phone needs mobile data or a cached tab to load it.)
2. Tap **Connect to camera** -> pick `Trellis-...` in Chrome's device chooser.
3. Enter the PIN (tick *Remember* to keep it in this browser's localStorage), tap
   **Turn ON**. After ~10 s the state shows `on`; join the Wi-Fi network shown under
   *Wi-Fi name* and open `http://10.42.0.1/` if the camera page does not pop up.

Requirements: Web Bluetooth needs a secure context: `https://`, `http://localhost`, or a
local file. Desktop Chrome/Edge work fine from `file://`. On Android, opening a
downloaded HTML file usually goes through a `content://` URL, which may not be treated as
a secure context; HTTPS hosting is the reliable option. Android also needs Location /
"Nearby devices" permission for Chrome. **iOS Safari has no Web Bluetooth**; on iPhone use
the *Bluefy* browser with the same HTTPS URL, or nRF Connect below.
The camera's own web UI (`http://10.42.0.1/`) can't host this page usefully: it is not
HTTPS, and it is unreachable while the hotspot is off.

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
- **Without pairing the link is not encrypted:** someone with a BLE sniffer near you while
  you toggle can capture the PIN and replay it later. What they gain is only the ability
  to turn the hotspot on/off; the hotspot itself is still WPA2-protected and the BLE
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
hotspot, status JSON size limit, nmcli/iw output parsing, the controller state machine,
the worker thread, and that `trellis_ble.py` imports without D-Bus. The BlueZ part
(`ble_dbus.py`) is only syntax-checked off-Pi.
