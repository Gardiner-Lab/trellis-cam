# Mounting distance: 0.35–2 m, CM3 Wide (prototype) or HQ Camera (production)

The camera can hang anywhere from **0.35 m to 2 m** above the tray. The prototype uses the **Camera Module 3 Wide**, and production will use the **HQ Camera with a lens chosen for the height**. This page covers:

- what each camera and lens sees at each height;
- how many pixels a seedling gets;
- which camera and lens to use for each height range;
- what the software does differently when the camera is high up.

Numbers are for the full-resolution photo. "D" is the distance from the front of the lens to the soil. All of this is optional: the base build (CM3 Wide at 30–40 cm) does not change.

**Short answer**

- **0.35–0.5 m:** the CM3 Wide as built. A 1 cm seedling is 37–53 px across.
- **Above ~0.5 m the Wide runs short of pixels.**
  - At 1 m a 1 cm seedling is **19 px** across; at 2 m it is **9 px**.
  - SAM finds and outlines plants reliably from about **40 px** across. With the Wide that means plants of **≥ 2 cm at 1 m, ≥ 3.2 cm at 1.5 m and ≥ 4.3 cm at 2 m**.
  - The software and calibration still work with the Wide at 2 m (tested at those pixel sizes; see §5).
- **For 1–2 m, use the HQ Camera with a 10 MP lens matched to the height:**
  - **8 mm** for 0.75–1.15 m;
  - **12 mm** for 1.1–1.7 m;
  - **16 mm** for 1.45–2 m.
  - With the right lens the tray fills half to two-thirds of the frame width, and a 1 cm seedling gets **≥ 42 px** (lens-limited) at the bottom of each range.
  - The one in-stock zoom (8–50 mm) is rated 3 MP, so it gives only about **25 px** per 1 cm seedling at any height.

## 1. Cameras, lenses and the maths

| Camera / lens | Sensor | Field of view | Lens rating | Notes |
|---|---|---|---|---|
| **CM3 Wide** (IMX708) | 4608 × 2592, 1.4 µm | **102° × 67°** (official, includes barrel distortion) | matched | Autofocus 5 cm to ∞, f/2.2 fixed |
| CM3 standard | 4608 × 2592, 1.4 µm | 66° × 41° | matched | Autofocus 10 cm to ∞, f/1.8 fixed |
| **HQ** (IMX477) + C/CS lens | 4056 × 3040, 1.55 µm, 6.287 × 4.712 mm (7.9 mm diagonal) | 6.287 / f × D wide | as stated | Manual focus and aperture |

- **Ground view.** CM3: 2·D·tan(FoV/2). HQ: sensor size / focal length × D.
- **mm per pixel** is the ground width divided by the pixel count across.
- **Lens limit.** A lens rated below the sensor's 12.3 MP blurs detail over more than one pixel. As an estimate, mm/px is multiplied by √(12.3 / lens MP), with a minimum factor of 1:
  - ×2.0 for a 3 MP lens (official 6 mm, Kiwi 8–50 mm zoom);
  - ×1.1 for 10 MP (Edatec 8 / 12 mm, official 16 mm).
  - This is an estimate (**verify on hardware**, §7).
- **Seedling pixels** = seedling size / lens-limited mm/px.
- **Tray:** a standard seedling tray of about **53 × 27 cm**.
- **Depth of field.** The test case is a **15 cm tall plant**: soil at D, leaves at D − 15 cm, focus set between them.
  - "Sharp" means a blur circle of at most 2 px at both ends.
  - The CM3 aperture is fixed. The HQ is assumed at **f/4** (f/5.6 for 25 mm).
- **CM3 autofocus.** Focus is fine from close up to infinity; at 2 m the lens position is about 0.5 dioptre.
  - The wizard runs autofocus once and locks it.
  - The Wide's hyperfocal distance is ~1.2 m: focused there, everything from ~0.6 m to ∞ is sharp.
  - Make sure the **tray is in the centre** of the picture when you run autofocus. The autofocus measures the middle of the frame, and from 2 m the tray covers only ~11 % of the frame width.

## 2. Tables per camera and lens

**"Tray width / area"** is how much of the frame's width and area the 53 × 27 cm tray covers. The rows marked * (3 m) are outside the supported range and shown for reference only.

