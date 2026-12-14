# Trellis Cam quick start card

A double-sided A5 card to keep with each camera (laminated, or stuck to the bench or growth chamber). It's enough to set up, check and rescue a camera with just a phone, without the full manual.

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
- **Wi-Fi password stored in:** and **BT PIN stored in:** where to find them, for example "Lab password manager → Trellis cams". **Don't write the password or PIN itself on the card.** Anyone who reads the card could join the camera's network or switch its hotspot. Note that the user manual (section 1, "What's in the box") still says each camera comes with a label showing the password and PIN. This card deliberately differs; follow your lab's policy.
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

**Keep it in sync with the software.** Every button and field name on the card is copied from `device/trellis_cam/templates/index.html`. The Bluetooth steps come from `device/ble/README.md`. If those change, update the card.

## Notes and limitations

- The repository documentation (user manual, troubleshooting, BOM) currently describes the **Pi Zero 2 W** build with a micro-USB supply. The card also covers the **Pi 5** build (USB-C power). No other Pi 5 differences are on the card. **Unverified for the Pi 5 build:** the power supply rating, whether the Pi 5's power button is reachable through the case, and whether the green LED is visible through the case for the shutdown step.
- "Power-cycling brings the hotspot back" is only true if the hotspot is set to **start at boot** (`install.sh --hotspot` / `hotspot.sh up`), which the manual describes as the usual field setup. If it was switched off over SSH with `hotspot.sh down`, it stays off after a reboot, and only Bluetooth `PIN:on` (or SSH) turns it on.
- Bluetooth only works if the toggle was installed (it is by default; `--no-ble` skips it). It can only switch on a hotspot that was set up once over SSH.
- There's no QR code: a QR code can't be made without a library or an image, so the address is printed large instead.
- The card shows the nRF Connect route only. The `toggle.html` web page (Chrome on Android, or desktop) is an alternative that needs an HTTPS link from your lab. See `docs/USER_MANUAL.md` section 3.3.

## Text version of the card

This is the same content as plain text, for screen readers and copying.

### Front: Trellis Cam quick start

Fill in: Camera ID ____ · Wi-Fi name ____ · Experiment ____ · Location ____

**Don't write the Wi-Fi password or Bluetooth PIN on this card.** Keep them in the lab's password store.
Wi-Fi password stored in: ____ · BT PIN stored in: ____

1. **Power on.** Mount the camera firmly and aim it at the plants. Plug in the power: USB-C (Pi 5) or micro-USB (Pi Zero 2 W). Wait about 1 minute.
2. **Hotspot on?** If your phone's Wi-Fi list shows **Trellis-…**, go to step 3. If not, switch the hotspot on over Bluetooth with the **nRF Connect** app:
   1. Go to **Scanner** and **Connect** to **Trellis-…**.
   2. Open the service `a5520001…`, then the characteristic `a5520002…`.
   3. Tap write (the up-arrow). Choose type **TEXT** (Android) or **UTF8** (iPhone) and enter `PIN:on`, using your PIN.
   4. Read `a5520004…`. It shows `ok:on` after 5–15 seconds.

   Or power-cycle the camera: a hotspot set to start at boot always comes back.
3. **Join the Wi-Fi and open the page.** Join **Trellis-…**. If the phone says "No internet", choose to **stay connected**. The camera page pops up. If it doesn't, open the browser and type **http://10.42.0.1** (http, not https). Read any notice at the top of the page (clock, disk, error).
4. **Live tab: aim, focus, exposure.** Tap **Start live view**; **Grid** and **Full screen** help with framing. Leave room for the plants to grow, and have the lights at their normal level.
   - **Focus check:** put the plant in the centre and check it's sharp. Fine-tune with **−0.1** and **+0.1**.
   - **Check exposure:** there should be no "Highlights clipped" warning.
5. **Status tab: Calibrate & lock.** Tap it and confirm. This locks exposure, white balance and focus so every frame matches. **Lock only** re-measures just one of them.
6. **Settings tab: schedule.** Set **Interval (seconds)**, **Only capture between these local times** (From / Until), **Skip scheduled photos when it's dark** and **Camera ID**. Then tap **Save settings**.
7. **Capture now, then check the photo.** View it in **Status › Last capture** or in **Gallery**. It should be sharp, not too bright, and the plants should be in frame.
8. **Leave it running.** Check that the header dot is green and shows "next in …", and that the button reads **Pause schedule**. When you're done, switch the hotspot off by writing `PIN:off` over Bluetooth. A hotspot switched on over Bluetooth also turns itself off after 30 minutes with no phone connected. Photos continue with the hotspot off.

### Back

**Daily / weekly check** (Status tab)
- [ ] Dot green, **Schedule** running, **Next capture** in the future
- [ ] **Last capture** recent, **Captures** count going up
- [ ] No red **Camera error** notice
- [ ] **Disk free** enough for the rest of the run
- [ ] **Pi clock** matches your phone
- [ ] **Skipped (dark)** fits the light schedule
- [ ] Latest photo: lens clean, no fog
- [ ] Not bumped: framing as on day 1

Write anything unusual (a bump, a power cut, a lights failure) in the lab log with the date and time.

**Getting photos**
- **Phone or laptop:** open http://10.42.0.1 in the full browser (Safari or Chrome, not the pop-up sheet). Go to **Gallery**, pick a day and tap **ZIP**. For the logs, go to **Status → Download captures.csv**. The camera keeps running while you download. One day can be more than 1 GB.
- **SD card: shut down first.** Connect with `ssh <user>@10.42.0.1` and run `sudo shutdown -h now`. Wait until the green LED has been off for 10 seconds, unplug the power, then remove the card. No SSH? Tap **Pause schedule**, wait 30 seconds after the last photo, then unplug. There's still some risk of corrupting the card. **If Windows offers to format the card, click Cancel.**

**Problems?**

| Symptom | Fix |
|---|---|
| No Trellis Wi-Fi | Wait 1–2 minutes after power-on. Send Bluetooth `PIN:on` (front, step 2), or power-cycle: a hotspot set to start at boot comes back. |
| Page won't open | Type http://10.42.0.1 (not https). Turn mobile data off, and any VPN or Private DNS. Check you're still on the Trellis Wi-Fi. |
| Bluetooth error | `err:pin (N left)`: wrong PIN. `err:locked 57s`: wait (the lockout doubles each time, up to 1 hour). `err:format`: use TEXT/UTF8, not Byte Array. `err:hotspot not set up`: ask the maintainer. |
| Wrong time | Open the page from a phone that shows the correct time. It sets the Pi's clock and shows a notice. Photos taken before that keep the wrong time; note it in the log. |
| Photos missing | **PAUSED** → tap **Resume schedule**. "outside window" means you're outside the active hours. **Skipped (dark)** rising with the lights on: compare **Light (last frame)** with **Min. brightness** / **Min. light (lux)** in Settings. |
| Card full | A warning appears below 1 GB free. Captures **stop** below 500 MB (nothing is deleted). Copy the data off, then ask the maintainer to clear the card. |

**Health check** (from a laptop on the hotspot, over SSH): `sudo bash /opt/trellis-cam/diagnose.sh`. It only reads and never changes anything. It prints a PASS / WARN / FAIL summary and saves `trellis-diag-….tar.gz` (with passwords removed) in the home folder; send that file to the maintainer. `--quick` runs a fast check.

**Full docs** (project folder): `docs/USER_MANUAL.md` · `docs/TROUBLESHOOTING.md` · `docs/CALIBRATION.md` · `device/ble/README.md`

Maintainer / contact: ____
