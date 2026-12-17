# Trellis Cam: parts ordering checklist

> **Stock checked: 14-12-2026.** A shop link means the listing was **in stock** on the shop page on that date. Out-of-stock, pre-order, back-order, "on demand" and unverifiable listings have **no link** and are marked **⚠ no in-stock source found (checked 14-12-2026)** or **stock unverified**.

This is the shop-by-shop version of [`BOM.md`](BOM.md), which is the source of truth for choices, specs and the coverage maths. The spreadsheet version is [`order_list.csv`](order_list.csv). Case hardware matches [`case/README.md`](case/README.md). Prices are EUR incl. VAT, excl. shipping. Re-check stock before paying. Only shops that deliver to NL are used. BerryBase: does not ship to NL.

**Plan:** build the **prototype now** with a Pi 5 1 GB and a **Camera Module 3 Wide** (part A), then **upgrade to the HQ Camera + lens later** (part C). Part B is optional extras. Only part A is in the totals.

---

## 0. Stock situation on 14-12-2026 (read first)

| Part | In-stock source used | Not in stock / not verified (not linked) |
|---|---|---|
| Raspberry Pi 5 1 GB (SC2162) | Kiwi €51.41 (qty not shown), **limit 10 per customer** | 2 GB: ⚠ no in-stock source found. |
| **Camera Module 3 Wide** (SC1224), prototype camera | **Kiwi €38.71, 65 in stock** | |
| *(cheaper alt.)* Camera Module 3 standard (SC1223) | DigiKey NL €27.79, 280 in stock | Kiwi €27.82 out of stock (restock expected 29-12-2026) |
| **Camera cable: official Standard-Mini 200 mm** (SC1892, KW-3231) + **fold200 bio case** (see `case/README.md`) | **Kiwi €1.15, 126 in stock** | |
| *(alt.)* 38 mm 22→15-pin stub, for the original `body_wide`/`lid_wide` case | Arducam CB008 3.8 cm: Welectron €1.90, limited stock (+ ≥ €9.90 shipping) | Official SC0004: **⚠ no NL-deliverable in-stock source found (checked 14-12-2026)** (DigiKey NL not stocked, 30 weeks; Kiwi/TinyTronics: nothing under 150 mm; UK shops only). |
| 15 W USB-C PSU (SC1412) | Kiwi €9.06, 250+ | |
| SanDisk High Endurance 128 GB (SDSQQNR-128G-GN6IA) | **bol.com €37.90** (seller dataio.nl, "Op voorraad", shipping included) | Reichelt NL €40.62 sold out; Kiwi has no high-endurance card; MediaMarkt NL €49.40 (marketplace) not used. |
| Passive heatsink (KW-3315) | Kiwi €1.80, 250+ | |
| ruthex M2 / M2.5 / M3 inserts | 3DJake €9.09 per pack (159 / 46 / 171) | |
| PETG 1 kg black | 3DJake (Prusament €30.14 / Polymaker €20.49, "delivery by 22 Dec") | |
| *(extra)* RTC battery, Active Cooler, 27 W PSU | Kiwi €5.43 / €5.43 / €12.09, all 250+ | |
| *(USB storage mode, essential for it)* **SanDisk Ultra Fit 256 GB** low-profile USB stick (SDCZ430-256G-G46) | **bol.com €41.05** (seller dataio.nl, "Op voorraad", shipping included); alt. Samsung FIT Plus 256 GB bol.com €79.90 (sold by bol, "Op voorraad"); bare minimum Ultra Fit 128 GB bol.com €21.99 (sold by bol) | Kiwi: no fit/nano stick (RPi Flash Drive 256 GB €60.49 is full-length). Reichelt NL FIT Plus 256 GB sold out. Conrad NL / TinyTronics not verifiable. |
| *(extra)* SanDisk High Endurance 256 GB (RAW users) | bol.com €76.00 (dataio.nl, "Op voorraad", shipping included) | Reichelt NL €78.24 "beperkte voorraad" + shipping |
| *(upgrade)* **HQ Camera C/CS** (SC1220 = older SC0261, same EAN) | **⚠ no in-stock source found (checked 14-12-2026)** | Kiwi €54.44 "out of stock, unknown date"; TinyTronics €60.00 "availability 2-4 weeks"; Kubii €57.00 out of stock; DigiKey NL 0. **Welectron €51.90: orderable with an 11–13 business-day lead time (not in stock).** |
| *(upgrade)* Edatec 8 mm 10 MP C-mount lens | DigiKey NL €75.19, 66 in stock | |
| *(upgrade)* Kiwi 8–50 mm 3 MP zoom (budget) | Kiwi €46.57, 26 in stock | |
| *(upgrade)* ≥ 8 MP-rated 2.8–12 mm varifocal | ⚠ no in-stock source found | Arducam LN049: Welectron "soon in stock", Botland 6–8 weeks; The Pi Hut £67.20 unverified (UK) |