#### CM3 Wide (prototype)

| D | Ground view (cm) | Tray fits? | Tray width / area of frame | mm/px | px across 1 cm | px across 2 cm | 15 cm plant sharp? (blur) |
|---|---|---|---|---|---|---|---|
| 0.35 m | 86 × 46 | yes | 61 % / 36 % | 0.188 | **53** | 107 | marginal (2.7 px) |
| 0.5 m | 123 × 66 | yes | 43 % / 18 % | 0.268 | 37 | 75 | yes (1.1 px) |
| 1 m | 247 × 132 | yes | 21 % / 4 % | 0.536 | **19** | 37 | yes |
| 1.5 m | 370 × 199 | yes | 14 % / 2 % | 0.804 | **12** | 25 | yes |
| 2 m | 494 × 265 | yes | 11 % / 1.1 % | 1.072 | **9** | 19 | yes |
| 3 m * | 741 × 397 | yes | 7 % / 0.5 % | 1.608 | 6 | 12 | yes |

#### CM3 standard

| D | Ground view (cm) | Tray fits? | Tray width / area | mm/px | 1 cm | 2 cm | 15 cm sharp? |
|---|---|---|---|---|---|---|---|
| 0.35 m | 45 × 26 | **no** | – | 0.099 | 101 | 203 | no (9.7 px) |
| 0.5 m | 65 × 37 | yes | 82 % / 59 % | 0.141 | 71 | 142 | marginal (3.9 px) |
| 1 m | 130 × 75 | yes | 41 % / 15 % | 0.282 | 35 | 71 | yes |
| 1.5 m | 195 × 112 | yes | 27 % / 7 % | 0.423 | 24 | 47 | yes |
| 2 m | 260 × 150 | yes | 20 % / 4 % | 0.564 | 18 | 35 | yes |

#### HQ + 6 mm (official, 3 MP): too wide and too soft for this job

| D | Ground view (cm) | Tray fits? | Tray width / area | mm/px geometric / lens-limited | 1 cm | 2 cm | 15 cm sharp? |
|---|---|---|---|---|---|---|---|
| 0.5 m | 52 × 39 | **no** | – | 0.129 / 0.262 | 38 | 76 | marginal |
| 1 m | 105 × 79 | yes | 51 % / 17 % | 0.258 / 0.524 | 19 | 38 | yes |
| 1.5 m | 157 × 118 | yes | 34 % / 8 % | 0.388 / 0.786 | 13 | 25 | yes |
| 2 m | 210 × 157 | yes | 25 % / 4 % | 0.517 / 1.047 | 10 | 19 | yes |

#### HQ + 8 mm (Edatec ED-LENS-C-300800-10, 10 MP; already in the BOM)

| D | Ground view (cm) | Tray fits? | Tray width / area | mm/px geometric / lens-limited | 1 cm | 2 cm | 15 cm sharp? (f/4) |
|---|---|---|---|---|---|---|---|
| 0.5 m | 39 × 29 | **no** | – | 0.097 / 0.108 | 93 | 186 | no (4.5 px) |
| 1 m | 79 × 59 | yes | 67 % / 31 % | 0.194 / 0.215 | **46** | 93 | yes (0.9 px) |
| 1.5 m | 118 × 88 | yes | 45 % / 14 % | 0.291 / 0.323 | 31 | 62 | yes |
| 2 m | 157 × 118 | yes | 34 % / 8 % | 0.388 / 0.430 | 23 | 46 | yes |

#### HQ + 12 mm (Edatec ED-LENS-C-301200-10, 10 MP)

| D | Ground view (cm) | Tray fits? | Tray width / area | mm/px geometric / lens-limited | 1 cm | 2 cm | 15 cm sharp? (f/4) |
|---|---|---|---|---|---|---|---|
| 1 m | 52 × 39 | **no** (52 < 53 cm) | – | 0.129 / 0.143 | 70 | 139 | marginal (2.1 px) |
| 1.5 m | 79 × 59 | yes | 67 % / 31 % | 0.194 / 0.215 | **46** | 93 | yes (0.9 px) |
| 2 m | 105 × 79 | yes | 51 % / 17 % | 0.258 / 0.287 | 35 | 70 | yes (0.5 px) |

#### HQ + 16 mm (official SC0123, 10 MP)

