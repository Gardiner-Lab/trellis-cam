# Depth sensing for Trellis Cam (lidar / time-of-flight / stereo): investigation

> **Status: investigation and recommendation only.** Nothing here changes the code, the case files or the base BOM.
> A depth sensor is an **optional add-on**: the base build price does not change.
> **Shop stock checked: 15-12-2026** (live product pages; see §7). Datasheet figures are marked *(datasheet)*. Estimates are marked *(est.)*. Anything that needs a bench test is marked **(test)**.

**The question.** Can each timelapse photo carry distance data, so the lab can follow plants growing **toward the camera** (height and canopy rise) over a 3-week run? Can that distance also correct the mm-per-pixel scale per plant, so leaf area stays accurate as plants get closer to the lens?

**Short answer.**

1. **Per-plant seedling height at 35 cm needs millimetres, and a cheap ToF chip cannot deliver them.** An 8×8 multizone ToF (VL53L5CX/L7CX/L8CX, TMF8828) sees 36–50 mm squares at 35 cm. A 1–3 cm seedling covers only 0.2–0.3 of one square, so the reading is mostly soil. The datasheet accuracy is **±5 % (±17 mm at 35 cm)**, and the sensor blends leaf and soil returns closer than about 60 cm into one value. Expect **whole-tray or per-cell canopy rise to ±2–5 mm once leaves cover the zones (week 2–3)**. Early seedlings will not register at all. It costs about €24–37 for the board, but it is only sold at DigiKey NL (+€25 shipping below €75).
2. **The only add-on in budget that can resolve millimetres per plant is stereo:** a second Camera Module 3 Wide on the Pi 5's second camera port, 30–45 mm beside the first. At 35 cm that gives **≈0.5–2 mm depth steps (theory)**, a dense height map that lines up with the SAM 3 masks pixel for pixel, and no infrared emitter at all. It costs **€39.86** (camera + cable), and both items ship in the same Kiwi order as the base build, so shipping adds nothing. It is also the most work: a new case body, two-camera capture, stereo calibration and a desktop disparity step.
3. **The zero-cost baseline is side-view photos with a ruler (ground truth), plus the existing two-height scale model.** Monocular depth networks (Depth Anything V2, Metric3D) are **not** metric at this scale. Use them only for a relative "which plant is taller" map after anchoring them to the soil plane and a reference block, and expect centimetre-level error **(test)**. Apparent leaf size **cannot** measure height on its own, because leaf growth and approach toward the lens both make a leaf look bigger.

**Recommendation (§8):**
* **Primary:** stereo with a second CM3 Wide (Kiwi €38.71 + €1.15 cable). Bench-test it first on a printed bracket, before any case redesign.
* **Budget:** **VL53L5CX** 8×8 ToF (ST VL53L5CX-SATEL, DigiKey NL €25.24) for whole-tray and per-cell canopy rise, night-time readings and a coarse scale correction. It has the best Raspberry Pi Python support of the four multizone chips.
* **Baseline:** side-view ruler photos twice a week, plus the calibration height model fed with those heights.