**What this means:** the prototype (and 5 units of it) can be ordered today. The HQ upgrade can't be ordered from stock yet, so set a Kiwi stock alert for SC1220 or accept Welectron's back-order.

---

## A. Prototype build (order now)

### A1. One-unit prototype order: cheapest on landed cost (parts + shipping to NL)

Everything here is needed for the camera to work, and everything linked is in stock. The shop split is chosen on **total landed cost**, not unit price. Tick `[ ]` → `[x]` when ordered.

**Shipping to NL used here** (checked 14-12-2026; confirm in the cart):

| Shop | Shipping to NL | Free from | Source / confidence |
|---|---|---|---|
| Kiwi (NL) | €4.22 ("from €4.22 within NL") | €149.99 | Kiwi shop info, rechecked 14-12-2026 |
| bol.com (seller dataio.nl) | €0 ("Inclusief verzendkosten, verstuurd door bol") | — | the card listings |
| Welectron (DE) | ≥ €9.90 (UPS Standard ≤ 2 kg, EU) | €200 (DHL) | Welectron "Zahlung und Versand" EU table; not checked in a cart |
| 3DJake (NL) | €6.90 | €54.90 | 3djake.nl banner ("gratis standaardverzending vanaf € 54,90") |
| DigiKey NL | **€18.00** | €50 | DigiKey NL delivery terms (supplier-centre page); unverified in cart |

