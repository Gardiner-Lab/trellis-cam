# Trellis Cam: calibration guide

This guide is for plant researchers and technicians who run one or more Trellis cameras (Raspberry Pi 5 + Camera Module 3; the prototype uses the **Camera Module 3 Wide**, top-down at 30–40 cm) in growth rooms or greenhouses. It explains how to set the cameras up so that images stay **comparable over weeks, between cameras and between experiments**. (The older Pi Zero 2 W build works too, but it cannot save RAW.)

- To build the camera, install the software and connect a phone to it, see [BUILD.md](BUILD.md). This guide assumes you can open the web UI at `http://10.42.0.1` and have run the **setup wizard** (`/setup`, [USER_MANUAL.md §5](USER_MANUAL.md#5-first-time-setup-with-the-setup-wizard)).
- The step-by-step phone and desktop procedure is the **calibration wizard** (`/calibrate`) plus `python -m trellis_calib` (sections 5, 6 and 10, and [USER_MANUAL.md §10](USER_MANUAL.md#10-measurement-calibration)). This guide explains the background and the checks.
- Labels in **bold** are the exact button and field names in the phone web UI. Names in `code` are configuration keys in `config.yaml` (by default `~/trellis/config.yaml` on the Pi) or columns in the data files.
- Printable targets (a checkerboard and scale bars) are in [`docs/calibration/`](calibration/TARGETS.md).
- Anything this guide could not confirm in the software, or that depends on lab conditions, is marked **(unverified)**.

---

## Contents

1. [Principles](#1-principles)
2. [Before you calibrate](#2-before-you-calibrate)
3. [Framing and focus](#3-framing-and-focus)
4. [Exposure and white balance](#4-exposure-and-white-balance) (including the automatic adjustment modes, 4.6)
5. [Colour reference](#5-colour-reference)
6. [Spatial scale and lens distortion](#6-spatial-scale-and-lens-distortion)
7. [Dark-skip thresholds](#7-dark-skip-thresholds)
8. [Clock and timestamps](#8-clock-and-timestamps)
9. [Several cameras](#9-several-cameras)
10. [Sign-off, weekly checks and recalibration](#10-sign-off-weekly-checks-and-recalibration)
11. [Troubleshooting](#11-troubleshooting)
- [Appendix A: per-experiment log template](#appendix-a-per-experiment-log-template)
- [Appendix B: where each value is recorded](#appendix-b-where-each-value-is-recorded)

---

## 1. Principles

### 1.1 Why lock the settings

Before setup, the camera runs in **auto** mode for exposure, white balance and focus (`camera.exposure.mode`, `camera.white_balance.mode` and `camera.focus.mode` are all `auto`). The setup wizard's **Set colour & lock** step (or **Calibrate & lock**) locks them, and the automatic-adjustment defaults then keep white balance and exposure **locked** and re-run focus once a day (section 4.6). Full auto suits snapshots but not research:

| Auto feature | What goes wrong over a long experiment |
|---|---|
| Auto exposure | As leaves cover bright soil or a white pot, the camera brightens the whole picture to compensate. Leaf brightness then changes because the *scene* changed, not the leaf. |
| Auto white balance | The camera re-guesses the light colour every frame. As the image gets greener, it shifts colours to "correct" the green, which skews greenness and senescence measures. |
| Autofocus (`auto` = one AF cycle before every photo, `continuous`) | Focus can land on a different leaf, the pot or the background from one frame to the next. Changing focus also changes the magnification slightly ("focus breathing"), so mm-per-pixel isn't constant. |

**Why it matters:** with everything locked, a change in the pixels is a change in the plant or the light, not in the camera.

### 1.2 What "calibrated" means for Trellis

A camera is calibrated for an experiment when all of the following are true:

1. **Settings locked.** Exposure, white balance and focus are all **manual**, with known values. **Set colour & lock** (setup wizard) or **Calibrate & lock** does this in one step (section 4). For mm measurements, focus stays locked too (**Lock focus for measurement**, section 6.3).
2. **Geometry fixed and documented.** The mount is rigid, and the distance, angle and field of view are recorded. The calibration wizard's scale and checkerboard shots are taken at plant depth, and `trellis_calib` reports the profile as **valid** (sections 6 and 10).
3. **Colour reference captured.** A colour chart shot from the calibration wizard, a card in the frame, or reference shots on a schedule (section 5).
4. **Clock verified.** The Pi clock matches true time and the right time zone (section 8).
5. **Dark-skip thresholds checked** against real lights-on and lights-off readings, or dark-skip is turned off (section 7).
6. **Everything written down** in the experiment log (Appendix A).

**What it does not mean.** The JPEGs are processed images. The camera's processing (tone curve, colour matrix, sharpening, noise reduction) is fixed by the libcamera tuning for the IMX708. It is the same for every frame, but JPEG pixel values are **not linear** with light intensity and are not reflectance. Locking makes frames *consistent*. A colour card (section 5) and the `trellis_calib` profile let you make them *quantitatively comparable*.

**RAW (DNG).** With **Save RAW (DNG)** on (`camera.raw.enabled`, `every_n: 1` = every photo; the recommended research setting, needs a Pi with ≥ 1 GB RAM), each photo also gets a linear sensor `.dng` next to the JPEG. The DNG is the **first frame** of an averaging burst, not the average. It records the white balance the camera used as `AsShotNeutral`, and the sidecar records the same neutral (`auto_adjust.as_shot_neutral`, CSV columns `asshot_neutral_r` / `asshot_neutral_b`), so white balance can be redone later without loss (section 4.6). At ~24 MB per DNG, a 3-week run at 10-minute intervals needs ~83–94 GB: use a 256 GB USB stick ([BOM.md §6a](../hardware/BOM.md)).

### 1.3 What to record per experiment

Keep one log per experiment and camera. Use the template in [Appendix A](#appendix-a-per-experiment-log-template). At minimum record:

- **Camera ID** (`camera_id`; it appears in every filename), the physical unit label, and the hotspot name.
- **Position:** room, bench/shelf, view (top-down or side), distance from lens to pot rim/bench, angle, and a photo of the setup.
- **Plants:** IDs and their positions in the frame.
- **Lighting:** fixture type, photoperiod, dimming or ramp schedule, and the light level at plant height if you have a meter.
- **Camera settings after Calibrate & lock:** exposure time, analogue gain, red and blue gains, lens position, interval, active hours, dark-skip thresholds.
- **Reference shots:** colour card and scale marker, with the file names or times.
- **Events:** recalibration, camera bumped, lens cleaned, lights changed, plants moved. Also add these as dashboard notes (section 10.4).

---

## 2. Before you calibrate

Work through this list before you press **Calibrate & lock**.

1. **Remove the lens protective film.** New Camera Module 3 units have a clear film on the lens (BUILD.md section 3.3). *Why: the film causes haze and soft images that look like bad focus.*
2. **Clean the lens or window.** Use a dry microfibre cloth or lens tissue. If the case has an acrylic window, don't use alcohol on it, because alcohol can craze acrylic. *Why: dust and fingerprints lower contrast and add flare around bright leaves.*
3. **Mount the camera rigidly.**
   - Tighten the GoPro-style M5 thumbscrew **finger-tight plus a ¼ turn** (no more: the printed lugs can crack) and fix the mount to something that won't be touched during watering.
   - Avoid flexible gooseneck or "magic" arms for runs longer than a day, because they creep and sag over hours, especially when warm.
   - Tie the power cable down so its weight doesn't pull on the camera.
   - Mark the mount position with tape or a paint pen and photograph it, so you can put it back exactly after maintenance.

   *Why: even a 1 mm shift moves the image by many pixels and breaks frame-to-frame comparison. The desktop renderer can stabilise small shifts in videos, but your measurements should come from the original photos.*
4. **Set the lighting to the normal "lights on" state** for the experiment. Use the main photoperiod level, not a dawn or dusk ramp, and turn off room lights that won't normally be on. *Why: Calibrate & lock measures the light that is present at that moment.*
5. **Let the camera warm up.** The camera runs continuously once the service starts, so its sensor heats up after power-on and then levels off. Wait **at least 30 minutes after power-on (unverified figure; check it as described below)**, and longer if the camera came from a colder or drier room.
   - **Check the warm-up:** take a **Capture now** every few minutes. Download **captures.csv** from the **Status** tab and look at the `sensor_temperature` column. Calibrate once it stops rising. The same value is in each photo's sidecar as `SensorTemperature`, and in the dashboard's **Sensor temperature** chart.
   - *Why: the sensor's noise and black level depend on temperature. A cold camera in a humid room can also fog.*
6. **Check the image orientation.** By default both **Flip horizontally** and **Flip vertically** are on (the image is rotated 180°), because the Trellis Cam case mounts the camera upside down. For an upright camera (for example without the case), turn both off in **Settings**, then **Save settings**. Don't change the flips after calibration: they change the image geometry.
7. **Pause the schedule during setup (optional).** Tap **Pause schedule** so that half-calibrated frames don't end up in the dataset, and **Resume schedule** when you sign off (section 10.1).
   - Note that setup shots from **Capture now** are saved in the same dataset. They are marked `trigger = manual` in `captures.csv` and the sidecar, but the renderer and dashboard include them.
   - Either do the setup before the official start date and then filter by date when you render (**From (local date)** / `--start`), or record their times in the log.

---

## 3. Framing and focus

### 3.1 Framing

1. On the **Live** tab, tap **Start live view**. Tap **Grid** to show a 3x3 grid and **Full screen** for a bigger view.
   - Live view stops when you leave the tab or lock the phone, and after 10 minutes. Tap **Start live view** again if it stops.
2. Frame for the **end** of the experiment, not the start. Leave room for the plant to grow upward and outward, and keep the plant away from the frame edges, where any lens distortion is strongest.
3. Keep the colour card and scale marker positions in view (sections 5 and 6), clear of where leaves will grow.
4. For top-down views, align the grid lines with the bench or tray edges, so that the camera is square to the bench and the scale is even across the frame.

*Why: you can crop later but can't un-crop. A tilted camera gives a scale that varies across the image.*

### 3.2 Distance and resolution

| | Camera Module 3 standard | Camera Module 3 Wide |
|---|---|---|
| Minimum focus distance | 10 cm | 5 cm |
| Field of view at 30 cm | ~39 x 22 cm | ~74 x 40 cm |
| Approx. resolution at 30 cm | ~0.085 mm/pixel | ~0.16 mm/pixel |
| Distortion | Low | Strong barrel distortion at the edges |

Figures are from [hardware/BOM.md](../hardware/BOM.md), section 2. Resolution scales with distance: at 60 cm the standard module gives about 0.17 mm/pixel.

### 3.3 Lens position in dioptres

The **Lens position (dioptres = 1 / distance in m)** field in **Settings → Focus** (`camera.focus.lens_position`) sets the focus distance:

```
lens_position = 1 / distance_in_metres        distance_in_metres = 1 / lens_position
```

| Lens position | Focus distance |
|---|---|
| 0 | infinity |
| 1.0 | 1 m |
| 2.0 | 50 cm (the default) |
| 3.33 | 30 cm |
| 5.0 | 20 cm |
| 10.0 | 10 cm (standard module's closest focus) |

The **Settings** page shows the equivalent distance under the field (for example "≈ 50 cm"). The phone form accepts 0 to 15. The camera's dioptre scale is a factory approximation, so treat it as a starting point and confirm the result with a test photo (section 3.5). **(unverified: the absolute accuracy of the dioptre scale on individual units)**

### 3.4 Where to focus when the plant will grow

Depth of field (the zone that looks sharp) is **roughly constant when measured in dioptres**, whatever the distance. Theoretical estimates (unverified on hardware):

| Module | Sharp zone around the lens position, for pixel-level measurement | For viewing timelapse videos |
|---|---|---|
| Standard (4.74 mm, f/1.8) | about ±0.2 dioptres | about ±0.4 dioptres |
| Wide (2.75 mm, f/2.2) | about ±0.8 dioptres | wider |

(These assume a blur circle of 2 pixels for measurement and about 3.5 pixels for viewing.)

What ±0.2 dioptres means for the standard module:

| Focused at | Sharp from ... to ... (approx.) | Depth |
|---|---|---|
| 30 cm (3.33) | 28 - 32 cm | ~4 cm |
| 50 cm (2.0) | 45 - 56 cm | ~11 cm |
| 75 cm (1.33) | 64 - 90 cm | ~26 cm |
| 100 cm (1.0) | 82 - 128 cm | ~46 cm |

**Procedure:**

1. Estimate the **nearest** and **farthest** plant parts you care about over the **whole experiment**, as distances from the lens:
   - **Top-down camera:** the far point is the current canopy, or the soil if early growth matters. The near point is the expected canopy height at the end.
   - **Side view:** the plant grows across the frame rather than toward the lens. The near and far points are the leaves closest to and farthest from the camera, either side of the stem or pot centre.
2. Convert both to dioptres (1 / metres) and focus at the **midpoint in dioptres**:

   ```
   lens_position = (1/near_m + 1/far_m) / 2
   ```
3. If the dioptre span (1/near − 1/far) is **larger than about 0.4** (standard module), not everything can be sharp. Either:
   - **move the camera farther away** and crop later, which shrinks the span quickly (see the example), or
   - choose which part of the experiment matters most and focus for that.

**Example (top-down, standard module).** The lens is 50 cm above the pot rim. The canopy is 5 cm above the rim now (45 cm from the lens = 2.22 dpt) and is expected to reach 20 cm (30 cm from the lens = 3.33 dpt).

- The span is 1.11 dpt, too large. Focusing on today's canopy would blur the final plant.
- Raise the camera to 100 cm above the rim: the canopy goes from 95 cm (1.05 dpt) to 80 cm (1.25 dpt). The span is 0.20 dpt, which fits. Set lens position 1.15 (≈ 87 cm). The cost is coarser resolution, about 0.25 mm/pixel instead of about 0.1.

> **Plants growing toward the camera:** focus somewhat **nearer** than today's canopy, toward where the canopy will be, **not beyond it**. Focusing beyond the current canopy only helps when the subject will move *away* from the lens, which is rare.

### 3.5 Setting and verifying focus

1. Put the plant (or a stand-in at the planned focus distance) at the **centre of the frame**.
   - **Calibrate & lock** runs a single autofocus cycle, and libcamera's default autofocus area is the central part of the frame **(unverified for every libcamera version)**.
   - Trellis has no setting to choose the autofocus area.
2. Run **Calibrate & lock** (section 4.1). This also sets **Focus → Mode** to **manual** with the measured lens position.
3. If you calculated a different lens position in 3.4:
   - go to **Settings → Focus**, keep Mode on **manual**, type the value into **Lens position**, and tap **Save settings**.
   - Note that running **Calibrate & lock** again will overwrite it.
4. **Check sharpness on a full-resolution photo, not on live view.** Live view is a 1280x720 preview and can't show fine focus errors.
   - Tap **Capture now**.
   - On the **Status** tab, tap the **Last capture** picture. It opens the full 4608x2592 JPEG in the browser.
   - Pinch-zoom to leaf edges, veins and trichomes at the near and far ends of the plant.
5. **Bracket if in doubt.** Take three photos at lens position −0.2, as set, and +0.2, saving the setting before each **Capture now**. Compare them zoomed in and keep the sharpest.
   - On a PC, the dashboard's **Compare** tab (**Side by side** or **Swipe**) makes this easier.
6. Write the final **Lens position** in the log.

---

## 4. Exposure and white balance

### 4.1 Calibrate & lock workflow

**What the button does** (from `capture.py` / `camera.py`):

- It switches exposure, white balance and focus to auto.
- It runs one autofocus cycle and lets the camera adjust for about 2 seconds.
- It then reads the camera's values: exposure time, analogue gain, red/blue colour gains and lens position.
- It saves them as **manual** settings (`camera.exposure`, `camera.white_balance` and `camera.focus`, each with `mode: manual`).
- Analogue gain is never set below 1.0.

The confirmation dialog reminds you: *"Make sure the scene is lit as it normally will be."*

**Procedure:**

1. Complete section 2 (lights in the normal state, camera warmed up, framing done).
2. Make sure the frame shows a **typical** scene. If the colour card or white labels are in view, that's fine. Avoid unusual objects, such as a hand or a white sheet, that will not be there during the experiment.
3. Tap **Capture now** once with the settings still on auto. The bottom of the **Settings** tab then shows *"Last photo used: exposure … µs, gain …, colour gains …, lens …"*. Note these auto values for comparison.
4. **Status** tab → **Calibrate & lock** → confirm. Wait for *"Settings calibrated and locked."*
5. Open **Settings** and check that:
   - **Exposure → Mode** is `manual`, with an **Exposure time (µs)** and **Analogue gain** close to the auto values from step 3.
   - **White balance → Mode** is `manual`, with **Red gain** and **Blue gain** filled in.
   - **Focus → Mode** is `manual`, with a sensible **Lens position**. The "≈ … cm" hint should roughly match your tape-measured distance.
6. Tap **Capture now** again, then open the full-resolution **Last capture** and check it (section 4.2).
7. Write all locked values in the log.

**Why it matters:** these values now apply to every frame. The sidecar JSON of each photo stores both the requested settings (`settings`) and what the camera actually used (`metadata`: `ExposureTime`, `AnalogueGain`, `DigitalGain`, `ColourGains`, `LensPosition`), so you can prove later that nothing changed.

> **Tip:** the reported `ExposureTime` can differ from the requested value by a few microseconds, because the sensor works in whole line periods. `DigitalGain` is not one of the settings Trellis locks. Under manual exposure it should stay at or very near 1.0 **(unverified)**. Check the sidecar of a test frame.

### 4.2 Check for clipping

Trellis has no histogram. Check clipping by eye on a full-resolution test frame:

1. Open the **Last capture** at full resolution and zoom in on the **brightest things that matter**: white pots, labels, the white patch of the colour card, and shiny or pale leaves under the lamps.
2. **Blown highlights** look pure white and flat, with no texture. If leaves or the card's white patch are blown, that information is lost in every frame for the rest of the experiment.
3. If you can open the image on a PC (for example in ImageJ/Fiji), measure the white card patch. Aim for roughly **200-240** in each channel (out of 255) and never 255. Pale leaves should be well below 255.
4. **If highlights clip:**
   - in **Settings → Exposure**, keep Mode **manual**,
   - lower **Exposure time (µs)** by about 25%,
   - tap **Save settings**, take a **Capture now** and check again.
5. **If the image is too dark** (shadows black and noisy): raise **Exposure time (µs)** first, and raise **Analogue gain** only if needed. Gain adds noise. Under grow lights a gain near 1-2 is usually possible.

To change exposure time without changing brightness, keep **exposure time × analogue gain** constant.

**White references need headroom.** A white card or a PTFE tab (90–98 % reflectance) clips at a normal exposure, and a clipped channel makes white balance impossible. An 18 % grey card sits at ~160/255 with ~1.5 EV of headroom. If you use a white reference in view (section 5), give it **about 1 EV of headroom**: lower the exposure for it (`bounded_exposure.target` ≈ 70–80 in bounded mode), or shade it with an opaque black hood. The camera's patch measurement (`refpatch`) drops clipped pixels and reports `headroom_ev`; a channel clipped in more than half the patch makes the reading unusable. Details: [grey_reference/README.md §3](calibration/grey_reference/README.md#3-brightness-18--grey-light-mid-grey-or-white).

**Mains flicker (unverified for your fixtures):**

- Many LED drivers and fluorescent tubes flicker at twice the mains frequency.
- If frames vary in brightness from shot to shot under locked settings, or show horizontal bands, set the exposure time to a **multiple of 10,000 µs** (50 Hz mains, Europe) or of **8,333 µs** (60 Hz mains), and adjust the gain to keep the product the same.
- The default of 20,000 µs is already a multiple of 10 ms.

After any manual change, re-check the dark-skip thresholds (section 7), because brightness depends on exposure.

### 4.3 Dimmable or variable lights

- **Ramped lights (sunrise and sunset simulation):**
  - Calibrate at the **full** photoperiod level. Ramp frames will be darker. That's correct: the data reflects the real light.
  - To leave ramp frames out, use **Only capture between these local times** (`schedule.active_hours`) on the camera, or `--hours` / **Only hours** when rendering.
- **Spectrum changes (far-red end-of-day, blue/red treatments):**
  - Locked white balance makes these show up as colour shifts. That's usually what you want, since it's real, but don't compare colour across the spectrum phases without correcting with a colour card shot under each phase.
- **Light level changed on purpose mid-experiment** (new treatment): see section 10.4 on recalibrating, and log the change.

### 4.4 When not to lock exposure: daylight greenhouses

Daylight changes in brightness by a factor of 100 or more (overcast versus sun) and also changes colour through the day. A single locked exposure will blow out at noon or be nearly black at dusk.

| Strategy | How | Trade-off |
|---|---|---|
| **A. Hybrid (recommended for daylight)** | Run **Calibrate & lock** around midday. Then in **Settings** set **Exposure → Mode** back to `auto` and **Save settings**. White balance and focus stay locked. | Images stay usable all day. Brightness is no longer directly comparable, but each sidecar records `ExposureTime` and `AnalogueGain`, so you can normalise afterwards. Locked white balance keeps colours consistent but shows real daylight colour changes. A colour card **in every frame** is strongly recommended. |
| **B. Locked, short window** | Lock everything at a representative time. Capture only in a fixed window with **Only capture between these local times**, for example 11:00-13:00. | Most consistent, but fewer frames, and cloud cover still changes brightness. |
| **C. All auto** | Leave everything on auto. | Pleasant videos, but the weakest for measurement. Only suitable for qualitative work. |

Always keep **focus** locked (**manual**), even in a greenhouse.

### 4.5 Deflicker when rendering videos

The desktop renderer (`python -m trellis_render`, or **Deflicker** in the dashboard's **Render** tab) can even out brightness and colour between frames for **viewing**:

| `--deflicker` | What it does | Use for |
|---|---|---|
| `smooth` (default) | Scales each frame's red, green and blue channels toward a rolling median of nearby frames (`--deflicker-window`, default 15 frames). Removes frame-to-frame flicker but keeps slow changes, like day/night and gradual greening. | Most videos, including daylight. |
| `flat` | Scales every frame toward the median of the **whole** dataset. Removes slow brightness and colour trends as well. | Presentation videos under unstable light. **It partly hides real colour changes**, such as yellowing or greening. |
| `off` | No correction. | Faithful videos of locked-setting data. |

> **Important:** deflicker works on whole-frame colour averages (gains limited to 0.5-2×), so the growing plant itself affects the correction. Rendered videos are also stabilised, resized and re-compressed. **Always measure from the original JPEGs, never from rendered video frames.**

### 4.6 Automatic adjustment modes

**Settings → Automatic adjustment** (`camera.auto_adjust`, logic in `device/trellis_cam/autoadjust.py`) decides what may change after setup. Every change happens **between** photos (never inside an averaging burst), is logged in `events.csv` (`auto_adjust`, `auto_adjust_daily`) and is written to the next photo's sidecar (`auto_adjust` block) and `captures.csv` (`wb_mode`, `exposure_mode`, `focus_mode`, `auto_adjust_changes`, …).

| Part | Modes (default first) | What happens |
|---|---|---|
| **White balance** | **locked**, daily, reference, auto | **locked:** set once by **Set colour & lock**, then fixed. **daily:** re-measured once a day a few minutes after lights-on, then fixed for the day. **reference** (advanced): the gains are steered so a permanent grey card / PTFE tab in a marked box stays neutral (section 5). **auto:** re-guessed every photo; not for research, the UI warns. |
| **Exposure** | **locked**, daily, bounded | **bounded:** brightness is nudged toward a target luma (`bounded_exposure.target`, default 110) in small steps (≤ 0.5 EV, ±0.15 EV deadband, 2 frames in a row), exposure time first, then gain, within min/max bounds and a 1 % highlight-clipping limit. |
| **Focus** | **daily**, locked | **daily:** one autofocus cycle after lights-on, then fixed (ignored on cameras without autofocus, such as the HQ). A **focus-drift** warning (`focus_drift` event) is logged when sharpness falls ~30 % below the reference for 3 photos. |

**Bounded exposure: normalise before you compare brightness.** In bounded (or daily) exposure mode, pixel brightness is **not** comparable between photos. Each sidecar records `ExposureTime` and `AnalogueGain`. To compare, scale linear values by a reference exposure: `relative_signal = linear_value × (E_ref × G_ref) / (E × G)`. Linearise the JPEG first (the sRGB curve is only an approximation of the camera's tone curve), or better, use the DNG, which is linear. Locked exposure avoids the problem.

**RAW re-white-balance from the as-shot neutral.** With RAW on, every DNG carries the camera's `AsShotNeutral`, and the sidecar records the same value (`auto_adjust.as_shot_neutral` = [1/red gain, 1, 1/blue gain]; in reference mode this is the neutral derived from the patch, i.e. the "ideal" gains). A RAW processor (RawTherapee, darktable, `rawpy`) that uses the camera / as-shot white balance therefore reproduces the camera's colour. To re-balance a whole run to one neutral, set the same white balance on every DNG, for example the as-shot neutral of the reference frame or a neutral picked on the grey card. Trellis has no built-in RAW pipeline yet: `trellis_calib` fits its colour matrix on the JPEGs, and the renderer has **no `--wb-from-sidecar` option (not implemented)**.

> **Measurement calibration and daily focus.** Each daily autofocus can move the lens and so change mm per pixel and the distortion model. For mm measurements, set **Focus** to **locked** (the calibration wizard's **Lock focus for measurement** button does this; section 6.3).

---

## 5. Colour reference

### 5.0 White-balance options: which one do I need?

Pick one in the setup wizard (step "Set colour & lock") or in **Settings → Automatic adjustment → White balance (colour)**. Most experiments need option 1. Full guide, including the printed holder and PTFE tab: [calibration/grey_reference/README.md](calibration/grey_reference/README.md).

| Option | What is in the frame | Effort | Use it when |
|---|---|---|---|
| **1. Lock at setup (default)** | Nothing | One tap: **Set colour & lock** (`white_balance: locked`) | Fixed lights, comparing plants *within* one experiment. Colours are consistent but not "true". |
| **2. Quick card at setup** | A grey card or PTFE tab held in view for that one shot, then removed | +30 s; tick "A grey or white card is under the camera" | You want a true neutral at the start, or several cameras to match. The camera finds the card near the image centre without markers. |
| **3. Daily** | Nothing | None after setup (`white_balance: daily`) | The light changes slowly: daylight in a greenhouse, lamp ageing, a new photoperiod. |
| **4. Permanent reference (advanced)** | A spectrally flat card in a printed holder, in **every** photo | Print the holder, place it, keep it clean (`white_balance: reference`, **Set reference patch**) | You **measure colour** under mixed or changing light, or want per-frame correction later from RAW. Mind the white-reference headroom (section 4.2). |

Because RAW is saved on every photo (section 1.2), white balance can always be redone later from the DNGs (section 4.6), so option 1 is enough for most work. A **colour chart** (below) is a separate step: it corrects all colours, not just the neutral, and is part of the calibration wizard.

### 5.1 Which card

[hardware/BOM.md](../hardware/BOM.md) (section 3, "Optional extras") recommends a **Calibrite ColorChecker Classic Mini** (24 patches, about 6.4 x 10.8 cm). For wider scenes, a full-size ColorChecker Classic or a Datacolor SpyderCheckr 24 works. A plain 18% grey card is enough to check exposure and white balance, but not for full colour correction. **Printed DIY charts are not colour-accurate.**

### 5.2 Placement: permanent card in the frame (best for daylight and long runs)

For a permanent **grey / PTFE reference** that the camera itself keeps neutral (option 4), follow [grey_reference/README.md](calibration/grey_reference/README.md) instead. For a full colour chart left in view:

1. Put the card **at plant depth** (the same distance from the lens as the plants), facing the camera, in a corner where leaves **won't grow over it** later.
2. Make sure it is lit by **the same light as the plants**: not in shade and not under a different lamp.
3. **Avoid glare:**
   - Tilt the card slightly, about 10-20°, so that reflections of the lamps don't go straight into the lens.
   - Zoom into a full-resolution frame and check that no patch shows a whitish sheen. Glare is most visible on the black and dark patches.
4. Fix it in place with a clip or holder and mark its position. It must not move during the experiment.
5. Check that the white patch isn't clipped (section 4.2), and that each patch is at least about 20 x 20 pixels in the image.
6. **Fading:** strong grow lights fade the card over weeks. Swap in a fresh card or compare against a stored reference card at intervals, and store cards in the dark when they're not in use.

### 5.3 Placement: separate reference shots (when there's no room in the frame)

1. Make a holder or tape marks so the card always goes in **the same place, at plant depth and at the same angle**.
2. At the **start**, **weekly**, and at the **end** of the experiment, and after any change to lights or camera:
   - place the card,
   - tap **Capture now**,
   - remove the card.
3. Write the time in the log. These photos are marked `trigger = manual` in `captures.csv` and in the sidecar, which makes them easy to find.
4. Take the reference shot **during the normal lights-on period**, under the same light as the scheduled frames.

### 5.4 Using the card later

**Built in: the calibration wizard.** Step 3 (**Colour chart**) of `/calibrate` takes a chart shot at plant height. `python -m trellis_calib` detects the chart, fits a colour-correction matrix (after the flat field, if one was taken) on the linearised JPEG values, and reports the mean colour error **ΔE2000 before → after** in `report.html`. The renderer applies it with `--colour-correct` (section 6.4). Other tools remain useful for checks and for charts taken outside the wizard:

- **Check:** measure the six neutral (grey) patches in ImageJ/Fiji. With locked settings, their values should stay the same over the experiment, and the R, G and B values should be close to each other. Drift points to lamp ageing, a fading card, a changed setting or a dirty lens.
- **Correct:** fit a colour-correction transform from the 24 patches to their reference values, and apply it to the plant images. Tools that can do this include:
  - [PlantCV](https://plantcv.readthedocs.io/) (colour card detection and colour correction functions),
  - [colour-science](https://www.colour-science.org/) with `colour-checker-detection` (Python),
  - OpenCV's contrib `mcc` module (ColorChecker detection).
- JPEG values are not linear (section 1.2). Use a correction method that handles this, such as a polynomial or root-polynomial fit or linearising first, and validate it on patches that you leave out of the fit.

---

## 6. Spatial scale and lens distortion

Scale (mm per pixel), lens distortion, the colour chart, the flat field and an optional reference patch are measured together by the **calibration wizard** on the phone and computed by **`trellis_calib`** on the desktop. The camera only takes tagged calibration shots; the maths runs on the PC. The click-by-click version is [USER_MANUAL.md §10](USER_MANUAL.md#10-measurement-calibration).

**When:** once per installation (per camera, height and focus), after the setup wizard and before the experiment starts, and again whenever the profile becomes invalid (section 10.3).

### 6.1 The calibration wizard (`/calibrate`)

Open **Status → Measurement calibration**, or `http://10.42.0.1/calibrate`. You need the printed scale bar ([`calibration/scale_bars_120mm_A4.svg`](calibration/scale_bars_120mm_A4.svg)) and checkerboard ([`calibration/checkerboard_9x6_25mm_A4.svg`](calibration/checkerboard_9x6_25mm_A4.svg), glued flat on rigid board), both printed at **100 % / actual size** and **measured with a steel ruler** ([TARGETS.md](calibration/TARGETS.md)). These A4 targets suit the typical heights (CM3 Wide at 30–40 cm, HQ with a matched lens at 1–2 m). With the CM3 Wide above about 1 m, use the **A3/A2 targets** (300 / 420 mm scale bar, 35 / 50 mm checkerboard): the wizard suggests the size from the camera height entered in the setup wizard. See [TARGETS.md](calibration/TARGETS.md) and [MOUNTING_DISTANCE.md](research/MOUNTING_DISTANCE.md). Optional: a colour chart, a matte white or light-grey sheet that covers the tray, and the lens cap. Turn RAW on (the page offers **Turn RAW on**).

| Step | What to do | Why |
|---|---|---|
| **1. Scale** | Enter the measured bar length. Lay the bar flat at **canopy height** near the centre; take the scale shot. Optionally a second shot at **soil level** (with its height above the soil). | px/mm at plant depth; two heights let the scale follow plant growth (parallax). |
| **2. Lens distortion** | Enter the measured square size (10 squares = 250 mm). Take **10–20** checkerboard shots at plant distance, covering every zone of the frame, including the corners, tilted up to 30–45°. All 9 × 6 inner corners visible and sharp. The **Zone checklist** shows the coverage. | Essential for the **Wide** module (strong barrel distortion). |
| **3. Colour chart** | Chart at plant height, lit like the plants, tilted 10–20°; white patch not clipped. | Colour-correction matrix (section 5.4). |
| **4. Flat field** | 2–3 shots of a uniform matte sheet, shifted a little each time; optional dark frame with the lens covered. | Vignetting and uneven light. |
| **5. Reference patch** | Optional: mark a permanent grey card / PTFE tab, **Use as auto-adjust reference**. | White-balance option 4 (section 5.0). |
| **6. Summary** | **Finish session**, download the session ZIP (**ZIP with DNG** includes the RAW files). | |

Calibration shots go to `<data>/_calibration/<session_id>/` (sidecar `trigger: "calibration"`, plus `session.json`) on the active medium (USB stick or SD card). They never appear in the gallery, the day ZIPs, the timelapse or the analysis: the renderer, the dashboard and `trellis_segment` skip `_calibration/` (and `_analysis/`).

### 6.2 Computing the profile (`python -m trellis_calib`)

Copy the session (or the whole data folder) to the PC so that `_calibration/<session>/` sits next to the day folders and `events.csv`. From the `desktop` folder:

```
python -m trellis_calib "<data>/_calibration/<session_id>"     # compute the profile + report.html
python -m trellis_calib "<data>" --status                       # list sessions and their validity
```

It writes `calibration_profile.json`, `calibration_profile.npz` (flat field, camera matrix, distortion, colour matrix) and **`report.html`** into the session folder. Options: `--square-mm` / `--bar-mm` (override the measured sizes), `--model standard|rational|fisheye` (force a distortion model; by default the best cross-validated one is chosen), `--alpha` (undistort crop, 0–1, default 0.5), `--events`, `--no-report`. The dashboard has the same tools at `http://127.0.0.1:8090/calib/` (browse shots, click scale points or chart corners, exclude bad shots, compute, open the report).

**Read `report.html` before you trust the profile.** Acceptance limits:

| Step | Pass | Warn | Notes |
|---|---|---|---|
| Distortion | reprojection **RMS ≤ 0.5 px** and frame coverage ≥ 75 % | RMS ≤ 1.0 px, coverage ≥ 50 % | Above that: blurred or badly detected shots. Outlier views are dropped once automatically; exclude more on `/calib/` and recompute. The report also shows how straight the board lines are after undistortion. |
| Scale | shots at the same height agree | they disagree (tray tilted, bar not flat) | Without a distortion step, px/mm is only valid near where the bar lay. Check px/mm against a ruler in an undistorted frame. |
| Colour | ΔE2000 falls clearly after correction | — | The best of several models is kept. Under red/blue LEDs the correction is only exact for colours like the chart's. |
| Session | focus **manual** during the whole session | focus not locked, or settings changed during the session | See the focus-lock advice below. |

### 6.3 Lock focus for measurement

The distortion model and mm per pixel are only valid at the **lens position** they were measured at. Automatic adjustment's default **daily** focus (section 4.6) re-runs autofocus every day, and each refocus can invalidate the profile. When a finished calibration exists and focus is still on daily, the wizard and the **Status** tab show a warning with a **Lock focus for measurement** button. Tap it (it sets automatic adjustment's focus to **locked** and logs a `calibration_focus_lock` event), or set **Settings → Automatic adjustment → Focus: locked** yourself, **before** the calibration session. `trellis_calib` warns in the report if focus was not locked during the session.

### 6.4 Using the profile

- **Renderer:** `python -m trellis_render <data> --calibration auto --undistort --colour-correct --flat-field` (`--calibration` takes `auto` = the newest profile in `<data>/_calibration/`, or a profile / session path). It prints the validity, the warnings and any frames shot at a different lens position (flagged, not dropped).
- **Plant analysis** (`trellis_segment`): today it takes mm per pixel from `scale.json` (a line drawn in the dashboard) and otherwise reports pixels; it does **not** read the `trellis_calib` profile yet (planned, see `desktop/trellis_calib/INTEGRATION.md`). For mm² on Wide images, put the `report.html` px/mm into the scale, and keep plants away from the strongly distorted corners.
- **Python:** `trellis_calib.load_profile`, `apply`, `check_validity` (see `desktop/trellis_calib/INTEGRATION.md`).

### 6.5 Perspective: the scale is only valid at the bar's depth

Image size is inversely proportional to distance from the lens:

- An object 10 % closer to the lens than the bar appears about 10 % longer and about 21 % larger in area. At the Wide's 30–40 cm this matters a lot: 5 cm of canopy growth is a 12–17 % scale change.
- Take the second scale shot at soil level, so the profile can interpolate by height (`px_per_mm(height_mm)`), or correct each object by its distance (scale × distance / bar distance).

**Keep the scale valid:** don't change the focus (6.3), measure on the original JPEGs (or the renderer's undistorted frames, not stabilised/cropped videos), and repeat the session if the camera is moved or bumped.

### 6.6 Manual method (without the wizard)

Still possible, for example for old data: measure the scale bar in ImageJ/Fiji (*Analyze → Set Scale*, `mm_per_pixel = measured_length_mm / length_in_pixels`), and calibrate distortion with OpenCV (`findChessboardCorners` with pattern (9, 6), `cornerSubPix`, `calibrateCamera`, RMS below ~0.5 px, `undistort` before measuring). Calibrate each camera unit separately.

---

## 7. Dark-skip thresholds

### 7.1 How dark-skip works (from `capture.py`)

- **When the check runs:** with **Skip scheduled photos when it's dark (lights off)** on (`schedule.skip_dark.enabled`, **on by default**), the camera checks every **scheduled** photo after taking it.
- **When a photo counts as dark:** if **either** of these is true:
  - **Min. brightness (0–255)** (`schedule.skip_dark.min_brightness`, default **10**): the frame's mean brightness is below this value, **or**
  - **Min. light (lux)** (`schedule.skip_dark.min_lux`, default **5**): the camera's lux estimate (`Lux`) is below this value.
- **What happens to a dark photo:** it is **deleted, not saved**, and one row is added to `skipped.csv` in the data folder (`timestamp_utc`, `timestamp_local`, `reason`, `brightness`, `lux`, `exposure_time_us`, `analogue_gain`).
- **Manual shots:** a **Capture now** photo is **never** skipped, but it still updates the **Light (last frame)** reading on the **Status** tab. That's how you measure the thresholds.

**Locked vs auto exposure:**

- **Locked exposure (manual):** when the lights go off, the image goes nearly black, so **brightness** is the dependable test.
- **Auto exposure:** in the dark, the camera raises the exposure and brightens the picture, so brightness may stay above the threshold. The **lux** estimate is what catches darkness here.
- The lux value is the camera's own rough estimate. It depends on the light spectrum, so treat it as relative, not as a calibrated lux-meter reading **(unverified accuracy under horticultural LEDs)**.

### 7.2 Procedure

Do this **after** Calibrate & lock, because brightness depends on exposure.

1. **Lights on:** tap **Capture now**. On **Status**, read **Light (last frame)**: "brightness *B_on*, *L_on* lux". The same reading appears under the dark-skip fields in **Settings**. Write it down.
2. **Lights off** (the real night state: include indicator LEDs, corridor light through windows, night-break lighting): tap **Capture now** again and write down *B_off* and *L_off*.
3. Also check the **dimmest frame you want to keep**, such as the start of a dawn ramp or an overcast morning in a greenhouse, if that applies.
4. Choose each threshold **well above the lights-off reading and well below the dimmest frame you want to keep**. A practical rule is about 3× the lights-off reading, and no more than half the dimmest wanted reading.
   - *Example:* B_off = 2, B_on = 95 → **Min. brightness** 8-10 (the default of 10 is fine). L_off = 0.3, L_on = 300 → **Min. light (lux)** 2-5.
5. **To disable one test**, set it to **0** (nothing is below 0). For example, if the lux estimate proves unreliable under your LEDs but you use locked exposure, set **Min. light (lux)** to 0 and rely on brightness.
6. Tap **Save settings**.
7. **Verify after the first night:**
   - **Status → Skipped (dark)** should show a count and "last …" time that match the lights-off period.
   - `skipped.csv` (in the data folder; copy it with the photos, see BUILD.md section 7) lists every skipped slot and its reason.
   - The dashboard shows these periods as **lights off (skipped)**.

> **When in doubt, turn dark-skip off.** A wrongly skipped frame is gone for good. If you have enough storage (Status → **Disk free**), keep every frame and drop dark frames later with `--min-brightness` (default 10) or **Drop darker than (luma)** in the dashboard's Render tab.

---

## 8. Clock and timestamps

**Why it matters:** growth rates, light-schedule alignment and comparisons between cameras all depend on correct timestamps. Photos are taken at wall-clock-aligned slots: with a 600 s interval, at hh:00, hh:10, hh:20 and so on. Cameras with the same interval therefore shoot **at the same moments**, as long as their clocks agree.

### 8.1 How Trellis keeps time

- The Pi 5 has a **built-in real-time clock (RTC)**, but it only keeps time through a power cut with the optional **RTC battery** fitted. In hotspot mode the Pi has no internet, so it can't sync with NTP either.
- **Phone sync.** Each time you open the web UI, the page compares the Pi's clock with your phone. If the Pi isn't NTP-synced and is more than 5 s off, the page sets the Pi's clock from the phone and shows a notice. **Your phone's own time must be correct**, so use automatic network time on the phone.
- **RTC battery (recommended for long experiments).** The official rechargeable RTC battery on J5 "BAT" (see BOM.md section 3, BUILD.md section 3.6, and `install.sh --rtc`, which turns on trickle charging) keeps time through power cuts. When the phone sets the clock, the time is also written to the RTC. (The Pi Zero 2 W build needs a DS3231 board instead.)
- **Without the battery,** after a power cut the Pi restarts from the last saved time, which is wrong, until a phone connects and corrects it. Photos taken in between have wrong timestamps.

### 8.2 Verification

1. **Status → Pi clock** should match your phone within a few seconds.
   - "(not NTP synced)" is **normal** in hotspot mode. It only means the time didn't come from the internet.
   - A red clock error means the clock could not be fixed. Don't start the experiment until it's resolved.
2. **Time zone:** check **Status → Last capture → Pi local time**. It shows the offset, for example `+01:00`. It must be your local time zone.
   - Active hours and the daily folder names use the Pi's local time. File names always use UTC (the `Z` in `trellis-01_20260501T070000Z.jpg`).
   - Trellis can't change the time zone. It's set when the SD card is flashed (BUILD.md section 4, "Locale settings") and can be checked with `timedatectl` on the Pi.
3. **Test the clock against a known event:** switch a light or hold up the phone's clock in view, take a **Capture now**, and compare the visible time with the photo's timestamp.
4. **After any power cut,** open the web UI promptly so the clock is checked. With an RTC, check it anyway.
5. **Each sidecar records** `timestamp_utc`, `timestamp_local`, `timestamp_unix` and `ntp_synced` (true / false / null). In hotspot mode `ntp_synced` is usually `false` even when the time is correct, so rely on your own checks recorded in the log.

---

## 9. Several cameras

### 9.1 Camera IDs and labelling

- **Camera ID** (`camera_id`): 1-64 characters of letters, digits, `.`, `_` and `-`, starting with a letter or digit. It goes into every filename.
- Use a **consistent scheme** that is unique per camera **and** experiment, for example `exp07-cam03` or `gh2-bench4-cam03`.
- Put a **physical label** with the same ID on the case and the mount.
- The hotspot name defaults to `Trellis-<camera_id>` when the hotspot is set up. Changing the Camera ID later doesn't rename the hotspot (the name is only set when `hotspot.sh up` runs), so record both names.
- Start each experiment with a **new Camera ID or a fresh data folder / SD card**, so that datasets don't mix. The renderer and dashboard read all photos in a folder, whatever their ID.

### 9.2 Same settings on every camera

There is no "copy settings" button. Two approaches:

| Approach | How | When |
|---|---|---|
| **Calibrate each camera in place** | Run Calibrate & lock on each camera, in its own position, under the experiment lighting. Check each one's exposure for clipping (section 4.2). | Cameras see different light levels or scenes. Each camera is correctly exposed. Differences between cameras are then corrected with the colour card. |
| **Copy one reference camera's values** | Calibrate one camera. Then, on each other camera's **Settings** tab, set Exposure, White balance and Focus to **manual**, type the same **Exposure time (µs)**, **Analogue gain**, **Red gain** and **Blue gain**, set its own **Lens position** for its distance, and tap **Save settings**. | Cameras see the same lighting at similar intensity, and you want identical settings. Still check each camera for clipping. |

Also set the same **Interval (seconds)**, active hours, **JPEG quality** and dark-skip thresholds on every camera, so their frames line up in time.

Technicians comfortable with SSH can copy `config.yaml` (default `~/trellis/config.yaml`) between Pis, **edit `camera_id`** (and `lens_position` if the distance differs), and restart the service with `sudo systemctl restart trellis-cam`.

**Identical settings don't mean identical images.** Sensors, lenses and the exact light at each position vary a little from unit to unit.

### 9.3 Cross-camera check

1. Under the experiment lighting, place **the same colour card** at plant depth in front of each camera in turn, and take a **Capture now** on each. Record the times.
2. Compare the neutral patches between cameras (section 5.4). Expect small differences. Large differences point to different light at that position, a wrong setting, or a dirty lens.
3. For quantitative comparison between cameras, apply a **per-camera** colour correction from these shots.
4. If you also need the same scale on every camera, photograph the scale marker on each one (section 6.1), and record mm/pixel per camera.

---

## 10. Sign-off, weekly checks and recalibration

### 10.1 Calibration sign-off checklist

Tick every item before data collection starts. Keep the completed list with the log.

- [ ] Lens film removed, lens or window clean
- [ ] Camera rigidly mounted; thumbscrew tight; cable strain-relieved; position marked and photographed
- [ ] Camera warmed up (sensor temperature stable)
- [ ] Lighting in the normal lights-on state during calibration
- [ ] Framing allows for the plant's final size; colour card and scale marker positions clear of growth
- [ ] **Calibrate & lock** done; Settings shows **manual** for Exposure, White balance and Focus; values logged
- [ ] Lens position checked or adjusted for expected growth (section 3.4); full-res test frame sharp at the near and far points
- [ ] No clipping on white pots, labels, the card's white patch or pale leaves
- [ ] White-balance option chosen (section 5.0); colour reference shot taken, or card fixed in frame without glare
- [ ] **Focus locked for measurement** (automatic adjustment Focus: **locked**) before the calibration session
- [ ] Calibration wizard session finished (scale at canopy height, 10–20 checkerboard shots covering the corners; Wide module: required)
- [ ] `python -m trellis_calib` run; `report.html` checked: distortion RMS ≤ 0.5 px, px/mm checked against a ruler, ΔE reduced, validity **valid**; mm/pixel and distance logged
- [ ] Dark-skip thresholds set from measured on/off readings, or dark-skip off
- [ ] **Pi clock** matches the phone; time zone correct; RTC battery fitted (recommended)
- [ ] **Camera ID** set and unique; physical label matches
- [ ] Interval, active hours, JPEG quality, averaging and RAW set (and identical across cameras)
- [ ] **Storage** is enough for the planned duration: USB stick plugged in (256 GB for a 3-week run with RAW on every photo, ~83–94 GB; JPEG only ~0.5–1 GB/day), no storage alert on the camera page (see BOM.md section 6)
- [ ] Schedule running: **Scheduled capture enabled** is on and the button reads **Pause schedule**
- [ ] Experiment start time written down; setup photos identified

Signed: ____________ Date/time: ____________

### 10.2 Weekly checks

| Check | How | Why |
|---|---|---|
| **Settings unchanged** | Dashboard (`python -m trellis_dashboard <library>`): the **Exposure time**, **Analogue gain**, **Colour gain R**, **Colour gain B** and **Lens position** charts should be **flat lines**. Or check those columns in `captures.csv` (downloadable on the **Status** tab). | Any step means a setting changed, through recalibration or someone using Settings. |
| **Focus drift** | Open this week's full-res frame and zoom in at the same spot as in the sign-off frame. Or use the dashboard **Compare** tab (**Side by side** / **Swipe**). | Lens position is fixed in software, but heat, knocks and plant growth can still soften the image. |
| **Camera bumped or creeping** | Dashboard **Compare** with **Difference** or **Blend** between the first frame and a recent frame: static objects (bench edges, labels, the colour card) should line up. For numbers, render with `--report` (or from the dashboard **Render** tab), then pick the report in the chart toolbar (or **Use report in charts** on **Videos**) to see **Stabilization offset (px)** (`dx`, `dy`, also `angle_deg` and `align` in the CSV). | A sudden step in dx/dy means a bump. A slow drift means mount creep. As a rule of thumb **(unverified)**, investigate steps of more than about 5-10 px at full resolution. Many `rekey` or `failed` alignments mean the scene changed a lot. |
| **Lens fogging** | Look at early-morning frames after lights-on: haze, low contrast, a glow around bright areas. The dashboard **Mean brightness (camera)** and **Brightness (luma)** charts may show a bump at lights-on. | Common in humid rooms. Use silica gel in the case (BOM.md) and avoid moving the camera between rooms of different temperature. |
| **Colour reference** | Take the weekly card shot (section 5.3), or check the in-frame card for fading, glare and dirt. | Detects lamp ageing and card fading. |
| **Light and temperature trend** | Dashboard **Lux** and **Sensor temperature** charts. | A lux change with locked settings points to a lighting change, which you should log. |
| **Gaps** | Dashboard gap badges (**gap**, **scheduled off**, **lights off (skipped)**). On the phone: **Status → Captures**, **Skipped (dark)**, and any **Error**. | Finds power cuts, wrong dark-skip settings and SD card problems early. |
| **Storage** | **Status → Disk free** and the USB card (days left). A **"USB stick nearly full"** (amber) or **"USB stick full"** / **"Storage full"** (red) banner appears on every page, and the same alert is in the Bluetooth status. With two sticks the camera switches to the other one when the first is full; RAW pauses ~2 GB before full; below `storage.min_free_mb` (default 500 MB) captures **stop**. | Swap or empty the stick before it fills up (**Eject USB stick** first). |
| **Calibration validity** | `python -m trellis_calib <data> --status` on a copy of the data. | Shows whether a move, refocus or settings change has invalidated the profile (section 10.3). |
| **Clock** | **Status → Pi clock** vs phone. | Catches drift and power-cut resets. |

### 10.3 When to recalibrate

Recalibrate only when you have to:

- Lighting changed (new lamps, a new intensity setpoint, or a new treatment) and frames now clip or are far too dark.
- The camera was moved, remounted or repaired.
- Focus is clearly off: change **only the Lens position** in **Settings** instead of running a full Calibrate & lock (see below).

**Calibrate & lock re-measures all three: exposure, white balance and focus.** If only one thing needs fixing, change just that field in **Settings** (Mode stays **manual**) and leave the other values as they were. **Set colour & lock** (and **Recalibrate now**) re-measure colour and brightness only, so they don't touch the measurement geometry.

**Measurement-calibration validity.** `trellis_calib` checks the profile against `events.csv` (`python -m trellis_calib <data> --status`, the report, and the renderer's console output):

| Event after the session | Effect on the profile |
|---|---|
| Camera moved or reframed (`camera_moved`, `camera_bumped`, `lens_changed`, `refocus`, `setup_reframe`, `calibration_invalidate`, …) | **invalid** from that moment: run a new calibration session |
| **Calibrate & lock** or the daily auto-adjust with focus, landing on a lens position more than **0.05 dioptres** from the calibrated one | **invalid** |
| Settings change of lens position, focus mode, resolution, flips, rotation, crop or zoom; auto-adjust changing focus | **invalid** |
| Exposure / white-balance relocks, colour settings | **warn** (colour step only; geometry stays valid) |
| `focus_drift` warning; profile older than 90 days | **warn** |

**Lens tolerance.** Each frame's sidecar `LensPosition` is compared with the calibrated one. Frames more than 0.05 dpt away are **flagged, not dropped** (the renderer lists them). Focus breathing changes the scale by roughly 0.02 % per 0.05 dpt on the Camera Module 3, so the tolerance catches real refocusing, not autofocus repeatability. The simple way to stay inside it is to lock focus for measurement (section 6.3).

### 10.4 Recording a recalibration (it creates a discontinuity)

Frames before and after a recalibration are **not directly comparable**. To handle this:

1. Before changing anything, take a **Capture now** with the colour card (and the scale marker if the focus or position changes).
2. Make the change, then take the same reference shots again immediately.
3. Write the time, the reason, and the old and new values in the log. The change also appears in `captures.csv` and in each sidecar's `settings` and `metadata`.
4. In the dashboard, select the first frame after the change, open **Notes**, then **Add note** (for example "Recalibrated: exposure 12000 → 9000 µs, reason: new LED panel"), and add a tag such as `recalibration`. Notes are stored in `annotations.json` inside the dataset and can be exported with **Export CSV**.
5. In analysis, treat the periods before and after the change as separate segments, and correct each one with its own colour reference.

---

## 11. Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Brightness or colour pumps from frame to frame | Exposure or white balance still on **auto**; lights flickering | Check that **Settings** shows **manual** for Exposure and White balance. Under LED/fluorescent flicker, use an exposure time that is a multiple of 10,000 µs (50 Hz) or 8,333 µs (60 Hz) (section 4.2). |
| Video flickers but the settings are locked | Real light changes (daylight, lamps cycling) | Expected. Render with `--deflicker smooth` (or `flat` for presentation videos only). Don't use rendered frames for measurement. |
| Calibrate & lock gives odd values (very long exposure, strange colours) | Scene not in its normal state (lights off or ramping, hand or bright object in view); camera not warmed up | Fix the scene and run **Calibrate & lock** again. Compare with the auto values shown under "Last photo used" in **Settings**. |
| "Calibration failed: …" | Camera busy or error | Wait a few seconds and retry. Check **Status → Error**. See BUILD.md troubleshooting. |
| Soft focus over the whole frame | Lens film still on; fogging; lens position wrong | Remove the film or dry the lens. Re-check the lens position against the measured distance (section 3.3). Bracket ±0.2 (section 3.5). |
| Sharp at the start, soft later | The plant grew out of the depth of field | Plan with section 3.4 (focus at the dioptre midpoint, or raise the camera). Adjust **only** the Lens position and log it as a discontinuity. |
| Autofocus picked the background or the pot | Plant not in the centre of the frame when calibrating | Recalibrate with the plant centred, or type the calculated **Lens position** by hand. |
| White pots or labels are pure white | Overexposed | Lower **Exposure time (µs)** about 25% and save (section 4.2). Consider covering white labels or pots with matte grey tape. |
| Photos missing at night (expected) or by day (not expected) | Dark-skip thresholds | Check **Status → Skipped (dark)** and `skipped.csv` reasons. Re-measure on/off readings and set the thresholds as in section 7.2. Set a test to 0 to disable it, or turn dark-skip off. |
| Dark frames still saved at night | Dark-skip off; thresholds too low; auto exposure brightening the dark scene and lux threshold 0 | Turn on **Skip scheduled photos when it's dark**. With auto exposure, keep a sensible **Min. light (lux)**. Or drop dark frames when rendering (`--min-brightness`). |
| Timestamps are hours off | Phone time wrong; Pi time zone wrong; power cut without an RTC | Check **Status → Pi clock** and **Pi local time** offset (section 8). Fit an RTC. Note the affected period in the log. |
| A slot was skipped right after the clock was set | Expected: a slot more than 60 s late after a clock jump is skipped | No action. Avoid clock corrections during critical periods. |
| Two cameras' frames aren't simultaneous | Different intervals, or clocks disagree | Use the same **Interval (seconds)** and verify both clocks. |
| Image shifts in the video; dx/dy step in the report | Camera bumped or mount creeping | Re-tighten, then realign to the marked position using a **Compare** blend against the first frame. Retake the scale and colour reference shots. Log it. |
| Hazy morning frames | Condensation on the lens or window | Silica gel in the case; let the camera acclimatise; avoid cold air blowing on the camera. |
| Colour card shows a whitish sheen | Specular glare | Tilt the card 10-20° away from the lamp reflection. Use a matte holder. |
| Colours differ between cameras with identical settings | Unit-to-unit variation; different light at each position | Expected to a degree. Use per-camera colour correction from the same card (section 9.3). |
| "Low disk space … capture skipped", **USB stick full** / **Storage full** banner | Stick or SD card full | Plug in an empty stick (with two sticks the camera switches by itself), or download and remove old data (BUILD.md section 7). Captures resume once free space is above `storage.min_free_mb`. |
| `trellis_calib` reports the profile **invalid** | Camera moved, refocused (e.g. daily autofocus) or a geometry setting changed after the session | Lock focus for measurement (6.3) and take a new calibration session. Frames before the event stay covered. |
| Distortion RMS above 0.5 px in `report.html` | Blurred, curved or badly detected checkerboard shots; too few corner shots | Exclude the worst shots on the dashboard's `/calib/` page and recompute, or retake with the board flat and sharp, covering every zone. |

---

## Appendix A: per-experiment log template

Copy this into your lab notebook or a spreadsheet: one sheet per camera per experiment.

```
EXPERIMENT ............................  PI / operator ......................
Camera ID (camera_id) .................  Unit label ......... Hotspot name ..........
Camera module: standard / wide           RTC fitted: yes / no
Location: room ........ bench/shelf ........ view: top-down / side
Lens-to-pot-rim distance ...... cm   angle ...... °   setup photo file ................
Plants (ID -> position in frame) .................................................

LIGHTING: fixture ............ photoperiod ..... - .....  ramp: none / ..... min
          intensity at plant height ............ (PPFD / lux, meter used .........)

CALIBRATION (date/time ................  warm-up ...... min, sensor temp ...... °C)
  Auto values before lock:  exposure ...... µs  gain ......  R/B ...... / ......  lens ......
  Locked:                   exposure ...... µs  gain ......  R/B ...... / ......  lens ......
  Lens position chosen from: AF / calculated (near ..... m, far ..... m)
  Clipping checked: yes   Focus checked at full-res: near / far   (file ...............)
  Interval ...... s   Active hours ..... - .....   JPEG quality ......
  Dark-skip: on / off   B_on ...... B_off ......  L_on ...... L_off ......
             min_brightness ......  min_lux ......
  Clock: Pi vs phone diff ...... s   time zone offset ......
  Colour card: in frame / reference shots   files/times .............................
  Scale: marker length ...... mm, depth ...... cm from lens, ...... mm/px (file ..........)
  Calibration session (_calibration/...........): distortion RMS ...... px, ...... px/mm (ruler check ......),
                       dE2000 ...... -> ......, validity: valid / warn / invalid   focus locked: yes / no
  Signed off by ................  Start of data (local) ...........................

EVENTS (recalibration, bumps, cleaning, light changes, power cuts, downloads)
  date/time | event | old -> new values | reference shots | dashboard note added?
  ..........|.......|...................|.................|......
```

## Appendix B: where each value is recorded

| Value | Phone UI | `captures.csv` column | Sidecar JSON (`<photo>.json`) | Dashboard chart |
|---|---|---|---|---|
| Exposure time | Status → Last capture **Exposure**; Settings **Exposure time (µs)** | `exposure_time_us` | `metadata.ExposureTime`; `settings.exposure` | **Exposure time** (ms) |
| Analogue gain | **Gain**; **Analogue gain** | `analogue_gain` | `metadata.AnalogueGain` | **Analogue gain** |
| Digital gain | — | — | `metadata.DigitalGain` | — |
| Colour gains (R, B) | **Colour gains**; **Red gain** / **Blue gain** | `colour_gain_r`, `colour_gain_b` | `metadata.ColourGains`; `settings.white_balance` | **Colour gain R/B** |
| Lens position | **Lens position** | `lens_position` | `metadata.LensPosition`; `settings.focus` | **Lens position** (dpt) |
| Lux estimate | **Lux**; **Light (last frame)** | `lux` | `metadata.Lux` | **Lux** |
| Colour temperature (camera estimate) | — | `colour_temperature` | `metadata.ColourTemperature` | **Colour temperature** |
| Sensor temperature | — | `sensor_temperature` | `metadata.SensorTemperature` | **Sensor temperature** |
| Mean brightness (0-255) | **Light (last frame)** | — | `metadata.MeanBrightness` | **Mean brightness (camera)** |
| Manual vs scheduled shot | — | `trigger` | `trigger` | — |
| Timestamps | **Time**, **Pi local time** | `timestamp_utc`, `timestamp_local` | `timestamp_utc`, `timestamp_local`, `timestamp_unix`, `ntp_synced` | timeline |
| Skipped dark slots | **Skipped (dark)** | — (`skipped.csv`) | — | **lights off (skipped)** |
| Stabilisation offsets | — | — (render `--report` CSV: `dx`, `dy`, `angle_deg`, `ecc`, `align`) | — | **Stabilization offset (px)** |
| Auto-adjust modes and changes | **Automatic adjustment** card | `wb_mode`, `exposure_mode`, `focus_mode`, `auto_adjust_changes` | `auto_adjust` | — |
| As-shot neutral (RAW white balance) | — | `asshot_neutral_r`, `asshot_neutral_b` | `auto_adjust.as_shot_neutral`; in the DNG: `AsShotNeutral` | — |
| RAW file | — | — | `raw_file` | RAW indicator |
| Calibration shots and profile | **Measurement calibration** | — (`_calibration/<session>/`) | `trigger: "calibration"`, `calib_step` | `/calib/` page |

`ColourTemperature` is the camera's own estimate. With white balance locked it may simply reflect the locked gains rather than the real light **(unverified)**, so don't use it as a light-colour measurement.