> **Implemented (zero-cost baseline):** the side-view height workflow is built. Photos go in `_sideview/`, you mark them on the dashboard's **Heights** page or import a CSV, a monotone per-plant height model is fitted, and the result is `area_mm2_corrected` / `height_mm` in `plants.csv` through the profile's two-height model or the pinhole model at any lens-to-soil distance. See [desktop/trellis_segment/README.md → Height correction](../../desktop/trellis_segment/README.md#height-correction-side-view-photos). Use it as Phase 0 (§8.2) and as ground truth for any depth sensor.

---

## Contents

1. [What growth looks like from the camera](#1-what-growth-looks-like-from-the-camera)
2. [Candidates compared](#2-candidates-compared)
3. [Accuracy budget](#3-accuracy-budget)
4. [Integration with the Pi 5](#4-integration-with-the-pi-5)
5. [Case sketch](#5-case-sketch)
6. [Desktop analysis plan](#6-desktop-analysis-plan)
7. [Optional BOM (live-checked 15-12-2026)](#7-optional-bom-live-checked-15-12-2026)
8. [Recommendation, prototype plan and effort](#8-recommendation-prototype-plan-and-effort)
9. [Open questions and things to test by hand](#9-open-questions-and-things-to-test-by-hand)
10. [Sources](#10-sources)

---

## 1. What growth looks like from the camera

The scene is a tray of ~20 seedlings (~55 × 35 cm, about 5 × 4 cells of ~110 × 88 mm), seen top-down.

| | CM3 Wide at 35 cm (prototype) | HQ + 8 mm at 1 m (upgrade) |
|---|---|---|
| Field of view on the soil | ~86 × 46 cm | ~79 × 59 cm |
| Scale at the soil | ~5.3 px/mm | ~5.2 px/mm |
| Focal length in pixels | 2.75 mm / 1.4 µm ≈ **1964 px** | 8 mm / 1.55 µm ≈ **5161 px** |
| A leaf 10 mm above the soil looks bigger by | 2.9 % (area **+6 %**) | 1.0 % (area +2 %) |
| A leaf 50 mm above the soil looks bigger by | 16.7 % (area **+36 %**) | 5.3 % (area +11 %) |
| A leaf 150 mm above the soil looks bigger by | 75 % (area **×3.1**) | 17.6 % (area +38 %) |

(Pinhole model: the scale is proportional to 1/(D − h), with D the lens-to-soil distance and h the leaf height. This is what `trellis_calib.scale.height_model` already fits.)

What this means:

* **The signal is small in absolute terms.** Seedlings are 1–15 cm tall and gain millimetres to a few centimetres a day. To see a **daily** change per plant you need about **±1–3 mm** height resolution. To see a **weekly** canopy trend, ±5–10 mm will do.
* **The scale error is large at 35 cm.** Today's `area_mm2` uses one px/mm at the scale-bar height. A 5 cm tall plant at 35 cm is over-measured by about **36 % in area** if the bar lay on the soil. The segmenter README already warns that "a 2 cm height difference changes the scale by about 5–7 %". Correcting this per plant is the single most useful thing depth data can do, and it needs only **±5–10 mm** of height accuracy to bring the area error below ~3–6 %.
* **At 1 m the same growth is 3× harder to see as a scale change, and 3× easier to ignore.** Depth matters most for the 35 cm prototype.

## 2. Candidates compared

### 2.1 Footprint maths: how many sensor "pixels" fall on one seedling

Zone size = 2 · D · tan(FoV/2) / zones per side (square FoV). A "cell" is one tray cell, 110 × 88 mm.

| Sensor | FoV (H × V) | Zones | Zone size at **35 cm** | Zones per cell at 35 cm | Zones on a 20 mm seedling / an 80 mm plant at 35 cm | Zone size at **1 m** | Zones per cell at 1 m |
|---|---|---|---|---|---|---|---|
| **VL53L5CX** | 45° × 45° (63° diag.) *(datasheet)* | 8 × 8 | 36 mm (whole grid 29 × 29 cm) | ~7 | **0.3** / 4.9 | 104 mm (83 × 83 cm) | ~0.9 |
| **VL53L7CX** | 60° × 60° (90° diag.) *(datasheet)* | 8 × 8 | 50 mm (40 × 40 cm) | ~4 | **0.16** / 2.5 | 144 mm (115 × 115 cm) | ~0.5 |
| **VL53L8CX** | 45° × 45° (65° diag.) *(datasheet)* | 8 × 8 | 36 mm | ~7 | 0.3 / 4.9 | 104 mm | ~0.9 |
| **ams TMF8828** | up to 63° diag. *(datasheet)*, ~45° square assumed | 8 × 8 (also 3×3, 4×4, 3×6) | ~36 mm | ~7 | 0.3 / 5 | ~102 mm | ~0.9 |
| VL53L1X | 27° (ROI down to ~15°) | 1 | 168 mm spot | 0.3 | 0.01 / 0.2 | 480 mm | — |
| VL53L4CX | 18° | 1 | 111 mm spot | 0.8 | 0.03 / 0.5 | 317 mm | — |
| TF-Luna / TFmini-S | 2° | 1 | 12 mm spot | — | 2.7 / 43 (one plant only) | 35 mm spot | — |
| Arducam ToF camera B0410 | 62.8° × 37.9° | 240 × 180 | ~1.8 × 1.3 mm/px (whole frame 43 × 24 cm) | thousands | ~170 px / ~2700 px | ~5.1 × 3.8 mm/px | ~500 px |
| Stereo, 2 × CM3 Wide | 102° × 67° | 4608 × 2592 | 0.19 mm/px | — | ~10⁴ px | (0.5 mm/px) | — |

**Coverage matters too.** At 35 cm the 45° sensors see only a **29 × 29 cm** square, about 40 % of the tray (the camera sees 86 × 46 cm). The 60° VL53L7CX sees 40 × 40 cm, which covers the tray's short side and about 70 % of its length. Hanging the camera higher helps coverage but hurts zone size. At 1 m every 8×8 sensor covers the tray with about **one zone per cell**, which is useful for per-cell or whole-tray canopy height only.

### 2.2 Comparison table

Accuracy figures are the datasheet's, at **2.7 σ (99.3 % of readings)**, on a flat target that fills every zone. Real leaves are none of those things; see §3.

| Option | Range / accuracy *(datasheet)* | At 35 cm | At 1 m | Interface | Integration effort | Cost (landed NL, 1 unit) | Main risks |
|---|---|---|---|---|---|---|---|
| **VL53L5CX** 8×8 dToF | 20–4000 mm. 8×8 @15 Hz: **±5 %** dark, ±8–11 % at 5 klux | ±17 mm per reading; ~±2 mm after averaging 16 frames and removing the fixed offset *(est.)* | ±50 mm per reading; one zone per cell | I2C (0x52, ≤1 MHz), 3.3 V, ~100 mA while ranging | **M**: best Pi support (Pimoroni `vl53l5cx-python`) | €25.24 + €25 DigiKey shipping = **€50.24** alone; free shipping from €75 (e.g. 3+ boards) | Leaf/soil blending in a zone; 940 nm leaf transmission; temperature drift; cover-glass crosstalk below 60 cm |
| **VL53L7CX** 8×8, wide | 8×8: **±5–6 %** dark, ±9–14 % at 5 klux; max range only 0.8–2 m (dark), **0.25–0.5 m at 5 klux** | as L5CX, bigger zones, better tray coverage | **marginal**: at 1 m on dark soil under sun-rich light it may drop out | I2C, 3.3 V | M–L: ST Linux driver (C), no maintained Python wrapper found | SATEL-VL53L7 €23.60 + €25 = **€48.60** | As L5CX, plus a weak range margin |
| **VL53L8CX** 8×8, better in ambient light | 8×8: **±5 %** dark, ±5–8 % at 5 klux; 1.1–1.5 m at 5 klux | as L5CX, more robust under sunlight / HPS | best of the ST chips at 1 m | I2C or SPI, **1.8 V core + 3.3 V** (the eval board handles it) | M–L: ST Linux driver STSW-IMG042 (C, tested on a Pi 3), a CircuitPython-style package | SATEL-VL53L8 €36.64 + €25 = **€61.64** | As L5CX; driver work |
| **ams TMF8828** 8×8 dToF | 10–5000 mm, "±5 %" *(product page)* | ≈ L5CX | ≈ L5CX | I2C, 3.0 V | **L**: only eval kits in stock (€76.58 shield / €377.65 EVM); Linux driver is ams sample code | €76.58 (shield, free shipping ≥ €75) | Eval-kit form factor won't fit the case; little Pi community support |
| ams **TMF8829** (newer) | up to **48 × 32 zones**, 80° FoV, 11 m *(product page)* | could resolve single plants | ≈ 2–3 cm zones | SPI / I3C | **L+**: no hobby breakout found | not found in NL stock | Too new; skip for now |
| VL53L1X single-point | 4 m, ±≈1–2 cm class *(not confirmed in the datasheet)*, 27° FoV | averages ~2 cells | averages the whole tray | I2C | S | €7.25 (TinyTronics) – €16.63 (DigiKey) | Averages many plants: a crude tray index only |
| VL53L4CX single-point | 1–6000 mm; **±3–5 % >110 mm**; drift **1.3 mm/°C** (self-calibrates on restart) | one ~11 cm spot | one ~32 cm spot | I2C | S | €16.63 + €25 (DigiKey) | As L1X |
| TF-Luna / TFmini-S lidar | 0.2–8 m / 0.1–12 m, **±6 cm** to 3–6 m, 1 cm resolution, 850 nm | one 12 mm spot: one plant, wrong accuracy class | one 35 mm spot | UART / I2C, **5 V** | S | TFmini-S €71.63 + shipping (Reichelt); TF-Luna: no NL stock found | ±6 cm is the size of the whole signal. **Not suitable.** |
| **Arducam ToF camera B0410** (CSI) | 240 × 180, far mode 4 m **±2 cm**, near mode 2 m **±4 cm** *(Arducam)*, 940 nm, minimum distance not stated | dense map, but ±2–4 cm per pixel is the size of the signal; averaging many pixels and frames may reach mm-class repeatability **(test)** | ~5 mm per pixel | **CSI (second port)** + Arducam ToF SDK | M–L: Arducam's SDK (`ArducamDepthCamera`), not Picamera2 | €56.90, **not in stock** (Welectron ~5 weeks) | **3.5 W, needs a ≥ 5 V/4 A supply** (base PSU is 3 A); takes the CSI port stereo would use; flying pixels at leaf edges; strong 940 nm flood |
| **Stereo: 2nd CM3 Wide** on CSI1 | Z²·δd/(f·B): **0.45–1.8 mm** at 35 cm with a 35 mm baseline (0.25–1 px matching error) | per-pixel height map, best of all options *(theory)* | 3.6–15 mm with B = 35 mm (CM3); 1.4–5.5 mm (two HQs) | CSI | **L**: two-camera capture, new case body, stereo calibration, disparity on the desktop | **€39.86** (Kiwi, same order as the base build) | Smooth cotyledons with little texture; occlusion; thermal drift of the baseline (cancelled by measuring against the soil in the same frame); 2× storage and RAM |
| Intel RealSense D405 (stereo, USB) | 7–50 cm optimum, sub-mm at 7 cm, ~±2 % at 50 cm *(datasheet class)* | ±5–7 mm *(est.)* | out of its range | USB 3 | M (librealsense on arm64) | €399.77 (DigiKey NL, in stock) | Cost, and it needs its own USB port and power. Listed only for reference. |
| **Software: monocular depth** (Depth Anything V2, Metric3D v2) | AbsRel ~5–10 % on room-scale benchmarks | not metric; after anchoring to the soil plane and a reference block expect **±5–15 mm, unstable over time** *(est., test)* | similar | none | S–M (desktop, fits a 4 GB GTX 1650 at ViT-S/B) | €0 | Trained on rooms and streets, not top-down seedlings; lighting and colour changes cause fake "growth" |
| **Software: apparent size / scale change** | — | **cannot separate growth from approach**: a leaf looks bigger both because it grows and because it rises | — | none | — | €0 | Works only for a rigid marker of known size riding on the plant, which isn't practical |
| **Software: calibration height model** (`scale.height_model`) | converts a known height into px/mm | an exact conversion, but **it needs the height from somewhere** | — | none | S (already built) | €0 | Not a measurement on its own |
| **Software: radial parallax** (Wide lens, plants away from the centre) | a vertical stem at radius r leans outward in the image by f·r·h / (D(D−h)) | a 50 mm stem 20 cm off-centre leans ~190 px | small | none | M | €0 | Needs a visible base and apex (upright seedlings), and fails for rosettes. A niche cross-check. |
| **Side-view photos** (phone + ruler, by hand) | ±1–2 mm per plant | ground truth | ground truth | none | S (protocol) | €0 | Manual labour (~10 min per tray); a few time points only; front plants hide back plants |

**Verdict.** Single-point lidar (TF-Luna, TFmini-S) is the wrong accuracy class (±6 cm) and the wrong footprint. The single-zone ST chips average several plants. The four 8×8 chips are practically the same at 35 cm. Choose by **software support (VL53L5CX)** or **ambient-light robustness (VL53L8CX)**. The VL53L7CX's wide FoV helps tray coverage, but its weak range under ambient light makes it a poor choice for the 1 m HQ setup.

## 3. Accuracy budget

### 3.1 Multizone ToF (VL53L5CX/L8CX) at 35 cm, per zone

| Error source | Size | Removable? | How |
|---|---|---|---|
| Random noise, one 8×8 frame | σ ≈ 6.5 mm (±5 % at 2.7 σ ⇒ 17.5/2.7) *(datasheet, includes offset)* | mostly | Average **16 frames** (~1 s at 15 Hz) per capture ⇒ ~1.6 mm if the noise is white *(est.)* |
| Per-zone fixed offset, part-to-part | up to ~±10–17 mm | **yes** | Use **relative** heights: subtract an empty-tray reference map taken at the start of the run |
| Temperature drift | ~**1.3 mm/°C** (VL53L4CX datasheet; L5CX/L8CX not specified, assume similar) | mostly | Restart ranging each capture (internal self-calibration), and use **reference zones** (tray rim or a fixed reference block) in every frame to remove the common-mode drift. A 5 °C day/night swing would otherwise fake ~6 mm of "growth". |
| Sensor tilt vs the tray | 1° ⇒ 5 mm across the 29 cm footprint | **yes** | Fit a plane to the empty-tray map |
| Cover-window crosstalk | can be cm-level below 60 cm | **yes, by design** | No window (open aperture, §5), or ST's crosstalk calibration with a target at 60 cm |
| **Leaf/soil blending within a zone** | **up to the full plant height** | only partly | The sensor merges returns closer than ~60 cm apart (ST quotes ~600 mm for the L8CX; 70–80 cm for the L3CX/L4CX) into one signal-weighted distance. With the SAM 3 mask you can estimate each zone's leaf fraction and un-mix it (§6.3). Trust only **leaf-dominated** zones (≥ 50–70 % leaf). |
| Leaf transmission at 940 nm | leaves reflect ~40–50 % and transmit ~40–50 % of NIR *(literature, typical)* | no | Some light goes through a thin leaf to the soil and back, biasing the reading downward by a few mm–cm **(test)** |
| Soil reflectance and moisture | dark wet soil ~5–15 % at 940 nm | n/a | Shortens the maximum range, which is a problem only at 1 m under sun-rich light |
| Zone ↔ image registration | ±5–10 mm on the tray *(est.)* | partly | Calibration step (§5.4) |

**Net *(est.; test)*:**

| What | Prototype (35 cm) | HQ (1 m) |
|---|---|---|
| Whole-tray mean canopy height change, per capture | ±2–5 mm | ±5–15 mm |
| Whole-tray daily median | ±1–2 mm | ±3–5 mm |
| Per plant, late stage (plant ≥ 1 zone, i.e. ≥ 4–5 cm across) | ±5–10 mm | per cell only |
| Per plant, early seedlings (< 3 cm across) | **not measurable** (reads soil) | not measurable |
| px/mm correction for area | good to ~3–6 % in area once plants are leaf-dominated | small effect anyway |

### 3.2 Stereo (second CM3 Wide, baseline B ≈ 35 mm) at 35 cm

| Error source | Size | Note |
|---|---|---|
| Disparity quantisation and matching | 0.25–1 px ⇒ **0.45–1.8 mm** | δZ = Z² · δd / (f · B), with f = 1964 px, Z = 350 mm |
| Calibration (rectification) error | 0.1–0.3 px ⇒ 0.2–0.5 mm, mostly a fixed offset | Removed by measuring relative to the soil or tray rim in the same frame |
| Thermal drift of the baseline (PETG) | ~0.1 px ⇒ ~0.2 mm, slow | Same: in-frame reference |
| Smooth leaves, thin stems, leaf edges | gaps and outliers | Use the upper percentile inside each mask, with filled-in planar leaves |
| Occlusion (a leaf hides the soil below) | holes | Harmless for canopy height |
| **Net per plant** | **~1–3 mm** *(est.; test)* | Works from day 1 if cotyledons have enough texture at 0.19 mm/px |

At 1 m (HQ) the same 35 mm baseline gives 5.5 mm per pixel of disparity. Stereo there needs two HQs on an external bar (B ≈ 100 mm ⇒ ~1.9 mm/px), which roughly doubles the HQ upgrade cost.

### 3.3 Software-only

| Method | Height accuracy *(est.)* | Comment |
|---|---|---|
| Side-view ruler photos | ±1–2 mm | Ground truth; manual |
| Monocular depth, anchored to the soil plane and a reference block | ±5–15 mm, time-unstable | Relative ranking only **(test)** |
| Apparent size | none | Confounded with growth |
| Height model + manual heights | as good as the manual heights | Corrects area per plant on the days you measure; interpolate in between |

## 4. Integration with the Pi 5

### 4.1 Interface, pins and power

| | Multizone ToF (VL53L5CX / L8CX eval board) | Stereo (2nd CM3 Wide) |
|---|---|---|
| Bus | I2C-1 on the 40-pin header: **pin 1 3V3, pin 3 SDA (GPIO2), pin 5 SCL (GPIO3), pin 6 GND**. Optional: **LPn** to GPIO4 (pin 7) to hard-disable I2C on the chip, and **I2C_RST** to a spare GPIO. | Second CAM/DISP connector ("hdmi" side, `mipi_port = "hdmi"` in the scad); second 200 mm Standard–Mini cable |
| Power | ~100 mA while ranging (AVDD 50 + IOVDD 50 mA typ. *(datasheet)*), ~1.3–2.8 mA idle, 45 µA in LP idle. That is well within the 3V3 header budget. | ~200–300 mA during capture *(est.)*. The 15 W PSU is fine, but re-check `vcgencmd get_throttled`. |
| Config | `dtparam=i2c_arm=on` and **`dtparam=i2c_arm_baudrate=1000000`**. The L5CX loads ~86 KB of firmware at every power-up; at the default 100 kHz that takes ~10 s, at 1 MHz under 1 s. | `camera_auto_detect=1` already finds both cameras |
| Conflicts | **None with the RTC**: the Pi 5 RTC is in the PMIC, not on I2C-1. (`install.sh --rtc` only adds `i2c_arm` + DS3231 on *other* Pis.) **None with BLE/Wi-Fi**: they use internal SDIO/UART. Address 0x52 is free. **Watch out:** header pins 1–6 sit at the pin-1 corner, right next to the assumed Wi-Fi antenna keep-out (case README, *Wi-Fi*). Route the wires toward the front wall, away from that corner, and re-check hotspot range. | 1 GB RAM: two still configurations at once might use ~150–250 MB of buffers *(est., PI5_FEATURES #13)*. Capture the cameras **one after the other**, never both at once. |
| Pi 5 note | Use `smbus2` / `lgpio`, not `RPi.GPIO` (the GPIO sits behind RP1) | Picamera2 opens `Picamera2(0)` and `Picamera2(1)`; libcamera has no stereo mode, which is fine because both are locked |

### 4.2 Timing: one depth reading per photo, never during the exposure

The plants don't move in a second, so the reading doesn't need to be simultaneous, only close in time and **outside the exposure**. In `CaptureService._capture_locked` (`device/trellis_cam/capture.py`):

1. The camera takes the photo (or the burst for `averaging.frames`) as today, including the dark check on the first frame.
2. **Only if the capture was kept** (not skipped as dark, no error), and after `self.camera.capture(...)` returns, which means the exposure is over:
   * `start_ranging` (this re-runs the sensor's internal self-calibration), read **N = 16** 8×8 frames (~1.1 s at 15 Hz), `stop_ranging`, then **LP idle**. The VCSEL emits **only while ranging** (datasheet power states), so it can never fire during a photo.
   * Record `t_start`/`t_end` and the offset from `FrameWallTime`.
3. `_store` writes:
   * a **`depth` block in the sidecar**: `sensor` (model, I2C address, firmware/driver version), `mode` (8x8, 15 Hz, integration time, sharpener), `n_frames`, `t_unix_start`, `dt_from_photo_s`, `silicon_temp_c` (the L5CX ULD reports it), `median_mm`, `p10_mm`, `p90_mm`, `valid_zones`, `file` → `<stem>.depth.npy`, and `error` if any;
   * **`<stem>.depth.npy`** next to the JPEG, float32 `[N, 8, 8]` × {distance_mm, sigma_mm, signal_kcps, target_status, nb_targets}, about 20 KB;
   * a row in **`depth.csv`** (timestamp_utc, file, median/p10/p90, valid_zones, temp, error), like `captures.csv`.
4. **Migration:** `_migrate_one` copies the JPEG, DNG, thumbnail and sidecar. It must also copy the `.depth.npy` (and the second camera's JPEG for stereo), and `depth.csv` must be merged like `events.csv`.
5. **Failure never costs a photo:** a sensor error or timeout (e.g. a 3 s cap) goes into `depth.error` and the capture continues, just like `RawError`.

For stereo the order is the same: camera 0 (JPEG + DNG), then camera 1 (**JPEG only** by default; see storage below), with file name `<stem>_cam1.jpg` and a `stereo` block in the sidecar (camera 1 lens position, exposure, `dt_s`). Lock both cameras' exposure, white balance and focus separately.

**Storage:** ToF adds ~20 KB per photo (~60 MB per 3-week run). The second camera adds 3.5–7 MB per JPEG (**+10–21 GB per run**). With RAW on the second camera as well it adds +73 GB, and a 3-week run no longer fits twice on the 256 GB stick (BOM §6a).

### 4.3 Does the 940 nm emitter show up in the photos?

* **CM3 / CM3 Wide (IR-cut):** the IR-cut filter blocks above ~650 nm *(Raspberry Pi forum statement; no transmission curve above 700 nm is published)*, and silicon is weak at 940 nm anyway. Because the sensor fires **after** the exposure (§4.2), the question is moot for photos. It matters only for the live view while ranging. Expect nothing visible **(test: point the live view at the running sensor in a dark room)**.
* **CM3 NoIR:** no filter, so it **would** see the flood as a faint square glow while ranging. Sequencing (§4.2) keeps it out of the photos.
* **HQ camera:** it ships with an IR-cut filter (Raspberry Pi publishes its curve). If the lab removes it for IR work, treat it like NoIR. Sequencing still protects the photos.
* **Arducam ToF:** its flood is far brighter; the same sequencing applies.
* **Other cameras in the room:** a NoIR or NDVI camera on another bench could catch the 1 s flood if it exposes at the same moment. Offset the schedules by a minute.

### 4.4 Effect on plants and on grow-light experiments

Negligible, for three reasons:
1. **Wavelength:** 940 nm is outside PAR (400–700 nm) and beyond the far-red band that drives phytochrome (Pfr absorbs around 730 nm and falls off strongly above ~800 nm). It does not drive photosynthesis or shade-avoidance signalling.
2. **Power:** a Class 1 VCSEL averaging milliwatts, spread over a ~0.1 m² footprint, gives on the order of 0.01–0.1 W/m² while on *(est.)*. Grow lights give ~100–200 W/m² of PAR, and sunlight ~1000 W/m² with about half in the NIR.
3. **Duty cycle:** ~1 s every 10 min, i.e. about 0.2 % of the time.

The only experiments where it deserves a sentence in the methods are **dark-period** studies. By default the sensor fires only when a photo is kept (lights on). **Optional night ranging** (ToF works best in the dark, and stem/hypocotyl elongation often peaks at night) should be an explicit opt-in setting and be logged.

### 4.5 Drivers on Raspberry Pi OS Bookworm 64-bit

| Sensor | Software | Status |
|---|---|---|
| VL53L5CX | **Pimoroni `vl53l5cx-python`** (wraps ST's ULD C driver, `smbus2`, pip-installable, Pi examples) | Most mature path. Install into the existing venv; ~86 KB firmware blob included. |
| VL53L7CX | ST **ULD + Linux driver** (C, user-space or kernel module) | No maintained Python wrapper found; wrap it with `ctypes`/`cffi` (~1–2 days) |
| VL53L8CX | ST **STSW-IMG042** Linux driver ("validated on Raspberry Pi 3", user space or kernel); a `circuitpython-vl53lxcx` package (L5CX/L8CX) installable on Linux via Blinka | Workable; not as proven as the Pimoroni L5CX lib |
| TMF8828 | ams Linux/Arduino sample code; SparkFun Arduino libraries for TMF882x | Most effort |
| VL53L1X / L4CX | Pimoroni `vl53l1x-python`; Adafruit CircuitPython libraries via Blinka | Easy, but the sensor is the wrong tool |
| Arducam ToF | **Arducam ToF SDK** (GitHub `ArduCAM/Arducam_tof_camera`, Python module `ArducamDepthCamera`). It is not a normal Picamera2 colour camera: the depth maths runs in Arducam's SDK. | Current Arducam docs list Pi 5 on Bookworm (one page mentions a firmware update; older pages say "Bullseye required"). Verify on a bench before relying on it. |
| Stereo | Picamera2 for both cameras (on the Pi); OpenCV `stereoRectify` + SGBM, optionally a learned stereo network, **on the desktop** | Standard; nothing runs on the Pi but capture |

## 5. Case sketch

(Words only, no CAD. "Front wall" = the body face that carries the lens and **points down at the tray** when the case hangs lens-down. The case README calls the microSD face the floor.)

### 5.1 Where it goes

* The front wall is **66 × 93.7 mm** and 3 mm thick. In the Wide fold200 body the lens axis is **31.6 mm** from the floor edge and ~15 mm from the USB-C side edge (`cam_yc` ≈ 50.7 of 66). The camera PCB covers roughly y 38–63, z 22–46.
* The **GPIO-side half of the front wall is empty**: no vents, no label, no badge. (The vents are in the floor and side walls; the label strip is on the lid top; the badge is on the GPIO side wall.) Inside, the fold-cable cage sits only in the camera's 16 mm ribbon band. So:
  * **ToF aperture centre ≈ 20 mm from the GPIO-side edge, level with the lens or a few mm above it** (z ≈ 32–40), to stay clear of the front GPIO-side M3 lid-screw block near the floor. Lens-to-sensor baseline ≈ **30 mm**.
  * **Stereo:** the second camera goes on the same GPIO half, lens centre ≥ 26 mm from the first (25 mm PCBs side by side). That gives a **baseline of ~30–35 mm across the width**, or ~40–45 mm if stacked along the 93.7 mm height. The second ribbon needs its own fold path to the HDMI-side connector. This is the real CAD work.
* Nothing changes in the lid. Vents, the USB-A opening, the label strip and the back mount are untouched. The body is a different print only for this variant: a new parameter such as `depth_sensor = "none" | "vl53l5cx" | "stereo"`, defaulting to `none`, so the base STLs stay identical.

### 5.2 Aperture and window

* **No window** is preferred. At 35 cm the target is closer than the 60 cm beyond which ST's histogram processing rejects cover-glass crosstalk *(datasheet)*, so any window would need ST's crosstalk calibration and stays a drift risk if it fogs. The case README already expects fogging on the lens window.
* The aperture must clear the **collector exclusion cone: 55.5° × 61° for the L5CX** *(datasheet)*. With the module ~0.5 mm behind the outer face of a 3 mm wall, a stepped/chamfered opening of ~**10 × 7 mm** at the outer face is enough *(est.; check against ST's exclusion-zone drawing)*. A countersink-style chamfer keeps the overhang printable and sheds drips.
* If a window is required (spray), use a thin (≤ 0.5 mm) **IR-transparent** cover such as a 940 nm-pass acrylic or glass, glued in a pocket, and run ST's crosstalk calibration with it fitted. Plain clear PETG or acrylic passes 940 nm but scatters, so it is worse.
* Put a 1 mm printed **septum** between the emitter and the collector, and keep the sensor face flush with the camera window plane so the camera window cannot catch light from the VCSEL.

### 5.3 Mounting

* **ST SATEL boards:** small 3.3 V break-off boards with flying leads (measure the mounting holes on arrival; assume 2 × M2). Use two **M2 × 4 inserts** (the camera's insert pack, already in the BOM, has 66 spare) in short bosses on the inside of the front wall, plus M2 × 5 screws (the assortment). A printed clip over the board edges is an alternative if the holes don't line up.
* **Wiring:** a 4-wire female–female jumper set, 10–15 cm (the gap from the header pin tips to the front wall is only ~25 mm, so fold the slack along the GPIO side wall), plus optional LPn. No soldering if the board comes with pins; otherwise 4–6 joints.
* **Alignment:** the bosses hold the sensor face parallel to the lens plane to within ~1°; the calibration step (§5.4) measures the rest.
* **Print time:** the extra bosses and aperture add **~5–10 min** to the body print *(est.)*. A separate bolt-on bracket would be ~15–20 min. A stereo body adds ~20–40 min plus a second cable cage *(est.)*.

### 5.4 Registration: a new optional calibration-wizard step

Add a **"Depth alignment"** step to `/calibrate`, computed by `trellis_calib` like the scale step:

1. **Empty-tray map** (soil or flat board at soil height): 3 shots → reference distance map, plane fit (tilt), per-zone offsets.
2. **Height ladder:** a matte board at 2–3 known heights (e.g. 0, 50, 100 mm on blocks) → checks the depth scale and fits the camera's `height_model` from the **same** shots (it already accepts several heights).
3. **Zone mapping:** a ~60 × 60 mm matte block, ~80 mm tall, placed at 5–9 spots across the tray. Each shot gives the block's image position (photo) and the zone where the distance drops (ToF). Fit the sensor-to-camera rotation and offset (or simply a homography per height), so every zone becomes a polygon in the undistorted image. With a 30 mm baseline the zone grid shifts by f·b/Z ≈ 168 px at 35 cm and 196 px at 30 cm, so the mapping must use **each zone's measured distance**, not a fixed overlay.
4. **Stereo variant:** the existing checkerboard shots, taken **with both cameras at once**, give the stereo calibration (`cv2.stereoCalibrate`). The height ladder checks it.

Validity follows the existing rules in `trellis_calib/profile.py`: `camera_moved`, refocus and so on invalidate it, and so does a new `depth_sensor_changed` event.

## 6. Desktop analysis plan

A new module, `desktop/trellis_depth/`, next to `trellis_segment`, writing to `DATA_DIR/_analysis/depth/`. It runs after segmentation and needs only the main `.venv` (numpy, OpenCV), so the GPU stays free for SAM 3.

### 6.1 Per frame

1. Load `<stem>.depth.npy`. Keep only frames with valid status; take the per-zone median over the N frames; reject zones with low signal or sigma > threshold.
2. **Reference:** subtract the empty-tray map, then remove common-mode drift using the reference zones (tray rim, or a fixed reference block of known height left in one corner zone for the whole run). Result: **height above soil per zone**, `h_zone`.
3. Project the zones into the undistorted image (§5.4) and intersect them with the **SAM 3 label image** (`masks/<day>/<stem>.png`).
4. *(Stereo)* Rectify the pair, compute disparity (OpenCV SGBM at half resolution; optionally a learned model on the GTX 1650), and convert to a **per-pixel height map** relative to the fitted soil plane.

### 6.2 Per plant

* **Plant height:**
  * ToF: the upper percentile of `h_zone` over zones whose **leaf fraction** f (mask pixels in the zone footprint / footprint) is ≥ 0.5, after un-mixing (§6.3).
  * Stereo: the 95th percentile of the height map inside the plant mask (canopy top), plus the median (mean leaf height).
* **Scale correction:** `px_per_mm = prof.px_per_mm(height_mm=h_plant)` (the existing pinhole height model), or directly f_px / (D − h). Then `area_mm2_corrected = area_px / px_per_mm²`. With stereo every pixel gets its own scale, which gives **true projected leaf area**. This fixes the README caveat that "mm² assume a flat scene at the height of the scale bar".
* **Flags:** `height_source` (tof | stereo | manual | none), `n_zones`, `leaf_fraction`, `mixed_zone`, `ref_drift_mm`, plus the existing `touching`/`merged`.

### 6.3 Un-mixing leaf and soil in a ToF zone

A zone reports roughly a signal-weighted mean: d ≈ w·d_leaf + (1 − w)·d_soil, with w = f·ρ_leaf / (f·ρ_leaf + (1 − f)·ρ_soil). Take f from the mask, d_soil from the reference map, and the reflectance ratio ρ_leaf/ρ_soil from the sensor's per-zone signal rate (or fit it once against side-view ground truth). Solve for d_leaf. This is a **model, not a datasheet promise**; it must be validated (§8.2). Without it, use only zones with f ≥ 0.7.

### 6.4 Outputs

| File | Content |
|---|---|
| `depth_frames/<day>/<stem>.json` | Per-zone heights, validity, reference drift, plane |
| `canopy/<day>/<stem>.npy` | Canopy height map (8×8 resampled to a tray grid, or dense from stereo) |
| `plant_height.csv` | `timestamp_utc, plant_id, cell, height_mm, height_p50_mm, height_source, n_zones, leaf_fraction, px_per_mm_used, area_mm2_corrected, flags` |
| `summary` additions | Daily median height, **height growth rate (mm/day)**, relative height growth rate, time to reach X mm |
| `tray_height.csv` | Whole-tray mean/median canopy height per frame and per day (the most robust ToF product) |

### 6.5 Dashboard (Plants tab)

* **Height over time per plant** (line per plant, colour by genotype/treatment), with a toggle for **dh/dt (mm/day)** and the daily-median band.
* **Canopy height map** on the frame: semi-transparent zone squares (ToF) or a heatmap (stereo), with the existing time scrubber.
* **Area: flat-scale vs height-corrected** for each plant, showing how much the old `area_mm2` overestimated as plants grew.
* **QC strip:** reference-block residual (should be flat), sensor temperature vs reference drift, valid-zone count, and the gaps where depth failed.
* **Validation view:** side-view ruler heights as points on top of the depth curves.

## 7. Optional BOM (live-checked 15-12-2026)

Prices incl. VAT. "Landed" = item + the shop's NL shipping if ordered alone. Kiwi: from €4.22 within NL, free from €149.99 (product page). **DigiKey NL: €25 below €75, free from €75** (the page does not say whether the threshold is incl. VAT). These are **not** in the base totals.

### 7a. Recommended add-ons

| Option | Part | Part no. | € | Where (in stock 15-12-2026) | Landed NL, 1 unit | 5 units | Notes |
|---|---|---|---|---|---|---|---|
| **Primary: stereo** | Raspberry Pi **Camera Module 3 Wide** (2nd camera) | SC1224 (Kiwi KW-3092) | 38.71 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-3-wide-11241) ("60 piece(s) in stock") | **€0 extra shipping** inside the base Kiwi order (alone: +€4.22) | 193.55, free shipping (Kiwi order > €149.99) | Same module as camera 0, so the stereo pair is matched |
| **Primary: stereo** | Camera cable Standard–Mini **200 mm** (2nd) | SC1892 (Kiwi KW-3231) | 1.15 | [Kiwi](https://www.kiwi-electronics.com/en/raspberry-pi-camera-cable-standard-mini-200mm-11588) ("121 piece(s) in stock") | in the same order | 5.75 | Second fold path in the stereo body |
| | | | **39.86** | | **€39.86** | **€199.30** (€39.86/unit) | |
| **Budget: ToF** | ST **VL53L5CX-SATEL** (VL53L5CX 8×8 breakout, 3.3 V, flying leads) | VL53L5CX-SATEL (DK 497-VL53L5CX-SATEL-ND) | 25.24 | [DigiKey NL](https://www.digikey.nl/en/products/detail/stmicroelectronics/VL53L5CX-SATEL/14552430) ("In-Stock: 473"; limit 20 per 30 days) | **€50.24** (+€25 DigiKey shipping below €75) | 126.20, free shipping (≥ €75) = **€25.24/unit** | One unit alone is shipping-dominated: order 3 (€75.72) to cross the free-shipping line, or bundle with other DigiKey parts. Pimoroni's `vl53l5cx-python` (ST's ULD over I2C) should drive any L5CX at the default address; confirm on the SATEL board **(test)**. |
| **Budget: ToF** | Female–female jumper wires, 10–15 cm, 4–6 wires | generic | ~2 | stock unverified, no link (most labs have them) | — | — | 3V3, GND, SDA, SCL, (LPn, I2C_RST). Kiwi's in-stock Seeed "Grove & Qwiic/STEMMA QT to male/female jumper" set (€2.53) suits Qwiic boards only, not the SATEL leads. |

### 7b. Alternatives checked (not recommended, or for the 1 m HQ setup)

| Part | Part no. | € | Where (in stock 15-12-2026) | Landed NL, 1 unit | Why not / when |
|---|---|---|---|---|---|
| ST **SATEL-VL53L8** (VL53L8CX) | DK 497-SATEL-VL53L8-ND | 36.64 | [DigiKey NL](https://www.digikey.nl/en/products/detail/stmicroelectronics/SATEL-VL53L8/18110499) ("In-Stock: 175") | €61.64 | **Pick this one for the 1 m HQ setup** (best ambient-light range). The board's chip is marked VL53L8CA and runs as L8CX with the L8CX firmware (DigiKey forum). Driver work is bigger than for the L5CX. |
| ST **SATEL-VL53L7** (VL53L7CX, 90° diag.) | DK 497-SATEL-VL53L7-ND | 23.60 | [DigiKey NL](https://www.digikey.nl/en/products/detail/stmicroelectronics/SATEL-VL53L7/26810596) ("In-Stock: 77") | €48.60 | Covers more of the tray at 35 cm, but its range drops to 0.25–0.5 m on grey targets under 5 klux. The older SKU SATEL-VL53L7CX is obsolete. Pololu 3418 (L7CX carrier with regulator) is listed in stock as a DigiKey Marketplace item (187, ships from Pololu), but no EUR price is shown and shipping is separate, so it has no link. |
| ams **TMF8828_EVM_EB_SHIELD** (Arduino shield) | DK 4991-TMF8828_EVM_EB_SHIELD-ND | 76.58 | [DigiKey NL](https://www.digikey.nl/en/products/detail/ams-osram-usa-inc/TMF8828-EVM-EB-SHIELD/25863853) ("In-Stock: 10") | €76.58 (free shipping ≥ €75) | Uno-sized eval shield: won't fit the case; little Pi support. (TMF882X-EVM €377.65, 9 in stock: lab eval kit only.) |
| SparkFun Qwiic Mini dToF **TMF8821** | 19451 | 17.74 | [DigiKey NL](https://www.digikey.nl/en/products/detail/sparkfun-electronics/19451/16399027) ("In-Stock: 45") | €42.74 | TMF8821 is **3×3/4×4 only**, not 8×8: 70–90 mm zones at 35 cm. Not a TMF8828 substitute. |
| Adafruit **VL53L4CX** STEMMA QT | 5425 | 16.63 | [DigiKey NL](https://www.digikey.nl/en/products/detail/adafruit-industries-llc/5425/16499347) ("In-Stock: 242") | €41.63 | Single 18° spot (11 cm at 35 cm): one number for ~1 cell. |
| VL53L1X breakout with optical cover (unbranded) | TinyTronics 006727 | 7.25 | [TinyTronics](https://www.tinytronics.nl/en/sensors/distance/vl53l1x-time-of-flight-tof-distance-sensor-with-optical-cover) ("50+ pieces in stock") | €7.25 + TinyTronics shipping (not checked) | Single 27° spot (17 cm at 35 cm): a crude tray index only. Also: Adafruit 3967 €16.63 at DigiKey NL (596 in stock). Pimoroni PIM-373 at Kiwi: out of stock. |
| Benewake **TFmini-S** lidar | TFMINI-S | 71.63 | [Reichelt NL](https://www.reichelt.com/nl/en/shop/product/benewake_tfmini-s_lidar_12_m-287742) ("in stock, delivery within 2 - 3 business days") | ≈ €78.58 (+ from €6.95) | **±6 cm**: the wrong accuracy class for seedlings. TFmini Plus €79.72, same verdict. |
| Benewake **TF-Luna** | — | — | **⚠ no in-stock source found (checked 15-12-2026)** at the allowed shops (Mouser pages did not load) | — | ±6 cm, 2° spot: not suitable anyway |
| **Arducam ToF camera B0410** (240 × 180, CSI) | B0410 | 56.90 | **⚠ not in stock**: Welectron "orderable", delivery ca. 5 weeks; no other allowed shop lists it | — | ±2 cm (far mode, 4 m) / ±4 cm (near mode, 2 m) *(Arducam)*; 62.8° × 37.9°; minimum distance not stated; **3.5 W, and Arducam asks for a ≥ 5 V/4 A supply, more than the base 15 W (3 A) PSU**. Pi 5 is listed as supported on Bookworm in the current Arducam docs (older pages disagree). The newer Arducam **RGBD ToF "T2"** (B0556/B0548, VGA ToF + 16 MP RGB, 0.2 m minimum, "1 %" accuracy) uses **both** CSI ports and was not found at any allowed shop. |
| Intel **RealSense D405** (USB stereo) | 99ACXC | 399.77 | [DigiKey NL](https://www.digikey.nl/en/products/detail/realsense/99ACXC/16056868) ("In-Stock: 184") | €399.77 (free shipping) | Optimised for 7–50 cm, so it fits the 35 cm geometry well, but it costs ~2.7× the whole base build. Reference only. |

**Not available at allowed shops:** the Pimoroni VL53L5CX breakout (PIM622) and SparkFun SEN-18642 (DigiKey NL: 0 in stock, expected 25-01-2027). Kiwi, TinyTronics, Welectron and Reichelt NL list **no** 8×8 ToF board. Conrad NL (HTTP 403) and Mouser NL (pages did not load) could not be checked. BerryBase was not used.

## 8. Recommendation, prototype plan and effort

### 8.1 Recommendation

| | What | Cost (1 unit, landed) | Gives | Doesn't give |
|---|---|---|---|---|
| **Primary** | **Stereo: second Camera Module 3 Wide on CSI1** + 200 mm cable, ~30–45 mm baseline | **€39.86** in the base Kiwi order (no extra shipping) | Per-plant height ~1–3 mm *(est.)*, a dense canopy map, **per-pixel scale correction** of leaf area, no IR emitter | Night readings; it is the largest job (L) and needs a new case body |
| **Budget** | **VL53L5CX 8×8 ToF** (ST VL53L5CX-SATEL) + jumper wires | **€25.24 + €25 shipping = €50.24** alone; ~€27 per unit when 3+ ship together from DigiKey (free from €75) | Whole-tray and per-cell canopy rise (±2–5 mm *(est.)*), coarse per-plant height once plants fill a zone, night-time ranging, an independent cross-check | Early-seedling height; per-plant mm accuracy |
| **Baseline (€0)** | Side-view ruler photos 2×/week + the existing `height_model` fed with those heights + optional monocular-depth ranking | €0 | Ground truth, and an immediate fix for the area scale on measured days | Continuous data |

**Is a multizone ToF worth it for 20 seedlings at 35 cm?** Only as a **canopy-level** instrument. Its zones are 3–5× larger than a young seedling and it blends leaf with soil, so it cannot do what the lab really wants (per-plant mm). The software baseline costs nothing and gives better per-plant numbers on the days it is done. ToF earns its place when the lab wants **continuous whole-tray canopy height, day and night, from week 2 onward**, or as a quick first experiment, because it is a one-day bench test (§8.2). For per-plant growth curves from day 1, go to stereo.

At **1 m (HQ)** the picture changes: every 8×8 sensor has about one zone per tray cell, and stereo with the single-case baseline is too coarse. There, a VL53L8CX (best ambient performance) for **per-cell** canopy height is the sensible add-on.

### 8.2 Prototype plan

**Phase 0 (€0, 1 day): is depth needed at all?** On the next run, take side-view photos twice a week (phone on a stand at canopy height, a vertical ruler and a matte backdrop behind each row). Feed the heights into `height_model` and recompute `area_mm2`. If the corrected-vs-flat area differs by more than ~5 %, depth data pays off.

**Phase 1: ToF bench test (budget option, 2–3 days, ~€50).**

* **Rig:** the camera at 35 cm over a flat matte board; the ToF board taped beside the lens, no case changes.
* **Known-height targets:** a stack of 10 mm blocks (or LEGO bricks, 9.6 mm each) at 0, 10, 20, 50, 100, 150 mm; a ruler upright in the frame for the photo truth.
* **Tests:**
  * T1: accuracy and noise per zone with 16-frame averaging, on matte white and on wet potting soil.
  * T2: drift over 24 h with a fixed target (temperature logged).
  * T3: **leaf blending**: a 30 × 30 mm piece of real leaf (or green paper, then a real leaf) at 50 mm above soil, covering 25 %, 50 % and 100 % of one zone.
  * T4: 940 nm in the live view and in a photo with the sequencing turned off (worst case).
  * T5: then **one real tray for a week**, with side-view photos every 2 days as ground truth.
* **Pass criteria:**
  * T1: block heights recovered within **±3 mm** (mean of a capture) and σ ≤ 2 mm.
  * T2: drift after reference correction ≤ 2 mm over 24 h.
  * T3: un-mixed leaf height within ±30 % at 50 % cover.
  * T4: nothing visible in photos.
  * T5: whole-tray daily median within ±3 mm of the side-view mean, and per-plant heights within ±10 mm for plants ≥ 5 cm across.

**Phase 2: stereo bench test (primary option, ~1 week, €39.86).**

* **Rig:** a printed flat bar holding two CM3 Wides 35 mm apart (and a 45 mm hole pair), connected to both Pi 5 ports, the same height and targets. Stereo-calibrate with the existing 9×6 checkerboard. Capture with a small script; no service changes yet.
* **Tests:** S1 block ladder; S2 24 h drift; S3 real seedlings at cotyledon, 2-leaf and 4-leaf stages; S4 RAM (`free -m`) and capture time with two cameras on the 1 GB Pi.
* **Pass criteria:**
  * S1: block heights within **±1.5 mm**.
  * S2: drift ≤ 1 mm relative to the soil plane.
  * S3: ≥ 80 % of the mask pixels get a valid disparity at the 2-leaf stage, and plant heights within **±2 mm** of side-view truth.
  * S4: no OOM; the second capture finishes within 3 s.

**Phase 3:** only after a pass, do the case variant, the capture-service integration, the wizard step and `trellis_depth`. Then run a full 3-week run with side views as validation.

### 8.3 Effort (rough, one developer)

| Work | ToF (budget) | Stereo (primary) |
|---|---|---|
| Bench test (§8.2) | 2–3 days | 4–5 days |
| Device: driver module, config, sidecar block, `depth.csv`/`.npy`, migration, tests | 3–4 days | 5–7 days (two-camera capture touches camera, config, capture, web and gallery; see PI5_FEATURES #13) |
| Case variant (scad parameter, aperture, bosses, test prints) | 1–2 days | 4–6 days (second camera, second ribbon fold) |
| Calibration-wizard step + `trellis_calib` | 2 days | 3–4 days |
| Desktop `trellis_depth` + segment/summary columns | 4–5 days | 6–8 days |
| Dashboard views | 2–3 days | 2–3 days |
| Validation run (3 weeks, mostly waiting) | ~1 day of analysis | ~2 days of analysis |
| **Total hands-on** | **~2.5–3.5 weeks** | **~5–7 weeks** |
| Software baseline | ~1–2 days (protocol + feeding manual heights into `height_model` and the area correction) | |

## 9. Open questions and things to test by hand

1. **Leaf blending and NIR transmission** (T3): how far a thin seedling leaf drags the ToF reading toward the soil. Nothing in the datasheets covers this.
2. **Temperature drift of the L5CX/L8CX** (only the L4CX's 1.3 mm/°C is published) and whether restart-per-capture removes it (T2).
3. **Stereo matching on smooth cotyledons** at 0.19 mm/px under diffuse grow light (S3). If it fails, a faint projected texture would need an extra light, which is not recommended.
4. **Exact SATEL board mounting holes and size**, measured on arrival, before the case parameter is drawn.
5. **CM3 IR-cut transmission at 940 nm**: no published curve above 700 nm (T4).
6. **The Arducam ToF camera's minimum distance and real repeatability at 35 cm.** Arducam states ±2–4 cm and no minimum distance. It also needs a ≥ 4 A supply and was not in stock (§7b). If it ever showed mm-class repeatability after averaging, it would compete with stereo for the second CSI port.
7. **DigiKey's €75 free-shipping threshold**: incl. or excl. VAT; check in the cart (no account or personal details needed to see the shipping estimate).
8. **Wi-Fi hotspot range** with jumper wires near the antenna corner.
9. **1 GB RAM with two cameras configured** (S4).
10. **Monocular depth on our frames:** a 2-day desktop experiment (Depth Anything V2 Small/Base, or newer releases such as Video Depth Anything for temporal stability) against the block ladder. It costs nothing, so it is worth trying even if the result is likely "relative only".
11. **Whether the lab's dark-period protocols accept** 1 s of 940 nm per 10 min at night (only if night ranging is ever enabled).

## 10. Sources

* ST **VL53L5CX** datasheet DS13754 Rev 2: FoV 45° × 45° (63° diag.), exclusion zone 55.5° × 61°, 940 nm, I2C ≤ 1 MHz at 0x52, current, accuracy tables (8×8 @15 Hz: ±5 % dark, 8–11 % at 5 klux; 2.7 σ), histogram immunity to cover-glass crosstalk beyond 60 cm. <https://cdn.sparkfun.com/assets/6/e/3/0/6/vl53l5cx-datasheet.pdf>
* ST **VL53L7CX** datasheet DS13865 Rev 6: 8×8 accuracy ±5–6 % dark, ±9–14 % at 5 klux; max range 8×8. <https://www.pololu.com/file/0J1992/vl53l7cx.pdf>; FoV 60° × 60° (90° diag.): <https://www.st.com/resource/en/data_brief/vl53l7cx.pdf>
* ST **VL53L8CX** datasheet DS14161 Rev 12: 65° diag., 1.8 V + 3.3 V, I2C/SPI, 8×8 accuracy ±5 % dark / ±5–8 % at 5 klux, +1–2 % for assembly tilt. <https://www.st.com/resource/en/datasheet/vl53l8cx.pdf>
* ST **VL53L4CX** datasheet DS13805 Rev 2: 18° FoV, ±3–5 % > 110 mm, temperature drift 1.3 mm/°C with self-calibration on start. <https://cdn.sparkfun.com/assets/6/c/7/6/0/VL53L4CX_datasheet.pdf>
* Multi-target separation: ST community (UM3109, VL53L8CX ~600 mm; VL53L4CX ~80 cm; VL53L3CX ~70 cm). <https://community.st.com/imaging-sensors-49/vl53l4cx-dealing-cleverly-with-multiple-object-ranging-155207>, <https://community.st.com/imaging-sensors-49/is-it-possible-to-increase-multi-target-distance-resolution-on-vl53l3cx-149763>
* ams OSRAM **TMF8828** product page (8×8, up to 63° diag., 10–5000 mm, ±5 %, 2.7–3.5 V, eval kits) and the **TMF8829** link (up to 48 × 32 zones, 80°, 11 m, SPI/I3C). <https://ams-osram.com/products/sensor-solutions/direct-time-of-flight-sensors-dtof/ams-tmf8828-88>
* ST VL53L8CX Linux driver **STSW-IMG042**. <https://www.st.com/en/embedded-software/stsw-img042.html>; CircuitPython VL53L5CX/L8CX driver: <https://pypi.org/project/circuitpython-vl53lxcx/>
* Raspberry Pi Camera Module 3 documentation (IR-cut in standard/Wide, none in NoIR). <https://www.raspberrypi.com/documentation/accessories/camera-module-3.html>; HQ/GS IR-cut curve: <https://pip-assets.raspberrypi.com/categories/810-raspberry-pi-global-shutter-camera/documents/RP-008148-DS-1-camera-extended-spectral-sensitivity.pdf>
* Arducam ToF camera spec page (B0410: 240 × 180, ±2/±4 cm, 62.8° × 37.9°, 940 nm, 3.5 W, ≥ 5 V/4 A, Pi 5 on Bookworm) and the RGBD ToF "T2". <https://arducam-doc.pages.dev/Raspberry-Pi-Camera/Tof-camera/TOF-Camera>
* Shop pages: see the links in §7 (all opened 15-12-2026).
* Project files: `hardware/case/README.md` and `trellis_case.scad` (front-wall geometry, Wi-Fi keep-out, vents, label space), `hardware/BOM.md` (prices, shops, storage maths), `device/trellis_cam/capture.py` (capture flow, sidecar, migration), `desktop/trellis_segment/README.md`, `desktop/trellis_calib/scale.py` and `INTEGRATION.md` (pinhole height model), `docs/ideas/PI5_FEATURES.md` #13 (second camera).

## 11. Mounting distance and depth sensing (note added 15-12-2026)

The camera may hang anywhere from 0.35 to 2 m above the tray: a CM3 Wide for the prototype, an HQ with a lens matched to the height for production. See [MOUNTING_DISTANCE.md](MOUNTING_DISTANCE.md). This changes three of the conclusions above.

**1. Stereo needs a wider baseline above ~1 m.**
- The depth error grows with the **square** of the distance: δZ = Z² · δd / (f · B).
- In the table below, f is 1964 px for the CM3 Wide (as in §3.2) and 10 323 px for the HQ + 16 mm lens. δd is the matching error, 0.25–1 px.

| Z | CM3 Wide, B = 35 mm | CM3 Wide, B = 100 mm | CM3 Wide, B = 150 mm | HQ + 16 mm, B = 100 mm | HQ + 16 mm, B = 150 mm |
|---|---|---|---|---|---|
| 0.35 m | 0.45–1.8 mm | 0.16–0.62 mm | 0.10–0.42 mm | – | – |
| 1 m | 3.6–15 mm | 1.3–5.1 mm | 0.85–3.4 mm | – | – |
| 1.5 m | 8.2–33 mm | 2.9–11 mm | 1.9–7.6 mm | – | – |
| 2 m | 15–58 mm | 5.1–20 mm | 3.4–14 mm | 0.97–3.9 mm | 0.65–2.6 mm |

**What the stereo numbers mean:**
- The **35 mm in-case baseline** works only below ~0.5 m.
- **At 1–2 m**, per-plant millimetre heights need **two cameras 100–150 mm apart on a rigid external bar**.
  - With the CM3 Wide that still gives 3–14 mm at 2 m: canopy-level only.
  - With two HQs and long lenses it gives ~1–4 mm, but it doubles the most expensive part.
- **A wider baseline has costs:**
  - The two views overlap less at short range.
  - There are more occlusions between leaves.
  - Thermal drift of the bar becomes a real concern, so measure against the soil in the same frame (§3.2).

**2. ToF zones get bigger.**
- An 8×8 zone is D × 0.104 wide (45° sensors) or D × 0.144 (VL53L7CX).
  - At 45°: **104 mm at 1 m, 155 mm at 1.5 m, 207 mm at 2 m**.
  - At 2 m the 53 × 27 cm tray covers only ~3 zones of a 45° sensor.
- The **±5 %** accuracy becomes **±50 mm at 1 m and ±100 mm at 2 m** per reading.
- The VL53L7CX's range under ambient light (0.25–0.5 m at 5 klux) rules it out.
- **Above ~1 m a multizone ToF gives at best a whole-tray canopy index.**

**3. Unchanged:**
- **The side-view ruler method** (the implemented zero-cost baseline) is independent of the camera height. It stays the ground truth at any distance.
- **Less height correction is needed when the camera is far away.** A plant h mm above the soil is over-measured in area by (D / (D − h))². For a 5 cm plant that is +36 % at 35 cm, +11 % at 1 m and +5 % at 2 m.
  - So the height correction matters most for the close-up Wide.
  - The wizard now records D as `experiment.camera_height_mm`.
