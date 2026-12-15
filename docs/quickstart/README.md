# Trellis Cam quick start card

A double-sided A5 card to keep with each camera (laminated, or stuck to the bench or growth chamber). It's enough to set up a camera with the **setup wizard**, swap its USB stick, check it and rescue it with just a phone, without the full manual.

| File | What it is |
|---|---|
| `quickstart-card.html` | The card. One self-contained file with no external fonts, scripts or images. Page 1 is the front, page 2 is the back. |
| `quickstart-card.pdf` | The same card rendered to PDF (2 A5 pages), ready to print. |
| `README.md` | This file: printing, laminating, customising, and a text version of the card. |

The card is black and white, has no colour-only information, and uses at least 9 pt type.

## Printing

Print from the PDF, or open the HTML in Edge or Chrome and press Ctrl+P. In the print dialog:

- **Scale:** 100% / "Actual size" (not "Fit to page").
- **Margins:** Default. The card sets its own 8 mm margins.
- **Headers and footers:** off.
- **Background graphics:** on, if offered. Without it, the grey boxes behind commands and the Bluetooth steps print white. The card still reads fine.

### Option A: A5 card, double-sided

1. Paper size **A5**, portrait, **two-sided**.
2. Choose **flip on long edge**. Both sides are portrait, so this keeps the back the right way up when you turn the card over sideways like a book page. If you'd rather turn the card over top to bottom (as on a clipboard), use **flip on short edge**.
3. Print one copy and check that the front and back line up before printing a batch.

Many office printers can't duplex A5. If yours can't, print page 1, put the sheet back in the tray, and print page 2. Or use option B.

### Option B: A4, 2 pages per sheet (fold or cut)

1. Paper size **A4**, **Pages per sheet: 2** (Edge/Chrome: "More settings"; Adobe Reader: "Multiple"), one-sided. Both sides of the card appear side by side, scaled down slightly by the printer margins (A5 is exactly half of A4).
2. Either **fold** the sheet in half along the middle, with the print outside, and laminate it folded, or **cut** along the middle and laminate the two halves back to back.

### Laminating

- Use a 125-micron (or thicker) A5 pouch, or an A4 pouch for a folded sheet. Leave a 3–5 mm sealed edge around the card.
- **Fill in the handwritten fields before laminating** with a permanent pen. Or laminate first and use a fine permanent marker or a sticky label on top, so the card can be reused for the next experiment.
- In a humid growth chamber, use a fully sealed pouch and punch the hole for a cable tie **outside** the paper edge, so moisture can't reach the paper.
- Fix the card to the bench, chamber door or camera mount with a cable tie, Velcro or tape. Don't cover the camera case's vents.

## Customising per camera

**By hand (recommended).** Print blank cards and write in:

- **Camera ID**: as set in **Settings → Camera ID**. It appears in the page header ("Trellis · <camera_id>") and in every file name.
- **Wi-Fi name**: the hotspot SSID. The default is `Trellis-<camera_id>`, but the builder may have chosen another name. Check with `sudo /opt/trellis-cam/hotspot.sh status`. Changing the Camera ID later does **not** rename the hotspot.
- **Experiment** and **Location**.
- **Wi-Fi password stored in:** and **BT PIN stored in:** where to find them, for example "Lab password manager → Trellis cams". **Don't write the password or PIN itself on the card.** Anyone who reads the card could join the camera's network or switch its hotspot. The same rule holds for the camera's labels (bio strip and hang tag, [`hardware/label/README.md`](../../hardware/label/README.md)): they show the camera ID, the Wi-Fi name and a QR code to the camera page, **never** a password or PIN.
- **Maintainer / contact** (back).

**In the HTML.** To pre-print a field, open `quickstart-card.html` in a text editor and replace the empty `<span class="line"></span>` after the label with the text, for example:

```html
<div class="field">Camera ID <span class="line">trellis-01</span></div>
```

Keep the text short, then check the layout in a browser's print preview (it must stay at **2 pages**). Each side has a fixed A5 size and hides anything that doesn't fit, so an overflow cuts off the bottom lines instead of adding a third page.

**Re-rendering the PDF** (Windows, Microsoft Edge, nothing to install):

```powershell
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --headless --disable-gpu --no-pdf-header-footer `
  --print-to-pdf="$PWD\quickstart-card.pdf" "file:///$($PWD -replace '\\','/' -replace ' ','%20')/quickstart-card.html"