| D | Ground view (cm) | Tray fits? | Tray width / area | mm/px geometric / lens-limited | 1 cm | 2 cm | 15 cm sharp? (f/4) |
|---|---|---|---|---|---|---|---|
| 1 m | 39 × 29 | **no** | – | 0.097 / 0.108 | 93 | 186 | marginal (3.7 px) |
| 1.5 m | 59 × 44 | yes (tight) | 90 % / 55 % | 0.145 / 0.161 | 62 | 124 | yes (1.5 px) |
| 2 m | 79 × 59 | yes | 67 % / 31 % | 0.194 / 0.215 | **46** | 93 | yes (0.8 px) |
| 3 m * | 118 × 88 | yes | 45 % / 14 % | 0.291 / 0.323 | 31 | 62 | yes |

#### HQ + 25 mm (10 MP class): only for 3 m and beyond

| D | Ground view (cm) | Tray fits? | mm/px geometric / lens-limited | 1 cm | 15 cm sharp? (f/5.6) |
|---|---|---|---|---|---|
| 2 m | 50 × 38 | **no** | 0.124 / 0.138 | 73 | yes (1.5 px) |
| 3 m * | 75 × 57 | yes (70 % / 34 %) | 0.186 / 0.207 | 48 | yes |

#### HQ + Kiwi 8–50 mm zoom (3 MP; already in the BOM as the budget lens)

Set the zoom so the tray fills the frame, at about **f ≈ D / 125**: 8 mm at 1 m, 12 mm at 1.5 m, 16 mm at 2 m.

| D (zoom setting) | Ground view (cm) | mm/px geometric / lens-limited | 1 cm | 2 cm |
|---|---|---|---|---|
| 1 m (8 mm) | 79 × 59 | 0.194 / 0.393 | **25** | 51 |
| 1.5 m (12 mm) | 79 × 59 | 0.194 / 0.393 | **25** | 51 |
| 2 m (16 mm) | 79 × 59 | 0.194 / 0.393 | **25** | 51 |

The zoom frames the tray at every height. Its 3 MP rating halves the real detail, so the result is about the CM3 Wide at 75 cm. Its minimum focus distance is 0.5 m.

## 3. Recommendation per distance band

The goal is that the tray fills the frame and a **1 cm seedling gets ≥ 40 px**. The bands for the HQ lenses are where both hold:

- the tray fits with ~3 cm margin when D ≥ 89 × f;
- a 1 cm seedling has ≥ 40 px (lens-limited, 10 MP) when D ≤ 145 × f.

The wizard's lens suggestion (`setup_wizard.HQ_LENS_BANDS`) follows this table.

