# Trellis Cam: Bill of Materials

> **Stock checked: 14-12-2026.** A shop link means the listing was **in stock** on the shop page on that date. Out-of-stock, pre-order, "on demand" and unverifiable listings have **no link** and are marked **⚠ no in-stock source found (checked 14-12-2026)** or **stock unverified**.

Trellis Cam is a DIY research plant-timelapse camera: a **Raspberry Pi 5 (1 GB)** and a **Camera Module 3** in a 3D-printed case, taking a full-resolution JPEG every 10 minutes, storing to microSD, set up from a phone over its own Wi-Fi hotspot.

**How this file is organised**

| Section | What | In the totals? |
|---|---|---|
| 1 | **Prototype build (order now)**: Pi 5 1 GB + **Camera Module 3 Wide**, only what the camera needs to work | **yes** |
| 1c | **USB-stick photo storage**: low-profile 256 GB stick, essential for the USB storage mode (3-week runs with RAW) | no, shown as "With USB storage" in 2 |
| 2 | Totals for 1 and 5 units | |
| 3 | Optional extras (RTC battery, Active Cooler, 27 W PSU, 256 GB card for RAW, window, …) | **no** |
| 4 | **Upgrade path: HQ Camera + zoom lens (later)**, for a seedling tray at 1 m; image quality vs DJI Osmo Action 4 | **no**, shown as an upgrade cost |
| 5 | Which camera for my distance? (coverage maths) | |
| 6 | Storage maths | |
| 7 | Alternative: Pi Zero 2 W build | no |
| 8 | Tools | no |
| 9 | Things I couldn't verify | |

Prices are in EUR incl. VAT, excluding shipping, as shown on the shop pages on 14-12-2026. Pi board prices moved a lot in 2025–2026; re-check before paying. Only shops that deliver to NL are used (Kiwi, bol.com sellers, 3DJake NL, DigiKey NL, Reichelt NL, Welectron, …). BerryBase: does not ship to NL. UK shops (The Pi Hut, Pimoroni) are a fallback only: since Brexit an order into NL can carry 21 % import VAT plus a carrier handling fee unless the seller collects VAT via IOSS, and their pages could not be checked today (rate-limited), so they are never linked.

Case source of truth: [`case/README.md`](case/README.md) (Pi 5 case). Build steps: [`../docs/BUILD.md`](../docs/BUILD.md). Shop-by-shop checklist: [`ORDERING.md`](ORDERING.md) and [`order_list.csv`](order_list.csv).

---

## 1. Prototype build (order now): Pi 5 1 GB + Camera Module 3 Wide, only what's needed

This is the build to order today; every linked part below is in stock. It uses the official **200 mm** camera cable with the **fold200 bio** Wide case (`case/body_wide_fold200_usb_bio.stl` + `case/lid_wide_fold200_usb_bio.stl`: folded cable, USB-A stick opening, side logo; `cable = "fold"`, `cable_len = 200`, `style = "bio"`; see [`case/README.md`](case/README.md)), because no 38 mm stub cable was in stock at a shop that delivers to NL. The prototype uses the **Camera Module 3 Wide** (102° × 67°). At 1 m it sees ~247 × 132 cm at only **~1.9 px/mm** (the tray is about a quarter of the frame width), so **mount it ~30–40 cm above the tray**: ~74 × 40 cm at 30 cm (**~6.2 px/mm**), ~99 × 53 cm at 40 cm (~4.7 px/mm). Caveats: strong barrel distortion (correct it with the checkerboard in `docs/calibration/`), and an oblique view of the tray edges at short distance. The **standard** CM3 is the €10.92 cheaper alternative: ~3.5 px/mm at 1 m, ~6 px/mm at 55–60 cm, with low distortion.

### 1a. Electronics