```

Run this from the `docs/quickstart` folder. Chrome takes the same arguments.

**Keep it in sync with the software.** Every button and field name on the card is copied from `device/trellis_cam/templates/index.html` and the setup wizard (`templates/setup.html`, `static/setup.js`). The Bluetooth steps come from `device/ble/README.md`. If those change, update the card, re-render the PDF and check that both sides still fit (nothing cut off at the bottom of page 2).

## Notes and limitations

- The card is for the **Pi 5** build (USB-C power, bio case with the USB stick in the lid top). The older Pi Zero 2 W build has no USB stick slot in its case; follow the user manual for it.
- "Power-cycling brings the hotspot back" is only true if the hotspot is set to **start at boot** (`install.sh --hotspot` / `hotspot.sh up`), the usual field setup. If it was switched off over SSH with `hotspot.sh down`, it stays off after a reboot, and only Bluetooth `PIN:on` (or SSH) turns it on.
- Bluetooth only works if the toggle was installed (it is by default; `--no-ble` skips it). It can only switch on a hotspot that was set up once over SSH.
- The card has no QR code of its own; the **camera labels** carry the QR code to the camera page. The address is printed large on the card instead.
- The card shows the nRF Connect route only. The `toggle.html` web page (Chrome on Android, or desktop) is an alternative that needs an HTTPS link from your lab. See `docs/USER_MANUAL.md` section 4.4.
- On the Pi 5 the status LED (through the floor hole) is green while running and **steady red** once shut down.

## Text version of the card

This is the same content as plain text, for screen readers and copying.

### Front: Trellis Cam quick start

Fill in: Camera ID ____ · Wi-Fi name ____ · Experiment ____ · Location ____

**Don't write the Wi-Fi password or Bluetooth PIN on this card.** Keep them in the lab's password store.
Wi-Fi password stored in: ____ · BT PIN stored in: ____

1. **Mount, stick in, power on.** Hang the camera lens-down above the tray; tighten the GoPro thumb screw finger-tight + ¼ turn. Push the USB stick into the opening in the lid top. Plug in USB-C. Wait about 1 minute.
2. **Hotspot on?** If your phone's Wi-Fi list shows **Trellis-…**, go to step 3. If not, switch the hotspot on over Bluetooth with the **nRF Connect** app:
   1. Go to **Scanner** and **Connect** to **Trellis-…**.
   2. Open the service `a5520001…`, then the characteristic `a5520002…`.
   3. Tap write (the up-arrow). Choose type **TEXT** (Android) or **UTF8** (iPhone) and enter `PIN:on`, using your PIN.
   4. Read `a5520004…`. It shows `ok:on` after 5–15 seconds.

   Or power-cycle the camera: a hotspot set to start at boot always comes back.
3. **Join Wi-Fi → the wizard opens.** Join **Trellis-…** with the password from the lab password store. If the phone says "No internet", choose to **stay connected**. The **setup wizard** pops up. If it doesn't, scan the QR code on the label or type **http://10.42.0.1/setup** (http, not https). Already set up? The camera page opens; tap **Status → Setup wizard**.
4. **10 steps: tap Next through them.** 1 Clock · 2 Camera ID & experiment · 3 Storage (does the run fit?) · 4 Framing: drag the corners onto the tray · 5 Focus: **Autofocus & lock** · 6 Lights on / off · 7 Colour · 8 Image quality (average 4 frames, RAW on) · 9 Schedule · 10 Test photo. ✓ = OK, ⚠ = look again.
5. **Step 7: Set colour & lock.** Lights at their normal level, nothing between the camera and the plants. Optional: hold a grey or white card under the camera for that one shot. Keep **Locked (recommended)**; choose **Daily** for daylight.
6. **Start experiment, then leave it running.** The header dot is green and shows "next in …". You can disconnect. When you're done, switch the hotspot off by writing `PIN:off` over Bluetooth (a hotspot switched on over Bluetooth also turns itself off after 30 minutes with no phone connected). Photos continue.
7. **Swap the USB stick.** **Status → Eject USB stick**, wait for **Safe to remove**, pull it out, insert the new one (any stick, no formatting needed). Photos taken meanwhile move to it by themselves. **Never pull the stick without Eject.**

### Back

**Daily / weekly check** (Status tab)
- [ ] Dot green, **Schedule** running, **Next capture** in the future
- [ ] **Last capture** recent, **Captures** count going up
- [ ] No red **Camera error** notice
- [ ] No **USB stick nearly full / full** banner; **Days left** enough for the rest of the run
- [ ] **Pi clock** matches your phone
- [ ] **Skipped (dark)** fits the light schedule
- [ ] Latest photo: lens clean, no fog
- [ ] Not bumped: framing as on day 1

Write anything unusual (a bump, a power cut, a lights failure) in the lab log with the date and time.

**Getting photos**
- **USB stick (fastest):** Eject it (front, step 7), plug it into the PC and copy `trellis-data\<camera_id>`.
- **Phone or laptop:** open http://10.42.0.1 in the full browser (not the pop-up sheet). Go to **Gallery**, pick a day and tap **ZIP** (the logs are inside, under `_meta/`; **+RAW** adds the DNGs). The camera keeps running while you download.
- **SD card: shut down first** (one press on the power button through the pin hole, or `sudo shutdown -h now` over SSH). Wait until the LED is **steady red**, unplug the power, then remove the card. **If Windows offers to format the card, click Cancel.**

**Problems?**

| Symptom | Fix |
|---|---|
| No Trellis Wi-Fi | Wait 1–2 minutes after power-on. Send Bluetooth `PIN:on` (front, step 2), or power-cycle. |
| Page won't open | Type http://10.42.0.1 (not https). Turn mobile data off, and any VPN or Private DNS. |
| Bluetooth error | `err:pin (N left)`: wrong PIN. `err:locked 57s`: wait (the lockout doubles each time, up to 1 hour). `err:format`: use TEXT/UTF8, not Byte Array. `err:hotspot not set up`: ask the maintainer. |
| Wrong time | Open the page from a phone that shows the correct time. It sets the Pi's clock. Log the affected period. |
| Photos missing | **PAUSED** → tap **Resume schedule**. "outside window" means you're outside the active hours. **Skipped (dark)** rising with the lights on: re-run wizard step 6. |
| Stick (nearly) full | An amber (nearly full) or red (full) banner on every page, also in the Bluetooth status: swap the stick (front, step 7) or add a second one; the camera uses the emptier stick. Nothing is deleted. "Saving to SD": re-seat the stick, or tap **Mount USB stick** after an Eject. |

**Health check** (from a laptop on the hotspot, over SSH): `sudo bash /opt/trellis-cam/diagnose.sh`. It only reads and never changes anything. It prints a PASS / WARN / FAIL summary and saves `trellis-diag-….tar.gz` (with passwords removed) in the home folder; send that file to the maintainer. `--quick` runs a fast check.

**Full docs** (project folder): `docs/USER_MANUAL.md` · `docs/TROUBLESHOOTING.md` · `docs/CALIBRATION.md` · `device/ble/README.md`

Maintainer / contact: ____