| Height (lens to soil) | Prototype: CM3 Wide | Production: HQ + lens | 1 cm seedling (px) | In stock today (15-12-2026), NL landed |
|---|---|---|---|---|
| **0.35–0.5 m** | **Use it** (as built) | HQ not suitable: it would need a < 4 mm lens; use the CM3 | Wide: 53 → 37 | – |
| 0.5–0.75 m | Usable for ≥ 1.5–2 cm plants. *Alternative:* **CM3 standard** (71 → 47 px; tray fits from 0.5 m) | HQ + 6 mm (3 MP) from 0.6 m: ~30 px, not recommended | Wide: 37 → 25 | CM3 standard SC1223: [DigiKey NL](https://www.digikey.nl/nl/products/detail/raspberry-pi/SC1223/17278639) €27.79, **264 in stock**; + €18 shipping = **€45.79** alone |
| **0.75–1.15 m** | Plants ≥ 2–2.5 cm only (25 → 16 px per cm) | **Edatec 8 mm 10 MP** (ED-LENS-C-300800-10) | HQ: 61 → 40 | [DigiKey NL](https://www.digikey.nl/nl/products/detail/edatec/ED-LENS-C-300800-10/28174693) €75.19, **66 in stock**. Over the €50 free-shipping line, so **€75.19 landed** |
| **1.1–1.7 m** | Plants ≥ 3 cm only (17 → 11 px) | **Edatec 12 mm 10 MP** (ED-LENS-C-301200-10) | HQ: 63 → 41 | [DigiKey NL](https://www.digikey.nl/nl/products/detail/edatec/ED-LENS-C-301200-10/28174688) €71.49, **71 in stock**, **€71.49 landed** |
| **1.45–2 m** | Plants ≥ 4 cm only (13 → 9 px) | **Official 16 mm 10 MP** (SC0123) | HQ: 64 → 46 | [Kiwi](https://www.kiwi-electronics.com/en/16mm-10mp-lens-for-rpi-hq-camera-c-mount-9987) €58.07, **21 in stock**, + €4.22 = **€62.29**; €0 extra in a Kiwi order |
| 1–2 m, one lens | – | Kiwi **8–50 mm zoom, 3 MP** (KW-1411) | ~25 everywhere | [Kiwi](https://www.kiwi-electronics.com/en/8-50mm-3mp-lens-for-rpi-hq-camera-with-c-mount-10142) €46.57, **26 in stock**, + €4.22 = **€50.79** |
| (HQ Camera body itself) | | SC1220 C/CS | | **Not in stock**: Kiwi "Out of stock"; DigiKey NL €55.60, 0 in stock, "90 expected 28-12-2026". Set a stock alert. Welectron back-order per BOM §4 (not rechecked). |

Stock was checked on the live product pages on 15-12-2026. Shipping: Kiwi €4.22 (free from €149.99); DigiKey NL €18 (free from €50), from [hardware/ORDERING.md](../../hardware/ORDERING.md). Confirm shipping in the cart. If you buy two or more lenses from DigiKey, they ship together for free.

**Notes on the recommendation**

- **One lens for the whole 1–2 m range?**
  - **The 12 mm** is the best single fixed lens: 46 px at 1.5 m, 35 px at 2 m. It does not fit the tray below ~1.1 m.
  - **The zoom** fits everywhere but gives only ~25 px.
  - I found no ≥ 8 MP zoom or varifocal lens in stock at an EU shop. BOM §4b lists them (checked 14-12-2026); I did not recheck them today.
- **A taller plant needs no extra pixels.** Seedlings grow, so the 40 px goal matters most in week 1 (1–2 cm plants). A 4 cm plant at 2 m with the Wide has 37 px.
- **Cropping does not add detail.** Cropping to the tray, or a digital zoom, never adds detail. mm/px is fixed by the lens and the height.
- **Wide distortion matters less when the camera is high.** At 1–2 m the tray sits in the middle of the Wide's frame, where the barrel distortion is small.

## 4. Can SAM still segment seedlings with the CM3 Wide at 1–2 m?

The segmenter (`desktop/trellis_segment`, SAM 3.1) resizes what it is given to 1008 × 1008 px.

- **By default it gets the whole frame.** At 4608 px wide that is a 0.22× shrink: a 1 cm seedling at 35 cm (53 px) reaches the model as ~12 px.
- **Tiling the frame, or cropping it to the tray outline, restores the full-resolution pixels.** At 1–2 m the real limit is then the photo's own pixel count in the table above.
  - The `--tile auto` option used ~2048 px tiles, which halves the shrink. It now plans the tiles from mm/px (see the note below).

**Rule of thumb** (from how outline quality depends on object size; **verify on your photos**, §7):

| Pixels across the plant | What you get |
|---|---|
| ≥ 40 px | Reliable masks. Area error from the edge pixels ~±5 %. Touching neighbours usually separated. |
| 20–40 px | Plants found, with blocky outlines. Area error ~±5–10 %. Touching seedlings often merge. |
| 10–20 px | Hit and miss. Area error ~±10–20 %. Fine for counting emergence, not for growth curves. |
| < 10 px | Mostly missed, or a few pixels of noise |

**For the Wide** (1 cm / 2 cm seedling, and the plant size where 40 px is reached):

- **1 m:** 19 / 37 px. Plants become usable at **~2 cm**.
- **1.5 m:** 12 / 25 px. Usable at **~3.2 cm**.
- **2 m:** 9 / 19 px. Usable at **~4.3 cm**.

At 2 m, 1 cm seedlings are effectively lost. The colour backend's default minimum area (`max(20, 2e-5 × W × H)` = 239 px at 12 MP) also drops them: a 1 cm disc at 2 m is ~68 px.

> **Fixed (15-12-2026).** Points 1–3 below are fixed in `desktop/trellis_segment` (see its README, "Distance and resolution"; tests in `tests/test_segment_distance.py`):
>
> - SAM (and the colour backend) now get the **tray crop** (`tray_roi`, `tray.yaml` or the detected tray, + 5 %), and `--tile auto` (now the default) tiles it until a 1 cm seedling has ≥ 40 px at the model input, or full resolution where the photo has fewer. `run.json` and the log report the effective px per 1 cm seedling.
> - Tray detection uses the stored `tray_roi` first, else a minimum scaled to the expected tray size (0.5–15 % of the frame), else a 0.5 % floor with a warning. `tray.yaml` cells map inside any 4-corner quad.
> - Minimum areas are in mm² (2.5 mm² colour, 2 mm² SAM) and the tracking gate in mm (40 % of the cell pitch, else 11 mm), converted with mm/px from the calibration profile, `scale.json`, or the camera height + lens.
> - Also new: the calibration profile is used for the base scale and for undistortion (`--undistort`), and a low-resolution guard: a warning below 20 px per 1 cm seedling (run.json, CLI, dashboard Plants tab), and a per-plant `resolution_flag` column in `plants.csv`.
>
> The 40 px rule of thumb itself still needs checking on real photos (§7, item 3).

**Points for the segmentation and height-correction code** (`desktop/trellis_segment`; the original audit, kept for reference):

1. **Use the tray outline.** Crop or tile to `tray_roi` (from the setup wizard) before SAM.
   - `layout.detect_tray` needs the tray to cover **≥ 15 %** of the frame (`min_frac=0.15`).
   - With the Wide that fails above ~0.55 m (4.4 % at 1 m, 1.1 % at 2 m). With the HQ + 8 mm it fails at 2 m (7.7 %).
   - `tray_roi` is stored in the config by the wizard.
2. **Scale the minimum areas with mm/px.** The colour backend default of 239 px, and `min_new_area`, are fixed pixel counts.
   - 239 px is a ~1.9 mm disc at 35 cm with the Wide but a ~19 mm disc at 2 m.
   - Suggestion: a minimum in mm² (e.g. 5–10 mm²), converted with `scale.json` or the calibration px/mm.
3. **Scale the tracking gate with mm/px.** `gate_px = 60` is 11 mm at 35 cm but **64 mm at 2 m with the Wide**. That is more than a typical cell pitch (~47 px), so tracks may jump to a neighbouring seedling.
   - Suggestion: express the gate in mm, e.g. 0.5 × the cell pitch.
4. **Height correction gets small at distance.** The area of a plant h mm above the soil is over-measured by (D / (D − h))². For a 5 cm plant that is +36 % at 35 cm, +11 % at 1 m and +5 % at 2 m.
5. **The camera height is stored now.** The wizard saves it as **`experiment.camera_height_mm`** (lens front to soil, mm, 200–3000, null = not entered). For the HQ it also saves **`experiment.lens_focal_mm`** (null for the CM3).
   - The pinhole model can use this as its D, or as a check on the two-height fit.

## 5. What the software does at distance (changes made, 15-12-2026)

Tested with synthetic targets rendered at the 2 m pixel sizes. See [`tests/test_mounting_distance.py`](../../tests/test_mounting_distance.py).

The numbers below are for the Wide at 2 m and the HQ + 16 mm at 2 m. The HQ + 16 mm at 2 m has the same 0.19 mm/px as the Wide at 35 cm, so everything that worked before works there unchanged.

| Part | Before | Problem at distance | Now |
|---|---|---|---|
| Setup wizard: suggested height | Wide 30–40 cm, HQ "about 1 m" | Read as fixed values | Described as "typical", with the 0.35–2 m range and the HQ lens bands |
| Setup wizard: **camera height field** | none | Desktop height correction and target sizes need D | Optional field in the framing step, plus a lens focal length field for the HQ. Stored as `experiment.camera_height_mm` / `experiment.lens_focal_mm`; validated (20–300 cm). Shows the picture size, mm/px, px per 1 cm seedling, tray fill and target sizes live (`GET /api/setup/optics`) |
| Tray outline minimum | 2 % of the frame | Tray is 1.1 % of the frame at 2 m with the Wide (0.5 % at 3 m) | 0.5 % |
| Level hint (keystone) | Warn at > 8 % edge-length difference | A tray covering 1 % of the frame shows ±10 % "keystone" from a one-pixel corner error | Below 5 % of the frame, the keystone check is replaced by a note: use a spirit level. Tilt is still reported. The geometry now uses the real frame aspect (4:3 for the HQ). |
| HQ focus guidance | "Turn to the peak" | At 1–2 m the peak is broad and near ∞ | Advice to set f/4–5.6 first, then find the middle of the peak |
| Calibration: scale bar | 120 mm only; measured length capped at 300 mm | At 2 m the 10 mm blocks are 9 px (the detector's limit is ~6 px). It still works in tests, but with little margin. A hand-clicked 120 mm bar is 112 px, so a 1 px click error gives ~1 % scale error | New **300 mm (A3)** and **420 mm (A2)** bars, the same design enlarged 2.5× / 3.5×. Found by the unchanged detector (tested from the SVG geometry). Measured length allowed up to 600 mm. The wizard has a preset list. |
| Calibration: checkerboard | 25 mm squares, detected on a 1600 px copy | An A4 board at 2 m is found (23 px squares), but is only 5 % of the frame width, which gives poor lens-model coverage | New **35 mm (A3)** and **50 mm (A2)** boards. A miss on the 1600 px copy is retried at 3200 px (boards down to ~10 px squares). Measured square allowed up to 150 mm. |
| Calibration: Pi-side board check | Saddle points on a 320 px preview | An A2 board at 2 m has 3 px squares there, so there is always a "no checkerboard" warning | Retried on a 1280 px copy |
| Calibration: Pi-side scale check | Needed ≥ 0.3 % dark and ≥ 2 % light pixels | The marker is < 0.1 % of the frame at ≥ 1 m, so there is always a false warning | ≥ 0.02 % / ≥ 0.05 % |
| Calibration: colour chart | Detected on a 1600 px copy | A Classic Mini at 1 m (~24 px patches) is lost | A miss is retried at full resolution. A **Mini works to ~1 m** with the Wide; at 1.5–2 m use a **full-size ColorChecker Classic** (found at 2 m). With the HQ + matched lens a Mini is always fine. |
| Calibration wizard: target choice | Fixed A4 | – | `/api/calib/info` returns `targets` (checkerboard, scale bar, grey card, whether the markers are big enough) from the stored camera height and the sensor. The wizard shows them and preselects the size. |
| Calibration: two-height model | – | At 2 m a bar 4 cm above the soil changes px/mm by only 2 %, so `lens_to_soil_mm` becomes noisy (interpolation stays good) | Warns when the two heights differ by < 5 % in px/mm. Tested exact at D = 2 m. |
| Grey card markers (ArUco, 30 mm) | – | They are measured on the **half-size** copy of each photo, and are found down to ~21 px (~3.5 px per module). Wide: 28 px at 1 m (OK), 19 px at 1.5 m and 14 px at 2 m (**not found**). HQ + 8/12/16 mm at 2 m: 39/58/77 px (OK). | Wizard warns above ~1.15 m with the Wide ("draw the reference area by hand"). OpenCV's minimum marker size is lowered for full-size frames. A manual (ROI) reference measures fine at 2 m. Bigger markers would need a new holder geometry, so they are not provided. |
| Grey card size | `card85` everywhere | Its inner region (62 × 40 mm) shrinks to 29 × 19 px in the half-size copy at 2 m with the Wide | Wizard suggests the holder (inner region ≥ 25 px on the short side): `card85` up to ~1.5 m (Wide), `mini109` to ~1.7 m, **`card4x6` at 2 m**; `card85` with the HQ + matched lens. A hand-drawn ROI on a `card85` still measured fine at 2 m in the tests. |
| Auto-adjust ROI minimum | 0.5 % of the frame each way | `card85` at 2 m with the Wide is ~1.7 % × 2 %: still OK | unchanged |
| Focus-drift metric | ISP FocusFoM, else the luma gradient of a ≤ 640 px subsample | Insensitive to fine defocus at any distance. At 1–2 m the depth of field is large and the lens is near ∞, so focus drift is less likely | unchanged; watch the warning only for condensation and large blur |
| Renderer | Stabilisation (ECC, ¼ size), manual pixel crop | No fixed px/mm. Stabilisation is a whole-frame shift. | unchanged (see §6 for sway) |
| Dashboard scale tool | Two clicked points, ≥ 5 px apart | Click error grows with distance | Use the bigger bar (300 mm = 280 px at 2 m with the Wide) |

The defaults for the 35 cm case are unchanged: A4 targets, a 120 mm bar, 25 mm squares, the same thresholds for large trays, and the same marker detection on the half-size copy.

## 6. Mount, sway and vibration

- **Loads are unchanged; leverage is not.** The GoPro-mount FEA assumed a hanging load, and the camera's weight does not depend on height. But a camera at 1–2 m usually hangs from a **longer arm or pole**, which adds leverage on the clamp and lets the camera **sway**.
- **Two kinds of motion move the image:**
  - **Tilting by an angle θ:** the image shifts by f(px) × θ, the same at any height.
    - CM3 Wide: **3 px per 0.1°**.
    - HQ + 8 mm: **9 px per 0.1°**.
    - HQ + 16 mm: **18 px per 0.1°**.
    - A long lens magnifies wobble.
  - **Sliding sideways by x mm:** the image shifts by x / (mm/px).
    - Wide at 2 m: 1 mm ≈ 1 px.
    - HQ + 16 mm at 2 m: 1 mm ≈ 5 px.
- **What it affects:**
  - **The timelapse renderer** registers every frame (ECC, Euclidean, ¼ size), so slow drift and small jumps are removed from the video.
  - **Per-photo analysis is not stabilised.** `tray_roi` and the plant tracker work in fixed pixels, so drift of more than ~1 % of the tray width moves the outline off the tray.
  - **Vibration during the exposure** (fans, pumps, doors; 10–100 ms exposures) causes motion blur, which no software removes.
- **Recommendations:**
  - Hang the camera from a **rigid crossbar or rack shelf** (two attachment points), not from the end of a long single arm or a gooseneck.
  - Keep the GoPro arm **short** (one or two links).
  - With the HQ, use its **1/4"-20 thread** on a rigid boom.
  - Keep fans from blowing on the camera or its cable, and fix the cable so it can't pull the camera.
  - **Check:** take two photos 10 minutes apart and compare a tray corner. It should move < 2 px (< 5 px with the 16 mm lens).
  - Don't redo the FEA: the force on the mount is unchanged. The extra moment is on whatever holds the arm.

## 7. Things to verify on hardware

1. **Actual mm/px.**
   - The CM3 Wide's real field of view at 1–2 m, from a scale bar.
   - Each HQ lens's real focal length; the Edatec lens barrels may differ by a few %.
2. **Lens-limited detail.** The 3 MP zoom vs the 10 MP Edatec 8 mm at 1 m.
   - Photograph the 120 mm bar's 1 mm ticks and compare the smallest resolved detail.
   - The ×2.0 / ×1.1 factors used here are estimates.
3. **SAM on far seedlings.**
   - Run SAM 3.1 on Wide photos at 1 m and 2 m of 1, 2 and 4 cm seedlings, whole-frame vs tray-cropped/tiled.
   - Confirm the 40 px rule of thumb (§4).
4. **The bigger targets.**
   - Print the A3/A2 scale bars and checkerboards and measure the printer scale.
   - Run the desktop calibration with the Wide at 1.5–2 m.
5. **Grey-card markers.**
   - Check the 21 px (~3.5 px/module) detection limit on real prints under grow lights; real blur may raise it.
   - Check the ROI measurement of a `card4x6` card at 2 m.
6. **Autofocus with a small tray.** At 1.5–2 m, check the locked lens position gives a sharp tray (the wizard's sharpness meter, with the tray centred).
7. **HQ depth of field.** At f/4 with the 16 mm lens at 2 m, check that a 15 cm plant is sharp from top to soil.
8. **Sway.** Run the two-photo corner test (§6) on the real mount, with the room's fans on.

---

Related: [DEPTH_SENSING.md](DEPTH_SENSING.md) (§ "Mounting distance and depth sensing"), [hardware/BOM.md](../../hardware/BOM.md) §4 (HQ upgrade), [docs/calibration/TARGETS.md](../calibration/TARGETS.md) (printable targets), [docs/calibration/grey_reference/README.md](../calibration/grey_reference/README.md) (grey card sizes).
