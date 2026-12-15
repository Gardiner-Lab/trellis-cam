# Grey / white reference patch (advanced)

Most users don't need this. Start with the table, and read on only if you need **option 4**.

## Which option do I need?

| Option | What is in the frame | Effort | Use it when |
|---|---|---|---|
| **1. Lock at setup (default)** | Nothing | One tap: **Set colour & lock** | Fixed lights, and you compare plants *within* one experiment. Colours are consistent but not "true". |
| **2. Quick card at setup** | A grey card or the PTFE tab, held in view for that one shot, then removed | +30 s; a card (optional purchase, or €3 of PTFE tape) | You want a true neutral at the start, or several cameras to match. `refpatch.find_reference` finds the card near the image centre without markers. |
| **3. Daily** | Nothing (or the card) | None after setup (`white_balance: daily`) | The light changes slowly: daylight in a greenhouse, lamp ageing, a new photoperiod. |
| **4. Permanent reference (this guide)** | A spectrally flat card in a printed holder, in **every** photo | Print the holder, place it, keep it clean | You **measure colour** under **mixed or changing light** (daylight plus LEDs, dimming, red/blue ratio changes), or you want per-frame correction later from RAW. `white_balance: reference`. |

Everything below, and everything you could buy for it, is **optional**. The base build doesn't change.

**My recommendation:**
- **Option 4:** buy a roll of **white PTFE thread-seal tape (€2.55–2.99)**, wrap the printed tab, and put it in the `ptfe_tab` holder on the **stand** at canopy height. Lower the exposure a little for it (section 3).
- **A true 18 % grey:** if you want one and the money is fine, the only small card in stock today that claims spectral neutrality is the **Calibrite ColorChecker Gray Balance Mini** (€60.88). It fits the `mini109` holder.

Files here:

| File | What |
|---|---|
| `README.md` | This guide |
| [`markers.svg`](markers.svg) / [`markers.pdf`](markers.pdf) | A4 sticker sheet: ArUco markers for the holders, a 100 mm ruler, and the "do not use printed grey" placeholder. Print at **100 %**. |
| `markers.html`, `make_markers.py` | Source / generator (`python make_markers.py --pdf` re-renders the PDF with headless Edge) |
| [`../../../hardware/grey_card_holder/`](../../../hardware/grey_card_holder/README.md) | The 3D-printed holder (`holder.scad`, STLs, print notes) |
| `device/trellis_cam/refpatch.py` | Detection and measurement on the camera |

---

## 1. What makes a good reference

1. **Spectrally flat.** Reflectance must be (nearly) the same at every wavelength from 400 to 700 nm. Only then is a patch "neutral" under **any** light, including narrow-band LEDs.
   - **Printed grey is NOT neutral.** Inkjet ink and laser toner make grey from cyan, magenta, yellow (and black) dyes or pigments. Each has bumps in its reflectance spectrum. Under daylight the bumps average out, so the print *looks* grey. That's metamerism.
   - A red/blue grow light only samples the spectrum at two narrow bands (~450 nm and ~660 nm). So a "grey" print can reflect 10–30 % more red than blue there **(order of magnitude, unverified for your printer)**. White balance computed from it is then wrong by that much.
   - The sticker sheet therefore has a labelled **placeholder** box: it's for testing the holder and the detector only.