| Part | Qty | Part no. | € | Where (in stock 14-12-2026) | Why it's essential / notes |
|---|---|---|---|---|---|
| **Raspberry Pi 5, 1 GB** | 1 | Raspberry Pi SC2162 (Kiwi KW-3597) | 51.41 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-5-1gb-20580) (in stock, qty not shown) | Kiwi limits it to **10 per customer/address**. 1 GB is enough for capture, hotspot and live view. The 2 GB is **⚠ no in-stock source found (checked 14-12-2026)** and brings no benefit here. |
| **Camera Module 3 Wide** (120° diag., 102° × 67°, IR-cut, autofocus, min. focus 5 cm) | 1 | SC1224 (older MPN SC0874); Kiwi KW-3092 | 38.71 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-3-wide-11241) (65 in stock) | **Prototype camera.** Print the **Wide fold200 bio case parts** `case/body_wide_fold200_usb_bio.stl` + `case/lid_wide_fold200_usb_bio.stl` (see `case/README.md`); with a 38 mm stub cable instead, print `case/body_wide.stl` + `case/lid_wide.stl`. The software automatically uses the `imx708_wide` tuning, so no config change is needed. The cable in the camera box doesn't fit the Pi 5: use the cable below. *Cheaper alternative:* **CM3 standard** SC1223, €27.79 at [DigiKey NL](https://www.digikey.nl/nl/products/detail/raspberry-pi/SC1223/17278639) (280 in stock; Kiwi out of stock until ~29-12-2026). Print `body_fold200.stl` + `lid_fold200.stl` for it with the 200 mm cable (classic style, no USB-A opening; `body.stl` + `lid.stl` for a 38 mm stub; see `case/README.md`). |
| **Camera cable, official Standard-Mini, 200 mm** (22-pin Pi 5 end → 15-pin camera end) | 1 | Raspberry Pi SC1892 (per Kiwi); Kiwi KW-3231 | 1.15 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-cable-standard-mini-200mm-11588) (126 in stock) | The official Pi 5 camera cable. ~170 mm longer than the cable path, so it is **folded inside the `fold200` case** (`cable = "fold"`, `cable_len = 200`; STLs `body_wide_fold200_usb_bio.stl` / `lid_wide_fold200_usb_bio.stl`; see `case/README.md` for the fold and contact-side instructions). Test with `rpicam-hello` before closing the case. **Alternative: 38 mm stub** (22→15-pin) with the original `body_wide.stl` / `lid_wide.stl` (case needs 25–60 mm, same-side contacts): official SC0004 **⚠ no NL-deliverable in-stock source found (checked 14-12-2026)** (DigiKey NL: not stocked, 30-week lead time; UK shops only). Third-party **Arducam CB008** 3.8 cm 22→15-pin at [Welectron](https://www.welectron.com/Arducam-CB008-for-Raspberry-Pi-Zero-Camera-Cable) €1.90 ("ab Lager lieferbar (knapper Bestand)", limited stock): contact side not stated and no Pi 5 test found; Welectron shipping to NL ≥ €9.90 (UPS, EU rate), so only worth it bundled with other Welectron parts. Kiwi's shortest other camera cable is 150 mm (SC0002, too long for the 38 mm case and not what `fold200` is designed for). |
| **Official 15 W USB-C PSU** (5.1 V 3 A, EU plug, black, 1.5 m cable) | 1 | SC1412 (Kiwi KW-2505) | 9.06 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-4-usb-c-power-supply-black-eu-4270) (250+ in stock) | Enough for a headless camera with no USB devices (the Pi 5 caps USB at 600 mA and logs a harmless "not a 5 A supply" note; don't set `usb_max_current_enable`). **Fits the case:** its USB-C overmould is 12 × 8.25 mm, 19.2 mm long (Raspberry Pi 15 W PSU product brief), and the case cutout is 13.5 × 8.5 mm. The thickness margin is only 0.25 mm, so clear PETG stringing from the cutout. |
| **High-endurance microSD, 128 GB** | 1 | SanDisk High Endurance 128 GB (SDSQQNR-128G-GN6IA) | 37.90 | [bol.com](https://www.bol.com/nl/nl/p/sandisk-high-endurance-geheugenkaart-128gb/9200000109510943/) (seller dataio.nl, "Op voorraad", shipping included, shipped by bol) | JPEG-only ≈ 0.5–0.7 GB/day, so ~155–260 days per card (section 6). "High endurance" for 24/7 writes and power-cut tolerance. 64 GB (SDSQQNR-064G-GN6IA, €27.70, [bol.com](https://www.bol.com/nl/nl/p/sandisk-high-endurance-flashgeheugen-64-gb-microsdxc-klasse-10-uhs-i/9200000108943791/), dataio.nl, "Op voorraad", shipping included) is enough for runs under ~2.5 months. 256 GB for RAW users (section 3). Kiwi sells no high-endurance card; Reichelt NL's 128 GB HE was sold out. bol.com marketplace price and offer can change; check the seller before paying. |
| **Passive heatsink**, 17 × 12 × 5 mm, with thermal pad | 1 | Kiwi KW-3315 | 1.80 | [Kiwi](https://www.kiwi-electronics.com/en/heat-sink-for-raspberry-pi-5-cpu-17x12x5mm-19995) (250+ in stock) | **Essential:** an uncooled Pi 5 idles at ~65 °C and throttles at 85 °C, and this camera JPEG-encodes on the CPU inside a closed case in a warm greenhouse. 5 mm tall, inside the case's 10 mm `passive` envelope. |
| | | | **140.03** | | **Electronics per unit** (Wide; −10.92 with the standard CM3) |

### 1b. Case and fixings (default STLs: heat-set inserts everywhere)

From the hardware list in [`case/README.md`](case/README.md). Use stainless A2 screws. **Wide prototype:** print `body_wide_fold200_usb_bio.stl` + `lid_wide_fold200_usb_bio.stl` for the 200 mm cable (the chosen bio print), or `body_wide.stl` + `lid_wide.stl` for a 38 mm stub (case 1.3 mm deeper than standard, wider lens bore). The fixings below are those of the current case; confirm any fold200 changes in `case/README.md`.

| Part | Per unit | Pack / part no. | € | Where (in stock 14-12-2026) | Notes |
|---|---|---|---|---|---|
| ruthex **M2 × 4** heat-set inserts (camera bosses) | 4 | RX-M2x4, 70-pack (RUT-GE-M2x04-001) | 9.09 / pack | [3DJake NL](https://www.3djake.nl/ruthex/threaded-insert-m2-70-pieces) (159 in stock) | Hole Ø3.2 × 5.0 deep. |
| ruthex **M2.5 × 5.7** inserts (Pi standoffs) | 4 | RX-M2.5x5.7, 70-pack (RUT-GE-M25x57-001) | 9.09 / pack | [3DJake NL](https://www.3djake.nl/ruthex/threaded-insert-m25-70-pieces) (46 in stock) | Hole Ø4.0 × 6.7 deep. |
| ruthex **M3 × 5.7** inserts (lid screw blocks) | **3** | RX-M3x5.7, 100-pack (RUT-GE-M3x57-001) | 9.09 / pack | [3DJake NL](https://www.3djake.nl/ruthex/threaded-insert-m3-100-pieces) (171 in stock) | **3, not 4**: the 4th corner is next to the Wi-Fi antenna. Hole Ø4.0 × 6.7 deep. |
| **M2 × 5** pan/cheese head, A2 (ISO 7045/1207) | 4 | from an assortment | — | stock unverified, no link | Camera PCB → bosses. Don't overtighten. |
| **M2.5 × 6** pan head, A2 (ISO 7045) | 4 | from an assortment | — | stock unverified, no link | Pi → standoffs, heads on the component side. |
| **M3 × 8** button head, A2 (ISO 7380) | **3** | from an assortment | — | stock unverified, no link | From under the floor into the lid blocks. |
| A2 screw assortment M2/M2.5/M3 (pan + button heads, 5–12 mm) | 1 box for all units | generic | ~15 | hardware store / bol.com, stock unverified, no link | Check that it holds M2 × 5, M2.5 × 6 and M3 × 8. |
| **M5 GoPro thumb screw** (M5 × 0.8, ~20–25 mm) + nut, or M5 × 25 DIN 912 + M5 nyloc | 1 | generic 3-pack | ~10 / 3-pack | stock unverified, no link | The case's mount interface (Ø5.2 hole). Often included with a GoPro-style mount. Check it's M5, not 1/4"-20. |
| **PETG**, opaque black, 1.75 mm, 1 kg | **~96 g / case** (bio case; classic ~81 g) | Prusament PETG Jet Black | 30.14 / kg (≈ €2.90 per bio case) | [3DJake NL](https://www.3djake.nl/prusa/prusament-petg-jet-black-nfc?sai=39555) (orderable, "delivery by 22 Dec") | Cheaper: [Polymaker PETG Black €20.49](https://www.3djake.nl/polymaker/petg-black-13?sai=39336). Filament estimate: see below. |

**Filament estimate.** The solid volumes of the shipped STLs are 21.2 cm³ (`body.stl`) + 31.0 cm³ (`lid.stl`) = 52.2 cm³, which is 66 g of PETG at 1.27 g/cm³ if printed 100 % solid. The walls are 2–3 mm, so with 3–4 perimeters they print almost solid, and only the thicker blocks see the 25–30 % infill. That was the original classic case. The prototype prints the **bio case** (`body/lid_wide_fold200_usb_bio.stl`): PrusaSlicer reports **~95 g per case** (27.7 g body + 67.2 g lid, brim included; the classic USB variant is ~79 g). 1 kg covers 5 bio cases with ~500 g left for test prints and the grey-card holder.

### 1c. USB-stick photo storage (essential for the USB storage mode)

**Needed only if you store photos on a removable USB stick** (plug-and-play: `install.sh` sets it up by default, `storage.usb.enabled: true`; `--no-usb-storage` opts out). That is the chosen mode for the **3-week full-resolution runs with RAW (DNG) on every photo** (`camera.raw.enabled: true`, `every_n: 1`): ~3,024 photos and **~83–94 GB per run** (section 6). The stick takes the whole run and can be carried to a computer (any stick; exFAT recommended, as Windows and macOS read it without drivers; FAT32, NTFS and ext4 also work; no label or formatting needed; with two sticks the camera fills the one with the most free space and switches to the other when it is full). Without a stick the camera writes to the SD card as before (or skips, `fallback: skip`). Not in the section 2 base totals; see "With USB storage" there.

| Part | Per unit | Part no. | € | Where (in stock 14-12-2026) | Notes |
|---|---|---|---|---|---|
| **SanDisk Ultra Fit 256 GB**, USB 3.2 Gen 1, low-profile ("nano") stick | 1 | SDCZ430-256G-G46 (EAN 0619659163792) | **41.05** | [bol.com](https://www.bol.com/nl/nl/p/sandisk-ultra-fit-256gb-usb-3-1-gen-1-usb-stick/9200000088369538/) (seller **dataio.nl**, the same seller as the microSD; "Op voorraad"; "Inclusief verzendkosten, verstuurd door bol") | **Recommended.** Cheapest landed cost: it joins the existing bol.com order with no extra shipping. It protrudes only a few mm from the lid's `usb_a_cutout`, so it is unlikely to be knocked off when the camera hangs lens-down. It fills ~33–37 % in one 3-week RAW run, so it holds two runs. bol.com's spec table says "35 Mbps" write; Ultra Fit sticks are known to slow to roughly 30–60 MB/s sustained when warm. The camera needs only ~30 MB every 10 minutes (a 24 MB DNG takes about 1 s even at 30 MB/s), so any USB 3 stick is fast enough. Only one offer on bol.com, a marketplace seller: whether 5 are available in one order is **unverified** (check the cart). |
| *Alternative:* **Samsung FIT Plus 256 GB**, USB 3.1 | 1 | MUF-256AB/APC (EAN 8801643233563) | 79.90 | [bol.com](https://www.bol.com/nl/nl/p/samsung-fit-plus-usb-stick-256-gb-usb-3-2-gen-2-zwart-muf-256ab-apc/9300000001643241/) (**sold by bol**, "Op voorraad", shipping included) | +€38.85. Sold by bol itself, with better sustained writes (bol lists 240 Mbps write). About 23.7 mm wide (bol lists 2.36 cm; length not given). Reichelt NL €69.16 is **sold out**. |
| *Bare minimum:* **SanDisk Ultra Fit 128 GB** | 1 | SDCZ430-128G-G46 (EAN 0619659163761) | 21.99 | [bol.com](https://www.bol.com/nl/nl/p/sandisk-ultra-fit-128-gb-compacte-mini-usb-stick-usb-3-1-a-zwart/9200000088039846/) (**sold by bol**, "Op voorraad"; free shipping from €25, so free in the bol order) | **⚠ One 3-week RAW run fills it ~70–75 %** (83–94 GB of ~125 GB usable). Nothing is left for a second run or a longer one, and RAW pauses about 2 GB before it is full. Fine for JPEG-only or RAW every 6th shot. |

**Write endurance.** RAW on every photo writes **~4.5 GB/day** (JPEG-only ~0.5–1 GB/day). On a 256 GB stick that is about one full-capacity write every ~8 weeks, or a few dozen over several years of runs. That is well within what consumer TLC flash survives (hundreds of program/erase cycles), but flash-stick makers publish no TBW rating. Keep a copy of each run on a computer, reformat between runs, and replace the stick if `diagnose.sh` shows USB I/O errors or it remounts read-only. The camera fsyncs every file and the web UI's **Eject USB stick** syncs and unmounts before you pull the stick, so at most the photo being written is lost on a power cut.

**Power.** A USB stick draws ~100–300 mA. That is well below the Pi 5's **600 mA** total USB limit on the 15 W supply, so the 15 W PSU in 1a is enough. The 27 W supply (section 3) raises the limit to 1.6 A; it is not needed for a stick. `diagnose.sh` reports the limit and any under-voltage while the stick is attached.

**Not used:** Kiwi stocks no Ultra Fit or FIT Plus. Its only stick is the Raspberry Pi Flash Drive 256 GB (SC2141, €60.49, 6 in stock, 150 MB/s sustained write). It is a normal-length stick that sticks out well beyond the cutout, and it costs €19.44 more than the bol.com Ultra Fit even though it would avoid a separate order. Not checked: Conrad NL (site blocked automated access) and TinyTronics (search pages returned errors). BerryBase: does not ship to NL.

**Case:** the stick goes in the Pi 5's **outer USB 3.0 port** (blue) through the lid's USB-A opening. When the camera hangs lens-down, this opening faces sideways. Print the case variant with **`usb_a_cutout = true`**. The Trellis logo then moves to the side wall (**`branding_face = "side"`**, logo only). The case files are maintained separately: see [`case/README.md`](case/README.md).

**Preparing a stick (optional):** a new stick works as it comes. To start from an empty exFAT stick: on the Pi, `sudo bash /opt/trellis-cam/usb_storage.sh prepare /dev/sdX` (it erases the stick after you type its device name, and refuses the SD card and non-USB disks), or on Windows: File Explorer → right-click the stick → Format → **exFAT**. A volume label like `TRELLIS` is only an optional lab convention.

**Not needed for the Pi 5 build:** the PiRTC/DS3231 and a GPIO header (the Pi 5 has a built-in RTC), and solder.

**Cheaper fixings (optional):** with `cam_fix = pi_fix = lid_fix = "selftap"` in `trellis_case.scad` (re-export the STLs) you skip all inserts (−€27.27 one-off) and use M2 × 6, M2.5 × 6 and M3 × 8 self-tapping screws for plastics. Inserts hold better for repeated opening.

---

## 2. Totals (prototype build only)

### Per unit

| Group | € |
|---|---|
| Electronics (1a) | 140.03 |
| Case share: 11 inserts (≈1.31), 11 screws (≈1.10), ⅓ thumb-screw pack (≈3.33), ~65 g PETG (≈1.96) | ≈ 7.70 |
| **Per-unit cost** | **≈ €148** |

### What you actually pay (landed: parts + shipping to NL, cheapest in-stock split)

| | 1 unit | 5 units |
|---|---|---|
| Electronics, Kiwi: Pi, CM3 Wide, 200 mm cable, PSU, heatsink (102.13 / unit) | 102.13 | 510.65 |
| microSD 128 GB HE, bol.com (dataio.nl; shipping included) | 37.90 | 189.50 |
| Insert packs (M2, M2.5, M3; one pack each covers 5 units), 3DJake | 27.27 | 27.27 |
| PETG 1 kg, **Polymaker** (cheapest landed), 3DJake | 20.49 | 20.49 |
| Screw assortment box (local) | ~15 | ~15 |
| GoPro thumb-screw 3-pack(s) (local) | ~10 (1) | ~20 (2) |
| **Parts** | **≈ €213** | **≈ €783** |
| Shipping: Kiwi €4.22 (free from €149.99) · bol.com €0 (included) · 3DJake €6.90 (free ≥ €54.90) | 11.12 | 6.90 |
| **Landed total** | **≈ €224** | **≈ €790 (≈ €158 per unit)** |

**Single-item orders where shipping dominates (avoid):**
- A CM3 standard alone from DigiKey NL: €27.79 + €18 = €45.79 landed, more than the Wide in the Kiwi order. That's why the prototype uses the Wide.
- A 38 mm Arducam stub alone from Welectron: €1.90 + ≥ €9.90 shipping. Use the 200 mm Kiwi cable (€1.15, no extra shipping) unless you're ordering other Welectron parts anyway.
- PETG alone from 3DJake: +€6.90.

Variations:
- With the **standard CM3** at 5 units (DigiKey €138.95, free shipping ≥ €50; Kiwi order stays above €149.99), the total is ≈ €55 less (≈ €735 landed). The standard CM3 uses the classic `body_fold200` / `lid_fold200` case (no USB-A opening).
- With Prusament PETG instead of Polymaker, the 3DJake order is €57.41 with free shipping, €2.75 more landed.
- With 64 GB cards (bol.com €27.70, shipping included): −€10.20 per unit.
- **With USB storage (section 1c):** + SanDisk Ultra Fit 256 GB, €41.05 per unit in the same bol.com order (shipping included): ≈ **€265** landed for 1 unit, ≈ **€995** for 5. Use the 128 GB stick (€21.99) for JPEG-only runs.

Shipping figures were checked 14-12-2026 from the shops' info pages (Kiwi: "from €4.22 within NL", free from €149.99; bol.com: "Inclusief verzendkosten, verstuurd door bol" on the card listings). DigiKey's €18/€50 is **unverified in a cart**. BerryBase: does not ship to NL.

**Supply for 5 units:** Kiwi's 10-per-customer limit covers 5 boards. Kiwi is the **only** verified in-stock source for the Pi 5 1 GB, so order soon or set a stock alert. Kiwi has 65 CM3 Wide and 126 × 200 mm cables in stock. bol.com shows "Op voorraad" for the 128 GB card but no quantity: whether one seller supplies 5 cards in one order is **unverified** (check the cart).

Section 3 extras and the section 4 HQ option are **not** in these totals.

---

## 3. Optional extras (not in totals)

| Part | Part no. | € | Where (in stock 14-12-2026) | Trade-off |
|---|---|---|---|---|
| **Pi 5 RTC battery** (Panasonic ML-2020 rechargeable, JST plug) | SC1163 (Kiwi KW-3229) | 5.43 | [Kiwi](https://www.kiwi-electronics.com/en/rtc-battery-for-raspberry-pi-5-11586) (250+ in stock) | **Without it, the Pi 5 loses the time on every power cut.** In hotspot mode (no internet) the clock is only fixed when someone opens the web UI, which sets it from the phone. Frames taken in between get wrong timestamps (sidecars record `ntp_synced`). **For research runs where timestamps are the data, this €5.43 is the one extra worth buying.** Fit it on J5 "BAT" in the case's ring, then run `sudo bash install.sh --rtc`: on a Pi 5 this adds `dtparam=rtc_bbat_vchg=3000000` so the cell is trickle-charged. Never enable charging with a non-rechargeable cell (CR2032). Whether the adhesive pad is in the Kiwi bag is unverified. |
| **Official Active Cooler** | SC1148 (Kiwi KW-3228) | 5.43 (+3.63 vs the heatsink, which it replaces) | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-active-cooler-11585) (250+ in stock) | Only for hot greenhouses, direct sun or long live-view sessions, or if `vcgencmd get_throttled` isn't `0x0`. Needs the case re-exported with `cooling = "active"` (1 mm deeper, extra side vents). A fan pulls damp air over the board. |
| Official **27 W** USB-C PD PSU (5.1 V 5 A, EU, white) | SC1407 (Kiwi KW-3224) | 12.09 (+3.03 vs 15 W) | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-27w-usb-c-power-supply-white-eu-11581) (250+ in stock) | Not needed for a USB stick (section 1c: ~100–300 mA, below the 600 mA limit of the 15 W supply). Only for power-hungry USB devices such as an SSD. Plug overmould 12 × 7 mm, fits the cutout. |
| High-endurance microSD **256 GB** (for RAW/DNG users) | SanDisk High Endurance 256 GB (SDSQQNR-256G-GN6IA) | 76.00 (+38.10 vs 128 GB) | [bol.com](https://www.bol.com/nl/nl/p/sandisk-microsdhc-256gb-he-w-adapter-flashgeheugen-microsdxc-klasse-10-uhs-i/9200000108943793/) (dataio.nl, "Op voorraad", shipping included); [Reichelt NL](https://www.reichelt.com/nl/nl/shop/product/microsdxc-geheugenkaart_256_gb_sandisk_high_endurance-298159) €78.24 ("beperkte voorraad", + shipping from €6.95) | Only if you turn on RAW capture (`camera.raw.enabled`). With RAW every shot: ~53–69 days vs ~26–34 on 128 GB. With every 6th shot: ~174–252 days. See section 6. |
| Lens window Ø15 × 1 mm clear cast acrylic / cover glass + clear neutral-cure silicone | generic | ~1–5 | stock unverified, no link | For spray/dust. Adds reflections and can fog; skip it under dry conditions. Pocket is Ø15.4 × 1.2 mm. |
| Silica-gel sachet, 1–5 g | generic | ~0.20 | stock unverified, no link | Goes in the 8 mm gap behind the Pi, for humid sites. |
| Colour reference card (Calibrite ColorChecker Classic Mini, CCC-MINI) | CCC-MINI | ~60–84 (one per lab) | **stock unverified**, no link (Coloreurope showed €60 with 10 work-day delivery) | For comparing colour across days/units. Store it in the dark. |
| Scale bar for the tray | `docs/calibration/scale_bars_120mm_A4.svg` | free (print) | — | Lay it on the tray at plant height for mm/px calibration (see `docs/CALIBRATION.md`). |
| Mounting hardware to hold the camera 1 m above the tray | GoPro-style clamp + arm, or a 1/4"-20 adapter on a stand/boom | site-dependent | stock unverified, no links | The case has a 2-prong GoPro mount. Prefer rigid clamps/arms over goosenecks and suction cups for timelapse (see BUILD.md, "Mounting 1 m above a seedling tray"). |
| **Spares** | | | | |
| Spare 200 mm camera cable | SC1892 / KW-3231 | 1.15 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-cable-standard-mini-200mm-11588) (126) | The FFC and latch are fragile, and folding wears it. 1 per 5 units is sensible; no extra shipping in the Kiwi order. |
| Spare microSD (pre-flashed) | 128 GB HE | 37.90 | [bol.com](https://www.bol.com/nl/nl/p/sandisk-high-endurance-geheugenkaart-128gb/9200000109510943/) (dataio.nl, "Op voorraad") | Swap on site, copy data later. |
| Spare PSU | SC1412 | 9.06 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-4-usb-c-power-supply-black-eu-4270) (250+) | A dead PSU stops an experiment. |

**Typical "research" add-on:** RTC battery (€5.43) per unit, plus one spare cable per order: ≈ €5.43/unit + €1.15 (all Kiwi).

---

## 4. Upgrade path: HQ Camera + zoom lens (later), not in totals

**Decision:** build the **prototype now** with the Pi 5 1 GB and the Camera Module 3 Wide (sections 1–2), and upgrade to the HQ Camera later. Nothing in the prototype is wasted: the upgrade swaps only the camera, the lens and the case front.

**Why upgrade:** you image a tray of ~20 seedlings (~50–60 × 30–40 cm) top-down from about **1 m**. At 1 m the CM3 sees ~130 × 75 cm at **~3.5 px/mm**, so most of the frame isn't tray. The **Raspberry Pi HQ Camera** (Sony IMX477, 12.3 MP, 4056 × 3040, 1/2.3", 6.287 × 4.712 mm, C/CS mount, **no lens included**) with an ~8–9 mm lens fills the 4:3 frame with the tray at **~5.2–5.8 px/mm (≈1.5–1.6×)**. Section 5 has the maths.

**Zero-cost alternative first:** mount the prototype's **CM3 Wide at ~30 cm** (~74 × 40 cm, ~6.2 px/mm), or a **CM3 standard at ~55–60 cm** (~71–78 × 41–45 cm, ~5.9–6.5 px/mm). Either matches the HQ at 1 m. The Wide adds barrel distortion and an oblique edge view. Try this with the prototype before spending ~€100 per unit.

### 4a. What to buy at upgrade time (per unit)

| Part | Part no. | € | Stock (checked 14-12-2026) | Notes |
|---|---|---|---|---|
| **Raspberry Pi HQ Camera, C/CS mount** | SC1220 (older MPN SC0261, same EAN 5056561800127; Kiwi KW-2906) | 54.44 (Kiwi list) | **⚠ no in-stock source found (checked 14-12-2026).** Kiwi €54.44 "out of stock, new stock expected on unknown date"; TinyTronics RP-HQCAMERA-CS €60.00 "Not in stock, availability 2-4 weeks"; Kubii SC0261 €57.00 out of stock; DigiKey NL "Op voorraad: 0". **Welectron** RP3-102610 €51.90: **orderable with an 11–13 business-day lead time (not in stock)**, so no link; your choice if you can wait. Botland: contradictory status, B2B only. Mouser/Reichelt/Farnell: unverifiable. | Box: IMX477 board, 200 mm 15-pin cable (**doesn't fit the Pi 5**), aluminium mount with **1/4"-20 tripod thread**, back-focus ring, **C→CS adapter (5 mm)**, IR-cut filter. The M12-mount HQ was also out of stock. |
| **Lens**, recommended: Edatec 8 mm 10 MP C-mount | ED-LENS-C-300800-10 | 75.19 | [DigiKey NL](https://www.digikey.nl/nl/products/detail/edatec/ED-LENS-C-300800-10/28174693) (66 in stock) | See 4b. Budget: Kiwi 8–50 mm 3 MP zoom, €46.57. |
| **Camera cable** 22 → 15-pin, **38 mm** same-side | SC0004 (official) or Arducam CB008 (3.8 cm) | 1.90 | Official SC0004: **⚠ no NL-deliverable in-stock source found (checked 14-12-2026)**. Arducam CB008: [Welectron](https://www.welectron.com/Arducam-CB008-for-Raspberry-Pi-Zero-Camera-Cable) €1.90 (limited stock) | The HQ has a **15-pin** connector. The draft HQ case uses `cable_len = 38`, so the prototype's 200 mm cable can't be reused there unless the HQ case gets a fold variant. Welectron also lists the HQ Camera, so bundle the cable into that order (Welectron shipping to NL ≥ €9.90). **Confirm against `hardware/case/hq/README.md`.** |
| **HQ board fixings** | M2.5 | ~0.60 | stock unverified | The HQ board has **4 × Ø2.5 mm holes on a 30 × 30 mm pattern** (38 × 38 mm board; official drawing RP-008200-DS-1). The HQ case (`case/hq/README.md`) uses **4 × M2.5 × 16 pan-head (A2) through the front face + 4 × M2.5 nuts** behind the PCB with threadlocker (`cam_fix = "through"`), or M2.5 inserts + M2.5 × 6 (`cam_fix = "insert"`, reusing the prototype's M2.5 insert pack). |
| **HQ case print** (new body + lid) | `case/hq/` | ~2–3 (PETG, est.) | from your 1 kg spool | Keeps 3 × M3 lid screws (one now horizontal through the USB-C side wall), the M3 inserts, the 38 mm cable, and a **back** GoPro mount by default (`mount_pos = "back"`; also `bottom`, `quarter20`). Optional printed lens hood and lock collar (M3 × 16 + nut). **USB-C plug boot must be ≥ 14 mm** (socket 14.1 mm inside the wall): the official 27 W PSU fits; check the 15 W plug. Full list: `hardware/case/hq/README.md`. |

**Reused from the prototype:** Pi 5 1 GB, 15 W PSU, microSD card, heatsink (or Active Cooler), RTC battery if fitted, M2.5 Pi screws and inserts, M3 lid screws/inserts, the M5 thumb screw and the GoPro clamp/arm. The 200 mm cable stays as a spare (the draft HQ case needs a 38 mm stub). **Retired:** the CM3 Wide (keep it as a spare, or for a close-up camera at ~30–40 cm) and the Wide case print.

### 4b. Lens choice at 1 m (all prices 14-12-2026)

**The lens, not the sensor, sets the real gain.** The HQ's 1.55 µm pixels need a lens rated **≥ 8–12 MP**. A generic 3 MP CCTV lens throws away most of the upgrade, so it's worth paying €20–30 more. I found **no ≥ 8 MP-rated varifocal (2.8–12 mm or similar) in stock at an EU shop on 14-12-2026**. The best in-stock high-rated lens for 1 m is a **fixed 8 mm 10 MP** C-mount: frame the tray by fine-tuning the height (0.9–1.0 m) instead of zooming.

| Lens | Format / rating | Covers | px/mm | € | Where (stock 14-12-2026) | Verdict |
|---|---|---|---|---|---|---|
| **Edatec 8 mm C-mount, 10 MP** (ED-LENS-C-300800-10) | 2/3" (covers the 1/2.3" sensor), **10 MP**, F2.8–F16, MOD 150 mm | 79 × 59 cm at 1.0 m; 71 × 53 cm at 0.9 m | 5.2 / 5.7 | **75.19** (€62.14 ex VAT) | [DigiKey NL](https://www.digikey.nl/nl/products/detail/edatec/ED-LENS-C-300800-10/28174693) (**66 in stock**) | **Recommended.** The only in-stock EU lens rated ≥ 8 MP that frames the tray at ~1 m. Fixed focal. Fits with the C→CS adapter. Its barrel size vs the HQ case lens presets is unverified. |
| **Budget: 8–50 mm zoom C-mount** (Kiwi KW-1411, MPN 114992278), at ~9 mm | 1/2.3", **3 MP**, F1.4, MOD 0.5 m | 8 mm: 79 × 59; **9 mm: 70 × 52**; 10 mm: 63 × 47 cm (at 1 m) | 5.2 / **5.8** / 6.5 (geometric) | **46.57** | [Kiwi](https://www.kiwi-electronics.com/en/8-50mm-3mp-lens-for-rpi-hq-camera-with-c-mount-10142) (**26 in stock**) | Zooms to frame the tray at exactly 1 m, €28.62 cheaper. **Rated 3 MP**, so real detail is well below the geometric figure, possibly little better than the CM3. |
| Edatec 12 mm C-mount, 10 MP (ED-LENS-C-301200-10) | 2/3", 10 MP | 52 × 39 cm at 1 m (too tight); 63 × 47 cm at 1.2 m | 6.5 | ~71.50 (€59.09 ex VAT) | DigiKey NL, 71 in stock per search listing (product page not opened, so no link) | Only if the camera can sit at ~1.2 m. |
| Official **16 mm** C-mount, **10 MP** | F1.4–16 | 39 × 29 cm at 1 m; ~63–67 × 47–50 cm at 1.6–1.7 m | 10.3 / ~6.1 | 58.07 (Kiwi) | [Kiwi](https://www.kiwi-electronics.com/en/16mm-10mp-lens-for-rpi-hq-camera-c-mount-9987) (in stock) | Too narrow at 1 m. A good choice if the camera can hang at ~1.6–1.7 m. |
| Official **6 mm** CS-mount | 3 MP, F1.2 | 105 × 79 cm | 3.9 | 27.21 (Kiwi) | [Kiwi](https://www.kiwi-electronics.com/en/6mm-3mp-lens-for-rpi-hq-camera-cs-mount-9986) | Too wide: barely more than the CM3. |
| Arducam **LN049** 2.8–12 mm varifocal + C-CS adapter (C20280M12) | 1/2", **MP rating not stated**, F1.6, MOD 0.3 m | 9 mm: 70 × 52 cm | 5.8 | 79.90 (Welectron) / 80.90 (Botland) | **⚠ no in-stock source found (checked 14-12-2026)**: Welectron "soon in stock" (10–12 working days); Botland on demand (6–8 weeks); The Pi Hut £67.20 stock unverified (UK, import VAT) | Varifocal convenience, unknown sharpness. |
| Arducam **LN048** 4–12 mm varifocal (C2004ZM12) | 1/2", F1.6 | 9 mm: 70 × 52 cm | 5.8 | 72.90 (Botland) | **⚠ no in-stock source found (checked 14-12-2026)** | LN048 = **4–12 mm**; LN049 = **2.8–12 mm**. |
| Arducam LN057 8–50 mm | 1/2.3", F1.4 | 8 mm: 79 × 59 cm | 5.2 | 73.90 (Botland) | **⚠ no in-stock source found** | |

Before buying for 5 units, photograph the printed scale bar / checkerboard (`docs/calibration/`) at the working height with the CM3 and with the HQ + lens, and compare the smallest resolvable detail.

### 4c. Upgrade cost per unit (delta vs the prototype build)

| | Edatec 8 mm 10 MP (recommended) | Kiwi 8–50 mm 3 MP (budget) | Official 16 mm (at ~1.6 m) |
|---|---|---|---|
| + HQ Camera (Kiwi list; Welectron €51.90 back-order) | +54.44 | +54.44 | +54.44 |
| + Lens | +75.19 | +46.57 | +58.07 |
| + HQ case print + M2.5 × 16 screws/nuts (est.) | ~+3 | ~+3 | ~+3 |
| + 38 mm stub cable (Arducam CB008, Welectron) | +1.90 | +1.90 | +1.90 |
| **Upgrade cost per unit** | **≈ +€135** | **≈ +€106** | **≈ +€117** |
| Net vs building with the HQ from the start (no CM3 Wide, −€38.71) | ≈ +€96 | ≈ +€67 | ≈ +€79 |
| 5 units, upgrade later | ≈ +€673 | ≈ +€530 | ≈ +€587 |

**Today the upgrade can't be ordered from stock in the EU** (no HQ Camera in stock; Welectron back-order 11–13 business days). The lenses are in stock. Set a Kiwi stock alert for SC1220.

**Tripod alternative (no HQ case):** the HQ mount's 1/4"-20 thread lets it hang from a boom or tripod head, with the Pi in its own case nearby on a 200–300 mm 22→15 cable (Kiwi, in stock). The board and lens are then exposed, so use this only in a dry place. The draft HQ case also offers `mount_pos = "quarter20"` and an optional `tripod_anchor`.

**Software:** auto-detects the HQ sensor and captures at 4056 × 3040 (4:3). No autofocus: set focus mode *manual*, set zoom/focus by hand, and lock the rings. `diagnose.sh` WARNs "not a Camera Module 3 (imx708)", which is expected. Procedure: `docs/BUILD.md`, section 10.

### 4d. Image quality vs a DJI Osmo Action 4 (context)

| Camera at 1 m over the tray | Sensor | px/mm on the tray | Notes |
|---|---|---|---|
| DJI Osmo Action 4 | 1/1.3", 10 MP, 155° FOV | **~1** | Fisheye: the tray fills a small, distorted part of the frame. Larger pixels mean less noise per pixel. |
| **CM3 Wide (prototype)** | 1/2.43", 11.9 MP, 102° × 67° | **~1.9** (~6.2 at 30 cm) | Barrel distortion |
| CM3 standard | 1/2.43", 11.9 MP, 66° × 41° | **~3.5** (~6 at 55–60 cm) | |
| HQ + ~8–9 mm lens | 1/2.3", 12.3 MP | **~5.2–5.8** | The real gain depends on the lens rating (4b). |

The Osmo's advantage is low noise, not detail. **Multi-frame averaging** (`camera.averaging.frames`, 1–16, off by default; needs locked exposure, i.e. **Calibrate & lock**) cuts noise by about √N (4 frames ≈ ½ the noise) at **no hardware cost**, and closes most of that gap.

**Optional further upgrade (not in totals, no link):** 1" **IMX283** 20 MP camera modules (e.g. Waveshare, ~US$150 plus a C-mount lens) give larger pixels and more resolution. Stock wasn't checked, and **driver/libcamera maturity on the Pi 5 is unverified**: treat it as an experiment, not a drop-in.

---

## 5. Which camera for my distance? (coverage maths)

Coverage on the subject (thin-lens approximation, valid when the distance is much larger than the focal length):

> **coverage = sensor size × distance / focal length**

| Camera | Sensor (W × H) | Pixels |
|---|---|---|
| Camera Module 3 standard (IMX708) | HFoV 66°, VFoV 41° (focal length 4.74 mm) | 4608 × 2592 (16:9) |
| Camera Module 3 Wide | HFoV 102°, VFoV 67° (2.75 mm) | 4608 × 2592 |
| HQ Camera (IMX477) | **6.287 × 4.712 mm** | 4056 × 3040 (4:3) |

**At 1 m (1000 mm), top-down over a ~55 × 35 cm seedling tray:**

| Setup | Calculation | Covers at 1 m | px/mm on the tray | Fit |
|---|---|---|---|---|
| CM3 **Wide** (prototype) | 2 · 1000 · tan(51°) × 2 · 1000 · tan(33.5°) | **~247 × 132 cm** | 4608 / 2470 = **1.9** | Tray is ~¼ of the frame width: mount at 30–40 cm instead |
| CM3 standard | 2 · 1000 · tan(33°) × 2 · 1000 · tan(20.5°) | **~130 × 75 cm** | 4608 / 1299 = **3.5** | Tray uses ~20 % of the frame |
| HQ + **6 mm** | 6.287 × 1000 / 6 × 4.712 × 1000 / 6 | **105 × 79 cm** | 4056 / 1048 = 3.9 | Too wide |
| HQ + **8 mm** (zoom, wide end) | 6.287 × 1000 / 8 × … | 79 × 59 cm | 5.2 | OK, generous margin |
| HQ + **~9 mm** (zoom) | 6.287 × 1000 / 9 × 4.712 × 1000 / 9 | **70 × 52 cm** | 4056 / 699 = **5.8** (≈ **1.6×** the CM3) | **Tray fills the 4:3 frame** with room for growth and a scale bar |
| HQ + 12 mm | 6.287 × 1000 / 12 × … | 52 × 39 cm | 7.7 | Too tight for a 55–60 cm tray |
| HQ + **16 mm** | 6.287 × 1000 / 16 × 4.712 × 1000 / 16 | **39 × 29 cm** | 10.3 | Too narrow at 1 m. Fits at ~1.6–1.7 m. |

The longest focal length that still fits a 60 × 40 cm tray at 1 m is min(6.287/0.60, 4.712/0.40) × 1 = min(10.5, 11.8) ≈ **10.5 mm**. Use **~9 mm** for margin. The real distance is measured to the lens's front principal plane, so fine-tune by eye in live view.

**CM3 at shorter distances** (the zero-cost alternative to the HQ): the CM3 standard covers 2 · d · tan(33°) × 2 · d · tan(20.5°), i.e. ~71 × 41 cm at 55 cm (**~6.5 px/mm**) and ~78 × 45 cm at 60 cm (**~5.9 px/mm**). Focus: Lens position = 1/d, so ≈ 1.7–1.8 dioptres. Its 16:9 frame wastes some width on a 3:2 tray.

**CM3 Wide at short distances** (prototype): 2 · d · tan(51°) × 2 · d · tan(33.5°), i.e. ~74 × 40 cm at 30 cm (**~6.2 px/mm**), ~86 × 46 cm at 35 cm (~5.3), ~99 × 53 cm at 40 cm (~4.7). Lens position 1/d ≈ 2.5–3.3 dioptres. Expect strong barrel distortion: shoot the checkerboard (`docs/calibration/checkerboard_9x6_25mm_A4.svg`) once and undistort for measurements. At 30 cm the tray edges are seen obliquely (leaves overlap, and plant height changes the apparent size), so keep the scale bar at plant height.

**NoIR variants:** only with IR illumination (colour is wrong under white/grow light).

---

## 6. Storage maths

**JPEG only (default):** 4608 × 2592 (CM3) or 4056 × 3040 (HQ) at quality 93 is ≈ 3–5 MB per shot. Every 10 minutes (144 shots/day) that's **≈ 0.43–0.72 GB/day**. Multi-frame averaging (`camera.averaging.frames`) still saves one JPEG per shot, so storage doesn't change.

**Optional RAW/DNG** (`camera.raw.enabled`, `camera.raw.every_n`): a DNG is ≈ 20–25 MB. It's saved alongside the JPEG.
- RAW every shot: 144 × (20–25 MB) ≈ **2.9–3.6 GB/day** of DNG, ≈ **3.3–4.3 GB/day** in total with the JPEGs.
- RAW every 6th shot (`every_n: 6`, 24 DNG/day): ≈ **0.5–0.6 GB/day** of DNG, ≈ **0.9–1.3 GB/day** in total.

Days per card (usable space after OS, formatting and headroom; low/high = 3 MB + 20 MB vs 5 MB + 25 MB per shot):

| Card | Usable | JPEG only | + RAW every 6th shot | + RAW every shot |
|---|---|---|---|---|
| 64 GB | ~54 GB | ~75–125 days | ~41–59 days | ~12–16 days |
| **128 GB (prototype build)** | ~113 GB | **~155–260 days** | ~86–124 days | ~26–34 days |
| 256 GB (optional, for RAW) | ~230 GB | ~320–530 days | ~174–252 days | ~53–69 days |

Active hours (e.g. 14 h/day) or a longer interval stretch these figures. The camera never deletes photos. It stops capturing below `storage.min_free_mb` (500 MB). RAW is dropped first: no DNG is written below `min_free_mb` + `storage.raw_reserve_mb` (2 GB), and Status shows "RAW (DNG) paused" while that happens.

### 6a. USB stick, 3-week run (section 1c)

10-minute interval = 144 photos/day, × 21 days = **3,024 photos**. JPEG **3.5–7 MB** each at 4608 × 2592, quality 93. A DNG adds **~24 MB** (4608 × 2592 × 2 bytes). "Usable" is after exFAT formatting and the 0.5 GB floor: ~125 GB on a 128 GB stick, ~250 GB on 256 GB.

| Mode | Per day | Per 3-week run | Days on 128 GB | Days on **256 GB** |
|---|---|---|---|---|
| JPEG only | 0.50–1.0 GB | **10.6–21.2 GB** | ~124–250 | ~250–500 |
| + RAW every 6th photo (`every_n: 6`, 24 DNG/day) | 1.1–1.6 GB | **22.7–33.3 GB** | ~79–116 | ~158–233 |
| **+ RAW every photo** (`every_n: 1`, chosen) | **4.0–4.5 GB** | **83–94 GB** | **~28–31** (run fills ~70–75 %) | **~56–63** (run fills ~33–37 %) |

So the 3-week RAW run needs **≥ 128 GB**, and **256 GB** is recommended (two runs per stick, or headroom for a longer one). Write speed is not a constraint: ~30 MB every 10 minutes averages 0.05 MB/s.

**SD fallback with RAW on.** If the stick is missing (or ejected and not replaced) with `fallback: sd`, photos go to the 128 GB SD card (~110 GB usable next to the OS) at the same ~4.5 GB/day, i.e. ~3 weeks. To protect the OS on that card, the camera keeps `min_free_mb` + `storage.usb.sd_reserve_mb` (500 MB + 2 GB) free while falling back. It also stops DNGs 2 GB before that (`raw_reserve_mb`), so JPEGs carry on for days after RAW pauses. Status shows "USB stick missing, saving to SD", the days left on both media (RAW included) and "RAW (DNG) paused" once it applies. When a stick is back, **Move N photos from SD to USB** moves the photos verified. Use `fallback: skip` to never write photos to the SD card.

---

## 7. Alternative: Pi Zero 2 W build (compact, lower power)

The original design, still documented and working. Case: [`case/zero2w/README.md`](case/zero2w/README.md).

| | Zero 2 W build |
|---|---|
| Board | Pi Zero 2 **WH** (SC0721): **⚠ no NL-deliverable in-stock source found (checked 14-12-2026)**. Kiwi KW-3371 €21.16 listed as out of stock (search listing; not rechecked on the live page). BerryBase: does not ship to NL. |
| Power | Official 5.1 V 2.5 A **micro-USB** PSU, EU, SC0624, €8.46 at [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-psu-5-1v-2-5a-microusb-eu-plug-10809) (62 in stock) |
| Clock (optional) | No on-board RTC: Adafruit PiRTC DS3231 (ADA4282) €16.32 at [Kiwi](https://www.kiwi-electronics.com/en/adafruit-pirtc-precise-ds3231-real-time-clock-for-raspberry-pi-4313) (only 3 in stock) + CR1220 €2.77 at [Kiwi](https://www.kiwi-electronics.com/en/cr1220-battery-750) (46). Enable with `install.sh --rtc`. |
| Camera cable | 22→15-pin, length per `case/zero2w/README.md`. 38 mm: official SC0004 ⚠ no NL-deliverable in-stock source found; Arducam CB008 3.8 cm at [Welectron](https://www.welectron.com/Arducam-CB008-for-Raspberry-Pi-Zero-Camera-Cable) €1.90 (limited stock). Kiwi 150 mm SC0002 [€3.01](https://www.kiwi-electronics.com/en/raspberry-pi-camera-cable-standard-mini-150mm-2842) (250+ in stock). |
| Camera, card, fixings | As the Pi 5 build (the Zero case uses 4 M3 lid screws; see its README). Filament ~50–80 g. |
| Per unit (no RTC) | Zero 21.16 (Kiwi list, when back in stock) + CM3 27.79 + cable 1.90–3.01 + PSU 8.46 + 64 GB 27.70 ≈ **€87–88 electronics, ≈ €95–96 per unit**. With the PiRTC + cell: +€19.09. |

Choose it for size and power (~1 W). The Pi 5 is the default: USB-C power, built-in RTC, faster live view, and it is in stock (Kiwi, limit 10 per customer).

---

## 8. Tools

| Tool | Why |
|---|---|
| 3D printer for PETG (or a print service) | Case |
| Temperature-controlled soldering iron + **heat-set insert tips** M2/M2.5/M3 | Inserts (~230 °C in PETG). No other soldering. |
| PH0/PH1 screwdriver, 2.0 mm hex key | M2/M2.5 pan heads, M3 button heads |
| Hobby knife, flush cutters, calipers | Print cleanup, checking holes |
| microSD reader + Raspberry Pi Imager | Flashing |
| Phone with Wi-Fi | Setup via the hotspot |
| *(HQ option)* small tape or the lens's set screws | Locking the zoom/focus rings |

---

## 9. Things I couldn't verify

1. **Camera cable:** the default 200 mm cable relies on the fold200 bio case (`case/README.md`). The prototype build (2026-12-17) confirmed the cable is **same-side** and that, seated by the rules, it delivers the camera **connector edge down**; the first case design (connector up) didn't match, so the case was redesigned (camera connector down, cable entering from below; reprint body and lid). Camera detection with the cable seated this way and the fold in the redesigned cage are still to test (test plan INC-04, FIT-15/16/17). The 38 mm stub alternative has no NL-deliverable in-stock official source (SC0004); the Arducam CB008 (Welectron) doesn't state its contact orientation, and no published Pi 5 test of a 38 mm stub was found. Check the contact side on a real Pi 5 and test with `rpicam-hello` before closing either case.
2. **HQ Camera stock:** no NL-deliverable in-stock source on 14-12-2026. Welectron (€51.90) is a back-order with an 11–13 business-day lead time; TinyTronics €60.00 "availability 2-4 weeks".
3. **HQ case variant:** Hardware now taken from `case/hq/README.md` (M2.5 × 16 + nuts, 38 mm cable, 3 × M3 with one horizontal, back GoPro mount, hflip/vflip set to true; the default is now false). **Unverified:** the HQ case still mounts the board connector edge up, like the first CM3 design that the prototype build showed doesn't match a same-side cable; check before printing. Its open issues still apply: lens-mount body under Ø36 not drawn, USB-C plug reach 14.1 mm, RTC lead ~14 mm, Active Cooler partly shaded. Also unverified: whether the Edatec 8 mm barrel fits the HQ case's lens presets.
4. **Real lens sharpness:** the Kiwi 8–50 mm is rated 3 MP, and the Arducam LN049 has no published MP rating. px/mm figures are geometric, not measured. The Edatec 12 mm stock figure (71) is from DigiKey's search listing only.
5. **RAW/DNG and averaging keys** (`camera.raw.*`, `camera.averaging.frames`) and the DNG size (20–25 MB) come from the software changes being added at the time of writing. Check `device/config.example.yaml`.
12. **USB sticks (1c):** the Ultra Fit and FIT Plus dimensions were not confirmed on a shop page (bol.com's dimension fields are wrong or incomplete), and the protrusion through `usb_a_cutout` has not been test-fitted. bol.com's write-speed figures ("35 Mbps" / "240 Mbps") contradict the product texts. No manufacturer endurance (TBW) rating exists for these sticks. Five Ultra Fit 256 GB from one marketplace seller (dataio.nl) is unverified. Conrad NL and TinyTronics could not be checked.
6. **IMX283 1" modules:** price approximate, stock not checked, Pi 5 driver maturity unverified. DJI Osmo Action 4 px/mm is approximate (fisheye).
7. Thermals of the passive build in this case, and the Pi 5 power draw for this workload: measure in the pilot (`vcgencmd measure_temp`, `get_throttled`).
8. Whether the RTC battery's adhesive pad is included at Kiwi.
9. Generic items (screws, thumb screws, acrylic, silica gel, mounts, colour card): no linked listing. Shipping costs at DigiKey NL (€18/€50) and Welectron (≥ €9.90 to NL by UPS, from its EU table; not checked in a cart). bol.com marketplace offers (dataio.nl) can change seller/price daily, and the quantity available for 5 cards wasn't shown. MediaMarkt NL (marketplace seller HardwareXL, €49.40) and Coolblue (page blocked) were not used.
10. UK shops (The Pi Hut, Pimoroni): pages rate-limited, so stock is unverified.
11. The filament figure is computed from the STL volumes, not weighed.