| ✓ | Shop | Part | Part no. | Qty | € | Link |
|---|---|---|---|---|---|---|
| [ ] | Kiwi | Raspberry Pi 5, 1 GB | SC2162 / KW-3597 | 1 | 51.41 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-5-1gb-20580) |
| [ ] | Kiwi | **Camera Module 3 Wide** (102° × 67°). Print `case/body_wide_fold200_usb_bio.stl` + `case/lid_wide_fold200_usb_bio.stl` | SC1224 / KW-3092 | 1 | 38.71 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-3-wide-11241) (65 in stock) |
| [ ] | Kiwi | Official 15 W USB-C PSU, 5.1 V 3 A, EU, black | SC1412 / KW-2505 | 1 | 9.06 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-4-usb-c-power-supply-black-eu-4270) |
| [ ] | Kiwi | Passive heatsink 17 × 12 × 5 mm with pad | KW-3315 | 1 | 1.80 | [Kiwi](https://www.kiwi-electronics.com/en/heat-sink-for-raspberry-pi-5-cpu-17x12x5mm-19995) |
| [ ] | Kiwi | Camera cable official Standard-Mini **200 mm** (22→15-pin), folded in the `fold200` case | SC1892 / KW-3231 | 1 | 1.15 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-cable-standard-mini-200mm-11588) (126 in stock) |
| | Kiwi | *shipping* (order €102.13 < €149.99) | | | 4.22 | |
| [ ] | bol.com (dataio.nl) | SanDisk High Endurance microSDXC **128 GB** | SDSQQNR-128G-GN6IA | 1 | 37.90 | [bol.com](https://www.bol.com/nl/nl/p/sandisk-high-endurance-geheugenkaart-128gb/9200000109510943/) ("Op voorraad") |
| | bol.com | *shipping* (included) | | | 0.00 | |
| [ ] | 3DJake | ruthex inserts M2 × 4, 70-pack (uses 4) | RUT-GE-M2x04-001 | 1 | 9.09 | [3DJake](https://www.3djake.nl/ruthex/threaded-insert-m2-70-pieces) |
| [ ] | 3DJake | ruthex inserts M2.5 × 5.7, 70-pack (uses 4) | RUT-GE-M25x57-001 | 1 | 9.09 | [3DJake](https://www.3djake.nl/ruthex/threaded-insert-m25-70-pieces) |
| [ ] | 3DJake | ruthex inserts M3 × 5.7, 100-pack (uses **3**) | RUT-GE-M3x57-001 | 1 | 9.09 | [3DJake](https://www.3djake.nl/ruthex/threaded-insert-m3-100-pieces) |
| [ ] | 3DJake | PETG black 1 kg, **Polymaker** (~55–70 g per case) | Polymaker PETG Black | 1 | 20.49 | [3DJake](https://www.3djake.nl/polymaker/petg-black-13?sai=39336) |
| | 3DJake | *shipping* (order €47.76 < €54.90) | | | 6.90 | |
| [ ] | Hardware store (local) | A2 screws: 4 × M2 × 5, 4 × M2.5 × 6, **3 × M3 × 8** ISO 7380 (or an assortment box) | — | 1 box | ~15 | stock unverified, no link |
| [ ] | Hardware store (local) | M5 GoPro thumb screw + nut (M5, not 1/4"-20) | — | 1 (3-pack) | ~10 | stock unverified, no link |
| | | **Prototype total, landed** | | | **≈ 223.91** | parts ≈ 212.79 + shipping 11.12 |

**Why this split is the cheapest landed:**
- **Camera:** the CM3 Wide in the Kiwi order adds €38.71 and no extra shipping. A CM3 standard from DigiKey would cost €27.79 + **€18 shipping = €45.79 landed**: a single-item order where **shipping dominates** (+65 %). So the Wide is €7.08 *cheaper* landed. If you can wait for Kiwi's standard restock (~29-12-2026, €27.82), the standard in the Kiwi order would be €10.89 cheaper.
- **Cable:** the 200 mm Kiwi cable (€1.15) rides in the Kiwi order with no extra shipping. The only NL-deliverable in-stock 38 mm stub (Arducam CB008, Welectron €1.90) would add ≥ €9.90 shipping (~84 % shipping), so it's the alternative, not the default.
- **microSD from bol.com:** €37.90 with shipping included is the cheapest landed high-endurance card. Kiwi sells no high-endurance card (its cheapest 128 GB is €52.02, pre-flashed, not HE).
- **3DJake:** Polymaker + €6.90 shipping = €54.66, **€2.75 less** than Prusament (€57.41) with free shipping. Prusament is the slightly pricier choice if you prefer it.
- **Kiwi's €149.99 free-shipping threshold** isn't reachable with essentials (€102.13). Don't add parts just to save €4.22.
- **Spare cable (suggested, not essential):** add one 200 mm cable (€1.15) to the Kiwi order. No extra shipping; folded FFCs are fragile.
- **No insert iron?** Re-export the case with `*_fix = "selftap"` and skip the three insert packs (−€27.27; 3DJake order then = PETG + €6.90). Use M2 × 6, M2.5 × 6 and M3 × 8 self-tapping screws.

> **Cable decision.** No official 38 mm stub (SC0004) was in stock at any shop that delivers to NL, so the prototype default is the **official 200 mm Standard-Mini cable** (Kiwi KW-3231) folded inside the **fold200 bio** Wide case (`cable = "fold"`, `cable_len = 200`; `case/body_wide_fold200_usb_bio.stl` + `case/lid_wide_fold200_usb_bio.stl`, see `case/README.md`). The original `body_wide`/`lid_wide` case still takes a **38 mm same-side** stub (~25–60 mm fits); the Arducam CB008 (Welectron) is the only NL-deliverable in-stock one found, with unstated contact orientation. Either way: check the contact side on your real Pi 5 and test with `rpicam-hello` before closing the case. **Prototype finding (2026-12-17):** the official 200 mm cable is same-side and delivers the camera connector edge down; the case was redesigned to match (reprint body and lid if printed before 2026-12-17).

### A2. Five units: landed cost

| Shop | Lines | Parts € | Shipping € | Landed € |
|---|---|---|---|---|
| Kiwi | 5 × Pi 5 1 GB (limit 10 ✓), 5 × CM3 Wide (65 in stock), 5 × 200 mm cable (126 in stock), 5 × 15 W PSU, 5 × heatsink | 510.65 | 0 (≥ €149.99) | 510.65 |
| bol.com (dataio.nl) | 5 × SanDisk HE 128 GB ("Op voorraad", qty not shown) | 189.50 | 0 (included) | 189.50 |
| 3DJake | 1 pack each M2/M2.5/M3 inserts (covers 20/20/15), 1 kg Polymaker PETG (5 × ~65 g) | 47.76 | 6.90 | 54.66 |
| Hardware store (local) | 1 screw assortment, 2 thumb-screw 3-packs | ~35 | 0 | ~35 |
| **Total, 5 units** | | **≈ 782.91** | **≈ 6.90** | **≈ €790 (≈ €158 / unit)** |

- With the CM3 standard instead (from DigiKey: €138.95, free shipping ≥ €50), the 5-unit total drops by ≈ €55 to ≈ €735 landed (Kiwi order stays above €149.99). The standard camera uses the classic `body_fold200` / `lid_fold200` case (no USB-A opening). At 5 units DigiKey's shipping no longer dominates, so standard cameras are the cheaper choice for a 5-unit run if you want them.
- With 64 GB cards (bol.com €27.70, dataio.nl, shipping included): −€51 for 5.
- Whether dataio.nl supplies 5 cards in one bol.com order is unverified (no quantity shown); check the cart.
- The Pi 5 1 GB has **no second in-stock source**: order soon or set a stock alert. Pilot first: build one, run it a week (temperature, cable), then order the rest.

---

## B. Optional extras (not in totals)

| ✓ | Part | Part no. | € each | Where (in stock 14-12-2026) | Why / trade-off |
|---|---|---|---|---|---|
| [ ] | **Pi 5 RTC battery** (ML-2020 rechargeable) | SC1163 / KW-3229 | 5.43 | [Kiwi](https://www.kiwi-electronics.com/en/rtc-battery-for-raspberry-pi-5-11586) | Keeps the time through power cuts. Without it, timestamps are wrong after a power cut until the web UI is opened from a phone. Enable charging with `sudo bash install.sh --rtc`. |
| [ ] | Official Active Cooler | SC1148 / KW-3228 | 5.43 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-active-cooler-11585) | Replaces the heatsink if the pilot throttles. Case: `cooling = "active"`. |
| [ ] | Official 27 W USB-C PSU, EU, white | SC1407 / KW-3224 | 12.09 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-27w-usb-c-power-supply-white-eu-11581) | Only for power-hungry USB devices (SSD). Not needed for a USB stick. |
| [ ] | **USB storage mode (essential for it):** SanDisk Ultra Fit 256 GB low-profile USB stick, add to the **bol.com** order | SDCZ430-256G-G46 | 41.05 | [bol.com](https://www.bol.com/nl/nl/p/sandisk-ultra-fit-256gb-usb-3-1-gen-1-usb-stick/9200000088369538/) (dataio.nl, "Op voorraad", shipping included) | For 3-week runs with RAW on every photo (~83–94 GB per run). Alt.: [Samsung FIT Plus 256 GB](https://www.bol.com/nl/nl/p/samsung-fit-plus-usb-stick-256-gb-usb-3-2-gen-2-zwart-muf-256ab-apc/9300000001643241/) €79.90 (sold by bol). Bare minimum: [Ultra Fit 128 GB](https://www.bol.com/nl/nl/p/sandisk-ultra-fit-128-gb-compacte-mini-usb-stick-usb-3-1-a-zwart/9200000088039846/) €21.99 (sold by bol; ~70–75 % full after one RAW run). Needs the case variant with `usb_a_cutout = true` (logo on the side, `branding_face = "side"`). See BOM.md section 1c. |
| [ ] | microSD **256 GB** High Endurance (RAW/DNG users) | SDSQQNR-256G-GN6IA | 76.00 | [bol.com](https://www.bol.com/nl/nl/p/sandisk-microsdhc-256gb-he-w-adapter-flashgeheugen-microsdxc-klasse-10-uhs-i/9200000108943793/) (dataio.nl, "Op voorraad", shipping included) | RAW every shot ≈ 3.3–4.3 GB/day: ~53–69 days (vs ~26–34 on 128 GB). RAW every 6th shot: ~174–252 days. BOM section 6. |
| [ ] | Lens window Ø15 × 1 mm acrylic/glass + clear silicone | generic | ~1–5 | stock unverified | Spray/dust protection. |
| [ ] | Silica gel 1–5 g | generic | ~0.20 | stock unverified | Humid sites. |
| [ ] | ColorChecker Classic Mini (shared per lab) | CCC-MINI | ~60–84 | stock unverified | Colour consistency across days/units. |
| [ ] | GoPro-style clamp/arm, or 1/4"-20 adapter on a boom | generic / GoPro ACMPM-001 | site-dependent | stock unverified | To hold the case above the tray. Prefer rigid mounts. |
| [ ] | **Spare** 200 mm cable | SC1892 / KW-3231 | 1.15 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-cable-standard-mini-200mm-11588) | Fragile FFC, worn by folding; no extra shipping in the Kiwi order. |
| [ ] | **Spare** 128 GB card | SDSQQNR-128G | 37.90 | [bol.com](https://www.bol.com/nl/nl/p/sandisk-high-endurance-geheugenkaart-128gb/9200000109510943/) | Swap on site. |
| [ ] | **Spare** PSU | SC1412 | 9.06 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-4-usb-c-power-supply-black-eu-4270) | A dead PSU stops an experiment. |

No hardware is needed for **multi-frame averaging** (`camera.averaging.frames`): it's a software setting that cuts noise by about √N.

---

## C. Upgrade path: HQ Camera + zoom lens (later), not in totals

For a seedling tray (~50–60 × 30–40 cm) imaged top-down from ~1 m (BOM section 4).
- **Prototype (CM3 Wide):** at 1 m ~247 × 132 cm, only ~1.9 px/mm. At ~30 cm: ~74 × 40 cm, ~6.2 px/mm (with barrel distortion and an oblique view of the edges), which is free and matches the HQ at 1 m. Try that first. (The CM3 standard gives ~3.5 px/mm at 1 m, ~6 at 55–60 cm.)
- **HQ + 8 mm 10 MP lens at ~0.9–1.0 m:** ~71–79 × 53–59 cm, ~5.2–5.7 px/mm.

**What to buy at upgrade time (per unit):**

| ✓ | Part | Part no. | € | Where (stock 14-12-2026) | Notes |
|---|---|---|---|---|---|
| [ ] | Raspberry Pi HQ Camera, C/CS mount (no lens) | SC1220 (= SC0261) / Kiwi KW-2906 | 54.44 (Kiwi) / 51.90 (Welectron back-order) | **⚠ no in-stock source found (checked 14-12-2026).** Welectron RP3-102610: orderable, 11–13 business-day lead time (not in stock), no link. | Includes C→CS adapter and 1/4"-20 thread. Its 200 mm 15-pin cable doesn't fit the Pi 5. |
| [ ] | **Recommended lens:** Edatec 8 mm C-mount, **10 MP**, 2/3" | ED-LENS-C-300800-10 | 75.19 | [DigiKey NL](https://www.digikey.nl/nl/products/detail/edatec/ED-LENS-C-300800-10/28174693) (66 in stock) | Fixed focal; frame by height (0.9–1.0 m). No ≥ 8 MP varifocal was in stock in the EU. |
| [ ] | *Budget lens:* 8–50 mm zoom C-mount, **3 MP**, set ~9 mm | KW-1411 | 46.57 | [Kiwi](https://www.kiwi-electronics.com/en/8-50mm-3mp-lens-for-rpi-hq-camera-with-c-mount-10142) (26 in stock) | Frames the tray at exactly 1 m, but the 3 MP rating limits the real gain. |
| [ ] | *(alt., camera at ~1.6–1.7 m)* Official 16 mm C-mount, 10 MP | — | 58.07 | [Kiwi](https://www.kiwi-electronics.com/en/16mm-10mp-lens-for-rpi-hq-camera-c-mount-9987) | Too narrow at 1 m. |
| [ ] | Camera cable 22→15-pin, **38 mm** stub (the prototype's 200 mm cable doesn't suit the draft HQ case) | Arducam CB008 (official SC0004: ⚠ no NL-deliverable in-stock source found) | 1.90 | [Welectron](https://www.welectron.com/Arducam-CB008-for-Raspberry-Pi-Zero-Camera-Cable) (limited stock) | The draft HQ case uses 38 mm. Bundle with a Welectron HQ Camera order to share shipping. **Confirm against `case/hq/README.md`.** |
| [ ] | HQ board fixings: 4 × M2.5 × 16 pan-head + 4 × M2.5 nuts (+ threadlocker), or M2.5 inserts + M2.5 × 6 | — | ~0.60 | stock unverified | Board holes Ø2.5 mm on 30 × 30 mm. From `hardware/case/hq/README.md`. Also check your PSU's USB-C plug boot is ≥ 14 mm long (official 27 W fits). |
| [ ] | Print the HQ case variant (body + lid) | `case/hq/` | ~2–3 PETG | your spool | 3 × M3 lid screws (one horizontal) and the existing M3 inserts per the draft. **Confirm against `case/hq/README.md`.** |

**Reused:** Pi 5, PSU, microSD, heatsink/cooler, RTC battery, M2.5/M3 screws and inserts, M5 thumb screw and mount (the 200 mm cable becomes a spare). **Retired:** the CM3 Wide (keep as spare or close-up camera) and the Wide case print.

**Upgrade cost per unit:** ≈ **+€135** with the Edatec 8 mm (54.44 + 75.19 + ~3 + 1.90 cable), ≈ +€106 with the budget zoom, ≈ +€117 with the 16 mm. For 5 units: ≈ +€673 / +€530 / +€587.

**Shipping at upgrade time (landed cost):**
- The Edatec lens alone at DigiKey NL is above the €50 threshold, so it ships free (otherwise €18; check in the cart).
- The budget zoom at Kiwi pays €4.22, or ships free in a Kiwi order of €150 or more, e.g. together with an HQ Camera once Kiwi restocks (54.44 + 46.57 = €101, so still below €150).
- Welectron ships to NL from ≥ €9.90 (UPS ≤ 2 kg, EU table; free from €200 with DHL); not checked in a cart. Put the 38 mm stub in the same order as a Welectron HQ Camera.
- Don't order a single 38 mm cable from Welectron (€1.90 + ≥ €9.90 shipping).

---

## D. Tools checklist

| ✓ | Tool | Notes |
|---|---|---|
| [ ] | 3D printer for PETG | 0.2 mm layers, 3–4 perimeters, no supports |
| [ ] | Soldering iron + insert tips M2/M2.5/M3 | ~230 °C in PETG. The insert tip set is not linked (unverified). |
| [ ] | PH0/PH1 driver, 2.0 mm hex key | |
| [ ] | microSD reader, Raspberry Pi Imager | Test cards with H2testw/f3 first |
| [ ] | Hobby knife, calipers | |
| [ ] | Phone with Wi-Fi | |

---

## E. On-arrival checks

- [ ] **Pi 5 1 GB**: `cat /proc/device-tree/model` shows *Raspberry Pi 5*; `free -h` shows ~1 GB.
- [ ] **PSU**: label 5.1 V ⎓ 3 A, USB-C, EU. The plug enters the case's USB-C cutout fully (overmould 12 × 8.25 mm vs cutout 13.5 × 8.5 mm). `vcgencmd get_throttled` reads `0x0`.
- [ ] **Camera**: `rpicam-hello --list-cameras` shows **`imx708_wide`** for the prototype's CM3 Wide (`imx708` = standard, `imx708_noir` = NoIR = wrong variant). HQ shows `imx477`. The Wide box includes 15 cm cables: don't use them in the case.
- [ ] **Camera cable** (200 mm default, or 38 mm stub): 22-pin narrow end + 15-pin wide end. **Check the contact side** at the Pi 5 and at the camera against `case/README.md` (fold200 instructions). Test with `rpicam-hello` before closing the case.
- [ ] **microSD**: full capacity test (H2testw / f3) before flashing; label it with the unit ID.
- [ ] **Case**: inserts flush; lid fits; GoPro fingers fit your clamp; filament is opaque.
- [ ] *(RTC battery)* ML-2020 rechargeable (not a CR2032). After `install.sh --rtc` and a reboot: `cat /sys/class/rtc/rtc0/charging_voltage` shows `3000000`. Power-cut test: unplug 5 min, boot offline, time still right.

---

### Unverified items (summary)

- Camera cable: the official 200 mm cable is confirmed same-side (2026-12-17) and the case now mounts the camera connector edge down to match it; camera detection seated that way and the fold in the redesigned cage are still untested on a real Pi 5 (`case/README.md`); the 38 mm stub alternative (Arducam CB008) has unstated contact orientation and no published Pi 5 test.
- bol.com marketplace offers (dataio.nl) change often; quantity for 5 cards not shown. Welectron shipping to NL not checked in a cart.
- HQ Camera stock (none in stock in the EU), HQ case details (`case/hq/README.md` not written yet; draft `.scad` values quoted), real lens sharpness (zoom rated 3 MP; LN049 unrated), and whether the Edatec barrel fits the HQ case.
- RAW/averaging config key names and DNG size: from the software changes being added at the time of writing.
- Generic hardware (screws, thumb screws, window, silica gel, mounts), colour card stock, DigiKey shipping, UK shop stock.
- Passive-cooling thermals in this case, and power draw: measure in the pilot.