2. **Matte (Lambertian).** A diffuse surface looks equally bright from every angle. A glossy one throws a specular highlight (the lamp's reflection) into the lens at one angle. `refpatch` detects glare and rejects those pixels, but it's better to avoid it.
3. **Stable.** It must not fade, yellow, warp, or soak up water and dirt over a 3-week run at high humidity.
4. **The right brightness** for the camera's exposure: see section 3.

## 2. Options (all optional)

| Reference | Spectrally flat? | Brightness | Notes |
|---|---|---|---|
| **Commercial 18 % grey card** (Calibrite ColorChecker Gray Balance / Gray Balance Mini, older X-Rite ColorChecker Grey/White Balance cards) | **Yes**, made and specified for it | Ideal (section 3) | Best grey. Expensive for its size. |
| **Calibrite ColorChecker Classic Mini** (already the optional colour card in `hardware/BOM.md`) | Its 6 neutral patches, yes | Patches from white to black | A full colour chart. Its neutral patches are small (each needs ≥ 20 × 20 px), so the 18 % card is the better WB reference. |
| **PTFE (Teflon) thread-seal tape**, white, wrapped 8+ layers round a printed tab | **Yes**: PTFE has no absorption in the visible, and it is the material in Spectralon-type white standards | **White, ~90 %+**: can clip (section 3) | **~€3.** Near-Lambertian and water-repellent. Replace it when dirty: it's cheap. |
| PTFE / Spectralon tile (lab white standard) | Yes, certified | White, clips | Very expensive. `tile50` holder for 50 × 50 tiles. |
| Cheap "digital grey card" sets (3-in-1 white/grey/black, plastic) | **Unknown**: no spectral claim | Grey ~18 % (unverified) | Fine for option 2 under white light. Before trusting one under red/blue light, check it against PTFE tape (section 7). |
| Paper, printed grey, painted grey, grey PETG | **No** | – | Don't use. |

## 3. Brightness: 18 % grey, light-mid grey or white?

The exposure logic in `autoadjust.py` sets the scale:

- The `bounded` exposure mode steers the frame's mean luma to **110 / 255** (sRGB) and darkens when more than **1 %** of pixels clip (`max_clipped_high_pct`).
- A pixel counts as clipped at **≥ 250** (`CLIP_LEVEL`).
- A patch reading is only valid below **245** (`PATCH_MAX_LEVEL`) and above **20** (`PATCH_MIN_LEVEL`).

**How bright each reference ends up.** Mean luma 110 is 0.155 in linear light. A top-down tray (soil 5–10 %, seedlings 5–15 %, black tray 3–5 %) averages roughly **8 % reflectance** (estimate). So at the target exposure, 1 % reflectance gives about 0.019 linear:

| Reference | Reflectance | Linear | sRGB level | Headroom to clipping |
|---|---|---|---|---|
| 18 % grey card | 0.18 | 0.35 | **~160** (a light-mid tone in the image) | **~1.5 EV** |
| 40 % grey | 0.40 | 0.78 | ~228 | ~0.3 EV |
| 50 % grey | 0.50 | 0.97 | ~250 | **0 (clips)** |
| White card / PTFE | 0.90–0.98 | 1.7–1.9 | clipped | **−0.8 to −0.9 EV** |

**Choose the 18 % card.**
- **It sits at a light-mid level in the image** (~160/255), with about 1.5 stops of headroom.
- **Headroom matters.** In the RAW, one colour channel is much stronger than the others under red/blue light, and a bright day can add light. The headroom absorbs both.
- **A 40–60 % grey** would look nicer on screen but leaves almost no headroom.
- **White clips** at the normal exposure. Every clipped channel makes white balance impossible.

**Using white (PTFE) anyway.** It's cheap and spectrally flat, so it's worth the extra care:
- **Give it about 1 EV of headroom.**
  - Use a lower exposure target (`bounded_exposure.target` ≈ 70–80). This costs about 1 stop of shadow noise. Since RAW is saved on every photo, the shadows can be lifted afterwards.
  - Or tilt the tab away from the main lamp. 45° gives only −0.5 EV, so tilting alone isn't enough.
  - Or shade it with an **opaque black** hood, so it sees the lamps only indirectly. Don't shade it with leaves: light through leaves is green.
- **`refpatch` handles white for you.**
  - It drops clipped pixels and reports `headroom_ev`.
  - A channel clipped in more than half the patch goes in `clipped_channels`. The gains that depend on it come back as `None`, and the reading is **not usable**.
- **It suits a one-tap setup shot (option 2)**, where the exposure can be lowered for that one frame.

## 4. Size in the image

**Requirement.** The robust inner region (the window inset 12 % on each side) should be at least **40 × 40 px on the 1280-px live-view frame**, where `refpatch` runs. Lens distortion and a corner position shrink it, so I add 25 % for the Wide's corners.

| Setup | Frame (approx.) | mm / px, live view 1280 | mm / px, full res | 40 px on live view = | `card85` inner region (62 × 40 mm) | 30 mm marker |
|---|---|---|---|---|---|---|
| CM3 **Wide** at 30 cm | 74 × 40 cm | 0.58 | 0.16 (4608 px) | 23 mm (29 mm in a corner) | 107 × 69 px | 52 px (8.6 px/module) |
| CM3 **Wide** at 40 cm | 99 × 53 cm | 0.77 | 0.21 | 31 mm (**39 mm** in a corner) | 80 × 52 px | 39 px (6.5 px/module) |
| **HQ** + 8 mm lens at 1 m | 79 × 59 cm | 0.62 | 0.19 (4056 px) | 25 mm | 100 × 65 px | 48 px (8 px/module) |

**Higher mounts (1–2 m).** Per photo the Pi measures on the half-size copy (2304 px wide for the CM3), where the 30 mm markers are found down to ~21 px (~3.5 px per module).
- **CM3 Wide:** markers OK up to ~1.15 m. At 1.5–2 m, draw the reference area by hand.
- **Card size with the CM3 Wide:** `card85` up to ~1.5 m, `mini109` to ~1.7 m, `card4x6` at 2 m.
- **HQ with a matched lens** (8 / 12 / 16 mm at ~1 / 1.5 / 2 m): `card85` and the markers are fine.
- The setup wizard suggests the right card for the height entered. See [MOUNTING_DISTANCE.md](../../research/MOUNTING_DISTANCE.md).

**So:**
- **Card size.** The visible window should be **≥ 50 mm on its short side**. The `card85` (82 × 53 mm window), `ptfe_tab` and `mini109` (105 × 61 mm) holders pass everywhere. The `tile50` (46 × 48 mm window) is marginal for the Wide at 40 cm in a corner.
- **Marker size.** **30 mm** markers (6 modules of 5 mm) give ≥ 6.5 px per module in the worst case. That works for both setups, and the detector runs on the live-view frame.
- **For full-resolution measurements** (`find_reference(lores, full_res=main)`), the patch has 3–4× more pixels in each direction.

## 5. Placement

- **At canopy height.** Irradiance falls with distance from the lamps, and the light under a canopy is greener. Put the patch where the leaves are, and raise it as they grow: use the **stand** variant and slide it up weekly.
  - At the start, the **clip** (on the tray rim) or the **stake** (in a spare cell) is enough.
- **In a corner of the frame, outside the tray if possible.** With the Wide at 30–40 cm there's ~6–12 cm of frame beyond each long side of a 54 × 28 cm tray. The clip variant cantilevers the plate **outwards**.
- **Keep it clear of leaves and shadows.**
  - Seedlings soon lean over the tray edge: check weekly.
  - Partial cover by a leaf is detected (`occluded`) and the leaf pixels are dropped.
  - Above 35 % cover, or if the whole window is covered, the reading is rejected. With markers, it is also rejected when the patch colour is far from the marker paper (`paper_mismatch`).
- **Avoid glare.** With a lamp straight above, a level card mirrors the lamp towards an overhead camera. The holder tilts the card **5°** by default (also for drainage).
  - If `refpatch` flags `glare`, rebuild the mount with `tilt = 12–15`. The specular reflection moves by twice the tilt.
  - Matte cards and PTFE have only a weak specular lobe.
- **Light it like the plants.** Same lamps, no extra shading, not near a wall or a white pot that reflects onto it.
- **Fix it.** It must not move during an experiment. With markers it may move, but its *lighting* must stay the same.

## 6. Cleaning and replacing (humid grow room)

| What | When | How |
|---|---|---|
| Wipe the card | Weekly, and after watering or misting | Dry, then a lightly damp microfibre cloth with distilled water. No solvents or alcohol: they attack coatings. Don't touch the face with your fingers (skin oil). |
| Soil splash, algae, mineral spots | When `refpatch` flags `occluded` or `nonuniform`, or you see them | Wipe. If it doesn't come clean, replace the card (or re-wrap the PTFE tab). |
| PTFE tab | **Re-wrap at the start of every experiment**, and whenever it's dirty or yellowed | Unwrap, wrap 8+ fresh layers (hardware README). It costs cents. |
| Grey card fading | Check monthly | Keep a second card in the dark as a "master". Photograph both side by side under the same light. If R/G or B/G differ by more than ~2 %, or the card is visibly lighter, replace it. Blue-rich LEDs fade pigments faster **(unverified rate)**. |
| Warping | – | Paper-based cards warp at high RH. Prefer plastic, or a card in a sealed sleeve. The holder's lips keep a stiff card flat, but not a soggy one. |

## 7. Red/blue ("blurple") grow lights and mixed light

- **Under red/blue LEDs, "neutral" means equal R, G and B after the gains.**
  - The green channel gets very little light, so the green gain is large and noisy.
  - Plant colours **cannot** be reproduced "truly": the scene contains almost no green light to reflect.
- **The reference is still useful for consistency.** It tracks lamp drift, dimming, and red/blue ratio changes between frames and between cameras. The same plant then gives the same numbers on day 1 and day 21.
- **For true colour you need white light.** Take colour-measurement photos under a white phase or white LEDs (for example, a short white "photo light" before the capture), or work from the RAW with a measured lamp spectrum.
- **Mixed light** (daylight on one side, LEDs on the other) has no single correct white balance. `refpatch` flags `mixed_light` when the colour varies across the patch, and rejects the reading when it varies strongly.
- **Checking a cheap grey card.**
  1. Under the grow light, photograph it next to the PTFE tab.
  2. Compare their R/G and B/G from `measure_patch`.
  3. If they differ by more than ~2 %, the card isn't neutral under that light: use the PTFE.

## 8. Shopping list (optional, not in the BOM totals)

I checked each item on its live shop page on **14-12-2026**. All shops deliver to NL.

| Item | Price | Where | Stock (14-12-2026) | Holder | Notes |
|---|---|---|---|---|---|
| **PTFE thread-seal tape, Griffon 12 mm × 12 m** (white) | **€2.55** | [Hornbach NL](https://www.hornbach.nl/p/griffon-ptfe-tape-12x0-1-mm-lengte-12-m/5229129/) | "Op werkdagen voor 16.00 uur besteld, morgen in huis"; also in stores | `ptfe_tab` | **What I'd buy.** Any plain white PTFE tape from a DIY store works (not the yellow gas or pink tapes). Delivery cost isn't shown; store pickup is free. |
| Same tape, 12 m × 12 mm × 0.076 mm | €2.99 | [Gamma](https://www.gamma.nl/assortiment/griffon-ptfe-tape-voor-waterleidingen-12-meter/p/B237001) | Delivered Wed 16 Dec | `ptfe_tab` | Shipping €4.95 (free over €50). |
| **Calibrite ColorChecker Gray Balance Mini**, 18 % grey, 63.5 × 109 mm, "spectrally neutral" | **€60.88** | [Cameranu](https://www.cameranu.nl/p3245419/calibrite-colorchecker-gray-balance-mini) | Delivered tomorrow, **only 1 left** | `mini109` | **The 18 % card to buy.** Measure its thickness and set it in `holder.scad` (default 2.0 mm). |
| Kamera Express DGC-1 digital grey card, 3-in-1 white/grey/black, 85 × 55 mm | €11.99 | [Kamera Express](https://www.kamera-express.nl/products/kamera-express-dgc-1-digitale-grijskaart) | "Op voorraad", next working day | `card85` | Budget. **No spectral-neutrality claim**: check it against PTFE (section 7). Shipping under €100 isn't shown. |
| Calibrite ColorChecker Classic Mini (24 patches) | €67 | [Kamera Express](https://www.kamera-express.nl/products/calibrite-colorchecker-classic-mini) | In stock, next working day | (`mini109` fits its size; check the thickness) | Already the optional colour chart in `hardware/BOM.md`. |

Not in stock on 14-12-2026, so not linked:
- Calibrite ColorChecker White Balance: Kamera Express "Op bestelling", Cameranu "Later leverbaar".
- Gray Balance Mini at Kamera Express (made to order).
- Calibrite 3-step grey scale: on order or later.
- Caruba DGC-1 at Cameranu (5–7 working days).

Also in stock, but I don't recommend them:
- Calibrite Gray Balance full size (€109, about 8.5 × 11 in, too large for the holder).
- Caruba DGC-2 (€16.95, 10 × 13 cm) and the Falcon Eyes grey/white card set (€18.95). Neither claims spectral neutrality.

**Fasteners** for the holder are M3, from the project's existing stock (listed in the hardware README).

## 9. How it works on the camera

`device/trellis_cam/refpatch.py`:

**Finding the patch.**
1. **Markers.** OpenCV ArUco finds the holder's markers. The marker ID encodes the insert type, and the plate geometry is in `refpatch.LAYOUTS`.
2. **User-drawn ROI.** Otherwise, the largest uniform region inside the user-drawn ROI.
3. **Image centre.** Otherwise, the largest uniform, bright, non-green region near the image centre: a card held in view for the one-tap setup.

**OpenCV is optional on the Pi** (`sudo apt install python3-opencv`; Bookworm ships 4.6, and both the old and new ArUco APIs are supported). Without it, options 2 and 4 work through the ROI and centre modes.

**Measuring.** Trimmed mean in linear light over clean pixels. It reports clipping (per channel), glare, shadow, occlusion, uniformity, mixed light, noise and headroom, plus a `quality` of good / marginal / bad. `neutral_gains()` gives the R/B gains.

**Speed** on the 1280 × 720 live-view frame, measured on the development PC under load (the Pi 5 is **unverified**):
- Markers, full-frame search: ~30–70 ms.
- Markers with the previous ROI as a hint: ~20 ms.
- ROI search (numpy): ~15 ms.
- Centre search for the held card (numpy, once per setup): ~50 ms.

To stay under 50 ms per frame on the Pi, pass the last result's `roi` as `hint_roi`.
